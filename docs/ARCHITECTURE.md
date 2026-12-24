# Architecture

TestScope is a set of small Python modules around one pure function, `select`. Modules on the left collect facts, `select` decides, and modules on the right run tests and explain.

```mermaid
flowchart LR
    CLI[cli] --> ENG[engine]
    ENG --> FACTS
    subgraph FACTS[Collect facts]
        MVN[build_maven]
        GIT[git_repo]
        FP[fingerprint]
        PRJ[project, config]
    end
    ENG --> REC[recorder + loadlog]
    REC --> DB[(map.db)]
    FACTS --> SEL{{selector}}
    DB --> SEL
    SEL --> RUN[runner]
    RUN --> REP[reporter]
    SEL --> EXP[explainer, coverage, ai]
    EXP --> REP
    REP --> HIST[(history.db)]
```

Nothing flows from the explainer, coverage or AI back to the selector.

## Recording

```mermaid
sequenceDiagram
    participant T as TestScope
    participant M as Maven
    participant J as Test JVM and its child processes
    participant D as map.db
    T->>M: clean compile
    T->>T: fingerprint classes, inputs, jars, environment
    T->>M: run all tests once
    loop each test class
        T->>M: run this class alone, logging option set
        M->>J: start
        J-->>T: one log file per process
    end
    T->>T: check counts, logs and that no source changed
    T->>D: write a new file, then replace the old map in one step
```

Each test class runs alone, so every log in its folder belongs to that test, including logs of Java processes the test starts. A faster method, all classes in one Maven run, was tested before development and rejected: it lost a child process's classes (see the [feasibility report](STEP0_FEASIBILITY_REPORT.md)).

## Selecting and running

```mermaid
flowchart TD
    A[testscope run] --> B{Supported project and valid map?}
    B -- No --> F[Run all tests, show the code]
    B -- Yes --> C{Clean compile works?}
    C -- No --> X[Exit 2]
    C -- Yes --> D{Environment, jars and input files same?}
    D -- No --> F
    D -- Yes --> E{New production class, or another unclear class change?}
    E -- Yes --> F
    E -- No --> G[Tests that loaded a changed class, plus tests that must always run]
    G --> H{Any?}
    H -- No --> Z[Exit 0, and say that nothing ran]
    H -- Yes --> I[Run them]
    I --> K{Did every selected class report a result?}
    K -- No --> F
    K -- Yes --> R[Report, history, exit code]
```

### The selection rule

For every recorded test class that still exists, select it if any of these is true:

1. It loaded a class whose fingerprint changed, or that was deleted.
2. It was unreliable while recording, or `always_run` lists it.
3. A classpath-scanning library was in use, and any class changed.

Two more rules cover classes without a record:

- A new test class is selected if it has a standard name and the pom has no parent and no test filters of its own. Otherwise everything runs (R08).
- A test class that existed but had no active test while recording is selected when any test code changes, because an edit there or in a parent class can add a test.

### Why the rule works

A test's result depends on the code it runs, its inputs, its environment and chance. If inputs or environment change, everything runs. Code can run only after its class is loaded. So if no loaded class changed, the test runs the same compiled code and behaves as before, apart from chance and things TestScope cannot see. [Known limitations](KNOWN_LIMITATIONS.md) lists those things. This is an argument, not a proof, which is why there is a [benchmark](EVALUATION.md).

The rule compares with the recorded state, not with the last commit. An old map therefore stays correct: it collects all changes since recording and only becomes less precise.

### Fallback codes

| Code | Runs everything because |
|---|---|
| R01 | nothing has been recorded |
| R02 | the map is damaged or incomplete, or a `.testscope` folder is part of the repository |
| R03 | another version of TestScope made the map |
| R04 | Java, Maven, the operating system or Java options differ |
| R05 | a dependency jar differs, by content or order |
| R06 | a resource, the pom, a parent pom on disk, or another input file differs |
| R07 | a production class was added |
| R08 | a new test-side class cannot be classified |
| R09 | the project is outside the supported scope |
| R10 | the selection is too long for one command |
| R11 | input files cannot be listed or read, or an `extra_inputs` pattern matches nothing |
| R12 | `--all` was used |
| R13 | `module-info` or `package-info` changed |
| R14 | a selected class did not run |
| R15 | TestScope had an unexpected error |

## Modules

| Module | Responsibility |
|---|---|
| `cli` | Arguments, output, exit code |
| `engine` | Calls the other modules in order; turns unexpected errors into R15 |
| `model` | Shared data types, codes and errors |
| `project`, `config` | Read `pom.xml` and `testscope.toml`; refuse unsupported projects |
| `build_maven` | The only module that knows Maven commands and Surefire reports |
| `git_repo` | The only module that calls Git |
| `process` | Starts programs without a shell, applies the time limit, stops the whole process tree |
| `fingerprint` | Hashes classes, inputs, jars and environment |
| `recorder`, `loadlog` | Record each test class; read the JVM's log |
| `store` | The only module with SQL |
| `selector` | The decision. A pure function with no input or output |
| `runner` | Runs the decision and checks that it really ran |
| `explainer` | Method names for reports, using Git and tree-sitter |
| `coverage` | Changed lines not reached, using JaCoCo |
| `ai` | Optional wording by Claude, checked against a schema |
| `reporter` | Text and JSON; removes control characters |
| `state` | The `.testscope/` folder; refuses links that lead elsewhere |
| `doctor`, `lock` | Readiness check; one run at a time |

## Storage

`.testscope/map.db` holds one recording:

```mermaid
erDiagram
    test_class ||--o{ test_loads : has
    class_file ||--o{ test_loads : "is loaded by"
    test_class { text name  int tests_run  int stable  int scans_classpath }
    class_file { text origin  text name  text sha256 }
    input_file { text path  text sha256 }
    meta { text key  text value }
```

- The map is written to a temporary file and then replaces the old one in a single step. A crash leaves the old map usable.
- Loading checks the versions, a completeness flag, SQLite's integrity check, foreign keys and row counts.
- `.testscope/history.db` keeps the last 200 reports. It is separate, so a problem with history cannot damage the map.

## Technology choices

| Choice | Reason | Cost |
|---|---|---|
| JVM class-loading log | Complete for every logged JVM, needs no code in the project | Class level only; JDK 9 or later |
| Fingerprints of `.class` files | Shows effects a source diff hides, such as copied constants | Must compile first; a shifted line number counts as a change |
| Fixed rules instead of a confidence score | Each rule can be tested and explained; a score has no safe threshold | Less flexible |
| Python with SQLite and argparse | Mostly runs programs, compares files and queries data | None important |
| tree-sitter, JaCoCo, Claude | Better reports | Optional for the decision: if one fails, the selection stays the same |

JaCoCo was rejected **for selection** because it can report code as not executed when an exception interrupts it. That would hide a real dependency.
