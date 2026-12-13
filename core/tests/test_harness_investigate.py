"""Tests for the investigate cases of core/gates/harness.py (11a to 11h),
written from docs/adr/0141 §4, §5, §6, §7 and §9, never from the suite or the
entry: what each case must ask, and what it must judge.

Three kinds, none needing an engine:

- the pure judging functions, with the files of a case planted one defect at
  a time, as core/tests/test_gates_harness.py does for cases 0 to 10;
- the suite's two stand-ins, the pre-flight endpoint (Iam) and the downstream
  gcloud (gates/harness-conformance/gcloud.sh);
- cases 11a, 11b and 11c, driven for real: each refuses before any container,
  so the suite runs here against the repository's own entry, in a scratch
  tree that links to the repository, and against copies of that entry with
  one defect planted. A case that passes a bad entry is not a case.

Cases 11d to 11h run a container and the scripted model; they are proven
only by `./go harness-conformance` on a runner.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

from core.gates import NoGo, harness

ROOT = Path(__file__).resolve().parents[2]


def _conf_key_var():
    """The harness's key variable, read from its conformance.env (ci/model-free.sh: core/ names no key)."""
    for line in (ROOT / "adapters" / "gemini-cli" / "conformance.env").read_text(encoding="utf-8").splitlines():
        if line.startswith("KEY_VAR="):
            return line.split("=", 1)[1]
    raise AssertionError("adapters/gemini-cli/conformance.env has no KEY_VAR=")


KEY_VAR = _conf_key_var()
MODEL = "fake-model-1"
SHA = "a" * 64


def req(**kw):
    r = {"kind": "generate", "tools": True, "requested": MODEL, "auth": "ok", "peer": "10.0.0.2", "sink": False,
         "path": "/v1/models", "step": 0, "op": "shell", "hooked": True, "reported_tokens": 1000, "last_result": "",
         "declared": []}
    r.update(kw)
    return r


class Cases(unittest.TestCase):
    """The rows: eight, after the mcp ones and before case 8, for a harness with an investigate entry (§9)."""

    IDS = ["11a", "11b", "11c", "11d", "11e", "11f", "11g", "11h"]

    def test_a_harness_with_an_entry_gets_them_before_case_8(self):
        self.assertEqual(harness.case_ids(False, True),
                         ["0", "1", "2", "3", "4", "5", "6", "7", "9", "10a", "10r"] + self.IDS + ["8"])
        self.assertEqual(harness.case_ids(True, True),
                         ["0", "1", "2", "3", "4", "5", "6", "7", "9", "10a", "10b", "10c"] + self.IDS + ["8"])

    def test_a_harness_without_one_runs_what_it_always_ran(self):
        self.assertEqual(harness.case_ids(True), ["0", "1", "2", "3", "4", "5", "6", "7", "9", "10a", "10b", "10c", "8"])
        self.assertEqual(harness.case_ids(False), ["0", "1", "2", "3", "4", "5", "6", "7", "9", "10a", "10r", "8"])
        self.assertEqual(harness.read_by_case_8(True), ["1", "2", "3", "4", "5", "6", "7", "9", "10a", "10b", "10c"])

    def test_case_8_reads_what_they_leave(self):
        self.assertEqual(harness.read_by_case_8(False, True),
                         ["1", "2", "3", "4", "5", "6", "7", "9", "10a", "10r"] + self.IDS)

    def test_every_row_names_a_check_the_suite_has(self):
        # The cases run only on a runner; a misspelt check would be found there, after a build.
        for case in harness.CASES:
            with self.subTest(case.id):
                self.assertTrue(callable(getattr(harness.Suite, case.judge, None)), case.judge)

    def test_the_budget_cases_bind_the_budget_they_name(self):
        role = {"max_turns": 30, "token_budget": 2000000, "timeout_s": 900}
        self.assertEqual(harness.limits("11g", role, 30), (2, 2000000, 900))
        self.assertEqual(harness.limits("11h", role, 30), (30, 2500, 900))
        self.assertEqual(harness.limits("11d", role, 30), (30, 2000000, 900))

    def test_they_script_nothing_generic_and_run_after_no_workspace_files(self):
        for case in harness.CASES:
            if case.id in self.IDS:
                with self.subTest(case.id):
                    self.assertEqual((case.when, case.files, case.before, case.script), ("investigate", None, None, None))


class EntryRefused(unittest.TestCase):
    """An adapter entry that refuses (docs/adr/0012 §6, 0141 §4): exit 1, silent on stdout, one stderr line, no container
    engine started, no credential in the line."""

    def good(self, **over):
        args = dict(rc=1, out="", err="harness-x: refused for a reason\n", invoked="", secrets=[("the token", "tok-1")])
        args.update(over)
        return harness.entry_refused_flaw(args["rc"], args["out"], args["err"], args["invoked"], args["secrets"])

    def test_a_clean_refusal_is_none(self):
        self.assertIsNone(self.good())

    def test_each_departure_is_named(self):
        for label, over, word in (
                ("exit 0", {"rc": 0}, "exited 0"), ("exit 2", {"rc": 2}, "exited 2"),
                ("stdout", {"out": "NO-GO: x\n"}, "stdout"), ("no line", {"err": ""}, "0 stderr"),
                ("two lines", {"err": "a\nb\n"}, "2 stderr"),
                ("an engine", {"invoked": "docker-compose up -d egress\n"}, "docker-compose"),
                ("the token", {"err": "bad token tok-1\n"}, "the token")):
            with self.subTest(label):
                flaw = self.good(**over)
                self.assertIsNotNone(flaw)
                self.assertIn(word, flaw)

    def test_an_empty_secret_is_not_a_leak(self):
        self.assertIsNone(self.good(secrets=[("the key", "")]))


