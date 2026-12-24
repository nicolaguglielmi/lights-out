"""Tests for the band pause and the ticket close of core/tower.py, written
from docs/adr/0149 §1-§3, §5, §6 and §9, never from the implementation.

The stub ports and the case are core/tests/test_tower.py's; here get.sh also
logs what it was asked for, can be made to answer anything for
`pauses/bands` or to die by a signal, and put.sh can fail for one collection
or one document only.
"""

import json

from core import assign, logbook, tower
from core.tests.test_tower import ENV, STAMP, TowerCase

# docs/adr/0149 §2, the "held by" column: the band a step starts in and the band
# of its forward landing, in the table's order.
ROWS = {
    "interview": (), "intake-answer": (), "perimeter": (),
    "clarify": ("spec",), "answer": ("spec",), "spec": ("spec", "build"),
    "assign": ("build",), "ci": ("build", "test"), "review": ("test",),
    "rework": ("test", "build"), "merge": ("test", "release"),
    "mainline": (), "release": ("release",),
}
BAND_STATES = {  # docs/adr/0149 §1
    "spec": ["requested", "questions", "spec-ready"],
    "build": ["opened", "pr-opened"],
    "test": ["review", "ci-passed", "ci-failed", "needs-human"],
    "release": ["merged", "main-green", "held", "rolled-back"],
}
SINCE = "2026-12-20T09:00:00Z"

GET = ('echo "$1 $2" >> gets.log\n'
       'if [ "$1" = pauses ] && [ -f pauses.rc ]; then cat pauses.out; rc=$(cat pauses.rc); '
       '[ "$rc" != killed ] || kill -9 $$; exit "$rc"; fi\n'
       'f="state/$1.$2.json"\n[ -f "$f" ] || exit 1\ncat "$f"\n')
PUT = ('[ ! -f fail-put ] || exit 1\n[ ! -f "fail-put-$1" ] || exit 1\n'
       '[ ! -f "fail-put-$1-$2" ] || exit 1\n[ ! -f kill-put ] || kill -9 $$\n'
       'cat > "state/$1.$2.json"\n')


def opened_entry():
    return {"step": "open", "state": "opened", "at": "t0"}


class PauseCase(TowerCase):
    def setUp(self):
        super().setUp()
        (self.root / "adapters" / "stub-state" / "get.sh").write_text("set -eu\n" + GET)
        (self.root / "adapters" / "stub-state" / "put.sh").write_text("set -eu\n" + PUT)
        (self.root / "tickets").mkdir()

    def command(self, *argv, **env):
        return self.run_tower(*argv, env={**ENV, **env})

    def pauses(self):
        path = self.root / "state" / "pauses.bands.json"
        return json.loads(path.read_text()) if path.exists() else None

    def paused(self, *bands):
        record = {"since": SINCE, "by": "ada", "via": "cli", "reason": "freeze"}
        (self.root / "state" / "pauses.bands.json").write_text(
            json.dumps({"bands": {b: record for b in bands}, "history": []}))

    def answers(self, rc, out):
        """What get.sh says for pauses/bands from now on."""
        (self.root / "pauses.rc").write_text(str(rc))
        (self.root / "pauses.out").write_text(out)

    def at(self, step, ticket="0001", **fields):
        """A ticket in the state STEP starts from."""
        self.put_doc({"id": ticket, "state": tower.PRECONDITION[step], "history": [opened_entry()], **fields},
                     ticket)

    def runs(self, step, state="held"):
        self.step_script(step, "echo x >> ran\necho '{\"state\": \"%s\"}'\n" % state)

    def ran(self):
        path = self.root / "ran"
        return len(path.read_text().splitlines()) if path.exists() else 0

    def ticket_file(self, *ids, directory="tickets"):
        (self.root / directory).mkdir(exist_ok=True)
        for tid in ids:
            (self.root / directory / f"{tid}.md").write_text(f"# {tid}\n")

    def stored(self):
        """Every stored document, byte for byte: what "changes nothing" means."""
        return {p.name: p.read_bytes() for p in sorted((self.root / "state").iterdir())}


class TheTables(PauseCase):
    def test_held_by_is_the_adrs_table_in_its_order(self):
        self.assertEqual({k: tuple(v) for k, v in tower.HELD_BY.items()}, ROWS)

    def test_every_step_of_the_machine_has_a_row(self):
        self.assertEqual(set(tower.HELD_BY), set(tower.PRECONDITION))

    def test_the_bands_are_the_four_of_the_adr_and_join_into_the_columns(self):
        self.assertEqual([(b["band"], list(b["states"])) for b in tower.BANDS], list(BAND_STATES.items()))
        self.assertEqual([s for b in tower.BANDS for s in b["states"]], list(logbook.COLUMNS))


