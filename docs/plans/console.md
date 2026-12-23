# The console (M11): five screens over the logbook, and what stays out

- Date: 2026-11-04
- Status: first version built on 2026-11-04 on the provisional decisions of ADR 0047 (owner to confirm); the rules fixed while building are in "Decided at build" at the end. Decided by [ADR 0047](../adr/0047-console-reads-one-versioned-logbook-and-writes-only-go-for-launch.md) (proposed), which amends [ADR 0023](../adr/0023-console-at-m11.md).
- Built: after M22 merges (plan §7 M11, §16). Preconditions P1–P3 are in ADR 0047 §2.
- Audience: a business client with one lights-out instance, who reads what the agents did and presses go-for-launch. The DevOps engineer keeps `./go`; every screen mirrors `./go logbook`, and the one button mirrors `./go promote`.

## How to read this document

The console reads one document, the logbook (`lights-out/logbook/1.0`),
which `core/logbook.sh` assembles. The console never reads the tower,
`.crew/` or an adapter. So each field below has two names:

- **Logbook field**: the path in the logbook, the only name the console uses.
- **Source**: where the reader takes it from today. When M19, M21 or M22
  change a source, this column changes and the console does not.

Fields marked **P1** exist only after the tower copies them from `run.json`
(ADR 0047 §2, P1). Fields marked **P2** exist only after the release log
`.crew/releases.jsonl` exists (P2). Fields marked **M22** come from the post
mortem of [ADR 0044](../adr/0044-incident-in-postmortem-out.md) (proposed,
on the M22 branch at the time of writing).

A source the reader cannot read is `{ok: false, error}` in the logbook, and
the screen shows that error where the value would be. No screen shows a
default in place of a missing fact.

The logbook has no clock (ADR 0047 §2). "This week" is the viewer's clock
applied to the `at` fields; the logbook does not change with it.

## The logbook at the top

