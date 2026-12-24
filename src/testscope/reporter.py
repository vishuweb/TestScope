"""Turn a Report into JSON or readable text."""

from __future__ import annotations

import unicodedata
from typing import Any

from testscope.engine import Report
from testscope.model import ClassChanges, FullReason, Pick, PickReason

REPORT_VERSION = 1

FULL_TEXT = {
    FullReason.NO_MAP: "there is no recording",
    FullReason.MAP_INVALID: "the recording cannot be trusted",
    FullReason.VERSION_MISMATCH: "the recording is from another version",
    FullReason.ENVIRONMENT_CHANGED: "Java, Maven, the system or their settings changed",
    FullReason.CLASSPATH_CHANGED: "a dependency jar changed",
    FullReason.INPUT_FILE_CHANGED: "a file that tests may read changed",
    FullReason.NEW_MAIN_CLASS: "a production class was added",
    FullReason.NEW_TEST_CLASS_UNRECOGNISED: "a new test-side class cannot be classified",
    FullReason.UNSUPPORTED_PROJECT: "the project is outside the supported scope",
    FullReason.SELECTION_TOO_LARGE: "the selection is too long for one command",
    FullReason.GIT_INPUTS_UNAVAILABLE: "the input files cannot be listed",
    FullReason.USER_FORCED: "you asked for all tests",
    FullReason.SPECIAL_CLASS_CHANGED: "a module or package description changed",
    FullReason.SELECTED_RUN_INCOMPLETE: "a selected test class did not run",
    FullReason.INTERNAL_ERROR: "the analysis failed",
}
PICK_TEXT = {
    PickReason.LOADED_CHANGED_CLASS: "loaded a class that changed",
    PickReason.CLASSPATH_SCAN: "scans the classpath, so any change may affect it",
    PickReason.UNSTABLE: "failed or was unreliable while recording",
    PickReason.ALWAYS_RUN: "always run (configured)",
    PickReason.NEW_TEST: "new test class",
    PickReason.NO_RESULT_BEFORE: "had no tests while recording, but test code changed",
}


def clean(text: str) -> str:
    """Replace control and invisible characters, which could rewrite the terminal."""
    return "".join(
        c if c == "\n" or unicodedata.category(c) not in ("Cc", "Cf", "Cs", "Zl", "Zp") else "?"
        for c in text
    )


def to_dict(report: Report) -> dict[str, Any]:
    decision, view = report.decision, report.view
    return {
        "version": REPORT_VERSION,
        "command": report.command,
        "started_at": report.started_at,
        "commit": report.commit_sha,
        "decision": "FULL" if decision.full else "SELECT",
        "full_reasons": [
            {"code": r.code.value, "name": r.code.name, "detail": r.detail}
            for r in decision.reasons
        ],
        "tests": [
            {
                "name": name,
                "reasons": [{"code": p.reason.value, "classes": list(p.classes)} for p in picks],
            }
            for name, picks in decision.tests.items()
        ],
        "recorded_test_classes": report.total,
        "class_changes": _changes(decision.changes),
        "never_loaded": list(decision.never_loaded),
        "recompiled_only": list(view.recompiled),
        "changed_methods": {name: list(found) for name, found in view.methods.items()},
        "changed_files": None
        if view.files is None
        else [{"status": f.status, "path": f.path, "old_path": f.old_path} for f in view.files],
        "notes": list(view.notes),
        "warnings": list(report.warnings),
        "possibly_uncovered_lines": report.uncovered,
        "seconds": {
            "analysis": round(report.analysis_seconds, 2),
            "tests": round(report.test_seconds, 2),
        },
        "result": _result(report),
        "ai_explanation": report.ai,
        "exit_code": int(report.exit_code),
    }


def _changes(changes: ClassChanges) -> dict[str, list[str]]:
    return {
        kind: [f"{origin}:{name}" for origin, name in getattr(changes, kind)]
        for kind in ("changed", "deleted", "added")
    }


