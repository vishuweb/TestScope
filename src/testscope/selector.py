"""The decision. This module is pure: same inputs, same answer, no files, no processes.

Why skipping is safe, in short: code cannot run before its class is loaded. If none of the
classes a test loaded have changed, and neither have its input files or environment, the test
runs the same code as when it was recorded. docs/ARCHITECTURE.md has the
full argument, and docs/KNOWN_LIMITATIONS.md says where it stops holding.
"""

from __future__ import annotations

from collections.abc import Iterable

from testscope.model import (
    Baseline,
    ClassChanges,
    ClassKey,
    Decision,
    Fallback,
    FullReason,
    Pick,
    PickReason,
    Snapshot,
    top_level,
)

SPECIAL_CLASSES = ("module-info", "package-info")
# The length of the comma-separated list passed to Maven. mvn.cmd is a batch file, and
# Windows limits its whole command line to 8191 characters.
MAX_TEST_ARGUMENT = 6000


def test_argument(names: Iterable[str]) -> str:
    """Build Surefire's -Dtest value: com.shop.OrderTest -> com/shop/OrderTest."""
    return ",".join(name.replace(".", "/") for name in sorted(names))


test_argument.__test__ = False  # type: ignore[attr-defined]  # not a pytest test


def matches_surefire_defaults(name: str) -> bool:
    """Surefire's documented default patterns: Test*, *Test, *Tests, *TestCase."""
    simple = name.rsplit(".", 1)[-1]
    return simple.startswith("Test") or simple.endswith(("Test", "Tests", "TestCase"))


def compare_classes(before: dict[ClassKey, str], now: dict[ClassKey, str]) -> ClassChanges:
    return ClassChanges(
        changed=tuple(sorted(k for k in before.keys() & now.keys() if before[k] != now[k])),
        deleted=tuple(sorted(before.keys() - now.keys())),
        added=tuple(sorted(now.keys() - before.keys())),
    )


def select(
    baseline: Baseline,
    current: Snapshot,
    *,
    always_run: frozenset[str] = frozenset(),
    default_test_names: bool = True,
    max_argument: int = MAX_TEST_ARGUMENT,
) -> Decision:
    """Decide which test classes to run.

    always_run: test classes the user wants in every run.
    default_test_names: True if the project uses Surefire's default test name patterns.
    """
    before = baseline.snapshot
    changes = compare_classes(before.classes, current.classes)
    fallbacks = [
        *_environment_fallbacks(before, current),
        *_class_fallbacks(changes, default_test_names, _unrecorded(baseline, current)),
    ]
    never_loaded = _never_loaded(baseline, changes)
    if fallbacks:
        return Decision(
            full=True, reasons=tuple(fallbacks), changes=changes, never_loaded=never_loaded
        )

    tests = _pick_tests(baseline, current, changes, always_run)
    if len(test_argument(tests)) > max_argument:
        detail = f"{len(tests)} selected test classes do not fit in one Maven command"
        return Decision(
            full=True,
            reasons=(Fallback(FullReason.SELECTION_TOO_LARGE, detail),),
            changes=changes,
            never_loaded=never_loaded,
        )
    return Decision(full=False, tests=tests, changes=changes, never_loaded=never_loaded)


def _environment_fallbacks(before: Snapshot, now: Snapshot) -> list[Fallback]:
    found = []
    if names := _differing(before.env, now.env):
        found.append(Fallback(FullReason.ENVIRONMENT_CHANGED, _shorten(names)))
    if before.classpath != now.classpath:
        jars = sorted({name for name, _ in set(before.classpath) ^ set(now.classpath)})
        found.append(Fallback(FullReason.CLASSPATH_CHANGED, _shorten(jars) or "order changed"))
    if paths := _differing(before.inputs, now.inputs):
        found.append(Fallback(FullReason.INPUT_FILE_CHANGED, _shorten(paths)))
    return found


