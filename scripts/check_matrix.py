"""List which automated tests cover each case of the edge-case matrix.

Exits with 1 if a case has no test and no stated reason.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).parents[1]
MATRIX = ROOT / "docs" / "TESTSCOPE_EDGE_CASE_TEST_MATRIX.md"
SOURCES = [*sorted((ROOT / "tests").rglob("test_*.py")), ROOT / "benchmarks" / "scenarios.py"]
NOT_TESTED = {
    "TC-63": "belongs to the fast recording mode, which is not built",
}


def main() -> int:
    cases = sorted(set(re.findall(r"^\| (TC-\d\d) \|", MATRIX.read_text(encoding="utf-8"), re.M)))
    found: dict[str, set[str]] = {case: set() for case in cases}
    for file in SOURCES:
        for case in re.findall(r"TC-\d\d", file.read_text(encoding="utf-8")):
            found.setdefault(case, set()).add(file.name)
    missing = []
    for case in cases:
        where = ", ".join(sorted(found[case])) or NOT_TESTED.get(case, "")
        print(f"{case}  {where or 'NOT COVERED'}")
        if not where:
            missing.append(case)
    unknown = sorted(found.keys() - set(cases))
    print(f"\n{len(cases)} cases, {len(missing)} not covered, {len(unknown)} unknown ids {unknown}")
    return 1 if missing or unknown else 0


if __name__ == "__main__":
    sys.exit(main())
