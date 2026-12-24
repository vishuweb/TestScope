"""Everything TestScope asks Maven for: compile, list dependency jars, run tests."""

from __future__ import annotations

import os
import re
import shutil
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from testscope.model import BuildFailed, TestScopeError, top_level
from testscope.process import Result, find_program, redact, run
from testscope.selector import test_argument
from testscope.state import is_link

DEPENDENCY_PLUGIN = "org.apache.maven.plugins:maven-dependency-plugin:3.11.0"
JACOCO_VERSION = "0.8.16"
_COMPILER_FAILED = re.compile(r"Failed to execute goal \S*maven-compiler-plugin")
_CRASHED = re.compile(r"The forked VM terminated|ExecutionException The forked VM|SurefireBooter")


@dataclass
class ClassResult:
    """Results of one top-level test class, with nested classes added in."""

    name: str
    tests: int = 0
    failed: int = 0
    skipped: int = 0
    flaky: int = 0
    seconds: float = 0.0
    failures: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class TestRun:
    __test__ = False

    results: dict[str, ClassResult]
    process: Result

    @property
    def failed(self) -> bool:
        return any(result.failed for result in self.results.values())

    @property
    def crashed(self) -> bool:
        return self.process.code != 0 and bool(_CRASHED.search(self.process.output))


class Maven:
    def __init__(self, project: Path, timeout: float, program: str | None = None) -> None:
        self.project = project
        self.timeout = timeout
        self.program = program or find_program("mvn", project)

    def _run(self, *arguments: str, env: Mapping[str, str] | None = None) -> Result:
        if is_link(self.project / "target"):
            raise TestScopeError("target is a link; refusing to build into it")
        command = [self.program, "--batch-mode", "--no-transfer-progress", *arguments]
        return run(command, self.project, timeout=self.timeout, env=env)

    def version_text(self) -> str:
        result = self._run("--version")
        if result.code != 0:
            raise TestScopeError(f"Maven does not start:\n{tail(result.output)}")
        return result.output

    def compile(self) -> list[Path]:
        """Clean, compile everything, and return the jars on the test classpath.

        "clean" matters: without it, class files of deleted sources would stay behind.
        "process-test-classes" includes plugins that modify class files after compiling.
        """
        listing = Path("target", "testscope-classpath.txt")
        result = self._run(
            "clean",
            "process-test-classes",
            f"{DEPENDENCY_PLUGIN}:build-classpath",
            f"-Dmdep.outputFile={listing.as_posix()}",
            "-Dmdep.includeScope=test",
        )
        self._check_build(result, "compile")
        path = self.project / listing
        if not path.is_file():
            raise TestScopeError("Maven did not report the test classpath")
        text = path.read_text(encoding="utf-8", errors="replace").strip()
        path.unlink()
        return [Path(entry) for entry in text.split(os.pathsep) if entry]

    def test(
        self,
        only: Iterable[str] | None = None,
        *,
        clean: bool = False,
        env: Mapping[str, str] | None = None,
    ) -> TestRun:
        """Run all tests, or only the named classes, and read Surefire's reports."""
        reports = self.project / "target" / "surefire-reports"
        shutil.rmtree(reports, ignore_errors=True)
        if reports.exists():
            raise TestScopeError(f"Cannot remove old test reports in {reports}")
        arguments = ["clean", "test"] if clean else ["test"]
        if only is not None:
            # A selected class that does not run is noticed later, by comparing the reports.
            arguments += [f"-Dtest={test_argument(only)}"]
            arguments += ["-Dsurefire.failIfNoSpecifiedTests=false"]
        result = self._run(*arguments, env=env)
        results = read_reports(reports)
        # With reports, tests did run, and such a message can only come from a test.
        if not results and not result.timed_out and _is_compile_error(result.output):
            self._check_build(result, "test")
        return TestRun(results, result)

    def add_coverage_agent(self) -> Path:
        """Fetch JaCoCo's agent jar into target/. Used only for the coverage report."""
        folder = Path("target", "testscope")
        result = self._run(
            f"{DEPENDENCY_PLUGIN}:copy",
            f"-Dartifact=org.jacoco:org.jacoco.agent:{JACOCO_VERSION}:jar:runtime",
            f"-DoutputDirectory={folder.as_posix()}",
            "-Dmdep.stripVersion=true",
        )
        jar = self.project / folder / "org.jacoco.agent-runtime.jar"
        if result.code != 0 or not jar.is_file():
            raise TestScopeError("could not fetch the JaCoCo agent")
        return jar

    def coverage_report(self, data: Path) -> Path:
        relative = data.relative_to(self.project).as_posix()
        goal = f"org.jacoco:jacoco-maven-plugin:{JACOCO_VERSION}:report"
        result = self._run(goal, f"-Djacoco.dataFile={relative}")
        report = self.project / "target" / "site" / "jacoco" / "jacoco.xml"
        if result.code != 0 or not report.is_file():
            raise TestScopeError("JaCoCo produced no report")
        return report

    def _check_build(self, result: Result, step: str) -> None:
        if result.timed_out:
            raise TestScopeError(f"Maven {step} exceeded the limit of {self.timeout:g} seconds")
        if result.code == 0:
            return
        if _is_compile_error(result.output):
            raise BuildFailed(f"The project does not compile:\n{errors(result.output)}")
        raise TestScopeError(f"Maven {step} failed:\n{errors(result.output)}")


def _is_compile_error(output: str) -> bool:
    return bool(_COMPILER_FAILED.search(output))


def errors(output: str, limit: int = 25) -> str:
    """Maven's error lines, or the end of the output if there are none."""
    lines = [line for line in output.splitlines() if line.startswith("[ERROR]")]
    return redact("\n".join(lines[:limit])) if lines else tail(output, limit)


def tail(output: str, limit: int = 25) -> str:
    return redact("\n".join(output.splitlines()[-limit:]))


def read_reports(folder: Path) -> dict[str, ClassResult]:
    """Read TEST-*.xml. Results of nested classes are added to their top-level class."""
    results: dict[str, ClassResult] = {}
    for file in sorted(folder.glob("TEST-*.xml")):
        try:
            suite = ET.parse(file).getroot()  # noqa: S314 - written by Surefire just now
        except ET.ParseError:
            # A killed JVM can leave half a file, and Surefire can write characters that XML does
            # not allow. The result is unknown, so it must not count as a pass.
            name = top_level(file.stem.removeprefix("TEST-"))
            result = results.setdefault(name, ClassResult(name))
            result.failed += 1
            result.failures.append("(unreadable report)")
            continue
        name = top_level(suite.get("name", ""))
        result = results.setdefault(name, ClassResult(name))
        result.tests += int(suite.get("tests", "0"))
        result.skipped += int(suite.get("skipped", "0"))
        result.seconds += float(suite.get("time", "0").replace(",", ""))
        for case in suite.iter("testcase"):
            if case.find("failure") is not None or case.find("error") is not None:
                result.failed += 1
                result.failures.append(case.get("name") or "(setup)")
            if case.find("flakyFailure") is not None or case.find("flakyError") is not None:
                result.flaky += 1
        reported = int(suite.get("failures", "0")) + int(suite.get("errors", "0"))
        result.failed = max(result.failed, reported)
    return results
