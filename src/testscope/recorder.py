"""Record which project classes each test class loads.

Every test class runs alone in a fresh JVM. That is slow, but every class in the log then
belongs to that test: static setup runs again each time, and child Java processes are included.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from testscope import loadlog
from testscope.build_maven import ClassResult, Maven, TestRun, errors
from testscope.config import Config
from testscope.fingerprint import compiled_output, input_files, source_files, take_snapshot
from testscope.git_repo import Git
from testscope.model import Baseline, ClassKey, Snapshot, TestRecord, TestScopeError

Progress = Callable[[str], None]


@dataclass(frozen=True)
class Recording:
    baseline: Baseline
    warnings: tuple[str, ...]


def logging_environment(folder: Path) -> dict[str, str]:
    """Ask every JVM started from now on to log the classes it loads.

    An environment variable is used because it reaches the test JVM whatever the project's own
    argLine says, and because child processes inherit it. In the file name, %p is the process id
    and %t the start time. filecount=0 stops the JVM from discarding early lines.
    """
    path = f"{folder.as_posix()}/%p-%t.log"
    option = f"-Xlog:class+load=info:file={path}:none:filecount=0"
    return {"JAVA_TOOL_OPTIONS": add_jvm_option(option)}


def add_jvm_option(option: str) -> str:
    quote = '"' if "'" in option else "'"
    if quote in option:
        raise TestScopeError(f"The project path cannot be passed to Java: {option}")
    existing = os.environ.get("JAVA_TOOL_OPTIONS", "")
    return f"{existing} {quote}{option}{quote}".strip()


def record(
    project: Path, state: Path, maven: Maven, git: Git, config: Config, progress: Progress
) -> Recording:
    """Build a complete map in memory, or raise. The caller stores it."""
    commit, dirty = git.head(), git.has_uncommitted_changes()
    sources = source_files(project)
    progress("Compiling")
    snapshot = take_snapshot(project, maven, git, config)
    progress("Running all tests once")
    everything = maven.test()
    _check_complete(everything, "The full test run")
    if not everything.results:
        raise TestScopeError(
            "The full test run produced no reports in target/surefire-reports, "
            "so there is nothing to record"
        )

    for old in state.glob("logs-*"):  # left behind by an interrupted recording
        shutil.rmtree(old, ignore_errors=True)
    logs = Path(tempfile.mkdtemp(prefix="logs-", dir=state))
    records = []
    try:
        for number, name in enumerate(sorted(everything.results), 1):
            progress(f"[{number}/{len(everything.results)}] {name}")
            folder = logs / str(number)
            folder.mkdir(parents=True)
            records.append(_record_one(name, everything.results[name], folder, maven, snapshot))
    finally:
        shutil.rmtree(logs, ignore_errors=True)

    if source_files(project) != sources:
        raise TestScopeError("Java files changed while recording. Run 'testscope record' again.")
    warnings = _warnings(records, everything)
    warnings += _side_effects(project, git, config, snapshot)
    created = datetime.now(UTC).isoformat(timespec="seconds")
    baseline = Baseline(snapshot, tuple(records), created, commit, dirty)
    return Recording(baseline, tuple(warnings))


def _record_one(
    name: str, expected: ClassResult, folder: Path, maven: Maven, snapshot: Snapshot
) -> TestRecord:
    own_key: ClassKey = ("test", name)
    if own_key not in snapshot.classes:
        raise TestScopeError(
            f"The test report names {name!r}, which is not a compiled test class. "
            "Custom report names are not supported."
        )
    run = maven.test([name], env=logging_environment(folder))
    _check_complete(run, name)
    result = run.results.get(name)
    if result is None:
        raise TestScopeError(f"{name} did not run on its own")

    names, scans = loadlog.read_folder(folder, {name for _, name in snapshot.classes})
    loads = frozenset(key for key in snapshot.classes if key[1] in names)
    if own_key not in loads:
        raise TestScopeError(f"The class-loading log for {name} is missing or incomplete")

    passed = not (result.failed or expected.failed)
    # A failing class may stop early, so its count can differ. It is always run anyway.
    if passed and result.tests != expected.tests:
        raise TestScopeError(
            f"{name} ran {result.tests} tests on its own but {expected.tests} in the full run"
        )
    return TestRecord(
        name=name,
        loads=loads,
        tests_run=result.tests,
        passed=passed,
        stable=passed and not (result.flaky or expected.flaky),
        scans_classpath=scans,
        duration_ms=round(expected.seconds * 1000),
    )


def _check_complete(run: TestRun, what: str) -> None:
    if run.process.timed_out:
        raise TestScopeError(f"{what} exceeded the time limit; nothing was recorded")
    if run.process.code != 0 and (run.crashed or not run.failed):
        raise TestScopeError(f"{what} did not finish:\n{errors(run.process.output)}")


def _warnings(records: list[TestRecord], everything: TestRun) -> list[str]:
    found = []
    for item in records:
        if item.stable:
            continue
        if not item.passed and not everything.results[item.name].failed:
            found.append(
                f"{item.name} passes with the other tests but fails alone, so it may depend on "
                "test order. It will always run."
            )
        else:
            state = "was unreliable" if item.passed else "failed"
            found.append(f"{item.name} {state} while recording. It will always run.")
    return found


def _side_effects(project: Path, git: Git, config: Config, snapshot: Snapshot) -> list[str]:
    """Warn if building or testing changes files, because later runs would then differ."""
    classes, generated = compiled_output(project)
    now = input_files(project, git, config) | generated
    changed = sorted(
        k for k in now.keys() | snapshot.inputs.keys() if now.get(k) != snapshot.inputs.get(k)
    )
    found = []
    if changed:
        found.append(
            f"Files changed while recording ({', '.join(changed[:3])}). "
            "If tests write them, add them to 'ignore'; otherwise every run will use all tests."
        )
    if classes != snapshot.classes:
        found.append("Compiling again gave different class files, so extra tests may be selected.")
    return found
