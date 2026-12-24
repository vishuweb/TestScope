"""One TestScope run at a time per project."""

from __future__ import annotations

import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from testscope.model import TestScopeError

# Lock one byte far past the text, so that the process id in the file stays readable on Windows.
_OFFSET = 1 << 20


@contextmanager
def project_lock(folder: Path) -> Iterator[None]:
    """Hold an operating-system lock. It disappears with its process, so it is never stale."""
    path = folder / "lock"
    handle = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            _acquire(handle)
        except OSError:
            owner = os.pread(handle, 20, 0) if hasattr(os, "pread") else _read(handle)
            who = owner.decode("ascii", "replace").strip() or "unknown"
            raise TestScopeError(
                f"Another TestScope run is using this project (process {who}). Try again later."
            ) from None
        os.ftruncate(handle, 0)
        os.lseek(handle, 0, os.SEEK_SET)
        os.write(handle, str(os.getpid()).encode())
        yield
    finally:
        os.close(handle)


def _read(handle: int) -> bytes:
    os.lseek(handle, 0, os.SEEK_SET)
    return os.read(handle, 20)


if sys.platform == "win32":
    import msvcrt

    def _acquire(handle: int) -> None:
        os.lseek(handle, _OFFSET, os.SEEK_SET)
        msvcrt.locking(handle, msvcrt.LK_NBLCK, 1)

else:
    import fcntl

    def _acquire(handle: int) -> None:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