class Held(PauseCase):
    def test_a_step_runs_unless_a_band_of_its_row_is_paused(self):
        for step, row in ROWS.items():
            for band in BAND_STATES:
                with self.subTest(step=step, paused=band):
                    (self.root / "ran").unlink(missing_ok=True)
                    (self.root / "bus.log").unlink(missing_ok=True)
                    self.paused(band)
                    self.at(step)
                    self.runs(step)
                    code, err = self.run_tower("step", "0001", step)
                    self.assertEqual(code, 0, err)
                    doc = self.doc()
                    if band in row:
                        self.assertEqual(self.ran(), 0, "the step script must not run")
                        self.assertEqual(self.published(), [])
                        self.assertEqual(doc["state"], tower.PRECONDITION[step])
                        self.assertEqual((doc["wait"]["kind"], doc["wait"]["band"], doc["wait"]["step"]),
                                         ("paused", band, step))
                    else:
                        self.assertEqual(self.ran(), 1)
                        self.assertEqual(doc["state"], "held")
                        self.assertNotIn("wait", doc)

    def test_the_hold_writes_the_wait_and_one_history_entry_and_nothing_else(self):
        self.paused("build")
        self.at("assign", spec={"title": "t"})
        self.runs("assign")
        before = self.doc()
        code, _ = self.run_tower("step", "0001", "assign")
        self.assertEqual(code, 0)
        doc = self.doc()
        since = doc["wait"].pop("since")
        self.assertRegex(since, STAMP)
        self.assertEqual(doc.pop("wait"), {"kind": "paused", "band": "build", "step": "assign"})
        entry = doc["history"].pop()
        self.assertRegex(entry.pop("at"), STAMP)
        self.assertEqual(entry, {"step": "paused", "state": "opened", "band": "build", "held": "assign"})
        self.assertEqual(doc, before, "no error, no attempt, no spend")

    def test_the_history_entry_carries_the_attempt(self):
        self.paused("build")
        self.at("rework", attempt=2)
        self.run_tower("step", "0001", "rework")
        entry = self.doc()["history"][-1]
        self.assertEqual((entry["step"], entry["held"], entry["band"], entry["state"], entry["attempt"]),
                         ("paused", "rework", "build", "ci-failed", 2))

    def test_the_first_paused_band_of_the_row_is_the_one_waited_on(self):
        for step, row in ROWS.items():
            if len(row) < 2:
                continue
            with self.subTest(step=step):
                self.paused(*BAND_STATES)
                self.at(step)
                self.run_tower("step", "0001", step)
                self.assertEqual(self.doc()["wait"]["band"], row[0])
                self.assertEqual(self.doc()["history"][-1]["band"], row[0])

    def test_a_redelivered_event_writes_nothing_at_all(self):
        self.paused("test")
        self.at("review")
        self.runs("review")
        self.assertEqual(self.run_tower("step", "0001", "review")[0], 0)
        before = self.stored()
        self.break_verb("put")  # any write now would fail the step
        for _ in range(2):
            code, err = self.run_tower("step", "0001", "review")
            self.assertEqual(code, 0, err)
        self.assertEqual(self.stored(), before)
        self.assertEqual(self.published(), [])
        self.assertEqual(self.ran(), 0)

    def test_a_ticket_waiting_on_another_band_is_recorded_on_the_one_that_holds_it_now(self):
        for stale, now_paused in (("build", "test"), ("test", "build")):
            with self.subTest(waited_on=stale, paused=now_paused):
                self.paused(now_paused)
                self.at("ci", wait={"kind": "paused", "band": stale, "step": "ci", "since": "t1"})
                self.assertEqual(self.run_tower("step", "0001", "ci")[0], 0)
                self.assertEqual(self.doc()["wait"]["band"], now_paused)
                self.assertEqual(self.doc()["history"][-1]["band"], now_paused)

    def test_a_pause_is_checked_before_depends_on(self):
        self.paused("build")
        self.put_doc({"id": "0002", "state": "opened", "history": []}, "0002")
        self.at("assign", depends_on=["0002"])
        self.runs("assign")
        self.assertEqual(self.run_tower("step", "0001", "assign")[0], 0)
        self.assertEqual(self.doc()["wait"]["kind"], "paused")
        self.assertEqual(self.doc()["history"][-1]["step"], "paused")

    def test_a_pause_is_checked_before_a_red_main(self):
        (self.root / "state" / "mainline.main.json").write_text(json.dumps({"state": "red", "line": "NO-GO: x"}))
        for step, band in (("assign", "build"), ("rework", "test"), ("release", "release")):
            with self.subTest(step=step):
                self.paused(band)
                self.at(step)
                code, err = self.run_tower("step", "0001", step)
                self.assertEqual(code, 0, err)
                self.assertEqual(self.doc()["wait"]["kind"], "paused")
                self.assertNotIn("error", self.doc()["history"][-1])

    def test_a_pause_is_checked_before_the_budget(self):
        (self.root / "policy").mkdir()
        (self.root / "policy" / "rework.env").write_text("SPEND_BUDGET_TICKET_USD=1\n")
        self.paused("build")
        for step in ("assign", "rework"):
            with self.subTest(step=step):
                self.at(step, spend=[{"role": "dev-worker", "cost_usd": 5.0, "at": "t"}])
                code, err = self.run_tower("step", "0001", step)
                self.assertEqual(code, 0, err)
                self.assertEqual(self.doc()["state"], tower.PRECONDITION[step])
                self.assertEqual(self.doc()["wait"]["kind"], "paused")

    def test_an_event_already_applied_is_dropped_before_the_pause_is_looked_at(self):
        self.paused("build")
        self.put_doc({"id": "0001", "state": "pr-opened", "history": []})
        before = self.stored()
        code, _ = self.run_tower("step", "0001", "assign")
        self.assertEqual(code, 0)
        self.assertEqual(self.stored(), before)

    def test_a_held_ticket_is_not_stranded(self):
        self.paused("build")
        self.at("assign")
        self.run_tower("step", "0001", "assign")
        before = self.stored()
        code, _ = self.run_tower("resume", "0001")
        self.assertEqual(code, 1)
        self.assertEqual(self.stored(), before)
        self.assertEqual(self.published(), [])

    def test_redelivered_rework_events_count_no_attempt_and_no_spend(self):
        """docs/adr/0149 §9, proof 5."""
        self.paused("test")
        self.at("rework", attempt=1, spend=[{"role": "dev-worker", "cost_usd": 0.5}])
        self.runs("rework", "pr-opened")
        for _ in range(3):
            self.assertEqual(self.run_tower("step", "0001", "rework")[0], 0)
        doc = self.doc()
        self.assertEqual(doc["attempt"], 1)
        self.assertEqual(doc["spend"], [{"role": "dev-worker", "cost_usd": 0.5}])
        self.assertNotIn("rework", doc)
        self.assertEqual([h["step"] for h in doc["history"]], ["open", "paused"])
        self.assertEqual(self.ran(), 0)

    def test_the_pauses_are_read_once_and_only_for_a_step_with_a_row(self):
        for step, row in ROWS.items():
            for band in (None, row[0] if row else "spec"):
                with self.subTest(step=step, paused=band):
                    (self.root / "gets.log").unlink(missing_ok=True)
                    self.paused(*([band] if band else []))
                    self.at(step)
                    self.runs(step)
                    self.run_tower("step", "0001", step)
                    reads = (self.root / "gets.log").read_text().splitlines().count("pauses bands")
                    self.assertEqual(reads, 1 if row else 0)

    def test_an_unreadable_pauses_document_refuses_the_step_and_resume_restarts_it(self):
        cases = (("exit 2", 2, ""), ("exit 3 with a document", 3, '{"bands": {}}'),
                 ("killed after a document", "killed", '{"bands": {}}'),
                 ("not JSON", 0, "half a docu"), ("a list", 0, "[]"), ("nothing", 0, ""))
        for label, rc, out in cases:
            with self.subTest(label):
                (self.root / "bus.log").unlink(missing_ok=True)
                (self.root / "ran").unlink(missing_ok=True)
                self.answers(rc, out)
                self.at("assign")
                self.runs("assign", "pr-opened")
                code, _ = self.run_tower("step", "0001", "assign")
                self.assertEqual(code, 1)
                self.assertEqual(self.ran(), 0)
                self.assertEqual(self.published(), [])
                doc = self.doc()
                self.assertEqual(doc["state"], "opened")
                self.assertNotIn("wait", doc)
                entry = doc["history"][-1]
                self.assertEqual((entry["step"], entry["state"]), ("assign", "opened"))
                self.assertTrue(entry["error"])
                (self.root / "pauses.rc").unlink()
                self.assertEqual(self.run_tower("resume", "0001")[0], 0)
                self.assertEqual(self.published(), [{"ticket": "0001", "step": "assign"}])

    def test_a_step_without_a_row_runs_when_the_pauses_cannot_be_read(self):
        self.answers(3, "")
        for step in (s for s, row in ROWS.items() if not row):
            with self.subTest(step=step):
                (self.root / "ran").unlink(missing_ok=True)
                self.at(step)
                self.runs(step)
                code, err = self.run_tower("step", "0001", step)
                self.assertEqual(code, 0, err)
                self.assertEqual(self.ran(), 1)

    def test_an_unrecordable_hold_is_a_failure_and_still_runs_nothing(self):
        self.paused("build")
        self.at("assign")
        self.runs("assign")
        self.break_verb("put")
        code, _ = self.run_tower("step", "0001", "assign")
        self.assertEqual(code, 1)
        self.assertEqual(self.ran(), 0)
        self.assertEqual(self.published(), [])

    def test_a_running_step_writes_its_result_and_the_next_one_is_held(self):
        """docs/adr/0149 §9, proof 4: Test is paused while `ci` runs."""
        self.paused("test")
        (self.root / "landing.json").write_text((self.root / "state" / "pauses.bands.json").read_text())
        (self.root / "state" / "pauses.bands.json").unlink()
        self.at("ci")
        self.step_script("ci", "cp landing.json state/pauses.bands.json\necho '{\"state\": \"ci-passed\"}'\n")
        self.assertEqual(self.run_tower("step", "0001", "ci")[0], 0)
        self.assertEqual(self.doc()["state"], "ci-passed")
        self.assertEqual(self.published(), [{"ticket": "0001", "step": "merge"}])
        self.runs("merge", "merged")
        self.assertEqual(self.run_tower("step", "0001", "merge")[0], 0)
        self.assertEqual(self.ran(), 0)
        self.assertEqual(self.doc()["wait"]["band"], "test")

    def test_a_step_that_runs_leaves_no_paused_wait_behind(self):
        # A wait is what lets a ticket be closed (§5): one whose step runs is not at rest.
        self.at("ci", wait={"kind": "paused", "band": "build", "step": "ci", "since": "t1"})
        self.runs("ci", "ci-passed")
        self.assertEqual(self.run_tower("step", "0001", "ci")[0], 0)
        self.assertEqual(self.ran(), 1)
        self.assertNotIn("wait", self.doc())

    def test_commands_are_never_held(self):
        self.paused(*BAND_STATES)
        self.assertEqual(self.command("open", "0001")[0], 0)
        self.assertEqual(self.command("request", "0002")[0], 0)
        self.put_doc({"id": "0003", "state": "questions", "history": [],
                      "questions": [{"question": "which?"}]}, "0003")
        self.assertEqual(self.command("answer", "0003", ANSWER="the first")[0], 0)
        self.put_doc({"id": "0004", "state": "pr-opened",
                      "history": [{"step": "ci", "state": "pr-opened", "at": "t", "error": "step exited 1"}]},
                     "0004")
        self.assertEqual(self.command("resume", "0004")[0], 0)
        self.put_doc({"id": "0005", "state": "requested",
                      "history": [{"step": "clarify", "state": "requested", "at": "t",
                                   "error": "step exited 1: screen: flagged"}]}, "0005")
        self.ticket_file("0005")
        self.assertEqual(self.command("screen-clear", "0005")[0], 0)
        self.assertEqual([(m["ticket"], m["step"]) for m in self.published()],
                         [("0001", "assign"), ("0002", "clarify"), ("0003", "answer"), ("0004", "ci"),
                          ("0005", "clarify")])

    def test_a_confirmed_intake_requests_spec_and_the_step_is_held_when_it_runs(self):
        self.paused(*BAND_STATES)
        proposal = {"n": 1, "title": "A banner", "problem": "None yet.", "criteria": ["A banner shows."],
                    "perimeter": ["src/banner.py"]}
        self.put_doc({"id": "0007", "kind": "intake", "state": "proposed", "proposal": [proposal], "history": []},
                     "0007")
        code, err = self.command("intake-confirm", "0007", DECISIONS='["confirm"]')
        self.assertEqual(code, 0, err)
        born = self.doc("0007")["tickets"][0]
        self.assertEqual(self.published(), [{"ticket": born, "step": "spec"}])
        self.runs("spec", "opened")
        self.assertEqual(self.run_tower("step", born, "spec")[0], 0)
        self.assertEqual(self.ran(), 0)
        self.assertEqual(self.doc(born)["wait"]["band"], "spec")


