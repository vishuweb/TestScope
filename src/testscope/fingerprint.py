"""Turn the project's current state into fingerprints (SHA-256 hashes)."""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Iterable
from fnmatch import fnmatchcase
from pathlib import Path

from testscope.build_maven import Maven
from testscope.config import CLASS_NAME, Config
from testscope.git_repo import Git
from testscope.model import CannotSelect, ClassKey, FullReason, Snapshot
from testscope.project import parent_poms
from testscope.selector import SPECIAL_CLASSES
from testscope.state import STATE_FOLDER

# Changes to these cannot affect a test, unless they lie in src/ and may be test data.
DEFAULT_IGNORE = ("*.md", "LICENSE*", ".gitignore")
CLASS_FOLDERS = {"main": Path("target", "classes"), "test": Path("target", "test-classes")}
SOURCE_FOLDERS = ("src/main/java/", "src/test/java/")
_MAVEN_HOME = re.compile(r"^Maven home: (.+)$", re.MULTILINE)
_JAVA_VERSION = re.compile(r"Java version: (?:1\.)?(\d+)")


def sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def take_snapshot(project: Path, maven: Maven, git: Git, config: Config) -> Snapshot:
    """Compile the project and fingerprint everything its tests may depend on."""
    env = environment(maven)
    jars = maven.compile()
    classes, generated = compiled_output(project)
    inputs = input_files(project, git, config) | generated
    for path in parent_poms(project):
        inputs[f"parent:{path.as_posix()}"] = _hash_input(path, path.name)
    return Snapshot(env, classpath(jars), inputs, classes)


def environment(maven: Maven) -> dict[str, str]:
    """Java, Maven, operating system and the settings that can change a build.

    Variable values are hashed, because they may hold secrets.
    """
    text = maven.version_text()
    version = _JAVA_VERSION.search(text)
    if version is None:
        raise CannotSelect(FullReason.UNSUPPORTED_PROJECT, "The Java version is unknown")
    if int(version[1]) < 9:
        detail = f"Java {version[1]} has no class-loading log; Java 9 or later is needed"
        raise CannotSelect(FullReason.UNSUPPORTED_PROJECT, detail)
    env = {}
    for line in text.splitlines():
        for label in ("Apache Maven", "Java version", "Default locale", "OS name"):
            if line.startswith(label):
                # The install location is not part of the behaviour.
                env[label] = line.split(", runtime:")[0].strip()
    for name in ("MAVEN_ARGS", "MAVEN_OPTS", "JAVA_TOOL_OPTIONS", "JDK_JAVA_OPTIONS"):
        env[name] = _hash_text(os.environ.get(name, ""))
    files = {name: Path.home() / ".m2" / name for name in ("settings.xml", "toolchains.xml")}
    if home := _MAVEN_HOME.search(text):
        files["Maven settings"] = Path(home[1].strip()) / "conf" / "settings.xml"
    for name, file in files.items():
        env[name] = sha256(file) if file.is_file() else ""
    return env


def _hash_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8", "surrogateescape")).hexdigest() if value else ""


def classpath(jars: Iterable[Path]) -> tuple[tuple[str, str], ...]:
    entries = []
    for jar in jars:
        if not jar.is_file():
            detail = f"Test classpath entry is not a file: {jar.name}"
            raise CannotSelect(FullReason.UNSUPPORTED_PROJECT, detail)
        entries.append((jar.name, sha256(jar)))
    return tuple(entries)


def compiled_output(project: Path) -> tuple[dict[ClassKey, str], dict[str, str]]:
    """Fingerprint target/classes and target/test-classes.

    Returns class files by name, and every other file (copied or generated resources) by path.
    """
    classes: dict[ClassKey, str] = {}
    others: dict[str, str] = {}
    for origin, relative in CLASS_FOLDERS.items():
        folder = project / relative
        for file in sorted(folder.rglob("*")):
            if not file.is_file():
                continue
            name = file.relative_to(folder).as_posix()
            if file.suffix == ".class":
                classes[(origin, _class_name(name))] = sha256(file)
            else:
                others[f"{relative.as_posix()}/{name}"] = sha256(file)
        sources = project / "src" / origin / "java"
        has_sources = any(source.stem not in SPECIAL_CLASSES for source in sources.rglob("*.java"))
        if has_sources and not any(key[0] == origin for key in classes):
            detail = f"{relative.as_posix()} holds no class files although {origin} sources exist"
            raise CannotSelect(FullReason.UNSUPPORTED_PROJECT, detail)
    return classes, others


