"""Reading logs, reports, settings, the pom, Git and files."""

from __future__ import annotations

import os
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from tests.conftest import commit_all, git
from testscope import config, fingerprint, loadlog, project
from testscope.build_maven import _is_compile_error, read_reports
from testscope.config import Config
from testscope.git_repo import FileChange, Git, _parse_name_status
from testscope.model import CannotSelect, FullReason, TestScopeError

LOG = """java.lang.Object source: jrt:/java.base
com.shop.Order source: file:/C:/my%20shop/target/classes/
com.shop.OrderTest$WhenEmpty source: file:/x/
com.shop.OrderTest$$Lambda$14/0x0000000800c03000 source: com.shop.OrderTest
[0.1s][info][class,load] com.shop.Decorated source: file:/x/
com.shop.NotLoaded something else
"""


def test_load_log() -> None:
    assert loadlog.loaded_names(LOG.splitlines()) == {
        "java.lang.Object",
        "com.shop.Order",
        "com.shop.OrderTest$WhenEmpty",
    }


def test_scanner_in_a_test_jvm_counts_but_maven_does_not(tmp_path: Path) -> None:
    asm = "org.objectweb.asm.ClassReader source: x\n"
    maven = f"{loadlog.MAVEN_LAUNCHER} source: x\n{asm}"
    (tmp_path / "1.log").write_text(maven)
    (tmp_path / "2.log").write_text("p.ATest source: x\n")
    assert loadlog.read_folder(tmp_path, {"p.ATest", "p.B"}) == ({"p.ATest"}, False)
    (tmp_path / "2.log").write_text(f"p.ATest source: x\n{asm}")
    assert loadlog.read_folder(tmp_path, {"p.ATest"}) == ({"p.ATest"}, True)
    # Tests that run inside Maven's own JVM (forkCount=0)
    (tmp_path / "2.log").unlink()
    (tmp_path / "1.log").write_text(f"{maven}p.ATest source: x\n")
    assert loadlog.read_folder(tmp_path, {"p.ATest"}) == ({"p.ATest"}, True)


def report(folder: Path, name: str, body: str = "", **numbers: object) -> None:
    values = {"tests": 1, "failures": 0, "errors": 0, "skipped": 0, "time": "0.5"} | numbers
    attributes = " ".join(f'{key}="{value}"' for key, value in values.items())
    text = f'<testsuite name="{name}" {attributes}>{body}</testsuite>'
    (folder / f"TEST-{name}.xml").write_text(text)


def test_reports_add_nested_classes_to_the_outer_class(tmp_path: Path) -> None:
    report(tmp_path, "p.ATest", tests=2, time="1,234.5")
    report(tmp_path, "p.ATest$In", '<testcase name="x"><failure/></testcase>', failures=1)
    result = read_reports(tmp_path)["p.ATest"]
    assert (result.tests, result.failed, result.failures) == (3, 1, ["x"])
    assert result.seconds == 1235.0


def test_reports_notice_setup_errors_and_flaky_tests(tmp_path: Path) -> None:
    report(tmp_path, "p.A", '<testcase name=""><error/></testcase>', errors=1)
    report(tmp_path, "p.B", '<testcase name="b"><flakyFailure/></testcase>')
    results = read_reports(tmp_path)
    assert results["p.A"].failures == ["(setup)"]
    assert (results["p.B"].failed, results["p.B"].flaky) == (0, 1)


def test_half_written_report_is_a_failure(tmp_path: Path) -> None:
    (tmp_path / "TEST-p.A.xml").write_text("<testsuite name=")
    report(tmp_path, "p.A$In")
    result = read_reports(tmp_path)["p.A"]
    assert (result.failed, result.failures) == (1, ["(unreadable report)"])


def test_compile_errors_are_recognised() -> None:
    goal = "org.apache.maven.plugins:maven-compiler-plugin:3.16.0:compile (default-compile)"
    assert _is_compile_error(f"[ERROR] Failed to execute goal {goal} on project shop")
    assert not _is_compile_error("[ERROR] There are test failures.")


# --- testscope.toml


def test_config_defaults_and_values(tmp_path: Path) -> None:
    assert config.load(tmp_path) == Config()
    text = 'ignore=["docs/**"]\nextra_inputs=[".env"]\nalways_run=["p.ATest"]\ntimeout_seconds=5\n'
    (tmp_path / "testscope.toml").write_text(text)
    assert config.load(tmp_path) == Config(("docs/**",), (".env",), frozenset({"p.ATest"}), 5)