def _class_fallbacks(
    changes: ClassChanges, default_test_names: bool, unrecorded: set[str]
) -> list[Fallback]:
    found = []
    touched = changes.changed + changes.deleted + changes.added
    if special := [name for _, name in touched if name.endswith(SPECIAL_CLASSES)]:
        found.append(Fallback(FullReason.SPECIAL_CLASS_CHANGED, _shorten(special)))

    # A class that did not exist while recording can still matter: Class.forName may now
    # succeed, or a framework may discover it. The map cannot know that.
    if new_main := [name for origin, name in changes.added if origin == "main"]:
        found.append(Fallback(FullReason.NEW_MAIN_CLASS, _shorten(new_main)))

    unclear = [
        name
        for name in _new_test_classes(changes)
        if not (default_test_names and matches_surefire_defaults(name))
    ]
    if not default_test_names:
        # It may be a helper, or a test that was filtered out until now. We cannot tell.
        edited = {top_level(name) for origin, name in changes.changed if origin == "test"}
        unclear += sorted(edited & unrecorded)
    if unclear:
        found.append(Fallback(FullReason.NEW_TEST_CLASS_UNRECOGNISED, _shorten(unclear)))
    return found


def _new_test_classes(changes: ClassChanges) -> list[str]:
    """New top-level classes in the test folder. A new nested class changes its outer class."""
    return [
        name
        for origin, name in changes.added
        if origin == "test" and name == top_level(name) and not name.endswith(SPECIAL_CLASSES)
    ]


def _unrecorded(baseline: Baseline, current: Snapshot) -> set[str]:
    """Test-side classes that existed while recording but reported no result.

    Most are helpers. Others are test classes without any active test, which an edit to them
    or to a parent class can change.
    """
    recorded = {record.name for record in baseline.records}
    return {
        name
        for origin, name in current.classes.keys() & baseline.snapshot.classes.keys()
        if origin == "test"
        and name == top_level(name)
        and name not in recorded
        and not name.endswith(SPECIAL_CLASSES)
    }


def _pick_tests(
    baseline: Baseline, current: Snapshot, changes: ClassChanges, always_run: frozenset[str]
) -> dict[str, tuple[Pick, ...]]:
    gone_or_changed = set(changes.changed) | set(changes.deleted)
    anything_changed = bool(gone_or_changed or changes.added)
    picks: dict[str, tuple[Pick, ...]] = {}
    for record in baseline.records:
        if ("test", record.name) not in current.classes:
            continue  # the test class itself was deleted
        found = []
        if hit := sorted({name for _, name in record.loads & gone_or_changed}):
            found.append(Pick(PickReason.LOADED_CHANGED_CLASS, tuple(hit)))
        if record.scans_classpath and anything_changed:
            found.append(Pick(PickReason.CLASSPATH_SCAN))
        if not record.stable:
            found.append(Pick(PickReason.UNSTABLE))
        if record.name in always_run:
            found.append(Pick(PickReason.ALWAYS_RUN))
        if found:
            picks[record.name] = tuple(found)
    for name in _new_test_classes(changes):
        picks[name] = (Pick(PickReason.NEW_TEST),)
    test_code_changed = any(origin == "test" for origin, _ in (*gone_or_changed, *changes.added))
    for name in _unrecorded(baseline, current):
        if name in always_run:
            picks[name] = (Pick(PickReason.ALWAYS_RUN),)
        elif test_code_changed and matches_surefire_defaults(name):
            picks[name] = (Pick(PickReason.NO_RESULT_BEFORE),)
    return dict(sorted(picks.items()))


def _never_loaded(baseline: Baseline, changes: ClassChanges) -> tuple[str, ...]:
    """Changed production classes that no recorded test loaded: a possible testing gap."""
    loaded: set[ClassKey] = set().union(*(r.loads for r in baseline.records))
    return tuple(
        name
        for origin, name in changes.changed
        if origin == "main" and (origin, name) not in loaded
    )


def _differing(before: dict[str, str], now: dict[str, str]) -> list[str]:
    return sorted(k for k in before.keys() | now.keys() if before.get(k) != now.get(k))


def _shorten(names: list[str], limit: int = 5) -> str:
    text = ", ".join(names[:limit])
    return text if len(names) <= limit else f"{text} and {len(names) - limit} more"
