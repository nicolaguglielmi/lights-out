# SPDX-License-Identifier: Apache-2.0
"""The agent pull-request study (docs/adr/0153): what lights-out's
diff-judging gates say about merged pull requests written by coding agents.
Run by .github/workflows/agent-prs.yml.

  agent_prs.py select [--out F]               query GitHub once (gh, read-only) and
                                              write the pinned corpus
  agent_prs.py pin package|image              the lights-out that judges, from the corpus
  agent_prs.py matrix [--only IDS]            the corpus as a job matrix, plus the control
  agent_prs.py measure ID --work D --out D    one pull request, or `control`:
                                              row.json and run.log in --out
  agent_prs.py board --rows D --out D         merge D/row-*/row.json, render the page
  agent_prs.py render BOARD.json              the page of a board, on stdout

`measure` runs third-party code in containers: it refuses to start outside a
GitHub runner. What the repositories print goes to run.log, never to stdout.
The pieces real-repos already has (the host, the reasons, the draft, the
escaping) are imported from .github/real_repos.py (docs/adr/0142).
Standard library only.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import real_repos as rr  # noqa: E402  (the sibling driver, docs/adr/0142)

ROOT = Path(__file__).resolve().parents[1]
LIST = ROOT / ".github/agent-prs.json"
LIST_SCHEMA = "lights-out/agent-prs-list/1"
SCHEMA = "lights-out/agent-prs/1"
CONTROL = "workloads/plain"

# --- the corpus rule (docs/adr/0153 §1) -----------------------------------

# GitHub App accounts that open pull requests as a coding agent.
AGENTS = ("copilot-swe-agent", "devin-ai-integration", "google-labs-jules", "claude", "cursor")
# GitHub's primary language of the repository, per stack.
STACKS = {"python": ("Python",), "javascript": ("TypeScript", "JavaScript")}
PER_CELL = 4
MERGED = ("2026-11-01", "2026-12-15")
SLICE_DAYS = 7
MIN_STARS = 100
MAX_DISK_KB = 500_000
MAX_FILES = 100
LICENCES = ("MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "0BSD", "Unlicense", "Zlib")
# The root files init reads to draft the stack (core/stacks.py).
ROOT_FILES = {
    "python": (("uv.lock",), ("poetry.lock",), ("requirements.txt",)),
    "javascript": tuple(("package.json", lock) for lock in ("package-lock.json", "pnpm-lock.yaml", "yarn.lock", "bun.lock")),
}
TEST_FILE = {
    "python": re.compile(r"(?:^|/)(?:tests?/.*\.py|test_[^/]*\.py|[^/]*_test\.py|conftest\.py)$"),
    "javascript": re.compile(r"(?:^|/)(?:__tests__/|tests?/)[^/].*\.[cm]?[jt]sx?$|\.(?:test|spec)\.[cm]?[jt]sx?$"),
}
CODE_FILE = {"python": re.compile(r"\.py$"), "javascript": re.compile(r"(?<!\.d)\.[cm]?[jt]sx?$")}

# --- what is measured (§2) ------------------------------------------------

GATES = ("risk", "test", "test-proof", "test-weakening", "mutation")
COMMANDS = {"test-proof": ("test", "test-proof"), "test-integrity": ("test-weakening", "mutation")}
VERDICTS = ("GO", "NO-GO", "not-run")
WHY = ("init", "budget", "stopped-earlier", "could-not-judge")
INIT_RESULTS = ("passed", "no-baseline", "stopped", "over-budget")
# The owner's budgets for the same kind of run (docs/adr/0142 §9).
INIT_BUDGET = rr.INIT_BUDGET
GATES_BUDGET = rr.PLANE_BUDGET
# A gate's NO-GO that says it could not judge the change, not that the
# change fails it: a closed list (§3), each with a test.
CANNOT_JUDGE = (
    r"the toolchain itself failed",
    r"the toolchain preflight failed",
    r"the engine socket is not available",
    r"has no compose\.yaml",
    r"needs the engine socket",
    r"is empty \(docs/adr/",
    r"MUTATION_BASELINE",
    r"mutation run failed before scoring",
    r"WORKLOAD_MUTATION_SCOPE",
    r"is not inside a git repository",
    r"could not (?:list|read|take)",
    r"git worktree add on the base failed",
    r"the repository has no \.lights-out/workload\.env committed",
    r"core/risk\.py could not classify",
)
SCOPE = (
    "Our own study: what lights-out's gates would have said about merged pull requests whose author is a "
    "coding agent's GitHub account, replayed on pinned commits. It judges neither the authors nor the "
    "projects, and it makes no claim about any agent's quality in general."
)


def load_list(path: Path = LIST) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def pulls(path: Path = LIST) -> list[dict]:
    return load_list(path)["pulls"]


def pull_id(repository: str, number: int) -> str:
    return f"{rr.slug(repository)}_{number}"


# --- select: the one query (§1) -------------------------------------------


def is_test(stack: str, path: str) -> bool:
    return TEST_FILE[stack].search(path) is not None


def is_code(stack: str, path: str) -> bool:
    return CODE_FILE[stack].search(path) is not None and not is_test(stack, path)


def slices(start: str, end: str, days: int = SLICE_DAYS) -> list[tuple[str, str]]:
    """The merge window, newest slice first, so no query passes the
    search's 1000 results."""
    lo, hi = date.fromisoformat(start), date.fromisoformat(end)
    out = []
    while hi >= lo:
        frm = max(lo, hi - timedelta(days=days - 1))
        out.append((frm.isoformat(), hi.isoformat()))
        hi = frm - timedelta(days=1)
    return out


