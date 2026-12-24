# ADR 0149 — A band paused, a ticket closed, a column's rules shown: two writes through the tower, and the kanban still moves no card

- Status: proposed
- Date: 2026-12-23
- Milestone: M106
- Amends:
  - ADR 0019 §1: the new terminal state `closed`, and `step` holds a step whose band is paused.
  - ADR 0055 §7: the `closed` column is not drawn.
  - ADR 0063 §2: the embedded table gains `role`, and its `bands` become a copy of core/tower.py's.
  - ADR 0079 §2: GO is refused while Release is paused, NO-GO never.
  - ADR 0125: two operator routes.
  - ADR 0047 §2: logbook 1.9.
- Unchanged: ADR 0059 §1 and ADR 0068 §1. No new drag, and the kanban sends no POST.

## Context
The owner approved three ideas for the kanban: pause a band, show each column's rules, and close a ticket with a reason. Only the tower moves a ticket (ADR 0055 §7, 0059 §1). Read in this checkout on 2026-12-23:

- **The bands exist only in the console**, in `#tower-machine.bands`. The intake states are in no band.
- **A step's landing is not fixed.** `merge` lands `merged` or `ci-failed`; `mainline` lands `main-green` or `ci-failed`; `rework` lands `pr-opened` or `needs-human`. So "into a band" cannot be derived and has to be decided.
- **There is a precedent for waiting without failing.** `assign` blocked by `depends_on` writes `wait` and returns, and core/epics.py publishes it again later.
- **The store has no compare-and-swap.** A step writes `merge(doc, result)` over whatever the document has become since it started.
- **Every 1.x logbook is validated against every committed 1.x schema** (ci/logbook.sh, b). The outcome verdict and the timeline phase are closed enums, so a minor cannot widen them.
- **Two names are taken.** `resume` restarts a stranded ticket (ADR 0034). `freeze` sets the Flags flag `release-freeze` (ADR 0013 §6, 0125).

## Decision

### 1. The bands move into the tower
core/tower.py gains `BANDS`:
- `spec`: requested, questions, spec-ready
- `build`: opened, pr-opened
- `test`: review, ci-passed, ci-failed, needs-human
- `release`: merged, main-green, held, rolled-back

The page's `bands` becomes a checked copy of this table.

### 2. Which steps a pause holds
A step is held when it starts in a paused band, or when its forward landing is in a paused band. The table below is a decision of this ADR, written from the step sources.

| step | starts in | forward landing | held by |
|---|---|---|---|
| interview, intake-answer, perimeter | no band | no band | — |
| clarify, answer | spec | spec | spec |
| spec | spec | opened (build) | spec, build |
| assign | build | build | build |
| ci | build | review, ci-passed (test) | build, test |
| review | test | test | test |
| rework | test | pr-opened (build) | test, build |
| merge | test | merged (release) | test, release |
| mainline | release | release | — |
| release | release | release | release |

- **A backward landing never holds a step:** questions, ci-failed, needs-human, rolled-back. A pause stops progress, never a verdict that sends a ticket back.
- **`mainline` is never held.** It judges code that is already on main and writes `mainline/main`, which `BLOCKED_BY_RED_MAIN` reads for every ticket. Holding it would hide a red main.
- **Commands are never held:** request, open, intake-confirm, answer, resume and screen-clear still publish. The step they publish is held when it runs.

### 3. How the hold is recorded, and how it ends
The check is in `Tower.step`, after the precondition and before `depends_on`, red main and the budget. It reads the STATE_STORE document `pauses/bands` once, and only for steps with a non-empty row:
- `get.sh` exits 1: nothing is paused.
- Any other non-zero exit: the step is refused as a red main is, and `./go resume` can restart it.

When the first paused band in the step's row holds it, the tower:
- writes `wait: {kind: "paused", band, step, since}`;
- appends `{step: "paused", state, at, band, held: <step>, attempt}` to the history;
- publishes nothing and exits 0;
- writes nothing at all if the ticket already waits on that band, so a redelivered event changes nothing.

