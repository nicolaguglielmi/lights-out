# SPDX-License-Identifier: Apache-2.0
"""The real-repository corpus (docs/adr/0142): how far the wrapper gets on
repositories we did not write. Run by .github/workflows/real-repos.yml.

  real_repos.py matrix                        the list, as a job matrix
  real_repos.py measure NAME --work D --out D one repository, or `control`:
                                              row.json and run.log in --out
  real_repos.py board --rows D --out D        merge D/row-*/row.json, render the
                                              page, compare with the committed board
  real_repos.py render BOARD.json             the page of a board, on stdout

`measure` runs third-party code in containers and removes every container of
the engine when init runs out of time: it refuses to start outside a GitHub
runner. What the repositories print goes to run.log, never to stdout, where
it could carry workflow commands. Standard library only.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import tomllib
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIST = ROOT / ".github/real-repos.json"
BOARD = ROOT / "docs/scoreboard/real-repos.json"

SCHEMA = "lights-out/real-repos/1"
CONTROL = "workloads/plain"
STAGES = ("init", "up", "smoke", "bad-commit", "rollback")
INIT_RESULTS = ("passed", "no-baseline", "stopped", "over-budget")
OUTCOMES = ("rolled-back", "stopped", "over-budget")
FIRST_SUITE = ("proposed", "merged")
# The owner's decision, 2026-12-10 (docs/adr/0142 §9).
INIT_BUDGET = 1800
PLANE_BUDGET = 1800
LINE_MAX = 300
SCOPE = (
    "How far lights-out gets on repositories its authors did not write, with no edit to its draft or to them. "
    "It measures lights-out's coverage, not the quality of these projects."
)
# caddy 2.11.4, the multi-arch index.
CADDY = "docker.io/library/caddy@sha256:0c994536bddb66445885237f1a5dcc1916bccea922661c76b4e9fc24061f9b52"
APP_STAGE = "lights-out-app"

# The closed list of §3: a failed command whose stderr matches one of these
# measured the infrastructure, not lights-out.
INFRASTRUCTURE = {
    "registry rate limit": r"toomanyrequests|You have reached your (?:unauthenticated )?pull rate limit",
    "registry 5xx": r"(?:unexpected HTTP status|unexpected status(?: code)?)[^\n]{0,200}?\b50[0234]\b",
    "name resolution": r"Temporary failure in name resolution|dial tcp: lookup [^\n]*(?:no such host|i/o timeout|server misbehaving)",
    "disk full": r"[Nn]o space left on device",
}
# The prefixes lights-out's own stderr lines carry; an adapter's script names itself
# (publish-zot, deploy-envoy-canary).
REASON = re.compile(
    r"(?:(?:NO-GO|ready|smoke|lights-out|toolchain|init|mutation-baseline|attach"
    r"|[a-z-]+-(?:zot|envoy-canary|gitea|flagd)): |\[launchpad\] )"
)


class Unmeasured(Exception):
    """Infrastructure, not lights-out: no row (§3)."""


# --- the list -------------------------------------------------------------


def load_list(path: Path = LIST) -> list[dict]:
    return json.loads(path.read_text(encoding="utf-8"))["repositories"]


def slug(repository: str) -> str:
    return repository.replace("/", "_")


# --- the bad commit (§4) --------------------------------------------------


def build_of(compose: str) -> tuple[str, str]:
    """The Dockerfile and the target the drafted compose.yaml builds for backend."""
    service = re.search(r"^  backend:\n((?:    .*\n|\n)+)", compose + "\n", re.M)
    if not service:
        raise ValueError("the draft's compose.yaml has no backend service")

    def key(name: str) -> str:
        m = re.search(rf"^      {name}: *(.+?) *$", service.group(1), re.M)
        return m.group(1).strip("\"'") if m else ""

    return key("dockerfile") or "Dockerfile", key("target")


def _from_lines(lines: list[str]) -> list[int]:
    """The FROM instructions: not one inside a continued line or a heredoc."""
    found, continued, until = [], False, ""
    for i, line in enumerate(lines):
        if until:
            if line.strip() == until:
                until = ""
            continue
        if re.match(r"\s*#", line) or (continued and not line.strip()):
            continue
        if not continued and re.match(r"\s*FROM\s", line, re.I):
            found.append(i)
        here = re.search(r"<<-?\s*[\"']?([A-Za-z_]\w*)[\"']?", line)
        if here and re.match(r"\s*(?:RUN|COPY|ADD)\s", line, re.I):
            until = here.group(1)
        continued = line.rstrip().endswith("\\")
    return found


def break_dockerfile(text: str, port: int, target: str = "") -> str:
    """The same Dockerfile with the built stage renamed, and a stage with its
    old name on top of it that answers 500 on the contract's port."""
    lines = text.splitlines()
    froms = _from_lines(lines)
    if not froms:
        raise ValueError("the Dockerfile has no FROM")
    named = re.compile(r"^(\s*FROM\s+.+?)(?:\s+AS\s+(\S+))?\s*$", re.I)
    stages = []
    for i in froms:
        m = named.match(lines[i])
        if not m or lines[i].rstrip().endswith("\\"):
            raise ValueError(f"cannot read the FROM on line {i + 1}")
        stages.append((i, m.group(1), m.group(2) or ""))
    n = len(stages) - 1
    if target:
        names = [s[2].lower() for s in stages]
        if target.lower() not in names:
            raise ValueError(f"the Dockerfile has no stage {target}")
        n = names.index(target.lower())
    at, base, name = stages[n]
    end = stages[n + 1][0] if n + 1 < len(stages) else len(lines)
    entry = json.dumps(
        ["/lights-out-fault", "respond", "--listen", f":{port}", "--status", "500", "--body", "fault"]
    )
    fault = [
        "",
        f"FROM {APP_STAGE}" + (f" AS {name}" if name else ""),
        f"COPY --from={CADDY} /usr/bin/caddy /lights-out-fault",
        f"ENTRYPOINT {entry}",
        "CMD []",
        "",
    ]
    out = lines[:at] + [f"{base} AS {APP_STAGE}"] + lines[at + 1 : end] + fault + lines[end:]
    return "\n".join(out).rstrip("\n") + "\n"


