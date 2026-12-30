# ADR 0154 — A first test suite, proposed as a ticket

- Status: accepted (M108, built on 2026-12-30 in an autonomous run the owner authorized; the coordinator lands it, the owner reviews it at landing)
- Date: 2026-12-30
- Milestone: M108
- Amends:
  - [ADR 0143](0143-real-repository-fixes.md) and [ADR 0150](0150-a-suite-that-runs-no-test-says-so.md) §3, §4: lights-out still writes no test into a repository on its own; on `no-tests`, init writes a ticket that proposes one (§1).
  - [ADR 0053](0053-tests-that-prove-and-tickets-that-wait.md) §2: test-proof's exception for a first suite (§3); §6: the base check on such a ticket (§4).
  - [ADR 0019](0019-control-plane-at-m6.md) §1: the merge step leaves a first suite's merge to the person (§5).
  - [ADR 0037](0037-attach-a-repository.md) §8: at L0, an attached repository's own recording is replayed (§6).
  - [ADR 0142](0142-real-repository-corpus-and-coverage-scoreboard.md): the board's `first_suite` column (§8).

## Context

ADR 0150 §3 left the next step to the user. When init finds that a repository's suite runs no test, the mutation gate fails closed and refuses every change under the scope, and init's line ends with `add a first test that TEST_CMD runs, then run init again`. ADR 0143 forbids lights-out to write tests into anyone's repository, and ADR 0150 rejected it again: lights-out would be judging its own test, and the score would measure that test.