What a hold does not do:
- It writes no `error`, so the ticket is not stranded and `resume` refuses it.
- The step's script never runs: no new attempt, no spend entry, and nothing for `REWORK_MAX_ATTEMPTS` or `SPEND_BUDGET_*` to count.

A step that is already running when the pause lands runs to the end and writes its result; the tower has no cancel (ADR 0034 §1). The step it publishes next is held when it is pulled from the queue.

`unpause <band>`:
1. Removes the band from `pauses/bands` and appends an entry to the band history.
2. Walks TICKETS_DIR, as core/epics.py's unblock pass does, for every ticket document that waits on that band and whose state is still its step's precondition.
3. If another band in the step's row is still paused, it rewrites `wait.band` to that band.
4. Otherwise it drops `wait`, appends `{step: "unpaused", state, at, by, via, band, resumed: <step>, attempt}`, and publishes the step. A failed publish is recorded as a failure, and `./go resume` can restart it.

Repair: `unpause` on a band that is not paused writes no band record but still runs step 2. This finishes an unpause that was cut short.

Refusals:
- `pause`: an unknown band; a band that is already paused (the line names who paused it and since when); an empty reason; a `pauses/bands` that cannot be read (so is `unpause`).
- `unpause`: a band that is not paused and has no ticket waiting on it.

### 4. Release, the canary and the human gate
- **A Release pause holds `merge` and `release` only.** A canary in flight runs inside one `release` step (core/step_release.py runs `make release`), and goes on to `held` or `rolled-back`.
- **GO waits for the pause to lift.** core/promote_cmd.py refuses GO while Release is paused, with one line naming who paused it, since when and why. GO is also refused when `pauses/bands` cannot be read (`get.sh` exits other than 0 or 1, or answers no JSON object with a `bands` object), as a held step is in §3; NO-GO never reads it.
- **Rollback is never refused.** PREPARE, NO-GO, `./go rollback` and `POST /v1/rollback` stay open. ADR 0079's gate is still the only way to 100%; GO gains one precondition.
- **`release-freeze` and a pause are separate.** `release-freeze` is the plane's switch: it stops launchpad deploys and shifts, a running canary included, inside or outside the tower. A pause is the tower's switch. Neither sets the other.
- **No "stop" beyond pause.** A run in flight ends on its own `TOKEN_BUDGET` or `TIMEOUT_S`. The plane's stop already exists: release-freeze and rollback.

### 5. Close
`closed` is a new terminal state, outside `PRECONDITION` and `NEXT`. A queued or redelivered event for a closed ticket is dropped by the precondition rule, so `step` does not change.

Outcomes are a closed list. Provenance: decision, the owner's request for M106.
- `dropped`: nobody wants it any more.
- `superseded`: another ticket does this work. `SUPERSEDED_BY` must name a TICKETS_DIR ticket that is not this one and is not closed; it is refused with any other outcome.
- `pivoted`: the need still stands in another form; the reason says which.

Close is allowed only when the ticket is at rest, so that no step can be running:
- its state is `questions` or `needs-human`, from which no step is requested;
- or its last history entry failed, so it is stranded;
- or it carries a `wait` (`paused` or `depends_on`).

Close is refused for:
- `merged`, `main-green` and `rolled-back`: the code is on main, and a revert is a new ticket;
- `held`: it goes through go-for-launch (ADR 0079);
- a ticket in flight: the line says "pause its band, then close";
- an intake: intake-confirm drops intakes;
- a ticket that is already closed;
- a ticket named in an open ticket's `depends_on`.

Close writes `state: closed` and `closed: {outcome, reason, by, via, at, from, superseded_by}`, removes `wait`, and appends `{step: "close", state: "closed", at, by, via, outcome, attempt}` to the history. It publishes nothing. `closed` is not in `HOLDING`, so the perimeter is released.

