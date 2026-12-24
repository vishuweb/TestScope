"""Decide whether a project is inside the supported scope, by reading its pom files."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from testscope.model import CannotSelect, FullReason, TestScopeError

OTHER_LANGUAGES = {".kt": "Kotlin", ".scala": "Scala", ".groovy": "Groovy"}
# Settings that move class files or add classpath entries TestScope would not see.
UNSUPPORTED_SETTINGS = (
    "outputDirectory",
    "testOutputDirectory",
    "classesDirectory",
    "testClassesDirectory",
    "additionalClasspathElements",
    "additionalClasspathDependencies",
    "jvm",  # tests would run on a Java version that is not compared
)
# Settings that change which classes Surefire treats as tests.
TEST_FILTERS = (
    "includes",
    "excludes",
    "includesFile",
    "excludesFile",
    "groups",
    "excludedGroups",
    "test",
    "suiteXmlFiles",
    "includeJUnit5Engines",
    "excludeJUnit5Engines",
)


def read_pom(project: Path) -> ET.Element:
    path = project / "pom.xml"
    if not path.is_file():
        raise TestScopeError(f"No pom.xml in {project}. TestScope supports Maven projects.")
    return _parse(path)


def parent_poms(project: Path) -> list[Path]:
    """Parent poms on disk, nearest first. They may lie outside the Git repository.

    A released parent from a Maven repository never changes, so its version in the child is
    enough. A SNAPSHOT parent can change unnoticed, which is not supported.
    """
    found: list[Path] = []
    folder, pom = project, read_pom(project)
    while (parent := pom.find("parent")) is not None:
        relative = parent.find("relativePath")
        text = "../pom.xml" if relative is None else (relative.text or "").strip()
        path = (folder / text).resolve()
        if path.is_dir():
            path = path / "pom.xml"
        name = parent.findtext("artifactId", "").strip()
        local = _parse(path) if text and path.is_file() else None
        if local is None or local.findtext("artifactId", "").strip() != name:
            version = parent.findtext("version", "").strip()
            if not version or version.endswith("-SNAPSHOT") or "$" in version:
                raise _unsupported(f"a parent pom that can change unnoticed ({name} {version})")
            break
        if path in found:
            raise TestScopeError("The parent poms form a circle")
        found.append(path)
        folder, pom = path.parent, local
    return found


def _parse(path: Path) -> ET.Element:
    try:
        text = path.read_bytes()
        # A zero byte means UTF-16 or similar, which would hide a declaration from this check.
        if b"<!DOCTYPE" in text or b"<!ENTITY" in text or b"\0" in text:
            raise TestScopeError(
                "pom.xml contains a document type declaration or an unusual encoding"
            )
        root = ET.fromstring(text)  # noqa: S314 - declarations are refused above
    except (OSError, ET.ParseError) as error:
        raise TestScopeError(f"Cannot read {path}: {error}") from error
    for element in root.iter():
        if isinstance(element.tag, str):
            element.tag = element.tag.rsplit("}", 1)[-1]
    return root


def check_supported(project: Path, pom: ET.Element) -> None:
    """Raise CannotSelect(R09) if TestScope cannot reason about this project."""
    if pom.find(".//modules") is not None or pom.findtext("packaging", "jar").strip() == "pom":
        raise _unsupported("multi-module Maven projects")
    for file in (project / "src").rglob("*"):
        if language := OTHER_LANGUAGES.get(file.suffix):
            raise _unsupported(f"{language} source files")
    for one in [pom, *(_parse(path) for path in parent_poms(project))]:
        _check_settings(one)


def _check_settings(pom: ET.Element) -> None:
    for scope in [pom, *pom.iter("profile")]:
        build = scope.find("build")
        if build is None:
            continue
        for name in ("directory", "outputDirectory", "testOutputDirectory"):
            if build.find(name) is not None:
                raise _unsupported(f"a custom build <{name}>")
    for plugin in _surefire_plugins(pom):
        for name in UNSUPPORTED_SETTINGS:
            if plugin.find(f".//{name}") is not None:
                raise _unsupported(f"the Surefire setting <{name}>")


def uses_default_test_names(pom: ET.Element) -> bool:
    """True only if nothing visible customises which classes are tests.

    A parent pom could do so without us seeing it, so any parent counts as "maybe".
    """
    if pom.find("parent") is not None:
        return False
    for plugin in _surefire_plugins(pom):
        if any(plugin.find(f".//{name}") is not None for name in TEST_FILTERS):
            return False
    return not any(
        child.tag in TEST_FILTERS or child.tag.startswith("surefire.")
        for properties in pom.iter("properties")
        for child in properties
    )


def _surefire_plugins(pom: ET.Element) -> list[ET.Element]:
    return [
        plugin
        for plugin in pom.iter("plugin")
        if plugin.findtext("artifactId", "").strip() == "maven-surefire-plugin"
    ]


def _unsupported(what: str) -> CannotSelect:
    return CannotSelect(FullReason.UNSUPPORTED_PROJECT, f"TestScope does not support {what}")
