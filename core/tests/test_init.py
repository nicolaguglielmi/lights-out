"""Tests for core/init.py, written from docs/adr/0042 §1, §6 and "Resolved while
planning" 4 and 8, never from the implementation.

The runtime matchers answer one question (Resolved 8): does a declared
runtime (`requires-python`, `engines.node`) admit the workbench's version, so
that the draft says `TOOLCHAIN_IMAGE=workbench`? PEP 440 specifiers and npm
ranges are the two languages; the workbench is Python 3.13 and Node 24
(workbench/Containerfile), the versions these tests pass in. A range init does
not understand is never admitted: a guess would put a repository on a
toolchain it did not declare.

The renderer is tested on a hand-built inference, not on a repository: every
key of the draft sits under a "# Provenance," comment (§6), and a committed
contract's plane keys are kept (Resolved 4).

Not asserted: a range that names a minor of the workbench's Node (`~24.1`,
`>=24.5`). The matcher is given a major only, and the workbench's own minor
(24.21.0) decides those; the ADR does not say which the matcher answers.
"""

import io
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from types import SimpleNamespace
from unittest import mock

import fnmatch

from core import contract_spec
from core.init import (JAVASCRIPT_TEST_PATHS, PYTHON_TEST_PATHS, Undraftable, infer_python, main as init_main,
                       node_admits, python_admits, render_workload_env, run_driver)
from core.tests.gitrepo import Repo

WORKBENCH_PYTHON = (3, 13)
WORKBENCH_NODE = 24

KEYS = {
    "CANARY_VERSION",
    "MUTATION_BASELINE",
    "WORKLOAD_KILL_SWITCH",
    "WORKLOAD_SAMPLE_PATH",
    "WORKLOAD_LOCKFILES",
    "WORKLOAD_MUTATION_SCOPE",
    "WORKLOAD_TEST_ROOT",
    "WORKLOAD_TEST_PATHS",
    "TOOLCHAIN_IMAGE",
    "TEST_CMD",
    "SAST_CMD",
    "MUTATION_CMD",
}


class PythonAdmitsTest(unittest.TestCase):
    def check(self, spec, expected):
        self.assertIs(
            python_admits(spec, WORKBENCH_PYTHON),
            expected,
            f"requires-python = {spec!r} against Python 3.13",
        )

    def test_admitted(self):
        for spec in (
            "==3.13.*",
            ">=3.11",
            ">=3.11,<3.14",
            ">=3.13",
            "<=3.13",
            "~=3.12",
            "~=3.13",
            "~=3.11",
            "!=3.12.*",
            ">3.12",
            "",
        ):
            with self.subTest(spec=spec):
                self.check(spec, True)

    def test_not_admitted(self):
        for spec in (
            "==3.11.*",
            "==3.12.*",
            "<3.13",
            ">=3.11,<3.13",
            ">=3.14",
            ">3.13",
            "!=3.13.*",
            "~=3.11.0",
        ):
            with self.subTest(spec=spec):
                self.check(spec, False)

    def test_spaces_around_clauses_do_not_change_the_answer(self):
        self.check(">=3.11, <3.13", False)
        self.check(">=3.11, <3.14", True)

    def test_the_answer_depends_on_the_version_asked(self):
        self.assertTrue(python_admits("==3.12.*", (3, 12)))
        self.assertFalse(python_admits("==3.12.*", (3, 13)))
        self.assertTrue(python_admits(">=3.11,<3.13", (3, 12)))
        self.assertFalse(python_admits(">=3.11,<3.13", (3, 13)))


class NodeAdmitsTest(unittest.TestCase):
    def check(self, range_text, expected):
        self.assertIs(
            node_admits(range_text, WORKBENCH_NODE),
            expected,
            f"engines.node = {range_text!r} against Node 24",
        )

    def test_admitted(self):
        for range_text in (
            ">=22",
            ">=20",
            ">=18 <25",
            "^24",
            "24.x",
            "24",
            "*",
            "",
            "^20 || ^24",
            "22 - 24",
            ">20",
            "<=24",
        ):
            with self.subTest(range_text=range_text):
                self.check(range_text, True)

    def test_not_admitted(self):
        for range_text in (
            "^20",
            "^22",
            "22",
            "18 - 22",
            ">=25",
            "<24",
            ">=18 <24",
            "^18 || ^20",
        ):
            with self.subTest(range_text=range_text):
                self.check(range_text, False)

    def test_an_unparseable_range_is_not_admitted(self):
        self.check("latest", False)

    def test_the_answer_depends_on_the_major_asked(self):
        self.assertTrue(node_admits("^20", 20))
        self.assertFalse(node_admits("^20", 24))
        self.assertTrue(node_admits("18 - 22", 22))
        self.assertFalse(node_admits("18 - 22", 24))


def inference():
    """What an inference of a repository holds, for the keys the draft reads."""
    return {
        "lockfiles": "uv.lock",
        "lockfiles_evidence": "uv.lock at the root",
        "scope": "demo/",
        "scope_evidence": "demo/__init__.py exists",
        "test_root": "",
        "test_root_evidence": "nothing to strip",
        "test_paths": "tests/test_*.py",
        "test_paths_evidence": "pytest's default discovery",
        "toolchain": "workbench",
        "toolchain_evidence": "requires-python admits the workbench",
        "test_cmd": "uv run --locked pytest tests -q",
        "test_cmd_evidence": "tests/ exists",
        "sast_cmd": "sh .lights-out/runners/sast.sh demo",
        "sast_cmd_evidence": "bandit over the package",
        "mutation_cmd": 'sh .lights-out/runners/mutation.sh demo "uv run --locked pytest tests -q -x"',
        "mutation_cmd_evidence": "cosmic-ray over the package",
    }


