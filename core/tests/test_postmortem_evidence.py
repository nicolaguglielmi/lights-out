"""Tests for what core/postmortem.py does with an investigation (docs/adr/0141 §6),
written from the ADR and from the unchanged parts of docs/adr/0044 §3 and §5,
never from the implementation: a document may hold `evidence` and
`investigation`; the anchor `evidence:<n>` prints `$ <argv>` and the quote
verbatim, and without such evidence the reason is `names no evidence in the
incident`; the header gains one investigation line; and a document that was
never investigated keeps today's bytes (the golden below was produced by the
code of the commit before M101 and is pasted here, not recomputed).

It drives the three documented subcommands (validate, check, render) as the
shell wrapper does: a failure is exit 1 with the reason alone on stdout.
ci/postmortem.sh proves the same through core/postmortem.sh with a stub
harness; this is the same rules, in-process, with the exact bytes.

Assumptions where the ADR leaves a detail open (also A15 and A16 of
ci/postmortem.sh): evidence and investigation come together or not at all;
the argv is joined by spaces when no word needs quoting; the investigation
line's wording is free, but it is one line of the header and it names the
source.
"""

import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PM = [sys.executable, str(ROOT / "core" / "postmortem.py")]

INCIDENT = {
    "kind": "incident",
    "name": "pm-evidence",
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
EVIDENCE = [
    {"claim": "the cache was cold", "command": ["gcloud", "logging", "read", "resource.type=cloud_run_revision", "--limit=20"],
     "exit": 0, "output_sha256": "1" * 64, "quote": "upstream cache-cold-7a1d: connection refused"},
    {"claim": "the revision failed", "command": ["gcloud", "run", "revisions", "list", "--service=backend"],
     "exit": 0, "output_sha256": "2" * 64, "quote": 'state: FAILED\nrollback: "PENDING" in $HOME \\ 100%'},
]
INVESTIGATION = {
    "source": "plug@0123456789ab", "harness": "some-cli", "provider": "some-provider", "model": "model-served-7",
    "hypothesis": "the cache was cold", "confidence": "medium", "commands": 3, "refused": 1,
    "rejected": [{"finding": 3, "reason": "finding 3 quotes text command 1 did not print"}], "input_sha256": "3" * 64,
}
RUN = {"harness": "stub-harness", "provider": "stub-provider", "model": "stub-model-7"}


def calls(*anchors):
    timeline = [{"event": "E0 the canary is released", "anchor": "release:0.2.0-candidate"}]
    timeline += [{"event": "E%d the evidence" % (i + 1), "anchor": a} for i, a in enumerate(anchors)]
    return [{"name": "file_postmortem", "args": {
        "title": "Cold cache", "timeline": timeline,
        "causes": [{"cause": "the endpoint fails when its cache is cold", "evidence": "the 25% stage error_rate"}],
        "actions": [{"title": "Test the cold-cache path", "problem": "nothing exercises a cold cache",
                     "acceptance": "a test fails when the cache is empty"}]}}]


# What the commit before M101 rendered for INCIDENT, calls("log:1"), the ticket 0001 and RUN: the bytes a document
# that was never investigated must keep.
GOLDEN_MD = """# Post mortem pm-evidence: Cold cache

- Window: 2026-11-04T10:00:00Z to 2026-11-04T10:05:00Z
- Release: 0.2.0-candidate (rolled-back), stable 0.1.0-m2
- Chain: none: not released by the tower
- Model: written by stub-provider stub-model-7

## Timeline

- E0 the canary is released (`release:0.2.0-candidate`)
  > release 0.2.0-candidate: rolled-back, image stub-image
- E1 the evidence (`log:1`)
  > [launchpad] 25%: NO-GO error_rate rolled back

## Contributing causes

- the endpoint fails when its cache is cold — the 25% stage error_rate

## Action items

- Test the cold-cache path — ticket 0001
"""


class Tmp(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, self.dir, True)

    def doc(self, **over):
        doc = copy.deepcopy(INCIDENT)
        doc.update(over)
        path = self.dir / "incident.json"
        path.write_text(json.dumps(doc), encoding="utf-8")
        return path

    def investigated(self, **over):
        return self.doc(evidence=copy.deepcopy(EVIDENCE), investigation=copy.deepcopy(INVESTIGATION), **over)

    def pm(self, *args):
        got = subprocess.run(PM + [str(a) for a in args], capture_output=True, text=True, cwd=str(self.dir))
        return got.returncode, got.stdout.strip(), got.stderr

    def check(self, incident, anchors):
        (self.dir / "calls.json").write_text(json.dumps(calls(*anchors)), encoding="utf-8")
        rc, out, err = self.pm("check", incident, self.dir / "calls.json", self.dir / "checked.json")
        checked = json.loads((self.dir / "checked.json").read_text()) if rc == 0 else None
        return rc, out, checked

    def render(self, incident, anchors, ticket="0001"):
        rc, out, checked = self.check(incident, anchors)
        self.assertEqual(rc, 0, out)
        (self.dir / "tickets.json").write_text(json.dumps({"1": ticket}))
        (self.dir / "run.json").write_text(json.dumps(RUN))
        outdir = self.dir / "rendered"
        outdir.mkdir(exist_ok=True)
        rc, out, err = self.pm("render", self.dir / "checked.json", self.dir / "tickets.json", self.dir / "run.json", outdir)
        self.assertEqual(rc, 0, out + err)
        return (outdir / "postmortem.md").read_text(encoding="utf-8"), json.loads((outdir / "postmortem.json").read_text())


class Validate(Tmp):
    def test_an_investigated_incident_is_an_incident(self):
        rc, out, _ = self.pm("validate", self.investigated())
        self.assertEqual((rc, out), (0, ""))

    def test_an_incident_without_evidence_still_is_one(self):
        self.assertEqual(self.pm("validate", self.doc())[:2], (0, ""))

    def test_evidence_and_investigation_come_together_and_well_formed(self):
        # A15
        base = {"evidence": EVIDENCE, "investigation": INVESTIGATION}
        bad = {
            "evidence without investigation": {"evidence": EVIDENCE},
            "investigation without evidence": {"investigation": INVESTIGATION},
            "evidence not a list": dict(base, evidence="see command 1"),
            "evidence empty": dict(base, evidence=[]),
            "an entry without a quote": dict(base, evidence=[{k: v for k, v in EVIDENCE[0].items() if k != "quote"}]),
            "an entry with an empty quote": dict(base, evidence=[dict(EVIDENCE[0], quote="")]),
            "an entry without a claim": dict(base, evidence=[{k: v for k, v in EVIDENCE[0].items() if k != "claim"}]),
            "a command that is a string": dict(base, evidence=[dict(EVIDENCE[0], command="gcloud logging read")]),
            "a command with a number in it": dict(base, evidence=[dict(EVIDENCE[0], command=["gcloud", 7])]),
            "an investigation that is a string": dict(base, investigation="done"),
        }
        for label, extra in bad.items():
            with self.subTest(label):
                path = self.doc(**extra)
                rc, out, _ = self.pm("validate", path)
                self.assertEqual(rc, 1)
                self.assertEqual(out, "%s is not an incident document: %s" % (path, out.split(": ", 1)[1]))
                self.assertTrue(out.split(": ", 1)[1])


class EvidenceAnchor(Tmp):
    def test_it_prints_the_argv_then_the_quote_lines_verbatim(self):
        rc, out, checked = self.check(self.investigated(), ["evidence:1", "evidence:2"])
        self.assertEqual(rc, 0, out)
        first, second = (e["evidence"] for e in checked["timeline"][1:])
        self.assertEqual(first, ["$ gcloud logging read resource.type=cloud_run_revision --limit=20",
                                 "upstream cache-cold-7a1d: connection refused"])
        self.assertEqual(second, ["$ gcloud run revisions list --service=backend",
                                  "state: FAILED", 'rollback: "PENDING" in $HOME \\ 100%'])

    def test_its_number_is_its_position_in_the_documents_list(self):
        rc, out, checked = self.check(self.investigated(), ["evidence:2"])
        self.assertEqual(rc, 0, out)
        self.assertIn("gcloud run revisions list", checked["timeline"][1]["evidence"][0])

    def test_a_number_the_list_does_not_reach_is_a_missing_anchor(self):
        for anchor in ("evidence:3", "evidence:10", "evidence:0"):
            with self.subTest(anchor):
                rc, out, _ = self.check(self.investigated(), ["log:1", anchor])
                self.assertEqual(rc, 1)
                if anchor != "evidence:0":
                    self.assertEqual(out, 'timeline entry 3: anchor "%s" names no evidence in the incident' % anchor)
                else:
                    self.assertIn('timeline entry 3: anchor "evidence:0"', out)

    def test_an_incident_that_was_never_investigated_has_no_evidence_to_name(self):
        rc, out, _ = self.check(self.doc(), ["evidence:1"])
        self.assertEqual(rc, 1)
        self.assertEqual(out, 'timeline entry 2: anchor "evidence:1" names no evidence in the incident')

    def test_it_is_not_a_known_anchor_without_a_number(self):
        for anchor in ("evidence:", "evidence:two", "evidence"):
            with self.subTest(anchor):
                rc, out, _ = self.check(self.investigated(), [anchor])
                self.assertEqual(rc, 1)
                self.assertIn('timeline entry 2: anchor "%s"' % anchor, out)

    def test_the_role_is_told_that_every_number_starts_at_1(self):
        """docs/adr/0159 §7: a model that counts from 0 names an alert the incident does not hold."""
        self.assertEqual(self.check(self.investigated(), ["alert:0"])[0], 1)
        prompt = " ".join((ROOT / "roles/ops-triage/prompt.md").read_text(encoding="utf-8").split())
        self.assertIn("`log:<n>`, `alert:<n>` and `evidence:<n>` are numbered from 1", prompt)

    def test_the_other_anchors_are_unchanged_by_the_evidence(self):
        rc, out, checked = self.check(self.investigated(), ["log:1", "alert:1", "release:0.2.0-candidate@25"])
        self.assertEqual(rc, 0, out)
        self.assertEqual(checked["timeline"][1]["evidence"], ["[launchpad] 25%: NO-GO error_rate rolled back"])


class Header(Tmp):
    def test_an_investigated_incident_gains_one_line_that_names_its_source(self):
        md, js = self.render(self.investigated(), ["evidence:1"])
        header = md.split("\n## Timeline\n", 1)[0].splitlines()
        lines = [ln for ln in header if "nvestigation" in ln]
        self.assertEqual(len(lines), 1, header)
        self.assertIn(INVESTIGATION["source"], lines[0])
        # the rest of the header is the one it always had
        self.assertEqual([ln for ln in header if ln not in lines], GOLDEN_MD.split("\n## Timeline\n", 1)[0].splitlines())

    def test_the_evidence_is_printed_under_its_event(self):
        md, _ = self.render(self.investigated(), ["evidence:1", "evidence:2"])
        lines = md.splitlines()
        i = lines.index(next(ln for ln in lines if ln.startswith("- E1 the evidence")))
        self.assertEqual(lines[i + 1:i + 3], ["  > $ gcloud logging read resource.type=cloud_run_revision --limit=20",
                                              "  > upstream cache-cold-7a1d: connection refused"])
        j = lines.index(next(ln for ln in lines if ln.startswith("- E2 the evidence")))
        self.assertEqual(lines[j + 2:j + 4], ["  > state: FAILED", '  > rollback: "PENDING" in $HOME \\ 100%'])


class NeverInvestigated(Tmp):
    """A document without evidence keeps today's bytes (ADR 0141 §8: "keeps today's bytes and its replay keys")."""

    def test_the_post_mortem_of_an_incident_without_evidence_is_the_one_it_always_was(self):
        md, js = self.render(self.doc(), ["log:1"])
        self.assertEqual(md, GOLDEN_MD)
        self.assertEqual(sorted(js), ["actions", "causes", "chain", "incident", "release", "run", "timeline", "title", "window"])
        self.assertNotIn("nvestigation", md)

    def test_the_checked_document_has_the_keys_it_always_had(self):
        rc, out, checked = self.check(self.doc(), ["log:1"])
        self.assertEqual(rc, 0)
        self.assertEqual(sorted(checked), ["actions", "causes", "chain", "incident", "release", "timeline", "title", "window"])


class EndToEnd(Tmp):
    """core/postmortem_cmd.py on an investigated incident, as ./go postmortem runs it, with a stand-in harness and
    tracker in a scratch tree that links to core/ and roles/. ci/postmortem.sh cannot hold these cases (its shell
    is at its debt, docs/adr/0094), so they are here: the role is given the incident whole, its timeline anchors
    to the admitted findings, and what is printed under them is what the incident holds."""

    def setUp(self):
        super().setUp()
        self.tree = self.dir / "tree"
        (self.tree / "adapters" / "adk").mkdir(parents=True)
        (self.tree / "adapters" / "stub-tracker").mkdir()
        for name in ("core", "roles"):
            (self.tree / name).symlink_to(ROOT / name)
        (self.tree / "adapters" / "adk" / "run.sh").write_text(
            "set -eu\ncp \"$INPUT\" \"$OUT/input.seen.json\"\ncp \"$CALLS_FILE\" \"$OUT/calls.json\"\n"
            "printf '%s' '" + json.dumps(RUN) + "' > \"$OUT/run.json\"\n", encoding="utf-8")
        (self.tree / "adapters" / "stub-tracker" / "put.sh").write_text(
            "cat > /dev/null\necho filed >> \"$FILED\"\necho 0001\n", encoding="utf-8")

    def run_cmd(self, incident, anchors):
        (self.dir / "calls.json").write_text(json.dumps(calls(*anchors)), encoding="utf-8")
        env = dict(os.environ, INCIDENT=str(incident), AGENT_HARNESS="adk", TRACKER="stub-tracker",
                   POSTMORTEM_OUT=str(self.dir / "out"), CALLS_FILE=str(self.dir / "calls.json"),
                   FILED=str(self.dir / "filed"))
        got = subprocess.run([sys.executable, "core/postmortem_cmd.py"], cwd=str(self.tree), env=env,
                             capture_output=True, text=True)
        return got.returncode, got.stdout, got.stderr

    def written(self):
        return (self.dir / "out" / "pm-evidence" / "postmortem.md").read_text(encoding="utf-8")

    def test_the_role_is_given_the_investigated_incident_whole(self):
        incident = self.investigated()
        rc, out, err = self.run_cmd(incident, ["evidence:1", "evidence:2"])
        self.assertEqual((rc, out.splitlines()), (0, ["GO: postmortem — 1 action item(s): tickets 0001"]), err)
        seen = (self.dir / "out" / "pm-evidence" / "out" / "input.seen.json").read_bytes()
        self.assertEqual(seen, incident.read_bytes())

    def test_the_post_mortem_prints_what_the_incident_holds_under_the_events(self):
        rc, out, err = self.run_cmd(self.investigated(), ["evidence:1", "evidence:2"])
        self.assertEqual(rc, 0, err)
        md = self.written()
        self.assertIn("  > $ gcloud logging read resource.type=cloud_run_revision --limit=20\n"
                      "  > upstream cache-cold-7a1d: connection refused\n", md)
        self.assertIn("  > $ gcloud run revisions list --service=backend\n  > state: FAILED\n"
                      '  > rollback: "PENDING" in $HOME \\ 100%\n', md)
        header = md.split("\n## Timeline\n")[0].splitlines()
        self.assertEqual(len([ln for ln in header if INVESTIGATION["source"] in ln]), 1)

    def test_an_anchor_past_the_evidence_is_a_no_go_and_no_ticket_is_filed(self):
        rc, out, err = self.run_cmd(self.investigated(), ["evidence:3"])
        self.assertEqual(rc, 1)
        self.assertEqual(out.splitlines(),
                         ['NO-GO: postmortem — timeline entry 2: anchor "evidence:3" names no evidence in the incident'])
        self.assertFalse((self.dir / "filed").exists(), "a ticket was filed for a post mortem that was refused")
        self.assertFalse((self.dir / "out" / "pm-evidence" / "postmortem.md").exists())

    def test_an_incident_that_was_never_investigated_renders_as_it_always_did(self):
        rc, out, err = self.run_cmd(self.doc(), ["log:1"])
        self.assertEqual((rc, out.splitlines()), (0, ["GO: postmortem — 1 action item(s): tickets 0001"]), err)
        self.assertEqual(self.written(), GOLDEN_MD)

    def test_an_investigation_without_its_evidence_is_refused_before_the_role_runs(self):
        incident = self.doc(investigation=copy.deepcopy(INVESTIGATION))
        rc, out, err = self.run_cmd(incident, ["log:1"])
        self.assertEqual(rc, 1)
        self.assertRegex(out.strip(), r"^NO-GO: postmortem — .*incident.json is not an incident document: \S")
        self.assertEqual(len(out.splitlines()), 1)
        self.assertFalse((self.dir / "out" / "pm-evidence" / "out").exists(), "the harness ran")


if __name__ == "__main__":
    unittest.main()
