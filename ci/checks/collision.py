# SPDX-License-Identifier: Apache-2.0
"""ci-collision: two tickets on disjoint files that break main together (docs/adr/0151).

ADR 0053 keeps perimeters disjoint file by file; ADR 0056 admits that two
disjoint diffs can still break main together, one renaming what the other
starts calling, and cures it after the merge: the main check, the bisection,
the revert, the rework. This gate measures what that cure costs against a
ticket that had waited, at L0, with no key and no engine.

The world is a temp root: the real core/tower.sh, core/runner.py at
`--workers 2`, the spool bus, the sqlite store, core/assign.py, the merge
step and the main check (core/mainline.py); the stubs of
ci/checks/collision_stubs.py for the code host, the Tracker and the steps
that would run a worker, CI or a release. The workload and its four patches
are hand-written fixtures (fixtures/collision/, each run.json says
`hand_written: true`): ticket 0001 renames `metrics_text` to
`render_metrics` in its file, ticket 0002 starts calling `metrics_text` in
its own; each passes its suite alone, together they do not.

  collision: 0001 and 0002 opened together, the runner drains the bus.
  waiting:   0001 alone, drained; then 0002, whose worker starts from the
             main 0001 left and writes the call to the new name.
  overlap:   0002's perimeter also claims app/metrics.py; both opened
             together at --workers 2. Exactly one must wait at `opened`
             (docs/adr/0151, amendment 2026-12-30), the other lands; then
             `resume` sends the one that waited through to `held`.

The line names the ticket whose merge was reverted and the difference
between the two runs: tower steps (every history entry after `open`, failed
ones included), judge runs (CI's and the main check's), dev-worker attempts
and reverts, then which ticket waited in the overlap run. In the collision
run `perimeters/held` must list both tickets after their concurrent
assigns: a lost entry is NO-GO. Which ticket is reverted depends on which merge lands first,
and the runner does not fix that order: when 0002's caller lands first, the
rename is the culprit, and its second attempt can only keep the old name as
an alias, since the caller is outside its perimeter. Seconds go to stderr
only: the stubs' time is not a real cost.

Proves every NO-GO clause on planted summaries before judging the world.
Run by ci/collision.sh through `verdict` (docs/adr/0094).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess  # nosec B404 - the real tower, runner and adapters on a temp root
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
FIXTURES = REPO / "fixtures" / "collision"
STUBS = Path(__file__).resolve().parent / "collision_stubs.py"
RENAME, CALLER = "0001", "0002"
ROLE = {RENAME: "the rename", CALLER: "the caller"}
# The runner's fleet size for the collision (docs/adr/0120 allows 1..8): two
# tickets, two workers, so both run at once.
WORKERS = 2


def say(line):
    print(f"ci-collision: {line}", file=sys.stderr, flush=True)


def run(root, env, *argv, ok=False):
    got = subprocess.run(list(argv), cwd=root, env=env, capture_output=True, text=True, check=False)  # nosec B603
    if got.stderr:
        sys.stderr.write(got.stderr)
    if got.returncode != 0 and not ok:
        raise RuntimeError(f"{' '.join(argv)} exited {got.returncode}")
    return got


def world(root):
    """The temp root: links to the real core/, policy/ and adapters, the stubs, the fixtures."""
    for d in ("home", "steps", "world", "tickets", "adapters/stub-codehost", "adapters/stub-tracker", ".crew"):
        (root / d).mkdir(parents=True, exist_ok=True)
    for d in ("core", "policy"):
        (root / d).symlink_to(REPO / d)
    for a in ("spool", "sqlite"):
        (root / "adapters" / a).symlink_to(REPO / "adapters" / a)
    for verb in ("clone-url", "push", "open-pr", "merge"):
        (root / "adapters/stub-codehost" / f"{verb}.sh").write_text(f'exec python3 "{STUBS}" {verb} "$@"\n')
    (root / "adapters/stub-tracker/get.sh").write_text('f="tickets/$1.md"; [ -f "$f" ] || exit 1; cat "$f"\n')
    for step in ("assign", "ci", "rework", "release"):
        (root / "steps" / f"{step}.sh").write_text(f'exec python3 "{STUBS}" {step}\n')
    for step in ("merge", "mainline"):
        (root / "steps" / f"{step}.sh").symlink_to(REPO / "core/steps" / f"{step}.sh")
    shutil.copytree(FIXTURES / "workload", root / "src")
    for ticket in (RENAME, CALLER):
        shutil.copytree(FIXTURES / ticket, root / "fixtures" / ticket)
    (root / "runs.log").touch()
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(root / "home"), "NO_COLOR": "1",
        "PYTHONDONTWRITEBYTECODE": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "user.useConfigOnly",
        "GIT_CONFIG_VALUE_0": "true",
        "STATE_STORE": "sqlite", "STATE_FILE": str(root / "state.sqlite"),
        "EVENT_BUS": "spool", "SPOOL_FILE": str(root / "spool.sqlite"),
        "CODE_HOST": "stub-codehost", "TRACKER": "stub-tracker", "TICKETS_DIR": str(root / "tickets"),
        "WORKLOAD": str(root / "work"), "WORKLOAD_CONTRACT": str(root / "work"), "WORKLOAD_ATTACHED": "",
        "TOWER_STEPS": str(root / "steps"), "RUNS_LOG": str(root / "runs.log"), "MAP_FILE": "",
    }
    src = root / "src"
    ident = ["-c", "user.name=ci", "-c", "user.email=ci@lights-out.invalid", "-c", "commit.gpgsign=false"]
    run(root, env, "git", "init", "-q", "-b", "main", str(src))
    run(root, env, "git", "-C", str(src), "add", "-A")
    run(root, env, "git", "-C", str(src), *ident, "commit", "-q", "-m", "base")
    run(root, env, "git", "clone", "-q", "--bare", str(src), str(root / "host.git"))
    run(root, env, "git", "clone", "-q", str(root / "host.git"), str(root / "work"))
    for a in ("sqlite", "spool"):
        run(root, env, "sh", f"adapters/{a}/ready.sh")
    return env


def drain(root, env):
    """The real runner, once, at WORKERS; a failed step is recorded in its ticket and counted there."""
    got = run(root, env, "python3", "core/runner.py", "--once", "--workers", str(WORKERS),
              "--lockfile", str(root / ".crew/runner.lock"), ok=True)
    return got.returncode


def open_ticket(root, env, ticket):
    shutil.copy(FIXTURES / "tickets" / f"{ticket}.md", root / "tickets" / f"{ticket}.md")
    run(root, env, "sh", "core/tower.sh", "open", ticket)


def get(root, env, collection, doc):
    got = run(root, env, "sh", f"adapters/{env['STATE_STORE']}/get.sh", collection, doc, ok=True)
    return json.loads(got.stdout) if got.returncode == 0 and got.stdout.strip() else {}


def summary(root, env, began):
    docs = {t: get(root, env, "tickets", t) for t in (RENAME, CALLER)}
    main = get(root, env, "mainline", "main")
    sent_back = [t for t, d in docs.items()
                 if any(h.get("step") == "mainline" and h.get("state") == "ci-failed" for h in d.get("history") or [])]
    return {
        "steps": sum(len([h for h in d.get("history") or [] if h.get("step") != "open"]) for d in docs.values()),
        "gate_runs": len((root / "runs.log").read_text().splitlines()),
        "attempts": sum(int(d.get("attempt") or 0) for d in docs.values()),
        "reverts": len(main.get("reverted") or []),
        "main": main.get("state") or "none",
        "states": {t: d.get("state") or "none" for t, d in docs.items()},
        "sent_back": sent_back,
        "held": sorted((get(root, env, "perimeters", "held").get("tickets") or {}).keys()),
        "seconds": round(time.time() - began, 1),
    }


def collision_run(root):
    env = world(root)
    began = time.time()
    for ticket in (RENAME, CALLER):
        open_ticket(root, env, ticket)
    drain(root, env)
    return summary(root, env, began)


def waiting_run(root):
    env = world(root)
    # The caller's worker starts from the main the rename left: its only
    # attempt is the one that calls the new name.
    shutil.rmtree(root / "fixtures" / CALLER / "attempt-1")
    (root / "fixtures" / CALLER / "attempt-2").rename(root / "fixtures" / CALLER / "attempt-1")
    began = time.time()
    open_ticket(root, env, RENAME)
    drain(root, env)
    open_ticket(root, env, CALLER)
    drain(root, env)
    return summary(root, env, began)


def overlap_run(root):
    env = world(root)
    began = time.time()
    for ticket in (RENAME, CALLER):
        open_ticket(root, env, ticket)
    wide = root / "tickets" / f"{CALLER}.md"
    wide.write_text(wide.read_text() + "- `app/metrics.py`\n")
    drain(root, env)
    waited = sorted(t for t in (RENAME, CALLER) if get(root, env, "tickets", t).get("state") == "opened")
    for ticket in waited:
        run(root, env, "sh", "core/tower.sh", "resume", ticket)
    drain(root, env)
    return dict(summary(root, env, began), waited=waited)


def landed(s):
    return s["main"] == "green" and all(v == "held" for v in s["states"].values())


def evaluate(collision, waiting, overlap):
    """(line, ok) from the three runs' summaries."""
    if not landed(waiting) or waiting["reverts"]:
        return (f"the waiting run did not land both tickets on a green main with no revert: "
                f"main {waiting['main']}, {waiting['states']}, {waiting['reverts']} revert(s)"), False
    if not collision["reverts"]:
        return ("the collision did not reproduce: main never went red, nothing was reverted "
                f"({collision['states']}, main {collision['main']})"), False
    if not landed(collision):
        return (f"the collision was not cured: main {collision['main']}, {collision['states']} "
                "(docs/adr/0056 §4)"), False
    if len(collision["sent_back"]) != 1:
        return f"want one ticket sent back from main, got {collision['sent_back'] or 'none'}", False
    if collision["held"] != sorted((RENAME, CALLER)):
        return (f"perimeters/held lists {collision['held'] or 'nobody'} after two concurrent assigns: "
                "an entry was lost (docs/adr/0151, amendment §3)"), False
    if len(overlap["waited"]) != 1:
        return (f"overlapping perimeters at --workers {WORKERS}: want exactly one ticket waiting at opened, "
                f"got {overlap['waited'] or 'none'} (docs/adr/0151, amendment §2)"), False
    if not landed(overlap):
        return (f"the overlap run did not land both tickets after the resume: main {overlap['main']}, "
                f"{overlap['states']}"), False
    culprit = collision["sent_back"][0]
    delta = {k: collision[k] - waiting[k] for k in ("steps", "gate_runs", "attempts", "reverts")}
    return (f"main red, {culprit} ({ROLE[culprit]}) reverted; against waiting +{delta['steps']} steps, "
            f"+{delta['gate_runs']} gate runs, +{delta['attempts']} attempt(s), +{delta['reverts']} revert(s); "
            f"overlapping perimeters: {overlap['waited'][0]} waited"), True


