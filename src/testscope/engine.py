"""Connect the modules in order. Decisions live in selector.py, not here."""

from __future__ import annotations

import time
import xml.etree.ElementTree as ET
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from testscope import config as config_module
from testscope import coverage, explainer, project, recorder, store
from testscope.build_maven import Maven
from testscope.explainer import ChangeView
from testscope.fingerprint import input_files, source_files, take_snapshot
from testscope.git_repo import Git
from testscope.model import (
    Baseline,
    BuildFailed,
    CannotSelect,
    Decision,
    ExitCode,
    FullReason,
    Snapshot,
    TestScopeError,
)
from testscope.runner import Outcome, execute
from testscope.selector import select
from testscope.state import prepare_state_folder


@dataclass
class Report:
    """Everything one plan or run found out. The reporter turns it into text or JSON."""

    command: str
    decision: Decision
    total: int | None  # recorded test classes, if a map was readable
    started_at: str
    commit_sha: str = ""
    analysis_seconds: float = 0.0
    test_seconds: float = 0.0
    view: ChangeView = field(default_factory=ChangeView)
    warnings: list[str] = field(default_factory=list)
    outcome: Outcome | None = None
    uncovered: dict[str, list[int]] | None = None
    ai: dict[str, Any] | None = None
    history_id: int | None = None

    @property
    def exit_code(self) -> ExitCode:
        return self.outcome.exit_code if self.outcome else ExitCode.OK


@dataclass(frozen=True)
class Analysis:
    decision: Decision
    baseline: Baseline | None = None
    snapshot: Snapshot | None = None


class Engine:
    def __init__(self, folder: Path, maven_program: str | None = None) -> None:
        self.project = folder.resolve()
        self.pom: ET.Element = project.read_pom(self.project)
        self.config = config_module.load(self.project)
        self.git = Git(self.project)
        self.maven = Maven(self.project, self.config.timeout_seconds, maven_program)
        self.state = prepare_state_folder(self.project)

    def record(self, progress: recorder.Progress) -> recorder.Recording:
        project.check_supported(self.project, self.pom)
        result = recorder.record(
            self.project, self.state, self.maven, self.git, self.config, progress
        )
        store.save_map(self.state, result.baseline)
        return result

    def analyse(self, run_all: bool = False) -> Analysis:
        """Decide what to run. Any doubt becomes "run everything", never an exception,
        except when the project does not compile."""
        baseline = snapshot = None
        try:
            if run_all:
                raise CannotSelect(FullReason.USER_FORCED, "--all was used")
            project.check_supported(self.project, self.pom)
            baseline = store.load_map(self.state)
            snapshot = take_snapshot(self.project, self.maven, self.git, self.config)
            decision = select(
                baseline,
                snapshot,
                always_run=self.config.always_run,
                default_test_names=project.uses_default_test_names(self.pom),
            )
        except CannotSelect as error:
            decision = Decision.run_all(error.code, error.detail)
        except BuildFailed:
            raise
        except Exception as error:
            detail = f"{type(error).__name__}: {error}"
            decision = Decision.run_all(FullReason.INTERNAL_ERROR, detail)
        return Analysis(decision, baseline, snapshot)

    def plan(self) -> Report:
        started, clock = _now(), time.monotonic()
        analysis = self.analyse()
        report = self._report("plan", analysis, started)
        report.analysis_seconds = time.monotonic() - clock
        return report

    def run(self, *, run_all: bool = False, with_coverage: bool = False) -> Report:
        started, clock = _now(), time.monotonic()
        sources = source_files(self.project)
        analysis = self.analyse(run_all)
        report = self._report("run", analysis, started)
        report.analysis_seconds = time.monotonic() - clock

        env = self._coverage_environment(analysis, report) if with_coverage else None
        compiled = analysis.snapshot is not None
        outcome = execute(analysis.decision, self.maven, compiled=compiled, env=env)
        if outcome.exit_code == ExitCode.OK and source_files(self.project) != sources:
            message = "Java files changed during the run, so the result is not reliable."
            outcome = replace(outcome, exit_code=ExitCode.TOOL_ERROR, message=message)
        report.outcome, report.decision = outcome, outcome.decision
        self._warn_about_changed_inputs(analysis, report)
        report.test_seconds = outcome.seconds
        if env and outcome.run:
            self._read_coverage(analysis, report)
        return report

    def _warn_about_changed_inputs(self, analysis: Analysis, report: Report) -> None:
        """Files can be written by the tests themselves, so this is a warning, not an error.
        If someone edited them, the next run sees the difference from the map and runs all."""
        if analysis.snapshot is None:
            return
        try:
            now = input_files(self.project, self.git, self.config)
        except TestScopeError as error:
            report.warnings.append(f"Input files could not be checked after the run: {error}")
            return
        before = analysis.snapshot.inputs
        changed = [k for k in now if before.get(k) != now[k]]
        changed += [k for k in before if k not in now and not k.startswith(("target/", "parent:"))]
        if changed:
            report.warnings.append(
                f"These files changed during the run, so its result may not cover them: "
                f"{', '.join(sorted(changed)[:5])}"
            )

    def _report(self, command: str, analysis: Analysis, started: str) -> Report:
        baseline = analysis.baseline
        total = len(baseline.records) if baseline else None
        report = Report(command, analysis.decision, total, started)
        try:
            report.commit_sha = self.git.head()
            if baseline and analysis.snapshot:
                report.view = explainer.describe_changes(
                    self.project, self.git, baseline, analysis.decision
                )
        except Exception as error:  # readable details are never worth losing the result for
            report.warnings.append(f"Change details are not available: {error}")
        if baseline:
            known = {name for origin, name in baseline.snapshot.classes if origin == "test"}
            unknown = self.config.always_run - known - analysis.decision.tests.keys()
            report.warnings += [
                f"always_run names {name}, which is not a recorded test class"
                for name in sorted(unknown)
            ]
        return report

    def _coverage_environment(self, analysis: Analysis, report: Report) -> Mapping[str, str] | None:
        if not analysis.snapshot or not (analysis.decision.full or analysis.decision.tests):
            report.warnings.append(
                "Coverage was not measured: it needs a usable recording and at least one test "
                "to run, and it does not work with --all"
            )
            return None
        try:
            return coverage.prepare(self.project, self.maven, self.pom, analysis.snapshot)
        except (TestScopeError, OSError) as error:
            report.warnings.append(f"Coverage is not available: {error}")
            return None

    def _read_coverage(self, analysis: Analysis, report: Report) -> None:
        try:
            if analysis.baseline:
                report.uncovered = coverage.uncovered_lines(
                    self.project, self.maven, self.git, analysis.baseline
                )
        except (TestScopeError, OSError, ValueError) as error:
            report.warnings.append(f"Coverage is not available: {error}")


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")