| Logbook field | Source |
|---|---|
| `schema` | constant `lights-out/logbook/1.0` |
| `source.commit` | `git rev-parse HEAD` of the checkout the reader runs in |
| `source.level` | the profile's `LEVEL` |
| `source.workload` | `WORKLOAD` (the attached repository's name, or `app`) |
| `source.code_host` | the profile's `CODE_HOST` (`gitea` at L0, `github` after M21) |

Every screen shows `source.level`, `source.workload` and, in snapshot mode,
`source.commit` with the words "snapshot, no plane behind it".

## Screen 1 — This week's tickets

One row per ticket the tower touched in the window, newest first. The
question the row answers: did the change get through, and if not, which
judge stopped it and with what line.

| Shown | Logbook field | Source |
|---|---|---|
| Ticket id, title | `tickets[].id`, `.title` | file name of `tickets/<id>.md`; tower `spec.title` (first line of the ticket) |
| Where it came from | `tickets[].origin` | the ticket's `- Origin:` line, `null` when absent (post mortem tickets carry one, M22) |
| State | `tickets[].state` | tower `state` |
| Outcome | `tickets[].outcome.verdict` ∈ `GO`, `NO-GO`, `pending`, `needs-human`, `stranded` | derived by the reader, rule below |
| Decided by | `tickets[].outcome.judge` ∈ `gates`, `review`, `verify`, `human`, `step` | derived, rule below |
| Why, in one line | `tickets[].outcome.line` | the deciding judge's own line, verbatim (rule below) |
| Attempts | `tickets[].attempt` | tower `attempt` (ADR 0038) |
| Last activity | `tickets[].updated_at` | tower `history[-1].at` |
| Opened | `tickets[].opened_at` | tower `history[0].at` |
| Cost | `tickets[].task.tokens.total`, `.duration_s` | **P1**: tower `task.*`, from `run.json` |

**Outcome rule**, in the reader, first match wins:

1. `history[-1].error` is set → `stranded`, judge `step`, line = that error
   (ADR 0034).
2. `state == needs-human` → `needs-human`, judge and line of `rework[-1]`.
3. `state == rolled-back` → `NO-GO`, judge `verify`, line = the first stage
   of `release.numbers` whose verdict is not `GO`.
4. `state == held` → `GO`, judge `verify`; once the release log has a GO
   answer for that version (**P2**), judge `human`, line
   `promoted by <by> via <via>`.
5. `ci.verdict == NO-GO` → `NO-GO`, judge `gates`, line `ci.line`.
6. `review.verdict == changes-requested` → `NO-GO`, judge `review`, line
   the first line of `review.reason`.
7. otherwise `pending`, judge and line empty.

The rule lives in the reader, so the console does not interpret states, and
a new tower state changes the reader and its golden file, not the screen.
*Amended 2026-11-09 (ADR 0063): this holds for the verdict. The now line
reads the state through the tower's table the page embeds, so a new state
or step also changes `console/index.html`'s table, and `./go ci` says so.*

**Filter**: the window (default 7 days, the viewer's choice; nothing is
computed from it). **Empty**: "no ticket touched in this window". **Before
ADR 0031 §6 exists**: a banner, "the tower is in memory at L0; tickets from
before the last `./go down` are not here" (ADR 0047 §2).

## Screen 2 — One ticket's chain, from ticket to rollback

The audit chain as a vertical sequence of stations, each with its verdict
and the facts that decided it. It mirrors `./go audit` without audit's
check against the code host; the screen says "check against the code host:
`./go audit TICKET=<id>`".

| Station | Shown | Logbook field | Source |
|---|---|---|---|
| Spec | title, hash, perimeter (the declared globs) | `tickets[].spec.{title, sha256}`, `tickets[].perimeter[]` | tower `spec.*`; the `## Perimeter` section of `tickets/<id>.md`, read by the rules of `core/perimeter.sh` |
| Task | role, harness, provider, model served, thinking, turns, tokens, duration | `tickets[].task.{role, harness, provider, model, thinking, turns, tokens, duration_s}` | tower `task.{role, harness, model}` today; the rest **P1** from `run.json` (M19 adds harnesses, not keys) |
| Replay | "replayed, recorded by `<provider>` `<model>`" when L0 | `tickets[].task.replayed` | **P1**: `run.json` has `.recorded.*` |
| Attempts | each rejected attempt: judge, line, details, time | `tickets[].rework[]` | tower `rework[]` (ADR 0038) |
| PR | number, link, base and head | `tickets[].pr.{number, url, base_sha, head_sha}` | tower `pr.*`; `url` passes through as the code host wrote it (Gitea at L0, GitHub after M21) |
| Gates | verdict, the failing gate, risk level, merge decision, the stdout line, details | `tickets[].ci.{verdict, failed, risk_level, decision, line, details[]}` | tower `ci.*` |
| Review | role, verdict, reason, model | `tickets[].review.{role, verdict, reason, model}` | tower `review.*` (ADR 0021); absent when risk did not ask for it |
| Merge | merge sha, head it merged | `tickets[].merge.{sha, head_sha}` | tower `merge.*` |
| Release | version, image, each stage's percentage, verdict and `slo:` numbers | `tickets[].release.{version, image, verdict}`, `releases[i].stages[]` | tower `release.*`; stages from the release log entry whose `ticket` is this id (**P2**) |
| Verify / rollback | final verdict: rolled back at stage N, or held at N % | `releases[i].{verdict, held_at}` | **P2**, from launchpad's final record |
| Go-for-launch | GO or NO-GO, by whom, via what, when | `releases[i].answer.{answer, by, via, at}` | **P2**, appended by `core/promote.sh` |
| History | every step with time, attempt, error | `tickets[].history[]` | tower `history[]` |

A station the ticket never reached is drawn empty, not hidden, so a NO-GO
at gates shows how far it got. The release stations show nothing before P2
for a ticket whose release is not the latest one; for the latest, the
reader falls back to `.crew/release.json` and says so (`releases[i].from:
"release.json"`).

## Screen 3 — Incidents and post mortems, with their fix tickets

One card per post mortem (**M22**). An incident without a post mortem is
not in v1.0: ADR 0044 writes the incident to `.crew/incidents/<name>.json`,
and listing those is a 1.1 candidate once someone needs it.

| Shown | Logbook field | Source (ADR 0044 §5(e)) |
|---|---|---|
| Name, title | `postmortems[].{name, title}` | `postmortem.json` `.incident`, `.title` |
| Window | `postmortems[].window.{from, to}` | `.window` |
| Release: version, stable, verdict, image | `postmortems[].release.{version, stable, verdict, image}` | `.release` |
| Chain: ticket, PR, merge; or "not released by the tower" | `postmortems[].chain` | `.chain` (`null` for a direct release such as `demo-rollback`) |
| Timeline | each event, its anchor, and the evidence lines printed under it | `postmortems[].timeline[].{event, anchor, evidence[]}` | `.timeline` |
| Contributing causes | cause and evidence | `postmortems[].causes[]` | `.causes` |
| Action items | number, title, fix ticket id | `postmortems[].actions[].{n, title, ticket}` | `.actions` |
| Fix ticket state | the fix ticket's outcome, from screen 1's rule | `postmortems[].actions[].ticket` joined to `tickets[]` by id | the console joins on id; the ticket's `origin` is `postmortem <name> action <n>` |
| Who wrote it | provider and model, "replayed" at L0 | `postmortems[].run.{provider, model, replayed}` | `.run` |

The anchor links: `ticket:<id>` and `pr:<n>` open screen 2, `release:<v>`
opens the release on screen 2 or 4. A fix ticket without a perimeter is
shown as "waiting for a human to declare the perimeter" (ADR 0044 §6: the
role saw no code), which is the state `core/perimeter.sh` enforces.

**Empty at L0**: until the owner records ADR 0044's post mortem, "no post
mortem recorded; `./go demo-postmortem` names the recording it needs".

## Screen 4 — Go-for-launch: the brief and one button

The only screen with an input. It mirrors `./go promote`.

| Shown | Logbook field | Source |
|---|---|---|
| Version, stable, image | `launch.record.{version, stable, image}` | `.crew/release.json` |
| Stages and their numbers | `launch.record.stages[].{pct, verdict, numbers}` | `.crew/release.json` |
| Held at | `launch.record.held_at` | `.crew/release.json` |
| What the plane says now | `launch.plane.{canary, stable, weight}` | DELIVERY `status` |
| The brief, and its hash | `launch.brief.{text, sha256}` | `$PROMOTE_OUT/brief.md` (default `.crew/promote/brief.md`) |
| Who wrote the brief | `launch.brief.author` | promote's own line (the release role at L1, rendered from the record under replay) |
| Already answered | `launch.record.promoted.{at, by, via}` or `launch.record.rejected.{at, by, via}` | `.crew/release.json`, written by promote (ADR 0047 §3) |
| Can it be pressed | `launch.pressable`, `launch.disabled_reason` | reader: a `held` record that agrees with the plane and has a brief; the console adds its own reasons (snapshot mode, identity not in `CONSOLE_LAUNCHERS`) |

**The button**: two choices, GO and NO-GO, then a confirmation that repeats
the version and the brief's first line. The POST carries `{answer, version,
held_at, brief_sha256}`; the console runs `core/promote.sh` with
`GO_FOR_LAUNCH`, `GO_FOR_LAUNCH_BY` (the proxy's identity),
`GO_FOR_LAUNCH_VIA=console` and `GO_FOR_LAUNCH_BRIEF_SHA256`. The screen
then shows promote's one stdout line verbatim, `GO: go-for-launch` or
`NO-GO: go-for-launch — <reason>`, and the new state from the next logbook.

**Disabled**, always with its reason: snapshot mode; no held record;
promote's own record-and-plane check; the brief changed since it was shown;
identity not allowed. "Prepare the brief" is offered when a held record has
no brief yet; it runs promote with no answer, which moves nothing.

## Screen 5 — Thresholds, with their provenance

Every number that can stop a change, where it is set, and why it has that
value. A client reads this to know what "GO" meant.

| Shown | Logbook field | Source |
|---|---|---|
| Key, value | `thresholds[].{key, value}` | `policy/merge.env` merged with the workload's `policy.env` by `core/policy.py`; `policy/rework.env`; the workload's `MUTATION_BASELINE` |
| Set where | `thresholds[].file`, `.overridden` | which file the merged value came from; `true` when the workload overrides the platform default |
| Provenance kind | `thresholds[].provenance.kind` ∈ `decision`, `external`, `measurement`, or `null` | the `# Provenance, <kind>: …` comment above the key |
| Provenance text | `thresholds[].provenance.text` | the rest of that comment |
| What it judges | `thresholds[].judge` ∈ `gates`, `verify`, `rework` | which file group it came from: merge policy keys → `gates`, SLO deltas → `verify`, `REWORK_MAX_ATTEMPTS` → `rework` |

