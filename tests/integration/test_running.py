"""The run command with real Maven: exit codes, fallbacks and reports."""

from __future__ import annotations

import json
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from benchmarks.scenarios import MAIN, TEST, replace, write
from tests.conftest import commit_all, git, new_shop, report_of, testscope
from testscope.engine import Engine
from testscope.lock import project_lock
from testscope.model import ExitCode

pytestmark = pytest.mark.integration
break_discount = replace(f"{MAIN}/pricing/Discount.java", "return cents - cents", "return cents")


def codes(report: dict) -> list[str]:
    return [reason["code"] for reason in report["full_reasons"]]


def test_failing_selected_test(shop: Path) -> None:  # TC-40
    replace(f"{MAIN}/pricing/Discount.java", "cents - cents", "cents + cents")(shop)
    done = testscope(shop, "run")
    assert done.returncode == 1
    assert "run 2 of 12 recorded test classes" in done.stdout
    assert "FAILED com.shop.pricing.DiscountTest: reducesThePrice" in done.stdout
    assert "Discount (changed: Discount.apply)" in done.stdout


def test_passing_change_and_history(shop: Path) -> None:
    replace(f"{MAIN}/catalog/Category.java", "Math.max(deepest,", "Math.max( deepest + 0,")(shop)
    code, report = report_of(shop, "run")
    assert code == 0
    ran = [item["name"] for item in report["result"]["test_classes"]]
    assert ran == ["com.shop.catalog.CategoryTest"]
    listed = testscope(shop, "history").stdout
    assert "SELECT" in listed and "1/12" in listed
    assert json.loads(testscope(shop, "history", "--show", "1").stdout) == report


def test_no_affected_test_is_explained(shop: Path) -> None:  # TC-01
    done = testscope(shop, "run")
    assert done.returncode == 0
    assert "No recorded test is affected, so none was run." in done.stdout


def test_all_option(shop: Path) -> None:  # TC-60
    code, report = report_of(shop, "run", "--all")
    assert (code, codes(report)) == (0, ["R12"])
    assert len(report["result"]["test_classes"]) == 12


def test_no_map_runs_everything(shop: Path) -> None:  # TC-36
    (shop / ".testscope" / "map.db").unlink()
    code, report = report_of(shop, "run")
    assert (code, codes(report)) == (0, ["R01"])
    assert len(report["result"]["test_classes"]) == 12


def test_damaged_map(shop: Path) -> None:  # TC-38
    path = shop / ".testscope" / "map.db"
    path.write_bytes(path.read_bytes()[:5000])
    _, report = report_of(shop, "plan")
    assert codes(report) == ["R02"]


def test_map_committed_to_the_repository_is_refused(shop: Path) -> None:  # TC-52
    git(shop, "add", "-f", ".testscope/map.db")
    _, report = report_of(shop, "plan")
    assert codes(report) == ["R02"]


def test_compile_error(shop: Path) -> None:  # TC-42
    replace(f"{MAIN}/order/Order.java", "return this;", "return thsi;")(shop)
    for command in ("plan", "run"):
        done = testscope(shop, command)
        assert done.returncode == 2
        assert "does not compile" in done.stderr
        assert "Order.java" in done.stderr


def test_compile_error_without_map(shop: Path) -> None:
    (shop / ".testscope" / "map.db").unlink()
    replace(f"{MAIN}/order/Order.java", "return this;", "return thsi;")(shop)
    assert testscope(shop, "run").returncode == 2


