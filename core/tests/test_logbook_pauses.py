"""Tests for logbook 1.9, written from docs/adr/0149 §7 (and §3 and §5 for
the records it reads), never from the implementation: the `pauses` section,
a ticket's `paused` and `closed`, a closed ticket's outcome, the timeline's
rows and the roles' `skills`.

The reader runs over the stub sources as in core/tests/test_logbook.py, with
one fact changed at a time. The stub's tower documents have Build paused
(0012 held before `assign`) and one closed ticket (0014).
"""

import json
import unittest

from core import logbook
from core.tests import test_logbook

BANDS = ["spec", "build", "test", "release"]
FIELDS = ("band", "paused", "since", "by", "via", "reason")
EVENT = ("band", "paused", "at", "by", "via", "reason")
CLOSED = {"outcome": "dropped", "reason": "nobody asks for it any more", "by": "ada", "via": "console",
          "at": "2026-12-20T09:00:00Z", "from": "needs-human", "superseded_by": None}


def unpaused_row(band):
    return {"band": band, "paused": False, "since": None, "by": None, "via": None, "reason": None}


def pauses_file(text):
    def mutate(root):
        (root / "state" / "pauses.bands.json").write_text(text)
    return mutate


def get_answers(rc, out, err=""):
    """get.sh that answers RC (or dies by a signal) and OUT for pauses/bands, and the files for the rest."""
    end = "kill -9 $$" if rc == "killed" else f"exit {rc}"
    def mutate(root):
        (root / "pauses.out").write_text(out)
        (root / "adapters" / "stub-state" / "get.sh").write_text(
            '#!/bin/sh\nd=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)\n'
            f'if [ "$1" = pauses ]; then cat "$d/pauses.out"; printf %s "{err}" >&2; {end}; fi\n'
            'f="$d/state/$1.$2.json"\n[ -f "$f" ] || exit 1\ncat "$f"\n')
    return mutate


class ReaderCase(unittest.TestCase):
    """The stub reader of core/tests/test_logbook.py, its helpers borrowed."""

    read = test_logbook.Reader.read
    edit = test_logbook.Reader.edit
    state = test_logbook.Reader.state
    ticket = test_logbook.Reader.ticket
    _book = None

    def base(self):
        if ReaderCase._book is None:
            ReaderCase._book = self.read()
        return ReaderCase._book


class Pauses(ReaderCase):
    def test_the_four_bands_in_the_towers_order_paused_or_not(self):
        got = self.base()["pauses"]["bands"]
        self.assertEqual(got, [
            unpaused_row("spec"),
            {"band": "build", "paused": True, "since": "2026-11-05T09:00:00Z", "by": "alice@example.com",
             "via": "console", "reason": "change freeze for the venues launch"},
            unpaused_row("test"), unpaused_row("release")])

    def test_the_history_keeps_every_pause_and_unpause(self):
        history = self.base()["pauses"]["history"]
        self.assertEqual([set(h) for h in history], [set(EVENT)] * 3)
        self.assertEqual([(h["band"], h["paused"], h["at"], h["by"], h["via"]) for h in history], [
            ("release", True, "2026-11-04T18:00:00Z", "bob", "cli"),
            ("release", False, "2026-11-05T07:30:00Z", "bob", "cli"),
            ("build", True, "2026-11-05T09:00:00Z", "alice@example.com", "console")])
        self.assertEqual(history[1]["reason"], "the weekend is over")

    def test_the_order_is_the_towers_whatever_the_document_s(self):
        record = {"since": "t", "by": "ada", "via": "cli", "reason": "r"}
        book = self.read(pauses_file(json.dumps({"bands": {"release": record, "spec": record}, "history": []})))
        got = book["pauses"]["bands"]
        self.assertEqual([(b["band"], b["paused"]) for b in got],
                         [("spec", True), ("build", False), ("test", False), ("release", True)])
        self.assertEqual(got[3], dict(record, band="release", paused=True))
        self.assertEqual(book["pauses"]["history"], [])

    def test_no_document_means_no_band_is_paused(self):
        book = self.read(lambda root: (root / "state" / "pauses.bands.json").unlink())
        self.assertEqual(book["pauses"], {"bands": [unpaused_row(b) for b in BANDS], "history": []})

    def test_a_document_that_cannot_be_read_is_unread_never_unpaused(self):
        cases = (("exit 2", get_answers(2, "", "store down")), ("exit 3 and silent", get_answers(3, "")),
                 ("exit 3 with a document", get_answers(3, '{"bands": {}}')),
                 ("killed after a document", get_answers("killed", '{"bands": {}}')),
                 ("not JSON", pauses_file("half a docu")), ("a list", pauses_file("[]")),
                 ("bands not an object", pauses_file('{"bands": []}')))
        for label, mutate in cases:
            with self.subTest(label):
                got = self.read(mutate)["pauses"]
                self.assertEqual(set(got), {"ok", "error"})
                self.assertIs(got["ok"], False)
                self.assertTrue(got["error"])

    def test_no_state_store_is_unread(self):
        got = self.read(extra={"STATE_STORE": ""})["pauses"]
        self.assertIs(got["ok"], False)
        self.assertTrue(got["error"])


