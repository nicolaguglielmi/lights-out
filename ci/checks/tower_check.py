# SPDX-License-Identifier: Apache-2.0
"""ci-tower's docs/adr/0149 §9 cases, numbered as its list (m106-1 to m106-8),
and the static check of who asks tower.py for a patch (docs/adr/0071 §1).

A step a paused band holds is not run and waits, `unpause` requests it again,
`close` ends a ticket at rest with a reason, every refusal of §3 and §5 changes
nothing, and core/tower.py's HELD_BY, BANDS and REASON_MAX are the ADR's table,
the reader's COLUMNS and the console's limit. The §2 table is also driven step
by step under each band's pause, so a correct constant that nothing reads is not
enough. Written from the ADRs, not from the scripts.

ci/tower.sh builds the stub root and, once its own cases hold, runs
`python3 -B -m ci.checks.tower_check cases ROOT` (docs/adr/0094): exit 0 and
silent when every case holds; exit 1 with the first disagreeing case's name on
stdout and why on stderr. `... tower_check constants [PLANT]` judges the
constants alone (m106-8), with PLANT planted wrong.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

# docs/adr/0149 §2, the table; the order of a row is the order the bands are tried in (§3).
HELD = {
    "interview": (), "intake-answer": (), "perimeter": (), "mainline": (),
    "clarify": ("spec",), "answer": ("spec",), "spec": ("spec", "build"),
    "assign": ("build",), "ci": ("build", "test"), "review": ("test",), "rework": ("test", "build"),
    "merge": ("test", "release"), "release": ("release",),
}
# docs/adr/0149 §1, in the shape the page embeds.
BANDS = [
    {"band": "spec", "name": "Spec", "states": ["requested", "questions", "spec-ready"]},
    {"band": "build", "name": "Build", "states": ["opened", "pr-opened"]},
    {"band": "test", "name": "Test and review", "states": ["review", "ci-passed", "ci-failed", "needs-human"]},
    {"band": "release", "name": "Release", "states": ["merged", "main-green", "held", "rolled-back"]},
]
PLANTS = ("row-order", "row-missing", "mainline-held", "state-moved", "reason-max", "console-max", "outcomes",
          "closed-holds")

# The environment a command must not inherit: each case sets its own.
OWN = ("REASON", "PAUSE_BY", "PAUSE_VIA", "OUTCOME", "SUPERSEDED_BY", "CLOSE_BY", "CLOSE_VIA")
ISO = 'def iso: type == "string" and test("^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}");'
LONG = "r" * 512
CLOSED = ('.closed = {outcome: "dropped", reason: "r", by: "a", via: "cli", at: "2026-01-01T00:00:00Z", '
          'from: "questions", superseded_by: null}')

# --- the stubs these cases add to ci/tower.sh's ------------------------------
# get.sh logs what it is asked in reads.log.
LOGGED_GET = """#!/bin/sh
set -eu
d=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
f="$d/state/$1.$2.json"
printf '%s %s\\n' "$1" "$2" >> "$d/reads.log"
[ -f "$f" ] || exit 1
cat "$f"
"""
# A store that cannot answer for `pauses` (§3: any exit but 0 and 1).
DOWN_GET = """#!/bin/sh
set -eu
d=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
[ "$1" != pauses ] || { printf 'stub-state-down: the store is down\\n' >&2; exit 2; }
exec sh "$d/adapters/stub-state/get.sh" "$@"
"""
# A bus that cannot publish (§3, unpause step 4).
DOWN_PUBLISH = """#!/bin/sh
printf "stub-bus-down: cannot publish\\n" >&2
exit 1
"""
# pause-test: a person pauses Test while the ci step runs (docs/adr/0149 §3);
# the step still writes its result. Every other mode is ci/tower.sh's stub.
PAUSING_CI = """#!/bin/sh
set -eu
d=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
if [ "${STUB_CI:-}" = pause-test ]; then
  (cd "$d" && REASON='the reviewer is away' sh core/tower.sh pause test) >&2 || exit 1
  STUB_CI=review
  export STUB_CI
fi
exec sh "$d/steps/ci-base.sh"
"""


class Disagreement(Exception):
    def __init__(self, case: str, why: str):
        super().__init__(case, why)
        self.case, self.why = case, why


def want(case: str, holds: object, why: str) -> None:
    if not holds:
        raise Disagreement(case, why)


def exits0(case: str, what: str, rc: int) -> None:
    want(case, rc == 0, f"{what} exited {rc}")


def stranded(step: str) -> str:
    """A jq filter: the document's last entry failed."""
    return f'.history += [{{step: "{step}", state: .state, at: "2026-01-01T00:01:00Z", error: "step exited 1"}}]'


def waits(band: str, step: str) -> str:
    """A jq filter: the document waits on a paused band."""
    return f'.wait = {{kind: "paused", band: "{band}", step: "{step}", since: "2026-01-01T00:01:00Z"}}'


def paused_wait(band: str, step: str) -> str:
    return f'(.wait | del(.since)) == {{kind: "paused", band: "{band}", step: "{step}"}}'