def contract_port(workload_env: str) -> int:
    """WORKLOAD_PORT, else the probe's port, else the contract's default."""
    m = re.search(r"^WORKLOAD_PORT=(\d+)\s*$", workload_env, re.M) or re.search(
        r"^WORKLOAD_HEALTH_PROBE=(?:tcp|http):(\d+)", workload_env, re.M
    )
    return int(m.group(1)) if m else 8000


# --- reading a command's answer (§3) --------------------------------------


def clean(line: str) -> str:
    line = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", line)
    line = re.sub(r"[\x00-\x1f\x7f-\x9f]+", " ", line)
    line = re.sub(r"/(?:home|Users)/[^/\s]+", "~", line)
    line = " ".join(line.split())
    return line if len(line) <= LINE_MAX else line[: LINE_MAX - 1] + "…"


def reason(rc: int, out: str, err: str) -> str:
    """lights-out's own words: the stdout NO-GO line, else its last stderr line."""
    for line in reversed(out.splitlines()):
        if line.startswith("NO-GO: "):
            return clean(line)
    for line in reversed(err.splitlines()):
        if REASON.match(line):
            return clean(line)
    return f"exit {rc}, and no line of lights-out's own"


def no_baseline(draft: Path) -> bool:
    """True when the draft's MUTATION_BASELINE is empty."""
    try:
        text_ = (draft / "workload.env").read_text(encoding="utf-8")
    except OSError:
        return False
    return re.search(r"^MUTATION_BASELINE=\s*$", text_, re.M) is not None


def baseline_reason(out: str) -> str:
    """The reason init's GO line gives for having no baseline."""
    for line in reversed(out.splitlines()):
        m = re.search(r"no mutation baseline: (.*?); the mutation gate refuses", line)
        if m:
            return clean(m.group(1))
    return "no mutation baseline, and init's line gave no reason"


def infrastructure(err: str) -> str:
    """The name of the outage this stderr shows, or ''."""
    return next((name for name, rx in INFRASTRUCTURE.items() if re.search(rx, err)), "")


# --- one repository -------------------------------------------------------


class Answer:
    def __init__(self, rc: int, out: str, err: str, seconds: float, timed_out: bool = False):
        self.rc, self.out, self.err, self.seconds, self.timed_out = rc, out, err, seconds, timed_out


