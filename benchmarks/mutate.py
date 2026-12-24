"""Plant small bugs in Java source: one changed operator or literal at a time."""

from __future__ import annotations

import random
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import tree_sitter_java
from tree_sitter import Language, Node, Parser

SWAPS = {
    "+": "-", "-": "+", "*": "/", "/": "*", "%": "*",
    "<": "<=", "<=": "<", ">": ">=", ">=": ">",
    "==": "!=", "!=": "==", "&&": "||", "||": "&&",
    "true": "false", "false": "true",
}  # fmt: skip


@dataclass(frozen=True)
class Mutant:
    file: str
    line: int
    start: int
    end: int
    old: str
    new: str

    def apply(self, project: Path) -> None:
        path = project / self.file
        data = path.read_bytes()
        assert data[self.start : self.end] == self.old.encode()
        path.write_bytes(data[: self.start] + self.new.encode() + data[self.end :])


def find_mutants(project: Path) -> list[Mutant]:
    parser = Parser(Language(tree_sitter_java.language()))
    found = []
    for file in sorted((project / "src/main/java").rglob("*.java")):
        name = file.relative_to(project).as_posix()
        for node, new in _candidates(parser.parse(file.read_bytes()).root_node):
            old = (node.text or b"").decode()
            line = node.start_point[0] + 1
            found.append(Mutant(name, line, node.start_byte, node.end_byte, old, new))
    return found


def _candidates(root: Node) -> Iterator[tuple[Node, str]]:
    stack = [root]
    while stack:
        node = stack.pop()
        stack.extend(node.children)
        text = (node.text or b"").decode("utf-8", "replace")
        if node.type == "binary_expression":
            operator = node.child_by_field_name("operator")
            if operator and operator.type in SWAPS:
                yield operator, SWAPS[operator.type]
        elif node.type in ("true", "false"):
            yield node, SWAPS[node.type]
        elif node.type == "decimal_integer_literal" and text.isdigit():
            yield node, str(int(text) + 1)


def sample(mutants: list[Mutant], count: int, seed: int) -> list[Mutant]:
    """A reproducible random choice, in a stable order."""
    chosen = random.Random(seed).sample(mutants, min(count, len(mutants)))
    return sorted(chosen, key=lambda m: (m.file, m.start))