Three of the eight board repositories stop there (run 51981652606): uv-docker-example (unittest exits 5), docker-http-https-echo (`scripts.test` is npm's placeholder) and swagger-petstore (an empty test class, no JUnit in the pom). The owner announced M108 as the follow-up: lights-out's own roles propose a first suite, as a pull request the user reviews, and the board shows it apart from the repository's own baseline.

Three rules stand in the way of such a pull request:

- **test-proof** (ADR 0053 §2) wants a changed test to fail on the base, unless only test files changed. A first suite often has to change the test command's file too: npm's placeholder is in `package.json`, and petstore's pom has no JUnit. Then the gate runs the new tests on the base, and they fail there because the placeholder exits 1 or the tests do not compile. That is a GO whose reason is false: a characterization suite describes the base, so it would pass there if it could run.
- **the base check** (ADR 0053 §6) runs `test` on the base before a ticket starts on an attached repository. On these repositories that run is red because there is no test (exit 5, the placeholder's exit 1), so the ticket would wait forever for the fix it is.
- **the merge step** merges a judged pull request on its own. A suite that lights-out's roles wrote would then land in someone's repository without their merge.

## Decision

1. **init proposes, and runs nothing.** When the baseline ends with `no-tests` (the runner's kind, or a failed run over npm's placeholder: ADR 0150 §1, §2), init writes one ticket into the contract's tickets directory, `<contract>/tickets/<id>.md`. That is the file Tracker's directory of an attached repository (ADR 0037 §2), the same directory the console's editor and the intake write into.
   - **Id.** The id is the next free one there (`core/spec.py`'s `next_id`, ADR 0059 §4): 0001 on a fresh contract. The file is created exclusively.
   - **One proposal per contract.** If a ticket with a `## First suite` section is already there, init writes nothing and names that ticket, so a second init proposes nothing new.
   - **The ticket.** It has the shape every ticket has, with `- Status: proposed`, `## Problem` (the evidence, the scope the gate refuses, why), `## Acceptance criteria` (three Given/When/Then criteria the spec gate accepts), `## Perimeter` (§2), `## First suite` and `## Notes for the implementer`.
   - **The `## First suite` section.** It records the base commit, the evidence, `TEST_CMD` and the test command's files. It is the marker §3 to §5 read.
   - **No run starts.** init opens no ticket and starts no role. The person starts it like any other ticket (`./go request TICKET=<id>`).
   - **The line.** init's line keeps ADR 0150's next step and adds the proposal: `…until one is measured: add a first test that TEST_CMD runs, then run init again, or start ticket <id>, the first suite lights-out proposes in <contract>/tickets/<id>.md`. With `--apply --commit`, the ticket is committed with the contract.
   - **Only on `no-tests`.** A failed run, a timeout, no mutants and a score at or below `MUTATION_MARGIN` propose nothing: there a suite exists, and a characterization suite is not its fix.

2. **The perimeter is the new test files, plus the test command's files.**
   - **Test files.** Every glob of the drafted `WORKLOAD_TEST_PATHS`.
   - **The test command's files.** These are the files where the command `TEST_CMD` runs is defined:
     - `package.json` for javascript and typescript (`scripts.test`, where npm's placeholder lives);
     - the build file for java and kotlin (`pom.xml`, `build.gradle` or `build.gradle.kts`, whichever exists), where the test dependencies live: petstore's pom has no JUnit;
     - none for every other stack. Their drafted command (unittest or pytest discovery, `go test`, `cargo test`, …) runs a new test file as it is.
   - **No lockfile.** A first suite that needs a new dependency stops at the perimeter and says so. Widening the perimeter is the person's call.
   - **Never the contract.** The CI step takes `.lights-out/` from the base, so `TEST_CMD` there is not the pull request's to change.

3. **test-proof's exception: a suite whose subject is the base itself.** "Fails on the base" proves that a test describes the change. A first suite has no change to describe: it describes the base.
   - **When it applies.** Only when all three hold:
     - the ticket the gate is given (`GATES_TICKET`, set by the CI step) has a `## First suite` section;
     - the contract committed at the base (`git show <base>:<contract>/workload.env`) has `MUTATION_BASELINE` empty under init's provenance `the suite runs no test` (ADR 0150 §1);
     - every changed file is a test file or a test command file the ticket names.
   - **The verdict.** test-proof is GO by absence of subject, nothing run: `nothing ran: a first suite, whose subject is the base itself (<evidence>; docs/adr/0154 §3)`. In every other case the gate is unchanged.
   - **Why an exception, when only test files changed is already GO.** Without it, a first suite that changes `package.json` or `pom.xml` gets a GO for a reason that is not true (Context). With it, every first suite gets the same line, the one that says what was judged.
   - **Why the base, and not the ticket alone.** A ticket is text anyone can write. The base's contract is a fact the pull request cannot change: the gate reads it from the base commit.
   - **What proves the suite instead.** It passes on the head (the `test` gate). Then the baseline: after the merge, init or `./go mutation-baseline` measures it.
     - A suite that still runs no test stays `no-tests`.
     - One that kills too few mutants stays at or below `MUTATION_MARGIN` (ADR 0143 §1).
     - Either way `MUTATION_BASELINE` stays empty and the mutation gate keeps refusing every change in scope: the exception fails closed.
     - In short, "fails on the base" becomes "kills the base's mutants", measured by the gate's own tool.

4. **The base check accepts a base whose suite runs no test, for the first suite only.** `core/base-gates.sh` applies §3's first two conditions to the commit the worker will clone. When both hold, the base is not judged, nothing is cached, and the line says why: `[assign] base <sha>: not judged: ticket <id> is a first suite, and its base runs no test (<evidence>; docs/adr/0154 §4)`. Every other ticket on such a base waits as before. The pull request's head is still judged by all eight gates.

5. **The merge is the person's.** On a ticket with a `## First suite` section, the merge step merges nothing until the code host reports the pull request merged (`pr.sh`'s `merged`, one of the eight CodeHost verbs, ADR 0043 §5). Until then it fails with one line, and the ticket waits at `ci-passed`: `step-merge: ticket <id> is a first suite: the merge is yours (docs/adr/0154 §5); review PR #<n>, merge it at <head>, then ./go resume TICKET=<id>`.
   - **After the person's merge.** `resume` runs the merge step again. The rejudge rule finds the judged head on main (ADR 0019 §9's retry), and the adapter's merge is idempotent and checks that the merged head is the judged one. Then the ticket goes on like any other.
   - **A changed head.** If the head was changed after CI, the merge is refused as it is today.

6. **At L0, a repository's own recording.** ADR 0037 §8 still refuses the crew at L0 on an attached repository that carries no recording of the ticket. When the repository's contract holds `.lights-out/fixtures/<ticket>/<role>/`, the replay harness replays that recording instead of this checkout's `fixtures/`, and `run.json`'s `source` names it. This is how `workloads/untested` carries a first suite for ticket 0001.
   - **Written by hand.** Its `run.json` says `hand_written: true`, and the replay keeps it under `recorded` in the run the tower reads, with `source` naming the repository's own directory (ADR 0056 §7's convention, as in `demo-mainline`).
   - **Not a test double.** No recording of lights-out's own tickets is ever replayed onto someone else's repository.

7. **The proof at L0: `./go demo-first-suite`.** The `first-suite` job of `ci.yml` runs it on a plane of its own, with no key:
   - **Init.** `workloads/untested`, a Python repository with no test, becomes a repository of its own and is attached. init ends with no baseline, `the suite runs no test`, and writes ticket 0001.
   - **The contract.** The demo commits the draft, as a user would.
   - **To the pull request.** The tower opens the ticket. `assign` does not judge the base (§4) and replays the hand-written suite into a pull request. `ci` judges it with the eight gates and test-proof's line is §3's. The ticket reaches `ci-passed`, and the merge step refuses (§5).
   - **The person's merge.** The demo then merges through the code host's own verbs, as a person would. `resume` takes the ticket to `merged`.
   - **The baseline.** The repository pulls the merged main, and init, run again as a user would, writes a `MUTATION_BASELINE` above `MUTATION_MARGIN` into the contract.

8. **The board shows the first suite apart.** Each row of `real-repos.yml`'s board gains `first_suite`, with one of three values:
   - `null`;
   - `{"status": "proposed", "ticket": ".lights-out/tickets/<id>.md"}`: init wrote it on this run;
   - `{"status": "merged", …}`: the pinned commit already carries a first-suite ticket in its committed `.lights-out/tickets/`, and init passed.

   The page gets a "First suite" column. A `merged` row's baseline may measure our suite, so it is never counted among the inits that passed. Rows measured before this ADR have no `first_suite` and show an empty cell. Nothing else changes: the stages, the counts of every other row, and the `GO: real-repos` line. No run opens the ticket, so the column says what init proposed, not what a model wrote.

9. **Six roles, eight gates, unchanged.** The dev-worker writes the suite, and the test-reviewer reads it when risk asks for a review. No role and no gate is added.

## Alternatives rejected

- **init writes the tests.** ADR 0143 and ADR 0150 rejected it. lights-out would judge files it wrote, the score would measure our test, and nobody would have reviewed them.
- **A new gate (beside the eight) that measures the pull request's suite.** `./go mutation-baseline` already measures it after the merge, and the empty baseline already fails closed. A gate would run the whole mutation baseline in every CI run of one kind of ticket.
- **A seventh role, a "tester".** Six is a hard constraint (`ci/roles.sh`). The dev-worker already writes tests, and the test-reviewer already reads them.
- **Opening the ticket from init.** A model run, and its cost, would start without the person asking.
- **The exception on the ticket alone.** Anyone can write `## First suite` into a ticket. The base's committed contract is what the pull request cannot change.
- **Running the new tests on the base and inverting the verdict.** A first-suite test that fails on the base is a bug report, not a characterization. With the test command's file changed, the run fails for a reason that has nothing to do with the tests: the placeholder exits 1.
- **The intake (`<id>.intake.md`).** An intake is a client's own words for the product role's interview (ADR 0090). init already knows the problem, the criteria and the perimeter, so a ticket the spec gate can check is the honest form.
- **The tower merges the first suite after its gates.** Tests would land in someone's repository without their merge, which is what ADR 0143 refused.
- **Proposing on every no-baseline reason.** A failing suite or a weak one needs its own fix. A characterization suite added beside it would hide that fix.

## Consequences

- **The one that will hurt:** a characterization suite pins today's behaviour, bugs included. Fixing such a bug later looks like a regression to that test. The ticket's notes tell the worker to leave out a test that would assert a bug and to name it in the pull request instead. That is also why the merge is the person's.
- The exception in §3 is narrow. A first-suite ticket on a base that has a baseline is judged by the normal rule, and so is a pull request that touches a file outside the test paths and the named test command's files.
- At L0, only a repository that carries its own recording gets as far as a pull request. On every board repository the ticket needs L1, a model.
- On the real-repos board, init writes a ticket into the draft of the three no-tests rows. up, smoke, the bad commit and the rollback do not read it.
- A contract that proposed a first suite keeps the ticket until the person closes it (`./go close`, ADR 0149) or merges it.
- Golden rule: `./go demo` does not run init's baseline and opens no first suite. `demo-first-suite` is a target and a CI job of its own, at L0, with no key and no account.

| Number | Value | Provenance |
|---|---|---|
| Ticket id | the next free one, 0001 on a fresh contract | Decision: `core/spec.py`'s `next_id` (ADR 0059 §4) |
| Test command's files | `package.json`; `pom.xml`, `build.gradle`, `build.gradle.kts` | Measured: the three no-tests rows of run 51981652606 (ADR 0150's table) |
| The suite's bar | a baseline above `MUTATION_MARGIN`, 0.10 | ADR 0143 §1's rule over `policy/merge.env`; no new number |
| Proposals per contract | one | Decision: a second init names the first one |

## Acceptance

On the branch tip, the `first-suite` job of `ci.yml` prints `GO: demo-first-suite`, after init's line names ticket 0001, test-proof's line is §3's, the merge step waits for the person (§5), and init, run again on the merged main, writes a mutation baseline above `MUTATION_MARGIN`. ci, self, stranger, podman, package and site are green. The tests are written from this ADR: the proposal (§1, §2), the exception and where it does not apply (§3, §4), the person's merge (§5), the repository's own recording (§6), and the board's column (§8).