def parse(text):
    """(key -> value, key -> the comment block directly above it)."""
    values = {}
    blocks = {}
    block = []
    for line in text.split("\n"):
        if line.startswith("#"):
            block.append(line)
        elif not line.strip():
            block = []
        else:
            key, sep, value = line.partition("=")
            assert sep, f"not KEY=VALUE: {line!r}"
            assert key not in values, f"{key} appears twice"
            values[key] = value
            blocks[key] = block
            block = []
    return values, blocks


class TestPathsTest(unittest.TestCase):
    """docs/adr/0053 §1: the drafted WORKLOAD_TEST_PATHS is the stack's default
    discovery, `*` crossing `/`."""

    def matches(self, spec, path):
        return any(fnmatch.fnmatchcase(path, g) for g in spec.split(":") if g)

    def test_python_names_what_pytest_collects_and_its_fixtures(self):
        for path in ("test_app.py", "tests/test_app.py", "pkg/tests/test_x.py", "tests/app_test.py",
                     "conftest.py", "tests/conftest.py"):
            self.assertTrue(self.matches(PYTHON_TEST_PATHS, path), path)

    def test_python_does_not_name_code_that_only_contains_test(self):
        for path in ("demo/latest_x.py", "demo/app.py", "demo/contest.py", "tests/mutation/run.sh"):
            self.assertFalse(self.matches(PYTHON_TEST_PATHS, path), path)

    def test_javascript_names_what_node_test_runs(self):
        for path in ("test/calc.test.js", "test/helpers.js", "src/a.test.mjs", "src/a-test.js",
                     "src/a_test.cjs", "pkg/test/x.js"):
            self.assertTrue(self.matches(JAVASCRIPT_TEST_PATHS, path), path)

    def test_javascript_does_not_name_the_sources(self):
        for path in ("src/calc.js", "lib/index.mjs", "src/latest.js"):
            self.assertFalse(self.matches(JAVASCRIPT_TEST_PATHS, path), path)


class RenderWorkloadEnvTest(unittest.TestCase):
    def render(self, committed):
        return render_workload_env(inference(), committed, "2026-11-03", "abc1234")

    def test_exactly_the_twelve_keys_once_each(self):
        for committed in ({}, {"CANARY_VERSION": "1"}):
            with self.subTest(committed=committed):
                values, _ = parse(self.render(committed))
                self.assertEqual(set(values), KEYS)

    def test_every_key_has_a_provenance_line_directly_above(self):
        for committed in ({}, {"CANARY_VERSION": "1"}):
            with self.subTest(committed=committed):
                _, blocks = parse(self.render(committed))
                for key in KEYS:
                    self.assertTrue(
                        any(line.startswith("# Provenance,") for line in blocks[key]),
                        f"{key} has no '# Provenance,' line in the comment block above it: {blocks[key]}",
                    )

    def test_no_committed_contract_leaves_the_plane_keys_and_the_baseline_empty(self):
        values, _ = parse(self.render({}))
        for key in ("CANARY_VERSION", "WORKLOAD_KILL_SWITCH", "WORKLOAD_SAMPLE_PATH", "MUTATION_BASELINE"):
            self.assertEqual(values[key], "", key)

    def test_the_inferred_values_are_the_inferences(self):
        values, _ = parse(self.render({}))
        d = inference()
        self.assertEqual(values["WORKLOAD_LOCKFILES"], d["lockfiles"])
        self.assertEqual(values["WORKLOAD_MUTATION_SCOPE"], d["scope"])
        self.assertEqual(values["WORKLOAD_TEST_ROOT"], d["test_root"])
        self.assertEqual(values["WORKLOAD_TEST_PATHS"], d["test_paths"])
        self.assertEqual(values["TOOLCHAIN_IMAGE"], d["toolchain"])
        self.assertEqual(values["TEST_CMD"], d["test_cmd"])
        self.assertEqual(values["SAST_CMD"], d["sast_cmd"])
        self.assertEqual(values["MUTATION_CMD"], d["mutation_cmd"])

    def test_the_evidence_is_in_the_comment_above_its_key(self):
        _, blocks = parse(self.render({}))
        d = inference()
        for key, evidence in (
            ("WORKLOAD_LOCKFILES", d["lockfiles_evidence"]),
            ("WORKLOAD_MUTATION_SCOPE", d["scope_evidence"]),
            ("TOOLCHAIN_IMAGE", d["toolchain_evidence"]),
            ("TEST_CMD", d["test_cmd_evidence"]),
        ):
            self.assertIn(evidence, "\n".join(blocks[key]), key)

    def test_a_committed_plane_key_is_kept_and_says_so(self):
        values, blocks = parse(self.render({"CANARY_VERSION": "1"}))
        self.assertEqual(values["CANARY_VERSION"], "1")
        self.assertTrue(
            blocks["CANARY_VERSION"][-1].startswith("# Provenance, kept"),
            f"the line above CANARY_VERSION: {blocks['CANARY_VERSION']}",
        )

    def test_a_committed_contract_does_not_carry_its_other_keys_into_the_draft(self):
        committed = {
            "CANARY_VERSION": "1",
            "MUTATION_BASELINE": "0.9",
            "WORKLOAD_LOCKFILES": "old.lock",
            "TEST_CMD": "echo old",
        }
        values, _ = parse(self.render(committed))
        self.assertEqual(values["MUTATION_BASELINE"], "")
        self.assertEqual(values["WORKLOAD_LOCKFILES"], "uv.lock")
        self.assertEqual(values["TEST_CMD"], inference()["test_cmd"])

    def test_the_other_plane_keys_are_kept_too(self):
        committed = {"CANARY_VERSION": "1", "WORKLOAD_KILL_SWITCH": "ks", "WORKLOAD_SAMPLE_PATH": "/p"}
        values, _ = parse(self.render(committed))
        self.assertEqual(values["WORKLOAD_KILL_SWITCH"], "ks")
        self.assertEqual(values["WORKLOAD_SAMPLE_PATH"], "/p")

    def test_no_value_carries_a_dollar_or_an_inline_comment(self):
        # make's include would expand the one and cut at the other (Resolved 2).
        text = self.render({"CANARY_VERSION": "1"})
        for line in text.split("\n"):
            if line and not line.startswith("#"):
                self.assertNotIn("$", line)
                self.assertNotIn("#", line)

    def test_the_file_ends_with_one_newline(self):
        text = self.render({})
        self.assertTrue(text.endswith("\n"))
        self.assertFalse(text.endswith("\n\n"))