def _class_name(relative: str) -> str:
    name = relative.removesuffix(".class").replace("/", ".")
    plain = name
    for special in SPECIAL_CLASSES:
        plain = plain.removesuffix(special).rstrip(".") or "x"
    if not CLASS_NAME.fullmatch(plain):
        detail = f"Unusual class file name: {name!r}"
        raise CannotSelect(FullReason.UNSUPPORTED_PROJECT, detail)
    return name


def input_files(project: Path, git: Git, config: Config) -> dict[str, str]:
    """Fingerprint every non-ignored file in the repository except Java sources.

    The whole repository is covered, so a parent pom above the project also counts.
    Java sources are left out because their compiled classes are compared instead.
    """
    root = git.root()
    prefix = _prefix(project, root)
    deleted = git.deleted_files(root)
    inputs: dict[str, str] = {}
    for path in git.list_files(root):
        if STATE_FOLDER in path.casefold().split("/"):
            # The folder ignores itself, so a listed file was committed. A map that arrives
            # with the repository could be forged to hide tests. Letter case is ignored because
            # some disks ignore it, and a submodule is listed without a file inside it.
            detail = f"{path} is in the repository; remove {STATE_FOLDER} from it"
            raise CannotSelect(FullReason.MAP_INVALID, detail)
        if not _is_input(path, prefix, config.ignore):
            continue
        file = root / path
        if file.is_file():
            inputs[path] = _hash_input(file, path)
        elif file.is_symlink() and not file.is_dir():  # its target does not exist
            inputs[path] = _hash_text(f"link to {file.readlink()}")
        elif file.is_dir():  # a submodule or nested repository: its content is not listed
            detail = f"Cannot list files inside {path}"
            raise CannotSelect(FullReason.GIT_INPUTS_UNAVAILABLE, detail)
        elif path not in deleted:  # for example a path too long for this system
            detail = f"Git lists {path}, but it cannot be opened"
            raise CannotSelect(FullReason.GIT_INPUTS_UNAVAILABLE, detail)
    return inputs | _extra_inputs(project, config)


def _extra_inputs(project: Path, config: Config) -> dict[str, str]:
    inputs = {}
    for pattern in config.extra_inputs:
        files: set[Path] = set()
        for match in project.glob(pattern):
            files.update(match.rglob("*") if match.is_dir() else [match])
        files = {file for file in files if file.is_file()}
        if not files:
            # Probably a typing mistake. Going on would hide the file the user cares about.
            detail = f"extra_inputs: {pattern!r} matches no file"
            raise CannotSelect(FullReason.GIT_INPUTS_UNAVAILABLE, detail)
        for file in files:
            key = f"extra:{file.relative_to(project).as_posix()}"
            inputs[key] = _hash_input(file, key)
    return inputs


def source_files(project: Path) -> dict[str, str]:
    """Fingerprint Java sources, to notice edits made while tests are running."""
    return {
        file.relative_to(project).as_posix(): sha256(file)
        for file in sorted((project / "src").rglob("*.java"))
        if file.is_file()
    }


def _prefix(project: Path, root: Path) -> str:
    relative = project.resolve().relative_to(root.resolve()).as_posix()
    return "" if relative == "." else f"{relative}/"


def _is_input(path: str, prefix: str, ignore: tuple[str, ...]) -> bool:
    if path.startswith(f"{prefix}target/"):
        return False
    if path.startswith(prefix):
        inside = path.removeprefix(prefix)
        if inside.endswith(".java") and inside.startswith(SOURCE_FOLDERS):
            return False
    else:
        inside = path
    if _matches(inside, ignore):
        return False
    return "src" in inside.split("/")[:-1] or not _matches(inside, DEFAULT_IGNORE)


def _matches(path: str, patterns: tuple[str, ...]) -> bool:
    """A pattern without "/" is compared with the file name, otherwise with the whole path."""
    name = path.rsplit("/", 1)[-1]
    return any(fnmatchcase(path if "/" in p else name, p) for p in patterns)


def _hash_input(file: Path, label: str) -> str:
    try:
        return sha256(file)
    except OSError as error:
        detail = f"Cannot read {label}: {error.strerror}"
        raise CannotSelect(FullReason.GIT_INPUTS_UNAVAILABLE, detail) from error
