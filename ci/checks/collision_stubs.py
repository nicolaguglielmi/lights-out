# SPDX-License-Identifier: Apache-2.0
"""The stubs of ci/collision.sh's world (docs/adr/0151): what is not under test.

    python3 collision_stubs.py <verb> [ARG...]     cwd: the world's root

CodeHost verbs (clone-url, push, open-pr, merge) keep the Gitea adapter's
contracts over a bare repository, as ci/mainline.sh's stub does, with one
lock around them: the runner calls them from two workers at once. Steps
(assign, ci, rework, release) stand in for core/crew.sh, core/steps/ci.sh
and core/steps/release.sh:
  - assign runs the real core/assign.py first, then applies the ticket's
    hand-written fixture `fixtures/<ticket>/attempt-1/patch` onto main's
    head, pushes it and opens a PR, where core/crew.sh would run a worker;
  - rework applies `attempt-<n+1>` from main's head (REWORK_FRESH,
    docs/adr/0056 §6) and opens a new PR;
  - ci runs the workload's own `gates` target on the PR's head;
  - release records nothing and ends the ticket at `held`.
Every fixture is a hand-written patch whose run.json says so; the tower,
the runner, the spool bus, the sqlite store, core/assign.py, the merge
step and the main check are the real ones.
"""

from __future__ import annotations

import fcntl
import json
import os
import subprocess  # nosec B404 - git and make on the world's own repositories
import sys
import tempfile
from pathlib import Path

ROOT = Path.cwd()
HOST = ROOT / "host.git"
PRS = ROOT / "world"


def git(cwd, *args, ok=False):
    got = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=False)  # nosec B603 B607
    if got.returncode != 0 and not ok:
        raise SystemExit(f"collision-stub: git {' '.join(args)} failed: {got.stderr.strip()}")
    return got.stdout.strip()


def commit(cwd, *args):
    return git(cwd, "-c", "user.name=dev-worker", "-c", "user.email=dev-worker@lights-out.invalid",
               "-c", "commit.gpgsign=false", *args)


class HostLock:
    def __enter__(self):
        self.fh = open(ROOT / "host.lock", "a+", encoding="utf-8")
        fcntl.flock(self.fh.fileno(), fcntl.LOCK_EX)
        return self

    def __exit__(self, *_):
        fcntl.flock(self.fh.fileno(), fcntl.LOCK_UN)
        self.fh.close()


# --- CodeHost -------------------------------------------------------------

def clone_url():
    print(HOST)


def push(workdir, branch):
    with HostLock():
        git(workdir, "push", "-q", "--force", str(HOST), f"HEAD:refs/heads/{branch}")


def open_pr(branch, pr_json):
    title = json.loads(Path(pr_json).read_text(encoding="utf-8")).get("title")
    if not title:
        raise SystemExit(f"collision-stub: {pr_json} has no title")
    with HostLock():
        tip = git(HOST, "rev-parse", "--verify", "-q", f"refs/heads/{branch}")
        seq = PRS / ".seq"
        n = int(seq.read_text()) + 1 if seq.exists() else 101
        seq.write_text(str(n))
        pr = PRS / f"pr-{n}"
        pr.mkdir()
        (pr / "branch").write_text(branch + "\n")
        (pr / "head").write_text(tip + "\n")
        with open(ROOT / "prs.log", "a", encoding="utf-8") as log:
            log.write(f"{n} {branch} {title}\n")
    print(f"{n} stub://pr/{n}")


def merge(number, head):
    pr = PRS / f"pr-{number}"
    if not pr.is_dir():
        raise SystemExit(f"collision-stub: no PR #{number}")
    with HostLock():
        if not (pr / "merge_sha").exists():
            branch = (pr / "branch").read_text().strip()
            tip = git(HOST, "rev-parse", f"refs/heads/{branch}")
            if tip != head:
                raise SystemExit(f"collision-stub: PR #{number} head is {tip}, not {head}")
            with tempfile.TemporaryDirectory() as tmp:
                git(tmp, "clone", "-q", str(HOST), "m")
                m = Path(tmp) / "m"
                git(m, "-c", "user.name=host", "-c", "user.email=host@lights-out.invalid", "-c", "commit.gpgsign=false",
                    "merge", "-q", "--no-ff", "-m", f"Merge PR #{number}", f"origin/{branch}")
                git(m, "push", "-q", "origin", "HEAD:refs/heads/main")
                (pr / "merge_sha").write_text(git(m, "rev-parse", "HEAD") + "\n")
    print(f"{(pr / 'merge_sha').read_text().strip()} {(pr / 'head').read_text().strip()}")