A key without the comment form shows **undeclared** in place of a reason
(`provenance: null`). Nothing fills it in. M11 rewrites today's other
provenance forms into the parsed one, and a ci check NO-GOes a numeric
policy key without it (ADR 0047, Consequences). The SLO query itself,
`verify/slo.promql`, is linked, not reproduced: its thresholds are keys in
`policy/merge.env`.

## What every screen shares

- **Header**: `source.workload`, `source.level`, mode (LIVE or snapshot),
  and the identity the proxy sent (or "loopback").
- **Freshness**: LIVE reloads the logbook every 2 s (ADR 0047 §4); the
  screen shows the time of the last good read, and a stale banner when the
  reader failed.
- **No charts.** The numbers that decided are the `slo:` lines and the gate
  lines, shown as text (ADR 0047 §7).
- **Design**: Stitch designs the five screens into `design/` (ADR 0023 §6,
  kept); this document is the brief for that design session. The fields
  above are the data contract the design must use; a field the design wants
  and the logbook lacks goes to the reader as a 1.x minor, never into the
  console.

## What stays out of lights-out (plan §14's boundary rule)

The rule: "does a client with one instance need it?" → lights-out; "does it
only make sense to someone running many engagements?" → a separate private
consumer project that uses lights-out only through public interfaces.

Out, in the consumer:

- **Portfolio across clients.** Many instances, many logbooks, one view. A
  client with one instance has nothing to compare; lights-out has no
  tenant field and keeps one client per instance (ADR 0047 §5).
- **Value report.** Hours and money saved, cost per merged ticket per
  provider, trend across engagements. The logbook carries tokens, duration,
  provider and model (**P1**) and never a currency (ADR 0031 §5: the only
  price with a provenance would be a list price, and a replay spent
  nothing); pricing them is the consumer's.
- **Proposal.** Scope, estimate and price for the next engagement, built
  from past logbooks. Sales material has no place in an open harness.

In lights-out, though a consultant may use them: the five screens above,
the post mortem, the thresholds with provenance. A client with one instance
needs each.

**The public interface the consumer needs**, and the only one (ADR 0047 §6):

1. **The logbook**, read-only, two ways:
   - `./go logbook` writes `LOGBOOK_FILE` (default `.crew/logbook.json`)
     and prints `GO: logbook — <file>, <n> tickets`;
   - `GET /v1/logbook.json` on a running console, behind the same auth as
     the screens.
2. **The schema files**, `core/logbook/<major>.<minor>.schema.json`, so the
   consumer validates what it collects.
3. **The versioning promise**: an added optional field is a minor; a
   removed, renamed or retyped field, or one whose meaning changes, is a
   new major served next to the old one for one tagged release (ADR 0047
   §2, the owner decides the length).

What the consumer must not do: read the tower, `.crew/`, an adapter or the
code host behind lights-out's back; press go-for-launch (the logbook is
read-only and the POST is not part of the interface). What the consumer
adds on its side: which client an instance belongs to (the logbook has
`source.workload`, not a client name), when it collected each logbook, and
prices. If the consumer needs a fact the logbook lacks, the fact enters
the logbook as a minor, open, with its own ADR when it is structural.

## Open questions this plan leaves to M11

- The exact JSON Schema text of 1.0, written from the tables above; the
  golden file and `ci/logbook.sh` come from it (ADR 0047 §2).
- Whether the post mortem's `run` carries `replayed`, or the reader derives
  it from the level; settled when M22 merges.
- Stitch's export format (unverified on 2026-11-04, ADR 0047 §1).
- IAP's and oauth2-proxy's identity headers (unverified, ADR 0047 §5).

## Decided at build (2026-11-04, first version)

The rules the tables above left open, fixed for 1.0. They are part of the
data contract: `ci/logbook.sh` is written from this section and the
tables, not from the reader. Each is provisional with ADR 0047's list.

### Serialization

`LOGBOOK_FILE` is `json.dumps(logbook, sort_keys=True, indent=2,
ensure_ascii=False)` plus one newline. Equal sources give equal bytes.

### The release log, `.crew/releases.jsonl` (P2, `RELEASES_LOG`)

One JSON object per line, appended, never rewritten:

