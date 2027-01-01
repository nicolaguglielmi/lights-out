"""Tests for the cost and the budget, written from docs/adr/0083, never from
the implementation: the ADR's price table, report fixture and budget cases.
The burn, the day's projection and a failed attempt's run in the ledger are
docs/adr/0087's (§1, §3), by hand from that ADR.
"""

import contextlib
import io
import json
import os
import re
import subprocess  # nosec B404 - the scripts under test
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from core import cmd_util, spend, tower

REPO = Path(__file__).resolve().parents[2]

PRICES = {"prices": [
    {"provider": "prov", "model": "model-a", "input": 1.00, "output": 5.00,
     "source": "https://example.invalid/a", "checked": "2026-11-12"},
    {"provider": "prov", "model": "model-b", "input": 0.75, "output": 3.75, "until": "2026-12-31",
     "source": "https://example.invalid/b", "checked": "2026-11-12"},
    {"provider": "prov", "model": "model-b", "input": 1.50, "output": 7.50, "from": "2027-01-01",
     "source": "https://example.invalid/b", "checked": "2026-11-12"},
]}


def run(model, tin=None, tout=None, **more):
    out = {"harness": "h", "provider": "prov", "model": model, "replayed": False}
    if tin is not None or tout is not None:
        out["tokens"] = {"input": tin, "output": tout, "total": (tin or 0) + (tout or 0)}
    out.update(more)
    return out


class Cost(unittest.TestCase):
    """§1-§2."""

    def setUp(self):
        self.prices = spend.parse_prices(PRICES)

    def cost(self, r, day="2026-11-12"):
        return spend.cost(r, self.prices, day)

    def test_input_and_output_at_the_price(self):
        self.assertEqual(self.cost(run("model-a", 2_000_000, 100_000)), (2.5, None))

    def test_the_period_of_the_day(self):
        self.assertEqual(self.cost(run("model-b", 1_000_000, 1_000_000), "2026-12-31"), (4.5, None))
        self.assertEqual(self.cost(run("model-b", 1_000_000, 1_000_000), "2027-01-01"), (9.0, None))

    def test_a_replayed_run_costs_nothing(self):
        self.assertEqual(self.cost(run("model-z", 5, 5, replayed=True)), (0, None))

    def test_no_price_is_unknown_naming_the_model(self):
        usd, why = self.cost(run("model-z", 100, 10))
        self.assertIsNone(usd)
        self.assertIn("prov/model-z", why)

    def test_no_tokens_is_unknown(self):
        usd, why = self.cost(run("model-a"))
        self.assertIsNone(usd)
        self.assertTrue(why)

    def test_a_network_is_the_sum_of_its_members(self):
        net = {"harness": "network", "model": "model-a", "replayed": False,
               "members": [run("model-a", 1_000_000, 0), run("model-a", 0, 100_000)]}
        self.assertEqual(self.cost(net), (1.5, None))
        net["members"].append(run("model-z", 1, 1))
        usd, why = self.cost(net)
        self.assertIsNone(usd)
        self.assertIn("model-z", why)


class CommittedTable(unittest.TestCase):
    """§1: every committed price has its source and the day it was read."""

    def test_every_entry_is_complete_and_no_periods_overlap(self):
        with open(REPO / "profiles" / "prices.json", encoding="utf-8") as fh:
            table = json.load(fh)
        entries = table["prices"]
        self.assertTrue(entries)
        for e in entries:
            for key in ("provider", "model", "input", "output", "source", "checked"):
                self.assertIn(key, e)
            self.assertGreaterEqual(e["input"], 0)
            self.assertGreaterEqual(e["output"], 0)
            self.assertTrue(e["source"].startswith("https://"), e["source"])
            self.assertRegex(e["checked"], r"^\d{4}-\d{2}-\d{2}$")
        spend.parse_prices(table)  # the reader accepts it
        by_model = {}
        for e in entries:
            by_model.setdefault((e["provider"], e["model"]), []).append((e.get("from") or "0000-00-00",
                                                                         e.get("until") or "9999-99-99"))
        for periods in by_model.values():
            periods.sort()
            for (_, end), (start, _) in zip(periods, periods[1:]):
                self.assertLess(end, start)


def entry(step, role, model, tin, tout, secs, at, attempt=1, replayed=False, prices=None):
    prices = prices or spend.parse_prices(PRICES)
    r = run(model, tin, tout, replayed=replayed, duration_s=secs, role=role)
    usd, why = spend.cost(r, prices, at[:10])
    return {"step": step, "attempt": attempt, "role": role, "harness": "h", "provider": "prov", "model": model,
            "replayed": replayed, "tokens": r.get("tokens"), "duration_s": secs, "cost_usd": usd,
            "cost_unknown": why, "at": at}


def h(*ats):
    return [{"step": "x", "state": "y", "at": at} for at in ats]


DOCS = {
    "0201": {"id": "0201", "history": h("2026-11-10T09:00:00Z", "2026-11-11T10:00:00Z"), "spend": [
        entry("assign", "dev-worker", "model-a", 2_000_000, 100_000, 300, "2026-11-10T10:00:00Z"),
        entry("review", "test-reviewer", "model-a", 400_000, 20_000, 60, "2026-11-10T10:10:00Z"),
        entry("rework", "dev-worker", "model-a", 1_000_000, 40_000, 200, "2026-11-11T09:00:00Z", attempt=2),
    ]},
    "0202": {"id": "0202", "history": h("2026-11-11T11:00:00Z", "2026-11-11T12:30:00Z"), "spend": [
        entry("assign", "dev-worker", "model-z", 100, 10, 50, "2026-11-11T12:00:00Z"),
        entry("review", "test-reviewer", "model-a", 10, 10, 5, "2026-11-11T12:05:00Z", replayed=True),
    ]},
}


