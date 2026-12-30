"""The agent pull-request study and its board (docs/adr/0153, M112).

Spec: a corpus of merged pull requests whose author is one of five coding
agents' GitHub Apps, on permissive Python or JavaScript/TypeScript
repositories with at least 100 stars, each changing code and its tests, at
most one per repository and four per agent and stack, pinned by base and
head; per pull request, init's draft committed unedited on the base and
five gates on the pull request's own diff, each GO, NO-GO or not run with
its reason; a closed list of lines that mean "could not judge"; a pull
request that did not build or run is counted, never dropped; a control
that must say GO on all five; a board that is NO-GO for a missing or
tampered row or a failed control; a workflow run by hand that runs
third-party code with no token on GitHub-hosted runners only.

The driver is loaded from its path and driven with fakes: no network, no
container engine.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

ROOT = Path(__file__).resolve().parents[2]
ADR = ROOT / "docs/adr/0153-what-the-gates-say-about-agent-pull-requests.md"
WORKFLOW = ROOT / ".github/workflows/agent-prs.yml"
SCOREBOARD = ROOT / "docs/scoreboard"
DRIVER = ROOT / ".github/agent_prs.py"


def _load():
    keep, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        spec = importlib.util.spec_from_file_location("agent_prs_under_test", DRIVER)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.dont_write_bytecode = keep


ap = _load()
rr = ap.rr
CORPUS = ap.load_list()
GATES = ("risk", "test", "test-proof", "test-weakening", "mutation")
META = {"measured_at": "2026-12-30", "run": "https://github.com/example/repo/actions/runs/1"}
RUNNER_HOME = "/" + "home" + "/runner"  # a runner's home, as the driver sees it


# --- the corpus (§1) ------------------------------------------------------


class CorpusRuleTest(unittest.TestCase):
    def test_the_rule_is_the_adrs(self) -> None:
        adr = ADR.read_text(encoding="utf-8")
        self.assertEqual(ap.AGENTS, ("copilot-swe-agent", "devin-ai-integration", "google-labs-jules", "claude", "cursor"))
        for agent in ap.AGENTS:
            self.assertIn(f"`{agent}`", adr)
        self.assertEqual(ap.STACKS, {"python": ("Python",), "javascript": ("TypeScript", "JavaScript")})
        self.assertEqual((ap.PER_CELL, ap.MIN_STARS, ap.MAX_DISK_KB, ap.MAX_FILES, ap.SLICE_DAYS), (4, 100, 500_000, 100, 7))
        self.assertEqual(ap.MERGED, ("2026-11-01", "2026-12-15"))
        self.assertEqual((ap.INIT_BUDGET, ap.GATES_BUDGET), (1800, 1800))
        for lic in ap.LICENCES:
            self.assertIn(f"`{lic}`", adr)

    def test_the_file_records_the_rule_it_was_selected_by(self) -> None:
        self.assertEqual(CORPUS["schema"], "lights-out/agent-prs-list/1")
        rule = CORPUS["rule"]
        self.assertEqual(rule["agents"], list(ap.AGENTS))
        self.assertEqual(rule["stacks"], {k: list(v) for k, v in ap.STACKS.items()})
        self.assertEqual(rule["merged"], "2026-11-01..2026-12-15")
        self.assertEqual(
            (rule["per_cell"], rule["min_stars"], rule["max_disk_kb"], rule["max_files"], rule["licences"]),
            (ap.PER_CELL, ap.MIN_STARS, ap.MAX_DISK_KB, ap.MAX_FILES, list(ap.LICENCES)),
        )
        self.assertRegex(CORPUS["selected_at"], r"^\d{4}-\d{2}-\d{2}$")

    def test_the_judge_is_pinned(self) -> None:
        self.assertEqual(CORPUS["judged_by"]["package"], "lights-out-gates==1.2.0")
        # init --engine and the gates --engine run the full image (the wrapper's rule).
        self.assertRegex(CORPUS["judged_by"]["image"], r"^ghcr\.io/nicolaguglielmi/lights-out@sha256:[0-9a-f]{64}$")

    def test_every_pull_request_obeys_the_rule(self) -> None:
        pulls = CORPUS["pulls"]
        self.assertTrue(pulls)
        self.assertLessEqual(len(pulls), len(ap.AGENTS) * len(ap.STACKS) * ap.PER_CELL)
        for p in pulls:
            with self.subTest(p["id"]):
                self.assertIn(p["agent"], ap.AGENTS)
                self.assertIn(p["language"], ap.STACKS[p["stack"]])
                self.assertIn(p["licence"], ap.LICENCES)
                self.assertGreaterEqual(p["stars"], ap.MIN_STARS)
                self.assertTrue("2026-11-01" <= p["merged_at"][:10] <= "2026-12-15", p["merged_at"])
                self.assertRegex(p["base"], r"^[0-9a-f]{40}$")
                self.assertRegex(p["head"], r"^[0-9a-f]{40}$")
                self.assertNotEqual(p["base"], p["head"])
                self.assertLessEqual(p["files"], ap.MAX_FILES)
                self.assertGreaterEqual(p["test_files"], 1)
                self.assertLess(p["test_files"], p["files"])
                self.assertEqual(p["url"], f"https://github.com/{p['repository']}/pull/{p['number']}")
                self.assertEqual(p["id"], ap.pull_id(p["repository"], p["number"]))
                self.assertRegex(p["id"], r"^[A-Za-z0-9._-]+$")
        self.assertEqual(len({p["id"] for p in pulls}), len(pulls))
        self.assertEqual(len({p["repository"] for p in pulls}), len(pulls), "one pull request per repository")
        for agent in ap.AGENTS:
            for stack in ap.STACKS:
                n = sum(p["agent"] == agent and p["stack"] == stack for p in pulls)
                self.assertLessEqual(n, ap.PER_CELL, f"{agent}/{stack}")
                self.assertEqual(CORPUS["examined"][f"{agent}/{stack}"]["selected"], n)

    def test_matrix_is_the_corpus_and_the_control(self) -> None:
        proc = subprocess.run([sys.executable, "-B", str(DRIVER), "matrix"], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual([j["id"] for j in json.loads(proc.stdout)["include"]], [p["id"] for p in CORPUS["pulls"]] + ["control"])

    def test_matrix_only_picks_and_refuses_an_unknown_id(self) -> None:
        corpus = {"pulls": [{"id": "a_b_1"}, {"id": "c_d_2"}]}
        self.assertEqual(ap.matrix(corpus, "control"), {"include": [{"id": "control"}]})
        self.assertEqual(ap.matrix(corpus, " c_d_2 ,control"), {"include": [{"id": "c_d_2"}, {"id": "control"}]})
        self.assertEqual(len(ap.matrix(corpus, "all")["include"]), 3)
        with self.assertRaises(ValueError):
            ap.matrix(corpus, "e_f_3")


class PatternTest(unittest.TestCase):
    def test_python_tests_and_code(self) -> None:
        for path in ("tests/test_x.py", "pkg/tests/unit/a.py", "test/a.py", "src/test_y.py", "pkg/y_test.py", "conftest.py"):
            self.assertTrue(ap.is_test("python", path), path)
            self.assertFalse(ap.is_code("python", path), path)
        for path in ("src/app.py", "pkg/contest.py", "testing.py", "attest/x.py"):
            self.assertFalse(ap.is_test("python", path), path)
            self.assertTrue(ap.is_code("python", path), path)
        self.assertFalse(ap.is_code("python", "README.md"))

    def test_javascript_tests_and_code(self) -> None:
        for path in ("src/a.test.ts", "src/b.spec.tsx", "__tests__/c.js", "pkg/__tests__/d.mjs", "test/e.cjs", "tests/f.ts"):
            self.assertTrue(ap.is_test("javascript", path), path)
            self.assertFalse(ap.is_code("javascript", path), path)
        for path in ("src/a.ts", "lib/b.jsx", "index.mjs", "src/latest.ts", "src/contest.js"):
            self.assertFalse(ap.is_test("javascript", path), path)
            self.assertTrue(ap.is_code("javascript", path), path)
        self.assertFalse(ap.is_code("javascript", "src/types.d.ts"))
        self.assertFalse(ap.is_code("javascript", "package.json"))


class SelectFlawTest(unittest.TestCase):
    REPO = {"isFork": False, "isArchived": False, "licenseInfo": {"spdxId": "MIT"}, "stargazerCount": 100, "diskUsage": 500_000}

    def test_repository(self) -> None:
        self.assertEqual(ap.repo_flaw(self.REPO), "")
        for change, why in (
            ({"isFork": True}, "fork"),
            ({"isArchived": True}, "archived"),
            ({"licenseInfo": {"spdxId": "GPL-3.0"}}, "licence"),
            ({"licenseInfo": None}, "licence"),
            ({"stargazerCount": 99}, "stars"),
            ({"diskUsage": 500_001}, "size"),
        ):
            self.assertEqual(ap.repo_flaw({**self.REPO, **change}), why)

    def test_files(self) -> None:
        self.assertEqual(ap.files_flaw("python", 2, ["src/a.py", "tests/test_a.py"]), "")
        self.assertEqual(ap.files_flaw("python", 101, ["src/a.py", "tests/test_a.py"]), "files")
        self.assertEqual(ap.files_flaw("python", 3, ["src/a.py", "tests/test_a.py"]), "files")
        self.assertEqual(ap.files_flaw("python", 1, ["src/a.py"]), "no test")
        self.assertEqual(ap.files_flaw("python", 2, ["tests/test_a.py", "README.md"]), "no code")

    def test_root(self) -> None:
        self.assertEqual(ap.root_flaw("python", {"pyproject.toml", "uv.lock"}), "")
        self.assertEqual(ap.root_flaw("python", {"requirements.txt"}), "")
        self.assertEqual(ap.root_flaw("python", {"pyproject.toml"}), "root files")
        self.assertEqual(ap.root_flaw("javascript", {"package.json", "pnpm-lock.yaml"}), "")
        self.assertEqual(ap.root_flaw("javascript", {"pnpm-lock.yaml"}), "root files")
        self.assertEqual(ap.root_flaw("javascript", {"package.json"}), "root files")

    def test_slices_cover_the_window_newest_first_in_weeks(self) -> None:
        got = ap.slices("2026-11-01", "2026-12-15")
        self.assertEqual(got[0], ("2026-12-09", "2026-12-15"))
        self.assertEqual(got[-1][0], "2026-11-01")
        for (a, _), (_, d) in zip(got, got[1:]):
            self.assertEqual((ap.date.fromisoformat(a) - ap.date.fromisoformat(d)).days, 1)
        self.assertTrue(all((ap.date.fromisoformat(b) - ap.date.fromisoformat(a)).days < 7 for a, b in got))


def node(repo: str, number: int, created: str, stars: int = 500, spdx: str = "MIT", language: str = "Python") -> dict:
    return {
        "number": number, "url": f"https://github.com/{repo}/pull/{number}", "createdAt": created,
        "mergedAt": created, "baseRefOid": "b" * 40, "headRefOid": f"{number:040x}",
        "repository": {"nameWithOwner": repo, "stargazerCount": stars, "isFork": False, "isArchived": False,
                       "diskUsage": 10, "licenseInfo": {"spdxId": spdx}, "primaryLanguage": {"name": language}},
    }


class FakeGitHub:
    def __init__(self, results: dict, files: dict | None = None, roots: dict | None = None) -> None:
        self.results, self.files_of, self.roots, self.queries = results, files or {}, roots or {}, []

    def search(self, q: str):
        self.queries.append(q)
        for key, nodes in self.results.items():
            if all(part in q for part in key):
                yield from sorted(nodes, key=lambda n: n["createdAt"], reverse=True)  # sort:created-desc

    def files(self, repository: str, number: int):
        return self.files_of.get((repository, number), (4, ["src/a.py", "tests/test_a.py", "src/a.ts", "src/a.test.ts"]))

    def merge_base(self, repository: str, base: str, head: str) -> str:
        return "c" * 40

    def root(self, repository: str, sha: str) -> set:
        return self.roots.get(repository, {"uv.lock", "package.json", "package-lock.json"})


class SelectTest(unittest.TestCase):
    def test_one_per_repository_four_per_cell_newest_first_with_counts(self) -> None:
        copilot_py = [node(f"o/r{i}", i, f"2026-12-1{i % 5}T00:00:00Z") for i in range(1, 8)]
        copilot_py.append(node("o/r9", 99, "2026-12-15T00:00:00Z"))
        copilot_py.append(node("o/r4", 98, "2026-12-14T12:00:00Z"))  # o/r4 again, newer than its #4
        gh = FakeGitHub({("author:app/copilot-swe-agent", "language:python", "merged:2026-12-09..2026-12-15"): copilot_py})
        corpus = ap.select(gh, "2026-12-30")
        got = [p for p in corpus["pulls"] if p["agent"] == "copilot-swe-agent"]
        self.assertEqual(len(got), 4)
        self.assertEqual(got[0]["number"], 99, "newest created first")
        self.assertEqual(len({p["repository"] for p in corpus["pulls"]}), len(corpus["pulls"]))
        cell = corpus["examined"]["copilot-swe-agent/python"]
        self.assertEqual(cell["selected"], 4)
        self.assertEqual(cell["rejected"].get("repository already in the corpus"), 1)
        self.assertEqual(got[0]["base"], "c" * 40, "the merge-base, not the base branch's tip")
        self.assertEqual(corpus["examined"]["claude/javascript"], {"seen": 0, "selected": 0, "rejected": {}})

    def test_a_full_cell_stops_reading_and_rejections_are_counted_by_reason(self) -> None:
        nodes = [
            node("o/gpl", 1, "2026-12-15T09:00:00Z", spdx="GPL-3.0"),
            node("o/small", 2, "2026-12-15T08:00:00Z", stars=3),
            node("o/notest", 3, "2026-12-15T07:00:00Z"),
            node("o/noroot", 4, "2026-12-15T06:00:00Z"),
            *[node(f"o/ok{i}", 10 + i, f"2026-12-14T0{i}:00:00Z") for i in range(6)],
        ]
        gh = FakeGitHub(
            {("author:app/cursor", "language:python"): nodes},
            files={("o/notest", 3): (1, ["src/a.py"])},
            roots={"o/noroot": {"pyproject.toml"}},
        )
        corpus = ap.select(gh, "2026-12-30")
        cell = corpus["examined"]["cursor/python"]
        self.assertEqual(cell["rejected"], {"licence": 1, "no test": 1, "root files": 1, "stars": 1})
        self.assertEqual(cell["seen"], 8, "stops at the fourth admitted")
        self.assertEqual(cell["selected"], 4)

    def test_typescript_and_javascript_are_merged_by_creation_time(self) -> None:
        gh = FakeGitHub({
            ("author:app/claude", "language:typescript", "merged:2026-12-09..2026-12-15"): [node("o/ts1", 1, "2026-12-15T05:00:00Z", language="TypeScript"),
                                                           node("o/ts2", 2, "2026-12-15T01:00:00Z", language="TypeScript")],
            ("author:app/claude", "language:javascript", "merged:2026-12-09..2026-12-15"): [node("o/js1", 3, "2026-12-15T03:00:00Z", language="JavaScript"),
                                                           node("o/py1", 4, "2026-12-15T02:00:00Z")],
        })
        corpus = ap.select(gh, "2026-12-30")
        got = [(p["repository"], p["language"]) for p in corpus["pulls"] if p["agent"] == "claude"]
        self.assertEqual(got, [("o/ts1", "TypeScript"), ("o/js1", "JavaScript"), ("o/ts2", "TypeScript")])
        self.assertEqual(corpus["examined"]["claude/javascript"]["rejected"], {"language": 1})


# --- measure, with a fake host in a real git repository -------------------


def ans(rc: int = 0, out: str = "", err: str = "", seconds: float = 1, timed_out: bool = False):
    return rr.Answer(rc, out, err, seconds, timed_out)


ENTRY = {"id": "o_r_7", "repository": "o/r", "number": 7, "url": "https://github.com/o/r/pull/7", "agent": "claude",
         "stack": "python", "licence": "MIT", "base": "", "head": ""}
RISK_ERR = "policy: fine\nrisk: level=medium decision=review signals=size(src/a.py)\n"


class FakeHost:
    """Answers by the command; each answer may write the files the real
    command leaves (the draft, the gates' lines, verdict.env)."""

    def __init__(self, case: "MeasureCase", script: dict) -> None:
        self.case, self.script, self.calls, self.events = case, script, [], []

    def run(self, argv, cwd, timeout):
        key = argv[1] if argv[0] == "lights-out" else "light"
        self.calls.append((argv, Path(cwd), timeout))
        self.events.append(key)
        if key not in self.script:
            raise AssertionError(f"a command ran that should not have: {argv}")
        value = self.script[key]
        return value(argv) if callable(value) else value

    def remove_containers(self) -> None:
        self.events.append("remove_containers")


class MeasureCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        tmp = Path(self._tmp.name)
        self.repo, self.state, self.light = tmp / "repo", tmp / "state", tmp / "light"
        self.repo.mkdir()
        self.state.mkdir()
        (self.repo / "src").mkdir()
        (self.repo / "tests").mkdir()
        (self.repo / "src/a.py").write_text("def f():\n    return 1\n")
        (self.repo / "tests/test_a.py").write_text("from src.a import f\n")
        (self.repo / "gone.txt").write_text("removed by the pull request\n")
        for args in (["init", "-q", "-b", "main"], ["config", "user.name", "t"],
                     ["config", "user.email", "t@example.invalid"], ["config", "commit.gpgsign", "false"]):
            self.git(*args)
        self.commit("base")
        self.base = self.git("rev-parse", "HEAD").strip()
        self.git("switch", "-q", "-c", "pr-head")
        (self.repo / "src/a.py").write_text("def f():\n    return 2\n")
        (self.repo / "tests/test_a.py").write_text("from src.a import f\nassert f() == 2\n")
        (self.repo / "gone.txt").unlink()
        self.commit("the change")
        self.head = self.git("rev-parse", "HEAD").strip()
        self.git("switch", "-q", "main")

    def git(self, *args: str) -> str:
        return subprocess.run(["git", "-C", str(self.repo), *args], capture_output=True, text=True, check=True).stdout

    def commit(self, message: str) -> None:
        self.git("add", "-A")
        self.git("commit", "-q", "--no-verify", "-m", message)

    def draft(self, baseline: str = "0.5") -> None:
        d = self.state / ".lights-out"
        d.mkdir(parents=True, exist_ok=True)
        (d / "workload.env").write_text(f"MUTATION_BASELINE={baseline}\nWORKLOAD_TEST_PATHS=tests/test_*.py\n")

    def lines(self, *lines: str, mutation: str | None = None) -> None:
        g = self.state / "gates"
        shutil.rmtree(g, ignore_errors=True)
        g.mkdir()
        (g / "lines").write_text("".join(f"{ln}\n" for ln in lines))
        if mutation is not None:
            (g / "mutation.json").write_text(mutation)

    def light_answer(self, ran: str = "risk test-weakening", failed: str = "", rc: int = 0, out: str = "GO: gates-light — risk medium, review"):
        def answer(argv):
            self.light.mkdir(parents=True, exist_ok=True)
            body = "GATES=GO\n" if not failed else f"GATES=NO-GO\nFAILED={failed}\n"
            (self.light / "verdict.env").write_text(body + f"RISK_LEVEL=medium\nRISK_DECISION=review\nRAN={ran}\n")
            return ans(rc, out + "\n", RISK_ERR)
        return answer

    def script(self, **over) -> dict:
        base = {
            "init": lambda argv: (self.draft(), ans(0, "GO: init — drafted\n"))[1],
            "light": self.light_answer(),
            "test-proof": lambda argv: (self.lines("GO: test — in workbench", "GO: test-proof — in workbench, the changed tests fail on the base abc1234"),
                                        ans(0, "GO: test-proof — ...\n"))[1],
            "test-integrity": lambda argv: (self.lines("GO: test-weakening", "GO: mutation — in workbench",
                                                       mutation='{"total": 4, "score": 0.75}\n'),
                                            ans(0, "GO: test-integrity — ...\n"))[1],
        }
        for k, v in over.items():
            base[k.replace("_", "-")] = v
        return base

    def measure(self, **over):
        host = FakeHost(self, self.script(**over))
        return ap.measure(ENTRY, self.repo, self.state, self.light, host), host


class MeasureTest(MeasureCase):
    def test_all_five_go(self) -> None:
        row, host = self.measure()
        self.assertEqual(row["init"], {"result": "passed", "line": ""})
        self.assertEqual({g: row["gates"][g]["verdict"] for g in GATES}, dict.fromkeys(GATES, "GO"))
        self.assertEqual((row["gates"]["risk"]["level"], row["gates"]["risk"]["decision"]), ("medium", "review"))
        self.assertEqual(row["gates"]["risk"]["line"], "GO: risk — level=medium decision=review signals=size(src/a.py)")
        self.assertEqual((row["mutants"], row["score"]), (4, 0.75))
        self.assertEqual(host.events, ["init", "light", "test-proof", "test-integrity"])
        self.assertEqual(set(row["seconds"]), {"init", "risk", "test-proof", "test-integrity"})
        self.assertEqual(ap.row_flaw(json.loads(ap.dump(row)), ENTRY), "")

    def test_the_range_is_the_pull_requests_diff_judged_by_the_draft_at_its_base(self) -> None:
        row, host = self.measure()
        argv = host.calls[2][0]
        self.assertEqual(argv[:3], ["lights-out", "test-proof", "--engine"])
        b, h = argv[3].removeprefix("BASE="), argv[4].removeprefix("HEAD=")
        self.assertEqual(host.calls[3][0][3:5], argv[3:5])
        self.assertEqual(host.calls[1][0][:2], ["lights-out-gates", "--light"])
        self.assertEqual(host.calls[1][0][2:4], argv[3:5])
        self.assertEqual(self.git("rev-parse", f"{b}^").strip(), self.base)
        self.assertEqual(self.git("rev-parse", f"{h}^").strip(), b)
        self.assertEqual(self.git("diff", "--name-only", b, h).split(), ["gone.txt", "src/a.py", "tests/test_a.py"])
        self.assertEqual(self.git("diff", b, h), self.git("diff", self.base, self.head))
        self.assertEqual(self.git("show", f"{b}:.lights-out/workload.env"), self.git("show", f"{h}:.lights-out/workload.env"))
        self.assertEqual(self.git("rev-parse", "HEAD").strip(), h, "the head is what is checked out")

    def test_the_budget_is_shared_by_the_gates_after_init(self) -> None:
        _, host = self.measure()
        self.assertEqual(host.calls[0][2], 1800)
        self.assertEqual([c[2] for c in host.calls[1:]], [1800, 1799, 1798])

    def test_an_init_that_stops_runs_no_gate(self) -> None:
        row, host = self.measure(init=ans(1, "NO-GO: init — package.json found but no lockfile beside it\n"))
        self.assertEqual(row["init"], {"result": "stopped", "line": "NO-GO: init — package.json found but no lockfile beside it"})
        self.assertEqual(host.events, ["init"])
        for g in GATES:
            self.assertEqual(row["gates"][g]["verdict"], "not-run")
            self.assertEqual(row["gates"][g]["why"], "init")
        self.assertEqual(ap.row_flaw(row, ENTRY), "")

    def test_an_init_out_of_time_removes_its_containers(self) -> None:
        row, host = self.measure(init=ans(1, seconds=1800, timed_out=True))
        self.assertEqual(row["init"]["result"], "over-budget")
        self.assertEqual(host.events, ["init", "remove_containers"])
        self.assertEqual(row["gates"]["mutation"]["why"], "init")

    def test_no_baseline_is_recorded_and_the_gates_still_run(self) -> None:
        out = "GO: init — drafted, no mutation baseline: the suite runs no test: exit 5; the mutation gate refuses\n"
        mutation = "NO-GO: mutation — MUTATION_BASELINE is empty: no baseline was measured; run init again once the suite runs"
        row, host = self.measure(
            init=lambda argv: (self.draft(baseline=""), ans(0, out))[1],
            test_integrity=lambda argv: (self.lines("GO: test-weakening", mutation), ans(1, "NO-GO: test-integrity — ...\n"))[1],
        )
        self.assertEqual(row["init"], {"result": "no-baseline", "line": "the suite runs no test: exit 5"})
        self.assertEqual(host.events, ["init", "light", "test-proof", "test-integrity"])
        self.assertEqual(row["gates"]["mutation"], {"verdict": "not-run", "why": "could-not-judge", "line": mutation})

    def test_an_outage_in_init_gives_no_row(self) -> None:
        with self.assertRaises(rr.Unmeasured):
            self.measure(init=ans(1, "", "Error: toomanyrequests: You have reached your pull rate limit"))

    def test_a_red_head_stops_test_proof_and_is_a_no_go(self) -> None:
        row, _ = self.measure(test_proof=lambda argv: (
            self.lines("NO-GO: test — in workbench: the test command failed (exit 1), see stderr"), ans(1, "NO-GO: test-proof — test: ...\n"))[1])
        self.assertEqual(row["gates"]["test"]["verdict"], "NO-GO")
        self.assertEqual(row["gates"]["test-proof"], {"verdict": "not-run", "why": "stopped-earlier",
                                                      "line": "test said NO-GO first"})
        self.assertFalse(ap.is_judged(row))
        self.assertEqual(ap.stopped_at(row), "the suite failed on the head")

    def test_changed_tests_that_pass_on_the_base_are_a_no_go(self) -> None:
        line = "NO-GO: test-proof — in workbench: the changed tests pass on the base abc1234 too, so they do not prove the change"
        row, _ = self.measure(test_proof=lambda argv: (self.lines("GO: test — in workbench", line), ans(1, "NO-GO: x\n"))[1])
        self.assertEqual(row["gates"]["test-proof"], {"verdict": "NO-GO", "why": "", "line": line})
        self.assertTrue(ap.is_judged(row))

    def test_a_command_out_of_time_leaves_its_gates_not_run(self) -> None:
        row, _ = self.measure(test_integrity=lambda argv: (self.lines("GO: test-weakening"), ans(1, seconds=1790, timed_out=True))[1])
        self.assertEqual(row["gates"]["test-weakening"]["verdict"], "GO")
        self.assertEqual(row["gates"]["mutation"]["why"], "budget")

    def test_a_command_that_stops_before_any_gate_could_not_judge(self) -> None:
        said = "NO-GO: test-proof — TOOLCHAIN_IMAGE=x needs the engine socket, which lights-out omits by default"
        row, _ = self.measure(test_proof=lambda argv: (shutil.rmtree(self.state / "gates", ignore_errors=True), ans(1, said + "\n"))[1])
        self.assertEqual(row["gates"]["test"], {"verdict": "not-run", "why": "could-not-judge", "line": said})
        self.assertEqual(row["gates"]["test-proof"]["why"], "stopped-earlier")

    def test_risk_that_cannot_classify_could_not_judge(self) -> None:
        said = "NO-GO: gates-light — risk: core/risk.py could not classify the range: bad"
        row, _ = self.measure(light=self.light_answer(ran="risk", failed="risk", rc=1, out=said))
        self.assertEqual(row["gates"]["risk"], {"verdict": "not-run", "why": "could-not-judge", "line": said,
                                                "level": None, "decision": None})

    def test_risk_is_go_when_the_light_tier_stops_later(self) -> None:
        row, _ = self.measure(light=self.light_answer(failed="test-weakening", rc=1, out="NO-GO: gates-light — test-weakening: x"))
        self.assertEqual(row["gates"]["risk"]["verdict"], "GO")

    def test_nothing_of_the_third_party_reaches_a_line_unclean(self) -> None:
        line = "NO-GO: mutation — in workbench: \x1b[31mscore 0.1\x1b[0m < 0.4 in " + RUNNER_HOME + "/x"
        row, _ = self.measure(test_integrity=lambda argv: (self.lines("GO: test-weakening", line), ans(1, ""))[1])
        self.assertEqual(row["gates"]["mutation"]["line"], "NO-GO: mutation — in workbench: score 0.1 < 0.4 in ~/x")


class CannotJudgeTest(unittest.TestCase):
    LINES = (
        "NO-GO: test — in workbench: the toolchain itself failed before the suite ran; see stderr",
        "NO-GO: test-proof — in node:22: the toolchain itself failed on the base; see stderr",
        "NO-GO: mutation — in workbench: the toolchain itself failed before the mutation run; see stderr",
        "NO-GO: mutation — in workbench: mutation run failed before scoring (baseline or tooling error); see stderr",
        "NO-GO: mutation — MUTATION_BASELINE is empty: no baseline was measured; run init again once the suite runs",
        "NO-GO: mutation — MUTATION_BASELINE or MUTATION_MARGIN is not a number in the effective policy",
        "NO-GO: mutation — WORKLOAD_MUTATION_SCOPE is empty",
        "NO-GO: test — TEST_CMD is empty (docs/adr/0042 §1)",
        "NO-GO: test-weakening — WORKLOAD_TEST_PATHS is empty (docs/adr/0053 §1)",
        "NO-GO: test-proof — could not list the changed tests: fatal",
        "NO-GO: test-proof — git worktree add on the base failed",
        "NO-GO: test-weakening — could not read the diff for a..b",
        "NO-GO: test — in x: the engine socket is not available and the toolchain is an image",
        "NO-GO: test-proof — the repository has no .lights-out/workload.env committed; lights-out init drafts one",
    )
    JUDGED = (
        "NO-GO: test — in workbench: the test command failed (exit 1), see stderr",
        "NO-GO: test-proof — in workbench: the changed tests pass on the base abc1234 too, so they do not prove the change",
        "NO-GO: mutation — in workbench: score 0.200 < threshold 0.300 (0.200 < 0.300); survivors on stderr",
        "NO-GO: test-weakening — 1 test file finding that no ## Removes tests in the ticket declares",
    )

    def test_the_closed_list(self) -> None:
        for line in self.LINES:
            self.assertEqual(ap.judged(line)["verdict"], "not-run", line)
            self.assertEqual(ap.judged(line)["why"], "could-not-judge", line)
        for line in self.JUDGED:
            self.assertEqual(ap.judged(line)["verdict"], "NO-GO", line)
        self.assertEqual(ap.judged("GO: mutation — in workbench, nothing ran")["verdict"], "GO")

    def test_the_adr_lists_every_pattern(self) -> None:
        adr = ADR.read_text(encoding="utf-8")
        for rx in ap.CANNOT_JUDGE:
            self.assertIn(f"`{rx}`", adr)


# --- the control (§4) -----------------------------------------------------


class ControlTest(unittest.TestCase):
    def test_the_changed_test_fails_on_the_base_and_passes_on_the_head(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            head = Path(tmp) / "head"
            shutil.copytree(ROOT / "workloads/plain", head, ignore=shutil.ignore_patterns(".lights-out", "__pycache__"))
            base_server = (head / "plain/server.py").read_text()
            ap.control_change(head)
            run = lambda d: subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-t", "."],  # noqa: E731
                                           cwd=d, capture_output=True, text=True, check=False)
            self.assertEqual(run(head).returncode, 0, run(head).stderr)
            (head / "plain/server.py").write_text(base_server)
            failed = run(head)
            self.assertNotEqual(failed.returncode, 0)
            self.assertIn("test_version_answers_200", failed.stderr)

    def test_control_flaw(self) -> None:
        row = good_row(ap.CONTROL_ENTRY)
        self.assertEqual(ap.control_flaw(row), "")
        for gate in GATES:
            bad = copy.deepcopy(row)
            bad["gates"][gate] = ap.not_run("budget", "stopped after 1800 s")
            self.assertTrue(ap.control_flaw(bad).startswith(gate), gate)
        for gate in ("test-proof", "mutation"):
            bad = copy.deepcopy(row)
            bad["gates"][gate]["line"] = f"GO: {gate} — nothing ran: no test changed"
            self.assertEqual(ap.control_flaw(bad), f"{gate} had nothing to judge")
        bad = copy.deepcopy(row)
        bad["init"] = {"result": "no-baseline", "line": "x"}
        self.assertEqual(ap.control_flaw(bad), "init no-baseline")


# --- the board (§5) -------------------------------------------------------


def good_row(entry: dict, **verdicts) -> dict:
    row = ap.blank_row(entry)
    for g in GATES:
        row["gates"][g] = {"verdict": "GO", "why": "", "line": f"GO: {g} — in workbench"}
    row["gates"]["risk"].update(level="low", decision="auto-merge")
    for g, v in verdicts.items():
        g = g.replace("_", "-")
        if v == "NO-GO":
            row["gates"][g] = {**row["gates"][g], "verdict": "NO-GO", "line": f"NO-GO: {g} — found"}
        elif v == "not-run":
            row["gates"][g] = {**row["gates"][g], **ap.not_run("could-not-judge", f"NO-GO: {g} — the toolchain itself failed")}
    row["seconds"] = {"init": 10, "risk": 1, "test-proof": 20, "test-integrity": 30}
    return row


def stopped_row(entry: dict) -> dict:
    row = ap.blank_row(entry)
    row["init"] = {"result": "stopped", "line": "NO-GO: init — no lockfile"}
    for g in GATES:
        row["gates"][g] = ap.not_run("init", "NO-GO: init — no lockfile")
    row["gates"]["risk"].update(level=None, decision=None)
    return row


CORPUS3 = {
    "selected_at": "2026-12-30",
    "judged_by": {"package": "lights-out-gates==1.2.0", "image": "ghcr.io/x/y@sha256:" + "f" * 64},
    "pulls": [
        {"id": f"o_r{i}_{i}", "repository": f"o/r{i}", "number": i, "url": f"https://github.com/o/r{i}/pull/{i}",
         "agent": "cursor", "stack": "python", "licence": "MIT", "base": "a" * 40, "head": "b" * 40}
        for i in range(1, 4)
    ],
}


class BoardCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.rows, self.out = Path(self._tmp.name) / "rows", Path(self._tmp.name) / "out"

    def put(self, name: str, row) -> None:
        d = self.rows / f"row-{name}"
        d.mkdir(parents=True, exist_ok=True)
        (d / "row.json").write_text(row if isinstance(row, str) else ap.dump(row))

    def standard(self) -> None:
        p = CORPUS3["pulls"]
        self.put(p[0]["id"], good_row(p[0], test_proof="NO-GO"))
        self.put(p[1]["id"], good_row(p[1], mutation="not-run"))
        self.put(p[2]["id"], stopped_row(p[2]))
        self.put("control", good_row(ap.CONTROL_ENTRY))

    def board(self):
        return ap.make_board(self.rows, self.out, CORPUS3, META)


class BoardTest(BoardCase):
    def test_the_go_line_and_the_files(self) -> None:
        self.standard()
        rc, line = self.board()
        self.assertEqual(rc, 0, line)
        self.assertEqual(line, "GO: agent-prs — 3/3 measured, control GO; 2 of 3 judged, 1 did not build or run; "
                               "1/2 test-proof NO-GO, 0/2 test-weakening NO-GO, 0/1 mutation NO-GO; risk sent 0/2 to review")
        board = json.loads((self.out / "agent-prs.json").read_text())
        self.assertEqual(board["schema"], "lights-out/agent-prs/1")
        self.assertEqual(board["lights_out"], {"version": "1.2.0", "image": CORPUS3["judged_by"]["image"], "source": "published"})
        self.assertEqual(board["summary"]["not_judged"], {"init stopped": 1})
        self.assertEqual((self.out / "agent-prs.md").read_text(), ap.render(board))
        page = (self.out / "agent-prs.md").read_text()
        self.assertIn("[o/r1&#35;1](https://github.com/o/r1/pull/1)", page)
        self.assertIn("**NO-GO**: found", page)
        # init's reason is said once, in its own column, without the gate's prefix
        self.assertIn("| **failed**: no lockfile | not run: init | not run: init |", page)
        self.assertNotIn("NO-GO: init", page)
        self.assertIn("| Gate | Said GO or NO-GO | GO | NO-GO | Not run |", page)

    def test_a_gate_stopped_by_an_earlier_one_says_so_once(self) -> None:
        g = ap.not_run("stopped-earlier", "test said NO-GO first")
        self.assertEqual(ap.cell(g), "not run: test said NO-GO first")

    def test_a_missing_row_is_no_go_and_writes_nothing(self) -> None:
        self.standard()
        shutil.rmtree(self.rows / f"row-{CORPUS3['pulls'][1]['id']}")
        rc, line = self.board()
        self.assertEqual((rc, line), (1, "NO-GO: agent-prs — o_r2_2: not measured"))
        self.assertFalse(self.out.exists())

    def test_a_control_that_is_not_all_go_is_no_go(self) -> None:
        self.standard()
        self.put("control", good_row(ap.CONTROL_ENTRY, mutation="NO-GO"))
        rc, line = self.board()
        self.assertEqual(rc, 1)
        self.assertIn("control: mutation NO-GO", line)
        self.assertIn("so the harness is broken", line)

    def test_each_tampered_field_is_refused(self) -> None:
        entry = CORPUS3["pulls"][0]
        good = good_row(entry)
        self.assertEqual(ap.row_flaw(good, entry), "")
        tampered = [
            lambda r: r.update(extra=1),
            lambda r: r.pop("score"),
            lambda r: r.update(head="c" * 40),
            lambda r: r.update(agent="someone"),
            lambda r: r["init"].update(result="fine"),
            lambda r: r["gates"].pop("risk"),
            lambda r: r["gates"]["test"].update(verdict="PASS"),
            lambda r: r["gates"]["test"].update(why="init"),
            lambda r: r["gates"]["test"].update(verdict="not-run"),
            lambda r: r["gates"]["test"].update(line="two\nlines"),
            lambda r: r["gates"]["test"].update(line=""),
            lambda r: r["gates"]["risk"].pop("level"),
            lambda r: r["gates"]["risk"].update(level=3),
            lambda r: r.update(mutants=-1),
            lambda r: r.update(mutants=1.5),
            lambda r: r.update(score="0.5"),
            lambda r: r["seconds"].update(build=3),
            lambda r: r["init"].update(result="stopped"),
        ]
        for i, change in enumerate(tampered):
            row = copy.deepcopy(good)
            change(row)
            self.assertNotEqual(ap.row_flaw(row, entry), "", f"tampering {i} was accepted")
        self.assertEqual(ap.row_flaw([], entry), "not an object")

    def test_a_row_that_is_not_json_is_no_go(self) -> None:
        self.standard()
        self.put(CORPUS3["pulls"][0]["id"], "{")
        rc, line = self.board()
        self.assertEqual((rc, line), (1, "NO-GO: agent-prs — o_r1_1: its row is not JSON"))

    def test_hostile_text_cannot_break_the_table_or_add_markup(self) -> None:
        self.standard()
        p = CORPUS3["pulls"][0]
        row = good_row(p)
        row["gates"]["mutation"] = {"verdict": "NO-GO", "why": "", "line": "NO-GO: mutation — a | b [x](https://e.invalid) `c` @someone #1"}
        self.put(p["id"], row)
        self.assertEqual(self.board()[0], 0)
        page = (self.out / "agent-prs.md").read_text()
        line = next(ln for ln in page.splitlines() if ln.startswith("| [o/r1"))
        self.assertEqual(line.count("|"), 9)
        self.assertNotIn("](https://e.invalid)", line)
        self.assertNotIn("@someone", line)
        self.assertNotIn("`c`", line)

    def test_no_rate_per_agent_on_the_page(self) -> None:
        self.standard()
        self.board()
        page = (self.out / "agent-prs.md").read_text()
        self.assertNotRegex(page, r"(?i)per agent \|")
        self.assertIn("No rate per agent.", page)


class CommittedBoardTest(unittest.TestCase):
    def test_the_committed_page_is_the_render_of_the_committed_json(self) -> None:
        js, md = SCOREBOARD / "agent-prs.json", SCOREBOARD / "agent-prs.md"
        if not js.exists():
            self.skipTest("no board committed yet")
        board = json.loads(js.read_text(encoding="utf-8"))
        self.assertEqual(md.read_text(encoding="utf-8"), ap.render(board))
        self.assertEqual([r["id"] for r in board["rows"]], [p["id"] for p in CORPUS["pulls"]])
        for row, entry in zip(board["rows"], CORPUS["pulls"]):
            self.assertEqual(ap.row_flaw(row, entry), "", entry["id"])
        self.assertEqual(ap.control_flaw(board["control"]), "")
        self.assertEqual(board["summary"], ap.summary(board["rows"]))
        self.assertRegex(board["run"], r"^https://github\.com/nicolaguglielmi/lights-out/actions/runs/\d+$")


# --- the workflow (§8) ----------------------------------------------------


class WorkflowTest(unittest.TestCase):
    def setUp(self) -> None:
        self.text = WORKFLOW.read_text(encoding="utf-8")
        self.doc = yaml.safe_load(self.text)
        self.on = self.doc.get("on", self.doc.get(True))
        self.jobs = self.doc["jobs"]

    def steps(self):
        for job in self.jobs.values():
            yield from job.get("steps") or []

    def test_every_job_runs_on_the_literal_github_runner(self) -> None:
        for name, job in self.jobs.items():
            self.assertEqual(job["runs-on"], "ubuntu-latest", name)

    def test_run_by_hand_and_a_branch_push_runs_the_control_alone(self) -> None:
        self.assertEqual(set(self.on), {"workflow_dispatch", "push"})
        self.assertFalse({"pull_request", "pull_request_target"} & set(self.on))
        self.assertNotIn("schedule", self.on)
        self.assertEqual(self.on["push"]["branches-ignore"], ["main"])
        listing = "\n".join(s.get("run", "") for s in self.jobs["list"]["steps"])
        self.assertIn('[ "$EVENT" = workflow_dispatch ] || ONLY=control', listing)

    def test_the_board_waits_for_a_dispatch_of_the_whole_corpus(self) -> None:
        cond = self.jobs["board"]["if"]
        self.assertIn("github.event_name == 'workflow_dispatch'", cond)
        self.assertIn("inputs.only == 'all'", cond)

    def test_permissions_are_contents_read_and_no_job_widens_them(self) -> None:
        self.assertEqual(self.doc["permissions"], {"contents": "read"})
        for name, job in self.jobs.items():
            self.assertNotIn("permissions", job, name)

    def test_every_checkout_drops_its_credentials(self) -> None:
        for s in self.steps():
            if str(s.get("uses", "")).startswith("actions/checkout@"):
                self.assertIs(s["with"]["persist-credentials"], False)

    def test_no_secret_or_token_in_any_job(self) -> None:
        self.assertNotIn("secrets.", self.text)
        self.assertNotIn("GITHUB_TOKEN", self.text)
        self.assertNotIn("github.token", self.text)

    def test_actions_are_pinned_to_full_shas(self) -> None:
        for s in self.steps():
            if "uses" in s:
                self.assertRegex(s["uses"], r"^[\w.-]+/[\w.-]+@[0-9a-f]{40}$")

    def test_fail_fast_is_off_and_the_job_has_a_ceiling(self) -> None:
        self.assertIs(self.jobs["measure"]["strategy"]["fail-fast"], False)
        self.assertGreaterEqual(self.jobs["measure"]["timeout-minutes"] * 60, ap.INIT_BUDGET + ap.GATES_BUDGET)

    def test_no_expression_interpolated_into_a_run(self) -> None:
        for s in self.steps():
            self.assertNotIn("${{", s.get("run", ""), s.get("name"))


class CommandLineTest(unittest.TestCase):
    def test_measure_refuses_outside_a_github_runner(self) -> None:
        env = {k: v for k, v in os.environ.items() if k != "GITHUB_ACTIONS"}
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.run(
                [sys.executable, "-B", str(DRIVER), "measure", "control", "--work", tmp, "--out", tmp],
                capture_output=True, text=True, check=False, env=env,
            )
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(proc.stdout, "NO-GO: measure — it runs third-party code in containers: GitHub runners only\n")

    def test_a_control_that_does_not_pass_fails_its_own_job(self) -> None:
        row = stopped_row(ap.CONTROL_ENTRY)
        self.assertEqual(ap.measured("control", row), (1, "NO-GO: measure — control: init stopped"))
        self.assertEqual(ap.measured("control", good_row(ap.CONTROL_ENTRY))[0], 0)

    def test_a_pull_request_is_measured_whatever_its_gates_said(self) -> None:
        entry = CORPUS3["pulls"][0]
        rc, line = ap.measured(entry["id"], stopped_row(entry))
        self.assertEqual(rc, 0)
        self.assertTrue(line.startswith(f"GO: measure — {entry['id']}: init stopped; risk not-run"), line)

    def test_pin(self) -> None:
        for what in ("package", "image"):
            proc = subprocess.run([sys.executable, "-B", str(DRIVER), "pin", what], capture_output=True, text=True, check=False)
            self.assertEqual(proc.stdout.strip(), CORPUS["judged_by"][what])

    def test_the_github_client_is_read_only(self) -> None:
        source = DRIVER.read_text(encoding="utf-8")
        self.assertNotRegex(source, r"mutation\s*[({]|-X\s*(?:POST|PUT|PATCH|DELETE)|--method")
        gh = ap.GitHub()
        with mock.patch.object(ap.subprocess, "run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, '{"merge_base_commit": {"sha": "abc"}}', "")
            self.assertEqual(gh.merge_base("o/r", "a", "b"), "abc")
            self.assertEqual(run.call_args[0][0], ["gh", "api", "repos/o/r/compare/a...b"])


if __name__ == "__main__":
    unittest.main()
