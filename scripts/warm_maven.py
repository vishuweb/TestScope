"""Download everything the integration tests need, one Maven process at a time."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from testscope.build_maven import DEPENDENCY_PLUGIN, JACOCO_VERSION

SHOP = Path(__file__).parents[1] / "examples" / "shop"


def main() -> None:
    maven = shutil.which("mvn")
    if maven is None:
        raise SystemExit("Maven is not on PATH")
    agent = f"-Dartifact=org.jacoco:org.jacoco.agent:{JACOCO_VERSION}:jar:runtime"
    steps = (
        ["clean", "test", f"{DEPENDENCY_PLUGIN}:build-classpath"],
        [f"{DEPENDENCY_PLUGIN}:copy", agent, "-DoutputDirectory=target/warm"],
        [f"org.jacoco:jacoco-maven-plugin:{JACOCO_VERSION}:report"],
    )
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        project = shutil.copytree(SHOP, Path(folder) / "shop")
        for step in steps:
            subprocess.run([maven, "-B", "-ntp", "-q", *step], cwd=project, check=True)


if __name__ == "__main__":
    main()
