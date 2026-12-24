"""Tests for go-for-launch while the Release band is paused, written from
docs/adr/0149 §4 and §9, never from the implementation: GO waits for the
pause to lift and is refused when `pauses/bands` cannot be read, NO-GO never
reads it, preparing the brief stays open.

core/promote_cmd.py runs for real in a temp root, over the real
core/releases.py, with stub DELIVERY, STATE_STORE and harness adapters that
leave a mark when they are called.
"""

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import promote_cmd

ROOT = Path(__file__).resolve().parents[2]
SINCE = "2026-12-20T09:00:00Z"
VERSION = "1.2.0"
RECORD = {"version": VERSION, "stable": "1.1.0", "verdict": "held", "held_at": 25, "stages": [{"pct": 25}]}

STUBS = {
    "adapters/stub-delivery/status.sh": 'printf \'{"canary": "%s", "weight": 25}\\n\'\n' % VERSION,
    "adapters/stub-delivery/shift.sh": 'echo "$1" >> shifted\n',
    "adapters/stub-delivery/rollback.sh": "echo x >> rolled-back\n",
    "adapters/stub-state/get.sh": ('echo "$1 $2" >> gets.log\n'
                                   'if [ -f pauses.rc ]; then cat pauses.out; rc=$(cat pauses.rc); '
                                   '[ "$rc" != killed ] || kill -9 $$; exit "$rc"; fi\n'
                                   'f="state/$1.$2.json"\n[ -f "$f" ] || exit 1\ncat "$f"\n'),
    "adapters/stub-brief/run.sh": "cat > \"$OUT/calls.json\" <<'EOF'\n" + json.dumps(
        [{"name": "submit_brief", "args": {"version": VERSION, "brief": f"{VERSION} held at 25%."}}]) + "\nEOF\n",
    "roles/release/role.env": "THINKING=low\n",
}


