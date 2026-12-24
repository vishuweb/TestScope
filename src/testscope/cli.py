"""Command line. It parses arguments, prints results and returns the exit code."""

from __future__ import annotations

import argparse
import io
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any, NoReturn

from testscope import __version__, ai, store
from testscope.doctor import examine
from testscope.engine import Engine, Report
from testscope.lock import project_lock
from testscope.model import ExitCode, TestScopeError
from testscope.reporter import clean, to_dict, to_text
from testscope.state import STATE_FOLDER, check_state_folder, prepare_state_folder


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        """argparse would use exit code 2, which here means "does not compile"."""
        self.print_usage(sys.stderr)
        self.exit(int(ExitCode.TOOL_ERROR), f"{self.prog}: {message}\n")


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="testscope",
        description="Choose the Java test classes a change can affect, and explain why.",
        epilog="Exit codes: 0 passed or nothing affected, 1 tests failed, "
        "2 the project does not compile, 3 TestScope could not finish.",
    )
    parser.add_argument("--version", action="version", version=f"testscope {__version__}")
    parser.add_argument("--project", type=Path, default=Path(), help="folder with the pom.xml")
    parser.add_argument("--maven", metavar="PATH", help="Maven program, if it is not on PATH")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("doctor", help="check that the project is ready")
    commands.add_parser("record", help="learn which classes each test class loads (slow)")
    plan = commands.add_parser("plan", help="show what would run, without running tests")
    run = commands.add_parser("run", help="run the selected tests")
    run.add_argument("--all", action="store_true", dest="run_all", help="run every test")
    run.add_argument(
        "--coverage", action="store_true", help="list changed lines the tests did not reach"
    )
    for command in (plan, run):
        command.add_argument("--json", metavar="FILE", help='also write JSON ("-" for the screen)')
        command.add_argument(
            "--explain-ai",
            action="store_true",
            help="add an AI explanation (sends names, not code)",
        )
        command.add_argument(
            "--ai-include-diff", action="store_true", help="also send the changed Java lines"
        )
        command.add_argument(
            "--ai-preview", action="store_true", help="show what would be sent, and send nothing"
        )
    history = commands.add_parser("history", help="list past plans and runs")
    history.add_argument("--limit", type=int, default=10)
    history.add_argument("--show", type=int, metavar="NUMBER", help="print one report as JSON")
    return parser


def main(arguments: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="replace")
    options = build_parser().parse_args(arguments)
    try:
        return int(_dispatch(options))
    except TestScopeError as error:
        _say(f"testscope: {error}")
        return int(error.exit_code)
    except KeyboardInterrupt:
        _say("testscope: stopped")
        return int(ExitCode.TOOL_ERROR)
    except Exception as error:
        _say(f"testscope: unexpected {type(error).__name__}: {error}")
        return int(ExitCode.TOOL_ERROR)


def _dispatch(options: argparse.Namespace) -> ExitCode:
    folder = options.project.resolve()
    if options.command == "history":
        return _history(folder, options)
    if not (folder / "pom.xml").is_file():
        raise TestScopeError(f"No pom.xml in {folder}. TestScope supports Maven projects.")
    with project_lock(prepare_state_folder(folder)):
        engine = Engine(folder, options.maven)
        if options.command == "doctor":
            return _doctor(engine)
        if options.command == "record":
            return _record(engine)
        if options.command == "plan":
            report = engine.plan()
        else:
            report = engine.run(run_all=options.run_all, with_coverage=options.coverage)
        return _finish(engine, report, options)


def _doctor(engine: Engine) -> ExitCode:
    checks = examine(engine)
    for check in checks:
        print(clean(f"[{check.status}] {check.text}"))
    failed = any(check.status == "problem" for check in checks)
    return ExitCode.TOOL_ERROR if failed else ExitCode.OK


def _record(engine: Engine) -> ExitCode:
    result = engine.record(_say)
    for warning in result.warnings:
        print(clean(f"Note: {warning}"))
    records = result.baseline.records
    classes = {key for record in records for key in record.loads}
    print(f"Recorded {len(records)} test classes, which load {len(classes)} project classes.")
    return ExitCode.OK


def _finish(engine: Engine, report: Report, options: argparse.Namespace) -> ExitCode:
    if options.explain_ai or options.ai_preview:
        _add_ai(engine, report, options)
    data = to_dict(report)
    try:
        report.history_id = store.add_history(engine.state, _history_row(report), data)
    except TestScopeError as error:
        report.warnings.append(str(error))
    text = to_text(report)
    if options.json == "-":
        print(json.dumps(data, indent=2))
        _say(text)
    else:
        print(text)
        if options.json:
            try:
                Path(options.json).write_text(json.dumps(data, indent=2), encoding="utf-8")
            except OSError as error:
                _say(f"testscope: cannot write {options.json}: {error}")
                return max(report.exit_code, ExitCode.TOOL_ERROR)
    return report.exit_code


def _add_ai(engine: Engine, report: Report, options: argparse.Namespace) -> None:
    """Add an explanation if possible. Any problem only adds a note."""
    try:
        diff = _java_diff(engine, report) if options.ai_include_diff else None
        if options.ai_preview:
            _say("This is what --explain-ai would send. Nothing was sent.")
            _say(ai.build_message(report, diff))
            return
        report.ai = ai.explain(report, ai.ClaudeProvider(), diff)
    except Exception as error:
        report.warnings.append(f"No AI explanation: {error}")


def _java_diff(engine: Engine, report: Report) -> str | None:
    baseline = store.load_map(engine.state)
    paths = [f.path for f in report.view.files or () if f.path.endswith(".java")]
    return engine.git.patch(baseline.commit_sha, paths) if paths else None


def _history_row(report: Report) -> dict[str, Any]:
    decision = report.decision
    return {
        "started_at": report.started_at,
        "command": report.command,
        "commit_sha": report.commit_sha,
        "decision": "+".join(r.code.value for r in decision.reasons) if decision.full else "SELECT",
        "selected": report.total if decision.full else len(decision.tests),
        "total": report.total,
        "exit_code": int(report.exit_code),
        "analysis_ms": round(report.analysis_seconds * 1000),
        "test_ms": round(report.test_seconds * 1000),
    }


def _history(folder: Path, options: argparse.Namespace) -> ExitCode:
    state = folder / STATE_FOLDER
    check_state_folder(state)
    if options.show is not None:
        print(json.dumps(store.get_history(state, options.show), indent=2))
        return ExitCode.OK
    rows = store.list_history(state, max(options.limit, 1))
    if not rows:
        print("No runs yet.")
        return ExitCode.OK
    print(f"{'No.':>4}  {'Started (UTC)':<25} {'Command':<7} {'Decision':<12} Tests     Exit")
    for row in rows:
        total = "?" if row["total"] is None else row["total"]
        chosen = "all" if row["selected"] is None else row["selected"]
        line = (
            f"{row['id']:>4}  {row['started_at']:<25} {row['command']:<7} "
            f"{row['decision']:<12} {f'{chosen}/{total}':<9} {row['exit_code']}"
        )
        print(clean(line))
    return ExitCode.OK


def _say(text: str) -> None:
    print(clean(text), file=sys.stderr, flush=True)
