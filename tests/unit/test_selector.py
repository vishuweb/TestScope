"""Every safety rule, without Java. The selector is pure, so these run in milliseconds."""

from __future__ import annotations

from dataclasses import replace

import pytest

from testscope.model import Baseline, FullReason, PickReason, Snapshot, TestRecord
from testscope.selector import matches_surefire_defaults, select, test_argument

A, B, UNUSED = ("main", "p.A"), ("main", "p.B"), ("main", "p.Unused")
A_TEST, B_TEST = ("test", "p.ATest"), ("test", "p.BTest")
BASE = Snapshot(
    env={"Java version": "17"},
    classpath=(("junit.jar", "1"),),
    inputs={"pom.xml": "1"},
    classes={A: "a", B: "b", UNUSED: "u", A_TEST: "at", B_TEST: "bt"},
)
RECORDS = (
    TestRecord("p.ATest", frozenset({A, A_TEST})),
    TestRecord("p.BTest", frozenset({A, B, B_TEST})),
)
BASELINE = Baseline(BASE, RECORDS)


def with_classes(**changes: str | None) -> Snapshot:
    """Change classes: main__p_A="new" sets a hash, None deletes."""
    classes = dict(BASE.classes)
    for key, value in changes.items():
        origin, name = key.split("__")
        full = (origin, name.replace("_", ".", 1))
        if value is None:
            del classes[full]
        else:
            classes[full] = value
    return replace(BASE, classes=classes)


def codes(decision: object) -> list[FullReason]:
    return [reason.code for reason in decision.reasons]  # type: ignore[attr-defined]


def test_nothing_changed() -> None:
    decision = select(BASELINE, BASE)
    assert not decision.full
    assert decision.tests == {}


def test_changed_class_selects_the_tests_that_loaded_it() -> None:
    decision = select(BASELINE, with_classes(main__p_B="new"))
    assert list(decision.tests) == ["p.BTest"]
    assert decision.tests["p.BTest"][0].classes == ("p.B",)
    assert list(select(BASELINE, with_classes(main__p_A="new")).tests) == ["p.ATest", "p.BTest"]


def test_deleted_class_counts_as_changed() -> None:
    assert list(select(BASELINE, with_classes(main__p_B=None)).tests) == ["p.BTest"]


def test_deleted_test_is_not_selected() -> None:
    decision = select(BASELINE, with_classes(main__p_A="new", test__p_ATest=None))
    assert list(decision.tests) == ["p.BTest"]


def test_changed_class_that_no_test_loads_is_reported() -> None:
    decision = select(BASELINE, with_classes(main__p_Unused="new"))
    assert (decision.tests, decision.never_loaded) == ({}, ("p.Unused",))


@pytest.mark.parametrize(
    ("now", "code"),
    [
        (replace(BASE, env={"Java version": "21"}), FullReason.ENVIRONMENT_CHANGED),
        (replace(BASE, env={}), FullReason.ENVIRONMENT_CHANGED),
        (replace(BASE, classpath=(("junit.jar", "2"),)), FullReason.CLASSPATH_CHANGED),
        (replace(BASE, classpath=()), FullReason.CLASSPATH_CHANGED),
        (replace(BASE, inputs={"pom.xml": "2"}), FullReason.INPUT_FILE_CHANGED),
        (replace(BASE, inputs={"pom.xml": "1", "new": "1"}), FullReason.INPUT_FILE_CHANGED),
        (replace(BASE, inputs={}), FullReason.INPUT_FILE_CHANGED),
        (with_classes(main__p_New="n"), FullReason.NEW_MAIN_CLASS),
        (with_classes(main__p_A="new", **{"main__p_A$1": "n"}), FullReason.NEW_MAIN_CLASS),
        (with_classes(test__p_Helper="n"), FullReason.NEW_TEST_CLASS_UNRECOGNISED),
        (with_classes(**{"test__p_package-info": "n"}), FullReason.SPECIAL_CLASS_CHANGED),
    ],
)
def test_doubt_runs_everything(now: Snapshot, code: FullReason) -> None:
    decision = select(BASELINE, now)
    assert decision.full
    assert codes(decision) == [code]


def test_reordered_classpath_runs_everything() -> None:
    first = replace(BASE, classpath=(("a.jar", "1"), ("b.jar", "2")))
    second = replace(BASE, classpath=(("b.jar", "2"), ("a.jar", "1")))
    decision = select(replace(BASELINE, snapshot=first), second)
    assert codes(decision) == [FullReason.CLASSPATH_CHANGED]


