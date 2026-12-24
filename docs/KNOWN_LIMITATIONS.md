# Known limitations

TestScope reduces how many tests run between full runs. It does not replace full runs. Run the whole suite regularly, for example every night and before a release.

## It can miss a failing test when

| Situation | Why | What to do |
|---|---|---|
| Tests depend on each other's order or share state in one JVM | Order problems are noticed only if they make a class fail in one of the two recording runs (together and alone) | Make tests independent; list the class in `always_run` |
| A test uses the network, the clock, a database or environment variables | These do not appear in the class log | `always_run` |
| A test reads a file that Git ignores, or a file outside the repository | TestScope lists input files through Git | `extra_inputs` for files inside the project |
| A library finds classes by scanning, and TestScope does not know it | Known scanners are a list of package names (Spring, ClassGraph, Reflections, ASM and others) | `always_run` |
| A test reads `.java` or `.class` files as data without a known scanner | The class is read, not loaded | `always_run` |
| A test starts a Java process with a cleared environment | That process writes no log, and TestScope cannot notice. (A Java 8 process cannot start at all while recording, so its test normally fails and is then always run) | `always_run` |
| A test starts a program in another language that uses the project's code | No class log | `always_run` |
| A file changes and changes back during recording | Only the state at the start and the end is compared | Do not edit the project while recording |
| A flaky test happened to pass while recording | One pass does not prove a test is reliable | `always_run` |
| The code under test behaves differently by chance | The same code can load other classes next time | Full runs |
| A file matched by the `ignore` setting, or a Markdown or licence file outside `src`, is read by a test | It is ignored on purpose | Do not ignore files that tests read |

## It runs more than necessary when

- a widely used class changes
- a comment moves line numbers, because compiled classes contain them
- a production class is added, or an input file is added, changed or deleted: everything runs. Inputs are all non-ignored files of the whole Git repository, except Java sources and, outside `src`, Markdown, licence and `.gitignore` files
- the build puts a timestamp or build number in its output (`doctor` warns)
- the map is old
- `--json` writes its file into the project: that file is a new input. Write it to `target/` or to an ignored path

## Cost

- Recording starts Maven once per test class. On the development machine this took about 3 to 4 seconds per class for the sample project.
- Each `run` compiles from scratch, so incremental compilation is lost, and `target/` is deleted.
- **On a small suite, TestScope takes longer than running everything.** See [Evaluation](EVALUATION.md). It can only save time when the tests take much longer than a clean compile.

## Supported projects

One Maven module, JUnit through Surefire, Java source, JDK 9 or later. Other setups that TestScope detects cause a full run with R09, and `record` refuses them. It does not detect every one, for example TestNG.

- Parent poms on disk are compared, also outside the repository. A released parent from a Maven repository cannot be checked for unsupported settings. As a precaution, a new or unrecorded test-side class in a project with a parent pom runs everything. A SNAPSHOT parent that is not on disk is not supported.
- Tests run by the Failsafe plugin (`mvn verify`) are not covered.
- `JAVA_TOOL_OPTIONS` prints one line at the start of every JVM. A test that checks a child process's error output exactly may fail during recording, and is then always run.

## Security

- `record`, `plan` and `run` execute the project's build. Use them only on code you would build anyway.
- Someone who can write `.testscope/map.db` can hide tests. TestScope refuses a map that comes with the repository but cannot recognise one forged in another way.
- A `.git/config` supplied by someone else can name programs that `git diff` and `git status` run. A normal clone does not copy that file; a downloaded archive can.
- Use the `testscope` command, not `python -m testscope`, inside a folder you do not trust, because the second form can import modules from the current folder. In CI, only the main branch may save the map: see [the example workflow](../examples/ci/testscope.yml).
- With `--ai-include-diff`, source code is sent to the model provider. The default sends only names.

## Not built, and why

| Feature | Reason |
|---|---|
| Fast recording in one Maven run (Mode B) | It lost a real dependency in the feasibility check |
| Selecting by method | It can miss tests when exceptions interrupt code. Planned only as an experiment |
| Test drafts written by AI | Only explanations were requested, and drafts need human review |
| Multi-module projects, Gradle, PHP | Outside the agreed scope |
| Replaying real commit history (benchmark set C) | It needs the subject project's Git history. Only its source release was used |

## Possible next steps

1. Recording again only for the tests that ran, so the map stays fresh cheaply.
2. A safe fast recording mode, with the strict acceptance rule from the feasibility report.
3. Multi-module support, by keeping one map per module.
4. A comparison with Ekstazi on the same changes.