@pytest.mark.parametrize(
    "text",
    [
        "alwaysrun = []",
        "ignore = 'x'",
        "ignore = [1]",
        "timeout_seconds = 0",
        "timeout_seconds = true",
        "always_run = ['a&b']",
        "extra_inputs = ['/etc/passwd']",
        "not toml",
    ],
)
def test_config_mistakes_are_errors(tmp_path: Path, text: str) -> None:
    (tmp_path / "testscope.toml").write_text(text)
    with pytest.raises(TestScopeError):
        config.load(tmp_path)


# --- pom.xml


def pom(tmp_path: Path, inside: str = "") -> ET.Element:
    text = f'<project xmlns="http://maven.apache.org/POM/4.0.0">{inside}</project>'
    (tmp_path / "pom.xml").write_text(text)
    return project.read_pom(tmp_path)


def surefire(setting: str) -> str:
    plugin = (
        f"<artifactId>maven-surefire-plugin</artifactId><configuration>{setting}</configuration>"
    )
    return f"<build><plugins><plugin>{plugin}</plugin></plugins></build>"


@pytest.mark.parametrize(
    "inside",
    [
        "<modules><module>a</module></modules>",
        "<packaging>pom</packaging>",
        "<build><outputDirectory>x</outputDirectory></build>",
        "<profiles><profile><build><directory>x</directory></build></profile></profiles>",
        surefire("<additionalClasspathElements/>"),
    ],
)
def test_unsupported_projects(tmp_path: Path, inside: str) -> None:  # TC-45
    with pytest.raises(CannotSelect) as caught:
        project.check_supported(tmp_path, pom(tmp_path, inside))
    assert caught.value.code == FullReason.UNSUPPORTED_PROJECT


def test_other_language(tmp_path: Path) -> None:  # TC-45
    element = pom(tmp_path)
    project.check_supported(tmp_path, element)
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "A.kt").touch()
    with pytest.raises(CannotSelect, match="Kotlin"):
        project.check_supported(tmp_path, element)


@pytest.mark.parametrize(
    ("inside", "expected"),
    [
        ("", True),
        (surefire("<argLine>-Xmx1g</argLine>"), True),
        (surefire("<excludes><exclude>x</exclude></excludes>"), False),  # TC-06
        (surefire("<groups>fast</groups>"), False),
        ("<parent><artifactId>x</artifactId></parent>", False),
        ("<properties><surefire.includes>x</surefire.includes></properties>", False),
        ("<properties><groups>x</groups></properties>", False),
    ],
)
def test_default_test_names(tmp_path: Path, inside: str, expected: bool) -> None:
    assert project.uses_default_test_names(pom(tmp_path, inside)) is expected


def test_pom_with_entities_is_refused(tmp_path: Path) -> None:
    (tmp_path / "pom.xml").write_text('<!DOCTYPE x [<!ENTITY a "b">]><project/>')
    with pytest.raises(TestScopeError, match="document type"):
        project.read_pom(tmp_path)


def test_parent_poms_are_followed(tmp_path: Path) -> None:
    def write(folder: str, name: str, parent: str = "", version: str = "1") -> Path:
        above = f"<parent><artifactId>{parent}</artifactId><version>{version}</version></parent>"
        path = tmp_path / folder / "pom.xml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            f"<project>{above if parent else ''}<artifactId>{name}</artifactId></project>"
        )
        return path

    write("a/b", "child", "middle")
    middle, top = write("a", "middle", "top"), write("", "top")
    assert project.parent_poms(tmp_path / "a/b") == [middle, top]
    write("", "something-else")  # not the parent, so Maven takes a released one
    assert project.parent_poms(tmp_path / "a/b") == [middle]
    write("a", "middle", "top", "1-SNAPSHOT")
    with pytest.raises(CannotSelect, match="unnoticed"):
        project.parent_poms(tmp_path / "a/b")


def test_unsupported_setting_in_a_parent(tmp_path: Path) -> None:
    child = tmp_path / "child"
    child.mkdir()
    pom(tmp_path, "<artifactId>up</artifactId>" + surefire("<jvm>/other/java</jvm>"))
    element = pom(child, "<parent><artifactId>up</artifactId><version>1</version></parent>")
    with pytest.raises(CannotSelect, match="jvm"):
        project.check_supported(child, element)


# --- Git


