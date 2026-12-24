"""Turn benchmarks/results/*.json into the tables used in docs/EVALUATION.md."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

FOLDER = Path(__file__).parents[1] / "benchmarks" / "results"
FILES = ("shop-mutants", "commons-csv-mutants", "shop-structural")
ROWS = (
    ("Changes tried", "changes_tried"),
    ("Not judged (did not compile, hung or crashed)", "not_judged_no_compile_hang_or_crash"),
    ("Changes that broke at least one test", "changes_that_break_a_test"),
    ("Failing test classes in total", "failing_test_classes"),
    ("**Missed by TestScope**", "testscope_missed_test_classes"),
    ("Missed by the file-name rule", "file_name_rule_missed_test_classes"),
    ("Changes with a miss, file-name rule", "file_name_rule_changes_with_a_miss"),
    ("Full runs chosen by TestScope", "full_run_decisions"),
    ("Test classes skipped, all changes", "reduction_all_changes"),
    ("Test classes skipped, without full runs", "reduction_without_full_runs"),
    ("Precision (selected classes that failed)", "testscope_precision"),
)


def table() -> str:
    results: list[dict[str, Any]] = [
        json.loads((FOLDER / f"{name}.json").read_text(encoding="utf-8")) for name in FILES
    ]
    lines = ["| | Shop, planted bugs | Commons CSV, planted bugs | Shop, structural changes |"]
    lines.append("|---|---|---|---|")
    for label, key in ROWS:
        cells = []
        for result in results:
            value = result["summary"][key]
            cells.append(f"{value:.1%}" if isinstance(value, float) else str(value))
        lines.append(f"| {label} | {' | '.join(cells)} |")
    return "\n".join(lines)


if __name__ == "__main__":
    print(table())
