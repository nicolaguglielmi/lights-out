"""Tests for core/investigate.py and the driver core/investigate.sh, written from
docs/adr/0141 §6 (admission), §7 (the surface and its refusals) and §8
(determinism), never from the implementation.

The command lines are the ones the driver and the task state: `python3
core/investigate.py admit <incident.json> <out-dir> <commands-dir> <dest.json>`
(exit 0 writes dest and prints one line, exit 1 prints the reason and writes
nothing) and `sh core/investigate.sh` with INCIDENT and AGENT_HARNESS in the
environment, as ./go passes them. Every case works in a temp dir and writes
nothing under this checkout's .crew/.

Assumptions where the ADR leaves a detail open, the ones a reader should know:
  A1  the final message's shape is §3's: an object with a non-empty
      "hypothesis", a "confidence" of high, medium or low, and an "evidence"
      list; a message that is not that is refused whole (exit 1, no dest).
  A2  a rejected finding is {finding, reason}: its 1-based position in the
      message's list, and a non-empty reason that names what is wrong (the
      command number, "refused", the exit code, "claim", "quote").
  A3  the driver refuses a document that already holds "investigation"
      (§8: an investigated document is a new ops-triage input; investigating
      it again would pay for a run admission then refuses).
  A4  the DELIVERY values the entry runs under, and the one a profile that
      is not on Google Cloud sets, are read from adapter and profile config
      (adapters/<h>/investigate.env, profiles/l1.env), because
      ci/vendor-free.sh keeps every delivery name out of core/.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _conf_key_var():
    """The harness's key variable, read from its conformance.env (ci/model-free.sh: core/ names no key)."""
    for line in (ROOT / "adapters" / "gemini-cli" / "conformance.env").read_text(encoding="utf-8").splitlines():
        if line.startswith("KEY_VAR="):
            return line.split("=", 1)[1]
    raise AssertionError("adapters/gemini-cli/conformance.env has no KEY_VAR=")


KEY_VAR = _conf_key_var()
ADMIT = [sys.executable, str(ROOT / "core" / "investigate.py"), "admit"]

INCIDENT = {
    "kind": "incident",
    "name": "inv-demo",
    "window": {"from": "2026-11-04T10:00:00Z", "to": "2026-11-04T10:05:00Z"},
    "release": {
        "version": "0.2.0-candidate",
        "stable": "0.1.0-m2",
        "stages": [{"pct": 25, "verdict": "NO-GO: slo — error_rate 1.000", "numbers": ["slo: error_rate 1.000"]}],
        "verdict": "rolled-back",
        "held_at": None,
        "image": "stub-image",
    },
    "alerts": [{"headline": "NO-GO: slo — error_rate 1.000", "version": "0.2.0-candidate", "stable": "0.1.0-m2",
                "stage": {"pct": 25, "verdict": "NO-GO: slo — error_rate 1.000", "numbers": ["slo: error_rate 1.000"]}}],
    "logs": ["[launchpad] 25%: NO-GO error_rate rolled back"],
    "chain": None,
}
RUN = {"harness": "some-cli", "provider": "some-provider", "model": "model-served-7", "source": "plug@0123456789ab",
       "thinking": "low", "turns": 3}
ARGV = ["gcloud", "logging", "read", "resource.type=cloud_run_revision", "--limit=20", "--format=json"]
PLAIN_OUT = "2026-11-04T10:32:41Z ERROR upstream cache-cold-7a1d: connection refused\n2026-11-04T10:32:42Z ERROR retry exhausted\n"
JSON_OUT = json.dumps([
    {"timestamp": "2026-11-04T10:32:41Z", "textPayload": 'he said "boom"\ttwice\nand left café'},
    {"timestamp": "2026-11-04T10:32:42Z", "jsonPayload": {"message": "second entry", "detail": ["x", "needle-in-a-list"]}},
], indent=2) + "\n"


def sha256(data):
    return hashlib.sha256(data).hexdigest()


