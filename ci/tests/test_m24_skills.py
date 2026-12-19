"""M24's dev-worker leg, ROLE_SKILLS off against on (docs/adr/0144 §8, amendment A1).

Spec: the ten tenacity tickets of docs/scoreboard/m24-tenacity.json, in M24's
order (03 05 01 04 02 from base b, 06 08 07 09 10 from base c), rebuilt on a
runner from upstream tenacity and two text diffs whose sha256 and resulting
trees the manifest pins; both legs on the same pair (profiles/providers.json,
no model id in the driver), PROFILE=l1, ROLE_SKILLS=off and on, under the
spend budgets given; a merge comes home before the next ticket; the leg runs
on a GitHub runner only; the comparison prints one line, merged, TOKEN_BUDGET
stops and ledger USD for each leg, and is NO-GO when a leg is missing or the
two did not run the same thing; the workflow is manual only, reads the key of
the provider picked into the leg step alone, and drops its credentials.

The driver is loaded from its path; prepare runs against a real temporary
git repository standing in for upstream: no network, no container engine.
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import yaml

ROOT = Path(__file__).resolve().parents[2]
DRIVER = ROOT / ".github/m24_skills.py"
WORKFLOW = ROOT / ".github/workflows/m24-skills.yml"
SCOREBOARD = ROOT / "docs/scoreboard/m24-tenacity.json"
PROVIDERS = ROOT / "profiles/providers.json"
ADR = ROOT / "docs/adr/0144-vendored-engineering-skills-for-coding-roles.md"


def _load():
    keep, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        spec = importlib.util.spec_from_file_location("m24_skills_under_test", DRIVER)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.dont_write_bytecode = keep


m24 = _load()
GIT_ENV = {
    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
}


def run_main(*argv: str) -> tuple[int, str]:
    out = io.StringIO()
    with redirect_stdout(out):
        rc = m24.main(list(argv))
    return rc, out.getvalue()


# --- the manifest ---------------------------------------------------------


class ManifestTest(unittest.TestCase):
    def setUp(self) -> None:
        self.m = m24.load_manifest()

    def test_the_ten_tickets_in_m24s_order(self) -> None:
        self.assertEqual(
            [t for _, t in m24.tickets(self.m)],
            [f"tenacity-{n}" for n in ("03", "05", "01", "04", "02", "06", "08", "07", "09", "10")],
        )
        self.assertEqual([b for b, _ in m24.tickets(self.m)], ["b"] * 5 + ["c"] * 5)

    def test_the_same_tickets_as_the_scoreboard(self) -> None:
        board = json.loads(SCOREBOARD.read_text(encoding="utf-8"))
        self.assertEqual({r["ticket"] for r in board["rows"]}, {t for _, t in m24.tickets(self.m)})

    def test_the_bases_are_the_scoreboards_bases(self) -> None:
        scope = json.loads(SCOREBOARD.read_text(encoding="utf-8"))["scope"]
        for base in self.m["bases"]:
            self.assertIn(base["was"][:7], scope)

    def test_upstream_and_its_licence(self) -> None:
        self.assertEqual(self.m["upstream"], "https://github.com/jd/tenacity.git")
        self.assertEqual(self.m["license"], "Apache-2.0")
        self.assertRegex(self.m["commit"], r"^[0-9a-f]{40}$")

    def test_each_diff_matches_its_pinned_sha256(self) -> None:
        for base in self.m["bases"]:
            data = (m24.M24 / base["diff"]).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), base["sha256"], base["diff"])

    def test_a_ticket_listed_twice_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad = json.loads(m24.MANIFEST.read_text(encoding="utf-8"))
            bad["bases"][1]["tickets"].append(bad["bases"][0]["tickets"][0])
            path = Path(tmp) / "m.json"
            path.write_text(json.dumps(bad), encoding="utf-8")
            with self.assertRaisesRegex(m24.Refused, "listed twice"):
                m24.load_manifest(path)


# --- prepare, against a stand-in upstream ----------------------------------


class PrepareTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.env = mock.patch.dict(os.environ, GIT_ENV)
        self.env.start()
        up = t / "upstream"
        subprocess.run(["git", "init", "-q", "-b", "main", str(up)], check=True)
        (up / "lib.py").write_text("x = 1\n", encoding="utf-8")
        self._commit(up)
        commit = self._out(up, "rev-parse", "HEAD")
        tree0 = self._out(up, "rev-parse", "HEAD^{tree}")
        (up / "lib.py").write_text("x = 2\n", encoding="utf-8")
        (up / "contract.env").write_text("K=v\n", encoding="utf-8")
        self.diff_b = self._diff(up, "b")
        tree_b = self._tree(up)
        (up / "lib.py").write_text("x = 3\n", encoding="utf-8")
        self.diff_c = self._diff(up, "c")
        tree_c = self._tree(up)
        subprocess.run(["git", "-C", str(up), "checkout", "-q", "--", "."], check=True)
        self.bases = t / "bases"
        self.bases.mkdir()
        for name, diff in (("b", self.diff_b), ("c", self.diff_c)):
            (self.bases / f"{name}.diff").write_bytes(diff)
        self.manifest = {
            "schema": m24.BASES_SCHEMA, "upstream": str(up), "commit": commit, "tree": tree0,
            "bases": [
                {"name": "b", "diff": "b.diff", "sha256": hashlib.sha256(self.diff_b).hexdigest(),
                 "tree": tree_b, "tickets": ["t-1"]},
                {"name": "c", "diff": "c.diff", "sha256": hashlib.sha256(self.diff_c).hexdigest(),
                 "tree": tree_c, "tickets": ["t-2"]},
            ],
        }
        self.upstream = up
        self.work = t / "work"

    def tearDown(self) -> None:
        self.env.stop()
        self.tmp.cleanup()

    def _out(self, repo: Path, *args: str) -> str:
        return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()

    def _commit(self, repo: Path) -> None:
        subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "c"], check=True)

    def _diff(self, repo: Path, _name: str) -> bytes:
        subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
        diff = subprocess.run(["git", "-C", str(repo), "diff", "--cached", "--full-index", "--binary", "HEAD"],
                              check=True, capture_output=True).stdout
        subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "next"], check=True)
        return diff

    def _tree(self, repo: Path) -> str:
        return self._out(repo, "rev-parse", "HEAD^{tree}")

    def test_both_bases_rebuilt_with_their_trees_and_no_remote(self) -> None:
        # upstream's history has the two later commits; prepare must start from `commit`
        repo = m24.prepare(self.work, self.manifest, str(self.upstream), self.bases)
        for base in self.manifest["bases"]:
            self.assertEqual(self._out(repo, "rev-parse", f"m24-{base['name']}^{{tree}}"), base["tree"])
        self.assertEqual(self._out(repo, "remote"), "")

    def test_a_tampered_diff_is_refused(self) -> None:
        (self.bases / "c.diff").write_bytes(self.diff_c + b"\n")
        with self.assertRaisesRegex(m24.Refused, "sha256"):
            m24.prepare(self.work, self.manifest, str(self.upstream), self.bases)

    def test_a_tree_that_differs_from_the_manifest_is_refused(self) -> None:
        self.manifest["bases"][0]["tree"] = "0" * 40
        with self.assertRaisesRegex(m24.Refused, "base b has tree"):
            m24.prepare(self.work, self.manifest, str(self.upstream), self.bases)

    def test_an_upstream_commit_with_another_tree_is_refused(self) -> None:
        self.manifest["tree"] = "0" * 40
        with self.assertRaisesRegex(m24.Refused, "upstream"):
            m24.prepare(self.work, self.manifest, str(self.upstream), self.bases)


# --- the leg's command ---------------------------------------------------------


class RequestTest(unittest.TestCase):
    def test_the_pair_comes_from_providers_json(self) -> None:
        providers = json.loads(PROVIDERS.read_text(encoding="utf-8"))["providers"]
        for name in ("gemini", "anthropic"):
            want = providers[name]
            self.assertEqual(
                m24.provider_args(name),
                [f"MODEL_PROVIDER={name}", f"MODEL={want['default_model']}", f"AGENT_HARNESS={want['default_harness']}",
                 f"DECIDE={want['decide']}"],
            )

    def test_no_model_id_in_the_driver(self) -> None:
        text = DRIVER.read_text(encoding="utf-8")
        for entry in json.loads(PROVIDERS.read_text(encoding="utf-8"))["providers"].values():
            if entry.get("default_model"):
                self.assertNotIn(entry["default_model"], text)

    def test_replay_and_unknown_providers_are_refused(self) -> None:
        for name in ("replay", "nobody"):
            with self.assertRaises(m24.Refused):
                m24.provider_args(name)

    def test_one_ticket_at_l1_with_the_switch_and_the_budgets(self) -> None:
        args = m24.request_args("tenacity-03", "on", ["MODEL_PROVIDER=gemini"], "5", "25")
        self.assertEqual(args[0], "request")
        for want in ("TICKET=tenacity-03", "PROFILE=l1", "ROLE_SKILLS=on", "MODEL_PROVIDER=gemini",
                     "SPEND_BUDGET_TICKET_USD=5", "SPEND_BUDGET_DAY_USD=25"):
            self.assertIn(want, args)
        self.assertIn("ROLE_SKILLS=off", m24.request_args("tenacity-03", "off", [], "5", "25"))

    def test_a_switch_or_budget_out_of_range_is_refused(self) -> None:
        for skills, ticket, day in (("maybe", "5", "25"), ("on", "0", "25"), ("on", "5", "-1"), ("on", "five", "25")):
            with self.assertRaises(m24.Refused):
                m24.request_args("tenacity-03", skills, [], ticket, day)


class TicketRowTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.run = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def spend(self, role: str, tin: int, tout: int, usd):
        return {"role": role, "tokens": {"input": tin, "output": tout}, "cost_usd": usd}

    def test_a_merged_ticket(self) -> None:
        doc = {"state": "main-green", "merge": {"sha": "abc"}, "attempt": 1,
               "spend": [self.spend("product", 10, 1, 0.01), self.spend("dev-worker", 1000, 50, 0.5)]}
        row = m24.ticket_row("b", "tenacity-03", doc, self.run)
        self.assertTrue(row["merged"])
        self.assertIsNone(row["stop"])
        self.assertEqual(row["dev_worker_tokens"], {"input": 1000, "output": 50})
        self.assertAlmostEqual(row["ledger_usd"], 0.51)
        self.assertFalse(row["cost_unknown"])

    def test_a_budget_stop_is_read_from_the_runs_stop_file(self) -> None:
        (self.run / "stop").write_text("TOKEN_BUDGET\n", encoding="utf-8")
        row = m24.ticket_row("b", "tenacity-04", {"state": "opened", "spend": []}, self.run)
        self.assertFalse(row["merged"])
        self.assertEqual(row["stop"], "TOKEN_BUDGET")

    def test_a_cost_the_ledger_could_not_price_is_flagged_not_counted(self) -> None:
        row = m24.ticket_row("c", "tenacity-06", {"spend": [self.spend("dev-worker", 1, 1, None)]}, self.run)
        self.assertTrue(row["cost_unknown"])
        self.assertEqual(row["ledger_usd"], 0)
        self.assertEqual(row["state"], "none")

    def test_a_timeout_is_the_stop_when_the_run_left_none(self) -> None:
        row = m24.ticket_row("c", "tenacity-07", {}, self.run, note="timeout")
        self.assertEqual(row["stop"], "timeout")


class LegGuardTest(unittest.TestCase):
    def test_outside_a_github_runner_the_leg_refuses_in_one_line(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"GITHUB_ACTIONS": ""}):
            rc, out = run_main("leg", "--skills", "on", "--provider", "gemini", "--work", tmp, "--out", tmp)
            self.assertEqual(os.listdir(tmp), [])
        self.assertEqual(rc, 1)
        self.assertEqual(len(out.splitlines()), 1)
        self.assertTrue(out.startswith("NO-GO: m24-leg — "))


class RunLegTest(unittest.TestCase):
    """The leg's order of work, with ./go and git recorded instead of run."""

    def test_order_switch_and_a_merge_home_before_the_next_ticket(self) -> None:
        calls: list[tuple] = []

        class FakeTower:
            def __init__(self, _log):
                self.log = io.StringIO()
                self.out = "[spend] day 1.00\n"

            def go(self, *args, timeout=None):
                calls.append(("go", *args))
                return 2, ""

            def attach(self, repo):
                calls.append(("attach",))

        merged = {"tenacity-03", "tenacity-06"}

        def doc(_state, ticket):
            return {"state": "main-green", "merge": {"sha": "f" * 40}} if ticket in merged else {"state": "opened"}

        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            (t / "work/tenacity/.git").mkdir(parents=True)
            ns = mock.Mock(work=t / "work", out=t / "out", skills="on", provider="gemini", ticket_usd="5", day_usd="25")
            with mock.patch.object(m24, "Tower", FakeTower), \
                 mock.patch.object(m24, "_git", side_effect=lambda repo, *a, **k: calls.append(("git", *a)) or ""), \
                 mock.patch.object(m24, "ticket_document", side_effect=doc), \
                 mock.patch.object(m24, "ROOT", t):
                result = m24.run_leg(ns, m24.load_manifest())
            self.assertEqual((t / "out/spend.txt").read_text(encoding="utf-8"), "[spend] day 1.00\n")

        requests = [c for c in calls if c[:2] == ("go", "request")]
        self.assertEqual([c[2] for c in requests], [f"TICKET={x}" for _, x in m24.tickets(m24.load_manifest())])
        for c in requests:
            self.assertIn("ROLE_SKILLS=on", c)
            self.assertIn("PROFILE=l1", c)
        i03 = calls.index(next(c for c in requests if "TICKET=tenacity-03" in c))
        self.assertEqual(calls[i03 + 1], ("git", "fetch", "-q", m24.CODE_HOST_REPO, "main"))
        self.assertEqual(calls[i03 + 2], ("git", "merge", "-q", "--ff-only", "FETCH_HEAD"))
        self.assertEqual(calls[i03 + 3], ("attach",))
        i05 = calls.index(next(c for c in requests if "TICKET=tenacity-05" in c))
        self.assertEqual(calls[i05 + 1][:2], ("go", "request"), "no merge, no bring-home")
        i06 = calls.index(next(c for c in requests if "TICKET=tenacity-06" in c))
        self.assertEqual(calls[i06 - 2], ("git", "checkout", "-q", "-B", "main", "m24-c"))
        self.assertEqual(calls[i06 - 1], ("attach",))
        self.assertEqual(sum(1 for r in result["rows"] if r["merged"]), 2)
        self.assertEqual(result["skills"], "on")