- `{"kind": "release", "at": <utc>, "ticket": <id or null>, "record": <launchpad's final record>}`,
  written by `core/launchpad.sh` when it records `held` or `rolled-back`
  (never `in-progress`). `ticket` is `RELEASE_TICKET`, which
  `core/steps/release.sh` sets to the tower's ticket; a direct `./go
  release` (demo-rollback, demo-hold, demo-launch) leaves it `null`.
- `{"kind": "answer", "at": <utc>, "version": <v>, "answer": "GO"|"NO-GO", "by": <who>, "via": <cli|console>}`,
  written by `core/promote.sh` after the shift to 100 % (GO) or after the
  rollback (NO-GO). No answer, or a refused one, writes nothing.

### `releases[]`

One entry per `release` line, in log order: `version, stable, image,
stages, verdict, held_at` from its `record`; `at, ticket` from the line;
`answer` is the first `answer` line after it with the same version and
before the next `release` line, as `{answer, by, via, at}`, else `null`;
`from: "releases.jsonl"`. An absent log is no entries. A line that is not
JSON makes the whole field `{ok: false, error: "<file> line <n> is not JSON"}`.

Fallback for the latest: when `RELEASE_RECORD` holds `held` or
`rolled-back` and the last entry above does not have the same `version`
and `verdict` (or there is none), one more entry is added from it, with
`at: null`, `ticket: null`, `from: "release.json"`, and `answer` from its
`promoted` (`GO`) or `rejected` (`NO-GO`) object when that has `by`, `via`
and `at`, else `null`.

### `tickets[]`

One entry per `TICKETS_DIR/*.md`, in file-name order, whose tower document
exists (`get.sh` exit 1 skips it, as on the board). Any other `get.sh`
failure makes the whole field `{ok: false, error: <get.sh's last stderr
line>}`.

- `id`: the file name without `.md`. `title`: the document's `spec.title`,
  else the ticket's first `# ` line without the `# `.
- `origin`: the value of the ticket's `- Origin: ` line, else `null`.
- `perimeter`: the globs of the ticket's `## Perimeter` section, read by the rules of `core/perimeter.sh`; when
  there is none, `{ok: false, error: "ticket <file> has no ## Perimeter section"}` (a post
  mortem's fix ticket before a human declares its perimeter).
- `state`, `attempt` (`null` when absent), `opened_at` (`history[0].at`),
  `updated_at` (`history[-1].at`), `history` and `rework` (`[]` when
  absent) from the document.
- `spec {title, sha256}`, `pr {number, url, base_sha, head_sha}`, `ci
  {verdict, failed, risk_level, decision, line, details, head_sha}`, `review
  {role, verdict, reason, harness, model}`, `merge {sha, head_sha}`,
  `release {version, image, verdict, numbers}`: those keys of the
  document's object, a missing key `null`; the object `null` when the
  document has none.
- `task {role, harness, provider, model, thinking, turns, tokens,
  duration_s, input_sha256, replayed}`: the document's `task`, a missing
  key `null` (P1 fills them from the step on).
- `outcome`: the rule of screen 1, with two changes. Rule 3's line is the
  document's `release.verdict`, launchpad's own line, which names the stage
  and the number (`release.numbers` has no verdict per stage). Rule 4: the
  last entry of `releases[]` with this `ticket` and the document's
  `release.version` that has an `answer` decides; `GO` gives `GO`, judge
  `human`, line `promoted by <by> via <via>`; `NO-GO` gives `NO-GO`, judge
  `human`, line `rejected by <by> via <via>`; none gives `GO`, judge
  `verify`, line `release.verdict`.

### `thresholds[]`

The keys of `core/policy.py`'s effective policy whose value is a decimal
number (`^[0-9]+(\.[0-9]+)?$`), in its order, then `REWORK_MAX_ATTEMPTS`
from `policy/rework.env`. A failure of `core/policy.py` makes the field
`{ok: false, error: <its line>}`.

- `file`: `<contract>/policy.env` when the workload overrides the key
  there (`overridden: true`), `<contract>/workload.env` for
  `MUTATION_BASELINE`, `policy/rework.env` for `REWORK_MAX_ATTEMPTS`, else
  `policy/merge.env` (`overridden: false`).
- `judge`: `verify` for `ERROR_RATE_MAX_DELTA` and
  `LATENCY_P95_MAX_DELTA`, `rework` for `REWORK_MAX_ATTEMPTS`, else
  `gates`.
- `provenance`: from the block of own-line `#` comments directly above the
  key's line in `file`. The first line of the block of the form `#
  Provenance, <kind>: <text>` starts it; `text` is that `<text>` and the
  block's following lines, each without its leading `#` and spaces, joined
  with one space. No such line: `null`, shown "undeclared".

### `postmortems[]`

One per `POSTMORTEM_DIR/*/postmortem.json` (default `.crew/postmortem`), in
directory-name order: `name` (`incident`), `title`, `window`, `release`,
`chain`, `timeline`, `causes`, `actions[] {n, title, ticket}`, and `run
{provider, model, replayed}`, where `replayed` is true when the run has a
`source` and a `recorded` object, and `provider`/`model` come from
`recorded` then. A file that is not JSON makes the field `{ok: false,
error}`.

### `launch`

- `record`: `RELEASE_RECORD` as it is; `null` when absent; `{ok: false,
  error}` when not JSON.
- `plane`: `adapters/$DELIVERY/status.sh`'s JSON; `{ok: false, error: <its
  last stderr line>}` when it fails or `DELIVERY` is unset.
- `brief`: `{text, sha256, author}` when `$PROMOTE_OUT/brief.md` exists:
  the file's text, the sha256 of its bytes, and the first line of
  `$PROMOTE_OUT/brief.author` (`null` when absent); else `null`.
- `pressable`, `preparable`, `disabled_reason`, first match wins (the
  wording of promote's own checks where it has one):
  1. no record: "no release record; run ./go release";
  2. record unreadable: its error;
  3. verdict not `held`: "release <v> is <verdict>, nothing to promote";
  4. `promoted` present: "release <v> was already answered GO by <by> via <via>";
     `rejected` present: the same with NO-GO;
  5. plane unreadable: "the plane cannot be read: <error>";
  6. plane canary or weight differ: "the record holds <v> at <held_at>%, the plane has canary <c> at <w>%";
  7. no brief, or a brief that does not name `<v>`: `preparable: true`,
     "no brief for <v> yet; prepare it";
  8. otherwise `pressable: true`, `disabled_reason: null`.

### The console's routes

- `GET /`: `console/index.html`. `GET /v1/logbook.json`: the logbook's
  bytes as the reader wrote them (or the snapshot file's), with an `ETag` and `304` for a matching `If-None-Match` (1.2). `GET
  /v1/console.json`: `{mode: live|snapshot, auth, identity, can_launch,
  reason, read_at, read_error, snapshot}` about this console and this
  request, not part of the logbook (ADR 0047, provisional 17).
- `POST /v1/go-for-launch`, the first write (1.2 adds two more and a check, below), body `{answer:
  "GO"|"NO-GO"|"PREPARE", version, held_at, brief_sha256}` (`brief_sha256`
  not needed for `PREPARE`). Refused before anything runs: 415 without
  `Content-Type: application/json`; 403 when `Host` is not the console's
  or `Origin` is not `http(s)://<Host>`, in snapshot mode, or when the
  identity is not a launcher; 401 in `proxy` mode without the identity
  header (every route); 400 for a body that is not that shape; 409 when it
  does not match the current logbook (`launch.pressable`, or `preparable`
  for `PREPARE`, and the same version, held_at and brief sha256) or while
  another press runs. Accepted: `core/promote.sh` runs with
  `GO_FOR_LAUNCH=<answer>` (unset for `PREPARE`), `GO_FOR_LAUNCH_BY`,
  `GO_FOR_LAUNCH_VIA=console`, `GO_FOR_LAUNCH_BRIEF_SHA256`, stdin closed;
  the answer is 200 `{line, exit}`, promote's one stdout line verbatim.
