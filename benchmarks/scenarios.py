"""Structural changes to the sample shop, one per edge case.

The integration tests check the decision for each one. The benchmark (set B) then runs all
tests and checks that every test that breaks was selected.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

MAIN = "src/main/java/com/shop"
TEST = "src/test/java/com/shop"


@dataclass(frozen=True)
class Scenario:
    case: str
    title: str
    edit: Callable[[Path], None]
    codes: tuple[str, ...] = ()  # expected fallback codes; empty means SELECT
    tests: tuple[str, ...] = ()  # expected selected tests, by simple name
    never_loaded: tuple[str, ...] = ()
    breaks: bool = False  # True if at least one existing test must fail afterwards

    @property
    def id(self) -> str:
        return f"{self.case}-{self.title.replace(' ', '-')}"


def replace(path: str, old: str, new: str) -> Callable[[Path], None]:
    def edit(project: Path) -> None:
        file = project / path
        text = file.read_text(encoding="utf-8")
        assert old in text, f"{old!r} not found in {path}"
        file.write_text(text.replace(old, new), encoding="utf-8", newline="\n")

    return edit


def write(path: str, text: str) -> Callable[[Path], None]:
    def edit(project: Path) -> None:
        file = project / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8", newline="\n")

    return edit


def delete(path: str) -> Callable[[Path], None]:
    return lambda project: (project / path).unlink()


def move(old: str, new: str) -> Callable[[Path], None]:
    def edit(project: Path) -> None:
        (project / new).parent.mkdir(parents=True, exist_ok=True)
        shutil.move(project / old, project / new)

    return edit


def together(*edits: Callable[[Path], None]) -> Callable[[Path], None]:
    def edit(project: Path) -> None:
        for one in edits:
            one(project)

    return edit


def _rename_discount(project: Path) -> None:
    move(f"{MAIN}/pricing/Discount.java", f"{MAIN}/pricing/Rebate.java")(project)
    for file in (project / "src").rglob("*.java"):
        text = file.read_text(encoding="utf-8")
        changed = text.replace("Discount(", "Rebate(").replace(
            "Discount discount", "Rebate discount"
        )
        changed = changed.replace("class Discount ", "class Rebate ")
        changed = changed.replace("pricing.Discount;", "pricing.Rebate;")
        if changed != text:
            file.write_text(changed, encoding="utf-8", newline="\n")


NEW_TEST = """package com.shop.order;

import org.junit.jupiter.api.Test;

class {name} {{
    @Test
    void works() {{
    }}
}}
"""
JSON_EXPORTER = """package com.shop.plugin;