class Tmp(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.incident = self.dir / "incident.json"
        self.incident.write_text(json.dumps(INCIDENT, indent=2) + "\n", encoding="utf-8")
        self.out = self.dir / "out"
        self.cmds = self.dir / "commands"
        self.dest = self.dir / "dest.json"
        self.out.mkdir()
        self.cmds.mkdir()
        self.set_run()

    def set_run(self, run=None):
        (self.out / "run.json").write_text(json.dumps(RUN if run is None else run), encoding="utf-8")

    def record(self, n, argv=ARGV, out=PLAIN_OUT, exit=0, refused=False):
        (self.cmds / ("%d.json" % n)).write_text(json.dumps({"n": n, "argv": argv, "exit": exit, "refused": refused}))
        (self.cmds / ("%d.out" % n)).write_bytes(out.encode("utf-8"))
        (self.cmds / ("%d.err" % n)).write_text("")

    def final(self, obj=None, text=None, **fields):
        """The model's final message: a JSON object (or the raw text given)."""
        if text is None:
            body = {"hypothesis": "the cache was cold", "confidence": "high", "evidence": []}
            body.update(obj or {})
            body.update(fields)
            text = json.dumps(body)
        (self.out / "final.md").write_text(text + "\n", encoding="utf-8")

    def admit(self, dest=None):
        got = subprocess.run(ADMIT + [str(self.incident), str(self.out), str(self.cmds), str(dest or self.dest)],
                             capture_output=True, text=True, cwd=str(self.dir))
        return got

    def admitted(self, dest=None):
        got = self.admit(dest)
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        return json.loads((dest or self.dest).read_text(encoding="utf-8")), got

    def refused(self, dest=None):
        """Exit 1, one reason on stdout, no document written."""
        got = self.admit(dest)
        self.assertEqual(got.returncode, 1, got.stdout + got.stderr)
        self.assertTrue(got.stdout.strip(), "a refusal prints its reason on stdout")
        self.assertEqual(len(got.stdout.splitlines()), 1, got.stdout)
        self.assertFalse((dest or self.dest).exists(), "a refusal writes no document")
        return got.stdout.strip()

    @staticmethod
    def finding(claim="the cache was cold", command=1, quote="cache-cold-7a1d", **more):
        f = {"claim": claim, "command": command, "quote": quote}
        f.update(more)
        return f


class Admission(Tmp):
    """ADR 0141 §6: a finding is admitted when command n exists, was not
    refused and exited 0, claim and quote are non-empty, and quote is a
    substring of n.out or of one string value of it when n.out is JSON."""

    def test_a_quote_a_recorded_command_printed_is_admitted(self):
        self.record(1)
        self.final(evidence=[self.finding(quote="upstream cache-cold-7a1d: connection refused")])
        doc, _ = self.admitted()
        self.assertEqual(len(doc["evidence"]), 1)
        self.assertEqual(doc["investigation"]["rejected"], [])

    def test_the_evidence_entry_is_the_recorded_fact_not_the_models_word(self):
        self.record(1, exit=0)
        self.final(evidence=[self.finding(claim="  the cache was cold  ", quote="cache-cold-7a1d")])
        doc, _ = self.admitted()
        ev = doc["evidence"][0]
        self.assertEqual(set(ev), {"claim", "command", "exit", "output_sha256", "quote"})
        self.assertEqual(ev["command"], ARGV)
        self.assertEqual(ev["exit"], 0)
        self.assertEqual(ev["output_sha256"], sha256(PLAIN_OUT.encode("utf-8")))
        self.assertEqual(ev["quote"], "cache-cold-7a1d")
        self.assertEqual(ev["claim"].strip(), "the cache was cold")

    def test_what_the_model_says_about_a_command_never_overrides_the_record(self):
        # The model lists an exit, a hash and a time of its own: none enters (§6: no model time enters).
        self.record(1)
        self.final(evidence=[self.finding(exit=0, output_sha256="0" * 64, time="2026-11-04T10:33:00Z",
                                          timestamp="2026-11-04T10:33:00Z", argv=["gcloud", "run", "services", "delete"])])
        doc, _ = self.admitted()
        ev = doc["evidence"][0]
        self.assertEqual(set(ev), {"claim", "command", "exit", "output_sha256", "quote"})
        self.assertEqual(ev["output_sha256"], sha256(PLAIN_OUT.encode("utf-8")))
        self.assertEqual(ev["command"], ARGV)
        self.assertNotIn("2026-11-04T10:33:00Z", json.dumps(doc))

    def test_each_finding_cites_its_own_command(self):
        other = ["gcloud", "run", "services", "describe", "backend", "--region=europe-west1"]
        self.record(1)
        self.record(2, argv=other, out="status: ready\nlatestReadyRevisionName: backend-00007\n")
        self.final(evidence=[self.finding(command=2, quote="latestReadyRevisionName: backend-00007"),
                             self.finding(command=1, quote="retry exhausted")])
        doc, _ = self.admitted()
        self.assertEqual([e["command"] for e in doc["evidence"]], [other, ARGV])
        self.assertEqual([e["quote"] for e in doc["evidence"]], ["latestReadyRevisionName: backend-00007", "retry exhausted"])

    def test_a_quote_inside_one_json_string_value_is_admitted_through_gclouds_escaping(self):
        # gcloud's JSON escapes a quote, a tab, a newline and non-ASCII text: the raw output holds
        # the escaped form, one string value holds the real text.
        self.record(1, out=JSON_OUT)
        self.assertNotIn('he said "boom"', JSON_OUT)
        self.final(evidence=[
            self.finding(quote='he said "boom"\ttwice\nand left café'),
            self.finding(quote='he said "boom"'),
            self.finding(quote="needle-in-a-list"),
        ])
        doc, _ = self.admitted()
        self.assertEqual(len(doc["evidence"]), 3)
        self.assertEqual(doc["investigation"]["rejected"], [])

    def test_the_raw_output_of_a_json_command_is_a_quote_source_too(self):
        self.record(1, out=JSON_OUT)
        self.final(evidence=[self.finding(quote='"timestamp": "2026-11-04T10:32:41Z"')])
        doc, _ = self.admitted()
        self.assertEqual(len(doc["evidence"]), 1)

    GOOD = {"claim": "the cache was cold", "command": 1, "quote": "cache-cold-7a1d"}
    NOT_PRINTED = r"print|substring|output|not (in|found)"
    REJECTED = (
        # label, the records (n -> kwargs of record()), the bad finding as the model wrote it, what the reason says
        ("no such command", {1: {}}, dict(GOOD, command=7), r"7"),
        ("a command that is not a number", {1: {}}, dict(GOOD, command=None), r"command"),
        ("no command field", {1: {}}, {"claim": "c", "quote": "cache-cold-7a1d"}, r"command"),
        ("a refused command", {1: dict(exit=2, refused=True, out="")}, GOOD, r"refus"),
        ("a refused command whose record holds output", {1: dict(exit=2, refused=True)}, GOOD, r"refus"),
        ("a command that exited non-zero", {1: dict(exit=1)}, GOOD, r"exit"),
        ("a command that exited 130", {1: dict(exit=130)}, GOOD, r"130"),
        ("an empty claim", {1: {}}, dict(GOOD, claim=""), r"claim"),
        ("no claim", {1: {}}, {"command": 1, "quote": "cache-cold-7a1d"}, r"claim"),
        ("an empty quote", {1: {}}, dict(GOOD, quote=""), r"quote"),
        ("no quote", {1: {}}, {"claim": "c", "command": 1}, r"quote"),
        ("a quote no command printed", {1: {}}, dict(GOOD, quote="cache-hot-9f3e: never printed"), NOT_PRINTED),
        ("a quote another command printed", {1: {}, 2: dict(out="only the second command prints this\n")},
         dict(GOOD, command=2), NOT_PRINTED),
        ("the unescaped form of a quote in a command whose output is not JSON",
         {1: dict(out='plain text: he said \\"boom\\"\n')}, dict(GOOD, quote='he said "boom"'), NOT_PRINTED),
        ("a quote that spans two JSON string values",
         {1: dict(out=json.dumps({"a": "first value", "b": "second value"}))}, dict(GOOD, quote="first value second value"),
         NOT_PRINTED),
        ("a finding that is not an object", {1: {}}, "the cache was cold", r"object|finding"),
    )

    def test_every_other_finding_is_listed_with_its_reason(self):
        for label, records, bad, why in self.REJECTED:
            with self.subTest(label):
                shutil.rmtree(self.cmds)
                self.cmds.mkdir()
                for n, kw in records.items():
                    self.record(n, **kw)
                self.record(9)  # the good finding's command: it prints "connection refused"
                self.final(evidence=[self.finding(command=9, quote="connection refused"), bad])
                doc, _ = self.admitted()
                self.assertEqual(len(doc["evidence"]), 1, "only the good finding is evidence")
                rej = doc["investigation"]["rejected"]
                self.assertEqual(len(rej), 1, rej)
                self.assertEqual(rej[0]["finding"], 2, "the second finding of the message")
                self.assertRegex(rej[0]["reason"].lower(), why)

    def test_a_rejection_does_not_disturb_the_findings_around_it(self):
        self.record(1)
        self.final(evidence=[self.finding(quote="connection refused"), self.finding(quote="forged text"),
                             self.finding(quote="retry exhausted"), self.finding(command=9)])
        doc, got = self.admitted()
        self.assertEqual([e["quote"] for e in doc["evidence"]], ["connection refused", "retry exhausted"])
        self.assertEqual([r["finding"] for r in doc["investigation"]["rejected"]], [2, 4])
        self.assertTrue(all(r["reason"].strip() for r in doc["investigation"]["rejected"]))

    def test_the_investigation_block_counts_every_recorded_call_and_copies_the_run_as_data(self):
        self.record(1)
        self.record(2, argv=["gcloud", "run", "services", "delete", "backend"], out="", exit=2, refused=True)
        self.record(3, argv=["gcloud", "run", "revisions", "list"], out="", exit=1)
        self.final(evidence=[self.finding()], hypothesis="  the cache was cold  ", confidence="medium")
        doc, _ = self.admitted()
        inv = doc["investigation"]
        self.assertEqual(set(inv), {"source", "harness", "provider", "model", "hypothesis", "confidence", "commands",
                                    "refused", "rejected", "input_sha256"})
        self.assertEqual((inv["source"], inv["harness"], inv["provider"], inv["model"]),
                         (RUN["source"], RUN["harness"], RUN["provider"], RUN["model"]))
        self.assertEqual(inv["hypothesis"].strip(), "the cache was cold")
        self.assertEqual(inv["confidence"], "medium")
        self.assertEqual((inv["commands"], inv["refused"]), (3, 1))
        self.assertEqual(inv["input_sha256"], sha256(self.incident.read_bytes()))

    def test_source_and_model_are_copied_whatever_they_say(self):
        # core names no vendor: it copies what the adapter's run.json says.
        self.set_run({"harness": "h-9", "provider": "p-9", "model": "m-9", "source": "anything@abcdef"})
        self.record(1)
        self.final(evidence=[self.finding()])
        doc, _ = self.admitted()
        inv = doc["investigation"]
        self.assertEqual((inv["source"], inv["harness"], inv["provider"], inv["model"]),
                         ("anything@abcdef", "h-9", "p-9", "m-9"))

    def test_the_document_gains_the_two_keys_and_loses_nothing(self):
        self.record(1)
        self.final(evidence=[self.finding()])
        doc, _ = self.admitted()
        self.assertEqual({k: v for k, v in doc.items() if k not in ("evidence", "investigation")}, INCIDENT)
        self.assertEqual(set(doc) - set(INCIDENT), {"evidence", "investigation"})

    def test_the_input_is_never_rewritten(self):
        self.record(1)
        self.final(evidence=[self.finding()])
        before = self.incident.read_bytes()
        self.admitted()
        self.assertEqual(self.incident.read_bytes(), before)

    def test_the_summary_is_the_line_the_driver_prints_after_its_dash(self):
        # ADR §7.6: "<k> evidence admitted, <r> rejected, <c> commands (<source>, <harness> <model>)".
        self.record(1)
        self.record(2, argv=["gcloud", "run", "services", "delete", "backend"], out="", exit=2, refused=True)
        self.final(evidence=[self.finding(), self.finding(quote="forged text")])
        _, got = self.admitted()
        self.assertEqual(got.stdout.strip(),
                         "1 evidence admitted, 1 rejected, 2 commands (%s, %s %s)" % (RUN["source"], RUN["harness"], RUN["model"]))


class FinalMessage(Tmp):
    """ADR 0141 §3: the final message is one JSON object, or the content of a
    single json code fence (assumption A1 for what a malformed one does)."""

    OBJ = {"hypothesis": "the cache was cold", "confidence": "low",
           "evidence": [{"claim": "the cache was cold", "command": 1, "quote": "cache-cold-7a1d"}]}

    def setUp(self):
        super().setUp()
        self.record(1)

    def test_a_bare_object_is_admitted(self):
        self.final(text=json.dumps(self.OBJ))
        doc, _ = self.admitted()
        self.assertEqual(len(doc["evidence"]), 1)

    def test_a_pretty_printed_bare_object_is_admitted(self):
        self.final(text=json.dumps(self.OBJ, indent=2))
        self.admitted()

    def test_a_single_json_fence_is_admitted_with_prose_around_it(self):
        self.final(text="Findings follow.\n\n```json\n%s\n```\n\nDone." % json.dumps(self.OBJ, indent=2))
        doc, _ = self.admitted()
        self.assertEqual(doc["investigation"]["hypothesis"], "the cache was cold")

    def test_a_fence_alone_is_admitted(self):
        self.final(text="```json\n%s\n```" % json.dumps(self.OBJ))
        self.admitted()

    def test_two_fences_are_refused(self):
        fence = "```json\n%s\n```" % json.dumps(self.OBJ)
        self.final(text=fence + "\n\nand again:\n\n" + fence)
        self.refused()

    def test_text_that_is_not_json_is_refused(self):
        self.final(text="The cache was cold; see command 1.")
        self.refused()

    def test_prose_before_a_bare_object_is_refused(self):
        self.final(text="Here is my answer: " + json.dumps(self.OBJ))
        self.refused()

    def test_a_fence_that_is_not_json_is_refused(self):
        self.final(text="```json\n{hypothesis: nope\n```")
        self.refused()

    def test_an_empty_final_message_is_refused(self):
        self.final(text="")
        self.refused()

    def test_a_json_array_is_not_an_object(self):
        self.final(text=json.dumps([self.OBJ]))
        self.refused()

    def test_confidence_high_medium_and_low_are_copied(self):
        for level in ("high", "medium", "low"):
            with self.subTest(level):
                self.final(dict(self.OBJ, confidence=level))
                doc, _ = self.admitted()
                self.assertEqual(doc["investigation"]["confidence"], level)
                self.dest.unlink()

    def test_any_other_confidence_is_refused(self):
        for bad in ("certain", "HIGH", "", None, 3, ["high"]):
            with self.subTest(repr(bad)):
                self.final(dict(self.OBJ, confidence=bad))
                self.refused()

    def test_a_message_without_confidence_or_hypothesis_or_a_list_is_refused(self):
        for label, mutate in (("confidence", lambda o: o.pop("confidence")),
                              ("hypothesis", lambda o: o.pop("hypothesis")),
                              ("empty hypothesis", lambda o: o.update(hypothesis="")),
                              ("evidence", lambda o: o.pop("evidence")),
                              ("evidence not a list", lambda o: o.update(evidence="see command 1"))):
            with self.subTest(label):
                obj = json.loads(json.dumps(self.OBJ))
                mutate(obj)
                self.final(text=json.dumps(obj))
                self.refused()

    def test_no_final_message_and_no_run_are_refused(self):
        self.refused()  # setUp wrote a record and no final.md
        self.final(text=json.dumps(self.OBJ))
        (self.out / "run.json").unlink()
        self.refused()


class ZeroAdmitted(Tmp):
    """§6: "At least one admitted" is part of the definition. With zero admitted
    the result is NO-GO and the incident is not rewritten."""

    def test_a_message_listing_no_finding_is_refused(self):
        self.record(1)
        self.final(evidence=[])
        self.assertTrue(self.refused())

    def test_a_message_whose_findings_are_all_rejected_is_refused_and_writes_nothing(self):
        self.record(1)
        self.final(evidence=[self.finding(quote="forged one"), self.finding(command=4), self.finding(claim="")])
        before = self.incident.read_bytes()
        self.assertTrue(self.refused())
        self.assertEqual(self.incident.read_bytes(), before)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()),
                         ["commands", "incident.json", "out"], "nothing is left beside the inputs")

    def test_one_admitted_among_many_rejected_is_a_go(self):
        self.record(1)
        self.final(evidence=[self.finding(quote="forged one"), self.finding(command=4), self.finding()])
        doc, _ = self.admitted()
        self.assertEqual(len(doc["evidence"]), 1)
        self.assertEqual(len(doc["investigation"]["rejected"]), 2)

    def test_a_run_with_no_recorded_call_admits_nothing(self):
        self.final(evidence=[self.finding()])
        self.refused()