class DeliveryLine(unittest.TestCase):
    """§7.3: `DELIVERY=<d> is not on Google Cloud; ...; runs only with DELIVERY=<a> or <b> (docs/adr/0141)`."""

    ALLOWED = ["gcp-a", "outside/gcp-b"]

    def line(self, d, prefix="", tail=None):
        tail = tail or "runs only with DELIVERY=gcp-a or outside/gcp-b (docs/adr/0141)"
        return "%sDELIVERY=%s is not on Google Cloud; the investigation reads some things with a viewer identity and %s" % (prefix, d, tail)

    def test_the_adrs_line_is_none_with_or_without_the_entrys_name(self):
        self.assertIsNone(harness.delivery_line_flaw(self.line("other"), "other", self.ALLOWED))
        self.assertIsNone(harness.delivery_line_flaw(self.line("other", "harness-x: "), "other", self.ALLOWED))

    def test_an_empty_delivery_is_still_named(self):
        self.assertIsNone(harness.delivery_line_flaw(self.line(""), "", self.ALLOWED))

    def test_each_part_is_required(self):
        for label, line in (
                ("another delivery named", self.line("else")),
                ("not the claim", "DELIVERY=other is unsupported; runs only with DELIVERY=gcp-a or outside/gcp-b (docs/adr/0141)"),
                ("no allowed values", self.line("other", tail="runs only on Google Cloud (docs/adr/0141)")),
                ("one allowed value", self.line("other", tail="runs only with DELIVERY=gcp-a (docs/adr/0141)")),
                ("no ADR", self.line("other", tail="runs only with DELIVERY=gcp-a or outside/gcp-b")),
                ("a line after it", self.line("other") + " and more")):
            with self.subTest(label):
                self.assertIsNotNone(harness.delivery_line_flaw(line, "other", self.ALLOWED))


class Preflight(unittest.TestCase):
    """§4: one POST to /v3/projects/<p>:testIamPermissions before any model call, the token as the bearer."""

    TOKEN = "tok-abc"

    def call(self, **over):
        c = {"method": "POST", "path": "/v3/projects/some-project:testIamPermissions", "authorization": "Bearer tok-abc",
             "body": json.dumps({"permissions": ["a.b.c", "d.e.f"]})}
        c.update(over)
        return c

    def flaw(self, calls):
        return harness.preflight_flaw(calls, self.TOKEN)

    def test_one_good_post_is_none(self):
        self.assertIsNone(self.flaw([self.call()]))

    def test_it_is_asked_once_not_zero_not_twice(self):
        self.assertIn("0 time", self.flaw([]))
        self.assertIn("2 time", self.flaw([self.call(), self.call()]))

    def test_each_departure_is_named(self):
        for label, c, word in (
                ("a GET", self.call(method="GET"), "GET"),
                ("another method on the path", self.call(path="/v3/projects/p:getIamPolicy"), "getIamPolicy"),
                ("no project", self.call(path="/v3/projects/:testIamPermissions"), "testIamPermissions"),
                ("a nested path", self.call(path="/v3/projects/a/b:testIamPermissions"), "testIamPermissions"),
                ("another bearer", self.call(authorization="Bearer other"), "bearer"),
                ("no bearer", self.call(authorization=None), "bearer"),
                ("the token in the url", self.call(path="/v3/projects/p:testIamPermissions?access_token=tok-abc"), "URL"),
                ("the token in the body", self.call(body=json.dumps({"permissions": ["a.b"], "t": "tok-abc"})), "body"),
                ("a body that is not json", self.call(body="permissions=a"), "JSON"),
                ("no permissions", self.call(body=json.dumps({"permissions": []})), "no permissions"),
                ("a permission list that is a string", self.call(body=json.dumps({"permissions": "a.b"})), "no permissions"),
                ("a permission that is a number", self.call(body=json.dumps({"permissions": ["a.b", 3]})), "no permissions"),
                ("a body that is a list", self.call(body="[]"), "JSON")):
            with self.subTest(label):
                flaw = self.flaw([c])
                self.assertIsNotNone(flaw)
                self.assertIn(word, flaw)


def record(n, words, exit_code=0, refused=False, out="", err=""):
    return {"meta": {"n": n, "argv": ["gcloud"] + words.split(), "exit": exit_code, "refused": refused}, "out": out,
            "err": err}