def repo_flaw(repo: dict) -> str:
    """Why a repository is out of the corpus, or ''."""
    if repo.get("isFork"):
        return "fork"
    if repo.get("isArchived"):
        return "archived"
    if ((repo.get("licenseInfo") or {}).get("spdxId") or "") not in LICENCES:
        return "licence"
    if (repo.get("stargazerCount") or 0) < MIN_STARS:
        return "stars"
    if (repo.get("diskUsage") or 0) > MAX_DISK_KB:
        return "size"
    return ""


def files_flaw(stack: str, total: int, paths: list[str]) -> str:
    if total > MAX_FILES or len(paths) < total:
        return "files"
    if not any(is_test(stack, p) for p in paths):
        return "no test"
    if not any(is_code(stack, p) for p in paths):
        return "no code"
    return ""


def root_flaw(stack: str, names: set[str]) -> str:
    return "" if any(set(group) <= names for group in ROOT_FILES[stack]) else "root files"


SEARCH = """query($q: String!, $cursor: String) {
  search(query: $q, type: ISSUE, first: 100, after: $cursor) {
    pageInfo { hasNextPage endCursor }
    nodes { ... on PullRequest {
      number url createdAt mergedAt baseRefOid headRefOid
      repository { nameWithOwner stargazerCount isFork isArchived diskUsage
                   licenseInfo { spdxId } primaryLanguage { name } } } }
  }
}"""
FILES = """query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) { pullRequest(number: $number) {
    files(first: 100) { totalCount nodes { path } } } }
}"""
ROOT_TREE = """query($owner: String!, $name: String!, $expr: String!) {
  repository(owner: $owner, name: $name) { object(expression: $expr) { ... on Tree { entries { name } } } }
}"""


class GitHub:
    """`gh api`, read-only: GraphQL queries and one REST compare."""

    def run(self, *args: str) -> str:
        done = subprocess.run(["gh", "api", *args], capture_output=True, text=True, check=False)
        if done.returncode != 0:
            raise RuntimeError(f"gh api {args[0]}: {done.stderr.strip()}")
        return done.stdout

    def graphql(self, query: str, **variables) -> dict:
        argv = ["graphql", "-f", f"query={query}"]
        for k, v in variables.items():
            if v is not None:
                argv += ["-F" if isinstance(v, int) else "-f", f"{k}={v}"]
        data = json.loads(self.run(*argv))
        if data.get("errors"):
            raise RuntimeError(f"GraphQL: {data['errors']}")
        return data["data"]

    def search(self, q: str):
        cursor = None
        while True:
            page = self.graphql(SEARCH, q=q, cursor=cursor)["search"]
            yield from (n for n in page["nodes"] if n)
            if not page["pageInfo"]["hasNextPage"]:
                return
            cursor = page["pageInfo"]["endCursor"]

    def files(self, repository: str, number: int) -> tuple[int, list[str]]:
        owner, name = repository.split("/")
        got = self.graphql(FILES, owner=owner, name=name, number=number)["repository"]["pullRequest"]["files"]
        return got["totalCount"], [n["path"] for n in got["nodes"]]

    def merge_base(self, repository: str, base: str, head: str) -> str:
        return json.loads(self.run(f"repos/{repository}/compare/{base}...{head}"))["merge_base_commit"]["sha"]

    def root(self, repository: str, sha: str) -> set[str]:
        owner, name = repository.split("/")
        obj = self.graphql(ROOT_TREE, owner=owner, name=name, expr=f"{sha}:")["repository"]["object"]
        return {e["name"] for e in (obj or {}).get("entries") or []}


def newest_first(streams):
    """The search streams of one slice merged by creation time, newest
    first, read lazily: the walk stops as soon as its cell is full."""
    heads = []
    for i, stream in enumerate(streams):
        first = next(stream, None)
        if first is not None:
            heads.append([first, i, stream])
    while heads:
        heads.sort(key=lambda h: (h[0]["createdAt"], h[0]["url"]), reverse=True)
        top = heads[0]
        yield top[0]
        following = next(top[2], None)
        if following is None:
            heads.pop(0)
        else:
            top[0] = following


