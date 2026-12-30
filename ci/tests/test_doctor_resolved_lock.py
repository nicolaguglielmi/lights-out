"""Tests for the doctors' deps item, written from docs/adr/0156 §2, never
from the implementation: `./go doctor` on the attached repository's contract
and `lights-out doctor` in the repository it runs in say which lock the deps
gate judges when lights-out resolved it, on one stderr line; never a failure.
"""

import os
import shutil
import subprocess
import tempfile
import unittest

from core import resolved_lock

BASE = '[project]\nname = "demo"\nversion = "0.1.0"\nrequires-python = ">=3.13"\ndependencies = ["httpx>=0.27"]\n'

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class DoctorSaysItTest(unittest.TestCase):
    """An engine that does not answer: both doctors are NO-GO on it, and the
    deps item is said on stderr all the same, never a failure of its own."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        bindir = os.path.join(self.tmp, "bin")
        os.makedirs(bindir)
        self.engine = os.path.join(bindir, "fake-engine")
        with open(self.engine, "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\nexit 1\n")
        os.chmod(self.engine, 0o755)
        self.repo = os.path.join(self.tmp, "repo")
        contract = os.path.join(self.repo, ".lights-out")
        os.makedirs(contract)
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        fp = resolved_lock.fingerprint("pyproject.toml", BASE.encode())
        with open(os.path.join(contract, resolved_lock.NAME), "w", encoding="utf-8") as fh:
            fh.write(resolved_lock.header("pyproject.toml", fp, "2026-12-30", "abc1234", "uv 0.12.13", "3.13", ""))
        self.env = {k: v for k, v in os.environ.items() if k not in ("WORKLOAD_CONTRACT", "PROFILE")}
        self.env.update(CONTAINER_ENGINE=self.engine, NO_COLOR="1")

    def deps_line(self, stderr):
        return next((ln for ln in stderr.splitlines() if ln.split()[1:2] == ["deps"]), None)

    def check(self, got):
        self.assertEqual(got.returncode, 1, got.stdout + got.stderr)
        self.assertEqual(len(got.stdout.splitlines()), 1, got.stdout)
        self.assertNotIn("deps", got.stdout, "said, never a failure")
        line = self.deps_line(got.stderr)
        self.assertIsNotNone(line, got.stderr)
        for word in ("ok", "resolved-requirements.txt", "lights-out resolved", "2026-12-30", "pyproject.toml",
                     "not one the repository pins"):
            self.assertIn(word, line)

    def test_go_doctor_says_it_for_the_attached_contract(self):
        got = subprocess.run(["sh", "core/doctor.sh"], cwd=ROOT, capture_output=True, text=True, check=False,
                             env=dict(self.env, WORKLOAD_CONTRACT=os.path.join(self.repo, ".lights-out")))
        self.check(got)

    def test_go_doctor_says_nothing_without_a_resolved_lock(self):
        got = subprocess.run(["sh", "core/doctor.sh"], cwd=ROOT, capture_output=True, text=True, check=False,
                             env=dict(self.env, WORKLOAD_CONTRACT=self.tmp))
        self.assertIsNone(self.deps_line(got.stderr), got.stderr)

    def test_the_wrapper_doctor_says_it_for_the_repository_it_runs_in(self):
        got = subprocess.run(["sh", os.path.join(ROOT, "lights-out"), "doctor"], cwd=self.repo,
                             capture_output=True, text=True, check=False, env=self.env)
        self.check(got)


if __name__ == "__main__":
    unittest.main()
