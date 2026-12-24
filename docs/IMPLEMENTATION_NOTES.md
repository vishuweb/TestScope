# Implementation notes

What was difficult, what went wrong, and where the program differs from the original design.

## Problems found while building

### 1. Every test was selected, every time

**Symptom.** The first end-to-end tests selected all 12 test classes for any change.
**Cause.** TestScope looks for libraries that scan class files, because tests using them need extra care. It read all logs of a recording, including the log of Maven itself. Maven uses such a library for its own work.
**Fix.** A log counts only if its process is not Maven, or if it ran project code.
**Lesson.** This mistake was safe, so a check for missed tests would never have found it. Tests must also check that *too much* is not selected.

### 2. Git warnings became file names

**Cause.** Output and error text were read together, so warnings about line endings landed in the list of files.
**Fix.** Git's error text is read separately. A test turns the warnings on deliberately.

### 3. The fallback for a missing test never happened

**Cause.** If selected tests produced no report at all, a general check returned "tool error" before the check for missing classes ran.
**Fix.** The order was changed: missing classes first.

### 4. A test that was inactive while recording was never selected

**Found by** an independent review, after all tests passed.
**Cause.** A class without any active test produces no result, so it had no record. It was also not new. No rule looked at it. Adding a failing test to it gave "nothing to run" and exit code 0.
**Fix.** Classes without a recorded result are selected when test code changes, or everything runs if the project has its own test filters.
**Lesson.** "In the map" and "new" were assumed to cover all classes. They did not.

### 5. Settings that silently did nothing

`extra_inputs = ["local"]` matched the folder but no file in it, so a changed file was ignored. Folders are now followed, and a pattern without any match stops `record` and makes `run` use all tests. A parent `pom.xml` outside the Git repository was not compared; now it is.

### 6. A committed map could hide tests

The first check refused `.testscope/map.db` if Git tracked it. The security review found three ways around it: a Git submodule, a different letter case on Windows, and files posing as a second Git repository. Each attack is now a test in `tests/unit/test_security.py`. That file also covers links that would overwrite files elsewhere, and passwords printed by Maven.

### 7. The benchmark found a bug in the tool

Some planted bugs create endless loops. After those test processes were stopped, one test report was unreadable. TestScope ended with "tool error", and the benchmark lost all its results.
**Fix.** An unreadable report now counts as a failed test, because its result is unknown. The benchmark has a time limit for each Maven run and keeps going after an error.

### 8. The benchmark flattered the simple rule

**Symptom.** On Commons CSV, the file-name rule missed nothing. It had also selected all 37 test classes after a change to one file.
**Cause.** The rule reads the changed files from Git. The source release of Commons CSV has no `.gitignore`, so compiled test classes in `target/` looked like changes.
**Fix.** The rule ignores `target/`, with a test, and the benchmark was run again.
**Lesson.** Check a baseline as carefully as your own result. A perfect score deserves suspicion.

## Differences from the original design

| Original design | Built | Reason |
|---|---|---|
| Inputs are files in the project | All files of the Git repository, plus parent poms on disk | Settings above the project also matter |
| Compare resources in `src` | Also resources in `target/classes` and `target/test-classes` | Generated resources have no source file |
| `mvn test-compile` | `mvn process-test-classes` | Some plugins change class files after compiling |
| Runs stored as JSON files | SQLite `history.db`, last 200 runs | Historical storage was requested; one format is simpler |
| Lock file with a process number | Operating-system lock | It disappears with its process, so it is never stale |
| Scanning tests selected when a production class changes or is deleted | When any class changes | Test classes can be found by scanning too |
| — | Environment includes Maven settings and Java option variables | They can change a build |
| — | Test classes without a recorded result get their own rule | Problem 4 |
| — | `--coverage`, `--explain-ai`, `history` | Requested additions, outside the decision |

## Decisions and trade-offs

- **Correct before fast.** TestScope compiles from scratch and records one class at a time. Faster ways exist, but each needs an extra argument for why it is safe.
- **The selector is a pure function.** It gets two snapshots and returns a decision. All rules are tested in milliseconds without Java.
- **Rules stop at doubt.** Some full runs are unnecessary, for example after adding an unused class. The report shows the code, so the cost is visible.
- **A changed input file during a run is a warning, a changed Java file an error.** Tests often write files themselves. The next run compares with the map again and will notice.
- **The AI part is last in the chain.** It receives the finished report. If it fails, a note is added.

## Algorithm costs

With *T* recorded test classes and *C* project classes, selecting takes at most *T* × *C* set operations, which is milliseconds. Compiling and hashing dominate. Recording needs *T* + 1 test runs.