class Host:
    """What `measure` does to the machine; a test replaces it."""

    def __init__(self, log: Path):
        self.log = log
        drop = ("GITHUB_TOKEN", "GH_TOKEN")
        self.env = {k: v for k, v in os.environ.items() if k not in drop and not k.startswith("ACTIONS_")}
        self.env["NO_COLOR"] = "1"

    def run(self, argv: list[str], cwd: Path, timeout: float) -> Answer:
        started = time.monotonic()
        tmp_out, tmp_err = self.log.with_suffix(".out"), self.log.with_suffix(".err")
        timed_out = False
        with tmp_out.open("wb") as out, tmp_err.open("wb") as err:
            proc = subprocess.Popen(
                argv, cwd=cwd, env=self.env, stdin=subprocess.DEVNULL, stdout=out, stderr=err, start_new_session=True
            )
            try:
                proc.wait(timeout=max(timeout, 0))
            except subprocess.TimeoutExpired:
                timed_out = True
                for sig in (signal.SIGTERM, signal.SIGKILL):
                    try:
                        os.killpg(proc.pid, sig)
                        proc.wait(timeout=20)
                        break
                    except (subprocess.TimeoutExpired, ProcessLookupError):
                        continue
                proc.wait()
        seconds = time.monotonic() - started
        texts = [p.read_text(encoding="utf-8", errors="replace") for p in (tmp_out, tmp_err)]
        tmp_out.unlink()
        tmp_err.unlink()
        with self.log.open("a", encoding="utf-8") as log:
            log.write(f"$ {' '.join(argv)}\n{texts[0]}--- stderr\n{texts[1]}")
            log.write(f"--- exit {proc.returncode}, {seconds:.0f}s{', out of time' if timed_out else ''}\n\n")
        return Answer(proc.returncode, texts[0], texts[1], seconds, timed_out)

    def remove_containers(self, tries: int = 30) -> None:
        """Until none is left: a --rm container that is already stopping makes
        podman rm fail, and is gone a moment later."""
        for _ in range(tries):
            ids = subprocess.run(["podman", "ps", "-aq"], capture_output=True, text=True, check=True).stdout.split()
            if not ids:
                return
            subprocess.run(["podman", "rm", "-f", "-t", "0", *ids], capture_output=True, check=False)
            time.sleep(1)
        raise Unmeasured("init's containers could not be removed")

    def canary_weight(self) -> int:
        with urllib.request.urlopen("http://localhost:9901/runtime", timeout=5) as answer:  # nosec B310 - fixed local URL
            entries = json.load(answer).get("entries", {})
        return int(entries.get("weights.canary", {}).get("final_value") or 0)


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def commit_all(repo: Path, path: str, message: str, force: bool = False) -> None:
    git(repo, "add", *(["-f"] if force else []), path)
    git(repo, "commit", "-q", "--no-verify", "-m", message)


def prepare(entry: dict | None, work: Path) -> Path:
    """The local copy: the pinned commit on main, and no remote (§5)."""
    work.mkdir(parents=True, exist_ok=True)
    if entry is None:
        repo = work / "plain"
        shutil.copytree(ROOT / CONTROL, repo, ignore=shutil.ignore_patterns(".lights-out", "__pycache__"))
        subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    else:
        repo = work / entry["repository"].split("/")[1]
        url = f"https://github.com/{entry['repository']}.git"
        subprocess.run(["git", "clone", "-q", url, str(repo)], check=True)
        git(repo, "checkout", "-q", "-B", "main", entry["commit"])
        git(repo, "remote", "remove", "origin")
    git(repo, "config", "user.name", "real-repos")
    git(repo, "config", "user.email", "real-repos@lights-out.invalid")
    if entry is None:
        commit_all(repo, "-A", "your code")
    return repo


def find_draft(state: Path) -> Path | None:
    """The draft init handed over, else the one it wrote before it ran out of
    time; only with the plane half (§2)."""
    for d in (state / ".lights-out", state / "platform/.gates-attached/.lights-out"):
        if (d / "workload.env").is_file() and (d / "compose.yaml").is_file():
            return d
    return None


def first_suite_ticket(tickets: Path) -> str | None:
    """The `.lights-out/tickets/<id>.md` of the first-suite ticket in TICKETS,
    the one with ADR 0154 §1's `## First suite` section, or None."""
    for path in sorted(tickets.glob("[0-9][0-9][0-9][0-9].md")):
        try:
            if "## First suite" in path.read_text(encoding="utf-8").splitlines():
                return f".lights-out/tickets/{path.name}"
        except OSError:
            continue
    return None