public class JsonExporter implements Exporter {
    @Override
    public String export(int cents) {
        return "{" + cents + "}";
    }
}
"""

SCENARIOS = [
    Scenario("TC-01", "nothing changed", lambda project: None),
    Scenario("TC-02", "readme changed", write("README.md", "new text\n")),
    Scenario(
        "TC-02",
        "markdown test data added",
        write("src/test/resources/note.md", "data\n"),
        codes=("R06",),
    ),
    Scenario(
        "TC-03",
        "two unrelated classes",
        together(
            replace(f"{MAIN}/catalog/Category.java", "deepest + 1", "deepest + 2"),
            replace(f"{MAIN}/catalog/SkuParser.java", "+ 1)", "+ 2)"),
        ),
        tests=("CategoryTest", "SkuParserTest"),
        breaks=True,
    ),
    Scenario(
        "TC-04",
        "new production class",
        write(f"{MAIN}/order/Refund.java", "package com.shop.order;\n\nclass Refund {\n}\n"),
        codes=("R07",),
    ),
    Scenario(
        "TC-05",
        "new test class",
        write(f"{TEST}/order/RefundTest.java", NEW_TEST.format(name="RefundTest")),
        tests=("RefundTest",),
    ),
    Scenario(
        "TC-06",
        "new test with unusual name",
        write(f"{TEST}/order/RefundChecks.java", NEW_TEST.format(name="RefundChecks")),
        codes=("R08",),
    ),
    Scenario(
        "TC-07",
        "production class deleted",
        together(
            delete(f"{MAIN}/tool/ReportFormat.java"),
            replace(
                f"{MAIN}/tool/ReportTool.java",
                'ReportFormat.line(args.length == 0 ? "none" : args[0])',
                '"gone"',
            ),
        ),
        tests=("ReportToolTest",),
        breaks=True,
    ),
    Scenario("TC-08", "test class deleted", delete(f"{TEST}/pricing/DiscountTest.java")),
    Scenario("TC-09", "class renamed", _rename_discount, codes=("R07",)),
    Scenario(
        "TC-10",
        "source moved with same output",
        move(f"{MAIN}/catalog/Category.java", "src/main/java/elsewhere/Category.java"),
    ),
    Scenario(
        "TC-11",
        "method body changed",
        replace(f"{MAIN}/pricing/Discount.java", "return cents - cents", "return cents + cents"),
        tests=("DiscountTest", "InvoiceTest"),
        breaks=True,
    ),
    Scenario(
        "TC-12",
        "method signature changed",
        replace(f"{MAIN}/order/Shipping.java", "fee(int subtotalCents)", "fee(long subtotalCents)"),
        tests=("InvoiceTest", "ShippingTest"),
    ),
    Scenario(
        "TC-13",
        "method extracted",
        replace(
            f"{MAIN}/order/Order.java",
            "        return lines.stream().mapToInt(OrderLine::total).sum();\n    }",
            "        return sum();\n    }\n\n    private int sum() {\n"
            "        return lines.stream().mapToInt(OrderLine::total).sum() + 1;\n    }",
        ),
        tests=("InvoiceTest", "OrderTest"),
        breaks=True,
    ),
    Scenario(
        "TC-14",
        "override added in subclass",
        replace(
            f"{MAIN}/payment/CashPayment.java",
            "extends BasePayment {\n",
            "extends BasePayment {\n    @Override\n    public int feeFor(int cents) {\n"
            "        return 0;\n    }\n",
        ),
        tests=("CashPaymentTest",),
        breaks=True,
    ),
    Scenario(
        "TC-15",
        "interface default method changed",
        replace(f"{MAIN}/payment/PaymentMethod.java", "cents + feeFor", "cents - feeFor"),
        tests=("CardPaymentTest", "CashPaymentTest"),
        breaks=True,
    ),
    Scenario(
        "TC-16",
        "implementation changed",
        replace(f"{MAIN}/payment/CardPayment.java", "* 2 / 100", "* 3 / 100"),
        tests=("CardPaymentTest",),
        breaks=True,
    ),
    Scenario(
        "TC-17",
        "recursive method changed",
        replace(f"{MAIN}/catalog/Category.java", "int deepest = 0", "int deepest = 1"),
        tests=("CategoryTest",),
        breaks=True,
    ),
    Scenario(
        "TC-18",
        "class used only by reflection",
        replace(f"{MAIN}/plugin/CsvExporter.java", '"total,"', '"sum,"'),
        tests=("ExporterLoaderTest",),
        breaks=True,
    ),
    Scenario(
        "TC-19",
        "class that reflection failed to find",
        write(f"{MAIN}/plugin/JsonExporter.java", JSON_EXPORTER),
        codes=("R07",),
        breaks=True,
    ),
    Scenario(
        "TC-21",
        "service file added",
        write("src/main/resources/META-INF/services/com.shop.plugin.Exporter", "x\n"),
        codes=("R06",),
    ),
    Scenario(
        "TC-24",
        "inlined constant changed",
        replace(f"{MAIN}/pricing/PriceRules.java", "FROM = 5000", "FROM = 6000"),
        tests=("InvoiceTest", "ShippingTest"),
        never_loaded=("com.shop.pricing.PriceRules",),
        breaks=True,
    ),
    Scenario(
        "TC-25",
        "comment shifts lines",
        replace(f"{MAIN}/pricing/Discount.java", "public class", "// a comment\npublic class"),
        tests=("DiscountTest", "InvoiceTest"),
    ),
    Scenario(
        "TC-26",
        "pom changed",
        replace("pom.xml", "-Xmx256m", "-Xmx300m"),
        codes=("R06",),
    ),
    Scenario(
        "TC-29",
        "test resource changed",
        write("src/test/resources/products.csv", "book,1000\n"),
        codes=("R06",),
        breaks=True,
    ),
    Scenario(
        "TC-29",
        "main resource changed",
        replace("src/main/resources/tax.properties", "standard=20", "standard=25"),
        codes=("R06",),
        breaks=True,
    ),
    Scenario(
        "TC-30",
        "shared test setup changed",
        replace(f"{TEST}/support/OrderFixture.java", "2, 1000", "3, 1000"),
        tests=("InvoiceTest", "OrderTest"),
        breaks=True,
    ),
    Scenario(
        "TC-31",
        "static setup used by two tests",
        replace(f"{MAIN}/pricing/TaxTable.java", "cents + cents", "cents - cents"),
        tests=("InvoiceTest", "TaxTableTest"),
        breaks=True,
    ),
    Scenario(
        "TC-34",
        "class used only in a child process",
        replace(f"{MAIN}/tool/ReportFormat.java", '"report:"', '"line:"'),
        tests=("ReportToolTest",),
        breaks=True,
    ),
    Scenario(
        "TC-48",
        "class without tests",
        replace(f"{MAIN}/tool/LegacyExport.java", '"legacy;"', '"old;"'),
        never_loaded=("com.shop.tool.LegacyExport",),
    ),
    Scenario(
        "TC-53",
        "annotated package description added",
        write(f"{MAIN}/order/package-info.java", "@Deprecated\npackage com.shop.order;\n"),
        codes=("R13", "R07"),
    ),
    Scenario(
        "TC-58",
        "new untracked config file",
        write("config/app.yml", "a: 1\n"),
        codes=("R06",),
    ),
    Scenario(
        "TC-62",
        "method that throws at once",
        replace(
            f"{MAIN}/catalog/SkuParser.java",
            "        return Integer",
            "        if (sku == null) {\n            return 0;\n        }\n        return Integer",
        ),
        tests=("SkuParserTest",),
        breaks=True,
    ),
]