class GoForLaunchWhilePaused(unittest.TestCase):
    def setUp(self):
        self._cwd = os.getcwd()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        for path, body in STUBS.items():
            (self.root / path).parent.mkdir(parents=True, exist_ok=True)
            (self.root / path).write_text(body)
        (self.root / "state").mkdir()
        (self.root / ".crew").mkdir()
        os.symlink(ROOT / "core", self.root / "core")
        (self.root / ".crew" / "release.json").write_text(json.dumps(RECORD))
        (self.root / ".crew" / "releases.jsonl").write_text(
            json.dumps({"kind": "release", "at": SINCE, "ticket": "0010", "record": RECORD}) + "\n")
        os.chdir(self.root)

    def tearDown(self):
        os.chdir(self._cwd)
        self._tmp.cleanup()

    def paused(self, *bands):
        record = {"since": SINCE, "by": "ada", "via": "console", "reason": "nothing ships over the holiday"}
        (self.root / "state" / "pauses.bands.json").write_text(
            json.dumps({"bands": {b: record for b in bands}, "history": []}))

    def answers(self, rc, out):
        (self.root / "pauses.rc").write_text(str(rc))
        (self.root / "pauses.out").write_text(out)

    def promote(self, answer, **extra):
        """(exit code, stdout lines, stderr) of one go-for-launch."""
        env = {**os.environ, "DELIVERY": "stub-delivery", "STATE_STORE": "stub-state", "AGENT_HARNESS": "stub-brief",
               "RELEASE_RECORD": ".crew/release.json", "RELEASES_LOG": ".crew/releases.jsonl",
               "PROMOTE_OUT": ".crew/promote", "GO_FOR_LAUNCH": answer, "GO_FOR_LAUNCH_BY": "bob",
               "GO_FOR_LAUNCH_VIA": "cli", "GO_FOR_LAUNCH_BRIEF_SHA256": "", "GO_FOR_LAUNCH_REASON": "",
               "RELEASE_TRAIN_LOCK": "", **extra}
        out, err = io.StringIO(), io.StringIO()
        with mock.patch("sys.stdin", io.StringIO()), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = promote_cmd.main([], env=env)
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue().splitlines(), err.getvalue()

    def mark(self, name):
        path = self.root / name
        return path.read_text().split() if path.exists() else []

    def answered(self):
        lines = (self.root / ".crew" / "releases.jsonl").read_text().splitlines()
        return [r for r in map(json.loads, lines) if r["kind"] == "answer"]

    def reads(self):
        return self.mark("gets.log").count("pauses")

    def assert_nothing_moved(self):
        self.assertEqual(self.mark("shifted"), [])
        self.assertEqual(self.mark("rolled-back"), [])
        self.assertEqual(self.answered(), [])
        self.assertEqual(json.loads((self.root / ".crew" / "release.json").read_text()), RECORD)

    def test_go_is_refused_in_one_line_that_names_who_paused_it_since_when_and_why(self):
        self.paused("release")
        code, out, _ = self.promote("GO")
        self.assertEqual(code, 1)
        self.assertEqual(len(out), 1, out)
        self.assertTrue(out[0].startswith("NO-GO: go-for-launch — "), out[0])
        for part in ("ada", SINCE, "nothing ships over the holiday"):
            self.assertIn(part, out[0])
        self.assert_nothing_moved()

    def test_go_goes_through_when_release_is_not_paused(self):
        cases = (("no document", None), ("no band paused", ()), ("the other bands paused", ("spec", "build", "test")))
        for label, bands in cases:
            with self.subTest(label):
                (self.root / "shifted").unlink(missing_ok=True)
                (self.root / "state" / "pauses.bands.json").unlink(missing_ok=True)
                (self.root / ".crew" / "release.json").write_text(json.dumps(RECORD))
                if bands is not None:
                    self.paused(*bands)
                code, out, err = self.promote("GO")
                self.assertEqual(code, 0, (out, err))
                self.assertEqual(out[-1], "GO: go-for-launch")
                self.assertEqual(self.mark("shifted"), ["100"])
                self.assertEqual(self.answered()[-1]["answer"], "GO")

    def test_go_is_refused_when_the_pauses_cannot_be_read(self):
        cases = (("exit 2", 2, ""), ("exit 3 with a document", 3, '{"bands": {}}'),
                 ("killed after a document", "killed", '{"bands": {}}'),
                 ("not JSON", 0, "half a docu"), ("a list", 0, "[]"), ("a string", 0, '"x"'), ("nothing", 0, ""),
                 # docs/adr/0149 §4: an object whose `bands` is not an object is not readable either
                 ("bands a list", 0, '{"bands": []}'), ("bands null", 0, '{"bands": null}'))
        for label, rc, said in cases:
            with self.subTest(label):
                self.answers(rc, said)
                code, out, _ = self.promote("GO")
                self.assertEqual(code, 1)
                self.assertEqual(len(out), 1, out)
                self.assertTrue(out[0].startswith("NO-GO: go-for-launch — "), out[0])
                self.assertIn("paus", out[0].lower())
                self.assert_nothing_moved()

    def test_no_go_is_recorded_while_release_is_paused_and_never_reads_the_pause(self):
        self.paused("release")
        code, out, err = self.promote("NO-GO", GO_FOR_LAUNCH_REASON="p95 looks wrong")
        self.assertEqual(code, 1)
        self.assertEqual(out, ["NO-GO: go-for-launch — human said NO-GO"], err)
        self.assertEqual(self.mark("rolled-back"), ["x"])
        self.assertEqual(self.mark("shifted"), [])
        last = self.answered()[-1]
        self.assertEqual((last["answer"], last["by"], last["reason"]), ("NO-GO", "bob", "p95 looks wrong"))
        self.assertEqual(self.reads(), 0)

    def test_no_go_is_recorded_when_the_pauses_cannot_be_read(self):
        self.answers(3, "")
        code, out, _ = self.promote("NO-GO")
        self.assertEqual(code, 1)
        self.assertEqual(out, ["NO-GO: go-for-launch — human said NO-GO"])
        self.assertEqual(self.mark("rolled-back"), ["x"])
        self.assertEqual(self.answered()[-1]["answer"], "NO-GO")
        self.assertEqual(self.reads(), 0)

    def test_preparing_the_brief_stays_open_while_release_is_paused(self):
        self.paused("release")
        code, out, _ = self.promote("")
        self.assertEqual(code, 1)
        self.assertIn("no human answer", out[-1])
        self.assertNotIn("paused", out[-1])
        self.assertIn(VERSION, (self.root / ".crew" / "promote" / "brief.md").read_text())
        self.assert_nothing_moved()


if __name__ == "__main__":
    unittest.main()