def first_suite(row: dict, committed: str | None, state: Path) -> dict | None:
    """The row's first suite (ADR 0154 §8): `merged` when the pinned commit
    carries a first-suite ticket and init measured a baseline, which may be
    that suite's; `proposed` when one waits, in the commit or in what init
    wrote on this run; None otherwise."""
    if committed and row["init"]["result"] == "passed":
        return {"status": "merged", "ticket": committed}
    drafted = next((t for t in (first_suite_ticket(state / d / "tickets") for d in (
        ".lights-out", "platform/.gates-attached/.lights-out")) if t), None)
    ticket = committed or drafted
    return {"status": "proposed", "ticket": ticket} if ticket else None


def measure(entry: dict | None, repo: Path, state: Path, host) -> dict:
    """Run the five stages; the row, or Unmeasured."""
    row = dict(entry or {"repository": CONTROL, "commit": "", "licence": "Apache-2.0", "stack": "python"})
    row.update(init={"result": "passed", "line": ""}, outcome="rolled-back", stage=None, line="", port=None, seconds={},
               first_suite=None)
    committed = first_suite_ticket(repo / ".lights-out/tickets")
    left = float(PLANE_BUDGET)

    def spent(stage: str, answer: Answer) -> None:
        row["seconds"][stage] = row["seconds"].get(stage, 0) + round(answer.seconds)

    def judge(answer: Answer) -> None:
        if answer.rc != 0 and not answer.timed_out:
            outage = infrastructure(answer.err)
            if outage:
                raise Unmeasured(outage)

    def stop(stage: str, line: str, outcome: str = "stopped") -> dict:
        row.update(outcome=outcome, stage=stage, line=line)
        return row

    def plane(stage: str, *argv: str) -> Answer:
        nonlocal left
        answer = host.run(["lights-out", *argv], repo, left)
        left -= answer.seconds
        spent(stage, answer)
        return answer

    out_of_time = f"stopped after {PLANE_BUDGET} s, the budget of the stages after init"

    answer = host.run(["lights-out", "init", "--engine"], repo, INIT_BUDGET)
    spent("init", answer)
    judge(answer)
    if answer.timed_out:
        row["init"] = {"result": "over-budget", "line": f"stopped after {INIT_BUDGET} s, its budget"}
        host.remove_containers()
    elif answer.rc != 0:
        row["init"] = {"result": "stopped", "line": reason(answer.rc, answer.out, answer.err)}
    draft = find_draft(state)
    if answer.rc == 0 and draft is not None and no_baseline(draft):
        # init exits 0 with MUTATION_BASELINE empty (ADR 0143 §1, §10): not a
        # passed init, and an outage can hide behind its exit 0.
        outage = infrastructure(answer.err)
        if outage:
            raise Unmeasured(outage)
        row["init"] = {"result": "no-baseline", "line": baseline_reason(answer.out)}
    row["first_suite"] = first_suite(row, committed, state)
    if draft is None:
        if row["init"]["result"] == "passed":
            return stop("up", "init passed and drafted no plane half")
        return stop("init", row["init"]["line"], row["init"]["result"])
    shutil.copytree(draft, repo / ".lights-out", dirs_exist_ok=True)
    port = contract_port((draft / "workload.env").read_text(encoding="utf-8"))
    row["port"] = port
    dockerfile, target = build_of((draft / "compose.yaml").read_text(encoding="utf-8"))
    # init's line says `git add -f` when the repository ignores .lights-out
    # (a ".*" in its .gitignore, as go-httpbin has; ADR 0143 §5).
    commit_all(repo, ".lights-out", "add lights-out contract", force=True)

    for stage in ("up", "smoke"):
        answer = plane(stage, stage)
        if answer.timed_out:
            return stop(stage, out_of_time, "over-budget")
        judge(answer)
        if answer.rc != 0:
            return stop(stage, reason(answer.rc, answer.out, answer.err))

    path = repo / dockerfile
    path.write_text(break_dockerfile(path.read_text(encoding="utf-8"), port, target), encoding="utf-8")
    commit_all(repo, dockerfile, "a change that answers 500")
    answer = plane("bad-commit", "release")
    if answer.timed_out:
        return stop("bad-commit", out_of_time, "over-budget")
    verdicts = stage_verdicts(state / "crew/release.json")
    if 5 not in verdicts:
        judge(answer)
        return stop("bad-commit", reason(answer.rc, answer.out, answer.err))

    lines = answer.out.splitlines()
    said = clean(" / ".join(lines)) or f"nothing, exit {answer.rc}"
    last = list(verdicts.values())[-1]
    if not (
        answer.rc == 1
        and len(lines) == 1
        and lines[0].startswith("NO-GO: launchpad — ")
        and "error_rate" in lines[0]
        and lines[0].endswith("rolled back")
    ):
        return stop("rollback", clean(f"release answered: {said}"))
    if not last.startswith("NO-GO: slo — error_rate "):
        return stop("rollback", clean(f"the release record's last verdict is: {last}"))
    weight = host.canary_weight()
    if weight != 0:
        return stop("rollback", f"the proxy still sends {weight}% to the canary")
    answer = plane("rollback", "smoke")
    if answer.timed_out:
        return stop("rollback", out_of_time, "over-budget")
    if answer.rc != 0:
        return stop("rollback", reason(answer.rc, answer.out, answer.err))
    return row


