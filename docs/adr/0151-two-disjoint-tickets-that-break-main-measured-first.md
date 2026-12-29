# ADR 0151 — Two disjoint tickets that break main together: measured first, declared symbols only on the numbers

- Status: proposed (phase A measured; the owner chose §3's fix first, built in the amendment of 2026-12-30; phase B not built)
- Date: 2026-12-29
- Milestone: M109
- Builds on: [ADR 0053](0053-tests-that-prove-and-tickets-that-wait.md) §5 (two open tickets never hold the same file), [ADR 0056](0056-main-always-green-without-a-queue.md) (main checked after merge, bisect, revert, rework), [ADR 0120](0120-auto-spec-split-parallel-fleet-and-m24-harness.md) (`core/runner.py --workers N`)

## Context

ADR 0053 keeps perimeters disjoint file by file: a ticket whose `## Perimeter` overlaps a holder's waits at `opened`. ADR 0056 says what that does not cover: "two disjoint diffs can still break main together: one renames what the other starts calling". It cures that after the merge. The main check finds main NO-GO, bisects to the culprit's merge, reverts it through the code host, and sends the culprit's ticket back to the dev-worker. Since ADR 0120 the runner runs disjoint tickets at the same time, so the case is no longer rare.

[naw103/foremerge](https://github.com/naw103/foremerge) (Apache-2.0, 1.0.0, 2026-12) stops it before the code is written. Each agent declares the scopes it will touch with an operation (`symbol:PaymentService=replace`, `=extend`). Two declarations on the same scope where at least one operation does not preserve what the other relies on give a blocking finding. There is no model and no lock, only deterministic rules. Two of its measured lessons matter here:

- Inferring the operation from prose does not work. On its probe, inference caught 1 real conflict in 10 and raised a false HIGH on 9 of 9 compatible pairs. The operation has to be declared.
- In its benchmark (boltons, 18 colliding pairs, 72 runs per setup), a plain notes board with no checks did as well as foremerge: 1 and 2 broken merges in 72, both from one pair whose hidden test was faulty, against 68 in 72 with no coordination. Most of the value is in declaring and in making it visible.

Before building anything, the owner asked what ADR 0056's cure actually costs here.

## Decision

1. **Phase A, built: the gate `ci/collision.sh`.** It runs in `./go ci` with no plane, no engine and no key. The logic is in `ci/checks/collision.py` (ADR 0094). The world is a temp root. These parts are real: `core/tower.sh`, `core/runner.py --once --workers 2`, the spool bus, the sqlite store, `core/assign.py`, `core/steps/merge.sh` and `core/steps/mainline.sh`. These are stubs, in `ci/checks/collision_stubs.py`: the code host (ci/mainline.sh's contracts over a bare repository), the Tracker, and the steps that would run a worker, CI or a release. The workload and its four patches are hand-written fixtures in `fixtures/collision/`, and each `run.json` says `hand_written: true`. The judge is the workload's own `unittest` suite. Ticket 0001 renames `metrics_text` to `render_metrics` in `app/metrics.py`. Ticket 0002 adds `app/report.py`, which calls `metrics_text`. Each passes its suite alone. Together they do not.
   - **collision:** 0001 and 0002 are opened together and the runner drains the bus to the end, second attempts included.
   - **waiting:** 0001 runs alone to the end. Then 0002 is opened, and its worker starts from the main 0001 left, so its only attempt calls the new name.
   - The one line is `GO: collision — main red, <ticket> (<role>) reverted; against waiting +<s> steps, +<g> gate runs, +<a> attempt(s), +<r> revert(s)`. It counts tower steps (every history entry after `open`, failed ones included), judge runs (CI's and the main check's), dev-worker attempts and reverts. It is NO-GO when the waiting run does not land both tickets on a green main, when the collision does not reproduce, when main is left red, when a ticket does not land, or when more than one ticket is sent back. Every clause is first proven on a planted summary.
2. **Phase B, not built: declared symbols.** This is the proposal the owner decides on from the numbers below. `## Perimeter` also accepts `symbol:<name>=<op>` lines, with foremerge's operations: `add`, `extend` and `modify` preserve, while `replace`, `remove`, `rename` and `migrate` do not. `core/perimeter.sh` ignores these lines for files. `core/assign.py` makes a ticket wait when a holder declares the same full symbol and at least one of the two operations does not preserve. The wait is the same as for an overlapping glob, and its one line names both tickets, the symbol and both operations. There is no alias tier, no token similarity, no advisory MEDIUM and no inference from prose. The architect may propose `symbol:` lines in the existing `propose_perimeter(ticket, paths)` list without changing the tool's signature (ADR 0120, `ci/evals.sh`). If that breaks the L0 replays, the lines stay hand-written. Phase B also needs §3's fix first, or the symbol check inherits the same hole.
3. **Found while measuring: under `--workers 2`, ADR 0053's hold does not hold.** `core/assign.py` counts a holder only while the holder's document is in a HOLDING state (`pr-opened` onward). A ticket stays `opened` for its whole assign step, which is the dev-worker's whole run. Two assigns running at once therefore never see each other. The read-modify-write of `perimeters/held` also has no lock, so the later write drops the earlier entry. The fix is for the owner to choose, as its own change or as the first step of phase B. One option is to count an `opened` ticket's held entry as holding until its assign step has ended. Another is to give `perimeters/held` a compare-and-set write. Putting `assign` in the runner's `SERIAL_STEPS` would also fix it, but it would serialize the dev-workers and undo the fleet.

## Measured

On the development machine, 2026-12-29, branch `land/m109-declared-scopes`:

- **The collision, 9 runs of `ci/collision.sh`, all GO, all with the same numbers.** Against waiting: **+4 steps, +2 gate runs, +1 attempt, +1 revert**. In absolute terms: 14 steps, 4 judge runs and 3 attempts for the collision, against 10, 2 and 2 for waiting. Main went red in 9 of 9 runs and was green again at the end of the same `mainline` step, after one bisection and one revert.
- **Which ticket is reverted depends on which merge lands first, and the runner does not fix that order.** The rename was reverted in 6 of 9 runs, the caller in 3. When the caller lands first, the rename is the culprit, and its second attempt can only keep `metrics_text` as an alias, because the caller is outside its perimeter. The design gets worse to fit the order of the merges.
- **The hold (§3):** `perimeters/held` lost an entry after the two concurrent assigns in 9 of 9 collision runs. With 0002's perimeter widened to also claim `app/metrics.py`, the two tickets overlap. At `--workers 2` both were assigned and both landed in 5 of 5 runs, and neither waited. At `--workers 1`, 0002 waited at `opened` in 2 of 2 runs.
- **What the extra steps cost on the bundled app**, from the `mainline` job of GitHub Actions run 52380198821 (`./go demo-mainline`, tickets 0020 and 0021, the same rename-and-call pair on the meetups app). One judge run of the tree gates took 24–34 s. The main check with its bisection and revert took 93.5 s, from `mainline (state merged)` to `main-green`, with three gate runs and one revert PR. A CI step took 65–87 s. A dev-worker attempt is not exercised at L0. The one live attempt on record with a duration and a price is ADR 0087's: tenacity-03, $1.39 in 495 s on Gemini.
- **So one collision costs about** one extra dev-worker attempt (≈ 495 s and ≈ $1.39 at that measure), one extra CI (≈ 65–87 s) and a main check with bisection and revert (≈ 93.5 s). That is about 11 minutes and $1.39, plus a red main for about 93.5 s, during which every `assign`, `rework` and `release` is refused (ADR 0056 §5). Waiting has a cost too, and these runs do not measure it: the second ticket starts only after the first has gone through its whole cycle on main.

## Provenance

- 9 of 9, 6 of 9, 3 of 9, +4, +2, +1, 14, 10, 4, 2, 3: measured, `sh ci/collision.sh` run 9 times on the development machine, 2026-12-29.
- 5 of 5 and 2 of 2: measured, the same world with the overlapping perimeter, at `--workers 2` and `--workers 1`.
- 24–34 s, 93.5 s, 65–87 s: measured, the timestamps of the `mainline` job of GitHub Actions run 52380198821.
- $1.39 and 495 s: measured, ADR 0087 ("D: tenacity-03's first run").
- `--workers 2`: a decision of this ADR, two tickets and two workers so both run at once, inside ADR 0120's 1..8.
- 1 in 10, 9 of 9, 1 and 2 in 72, 68 in 72: foremerge's own measurements, cited from its repository and not reproduced here.

## Alternatives rejected

- **Running foremerge itself** (its binary, MCP server, SQLite ledger or cloud). That would mean a new adapter outside the plan's §4 table and a second source of truth beside the StateStore. The idea is taken, not the code. Nothing of foremerge is copied.
- **Non-blocking claims.** A perimeter blocks on purpose (ADR 0053).
- **Inferring the operation from the ticket's prose.** foremerge measured it at 1 conflict in 10.
- **An alias tier, token similarity, or an advisory MEDIUM.** They add guesses to a check that is deterministic today.
- **`api:`, `schema:` and `config:` scopes.** Phase A only shows the symbol case.
- **Checking that a diff stays inside its declared symbols.** That needs a parser per language, one adapter per stack.
- **A merge queue.** It was rejected by ADR 0056, and nothing measured here changes that.

## Consequences

- `./go ci` gains one gate, `collision`: about 13 s on the development machine with two runs, 25–45 s with the amendment's third. It needs git, make and python3, which the toolchain already has.
- With phase B, the gate's line will change to say that 0002 waited and main stayed green.
- §3 mattered even without phase B: with the fleet at two or more workers, the file-level hold missed overlapping tickets that were assigned together. The amendment of 2026-12-30 closes it on one host.
- The logbook (`core/logbook.py`, `perimeters_held`) still marks a holder as holding by its state alone, so a ticket whose assign is running shows as not holding until `pr-opened`. Its schema does not change; showing the claim there is a follow-up.

## Amendment 2026-12-30: the hold holds from the moment `assign` starts

The owner chose §3's fix first, as its own change, and phase B is not built (2026-12-30: "prima il fix della tenuta dei perimetri"). This amends [ADR 0053](0053-tests-that-prove-and-tickets-that-wait.md) §5 for the fleet of [ADR 0120](0120-auto-spec-split-parallel-fleet-and-m24-harness.md).

1. **A claim is recorded with the ticket's history.** When `core/assign.py` admits a ticket, it writes the ticket's globs under `tickets`, as before. Beside them, under `claims`, it writes the number of entries in the ticket's own `history` at that moment: `{"tickets": {<id>: [<glob>, ...]}, "claims": {<id>: <n>}}`. `tickets` keeps its shape, so the logbook and every other reader are unchanged.
2. **A holder at `opened` holds while its assign runs.** A listed ticket holds its perimeter when its document is in a HOLDING state, as before, or when its document is `opened` and its history still has exactly the `claims` count. The tower writes nothing to a ticket's document while a step runs. It appends one entry when the step ends: `pr-opened` on success, which is HOLDING, or the failed attempt, which ends the claim. So a ticket holds from the moment its assign admits it, for the worker's whole run, and stops holding when that assign fails. A ticket listed with no claim (a document written before this amendment) is judged by its state alone, as before. A tower killed during an assign leaves the claim standing: the ticket keeps holding until `./go resume` (whose own history entry ends the claim) or until its document moves. That fails closed, never open.
3. **One assign at a time reads and writes `perimeters/held`.** Reading the document, reading each holder's state, judging the overlap and writing the document happen under an exclusive `flock` on `.crew/perimeters.lock` (`PERIMETERS_LOCK` names another file). Only that check is serialized; the worker's run is not. The lock is local to one host, like ADR 0120's fleet. Assigns on two hosts sharing one StateStore are not covered; that needs a compare-and-set write in the StateStore port, which is not built.
4. **The waiting line** names the holder's state, and for a claim at `opened` it says that the holder's assign is running.
5. **The proof.**
   - `core/tests/test_assign.py`, from this amendment: a claim count is written beside the globs; a holder at `opened` whose history still has its claim count holds, and one whose history grew does not; an entry with no claim at `opened` releases, as before; two assigns run at once on overlapping perimeters, so that exactly one is admitted; two run at once on disjoint perimeters, so that both entries are kept.
   - `ci/collision.sh` gains a third run, **overlap**. Ticket 0002's perimeter also claims `app/metrics.py`, and both tickets are opened together at `--workers 2`. One is admitted and lands; the other waits at `opened` with its assign refused; `./go resume` then sends it through to `held`. In the collision run, `perimeters/held` lists both tickets after the two concurrent assigns: a lost entry is now NO-GO, not a line on stderr. The line ends `; overlapping perimeters: <ticket> waited`.

### Measured after the fix

On the development machine, 2026-12-30, `sh ci/collision.sh` and the same overlapping world:

- **overlap:** with 0002's perimeter widened to claim `app/metrics.py`, exactly one ticket waited at `opened` at `--workers 2` in 9 of 9 runs (0001 in 4, 0002 in 5); before the fix both proceeded, in 5 of 5. The ticket that waited was sent through by `resume` and both ended `held` on a green main, in 9 of 9.
- **held:** `perimeters/held` listed both tickets after their concurrent assigns in 9 of 9 collision runs; before the fix it lost one in 9 of 9.
- **collision:** unchanged by the fix: +4 steps, +1 attempt and +1 revert in 10 of 10 runs, +2 gate runs in 9 and +3 in 1. The judge runs depend on how the two tickets' `mainline` steps interleave with their merges, which the runner does not fix. The culprit was the rename in 7 and the caller in 3.

### Provenance of the amendment

- 9 of 9, 4, 5, 10 of 10, 9 and 1, 7 and 3: measured, `sh ci/collision.sh` on the development machine, 2026-12-30, the first run after the fix and nine more. 5 of 5: §3's measurement before the fix.
