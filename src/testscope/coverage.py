"""Optional report: changed lines that the tests did not reach, measured by JaCoCo.

This never influences which tests run. JaCoCo can show code as missed although it ran, if an
exception interrupted it, so the wording is always "possibly not covered".
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from testscope.build_maven import Maven
from testscope.git_repo import Git
from testscope.model import Baseline, Snapshot, TestScopeError
from testscope.recorder import add_jvm_option

DATA_FILE = Path("target", "testscope", "jacoco.exec")


def prepare(project: Path, maven: Maven, pom: ET.Element, snapshot: Snapshot) -> dict[str, str]:
    """Return the environment that makes test JVMs collect coverage."""
    names = (plugin.findtext("artifactId", "") for plugin in pom.iter("plugin"))
    if any("jacoco" in name for name in names):
        raise TestScopeError("the project already uses JaCoCo, and two agents would conflict")
    jar = maven.add_coverage_agent()
    packages = sorted(
        {name.rpartition(".")[0] for origin, name in snapshot.classes if origin == "main"}
    )
    includes = "*" if "" in packages else ":".join(f"{package}.*" for package in packages)
    data = (project / DATA_FILE).as_posix()
    option = f"-javaagent:{jar.as_posix()}=destfile={data},includes={includes}"
    return {"JAVA_TOOL_OPTIONS": add_jvm_option(option)}


def uncovered_lines(
    project: Path, maven: Maven, git: Git, baseline: Baseline
) -> dict[str, list[int]]:
    """Changed, executable production lines without coverage, by source file."""
    data = project / DATA_FILE
    if not data.is_file():
        raise TestScopeError("no coverage data was written")
    missed = missed_lines(maven.coverage_report(data))
    changes = git.changes_since(baseline.commit_sha) if baseline.commit_sha else None
    if changes is None:
        raise TestScopeError("the recorded commit is not available, so changed lines are unknown")
    root = git.root()
    prefix = project.resolve().relative_to(root.resolve()).as_posix()
    folder = "src/main/java/" if prefix == "." else f"{prefix}/src/main/java/"
    found = {}
    for change in changes:
        inside = change.path.removeprefix(folder)
        if inside == change.path or inside not in missed:
            continue
        if change.status in ("untracked", "added"):
            lines = missed[inside]
        else:
            ranges = git.changed_lines(baseline.commit_sha, change.path) or []
            lines = {line for line in missed[inside] if any(line in r for r in ranges)}
        if lines:
            found[change.path] = sorted(lines)
    return found


def missed_lines(report: Path) -> dict[str, set[int]]:
    """Read jacoco.xml: lines with missed instructions and no covered ones."""
    try:
        root = ET.parse(report).getroot()  # noqa: S314 - written by JaCoCo just now
    except ET.ParseError as error:
        raise TestScopeError(f"unreadable JaCoCo report: {error}") from error
    found: dict[str, set[int]] = {}
    for package in root.iter("package"):
        for source in package.iter("sourcefile"):
            path = f"{package.get('name')}/{source.get('name')}".lstrip("/")
            found[path] = {
                int(line.get("nr", "0"))
                for line in source.iter("line")
                if line.get("ci") == "0" and line.get("mi") != "0"
            }
    return found