def stage_verdicts(record: Path) -> dict[int, str]:
    try:
        stages = json.loads(record.read_text(encoding="utf-8")).get("stages") or []
    except (OSError, ValueError):
        return {}
    return {s["pct"]: s.get("verdict") or "" for s in stages if s.get("verdict")}


# --- the board (§7, §8) ---------------------------------------------------


def row_flaw(row: object, entry: dict) -> str:
    """Why this is not a row of `entry`, or ''. A row comes from a job that
    ran third-party code: every field is checked."""
    if not isinstance(row, dict):
        return "not an object"
    want = {"repository", "commit", "licence", "stack", "init", "outcome", "stage", "line", "port", "seconds"}
    # A row measured before ADR 0154 has no first_suite.
    if set(row) - {"first_suite"} != want:
        return f"fields {sorted((set(row) - {'first_suite'}) ^ want)} are missing or unknown"
    for k in ("repository", "commit", "licence", "stack"):
        if row[k] != entry[k]:
            return f"{k} is not the list's"
    init = row["init"]
    if not isinstance(init, dict) or set(init) != {"result", "line"} or init["result"] not in INIT_RESULTS:
        return "init is malformed"
    first = row.get("first_suite")
    if first is not None and (
        not isinstance(first, dict)
        or set(first) != {"status", "ticket"}
        or first["status"] not in FIRST_SUITE
        or not isinstance(first["ticket"], str)
        or re.fullmatch(r"\.lights-out/tickets/[0-9]{4}\.md", first["ticket"]) is None
    ):
        return "first_suite is malformed"
    if first is not None and first["status"] == "merged" and init["result"] != "passed":
        return "first_suite is merged, and init did not pass"
    if row["outcome"] not in OUTCOMES:
        return "outcome is unknown"
    if (row["outcome"] == "rolled-back") != (row["stage"] is None):
        return "outcome and stage disagree"
    if row["stage"] is not None and row["stage"] not in STAGES:
        return "stage is unknown"
    if row["stage"] == "init" and init["result"] != row["outcome"]:
        return "init and outcome disagree"
    for line in (row["line"], init["line"]):
        if not isinstance(line, str) or clean(line) != line:
            return "a reason is not one clean line"
    port = row["port"]
    if port is not None and (type(port) is not int or not 0 < port < 65536):
        return "port is malformed"
    seconds = row["seconds"]
    if not isinstance(seconds, dict) or any(k not in STAGES or type(v) is not int or v < 0 for k, v in seconds.items()):
        return "seconds is malformed"
    return ""


def passed_all(row: dict) -> bool:
    return row["outcome"] == "rolled-back" and row["init"]["result"] == "passed"


def own_baseline(row: dict) -> bool:
    """An init that passed on the repository's own suite: never one whose
    baseline may be a first suite lights-out proposed (ADR 0154 §8)."""
    return row["init"]["result"] == "passed" and (row.get("first_suite") or {}).get("status") != "merged"


def regressions(rows: list[dict], committed: dict | None) -> list[str]:
    old = {(r["repository"], r["commit"]): r for r in (committed or {}).get("rows", [])}
    found = []
    for row in rows:
        was = old.get((row["repository"], row["commit"]))
        if was is None:
            continue

        def at(r: dict) -> int:
            return len(STAGES) if r["stage"] is None else STAGES.index(r["stage"])

        if row["outcome"] == "stopped" and at(row) < at(was):
            found.append(f"{row['repository']} stops at {row['stage']}, was {was['stage'] or 'rolled back'}")
        elif row["init"]["result"] == "stopped" and was["init"]["result"] == "passed":
            found.append(f"{row['repository']} fails init, which had passed")
    return found