def planted():
    """Every NO-GO clause of evaluate() fires on a planted summary."""
    good = {"steps": 10, "gate_runs": 2, "attempts": 2, "reverts": 0, "main": "green",
            "states": {RENAME: "held", CALLER: "held"}, "sent_back": [], "held": [RENAME, CALLER], "seconds": 0}
    hit = dict(good, steps=17, gate_runs=6, attempts=3, reverts=1, sent_back=[CALLER])
    waited = dict(good, waited=[CALLER])
    cases = {
        "waiting run reverted": (hit, dict(good, reverts=1), waited),
        "waiting run stuck": (hit, dict(good, states={RENAME: "held", CALLER: "opened"}), waited),
        "no collision": (good, good, waited),
        "main left red": (dict(hit, main="red"), good, waited),
        "a ticket not landed": (dict(hit, states={RENAME: "held", CALLER: "ci-failed"}), good, waited),
        "two culprits": (dict(hit, sent_back=[RENAME, CALLER]), good, waited),
        "an entry lost": (dict(hit, held=[RENAME]), good, waited),
        "no ticket waited": (hit, good, dict(good, waited=[])),
        "both waited": (hit, good, dict(good, waited=[RENAME, CALLER])),
        "the waiter never landed": (hit, good, dict(waited, states={RENAME: "held", CALLER: "opened"})),
    }
    for name, (c, w, o) in cases.items():
        if evaluate(c, w, o)[1]:
            return f"the planted case '{name}' was judged GO"
    line, ok = evaluate(hit, good, waited)
    if not ok or not line.endswith("+7 steps, +4 gate runs, +1 attempt(s), +1 revert(s); "
                                   f"overlapping perimeters: {CALLER} waited"):
        return f"the planted collision gave '{line}'"
    return ""


def main() -> int:
    broken = planted()
    if broken:
        print(f"the gate's own judgment is wrong: {broken}")
        return 1
    for tool in ("git", "make", "python3"):
        if shutil.which(tool) is None:
            print(f"{tool} is not installed")
            return 1
    results = {}
    for name, how in (("collision", collision_run), ("waiting", waiting_run), ("overlap", overlap_run)):
        with tempfile.TemporaryDirectory(prefix=f"lights-out-collision-{name}-") as tmp:
            try:
                results[name] = how(Path(tmp))
            except (RuntimeError, OSError, ValueError) as exc:
                print(f"the {name} run could not be built: {exc}")
                return 1
        say(f"{name}: {json.dumps(results[name], sort_keys=True)}")
    line, ok = evaluate(results["collision"], results["waiting"], results["overlap"])
    print(line)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