class Report(unittest.TestCase):
    """§5 and the ADR's two documents, by hand."""

    def setUp(self):
        self.got = spend.report(DOCS)

    def check(self, row, usd, runs, unknown, **more):
        self.assertAlmostEqual(row["cost_usd"], usd)
        self.assertEqual((row["runs"], row["unknown"]), (runs, unknown))
        for key, value in more.items():
            self.assertEqual(row[key], value, key)

    def test_per_ticket(self):
        self.check(self.got["tickets"]["0201"], 4.20, 3, 0, agent_s=560, elapsed_s=90000)
        self.check(self.got["tickets"]["0202"], 0.0, 2, 1, agent_s=50, elapsed_s=5400)

    def test_per_role(self):
        self.check(self.got["roles"]["dev-worker"], 3.70, 3, 1, agent_s=550)
        self.check(self.got["roles"]["test-reviewer"], 0.50, 2, 0, agent_s=60)

    def test_per_day(self):
        self.check(self.got["days"]["2026-11-10"], 3.00, 2, 0)
        self.check(self.got["days"]["2026-11-11"], 1.20, 3, 1)

    def test_in_all(self):
        self.check(self.got["total"], 4.20, 5, 1)


class Budget(unittest.TestCase):
    """§4: at or over a limit, or any unknown cost under one, stops."""

    def limits(self, ticket="", day=""):
        return spend.parse_limits(f"SPEND_BUDGET_TICKET_USD={ticket}\nSPEND_BUDGET_DAY_USD={day}\n")

    def test_the_ticket_limit(self):
        mine = DOCS["0201"]["spend"]
        line = spend.stop(mine, [], self.limits(ticket="4.20"))
        self.assertIn("SPEND_BUDGET_TICKET_USD", line)
        self.assertEqual(spend.stop(mine, [], self.limits(ticket="4.21")), "")

    def test_the_day_limit_counts_only_the_day(self):
        docs = {"0201": DOCS["0201"]}
        today = spend.on_day(docs, "2026-11-11")
        self.assertEqual(len(today), 1)
        self.assertIn("SPEND_BUDGET_DAY_USD", spend.stop([], today, self.limits(day="1.20")))
        self.assertEqual(spend.stop([], today, self.limits(day="1.21")), "")

    def test_an_unknown_cost_stops_either_limit(self):
        mine = DOCS["0202"]["spend"]
        today = spend.on_day(DOCS, "2026-11-11")
        self.assertIn("unknown", spend.stop(mine, [], self.limits(ticket="100")))
        self.assertIn("unknown", spend.stop([], today, self.limits(day="100")))

    def test_empty_limits_never_stop(self):
        self.assertEqual(spend.stop(DOCS["0202"]["spend"], spend.on_day(DOCS, "2026-11-11"), self.limits()), "")

    def test_a_malformed_limit_is_refused_by_name(self):
        for bad in ("x", "0", "-1"):
            with self.assertRaises(ValueError) as caught:
                self.limits(day=bad)
            self.assertIn("SPEND_BUDGET_DAY_USD", str(caught.exception))


STUBS = {
    "adapters/stub-state/get.sh": 'f="state/$1.$2.json"\n[ -f "$f" ] || exit 1\ncat "$f"\n',
    "adapters/stub-state/put.sh": 'cat > "state/$1.$2.json"\n',
    "adapters/stub-bus/publish.sh": 'printf \'%s\\n\' "$1" >> bus.log\n',
}
ENV = {"STATE_STORE": "stub-state", "EVENT_BUS": "stub-bus", "TOWER_STEPS": "steps"}


