"""Safety benchmark: does TestScope select every test that a change breaks?

For each change: ask TestScope for its selection, then run ALL tests to learn which ones
really fail, and compare. The full run is the judge, so TestScope cannot mark its own work.

    python -m benchmarks.run_benchmark --set structural --workers 6
    python -m benchmarks.run_benchmark --set mutants --count 60 --workers 6
    python -m benchmarks.run_benchmark --set mutants --project PATH --count 60
"""

from __future__ import annotations

import argparse
import json
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path
from queue import Queue

from benchmarks.mutate import find_mutants, sample
from benchmarks.scenarios import SCENARIOS
from testscope.engine import Engine
from testscope.model import BuildFailed, TestScopeError
from testscope.selector import matches_surefire_defaults

ROOT = Path(__file__).parents[1]
TIME_LIMIT = 90  # seconds for one Maven run; some planted bugs create endless loops


@dataclass
class Row:
    change: str
    compiled: bool = True
    full: bool = False
    codes: str = ""
    selected: int = 0
    total: int = 0
    failing: int = 0
    failing_tests: str = ""
    missed: str = ""  # failing tests that TestScope did not select
    rule_selected: int = 0
    rule_missed: str = ""  # failing tests that the file-name rule did not select
    analysis_seconds: float = 0.0
    selected_seconds: float = 0.0
    full_seconds: float = 0.0


def prepare(source: Path, folder: Path) -> tuple[Path, list[str], float]:
    """Copy the project, find tests that vary by themselves, and record the map."""
    skip = shutil.ignore_patterns("target", ".testscope", ".git")
    project = Path(shutil.copytree(source, folder / "base", ignore=skip))
    _git(project, "init", "-q", "-b", "main")
    _git(project, "add", "-A")
    _git(project, "commit", "-q", "-m", "base")
    engine = Engine(project)
    runs = [engine.maven.test(clean=True) for _ in range(3)]
    outcomes = [{name: bool(r.failed) for name, r in run.results.items()} for run in runs]
    excluded = sorted({name for one in outcomes for name in one if one[name] or one != outcomes[0]})
    started = time.monotonic()
    engine.record(lambda message: None)
    return project, excluded, time.monotonic() - started


def _git(project: Path, *arguments: str) -> None:
    identity = ("-c", "user.name=Benchmark", "-c", "user.email=benchmark@example.invalid")
    options = ("-c", "core.autocrlf=false", "-c", "commit.gpgsign=false")
    subprocess.run(["git", *identity, *options, *arguments], cwd=project, check=True)


def measure(
    base: Path,
    work: Path,
    name: str,
    edit: Callable[[Path], None],
    excluded: list[str],
    timing: bool,
) -> Row:
    """Apply one change to a fresh copy and compare the selection with the truth."""
    row = Row(name)
    project = Path(shutil.copytree(base, work, ignore=shutil.ignore_patterns("target")))
    try:
        edit(project)
        engine = Engine(project)
        engine.maven.timeout = TIME_LIMIT
        started = time.monotonic()
        try:
            analysis = engine.analyse()
        except BuildFailed:
            row.compiled = False
            return row
        row.analysis_seconds = time.monotonic() - started
        decision = analysis.decision
        assert analysis.baseline is not None
        recorded = {record.name for record in analysis.baseline.records}
        row.full, row.codes = decision.full, "+".join(r.code.value for r in decision.reasons)

        if timing and decision.tests and not decision.full:
            row.selected_seconds = engine.maven.test(decision.tests).process.seconds
        everything = engine.maven.test()
        row.full_seconds = everything.process.seconds
        failing = {n for n, r in everything.results.items() if r.failed} - set(excluded)
        # A hanging or crashing suite gives no list of failures, so it cannot be judged.
        if everything.process.timed_out or everything.crashed:
            row.compiled = False
            return row

        row.total, row.failing = len(everything.results), len(failing)
        row.failing_tests = " ".join(sorted(failing))
        chosen = set(everything.results) if decision.full else set(decision.tests)
        row.selected = len(chosen & set(everything.results))
        row.missed = " ".join(sorted(failing - chosen))
        rule = file_name_rule(project, recorded | set(everything.results))
        row.rule_selected = len(rule)
        row.rule_missed = " ".join(sorted(failing - rule))
        return row
    except TestScopeError as error:  # keep the other results
        print(f"{name}: {error}", file=sys.stderr)
        row.compiled = False
        return row
    finally:
        shutil.rmtree(work, ignore_errors=True)


