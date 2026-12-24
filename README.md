# TestScope

TestScope is a Python command-line tool for Java projects built with Maven. After a code change, it works out which JUnit test classes the change can affect, runs only those, and explains each choice. If it cannot be sure, it runs everything.

```text
$ testscope run
Decision: run 2 of 12 recorded test classes
  com.shop.order.InvoiceTest
      loaded a class that changed: com.shop.pricing.Discount (changed: Discount.apply)
  com.shop.pricing.DiscountTest
      loaded a class that changed: com.shop.pricing.Discount (changed: Discount.apply)
```

## How it works

1. **Record.** `testscope record` runs each test class alone and asks the Java runtime for a log of every class it loads. The result is a map: this test uses these classes.
2. **Compare.** `testscope run` compiles the project and compares a fingerprint (SHA-256) of every compiled class with the recorded one. Compiled files are used instead of the Git diff because they show effects a diff hides.
3. **Select.** A test runs if it loaded a class that changed. There are extra rules for new tests, unreliable tests and tests that scan for classes.
4. **Fall back.** A new production class, a changed resource, a different Java version, a damaged map, or any unexpected error means all tests run. Each case has a code, [R01 to R15](docs/ARCHITECTURE.md#fallback-codes).

The approach is class-level regression test selection, and it is close to [Ekstazi](http://ekstazi.org/), a published research tool. TestScope is an independent implementation in Python. It adds a stated reason for each decision, warnings about changed classes that no test loads, and a benchmark that checks for missed tests.

## Is it safe?

In a benchmark, one small bug at a time was planted in the sample shop and in Apache Commons CSV, and a full run decided which tests should fail. 111 planted bugs broke at least one test. **TestScope missed none of the 412 failing test classes.** Running only the test with the matching name missed 328.

| | Sample shop | Commons CSV |
|---|---|---|
| Test classes skipped | 86.5% | 20.2% |

The saving depends on the project: in Commons CSV, most tests use the same central classes. On projects this small TestScope does **not** save time, because compiling costs more than the skipped tests. Details and limits: [Evaluation](docs/EVALUATION.md). Zero misses is evidence, not proof.

It can still miss a test in some situations, such as tests that depend on each other's order or on the network. Read [Known limitations](docs/KNOWN_LIMITATIONS.md) and keep running the full suite regularly, for example every night.

## Install

You need Python 3.12 or later, Git, Maven, and a JDK, version 9 or later. Development used JDK 17.

```bash
python -m venv .venv
.venv/Scripts/activate        # Windows; on Linux or macOS: source .venv/bin/activate
pip install -e ".[dev,ai]"
```

On Windows, `. .\scripts\env.ps1` prepares a PowerShell window and shows which tools are missing. If Java or Maven is not on your `PATH`, set `$env:JAVA_HOME` and `$env:PATH` in `scripts\env.local.ps1`. Git ignores that file.

The project you analyse must be in a Git repository, because TestScope asks Git which files exist. To practise, copy the sample shop into its own repository:

```bash
cp -r examples/shop ../shop-practice
cd ../shop-practice
git init
git add -A
git commit -m "Start"
testscope doctor
```

`doctor` checks the tools, the project and the recording, and says what to fix. These commands work in Git Bash, PowerShell, Linux and macOS.

## Use

```bash
testscope --project path/to/project record   # once, and again when many changes have piled up
testscope --project path/to/project plan     # show the decision without running tests
testscope --project path/to/project run      # run the selected tests
```

| Option | Effect |
|---|---|
| `run --all` | Run every test |
| `run --coverage` | Also list changed lines that the tests did not reach (uses JaCoCo, never affects selection; not with `--all`) |
| `plan --json FILE`, `run --json FILE` | Write the report as JSON; `-` prints it |
| `history`, `history --show N` | List earlier runs, or print one of them |
| `testscope --maven PATH run` | Use this Maven program. `--maven` and `--project` go before the command |

| Exit code | Meaning |
|---|---|
| 0 | The chosen tests passed, or no test is affected |
| 1 | A test failed or exceeded the time limit |
| 2 | The project does not compile |
| 3 | TestScope could not finish |

`doctor`, `record`, `plan` and `run` rebuild the project, so they delete and recreate `target/`. Everything TestScope stores is in `.testscope/`, which ignores itself in Git.

### Settings

An optional `testscope.toml` next to the `pom.xml`:

```toml
ignore = ["docs/**"]              # files that can never affect a test
extra_inputs = ["local.env"]      # files ignored by Git that tests do read
always_run = ["com.shop.DbTest"]  # tests that use a database, the network or the clock
timeout_seconds = 1800            # limit for one Maven run
```

### Optional AI explanation

`plan --explain-ai` asks Claude to put the finished report into plain words. The decision is made before the model is called, and nothing the model returns can change it. `--ai-preview` prints exactly what would be sent and sends nothing. Only names are sent, unless you add `--ai-include-diff`.

```bash
pip install -e ".[ai]"
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
```

Requests cost money. The default model, `claude-opus-5-6`, needs 30-day data retention; set `TESTSCOPE_AI_MODEL` to choose another.

## Try the demonstration

```bash
python scripts/demo.py
```

It works on a temporary copy of the [sample shop](docs/SAMPLE_PROJECT.md) and shows a bug, a changed constant, an untested class and a changed resource.

## Develop

```bash
ruff check .
ruff format --check .
mypy
pytest tests/unit -n auto          # seconds, no Java needed
pytest tests/integration -n 8      # about two minutes, uses real Maven
python -m benchmarks.run_benchmark --set structural --workers 2
```

With Docker:

```bash
docker build --target test -t testscope-test .
docker run --rm testscope-test

docker build -t testscope .
docker run --rm -v "${PWD}:/work" testscope doctor   # inside the project to analyse
```

## Documentation

| Document | Content |
|---|---|
| [Architecture](docs/ARCHITECTURE.md) | Modules, data flow, rules, database |
| [Evaluation](docs/EVALUATION.md) | Benchmark method and measured results |
| [Verification report](docs/VERIFICATION_REPORT.md) | What was tested, where, and what was not |
| [Known limitations](docs/KNOWN_LIMITATIONS.md) | When it can miss a test, and what is not built |
| [Implementation notes](docs/IMPLEMENTATION_NOTES.md) | Problems met, solutions, changes from the original design |
| [Sample project](docs/SAMPLE_PROJECT.md) and [Java primer](docs/JAVA_PRIMER.md) | The Java code, explained for readers who do not know Java |
| [Edge cases](docs/TESTSCOPE_EDGE_CASE_TEST_MATRIX.md) and [feasibility check](docs/STEP0_FEASIBILITY_REPORT.md) | Written before building; the edge cases also show their status |

## Development assistance

AI tools assisted with the design, code, tests and documentation of this project.