def test_git_changes(repo: Path) -> None:
    for name in ("edit.txt", "gone.txt", "old name.txt"):
        (repo / name).write_text(f"{name}\n" * 5)
    commit_all(repo)
    tool = Git(repo)
    base = tool.head()
    (repo / "edit.txt").write_text("edit.txt\n" * 4 + "new\n")
    (repo / "gone.txt").unlink()
    git(repo, "mv", "old name.txt", "new é.txt")
    (repo / "extra.txt").touch()
    assert tool.changes_since(base) == [
        FileChange("modified", "edit.txt"),
        FileChange("untracked", "extra.txt"),
        FileChange("deleted", "gone.txt"),
        FileChange("renamed", "new é.txt", "old name.txt"),
    ]
    assert tool.changed_lines(base, "edit.txt") == [range(5, 6)]


def test_git_line_ending_warnings_do_not_become_file_names(repo: Path) -> None:
    git(repo, "config", "core.autocrlf", "true")
    (repo / "a.txt").write_bytes(b"one\n")
    commit_all(repo)
    (repo / "a.txt").write_bytes(b"two\n")
    tool = Git(repo)
    assert tool.changes_since(tool.head()) == [FileChange("modified", "a.txt")]
    assert tool.list_files(repo) == ["a.txt"]


def test_git_refuses_anything_that_is_not_a_commit_id(repo: Path) -> None:  # TC-51
    assert Git(repo).changes_since("--output=x") is None
    assert Git(repo).patch("HEAD", ["a"]) is None
    assert Git(repo).changes_since("0" * 40) is None  # unknown commit, as in a shallow clone


def test_repository_without_commits(repo: Path) -> None:
    assert Git(repo).head() == ""


def test_git_does_not_run_programs_from_the_repository(repo: Path) -> None:  # TC-51
    (repo / "a.txt").write_text("one\n")
    commit_all(repo)
    marker = repo.parent / "ran"
    command = f"echo x > '{marker.as_posix()}'"
    for key in ("core.fsmonitor", "diff.external", "diff.evil.textconv", "diff.evil.command"):
        git(repo, "config", key, command)
    (repo / ".gitattributes").write_text("*.txt diff=evil\n")
    (repo / "a.txt").write_text("two\n")
    marker.unlink(missing_ok=True)
    tool = Git(repo)
    tool.list_files(repo)
    tool.has_uncommitted_changes()
    assert "+two" in (tool.patch(tool.head(), ["a.txt"]) or "")
    tool.changes_since(tool.head())
    assert not marker.exists()


def test_name_status_with_copy() -> None:
    assert _parse_name_status("C100\0a\0b\0M\0c\0") == [
        FileChange("modified", "b", "a"),
        FileChange("modified", "c"),
    ]


# --- fingerprints


def inputs(folder: Path, **settings: object) -> set[str]:
    return set(fingerprint.input_files(folder, Git(folder), Config(**settings)))  # type: ignore[arg-type]


def test_which_files_are_inputs(repo: Path) -> None:  # TC-02, TC-58
    names = (
        "pom.xml",
        "README.md",
        "LICENSE",
        "docs/guide.txt",
        "src/main/java/p/A.java",
        "src/main/java/p/a.properties",
        "src/test/resources/data.md",
        "tools/Gen.java",
        "target/out.txt",
        "ignored.log",
    )
    for name in names:
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text("x")
    (repo / ".gitignore").write_text("*.log\n")
    assert inputs(repo) == {
        "pom.xml",
        "docs/guide.txt",
        "src/main/java/p/a.properties",
        "src/test/resources/data.md",
        "tools/Gen.java",
    }
    assert "docs/guide.txt" not in inputs(repo, ignore=("docs/**",))
    assert "extra:ignored.log" in inputs(repo, extra_inputs=("*.log",))


def test_extra_inputs_can_be_folders(repo: Path) -> None:
    (repo / ".gitignore").write_text("local/\n")
    (repo / "local/deep").mkdir(parents=True)
    (repo / "local/deep/a.txt").touch()
    for pattern in ("local", "local/**", "local/deep/*.txt"):
        assert inputs(repo, extra_inputs=(pattern,)) == {"extra:local/deep/a.txt"}
    with pytest.raises(CannotSelect, match="matches no file"):
        inputs(repo, extra_inputs=("locl",))