def query(agent: str, language: str, frm: str, to: str) -> str:
    return (f"is:pr is:merged is:public author:app/{agent} language:{language.lower()} "
            f"merged:{frm}..{to} sort:created-desc")


def select(gh, today: str) -> dict:
    """The corpus: per agent and stack, the first PER_CELL pull requests the
    rule admits, newest merge slice first; at most one per repository."""
    used: set[str] = set()
    chosen, examined = [], {}
    for agent in AGENTS:
        for stack, languages in STACKS.items():
            cell = f"{agent}/{stack}"
            seen, rejected, got = 0, {}, []
            for frm, to in slices(*MERGED):
                if len(got) == PER_CELL:
                    break
                streams = [gh.search(query(agent, lang, frm, to)) for lang in languages]
                for node in newest_first(streams):
                    if len(got) == PER_CELL:
                        break
                    seen += 1
                    repo = node["repository"]
                    name = repo["nameWithOwner"]
                    language = (repo.get("primaryLanguage") or {}).get("name")
                    why = "repository already in the corpus" if name in used else repo_flaw(repo)
                    if not why and language not in languages:
                        why = "language"
                    total, paths, base = 0, [], ""
                    if not why:
                        total, paths = gh.files(name, node["number"])
                        why = files_flaw(stack, total, paths)
                    if not why:
                        base = gh.merge_base(name, node["baseRefOid"], node["headRefOid"])
                        why = root_flaw(stack, gh.root(name, base))
                    if why:
                        rejected[why] = rejected.get(why, 0) + 1
                        continue
                    used.add(name)
                    got.append({
                        "id": pull_id(name, node["number"]),
                        "repository": name,
                        "number": node["number"],
                        "url": node["url"],
                        "agent": agent,
                        "stack": stack,
                        "language": language,
                        "licence": repo["licenseInfo"]["spdxId"],
                        "stars": repo["stargazerCount"],
                        "merged_at": node["mergedAt"],
                        "base": base,
                        "head": node["headRefOid"],
                        "files": total,
                        "test_files": sum(is_test(stack, p) for p in paths),
                    })
            examined[cell] = {"seen": seen, "selected": len(got), "rejected": dict(sorted(rejected.items()))}
            print(f"select: {cell}: {examined[cell]}", file=sys.stderr, flush=True)
            chosen += got
    return {
        "schema": LIST_SCHEMA,
        "selected_at": today,
        "judged_by": {
            "package": "lights-out-gates==1.2.0",
            # --engine runs the full image, not the gates image (lights-out, the wrapper).
            "image": "ghcr.io/nicolaguglielmi/lights-out@sha256:"
                     "a4ee6d3700e13313263bbde1cfd966a589b84659f390f40c739f57ea13dda02e",
        },
        "rule": {
            "agents": list(AGENTS),
            "stacks": {k: list(v) for k, v in STACKS.items()},
            "merged": "..".join(MERGED),
            "per_cell": PER_CELL,
            "min_stars": MIN_STARS,
            "max_disk_kb": MAX_DISK_KB,
            "max_files": MAX_FILES,
            "licences": list(LICENCES),
        },
        "examined": examined,
        "pulls": chosen,
    }


# --- measure: one pull request (§2, §3) ------------------------------------


def gate_line(lines: list[str], gate: str) -> str:
    rx = re.compile(rf"^(?:NO-)?GO: {re.escape(gate)}(?: |$)")
    return next((ln for ln in lines if rx.match(ln)), "")


def cannot_judge(line: str) -> bool:
    return any(re.search(rx, line) for rx in CANNOT_JUDGE)


def not_run(why: str, line: str) -> dict:
    return {"verdict": "not-run", "why": why, "line": rr.clean(line)}


def judged(line: str) -> dict:
    """A gate's own one line: GO, NO-GO, or a NO-GO that could not judge."""
    line = rr.clean(line)
    if line.startswith("GO: "):
        return {"verdict": "GO", "why": "", "line": line}
    if cannot_judge(line):
        return not_run("could-not-judge", line)
    return {"verdict": "NO-GO", "why": "", "line": line}