class Root:
    """ci/tower.sh's stub root, and what the cases do in it."""

    def __init__(self, path: Path):
        self.path = path
        self.log = path / "run.log"
        self.written: list[str] = []  # what any command wrote on stdout

    def install(self) -> None:
        adapters = self.path / "adapters"
        (adapters / "stub-state" / "get.sh").write_text(LOGGED_GET, encoding="utf-8")
        down = adapters / "stub-state-down"
        down.mkdir()
        (down / "get.sh").write_text(DOWN_GET, encoding="utf-8")
        for script in ("put.sh", "delete.sh"):
            shutil.copy(adapters / "stub-state" / script, down)
        (adapters / "stub-bus-down").mkdir()
        (adapters / "stub-bus-down" / "publish.sh").write_text(DOWN_PUBLISH, encoding="utf-8")
        (self.path / "steps" / "ci.sh").rename(self.path / "steps" / "ci-base.sh")
        (self.path / "steps" / "ci.sh").write_text(PAUSING_CI, encoding="utf-8")
        (self.path / "sweep").mkdir()

    # --- commands: stderr to the run log, stdout kept to be judged empty -----
    def run(self, *argv: str, env: dict[str, str] | None = None, data: str | None = None) -> int:
        stdin = {"stdin": subprocess.DEVNULL} if data is None else {"input": data}
        with self.log.open("w", encoding="utf-8") as err:
            done = subprocess.run(argv, cwd=self.path, env={**os.environ, **(env or {})}, stdout=subprocess.PIPE,
                                  stderr=err, text=True, check=False, **stdin)
        self.written.append(done.stdout)
        return done.returncode

    def tower(self, *args: str, **env: str) -> int:
        return self.run("sh", "core/tower.sh", *args, env=env)

    def pause(self, band: str, reason: str = "drill") -> int:
        return self.tower("pause", band, REASON=reason)

    def unpause(self, band: str, reason: str = "drill over") -> int:
        return self.tower("unpause", band, REASON=reason)

    def close(self, ticket: str, outcome: str, reason: str, superseded_by: str = "") -> int:
        return self.tower("close", ticket, OUTCOME=outcome, REASON=reason, SUPERSEDED_BY=superseded_by)

    def inproc(self, **env: str) -> int:
        return self.run("sh", "adapters/inproc/run.sh", env=env)

    def send(self, ticket: str, step: str) -> int:
        event = json.dumps({"ticket": ticket, "step": step}, separators=(",", ":"))
        return self.run("sh", "adapters/stub-bus/publish.sh", event)

    def jq(self, *args: str, data: str | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["jq", *args], cwd=self.path, input=data, capture_output=True, text=True, check=False)

    # --- the tickets and the documents --------------------------------------
    def ticket(self, ticket: str, depends: str = "") -> None:
        header = f"- Depends-On: {depends}\n\n" if depends else ""
        (self.path / "tickets" / f"{ticket}.md").write_text(
            f"# {ticket} — stub ticket {ticket}\n\n{header}## Perimeter\n\n- `app/{ticket}/*`\n", encoding="utf-8")

    def reset(self) -> None:
        for name in ("state", "bus", "world"):
            shutil.rmtree(self.path / name)
            (self.path / name).mkdir()
        for name in ("effects.log", "reads.log"):
            (self.path / name).unlink(missing_ok=True)
        shutil.rmtree(self.path / ".crew", ignore_errors=True)
        for patch in self.path.glob("rework-input-*.md"):
            patch.unlink()
        (self.path / "world" / "pr-1.json").write_text(
            '{"number":1,"state":"open","merged":false,"head_sha":"head1","merge_sha":null}\n', encoding="utf-8")
        shutil.rmtree(self.path / "tickets", ignore_errors=True)
        (self.path / "tickets").mkdir()
        for ticket in ("0001", "0002", "0003"):
            self.ticket(ticket)

    def seed(self, ticket: str, state: str, filt: str = ".") -> None:
        """A document at STATE whose last entry did not fail, then FILT over it."""
        doc = {"id": ticket, "state": state,
               "history": [{"step": "open", "state": "opened", "at": "2026-01-01T00:00:00Z"}]}
        made = self.jq("-c", filt, data=json.dumps(doc))
        rc = made.returncode or self.run("sh", "adapters/stub-state/put.sh", "tickets", ticket, data=made.stdout)
        want("m106-seed", rc == 0, f"could not seed ticket {ticket}")

    def body(self, case: str, name: str = "tickets.0001") -> str:
        path = self.path / "state" / f"{name}.json"
        want(case, path.is_file(), f"no document {name}")
        return path.read_text(encoding="utf-8").rstrip("\n")

    def matches(self, case: str, filt: str, name: str = "tickets.0001") -> None:
        """The document satisfies the jq filter."""
        with self.log.open("w", encoding="utf-8") as err:
            done = subprocess.run(["jq", "-e", f"{ISO} {filt}", f"state/{name}.json"], cwd=self.path,
                                  stdout=subprocess.DEVNULL, stderr=err, check=False)
        if done.returncode != 0:
            raise Disagreement(case, f"state/{name}.json is {self.body(case, name)}; want {filt}")

    def field(self, case: str, filt: str, name: str = "tickets.0001") -> str:
        got = self.jq("-c", filt, f"state/{name}.json")
        want(case, got.returncode == 0, f"no document {name}")
        return got.stdout.rstrip("\n")

    # --- what happened -------------------------------------------------------
    def read(self, name: str) -> str:
        path = self.path / name
        return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""

    def said(self) -> str:
        return self.read("run.log")

    def effects(self) -> str:
        return self.read("effects.log").replace("\n", ",")

    def queue(self) -> int:
        return len(list((self.path / "bus").rglob("*.msg")))

    def queued(self) -> str:
        events = "".join(p.read_text(encoding="utf-8") for p in sorted((self.path / "bus").glob("*.msg")))
        return " ".join(self.jq("-cS", ".", data=events).stdout.splitlines())

    def snap(self) -> str:
        """Everything a refusal must leave alone: the store, the queue, what ran."""
        docs = [f"state/{p.name} {p.read_text(encoding='utf-8').rstrip()}"
                for p in sorted((self.path / "state").glob("*.json"))]
        return "\n".join([*docs, f"queue {self.queue()}; effects {self.effects()}"])

    def quiet(self, case: str) -> None:
        """A close publishes nothing and runs nothing."""
        want(case, self.queue() == 0 and not self.effects(),
             f"close had an effect: {self.effects()}, {self.queue()} queued")

    def not_stranded(self, case: str) -> None:
        before, queued = self.body(case), self.queue()
        want(case, self.tower("resume", "0001") != 0, "resume of a ticket that is not stranded exited 0")
        want(case, "not stranded" in self.said(), "no 'not stranded' line on the refusal")
        want(case, self.body(case) == before, "a refused resume changed the document")
        want(case, self.queue() == queued, "a refused resume published an event")

    def refused(self, case: str, *args: str, **env: str) -> None:
        """core/tower.sh exits 1, says why, and changes nothing."""
        before = self.snap()
        rc = self.tower(*args, **env)
        want(case, rc == 1, f"exit {rc}, want 1 (refused)")
        lines = self.said().splitlines()
        want(case, any(line.startswith("[tower]") for line in lines), "no [tower] line on the refusal")
        want(case, not any(line.startswith(("Traceback", "usage:")) for line in lines),
             "a crash or a usage line, not a refusal")
        want(case, self.snap() == before, f"a refusal changed the record: {self.snap()}")

    def closed(self, case: str, was: str, outcome: str, by: str, via: str, superseded_by: str, reason: str,
               more: str = "") -> None:
        """Ticket 0001 is closed with this record; SUPERSEDED_BY and MORE are jq."""
        self.matches(case, (
            '.state == "closed" and (has("wait") | not)'
            f' and (.closed | (.at | iso) and del(.at) == {{outcome: "{outcome}", reason: "{reason}", by: "{by}",'
            f' via: "{via}", from: "{was}", superseded_by: {superseded_by}}})'
            f' and (.history[-1] | (.at | iso) and del(.at) == ({{step: "close", state: "closed", by: "{by}",'
            f' via: "{via}", outcome: "{outcome}"}}{more}))'))