def test_listed_file_that_cannot_be_opened(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (repo / "gone.txt").touch()
    commit_all(repo)
    (repo / "gone.txt").unlink()
    assert inputs(repo) == set()  # deleted is fine
    monkeypatch.setattr(Git, "deleted_files", lambda self, root: set())
    with pytest.raises(CannotSelect, match="cannot be opened"):
        inputs(repo)


def test_files_above_the_project_count(repo: Path) -> None:
    (repo / "pom.xml").write_text("parent")
    inner = repo / "app"
    inner.mkdir()
    (inner / "pom.xml").write_text("child")
    assert inputs(inner) == {"pom.xml", "app/pom.xml"}


def test_nested_repository_cannot_be_listed(repo: Path) -> None:
    (repo / "inner").mkdir()
    git(repo / "inner", "init", "-q")
    (repo / "inner" / "a").touch()
    commit_all(repo / "inner")
    with pytest.raises(CannotSelect) as caught:
        inputs(repo)
    assert caught.value.code == FullReason.GIT_INPUTS_UNAVAILABLE


def compiled(folder: Path, *files: str) -> Path:
    for name in files:
        path = folder / "target" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
    return folder


def test_compiled_output(tmp_path: Path) -> None:  # TC-22: a class needs no source file
    compiled(tmp_path, "classes/p/Generated.class", "classes/build.properties", "classes/T.class")
    compiled(tmp_path, "test-classes/p/A$1.class", "classes/p/package-info.class")
    compiled(tmp_path, "classes/module-info.class")
    classes, others = fingerprint.compiled_output(tmp_path)
    assert set(classes) == {
        ("main", "T"),
        ("main", "module-info"),
        ("main", "p.Generated"),
        ("main", "p.package-info"),
        ("test", "p.A$1"),
    }
    assert set(others) == {"target/classes/build.properties"}


@pytest.mark.parametrize("name", ["a&calc.class", "META-INF/versions/11/p/A.class", "é.class"])
def test_unusual_class_names_are_refused(tmp_path: Path, name: str) -> None:  # TC-51
    compiled(tmp_path, f"classes/{name}")
    with pytest.raises(CannotSelect) as caught:
        fingerprint.compiled_output(tmp_path)
    assert caught.value.code == FullReason.UNSUPPORTED_PROJECT


def test_missing_class_folder_is_noticed(tmp_path: Path) -> None:
    (tmp_path / "src/main/java").mkdir(parents=True)
    (tmp_path / "src/main/java/A.java").touch()
    with pytest.raises(CannotSelect, match="no class files"):
        fingerprint.compiled_output(tmp_path)


def test_changed_jar_changes_the_classpath(tmp_path: Path) -> None:  # TC-27
    jar = tmp_path / "lib-1.0-SNAPSHOT.jar"
    jar.write_bytes(b"monday")
    before = fingerprint.classpath([jar])
    jar.write_bytes(b"tuesday")
    assert fingerprint.classpath([jar]) != before
    with pytest.raises(CannotSelect):
        fingerprint.classpath([tmp_path])


class FakeMaven:
    def __init__(self, java: str) -> None:
        self.text = f"Apache Maven 3\nJava version: {java}, vendor: X, runtime: /jdk\nOS name: y\n"

    def version_text(self) -> str:
        return self.text


def test_environment(monkeypatch: pytest.MonkeyPatch) -> None:  # TC-28
    monkeypatch.setenv("MAVEN_OPTS", "-Dpassword=secret")
    env = fingerprint.environment(FakeMaven("17.0.1"))  # type: ignore[arg-type]
    assert env["Java version"] == "Java version: 17.0.1, vendor: X"
    assert "secret" not in str(env)
    assert env != fingerprint.environment(FakeMaven("21"))  # type: ignore[arg-type]
    monkeypatch.setenv("MAVEN_OPTS", "other")
    assert env != fingerprint.environment(FakeMaven("17.0.1"))  # type: ignore[arg-type]


@pytest.mark.parametrize("java", ["1.8.0_392", "8"])
def test_old_java_is_unsupported(java: str) -> None:  # TC-45
    with pytest.raises(CannotSelect, match="Java 9"):
        fingerprint.environment(FakeMaven(java))  # type: ignore[arg-type]


@pytest.mark.skipif(os.name == "nt", reason="links need extra rights on Windows")
def test_state_folder_must_not_be_a_link(tmp_path: Path) -> None:
    from testscope.state import prepare_state_folder

    (tmp_path / "elsewhere").mkdir()
    (tmp_path / ".testscope").symlink_to(tmp_path / "elsewhere")
    with pytest.raises(TestScopeError, match="link"):
        prepare_state_folder(tmp_path)
