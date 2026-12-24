"""Run other programs safely: argument lists only, with a time limit on the whole tree."""

from __future__ import annotations

import contextlib
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from testscope.model import TestScopeError

# Credentials TestScope itself may use. They are not passed on to the analysed project.
PRIVATE_PREFIX = "ANTHROPIC_"
_SECRET_NAME = re.compile(r"TOKEN|SECRET|PASSW|PWD$|KEY|CREDENTIAL", re.IGNORECASE)


@dataclass(frozen=True)
class Result:
    code: int
    output: str
    seconds: float
    timed_out: bool = False
    errors: str = ""  # filled only with separate_errors=True


def find_program(name: str, forbidden: Path) -> str:
    """Find a program on PATH, never inside the analysed project.

    Windows searches the current folder first, so a repository could otherwise supply its own
    "git.exe" or "mvn.cmd".
    """
    endings = os.environ.get("PATHEXT", ".EXE;.CMD;.BAT").split(";") if os.name == "nt" else [""]
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        folder = Path(entry.strip('"'))
        if not entry or not folder.is_absolute() or _inside(folder, forbidden):
            continue
        for ending in endings:
            candidate = folder / (name + ending.lower())
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return str(candidate)
    raise TestScopeError(f"'{name}' was not found on PATH")


def _inside(folder: Path, parent: Path) -> bool:
    try:
        return folder.resolve().is_relative_to(parent.resolve())
    except OSError:
        return True


def child_environment(extra: Mapping[str, str] | None = None) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(PRIVATE_PREFIX)}
    return env | dict(extra or {})


def redact(text: str) -> str:
    """Hide the values of variables such as REPO_PASSWORD, which build tools can print."""
    secrets = {v for k, v in os.environ.items() if _SECRET_NAME.search(k) and len(v) >= 6}
    for value in sorted(secrets, key=len, reverse=True):
        text = text.replace(value, "***")
    return text


def run(
    command: Sequence[str],
    cwd: Path,
    *,
    timeout: float,
    env: Mapping[str, str] | None = None,
    separate_errors: bool = False,
) -> Result:
    """Run a command and collect its output. On timeout the whole process tree is stopped."""
    started = time.monotonic()
    # A file rather than a pipe: a surviving grandchild could hold a pipe open for ever.
    with tempfile.TemporaryFile() as sink, tempfile.TemporaryFile() as error_sink:
        process = subprocess.Popen(
            list(command),
            cwd=cwd,
            env=child_environment(env),
            stdin=subprocess.DEVNULL,
            stdout=sink,
            stderr=error_sink if separate_errors else subprocess.STDOUT,
            start_new_session=os.name != "nt",
        )
        timed_out = False
        try:
            process.wait(timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            _stop_tree(process)
        except BaseException:  # for example Ctrl+C: leave nothing running
            _stop_tree(process)
            raise
        sink.seek(0)
        error_sink.seek(0)
        output = sink.read().decode("utf-8", errors="replace")
        problems = error_sink.read().decode("utf-8", errors="replace")
    seconds = time.monotonic() - started
    return Result(process.returncode, output, seconds, timed_out, problems)


def _stop_tree(process: subprocess.Popen[bytes]) -> None:
    if sys.platform == "win32":
        taskkill = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32" / "taskkill.exe"
        subprocess.run(
            [str(taskkill), "/T", "/F", "/PID", str(process.pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    else:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
    try:
        process.wait(10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(10)