# --- steps ------------------------------------------------------------------

def attempt_pr(ticket, n):
    """Apply the ticket's hand-written attempt n on main's head; push; open the PR."""
    patch = ROOT / "fixtures" / ticket / f"attempt-{n}" / "patch"
    if not patch.is_file():
        raise SystemExit(f"collision-stub: no fixtures/{ticket}/attempt-{n}/patch (hand-written fixtures only)")
    with tempfile.TemporaryDirectory() as tmp:
        ws = Path(tmp) / "ws"
        with HostLock():
            git(tmp, "clone", "-q", str(HOST), "ws")
        base = git(ws, "rev-parse", "HEAD")
        git(ws, "checkout", "-q", "-B", f"ticket/{ticket}")
        git(ws, "apply", str(patch))
        git(ws, "add", "-A")
        commit(ws, "commit", "-q", "-m", f"ticket {ticket}: attempt {n} (hand-written fixture)")
        head = git(ws, "rev-parse", "HEAD")
        push(ws, f"ticket/{ticket}")
    pr_json = ROOT / "world" / f"pr-{ticket}-{n}.json"
    pr_json.write_text(json.dumps({"title": f"ticket {ticket}, attempt {n}"}), encoding="utf-8")
    got = subprocess.run([sys.executable, __file__, "open-pr", f"ticket/{ticket}", str(pr_json)],  # nosec B603
                         capture_output=True, text=True, check=True)
    number, url = got.stdout.split()
    return {"number": int(number), "url": url, "base_sha": base, "head_sha": head}


def step_assign(ticket):
    held = subprocess.run([sys.executable, "core/assign.py", ticket], check=False)  # nosec B603 - the real precondition
    if held.returncode != 0:
        return held.returncode
    print(json.dumps({"state": "pr-opened", "attempt": 1, "pr": attempt_pr(ticket, 1)}))
    return 0


def step_rework(ticket):
    doc = json.loads(Path(os.environ["DOC_FILE"]).read_text(encoding="utf-8"))
    n = int(doc.get("attempt") or 1) + 1
    print(json.dumps({"state": "pr-opened", "attempt": n, "pr": attempt_pr(ticket, n),
                      "ci": None, "mainline": None, "merge": None}))
    return 0


def step_ci(_ticket):
    base, head = os.environ["BASE_SHA"], os.environ["HEAD_SHA"]
    with tempfile.TemporaryDirectory() as tmp:
        with HostLock():
            git(tmp, "clone", "-q", str(HOST), "wt")
        wt, out = Path(tmp) / "wt", Path(tmp) / "out"
        git(wt, "checkout", "-q", "--detach", head)
        made = subprocess.run(["make", "--no-print-directory", "-C", str(wt), "gates", "GATES=sast test",  # nosec B603 B607
                               f"BASE={base}", f"HEAD={head}", f"GATES_OUT={out}"],
                              capture_output=True, text=True, check=False)
        verdict = (out / "verdict.env").read_text(encoding="utf-8") if (out / "verdict.env").exists() else ""
    line = (made.stdout.strip().splitlines() or ["no verdict"])[-1]
    if "GATES=GO" in verdict.split():
        print(json.dumps({"state": "ci-passed", "ci": {"verdict": "GO", "risk_level": "low",
                                                         "decision": "auto-merge", "head_sha": head}}))
    else:
        print(json.dumps({"state": "ci-failed", "ci": {"verdict": "NO-GO", "head_sha": head, "line": line}}))
    return 0


def step_release(_ticket):
    print(json.dumps({"state": "held"}))
    return 0


STEPS = {"assign": step_assign, "rework": step_rework, "ci": step_ci, "release": step_release}


def main(argv):
    verb, args = argv[0], argv[1:]
    if verb in STEPS:
        return STEPS[verb](os.environ["TICKET"])
    {"clone-url": clone_url, "push": push, "open-pr": open_pr, "merge": merge}[verb](*args)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