class Determinism(Tmp):
    """§8: admission over the same document and directory gives the same bytes."""

    def fixture(self):
        self.record(1, out=JSON_OUT)
        self.record(2, argv=["gcloud", "run", "services", "delete", "backend"], out="", exit=2, refused=True)
        self.final(evidence=[self.finding(quote="needle-in-a-list"), self.finding(quote="forged"), self.finding(command=2)])

    def test_two_runs_give_the_same_bytes(self):
        self.fixture()
        first, _ = self.admitted(self.dir / "a.json")
        second, _ = self.admitted(self.dir / "b.json")
        self.assertEqual((self.dir / "a.json").read_bytes(), (self.dir / "b.json").read_bytes())
        self.assertEqual(first, second)

    def test_a_run_into_an_existing_file_gives_the_same_bytes(self):
        self.fixture()
        self.admitted(self.dir / "a.json")
        again = (self.dir / "a.json").read_bytes()
        (self.dir / "a.json").unlink()
        self.admitted(self.dir / "a.json")
        self.assertEqual((self.dir / "a.json").read_bytes(), again)

    def test_the_directory_order_does_not_matter(self):
        # The same record written in another order is the same record.
        self.fixture()
        self.admitted(self.dir / "a.json")
        shutil.rmtree(self.cmds)
        self.cmds.mkdir()
        self.record(2, argv=["gcloud", "run", "services", "delete", "backend"], out="", exit=2, refused=True)
        self.record(1, out=JSON_OUT)
        self.admitted(self.dir / "b.json")
        self.assertEqual((self.dir / "a.json").read_bytes(), (self.dir / "b.json").read_bytes())

    def test_the_output_is_a_document_the_post_mortem_validates(self):
        self.fixture()
        self.admitted()
        sys.path.insert(0, str(ROOT))
        try:
            from core import postmortem
        finally:
            sys.path.pop(0)
        doc = postmortem.validate(str(self.dest))
        self.assertEqual(doc["name"], INCIDENT["name"])