# --- the comparison ----------------------------------------------------------


def leg(skills: str, merged: list[bool], stops: list, usd: float, pair=None) -> dict:
    rows = []
    for i, (m, s) in enumerate(zip(merged, stops)):
        rows.append({"ticket": f"tenacity-{i:02d}", "merged": m, "stop": s, "ledger_usd": usd / len(merged),
                     "cost_unknown": False, "dev_worker_tokens": {"input": 100, "output": 10}})
    return {"schema": m24.SCHEMA, "skills": skills, "pair": pair or ["MODEL_PROVIDER=gemini"],
            "bases": {"b": "t1"}, "rows": rows}


class CompareTest(unittest.TestCase):
    def test_one_go_line_with_both_legs_side_by_side(self) -> None:
        off = leg("off", [True, True, False], [None, None, "TOKEN_BUDGET"], 3.0)
        on = leg("on", [True, True, True], [None, None, None], 3.3)
        rc, line, doc = m24.compare({"off": off, "on": on})
        self.assertEqual(rc, 0)
        self.assertEqual(
            line,
            "GO: m24-skills — off 2/3 merged, 1 at TOKEN_BUDGET, $3.00 ledger; on 3/3 merged, 0 at TOKEN_BUDGET, $3.30 ledger",
        )
        self.assertEqual(doc["totals"]["off"]["token_budget"], 1)
        self.assertEqual(len(doc["per_ticket"]), 3)

    def test_a_missing_leg_is_no_go(self) -> None:
        rc, line, _ = m24.compare({"off": leg("off", [True], [None], 1.0)})
        self.assertEqual(rc, 1)
        self.assertEqual(line, "NO-GO: m24-skills — the on leg left no leg.json")

    def test_legs_that_ran_different_tickets_or_pairs_are_not_compared(self) -> None:
        off = leg("off", [True, True], [None, None], 1.0)
        on = leg("on", [True], [None], 1.0)
        self.assertIn("same tickets", m24.compare({"off": off, "on": on})[1])
        on = leg("on", [True, True], [None, None], 1.0, pair=["MODEL_PROVIDER=anthropic"])
        self.assertIn("same pair", m24.compare({"off": off, "on": on})[1])

    def test_a_leg_with_no_ticket_is_no_go(self) -> None:
        off = leg("off", [True], [None], 1.0)
        empty = {"schema": m24.SCHEMA, "skills": "on", "rows": []}
        rc, line, _ = m24.compare({"off": off, "on": empty})
        self.assertEqual(rc, 1)
        self.assertIn("no ticket ran", line)

    def test_compare_reads_the_artifacts_and_prints_exactly_one_line(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            legs = Path(tmp) / "legs"
            for s, merged in (("off", [True, False]), ("on", [True, True])):
                (legs / f"leg-{s}").mkdir(parents=True)
                (legs / f"leg-{s}" / "leg.json").write_text(json.dumps(leg(s, merged, [None, None], 2.0)), encoding="utf-8")
            rc, out = run_main("compare", "--legs", str(legs), "--out", str(Path(tmp) / "c"))
            self.assertEqual(rc, 0)
            self.assertEqual(len(out.splitlines()), 1)
            self.assertNotIn("\x1b", out)
            saved = json.loads((Path(tmp) / "c" / "comparison.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["line"], out.strip())


# --- the crossed review (docs/adr/0145 §7, stage 2) ---------------------------
#
# Spec: every diff the gates passed in the legs' artifacts is reviewed by each
# provider (two or more) as test-reviewer, on identical input (the ticket and
# the diff, no commit message); the review stops at a spend cap; the diffs the
# reviewers disagree on go to a blind sheet with the reasons as X and Y in an
# order drawn per diff, the vendors in a separate key; one line on stdout.

PATCH = ("From abc Mon Sep 17 00:00:00 2001\nFrom: lights-out-crew <crew@lights-out.invalid>\n"
         "Subject: [PATCH] written by a model\n\nMessage body.\n---\n a.py | 1 +\n\n"
         "diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -0,0 +1 @@\n+x = 1\n-- \n2.43.0\n")


def crossed_leg(root: Path, provider: str, skills: str, tickets: dict[str, str]) -> Path:
    """A leg artifact: tickets maps id to its gates verdict, GO with a patch or NO-GO without."""
    d = root / f"{provider}-leg-{skills}"
    rows = []
    for t, verdict in tickets.items():
        doc = {"ci": {"verdict": verdict}}
        if verdict == "GO":
            doc["task"] = {"patch": {"text": PATCH.replace("x = 1", f"x = '{t}'"), "truncated": False}}
        (d / "runs" / t).mkdir(parents=True)
        (d / "runs" / t / "ticket.json").write_text(json.dumps(doc), encoding="utf-8")
        rows.append({"ticket": t, "merged": verdict == "GO", "stop": None, "ledger_usd": 0.1,
                     "cost_unknown": False, "dev_worker_tokens": {"input": 1, "output": 1}})
    leg_doc = {"schema": m24.SCHEMA, "skills": skills, "provider": provider, "run": "1", "rows": rows}
    (d / "leg.json").write_text(json.dumps(leg_doc), encoding="utf-8")
    return d


class CrossedTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.texts = {"tenacity-01": "# ticket one\n", "tenacity-02": "# ticket two\n"}
        self.seen: list[tuple[str, str, str]] = []

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def fake(self, verdicts: dict[str, str], usd_tokens: int = 1000):
        def call(*, provider: str, model: str, ticket: str, diff: str) -> dict:
            self.seen.append((provider, ticket, diff))
            return {"model": model, "verdict": verdicts[provider], "reason": f"because, reason {len(provider)}",
                    "tokens": {"input": usd_tokens, "output": 0}}
        return call

    def run_crossed(self, legs: list[Path], call, max_usd: str = "10") -> tuple[int, str, Path]:
        out = self.root / "out"
        with mock.patch.object(m24, "ticket_texts", return_value=self.texts), \
                mock.patch.object(m24, "live_reviewer", return_value=call):
            rc, stdout = run_main("crossed", "--legs", *map(str, legs), "--out", str(out),
                                  "--max-usd", max_usd, "--day", "2026-12-19")
        return rc, stdout, out

    def test_the_ten_tickets_texts_come_from_the_bases_diffs(self) -> None:
        texts = m24.ticket_texts()
        self.assertEqual(sorted(texts), [f"tenacity-{n:02d}" for n in range(1, 11)])
        self.assertTrue(all(t.startswith(f"# {k}") for k, t in texts.items()))

    def test_the_diff_carries_no_commit_message_or_signature(self) -> None:
        diff = m24.patch_diff(PATCH)
        self.assertTrue(diff.startswith("diff --git a/a.py b/a.py\n"))
        self.assertNotIn("written by a model", diff)
        self.assertNotIn("lights-out-crew", diff)
        self.assertNotIn("2.43.0", diff)

    def test_only_gates_passed_diffs_with_their_authors(self) -> None:
        legs = [crossed_leg(self.root, "gemini", "off", {"tenacity-01": "GO", "tenacity-02": "NO-GO"}),
                crossed_leg(self.root, "anthropic", "on", {"tenacity-02": "GO"})]
        cases = m24.crossed_cases(legs, self.texts)
        self.assertEqual([(c["id"], c["author"]) for c in cases],
                         [("gemini-off-tenacity-01", "gemini"), ("anthropic-on-tenacity-02", "anthropic")])

    def test_each_provider_reviews_each_diff_on_identical_input(self) -> None:
        legs = [crossed_leg(self.root, "gemini", "off", {"tenacity-01": "GO", "tenacity-02": "GO"})]
        rc, out, d = self.run_crossed(legs, self.fake({"gemini": "APPROVED", "anthropic": "APPROVED"}))
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(out.splitlines()), 1)
        self.assertTrue(out.startswith("GO: m24-crossed — 2/2 diffs reviewed by 2, 2 agree, 0 discordant"))
        by_case: dict[tuple[str, str], set[str]] = {}
        for provider, ticket, diff in self.seen:
            by_case.setdefault((ticket, diff), set()).add(provider)
        self.assertEqual(list(by_case.values()), [{"gemini", "anthropic"}] * 2)

    def test_a_disagreement_goes_to_a_blind_sheet_and_the_vendors_to_a_key(self) -> None:
        legs = [crossed_leg(self.root, "gemini", "off", {"tenacity-01": "GO"})]
        rc, out, d = self.run_crossed(legs, self.fake({"gemini": "APPROVED", "anthropic": "CHANGES-REQUESTED"}))
        self.assertEqual(rc, 0, out)
        self.assertIn("1 discordant (1 approved by the author's vendor only)", out)
        sheet = (d / "adjudication.md").read_text(encoding="utf-8")
        for name in ("gemini", "anthropic", "claude", "sonnet", "flash"):
            self.assertNotIn(name, sheet.lower())
        self.assertIn("### Reviewer X:", sheet)
        self.assertIn("### Reviewer Y:", sheet)
        key = json.loads((d / "key.json").read_text(encoding="utf-8"))
        self.assertEqual(key["diff-1"]["case"], "gemini-off-tenacity-01")
        self.assertEqual({key["diff-1"]["X"], key["diff-1"]["Y"]}, {"gemini", "anthropic"})

    def test_the_blind_order_is_drawn_per_diff_and_reproducible(self) -> None:
        orders = {tuple(m24.blind_order("s", f"case-{n}", ["gemini", "anthropic"])) for n in range(20)}
        self.assertEqual(len(orders), 2)
        self.assertEqual(m24.blind_order("s", "case-1", ["gemini", "anthropic"]),
                         m24.blind_order("s", "case-1", ["anthropic", "gemini"]))

    def test_the_cap_stops_the_review_in_one_no_go_line(self) -> None:
        legs = [crossed_leg(self.root, "gemini", "off", {"tenacity-01": "GO", "tenacity-02": "GO"})]
        # 1,000,000 input tokens at Gemini's list input price is more than the cap of $0.50.
        rc, out, d = self.run_crossed(legs, self.fake({"gemini": "APPROVED", "anthropic": "APPROVED"},
                                                      usd_tokens=1_000_000), max_usd="0.5")
        self.assertEqual(rc, 1)
        self.assertEqual(len(out.splitlines()), 1)
        self.assertIn("NO-GO: m24-crossed — the cap of $0.50 was reached", out)
        self.assertEqual(len(self.seen), 1)
        self.assertTrue((d / "crossed.json").is_file())

    def test_a_failed_call_is_recorded_and_the_review_goes_on(self) -> None:
        legs = [crossed_leg(self.root, "gemini", "off", {"tenacity-01": "GO", "tenacity-02": "GO"})]
        works = self.fake({"gemini": "APPROVED", "anthropic": "APPROVED"})

        def flaky(**kw: object) -> dict:
            if kw["provider"] == "gemini" and "tenacity-01" in str(kw["diff"]):
                raise RuntimeError("504 DEADLINE_EXCEEDED")
            return works(**kw)

        rc, out, d = self.run_crossed(legs, flaky)
        self.assertEqual(rc, 1)
        self.assertEqual(len(out.splitlines()), 1)
        self.assertIn("NO-GO: m24-crossed — 1 diff(s) without both verdicts; rerun to resume", out)
        self.assertEqual(len(self.seen), 3)
        doc = json.loads((d / "crossed.json").read_text(encoding="utf-8"))
        self.assertEqual(doc["rows"][0]["reviews"]["gemini"]["verdict"], "error")

    def test_a_rerun_calls_only_what_has_no_verdict_yet(self) -> None:
        legs = [crossed_leg(self.root, "gemini", "off", {"tenacity-01": "GO", "tenacity-02": "GO"})]
        works = self.fake({"gemini": "APPROVED", "anthropic": "CHANGES-REQUESTED"})

        def flaky(**kw: object) -> dict:
            if kw["provider"] == "gemini" and "tenacity-01" in str(kw["diff"]):
                raise RuntimeError("504 DEADLINE_EXCEEDED")
            return works(**kw)

        self.run_crossed(legs, flaky)
        self.seen.clear()
        rc, out, d = self.run_crossed(legs, works)
        self.assertEqual(rc, 0, out)
        self.assertEqual([(p, "tenacity-01" in diff) for p, _, diff in self.seen], [("gemini", True)])
        self.assertIn("2/2 diffs reviewed by 2", out)
        journal = (d / "journal.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(journal), 5)

    def test_fewer_than_two_live_providers_is_refused(self) -> None:
        legs = [crossed_leg(self.root, "gemini", "off", {"tenacity-01": "GO"})]
        for providers in ("gemini", "gemini,replay"):
            with mock.patch.object(m24, "ticket_texts", return_value=self.texts):
                rc, out = run_main("crossed", "--legs", str(legs[0]), "--out", str(self.root / "o"),
                                   "--max-usd", "1", "--providers", providers)
            self.assertEqual(rc, 1)
            self.assertIn("NO-GO: m24-crossed — providers", out)


# --- the workflow --------------------------------------------------------------


class WorkflowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.doc = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
        cls.jobs = cls.doc["jobs"]
        cls.on = cls.doc["on"] if "on" in cls.doc else cls.doc[True]

    def steps(self):
        for name, job in self.jobs.items():
            for step in job.get("steps") or []:
                yield name, step

    def test_manual_only(self) -> None:
        self.assertEqual(set(self.on), {"workflow_dispatch"})

    def test_permissions_read_and_checkouts_drop_credentials(self) -> None:
        self.assertEqual(self.doc["permissions"], {"contents": "read"})
        for name, job in self.jobs.items():
            self.assertNotIn("permissions", job, name)
            self.assertEqual(job.get("runs-on"), "ubuntu-latest", name)
        checkouts = [s for _, s in self.steps() if str(s.get("uses", "")).startswith("actions/checkout@")]
        self.assertTrue(checkouts)
        for step in checkouts:
            self.assertIs(step.get("with", {}).get("persist-credentials"), False)

    def test_actions_are_pinned_to_full_shas(self) -> None:
        for _, step in self.steps():
            if "uses" in step:
                self.assertRegex(str(step["uses"]), r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")

    def test_two_legs_off_and_on_then_one_comparison(self) -> None:
        legjob = self.jobs["leg"]
        self.assertEqual(legjob["strategy"]["matrix"], {"skills": ["off", "on"]})
        self.assertIs(legjob["strategy"]["fail-fast"], False)
        self.assertLess(legjob["timeout-minutes"], 360)
        self.assertEqual(self.jobs["compare"]["needs"], "leg")

    def test_the_key_reaches_the_leg_step_alone(self) -> None:
        with_secret = [(n, s) for n, s in self.steps() if "secrets." in json.dumps(s)]
        self.assertEqual(len(with_secret), 1)
        job, step = with_secret[0]
        self.assertEqual(job, "leg")
        self.assertIn("m24_skills.py leg", step["run"])
        env = step["env"]
        self.assertIn("inputs.provider == 'gemini'", env["GEMINI_API_KEY"])
        self.assertIn("inputs.provider == 'anthropic'", env["ANTHROPIC_API_KEY"])
        for name, job_doc in self.jobs.items():
            self.assertNotIn("secrets.", json.dumps(job_doc.get("env", {})), name)

    def test_no_expression_interpolated_into_a_run(self) -> None:
        for _, step in self.steps():
            if "run" in step:
                self.assertNotIn("${{", step["run"])


class AdrTest(unittest.TestCase):
    def test_adr_0144_names_the_workflow_and_keeps_the_switch_off(self) -> None:
        text = ADR.read_text(encoding="utf-8")
        self.assertIn(".github/workflows/m24-skills.yml", text)
        self.assertIn("A1", text)
        for level in ("l0", "l1", "l2", "l3"):
            env = (ROOT / "profiles" / f"{level}.env").read_text(encoding="utf-8")
            self.assertIn("ROLE_SKILLS=off", env)


if __name__ == "__main__":
    unittest.main()
