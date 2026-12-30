"""The workflow `lights-out init --apply --ci github` writes, written from
docs/adr/0152 §2, §3 and §5, never from the implementation.

surfaces/github-actions/lights-out.yml runs the lights-out Action on every
pull request: pinned to the release (the wrapper's version=), advisory
(`fail-on: never`, so a first trial is never red), with the sticky comment
and the permissions it needs, a full-history checkout pinned by commit, and
one run per pull request at a time. init's driver, with `--apply --ci github
--commit`, writes it byte for byte and commits it with the contract.
"""

import io
import os
import re
import subprocess
import unittest
from contextlib import redirect_stderr
from types import SimpleNamespace
from unittest import mock

import yaml

from core.init import run_driver
from core.tests.gitrepo import Repo

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TEMPLATE = os.path.join(ROOT, "surfaces", "github-actions", "lights-out.yml")


def wrapper_version():
    with open(os.path.join(ROOT, "lights-out"), encoding="utf-8") as fh:
        return re.search(r"^version=(.+)$", fh.read(), re.M).group(1)


class TemplateTest(unittest.TestCase):
    def setUp(self):
        with open(TEMPLATE, encoding="utf-8") as fh:
            self.text = fh.read()
        self.wf = yaml.safe_load(self.text)
        (self.job,) = self.wf["jobs"].values()

    def test_it_runs_on_pull_requests_one_run_per_pull_request(self):
        self.assertIn("pull_request", self.wf[True])  # YAML 1.1 reads the key `on` as True
        conc = self.wf["concurrency"]
        self.assertIn("github.event.pull_request.number", conc["group"])
        self.assertIs(conc["cancel-in-progress"], True)

    def test_permissions_are_what_the_check_and_the_comment_need(self):
        self.assertEqual(self.wf["permissions"], {"contents": "read"})
        self.assertEqual(self.job["permissions"], {"contents": "read", "checks": "write", "pull-requests": "write"})
        self.assertEqual(self.job["runs-on"], "ubuntu-latest")

    def test_the_checkout_is_pinned_by_commit_with_the_whole_history(self):
        checkout = self.job["steps"][0]
        self.assertRegex(checkout["uses"], r"^actions/checkout@[0-9a-f]{40}$")
        self.assertEqual(checkout["with"], {"fetch-depth": 0})

    def test_the_action_is_the_release_advisory_and_comments(self):
        action = self.job["steps"][1]
        self.assertEqual(action["uses"], f"nicolaguglielmi/lights-out@v{wrapper_version()}")
        self.assertEqual(action["with"], {"fail-on": "never", "comment": True})
        self.assertEqual(len(self.job["steps"]), 2)

    def test_its_header_says_how_to_enforce(self):
        self.assertIn("fail-on: no-go", self.text)

    def test_the_root_action_takes_the_inputs_the_template_passes(self):
        with open(os.path.join(ROOT, "action.yml"), encoding="utf-8") as fh:
            action = yaml.safe_load(fh)
        self.assertEqual(action["inputs"]["fail-on"]["default"], "no-go")
        self.assertEqual(action["inputs"]["comment"]["default"], "false")
        for shim in ("test-proof", "test-integrity"):
            with open(os.path.join(ROOT, "actions", shim, "action.yml"), encoding="utf-8") as fh:
                inputs = yaml.safe_load(fh)["inputs"]
            self.assertEqual((inputs["fail-on"]["default"], inputs["comment"]["default"]), ("no-go", "false"), shim)


class InitWritesTheWorkflowTest(unittest.TestCase):
    def test_apply_ci_github_commit_commits_the_workflow_with_the_contract(self):
        repo = Repo(self)
        repo.commit({"pyproject.toml": '[project]\nname = "d"\nversion = "0.1.0"\nrequires-python = ">=3.13"\n',
                     "uv.lock": 'version = 1\n\n[[package]]\nname = "d"\n\n[[package]]\nname = "pytest"\n',
                     "d/__init__.py": "def one():\n    return 1\n",
                     "tests/test_d.py": "def test_ok():\n    assert True\n"})
        real = subprocess.run

        def fake_run(argv, *args, **kwargs):
            if argv[:2] == ["git", "-C"]:
                return real(argv, *args, **kwargs)
            if argv[-2:] == ["core.gates.toolchain", "preflight"]:
                return SimpleNamespace(returncode=0, stdout="workbench\n", stderr="")
            if argv[:2] == ["sh", "core/history-findings.sh"]:
                return SimpleNamespace(returncode=0, stdout="", stderr="")
            if argv[:2] == ["sh", "core/mutation-baseline.sh"]:
                return SimpleNamespace(returncode=0, stdout='{"total": 4, "killed": 4, "score": 1.0}\n', stderr="")
            if argv[:2] == ["sh", "ci/workloads.sh"]:
                return SimpleNamespace(returncode=0, stdout="GO: workloads\n", stderr="")
            raise AssertionError(f"unexpected subprocess.run: {argv}")

        env = {"WORKLOAD": repo.dir, "WORKLOAD_CONTRACT": os.path.join(repo.dir, ".lights-out"), "WORKLOAD_ATTACHED": "1"}
        err = io.StringIO()
        with mock.patch("core.init.subprocess.run", side_effect=fake_run), redirect_stderr(err):
            summary = run_driver(["--apply", "--ci", "github", "--commit"], env)
        self.assertIn("applied to", summary)
        written = os.path.join(repo.dir, ".github", "workflows", "lights-out.yml")
        with open(written, "rb") as a, open(TEMPLATE, "rb") as b:
            self.assertEqual(a.read(), b.read())
        committed = repo.git("diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD").splitlines()
        self.assertIn(".github/workflows/lights-out.yml", committed)
        self.assertIn(".lights-out/workload.env", committed)
        self.assertEqual(repo.git("status", "--porcelain"), "")
        self.assertIn("init: wrote .github/workflows/lights-out.yml: ", err.getvalue())
        self.assertIn("fail-on: no-go", err.getvalue())


if __name__ == "__main__":
    unittest.main()
