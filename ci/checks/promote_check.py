# SPDX-License-Identifier: Apache-2.0
"""ci-promote's stubs, and its docs/adr/0149 §4 cases (u to z).

GO is refused while the STATE_STORE document pauses/bands holds `release`, with
one line saying who paused it, since when and why, and refused when the document
cannot be read (get.sh exits other than 0 or 1, or answers no JSON object);
NO-GO and PREPARE never read it and behave as before. Written from docs/adr/0149
§4 and §9, not from core/promote.sh.

ci/promote.sh runs `python3 -B -m ci.checks.promote_check stubs ROOT` before its
cases (docs/adr/0094): the delivery adapter, the release role's harness and the
state store. adapters/stub-state/get.sh serves ROOT/world/pauses.bands.json and
logs what it is asked in ROOT/store.log. Once its own cases hold the gate runs
`... promote_check cases ROOT`: exit 0 and silent when every case holds; exit 1
with the first disagreeing case on stdout and why on stderr.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

# --- the stubs ----------------------------------------------------------------
HEAD = """#!/bin/sh
set -eu
d=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
"""
STUBS = {
    "stub-delivery/shift.sh": HEAD + 'printf \'shift %s\\n\' "$1" >> "$d/effects.log"\n',
    "stub-delivery/rollback.sh": HEAD + 'printf \'rollback\\n\' >> "$d/effects.log"\n',
    # status.sh reads, it changes nothing: not logged to effects.log.
    "stub-delivery/status.sh": HEAD + 'cat "$d/world/status.json"\n',
    # The ADK adapter's artefact contract (docs/adr/0020 §1), but the answer is
    # whatever world/calls.json the case wrote: that file stands in for "what
    # the release role said".
    "stub-harness/run.sh": HEAD + """: "${OUT:?OUT not set}"
mkdir -p "$OUT"
printf 'harness-called\\n' >> "$d/harness.log"
if [ -f "$d/world/calls.json" ]; then
  cp "$d/world/calls.json" "$OUT/calls.json"
else
  printf '[]\\n' > "$OUT/calls.json"
fi
printf 'stub release brief run\\n' > "$OUT/final.md"
printf '{"harness":"stub-harness","model":"stub"}\\n' > "$OUT/run.json"
""",
    # The state store, as far as go-for-launch may ask it: get.sh exits 1 for a
    # document that does not exist (docs/adr/0149 §3); stub-state-down cannot
    # answer.
    "stub-state/get.sh": HEAD + """printf '%s %s\\n' "$1" "$2" >> "$d/store.log"
f="$d/world/$1.$2.json"
[ -f "$f" ] || exit 1
cat "$f"
""",
    "stub-state-down/get.sh": HEAD + """printf '%s %s\\n' "$1" "$2" >> "$d/store.log"