def file_name_rule(project: Path, tests: set[str]) -> set[str]:
    """The simple rule many teams use: a change to Foo.java runs FooTest."""
    status = subprocess.run(
        ["git", "-c", "core.autocrlf=false", "status", "--porcelain", "-uall", "--no-renames"],
        cwd=project, capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    paths = [Path(line[3:].strip('"')) for line in status.splitlines()]
    # Build output is not a change. Not every project has a .gitignore that hides it.
    changed = {path.stem for path in paths if path.parts[0] != "target"}
    wanted = {f"{n}Test" for n in changed} | {f"Test{n}" for n in changed}
    wanted |= {f"{n}Tests" for n in changed} | {n for n in changed if matches_surefire_defaults(n)}
    return {test for test in tests if test.rsplit(".", 1)[-1] in wanted}


def summarise(rows: list[Row], timing: bool) -> dict[str, object]:
    judged = [row for row in rows if row.compiled]
    breaking = [row for row in judged if row.failing]
    failing = sum(row.failing for row in breaking)
    missed = sum(len(row.missed.split()) for row in breaking)
    rule_missed = sum(len(row.rule_missed.split()) for row in breaking)
    selecting = [row for row in judged if not row.full]
    chosen = sum(row.selected for row in breaking)

    def reduction(group: list[Row], field: str = "selected") -> float | None:
        total = sum(row.total for row in group)
        return round(1 - sum(getattr(r, field) for r in group) / total, 3) if total else None

    def saved(row: Row) -> float:
        after = row.full_seconds if row.full else row.selected_seconds
        return row.full_seconds - row.analysis_seconds - after

    return {
        "changes_tried": len(rows),
        "not_judged_no_compile_hang_or_crash": len(rows) - len(judged),
        "changes_that_break_a_test": len(breaking),
        "failing_test_classes": failing,
        "testscope_missed_test_classes": missed,
        "testscope_changes_with_a_miss": sum(bool(row.missed) for row in breaking),
        "testscope_recall": round(1 - missed / failing, 4) if failing else None,
        "testscope_precision": round((failing - missed) / chosen, 3) if chosen else None,
        "file_name_rule_missed_test_classes": rule_missed,
        "file_name_rule_changes_with_a_miss": sum(bool(row.rule_missed) for row in breaking),
        "file_name_rule_recall": round(1 - rule_missed / failing, 4) if failing else None,
        "full_run_decisions": sum(row.full for row in judged),
        "reduction_all_changes": reduction(judged),
        "reduction_without_full_runs": reduction(selecting),
        "reduction_file_name_rule": reduction(judged, "rule_selected"),
        "median_analysis_seconds": _median([row.analysis_seconds for row in judged]),
        "median_full_run_seconds": _median([row.full_seconds for row in judged]),
        "median_net_seconds_saved": _median([saved(row) for row in judged]) if timing else None,
    }


def _median(values: list[float]) -> float | None:
    return round(statistics.median(values), 2) if values else None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--set", choices=("structural", "mutants"), required=True)
    parser.add_argument("--project", type=Path, default=ROOT / "examples" / "shop")
    parser.add_argument("--count", type=int, default=60, help="number of planted bugs")
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--no-timing", action="store_true", help="skip the selected run")
    parser.add_argument("--output", type=Path, help="JSON file for the results")
    options = parser.parse_args()

    changes: list[tuple[str, Callable[[Path], None]]]
    if options.set == "structural":
        changes = [(scenario.id, scenario.edit) for scenario in SCENARIOS]
    else:
        mutants = sample(find_mutants(options.project), options.count, options.seed)
        changes = [(f"{m.file}:{m.line} {m.old} -> {m.new}", m.apply) for m in mutants]

    with tempfile.TemporaryDirectory(prefix="testscope-", ignore_cleanup_errors=True) as name:
        folder = Path(name)
        print("Preparing: three full runs and one recording", file=sys.stderr)
        base, excluded, recording = prepare(options.project, folder)
        done: Queue[str] = Queue()
        timing = not options.no_timing

        def one(item: tuple[int, tuple[str, Callable[[Path], None]]]) -> Row:
            number, (title, edit) = item
            row = measure(base, folder / f"change-{number}", title, edit, excluded, timing)
            done.put(title)
            print(f"[{done.qsize()}/{len(changes)}] {title}", file=sys.stderr, flush=True)
            return row

        with ThreadPoolExecutor(options.workers) as pool:
            rows = list(pool.map(one, enumerate(changes)))

    result = {
        "set": options.set,
        "project": options.project.name,
        "seed": options.seed if options.set == "mutants" else None,
        "workers": options.workers,
        "system": f"{platform.system()} {platform.release()}",
        "recording_seconds": round(recording, 1),
        "excluded_tests": excluded,
        "summary": summarise(rows, timing),
        "rows": [asdict(row) for row in rows],
    }
    if options.output:
        options.output.parent.mkdir(parents=True, exist_ok=True)
        options.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result["summary"], indent=2))
    return 1 if any(row.missed for row in rows) else 0


if __name__ == "__main__":
    raise SystemExit(main())
