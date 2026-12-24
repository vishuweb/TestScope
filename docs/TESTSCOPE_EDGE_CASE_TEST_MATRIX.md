# TestScope: edge-case test matrix

Written before building, 24 December 2026. The implementation status was added afterwards; the case tables are unchanged.

**Implementation status, 24 December 2026.** 63 of the 64 cases have at least one automated test, and all of those tests pass on Windows and Linux. `python scripts/check_matrix.py` lists the test files for each case.

| Case | Status |
|---|---|
| TC-63 | Not built: it belongs to the fast recording mode, which was rejected |
| TC-20 | Tested with a simulated scanner, not with a real Spring project |
| TC-22 | Tested with a class file that has no source, not with an annotation processor |
| TC-33 | Only the `always_run` setting is tested, not a real database or network |
| TC-54 | The opposite direction is detected (passes together, fails alone). Other order problems remain a known limitation |
| TC-59 | The unlisted case is tested as a limitation: the change is not seen |

**Safety principle:** avoiding a missed regression test matters more than running fewer tests.

**Decision column**

- **SELECT**: run the listed tests
- **SELECT 0**: run nothing, and say why
- **FULL Rxx**: run all tests for that reason ([list of codes](ARCHITECTURE.md#fallback-codes))
- **EXIT n**: stop with that exit code (listed in the [README](../README.md))

**Priority:** Must = needed for the MVP. Should = before showing the project publicly. Later = with the matching advanced step.

**Level:** U unit, I integration with the sample Java project, S security, D documented limitation.

**Mandatory tests.** Whenever a decision is SELECT, unstable and `always_run` tests are added as well. "SELECT 0" assumes there are none.

## 1. Code changes

| ID | Scenario | Expected behaviour | Decision | Priority | Level | Planned test |
|---|---|---|---|---|---|---|
| TC-01 | Empty diff | Compile, find no difference, state that nothing changed | SELECT 0 | Must | U, I | Record, change nothing, run; expect exit 0 and the message |
| TC-02 | Only `README.md` changed | Ignored outside `src/`. The same change inside `src/test/resources` is not ignored | SELECT 0; FULL R06 inside `src/` | Must | U | Both locations |
| TC-03 | Multiple changed files | Union of all affected tests, each with every reason | SELECT | Must | U, I | Change two unrelated classes |
| TC-04 | New production class | Existing tests might find it by name or scanning | FULL R07 | Must | U, I | Add an unused class |
| TC-05 | New test class, default Surefire settings | Run it although it has no history | SELECT it | Must | U, I | Add `RefundTest` |
| TC-06 | New test-side class with an unusual name, or custom Surefire rules | Cannot tell whether it should run | FULL R08 | Must | U | Add `RefundChecks`; separately, a pom with excludes |
| TC-07 | Production class deleted | Tests that loaded it, plus tests of recompiled users. No old class file remains | SELECT | Must | I | Delete a class and its use |
| TC-08 | Test class deleted | Not run. Tests that loaded it are selected | SELECT | Must | U | Delete a test that others extend |
| TC-09 | Class renamed or moved to another package | Seen as one deleted and one new class | FULL R07 | Must | U, I | Rename `Discount` |
| TC-10 | Source moved, compiled output identical | No compiled change, so no effect | SELECT 0 | Should | I | Move a source file within the source root without changing its package or file name, where the build allows it |
| TC-11 | Method body changed | All tests that loaded the class | SELECT | Must | I | Edit `Discount.apply` |
| TC-12 | Method signature changed | Callers are recompiled and also count as changed | SELECT | Must | I | Change `int` to `long` |
| TC-13 | Method extracted or inlined in a class | The class file changes | SELECT | Must | I | Extract a private method |
| TC-14 | Overriding method added in a subclass | Tests that loaded the subclass, even if they used the parent's version | SELECT | Must | I | Add an override to an existing subclass |
| TC-15 | Superclass or interface default method changed | Tests that loaded it through a subclass | SELECT | Must | I | Change a default method |
| TC-16 | Interface implementation changed or added | Changed: tests that loaded it. Added: treated as a new class | SELECT; FULL R07 if added | Must | I | Both cases |
| TC-17 | Recursive or circular calls | No special handling: the map is a set, not a graph walk | SELECT | Should | I | Two classes that call each other |
| TC-24 | Compile-time constant changed | Every class that uses it is recompiled, so its tests are selected although they never loaded the defining class | SELECT | Must | I | Change `LIMIT` in a constants class |
| TC-64 | Changed class holds only constants | Tests of its users are selected. The never-loaded warning mentions constants | SELECT plus warning | Must | U, I | Change `LIMIT`; check the warning text |
| TC-25 | Comment added above a method | Line numbers shift, so extra tests are chosen. Safe but imprecise | SELECT | Should | I | Add one comment line |
| TC-53 | `module-info` or `package-info` changed | Its effect may not appear in the load log | FULL R13 | Must | U | Change each |
| TC-62 | A test calls a method that throws at once | The class is still in the load log, so the test is selected | SELECT | Must | I | JaCoCo can report such a method as never reached |

## 2. Dynamic behaviour, frameworks and generated code

| ID | Scenario | Expected behaviour | Decision | Priority | Level | Planned test |
|---|---|---|---|---|---|---|
| TC-18 | Class created by reflection, then changed | Captured in the load log | SELECT | Must | I | Load by a computed name |
| TC-19 | Dynamic lookup of a class that did not exist | It may now succeed | FULL R07 | Must | I | Optional plugin class, then add it |
| TC-20 | Dependency injection: an existing, unloaded class gains an annotation | Every test that loaded a known scanner is selected on any production change | SELECT | Must | U; I later | Unit test with a scanner flag; Spring sample later |
| TC-21 | Service or injection configuration file changed | It is a resource | FULL R06 | Must | U | Edit a `META-INF/services` file |
| TC-22 | Generated code changes | Compared after compiling | SELECT, or FULL R07 for a new generated class | Should | I | Annotation processor sample |
| TC-23 | Generated code differs on every build | Extra tests each time. `doctor` warns | SELECT | Should | U | Simulated timestamp in a class |
| TC-34 | Test starts another Java process | The child writes its own log, which is merged | SELECT | Should | I | Test using `ProcessBuilder` |

## 3. Build, environment and inputs

| ID | Scenario | Expected behaviour | Decision | Priority | Level | Planned test |
|---|---|---|---|---|---|---|
| TC-26 | `pom.xml` or other config changed | Effect unknown | FULL R06 | Must | U, I | Edit the pom |
| TC-27 | Dependency changed while the pom stayed the same | Jar content differs | FULL R05 | Must | U | Two jar hashes |
| TC-28 | Different JDK, Maven or operating system | Environment differs | FULL R04 | Must | U | Changed version text |
| TC-29 | Test or main resource changed | Any test might read it | FULL R06 | Must | U, I | Edit a JSON fixture |
| TC-56 | Pom sets its own `argLine` | Recording still works | Map complete | Must | I | Pom with a memory option |
| TC-58 | New untracked file in the project | It is listed and hashed | FULL R06 | Must | I | Add an uncommitted config file |
| TC-59 | Test reads a file ignored by Git | Seen only if listed in `extra_inputs`. Otherwise a known limitation | FULL R06 if listed | Should | U, D | Listed and unlisted |

## 4. Test behaviour

| ID | Scenario | Expected behaviour | Decision | Priority | Level | Planned test |
|---|---|---|---|---|---|---|
| TC-30 | Shared base test class or fixture class changed | All tests that loaded it | SELECT | Must | I | Edit `BaseTest` |
| TC-31 | Static setup used by two test classes | Both list the dependency, because each runs in its own JVM | SELECT both | Must | I | Shared static configuration |
| TC-32 | Flaky test, or test failing during recording | Marked unstable and always run. Failures are not retried away | SELECT it always | Must | U, I | One failing test at recording |
| TC-33 | Test uses a database, network or clock | The user lists it in `always_run` | SELECT it always | Must | U | Configuration entry |
| TC-39 | Test hangs | The whole process tree is stopped | EXIT 1 | Must | I | Endless loop with a short limit |
| TC-40 | Selected test fails | Failure shown with its reason | EXIT 1 | Must | I | Planted bug |
| TC-41 | Selected class did not run | Missing report found | FULL R14 | Must | U | Remove one report |
| TC-48 | Changed class loaded by no test | Clear warning, no claim that it is safe | SELECT 0 plus warning | Must | U, I | Edit an untested class |
| TC-54 | Tests depend on each other's order | Cannot be detected. Regular full run advised | Known limitation | Should | D | Example that shows the limit |
| TC-57 | Nested and parameterised tests | Totals recorded one class at a time equal the full run; otherwise recording stops | Map complete, or EXIT 3 | Must | I | Sample containing both |

## 5. Map and recording state

| ID | Scenario | Expected behaviour | Decision | Priority | Level | Planned test |
|---|---|---|---|---|---|---|
| TC-35 | Stale map, many commits old | Compared with recorded content, so all later changes count. Precision drops | SELECT | Must | U, I | Three commits, with the affecting change in the first |
| TC-36 | No map | Suggest `record` | FULL R01 | Must | U | Empty folder |
| TC-37 | Recording interrupted, or a test has no load log | No partial map. The old map stays | EXIT 3 from `record` | Must | U, I | Stop halfway; remove one log |
| TC-38 | Map damaged, or from another version | Integrity or version check fails | FULL R02 or R03 | Must | U | Cut the file short; change the version |
| TC-55 | Very large load log | Rotation is off, so no lines are lost | Map complete | Should | I | Load many classes; compare first and last |
| TC-63 | Fast recording (Mode B) and a test that starts another Java process | The child's log has no owner, so the whole recording is redone in Mode A | Map complete | Later | I | The Step 0 `ProcessTest` |
| TC-43 | Two runs at once | The second stops with a message. A lock left by a dead process is detected | EXIT 3 | Must | U, I | Two processes; a stale process ID |

## 6. Scale, support and tool failures

| ID | Scenario | Expected behaviour | Decision | Priority | Level | Planned test |
|---|---|---|---|---|---|---|
| TC-42 | Project does not compile | Show the compiler output | EXIT 2 | Must | I | Syntax error |
| TC-44 | Large repository, selection too long for one command | Do not cut the list | FULL R10 | Must | U | Generated list of long names |
| TC-45 | Multi-module project, Kotlin source or an old JDK | Name the unsupported part | FULL R09; EXIT 3 without Maven | Must | U | One case each |
| TC-46 | Source parser fails | The report names the class only | Decision unchanged | Must | U | Invalid source text |
| TC-47 | Malformed or shallow Git history; Git missing | History problems affect only the displayed diff. If files cannot be listed, run all | Unchanged; FULL R11 | Must | U, I | Shallow clone; no `.git` folder |
| TC-60 | User passes `--all` | Obey | FULL R12 | Must | U | Flag test |
| TC-61 | Unexpected error inside TestScope | Run all. If that fails to start, exit 3. Never exit 0 | FULL R15 or EXIT 3 | Must | U | Raise an error in each step |

## 7. Security and AI

| ID | Scenario | Expected behaviour | Decision | Priority | Level | Planned test |
|---|---|---|---|---|---|---|
| TC-51 | Hostile names: shell symbols, leading `-`, line breaks, terminal codes | Never reach a shell. Unusual class names are refused. Output is cleaned | FULL R09 for unusual class names | Must | S | List of hostile names |
| TC-52 | Map from an untrusted source | Cannot be recognised by content alone, so CI must never let pull requests write it | Policy, not detection | Should | S, D | Review of the workflow file |
| TC-49 | LLM unavailable or slow | Plain explanation after a timeout | Decision unchanged | Later | U | Fake provider that hangs |
| TC-50 | LLM returns invalid output, or repository text tries to give it orders | Output dropped. No draft runs without approval | Decision unchanged | Later | U, S | Broken output; hostile comment |

## 8. Coverage of the requested scenarios

| Requested | Covered by |
|---|---|
| Empty Git diff | TC-01 |
| Multiple changed files | TC-03 |
| New, deleted, renamed and moved files | TC-04 to TC-10 |
| Modified signatures | TC-12 |
| Extraction and inlining | TC-13 |
| Inheritance and overriding | TC-14, TC-15 |
| Interface implementations | TC-16 |
| Recursion | TC-17 |
| Reflection and dynamic imports | TC-18, TC-19 |
| Dependency injection | TC-20, TC-21 |
| Generated code | TC-22, TC-23 |
| Configuration and build files | TC-26, TC-27, TC-28, TC-29 |
| Shared setup | TC-30, TC-31 |
| Flaky tests | TC-32 |
| External dependencies | TC-33 |
| Stale coverage data | TC-35 |
| Missing coverage data | TC-36, TC-38 |
| Partial instrumentation | TC-37 |
| Test timeouts | TC-39 |
| Failed test execution | TC-40, TC-41, TC-42 |
| Concurrent analysis | TC-43 |
| Large repositories | TC-44, TC-55 |
| Unsupported languages | TC-45 |
| Parser failures | TC-46 |
| Malformed Git history | TC-47 |
| LLM unavailable or invalid | TC-49, TC-50 |
| Malicious repository content | TC-50, TC-51, TC-52 |

## 9. Cases that can still miss a regression

These are accepted limits, not solved problems. The protection is a regular run of the full suite.

| Case | Test | Why it is not solved |
|---|---|---|
| Order-dependent tests | TC-54 | Isolated recording cannot see shared state |
| Ignored files not listed | TC-59 | TestScope cannot know that a test reads them |
| Network, clock, database not listed | TC-33 | Not visible in class loading |
| Unknown classpath scanner | TC-20 | Detection uses a list of known scanners |
| Flaky test that passed during recording | TC-32 | One pass does not prove stability |