class AlreadyInvestigated(Tmp):
    """§8: an investigated document is a new input; admission never stacks a
    second investigation on a first."""

    def test_admission_refuses_a_document_that_holds_an_investigation(self):
        self.record(1)
        self.final(evidence=[self.finding()])
        first, _ = self.admitted()
        self.incident = self.dest
        again = self.dir / "again.json"
        reason = self.refused(again)
        self.assertRegex(reason.lower(), r"investigat")
        self.assertEqual(json.loads(self.dest.read_text(encoding="utf-8")), first)


# --- the driver: ./go investigate -----------------------------------------------


def conf(path, key):
    """KEY= in a config file, or ''."""
    try:
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            if line.startswith(key + "="):
                return line[len(key) + 1:].strip().strip("\"'")
    except OSError:
        pass
    return ""


def entries():
    """The adapters with an investigate entry, found as the driver finds them."""
    return sorted(p.parent.name for p in (ROOT / "adapters").glob("*/investigate.sh"))


class Driver(unittest.TestCase):
    """ADR 0141 §7 and "Done when": the driver validates, finds the entry, and
    refuses in one NO-GO line; at L0 it is a line and no container, key or
    account."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.crew_before = (ROOT / ".crew").exists()
        self.addCleanup(lambda: self.assertEqual((ROOT / ".crew").exists(), self.crew_before,
                                                 "the driver wrote under this checkout's .crew/"))
        self.fixture = ROOT / "fixtures" / "incidents" / "demo-rollback.json"
        self.fixture_bytes = self.fixture.read_bytes()
        self.addCleanup(lambda: self.assertEqual(self.fixture.read_bytes(), self.fixture_bytes, "the fixture changed"))
        self.runs = self.dir / "runs"

    def drive(self, incident, **env):
        base = {"PATH": os.environ["PATH"], "HOME": str(self.dir), "INCIDENT": str(incident),
                "INVESTIGATE_OUT": str(self.runs)}
        base.update(env)
        got = subprocess.run(["sh", "core/investigate.sh"], cwd=str(ROOT), env=base, capture_output=True, text=True,
                             stdin=subprocess.DEVNULL)
        return got

    def one_nogo(self, got):
        self.assertEqual(got.returncode, 1, got.stdout + got.stderr)
        lines = got.stdout.splitlines()
        self.assertEqual(len(lines), 1, got.stdout)
        self.assertTrue(lines[0].startswith("NO-GO: investigate — "), lines[0])
        self.assertNotIn("\x1b[", got.stdout)
        return lines[0]

    def test_l0_prints_exactly_the_no_entry_line_and_leaves_the_fixture_alone(self):
        got = self.drive(self.fixture, AGENT_HARNESS="replay")
        have = ", ".join("adapters/%s" % h for h in entries())
        self.assertEqual(self.one_nogo(got),
                         "NO-GO: investigate — AGENT_HARNESS=replay has no investigate entry; %s has one (docs/adr/0141)" % have)
        self.assertEqual(have, "adapters/gemini-cli", "the ADR's line names the one harness M101 gives an entry")
        self.assertFalse(self.runs.exists(), "no run directory before the entry is found")

    def test_the_entry_is_found_by_the_harness_name_only(self):
        got = self.drive(self.fixture, AGENT_HARNESS="no-such-harness")
        self.assertIn("AGENT_HARNESS=no-such-harness has no investigate entry", self.one_nogo(got))

    def test_the_document_is_validated_before_the_entry_is_looked_for(self):
        # §7 step 1, ADR 0044's P1 (no document), P2 (not an incident) and P3 (a release still in progress).
        doc = json.loads(self.fixture_bytes)
        cases = {
            "P1": self.dir / "missing.json",
        }
        bad = dict(doc, kind="alert")
        (self.dir / "p2.json").write_text(json.dumps(bad))
        cases["P2"] = self.dir / "p2.json"
        inprogress = json.loads(self.fixture_bytes)
        inprogress["release"]["verdict"] = "in-progress"
        (self.dir / "p3.json").write_text(json.dumps(inprogress))
        cases["P3"] = self.dir / "p3.json"
        for label, path in cases.items():
            with self.subTest(label):
                line = self.one_nogo(self.drive(path, AGENT_HARNESS="replay"))
                self.assertNotIn("has no investigate entry", line, "the document is judged first")
                self.assertFalse(self.runs.exists())

    def test_an_investigated_document_never_reaches_a_go(self):
        doc = json.loads(self.fixture_bytes)
        doc["evidence"] = [{"claim": "c", "command": ["gcloud", "logging", "read"], "exit": 0, "output_sha256": "0" * 64,
                            "quote": "q"}]
        doc["investigation"] = {"source": "s", "harness": "h", "provider": "p", "model": "m", "hypothesis": "h",
                                "confidence": "low", "commands": 1, "refused": 0, "rejected": [], "input_sha256": "0" * 64}
        (self.dir / "inv.json").write_text(json.dumps(doc))
        for harness in ("replay", entries()[0]):
            with self.subTest(harness):
                self.one_nogo(self.drive(self.dir / "inv.json", AGENT_HARNESS=harness))
                self.assertFalse(self.runs.exists(), "an investigated document starts no run")

    def test_a_missing_incident_variable_is_one_line(self):
        got = subprocess.run(["sh", "core/investigate.sh"], cwd=str(ROOT),
                             env={"PATH": os.environ["PATH"], "AGENT_HARNESS": "replay"}, capture_output=True, text=True,
                             stdin=subprocess.DEVNULL)
        self.assertEqual(got.returncode, 1)
        self.assertEqual(len(got.stdout.splitlines()), 1, got.stdout)
        self.assertTrue(got.stdout.startswith("NO-GO: investigate — "))


class DeliveryRefusal(unittest.TestCase):
    """ADR 0141 §7.3: before any key is read, the entry refuses a DELIVERY that
    is not on Google Cloud, in the ADR's line. The values come from config
    (assumption A4): adapters/<h>/investigate.env's DELIVERY, a space-separated
    list, and profiles/l1.env's DELIVERY, a profile that is not on Google Cloud."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.harness = entries()[0]
        self.allowed = conf(ROOT / "adapters" / self.harness / "investigate.env", "DELIVERY").split()
        self.assertTrue(self.allowed, "adapters/%s/investigate.env must name the DELIVERY values the entry runs under"
                        % self.harness)
        self.other = conf(ROOT / "profiles" / "l1.env", "DELIVERY")
        self.assertTrue(self.other)
        self.assertNotIn(self.other, self.allowed)
        self.incident = self.dir / "incident.json"
        shutil.copyfile(ROOT / "fixtures" / "incidents" / "demo-rollback.json", self.incident)
        self.shims = self.dir / "shims"
        self.shims.mkdir()
        for tool in ("docker-compose", "docker", "podman", "curl"):
            (self.shims / tool).write_text('#!/bin/sh\necho "%s $*" >> "%s/invoked"\nexit 97\n' % (tool, self.dir))
            (self.shims / tool).chmod(0o755)

    def entry(self, delivery, **extra):
        env = {"PATH": "%s:%s" % (self.shims, os.environ["PATH"]), "HOME": str(self.dir), "DELIVERY": delivery,
               "INCIDENT_FILE": str(self.incident), "OUT": str(self.dir / "out"), "COMMANDS_DIR": str(self.dir / "commands"),
               "THINKING": "low", "MAX_TURNS": "30", "TIMEOUT_S": "900", "TOKEN_BUDGET": "2000000"}
        env.update(extra)
        if delivery is None:
            env.pop("DELIVERY")
        return subprocess.run(["sh", str(ROOT / "adapters" / self.harness / "investigate.sh")], cwd=str(self.dir), env=env,
                              capture_output=True, text=True, stdin=subprocess.DEVNULL)

    def assert_the_line(self, text, delivery):
        """ADR §7.3's line, which names the one Google product ci/vendor-free.sh keeps out of core/: so it is
        judged around that name, the two words between "Cloud Run and" and " with a viewer identity"."""
        head = ("DELIVERY=%s is not on Google Cloud; the investigation reads Cloud Logging, Cloud Run and " % delivery)
        tail = " with a viewer identity and runs only with DELIVERY=%s (docs/adr/0141)" % " or ".join(self.allowed)
        self.assertTrue(text.startswith(head), "%r does not start with %r" % (text, head))
        self.assertTrue(text.endswith(tail), "%r does not end with %r" % (text, tail))
        self.assertRegex(text[len(head):-len(tail)], r"^[A-Z][a-z]+ [A-Z][a-z]+$")

    def test_a_delivery_that_is_not_on_google_cloud_is_refused_with_no_key_set(self):
        got = self.entry(self.other)
        self.assertEqual(got.returncode, 1, got.stdout + got.stderr)
        self.assertEqual(got.stdout, "", "an adapter entry is silent on stdout")
        err = got.stderr.strip().splitlines()
        self.assertEqual(len(err), 1, got.stderr)
        self.assert_the_line(err[0].split(": ", 1)[1] if err[0].startswith("harness-") else err[0], self.other)
        self.assertFalse((self.dir / "invoked").exists(), "no container, no curl: it refuses first")

    def test_the_driver_prints_that_line_as_its_no_go(self):
        # "With PROFILE=l1, the same command prints the DELIVERY NO-GO line with no key set" (Done when).
        runs = self.dir / "runs"
        env = {"PATH": "%s:%s" % (self.shims, os.environ["PATH"]), "HOME": str(self.dir), "INCIDENT": str(self.incident),
               "INVESTIGATE_OUT": str(runs), "AGENT_HARNESS": self.harness, "DELIVERY": self.other}
        got = subprocess.run(["sh", "core/investigate.sh"], cwd=str(ROOT), env=env, capture_output=True, text=True,
                             stdin=subprocess.DEVNULL)
        self.assertEqual(got.returncode, 1, got.stdout + got.stderr)
        lines = got.stdout.splitlines()
        self.assertEqual(len(lines), 1, got.stdout)
        self.assertTrue(lines[0].startswith("NO-GO: investigate — "), lines[0])
        # ADR §7.3 prints the line itself after the dash; the entry's own name before it is not in the ADR's line.
        self.assert_the_line(lines[0][len("NO-GO: investigate — "):], self.other)
        self.assertFalse((self.dir / "invoked").exists())

    def test_an_unset_or_empty_delivery_is_refused_too(self):
        for value in (None, ""):
            with self.subTest(repr(value)):
                got = self.entry(value)
                self.assertEqual(got.returncode, 1)
                self.assertIn("is not on Google Cloud", got.stderr)
                self.assertFalse((self.dir / "invoked").exists())

    def test_the_refusal_comes_before_the_provider_the_key_and_the_token(self):
        # Nothing else is set; the first thing said is the DELIVERY. A key that is a placeholder, a provider that
        # is not the harness's, and a missing token would each have a line of their own.
        got = self.entry(self.other, MODEL_PROVIDER="not-a-provider", **{KEY_VAR: "replace-me"})
        self.assertIn("is not on Google Cloud", got.stderr)
        self.assertEqual(len(got.stderr.strip().splitlines()), 1)

    def test_the_values_the_config_names_are_not_refused_for_their_delivery(self):
        for value in self.allowed:
            with self.subTest(value):
                got = self.entry(value)
                self.assertEqual(got.returncode, 1, "no key is set, so something else refuses")
                self.assertNotIn("is not on Google Cloud", got.stderr)
                self.assertEqual(len(got.stderr.strip().splitlines()), 1, got.stderr)


if __name__ == "__main__":
    unittest.main()