- Start-up refusals, one stderr line naming the key, exit 1: an unknown
  `CONSOLE_AUTH`; `loopback` published on an address other than
  127.0.0.1, ::1 or localhost (`CONSOLE_PUBLISH`, default `CONSOLE_BIND`);
  `proxy` without `CONSOLE_IDENTITY_HEADER`; `public` without
  `CONSOLE_SNAPSHOT` naming `console/snapshot/logbook.json`; a
  `CONSOLE_SNAPSHOT` that is not a readable logbook.

## 1.1: the dev phase (ADR 0055, 2026-11-07)

A minor: every 1.0 field is unchanged, and these are added. The 1.0 schema
now accepts any `1.x` in `schema`, so a 1.1 logbook validates against both.

| Logbook field | Source |
|---|---|
| `tickets[].questions[]` | tower `questions`: `{question, from: product\|spec, asked_at, answer, answered_by, answered_via, answered_at}` |
| `tickets[].product` | tower `product`: the last run of the product role, its cost by ADR 0047 P1's rule, `consulted` and `why` |
| `tickets[].tasks[]` | tower `tasks`: every attempt's task, with its `attempt` |
| `tickets[].spec.{criteria, by, verdict, line, at}` | tower `spec`, written by the clarify and spec steps |
| `tickets[].timeline[]` | built by the reader from the fields above, the history, `rework`, `ci`, `review`, `merge`, `release` and the release log |
| `tickets[].feature`, `.priority` | the ticket's header, `- Feature: <slug>` and `- Priority: P0..P3`, or `null` (ADR 0055 §7) |
| `kanban[]` | `{state, tickets: [id]}`, one column per tower state in the table's order, then any other state; inside, P0 first, unprioritised last, then the oldest, then the id |
| `tickets[].wait` | `{since, refusals, holders, record}` when the ticket is at `opened` and its last `assign` was refused (ADR 0053 §5-§6); holders are the holding tickets of `perimeters/held` whose globs overlap its perimeter now |
| `tickets[].map` | the merge step's `map: {sha, docs_ticket}` (ADR 0054) |
| `perimeters_held[]` | StateStore `perimeters/held`: `{ticket, globs, state, holding}`, holding when the ticket's state keeps a PR open |
| `docs_to_realign[]` | each ticket whose merge filed a docs ticket: `{ticket, merge_sha, docs_ticket, docs_ticket_state}` |

Each timeline row is `{phase, at, verdict, line, record}` plus the fields of
its phase; `record` names where it comes from. One row per history entry,
in the history's order:

- `request`, or `open` for a ticket opened directly;
- `product` per clarify or answer run (the last one carries the run's cost,
  or `not consulted: <why>`), then `question` when it asked;
- `answer` per answered question, with `by` and `via`;
- `spec`, GO or NO-GO with the gate's line;
- `wait` per refused `assign` (ADR 0053); `assign` with `perimeter` and
  `wait`, `{refusals, since}` or `null`,
  then `attempt` with the cost of that attempt; `rework` with the verdict
  that sent it back, then its `attempt`;
- `gates` with the CI line, and one `gate` row per detail line of the last run;
- `review`, `merge`;
- `canary` per stage of the ticket's release in the release log, then
  `release` with launchpad's line, then `sign-off` when a person answered;
- `resume`, and a failed step as a row with verdict `failed`;
- last, `outcome`, unless the ticket is still pending.

A phase with no record has no row.


## 1.2: the workbench (ADR 0059, 2026-11-08)

A minor: every 1.1 field is unchanged, and these are added, all optional.
The 1.2 schema is `core/logbook/1.2.schema.json`.

| Logbook field | Source |
|---|---|
| `adrs` | `{map_sha, items: [{number, path, title, status, text, files, tickets, adrs}]}` from the project map (`MAP_FILE`, default `.crew/map.sqlite`), or `{ok: false, error}` |
| `tickets[].adrs` | the numbers of the ADRs that govern the ticket's perimeter |
| `timeline[]` request row, `by`, `via` | tower `history`: who requested (`REQUEST_BY`, default `unauthenticated`) and through what (`REQUEST_VIA`, default `cli`; `console` from the console) |

Rules for `adrs` (ADR 0059 §3):

- The map is opened read-only. With no file at `MAP_FILE`, or a map of a
  schema other than `2`, or a file that is not a map, `adrs` is
  `{ok: false, error}`, and the error names `./go map`. The console shows
  it on the ADRs screen. The tickets' `adrs` are then `[]`.
- `map_sha` is the commit the map was built at. A map built at another
  commit than HEAD is still read; `map_sha` says which.
- `items` has one entry per ADR in the map, in file-name order. `number` is
  the four digits of the file name, `path` the file, `title` the first
  heading, `status` the `- Status:` line, `text` the whole document.
- `files` are the paths the ADR cites that exist at the map's commit.
- `adrs` are the ADRs it mentions or that mention it (`ADR NNNN`); `tickets`
  the tickets it mentions or that mention it (`ticket NNNN`), plus the
  logbook's tickets it governs. A mention is not a citation: the drift check
  does not read it.
- A ticket's `adrs` are the ADRs with a file that one of the ticket's
  perimeter globs matches, as `core/perimeter.sh` matches (`*` crosses `/`).
  The page draws it and computes no relation of its own.

### The console's routes, 1.2