class InferPythonTestRunnerTest(unittest.TestCase):
    def _make_repo(self, lock_body):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = tmp.name
        os.makedirs(os.path.join(root, "demo"))
        os.makedirs(os.path.join(root, "tests"))
        with open(os.path.join(root, "demo", "__init__.py"), "w", encoding="utf-8") as fh:
            fh.write("")
        with open(os.path.join(root, "pyproject.toml"), "w", encoding="utf-8") as fh:
            fh.write('[project]\nname = "demo"\nversion = "0.1.0"\nrequires-python = ">=3.13"\ndependencies = []\n')
        with open(os.path.join(root, "uv.lock"), "w", encoding="utf-8") as fh:
            fh.write(lock_body)
        return root

    def test_uv_lock_with_pytest_uses_pytest(self):
        repo = self._make_repo(
            'version = 1\n\n[[package]]\nname = "demo"\n\n[[package]]\nname = "pytest"\n'
        )
        d = infer_python(repo)
        self.assertEqual(d["test_cmd"], "uv run --locked pytest tests -q -p no:cacheprovider")

    def test_uv_lock_without_pytest_uses_unittest_discovery(self):
        repo = self._make_repo('version = 1\n\n[[package]]\nname = "demo"\n')
        d = infer_python(repo)
        self.assertEqual(d["test_cmd"], "uv run --locked python3 -m unittest discover -s tests -q")
        self.assertIn("python3 -m unittest discover -s tests -q -f", d["mutation_cmd"])


