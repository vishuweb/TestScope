"""A five-minute demonstration on a temporary copy of the sample shop.

python scripts/demo.py            stops before each step, for presenting
python scripts/demo.py --no-wait  runs straight through
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from functools import partial
from pathlib import Path

ROOT = Path(__file__).parents[1]
print = partial(print, flush=True)  # keep our text in order with the output of testscope
MAIN = "src/main/java/com/shop"

STEPS = [
    (
        "1. A bug in Discount.apply. Two tests load Discount, so two of twelve run.",
        f"{MAIN}/pricing/Discount.java",
        "cents - cents",
        "cents + cents",
        "run",
    ),
    (
        "2. A constant changes from 5000 to 6000. Java copies constants into the classes that use\n"
        "   them, so ShippingTest is affected although it never loads PriceRules.",
        f"{MAIN}/pricing/PriceRules.java",
        "FROM = 5000",
        "FROM = 6000",
        "run",
    ),
    (
        "3. A class changes that no test loads. Nothing runs, but the gap is reported.",
        f"{MAIN}/tool/LegacyExport.java",
        "legacy;",
        "old;",
        "run",
    ),
    (
        "4. A resource file changes. Any test could read it, so everything runs.",
        "src/main/resources/tax.properties",
        "standard=20",
        "standard=21",
        "run",
    ),
]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-wait", action="store_true")
    options = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="shop-demo-", ignore_cleanup_errors=True) as name:
        project = Path(name) / "shop"
        skip = shutil.ignore_patterns("target", ".testscope")
        shutil.copytree(ROOT / "examples" / "shop", project, ignore=skip)
        for command in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "base"]):
            identity = ["-c", "user.name=Demo", "-c", "user.email=demo@example.invalid"]
            settings = [*identity, "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false"]
            subprocess.run(["git", *settings, *command], cwd=project, check=True)
        print("Recording which classes each test loads (about 3 seconds per test class) ...")
        if testscope(project, "record") != 0:
            return 1
        for title, path, old, new, command in STEPS:
            print(f"\n{'=' * 78}\n{title}\n{'=' * 78}")
            if not options.no_wait:
                input("Press Enter to run it. ")
            file = project / path
            original = file.read_text(encoding="utf-8")
            assert old in original
            file.write_text(original.replace(old, new), encoding="utf-8", newline="\n")
            testscope(project, command)
            file.write_text(original, encoding="utf-8", newline="\n")
        print(f"\n{'=' * 78}\nHistory\n{'=' * 78}")
        testscope(project, "history")
    return 0


def testscope(project: Path, *arguments: str) -> int:
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
    command = [sys.executable, "-m", "testscope", "--project", str(project), *arguments]
    return subprocess.run(command, env=env).returncode


if __name__ == "__main__":
    raise SystemExit(main())