def _result(report: Report) -> dict[str, Any] | None:
    if report.outcome is None:
        return None
    results = report.outcome.run.results if report.outcome.run else {}
    return {
        "message": report.outcome.message,
        "test_classes": [
            {
                "name": r.name,
                "tests": r.tests,
                "failed": r.failed,
                "skipped": r.skipped,
                "failures": r.failures,
                "seconds": round(r.seconds, 3),
            }
            for r in results.values()
        ],
    }


def to_text(report: Report) -> str:
    decision, view = report.decision, report.view
    lines: list[str] = []
    of_total = "" if report.total is None else f" of {report.total} recorded"
    if decision.full:
        lines.append("Decision: run ALL tests, because")
        for r in decision.reasons:
            lines.append(f"  - {FULL_TEXT[r.code]} [{r.code.value}]: {r.detail}")
    else:
        lines.append(f"Decision: run {len(decision.tests)}{of_total} test classes")
        for name, picks in decision.tests.items():
            lines.append(f"  {name}")
            lines += [f"      {_pick(pick, report)}" for pick in picks]
        if not decision.tests:
            lines.append("  No recorded test loaded anything that changed.")

    if view.files:
        lines += ["", "Files changed since the recording:"]
        for file in view.files[:20]:
            origin = f" (from {file.old_path})" if file.old_path else ""
            lines.append(f"  {file.status:<9} {file.path}{origin}")
        if len(view.files) > 20:
            lines.append(f"  and {len(view.files) - 20} more")

    if decision.never_loaded:
        lines += ["", "Possible testing gap. No recorded test loads these changed classes:"]
        lines += [f"  {name}" for name in decision.never_loaded]
        lines.append(
            "  If a class only holds constants, the tests of the classes using them are "
            "selected instead."
        )
    if report.uncovered is not None:
        lines += ["", "Changed lines that are possibly not covered (JaCoCo):"]
        lines += [
            f"  {path}: {', '.join(map(str, numbers))}"
            for path, numbers in report.uncovered.items()
        ] or ["  none found"]
    if notes := [*view.notes, *report.warnings]:
        lines += ["", *(f"Note: {note}" for note in notes)]
    if report.ai:
        lines += ["", "AI-written explanation (may be wrong; it did not influence the decision):"]
        lines.append(f"  {report.ai['summary']}")
        lines += [f"  - {item['name']}: {item['explanation']}" for item in report.ai["tests"]]
    lines += ["", *_ending(report)]
    # Text from the project or a model may contain line breaks. Mark the extra lines, so that
    # it cannot pretend to be a line of this report.
    return clean("\n".join(line.replace("\n", "\n      | ") for line in lines))


def _pick(pick: Pick, report: Report) -> str:
    text = PICK_TEXT[pick.reason]
    if not pick.classes:
        return text
    described = []
    for name in pick.classes[:5]:
        if methods := report.view.methods.get(name):
            described.append(f"{name} (changed: {', '.join(m for m in methods)})")
        elif name in report.view.recompiled:
            described.append(f"{name} (own source unchanged; compiled differently)")
        else:
            described.append(name)
    more = f" and {len(pick.classes) - 5} more" if len(pick.classes) > 5 else ""
    return f"{text}: {', '.join(described)}{more}"


def _ending(report: Report) -> list[str]:
    if report.outcome is None:
        return ["This was only a plan. No tests were run."]
    lines = []
    results = report.outcome.run.results if report.outcome.run else {}
    for result in results.values():
        if result.failed:
            lines.append(f"FAILED {result.name}: {', '.join(result.failures) or 'see Maven'}")
    lines.append(f"Result: {report.outcome.message}")
    if results:
        count = sum(result.tests for result in results.values())
        lines.append(f"Ran {count} tests in {len(results)} test classes.")
    lines.append(
        f"Time: analysis {report.analysis_seconds:.1f} s, tests {report.test_seconds:.1f} s"
    )
    return lines
