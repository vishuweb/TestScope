"""The .testscope/ folder: where it is, and whether it is safe to write into."""

from __future__ import annotations

from pathlib import Path

from testscope.model import TestScopeError

STATE_FOLDER = ".testscope"


def prepare_state_folder(project: Path) -> Path:
    """Create .testscope/, which ignores itself in Git."""
    state = project / STATE_FOLDER
    if not is_link(state):
        state.mkdir(exist_ok=True)
    check_state_folder(state)
    ignore = state / ".gitignore"
    if not ignore.is_file():
        ignore.write_text("*\n", encoding="utf-8")
    return state


def check_state_folder(state: Path) -> None:
    """Refuse links. A repository could otherwise make us overwrite files somewhere else."""
    for path in [state, *(state.iterdir() if state.is_dir() else ())]:
        if is_link(path) or (path.is_file() and path.stat().st_nlink > 1):
            raise TestScopeError(f"{path} is a link; refusing to use it. Delete it first.")


def is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()
