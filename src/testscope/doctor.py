"""Check a project before the first recording, and explain problems early."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from testscope import project, store
from testscope.engine import Engine
from testscope.fingerprint import compiled_output, environment, input_files
from testscope.model import TestScopeError


@dataclass(frozen=True)
class Check:
    status: str  # ok, warning or problem
    text: str


def examine(engine: Engine) -> list[Check]:
    checks: list[Check] = []

    def attempt(success: str, action: Callable[[], object], status: str = "problem") -> bool:
        try:
            action()
        except TestScopeError as error:
            checks.append(Check(status, str(error)))
            return False
        checks.append(Check("ok", success))
        return True

    attempt(
        "The project type is supported", lambda: project.check_supported(engine.project, engine.pom)
    )
    attempt("Java and Maven work", lambda: environment(engine.maven))
    attempt(
        "Git can list the project's files",
        lambda: input_files(engine.project, engine.git, engine.config),
    )
    if attempt("The project compiles", engine.maven.compile):
        first = compiled_output(engine.project)
        engine.maven.compile()
        if compiled_output(engine.project) == first:
            checks.append(Check("ok", "Compiling twice gives identical files"))
        else:
            checks.append(
                Check(
                    "warning",
                    "Compiling twice gives different files, for example because of a timestamp. "
                    "TestScope will select too many tests",
                )
            )
    if not project.uses_default_test_names(engine.pom):
        checks.append(
            Check(
                "warning",
                "The pom has a parent or its own test filters, so a new test class will cause a "
                "full run",
            )
        )
    attempt("A valid recording exists", lambda: store.load_map(engine.state), "warning")
    return checks