def read_lines(path: Path) -> list[str]:
    try:
        return [ln for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    except OSError:
        return []


def command_gates(answer, lines: list[str], gates: tuple[str, ...]) -> dict:
    """The gates of one subcommand from its lines file; a gate with no line
    of its own did not run, and the row says why."""
    out, stopped = {}, ""
    for gate in gates:
        line = gate_line(lines, gate)
        if line:
            out[gate] = judged(line)
        elif answer.timed_out:
            out[gate] = not_run("budget", f"stopped after {GATES_BUDGET} s, the budget of the gates")
        elif stopped:
            out[gate] = not_run("stopped-earlier", f"{stopped} said NO-GO first")
        else:
            said = next((ln for ln in answer.out.splitlines() if ln.startswith(("GO: ", "NO-GO: "))), "")
            out[gate] = not_run("could-not-judge", said or f"exit {answer.rc}, and no line of lights-out's own")
        if out[gate]["verdict"] != "GO" and not stopped:
            stopped = gate
    return out


def env_file(path: Path) -> dict[str, str]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    return dict(ln.split("=", 1) for ln in text.splitlines() if "=" in ln)


def risk_gate(answer, verdict: dict[str, str]) -> dict:
    """Risk from `lights-out-gates --light`'s verdict.env (docs/adr/0061 §6)
    and its own stderr line; it is GO whenever it classified (docs/adr/0016)."""
    ran = verdict.get("RAN", "").split()
    if answer.timed_out:
        return {**not_run("budget", f"stopped after {GATES_BUDGET} s, the budget of the gates"), "level": None, "decision": None}
    if "risk" in ran and verdict.get("FAILED") != "risk":
        said = next((ln for ln in reversed(answer.err.splitlines()) if ln.startswith("risk: level=")), "")
        line = said or f"risk: level={verdict.get('RISK_LEVEL')} decision={verdict.get('RISK_DECISION')}"
        return {"verdict": "GO", "why": "", "line": rr.clean(f"GO: risk — {line[len('risk: '):]}"),
                "level": verdict.get("RISK_LEVEL"), "decision": verdict.get("RISK_DECISION")}
    said = answer.out.strip().splitlines()[-1] if answer.out.strip() else f"exit {answer.rc}, and no line of lights-out's own"
    return {**not_run("could-not-judge", said), "level": None, "decision": None}


def mutation_numbers(gates_out: Path) -> tuple[int | None, float | None]:
    try:
        data = json.loads((gates_out / "mutation.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, None
    total, score = data.get("total"), data.get("score")
    return (total if type(total) is int else None), (float(score) if isinstance(score, (int, float)) else None)


def blank_row(entry: dict) -> dict:
    row = {k: entry[k] for k in ("id", "repository", "number", "url", "agent", "stack", "licence", "base", "head")}
    row.update(init={"result": "passed", "line": ""}, gates={}, mutants=None, score=None, seconds={})
    return row


def find_contract(state: Path) -> Path | None:
    """The draft init handed over: the gates need its workload.env, not the
    plane half real-repos looks for (docs/adr/0142 §2)."""
    for d in (state / ".lights-out", state / "platform/.gates-attached/.lights-out"):
        if (d / "workload.env").is_file():
            return d
    return None


def git_out(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()


def judged_pair(repo: Path) -> tuple[str, str]:
    """B', the base with the draft committed, and H', the head's tree with the
    same draft, as a child of B': the range is the pull request's own diff,
    judged by the drafted contract at its base (docs/adr/0064)."""
    rr.commit_all(repo, ".lights-out", "lights-out: the drafted contract, at the base", force=True)
    base = git_out(repo, "rev-parse", "HEAD")
    head = git_out(repo, "rev-parse", "pr-head")
    rr.git(repo, "read-tree", "-u", "--reset", head)
    rr.git(repo, "checkout", base, "--", ".lights-out")
    rr.commit_all(repo, ".lights-out", "lights-out: the pull request's change, on the drafted contract", force=True)
    return base, git_out(repo, "rev-parse", "HEAD")


def measure(entry: dict, repo: Path, state: Path, light: Path, host) -> dict:
    """init on the base, then the three commands; the row, or Unmeasured."""
    row = blank_row(entry)

    def spent(what: str, answer) -> None:
        row["seconds"][what] = row["seconds"].get(what, 0) + round(answer.seconds)

    def judge_infra(answer) -> None:
        if answer.rc != 0 and not answer.timed_out:
            outage = rr.infrastructure(answer.err)
            if outage:
                raise rr.Unmeasured(outage)

    def none_ran(why: str, line: str) -> dict:
        for gate in GATES:
            row["gates"][gate] = not_run(why, line)
        row["gates"]["risk"].update(level=None, decision=None)
        return row

    answer = host.run(["lights-out", "init", "--engine"], repo, INIT_BUDGET)
    spent("init", answer)
    judge_infra(answer)
    if answer.timed_out:
        row["init"] = {"result": "over-budget", "line": f"stopped after {INIT_BUDGET} s, its budget"}
        host.remove_containers()
        return none_ran("init", row["init"]["line"])
    if answer.rc != 0:
        row["init"] = {"result": "stopped", "line": rr.reason(answer.rc, answer.out, answer.err)}
        return none_ran("init", row["init"]["line"])
    draft = find_contract(state)
    if draft is None:
        row["init"] = {"result": "stopped", "line": "init passed and handed over no draft"}
        return none_ran("init", row["init"]["line"])
    if rr.no_baseline(draft):
        row["init"] = {"result": "no-baseline", "line": rr.baseline_reason(answer.out)}
    shutil.copytree(draft, repo / ".lights-out", dirs_exist_ok=True)
    base, head = judged_pair(repo)
    rng = (f"BASE={base}", f"HEAD={head}")
    left = float(GATES_BUDGET)

    answer = host.run(["lights-out-gates", "--light", *rng, f"GATES_OUT={light}"], repo, left)
    left -= answer.seconds
    spent("risk", answer)
    row["gates"]["risk"] = risk_gate(answer, env_file(light / "verdict.env"))

    for command, gates in COMMANDS.items():
        answer = host.run(["lights-out", command, "--engine", *rng], repo, left)
        left -= answer.seconds
        spent(command, answer)
        judge_infra(answer)
        row["gates"].update(command_gates(answer, read_lines(state / "gates/lines"), gates))
        if command == "test-integrity":
            row["mutants"], row["score"] = mutation_numbers(state / "gates")
    return row


def prepare(entry: dict | None, work: Path) -> Path:
    """The local copy at the pull request's base, its head on branch pr-head,
    and no remote (docs/adr/0142 §5)."""
    work.mkdir(parents=True, exist_ok=True)
    repo = work / "repo"
    if entry is None:
        shutil.copytree(ROOT / CONTROL, repo, ignore=shutil.ignore_patterns(".lights-out", "__pycache__"))
        subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
        configure(repo)
        rr.commit_all(repo, "-A", "the base")
        rr.git(repo, "switch", "-q", "-c", "pr-head")
        control_change(repo)
        rr.commit_all(repo, "-A", "a route and its test")
        rr.git(repo, "switch", "-q", "main")
        return repo
    url = f"https://github.com/{entry['repository']}.git"
    subprocess.run(["git", "clone", "-q", "--no-checkout", url, str(repo)], check=True)
    for sha, ref in ((entry["base"], None), (entry["head"], f"refs/pull/{entry['number']}/head")):
        got = subprocess.run(["git", "-C", str(repo), "fetch", "-q", "origin", sha], capture_output=True, check=False)
        if got.returncode != 0 and ref:
            rr.git(repo, "fetch", "-q", "origin", ref)
    rr.git(repo, "branch", "-f", "pr-head", entry["head"])
    rr.git(repo, "checkout", "-q", "-B", "main", entry["base"])
    rr.git(repo, "remote", "remove", "origin")
    configure(repo)
    return repo


def configure(repo: Path) -> None:
    rr.git(repo, "config", "user.name", "agent-prs")
    rr.git(repo, "config", "user.email", "agent-prs@lights-out.invalid")
    rr.git(repo, "config", "commit.gpgsign", "false")


def control_change(repo: Path) -> None:
    """The control's pull request: a route and the test that proves it
    (§4). Every gate should judge it, and say GO."""
    server = repo / "plain/server.py"
    text = server.read_text(encoding="utf-8")
    anchor = '    return 404, b"not found\\n"\n'
    if anchor not in text:
        raise ValueError("workloads/plain/plain/server.py no longer has its 404 line")
    server.write_text(text.replace(anchor, '    if path == "/version":\n        return 200, b"0.1.0\\n"\n' + anchor),
                      encoding="utf-8")
    test = repo / "tests/test_server.py"
    text = test.read_text(encoding="utf-8")
    anchor = "\n\nif __name__ == "
    if anchor not in text:
        raise ValueError("workloads/plain/tests/test_server.py no longer ends with its main guard")
    added = ('\n    def test_version_answers_200(self) -> None:\n'
             '        self.assertEqual(route("/version"), (200, b"0.1.0\\n"))\n')
    test.write_text(text.replace(anchor, added + anchor, 1), encoding="utf-8")


CONTROL_ENTRY = {
    "id": "control", "repository": CONTROL, "number": 0, "url": "", "agent": "", "stack": "python",
    "licence": "Apache-2.0", "base": "", "head": "",
}


# --- the board (§5, §6) ---------------------------------------------------

SPENT = ("init", "risk", "test-proof", "test-integrity")
ROW_KEYS = {"id", "repository", "number", "url", "agent", "stack", "licence", "base", "head",
            "init", "gates", "mutants", "score", "seconds"}


def row_flaw(row: object, entry: dict) -> str:
    """Why this is not a row of `entry`, or ''. A row comes from a job that
    ran third-party code: every field is checked."""
    if not isinstance(row, dict):
        return "not an object"
    if set(row) != ROW_KEYS:
        return f"fields {sorted(set(row) ^ ROW_KEYS)} are missing or unknown"
    for k in ("id", "repository", "number", "url", "agent", "stack", "licence", "base", "head"):
        if row[k] != entry[k]:
            return f"{k} is not the corpus's"
    init = row["init"]
    if not isinstance(init, dict) or set(init) != {"result", "line"} or init["result"] not in INIT_RESULTS:
        return "init is malformed"
    gates = row["gates"]
    if not isinstance(gates, dict) or set(gates) != set(GATES):
        return "gates is malformed"
    for name, g in gates.items():
        want = {"verdict", "why", "line"} | ({"level", "decision"} if name == "risk" else set())
        if not isinstance(g, dict) or set(g) != want or g["verdict"] not in VERDICTS:
            return f"{name} is malformed"
        if (g["verdict"] == "not-run") != (g["why"] in WHY) or (g["verdict"] != "not-run" and g["why"] != ""):
            return f"{name}'s verdict and why disagree"
        if not isinstance(g["line"], str) or not g["line"] or rr.clean(g["line"]) != g["line"]:
            return f"{name}'s line is not one clean line"
        if init["result"] in ("stopped", "over-budget") and g["why"] != "init":
            return f"{name} ran after an init that did not pass"
        if name == "risk" and any(v is not None and not isinstance(v, str) for v in (g["level"], g["decision"])):
            return "risk's level or decision is malformed"
    if not isinstance(init["line"], str) or rr.clean(init["line"]) != init["line"]:
        return "init's line is not one clean line"
    if row["mutants"] is not None and (type(row["mutants"]) is not int or row["mutants"] < 0):
        return "mutants is malformed"
    if row["score"] is not None and not isinstance(row["score"], float):
        return "score is malformed"
    seconds = row["seconds"]
    if not isinstance(seconds, dict) or any(k not in SPENT or type(v) is not int or v < 0 for k, v in seconds.items()):
        return "seconds is malformed"
    return ""


def control_flaw(row: dict) -> str:
    """The control passes when init passed and all five gates said GO, and
    test-proof and mutation each had something to judge (§4)."""
    if row["init"]["result"] != "passed":
        return f"init {row['init']['result']}"
    for gate in GATES:
        if row["gates"][gate]["verdict"] != "GO":
            return f"{gate} {row['gates'][gate]['verdict']}: {row['gates'][gate]['line']}"
    for gate in ("test-proof", "mutation"):
        if "nothing ran" in row["gates"][gate]["line"]:
            return f"{gate} had nothing to judge"
    return ""


def is_judged(row: dict) -> bool:
    """The pull request built and ran here: a contract was drafted and its
    suite passed on the head."""
    return row["init"]["result"] in ("passed", "no-baseline") and row["gates"]["test"]["verdict"] == "GO"


def stopped_at(row: dict) -> str:
    """Where a pull request that was not judged stopped (§3)."""
    if row["init"]["result"] in ("stopped", "over-budget"):
        return f"init {row['init']['result'].replace('-', ' ')}"
    test = row["gates"]["test"]
    if test["verdict"] == "NO-GO":
        return "the suite failed on the head"
    return "the suite could not run" if test["why"] != "budget" else "out of time"


def summary(rows: list[dict]) -> dict:
    count = lambda gate, verdict: sum(r["gates"][gate]["verdict"] == verdict for r in rows)  # noqa: E731
    gates = {g: {v: count(g, v) for v in VERDICTS} for g in GATES}
    for g in ("test-proof", "mutation"):
        gates[g]["nothing ran"] = sum(r["gates"][g]["verdict"] == "GO" and "nothing ran" in r["gates"][g]["line"]
                                      for r in rows)
    stops: dict[str, int] = {}
    for r in rows:
        if not is_judged(r):
            stops[stopped_at(r)] = stops.get(stopped_at(r), 0) + 1
    return {
        "pulls": len(rows),
        "judged": sum(map(is_judged, rows)),
        "not_judged": dict(sorted(stops.items())),
        "gates": gates,
        "review": sum(r["gates"]["risk"]["decision"] == "review" for r in rows),
    }


def ran(s: dict, gate: str) -> int:
    return s["gates"][gate]["GO"] + s["gates"][gate]["NO-GO"]


def headline(s: dict) -> str:
    parts = [f"{s['gates'][g]['NO-GO']}/{ran(s, g)} {g} NO-GO" for g in ("test-proof", "test-weakening", "mutation")]
    return (f"{s['judged']} of {s['pulls']} judged, {s['pulls'] - s['judged']} did not build or run; "
            f"{', '.join(parts)}; risk sent {s['review']}/{ran(s, 'risk')} to review")


def reason_of(line: str) -> str:
    """A line without its `GO: <gate> — ` or `NO-GO: <gate> — `."""
    return re.sub(r"^(?:NO-)?GO: [a-z-]+(?: — )?", "", line)


def cell(g: dict) -> str:
    reason = reason_of(g["line"])
    if g["verdict"] == "GO":
        return "GO" + (f": {rr.text(reason)}" if reason else "")
    if g["verdict"] == "NO-GO":
        return f"**NO-GO**: {rr.text(reason)}"
    if g["why"] == "init":  # the Init column says why, once
        return "not run: init"
    return f"not run: {rr.text(reason)}"


def render(board: dict) -> str:
    rows, s = board["rows"], board["summary"]
    lo = board["lights_out"]
    out = [
        "# Pull requests written by coding agents: what the lights-out gates say",
        "",
        "<!-- Rendered by .github/agent_prs.py from agent-prs.json; do not edit. -->",
        "",
        f"**{headline(s)}.**",
        "",
        board["scope"],
        "",
        f"Measured {board['measured_at']} with lights-out {lo['version']} (the published image, "
        f"`{lo['image'].rsplit('@', 1)[-1][:19]}`), in [this run]({board['run']}). The corpus, "
        f"[.github/agent-prs.json](../../.github/agent-prs.json), was selected on {board['selected_at']} by the "
        "rule of [ADR 0153](../adr/0153-what-the-gates-say-about-agent-pull-requests.md); every base and head "
        "is a pinned commit.",
        "",
        "## Gate by gate",
        "",
        "| Gate | Said GO or NO-GO | GO | NO-GO | Not run |",
        "|---|---|---|---|---|",
    ]
    for g in GATES:
        n = s["gates"][g]
        go = f"{n['GO']}" + (f" ({n['nothing ran']} with nothing to run)" if n.get("nothing ran") else "")
        out.append(f"| {g} | {ran(s, g)} | {go} | {n['NO-GO']} | {n['not-run']} |")
    out += [
        "",
        f"Risk is a route, not a refusal: it sent {s['review']} of the {ran(s, 'risk')} it classified to a "
        "human review, and the rest to auto-merge.",
        "",
        "## Did not build or run",
        "",
        "| Where it stopped | Pull requests |",
        "|---|---|",
    ]
    out += [f"| {where} | {n} |" for where, n in s["not_judged"].items()] or ["| none | 0 |"]
    out += [
        "",
        "## Every pull request",
        "",
        "| Pull request | Agent | Init | test | test-proof | test-weakening | mutation | risk |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        init = {"passed": "passed", "no-baseline": "**no baseline**", "stopped": "**failed**",
                "over-budget": "**out of time**"}[r["init"]["result"]]
        if r["init"]["line"]:
            init += f": {rr.text(reason_of(r['init']['line']))}"
        name = f"{rr.text(r['repository'])}&#35;{r['number']}"
        cells = [cell(r["gates"][g]) for g in ("test", "test-proof", "test-weakening", "mutation", "risk")]
        out.append(f"| [{name}]({r['url']}) ({r['stack']}) | {rr.text(r['agent'])} | {init} | {' | '.join(cells)} |")
    out += [
        "",
        "## How to read it",
        "",
        "- **test** runs the suite on the head; **test-proof** takes the tests the pull request added or changed "
        "onto its base and runs them there: they should fail without the change. Its NO-GO says the changed "
        "tests pass on the base too, so they do not prove the change. A refactor can do that on purpose.",
        "- **test-weakening** reads the diff for removed or loosened tests. These pull requests have no "
        "lights-out ticket, so nothing declares a removal under `## Removes tests`: every removed or skipped "
        "test counts. **mutation** mutates the changed lines inside the contract's mutation scope and needs "
        "the suite to kill enough mutants, against the baseline init measured; with no changed line in the "
        "scope, nothing runs. **risk** classifies the diff by path and size and routes it.",
        "- **Not run** says why: init did not draft a contract, the gate ran out of time, an earlier gate of "
        "the same command said NO-GO first, or the gate could not judge (ADR 0153 §3 lists the lines that "
        "mean so). A pull request whose suite does not pass on its head here is counted as not built or run, "
        "never as a catch: the study cannot tell our container from a red head.",
        "- **The contract is init's draft, unedited**, committed on the base. No repository was changed, "
        "contacted or fixed.",
        "- **No rate per agent.** Four pull requests per agent and stack cannot carry one, and the subject "
        "is the gates.",
        f"- **The control**, {rr.text(board['control']['repository'])} with a route and the test that proves it, "
        "said GO on all five gates in the same run.",
        f"- **Out of time:** {INIT_BUDGET // 60} minutes for init, {GATES_BUDGET // 60} for the gates after it.",
        "",
        "The study is a workflow run by hand; this page changes when a person commits the result of a run.",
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


def make_board(rows_dir: Path, out: Path, corpus: dict, meta: dict) -> tuple[int, str]:
    """The exit code and the one line. The files are written only when every
    pull request was measured and the control passed."""
    problems, rows = [], []
    for e in corpus["pulls"]:
        row, why = read_row(rows_dir / f"row-{e['id']}" / "row.json", e)
        if row is None:
            problems.append(f"{e['id']}: {why}")
        else:
            rows.append(row)
    control, why = read_row(rows_dir / "row-control/row.json", CONTROL_ENTRY)
    if control is None:
        problems.append(f"control: {why}")
    elif control_flaw(control):
        problems.append(f"control: {control_flaw(control)}, so the harness is broken")
    if problems:
        return 1, f"NO-GO: agent-prs — {'; '.join(problems)}"
    s = summary(rows)
    board = {"schema": SCHEMA, "scope": SCOPE, **meta, "selected_at": corpus["selected_at"],
             "lights_out": {"version": corpus["judged_by"]["package"].split("==")[1],
                            "image": corpus["judged_by"]["image"], "source": "published"},
             "summary": s, "control": control, "rows": rows}
    out.mkdir(parents=True, exist_ok=True)
    (out / "agent-prs.json").write_text(dump(board), encoding="utf-8")
    (out / "agent-prs.md").write_text(render(board), encoding="utf-8")
    return 0, f"GO: agent-prs — {len(rows)}/{len(corpus['pulls'])} measured, control GO; {headline(s)}"


def run_meta(env: dict[str, str]) -> dict:
    return {
        "measured_at": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "run": f"{env['GITHUB_SERVER_URL']}/{env['GITHUB_REPOSITORY']}/actions/runs/{env['GITHUB_RUN_ID']}",
    }


# --- the command line -----------------------------------------------------


def matrix(corpus: dict, only: str) -> dict:
    ids = [e["id"] for e in corpus["pulls"]] + ["control"]
    if only not in ("", "all"):
        wanted = [i.strip() for i in only.split(",") if i.strip()]
        unknown = [i for i in wanted if i not in ids]
        if unknown:
            raise ValueError(f"not in the corpus: {', '.join(unknown)}")
        ids = [i for i in ids if i in wanted]
    return {"include": [{"id": i} for i in ids]}


def cmd_measure(ns: argparse.Namespace) -> int:
    if os.environ.get("GITHUB_ACTIONS") != "true":
        print("NO-GO: measure — it runs third-party code in containers: GitHub runners only")
        return 1
    corpus = load_list()
    entry = None
    if ns.id != "control":
        entry = next((e for e in corpus["pulls"] if e["id"] == ns.id), None)
        if entry is None:
            print("NO-GO: measure — not a pull request of .github/agent-prs.json")
            return 1
    ns.out.mkdir(parents=True, exist_ok=True)
    work = ns.work.resolve()
    state, light = work / "state", work / "light"
    os.environ.update(LIGHTS_OUT_OUT=str(state), LIGHTS_OUT_IMAGE=corpus["judged_by"]["image"],
                      CONTAINER_ENGINE="podman")
    try:
        repo = prepare(entry, work)
        row = measure(entry or CONTROL_ENTRY, repo, state, light, rr.Host(ns.out.resolve() / "run.log"))
    except rr.Unmeasured as outage:
        print(f"NO-GO: measure — {ns.id} was not measured: {outage}")
        return 1
    (ns.out / "row.json").write_text(dump(row), encoding="utf-8")
    rc, line = measured(ns.id, row)
    print(line)
    return rc


def measured(id_: str, row: dict) -> tuple[int, str]:
    """measure's one line. A pull request is measured whatever its gates
    said; the control must pass (§4), so that a push that runs it alone
    proves the harness without a board."""
    flaw = control_flaw(row) if id_ == "control" else ""
    if flaw:
        return 1, f"NO-GO: measure — control: {' '.join(flaw.split())}"
    said = ", ".join(f"{g} {row['gates'][g]['verdict']}" for g in GATES)
    return 0, f"GO: measure — {id_}: init {row['init']['result']}; {said}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="agent_prs.py")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("select")
    p.add_argument("--out", type=Path, default=LIST)
    p = sub.add_parser("pin")
    p.add_argument("what", choices=("package", "image"))
    p = sub.add_parser("matrix")
    p.add_argument("--only", default="all")
    p = sub.add_parser("measure")
    p.add_argument("id")
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("board")
    p.add_argument("--rows", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("render")
    p.add_argument("board", type=Path)
    ns = parser.parse_args(argv)
    if ns.cmd == "select":
        corpus = select(GitHub(), datetime.now(timezone.utc).strftime("%Y-%m-%d"))
        ns.out.write_text(dump(corpus), encoding="utf-8")
        print(f"GO: select — {len(corpus['pulls'])} pull requests in {ns.out.name}")
        return 0
    if ns.cmd == "pin":
        print(load_list()["judged_by"][ns.what])
        return 0
    if ns.cmd == "matrix":
        try:
            print(json.dumps(matrix(load_list(), ns.only)))
        except ValueError as exc:
            print(f"NO-GO: matrix — {exc}")
            return 1
        return 0
    if ns.cmd == "measure":
        return cmd_measure(ns)
    if ns.cmd == "render":
        sys.stdout.write(render(json.loads(ns.board.read_text(encoding="utf-8"))))
        return 0
    rc, line = make_board(ns.rows, ns.out, load_list(), run_meta(dict(os.environ)))
    print(line)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
