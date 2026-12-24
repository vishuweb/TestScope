"""Data shared by all modules. Nothing here reads files or runs programs."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum, StrEnum

# A class is identified by where it was compiled to ("main" or "test") and its name.
# The same name can exist in both places.
ClassKey = tuple[str, str]


class ExitCode(IntEnum):
    OK = 0
    TESTS_FAILED = 1
    BUILD_FAILED = 2
    TOOL_ERROR = 3


class FullReason(StrEnum):
    """Why every test is run. docs/ARCHITECTURE.md lists the codes."""

    NO_MAP = "R01"
    MAP_INVALID = "R02"
    VERSION_MISMATCH = "R03"
    ENVIRONMENT_CHANGED = "R04"
    CLASSPATH_CHANGED = "R05"
    INPUT_FILE_CHANGED = "R06"
    NEW_MAIN_CLASS = "R07"
    NEW_TEST_CLASS_UNRECOGNISED = "R08"
    UNSUPPORTED_PROJECT = "R09"
    SELECTION_TOO_LARGE = "R10"
    GIT_INPUTS_UNAVAILABLE = "R11"
    USER_FORCED = "R12"
    SPECIAL_CLASS_CHANGED = "R13"
    SELECTED_RUN_INCOMPLETE = "R14"
    INTERNAL_ERROR = "R15"


class PickReason(StrEnum):
    """Why one test class was selected."""

    LOADED_CHANGED_CLASS = "loaded_changed_class"
    CLASSPATH_SCAN = "classpath_scan"
    UNSTABLE = "unstable"
    ALWAYS_RUN = "always_run"
    NEW_TEST = "new_test"
    NO_RESULT_BEFORE = "no_result_before"


class TestScopeError(Exception):
    """An expected problem. It is shown to the user without a traceback."""

    __test__ = False

    exit_code = ExitCode.TOOL_ERROR


class BuildFailed(TestScopeError):
    """The project does not compile."""

    exit_code = ExitCode.BUILD_FAILED


class CannotSelect(TestScopeError):
    """Selection is not safe or not possible, so every test must run."""

    def __init__(self, code: FullReason, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class Snapshot:
    """Everything a test result may depend on, reduced to fingerprints."""

    env: dict[str, str]
    classpath: tuple[tuple[str, str], ...]  # (jar name, sha256), in classpath order
    inputs: dict[str, str]
    classes: dict[ClassKey, str]


@dataclass(frozen=True)
class TestRecord:
    """What recording learned about one test class."""

    __test__ = False  # tells pytest that this is not a test

    name: str
    loads: frozenset[ClassKey]
    tests_run: int = 1
    passed: bool = True
    stable: bool = True
    scans_classpath: bool = False
    duration_ms: int = 0


@dataclass(frozen=True)
class Baseline:
    """A complete recording."""

    snapshot: Snapshot
    records: tuple[TestRecord, ...]
    created_at: str = ""
    commit_sha: str = ""
    dirty: bool = False


@dataclass(frozen=True)
class Pick:
    reason: PickReason
    classes: tuple[str, ...] = ()


@dataclass(frozen=True)
class Fallback:
    code: FullReason
    detail: str


@dataclass(frozen=True)
class ClassChanges:
    changed: tuple[ClassKey, ...] = ()
    deleted: tuple[ClassKey, ...] = ()
    added: tuple[ClassKey, ...] = ()


@dataclass(frozen=True)
class Decision:
    """Either a list of tests with reasons, or "run everything" with reasons."""

    full: bool
    tests: dict[str, tuple[Pick, ...]] = field(default_factory=dict)
    reasons: tuple[Fallback, ...] = ()
    changes: ClassChanges = ClassChanges()
    never_loaded: tuple[str, ...] = ()

    @staticmethod
    def run_all(code: FullReason, detail: str) -> Decision:
        return Decision(full=True, reasons=(Fallback(code, detail),))


def top_level(name: str) -> str:
    """Outer$Inner -> Outer. JUnit nested tests belong to their top-level class."""
    return name.split("$", 1)[0]