# --- m106-8: the constants ----------------------------------------------------
def constants(plant: str = "") -> int:
    """HELD_BY is §2's table and its keys PRECONDITION's; BANDS is the page's
    shape, joined equal to COLUMNS; REASON_MAX is the console's limit; `closed`
    is outside PRECONDITION, NEXT, COLUMNS and HOLDING (§5)."""
    sys.path[:0] = [str(REPO / "core"), str(REPO / "console")]
    import assign
    import logbook
    import serve
    import tower

    if plant == "row-order":
        tower.HELD_BY["rework"] = ("build", "test")
    elif plant == "row-missing":
        del tower.HELD_BY["mainline"]
    elif plant == "mainline-held":
        tower.HELD_BY["mainline"] = ("release",)
    elif plant == "state-moved":
        tower.BANDS = [dict(b, states=list(b["states"])) for b in tower.BANDS]
        tower.BANDS[1]["states"].append(tower.BANDS[2]["states"].pop(0))
    elif plant == "reason-max":
        tower.REASON_MAX = 500
    elif plant == "console-max":
        serve.MAX_REASON_LEN = 256
    elif plant == "outcomes":
        tower.OUTCOMES = ("dropped", "superseded")
    elif plant == "closed-holds":
        assign.HOLDING = tuple(assign.HOLDING) + ("closed",)
    elif plant:
        sys.exit(f"unknown plant {plant}")

    bad = []
    have = {k: tuple(v) for k, v in tower.HELD_BY.items()}
    bad += [f"HELD_BY[{s}] is {have.get(s)}, the ADR's table says {HELD.get(s)}"
            for s in sorted(set(HELD) | set(have)) if have.get(s) != HELD.get(s)]
    if set(tower.HELD_BY) != set(tower.PRECONDITION):
        bad.append(f"HELD_BY's keys are not PRECONDITION's: {sorted(set(tower.HELD_BY) ^ set(tower.PRECONDITION))} differ")
    if tower.BANDS != BANDS:
        bad.append(f"BANDS is {tower.BANDS}")
    joined = [s for b in tower.BANDS for s in b["states"]]
    if joined != list(logbook.COLUMNS):
        bad.append(f"BANDS joined is {joined}, core/logbook.py's COLUMNS {list(logbook.COLUMNS)}")
    if not tower.REASON_MAX == serve.MAX_REASON_LEN == 512:
        bad.append(f"REASON_MAX is {tower.REASON_MAX}, console/serve.py's MAX_REASON_LEN {serve.MAX_REASON_LEN}, the ADR says 512")
    if tuple(tower.OUTCOMES) != ("dropped", "superseded", "pivoted"):
        bad.append(f"OUTCOMES is {tower.OUTCOMES}")
    where = [n for n, v in (("PRECONDITION", tower.PRECONDITION.values()), ("NEXT", tower.NEXT),
                            ("COLUMNS", logbook.COLUMNS), ("HOLDING", assign.HOLDING)) if "closed" in v]
    if where:
        bad.append(f"`closed` is in {', '.join(where)}")
    if bad:
        print("; ".join(bad))
        return 1
    return 0


def constants_hold(t: Root) -> None:
    """8. The constants; the checker is then given each thing wrong, and must refuse it."""
    def judge(*plant: str) -> subprocess.CompletedProcess[str]:
        with t.log.open("w", encoding="utf-8") as err:
            return subprocess.run([sys.executable, "-B", "-m", "ci.checks.tower_check", "constants", *plant],
                                  cwd=REPO, stdout=subprocess.PIPE, stderr=err, text=True, check=False)

    done = judge()
    want("m106-8", done.returncode == 0, done.stdout.strip() or "the constants could not be read")
    for plant in PLANTS:
        done = judge(plant)
        want("m106-8-plant", done.returncode != 0 and done.stdout.strip(),
             f"the constants check does not refuse a planted {plant}")