exit 2
""",
}

# --- the cases ------------------------------------------------------------------
VERSION = "0.2.0-waitlist"
ANSWER_ENV = ("GO_FOR_LAUNCH", "GO_FOR_LAUNCH_BY", "GO_FOR_LAUNCH_VIA", "GO_FOR_LAUNCH_BRIEF_SHA256",
              "GO_FOR_LAUNCH_REASON")
HELD_RECORD = """{
  "version": "0.2.0-waitlist",
  "stable": "0.1.0-m2",
  "stages": [
    {"pct": 5, "verdict": "GO", "numbers": ["slo: traffic canary(0.2.0-waitlist)=0.208 stable(0.1.0-m2)=4.018"]},
    {"pct": 25, "verdict": "GO", "numbers": ["slo: traffic canary(0.2.0-waitlist)=1.040 stable(0.1.0-m2)=3.186"]}
  ],
  "verdict": "held",
  "held_at": 25,
  "image": "stub-image"
}
"""
GOOD_BRIEF = [{"name": "submit_brief", "args": {
    "version": VERSION,
    "brief": "Release 0.2.0-waitlist: stage 5% GO, stage 25% GO. Recommend promoting to 100%."}}]
PAUSED = {"since": "2026-12-20T08:00:00Z", "by": "alice", "via": "console",
          "reason": "change freeze for the venues launch"}
HELD_LINE = ("NO-GO: go-for-launch — the Release band is paused by alice via console since 2026-12-20T08:00:00Z: "
             "change freeze for the venues launch; NO-GO and rollback stay open")
# (case, STATE_STORE, the document get.sh answers with): pauses/bands cannot be read.
UNREADABLE = (
    ("z-exit", "stub-state-down", None),
    ("z-not-json", "stub-state", "not json\n"),
    ("z-no-answer", "stub-state", ""),
    ("z-list", "stub-state", "[]\n"),
    ("z-string", "stub-state", '"release"\n'),
    ("z-null", "stub-state", "null\n"),
)


class Disagreement(Exception):
    def __init__(self, case: str, why: str):
        super().__init__(case, why)
        self.case, self.why = case, why


def want(case: str, holds: object, why: str) -> None:
    if not holds:
        raise Disagreement(case, why)


def stubs(root: Path) -> int:
    for rel, script in STUBS.items():
        path = root / "adapters" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(script, encoding="utf-8")
        path.chmod(0o755)
    return 0


class Gate:
    """One run of go-for-launch after another, in ci/promote.sh's stub root."""

    def __init__(self, root: Path):
        self.root = root
        self.record = root / "release.json"
        self.brief_dir = root / ".crew" / "promote"
        self.releases = root / "releases.jsonl"
        self.log = root / "run.log"
        self.pauses = root / "world" / "pauses.bands.json"
        self.out, self.rc = "", 0

    def read(self, path: Path) -> str:
        return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""

    def reset(self) -> None:
        """A held 0.2.0-waitlist the plane runs, a good brief, nothing paused."""
        for path in (self.root / "effects.log", self.root / "harness.log", self.releases, self.pauses):
            path.unlink(missing_ok=True)
        shutil.rmtree(self.brief_dir, ignore_errors=True)
        (self.root / "store.log").write_text("", encoding="utf-8")
        (self.root / "world" / "status.json").write_text(
            f'{{"stable":"0.1.0-m2","canary":"{VERSION}","weight":25}}\n', encoding="utf-8")
        self.record.write_text(HELD_RECORD, encoding="utf-8")
        (self.root / "world" / "calls.json").write_text(json.dumps(GOOD_BRIEF) + "\n", encoding="utf-8")

    def pause(self, *bands: str) -> None:
        """The pauses/bands document with each of BANDS paused."""
        history = [{"band": b, "paused": True, "at": PAUSED["since"], "by": PAUSED["by"], "via": PAUSED["via"],
                    "reason": PAUSED["reason"]} for b in bands]
        self.pauses.write_text(json.dumps({"bands": {b: PAUSED for b in bands}, "history": history}), encoding="utf-8")

    def promote(self, **answer: str) -> None:
        env = {k: v for k, v in os.environ.items() if k not in ANSWER_ENV}
        env.update(DELIVERY="stub-delivery", AGENT_HARNESS="stub-harness", PLANE_HOST="nowhere.invalid",
                   STATE_STORE="stub-state", RELEASE_RECORD=str(self.record), RELEASES_LOG=str(self.releases),
                   PROMOTE_OUT=str(self.brief_dir))
        env.update(answer)
        with self.log.open("w", encoding="utf-8") as err:
            done = subprocess.run(["sh", "core/promote.sh"], cwd=self.root, env=env, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=err, text=True, check=False)
        self.out, self.rc = done.stdout.rstrip("\n"), done.returncode

    def effects(self) -> str:
        return self.read(self.root / "effects.log").rstrip("\n")

    def pauses_read(self) -> int:
        return self.read(self.root / "store.log").splitlines().count("pauses bands")

    def one_line(self, case: str) -> None:
        lines = len(self.out.split("\n")) if self.out else 0
        want(case, lines == 1, f"stdout has {lines} lines: {self.out}")

    def holds(self, filt: str, path: Path, **args: str) -> bool:
        named = [part for key, value in args.items() for part in ("--arg", key, value)]
        return subprocess.run(["jq", "-e", *named, filt, str(path)], capture_output=True, check=False).returncode == 0

    def one_answer(self, case: str, answer: str, by: str, via: str) -> None:
        """The release log holds exactly one line, the answer line of docs/adr/0047 §3."""
        lines = len(self.read(self.releases).splitlines())
        want(case, lines == 1, f"release log has {lines} lines, want exactly 1")
        want(case, self.holds(
            '.kind == "answer" and .version == "0.2.0-waitlist" and .answer == $a and .by == $by and .via == $via'
            ' and (.at | type == "string" and length > 0)', self.releases, a=answer, by=by, via=via),
             f"release log line: {self.read(self.releases)}, want an answer line: {answer} by {by} via {via}")

    def no_answer(self, case: str) -> None:
        want(case, not self.read(self.releases), f"release log has a line, want none: {self.read(self.releases)}")

    def why_ok(self, case: str, key: str, reason: str) -> None:
        """Record entry KEY and the answer line carry the reason, the sha256 of
        the brief on disk and the first line of its brief.author (docs/adr/0079 §1)."""
        author = self.read(self.brief_dir / "brief.author")
        want(case, author, "no brief.author to compare")
        sha = hashlib.sha256((self.brief_dir / "brief.md").read_bytes()).hexdigest()
        for path, entry in ((self.record, f".{key}"), (self.releases, ".")):
            want(case, self.holds(
                entry + ' | .reason == (if $r == "" then null else $r end) and .brief_sha256 == $s'
                ' and .brief_author == $a and (.brief_sha256 | test("^[0-9a-f]{64}$"))',
                path, r=reason, s=sha, a=author.split("\n")[0]),
                 f"{path}: {self.read(path)}, want reason '{reason}', brief_sha256 {sha}")

    def refused(self, case: str, record: str) -> None:
        """One NO-GO line, nothing promoted, nothing rolled back, the record as it
        was and no answer line."""
        self.one_line(case)
        want(case, self.out.startswith("NO-GO: go-for-launch — "), f"stdout: {self.out}, want a NO-GO")
        want(case, self.rc == 1, f"exit {self.rc}, want 1")
        want(case, not self.effects(), f"effects: {self.effects()}, want none: GO while Release is paused or unreadable")
        want(case, self.read(self.record) == record, f"the record changed: {self.read(self.record)}")
        self.no_answer(case)

    def refused_paused(self, case: str, record: str) -> None:
        self.refused(case, record)
        want(case, self.out == HELD_LINE, f"stdout: {self.out}, want: {HELD_LINE}")