- `POST /v1/spec-check` writes nothing. Body `{title, context, criteria:
  [{given, when, then}], perimeter, feature, priority}`, at most 16 KiB.
  `core/spec.py draft` writes the draft into a temporary directory, `sh
  gates/spec.sh` judges it, the directory is deleted, and the answer is
  `{ticket, markdown, line}` with the gate's one line. Refused with 403 under
  `CONSOLE_AUTH=public`; allowed in snapshot mode. The same checks as every
  POST apply: `Content-Type`, `Origin`, `Host`, and the identity header in
  `proxy` mode.
- `POST /v1/request`, the third write, the same body. Refused with 403 in
  snapshot mode and under `public`; 401 in `proxy` mode without the identity
  header, and any identity the proxy sets may request (`CONSOLE_LAUNCHERS`
  stays the go-for-launch list). The draft is checked again; a NO-GO draft
  gets 409 and nothing is written. A GO draft is created as
  `TICKETS_DIR/<id>.md`, the next id after the highest four-digit id there,
  with an exclusive create (a second one at once gets 409). Then `make
  request TICKET=<id>` runs with `REQUEST_BY` the identity and
  `REQUEST_VIA=console`, and the answer is `{ticket, line, exit}`. The file
  is not committed. One press at a time, as for the other writes; timeout
  900 s.
- At L0 the product role is not consulted on a new request (it has no
  recording for it), and the editor says so before saving.

## The same 1.2, presented: whose turn it is (ADR 0063, 2026-11-09)