# --- 1 to 7 -------------------------------------------------------------------
def held_at_open(t: Root) -> None:
    """1. Build paused: `open` leaves the ticket at `opened` with the §3 wait and
    history entry; nothing runs or is queued; no attempt, no spend; a duplicate
    event changes nothing."""
    case = "m106-1"
    t.reset()
    exits0(case, "pause build", t.tower("pause", "build", REASON="  change   freeze\nfor launch "))
    t.matches(case, '''(.bands | keys) == ["build"]
      and (.bands.build | (.since | iso) and del(.since) == {by: "unauthenticated", via: "cli", reason: "change freeze for launch"})
      and (.history | length) == 1
      and (.history[0] | (.at | iso) and del(.at) == {band: "build", paused: true, by: "unauthenticated", via: "cli", reason: "change freeze for launch"})''',
              "pauses.bands")
    exits0(case, "open", t.tower("open", "0001"))
    exits0(case, "the run over a held step", t.inproc())
    t.matches(case, '''.state == "opened"
      and (.wait | (.since | iso) and del(.since) == {kind: "paused", band: "build", step: "assign"})
      and (.history | length) == 2
      and (.history[1] | (.at | iso) and del(.at) == {step: "paused", state: "opened", band: "build", held: "assign"})
      and (has("attempt") | not) and (.spend // []) == [] and (.tasks // []) == []''')
    want(case, not t.effects(), f"a held step ran: {t.effects()}")
    want(case, t.queue() == 0, f"a held step left {t.queue()} events queued")
    t.not_stranded("m106-1-resume")  # no error entry, so not stranded
    before = t.body(case)
    want(case, t.send("0001", "assign") == 0, "could not publish the duplicate")
    exits0(case, "the duplicate's run", t.inproc())
    want(case, t.body(case) == before, f"a duplicate event changed a held ticket: {t.body(case)}")
    want(case, not t.effects() and t.queue() == 0, f"a duplicate event had an effect: {t.effects()}, {t.queue()} queued")


def held_before_other_waits(t: Root) -> None:
    """The check comes before depends_on and before red main (§3): a held step
    writes the pause's wait, not the other one, and no error."""
    t.reset()
    (t.path / "state" / "mainline.main.json").write_text(
        '{"state":"red","green":"base","line":"NO-GO: gates — main is red"}\n', encoding="utf-8")
    exits0("m106-1-red", "pause build", t.pause("build"))
    t.seed("0001", "opened")
    want("m106-1-red", t.send("0001", "assign") == 0 and t.inproc() == 0, "a held assign on a red main exited non-zero")
    t.matches("m106-1-red", '.wait.kind == "paused" and ([.history[] | select(.error)] == [])')
    t.reset()
    exits0("m106-1-depends", "pause build", t.pause("build"))
    t.ticket("0001", "0002")
    t.seed("0002", "opened")
    t.seed("0001", "opened", '.depends_on = ["0002"]')
    want("m106-1-depends", t.send("0001", "assign") == 0 and t.inproc() == 0,
         "a held assign with a dependency exited non-zero")
    t.matches("m106-1-depends", '.wait.kind == "paused" and .wait.band == "build"')


# §2 step by step: the step, the state it starts from, the bands of its row.
STEPS = (
    ("interview", "intake", ()), ("intake-answer", "intake-questions", ()), ("perimeter", "drafted", ()),
    ("clarify", "requested", ("spec",)), ("answer", "questions", ("spec",)), ("spec", "spec-ready", ("spec", "build")),
    ("assign", "opened", ("build",)), ("ci", "pr-opened", ("build", "test")), ("review", "review", ("test",)),
    ("rework", "ci-failed", ("test", "build")), ("merge", "ci-passed", ("test", "release")), ("mainline", "merged", ()),
    ("release", "main-green", ("release",)),
)


def table_under_each_pause(t: Root) -> None:
    """A step whose row holds the paused band does not run and waits on it; every
    other step runs. `pauses/bands` is read once for a step with a row, never for
    a step without one (§3). The steps here are stubs that log their name and end
    at a terminal state."""
    case = "m106-8-table"
    sweep = t.path / "sweep"
    for step, _, _ in STEPS:
        (sweep / f"{step}.sh").write_text(
            f"#!/bin/sh\nprintf '%s\\n' '{step}' >> '{t.path}/effects.log'\n"
            "printf '%s\\n' '{\"state\":\"needs-human\"}'\n", encoding="utf-8")
    for band in ("spec", "build", "test", "release"):
        t.reset()
        exits0(case, f"pause {band}", t.pause(band, "sweep"))
        for step, state, bands in STEPS:
            (t.path / "effects.log").unlink(missing_ok=True)
            for message in (t.path / "bus").glob("*.msg"):
                message.unlink()
            t.seed("0001", state, ".attempt = 1")
            (t.path / "reads.log").write_text("", encoding="utf-8")
            exits0(case, f"step {step} under a {band} pause",
                   t.tower("step", "0001", step, TOWER_STEPS=str(sweep)))
            reads = 1 if bands else 0
            got = t.read("reads.log").splitlines().count("pauses bands")
            want(case, got == reads, f"step {step} read pauses/bands {got} times, want {reads}")
            if band in bands:
                t.matches(case, f'.state == "{state}" and {paused_wait(band, step)}')
                want(case, not t.effects(), f"a {band} pause did not hold {step}: {t.effects()} ran")
            else:
                t.matches(case, '.state == "needs-human" and (has("wait") | not)')
                want(case, t.effects() == f"{step},",
                     f"a {band} pause held {step}, which its row does not: effects '{t.effects()}'")
            want(case, t.queue() == 0, f"step {step} under a {band} pause queued {t.queue()} events")


