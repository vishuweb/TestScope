# Step 0: feasibility report

Run on 24 December 2026. **Result: go, using Mode A.** Mode B needs a stricter rule first.

## Setup

| Item | Version |
|---|---|
| Operating system | Windows 11 |
| JDK | 17.0.11, JetBrains build bundled with Android Studio |
| Maven | 3.10.3, SHA-512 checked against apache.org |
| Surefire | 3.7.0 |
| JUnit | 5.13.4 |
| Test project | `spike/step0`: 10 production classes, 11 test classes, 16 tests |

The project includes reflection, an exception thrown at once, shared static setup, nested tests, a parameterised test, an inherited test, an inlined constant and a child Java process. Its pom sets a fixed `argLine` on purpose.

The expected dependencies were written by hand in the script **before** the run.

## Results

| # | Check | Result |
|---|---|---|
| 1 | The logging option reaches the test JVM without disturbing Surefire | **Pass.** No corruption warnings or dump files, despite the fixed `argLine` |
| 2 | Running classes one at a time runs the same tests as a full run | **Pass.** 16 of 16, including nested, parameterised and inherited tests |
| 3 | The logs give the right dependencies | **Pass.** 11 of 11 test classes match the hand-written answer |
| 4 | Two clean compiles give identical class files | **Pass.** All 24 files |
| 5 | Mode B gives the same map as Mode A | **Fail.** 10 of 11 match |

Also confirmed through Maven: changing a constant altered `Limits.class` **and** `Order.class`, which uses it.

## What went wrong in Mode B

`ProcessTest` starts another Java process that uses `Tool`. In Mode B, the child wrote a separate log with no test name in it, so `Tool` was linked to no test. **A later change to `Tool` would have skipped `ProcessTest`.** Mode A finds it, because every log in that folder belongs to one test.

Surefire also starts one extra JVM that loads every test class to find the tests. The original rule, "each log contains exactly one test class", would therefore always have rejected Mode B.

**New rule for Mode B.** Accept it only if the logs containing project classes are exactly:

- one discovery log that contains every recorded test class and no production class, and
- one log for each test class, containing that test class and no other.

Anything else means the whole recording is redone in Mode A. In this run, the rule would have rejected Mode B correctly.

## Times: two runs

The checks were run twice. Every pass and fail result was the same, and the second run used the new log name.

| Run | First (s) | Second (s) |
|---|---|---|
| Clean compile | 2.4 | 2.3 |
| Clean compile and all tests | 3.6 | 3.5 |
| Mode A recording | 27.3 | 36.9 |
| Mode B recording | 8.1 | 9.6 |

These are two measurements on a tiny project and they vary, so use them only as a rough guide. Mode A cost about 2.5 to 3.4 seconds per test class. **On a project this small, TestScope cannot save time**, because running everything takes under 4 seconds.

## Changes made to the design

1. The Mode B rule above.
2. The log name now includes the start time as well as the process ID, because the system can reuse process IDs and overwrite a log.
3. The warning for a changed class that no test loads must mention constants. `Limits` is never loaded, although `OrderTest` checks its value.

## Not covered

Linux, other JDK builds, Spring, mocking libraries, parallel JUnit settings, and any real open-source project.

## How to repeat

The script and project used here were throwaway code and are not in this repository.
