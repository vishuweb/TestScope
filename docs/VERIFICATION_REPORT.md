# Verification report

24 December 2026. Only checks that were really run are listed as passed.

## Environment

| | Windows | Linux |
|---|---|---|
| System | Windows 11, 7.7 GB memory | Docker container from `maven:3.9-eclipse-temurin-17` |
| Java | JetBrains JDK 17.0.11 | Temurin 17.0.20.1 |
| Maven | 3.10.3 | 3.9.16 |
| Python | 3.12.10 | 3.12.3 |

## Results

| Check | Windows | Linux |
|---|---|---|
| Ruff, formatting, Mypy strict (23 files) | Passed | Passed in GitHub Actions |
| Unit tests | 164 passed, 1 skipped | 164 passed, 1 skipped |
| Integration tests with real Maven | 67 passed | 67 passed |
| Matrix cases with an automated test (`scripts/check_matrix.py`) | 63 of 64 | — |
| Demonstration (`scripts/demo.py`) | Ran; all four decisions as described | Not run |
| New virtual environment, installed as the README says; unit tests, Ruff, Mypy | Passed | Not run |
| Docker image: `doctor`, `record`, `run` on the shop | — | Worked; the planted bug was found |
| Benchmarks | [Evaluation](EVALUATION.md) | Not run |

The skipped tests need something the system does not have: Windows junctions on Linux, and the right to create symbolic links on Windows. Each runs on the other system.

## GitHub Actions

The [first run](https://github.com/vishuweb/TestScope/actions/runs/51586337174) of the CI workflow, for commit `f5207f1`, passed on `ubuntu-latest` and `windows-latest`: Ruff, formatting, Mypy, unit tests and integration tests. It took about 3 minutes on Linux and 11 on Windows. Afterwards the actions were updated and pinned to commit ids. The [list of runs](https://github.com/vishuweb/TestScope/actions/workflows/ci.yml) shows the current state.

## Independent reviews

Three separate reviews by AI agents that had not written the code: correctness, security and documentation. They were not done by a person. The first two found problems that all tests had missed, among them two realistic ways to skip a failing test and three ways to sneak in a forged map. The serious findings were fixed and given regression tests. The remaining ones are in [Known limitations](KNOWN_LIMITATIONS.md).

## Not verified

| Item | State |
|---|---|
| Example workflow for other projects (`examples/ci/testscope.yml`) | Written, never run |
| AI explanation with the real service | Never called: it needs credentials and costs money. Tested with a simulated provider and with `--ai-preview` |
| Java versions other than 17 | Not tested |
| macOS | Not tested |
| Spring, mocking libraries, parallel JUnit | Not tested |
| Large projects | Not tested |
| Review or use by another person | Not done |