class Tower(unittest.TestCase):
    """§3 and §4, through core/tower.py in a temp root."""

    def setUp(self):
        self._cwd = os.getcwd()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        for path, body in STUBS.items():
            (self.root / path).parent.mkdir(parents=True, exist_ok=True)
            (self.root / path).write_text("set -eu\n" + body)
        for d in ("state", "steps", "profiles", "policy", "tickets"):
            (self.root / d).mkdir()
        (self.root / "profiles" / "prices.json").write_text(json.dumps(PRICES))
        os.chdir(self.root)

    def tearDown(self):
        os.chdir(self._cwd)
        self._tmp.cleanup()

    def tower(self, *argv):
        with contextlib.redirect_stderr(io.StringIO()):
            return tower.main(list(argv), dict(ENV))

    def put(self, doc):
        (self.root / "tickets" / f"{doc['id']}.md").write_text(f"# {doc['id']}\n")
        (self.root / "state" / f"tickets.{doc['id']}.json").write_text(json.dumps(doc))

    def doc(self, tid="0001"):
        return json.loads((self.root / "state" / f"tickets.{tid}.json").read_text())

    def policy(self, ticket="", day=""):
        (self.root / "policy" / "rework.env").write_text(
            f"REWORK_MAX_ATTEMPTS=4\nSPEND_BUDGET_TICKET_USD={ticket}\nSPEND_BUDGET_DAY_USD={day}\n")

    def step(self, name, result):
        (self.root / "steps" / f"{name}.sh").write_text(
            'printf "%s" "${SPEND_STOP:-}" > stop.txt\n' f"echo '{json.dumps(result)}'\n")

    def today_at(self):
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def test_a_step_with_three_runs_appends_three_entries_with_the_cost(self):
        self.put({"id": "0001", "state": "opened", "history": []})
        self.step("assign", {"state": "pr-opened", "attempt": 1,
                             "task": run("model-a", 2_000_000, 100_000, role="dev-worker"),
                             "review": run("model-a", 400_000, 20_000, role="test-reviewer"),
                             "product": dict(run("model-a", 1_000_000, 0), consulted=True)})
        self.assertEqual(self.tower("step", "0001", "assign"), 0)
        got = self.doc()["spend"]
        self.assertEqual([e["role"] for e in got], ["dev-worker", "test-reviewer", "product"])
        self.assertEqual([e["cost_usd"] for e in got], [2.5, 0.5, 1.0])
        self.assertEqual(got[0]["tokens"], {"input": 2_000_000, "output": 100_000, "total": 2_100_000})
        self.assertEqual((got[0]["step"], got[0]["attempt"], got[0]["model"]), ("assign", 1, "model-a"))
        self.assertRegex(got[0]["at"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
        self.assertIsNone(got[0]["cost_unknown"])

    def test_an_unpriced_run_is_recorded_with_its_reason(self):
        self.put({"id": "0001", "state": "opened", "history": []})
        self.step("assign", {"state": "pr-opened", "attempt": 1, "task": run("model-z", 1, 1, role="dev-worker")})
        self.tower("step", "0001", "assign")
        got = self.doc()["spend"][0]
        self.assertIsNone(got["cost_usd"])
        self.assertIn("model-z", got["cost_unknown"])

    def test_no_run_and_an_unconsulted_product_append_nothing(self):
        self.put({"id": "0001", "state": "requested", "history": []})
        self.step("clarify", {"state": "spec-ready", "product": dict(run("model-a", 1, 1), consulted=False)})
        self.tower("step", "0001", "clarify")
        self.assertFalse(self.doc().get("spend"))

    def test_rework_over_the_ticket_limit_gets_the_line(self):
        self.policy(ticket="1.00")
        self.put({"id": "0001", "state": "ci-failed", "attempt": 1, "history": [],
                  "spend": [entry("assign", "dev-worker", "model-a", 2_000_000, 100_000, 1, self.today_at())]})
        self.step("rework", {"state": "needs-human"})
        self.tower("step", "0001", "rework")
        self.assertIn("SPEND_BUDGET_TICKET_USD", (self.root / "stop.txt").read_text())

    def test_rework_under_the_limit_gets_no_line(self):
        self.policy(ticket="3.00")
        self.put({"id": "0001", "state": "ci-failed", "attempt": 1, "history": [],
                  "spend": [entry("assign", "dev-worker", "model-a", 2_000_000, 100_000, 1, self.today_at())]})
        self.step("rework", {"state": "pr-opened", "attempt": 2})
        self.tower("step", "0001", "rework")
        self.assertEqual((self.root / "stop.txt").read_text(), "")

    def test_assign_over_the_day_limit_stays_opened(self):
        self.policy(day="2.00")
        self.put({"id": "0002", "state": "held", "history": [],
                  "spend": [entry("assign", "dev-worker", "model-a", 2_000_000, 100_000, 1, self.today_at())]})
        self.put({"id": "0001", "state": "opened", "history": []})
        self.step("assign", {"state": "pr-opened", "attempt": 1})
        self.assertEqual(self.tower("step", "0001", "assign"), 1)
        doc = self.doc()
        self.assertEqual(doc["state"], "opened")
        self.assertIn("SPEND_BUDGET_DAY_USD", doc["history"][-1]["error"])
        self.assertFalse((self.root / "stop.txt").exists(), "the step ran")
        self.assertFalse((self.root / "bus.log").exists(), "something was published")

    def test_yesterday_does_not_count_for_the_day(self):
        self.policy(day="2.00")
        yesterday = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.put({"id": "0002", "state": "held", "history": [],
                  "spend": [entry("assign", "dev-worker", "model-a", 2_000_000, 100_000, 1, yesterday)]})
        self.put({"id": "0001", "state": "opened", "history": []})
        self.step("assign", {"state": "pr-opened", "attempt": 1})
        self.assertEqual(self.tower("step", "0001", "assign"), 0)
        self.assertEqual(self.doc()["state"], "pr-opened")


def day_docs(*runs):
    """One ticket whose ledger holds RUNS: (at, usd or None)."""
    ledger = [{"step": "assign", "attempt": 1, "role": "dev-worker", "harness": "h", "provider": "prov", "model": "model-a",
               "replayed": False, "tokens": None, "duration_s": 60, "cost_usd": usd,
               "cost_unknown": None if usd is not None else "no price", "at": at} for at, usd in runs]
    return {"0301": {"id": "0301", "history": [], "spend": ledger}}


class Burn(unittest.TestCase):
    """docs/adr/0087 §3, by hand."""

    NONE = {"SPEND_BUDGET_TICKET_USD": None, "SPEND_BUDGET_DAY_USD": None}
    DAY = day_docs(("2026-11-14T09:00:00Z", 2.0), ("2026-11-14T10:30:00Z", 1.0), ("2026-11-14T12:00:00Z", 3.0),
                   ("2026-11-13T23:00:00Z", 50.0))

    def burn(self, docs=None, day=None):
        return spend.burn(docs or self.DAY, dict(self.NONE, SPEND_BUDGET_DAY_USD=day))

    def test_three_runs_over_three_hours(self):
        b = self.burn()
        self.assertEqual((b["day"], b["first"], b["end"], b["runs"], b["unknown"]),
                         ("2026-11-14", "2026-11-14T09:00:00Z", "2026-11-14T12:00:00Z", 3, 0))
        for key, want in (("spent_usd", 6.0), ("hours", 3.0), ("per_hour_usd", 2.0), ("left_h", 12.0), ("projected_usd", 30.0)):
            self.assertAlmostEqual(b[key], want, places=6, msg=key)
        self.assertEqual(len(b["hourly"]), 24)
        self.assertEqual({i: v for i, v in enumerate(b["hourly"]) if v}, {9: 2.0, 10: 1.0, 12: 3.0})
        self.assertEqual((b["limit_usd"], b["over"]), (None, None))

    def test_the_day_limit_at_or_over(self):
        self.assertIs(self.burn(day=30.0)["over"], True)
        self.assertIs(self.burn(day=30.01)["over"], False)
        self.assertEqual(self.burn(day=30.01)["limit_usd"], 30.01)

    def test_the_day_before_never_counts(self):
        self.assertAlmostEqual(self.burn()["spent_usd"], 6.0)

    def test_an_unknown_run_is_counted_not_priced_and_named(self):
        docs = day_docs(("2026-11-14T09:00:00Z", 2.0), ("2026-11-14T12:00:00Z", None))
        b = self.burn(docs)
        self.assertEqual((b["runs"], b["unknown"]), (2, 1))
        self.assertAlmostEqual(b["spent_usd"], 2.0)
        line = spend.burn_lines(b, self.NONE)[0]
        self.assertTrue(line.endswith(", 1 of cost unknown)"), line)

    def test_two_runs_ten_minutes_apart_are_counted_over_an_hour(self):
        b = self.burn(day_docs(("2026-11-14T08:05:00Z", 0.825), ("2026-11-14T08:15:00Z", 0.3375)))
        self.assertAlmostEqual(b["hours"], 1.0)
        self.assertAlmostEqual(b["per_hour_usd"], 1.1625)
        self.assertAlmostEqual(b["left_h"], 15.75)
        self.assertAlmostEqual(b["projected_usd"], 19.471875)

    def test_no_entry_is_no_burn(self):
        self.assertIsNone(spend.burn({"0301": {"id": "0301", "history": [], "spend": []}}, self.NONE))
        self.assertEqual(spend.burn_lines(None, self.NONE), ["burn: no runs in the ledger", "projection: none without a run"])

    def test_the_two_lines(self):
        self.assertEqual(spend.burn_lines(self.burn(day=25.0), dict(self.NONE, SPEND_BUDGET_DAY_USD=25.0)), [
            "burn: $2.00 per hour on 2026-11-14 ($6.00 known in 3 run(s) from 09:00 to 12:00 UTC, over 3.0 h)",
            "projection: $30.00 by the end of 2026-11-14 UTC at that rate, as of 12:00 UTC; SPEND_BUDGET_DAY_USD=$25.00: over"])
        self.assertTrue(spend.burn_lines(self.burn(day=31.0), dict(self.NONE, SPEND_BUDGET_DAY_USD=31.0))[1].endswith(
            "SPEND_BUDGET_DAY_USD=$31.00: under"))
        self.assertTrue(spend.burn_lines(self.burn(), "a malformed limit")[1].endswith("; the day's limit cannot be read"))


OWN = {"prices": PRICES["prices"], "unmetered": [{"provider": "own", "why": "the user's own machine"}]}


def own_run(tin=None, tout=None, **more):
    return dict(run("any-model", tin, tout, **more), provider="own")


class Unmetered(unittest.TestCase):
    """docs/adr/0158 §7: $0 and `unmetered`, said as such; USD budgets keep working."""

    def setUp(self):
        self.prices = spend.parse_prices(OWN)
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "prices.json"
        self.path.write_text(json.dumps(OWN))

    def recorded(self, r, at="2026-11-12T10:00:00Z"):
        return spend.entries("assign", {"task": dict(r, role="dev-worker")}, 1, at, str(self.path))[0]

    def test_nobody_bills_it_with_or_without_tokens(self):
        for r in (own_run(1_000_000, 500_000), own_run()):
            with self.subTest(tokens=r.get("tokens")):
                self.assertEqual(spend.cost(r, self.prices, "2026-11-12"), (0, None))
                self.assertEqual(spend.cost_basis(r, self.prices, "2026-11-12"), "unmetered")
                e = self.recorded(r)
                self.assertEqual((e["cost_usd"], e["cost_unknown"], e["cost_basis"]), (0, None, "unmetered"))

    def test_another_provider_without_tokens_stays_unknown(self):
        self.assertIsNone(spend.cost(run("model-a"), self.prices, "2026-11-12")[0])

    def test_a_usd_budget_still_works_beside_it(self):
        lim = spend.parse_limits("SPEND_BUDGET_TICKET_USD=1.00\n")
        free = [self.recorded(own_run()), self.recorded(own_run(10, 10))]
        self.assertEqual(spend.stop(free, [], lim), "")
        paid = self.recorded(run("model-a", 2_000_000, 100_000))
        self.assertIn("SPEND_BUDGET_TICKET_USD", spend.stop(free + [paid], [], lim))

    def test_the_summary_says_whose_hardware(self):
        docs = {"0401": {"id": "0401", "history": [],
                         "spend": [self.recorded(own_run()), self.recorded(own_run(5, 5)),
                                   self.recorded(run("model-a", 2_000_000, 100_000))]},
                "0402": {"id": "0402", "history": [], "spend": [self.recorded(run("model-a", 2_000_000, 100_000))]}}
        none = {"SPEND_BUDGET_TICKET_USD": None, "SPEND_BUDGET_DAY_USD": None}
        said = spend.lines(spend.report(docs), none)
        mine = next(line for line in said if line.startswith("ticket 0401:"))
        self.assertIn("$2.50 over 3 run(s)", mine)
        self.assertIn("2 on your own hardware, electricity not counted", mine)
        self.assertNotIn("your own hardware", next(line for line in said if line.startswith("ticket 0402:")))


ROLE_ENV = "TIMEOUT_S=900\nTIMEOUT_S_OWN=3600\nTOKEN_BUDGET=100\nTOKEN_BUDGET_OWN=200\n"


class TimeLimit(unittest.TestCase):
    """docs/adr/0158 §8: TIMEOUT_S_<PROVIDER>, resolved as TOKEN_BUDGET_<PROVIDER> is (docs/adr/0092 §7)."""

    KEYS = {"TIMEOUT_S": "900", "TIMEOUT_S_OWN": "3600"}

    def test_the_providers_limit_else_the_default(self):
        for provider, want in (("own", 3600), ("other", 900), ("", 900)):
            with self.subTest(provider=provider):
                self.assertEqual(spend.role_limit(self.KEYS, "TIMEOUT_S", provider), want)
                run_env = dict(self.KEYS, MODEL_PROVIDER=provider)
                spend.set_timeout(run_env)
                self.assertEqual(run_env["TIMEOUT_S"], str(want))

    def test_the_users_own_setting_counts_as_it_does_for_the_token_budget(self):
        cwd = os.getcwd()
        self.addCleanup(os.chdir, cwd)
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "roles" / "r").mkdir(parents=True)
            (Path(td) / "roles" / "r" / "role.env").write_text(ROLE_ENV)
            os.chdir(td)
            # The user's setting, for the run's provider and beside it: the role's file decides both limits.
            for suffix in ("", "_OWN", "_OTHER"):
                for provider, timeout, budget in (("own", "3600", "200"), ("other", "900", "100")):
                    with self.subTest(user=suffix, provider=provider):
                        user = {"MODEL_PROVIDER": provider, f"TOKEN_BUDGET{suffix}": "5"}
                        out = io.StringIO()
                        with contextlib.redirect_stdout(out):
                            self.assertEqual(spend.main(["token-budget", "roles/r/role.env"], user), 0)
                        self.assertEqual(out.getvalue().strip(), budget)
                        user = {"MODEL_PROVIDER": provider, f"TIMEOUT_S{suffix}": "5"}
                        run_env = cmd_util.load_role_env("r", user)
                        spend.set_timeout(run_env)
                        self.assertEqual(run_env["TIMEOUT_S"], timeout)
            os.chdir(cwd)


FAILING_STEP = """mkdir -p ".crew/$TICKET/out"
printf '%s' '{run}' > ".crew/$TICKET/out/run.json"
printf 'TOKEN_BUDGET\\n' > ".crew/$TICKET/out/stop"
exit 1
"""


class FailedRun(unittest.TestCase):
    """docs/adr/0087 §1: the run of an attempt whose step failed enters the ledger."""

    setUp = Tower.setUp
    tearDown = Tower.tearDown
    tower = Tower.tower
    put = Tower.put
    doc = Tower.doc
    policy = Tower.policy

    RUN = {"harness": "fake-cli", "provider": "prov", "model": "model-a", "tokens": {"input": 1_000_000, "output": 0, "total": 1_000_000},
           "duration_s": 600}

    def failing(self, name, run=None):
        (self.root / "steps" / f"{name}.sh").write_text(FAILING_STEP.replace("{run}", json.dumps(run or self.RUN)))

    def test_a_failed_assign_records_attempt_1_with_its_stop(self):
        self.policy()
        self.put({"id": "0001", "state": "opened", "history": []})
        self.failing("assign")
        self.assertEqual(self.tower("step", "0001", "assign"), 1)
        doc = self.doc()
        self.assertEqual(doc["state"], "opened")
        self.assertTrue(doc["history"][-1]["error"])
        self.assertEqual(len(doc["spend"]), 1)
        e = doc["spend"][0]
        self.assertEqual((e["step"], e["attempt"], e["role"], e["failed"], e["cost_usd"]), ("assign", 1, "dev-worker", "TOKEN_BUDGET", 1.0))
        self.assertEqual(e["tokens"], self.RUN["tokens"])

    def test_a_failed_rework_records_the_attempt_that_ran(self):
        self.policy()
        self.put({"id": "0001", "state": "ci-failed", "attempt": 2, "history": []})
        self.failing("rework")
        self.tower("step", "0001", "rework")
        e = self.doc()["spend"][-1]
        self.assertEqual((e["step"], e["attempt"], e["failed"]), ("rework", 3, "TOKEN_BUDGET"))

    def test_without_a_stop_marker_the_run_failed(self):
        self.policy()
        self.put({"id": "0001", "state": "opened", "history": []})
        (self.root / "steps" / "assign.sh").write_text(FAILING_STEP.replace("{run}", json.dumps(self.RUN))
                                                       .replace("printf 'TOKEN_BUDGET\\n' > \".crew/$TICKET/out/stop\"\n", ""))
        self.tower("step", "0001", "assign")
        self.assertEqual(self.doc()["spend"][0]["failed"], "the run failed")

    def test_an_older_run_json_is_not_counted(self):
        self.policy()
        self.put({"id": "0001", "state": "opened", "history": []})
        out = self.root / ".crew" / "0001" / "out"
        out.mkdir(parents=True)
        (out / "run.json").write_text(json.dumps(self.RUN))
        old = datetime.now(timezone.utc).timestamp() - 3600
        os.utime(out / "run.json", (old, old))
        (self.root / "steps" / "assign.sh").write_text("exit 1\n")
        self.tower("step", "0001", "assign")
        self.assertFalse(self.doc().get("spend"))

    def test_no_run_json_and_a_failing_ci_record_nothing(self):
        self.policy()
        self.put({"id": "0001", "state": "opened", "history": []})
        (self.root / "steps" / "assign.sh").write_text("exit 1\n")
        self.tower("step", "0001", "assign")
        self.assertFalse(self.doc().get("spend"))
        self.put({"id": "0002", "state": "pr-opened", "attempt": 1, "history": []})
        self.failing("ci")
        self.tower("step", "0002", "ci")
        self.assertFalse(self.doc("0002").get("spend"))

    def test_the_resumed_assign_is_refused_on_what_the_failed_run_spent(self):
        self.policy(ticket="0.50")
        self.put({"id": "0001", "state": "opened", "history": []})
        self.failing("assign")
        self.tower("step", "0001", "assign")
        self.assertEqual(self.tower("step", "0001", "assign"), 1)
        self.assertIn("SPEND_BUDGET_TICKET_USD", self.doc()["history"][-1]["error"])


class ReworkStep(unittest.TestCase):
    """§4: core/steps/rework.sh with SPEND_STOP records the attempt and stops."""

    def test_needs_human_with_the_budget_line_and_no_crew(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc = Path(tmp) / "doc.json"
            doc.write_text(json.dumps({"id": "9999", "state": "ci-failed", "attempt": 1,
                                       "pr": {"head_sha": "a" * 40},
                                       "ci": {"verdict": "NO-GO", "line": "NO-GO: test — 1 failed", "details": []}}))
            line = "spend budget: ticket 9999 spent $5.00, SPEND_BUDGET_TICKET_USD=4.00"
            env = dict(os.environ, TICKET="9999", DOC_FILE=str(doc), SPEND_STOP=line, ROLE="dev-worker")
            ran = subprocess.run(["sh", "core/steps/rework.sh"], cwd=REPO, env=env, capture_output=True,
                                 text=True, check=False)  # nosec B603 B607 - a fixed argv
            self.assertEqual(ran.returncode, 0, ran.stderr)
            out = json.loads(ran.stdout)
            self.assertEqual(out["state"], "needs-human")
            self.assertEqual(out["budget"]["line"], line)
            self.assertEqual([r["line"] for r in out["rework"]], ["NO-GO: test — 1 failed"])
            self.assertFalse((REPO / ".crew" / "9999").exists(), "a crew ran")


class Command(unittest.TestCase):
    """§5: core/spend.sh keeps the gate contract."""

    def run_cmd(self, env):
        return subprocess.run(["sh", "core/spend.sh"], cwd=REPO, env=env, capture_output=True, text=True,
                              check=False)  # nosec B603 B607 - a fixed argv

    def test_no_ticket_is_one_go_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            ran = self.run_cmd(dict(os.environ, STATE_STORE="sqlite", TICKETS_DIR=tmp))
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(len(ran.stdout.splitlines()), 1, ran.stdout)
        self.assertTrue(re.match(r"^GO: spend — 0 tickets", ran.stdout), ran.stdout)

    def test_no_state_store_is_one_no_go_line(self):
        env = dict(os.environ)
        env.pop("STATE_STORE", None)
        ran = self.run_cmd(env)
        self.assertEqual(ran.returncode, 1)
        self.assertEqual(len(ran.stdout.splitlines()), 1, ran.stdout)
        self.assertTrue(ran.stdout.startswith("NO-GO: spend — "), ran.stdout)


class Lines(unittest.TestCase):
    """The amendment of 2026-11-13, §3: the command's words, which the logbook
    carries for the console; the budget line last."""

    NONE = {"SPEND_BUDGET_TICKET_USD": None, "SPEND_BUDGET_DAY_USD": None}

    def test_the_report_lines_in_order_then_the_burn_then_the_budget(self):
        # docs/adr/0087 §3: the burn and the projection between the days and the budget.
        got = spend.lines(spend.report(DOCS), self.NONE, spend.burn(DOCS, self.NONE))
        self.assertEqual(got, [
            "ticket 0201: $4.20 over 3 run(s); agents 0h09m20s, elapsed 25h00m00s",
            "ticket 0202: $0.00 over 2 run(s), 1 of cost unknown; agents 0h00m50s, elapsed 1h30m00s",
            "role dev-worker: $3.70 over 3 run(s), 1 of cost unknown; 0h09m10s",
            "role test-reviewer: $0.50 over 2 run(s); 0h01m00s",
            "day 2026-11-10: $3.00 over 2 run(s)",
            "day 2026-11-11: $1.20 over 3 run(s), 1 of cost unknown",
            "burn: $0.39 per hour on 2026-11-11 ($1.20 known in 3 run(s) from 09:00 to 12:05 UTC, over 3.1 h, 1 of cost unknown)",
            "projection: $5.84 by the end of 2026-11-11 UTC at that rate, as of 12:05 UTC; SPEND_BUDGET_DAY_USD no limit",
            "budget: SPEND_BUDGET_TICKET_USD no limit, SPEND_BUDGET_DAY_USD no limit",
        ])

    def test_a_ticket_limit_is_named_with_its_value(self):
        lim = dict(self.NONE, SPEND_BUDGET_TICKET_USD=1.0)
        self.assertEqual(spend.lines(spend.report({}), lim, None),
                         ["burn: no runs in the ledger", "projection: none without a run",
                          "budget: SPEND_BUDGET_TICKET_USD=$1.00, SPEND_BUDGET_DAY_USD no limit"])

    def test_a_malformed_limit_is_the_budget_line(self):
        try:
            spend.parse_limits("SPEND_BUDGET_DAY_USD=x\n")
        except ValueError as exc:
            why = str(exc)
        self.assertIn("SPEND_BUDGET_DAY_USD", why)
        self.assertEqual(spend.lines(spend.report({}), why, None)[-1], f"budget: {why}")

    def test_the_summary_is_the_stdout_detail(self):
        self.assertEqual(spend.summary(spend.report(DOCS)), "2 tickets, 5 runs, $4.20 known, 1 of cost unknown")

    def test_the_command_ends_stderr_with_the_budget_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            ran = subprocess.run(["sh", "core/spend.sh"], cwd=REPO, env=dict(os.environ, STATE_STORE="sqlite", TICKETS_DIR=tmp),
                                 capture_output=True, text=True, check=False)  # nosec B603 B607 - a fixed argv
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(ran.stdout, "GO: spend — 0 tickets, 0 runs, $0.00 known, 0 of cost unknown\n")
        last = [l for l in ran.stderr.splitlines() if l.startswith("[spend] ")][-1]
        self.assertTrue(last.startswith("[spend] budget: SPEND_BUDGET_TICKET_USD"), ran.stderr)


class ThinkingTokens(unittest.TestCase):
    """docs/adr/0083, Amendment 2026-11-14: the measured architect run (prompt
    59,753, candidates 443, thoughts 2,696) is billed on 3,139 output tokens
    at the committed price, $0.0566. Before, with 443 output, $0.046."""

    def test_the_measured_run_costs_what_its_thinking_makes_it(self):
        # The model is the profile's (l1), never named in core/ (ci/model-free.sh).
        l1 = (REPO / "profiles" / "l1.env").read_text(encoding="utf-8")
        model = next(line.split("=", 1)[1].strip() for line in l1.splitlines() if line.startswith("MODEL="))
        run_ = {"harness": "adk", "provider": "gemini", "model": model, "replayed": False,
                "tokens": {"input": 59753, "output": 3139, "total": 62892}, "duration_s": 43.4}
        got = spend.entries("perimeter", {"architect": run_}, None, "2026-11-14T16:26:55Z",
                            path=REPO / "profiles" / "prices.json")
        self.assertEqual(len(got), 1)
        self.assertIsNone(got[0]["cost_unknown"])
        self.assertAlmostEqual(got[0]["cost_usd"], 0.0566, places=3)
        self.assertEqual(round(got[0]["cost_usd"], 3), 0.057)


CACHED_PRICES = {"prices": PRICES["prices"] + [
    {"provider": "prov", "model": "model-c", "input": 1.00, "cached_input": 0.10, "output": 5.00,
     "source": "https://example.invalid/c", "checked": "2026-11-16"},
]}


def cached_run(model, tin, cached, tout):
    r = run(model, tin, tout)
    r["tokens"]["cached"] = cached
    return r


class CachedInput(unittest.TestCase):
    """docs/adr/0092 §5-§6: cached input at the cached price, and the basis."""

    def setUp(self):
        self.prices = spend.parse_prices(CACHED_PRICES)

    def both(self, r, day="2026-11-16"):
        return spend.cost(r, self.prices, day), spend.cost_basis(r, self.prices, day)

    def test_cached_input_at_the_cached_price(self):
        # 500,000 x 1.00 + 1,500,000 x 0.10 + 100,000 x 5.00, per million.
        self.assertEqual(self.both(cached_run("model-c", 2_000_000, 1_500_000, 100_000)), ((1.15, None), "cached"))

    def test_no_cached_count_is_the_uncached_formula(self):
        self.assertEqual(self.both(run("model-c", 2_000_000, 100_000)), ((2.5, None), "uncached"))

    def test_a_cached_count_that_cannot_be_is_ignored(self):
        for bad in (2_000_001, -1, 1.5, "10", True, None):
            with self.subTest(cached=bad):
                self.assertEqual(self.both(cached_run("model-c", 2_000_000, bad, 100_000)),
                                 ((2.5, None), "uncached"))

    def test_a_price_without_cached_input_is_uncached(self):
        self.assertEqual(self.both(cached_run("model-a", 2_000_000, 1_500_000, 100_000)), ((2.5, None), "uncached"))

    def test_an_unknown_cost_has_no_basis(self):
        (usd, why), basis = self.both(cached_run("model-z", 10, 5, 1))
        self.assertIsNone(usd)
        self.assertIsNone(basis)

    def test_a_replayed_run_has_no_basis_to_choose(self):
        r = cached_run("model-c", 10, 5, 1)
        r["replayed"] = True
        self.assertEqual(self.both(r), ((0, None), "uncached"))

    def test_a_network_is_cached_only_when_every_member_is(self):
        net = {"harness": "network", "model": "model-c", "replayed": False,
               "members": [cached_run("model-c", 2_000_000, 1_500_000, 100_000), run("model-c", 1_000_000, 0)]}
        self.assertEqual(self.both(net), ((2.15, None), "uncached"))
        net["members"][1] = cached_run("model-c", 1_000_000, 0, 0)
        self.assertEqual(self.both(net), ((2.15, None), "cached"))

    def test_every_ledger_entry_carries_its_basis(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "prices.json"
            path.write_text(json.dumps(CACHED_PRICES))
            got = spend.entries("assign", {
                "task": dict(cached_run("model-c", 2_000_000, 1_500_000, 100_000), role="dev-worker"),
                "review": dict(run("model-c", 2_000_000, 100_000), role="test-reviewer"),
                "product": dict(run("model-z", 1, 1), consulted=True),
            }, 1, "2026-11-16T10:00:00Z", path=path)
        self.assertEqual([(e["cost_usd"], e["cost_basis"]) for e in got],
                         [(1.15, "cached"), (2.5, "uncached"), (None, None)])
        self.assertEqual(got[0]["tokens"]["cached"], 1_500_000)

    def test_the_committed_cached_prices_are_numbers_under_the_input_price(self):
        with open(REPO / "profiles" / "prices.json", encoding="utf-8") as fh:
            entries = json.load(fh)["prices"]
        with_cached = [e for e in entries if "cached_input" in e]
        self.assertTrue(with_cached)
        for e in with_cached:
            self.assertIsInstance(e["cached_input"], (int, float))
            self.assertGreaterEqual(e["cached_input"], 0)
            self.assertLessEqual(e["cached_input"], e["input"])
        self.assertIn("zai", {e["provider"] for e in entries})

    def test_a_malformed_cached_price_is_refused(self):
        bad = {"prices": [dict(CACHED_PRICES["prices"][-1], cached_input=-0.1)]}
        with self.assertRaises(ValueError):
            spend.parse_prices(bad)


class M24Gemini(unittest.TestCase):
    """docs/adr/0092 §6: the ten Gemini dev-worker runs of M24's phase D
    handoff (.claude/context/handoffs/, the M24 phase D Gemini leg,
    the table's input, cached and output per ticket), recorded 2026-11-14,
    priced at the committed table: $3.550083 with the cached rate, by hand,
    against $20.847787 with every input token uncached."""

    RUNS = (  # input, cached, output: tenacity-03, 05, 01, 04, 02, 06, 08, 07, 09, 10
        (2_202_279, 2_025_588, 4_670), (1_470_019, 1_350_297, 3_552), (1_691_482, 1_549_709, 3_509),
        (5_156_856, 4_835_677, 10_046), (863_857, 771_342, 2_496), (1_746_028, 1_618_443, 3_493),
        (1_816_805, 1_680_639, 3_391), (2_134_722, 1_996_817, 3_668), (5_222_782, 4_905_883, 13_934),
        (5_217_140, 4_891_834, 6_257),
    )

    def setUp(self):
        # The model is the profile's (l1), never named in core/ (ci/model-free.sh).
        l1 = (REPO / "profiles" / "l1.env").read_text(encoding="utf-8")
        self.model = next(line.split("=", 1)[1].strip() for line in l1.splitlines() if line.startswith("MODEL="))
        self.prices, _ = spend.load_prices(REPO / "profiles" / "prices.json")

    def runs(self, cached=True):
        for tin, tc, tout in self.RUNS:
            tokens = {"input": tin, "output": tout, "total": tin + tout}
            if cached:
                tokens["cached"] = tc
            yield {"harness": "gemini-cli", "provider": "gemini", "model": self.model, "replayed": False,
                   "tokens": tokens}

    def test_the_ledger_is_close_to_the_cached_figure(self):
        costs = [spend.cost(r, self.prices, "2026-11-14") for r in self.runs()]
        self.assertTrue(all(why is None for _, why in costs))
        self.assertAlmostEqual(sum(usd for usd, _ in costs), 3.550083, places=5)
        self.assertEqual({spend.cost_basis(r, self.prices, "2026-11-14") for r in self.runs()}, {"cached"})

    def test_without_the_cached_count_it_is_the_uncached_bound(self):
        costs = [spend.cost(r, self.prices, "2026-11-14")[0] for r in self.runs(cached=False)]
        self.assertAlmostEqual(sum(costs), 20.847787, places=5)


class TokenBudget(unittest.TestCase):
    """docs/adr/0092 §7: TOKEN_BUDGET_<PROVIDER> beside the default TOKEN_BUDGET."""

    def test_the_providers_number_else_the_default(self):
        keys = {"TOKEN_BUDGET": "100", "TOKEN_BUDGET_GEMINI": "200"}
        self.assertEqual(spend.token_budget(keys, "gemini"), 200)
        self.assertEqual(spend.token_budget(keys, "anthropic"), 100)
        self.assertEqual(spend.token_budget(keys, ""), 100)
        self.assertEqual(spend.token_budget({"TOKEN_BUDGET": "100", "TOKEN_BUDGET_GEMINI": "x"}, "gemini"), 100)
        self.assertIsNone(spend.token_budget({}, "gemini"))

    def test_the_command_reads_the_role_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "role.env"
            path.write_text("# a comment\nTOKEN_BUDGET=100\nTOKEN_BUDGET_GEMINI=200\n")
            for provider, want in (("gemini", "200\n"), ("zai", "100\n")):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    self.assertEqual(spend.main(["token-budget", str(path)], {"MODEL_PROVIDER": provider}), 0)
                self.assertEqual(out.getvalue(), want)
            path.write_text("THINKING=high\n")
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(spend.main(["token-budget", str(path)], {}), 1)


if __name__ == "__main__":
    unittest.main()