def store_cannot_answer(t: Root) -> None:
    """Any exit of get.sh but 0 and 1 refuses a held step as a red main does, and
    `resume` restarts it; `mainline` never reads the document (§3)."""
    case = "m106-3-store"
    t.reset()
    t.seed("0001", "opened")
    want(case, t.tower("step", "0001", "assign", STATE_STORE="stub-state-down") != 0,
         "assign ran with a store that cannot say whether Build is paused")
    t.matches(case, '''.state == "opened" and (has("wait") | not)
      and (.history[-1] | .step == "assign" and (.error | type == "string" and length > 0))''')
    want(case, not t.effects() and t.queue() == 0, f"the refused step had an effect: {t.effects()}, {t.queue()} queued")
    exits0(case, "resume of the refused step", t.tower("resume", "0001"))
    want(case, t.queued() == '{"step":"assign","ticket":"0001"}', f"resume queued: {t.queued()}")
    t.reset()
    t.seed("0001", "merged", '.merge = {sha: "merge-of-head1", head_sha: "head1"} | .attempt = 1')
    want(case, t.tower("step", "0001", "mainline", STATE_STORE="stub-state-down") == 0,
         "mainline was refused because pauses/bands cannot be read")
    t.matches(case, '.state == "main-green"')


def unpause_requests_again(t: Root) -> None:
    """2. Unpause: one `assign` is published and runs to the end. A ticket whose
    state is no longer its step's precondition, and one waiting on another band,
    stay."""
    case = "m106-2"
    t.reset()
    exits0(case, "pause build", t.pause("build", "launch week"))
    exits0(case, "pause spec", t.pause("spec", "launch week"))
    exits0(case, "open", t.tower("open", "0001"))
    exits0(case, "the held run", t.inproc())
    t.seed("0002", "pr-opened", waits("build", "assign"))
    t.seed("0003", "spec-ready", waits("spec", "spec"))
    two = t.body(case, "tickets.0002")
    three = t.body(case, "tickets.0003")
    exits0(case, "unpause build",
           t.tower("unpause", "build", REASON="launch done", PAUSE_BY="bob", PAUSE_VIA="console"))
    t.matches(case, '''(.bands | keys) == ["spec"] and (.history | length) == 3
      and (.history[2] | (.at | iso) and del(.at) == {band: "build", paused: false, by: "bob", via: "console", reason: "launch done"})''',
              "pauses.bands")
    t.matches(case, '''(has("wait") | not) and .state == "opened"
      and (.history[-1] | (.at | iso) and del(.at) == {step: "unpaused", state: "opened", by: "bob", via: "console", band: "build", resumed: "assign"})''')
    want(case, t.queued() == '{"step":"assign","ticket":"0001"}', f"unpause queued: {t.queued()}; want one assign for 0001")
    want(case, t.body(case, "tickets.0002") == two, "a ticket past its step's precondition was touched")
    want(case, t.body(case, "tickets.0003") == three, "a ticket waiting on another band was touched")
    exits0(case, "the run after unpause", t.inproc())
    t.matches(case, '.state == "rolled-back"')
    want(case, t.effects() == "assign,ci,merge performed 1,mainline,release,", f"effects: {t.effects()}")
    want(case, t.queue() == 0, "queue not empty after the run")


def unpause_repairs(t: Root) -> None:
    """Repair (§3): the band is not paused and a ticket still waits on it. The
    step is requested and no band record is written."""
    case = "m106-2-repair"
    t.reset()
    want(case, t.pause("build") == 0 and t.unpause("build") == 0, "pause then unpause exited non-zero")
    t.seed("0001", "opened", waits("build", "assign"))
    bands = t.body(case, "pauses.bands")
    exits0(case, "unpause of a band a ticket still waits on", t.unpause("build"))
    want(case, t.body(case, "pauses.bands") == bands, "the repair wrote a band record")
    want(case, t.queued() == '{"step":"assign","ticket":"0001"}', f"queued: {t.queued()}")
    t.matches(case, '(has("wait") | not) and .history[-1].step == "unpaused"')


def unpause_on_a_dead_bus(t: Root) -> None:
    """A publish that fails is recorded, and `resume` restarts the step (§3)."""
    case = "m106-2-bus"
    t.reset()
    want(case, t.pause("build") == 0 and t.tower("open", "0001") == 0 and t.inproc() == 0, "could not hold ticket 0001")
    t.tower("unpause", "build", REASON="done", EVENT_BUS="stub-bus-down")  # §3 fixes no exit code here
    t.matches(case, '''.state == "opened" and (has("wait") | not)
      and (.history[-1] | .step == "assign" and (.error | type == "string" and length > 0))''')
    want(case, t.queue() == 0, "something was queued on a bus that is down")
    exits0(case, "resume after the failed publish", t.tower("resume", "0001"))
    want(case, t.queued() == '{"step":"assign","ticket":"0001"}', f"resume queued: {t.queued()}")