No logbook field changes. The page reads each ticket's now line from the
fields above, through the tower's table it embeds
(`<script type="application/json" id="tower-machine">`: `next` equal to
`core/tower.py`'s `NEXT`, `who` with one sentence for every step of its
`PRECONDITION` and no other, and the four `bands` holding
`core/logbook.py`'s `COLUMNS` in order; `ci/logbook.sh` proves all three).
The line is the same on the card, in the drawer (the card's back since ADR 0068) and at the head of the
timeline. The first rule that applies wins:

| When | The now line | Whose turn |
|---|---|---|
| the last history entry failed (`outcome.verdict` is `stranded`), and `wait.holders` names tickets | waits for those tickets to release its files, then `./go resume TICKET=<id>` | stopped |
| the same, with no holder | "Your turn": the step that stopped, and `./go resume TICKET=<id>` as text to copy | you |
| `state` is `questions` with an unanswered last question | "Your turn: answer the product role's (or the spec gate's) question", linking the timeline's answer box | you |
| `state` is `needs-human` | "Your turn": the attempts used, who stopped the last one, a person decides; linking the timeline | you |
| `state` is `held`, `outcome.judge` is `human` | done: at 100%, or rejected and rolled back, by whom | done |
| `state` is `held`, `release.version` is `launch.record.version`, the record unanswered | "Your turn: go-for-launch", the record's `held_at`, linking the launch screen | you |
| `state` is `held`, otherwise | held with no answer; the launch record now belongs to another version | done |
| `state` is `rolled-back` | rolled back automatically, and `outcome.line` | done |
| `state` is `ci-failed` | the dev-worker reworks it, attempt `attempt + 1` of `REWORK_MAX_ATTEMPTS` (the logbook's `thresholds`; left out when it cannot be read); at the cap, the rework step hands it to a person | the tower |
| any other state in `next` | the sentence of the step `next[state]`, with the attempt for `ci` and `review` | the tower |
| a state outside the table | the table requests no step from it | the tower |

The sentences carry no number of their own; every number comes from the
logbook. The overview's first panel, **Waiting for you**, lists exactly the
tickets whose turn is "you". A timeline's rows keep the logbook's order; a
heading row is drawn wherever the band of the row changes (a row's band is
its phase's: request, product, question, answer, spec and open under Spec;
wait, assign, attempt and rework under Build; gates, gate and review under
Test and review; merge, canary, release and sign-off under Release; a
phase the map does not name, the outcome among them, stays under the
heading above it), so a rework reads Build, Test and review, Build again. The strip
marks the bands before the ticket's state done (Spec skipped for a ticket
opened directly, which passed no spec gate), its band now, or stopped for a
ticket rolled back, rejected or at `needs-human`, done for one promoted to
100%, and the rest ahead.

## The same 1.2, drawn like Trello (ADR 0068, 2026-11-10)

No logbook field changes. What a card shows, each read from the fields
above:

| Part | From | Left out when |
|---|---|---|
| a priority label, P0 to P3, one colour each | `priority` | the ticket has none |
| a feature label, one of six colours: the sum of the name's UTF-16 code units, modulo 6 | `feature` | the ticket has none |
| the title, the search's match marked | `id`, `title` | never |
| the now line, unchanged | as above | never |
| who has the ball, as an icon | the now line's turn: `you`, `stopped`, `done`; for the tower's turn, the embedded table's `actor` of `next[state]` (of `answer` for an answered `questions`), which `ci/logbook.sh` proves names every step of `PRECONDITION` | the tower's turn at a state with no step |
| how long in this state, in minutes, hours or days | the `at` of the first entry of the trailing run of `history` entries carrying `state`, to the console's `read_at` live, or to the newest `at` in the logbook in a snapshot | the last history entry's state is not `state` |
| the rework attempts as pips | `attempt` out of `REWORK_MAX_ATTEMPTS` in `thresholds` | either cannot be read |
| the outcome chip | `outcome.verdict` | `pending` |

The drawer is now **the card's back**: the same `aside#drawer`, inside a
modal `<dialog>` over the board (at most 720 px wide, full screen below
720 px), with the now line's one action drawn as the primary link, the open
question's text, the four-band strip, the timeline's rows in a compact
list in the logbook's order, the perimeter, the wait, the ADRs and the link
to the whole timeline. It holds no answer box: the kanban writes nothing.
`turn=you` in the hash is "Your turn only". When a refresh moves a card it
flies for 400 ms from where it was (none with `prefers-reduced-motion`),
and `#announce`, a polite live region, says which card moved where.

## 1.3: the governed network (ADR 0071, 2026-11-11)

All optional; the schema is `core/logbook/1.3.schema.json`. A field never
recorded is `null`; a source that exists and cannot be read is
`{ok: false, error}`.

| Field | From | Rule |
|---|---|---|
| `tickets[].tasks[].members` | the network adapter's `run.json` through `core/tower.py task` | `[{id, perimeter, hand_written, harness, replayed, model, …}]`, each member by `task()`'s rule; `hand_written` is `true` or `null` |
| `tickets[].tasks[].patch` | the `patch` beside `run.json`, through `core/tower.py task --patch` (assign and rework only) | `{text, bytes, truncated}`, the text cut at the last newline within 65,536 bytes; shown only when that attempt's `secrets` gate said GO, else `{ok: false, error: "withheld: …"}` |
| `tickets[].tasks[].files` | the same patch, counted whole | `[{path, added, removed, member}]`; a binary file's counts `null`; `member` by the members' perimeter globs |
| `tickets[].ci.gates`, `tickets[].rework[].gates` | `$GATES_OUT/lines` recorded by `core/steps/ci.sh` as `ci.lines`, copied by `core/steps/rework.sh` | `[{gate, verdict, line}]` by the gate output contract, `line` verbatim; the raw `lines` are not in the logbook |
| `tickets[].files` | the attempts' files, the project map's `tests` edges, `adrs.items[].files`, `perimeters_held` | one row per path: `{path, glob, member, attempts, tests, adrs, held_by}` |

The attempt whose gates a ci entry gives is the ticket's last, and only
when `ci.head_sha` is the PR's head.

`#network[/<id>][?attempt=<n>&replay=1]` draws one ticket from these fields
and from `releases[]` (its stages and the human answer); `./go network`
prints the same facts in the same words, from the table
`core/network.py --table` that the page embeds as `#network-words`.

## 1.4: the why of a NO-GO (ADR 0078, 2026-11-12)

All optional; the schema is `core/logbook/1.4.schema.json`.

| Field | From | Rule |
|---|---|---|
| `tickets[].ci.sast`, `tickets[].rework[].sast` | `sast.json`'s `new`, copied by `core/steps/ci.sh` on a `sast` NO-GO, carried by `core/steps/rework.sh` | `[{rule, file, line}]`, or `null` for any other gate |
| `tickets[].rework[].failed` | the ci's `failed`, carried by `core/steps/rework.sh` | the gate's name, `null` for a review or main's check |
| `tickets[].ci.why`, `tickets[].rework[].why` | the entry itself | `{attempt, judge, gate, line, details, sast}`; `null` on a ci that is not NO-GO; `details` and `sast` withheld as `{ok: false, error: "withheld: …"}` unless the entry's gate lines hold `GO: secrets`, and then the entry's 1.3 `details` is `null` |

A click, Enter or Space on a red gate (the card's NO-GO chip, the back's and
the timeline's `gates` and `rework` rows, `#network`'s NO-GO gate node and
stream line) opens `dialog#why`: the line, the gate and judge, the details
or why they are withheld, the new SAST findings, the attempt, the attempts
left on `REWORK_MAX_ATTEMPTS` and the next move. It writes nothing.

### 1.4: the human gate on the card (ADR 0079, 2026-11-12)

| Field | From | Rule |
|---|---|---|
| `releases[].answer.reason`, `.brief_sha256`, `.brief_author` | the release log's `answer` line, written by `core/releases.py answer` | the human's reason (`GO_FOR_LAUNCH_REASON`, `null` when none), the sha256 and the author of the brief answered; `null` on a line from before |
| `launch.record.promoted`, `.rejected` | `RELEASE_RECORD` | the same three fields beside `by`, `via`, `at` |
| `tickets[].timeline[]` `sign-off` row's `reason` | the answer | as above |

The held release's card (its `release.version` is `launch.record.version`,
held, unanswered, pressable or preparable) is the one `draggable` card;
`#launch-drop` holds `#drop-promote` and `#drop-rollback`, each a drop
target and a button. Both, and `#launch`'s GO and NO-GO, open
`dialog#launch-confirm`; `POST /v1/go-for-launch` takes an optional
`reason`, required non-blank for NO-GO (400 otherwise, nothing run).

### 1.4: the live canary (ADR 0080, 2026-11-12)

| Field | From | Rule |
|---|---|---|
| `releases[].stages[].started_at`, `.judged_at` | `core/launchpad.sh` through `core/releases.py stage` | when the shift took; when verify answered |
| `releases[].stages[].slo` | the stage's `slo:` lines | `[{query, canary, stable, delta, max_delta}]`; `null` for `no data`; `max_delta` the effective policy's for `error_rate` and `latency_p95`, `null` for `traffic` |
| `releases[].reason`, `launch.record.reason` | `fail_stage` in `core/launchpad.sh` | `<stage>: <why>` on a rolled-back record, `null` otherwise |
| `launch.record.running` | `core/releases.py running`, at each stage once the shift took | `{pct, started_at, judge_after_s}` while `in-progress`; absent on a final record |
| `tickets[].timeline[]` `canary` rows | the stage | `at` is `judged_at` when present; `slo` as above |

`section#canary` on `#launch`, and at the top of the overview while a
release is in progress: one `.canary-stage` row per stage, the running one
`[data-running]` with the time left against `read_at`, and
`#canary-rollback` with the reason on a rolled-back record.

## 1.5: delivery and spend (ADR 0082, ADR 0083, amendments of 2026-11-13)

All optional; the schema is `core/logbook/1.5.schema.json`.

| Field | From | Rule |
|---|---|---|
| `dora` | the logbook's own `releases` and `tickets`, through `core/dora.py`'s `measures` | `{schema: "dora/1", window_days, from, to, measures, lines}`; `WINDOW_DAYS` as `./go dora` reads it (default 30); the window ends at the record's last event (the latest history `at`, release `at` or answer `at`), never a clock; `lines` are `./go dora`'s stderr lines without `[dora] `; `{ok: false, error}` for a bad `WINDOW_DAYS` or a record with no time |
| `spend` | the tower documents read for `tickets`, through `core/spend.py`'s `report`; `policy/rework.env` | `{tickets, roles, days, total, limits, lines, summary}`; `limits` the two `SPEND_BUDGET_*` (a number or `null`), or `{ok: false, error}` naming a malformed key; `lines` are `./go spend`'s stderr lines without `[spend] `, the budget line last; `summary` its stdout detail; the tickets' error when they are unread |
| `tickets[].outcome.stop` | the tower document of a `needs-human` ticket | `"budget"` when it carries `budget.line`, and then `line` is that line; `"cap"` otherwise; absent on any other state |

The Overview draws `section#dora` (`#dora-window`, one `.dora-measure` per
measure with `data-key` and `data-measured`) and `section#spend`
(`#spend-summary`, `ul#spend-tickets`, `ul#spend-roles`, `ul#spend-days`,
`#spend-budget`) after "Where the tickets are". Every word is the
command's own: the page formats no number. A logbook before 1.5 says it
has neither.

## 1.6: the flow, the roles, the burn and the run in flight (ADR 0085, 0086, 0087)

All optional; the schema is `core/logbook/1.6.schema.json`.

| Field | From | Rule |
|---|---|---|
| `tickets[].flow` | the tower document, the release log | fourteen nodes in order, `ticket`, `perimeter`, one `gate` per Makefile `GATES`, `pr`, `canary`, `human`, `full`; each `{node, gate, verdict, started_at, ended_at, seconds, line}`, `verdict` one of `GO`, `NO-GO`, `running`, `not-reached`; times are the record's, never a clock; the rules node by node in ADR 0085 §3 |
| `tickets[].ci.seconds`, `tickets[].rework[].seconds` | the `gates` recipe's `seconds` file, through `core/steps/ci.sh` and `rework.sh` | `{gate: whole seconds}` for the gates that ran; `null` when none ran |
| `tickets[].live` | `CREW_DIR/<id>/out/tokens` (default `.crew`), the budget hooks' count; `ROLES_DIR/dev-worker/role.env` | only at `opened` or `ci-failed` with no error last, a count there and no `run.json` beside it: `{role, attempt, tokens, budget, warn, line}`, `warn` from 80% of `TOKEN_BUDGET`; `null` otherwise |
| `roles` | `ROLES_DIR` (default `roles`), the profile's `MODEL_PROVIDER`, `MODEL`, `AGENT_HARNESS`, every ticket's `spend` ledger, `tickets[].live` | one row per role, in `core/network.py`'s order: `{role, configured, budget, last, running, used, state, line}`; `{ok: false, error}` with no `roles/` |
| `roles_summary` | `roles` | one sentence: how many roles on which configured providers, and the provider/model of every last run |
| `spend.burn` | the ledgers, through `core/spend.py`'s `burn` | the last day that has a run: `{day, first, end, runs, unknown, spent_usd, hours, per_hour_usd, left_h, projected_usd, limit_usd, over, hourly}`, as of its last run; `null` with no run |
| `spend.lines` | `./go spend` | two more lines, `burn: …` and `projection: …`, before the budget's |

The card's face draws `ol.flow` (role `img`, an `aria-label` naming every
node and its verdict; `li.flow-node` with `data-node`, `data-gate`,
`data-verdict` and the line as `title`; no tab stop) and, for a ticket in
flight, `span.live[data-warn]` with a `meter`. The card's back draws
`ol.flow.flow-detail` and the timeline `ol#flow.flow-detail`: every node a
tab stop with its `.flow-why` (`aria-describedby`), `data-seconds` when it
has seconds; a `NO-GO` gate with a why opens `dialog#why`; and
`p.live-line`. The Overview draws `section#roles` after `#your-turn`
(`#roles-summary`, `table#role-matrix`, `tr.role-row[data-role]` with
`td[data-provider]`, `td.harness`, `td.thinking`, `td.tokens` with a
`meter`, `td.state` the row's line) and, in `section#spend`,
`#spend-burn`, `svg#spend-hours` (24 `rect.hour[data-hour]`, labelled
with the burn line), `#spend-projection[data-over]` and `ul#spend-live`.
A logbook before 1.6 draws none of them, and the matrix says so.

## 1.9: a paused band, a closed ticket, a column's rules (ADR 0149, 2026-12-23)

All additions; the schema is `core/logbook/1.9.schema.json`, the golden
`fixtures/logbook/golden-1.9.json`.

| Field | From | Rule |
|---|---|---|
| `pauses` | the `STATE_STORE` document `pauses/bands` | `{bands: [{band, paused, since, by, via, reason}], history: [{band, paused, at, by, via, reason}]}`, bands in the tower's order, or an unread object |
| `tickets[].paused` | the tower document | `null`, or `{band, step, since}` |
| `tickets[].closed` | the tower document | `null`, or `{outcome, reason, by, via, at, from, superseded_by}` |
| `tickets[].outcome` of a closed ticket | the close record | `{verdict: "NO-GO", judge: "human", line: "closed (<outcome>) by <by> via <via>: <reason>"}` |
| `kanban[]` | the tickets' states | a closed ticket sits in a `closed` column after the others |
| `roles[].configured.skills` | `ROLE_SKILLS` and each role's `SKILLS=` | `"off"`, the list of paths, or an unread object |

Timeline rows reuse the phases `wait`, `resume` and `outcome`. A logbook
without `pauses` draws no pause mark, and one without `skills` leaves skills
out.

The page draws the paused band's header ("Paused by <by> via <via> since
<since>: <reason>"), the held card's now line, the column rules, and "N
closed: listed on Tickets" in place of the `closed` column. The Tickets
screen and the ticket's Closed section show outcome and reason. The kanban
sends no POST and gains no filter key: feature, priority and turn were
already in the hash (ADR 0068).

Two routes, `POST /v1/pause {band, paused, reason}` and `POST /v1/close
{ticket, outcome, reason, superseded_by}`, at the `operator` tier, refused in
snapshot and public mode. Their buttons are in the ops bar (Overview,
Launch) and on the ticket screen, behind a dialog that needs a reason. While
Release is paused, GO and the Promote drop target are disabled; rollback is
not.