### 6. Commands and routes
- `./go pause BAND=<band> REASON=<text> [PAUSE_BY=<who>]`.
- `./go unpause BAND=<band> REASON=<text> [PAUSE_BY=<who>]`, which then drains the orchestrator as `resume` does.
- `./go close TICKET=<id> OUTCOME=<o> REASON=<text> [SUPERSEDED_BY=<id>] [CLOSE_BY=<who>]`.
- `*_BY` defaults to `unauthenticated` and `*_VIA` to `cli`. Each target prints one GO or NO-GO line.
- `REASON` is required for all three. Whitespace is collapsed, and it is at most 512 characters (`REASON_MAX` in core/tower.py). Provenance, decision: ADR 0125's operator reason limit, which is serve.py's `MAX_REASON_LEN`, so the CLI and the console accept the same reasons. Free text reaches the tower through the environment, as `ANSWER` does.
- `POST /v1/pause {band, paused, reason}` and `POST /v1/close {ticket, outcome, reason, superseded_by}`:
  - both need `operator` in `ROUTE_MIN_ROLE`, like `/v1/freeze` and `/v1/resume`;
  - both pass the shared checks (RBAC, Content-Type, Host and Origin) and are refused in snapshot and public mode;
  - bad input is a 400, and a press already running is a 409;
  - each runs `make pause|unpause|close` with the identity and `*_VIA=console` in the environment;
  - the server checks only the body's shape and the logbook (the band is listed; the ticket is listed and not closed). The tower decides the rest, and its line is returned.

### 7. Logbook 1.9
- **Top level `pauses`:** `{bands: [{band, paused, since, by, via, reason}], history: [{band, paused, at, by, via, reason}]}`, bands in `BANDS` order, or an unread object.
- **`tickets[].paused`:** null, or `{band, step, since}`.
- **`tickets[].closed`:** null, or the record from §5.
- **A closed ticket's outcome:** `{verdict: "NO-GO", judge: "human", line: "closed (<outcome>) by <by> via <via>: <reason>"}`.
- **Timeline rows reuse existing phases:** `wait` for a hold, `resume` for an unpause, `outcome` for a close.
- **`roles[].configured.skills`:** `"off"`, the list of `SKILLS=` paths when `ROLE_SKILLS=on`, or an unread object.
- **No enum is widened.**
- **A closed ticket sits in a `closed` column** after `COLUMNS`.
- **Older logbooks:** no `pauses` means no pause mark; no `skills` means skills are left out, never defaulted.

### 8. Console
- **A paused band's header** says, in text, "Paused by <by> via <via> since <since>: <reason>". On the phone, the band bar reads "<Band>, paused".
- **A held card's now line** has turn `stopped`.
- **Closed tickets leave the board.** The `closed` column is not drawn; one line under the board reads "N closed: listed on Tickets", where their outcome and reason are shown.
- **Column header rules:**
  - the actor of `NEXT[state]`, as icon and name;
  - "at most N attempts", on `ci-failed` only;
  - "skills off" or "skills: N files", when the step's `role` has a `roles[]` row.
  - The rules wrap and never widen a column; a collapsed or empty column, drawn 40 px wide, shows none.
- **The writes stay off the kanban.** Pause and unpause go in the ops bar (Overview, Launch), close on the ticket screen. Both use `#ops-dialog`, whose confirm stays disabled until a reason is given.
- **While Release is paused**, GO and `#drop-promote` are disabled with the pause's line; NO-GO and `#drop-rollback` are not.
- **Filters:** feature, priority and turn are already in the hash (ADR 0068 §5). No key is added.