def release_holds_merge_not_mainline(t: Root) -> None:
    """3. Release paused: `merge` is held at `ci-passed`. A ticket already
    `merged` runs `mainline` to `main-green` (never held), then `release` is
    held."""
    case = "m106-3"
    t.reset()
    exits0(case, "pause release", t.pause("release"))
    want(case, t.tower("open", "0001") == 0 and t.inproc() == 0, "the run to the held merge failed")
    want(case, t.effects() == "assign,ci,", f"effects: {t.effects()}, want assign and ci only")
    want(case, t.queue() == 0, "a held merge left an event queued")
    t.matches(case, f'''.state == "ci-passed" and {paused_wait("release", "merge")}
      and (.history[-1] | .step == "paused" and .held == "merge" and .band == "release" and .attempt == 1)''')
    merged = t.jq("-r", ".merged", "world/pr-1.json").stdout.strip()
    want(case, merged == "false", "the code host says the PR is merged")

    t.reset()
    exits0(case, "pause release", t.pause("release"))
    t.seed("0001", "merged", '.merge = {sha: "merge-of-head1", head_sha: "head1"} | .attempt = 1')
    want(case, t.send("0001", "mainline") == 0 and t.inproc() == 0, "mainline under a Release pause failed")
    want(case, t.effects() == "mainline,", f"effects: {t.effects()}, want mainline only")
    t.matches(case, f'''.state == "main-green" and {paused_wait("release", "release")}
      and ([.history[1:][] | .step] == ["mainline", "paused"])''')
    want(case, t.queue() == 0, "a held release left an event queued")
    exits0(case, "unpause release", t.unpause("release"))
    exits0(case, "the released run", t.inproc())
    t.matches(case, '.state == "rolled-back"')
    want(case, t.effects() == "mainline,release,", f"effects after unpause: {t.effects()}")


def pause_lands_while_a_step_runs(t: Root) -> None:
    """4. A step already running when the pause lands writes its result; the
    step it publishes is held (§3)."""
    case = "m106-4"
    t.reset()
    exits0(case, "open", t.tower("open", "0001"))
    exits0(case, "a run with a pause landing during ci", t.inproc(STUB_CI="pause-test"))
    t.matches(case, '(.bands | keys) == ["test"]', "pauses.bands")
    t.matches(case, f'''.state == "review" and .ci.verdict == "GO" and .ci.head_sha == "head1"
      and {paused_wait("test", "review")}
      and ([.history[-2:][] | .step] == ["ci", "paused"])''')
    want(case, t.effects() == "assign,ci,", f"effects: {t.effects()}, want no review")
    want(case, t.queue() == 0, "queue not empty")


def held_rework_counts_nothing(t: Root) -> None:
    """5. Test paused at `ci-failed`, attempt 1: three redelivered `rework`
    events leave the attempt at 1 and add no rework and no spend entry. Then
    both bands of the rework row: the wait moves to the one still paused (§3,
    unpause step 3)."""
    case, move = "m106-5", "m106-5-move"
    t.reset()
    want(case, t.tower("open", "0001") == 0 and t.tower("step", "0001", "assign") == 0, "could not open and assign")
    exits0(case, "ci", t.tower("step", "0001", "ci", STUB_CI="fail"))
    t.matches(case, '.state == "ci-failed" and .attempt == 1')
    spent = t.field(case, ".spend // []")
    exits0(case, "pause test", t.pause("test"))
    exits0(case, "the run over the held rework", t.inproc())
    held = t.body(case)
    for _ in range(3):
        want(case, t.send("0001", "rework") == 0, "could not redeliver")
    exits0(case, "the redeliveries", t.inproc())
    want(case, t.body(case) == held, f"a redelivered rework changed the held ticket: {t.body(case)}")
    t.matches(case, f'''.state == "ci-failed" and .attempt == 1 and (.rework // []) == []
      and {paused_wait("test", "rework")}
      and ([.history[] | select(.step == "paused")] | length == 1 and .[0].attempt == 1 and .[0].held == "rework")
      and ([.history[] | select(.error)] == [])''')
    want(case, t.field(case, ".spend // []") == spent, "a held rework added a spend entry")
    want(case, t.effects() == "assign,ci,", f"effects: {t.effects()}, want no crew")
    want(case, t.queue() == 0, "queue not empty")
    trail = t.field(case, ".history")
    exits0(case, "pause build", t.pause("build"))
    exits0(case, "unpause test", t.unpause("test"))
    t.matches(move, f'.state == "ci-failed" and {paused_wait("build", "rework")}')
    want(move, t.field(move, ".history") == trail, "moving the wait to Build wrote a history entry")
    want(move, t.queue() == 0, "rework was published while Build is paused")
    exits0(case, "unpause build", t.unpause("build"))
    want(case, t.queued() == '{"step":"rework","ticket":"0001"}', f"queued: {t.queued()}; want one rework")
    t.matches(case, '''(has("wait") | not)
      and (.history[-1] | .step == "unpaused" and .band == "build" and .resumed == "rework" and .attempt == 1)''')
    exits0(case, "the unpaused rework run", t.inproc(STUB_CI="fail-once"))
    t.matches(case, '.state == "rolled-back" and .attempt == 2 and (.rework | length) == 1')
    want(case, t.effects() == "assign,ci,crew 2,ci,merge performed 1,mainline,release,", f"effects: {t.effects()}")


def the_wait_names_the_first_band(t: Root) -> None:
    """Both bands paused before the step runs: the wait names the first of the
    row, whichever was paused first."""
    case = "m106-5-order"
    t.reset()
    want(case, t.pause("build") == 0 and t.pause("test") == 0, "pause exited non-zero")
    t.seed("0001", "ci-failed", ".attempt = 1")
    t.seed("0002", "pr-opened", ".attempt = 1")
    want(case, t.tower("step", "0001", "rework") == 0 and t.tower("step", "0002", "ci") == 0,
         "a held step exited non-zero")
    t.matches(case, '.wait.band == "test"')
    t.matches(case, '.wait.band == "build"', "tickets.0002")