class InitApplyAndIncrementalCliTest(unittest.TestCase):
    def _make_git_python_repo(self):
        repo = Repo(self)
        repo.commit(
            {
                "pyproject.toml": (
                    '[project]\nname = "demo"\nversion = "0.1.0"\n'
                    'requires-python = ">=3.13"\ndependencies = []\n'
                ),
                "uv.lock": 'version = 1\n\n[[package]]\nname = "demo"\n\n[[package]]\nname = "pytest"\n',
                "demo/__init__.py": "def one():\n    return 1\n",
                "demo/a.py": "def a():\n    return 2\n",
                "demo/b.py": "def b():\n    return 3\n",
                "tests/test_demo.py": "def test_ok():\n    assert True\n",
            },
            "initial",
        )
        repo.commit({"demo/b.py": "def b():\n    return 30\n    # extra\n"}, "touch b")
        return repo

    def _run_main(self, argv):
        out = io.StringIO()
        err = io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = init_main(argv)
        return rc, out.getvalue(), err.getvalue()

    def test_apply_to_without_out_or_repo_defaults_and_commits_on_branch(self):
        repo = self._make_git_python_repo()
        stacks = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "stacks")
        rc, out, err = self._run_main(
            [
                "--apply-to",
                repo.dir,
                "--stacks",
                stacks,
                "--branch",
                "init/contract",
                "--commit",
                "--baseline-mode",
                "incremental",
                "--baseline-max-files",
                "2",
            ]
        )
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(out.strip(), "STACK=python")
        self.assertIn("incremental:", err)
        self.assertEqual(repo.git("rev-parse", "--abbrev-ref", "HEAD"), "init/contract")

        env_path = os.path.join(repo.dir, ".lights-out", "workload.env")
        with open(env_path, encoding="utf-8") as fh:
            env_text = fh.read()
        values, blocks = parse(env_text)
        self.assertEqual(set(values), KEYS)
        self.assertEqual(values["MUTATION_BASELINE"], "")
        block_text = "\n".join(blocks["MUTATION_BASELINE"])
        self.assertIn("# Provenance, measurement:", block_text)
        self.assertIn("incremental: top 2 recently changed files in demo/", block_text)
        self.assertIn("MUTATION_LINES=demo/b.py=1-3", block_text)

    def test_apply_to_refuses_overwrite_without_force_and_allows_with_force(self):
        repo = self._make_git_python_repo()
        stacks = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "stacks")
        rc1, out1, err1 = self._run_main(["--apply-to", repo.dir, "--stacks", stacks])
        self.assertEqual(rc1, 0, out1 + err1)

        rc2, out2, _ = self._run_main(["--apply-to", repo.dir, "--stacks", stacks])
        self.assertEqual(rc2, 1)
        self.assertIn("workload.env", out2)

        rc3, out3, err3 = self._run_main(["--apply-to", repo.dir, "--stacks", stacks, "--force", "--commit"])
        self.assertEqual(rc3, 0, out3 + err3)
        self.assertEqual(out3.strip(), "STACK=python")

    def test_baseline_max_files_validation_and_apply_flag_guards(self):
        repo = self._make_git_python_repo()
        stacks = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "stacks")
        with tempfile.TemporaryDirectory() as out_dir:
            rc, out, _ = self._run_main(
                [
                    "--repo",
                    repo.dir,
                    "--out",
                    out_dir,
                    "--stacks",
                    stacks,
                    "--baseline-mode",
                    "incremental",
                    "--baseline-max-files",
                    "0",
                ]
            )
            self.assertEqual(rc, 1)
            self.assertTrue(out.strip())

        for flag in (["--branch", "x"], ["--commit"], ["--force"]):
            with self.subTest(flag=flag):
                proc = subprocess.run(
                    ["python3", "core/init.py", "--repo", repo.dir, "--out", repo.dir + "/.tmp", *flag],
                    cwd=os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(proc.returncode, 2)

    def test_run_driver_plain_vs_apply_incremental_and_commit(self):
        repo = self._make_git_python_repo()
        # Leave unrelated dirty worktree file to prove scoped commit ignores it
        with open(os.path.join(repo.dir, "demo", "a.py"), "w", encoding="utf-8") as fh:
            fh.write("def a():\n    return 99\n")

        captured_env = []
        real_run = subprocess.run

        def fake_run(argv, *args, **kwargs):
            if argv[:2] == ["git", "-C"]:
                return real_run(argv, *args, **kwargs)
            if len(argv) >= 5 and argv[-2:] == ["core.gates.toolchain", "preflight"]:
                return SimpleNamespace(returncode=0, stdout="workbench\n", stderr="")
            if argv[:2] == ["sh", "core/history-findings.sh"]:
                return SimpleNamespace(returncode=0, stdout="", stderr="")
            if argv[:2] == ["sh", "core/mutation-baseline.sh"]:
                captured_env.append(dict(kwargs.get("env") or {}))
                return SimpleNamespace(returncode=0, stdout='{"total": 4, "killed": 3, "score": 0.75}\n', stderr="")
            if argv[:2] == ["sh", "ci/workloads.sh"]:
                return SimpleNamespace(returncode=0, stdout="GO: workloads\n", stderr="")
            raise AssertionError(f"unexpected subprocess.run: {argv}")

        env = {
            "WORKLOAD": repo.dir,
            "WORKLOAD_CONTRACT": os.path.join(repo.dir, ".lights-out"),
            "WORKLOAD_ATTACHED": "1",
        }
        with mock.patch("core.init.subprocess.run", side_effect=fake_run), redirect_stderr(io.StringIO()):
            with self.assertRaises(Undraftable):
                run_driver(["--branch", "lo/x"], env)

            summary = run_driver(
                ["--apply", "--branch", "lo/init", "--commit", "--baseline-mode", "incremental", "--baseline-max-files", "1"],
                env,
            )

        self.assertIn("applied to", summary)
        self.assertIn("branch=lo/init", summary)
        self.assertIn("baseline 0.75 (3/4 mutants killed", summary)
        self.assertEqual(repo.git("rev-parse", "--abbrev-ref", "HEAD"), "lo/init")
        self.assertEqual(len(captured_env), 1)
        self.assertEqual(captured_env[0].get("MUTATION_LINES"), "demo/b.py=1-3")

        wl_text = open(os.path.join(repo.dir, ".lights-out", "workload.env"), encoding="utf-8").read()
        self.assertIn("MUTATION_BASELINE=0.75", wl_text)
        self.assertIn("MUTATION_LINES=demo/b.py=1-3", wl_text)
        committed = repo.git("diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD").splitlines()
        self.assertTrue(committed and all(p.startswith(".lights-out/") for p in committed), committed)
        self.assertIn("M demo/a.py", repo.git("status", "--porcelain"))

    def test_workspace_flag_standalone_and_apply(self):
        import tempfile
        from contextlib import redirect_stdout
        from core.init import main as init_main

        with tempfile.TemporaryDirectory() as td:
            root = os.path.realpath(td)
            svc = os.path.join(root, "services", "api")
            os.makedirs(os.path.join(svc, "tests"), exist_ok=True)
            os.makedirs(os.path.join(svc, "api_svc"), exist_ok=True)
            with open(os.path.join(svc, "pyproject.toml"), "w", encoding="utf-8") as fh:
                fh.write('[project]\nname = "api"\n')
            with open(os.path.join(svc, "uv.lock"), "w", encoding="utf-8") as fh:
                fh.write("version = 1\n")
            with open(os.path.join(svc, "api_svc", "__init__.py"), "w", encoding="utf-8") as fh:
                fh.write("def ok():\n    return True\n")
            with open(os.path.join(svc, "tests", "test_ok.py"), "w", encoding="utf-8") as fh:
                fh.write("def test_ok():\n    assert True\n")
            web = os.path.join(root, "apps", "web")
            os.makedirs(os.path.join(web, "src"), exist_ok=True)
            os.makedirs(os.path.join(web, "test"), exist_ok=True)
            with open(os.path.join(web, "package.json"), "w", encoding="utf-8") as fh:
                fh.write('{"name": "web", "scripts": {"test": "node --test"}}\n')
            with open(os.path.join(web, "package-lock.json"), "w", encoding="utf-8") as fh:
                fh.write('{"name": "web", "lockfileVersion": 3}\n')
            with open(os.path.join(web, "src", "index.js"), "w", encoding="utf-8") as fh:
                fh.write("exports.ok = () => true;\n")
            with open(os.path.join(web, "test", "basic.test.js"), "w", encoding="utf-8") as fh:
                fh.write("const assert = require('node:assert'); assert.ok(true);\n")

            subprocess.run(["git", "-C", root, "init", "-q"], check=True)
            subprocess.run(["git", "-C", root, "add", "."], check=True)
            subprocess.run(
                ["git", "-C", root, "-c", "user.name=t", "-c", "user.email=t@invalid",
                 "-c", "commit.gpgsign=false", "commit", "-q", "-m", "seed"],
                check=True,
            )

            out_buf = io.StringIO()
            with redirect_stdout(out_buf), redirect_stderr(io.StringIO()):
                rc = init_main(["--workspace", "--apply-to", root])
            self.assertEqual(rc, 0, out_buf.getvalue())
            self.assertIn("WORKSPACE=multi-service repository SERVICES=2", out_buf.getvalue())
            manifest_path = os.path.join(root, ".lights-out", "workspace.json")
            self.assertTrue(os.path.exists(manifest_path), os.listdir(os.path.join(root, ".lights-out")))

            env = {
                "WORKLOAD": root,
                "WORKLOAD_CONTRACT": os.path.join(root, ".lights-out"),
                "WORKLOAD_ATTACHED": "1",
            }
            with redirect_stderr(io.StringIO()):
                summary = run_driver(["--workspace"], env)
            self.assertIn("workspace", summary)
            self.assertIn("2 service(s)", summary)


# --- docs/adr/0143 §4: pytest where the project declares it ----------------


def _pytest_repo(test, pyproject_tail, lock_has_pytest=True):
    """A python repository whose pyproject.toml ends with PYPROJECT_TAIL."""
    tmp = tempfile.TemporaryDirectory()
    test.addCleanup(tmp.cleanup)
    root = tmp.name
    os.makedirs(os.path.join(root, "demo"))
    os.makedirs(os.path.join(root, "tests"))
    with open(os.path.join(root, "demo", "__init__.py"), "w", encoding="utf-8") as fh:
        fh.write("")
    with open(os.path.join(root, "pyproject.toml"), "w", encoding="utf-8") as fh:
        fh.write('[project]\nname = "demo"\nversion = "0.1.0"\nrequires-python = ">=3.13"\n' + pyproject_tail)
    packages = '[[package]]\nname = "demo"\n' + ('\n[[package]]\nname = "pytest"\n' if lock_has_pytest else "")
    with open(os.path.join(root, "uv.lock"), "w", encoding="utf-8") as fh:
        fh.write("version = 1\n\n" + packages)
    return root


class PytestWhereTheProjectDeclaresItTest(unittest.TestCase):
    """docs/adr/0143 §4: `uv run` installs only the default groups. When
    pytest is not in project.dependencies or a default group (`dev`, or
    tool.uv.default-groups) but is in another dependency group or in an extra,
    the drafted commands are `uv run --locked --group <g> pytest ...` or
    `--extra <e>`; the mutant command gets the same flag. Otherwise the command
    is the plain one."""

    PLAIN = "uv run --locked pytest"

    def draft(self, tail, **kw):
        return infer_python(_pytest_repo(self, tail, **kw))

    def assert_plain(self, d):
        self.assertTrue(d["test_cmd"].startswith(self.PLAIN + " "), d["test_cmd"])
        self.assertNotIn("--group", d["test_cmd"])
        self.assertNotIn("--extra", d["test_cmd"])
        self.assertIn(self.PLAIN + " ", d["mutation_cmd"])
        self.assertNotIn("--group", d["mutation_cmd"])
        self.assertNotIn("--extra", d["mutation_cmd"])

    def assert_flag(self, d, flag):
        want = f"uv run --locked {flag} pytest"
        self.assertTrue(d["test_cmd"].startswith(want + " "), d["test_cmd"])
        self.assertIn(want + " ", d["mutation_cmd"], "the mutant command has the same flag")
        self.assertIn("-x", d["mutation_cmd"].split(want, 1)[1], "and still stops at the first failure per mutant")

    def test_pytest_only_in_a_group_that_is_not_a_default_one_gets_group(self):
        d = self.draft('dependencies = []\n\n[dependency-groups]\ntest = ["pytest>=8"]\n')
        self.assert_flag(d, "--group test")

    def test_the_group_is_whatever_it_is_called(self):
        d = self.draft('dependencies = []\n\n[dependency-groups]\nlint = ["ruff"]\ntests = ["pytest"]\n')
        self.assert_flag(d, "--group tests")

    def test_pytest_only_in_an_extra_gets_extra(self):
        d = self.draft('dependencies = []\n\n[project.optional-dependencies]\ntesting = ["pytest>=8"]\n')
        self.assert_flag(d, "--extra testing")

    def test_pytest_in_the_dependencies_is_the_plain_command(self):
        self.assert_plain(self.draft('dependencies = ["pytest>=8"]\n'))

    def test_pytest_in_the_dev_group_is_the_plain_command(self):
        self.assert_plain(self.draft('dependencies = []\n\n[dependency-groups]\ndev = ["pytest"]\n'))

    def test_pytest_in_a_group_named_by_default_groups_is_the_plain_command(self):
        tail = 'dependencies = []\n\n[dependency-groups]\ntest = ["pytest"]\n\n[tool.uv]\ndefault-groups = ["test"]\n'
        self.assert_plain(self.draft(tail))

    def test_pytest_in_the_dependencies_and_in_another_group_is_the_plain_command(self):
        self.assert_plain(self.draft('dependencies = ["pytest"]\n\n[dependency-groups]\ntest = ["pytest"]\n'))

    def test_a_lock_that_has_pytest_the_project_never_declares_is_the_plain_command(self):
        self.assert_plain(self.draft('dependencies = ["requests"]\n'))

    def test_a_package_whose_name_starts_with_pytest_is_not_pytest(self):
        tail = 'dependencies = ["pytest-cov"]\n\n[dependency-groups]\ntest = ["pytest"]\n'
        self.assert_flag(self.draft(tail), "--group test")

    def test_the_forms_a_requirement_is_written_in(self):
        for spec in ("pytest", "pytest>=8", "pytest >= 8", "pytest[extra]>=8", 'pytest>=8; python_version >= "3.9"'):
            with self.subTest(spec=spec):
                tail = "dependencies = []\n\n[dependency-groups]\ntest = ['''" + spec + "''']\n"
                self.assert_flag(self.draft(tail), "--group test")

    def test_a_lock_without_pytest_is_still_unittest_whatever_the_groups_say(self):
        d = self.draft('dependencies = []\n\n[dependency-groups]\ntest = ["pytest"]\n', lock_has_pytest=False)
        self.assertEqual(d["test_cmd"], "uv run --locked python3 -m unittest discover -s tests -q")
        self.assertNotIn("--group", d["test_cmd"])


class PythonRefusalsThatStayTest(unittest.TestCase):
    def test_a_pyproject_without_uv_lock_is_refused_naming_the_command(self):
        """docs/adr/0143 §5, no fix: the deps gate needs pinned versions
        (ADR 0015 §5), and the refusal names the command."""
        root = _pytest_repo(self, 'dependencies = ["requests"]\n')
        os.remove(os.path.join(root, "uv.lock"))
        with self.assertRaises(Undraftable) as ctx:
            infer_python(root)
        self.assertIn("uv.lock", str(ctx.exception))
        self.assertIn("uv lock", str(ctx.exception))


# --- docs/adr/0143 §1, §2: init without a baseline ---------------------------


def _python_repo(test):
    repo = Repo(test)
    repo.commit(
        {
            "pyproject.toml": (
                '[project]\nname = "demo"\nversion = "0.1.0"\n'
                'requires-python = ">=3.13"\ndependencies = []\n'
            ),
            "uv.lock": 'version = 1\n\n[[package]]\nname = "demo"\n\n[[package]]\nname = "pytest"\n',
            "demo/__init__.py": "def one():\n    return 1\n",
            "tests/test_demo.py": "def test_ok():\n    assert True\n",
        },
        "initial",
    )
    return repo


def _go_repo(test):
    repo = Repo(test)
    repo.commit(
        {"go.mod": "module example.com/demo\n\ngo 1.24\n", "go.sum": "", "main.go": "package main\nfunc main() {}\n"},
        "initial",
    )
    return repo


def _done(returncode=0, stdout="", stderr=""):
    return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


def _scored(score, total=20):
    killed = round(total * score)
    return _done(0, f'{{"total": {total}, "killed": {killed}, "survived": {total - killed}, "score": {score}}}\n')


def _margin():
    """The platform's MUTATION_MARGIN, the number a score must be above."""
    root = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
    with open(os.path.join(root, "policy", "merge.env"), encoding="utf-8") as fh:
        return float(re.search(r"^MUTATION_MARGIN=([0-9.]+)$", fh.read(), re.M).group(1))


_REAL_RUN = subprocess.run


class _Host:
    """Everything run_driver shells out to, but git: the toolchain preflight,
    the history scan, the baseline run and the contract check. A test gives
    the baseline run's answer; nothing is run, nothing needs an engine."""

    def __init__(self, baseline, workloads=None, real_preflight=False):
        self.baseline = baseline
        self.workloads = workloads or _done(0, "GO: workloads\n")
        self.real_preflight = real_preflight
        self.baseline_envs = []
        self.contract_checks = 0

    def __call__(self, argv, *args, **kwargs):
        if argv[:2] == ["git", "-C"]:
            return _REAL_RUN(argv, *args, **kwargs)
        if argv[-2:] == ["core.gates.toolchain", "preflight"]:
            if self.real_preflight:
                return _REAL_RUN(argv, *args, **kwargs)
            return _done(0, "workbench\n")
        if argv[:2] == ["sh", "core/history-findings.sh"]:
            return _done()
        if argv[:2] == ["sh", "core/mutation-baseline.sh"]:
            self.baseline_envs.append(dict(kwargs.get("env") or {}))
            return self.baseline(self.baseline_envs[-1]) if callable(self.baseline) else self.baseline
        if argv[:2] == ["sh", "ci/workloads.sh"]:
            self.contract_checks += 1
            return self.workloads
        raise AssertionError(f"unexpected subprocess.run: {argv}")


class _Run:
    def __init__(self, rc, out, err, repo, contract, host):
        self.rc, self.out, self.err, self.repo, self.contract, self.host = rc, out, err, repo, contract, host

    @property
    def workload_env(self):
        with open(os.path.join(self.contract, "workload.env"), encoding="utf-8") as fh:
            return fh.read()

    def provenance(self):
        """The comment lines directly above MUTATION_BASELINE, one string."""
        _, blocks = parse(self.workload_env)
        return "\n".join(blocks["MUTATION_BASELINE"])


class InitWithoutABaselineBase(unittest.TestCase):
    def drive(self, argv=(), baseline=None, repo=None, apply=False, **host_kw):
        """init's `--run`, the way the shell gate calls it, from this checkout."""
        repo = repo or _python_repo(self)
        if apply:
            contract = os.path.join(repo.dir, ".lights-out")
        else:
            contract = tempfile.mkdtemp()
            self.addCleanup(shutil.rmtree, contract, True)
        host = _Host(baseline if baseline is not None else _scored(0.5), **host_kw)
        environ = {k: v for k, v in os.environ.items() if k not in ("DOCKER_HOST", "INIT_SERVICE")}
        environ.update(WORKLOAD=repo.dir, WORKLOAD_CONTRACT=contract, WORKLOAD_ATTACHED="1")
        out, err = io.StringIO(), io.StringIO()
        with mock.patch("core.init.subprocess.run", side_effect=host), \
                mock.patch.dict(os.environ, environ, clear=True), \
                redirect_stdout(out), redirect_stderr(err):
            rc = init_main(["--run", *argv])
        return _Run(rc, out.getvalue(), err.getvalue(), repo, contract, host)


class InitWithoutABaselineTest(InitWithoutABaselineBase):
    """docs/adr/0143 §1: when the toolchain started but gave no usable
    baseline, init leaves MUTATION_BASELINE empty, writes the reason in its
    provenance comment, runs the contract check and exits 0 with

        GO: init — <stack>, draft in <path>, no mutation baseline: <reason>;
        the mutation gate refuses every change under <scope> until one is
        measured; copy ...

    (`GO: init — ` is ci/lib.sh's verdict putting its name in front of the
    one line core.init prints.) The reasons: the suite does not pass or runs
    no test, the run failed, no mutants, out of time (§2), or a score not
    above MUTATION_MARGIN, which could refuse nothing."""

    def cases(self):
        """Label -> (what core/mutation-baseline.sh answered, a word the
        reason must hold). The script exits with MUTATION_CMD's own status
        (124 from `timeout`) and prints the runner's JSON line when it ran
        (assumed, see the gaps in the report: today it exits 1 for all)."""
        margin = _margin()
        return {
            "the run failed (the suite does not pass, or runs no test)": (_done(1, "", "mutation.sh: the unmutated test suite does not pass\n"), ""),
            "the run failed, another status": (_done(2, "", "mutation.sh: cosmic-ray exited 2\n"), ""),
            "out of time, with a partial score on stdout": (
                _done(124, '{"total": 5, "killed": 4, "survived": 1, "score": 0.8123}\n'),
                "--baseline-mode incremental",
            ),
            "a score of zero": (_scored(0.0), "MUTATION_MARGIN"),
            "a score under the margin": (_scored(round(margin / 2, 3)), "MUTATION_MARGIN"),
            "a score at the margin": (_scored(margin), "MUTATION_MARGIN"),
        }

    def test_every_reason_exits_0_with_one_line_that_says_there_is_no_baseline(self):
        for label, (baseline, _) in self.cases().items():
            with self.subTest(label):
                r = self.drive(baseline=baseline)
                self.assertEqual(r.rc, 0, r.out)
                self.assertEqual(len(r.out.splitlines()), 1, r.out)
                self.assertTrue(r.out.startswith("python, draft in "), r.out)
                self.assertIn(r.contract, r.out.split(",")[1], "the line names where the draft is")
                self.assertRegex(r.out, r"no mutation baseline: [^;]+;")

    def test_the_line_says_the_mutation_gate_refuses_every_change_under_the_scope(self):
        r = self.drive(baseline=_done(1))
        self.assertRegex(r.out, r"the mutation gate refuses every change under `?demo/`? until one is measured")

    def test_the_baseline_stays_empty_and_the_reason_is_in_its_provenance_comment(self):
        for label, (baseline, marker) in self.cases().items():
            with self.subTest(label):
                r = self.drive(baseline=baseline)
                self.assertEqual(r.rc, 0, r.out)
                values, _ = parse(r.workload_env)
                self.assertEqual(set(values), KEYS)
                self.assertEqual(values["MUTATION_BASELINE"], "")
                comments = [ln for ln in r.provenance().splitlines() if ln.startswith("# Provenance,")]
                self.assertTrue(comments, r.provenance())
                wanted = ("--baseline-mode incremental", "--baseline-mode full") if marker.startswith("--") else (marker,)
                for want in wanted:
                    self.assertIn(want.lower(), "\n".join(comments).lower())

    def test_a_timeout_names_the_two_ways_on_in_the_line_too(self):
        baseline, _ = self.cases()["out of time, with a partial score on stdout"]
        r = self.drive(baseline=baseline)
        self.assertIn("--baseline-mode incremental", r.out)
        self.assertIn("--baseline-mode full", r.out)

    def test_a_low_score_names_the_margin_in_the_line_too(self):
        r = self.drive(baseline=_scored(0.0))
        self.assertIn("MUTATION_MARGIN", r.out)

    def test_no_partial_score_is_ever_written(self):
        baseline, _ = self.cases()["out of time, with a partial score on stdout"]
        r = self.drive(baseline=baseline)
        self.assertNotIn("0.8123", r.workload_env)
        self.assertNotIn("0.8123", r.out)

    def test_the_contract_check_still_runs_and_its_verdict_still_counts(self):
        r = self.drive(baseline=_done(1))
        self.assertEqual(r.host.contract_checks, 1)
        r = self.drive(baseline=_done(1), workloads=_done(1, "NO-GO: workloads — TEST_CMD is empty\n"))
        self.assertEqual(r.rc, 1)
        self.assertIn("contract check", r.out)
        self.assertNotIn("no mutation baseline", r.out)

    def test_the_draft_is_a_contract_the_check_accepts(self):
        """The check accepts an empty MUTATION_BASELINE (ADR 0143, Context)."""
        r = self.drive(baseline=_done(124))
        got = contract_spec.validate_workload_env_text(r.workload_env)
        self.assertEqual(got["errors"], [])
        self.assertTrue(got["valid"])

    def test_the_other_keys_are_still_what_init_inferred(self):
        r = self.drive(baseline=_done(1))
        values, _ = parse(r.workload_env)
        self.assertEqual(values["WORKLOAD_MUTATION_SCOPE"], "demo/")
        self.assertEqual(values["TOOLCHAIN_IMAGE"], "workbench")
        self.assertTrue(values["MUTATION_CMD"])

    def test_a_score_above_the_margin_is_a_baseline_as_before(self):
        usable = round(_margin() + 0.05, 2)
        for score in (0.5, usable):
            with self.subTest(score=score):
                r = self.drive(baseline=_scored(score))
                self.assertEqual(r.rc, 0, r.out)
                self.assertNotIn("no mutation baseline", r.out)
                self.assertIn(f"baseline {score} (", r.out)
                values, _ = parse(r.workload_env)
                self.assertEqual(values["MUTATION_BASELINE"], str(score))

    def test_with_apply_and_commit_the_contract_is_committed_with_the_empty_baseline(self):
        r = self.drive(["--apply", "--branch", "lo/init", "--commit"], baseline=_done(124), apply=True)
        self.assertEqual(r.rc, 0, r.out)
        self.assertEqual(len(r.out.splitlines()), 1)
        self.assertIn("no mutation baseline", r.out)
        self.assertEqual(r.repo.git("rev-parse", "--abbrev-ref", "HEAD"), "lo/init")
        committed = r.repo.git("show", "HEAD:.lights-out/workload.env")
        values, blocks = parse(committed)
        self.assertEqual(values["MUTATION_BASELINE"], "")
        self.assertIn("--baseline-mode incremental", "\n".join(blocks["MUTATION_BASELINE"]))
        paths = r.repo.git("diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD").splitlines()
        self.assertTrue(paths and all(p.startswith(".lights-out/") for p in paths), paths)


class InitStillRefusesTest(InitWithoutABaselineBase):
    """docs/adr/0143 §1, still NO-GO: a repository init cannot draft, no
    engine socket (and that refusal names `--engine`), a toolchain image that
    does not build (exit 125), a draft that fails the contract check."""

    def test_a_repository_init_cannot_draft(self):
        repo = Repo(self)
        repo.commit({"README.md": "# nothing to draft\n"}, "initial")
        r = self.drive(repo=repo)
        self.assertEqual(r.rc, 1)
        self.assertIn("no stack found", r.out)
        self.assertEqual(r.host.baseline_envs, [], "no baseline was measured")
        self.assertEqual(r.host.contract_checks, 0)

    def test_a_python_project_with_no_lock_is_still_refused(self):
        repo = Repo(self)
        repo.commit({"pyproject.toml": '[project]\nname = "demo"\n', "demo/__init__.py": ""}, "initial")
        r = self.drive(repo=repo)
        self.assertEqual(r.rc, 1)
        self.assertIn("uv.lock", r.out)

    def test_no_engine_socket_is_refused_and_the_refusal_names_engine(self):
        r = self.drive(repo=_go_repo(self), real_preflight=True)
        self.assertEqual(r.rc, 1, r.out)
        self.assertIn("engine socket", r.out)
        self.assertIn("--engine", r.out)
        self.assertEqual(len(r.out.splitlines()), 1)
        self.assertEqual(r.host.baseline_envs, [], "nothing was measured without the engine")

    def test_a_toolchain_image_that_does_not_build_is_refused(self):
        r = self.drive(baseline=_done(125, "", "toolchain: the image build on docker.io/library/golang:1.24 failed\n"))
        self.assertEqual(r.rc, 1)
        self.assertNotIn("no mutation baseline", r.out)
        self.assertEqual(len(r.out.splitlines()), 1)


# --- docs/adr/0143 §2: the default baseline stops after 900 s ---------------


def _limit_seen_by(cmd):
    """CMD, run by a shell with a `timeout` of this test's own first on PATH
    that records its argument vector (one word a line) instead of running
    anything: the words, or None when CMD never called `timeout`."""
    tmp = tempfile.mkdtemp()
    try:
        os.makedirs(os.path.join(tmp, "bin"))
        fake = os.path.join(tmp, "bin", "timeout")
        with open(fake, "w", encoding="utf-8") as fh:
            fh.write(f'#!/bin/sh\nfor a do printf "%s\\n" "$a"; done > {tmp}/words\nexit 124\n')
        os.chmod(fake, 0o755)
        subprocess.run(["sh", "-c", cmd], cwd=tmp, env={"PATH": os.path.join(tmp, "bin") + os.pathsep + os.environ["PATH"]},
                       capture_output=True, text=True, check=False)
        try:
            with open(os.path.join(tmp, "words"), encoding="utf-8") as fh:
                return fh.read().split("\n")[:-1]
        except FileNotFoundError:
            return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


class DefaultBaselineHasATimeLimitTest(InitWithoutABaselineBase):
    """docs/adr/0143 §2: init runs MUTATION_CMD under `timeout`, inside the
    toolchain, so nothing is left running; the default stops after 900 s (the
    owner's decision of 2026-12-11), and `--baseline-mode full`, given
    explicitly, has no limit. The command the contract keeps is never the
    wrapped one."""

    def measured_cmd(self, argv=()):
        r = self.drive(argv, baseline=_scored(0.5))
        self.assertEqual(r.rc, 0, r.out)
        self.assertEqual(len(r.host.baseline_envs), 1)
        values, _ = parse(r.workload_env)
        return r.host.baseline_envs[0]["MUTATION_CMD"], values["MUTATION_CMD"]

    def test_the_default_wraps_the_command_in_a_timeout_of_900(self):
        run, contract = self.measured_cmd()
        words = _limit_seen_by(run)
        self.assertIsNotNone(words, f"the command run for the baseline never calls timeout: {run!r}")
        durations = [i for i, w in enumerate(words) if re.fullmatch(r"900s?", w)]
        self.assertTrue(durations, f"timeout was not given 900 s: {words}")
        rest = words[durations[0] + 1:]
        self.assertTrue(
            rest == shlex.split(contract) or (rest[-2:-1] == ["-c"] and rest[-1] == contract),
            f"timeout does not wrap the contract's MUTATION_CMD {contract!r}: {rest}",
        )

    def test_an_explicit_baseline_mode_full_has_no_limit(self):
        run, _ = self.measured_cmd(["--baseline-mode", "full"])
        self.assertIsNone(_limit_seen_by(run), f"timeout is called by {run!r}")

    def test_the_contract_never_keeps_the_wrapped_command(self):
        for argv in ((), ("--baseline-mode", "full")):
            with self.subTest(argv=argv):
                _, contract = self.measured_cmd(argv)
                self.assertNotIn("timeout", contract)

    def test_the_toolchain_is_the_one_the_contract_names(self):
        r = self.drive(baseline=_scored(0.5))
        self.assertEqual(r.host.baseline_envs[0]["TOOLCHAIN_IMAGE"], "workbench")

    def test_a_run_that_ends_at_the_limit_leaves_the_key_empty_and_names_the_ways_on(self):
        r = self.drive(baseline=_done(124))
        values, blocks = parse(r.workload_env)
        self.assertEqual(r.rc, 0, r.out)
        self.assertEqual(values["MUTATION_BASELINE"], "")
        text = "\n".join(blocks["MUTATION_BASELINE"])
        self.assertIn("--baseline-mode incremental", text)
        self.assertIn("--baseline-mode full", text)


if __name__ == "__main__":
    unittest.main()


class AContractTheRepositoryIgnoresTest(InitWithoutABaselineBase):
    """docs/adr/0143 §3: when the repository's .gitignore covers the
    contract directory (go-httpbin's ".*"), init's line says to commit it
    with `git add -f .lights-out`; otherwise it does not."""

    def test_an_ignored_contract_is_committed_with_add_f(self):
        repo = _python_repo(self)
        with open(os.path.join(repo.dir, ".gitignore"), "w", encoding="utf-8") as fh:
            fh.write(".*\n")
        r = self.drive(repo=repo)
        self.assertEqual(r.rc, 0, r.out)
        self.assertIn("git add -f .lights-out", r.out)

    def test_a_contract_git_would_track_gets_no_add_f(self):
        r = self.drive()
        self.assertEqual(r.rc, 0, r.out)
        self.assertNotIn("add -f", r.out)
