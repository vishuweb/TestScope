"""The benchmark's comparison rule must itself be right, or its numbers mislead."""

from __future__ import annotations

import subprocess
from pathlib import Path

from benchmarks.run_benchmark import file_name_rule


def test_file_name_rule_ignores_build_output(tmp_path: Path) -> None:
    source = tmp_path / "src" / "Foo.java"
    source.parent.mkdir()
    source.write_text("class Foo {}")
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    for command in (["init", "-q"], ["add", "-A"], [*identity, "commit", "-q", "-m", "x"]):
        subprocess.run(["git", *command], cwd=tmp_path, check=True)
    source.write_text("class Foo { int a; }")
    output = tmp_path / "target" / "test-classes"  # no .gitignore hides this folder
    output.mkdir(parents=True)
    (output / "BarTest.class").write_bytes(b"")
    assert file_name_rule(tmp_path, {"p.FooTest", "p.BarTest"}) == {"p.FooTest"}