def go_while_paused(g: Gate) -> None:
    g.reset()
    g.pause("release")
    before = g.read(g.record)
    g.promote(GO_FOR_LAUNCH="GO")
    g.refused_paused("u", before)
    want("u", g.pauses_read() != 0, "pauses/bands was never read")


def console_go_while_paused(g: Gate) -> None:
    """The console's GO, on the brief it showed: the same refusal."""
    g.reset()
    g.pause("release")
    g.promote()
    before = g.read(g.record)
    brief = g.brief_dir / "brief.md"
    shown = hashlib.sha256(brief.read_bytes()).hexdigest() if brief.is_file() else "none"
    g.promote(GO_FOR_LAUNCH="GO", GO_FOR_LAUNCH_BRIEF_SHA256=shown, GO_FOR_LAUNCH_VIA="console",
              GO_FOR_LAUNCH_BY="bob")
    g.refused_paused("v", before)


def no_go_is_never_refused(g: Gate) -> None:
    """NO-GO rolls back and is recorded with its reason, without reading the
    pause, also when the store cannot answer."""
    for store in ("stub-state", "stub-state-down"):
        case = f"w-{store}"
        g.reset()
        g.pause("release")
        g.promote(STATE_STORE=store, GO_FOR_LAUNCH="NO-GO", GO_FOR_LAUNCH_REASON="freeze, not this build")
        g.one_line(case)
        want(case, g.out == "NO-GO: go-for-launch — human said NO-GO", f"stdout: {g.out}")
        want(case, g.rc == 1, f"exit {g.rc}, want 1")
        want(case, g.effects() == "rollback", f"effects: {g.effects()}, want exactly 'rollback'")
        g.one_answer(case, "NO-GO", "unauthenticated", "cli")
        g.why_ok(case, "rejected", "freeze, not this build")
        want(case, g.pauses_read() == 0, "NO-GO read pauses/bands")


def prepare_is_unaffected(g: Gate) -> None:
    """PREPARE (no answer): the same line as with nothing paused, the brief
    written, the pause not read."""
    g.reset()
    g.promote()
    open_line, open_rc = g.out, g.rc
    for store in ("stub-state", "stub-state-down"):
        case = f"x-{store}"
        g.reset()
        g.pause("release")
        g.promote(STATE_STORE=store)
        g.one_line(case)
        want(case, (g.out, g.rc) == (open_line, open_rc),
             f"stdout '{g.out}' exit {g.rc}; with nothing paused it is '{open_line}' exit {open_rc}")
        want(case, (g.brief_dir / "brief.md").is_file(), "no brief written")
        want(case, not g.effects(), f"effects: {g.effects()}, want none")
        g.no_answer(case)
        want(case, g.pauses_read() == 0, "PREPARE read pauses/bands")


def other_bands_do_not_hold_go(g: Gate) -> None:
    g.reset()
    g.pause("spec", "build", "test")
    g.promote(GO_FOR_LAUNCH="GO")
    g.one_line("y")
    want("y", g.out == "GO: go-for-launch", f"stdout: {g.out}, want GO: Release is not paused")
    want("y", g.effects() == "shift 100", f"effects: {g.effects()}, want exactly 'shift 100'")
    want("y", g.pauses_read() != 0, "GO did not read pauses/bands")


def go_on_an_unreadable_pause(g: Gate) -> None:
    """A GO that cannot know whether Release is paused moves nothing. The same
    run with a readable store that pauses nothing is a GO (cases c and y)."""
    for case, store, answer in UNREADABLE:
        g.reset()
        if answer is not None:
            g.pauses.write_text(answer, encoding="utf-8")
        before = g.read(g.record)
        g.promote(STATE_STORE=store, GO_FOR_LAUNCH="GO")
        g.refused(case, before)
        want(case, g.pauses_read() != 0, "pauses/bands was never read")


CASES = (go_while_paused, console_go_while_paused, no_go_is_never_refused, prepare_is_unaffected,
         other_bands_do_not_hold_go, go_on_an_unreadable_pause)


def cases(root: Path) -> int:
    g = Gate(root)
    try:
        for case in CASES:
            case(g)
    except Disagreement as exc:
        print(f"ci-promote: {exc.case}: {exc.why}", file=sys.stderr)
        sys.stderr.write(g.read(g.log))
        print(exc.case)
        return 1
    return 0


def main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[0] in ("stubs", "cases"):
        return (stubs if argv[0] == "stubs" else cases)(Path(argv[1]))
    print("usage: promote_check stubs|cases ROOT", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
