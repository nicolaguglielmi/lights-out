# ADR 0150 — A suite that runs no test says so

- Status: accepted (the owner approved the plan and the board target, c = 4, on 2026-12-26)
- Amended 2026-12-26 (the follow-up §2 names): the seven runners it left unchanged were measured. Kotlin takes the Java rule; Go, .NET, PHP, Ruby, Rust and Swift stay unchanged; the Python runners' `select.py` is renamed `reach.py`. See "Amendment 2026-12-26" at the end.
- Amended by [ADR 0154](0154-a-first-suite-proposed-as-a-ticket.md) (2026-12-30): §3's next step gains a second way on, the first-suite ticket `init` writes into the contract on `no-tests`
- Date: 2026-12-26
- Milestone: M107
- Amends: [ADR 0143](0143-real-repository-fixes.md) §1 (a fifth reason) and §5 (npm's placeholder has a reason of its own, and is still not fixed); [ADR 0042](0042-gates-anywhere-init-and-the-toolchain-contract.md) §1 (a runner that exits non-zero may end with one error line)

## Context

On the fifth board (run 51052536869), three `init`s end `no-baseline` for one reason: the repository has no test that runs. The board does not say so. uv-docker-example (unittest: "Ran 0 tests", exit 5) and docker-http-https-echo (`scripts.test` is npm's placeholder) get the generic "the suite does not pass, runs no test, or the tool failed". swagger-petstore gets "a score of 0.0 (0/78 mutants killed)", which is false: its only test class is empty, surefire reported `Tests run: 0` and BUILD SUCCESS, and the Java runner took that as a passing suite. It then spent about 380 s of `init`'s 900 s on 78 mutants that nothing could kill.

## Decision

1. **A fifth kind, `no-tests`.** A runner that finds no test on the clean run, before any mutant, prints one last stdout line `{"error": "no-tests", "reason": "<evidence>"}` and exits 1. Today `core/mutation_baseline.py` ignores stdout on a non-zero exit. From now on, for an exit other than 124 and 125, it reads the last line. A string `reason` with `error` set to `no-tests` gives kind `no-tests`. Anything else is `failed`, as today. `init` prints `no mutation baseline: the suite runs no test: <evidence>`, with the evidence cut to one line. `./go mutation-baseline` uses the same words in its line on stderr.
2. **Only where a tool reports it as a fact:**
   - **Python** (`stacks/python/runners/mutation.sh`): the clean run without the coverage hook exits 5. The Python docs for `unittest.main` say that exit code 5 "indicates that no tests were run or skipped", and pytest's exit-codes reference gives 5 as "No tests were collected". The hook run's status alone decides nothing.
   - **Java** (`stacks/java/runners/mutate.py`): the clean run exits 0, at least one `TEST-*.xml` under `target/surefire-reports/` or `build/test-results/` at the run's root was modified after the run started (to the whole second, since some filesystems keep no finer mtime), every one of them parses, and their `tests` attributes add up to 0. If no fresh report exists, a report cannot be read, or neither directory exists (another build tool or a multi-module tree), nothing changes. Nothing is deleted: the mtime filter keeps stale reports out.
   - **JavaScript and TypeScript**: `core/stacks.py`'s node inference, where §5's rule already lives, records when `scripts.test` is exactly `echo "Error: no test specified" && exit 1`. `init` still runs the baseline, so a toolchain that does not build is still NO-GO. When the run gives kind `failed`, the reason is the placeholder. `init.py` gets only an evidence string.
   - **Go, Kotlin, .NET, PHP, Ruby, Rust, Swift: unchanged.** How each behaves on a repository with no tests has not been measured. That is a follow-up.
3. **The way on.** With `no-tests`, init's line ends the gate's sentence with the next step: `…the mutation gate refuses every change under <scope> until one is measured: add a first test that TEST_CMD runs, then run init again`. The gate fails closed: a missing baseline refuses every change in scope, it never lets one through. The step is the user's: lights-out writes no test. A first suite that lights-out's own roles propose as a reviewed pull request, shown on the board apart from the repository's own baseline, is the follow-up the owner announced as M108; ADR 0143's refusal to invent a test command stands.
4. **Unchanged:** lights-out writes no test into anyone's repository. The corpus stays as it is (ADR 0142). The board's code stays as it is: the reason flows through it verbatim. `core/gates/mutation.py` is still NO-GO on any non-zero exit. A `no-baseline` is still not an `init` that passed (ADR 0143 §10).

## Alternatives rejected

- **lights-out writes a test for the repository.** lights-out would be judging files the repository does not have (ADR 0143), and the score would measure our test.
- **Counting `no-tests` as an `init` that passed.** It raises `c` when nothing was measured.
- **A static scan for test files across stacks.** petstore has a test file, an empty class, so the scan would answer "tests exist".
- **Swapping the three rows out of the corpus.** That is the owner's call, and it needs an amendment to ADR 0142 §1.
- **A dedicated exit code.** The space is shared: 124 is `timeout` (and init.py already distrusts busybox's), 125 to 127 belong to the engine and the shell, 128+n to signals, and test tools have their own codes. A `MUTATION_CMD` that is not our runner can return any of them. An exit code also carries no evidence.
- **Only refusing the Java run with zero tests.** It removes the false 0.0, but all three rows stay on the generic reason.
- **Skipping the run when the placeholder is present.** A toolchain that does not build would hide behind `GO: init`, and init would need a second path.
- **The placeholder check in the JS runner.** The runner would have to map `npm test` back to a script, after `npm ci`, and change minimal-js's copy too.
- **Clearing stale JUnit reports first.** That deletes files in the tree under test.
- **Matching "NO TESTS RAN" or "no tests collected" in the output.** That wording belongs to the tool and changes between versions. The exit code is documented.

## Consequences

- **The one that will hurt:** "no test" is evidence where it appears, and its absence proves nothing. Eight runners cannot say it, and Java's sibling `mutate.py` runners may still turn a suite that runs nothing into "a score of 0.0". Until each one is measured on a repository with no tests, a 0.0 on the board does not prove the suite is weak.
- Exit code 5 is a convention. A user's command that exits 5 for another reason gets reported as "no test": a wrong reason, never a number. A wrapper that maps 5 to another code gives the generic reason.
- The new `mutate.py` is stricter. With a suite that runs zero tests and a baseline set by hand, the gate turns from GO to NO-GO. A contract keeps its own copy of the runners until it copies them again (ADR 0033).
- petstore's `init` should be about 380 s shorter.
- The runner copies change with the originals: `workloads/minimal-java/.lights-out/runners/mutate.py` and `.lights-out/runners/mutation.sh`. minimal-js does not change.
- Golden rule: `./go demo` and `demo-gates` do not run `init`'s baseline, and the bundled suites run tests. No key, no account.

| Number | Value | Provenance |
|---|---|---|
| No-test exit code | 5 | External: Python's `unittest.main` docs, pytest's exit-codes reference |
| Tests counted | 0 | Definition |
| Time saved on petstore | about 380 s | Measured: the mutants' share of `init` on run 51052536869 |
| `init` limit, `c`, `n` | 900 s, 4, 7 | The owner's decisions (ADR 0143 §2, ADR 0147) |

## Acceptance

On the landing branch, the board prints `GO: real-repos — 8/8 measured, control rolled back, 7 rolled back, 4 inits passed`, and the committed board is that run's artifact. Tests are written from this ADR. `./go ci`, `./go demo` and `wrapper-canary` are green. The table was a prediction; the sixth board (run 51981652606, 2026-12-26) measured it as written, and petstore's row took 4.2 minutes instead of 10.3:

| Repository | Reason before | Reason after | `init` | After `init` |
|---|---|---|---|---|
| uv-docker-example | the mutation run failed: … (see stderr) | the suite runs no test: the test command exited 5, no test ran | no-baseline | rolled back |
| docker-http-https-echo | the mutation run failed: … (see stderr) | the suite runs no test: package.json's scripts.test is npm's placeholder | no-baseline | rolled back |
| swagger-petstore | a score of 0.0 (0/78 mutants killed) … | the suite runs no test: the clean run passed and its JUnit reports count 0 tests | no-baseline | rolled back |

Verified on that run: surefire writes a `TEST-*.xml` with `tests="0"` for petstore's empty class.

## Amendment 2026-12-26

**Context.** §2 left Go, Kotlin, .NET, PHP, Ruby, Rust and Swift unchanged because nobody had measured them, and §Consequences warned that a 0.0 from them proves nothing. They were measured on GitHub runners, in the toolchain images `core/stacks.py` drafts, with the test command it drafts. Each stack got a planted repository with no test, one with an empty test file or class, and a control with one passing test (runs 51995290308 and 51996029338):

| Tool | No test | Empty test file or class | Control |
|---|---|---|---|
| `go test ./...`, Go 1.24 | 0 | 0 | 0 |
| `gradle test`, Kotlin, Gradle 8 | 0, no report | 0, no report | 0, `TEST-*.xml` with `tests="1"` |
| `gradle test`, Kotlin, Gradle 9 | 0, no report | 1 | 0, `tests="1"` |
| `mvn test`, Kotlin, surefire 3.5.2 | 0, no report | JUnit 5 declared: 0, no report; no JUnit: 0, `TEST-CalcTest.xml` with `tests="0"` | 0, `tests="1"` |
| `dotnet test`, SDK 8.0 and 9.0, VSTest | 0 | 0 | 0 |
| `vendor/bin/phpunit`, PHPUnit 10, 11, 12 | empty `tests/`: 0; no `tests/`: 2 | 1 | 0 |
| `bundle exec rspec`, Ruby 3.3 | 0 | 0 | 0 |
| `bundle exec rake test`, minitest | 0 | 0 | 0 |
| `cargo test`, Rust 1.85 | 0 | 0 | 0 |
| `swift test`, Swift 6.0 | 1 | 0 | 0 |

None of these commands writes a report by default, except Gradle and surefire. A non-zero exit is already "the suite does not pass": the generic reason, never a number. An exit 0 is followed only by the tool's wording (`[no test files]`, `No tests executed!`, `0 examples`, `running 0 tests`, `Executed 0 tests`, `No test is available`), which §2 does not read.

Python's own runner was checked on the same runs. `stacks/python/runners/select.py` shadows the standard library's `select` module wherever that module is not built into the interpreter: Python puts a script's own directory first on `sys.path`, and `socket` imports `selectors`, which imports `select`. In the official `python:3.11-slim`, `3.12-slim` and `3.13-slim` images, a `select.py` beside a script that imports `socket` is the one imported. It is not in `3.14-slim`, nor in Ubuntu 24.04's own Python 3.12, where `select` is built in. End to end (run 51996280498), the runner at 3bb55df fails every run whose suite has a test, at `select.py map failed (exit 1)`, on 3.12 and 3.13, and scores 9 of 11 on 3.14. Renamed, it scores 9 of 11 on all three.

**Decision.**

1. **Kotlin takes the Java rule, word for word.** `stacks/kotlin/runners/mutate.py` gets §2's check from `stacks/java/runners/mutate.py`, with the same reason. The fact is surefire's: a test class with no test, and no JUnit declared (petstore's case), gives a fresh `TEST-*.xml` with `tests="0"` and exit 0. End to end on `maven:3.9-eclipse-temurin-21` (run 51996280498), that repository ends `no-tests` before any mutant, and the control kills 3 of 3. Gradle writes no report for a class with no test. On Gradle 8 the clean run exits 0, so nothing is claimed, and Kotlin and Java on Gradle 8 can still give a 0.0 that proves nothing. Gradle 9 exits 1 (`failOnNoDiscoveredTests`), the generic reason. The same is true when surefire runs JUnit 5 on an empty class: no report, nothing claimed.
2. **Go, .NET, PHP, Ruby, Rust and Swift: unchanged.** Their tools state nothing beyond the exit code, and that code is 0 for at least one layout with no test. Their 0.0 still proves nothing, and the board's reason for them stays the generic one.
3. **`select.py` becomes `reach.py`**, in `stacks/python/runners/` and its copy in `.lights-out/runners/`. No standard library module has that name. It is ADR 0076's file under a new name, and nothing else changes. A repository that copied the runners before keeps `select.py` until `./go init` copies them again (ADR 0033). If its runners' Python is 3.11 to 3.13 from the official images, its mutation runs with a test fail until then.

**Alternatives rejected.**

- **Asking the tool for a report through the environment.** `GOFLAGS=-json` would give test2json's documented `skip` action for a package with no test. But `GOFLAGS` reaches every `go` command in `TEST_CMD`, and `go vet -json` exits 0 with findings, so `go vet ./... && go test ./...` would stop failing. `SPEC_OPTS=--fail-if-no-examples` turns RSpec's "no example" into exit 1, the code of every failure. The VSTest TRX logger, PHPUnit's `--log-junit` and `swift test --xunit-output` need a flag in the repository's command, and lights-out does not rewrite that command (ADR 0143).
- **Reading the wording.** §2 already rejects it: the text belongs to the tool and changes between versions.
- **The Microsoft.Testing.Platform exit code 8 ("zero tests ran").** Only the test executable returns it. On SDK 9, `dotnet test` turns it into 1, and VSTest, which the templates still use, returns 0.
- **`python3 -P` instead of the rename.** The flag has to go into every place that starts the file, and cosmic-ray starts it with whatever `python3` comes first on `PATH`. The rename works on any interpreter.

**Consequences.**

- **The one that will hurt:** §Consequences still holds for six stacks, and for Java and Kotlin on Gradle 8. On the board, a 0.0 from them needs someone to read the log before it is called a weak suite.
- The Kotlin runner is as strict as the Java one: with a suite that runs zero tests and a baseline set by hand, the gate turns from GO to NO-GO.
- No runner copy changes for Kotlin: no workload ships one. The Python copy in `.lights-out/runners/` changes with the original, and `ci/init.sh` checks that they match.
- Golden rule: `./go demo` does not run `init`'s baseline. The Python runner it copies only changes a file name. No key, no account.

| Number | Value | Provenance |
|---|---|---|
| Exit codes in the table | as listed | Measured: runs 51995290308, 51996029338 |
| Python versions where `select.py` shadows | 3.11, 3.12, 3.13 (official images) | Measured: run 51995290308; end to end on 3.12 and 3.13, run 51996280498 |
| Kotlin end to end | `no-tests`; control 3/3 killed | Measured: run 51996280498 |