def test_all_reasons_are_listed() -> None:
    now = replace(with_classes(main__p_New="n"), env={}, inputs={})
    assert codes(select(BASELINE, now)) == [
        FullReason.ENVIRONMENT_CHANGED,
        FullReason.INPUT_FILE_CHANGED,
        FullReason.NEW_MAIN_CLASS,
    ]


def test_new_test_class() -> None:
    now = with_classes(test__p_CTest="c")
    assert select(BASELINE, now).tests["p.CTest"][0].reason == PickReason.NEW_TEST
    custom = select(BASELINE, now, default_test_names=False)
    assert codes(custom) == [FullReason.NEW_TEST_CLASS_UNRECOGNISED]


def test_class_without_a_recorded_result() -> None:
    """It had no active test while recording. An edit there or in a parent can add one."""
    empty, helper = ("test", "p.EmptyTest"), ("test", "p.Helper")
    before = replace(BASE, classes={**BASE.classes, empty: "1", helper: "1"})
    baseline = replace(BASELINE, snapshot=before)

    def after(*changed: tuple[str, str], default: bool = True) -> object:
        now = replace(before, classes=before.classes | dict.fromkeys(changed, "new"))
        return select(baseline, now, default_test_names=default)

    for key in (empty, helper, A_TEST):
        picks = after(key).tests["p.EmptyTest"]  # type: ignore[attr-defined]
        assert [pick.reason for pick in picks] == [PickReason.NO_RESULT_BEFORE]
    assert "p.EmptyTest" not in after(B).tests  # type: ignore[attr-defined]
    for key in (empty, helper):
        assert codes(after(key, default=False)) == [FullReason.NEW_TEST_CLASS_UNRECOGNISED]
    listed = select(baseline, before, always_run=frozenset({"p.EmptyTest"}))
    assert list(listed.tests) == ["p.EmptyTest"]


def test_new_nested_test_class_comes_with_its_outer_class() -> None:
    decision = select(BASELINE, with_classes(test__p_ATest="new", **{"test__p_ATest$In": "n"}))
    assert list(decision.tests) == ["p.ATest"]


def with_record(**fields: object) -> Baseline:
    return replace(BASELINE, records=(replace(RECORDS[0], **fields), RECORDS[1]))  # type: ignore[arg-type]


def test_unstable_test_is_always_selected() -> None:
    decision = select(with_record(stable=False), BASE)
    assert [p.reason for p in decision.tests["p.ATest"]] == [PickReason.UNSTABLE]


def test_scanning_test_is_selected_for_any_class_change() -> None:  # TC-20
    baseline = with_record(scans_classpath=True)
    assert select(baseline, BASE).tests == {}
    for now in (with_classes(main__p_Unused="new"), with_classes(main__p_Unused=None)):
        assert list(select(baseline, now).tests) == ["p.ATest"]


def test_always_run() -> None:  # TC-33
    decision = select(BASELINE, BASE, always_run=frozenset({"p.BTest", "p.Unknown"}))
    assert [p.reason for p in decision.tests["p.BTest"]] == [PickReason.ALWAYS_RUN]
    assert len(decision.tests) == 1


def test_selection_too_long_for_one_command() -> None:  # TC-44
    now = with_classes(main__p_A="new")
    assert codes(select(BASELINE, now, max_argument=10)) == [FullReason.SELECTION_TOO_LARGE]
    exact = len(test_argument(["p.ATest", "p.BTest"]))
    assert not select(BASELINE, now, max_argument=exact).full


def test_same_name_in_main_and_test_is_kept_apart() -> None:
    twin = ("test", "p.A")
    before = replace(BASE, classes={**BASE.classes, twin: "t"})
    after = replace(before, classes={**before.classes, twin: "new"})
    record = TestRecord("p.ATest", frozenset({twin, A_TEST}))
    decision = select(Baseline(before, (record, RECORDS[1])), after)
    assert list(decision.tests) == ["p.ATest"]


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("p.FooTest", True),
        ("p.TestFoo", True),
        ("FooTests", True),
        ("p.FooTestCase", True),
        ("p.FooIT", False),
        ("p.FooSpec", False),
        ("test.Helper", False),
    ],
)
def test_surefire_name_patterns(name: str, expected: bool) -> None:
    assert matches_surefire_defaults(name) is expected


def test_maven_argument() -> None:
    assert test_argument(["b.B", "a.A"]) == "a/A,b/B"
