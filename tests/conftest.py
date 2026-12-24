from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).parents[1]
SHOP = ROOT / "examples" / "shop"

# Many short-lived JVMs run side by side here. These settings make each one start faster.
os.environ.setdefault("MAVEN_OPTS", "-XX:TieredStopAtLevel=1 -XX:+UseSerialGC")


def git(project: Path, *arguments: str) -> str:
    """Run Git with a made-up identity, without touching the user's settings."""
    identity = ("-c", "user.name=Tester", "-c", "user.email=tester@example.invalid")
    options = ("-c", "core.autocrlf=false", "-c", "commit.gpgsign=false")
    command = ["git", *identity, *options, *arguments]
    done = subprocess.run(command, cwd=project, capture_output=True, text=True, check=True)
    return done.stdout


def commit_all(project: Path, message: str = "change") -> None:
    git(project, "add", "-A")
    git(project, "commit", "-q", "--allow-empty", "-m", message)


def testscope(project: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    """Run the real command line in a separate process."""
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), PYTHONIOENCODING="utf-8")
    command = [sys.executable, "-m", "testscope", "--project", str(project), *arguments]
    return subprocess.run(
        command, env=env, capture_output=True, text=True, encoding="utf-8", timeout=280
    )


testscope.__test__ = False  # type: ignore[attr-defined]


def report_of(project: Path, *arguments: str) -> tuple[int, dict[str, Any]]:
    done = testscope(project, *arguments, "--json", "-")
    assert done.stdout, done.stderr
    return done.returncode, json.loads(done.stdout)


def new_shop(target: Path) -> Path:
    shutil.copytree(SHOP, target, ignore=shutil.ignore_patterns("target", ".testscope"))
    git(target, "init", "-q", "-b", "main")
    commit_all(target, "base")
    return target


@pytest.fixture(scope="session")
def recorded_shop(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The sample shop with a real recording, made once and shared by all workers.

    The folder name has a space on purpose.
    """
    base = tmp_path_factory.getbasetemp()
    if os.environ.get("PYTEST_XDIST_WORKER"):
        base = base.parent
    folder, ready, claim = base / "recorded shop", base / "ready", base / "claim"
    try:
        claim.touch(exist_ok=False)
    except FileExistsError:
        deadline = time.monotonic() + 270
        while not ready.exists():
            assert time.monotonic() < deadline, "another worker did not finish recording"
            time.sleep(0.2)
    else:
        try:
            new_shop(folder)
            done = testscope(folder, "record")
            (base / "record.txt").write_text(
                f"{done.returncode}\n{done.stdout}\n{done.stderr}", encoding="utf-8"
            )
        finally:
            ready.touch()
    text = (base / "record.txt").read_text(encoding="utf-8")
    assert text.startswith("0\n"), text
    return folder


@pytest.fixture
def shop(recorded_shop: Path, tmp_path: Path) -> Path:
    """A private copy of the recorded shop, free to change."""
    return Path(shutil.copytree(recorded_shop, tmp_path / "my shop"))


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """An empty Git repository."""
    folder = tmp_path / "repo"
    folder.mkdir()
    git(folder, "init", "-q", "-b", "main")
    return folder


Edit = Callable[[Path], None]