### 9. Proof, written before the code
- **ci/tower.sh, on stubs:**
  1. Build paused: `open` leaves the ticket at `opened` with the §3 wait and history entry. Nothing runs or is queued; `attempt` and `spend` do not change; a duplicate event changes nothing.
  2. Unpause: one `assign` is published and runs to the end.
  3. Release paused: `merge` is held at `ci-passed`. A ticket at `merged` runs `mainline` to `main-green`, then `release` is held.
  4. A stub `ci` that pauses Test while it runs still writes its result; the step it publishes is held.
  5. Test paused at `ci-failed`, attempt 1: three redelivered `rework` events leave `attempt` at 1 and add no rework or spend entry.
  6. Every refusal in §3 and §5, each changing nothing.
  7. Close from each allowed state; a queued event after the close is dropped.
  8. `HELD_BY` equals §2's table; its keys equal `PRECONDITION`'s; `BANDS` joined equals `COLUMNS`; `REASON_MAX` equals `MAX_REASON_LEN`.
- **ci/promote.sh:** GO is refused while Release is paused; NO-GO is recorded with its reason.
- **ci/logbook.sh:**
  - the 1.9 golden, from stubs with Build paused, a ticket held at `opened` and a closed ticket, is byte-equal and validates against 1.0 to 1.9;
  - the embedded `bands` equal `BANDS`;
  - every `role` is a roles/ directory and matches the golden's spend entries;
  - serve.py's refusals: snapshot and public, a role below operator, no reason or one over 512 characters, an unknown band or a closed ticket, a press already running.
- **ci/console-ui.py, over golden 1.9:**
  - the paused band's text and the phone bar;
  - the held card's now line;
  - no `closed` column, and the count line;
  - the column rules in both themes at AA contrast;
  - the 1440 px fit unchanged;
  - "Your turn only" still shows exactly 0009, 0007, 0004 and 0005;
  - the kanban sends no POST;
  - the dialogs POST only after a reason;
  - on a logbook derived from the golden with Release paused: GO and `#drop-promote` disabled, rollback enabled;
  - a 1.8 logbook shows no pause and no skills.

## Alternatives rejected
- **Drag a card to pause or close it.** ADR 0079 keeps one draggable card, and a drag is easy to do by mistake.
- **A pause kept in the page only.** The tower and the CLI would ignore it: a hidden mock.
- **A pause through the Flags adapter.** The tower would depend on the plane and a vendor adapter, and the audit would sit in .crew, not in the logbook.
- **Pausing Release also sets `release-freeze`.** Two writers for one flag: an unpause could lift someone else's freeze.
- **A seventh role.** These are a person's commands, like `answer`.
- **A pause per column.** Thirteen switches instead of four, and a ticket would hop between columns of the same band.
- **"Stop" as a cancel of the step in flight.** The tower has no cancel, and a half-pushed attempt is worse.
- **Deleting closed tickets.** A decision and its spend would leave the record.
- **A `closed` field with the state kept.** Every step and every reader would have to check it.
- **Close from any state.** A running step would overwrite the close, and code already on main would read as dropped.
- **New enum values in 1.9.** Rule (b) of ci/logbook.sh would fail.
- **A Closed column, or a hash toggle for it.** It would widen the board past 1440 px, and the Tickets screen lists closed tickets already.
- **Holding `mainline`.** It would hide a red main.

## Consequences
- **The race that hurts.** At L2, with parallel jobs, a CLI close or unpause can race a step: the last writer wins, and a close can be lost. At L0 and L1 the inproc orchestrator runs one step at a time, and the press lock serialises console writes. `resume` and `answer` already have the same window.
- **A closed ticket's PR stays open** on the code host.
- **`HELD_BY` is a decision the tower cannot derive.** Every new step needs a row, and ci fails until it has one.
- **GO gains one refusal**, the Release pause.
- **Two switches with similar names.** The README says that release-freeze stops the plane and a pause stops the tower.
- **The bands now live in core/**, and the page's copy is checked against them.
- **Regenerated artefacts:** the golden 1.9, the snapshot and the site's stills.

## Golden-rule check
`./go demo` never pauses or closes anything. Each step in a band reads one absent document, `get.sh` exits 1, and nothing is paused. No image, key or dependency is added, and the console is not part of the demo.

