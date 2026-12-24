# Evaluation

**Question:** when a change breaks a test, does TestScope select that test?

## Method

First, run all tests three times on the original code, exclude test classes that fail or vary, and record the map. Then, for each change:

1. Apply the change to a fresh copy of the project.
2. Ask TestScope for its selection.
3. Run **all** tests. Those that fail are the truth, so TestScope does not judge itself.
4. A miss is a failing test class that was not selected.

Two kinds of changes:

- **Planted bugs:** one operator, number or boolean changed in production code. For the shop, all 44 possible places were used. For Commons CSV, 90 were drawn at random with a fixed seed (2026).
- **Structural changes:** 33 hand-made changes to the shop, based on the edge-case matrix, such as a new override, a changed constant or a changed resource.

For comparison, the **file-name rule** runs `FooTest` when `Foo` changes.

Subjects: the sample shop (12 test classes), and [Apache Commons CSV](https://commons.apache.org/proper/commons-csv/) 1.14.1 (37 test classes, 923 tests), from its official source release with a verified checksum. `JiraCsv196Test` fails there on the unmodified code on this machine, so it was excluded.

## Results

Windows 11, 24 December 2026.

| | Shop, planted bugs | Commons CSV, planted bugs | Shop, structural changes |
|---|---|---|---|
| Changes tried | 44 | 90 | 33 |
| Not judged (did not compile, hung or crashed) | 7 | 7 | 0 |
| Changes that broke at least one test | 35 | 76 | 17 |
| Failing test classes in total | 49 | 363 | 23 |
| **Missed by TestScope** | 0 | 0 | 0 |
| Missed by the file-name rule | 23 | 305 | 14 |
| Changes with a miss, file-name rule | 19 | 54 | 11 |
| Full runs chosen by TestScope | 0 | 0 | 11 |
| Test classes skipped, all changes | 86.5% | 20.2% | 60.1% |
| Test classes skipped, without full runs | 86.5% | 20.2% | 90.2% |
| Precision (selected classes that failed) | 84.5% | 16.2% | 40.4% |

**Planted bugs.** 111 of them broke at least one test (35 in the shop, 76 in Commons CSV), with 412 failing test classes in total. TestScope selected every one. The file-name rule missed 328 of the 412, in 73 of the 111 changes.

**TestScope saves much less on Commons CSV than on the shop:** it skipped 20% of the test classes, against 87%. Nearly all of its tests load the central classes `CSVFormat` and `CSVParser`, so most changes select most tests. Only 16% of the classes selected there really failed. Selecting by class cannot do better in such a design. This is the clearest limit of the method.

**Structural changes.** 11 of 33 caused a full run. Without a full run, 90% of the test classes were skipped. 17 changes broke a test and none was missed, but for 3 of those everything ran anyway.

## What the numbers do not show

- **Zero misses is not proof.** Only planted bugs that broke a test, without causing a full run, can reveal a miss: 111 here. If they were independent, the rule of three would give a 95% upper bound of about 3/111 = 2.7% on the rate of changes with a miss. They are not independent, so the real uncertainty is larger.
- Changes that made the tests hang or crash were not judged. A miss among them would not be seen.
- Planted bugs are simpler than real ones.
- The structural changes were chosen by hand. They show that known cases work, not how common they are.
- Two small projects say little about large ones. Neither uses Spring or a database.
- Real commit history (set C in the plan) was not measured, so there is no figure for how often real commits cause a full run.

## Time

**On the shop, TestScope is slower than running everything.** The median analysis took 4.1 s, and the full test run 3.3 s (planted bugs). The median change cost 3.9 s more than a full run. TestScope compiles from scratch every time, and these tests are very fast.

It can only save time when the skipped tests take longer than the analysis. No project in this evaluation was large enough to show that, so **no time saving has been demonstrated**.

Recording took 38 s for the shop and 165 to 214 s for Commons CSV. Times were measured with several runs in parallel on a laptop with 7.7 GB of memory, so they are rough.

## Repeat it

```bash
python -m benchmarks.run_benchmark --set structural --workers 2 --output benchmarks/results/shop-structural.json
python -m benchmarks.run_benchmark --set mutants --workers 2 --output benchmarks/results/shop-mutants.json
python -m benchmarks.run_benchmark --set mutants --no-timing --count 90 --workers 4 --project PATH_TO_COMMONS_CSV --output benchmarks/results/commons-csv-mutants.json
python scripts/render_results.py
```

For Commons CSV, build steps that do not affect the tests were switched off through `MAVEN_ARGS`: `-Drat.skip -Denforcer.skip -Dmaven.buildNumber.skip -Dmaven.antrun.skip -Dremoteresources.skip -Djacoco.skip`. Each file in `benchmarks/results/` lists every change with its selection. A time limit of 90 s applies to each Maven run.