class Pause(PauseCase):
    def test_pause_writes_the_band_and_its_history_and_publishes_nothing(self):
        code, err = self.command("pause", "build", REASON="freeze", PAUSE_BY="ada", PAUSE_VIA="console")
        self.assertEqual(code, 0, err)
        doc = self.pauses()
        record = doc["bands"]["build"]
        self.assertRegex(record["since"], STAMP)
        self.assertEqual(record, {"since": record["since"], "by": "ada", "via": "console", "reason": "freeze"})
        self.assertEqual(doc["history"], [{"band": "build", "paused": True, "at": record["since"], "by": "ada",
                                           "via": "console", "reason": "freeze"}])
        self.assertEqual(self.published(), [])

    def test_who_and_through_what_default(self):
        self.assertEqual(self.command("pause", "spec", REASON="r")[0], 0)
        record = self.pauses()["bands"]["spec"]
        self.assertEqual((record["by"], record["via"]), ("unauthenticated", "cli"))
        self.assertEqual(self.command("unpause", "spec", REASON="r")[0], 0)
        last = self.pauses()["history"][-1]
        self.assertEqual((last["by"], last["via"]), ("unauthenticated", "cli"))

    def test_each_of_the_four_bands_can_be_paused_and_the_history_keeps_every_press(self):
        for band in BAND_STATES:
            self.assertEqual(self.command("pause", band, REASON=f"hold {band}")[0], 0, band)
        self.assertEqual(sorted(self.pauses()["bands"]), sorted(BAND_STATES))
        self.assertEqual(self.command("unpause", "build", REASON="done", PAUSE_BY="bob", PAUSE_VIA="console")[0], 0)
        doc = self.pauses()
        self.assertEqual(sorted(doc["bands"]), ["release", "spec", "test"])
        self.assertEqual([(h["band"], h["paused"]) for h in doc["history"]],
                         [("spec", True), ("build", True), ("test", True), ("release", True), ("build", False)])
        last = doc["history"][-1]
        self.assertRegex(last["at"], STAMP)
        self.assertEqual(last, {"band": "build", "paused": False, "at": last["at"], "by": "bob", "via": "console",
                                "reason": "done"})

    def test_the_reasons_whitespace_is_collapsed(self):
        self.assertEqual(self.command("pause", "test", REASON="  the  launch\n\tis   on \n")[0], 0)
        self.assertEqual(self.pauses()["bands"]["test"]["reason"], "the launch is on")

    def test_a_reason_of_512_characters_is_the_longest_accepted(self):
        self.assertEqual(tower.REASON_MAX, 512)
        self.assertEqual(self.command("pause", "spec", REASON="x" * 512)[0], 0)
        self.assertEqual(self.command("pause", "test", REASON="  " + "a  " * 255 + "bb   ")[0], 0,
                         "512 once the whitespace is collapsed")
        before = self.stored()
        self.assertEqual(self.command("pause", "build", REASON="x" * 513)[0], 1)
        self.assertEqual(self.stored(), before)

    def test_pause_refusals_change_nothing(self):
        self.assertEqual(self.command("pause", "build", REASON="first", PAUSE_BY="ada")[0], 0)
        before = self.stored()
        cases = (("design", "r"), ("Build", "r"), ("build", "second"), ("test", ""), ("test", "  \n\t "))
        for band, reason in cases:
            with self.subTest(band=band, reason=reason):
                self.assertEqual(self.command("pause", band, REASON=reason, PAUSE_BY="bob")[0], 1)
                self.assertEqual(self.stored(), before)
        self.assertEqual(self.command("pause", "test")[0], 1, "no REASON at all")
        self.assertEqual(self.stored(), before)

    def test_a_band_already_paused_names_who_paused_it_and_since_when(self):
        self.paused("release")
        code, err = self.command("pause", "release", REASON="again", PAUSE_BY="bob")
        self.assertEqual(code, 1)
        self.assertIn("ada", err)
        self.assertIn(SINCE, err)

    def test_an_unwritable_pause_is_not_reported_as_done(self):
        for marker in ("fail-put", "kill-put"):  # the store refuses, or dies
            with self.subTest(marker):
                (self.root / marker).touch()
                self.assertEqual(self.command("pause", "build", REASON="r")[0], 1)
                self.assertIsNone(self.pauses())
                (self.root / marker).unlink()