def test_hanging_test_is_stopped(shop: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # TC-39
    replace(f"{MAIN}/catalog/Category.java", "int deepest = 0;", "int deepest = 0; while (true) {}")
    replace(
        f"{TEST}/catalog/CategoryTest.java",
        "Category root =",
        "while (System.nanoTime() != 0) { Thread.onSpinWait(); }\n        Category root =",
    )(shop)
    engine = Engine(shop)
    original = engine.maven.test

    def limited(*args: object, **kwargs: object) -> object:
        engine.maven.timeout = 12
        return original(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(engine.maven, "test", limited)
    report = engine.run()
    assert report.exit_code == ExitCode.TESTS_FAILED
    assert "time limit" in report.outcome.message
    # The test JVM must be gone too, or it would keep files open on Windows.
    shutil.rmtree(shop / "target")


def test_selected_class_without_tests_falls_back(shop: Path) -> None:  # TC-41
    text = "package com.shop.order;\n\nabstract class RefundTest {\n}\n"
    write(f"{TEST}/order/RefundTest.java", text)(shop)
    code, report = report_of(shop, "run")
    assert (code, codes(report)) == (0, ["R14"])
    assert len(report["result"]["test_classes"]) == 12


def test_two_runs_at_once(shop: Path) -> None:  # TC-43
    with project_lock(shop / ".testscope"):
        done = testscope(shop, "plan")
    assert done.returncode == 3
    assert "Another TestScope run" in done.stderr
    assert testscope(shop, "plan").returncode == 0


def test_stale_map_accumulates_changes(shop: Path) -> None:  # TC-35
    replace(f"{MAIN}/pricing/Discount.java", "cents - cents", "cents + cents")(shop)
    commit_all(shop)
    replace(f"{MAIN}/tool/LegacyExport.java", "legacy", "old")(shop)
    commit_all(shop)
    write("README.md", "third commit\n")(shop)
    commit_all(shop)
    _, report = report_of(shop, "plan")
    assert {t["name"].rsplit(".", 1)[-1] for t in report["tests"]} == {
        "DiscountTest",
        "InvoiceTest",
    }


def test_rewritten_history_changes_nothing(shop: Path) -> None:  # TC-47
    replace(f"{MAIN}/pricing/Discount.java", "cents - cents", "cents + cents")(shop)
    shutil.rmtree(shop / ".git", onexc=_force)
    git(shop, "init", "-q", "-b", "main")
    commit_all(shop, "unrelated history")
    _, report = report_of(shop, "plan")
    assert report["decision"] == "SELECT"
    assert len(report["tests"]) == 2
    assert report["changed_files"] is None  # only the readable details are lost


def test_without_git(shop: Path) -> None:  # TC-47
    shutil.rmtree(shop / ".git", onexc=_force)
    code, report = report_of(shop, "plan")
    assert (code, codes(report)) == (0, ["R11"])


def _force(function: object, path: str, error: BaseException) -> None:
    Path(path).chmod(0o700)
    Path(path).unlink()


def test_multi_module_project(shop: Path) -> None:  # TC-45
    replace("pom.xml", "<properties>", "<modules/>\n  <properties>")(shop)
    _, report = report_of(shop, "plan")
    assert codes(report) == ["R09"]
    assert testscope(shop, "record").returncode == 3


def test_ignored_file_listed_as_extra_input(shop: Path) -> None:  # TC-59
    """Without the setting, a file ignored by Git is invisible. That is a known limit."""
    write(".gitignore", "target/\n.testscope/\nlocal.env\n")(shop)
    write("local.env", "a=1\n")(shop)
    _, report = report_of(shop, "plan")
    assert report["decision"] == "SELECT"
    write("testscope.toml", 'extra_inputs = ["local.env"]\n')(shop)
    _, report = report_of(shop, "plan")
    assert codes(report) == ["R06"]
    assert "extra:local.env" in report["full_reasons"][0]["detail"]


def test_edit_during_the_run_is_not_a_pass(shop: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    replace(f"{MAIN}/catalog/Category.java", "deepest + 1", "1 + deepest")(shop)
    engine = Engine(shop)
    original = engine.maven.test

    def edit_then_test(*args: object, **kwargs: object) -> object:
        result = original(*args, **kwargs)  # type: ignore[arg-type]
        replace(f"{MAIN}/tool/LegacyExport.java", "legacy", "x")(shop)
        return result

    monkeypatch.setattr(engine.maven, "test", edit_then_test)
    assert engine.run().exit_code == ExitCode.TOOL_ERROR


def test_input_edited_during_the_run_is_reported(
    shop: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    replace(f"{MAIN}/catalog/Category.java", "deepest + 1", "1 + deepest")(shop)
    engine = Engine(shop)
    original = engine.maven.test

    def edit_then_test(*args: object, **kwargs: object) -> object:
        result = original(*args, **kwargs)  # type: ignore[arg-type]
        write("config/app.yml", "late: 1\n")(shop)
        return result

    monkeypatch.setattr(engine.maven, "test", edit_then_test)
    assert any("config/app.yml" in warning for warning in engine.run().warnings)


def test_failing_test_that_prints_a_compiler_message(shop: Path) -> None:
    text = 'System.out.println("[ERROR] COMPILATION ERROR : maven-compiler-plugin");'
    replace(
        f"{TEST}/pricing/DiscountTest.java", "assertEquals(900", f"{text}\n        assertEquals(1"
    )(shop)
    assert testscope(shop, "run").returncode == 1


UNRECORDED = """import org.junit.jupiter.api.*;

{tag}
class LateTest {{
    {test}
    void fails() {{ throw new AssertionError(); }}
}}
"""


def test_test_that_was_inactive_while_recording(tmp_path: Path) -> None:
    """Found in review: such a class was in no record and not new, so it was never selected."""
    project = new_shop(tmp_path / "shop")
    for file in (project / "src/test/java").rglob("*Test.java"):
        if file.stem != "CategoryTest":
            file.unlink()
    late = project / "src/test/java/LateTest.java"
    late.write_text(UNRECORDED.format(tag="", test=""))
    assert testscope(project, "record").returncode == 0
    assert report_of(project, "plan")[1]["tests"] == []
    late.write_text(UNRECORDED.format(tag="", test="@Test"))
    code, report = report_of(project, "run")
    assert (code, [t["name"] for t in report["tests"]]) == (1, ["LateTest"])


def test_coverage_lists_missed_lines(shop: Path) -> None:
    replace(
        f"{MAIN}/catalog/Category.java",
        "        int deepest = 0;",
        "        if (children.size() > 99) {\n            return -1;\n        }\n"
        "        int deepest = 0;",
    )(shop)
    code, report = report_of(shop, "run", "--coverage")
    assert code == 0
    assert report["warnings"] == []
    lines = report["possibly_uncovered_lines"]["src/main/java/com/shop/catalog/Category.java"]
    source = (shop / f"{MAIN}/catalog/Category.java").read_text().splitlines()
    assert [source[number - 1].strip() for number in lines] == ["return -1;"]


def test_doctor(shop: Path) -> None:
    done = testscope(shop, "doctor")
    assert done.returncode == 0
    assert "[ok] Compiling twice gives identical files" in done.stdout
    assert "[ok] A valid recording exists" in done.stdout


def test_ai_preview_sends_nothing_and_changes_nothing(shop: Path) -> None:
    replace(f"{MAIN}/pricing/Discount.java", "cents - cents", "cents + cents")(shop)
    plain = report_of(shop, "plan")[1]
    done = testscope(shop, "plan", "--ai-preview", "--json", "-")
    assert "Nothing was sent" in done.stderr
    assert "return cents + cents" not in done.stderr  # code only with --ai-include-diff
    shown = testscope(shop, "plan", "--ai-preview", "--ai-include-diff")
    assert "return cents + cents" in shown.stderr
    assert json.loads(done.stdout)["tests"] == plain["tests"]


def test_history_is_a_valid_database(shop: Path) -> None:
    testscope(shop, "plan")
    with sqlite3.connect(shop / ".testscope" / "history.db") as db:
        assert db.execute("SELECT command, decision FROM run").fetchall() == [("plan", "SELECT")]


def test_missing_maven(shop: Path, tmp_path: Path) -> None:
    done = subprocess.run(
        [sys.executable, "-m", "testscope", "--project", str(shop), "run"],
        env={
            "PYTHONPATH": str(Path("src").resolve()),
            "PATH": str(tmp_path),
            "SYSTEMROOT": _root(),
        },
        capture_output=True,
        text=True,
    )
    assert done.returncode == 3
    assert "'mvn' was not found" in done.stderr


def _root() -> str:
    import os

    return os.environ.get("SYSTEMROOT", "")
