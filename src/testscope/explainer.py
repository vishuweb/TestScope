"""Make a decision readable: changed files and method names.

This runs after the decision and nothing here flows back into it. Every failure only makes
the explanation shorter.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from testscope.git_repo import FileChange, Git
from testscope.model import Baseline, Decision, top_level

if TYPE_CHECKING:
    from tree_sitter import Node

_METHODS = ("method_declaration", "constructor_declaration", "compact_constructor_declaration")
_TYPES = (
    "class_declaration",
    "interface_declaration",
    "enum_declaration",
    "record_declaration",
    "annotation_type_declaration",
)


@dataclass(frozen=True)
class ChangeView:
    files: tuple[FileChange, ...] | None = None  # None: Git could not tell
    methods: dict[str, tuple[str, ...]] = field(default_factory=dict)  # class name -> methods
    recompiled: tuple[str, ...] = ()  # changed classes whose own source did not change
    notes: tuple[str, ...] = ()


def describe_changes(project: Path, git: Git, baseline: Baseline, decision: Decision) -> ChangeView:
    changes = git.changes_since(baseline.commit_sha) if baseline.commit_sha else None
    if changes is None:
        note = "Changed files are not listed: the recorded commit is not available in Git."
        return ChangeView(notes=(note,))
    root = git.root()
    prefix = project.resolve().relative_to(root.resolve()).as_posix()
    prefix = "" if prefix == "." else f"{prefix}/"
    touched = {change.path for change in changes}

    methods: dict[str, tuple[str, ...]] = {}
    recompiled = []
    for origin, name in decision.changes.changed:
        source = f"{prefix}src/{origin}/java/{top_level(name).replace('.', '/')}.java"
        if source not in touched:
            if not baseline.dirty and (root / source).is_file():
                recompiled.append(name)
            continue
        if name != top_level(name):
            continue
        lines = git.changed_lines(baseline.commit_sha, source)
        if lines and (found := changed_methods((root / source).read_bytes(), lines)):
            methods[name] = found
    notes = []
    if baseline.dirty:
        notes.append(
            "The map was recorded with uncommitted changes, so this file list is approximate."
        )
    return ChangeView(tuple(changes), methods, tuple(recompiled), tuple(notes))


def changed_methods(source: bytes, lines: Iterable[range]) -> tuple[str, ...]:
    """Names of methods that overlap the changed lines, or nothing if parsing fails."""
    try:
        import tree_sitter_java
        from tree_sitter import Language, Parser

        tree = Parser(Language(tree_sitter_java.language())).parse(source)
        methods = list(_methods(tree.root_node))
    except Exception:  # display only: any parser problem means "no names"
        return ()
    wanted = list(lines)
    found = [
        name
        for name, first, last in methods
        if any(changed.start <= last and first < changed.stop for changed in wanted)
    ]
    return tuple(dict.fromkeys(found))


def _methods(root: Node) -> Iterator[tuple[str, int, int]]:
    """Yield (Type.method, first line, last line), with lines counted from 1."""
    stack: list[tuple[Node, str]] = [(root, "")]
    while stack:
        node, owner = stack.pop()
        name_node = node.child_by_field_name("name")
        name = (name_node.text or b"").decode("utf-8", "replace") if name_node else ""
        if node.type in _TYPES:
            owner = f"{owner}.{name}" if owner else name
        elif node.type in _METHODS and name:
            yield f"{owner}.{name}", node.start_point[0] + 1, node.end_point[0] + 1
        stack.extend((child, owner) for child in reversed(node.children))
