"""Tests for core/init_ci.py and `init --ci`, written from docs/adr/0152 §5,
never from the implementation.

`--ci <name>` copies, byte for byte, the workflow a surface directory's
`init-ci.env` names into the repository; it needs `--apply`, is not offered
with `--workspace`, refuses a different file already there unless `--force`,
and refuses a destination outside the repository. core/ names no vendor
(docs/adr/0024 §1), so these tests use a CI of their own, `acme`; the real
one, with its workflow, is ci/tests/test_init_ci_workflow.py's.
"""

import io
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr
from types import SimpleNamespace
from unittest import mock

from core import init_ci
from core.init import Undraftable, run_driver
from core.tests.gitrepo import Repo

WORKFLOW = "name: acme\non: change\n"


class InitCiTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(subprocess.run, ["rm", "-rf", self.root], check=False)
        self.surface("acme", "CI_NAME=acme\nCI_SOURCE=wf.yml\nCI_DEST=.acme/wf.yml\nCI_NOTE=it runs on every change\n")
        self.repo = Repo(self)
        self.repo.commit({"README.md": "r\n"})

    def surface(self, name, manifest, workflow=WORKFLOW):
        d = os.path.join(self.root, "surfaces", name)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "init-ci.env"), "w") as fh:
            fh.write("# a comment line\n" + manifest)
        if workflow is not None:
            with open(os.path.join(d, "wf.yml"), "w") as fh:
                fh.write(workflow)

    def write(self, name, force=False):
        err = io.StringIO()
        with redirect_stderr(err):
            got = init_ci.write(name, self.repo.dir, force=force, root=self.root)
        return got, err.getvalue()

    def dest(self, rel=".acme/wf.yml"):
        return os.path.join(self.repo.dir, rel)

    def test_no_name_writes_nothing(self):
        self.assertEqual(self.write(None), ([], ""))
        init_ci.check(None, self.repo.dir, root=self.root)
        self.assertFalse(os.path.exists(self.dest()))

    def test_the_workflow_is_copied_byte_for_byte_and_said_on_stderr(self):
        got, err = self.write("acme")
        self.assertEqual(got, [".acme/wf.yml"])
        with open(self.dest()) as fh:
            self.assertEqual(fh.read(), WORKFLOW)
        self.assertEqual(err, "init: wrote .acme/wf.yml: it runs on every change\n")

    def test_the_same_file_already_there_is_written_again(self):
        self.write("acme")
        self.assertEqual(self.write("acme")[0], [".acme/wf.yml"])

    def test_a_different_file_is_refused_unless_force(self):
        os.makedirs(os.path.dirname(self.dest()))
        with open(self.dest(), "w") as fh:
            fh.write("theirs\n")
        for call in (init_ci.check, init_ci.write):
            with self.assertRaisesRegex(ValueError, r"--ci acme: \.acme/wf\.yml exists and differs .*--force replaces it"):
                call("acme", self.repo.dir, root=self.root)
        with open(self.dest()) as fh:
            self.assertEqual(fh.read(), "theirs\n")
        self.write("acme", force=True)
        with open(self.dest()) as fh:
            self.assertEqual(fh.read(), WORKFLOW)

    def test_an_unknown_name_is_refused_and_the_known_ones_offered(self):
        self.surface("zeta", "CI_NAME=zeta\nCI_SOURCE=wf.yml\nCI_DEST=z.yml\n")
        for call in (init_ci.check, init_ci.write):
            with self.assertRaisesRegex(ValueError, r"^--ci nope: lights-out writes a workflow for acme, zeta; .*surfaces/"):
                call("nope", self.repo.dir, root=self.root)
        self.assertEqual(sorted(os.listdir(self.repo.dir)), [".git", "README.md"])

    def test_a_manifest_without_its_keys_offers_nothing(self):
        self.surface("half", "CI_NAME=half\nCI_DEST=h.yml\n")
        with self.assertRaisesRegex(ValueError, r"for acme;"):
            init_ci.check("half", self.repo.dir, root=self.root)

    def test_a_missing_workflow_is_refused(self):
        self.surface("gone", "CI_NAME=gone\nCI_SOURCE=missing.yml\nCI_DEST=g.yml\n", workflow=None)
        with self.assertRaisesRegex(ValueError, r"--ci gone: missing\.yml is not in this lights-out tree"):
            init_ci.check("gone", self.repo.dir, root=self.root)

    def test_a_destination_outside_the_repository_is_refused(self):
        self.surface("up", "CI_NAME=up\nCI_SOURCE=wf.yml\nCI_DEST=../escaped.yml\n")
        self.surface("abs", f"CI_NAME=abs\nCI_SOURCE=wf.yml\nCI_DEST={self.root}/abs.yml\n")
        os.symlink(self.root, os.path.join(self.repo.dir, "link"))
        self.surface("sym", "CI_NAME=sym\nCI_SOURCE=wf.yml\nCI_DEST=link/sym.yml\n")
        for name in ("up", "abs", "sym"):
            with self.assertRaisesRegex(ValueError, r"resolves outside the repository"):
                init_ci.write(name, self.repo.dir, root=self.root)
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(self.repo.dir), "escaped.yml")))
        self.assertFalse(os.path.exists(os.path.join(self.root, "abs.yml")))
        self.assertFalse(os.path.exists(os.path.join(self.root, "sym.yml")))


class InitDriverCiFlagTest(unittest.TestCase):
    """--ci on init's driver: the flags around it, checked before anything is measured."""

    def setUp(self):
        self.repo = Repo(self)
        self.repo.commit({"pyproject.toml": '[project]\nname = "d"\nversion = "0.1.0"\nrequires-python = ">=3.13"\n',
                          "uv.lock": "version = 1\n", "d/__init__.py": "x = 1\n",
                          "tests/test_d.py": "def test_ok():\n    assert True\n"})
        self.env = {"WORKLOAD": self.repo.dir, "WORKLOAD_CONTRACT": os.path.join(self.repo.dir, "the-contract"),
                    "WORKLOAD_ATTACHED": "1"}
        self.before = sorted(os.listdir(self.repo.dir))
        self.ran = []

    def driver(self, argv):
        real = subprocess.run

        def fake_run(cmd, *args, **kwargs):
            if cmd[:2] == ["git", "-C"]:
                return real(cmd, *args, **kwargs)
            self.ran.append(cmd)
            return SimpleNamespace(returncode=1, stdout="", stderr="")

        with mock.patch("core.init.subprocess.run", side_effect=fake_run), redirect_stderr(io.StringIO()):
            return run_driver(argv, self.env)

    def test_ci_needs_apply(self):
        with self.assertRaisesRegex(Undraftable, r"--ci require --apply"):
            self.driver(["--ci", "acme"])
        self.assertEqual(self.ran, [])

    def test_ci_is_not_offered_with_workspace(self):
        with self.assertRaisesRegex(Undraftable, r"--ci is not offered with --workspace"):
            self.driver(["--apply", "--workspace", "--ci", "acme"])
        self.assertEqual(self.ran, [])

    def test_an_unknown_ci_is_refused_before_anything_runs_or_is_written(self):
        with self.assertRaisesRegex(ValueError, r"^--ci no-such-ci: lights-out writes a workflow for "):
            self.driver(["--apply", "--ci", "no-such-ci"])
        self.assertEqual(self.ran, [])
        self.assertEqual(sorted(os.listdir(self.repo.dir)), self.before)
        self.assertEqual(self.repo.git("status", "--porcelain"), "")


if __name__ == "__main__":
    unittest.main()
