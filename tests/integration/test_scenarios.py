"""Each structural scenario, end to end with real Maven: is the decision the expected one?"""

from __future__ import annotations

from pathlib import Path

import pytest

from benchmarks.scenarios import SCENARIOS, Scenario
from tests.conftest import report_of

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda s: s.id)
def test_decision(shop: Path, scenario: Scenario) -> None:
    scenario.edit(shop)
    code, report = report_of(shop, "plan")
    assert code == 0
    assert tuple(r["code"] for r in report["full_reasons"]) == scenario.codes
    assert report["decision"] == ("FULL" if scenario.codes else "SELECT")
    selected = tuple(sorted(t["name"].rsplit(".", 1)[-1] for t in report["tests"]))
    assert selected == tuple(sorted(scenario.tests))
    assert tuple(report["never_loaded"]) == scenario.never_loaded