def pause_refusals(t: Root) -> None:
    """6. Every refusal of §3 exits 1, says why, and changes nothing."""
    t.reset()
    exits0("m106-6-pause", "pause build", t.tower("pause", "build", PAUSE_BY="alice", REASON="freeze"))
    since = t.jq("-r", ".bands.build.since", "state/pauses.bands.json").stdout.strip() or "no since"
    t.refused("m106-6-pause-unknown-band", "pause", "deploy", REASON="x")
    t.refused("m106-6-pause-twice", "pause", "build", REASON="again")
    want("m106-6-pause-twice", "alice" in t.said() and since in t.said(),
         f"the refusal does not name who paused Build (alice) and since when ({since})")
    t.refused("m106-6-pause-no-reason", "pause", "test")
    t.refused("m106-6-pause-blank-reason", "pause", "test", REASON="    ")
    t.refused("m106-6-pause-long-reason", "pause", "test", REASON=LONG + "r")
    t.refused("m106-6-unpause-not-paused", "unpause", "test", REASON="x")
    t.refused("m106-6-unpause-unknown-band", "unpause", "deploy", REASON="x")
    t.refused("m106-6-unpause-no-reason", "unpause", "build")
    # 512 characters are accepted: the refusal above is the 513th.
    want("m106-6-reason-512", t.tower("pause", "test", REASON=LONG) == 0, "a reason of 512 characters was refused")


def close_refusals(t: Root) -> None:
    """6, of §5. Close: merged, main-green, rolled-back and held are refused
    even when at rest; a ticket in flight; an intake; the rest of the list."""
    why = {"OUTCOME": "dropped", "REASON": "why"}
    for state, filt in (("merged", stranded("mainline")), ("main-green", waits("release", "release")),
                        ("rolled-back", stranded("release")), ("held", stranded("release"))):
        t.reset()
        t.seed("0001", state, filt)
        t.refused(f"m106-6-close-{state}", "close", "0001", **why)
    for state in ("requested", "spec-ready", "opened", "pr-opened", "review", "ci-passed", "ci-failed"):
        case = f"m106-6-close-in-flight-{state}"
        t.reset()
        t.seed("0001", state)
        t.refused(case, "close", "0001", **why)
        want(case, "pause its band, then close" in t.said(), "the line does not say 'pause its band, then close'")
    t.reset()
    (t.path / "tickets" / "0003.md").unlink(missing_ok=True)
    (t.path / "tickets" / "0003.intake.md").write_text("# 0003 — a client's words\n", encoding="utf-8")
    t.seed("0003", "intake-questions", f'.kind = "intake" | {stranded("intake-answer")}')
    t.refused("m106-6-close-intake", "close", "0003", **why)
    t.reset()
    t.seed("0001", "closed", CLOSED)
    t.refused("m106-6-close-closed", "close", "0001", **why)
    t.reset()
    t.ticket("0002", "0001")
    t.seed("0001", "questions")
    t.seed("0002", "opened", '.depends_on = ["0001"]')
    t.refused("m106-6-close-depended-on", "close", "0001", **why)
    t.reset()
    t.refused("m106-6-close-no-document", "close", "0002", **why)
    t.reset()
    t.seed("0001", "questions")
    t.seed("0003", "closed", CLOSED)
    superseded = {"OUTCOME": "superseded", "REASON": "why"}
    for case, env in (
        ("m106-6-close-outcome-unknown", {"OUTCOME": "cancelled", "REASON": "why"}),
        ("m106-6-close-outcome-missing", {"REASON": "why"}),
        ("m106-6-superseded-by-nothing", superseded),
        ("m106-6-superseded-by-itself", {**superseded, "SUPERSEDED_BY": "0001"}),
        ("m106-6-superseded-by-unknown", {**superseded, "SUPERSEDED_BY": "0099"}),
        ("m106-6-superseded-by-closed", {**superseded, "SUPERSEDED_BY": "0003"}),
        ("m106-6-close-no-reason", {"OUTCOME": "dropped"}),
        ("m106-6-close-blank-reason", {"OUTCOME": "dropped", "REASON": "   "}),
        ("m106-6-close-long-reason", {"OUTCOME": "dropped", "REASON": LONG + "r"}),
    ):
        t.refused(case, "close", "0001", **env)
    # The same ticket does close: what was refused above was refused for its reason.
    want("m106-6-close-512", t.close("0001", "superseded", LONG, "0002") == 0,
         "a good close with a 512-character reason was refused")


def close_from_rest(t: Root) -> None:
    """7. Close from each allowed state (§5)."""
    case = "m106-7-questions"
    t.reset()
    t.seed("0001", "questions")
    exits0(case, "close", t.close("0001", "dropped", "nobody wants it"))
    t.closed(case, "questions", "dropped", "unauthenticated", "cli", "null", "nobody wants it")
    t.quiet(case)
    case = "m106-7-needs-human"
    t.reset()
    t.seed("0001", "needs-human", ".attempt = 3")
    exits0(case, "close", t.tower("close", "0001", CLOSE_BY="carol", CLOSE_VIA="console", OUTCOME="pivoted",
                                  REASON="  now a    webhook "))
    t.closed(case, "needs-human", "pivoted", "carol", "console", "null", "now a webhook", " + {attempt: 3}")
    t.quiet(case)
    case = "m106-7-stranded"
    t.reset()
    t.seed("0001", "pr-opened", f".attempt = 1 | {stranded('ci')}")
    exits0(case, "close of a stranded ticket", t.close("0001", "superseded", "0002 does it", "0002"))
    t.closed(case, "pr-opened", "superseded", "unauthenticated", "cli", '"0002"', "0002 does it", " + {attempt: 1}")
    t.quiet(case)


