"""Read the JVM's class-loading log (-Xlog:class+load)."""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable
from pathlib import Path

# "com.shop.Order source: file:/C:/work/target/classes/". Lambda and hidden classes have a
# "/0x..." suffix and are skipped: the class that defines them is logged under its own name.
_LINE = re.compile(r"^([^\s/\[]+) source:")

MAVEN_LAUNCHER = "org.codehaus.plexus.classworlds.launcher.Launcher"

# Libraries that find or read class files without loading them. A test that uses one can depend
# on classes that never appear in the log, so it is selected whenever any class changes.
SCANNER_PREFIXES = (
    "org.springframework.context.annotation.ClassPathScanning",
    "org.springframework.core.io.support.PathMatchingResourcePatternResolver",
    "org.springframework.core.type.classreading.",
    "io.github.classgraph.",
    "org.reflections.",
    "org.hibernate.boot.archive.scan.",
    "com.google.common.reflect.ClassPath",
    "com.tngtech.archunit.",
    "org.jboss.jandex.",
    "org.objectweb.asm.ClassReader",
    "javassist.ClassPool",
    "org.junit.platform.suite.engine.",
    "com.sun.tools.javac.",  # tests that compile code read class files directly
)


def loaded_names(lines: Iterable[str]) -> set[str]:
    return {match.group(1) for line in lines if (match := _LINE.match(line))}


def read_folder(folder: Path, project_classes: Collection[str]) -> tuple[set[str], bool]:
    """Read every log in the folder: the test JVM, its child processes, and Maven itself.

    Returns the project classes that were loaded, and whether a scanning library was in use.
    Maven's own JVM uses such libraries for its own work, so a log counts for the second
    answer only if that process is not Maven, or if it ran project code.
    """
    loaded: set[str] = set()
    scans = False
    for file in sorted(folder.glob("*.log")):
        with file.open(encoding="utf-8", errors="replace") as lines:
            names = loaded_names(lines)
        ours = names.intersection(project_classes)
        loaded |= ours
        if ours or MAVEN_LAUNCHER not in names:
            scans = scans or uses_scanner(names)
    return loaded, scans


def uses_scanner(names: Iterable[str]) -> bool:
    return any(name.startswith(SCANNER_PREFIXES) for name in names)
