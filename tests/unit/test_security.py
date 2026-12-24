"""Hostile repositories. Each test repeats an attack found in the security review."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

import pytest

from tests.conftest import commit_all, git
from testscope import ai, cli, doctor, fingerprint, project, store
from testscope.build_maven import Maven, errors
from testscope.config import Config
from testscope.engine import Report
from testscope.git_repo import Git
from testscope.model import CannotSelect, Decision, FullReason, TestScopeError
from testscope.reporter import to_text
from testscope.state import prepare_state_folder


@pytest.mark.parametrize("name", [".testscope/map.db", ".TestScope/map.db", "a/.testscope/x.csv"])
def test_state_files_in_the_repository_are_refused(repo: Path, name: str) -> None:  # TC-52
    (repo / name).parent.mkdir(parents=True)
    (repo / name).touch()
    with pytest.raises(CannotSelect) as caught:
        fingerprint.input_files(repo, Git(repo), Config(ignore=("map.db", "x.csv")))
    assert caught.value.code == FullReason.MAP_INVALID


def test_state_folder_as_submodule_is_refused(repo: Path) -> None:  # TC-52
    inner = repo / ".testscope"
    inner.mkdir()
    git(inner, "init", "-q")
    (inner / "map.db").touch()
    commit_all(inner)
    commit_all(repo)
    with pytest.raises(CannotSelect) as caught:
        fingerprint.input_files(repo, Git(repo), Config())
    assert caught.value.code == FullReason.MAP_INVALID


def test_files_posing_as_a_bare_repository_are_refused(repo: Path) -> None:  # TC-52
    app = repo / "app"
    app.mkdir()
    git(app, "init", "-q", "--bare", ".")
    git(app, "config", "core.bare", "false")
    git(app, "config", "core.worktree", ".")
    with pytest.raises(CannotSelect) as caught:
        Git(app).root()
    assert caught.value.code == FullReason.GIT_INPUTS_UNAVAILABLE


@pytest.mark.parametrize("name", ["lock", "history.db", "map.db", ".gitignore"])
def test_links_in_the_state_folder_are_refused(tmp_path: Path, name: str) -> None:
    victim = tmp_path / "victim"
    victim.write_text("precious")
    state = tmp_path / "project" / ".testscope"
    state.mkdir(parents=True)
    os.link(victim, state / name)
    with pytest.raises(TestScopeError, match="link"):
        prepare_state_folder(tmp_path / "project")
    assert cli.main(["--project", str(tmp_path / "project"), "history"]) == 3
    assert victim.read_text() == "precious"


@pytest.mark.skipif(os.name != "nt", reason="junctions exist only on Windows")
def test_junctions_are_refused(tmp_path: Path) -> None:
    import _winapi

    outside, folder = tmp_path / "outside", tmp_path / "project"
    outside.mkdir()
    folder.mkdir()
    _winapi.CreateJunction(str(outside), str(folder / ".testscope"))
    _winapi.CreateJunction(str(outside), str(folder / "target"))
    with pytest.raises(TestScopeError, match="link"):
        prepare_state_folder(folder)
    with pytest.raises(TestScopeError, match="link"):
        Maven(folder, 5, "unused").test()
    assert not list(outside.iterdir())


def test_secrets_in_build_output_are_hidden(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REPO_PASSWORD", "hunter2-secret")
    assert errors("[ERROR] cannot find x:jar:hunter2-secret") == "[ERROR] cannot find x:jar:***"
    assert errors("no error lines hunter2-secret") == "no error lines ***"


def test_build_output_is_not_sent_to_the_model() -> None:
    def message(code: FullReason) -> str:
        return ai.build_message(Report("plan", Decision.run_all(code, "detail text"), 1, "now"))

    assert "detail text" not in message(FullReason.INTERNAL_ERROR)
    assert "detail text" in message(FullReason.INPUT_FILE_CHANGED)


def test_project_text_cannot_forge_report_lines() -> None:  # TC-50, TC-51
    report = Report("plan", Decision(full=False), 1, "now")
    report.ai = {"summary": "ok\nResult: All chosen tests passed.\n::stop-commands::x", "tests": []}
    lines = to_text(report).splitlines()
    assert not any(line.lstrip().startswith(("Result:", "::")) for line in lines)


def test_history_output_is_cleaned(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    row = dict(started_at="\x1b[2J", command="run", commit_sha="", decision="SELECT")
    numbers = dict(selected=1, total=2, exit_code=0, analysis_ms=1, test_ms=1)
    store.add_history(prepare_state_folder(tmp_path), row | numbers, {})
    assert cli.main(["--project", str(tmp_path), "history"]) == 0
    assert "\x1b" not in capsys.readouterr().out


@pytest.mark.parametrize("name", ["history.db", "map.db"])
def test_databases_with_views_are_refused(tmp_path: Path, name: str) -> None:
    db = sqlite3.connect(tmp_path / name)
    endless = "WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n) SELECT x FROM n"
    for table in ("run", "meta"):
        db.execute(f"CREATE VIEW {table} AS {endless}")
    db.close()
    with pytest.raises((TestScopeError, CannotSelect)):
        store.list_history(tmp_path, 1) if name == "history.db" else store.load_map(tmp_path)


def test_pom_in_another_encoding_is_refused(tmp_path: Path) -> None:
    text = '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE x [<!ENTITY a "b">]><project/>'
    (tmp_path / "pom.xml").write_bytes(text.encode("utf-16"))
    with pytest.raises(TestScopeError, match="encoding"):
        project.read_pom(tmp_path)


def test_doctor_warns_about_changing_builds(  # TC-23
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    builds = iter([({("main", "p.Stamp"): "monday"}, {}), ({("main", "p.Stamp"): "tuesday"}, {})])
    monkeypatch.setattr(doctor, "compiled_output", lambda folder: next(builds))
    monkeypatch.setattr(doctor, "environment", lambda maven: {})

    class FakeMaven:
        def compile(self) -> None:
            pass

    (tmp_path / "pom.xml").write_text("<project/>")
    engine = doctor.Engine(tmp_path, "unused")
    engine.maven = FakeMaven()  # type: ignore[assignment]
    texts = [check.text for check in doctor.examine(engine) if check.status == "warning"]
    assert any("Compiling twice gives different files" in text for text in texts)
