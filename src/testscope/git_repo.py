"""Everything TestScope asks Git for.

Only `list_files` can influence the decision, by listing which files to fingerprint. The diff
functions exist to make reports readable. Selection never depends on Git history.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from testscope.model import CannotSelect, FullReason, TestScopeError
from testscope.process import Result, find_program, run

_SHA = re.compile(r"[0-9a-f]{40}([0-9a-f]{24})?")
_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")
# Settings a repository could use to start its own programs when we only want to read.
_SAFE = (
    "-c",
    "core.fsmonitor=false",
    "-c",
    "core.hooksPath=",
    "-c",
    "core.quotePath=false",
    "-c",
    # Files committed inside a project folder could otherwise pose as a repository.
    "safe.bareRepository=explicit",
    "--no-pager",
)
_STATUS = {"A": "added", "M": "modified", "D": "deleted", "R": "renamed", "T": "modified"}


@dataclass(frozen=True)
class FileChange:
    status: str  # added, modified, deleted, renamed or untracked
    path: str
    old_path: str = ""


class Git:
    def __init__(self, project: Path) -> None:
        self.project = project
        self._program: str | None = None

    def _run(self, *arguments: str, cwd: Path | None = None) -> Result:
        if self._program is None:
            self._program = find_program("git", self.project)
        environment = {"GIT_OPTIONAL_LOCKS": "0", "LC_ALL": "C"}
        command = [self._program, *_SAFE, *arguments]
        # Git prints harmless warnings, for example about line endings. Keep them out of the data.
        return run(command, cwd or self.project, timeout=60, env=environment, separate_errors=True)

    def root(self) -> Path:
        """The top folder of the repository, or CannotSelect(R11)."""
        try:
            result = self._run("rev-parse", "--show-toplevel")
        except TestScopeError as error:
            raise CannotSelect(FullReason.GIT_INPUTS_UNAVAILABLE, str(error)) from error
        if result.code != 0 or not result.output.strip():
            reason = (result.errors.strip().splitlines() or ["git failed"])[0]
            raise CannotSelect(FullReason.GIT_INPUTS_UNAVAILABLE, reason)
        return Path(result.output.rstrip("\r\n"))

    def list_files(self, root: Path) -> list[str]:
        """Tracked files plus new files that are not ignored, relative to the root."""
        result = self._run("ls-files", "-z", "--cached", "--others", "--exclude-standard", cwd=root)
        if result.code != 0 or result.timed_out:
            raise CannotSelect(FullReason.GIT_INPUTS_UNAVAILABLE, "git ls-files failed")
        return sorted({name for name in result.output.split("\0") if name})

    def deleted_files(self, root: Path) -> set[str]:
        """Tracked files that are gone from the working folder."""
        result = self._run("ls-files", "-z", "--deleted", cwd=root)
        if result.code != 0:
            raise CannotSelect(FullReason.GIT_INPUTS_UNAVAILABLE, "git ls-files failed")
        return {name for name in result.output.split("\0") if name}

    def head(self) -> str:
        """The current commit, or an empty string in a repository without commits."""
        result = self._run("rev-parse", "--verify", "--quiet", "HEAD")
        sha = result.output.strip()
        return sha if result.code == 0 and _SHA.fullmatch(sha) else ""

    def has_uncommitted_changes(self) -> bool:
        result = self._run("status", "--porcelain", "-z")
        return result.code != 0 or bool(result.output)

    def changes_since(self, commit: str) -> list[FileChange] | None:
        """Files that differ between a commit and the working folder. None if unknown."""
        if not _SHA.fullmatch(commit):
            return None
        diff = self._run(
            "diff", "--name-status", "-z", "-M", "--no-ext-diff", "--no-textconv", commit, "--"
        )
        if diff.code != 0:
            return None  # for example a shallow clone without that commit
        found = _parse_name_status(diff.output)
        others = self._run("ls-files", "-z", "--others", "--exclude-standard", "--full-name", ":/")
        if others.code == 0:
            found += [FileChange("untracked", name) for name in others.output.split("\0") if name]
        return sorted(found, key=lambda change: change.path)

    def changed_lines(self, commit: str, path: str) -> list[range] | None:
        """Line ranges in the current version of a file that differ from the commit."""
        patch = self.patch(commit, [path])
        if patch is None:
            return None
        ranges = []
        for line in patch.splitlines():
            if match := _HUNK.match(line):
                start, count = int(match[1]), int(match[2] or 1)
                # A pure deletion has count 0; point at the line it happened after.
                ranges.append(range(max(start, 1), max(start, 1) + max(count, 1)))
        return ranges

    def patch(self, commit: str, paths: list[str]) -> str | None:
        """The text diff for some files, given relative to the repository root."""
        if not _SHA.fullmatch(commit):
            return None
        specs = [f":(top,literal){path}" for path in paths]
        options = ("--unified=0", "--no-color", "--no-ext-diff", "--no-textconv")
        result = self._run("diff", *options, commit, "--", *specs)
        return result.output if result.code == 0 else None


def _parse_name_status(output: str) -> list[FileChange]:
    fields = iter(output.split("\0"))
    found = []
    for status in fields:
        if not status:
            continue
        path = next(fields, "")
        kind = _STATUS.get(status[0], "modified")
        if status[0] in "RC":
            found.append(FileChange(kind, next(fields, ""), old_path=path))
        else:
            found.append(FileChange(kind, path))
    return found