class HeldAndClosedTickets(ReaderCase):
    def test_a_held_ticket_says_on_which_band_which_step_and_since_when(self):
        t = self.ticket(self.base(), "0012")
        self.assertEqual(t["paused"], {"band": "build", "step": "assign", "since": "2026-11-05T09:05:00Z"})
        self.assertIsNone(t["closed"])

    def test_every_other_ticket_is_not_paused(self):
        tickets = self.base()["tickets"]
        self.assertEqual([t["id"] for t in tickets if t["paused"] is not None], ["0012"])

    def test_a_depends_on_wait_is_not_a_pause(self):
        def change(doc):
            doc["wait"] = {"kind": "depends_on", "blocking": ["0001"]}
        self.assertIsNone(self.ticket(self.read(self.edit("0012", change)), "0012")["paused"])

    def test_the_closed_record_is_carried_whole(self):
        t = self.ticket(self.base(), "0014")
        self.assertEqual(t["closed"], {
            "outcome": "superseded", "reason": "0009 tells the promoted person itself; one ticket, not two",
            "by": "alice", "via": "console", "at": "2026-11-06T12:00:00Z", "from": "questions",
            "superseded_by": "0009"})
        self.assertIsNone(t["paused"])

    def test_a_closed_ticket_is_a_persons_no_go(self):
        self.assertEqual(self.ticket(self.base(), "0014")["outcome"], {
            "verdict": "NO-GO", "judge": "human",
            "line": "closed (superseded) by alice via console: 0009 tells the promoted person itself; "
                    "one ticket, not two"})

    def test_the_close_is_the_outcome_whatever_the_ticket_had_been_judged_before(self):
        def change(doc):
            doc.update(state="closed", closed=CLOSED)
        for tid in ("0007", "0003"):  # needs-human, and one the gates sent back
            with self.subTest(ticket=tid):
                t = self.ticket(self.read(self.edit(tid, change)), tid)
                self.assertEqual(t["outcome"], {
                    "verdict": "NO-GO", "judge": "human",
                    "line": "closed (dropped) by ada via console: nobody asks for it any more"})
                self.assertEqual(t["closed"], CLOSED)

    def test_closed_tickets_sit_in_a_closed_column_after_the_others(self):
        columns = self.base()["kanban"]
        states = [c["state"] for c in columns]
        self.assertEqual(states[:len(logbook.COLUMNS)], list(logbook.COLUMNS))
        self.assertGreaterEqual(states.index("closed"), len(logbook.COLUMNS))
        self.assertEqual({c["state"]: c["tickets"] for c in columns}["closed"], ["0014"])
        self.assertNotIn("closed", logbook.COLUMNS)


def h(step, state, at, **more):
    return dict(step=step, state=state, at=at, **more)


class Timeline(unittest.TestCase):
    """A hold is a `wait` row, an unpause a `resume` row, a close the `outcome` row."""

    def rows(self):
        doc = {"state": "closed", "closed": dict(CLOSED, **{"from": "opened"}), "history": [
            h("open", "opened", "t0"),
            h("paused", "opened", "t1", band="build", held="assign"),
            h("unpaused", "opened", "t2", band="build", resumed="assign", by="bob", via="cli"),
            h("paused", "opened", "t3", band="build", held="assign"),
            h("close", "closed", "t4", by="ada", via="console", outcome="dropped")]}
        return logbook.timeline(doc, "0012", [], ["src/*"])

    def test_the_rows_reuse_the_existing_phases(self):
        self.assertEqual([r["phase"] for r in self.rows()], ["open", "wait", "resume", "wait", "outcome"])

    def test_a_hold_is_a_waiting_row_that_names_the_step_at_its_time(self):
        rows = [r for r in self.rows() if r["phase"] == "wait"]
        self.assertEqual([(r["at"], r["verdict"]) for r in rows], [("t1", "waiting"), ("t3", "waiting")])
        for row in rows:
            self.assertIn("assign", row["line"])
            self.assertTrue(row["record"])

    def test_an_unpause_is_a_resume_row_that_names_the_step_at_its_time(self):
        row = [r for r in self.rows() if r["phase"] == "resume"][0]
        self.assertEqual(row["at"], "t2")
        self.assertIn("assign", row["line"])
        self.assertTrue(row["record"])

    def test_the_close_is_the_outcome_row_with_its_exact_line(self):
        row = self.rows()[-1]
        self.assertEqual((row["phase"], row["verdict"], row["line"]),
                         ("outcome", "NO-GO", "closed (dropped) by ada via console: nobody asks for it any more"))


def role_env(skills):
    """Append a SKILLS= line to each named role's role.env in the stub."""
    def mutate(root):
        for role, line in skills.items():
            path = root / "roles" / role / "role.env"
            path.write_text(path.read_text() + f"\nSKILLS={line}\n")
    return mutate


class Skills(ReaderCase):
    SKILLS = {"dev-worker": '"third_party/a/SKILL.md third_party/a/tests.md"',
              "test-reviewer": "'third_party/b/SKILL.md'", "product": "third_party/c/SKILL.md"}

    def skills(self, switch):
        book = self.read(role_env(self.SKILLS), extra={"ROLE_SKILLS": switch})
        return {r["role"]: r["configured"]["skills"] for r in book["roles"]}

    def test_with_the_switch_on_the_role_s_skills_paths_are_listed(self):
        self.assertEqual(self.skills("on"), {
            "dev-worker": ["third_party/a/SKILL.md", "third_party/a/tests.md"],
            "test-reviewer": ["third_party/b/SKILL.md"], "product": ["third_party/c/SKILL.md"],
            "architect": [], "ops-triage": [], "release": []})

    def test_with_the_switch_off_every_role_says_off(self):
        for switch in ("off", ""):
            with self.subTest(switch=switch):
                self.assertEqual(set(self.skills(switch).values()), {"off"})

    def test_a_switch_that_is_neither_on_nor_off_is_unread(self):
        for role, got in self.skills("yes").items():
            with self.subTest(role=role):
                self.assertEqual(set(got), {"ok", "error"})
                self.assertIs(got["ok"], False)
                self.assertTrue(got["error"])


if __name__ == "__main__":
    unittest.main()