def text(s: str) -> str:
    """Third-party text in a Markdown cell: no markup, link or citation."""
    return re.sub(r"[|*_\[\]`~#\\@]|:(?=//)", lambda m: f"&#{ord(m.group())};", html.escape(s, quote=False))


def render(board: dict) -> str:
    rows = board["rows"]
    back = [r for r in rows if r["outcome"] == "rolled-back"]
    clean_path = sum(passed_all(r) and own_baseline(r) for r in rows)
    lo = board["lights_out"]
    out = [
        "# Real repositories: where lights-out stops",
        "",
        "<!-- Rendered by .github/real_repos.py from real-repos.json; do not edit. -->",
        "",
        f"**{len(back)} of {len(rows)} reached the automatic rollback of a bad canary; "
        f"{clean_path} of them after an init that passed.**",
        "",
        board["scope"],
        "",
        f"Measured {board['measured_at']} with lights-out {lo['version']} "
        f"({'built from' if lo['source'] == 'build' else 'published,'} commit {lo['commit'][:12]}), "
        f"in [this run]({board['run']}).",
        "",
        "| Repository | Stack | Init | After init | First suite | Port drafted | Minutes |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        init = {"passed": "passed", "no-baseline": "**no baseline**", "stopped": "**failed**",
                "over-budget": "**out of time**"}[r["init"]["result"]]
        if r["init"]["line"]:
            init += f": {text(r['init']['line'])}"
        if r["outcome"] == "rolled-back":
            after = "rolled back"
        elif r["stage"] == "init":
            after = "not run: no draft to go on with"
        else:
            how = "stopped" if r["outcome"] == "stopped" else "out of time"
            after = f"**{how} at {r['stage']}**: {text(r['line'])}"
        url = f"https://github.com/{r['repository']}"
        first = r.get("first_suite")
        suite = f"{first['status']}: {text(first['ticket'])}" if first else ""
        out.append(
            f"| [{text(r['repository'])}]({url}/tree/{r['commit']}) | {r['stack']} | {init} | {after} "
            f"| {suite} | {r['port'] or ''} | {sum(r['seconds'].values()) / 60:.1f} |"
        )
    out += [
        "",
        "## How to read it",
        "",
        "- The stages are init, up, smoke, bad-commit and rollback. The commands are the ones in the user's guide, "
        "with two differences: init always runs with --engine, and the local copy has no remote.",
        "- **Init failed, and the run went on:** init also measures a mutation baseline, and fails when it cannot. "
        "When it left a draft, the run commits that draft unedited and goes on. No guide tells a user to do this; "
        "it is here to measure the later stages.",
        "- **No baseline:** init drafted the contract but could not measure a mutation baseline, so the mutation "
        "gate refuses every change under its scope until one is measured (ADR 0143). It is not counted as an init "
        "that passed.",
        "- **First suite:** when the suite runs no test, init proposes a first suite as a ticket in the draft "
        "(ADR 0154). *proposed* names that ticket; no run here opens it. *merged* means the repository carries a "
        "first-suite ticket and init measured a baseline: that baseline may be the suite lights-out proposed, so the "
        "row is not counted as an init that passed. An empty cell: nothing was proposed, or the row was measured "
        "before ADR 0154.",
        "- **The bad commit** is the same for every repository: a last stage on the repository's own Dockerfile that "
        "answers 500. It proves that a changed commit is built, signed, deployed and rolled back. It does not prove "
        "that a bug in the application's own code is caught.",
        "- **Not measured:** a healthy release, so a false rollback would not show here.",
        f"- **Out of time:** {INIT_BUDGET // 60} minutes for init, {PLANE_BUDGET // 60} for everything after it.",
        f"- **The control**, {text(board['control']['repository'])}, passed all five stages in the same run.",
        "",
        "The decisions are [ADR 0142](../adr/0142-real-repository-corpus-and-coverage-scoreboard.md) and "
        "[ADR 0143](../adr/0143-real-repository-fixes.md). "
        "The run is weekly; this page changes when a person commits its result.",
    ]
    return "\n".join(out) + "\n"


def dump(board: dict) -> str:
    return json.dumps(board, indent=2, ensure_ascii=False) + "\n"


