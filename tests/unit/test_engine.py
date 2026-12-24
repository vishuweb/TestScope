"""Storage, processes, locking, running, reporting, AI and the command line."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from testscope import ai, cli, explainer, store
from testscope.build_maven import ClassResult, TestRun
from testscope.engine import Engine, Report
from testscope.explainer import ChangeView
from testscope.lock import project_lock
from testscope.model import (
    Baseline,
    CannotSelect,
    ClassChanges,
    Decision,
    ExitCode,
    FullReason,
    Pick,
    PickReason,
    Snapshot,
    TestRecord,
    TestScopeError,
)
from testscope.process import Result, find_program, run
from testscope.reporter import FULL_TEXT, PICK_TEXT, clean, to_dict, to_text
from testscope.runner import execute

KEY, TEST_KEY = ("main", "p.A"), ("test", "p.ATest")
BASELINE = Baseline(
    Snapshot({"Java": "17"}, (("a.jar", "1"),), {"pom.xml": "2"}, {KEY: "3", TEST_KEY: "4"}),
    (TestRecord("p.ATest", frozenset({KEY, TEST_KEY}), 2, True, True, True, 15),),
    "2026-12-24T00:00:00+00:00",
    "a" * 40,
    True,
)
SELECTED = Decision(
    full=False,
    tests={"p.ATest": (Pick(PickReason.LOADED_CHANGED_CLASS, ("p.A",)),)},
    changes=ClassChanges(changed=(KEY,)),
)


# --- storage


def test_map_round_trip(tmp_path: Path) -> None:
    store.save_map(tmp_path, BASELINE)
    assert store.load_map(tmp_path) == BASELINE
    assert [file.name for file in tmp_path.iterdir()] == ["map.db"]


def code_of(folder: Path) -> FullReason:
    with pytest.raises(CannotSelect) as caught:
        store.load_map(folder)
    return caught.value.code


def test_missing_map(tmp_path: Path) -> None:
    assert code_of(tmp_path) == FullReason.NO_MAP


@pytest.mark.parametrize(
    ("statement", "code"),
    [
        ("UPDATE meta SET value='0' WHERE key='schema_version'", FullReason.VERSION_MISMATCH),
        ("UPDATE meta SET value='0' WHERE key='tool_version'", FullReason.VERSION_MISMATCH),
        ("UPDATE meta SET value='0' WHERE key='complete'", FullReason.MAP_INVALID),
        ("DELETE FROM meta WHERE key='env'", FullReason.MAP_INVALID),
        ("DELETE FROM test_loads WHERE class_id = 1", FullReason.MAP_INVALID),
        ("DELETE FROM test_class", FullReason.MAP_INVALID),
        ("DELETE FROM class_file WHERE name='p.A'", FullReason.MAP_INVALID),
        ("UPDATE meta SET value='[' WHERE key='classpath'", FullReason.MAP_INVALID),
        ("DROP TABLE test_loads", FullReason.MAP_INVALID),
    ],
)
def test_damaged_maps_are_refused(tmp_path: Path, statement: str, code: FullReason) -> None:
    store.save_map(tmp_path, BASELINE)
    db = sqlite3.connect(tmp_path / "map.db")
    db.execute(statement)
    db.commit()
    db.close()
    assert code_of(tmp_path) == code


@pytest.mark.parametrize("content", [b"", b"not a database" * 100])
def test_file_that_is_no_database(tmp_path: Path, content: bytes) -> None:
    (tmp_path / "map.db").write_bytes(content)
    assert code_of(tmp_path) == FullReason.MAP_INVALID


def test_failed_save_keeps_the_old_map(tmp_path: Path) -> None:
    store.save_map(tmp_path, BASELINE)
    broken = replace(BASELINE, records=(TestRecord("p.X", frozenset({("main", "p.Unknown")})),))
    with pytest.raises(KeyError):
        store.save_map(tmp_path, broken)
    assert store.load_map(tmp_path) == BASELINE
    assert not (tmp_path / "map.db.new").exists()


def row(**values: Any) -> dict[str, Any]:
    base = dict(started_at="t", command="run", commit_sha="", decision="SELECT", selected=1)
    return base | dict(total=2, exit_code=0, analysis_ms=1, test_ms=1) | values


def test_history_keeps_the_latest_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(store, "HISTORY_LIMIT", 3)
    for number in range(5):
        assert store.add_history(tmp_path, row(exit_code=number), {"n": number}) == number + 1
    assert [r["exit_code"] for r in store.list_history(tmp_path, 10)] == [4, 3, 2]
    assert store.get_history(tmp_path, 5) == {"n": 4}
    with pytest.raises(TestScopeError):
        store.get_history(tmp_path, 1)


# --- processes and locks


def test_timeout_stops_the_whole_tree(tmp_path: Path) -> None:  # TC-39
    beat = tmp_path / "beat"
    child = f"import time\nwhile True:\n open({str(beat)!r}, 'a').write('x'); time.sleep(0.05)"
    parent = f"import subprocess, sys; subprocess.run([sys.executable, '-c', {child!r}])"
    result = run([sys.executable, "-c", parent], tmp_path, timeout=2)
    assert result.timed_out
    size = beat.stat().st_size
    assert size > 0
    time.sleep(0.5)
    assert beat.stat().st_size == size


def test_secrets_are_not_passed_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret-value")
    code = "import os; print(os.environ)"
    assert "secret-value" not in run([sys.executable, "-c", code], tmp_path, timeout=20).output


def test_programs_inside_the_project_are_never_used(  # TC-51
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    inside, outside = tmp_path / "project", tmp_path / "tools"
    name = "mvn.cmd" if os.name == "nt" else "mvn"
    for folder in (inside, outside):
        folder.mkdir()
        (folder / name).touch()
        (folder / name).chmod(0o755)
    monkeypatch.setenv("PATH", os.pathsep.join([str(inside), ".", "", str(outside)]))
    assert Path(find_program("mvn", inside)).parent == outside
    monkeypatch.setenv("PATH", str(inside))
    with pytest.raises(TestScopeError):
        find_program("mvn", inside)


def test_lock_of_a_dead_process_is_free(tmp_path: Path) -> None:  # TC-43
    code = (
        "import os, sys, pathlib\nfrom testscope.lock import project_lock\n"
        "with project_lock(pathlib.Path(sys.argv[1])):\n    os._exit(0)"
    )
    env = dict(os.environ, PYTHONPATH="src")
    subprocess.run([sys.executable, "-c", code, str(tmp_path)], env=env, check=True)
    assert (tmp_path / "lock").exists()
    with (
        project_lock(tmp_path),
        pytest.raises(TestScopeError, match=str(os.getpid())),
        project_lock(tmp_path),
    ):
        pass


# --- running


class FakeMaven:
    """Gives prepared answers and remembers what was asked."""

    def __init__(self, *runs: TestRun) -> None:
        self.runs = list(runs)
        self.asked: list[tuple[list[str] | None, bool]] = []

    def test(self, only: Any = None, *, clean: bool = False, env: Any = None) -> TestRun:
        self.asked.append((None if only is None else sorted(only), clean))
        return self.runs.pop(0)


def answer(*names: str, code: int = 0, failed: int = 0, text: str = "", late: bool = False) -> Any:
    results = {name: ClassResult(name, tests=1, failed=failed) for name in names}
    return TestRun(results, Result(code, text, 1.0, late))


@pytest.mark.parametrize(
    ("result", "expected"),
    [
        (answer("p.ATest"), ExitCode.OK),
        (answer("p.ATest", failed=1, code=1), ExitCode.TESTS_FAILED),
        (answer("p.ATest", failed=1, code=0), ExitCode.TESTS_FAILED),  # testFailureIgnore
        (answer(late=True), ExitCode.TESTS_FAILED),
        (answer(code=1, text="The forked VM terminated"), ExitCode.TESTS_FAILED),
        (answer("p.ATest", code=1), ExitCode.TOOL_ERROR),
    ],
)
def test_exit_codes(result: TestRun, expected: ExitCode) -> None:
    outcome = execute(SELECTED, FakeMaven(result), compiled=True)  # type: ignore[arg-type]
    assert outcome.exit_code == expected


def test_selected_class_that_did_not_run() -> None:  # TC-41
    maven = FakeMaven(answer(), answer("p.ATest", "p.BTest"))
    outcome = execute(SELECTED, maven, compiled=True)  # type: ignore[arg-type]
    assert maven.asked == [(["p.ATest"], False), (None, False)]
    assert outcome.decision.reasons[0].code == FullReason.SELECTED_RUN_INCOMPLETE
    assert outcome.exit_code == ExitCode.OK


def test_class_that_still_has_no_tests() -> None:
    picks = {"p.EmptyTest": (Pick(PickReason.NO_RESULT_BEFORE),)}
    alone = Decision(full=False, tests=picks)
    outcome = execute(alone, FakeMaven(answer()), compiled=True)  # type: ignore[arg-type]
    assert (outcome.exit_code, outcome.decision.full) == (ExitCode.OK, False)
    both = Decision(full=False, tests=picks | SELECTED.tests)
    maven = FakeMaven(answer("p.ATest"))
    assert execute(both, maven, compiled=True).exit_code == ExitCode.OK  # type: ignore[arg-type]
    maven = FakeMaven(answer("p.EmptyTest"), answer("p.ATest", "p.EmptyTest"))
    outcome = execute(both, maven, compiled=True)  # type: ignore[arg-type]
    assert outcome.decision.reasons[0].code == FullReason.SELECTED_RUN_INCOMPLETE


def test_full_run_without_reports_is_not_a_pass() -> None:
    decision = Decision.run_all(FullReason.NO_MAP, "x")
    maven = FakeMaven(answer())
    outcome = execute(decision, maven, compiled=False)  # type: ignore[arg-type]
    assert outcome.exit_code == ExitCode.TOOL_ERROR
    assert maven.asked == [(None, True)]


# --- engine


@pytest.fixture
def engine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Engine:
    (tmp_path / "pom.xml").write_text("<project/>")
    made = Engine(tmp_path, maven_program="unused")
    store.save_map(made.state, BASELINE)
    monkeypatch.setattr("testscope.engine.take_snapshot", lambda *a: BASELINE.snapshot)
    return made


def test_engine_selects_nothing_for_the_same_snapshot(engine: Engine) -> None:
    decision = engine.analyse().decision
    assert (decision.full, decision.tests) == (False, {})


@pytest.mark.parametrize("step", ["load_map", "take_snapshot", "select", "check_supported"])
def test_any_unexpected_error_runs_everything(  # TC-61
    engine: Engine, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    def fail(*args: object, **kwargs: object) -> None:
        raise RuntimeError("boom")

    place = {"load_map": "store.load_map", "check_supported": "project.check_supported"}
    monkeypatch.setattr(f"testscope.engine.{place.get(step, step)}", fail)
    decision = engine.analyse().decision
    assert decision.reasons[0].code == FullReason.INTERNAL_ERROR
    assert "boom" in decision.reasons[0].detail


def test_all_option_wins(engine: Engine) -> None:  # TC-60
    assert engine.analyse(run_all=True).decision.reasons[0].code == FullReason.USER_FORCED


def test_failing_details_do_not_hide_the_decision(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*args: object) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(explainer, "describe_changes", fail)
    monkeypatch.setattr(engine.git, "head", lambda: "")
    report = engine.plan()
    assert not report.decision.full
    assert "boom" in report.warnings[0]


# --- explanations


JAVA = b"""package p;
class A {
    int field;
    A() { }
    int one() {
        return 1;
    }
    class In {
        void two() { }
    }
}
"""


def test_changed_methods() -> None:
    assert explainer.changed_methods(JAVA, [range(6, 7)]) == ("A.one",)
    assert explainer.changed_methods(JAVA, [range(4, 10)]) == ("A.A", "A.one", "A.In.two")
    assert explainer.changed_methods(JAVA, [range(3, 4)]) == ()


def test_parser_problems_only_lose_names(monkeypatch: pytest.MonkeyPatch) -> None:  # TC-46
    assert explainer.changed_methods(b"\xff\x00 not java {{{", [range(1, 9)]) == ()
    monkeypatch.setitem(sys.modules, "tree_sitter_java", None)
    assert explainer.changed_methods(JAVA, [range(1, 9)]) == ()


def make_report(decision: Decision = SELECTED, **fields: Any) -> Report:
    return Report("plan", decision, 3, "now", **fields)


def test_every_reason_has_a_text() -> None:
    assert set(FULL_TEXT) == set(FullReason)
    assert set(PICK_TEXT) == set(PickReason)


def test_text_report() -> None:
    view = ChangeView(methods={"p.A": ("A.one",)})
    text = to_text(make_report(replace(SELECTED, never_loaded=("p.Limits",)), view=view))
    assert "run 1 of 3 recorded test classes" in text
    assert "loaded a class that changed: p.A (changed: A.one)" in text
    assert "only holds constants" in text  # TC-64
    assert "No tests were run" in text


def test_reports_cannot_control_the_terminal() -> None:  # TC-51
    decision = Decision.run_all(FullReason.INPUT_FILE_CHANGED, "\x1b[2J\rfake\u202e")
    text = to_text(make_report(decision))
    assert not any(c in text for c in "\x1b\r\u202e")
    assert clean("a\nb\tc") == "a\nb?c"


# --- AI


GOOD = {"summary": "One class changed.", "tests": [{"name": "p.ATest", "explanation": "Uses A."}]}


class FakeProvider:
    def __init__(self, text: str) -> None:
        self.text = text
        self.message = ""

    def ask(self, instructions: str, message: str) -> str:
        self.message = message
        return self.text


def test_ai_answer_is_added_without_changing_the_decision() -> None:
    report = make_report()
    before = to_dict(report)
    provider = FakeProvider(json.dumps(GOOD))
    assert ai.explain(report, provider) == GOOD
    assert to_dict(report) == before
    assert "diff" not in json.loads(provider.message)


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        "[]",
        "{}",
        json.dumps(GOOD | {"skip": ["p.ATest"]}),
        json.dumps(GOOD | {"summary": ""}),
        json.dumps(GOOD | {"summary": "x" * 5000}),
        json.dumps(GOOD | {"tests": [{"name": "p.Other", "explanation": "x"}]}),
        json.dumps(GOOD | {"tests": [{"name": ["p.ATest"], "explanation": "x"}]}),
        json.dumps(GOOD | {"tests": ["p.ATest"]}),
    ],
)
def test_ai_answers_with_a_wrong_shape_are_dropped(text: str) -> None:  # TC-50
    with pytest.raises(TestScopeError):
        ai.explain(make_report(), FakeProvider(text))


def test_long_diffs_are_left_out_openly() -> None:
    message = json.loads(ai.build_message(make_report(), "x" * 30_000))
    assert message["diff"] == "left out: 30000 characters is too long"


@pytest.mark.parametrize("problem", ["timeout", "no key", "missing package"])
def test_ai_problems_become_a_note(  # TC-49
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    problem: str,
) -> None:
    def ask(self: object, instructions: str, message: str) -> str:
        raise TestScopeError(problem)

    monkeypatch.setattr(ai.ClaudeProvider, "ask", ask)
    monkeypatch.setattr(cli, "Engine", lambda *a: engine)
    monkeypatch.setattr(engine.git, "head", lambda: "")
    code = cli.main(["--project", str(engine.project), "plan", "--explain-ai"])
    assert code == 0
    assert f"No AI explanation: {problem}" in capsys.readouterr().out


def test_claude_provider_turns_sdk_errors_into_notes(monkeypatch: pytest.MonkeyPatch) -> None:
    anthropic = pytest.importorskip("anthropic")

    class Refusing:
        def __init__(self, **options: Any) -> None:
            assert options["max_retries"] == 0
            self.beta = self.messages = self

        def create(self, **request: Any) -> Any:
            assert "tools" not in request
            raise anthropic.APITimeoutError(request=None)

    monkeypatch.setattr(anthropic, "Anthropic", Refusing)
    with pytest.raises(TestScopeError, match="no answer within"):
        ai.ClaudeProvider().ask("i", "m")


# --- command line


def test_folder_without_pom(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["--project", str(tmp_path), "run"]) == 3
    assert "No pom.xml" in capsys.readouterr().err
    assert not (tmp_path / ".testscope").exists()


def test_usage_errors_do_not_look_like_build_errors() -> None:
    with pytest.raises(SystemExit) as caught:
        cli.main(["runn"])
    assert caught.value.code == 3


def test_unexpected_error_is_never_success(  # TC-61
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail(options: object) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(cli, "_dispatch", fail)
    assert cli.main(["run"]) == 3
    assert "boom" in capsys.readouterr().err


def test_json_file_problem_is_an_error(
    engine: Engine, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(cli, "Engine", lambda *a: engine)
    monkeypatch.setattr(engine.git, "head", lambda: "")
    target = str(tmp_path / "missing" / "out.json")
    assert cli.main(["--project", str(engine.project), "plan", "--json", target]) == 3


def test_history_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["--project", str(tmp_path), "history"]) == 0
    assert "No runs yet" in capsys.readouterr().out
    assert cli.main(["--project", str(tmp_path), "history", "--show", "1"]) == 3
