"""Tests for M69 workflow wiring and docs alignment (ADR 0099), written from
the ADR and never from the implementation.

Kept under ci/tests/ (rather than core/tests/) so core/ remains free of
CodeHost vendor names (ci/vendor-free.sh) and workload paths (ci/app-free.sh),
and run alongside core/tests/ by ci/core-tests.sh.
"""

import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


class PackageWorkflowTests(unittest.TestCase):
    """ADR 0099 §4: `package.yml`'s `dist` job verifies `lights-out` inside and from the wheel."""

    def test_dist_checks_wrapper_inside_wheel_and_runs_both_executables(self):
        doc = yaml.safe_load((ROOT / ".github/workflows/package.yml").read_text(encoding="utf-8"))
        dist = doc["jobs"]["dist"]
        run_text = "\n".join(str(step.get("run", "")) for step in dist.get("steps") or [])

        self.assertIn("uv build", run_text)
        self.assertIn(".data/scripts/lights-out", run_text)
        self.assertIn("lights-out-gates version", run_text)
        self.assertIn("lights-out --version", run_text)
        self.assertRegex(run_text, r"uv tool run\b[^\n]*lights-out --version")

        pypi_if = str(doc["jobs"]["pypi"].get("if", ""))
        self.assertIn("refs/tags/v", pypi_if)
        self.assertNotIn("workflow_dispatch", pypi_if)


class StrangerWorkflowTests(unittest.TestCase):
    """ADR 0099 §4: `stranger.yml`'s `package` job installs the built wheel via `uv tool install`."""

    def test_package_job_builds_wheel_and_runs_both_installed_commands(self):
        doc = yaml.safe_load((ROOT / ".github/workflows/stranger.yml").read_text(encoding="utf-8"))
        pkg = doc["jobs"]["package"]
        run_text = "\n".join(str(step.get("run", "")) for step in pkg.get("steps") or [])

        self.assertIn("UV_VERSION", run_text)
        self.assertIn("UV_SHA256_AMD64", run_text)
        self.assertIn("workbench/fetch.sh", run_text)
        self.assertRegex(run_text, r"uv build\b[^\n]*--out-dir")
        self.assertRegex(run_text, r"uv tool install\b[^\n]*--from\b[^\n]*lights-out-gates")
        self.assertIn("uv tool dir --bin", run_text)
        self.assertIn("GITHUB_PATH", run_text)
        self.assertIn("lights-out --version", run_text)
        self.assertIn("lights-out-gates version", run_text)
        self.assertIn("lights-out doctor", run_text)
        self.assertIn("lights-out init", run_text)
        self.assertIn("lights-out gates", run_text)
        self.assertIn("lights-out-gates --light", run_text)
        self.assertIn("workloads/minimal/", run_text)


class ReleaseNotesAndDocsTests(unittest.TestCase):
    """ADR 0099 §5: release notes and docs present `uv tool install lights-out-gates` as primary."""

    def test_release_notes_name_one_install_command(self):
        text = (ROOT / "package/release-notes.sh").read_text(encoding="utf-8")
        self.assertIn("uv tool install lights-out-gates", text)
        self.assertIn("lights-out", text)

    def test_docs_and_site_show_one_install_with_curl_alternative(self):
        for rel in ("README.md", "docs/use-on-your-repo.md", "docs/tutorial.md", "docs/reference.md", "site/index.html"):
            text = (ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("uv tool install lights-out-gates", text, rel)
            self.assertIn("curl ", text, rel)


class WrapperCanaryWorkflowTests(unittest.TestCase):
    """docs/adr/0143 §9: `wrapper-canary` gets a github.com `origin` and no
    token, to prove that a repository of the user's whose remote is GitHub
    reaches the rollback without a token (attach writes CODE_HOST=github, and
    `up` used to fail at the code host's `ready.sh`)."""

    def setUp(self):
        doc = yaml.safe_load((ROOT / ".github/workflows/stranger.yml").read_text(encoding="utf-8"))
        self.job = doc["jobs"]["wrapper-canary"]
        self.steps = self.job.get("steps") or []

    def test_the_users_repository_has_a_github_origin(self):
        run_text = "\n".join(str(step.get("run", "")) for step in self.steps)
        self.assertRegex(run_text, r"remote\s+add\s+origin\s+\S*github\.com[/:]\S+", "no github.com origin is added")

    def test_the_origin_is_added_before_init_and_up(self):
        runs = [str(step.get("run", "")) for step in self.steps]
        added = next((i for i, text in enumerate(runs) if "remote add origin" in text), None)
        self.assertIsNotNone(added, "no step adds an origin")
        started = next(i for i, text in enumerate(runs) if "lights-out up" in text)
        self.assertLessEqual(added, started)
        if added == started:
            text = runs[added]
            self.assertLess(text.index("remote add origin"), text.index("lights-out up"))

    def test_no_token_for_the_code_host_is_given_to_the_job(self):
        envs = [self.job.get("env") or {}] + [step.get("env") or {} for step in self.steps]
        for env in envs:
            self.assertNotIn("GITHUB_TOKEN", env)
        run_text = "\n".join(str(step.get("run", "")) for step in self.steps)
        self.assertNotRegex(run_text, r"GITHUB_TOKEN\s*=", "the user's repository is given a token in .env")
