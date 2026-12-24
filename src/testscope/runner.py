"""Run what was decided, and check that it really ran."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace

from testscope.build_maven import Maven, TestRun, errors
from testscope.model import Decision, ExitCode, Fallback, FullReason, PickReason


@dataclass(frozen=True)
class Outcome:
    decision: Decision  # differs from the original only after fallback R14
    exit_code: ExitCode
    message: str
    run: TestRun | None = None
    seconds: float = 0.0


def execute(
    decision: Decision, maven: Maven, *, compiled: bool, env: Mapping[str, str] | None = None
) -> Outcome:
    if decision.full:
        return _run_all(decision, maven, compiled, env, 0.0)
    if not decision.tests:
        return Outcome(decision, ExitCode.OK, "No recorded test is affected, so none was run.")

    run = maven.test(decision.tests, env=env)
    # A class that had no tests before may still have none. Every other class must report.
    expected = {
        name
        for name, picks in decision.tests.items()
        if any(pick.reason != PickReason.NO_RESULT_BEFORE for pick in picks)
    }
    missing = sorted(expected - run.results.keys())
    finished = run.process.code == 0 and not run.process.timed_out and not run.failed
    if finished and missing:
        # Maven can succeed without running a class we asked for. Never call that a pass.
        detail = f"Selected but did not run: {', '.join(missing[:5])}"
        fallback = Fallback(FullReason.SELECTED_RUN_INCOMPLETE, detail)
        everything = replace(decision, full=True, reasons=(fallback,))
        return _run_all(everything, maven, True, env, run.process.seconds)
    if finished and not run.results:
        message = "The selected classes contain no active tests."
        return Outcome(decision, ExitCode.OK, message, run, run.process.seconds)
    code, message = _judge(run)
    return Outcome(decision, code, message, run, run.process.seconds)


def _run_all(
    decision: Decision,
    maven: Maven,
    compiled: bool,
    env: Mapping[str, str] | None,
    already: float,
) -> Outcome:
    run = maven.test(clean=not compiled, env=env)
    code, message = _judge(run)
    return Outcome(decision, code, message, run, already + run.process.seconds)


def _judge(run: TestRun) -> tuple[ExitCode, str]:
    if run.process.timed_out:
        return ExitCode.TESTS_FAILED, "The tests exceeded the time limit and were stopped."
    if run.failed:
        return ExitCode.TESTS_FAILED, "Some tests failed."
    if run.crashed:
        return ExitCode.TESTS_FAILED, "The test JVM ended unexpectedly."
    if run.process.code != 0:
        return ExitCode.TOOL_ERROR, f"Maven failed:\n{errors(run.process.output)}"
    if not run.results:
        # Nothing selected would have been handled earlier, so an empty result is suspicious.
        return ExitCode.TOOL_ERROR, "Maven succeeded but no test reports were found."
    return ExitCode.OK, "All chosen tests passed."
