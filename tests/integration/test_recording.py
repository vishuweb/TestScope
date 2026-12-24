"""Recording with real Maven: is the map right, complete, and safe against interruption?"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tests.conftest import git, new_shop, testscope
from testscope import recorder, store
from testscope.engine import Engine
from testscope.model import TestScopeError

pytestmark = pytest.mark.integration

# Written by hand from the Java source, not copied from the tool's output.
TRUTH = {
    "catalog.CategoryTest": {"catalog.Category"},
    "catalog.ProductFileTest": set(),
    "catalog.SkuParserTest": {"catalog.SkuParser"},
    "order.InvoiceTest": {
        "order.Invoice",
        "order.Order",
        "order.OrderLine",
        "order.Shipping",
        "pricing.Discount",
        "pricing.TaxTable",
    },
    "order.OrderTest": {"order.Order", "order.OrderLine"},
    "order.ShippingTest": {"order.Shipping"},
    "payment.CardPaymentTest": {
        "payment.CardPayment",
        "payment.BasePayment",
        "payment.PaymentMethod",
    },
    "payment.CashPaymentTest": {
        "payment.CashPayment",
        "payment.BasePayment",
        "payment.PaymentMethod",
    },
    "plugin.ExporterLoaderTest": {
        "plugin.ExporterLoader",
        "plugin.CsvExporter",
        "plugin.Exporter",
    },
    "pricing.DiscountTest": {"pricing.Discount"},
    "pricing.TaxTableTest": {"pricing.TaxTable"},
    "tool.ReportToolTest": {"tool.ReportTool", "tool.ReportFormat"},
}


def test_map_matches_hand_written_truth(recorded_shop: Path) -> None:  # also TC-56
    baseline = store.load_map(recorded_shop / ".testscope")
    found = {
        record.name.removeprefix("com.shop."): {
            name.removeprefix("com.shop.") for origin, name in record.loads if origin == "main"
        }
        for record in baseline.records
    }
    assert found == TRUTH
    assert all(record.stable and record.passed for record in baseline.records)
    assert sum(record.tests_run for record in baseline.records) == 19  # TC-57


def test_test_side_dependencies_are_recorded(recorded_shop: Path) -> None:
    records = {r.name: r for r in store.load_map(recorded_shop / ".testscope").records}
    loads = records["com.shop.order.OrderTest"].loads
    assert ("test", "com.shop.support.OrderFixture") in loads
    assert ("test", "com.shop.order.OrderTest$WhenEmpty") in loads


def test_state_folder_is_invisible_to_git(recorded_shop: Path) -> None:
    assert git(recorded_shop, "status", "--porcelain") == ""


def test_interrupted_recording_keeps_the_old_map(shop: Path) -> None:  # TC-37
    before = (shop / ".testscope" / "map.db").read_bytes()

    def stop(message: str) -> None:
        if message.startswith("[2/"):
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        Engine(shop).record(stop)
    assert (shop / ".testscope" / "map.db").read_bytes() == before
    assert not list((shop / ".testscope").glob("logs*"))


def test_missing_load_log_stops_recording(  # TC-37
    shop: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(recorder, "logging_environment", lambda folder: {})
    with pytest.raises(TestScopeError, match="missing or incomplete"):
        Engine(shop).record(lambda message: None)


def test_edit_while_recording_is_noticed(  # the map would describe code that no longer exists
    shop: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("catalog", "order", "payment", "plugin", "pricing"):
        for file in (shop / "src/test/java/com/shop" / name).glob("*.java"):
            if file.stem != "CategoryTest":
                file.unlink()
    (shop / "src/test/java/com/shop/tool/ReportToolTest.java").unlink()

    def edit(message: str) -> None:
        if message.startswith("[1/"):
            file = shop / "src/main/java/com/shop/catalog/Category.java"
            file.write_text(file.read_text() + "// edited\n")

    with pytest.raises(TestScopeError, match="changed while recording"):
        Engine(shop).record(edit)


UNSTABLE = {
    "FailingTest": "@Test void fails() { throw new AssertionError(); }",
    "FirstTest": "static boolean ready; @Test void prepares() { ready = true; }",
    # Passes only if FirstTest ran earlier in the same JVM.
    "SecondTest": (
        "@Test void needsFirst() { org.junit.jupiter.api.Assertions.assertTrue(FirstTest.ready); }"
    ),
}


def test_unstable_tests_always_run(tmp_path: Path) -> None:  # TC-32 and part of TC-54
    project = new_shop(tmp_path / "shop")
    tests = project / "src/test/java"
    for file in tests.rglob("*.java"):
        file.unlink()
    for name, body in UNSTABLE.items():
        text = f"import org.junit.jupiter.api.Test;\nclass {name} {{ {body} }}\n"
        (tests / f"{name}.java").write_text(text)
    pom = project / "pom.xml"
    order = "<runOrder>alphabetical</runOrder><argLine>"
    pom.write_text(pom.read_text(encoding="utf-8").replace("<argLine>", order), encoding="utf-8")

    done = testscope(project, "record")
    assert done.returncode == 0, done.stderr
    assert "FailingTest failed while recording" in done.stdout
    assert "SecondTest passes with the other tests but fails alone" in done.stdout
    stable = {r.name: r.stable for r in store.load_map(project / ".testscope").records}
    assert stable == {"FailingTest": False, "FirstTest": True, "SecondTest": False}

    done = testscope(project, "run")
    assert done.returncode == 1
    assert "FailingTest" in done.stdout


def test_log_is_not_rotated(tmp_path: Path) -> None:  # TC-55
    """Force a tiny size limit: with filecount=0 the JVM must still keep every line."""
    java = Path(_java_home()) / "bin" / "java"
    option = recorder.logging_environment(tmp_path)["JAVA_TOOL_OPTIONS"].strip("'")
    subprocess.run([java, f"{option},filesize=10k", "--version"], check=True, capture_output=True)
    (log,) = tmp_path.iterdir()
    text = log.read_text()
    assert len(text) > 20_000
    assert text.startswith("java.lang.Object source:")


def _java_home() -> str:
    maven = "mvn.cmd" if __import__("os").name == "nt" else "mvn"
    path = __import__("shutil").which(maven)
    text = subprocess.run([path, "--version"], capture_output=True, text=True, check=True).stdout
    line = next(line for line in text.splitlines() if "runtime:" in line)
    return line.split("runtime:")[1].strip()