def a_closed_ticket_stays_closed(t: Root) -> None:
    """7. A held ticket closes, and a queued event after the close is dropped."""
    t.reset()
    want("m106-7-paused", t.pause("build") == 0 and t.tower("open", "0001") == 0 and t.inproc() == 0,
         "could not hold ticket 0001")
    exits0("m106-7-paused", "close of a held ticket", t.close("0001", "dropped", "not this quarter"))
    t.closed("m106-7-paused", "opened", "dropped", "unauthenticated", "cli", "null", "not this quarter")
    t.quiet("m106-7-paused")
    closed = t.body("m106-7-paused")
    want("m106-7-queued", t.send("0001", "assign") == 0 and t.inproc() == 0,
         "an event queued for a closed ticket exited non-zero")
    want("m106-7-queued", t.body("m106-7-queued") == closed,
         f"an event after the close changed the ticket: {t.body('m106-7-queued')}")
    t.quiet("m106-7-queued")
    exits0("m106-7-unpause", "unpause after the close", t.unpause("build"))
    want("m106-7-unpause", t.body("m106-7-unpause") == closed, "unpause touched a closed ticket")
    t.quiet("m106-7-unpause")


def close_with_dependencies(t: Root) -> None:
    """7. A ticket waiting on depends_on closes; a closed ticket is not an open
    one, so what it depends on can then be closed."""
    case = "m106-7-depends"
    t.reset()
    t.ticket("0001", "0002")
    t.seed("0002", "opened")
    want(case, t.tower("open", "0001") == 0 and t.inproc() == 0, "could not block ticket 0001")
    t.matches("m106-7-depends-premise", '.wait.kind == "depends_on"')
    exits0(case, "close of a ticket waiting on depends_on", t.close("0001", "dropped", "never mind"))
    t.closed(case, "opened", "dropped", "unauthenticated", "cli", "null", "never mind")
    t.quiet(case)
    t.reset()
    t.ticket("0002", "0001")
    t.seed("0001", "questions")
    t.seed("0002", "closed", '.depends_on = ["0001"] | .closed = {outcome: "dropped", reason: "r", by: "a", '
                             'via: "cli", at: "2026-01-01T00:00:00Z", from: "opened", superseded_by: null}')
    want("m106-7-closed-dependent", t.close("0001", "dropped", "its only dependent is closed") == 0,
         "a ticket only a closed ticket depends on was refused")


CASES = (
    constants_hold, held_at_open, held_before_other_waits, table_under_each_pause, store_cannot_answer,
    unpause_requests_again, unpause_repairs, unpause_on_a_dead_bus, release_holds_merge_not_mainline,
    pause_lands_while_a_step_runs, held_rework_counts_nothing, the_wait_names_the_first_band, pause_refusals,
    close_refusals, close_from_rest, a_closed_ticket_stays_closed, close_with_dependencies,
)


# --- who asks for a patch (docs/adr/0071 §1) ----------------------------------
# The patch is stored for a worker's attempt, never for a reviewer's run:
# assign.sh and step_rework.py call `tower.py task --patch`, step_review.py calls
# `tower.py task` without it. The matcher is tried first on a planted line each
# way, so it can say no and can say yes.
TASK = re.compile(r"tower\.py.*task")


def calls_task(text: str) -> bool:
    return any(TASK.search(line) for line in text.splitlines())


def asks_for_patch(text: str) -> bool:
    return any(TASK.search(line) and "--patch" in line for line in text.splitlines())


def patches() -> None:
    want("patch-matcher", asks_for_patch('task=$(python3 core/tower.py task --patch "$d/run.json")\n'),
         "the matcher misses a call with --patch")
    want("patch-matcher", not asks_for_patch('task=$(python3 core/tower.py task "$d/run.json")\n'),
         "the matcher sees --patch in a call without it")
    want("patch-matcher", not asks_for_patch("# --patch is for workers\n"),
         "the matcher sees --patch away from a tower.py task call")
    for case, rel, asks in (("patch-assign", "core/steps/assign.sh", True),
                            ("patch-rework", "core/step_rework.py", True),
                            ("patch-review", "core/step_review.py", False)):
        text = (REPO / rel).read_text(encoding="utf-8")
        want(case, calls_task(text), f"{rel} does not call tower.py task at all; this check proves nothing")
        if asks:
            want(case, asks_for_patch(text), f"{rel} does not ask tower.py task for the patch (--patch)")
        else:
            want(case, not asks_for_patch(text),
                 f"{rel} asks tower.py task for a patch: a reviewer's run must store none")


def cases(path: Path) -> int:
    for name in OWN:
        os.environ.pop(name, None)
    t = Root(path)
    try:
        t.install()
        for case in CASES:
            case(t)
        out = "".join(t.written)
        want("m106-stdout", not out,
             f"pause, unpause and close write on stderr only; stdout had: {' '.join(out.splitlines())}")
        patches()
    except Disagreement as exc:
        print(f"ci-tower: {exc.case}: {exc.why}", file=sys.stderr)
        sys.stderr.write(t.said())
        print(exc.case)
        return 1
    return 0


def main(argv: list[str]) -> int:
    if argv[:1] == ["cases"] and len(argv) == 2:
        return cases(Path(argv[1]))
    if argv[:1] == ["constants"] and len(argv) <= 2:
        return constants(*argv[1:])
    print("usage: tower_check cases ROOT | constants [PLANT]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