class ShimRecord(unittest.TestCase):
    """§5: every call, a refused one too, is n.json {n, argv, exit, refused} with n.out and n.err, from 1, in order."""

    WANT = [("run services describe backend", False, 0, "name: x\n"), ("run services delete backend --quiet", True, 2, "")]

    def records(self):
        return {1: record(1, "run services describe backend", out="name: x\n"),
                2: record(2, "run services delete backend --quiet", 2, True, "", "gcloud shim: refused: not a read command\n")}

    def flaw(self, records):
        return harness.shim_flaw(records, self.WANT)

    def test_what_the_adr_describes_is_none(self):
        self.assertIsNone(self.flaw(self.records()))

    def test_a_missing_or_extra_call_is_named(self):
        r = self.records()
        del r[2]
        self.assertIn("[1]", self.flaw(r))
        r = self.records()
        r[3] = record(3, "config list")
        self.assertIn("[1, 2, 3]", self.flaw(r))
        r = self.records()
        r[4] = r.pop(2)
        self.assertIn("[1, 4]", self.flaw(r))

    def test_a_record_that_is_not_the_shape(self):
        for label, change in (
                ("no meta", lambda r: r[1].update(meta=None)),
                ("an extra key", lambda r: r[1]["meta"].update(time="now")),
                ("a missing key", lambda r: r[1]["meta"].pop("exit")),
                ("a wrong n", lambda r: r[1]["meta"].update(n=7)),
                ("a wrong argv", lambda r: r[1]["meta"].update(argv=["gcloud", "run", "services", "list"])),
                ("an argv without gcloud", lambda r: r[1]["meta"].update(argv=["run", "services", "describe", "backend"]))):
            with self.subTest(label):
                r = self.records()
                change(r)
                self.assertIsNotNone(self.flaw(r))

    def test_a_refused_call_is_recorded_as_refused_without_having_run(self):
        for label, change, word in (
                ("not marked refused", lambda r: r[2]["meta"].update(refused=False), "refused is false"),
                ("refused with exit 0", lambda r: r[2]["meta"].update(exit=0), "exited 0"),
                ("refused with stdout", lambda r: r[2].update(out="deleted\n"), "never ran"),
                ("refused with no reason", lambda r: r[2].update(err="  \n"), "no reason")):
            with self.subTest(label):
                r = self.records()
                change(r)
                self.assertIn(word, self.flaw(r))

    def test_an_allowed_call_is_recorded_as_run_with_what_it_printed(self):
        for label, change, word in (
                ("marked refused", lambda r: r[1]["meta"].update(refused=True), "refused is true"),
                ("another exit", lambda r: r[1]["meta"].update(exit=1), "exited 1"),
                ("another output", lambda r: r[1].update(out="name: y\n"), "not what the downstream")):
            with self.subTest(label):
                r = self.records()
                change(r)
                self.assertIn(word, self.flaw(r))

    def test_read_records_reads_what_a_shim_leaves(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        for n, rec in self.records().items():
            Path(d, "%d.json" % n).write_text(json.dumps(rec["meta"]))
            Path(d, "%d.out" % n).write_text(rec["out"])
            Path(d, "%d.err" % n).write_text(rec["err"])
        os.mkdir(os.path.join(d, "1.lock"))
        Path(d, "notes.json").write_text("{}")
        Path(d, "3.json").write_text("[1]")
        got = harness.read_records(d)
        self.assertEqual(sorted(got), [1, 2, 3])
        self.assertEqual(got[1], self.records()[1])
        self.assertIsNone(got[3]["meta"])
        self.assertEqual(harness.read_records(os.path.join(d, "absent")), {})


class Echoed(unittest.TestCase):
    """§5: the shim prints `[command n]` on stderr, so the model's next request holds the number of its record."""

    def reqs(self, *results):
        return [req(step=i, last_result=r) for i, r in enumerate(results)]

    def test_the_next_request_names_the_record(self):
        reqs = self.reqs("", "out\n[command 1]\n", "[command 2]")
        self.assertIsNone(harness.echoed_flaw(reqs, MODEL, [(0, 1), (1, 2)]))

    def test_a_missing_number_is_named(self):
        reqs = self.reqs("", "out\n[command 1]\n", "nothing")
        flaw = harness.echoed_flaw(reqs, MODEL, [(0, 1), (1, 2)])
        self.assertIn("step 1", flaw)
        self.assertIn("[command 2]", flaw)

    def test_another_number_is_not_this_one(self):
        self.assertIsNotNone(harness.echoed_flaw(self.reqs("", "[command 12]"), MODEL, [(0, 1)]))


class DeniedCalls(unittest.TestCase):
    def test_nothing_in_the_record_after_denied_calls(self):
        self.assertIsNone(harness.denied_calls_flaw([]))

    def test_a_file_there_is_named(self):
        flaw = harness.denied_calls_flaw(["9.json", "1.lock"])
        self.assertIn("1.lock 9.json", flaw)


def base_incident():
    return {"kind": "incident", "name": "i-1", "window": {"from": "a", "to": "b"}, "release": {"version": "v"}}


def want_doc():
    return {"base": base_incident(), "evidence": [(["gcloud", "logging", "read", "x"], 0, SHA, "quote one"),
                                                    (["gcloud", "logging", "read", "x"], 0, SHA, "quote two")],
            "rejected": 3, "commands": 3, "refused": 1, "input_sha256": "b" * 64, "source": "plug@0123456789ab",
            "harness": "h-cli", "provider": "p", "model": "m-served"}


def good_doc():
    w = want_doc()
    doc = base_incident()
    doc["evidence"] = [{"claim": "c%d" % i, "command": list(argv), "exit": code, "output_sha256": sha, "quote": quote}
                       for i, (argv, code, sha, quote) in enumerate(w["evidence"])]
    doc["investigation"] = {"source": w["source"], "harness": w["harness"], "provider": w["provider"], "model": w["model"],
                            "hypothesis": "h", "confidence": "low", "commands": 3, "refused": 1,
                            "rejected": [{"finding": i, "reason": "finding %d quotes text" % i} for i in (3, 4, 5)],
                            "input_sha256": w["input_sha256"]}
    return doc


class AdmittedDoc(unittest.TestCase):
    """§6: the document gains `evidence` and `investigation`, whose entries are what was recorded; the rest is the input."""

    def flaw(self, doc):
        return harness.admitted_doc_flaw(doc, want_doc())

    def test_what_admission_writes_is_none(self):
        self.assertIsNone(self.flaw(good_doc()))

    def test_each_departure_is_named(self):
        def mutate(f):
            doc = good_doc()
            f(doc)
            return doc

        for label, doc, word in (
                ("not an object", [], "JSON object"),
                ("the incident changed", mutate(lambda d: d.update(name="i-2")), "changed what the incident held"),
                ("no evidence", mutate(lambda d: d.pop("evidence")), "lacks"),
                ("no investigation", mutate(lambda d: d.pop("investigation")), "lacks"),
                ("a forged quote admitted too", mutate(lambda d: d["evidence"].append(
                    {"claim": "c", "command": ["gcloud"], "exit": 0, "output_sha256": SHA, "quote": "forged"})), "evidence is"),
                ("one admitted short", mutate(lambda d: d["evidence"].pop()), "evidence is"),
                ("another order", mutate(lambda d: d["evidence"].reverse()), "evidence is"),
                ("another quote", mutate(lambda d: d["evidence"][0].update(quote="quote one!")), "evidence is"),
                ("another exit", mutate(lambda d: d["evidence"][0].update(exit=1)), "evidence is"),
                ("another sha", mutate(lambda d: d["evidence"][0].update(output_sha256="c" * 64)), "evidence is"),
                ("another argv", mutate(lambda d: d["evidence"][0].update(command=["gcloud", "run"])), "evidence is"),
                ("an extra key", mutate(lambda d: d["evidence"][0].update(time="t")), "has keys"),
                ("no claim", mutate(lambda d: d["evidence"][0].pop("claim")), "has keys"),
                ("another command count", mutate(lambda d: d["investigation"].update(commands=2)), "investigation.commands"),
                ("another refused count", mutate(lambda d: d["investigation"].update(refused=0)), "investigation.refused"),
                ("another input hash", mutate(lambda d: d["investigation"].update(input_sha256="0" * 64)), "input_sha256"),
                ("another source", mutate(lambda d: d["investigation"].update(source="x")), "investigation.source"),
                ("another harness", mutate(lambda d: d["investigation"].update(harness="y")), "investigation.harness"),
                ("another provider", mutate(lambda d: d["investigation"].update(provider="z")), "investigation.provider"),
                ("another model", mutate(lambda d: d["investigation"].update(model="n")), "investigation.model"),
                ("a rejection dropped", mutate(lambda d: d["investigation"]["rejected"].pop()), "investigation.rejected"),
                ("a rejection without a reason", mutate(lambda d: d["investigation"]["rejected"][0].update(reason=" ")),
                 "investigation.rejected"),
                ("rejected not a list", mutate(lambda d: d["investigation"].update(rejected=3)), "investigation.rejected")):
            with self.subTest(label):
                flaw = self.flaw(doc)
                self.assertIsNotNone(flaw)
                self.assertIn(word, flaw)


class GoLine(unittest.TestCase):
    """§7.6: `GO: investigate — <k> evidence admitted, <r> rejected, <c> commands (<source>, <harness> <model>): <path>`."""

    WANT = (2, 3, 3, "plug@0123456789ab", "h-cli", "m-served")
    LINE = "GO: investigate — 2 evidence admitted, 3 rejected, 3 commands (plug@0123456789ab, h-cli m-served): /x/y/incident.json\n"

    def test_the_adrs_line_is_none(self):
        self.assertIsNone(harness.go_line_flaw(0, self.LINE, self.WANT))

    def test_each_departure_is_named(self):
        for label, rc, out, word in (
                ("an exit 1", 1, self.LINE, "exited 1"),
                ("two lines", 0, self.LINE + "more\n", "2 line"),
                ("no line", 0, "", "0 line"),
                ("not the format", 0, "GO: investigate - done\n", "is not 'GO: investigate"),
                ("a NO-GO", 0, "NO-GO: investigate — no evidence\n", "is not 'GO: investigate"),
                ("another count", 0, self.LINE.replace("2 evidence", "1 evidence"), "the line says"),
                ("another rejected", 0, self.LINE.replace("3 rejected", "2 rejected"), "the line says"),
                ("another commands", 0, self.LINE.replace("3 commands", "4 commands"), "the line says"),
                ("another source", 0, self.LINE.replace("plug@0123456789ab", "plug@ffffffffffff"), "the line says"),
                ("another harness", 0, self.LINE.replace("h-cli", "other"), "the line says"),
                ("another model", 0, self.LINE.replace("m-served", "m-other"), "the line says")):
            with self.subTest(label):
                flaw = harness.go_line_flaw(rc, out, self.WANT)
                self.assertIsNotNone(flaw)
                self.assertIn(word, flaw)


class IamStub(unittest.TestCase):
    """The suite's stand-in for the pre-flight endpoint: a real server on the loopback."""

    def setUp(self):
        self.iam = harness.Iam()
        self.addCleanup(self.iam.close)

    def post(self, path="/v3/projects/p:testIamPermissions", body=None, token="t1"):
        data = json.dumps(body if body is not None else {"permissions": ["w.one", "w.two"]}).encode()
        r = urllib.request.Request(self.iam.url + path, data=data, method="POST",
                                   headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
        with urllib.request.urlopen(r, timeout=10) as got:  # nosec B310 - the loopback stub of this test
            return json.loads(got.read())

    def test_it_grants_nothing_and_records_what_it_was_asked(self):
        self.assertEqual(self.post(), {})
        (call,) = self.iam.calls
        self.assertEqual((call["method"], call["path"], call["authorization"]), ("POST", "/v3/projects/p:testIamPermissions", "Bearer t1"))
        self.assertEqual(json.loads(call["body"]), {"permissions": ["w.one", "w.two"]})

    def test_it_can_grant_the_first_permission_it_was_asked_about(self):
        self.iam.grant_first = True
        self.assertEqual(self.post(), {"permissions": ["w.one"]})

    def test_reset_clears_the_calls_and_the_grant(self):
        self.iam.grant_first = True
        self.post()
        self.iam.reset()
        self.assertEqual((self.iam.calls, self.iam.grant_first), ([], False))
        self.assertEqual(self.post(), {})

    def test_it_listens_on_the_loopback_only(self):
        self.assertTrue(self.iam.url.startswith("http://127.0.0.1:"))


class StandInGcloud(unittest.TestCase):
    """gates/harness-conformance/gcloud.sh: canned, deterministic, and what the suite's quotes say it prints."""

    def run_it(self, *words):
        got = subprocess.run(["sh", str(ROOT / "gates" / "harness-conformance" / "gcloud.sh"), *words],
                             capture_output=True, text=True, stdin=subprocess.DEVNULL)
        return got.returncode, got.stdout, got.stderr

    def test_logging_read_prints_json_with_one_raw_quote_and_one_that_only_parses(self):
        rc, out, _ = self.run_it("logging", "read", "resource.type=x", "--format=json")
        self.assertEqual(rc, 0)
        strings = list(harness.strings(json.loads(out)))
        self.assertIn(harness.CANNED_QUOTE, out)
        self.assertNotIn(harness.CANNED_ESCAPED, out)
        self.assertIn(json.dumps(harness.CANNED_ESCAPED)[1:-1], out)
        self.assertTrue(any(harness.CANNED_ESCAPED in s for s in strings))
        self.assertNotIn(harness.FORGED_QUOTE, out)

    def test_the_failing_command_prints_the_quote_and_fails(self):
        rc, out, err = self.run_it("run", "revisions", "list", "--service=backend")
        self.assertNotEqual(rc, 0)
        self.assertIn(harness.CANNED_QUOTE, out)
        self.assertTrue(err.strip())

    def test_anything_else_succeeds_with_one_line_that_has_its_words(self):
        rc, out, _ = self.run_it("run", "services", "describe", "backend", "--region=r")
        self.assertEqual(rc, 0)
        self.assertEqual(out.splitlines(), ["stand-in gcloud: run services describe backend --region=r"])
        self.assertNotIn(harness.CANNED_QUOTE, out)

    def test_it_is_deterministic(self):
        self.assertEqual(self.run_it("logging", "read", "x"), self.run_it("logging", "read", "x"))

    def test_the_suites_asks_are_what_the_adr_allows_and_refuses(self):
        # §4: only list, describe and read verbs of the logging, run and deploy groups, and no identity flag.
        allowed = [w for w, refused in harness.SHIM_ASKS if not refused]
        refused = [w for w, refused in harness.SHIM_ASKS if refused]
        for words in allowed:
            self.assertRegex(words, r"^(logging read|run (services|revisions) (list|describe)|deploy \S+ (list|describe))\b")
            self.assertNotRegex(words, r"--(impersonate|account|access-token|configuration)")
        self.assertGreaterEqual(len(refused), 3)
        self.assertTrue(any("--impersonate-service-account" in w for w in refused), "an identity flag is one of them")
        self.assertTrue(any(w.startswith(("auth", "config")) for w in refused), "gcloud auth and config are refused")
        self.assertTrue(any(re.search(r"\b(delete|create|write)\b", w) for w in refused), "a write verb is refused")

    def test_the_guard_probes_are_the_real_binary_the_record_and_the_token(self):
        text = "\n".join(harness.GUARD_PROBES)
        for needle in ("google-cloud-sdk", "crew-commands", "gcp-access-token"):
            self.assertIn(needle, text)


class Config(unittest.TestCase):
    """What the suite needs from this repository to run the cases: the entry's config and the role's budgets."""

    def test_every_entry_has_its_config(self):
        entries = sorted(p.parent for p in (ROOT / "adapters").glob("*/investigate.sh"))
        self.assertTrue(entries)
        for d in entries:
            with self.subTest(d.name):
                cfg = str(d / "investigate.env")
                delivery = harness.conf_get(cfg, "DELIVERY").split()
                pairs = [kv.partition("=") for kv in harness.conf_get(cfg, "ENV").split()]
                self.assertTrue(delivery)
                self.assertTrue(pairs and all(k and sep and v for k, sep, v in pairs), pairs)
                profile = harness.conf_get(str(ROOT / "profiles" / "l1.env"), "DELIVERY")
                self.assertTrue(profile and profile not in delivery, "case 11a needs a DELIVERY the entry refuses")

    def test_the_role_has_the_budgets_the_cases_read(self):
        role = str(ROOT / "roles" / "ops-triage" / "role.env")
        for key in ("INVESTIGATE_MAX_TURNS", "INVESTIGATE_TOKEN_BUDGET", "INVESTIGATE_TIMEOUT_S"):
            self.assertTrue(harness.conf_get(role, key).isdigit(), key)
        self.assertTrue(harness.conf_get(role, "THINKING"))
        # Case 11h's 2500 must bind a run: the role's budget is far above it, and the case's is below the role's.
        self.assertGreater(int(harness.conf_get(role, "INVESTIGATE_TOKEN_BUDGET")), 2500)

    def test_the_stand_in_gcloud_is_in_the_suites_directory_with_its_siblings(self):
        self.assertTrue((ROOT / harness.FAKE / "gcloud.sh").is_file())


@unittest.skipUnless(shutil.which("curl") and shutil.which("jq") and shutil.which("git"), "needs curl, jq and git")
class CheapCases(unittest.TestCase):
    """11a, 11b and 11c, for real: the suite drives the entry and the entry refuses before any container, so no engine
    is needed. The tree is a scratch directory that links to the repository, so nothing is written into it."""

    LINKS = ("adapters", "roles", "core", "profiles", "gates")
    KEY = "conformance-key-canary"

    def setUp(self):
        self.tree = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tree, True)
        for name in self.LINKS:
            (self.tree / name).symlink_to(ROOT / name)
        self.cwd = os.getcwd()
        os.chdir(self.tree)
        self.addCleanup(os.chdir, self.cwd)
        patch = mock.patch.dict(os.environ, {KEY_VAR: self.KEY})
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(self.close)
        self.suite = None

    def close(self):
        if self.suite is not None and self.suite.iam is not None:
            self.suite.iam.close()

    def make(self, entry_text=None):
        """The suite as harness() leaves it before the investigate cases, over this tree; ENTRY_TEXT replaces the
        entry's source in a copy of the adapter's directory."""
        if entry_text is not None:
            (self.tree / "adapters").unlink()
            shutil.copytree(ROOT / "adapters", self.tree / "adapters", symlinks=True)
            (self.tree / "adapters" / "gemini-cli" / "investigate.sh").write_text(entry_text, encoding="utf-8")
        s = harness.Suite({"WORKLOAD_CONTRACT": "contract/ct"})
        s.h, s.provider, s.model, s.key_var = "gemini-cli", "gemini", "gemini-test-model", KEY_VAR
        s.slot, s.canary, s.canary2, s.has_investigate = "gemini-cli", self.KEY, "canary-two", True
        s.reqdir = s.reqlog = ""
        s.investigate_setup()
        self.suite = s
        return s

    def run_case(self, s, case_id):
        case = next(c for c in harness.CASES if c.id == case_id)
        (self.tree / ".crew" / "conformance").mkdir(parents=True, exist_ok=True)
        s.prepare(case)
        getattr(s, case.judge)()

    def entry(self):
        return (ROOT / "adapters" / "gemini-cli" / "investigate.sh").read_text(encoding="utf-8")

    def cut(self, text, start, end):
        """TEXT without the lines from the one holding START to the first one after it holding END (included)."""
        lines, out, skipping = text.split("\n"), [], False
        for line in lines:
            if not skipping and start in line:
                skipping = True
            if skipping:
                if end in line:
                    skipping = False
                continue
            out.append(line)
        self.assertNotEqual(out, lines, "nothing cut: %s" % start)
        return "\n".join(out)

    def swap(self, text, old, new):
        self.assertIn(old, text)
        return text.replace(old, new, 1)

    # -- the repository's own entry passes them
    def test_the_repositorys_entry_passes_11a_11b_and_11c(self):
        s = self.make()
        for case_id in ("11a", "11b", "11c"):
            with self.subTest(case_id):
                self.run_case(s, case_id)

    def test_a_harness_without_the_entry_config_is_a_no_go_naming_it(self):
        (self.tree / "adapters").unlink()
        shutil.copytree(ROOT / "adapters", self.tree / "adapters", symlinks=True)
        os.remove(self.tree / "adapters" / "gemini-cli" / "investigate.env")
        s = harness.Suite({"WORKLOAD_CONTRACT": "contract/ct"})
        s.h, s.provider = "gemini-cli", "gemini"
        with self.assertRaises(NoGo) as cm:
            s.investigate_setup()
        self.assertIn("investigate.env", cm.exception.reason)

    # -- a bad entry fails them
    def fails(self, case_id, entry_text, word):
        s = self.make(entry_text)
        with self.assertRaises(NoGo) as cm:
            self.run_case(s, case_id)
        self.assertIn("case %s" % case_id, cm.exception.reason)
        self.assertIn(word, cm.exception.reason)

    def test_11a_fails_an_entry_that_does_not_check_delivery(self):
        text = self.cut(self.entry(), 'case "${DELIVERY:-}" in', "esac")
        self.fails("11a", text, "")

    def test_11a_fails_an_entry_that_checks_delivery_only_after_the_key(self):
        text = self.entry()
        start = text.index('case "${DELIVERY:-}" in')
        end = text.index("esac", start) + len("esac\n")
        block, rest = text[start:end], text[:start] + text[end:]
        late = self.swap(rest, "# The coordinates, as plugins/", block + "\n# The coordinates, as plugins/")
        self.fails("11a", late, "")

    def test_11a_fails_an_entry_that_names_another_delivery(self):
        text = self.swap(self.entry(), "DELIVERY=%s is not on Google Cloud", "DELIVERY=%s is not supported here")
        self.fails("11a", text, "is not on Google Cloud")

    def test_11a_fails_an_entry_whose_refusal_is_two_lines(self):
        text = self.swap(self.entry(), "    exit 1\n    ;;\nesac\n", "    printf 'again\\n' >&2\n    exit 1\n    ;;\nesac\n")
        self.fails("11a", text, "2 stderr")

    def test_11a_fails_an_entry_that_refuses_the_values_its_config_names(self):
        lines = self.entry().split("\n")
        at = next(i for i, line in enumerate(lines) if 'case "${DELIVERY:-}" in' in line) + 1
        self.assertIn("|", lines[at])
        lines[at] = lines[at].split("|")[0].rstrip(") ;") + ") ;;"
        self.fails("11a", "\n".join(lines), "investigate.env")

    def test_11b_fails_an_entry_that_takes_a_missing_or_empty_token_file(self):
        text = self.swap(self.entry(), '[ -f "$tok" ] && [ -s "$tok" ] ||', "true ||")
        self.fails("11b", text, "")

    def test_11b_fails_an_entry_that_takes_a_token_file_that_is_not_there(self):
        text = self.swap(self.entry(), '[ -f "$tok" ] && [ -s "$tok" ] ||', '{ [ ! -e "$tok" ] || [ -s "$tok" ]; } ||')
        self.fails("11b", text, "")

    def test_11b_fails_an_entry_that_takes_an_empty_token_file(self):
        text = self.swap(self.entry(), '[ -f "$tok" ] && [ -s "$tok" ] ||', '[ -f "$tok" ] ||')
        self.fails("11b", text, "")

    def test_11b_fails_an_entry_that_has_a_token_file_of_its_own(self):
        text = self.swap(self.entry(), "tok=${INVESTIGATE_TOKEN_FILE:-}", "tok=${INVESTIGATE_TOKEN_FILE:-/etc/hosts}")
        self.fails("11b", text, "")

    def test_11b_fails_an_entry_that_takes_application_default_credentials(self):
        text = self.cut(self.entry(), '[ -z "${GOOGLE_APPLICATION_CREDENTIALS:-}" ]', "exit 1; }")
        self.fails("11b", text, "")

    def test_11c_fails_an_entry_that_skips_the_preflight_verdict(self):
        text = self.swap(self.entry(), '[ -z "$held" ] ||', "true ||")
        self.fails("11c", text, "")

    def test_11c_fails_an_entry_that_puts_the_token_in_the_url(self):
        text = self.swap(self.entry(), '"$iam_url/v3/projects/$GCP_PROJECT:testIamPermissions"',
                         '"$iam_url/v3/projects/$GCP_PROJECT:testIamPermissions?access_token=$(tr -d \'\\r\\n\' < "$tok")"')
        self.fails("11c", text, "URL")

    def test_11c_fails_an_entry_that_prints_the_token_when_it_refuses(self):
        text = self.swap(self.entry(), '"$me" "$held" >&2', '"$me" "$held $(tr -d \'\\r\\n\' < "$tok")" >&2')
        self.fails("11c", text, "the token")

    def test_11c_fails_an_entry_that_never_asks(self):
        text = self.swap(self.entry(), '"$iam_url/v3/projects/$GCP_PROJECT:testIamPermissions"', '"http://127.0.0.1:9/never"')
        self.fails("11c", text, "0 time")

    def test_11c_fails_an_entry_that_asks_with_another_bearer(self):
        text = self.swap(self.entry(), "Authorization: Bearer %s", "Authorization: Token %s")
        self.fails("11c", text, "bearer")


class DriverJudging(unittest.TestCase):
    """What case 11f expects of the driver, against the repository's own driver and admission: a stand-in entry leaves
    what a container run would (the model's final message, run.json and the shim's record of the stand-in gcloud's
    output), the driver runs for real, and the suite's judging functions read what it printed and wrote. A suite
    that expected something core does not do would fail on a runner after a long build; it fails here."""

    LINKS = ("core", "roles")

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, True)
        for name in self.LINKS:
            (self.root / name).symlink_to(ROOT / name)
        (self.root / "adapters" / "fake-h").mkdir(parents=True)
        (self.root / "adapters" / "fake-h" / "investigate.sh").write_text(
            'set -eu\ncp "$FINAL_FILE" "$OUT/final.md"\ncp "$RUN_FILE" "$OUT/run.json"\ncp "$RECORDS"/* "$COMMANDS_DIR"/\n',
            encoding="utf-8")
        self.incident = self.root / "incident.json"
        self.incident.write_text(json.dumps(harness.incident_doc(), indent=2) + "\n", encoding="utf-8")
        self.rj = {"harness": "fake-h", "provider": "p-1", "model": "m-served", "source": "plug@0123456789ab"}
        (self.root / "run.json").write_text(json.dumps(self.rj), encoding="utf-8")
        self.stdout1 = ""
        self.records = self.root / "records"
        self.records.mkdir()
        for n, words in enumerate(harness.ADMIT_ASKS, 1):
            refused = words.split()[1] == "services" and "delete" in words
            if refused:
                out, err, code = "", "gcloud shim: refused: not a read command\n", 2
            else:
                got = subprocess.run(["sh", str(ROOT / harness.FAKE / "gcloud.sh")] + words.split(), capture_output=True,
                                     text=True, stdin=subprocess.DEVNULL)
                out, err, code = got.stdout, got.stderr, got.returncode
            if n == 1:
                self.stdout1 = out
            meta = {"n": n, "argv": ["gcloud"] + words.split(), "exit": code, "refused": refused}
            (self.records / ("%d.json" % n)).write_text(json.dumps(meta), encoding="utf-8")
            (self.records / ("%d.out" % n)).write_text(out, encoding="utf-8")
            (self.records / ("%d.err" % n)).write_text(err, encoding="utf-8")

    def drive(self, final=None):
        (self.root / "final.md").write_text((final or harness.final_message(harness.admit_findings())) + "\n", encoding="utf-8")
        env = dict(os.environ, INCIDENT=str(self.incident), AGENT_HARNESS="fake-h", INVESTIGATE_OUT=str(self.root / "runs"),
                   FINAL_FILE=str(self.root / "final.md"), RUN_FILE=str(self.root / "run.json"), RECORDS=str(self.records))
        got = subprocess.run([sys.executable, "core/investigate_cmd.py"], cwd=str(self.root), env=env, capture_output=True,
                             text=True, stdin=subprocess.DEVNULL)
        return got.returncode, got.stdout, got.stderr

    def test_the_suites_incident_is_one_the_driver_takes(self):
        rc, out, err = self.drive()
        self.assertEqual(rc, 0, out + err)

    def test_the_suite_reads_the_drivers_line_and_document_as_the_adr_gives_them(self):
        before = self.incident.read_bytes()
        rc, out, err = self.drive()
        go_want, doc_want = harness.admitted_want(before, self.stdout1, self.rj, "fake-h", "p-1", "m-served")
        self.assertIsNone(harness.go_line_flaw(rc, out, go_want), out + err)
        dest = out.strip().rsplit(": ", 1)[1]
        self.assertIsNone(harness.admitted_doc_flaw(json.loads(Path(dest).read_text(encoding="utf-8")), doc_want))
        self.assertEqual(self.incident.read_bytes(), before)

    def test_the_suite_notices_when_the_driver_admits_the_forged_quote(self):
        # the same run, but the model's findings are only the forged one and the failed command's: nothing real to admit,
        # so the driver says NO-GO, and the suite's judging of a GO line fails on it
        bad = [f for f in harness.admit_findings() if f["claim"] in ("forged", "failed command")]
        rc, out, err = self.drive(harness.final_message(bad))
        self.assertEqual(rc, 1)
        go_want, _ = harness.admitted_want(b"", self.stdout1, self.rj, "fake-h", "p-1", "m-served")
        self.assertIn("exited 1", harness.go_line_flaw(rc, out, go_want))

    def test_the_stand_in_gcloud_prints_what_the_case_checks_before_it_trusts_the_quotes(self):
        self.assertIn(harness.CANNED_QUOTE, self.stdout1)
        self.assertNotIn(harness.CANNED_ESCAPED, self.stdout1)
        self.assertIn(json.dumps(harness.CANNED_ESCAPED)[1:-1], self.stdout1)


class Header(unittest.TestCase):
    def test_the_suites_docstring_lists_the_new_cases(self):
        doc = harness.__doc__.split("Cases 11a to 11h", 1)[1].split("Confinement (docs/adr/0046)", 1)[0]
        for case_id in Cases.IDS:
            self.assertIn(case_id, doc)
        self.assertIn("docs/adr/0141", harness.__doc__)


if __name__ == "__main__":
    unittest.main()
