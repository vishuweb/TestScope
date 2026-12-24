"""Read testscope.toml. Unknown or wrong settings are errors, never silently ignored."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from testscope.model import TestScopeError

FILE_NAME = "testscope.toml"
CLASS_NAME = re.compile(r"[A-Za-z_$][\w$]*(\.[A-Za-z_$][\w$]*)*", re.ASCII)


@dataclass(frozen=True)
class Config:
    ignore: tuple[str, ...] = ()
    extra_inputs: tuple[str, ...] = ()
    always_run: frozenset[str] = frozenset()
    timeout_seconds: int = 900


def load(project: Path) -> Config:
    path = project / FILE_NAME
    if not path.is_file():
        return Config()
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        raise TestScopeError(f"Cannot read {FILE_NAME}: {error}") from error
    unknown = sorted(data.keys() - Config.__dataclass_fields__.keys())
    if unknown:
        raise TestScopeError(f"Unknown setting in {FILE_NAME}: {', '.join(unknown)}")

    always_run = _strings(data, "always_run")
    for name in always_run:
        if not CLASS_NAME.fullmatch(name):
            raise TestScopeError(f"always_run must hold full class names, not {name!r}")
    extra = _strings(data, "extra_inputs")
    for pattern in extra:
        if PurePosixPath(pattern).is_absolute() or Path(pattern).is_absolute() or not pattern:
            raise TestScopeError(f"extra_inputs must be relative paths, not {pattern!r}")
    timeout = data.get("timeout_seconds", Config.timeout_seconds)
    if not isinstance(timeout, int) or isinstance(timeout, bool) or timeout <= 0:
        raise TestScopeError("timeout_seconds must be a positive whole number")
    return Config(_strings(data, "ignore"), extra, frozenset(always_run), timeout)


def _strings(data: dict[str, Any], key: str) -> tuple[str, ...]:
    value = data.get(key, [])
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise TestScopeError(f"{key} must be a list of text values")
    return tuple(value)