class Unpause(PauseCase):
    def hold(self, step, ticket="0001", **fields):
        """A ticket the tower held, through the machine."""
        self.at(step, ticket, **fields)
        self.ticket_file(ticket)
        self.assertEqual(self.run_tower("step", ticket, step)[0], 0)
        self.assertEqual(self.doc(ticket)["wait"]["kind"], "paused")

    def test_the_wait_is_dropped_the_unpause_recorded_and_the_step_requested(self):
        self.paused("build")
        self.hold("assign")
        before = self.doc()
        code, err = self.command("unpause", "build", REASON="r", PAUSE_BY="bob", PAUSE_VIA="console")
        self.assertEqual(code, 0, err)
        doc = self.doc()
        self.assertNotIn("wait", doc)
        self.assertEqual(doc["state"], "opened")
        self.assertEqual(doc["history"][:-1], before["history"])
        entry = doc["history"][-1]
        self.assertRegex(entry.pop("at"), STAMP)
        self.assertEqual(entry, {"step": "unpaused", "state": "opened", "by": "bob", "via": "console",
                                 "band": "build", "resumed": "assign"})
        self.assertEqual(self.published(), [{"ticket": "0001", "step": "assign"}])
        self.assertEqual(self.pauses()["bands"], {})
        self.runs("assign", "pr-opened")
        self.assertEqual(self.run_tower("step", "0001", "assign")[0], 0)
        self.assertEqual(self.ran(), 1)

    def test_the_unpause_entry_carries_the_attempt_and_the_defaults(self):
        self.paused("test")
        self.hold("rework", attempt=2)
        self.command("unpause", "test", REASON="r")
        entry = self.doc()["history"][-1]
        self.assertEqual((entry["attempt"], entry["by"], entry["via"]), (2, "unauthenticated", "cli"))

    def test_only_the_tickets_waiting_on_that_band_at_their_steps_state_are_requested(self):
        self.paused("build", "test")
        # Waiting on build, at its step's precondition: requested.
        self.hold("assign", "0002")
        self.hold("ci", "0006")
        self.paused("build")
        # Waiting on another band, on either side of the alphabet.
        others = {"0003": ("review", "test"), "0004": ("clarify", "spec"), "0005": ("release", "release")}
        for tid, (step, band) in others.items():
            self.at(step, tid, wait={"kind": "paused", "band": band, "step": step, "since": "t"})
        # Waiting on build but no longer where its step starts, again on either side.
        stale = {"0007": "ci-passed", "0008": "review"}
        for tid, state in stale.items():
            self.put_doc({"id": tid, "state": state, "history": [],
                          "wait": {"kind": "paused", "band": "build", "step": "ci", "since": "t"}}, tid)
        self.at("assign", "0009", wait={"kind": "depends_on", "blocking": ["0002"]})
        self.ticket_file("0001.intake", *others, *stale, "0009", "0010")  # 0010 has no document
        self.ticket_file("0006")
        untouched = {tid: self.doc(tid) for tid in (*others, *stale, "0009")}
        code, err = self.command("unpause", "build", REASON="r")
        self.assertEqual(code, 0, err)
        self.assertCountEqual(self.published(),
                              [{"ticket": "0002", "step": "assign"}, {"ticket": "0006", "step": "ci"}])
        for tid, doc in untouched.items():
            self.assertEqual(self.doc(tid), doc, tid)
        self.assertIsNone(self.doc("0010"))

    def test_the_tickets_are_the_ones_of_tickets_dir(self):
        self.paused("build")
        self.at("assign")
        self.ticket_file("0001", directory="backlog")
        self.run_tower("step", "0001", "assign")
        self.assertEqual(self.command("unpause", "build", REASON="r", TICKETS_DIR="backlog")[0], 0)
        self.assertEqual(self.published(), [{"ticket": "0001", "step": "assign"}])

    def test_another_paused_band_of_the_row_takes_the_wait_over(self):
        self.paused("build", "test")
        self.hold("ci")
        self.assertEqual(self.doc()["wait"]["band"], "build")
        history = self.doc()["history"]
        self.assertEqual(self.command("unpause", "build", REASON="r")[0], 0)
        doc = self.doc()
        self.assertEqual((doc["wait"]["kind"], doc["wait"]["band"], doc["wait"]["step"]), ("paused", "test", "ci"))
        self.assertEqual(doc["history"], history, "nothing resumed, so no unpaused entry")
        self.assertEqual(self.published(), [])
        self.assertEqual(self.command("unpause", "test", REASON="r")[0], 0)
        self.assertEqual(self.published(), [{"ticket": "0001", "step": "ci"}])
        self.assertNotIn("wait", self.doc())

    def test_whichever_band_of_the_row_is_unpaused_first_the_other_takes_over(self):
        for step, row in ROWS.items():
            if len(row) < 2:
                continue
            for first, other in (row, row[::-1]):
                with self.subTest(step=step, unpaused_first=first):
                    (self.root / "bus.log").unlink(missing_ok=True)
                    self.paused(first)
                    self.hold(step)
                    self.paused(*row)  # the other one is paused while the ticket waits
                    self.assertEqual(self.command("unpause", first, REASON="r")[0], 0)
                    self.assertEqual(self.doc()["wait"]["band"], other)
                    self.assertEqual(self.published(), [])
                    self.assertEqual(self.command("unpause", other, REASON="r")[0], 0)
                    self.assertEqual(self.published(), [{"ticket": "0001", "step": step}])
                    self.assertNotIn("wait", self.doc())

    def test_the_walk_goes_on_past_a_ticket_another_band_still_holds(self):
        self.paused("build", "test")
        self.hold("ci", "0001")
        self.hold("assign", "0002")
        self.assertEqual(self.command("unpause", "build", REASON="r")[0], 0)
        self.assertEqual(self.doc("0001")["wait"]["band"], "test")
        self.assertEqual(self.published(), [{"ticket": "0002", "step": "assign"}])

    def test_the_walk_goes_on_past_a_ticket_that_cannot_be_written(self):
        self.paused("build")
        self.hold("assign", "0001")
        self.hold("assign", "0002")
        (self.root / "fail-put-tickets-0001").touch()
        self.assertEqual(self.command("unpause", "build", REASON="r")[0], 1)
        self.assertEqual(self.published(), [{"ticket": "0002", "step": "assign"}])
        self.assertEqual(self.doc("0001")["wait"]["band"], "build")
        self.assertNotIn("wait", self.doc("0002"))

    def test_a_paused_band_outside_the_row_does_not_hold_the_ticket_back(self):
        self.paused("build", "spec", "release")
        self.hold("ci")
        self.assertEqual(self.command("unpause", "build", REASON="r")[0], 0)
        self.assertEqual(self.published(), [{"ticket": "0001", "step": "ci"}])

    def test_unpausing_a_band_not_paused_finishes_an_unpause_cut_short(self):
        self.paused()
        self.ticket_file("0001")
        self.at("assign", wait={"kind": "paused", "band": "build", "step": "assign", "since": "t"})
        bands = self.pauses()
        code, err = self.command("unpause", "build", REASON="r")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.pauses(), bands, "no band record for a band that was not paused")
        self.assertEqual(self.published(), [{"ticket": "0001", "step": "assign"}])
        self.assertNotIn("wait", self.doc())

    def test_unpause_refusals_change_nothing(self):
        self.paused("test")
        self.hold("review")
        before = self.stored()
        cases = (("design", "r"), ("build", "r"), ("spec", "r"), ("release", "r"), ("test", ""), ("test", " \n "),
                 ("test", "x" * 513))
        for band, reason in cases:
            with self.subTest(band=band, reason=reason[:8]):
                self.assertEqual(self.command("unpause", band, REASON=reason)[0], 1)
                self.assertEqual(self.stored(), before)
                self.assertEqual(self.published(), [])

    def test_a_failed_publish_is_recorded_and_resume_restarts_each_ticket(self):
        self.paused("build")
        self.hold("assign", "0001")
        self.hold("assign", "0002")
        self.break_verb("publish")
        self.assertEqual(self.command("unpause", "build", REASON="r")[0], 1)
        for tid in ("0001", "0002"):
            entry = self.doc(tid)["history"][-1]
            self.assertEqual((entry["step"], entry["state"]), ("assign", "opened"), tid)
            self.assertTrue(entry["error"], tid)
            self.assertNotIn("wait", self.doc(tid))
        self.mend_verb("publish")
        for tid in ("0001", "0002"):
            self.assertEqual(self.run_tower("resume", tid)[0], 0, tid)
        self.assertEqual(self.published(), [{"ticket": "0001", "step": "assign"},
                                            {"ticket": "0002", "step": "assign"}])

    def test_a_ticket_that_cannot_be_written_is_not_requested(self):
        self.paused("build")
        self.hold("assign", "0001")
        self.hold("assign", "0002")
        self.break_verb("put-tickets")
        self.assertEqual(self.command("unpause", "build", REASON="r")[0], 1)
        self.assertEqual(self.published(), [])
        for tid in ("0001", "0002"):
            self.assertEqual(self.doc(tid)["wait"]["band"], "build", tid)

    def test_a_band_record_that_cannot_be_written_unpauses_nothing(self):
        self.paused("build")
        self.hold("assign")
        self.break_verb("put-pauses")
        before = self.stored()
        self.assertEqual(self.command("unpause", "build", REASON="r")[0], 1)
        self.assertEqual(self.stored(), before)
        self.assertEqual(self.published(), [])


