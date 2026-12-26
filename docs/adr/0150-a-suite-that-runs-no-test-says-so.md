# ADR 0150 — A suite that runs no test says so

- Status: accepted (the owner approved the plan and the board target, c = 4, on 2026-12-26)
- Date: 2026-12-26
- Milestone: M107
- Amends: [ADR 0143](0143-real-repository-fixes.md) §1 (a fifth reason) and §5 (npm's placeholder has a reason of its own, and is still not fixed); [ADR 0042](0042-gates-anywhere-init-and-the-toolchain-contract.md) §1 (a runner that exits non-zero may end with one error line)

## Context

On the fifth board (run 51052536869), three `init`s end `no-baseline` for one reason: the repository has no test that runs. The board does not say so. uv-docker-example (unittest: "Ran 0 tests", exit 5) and docker-http-https-echo (`scripts.test` is npm's placeholder) get the generic "the suite does not pass, runs no test, or the tool failed". swagger-petstore gets "a score of 0.0 (0/78 mutants killed)", which is false: its only test class is empty, surefire reported `Tests run: 0` and BUILD SUCCESS, and the Java runner took that as a passing suite. It then spent about 380 s of `init`'s 900 s on 78 mutants that nothing could kill.

## Decision

1. **A fifth kind, `no-tests`.** A runner that finds no test on the clean run, before any mutant, prints one last stdout line `{"error": "no-tests", "reason": "<evidence>"}` and exits 1. Today `core/mutation_baseline.py` ignores stdout on a non-zero exit. From now on, for an exit other than 124 and 125, it reads the last line. A string `reason` with `error` set to `no-tests` gives kind `no-tests`. Anything else is `failed`, as today. `init` prints `no mutation baseline: the suite runs no test: <evidence>`, with the evidence cut to one line. `./go mutation-baseline` uses the same words in its NO-GO line.
2. **Only where a tool reports it as a fact:**
   - **Python** (`stacks/python/runners/mutation.sh`): the clean run without the coverage hook exits 5. The Python docs for `unittest.main` say that exit code 5 "indicates that no tests were run or skipped", and pytest's exit-codes reference gives 5 as "No tests were collected". The hook run's status alone decides nothing.
   - **Java** (`stacks/java/runners/mutate.py`): the clean run exits 0, at least one `TEST-*.xml` under `target/surefire-reports/` or `build/test-results/` at the run's root was modified after the run started, every one of them parses, and their `tests` attributes add up to 0. If no fresh report exists, a report cannot be read, or neither directory exists (another build tool or a multi-module tree), nothing changes. Nothing is deleted: the mtime filter keeps stale reports out.
   - **JavaScript and TypeScript**: `core/stacks.py`'s node inference, where §5's rule already lives, records when `scripts.test` is exactly `echo "Error: no test specified" && exit 1`. `init` still runs the baseline, so a toolchain that does not build is still NO-GO. When the run gives kind `failed` and `MUTATION_CMD` is the one drafted from that script (not a committed one), the reason is the placeholder. `init.py` gets only an evidence string.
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

On the landing branch, the board prints `GO: real-repos — 8/8 measured, control rolled back, 7 rolled back, 4 inits passed`, and the committed board is that run's artifact. Tests are written from this ADR. `./go ci`, `./go demo` and `wrapper-canary` are green. The table is a **prediction**:

| Repository | Reason before | Reason after | `init` | After `init` |
|---|---|---|---|---|
| uv-docker-example | the mutation run failed: … (see stderr) | the suite runs no test: the test command exited 5, no test ran | no-baseline | rolled back |
| docker-http-https-echo | the mutation run failed: … (see stderr) | the suite runs no test: package.json's scripts.test is npm's placeholder | no-baseline | rolled back |
| swagger-petstore | a score of 0.0 (0/78 mutants killed) … | the suite runs no test: the clean run passed and its JUnit reports count 0 tests | no-baseline | rolled back |

Not yet verified: that surefire writes a `TEST-*.xml` with `tests="0"` for petstore's empty class. If it writes none, the row keeps today's 0.0 reason, and this table reports the miss rather than widening the rule.
