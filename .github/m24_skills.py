# SPDX-License-Identifier: Apache-2.0
"""M24's dev-worker leg, ROLE_SKILLS off against on (docs/adr/0144 §8,
amendment A1). Run by .github/workflows/m24-skills.yml.

  m24_skills.py prepare --work D [--upstream URL]
      tenacity at the two bases of .github/m24/tenacity.json, rebuilt from
      upstream and the two diffs, each tree checked against the manifest
  m24_skills.py leg --skills on|off --provider P --work D --out D
      the ten tickets in the manifest's order on the plane that is up,
      PROFILE=l1, live: D/leg.json, D/spend.txt, D/runs/, D/leg.log
  m24_skills.py compare --legs D --out D
      D/*/leg.json side by side: D/comparison.json and the one line

Every subcommand prints exactly one line, GO or NO-GO (CLAUDE.md, the gate
contract); what ./go and git print goes to leg.log, never to stdout, where
it could carry workflow commands. `leg` spends the owner's key and runs
third-party code: it refuses to start outside a GitHub runner. Standard
library only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
M24 = ROOT / ".github/m24"
MANIFEST = M24 / "tenacity.json"
PROVIDERS = ROOT / "profiles/providers.json"

SCHEMA = "lights-out/m24-skills/1"
BASES_SCHEMA = "lights-out/m24-bases/1"
SWITCH = ("off", "on")
# The code host the plane serves the attached workload from (adapters/gitea/env.sh).
CODE_HOST_REPO = "http://localhost:3000/lights-out/workload.git"
# Provenance, decision (docs/adr/0144 A1): 40 minutes a ticket, so that ten fit a
# GitHub runner's six-hour job limit (external) with the plane; the longest M24
# ticket took 1,473 s (measurement, docs/scoreboard/m24-tenacity.json).
TICKET_TIMEOUT_S = 2400
# Provenance, measurement: the budgets M24's Gemini leg ran under on 2026-11-14
# (USD 5 a ticket, 25 a day); the workflow's inputs override them.
TICKET_USD, DAY_USD = "5", "25"
# What the tower's ticket document says once the merge reached main
# (docs/adr/0034): the request then fails at release on a library.
MERGED_STATES = ("main-green", "released")
RUN_FILES = ("run.json", "stop", "exit_code", "tokens")


class Refused(Exception):
    """A precondition that is not there: the line says which."""


# --- the manifest and the bases --------------------------------------------


def load_manifest(path: Path = MANIFEST) -> dict:
    try:
        m = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Refused(f"{path.name}: {exc}") from exc
    if m.get("schema") != BASES_SCHEMA:
        raise Refused(f"{path.name}: schema is not {BASES_SCHEMA}")
    for key in ("upstream", "commit", "tree", "bases"):
        if not m.get(key):
            raise Refused(f"{path.name}: no {key}")
    seen: set[str] = set()
    for base in m["bases"]:
        for key in ("name", "diff", "sha256", "tree", "tickets"):
            if not base.get(key):
                raise Refused(f"{path.name}: base {base.get('name', '?')} has no {key}")
        for ticket in base["tickets"]:
            if ticket in seen:
                raise Refused(f"{path.name}: {ticket} is listed twice")
            seen.add(ticket)
    return m


def tickets(manifest: dict) -> list[tuple[str, str]]:
    """(base, ticket) in the order the leg runs them."""
    return [(b["name"], t) for b in manifest["bases"] for t in b["tickets"]]


def _git(repo: Path, *args: str, log=None) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=False
    )
    if log is not None:
        log.write(proc.stderr)
    if proc.returncode != 0:
        raise Refused(f"git {args[0]} failed: {proc.stderr.strip().splitlines()[-1:] or ['exit ' + str(proc.returncode)]}")
    return proc.stdout.strip()


def prepare(work: Path, manifest: dict, upstream: str, bases_dir: Path = M24) -> Path:
    """tenacity at upstream's commit, then one commit per base, each tree as
    the manifest says; a branch m24-<name> per base, no remote."""
    repo = work / "tenacity"
    if repo.exists():
        shutil.rmtree(repo)
    work.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(["git", "clone", "-q", upstream, str(repo)], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise Refused(f"clone {upstream} failed: {proc.stderr.strip()[-200:]}")
    _git(repo, "checkout", "-q", "-B", "main", manifest["commit"])
    _git(repo, "remote", "remove", "origin")
    _git(repo, "config", "user.name", "lights-out")
    _git(repo, "config", "user.email", "m24@lights-out.invalid")
    got = _git(repo, "rev-parse", "HEAD^{tree}")
    if got != manifest["tree"]:
        raise Refused(f"upstream {manifest['commit'][:12]} has tree {got[:12]}, the manifest says {manifest['tree'][:12]}")
    for base in manifest["bases"]:
        diff = bases_dir / base["diff"]
        data = diff.read_bytes()
        if hashlib.sha256(data).hexdigest() != base["sha256"]:
            raise Refused(f"{base['diff']} does not match its sha256 in the manifest")
        _git(repo, "apply", "--index", "--binary", str(diff))
        _git(repo, "commit", "-q", "--no-verify", "-m", f"lights-out M24: base {base['name']}, as {base.get('was', '?')[:12]}")
        got = _git(repo, "rev-parse", "HEAD^{tree}")
        if got != base["tree"]:
            raise Refused(f"base {base['name']} has tree {got[:12]}, the manifest says {base['tree'][:12]}")
        _git(repo, "branch", "-f", f"m24-{base['name']}", "HEAD")
    return repo


# --- one leg ----------------------------------------------------------------


def provider_args(provider: str, providers: Path = PROVIDERS) -> list[str]:
    """The pair profiles/providers.json names for the provider: no model id here."""
    entry = json.loads(providers.read_text(encoding="utf-8"))["providers"].get(provider)
    if not entry or not entry.get("default_model") or provider == "replay":
        raise Refused(f"{provider} is not a live provider of profiles/providers.json")
    return [
        f"MODEL_PROVIDER={provider}",
        f"MODEL={entry['default_model']}",
        f"AGENT_HARNESS={entry['default_harness']}",
    ]


def request_args(ticket: str, skills: str, provider: list[str], ticket_usd: str, day_usd: str) -> list[str]:
    if skills not in SWITCH:
        raise Refused(f"ROLE_SKILLS is {skills!r}, not on or off")
    for name, value in (("ticket", ticket_usd), ("day", day_usd)):
        try:
            ok = float(value) > 0
        except ValueError:
            ok = False
        if not ok:
            raise Refused(f"the {name} budget {value!r} is not a positive number of USD")
    return [
        "request",
        f"TICKET={ticket}",
        "PROFILE=l1",
        f"ROLE_SKILLS={skills}",
        *provider,
        f"SPEND_BUDGET_TICKET_USD={ticket_usd}",
        f"SPEND_BUDGET_DAY_USD={day_usd}",
    ]


def ticket_document(state_file: Path, ticket: str) -> dict:
    if not state_file.is_file():
        return {}
    with sqlite3.connect(state_file) as db:
        row = db.execute(
            "select body from documents where collection = 'tickets' and id = ?", (ticket,)
        ).fetchone()
    return json.loads(row[0]) if row else {}


def ticket_row(base: str, ticket: str, doc: dict, run_dir: Path, note: str = "") -> dict:
    """What the tower recorded for one ticket: never more than it recorded."""
    spend = doc.get("spend") or []
    dev = [e for e in spend if e.get("role") == "dev-worker"]
    stop_file = run_dir / "stop"
    stop = stop_file.read_text(encoding="utf-8").strip() if stop_file.is_file() else None
    costs = [e.get("cost_usd") for e in spend]
    merge = (doc.get("merge") or {}).get("sha") or None
    return {
        "ticket": ticket,
        "base": base,
        "state": doc.get("state") or "none",
        "merged": bool(merge) or doc.get("state") in MERGED_STATES,
        "merge": merge,
        "attempt": doc.get("attempt"),
        "stop": stop or note or None,
        "dev_worker_tokens": {
            "input": sum((e.get("tokens") or {}).get("input", 0) for e in dev),
            "output": sum((e.get("tokens") or {}).get("output", 0) for e in dev),
        },
        "ledger_usd": round(sum(c for c in costs if c is not None), 6),
        "cost_unknown": any(c is None for c in costs),
    }


class Tower:
    """./go in the checkout, everything it prints into leg.log."""

    def __init__(self, log_path: Path):
        self.log = log_path.open("a", encoding="utf-8")
        self.out = ""

    def go(self, *args: str, timeout: int | None = None) -> tuple[int, str]:
        """The exit code and the last line of stdout; the whole stdout is in self.out."""
        self.log.write(f"\n$ ./go {' '.join(args)}\n")
        self.log.flush()
        # Its own process group: a ticket out of time takes make and the
        # harness with it, not only ./go.
        proc = subprocess.Popen(
            ["./go", *args], cwd=ROOT, stdout=subprocess.PIPE, stderr=self.log, text=True, start_new_session=True
        )
        try:
            out, _ = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGTERM)
            out, _ = proc.communicate()
            self.log.write((out or "") + f"\n[timeout after {timeout}s]\n")
            self.out = out or ""
            return 124, ""
        self.log.write(out)
        self.log.flush()
        self.out = out
        lines = out.strip().splitlines()
        return proc.returncode, lines[-1] if lines else ""

    def attach(self, repo: Path) -> None:
        """detach, attach, then two `GO: attached` in a row: a re-attach can
        see a stale .attached/ for a few seconds (M24 phase D, finding 4)."""
        self.go("detach")
        rc, line = self.go("attach", str(repo))
        if rc != 0:
            raise Refused(f"attach failed: {line}")
        good = 0
        for _ in range(10):
            _, line = self.go("attached")
            good = good + 1 if line.startswith("GO: attached") else 0
            if good >= 2:
                return
            time.sleep(3)
        raise Refused(f"the attached repository did not settle: {line}")


def run_leg(ns: argparse.Namespace, manifest: dict) -> dict:
    repo = ns.work / "tenacity"
    if not (repo / ".git").exists():
        raise Refused(f"{repo} is not prepared: run prepare first")
    provider = provider_args(ns.provider)
    ns.out.mkdir(parents=True, exist_ok=True)
    runs = ns.out / "runs"
    runs.mkdir(exist_ok=True)
    tower = Tower(ns.out / "leg.log")
    state_file = ROOT / ".crew/state.sqlite"
    rows = []
    started = time.time()
    current = None
    for base, ticket in tickets(manifest):
        if base != current:
            _git(repo, "checkout", "-q", "-B", "main", f"m24-{base}", log=tower.log)
            tower.attach(repo)
            current = base
        rc, line = tower.go(*request_args(ticket, ns.skills, provider, ns.ticket_usd, ns.day_usd), timeout=TICKET_TIMEOUT_S)
        run_dir = ROOT / ".crew" / ticket / "out"
        keep = runs / ticket
        keep.mkdir(exist_ok=True)
        for name in RUN_FILES:
            if (run_dir / name).is_file():
                shutil.copy2(run_dir / name, keep / name)
        doc = ticket_document(state_file, ticket)
        (keep / "ticket.json").write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        row = ticket_row(base, ticket, doc, run_dir, note="timeout" if rc == 124 else "")
        row["exit"] = rc
        rows.append(row)
        if row["merged"]:
            # The merge comes home and the next ticket starts from it, as in M24.
            _git(repo, "fetch", "-q", CODE_HOST_REPO, "main", log=tower.log)
            _git(repo, "merge", "-q", "--ff-only", "FETCH_HEAD", log=tower.log)
            tower.attach(repo)
    tower.go("spend")
    (ns.out / "spend.txt").write_text(tower.out, encoding="utf-8")
    return {
        "schema": SCHEMA,
        "skills": ns.skills,
        "provider": ns.provider,
        "pair": provider,
        "profile": "l1",
        "bases": {b["name"]: b["tree"] for b in manifest["bases"]},
        "budgets_usd": {"ticket": ns.ticket_usd, "day": ns.day_usd},
        "wall_s": round(time.time() - started),
        "commit": os.environ.get("GITHUB_SHA", ""),
        "run": os.environ.get("GITHUB_RUN_ID", ""),
        "rows": rows,
    }


# --- the comparison ---------------------------------------------------------


def totals(leg: dict) -> dict:
    rows = leg["rows"]
    return {
        "merged": sum(1 for r in rows if r["merged"]),
        "tickets": len(rows),
        "token_budget": sum(1 for r in rows if r.get("stop") == "TOKEN_BUDGET"),
        "ledger_usd": round(sum(r["ledger_usd"] for r in rows), 2),
        "cost_unknown": any(r.get("cost_unknown") for r in rows),
        "dev_worker_input": sum(r["dev_worker_tokens"]["input"] for r in rows),
    }


def leg_flaw(leg: object) -> str:
    if not isinstance(leg, dict) or leg.get("schema") != SCHEMA:
        return f"not a {SCHEMA} document"
    if leg.get("skills") not in SWITCH:
        return "skills is neither on nor off"
    rows = leg.get("rows")
    if not isinstance(rows, list) or not rows:
        return "no ticket ran"
    return ""


def compare(legs: dict[str, dict]) -> tuple[int, str, dict]:
    for skills in SWITCH:
        if skills not in legs:
            return 1, f"NO-GO: m24-skills — the {skills} leg left no leg.json", {}
        flaw = leg_flaw(legs[skills])
        if flaw:
            return 1, f"NO-GO: m24-skills — the {skills} leg: {flaw}", {}
    off, on = legs["off"], legs["on"]
    if [r["ticket"] for r in off["rows"]] != [r["ticket"] for r in on["rows"]]:
        return 1, "NO-GO: m24-skills — the two legs did not run the same tickets", {}
    if off.get("pair") != on.get("pair") or off.get("bases") != on.get("bases"):
        return 1, "NO-GO: m24-skills — the two legs did not run the same pair or bases", {}
    t = {s: totals(legs[s]) for s in SWITCH}

    def side(s: str) -> str:
        x = t[s]
        usd = f"${x['ledger_usd']:.2f}" + ("+unknown" if x["cost_unknown"] else "")
        return f"{s} {x['merged']}/{x['tickets']} merged, {x['token_budget']} at TOKEN_BUDGET, {usd} ledger"

    doc = {
        "schema": SCHEMA + "-comparison",
        "pair": off.get("pair"),
        "totals": t,
        "per_ticket": [
            {"ticket": a["ticket"], "off": {k: a[k] for k in ("merged", "stop", "ledger_usd")},
             "on": {k: b[k] for k in ("merged", "stop", "ledger_usd")}}
            for a, b in zip(off["rows"], on["rows"])
        ],
    }
    return 0, f"GO: m24-skills — {side('off')}; {side('on')}", doc


# --- the command line -------------------------------------------------------


def cmd_prepare(ns: argparse.Namespace) -> int:
    try:
        manifest = load_manifest()
        repo = prepare(ns.work, manifest, ns.upstream or manifest["upstream"])
    except Refused as why:
        print(f"NO-GO: m24-prepare — {why}")
        return 1
    print(f"GO: m24-prepare — {repo.name} at {len(manifest['bases'])} bases, trees as the manifest says")
    return 0


def cmd_leg(ns: argparse.Namespace) -> int:
    if os.environ.get("GITHUB_ACTIONS") != "true":
        print("NO-GO: m24-leg — it spends the owner's key and runs third-party code: GitHub runners only")
        return 1
    try:
        manifest = load_manifest()
        leg = run_leg(ns, manifest)
    except Refused as why:
        print(f"NO-GO: m24-leg — ROLE_SKILLS={ns.skills}: {why}")
        return 1
    (ns.out / "leg.json").write_text(json.dumps(leg, indent=2) + "\n", encoding="utf-8")
    x = totals(leg)
    print(f"GO: m24-leg — ROLE_SKILLS={ns.skills}: {x['merged']}/{x['tickets']} merged, {x['token_budget']} at TOKEN_BUDGET")
    return 0


def cmd_compare(ns: argparse.Namespace) -> int:
    legs: dict[str, dict] = {}
    for path in sorted(ns.legs.glob("*/leg.json")):
        try:
            leg = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if isinstance(leg, dict) and leg.get("skills") in SWITCH:
            legs[leg["skills"]] = leg
    rc, line, doc = compare(legs)
    ns.out.mkdir(parents=True, exist_ok=True)
    if doc:
        doc["line"] = line
        (ns.out / "comparison.json").write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    (ns.out / "comparison.txt").write_text(line + "\n", encoding="utf-8")
    print(line)
    return rc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="m24_skills.py")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--upstream", default="")
    p = sub.add_parser("leg")
    p.add_argument("--skills", choices=SWITCH, required=True)
    p.add_argument("--provider", required=True)
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--ticket-usd", default=TICKET_USD)
    p.add_argument("--day-usd", default=DAY_USD)
    p = sub.add_parser("compare")
    p.add_argument("--legs", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    ns = parser.parse_args(argv)
    return {"prepare": cmd_prepare, "leg": cmd_leg, "compare": cmd_compare}[ns.cmd](ns)


if __name__ == "__main__":
    sys.exit(main())