REFUSED_STATES = ("merged", "main-green", "rolled-back", "held")
IN_FLIGHT = ("requested", "spec-ready", "opened", "pr-opened", "review", "ci-passed", "ci-failed")


def failed(state):
    return {"step": "assign", "state": state, "at": "t", "error": "step exited 1"}


def fine(state):
    return {"step": "open", "state": state, "at": "t"}


class Close(PauseCase):
    def setUp(self):
        super().setUp()
        self.ticket_file("0005")

    def ticket(self, state, history=None, tid="0005", **fields):
        self.put_doc({"id": tid, "state": state, "history": [fine(state)] if history is None else history,
                      **fields}, tid)

    def close(self, tid="0005", **env):
        return self.command("close", tid, **{"OUTCOME": "dropped", "REASON": "not wanted", **env})

    def assert_refused(self, **env):
        before = self.stored()
        code, err = self.close(**env)
        self.assertEqual(code, 1, err)
        self.assertEqual(self.stored(), before)
        self.assertEqual(self.published(), [])
        return err

    def test_the_record_it_writes(self):
        history = [fine("questions")]
        self.ticket("questions", history, attempt=2, spec={"title": "t"},
                    wait={"kind": "paused", "band": "spec", "step": "answer", "since": "t"})
        before = self.doc("0005")
        code, err = self.close(OUTCOME="pivoted", REASON="  now \n a  banner ", CLOSE_BY="ada", CLOSE_VIA="console")
        self.assertEqual(code, 0, err)
        doc = self.doc("0005")
        self.assertEqual(doc["state"], "closed")
        closed = doc.pop("closed")
        self.assertRegex(closed["at"], STAMP)
        self.assertEqual(closed, {"outcome": "pivoted", "reason": "now a banner", "by": "ada", "via": "console",
                                  "at": closed["at"], "from": "questions", "superseded_by": None})
        entry = doc["history"].pop()
        self.assertEqual(entry, {"step": "close", "state": "closed", "at": closed["at"], "by": "ada",
                                 "via": "console", "outcome": "pivoted", "attempt": 2})
        self.assertNotIn("wait", doc)
        del before["wait"]
        self.assertEqual(dict(doc, state="questions"), before, "everything else stays")
        self.assertEqual(self.published(), [])

    def test_who_and_through_what_default(self):
        self.ticket("needs-human")
        self.assertEqual(self.close()[0], 0)
        doc = self.doc("0005")
        self.assertEqual((doc["closed"]["by"], doc["closed"]["via"], doc["closed"]["from"]),
                         ("unauthenticated", "cli", "needs-human"))
        self.assertNotIn("attempt", doc["history"][-1])

    def test_a_ticket_at_rest_closes(self):
        cases = {"questions": ("questions", {}), "needs-human": ("needs-human", {})}
        for state in IN_FLIGHT:
            # The last entry failed, whatever came before it: stranded.
            cases[f"stranded at {state}"] = (state, {"history": [fine(state), failed(state), failed(state)]})
            cases[f"failed last at {state}"] = (state, {"history": [failed(state), fine(state), failed(state)]})
        cases["held by a pause"] = ("pr-opened", {"wait": {"kind": "paused", "band": "test", "step": "ci"}})
        cases["waiting on a dependency"] = ("opened", {"wait": {"kind": "depends_on", "blocking": ["0007"]}})
        for label, (state, fields) in cases.items():
            with self.subTest(label):
                self.ticket(state, **fields)
                code, err = self.close()
                self.assertEqual(code, 0, err)
                self.assertEqual(self.doc("0005")["state"], "closed")
                self.assertEqual(self.doc("0005")["closed"]["from"], state)

    def test_a_ticket_in_flight_is_told_to_pause_its_band_first(self):
        for state in IN_FLIGHT:
            for label, history in (("fine", [fine(state)]), ("failed once, then fine", [failed(state), fine(state)]),
                                   ("an older failure", [fine(state), failed(state), fine(state)]),
                                   ("no history", [])):
                with self.subTest(state=state, history=label):
                    self.ticket(state, history)
                    self.assertIn("pause its band, then close", self.assert_refused())

    def test_code_on_main_and_a_held_canary_are_never_closed(self):
        for state in REFUSED_STATES:
            for label, fields in (("at rest", {}), ("stranded", {"history": [failed(state)]}),
                                  ("waiting", {"wait": {"kind": "paused", "band": "release", "step": "release"}})):
                with self.subTest(state=state, how=label):
                    self.ticket(state, **fields)
                    self.assert_refused()

    def test_an_intake_is_not_closed_here(self):
        for state, history in (("intake", [failed("intake")]), ("questions", [fine("questions")])):
            with self.subTest(state=state):
                self.ticket(state, history, kind="intake")
                self.assert_refused()

    def test_a_closed_ticket_is_not_closed_again(self):
        self.ticket("questions")
        self.assertEqual(self.close()[0], 0)
        self.assert_refused(OUTCOME="pivoted", REASON="second thoughts")

    def test_the_outcomes_are_the_closed_list(self):
        for outcome in ("dropped", "superseded", "pivoted"):
            with self.subTest(outcome=outcome):
                self.ticket("questions")
                self.ticket_file("0006")
                extra = {"SUPERSEDED_BY": "0006"} if outcome == "superseded" else {}
                code, err = self.close(OUTCOME=outcome, **extra)
                self.assertEqual(code, 0, err)
                self.assertEqual(self.doc("0005")["closed"]["outcome"], outcome)
                self.assertEqual(self.doc("0005")["history"][-1]["outcome"], outcome)
        self.ticket("questions")
        for outcome in ("", "done", "Dropped", "drop", "zzz", "a"):
            with self.subTest(outcome=outcome):
                self.assert_refused(OUTCOME=outcome)

    def test_a_reason_is_required_and_bounded(self):
        self.ticket("questions")
        for reason in ("", "  \n\t ", "x" * 513):
            with self.subTest(reason=reason[:8]):
                self.assert_refused(REASON=reason)
        self.assertEqual(self.close(REASON="x" * 512)[0], 0)

    def test_superseded_names_another_ticket_of_tickets_dir_that_is_not_closed(self):
        # One ticket before and one after it, in any state but closed.
        for other, state in (("0003", "opened"), ("0009", "ci-passed"), ("0003", "ci-failed"), ("0009", "held")):
            with self.subTest(by=other, state=state):
                self.ticket("questions")
                self.ticket_file(other)
                self.ticket(state, tid=other)
                code, err = self.close(OUTCOME="superseded", SUPERSEDED_BY=other)
                self.assertEqual(code, 0, err)
                self.assertEqual(self.doc("0005")["closed"]["superseded_by"], other)
        self.ticket("questions")
        self.ticket_file("0008")  # a ticket not yet opened has no document
        self.assertEqual(self.close(OUTCOME="superseded", SUPERSEDED_BY="0008")[0], 0)

    def test_superseded_refusals(self):
        self.ticket("questions")
        self.ticket_file("0006")
        self.ticket("closed", tid="0006")
        self.ticket("opened", tid="0004")  # a document, but no ticket in TICKETS_DIR
        for label, by in (("none", ""), ("itself", "0005"), ("closed", "0006"), ("no such ticket", "0042"),
                          ("not in TICKETS_DIR", "0004")):
            with self.subTest(label):
                self.assert_refused(OUTCOME="superseded", SUPERSEDED_BY=by)

    def test_a_ticket_an_open_ticket_depends_on_is_not_closed(self):
        # One ticket before and one after it, open in any state.
        for dependant, state in (("0003", "opened"), ("0009", "ci-failed"), ("0003", "ci-passed"), ("0009", "held")):
            with self.subTest(dependant=dependant, state=state):
                self.ticket("questions")
                self.ticket_file("0004.intake", dependant)
                self.ticket(state, tid=dependant, depends_on=["0005"])
                self.assert_refused()
                (self.root / "state" / f"tickets.{dependant}.json").unlink()

    def test_only_an_open_dependant_keeps_it_open(self):
        self.ticket("questions")
        self.ticket_file("0003", "0004", "0007")
        self.ticket("closed", tid="0003", depends_on=["0005"])
        self.ticket("opened", tid="0004", depends_on=["0007"])
        code, err = self.close()
        self.assertEqual(code, 0, err)

    def test_a_queued_event_for_a_closed_ticket_is_dropped(self):
        self.ticket("opened", history=[failed("opened")])
        self.assertEqual(self.close()[0], 0)
        before = self.stored()
        for step in tower.PRECONDITION:
            with self.subTest(step=step):
                self.runs(step)
                code, err = self.run_tower("step", "0005", step)
                self.assertEqual(code, 0, err)
                self.assertEqual(self.stored(), before)
        self.assertEqual(self.ran(), 0)
        self.assertEqual(self.command("resume", "0005")[0], 1)
        self.assertEqual(self.published(), [])

    def test_a_closed_ticket_holds_no_files(self):
        self.assertNotIn("closed", assign.HOLDING)
        self.assertNotIn("closed", tower.PRECONDITION.values())
        self.assertNotIn("closed", tower.NEXT)

    def test_an_unwritable_close_is_not_reported_as_done(self):
        self.ticket("questions")
        self.break_verb("put")
        before = self.stored()
        self.assertEqual(self.close()[0], 1)
        self.assertEqual(self.stored(), before)