def read_row(path: Path, entry: dict) -> tuple[dict | None, str]:
    try:
        row = json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        return None, "not measured"
    except ValueError:
        return None, "its row is not JSON"
    flaw = row_flaw(row, entry)
    return (None, f"its row is refused: {flaw}") if flaw else (row, "")


def make_board(rows_dir: Path, out: Path, entries: list[dict], committed: dict | None, meta: dict) -> tuple[int, str]:
    """The exit code and the one line. The files are written only when every
    repository was measured and the control passed."""
    problems, rows = [], []
    for e in entries:
        row, why = read_row(rows_dir / f"row-{slug(e['repository'])}" / "row.json", e)
        if row is None:
            problems.append(f"{e['repository']}: {why}")
        else:
            rows.append(row)
    control_entry = {"repository": CONTROL, "commit": "", "licence": "Apache-2.0", "stack": "python"}
    control, why = read_row(rows_dir / "row-control/row.json", control_entry)
    if control is None:
        problems.append(f"control: {why}")
    elif not passed_all(control):
        at = control["stage"] or "init"
        problems.append(f"control: stopped at {at}, so the harness is broken")
    if not problems:
        board = {"schema": SCHEMA, "scope": SCOPE, **meta, "control": control, "rows": rows}
        out.mkdir(parents=True, exist_ok=True)
        (out / "real-repos.json").write_text(dump(board), encoding="utf-8")
        (out / "real-repos.md").write_text(render(board), encoding="utf-8")
        problems = regressions(rows, committed)
    if problems:
        return 1, f"NO-GO: real-repos — {'; '.join(problems)}"
    back = sum(r["outcome"] == "rolled-back" for r in rows)
    # docs/adr/0147 §4: a no-baseline is not an init that passed (ADR 0143 §10),
    # nor is a baseline a first suite may have given (ADR 0154 §8).
    clean = sum(own_baseline(r) for r in rows)
    return 0, (f"GO: real-repos — {len(rows)}/{len(entries)} measured, control rolled back, {back} rolled back, "
               f"{clean} inits passed")


def run_meta(env: dict[str, str]) -> dict:
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    return {
        "measured_at": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "run": f"{env['GITHUB_SERVER_URL']}/{env['GITHUB_REPOSITORY']}/actions/runs/{env['GITHUB_RUN_ID']}",
        "lights_out": {"version": version, "commit": env["GITHUB_SHA"], "source": "build"},
    }


# --- the command line -----------------------------------------------------


def cmd_measure(ns: argparse.Namespace) -> int:
    if os.environ.get("GITHUB_ACTIONS") != "true":
        print("NO-GO: measure — it runs third-party code and removes every container: GitHub runners only")
        return 1
    entry = None
    if ns.name != "control":
        entry = next((e for e in load_list() if e["repository"] == ns.name), None)
        if entry is None:
            print("NO-GO: measure — not a repository of .github/real-repos.json")
            return 1
    ns.out.mkdir(parents=True, exist_ok=True)
    try:
        repo = prepare(entry, ns.work)
        state = Path.home() / ".local/state/lights-out" / repo.name
        row = measure(entry, repo, state, Host(ns.out.resolve() / "run.log"))
    except Unmeasured as outage:
        print(f"NO-GO: measure — {ns.name} was not measured: {outage}")
        return 1
    (ns.out / "row.json").write_text(dump(row), encoding="utf-8")
    where = f" at {row['stage']}" if row["stage"] else ""
    print(f"GO: measure — {ns.name}: init {row['init']['result']}, {row['outcome']}{where}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="real_repos.py")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("matrix")
    p = sub.add_parser("measure")
    p.add_argument("name")
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("board")
    p.add_argument("--rows", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("render")
    p.add_argument("board", type=Path)
    ns = parser.parse_args(argv)
    if ns.cmd == "matrix":
        jobs = [{"name": e["repository"], "slug": slug(e["repository"])} for e in load_list()]
        print(json.dumps({"include": [*jobs, {"name": "control", "slug": "control"}]}))
        return 0
    if ns.cmd == "measure":
        return cmd_measure(ns)
    if ns.cmd == "render":
        sys.stdout.write(render(json.loads(ns.board.read_text(encoding="utf-8"))))
        return 0
    committed = json.loads(BOARD.read_text(encoding="utf-8")) if BOARD.is_file() else None
    rc, line = make_board(ns.rows, ns.out, load_list(), committed, run_meta(dict(os.environ)))
    print(line)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
