"""Tests for docs/adr/0154, a first test suite proposed as a ticket, written
from the ADR, never from the implementation.

§1, §2: on `no-tests` init writes one ticket into the contract's tickets
directory, the spec gate's shape, `- Status: proposed`, a `## First suite`
section; its perimeter is the test files plus the test command's files,
never a lockfile and never the contract; a second proposal names the first.
§3: test-proof says GO, nothing ran, for a first suite on a base whose
committed contract records a suite that runs no test, when only tests and
the named test command files changed; the normal rule everywhere else.
§4: the base check does not judge such a base for such a ticket, and only
for it. §5: the merge step merges a first suite only once the code host
says the person merged it. §6: at L0 an attached repository's own
recording is replayed, and the run says where it came from.
"""

import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest

from core import crew_cmd, first_suite, spec
from core.gates import NoGo, testproof
from core.tests.gitrepo import ENV, Repo

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PY_PATHS = "test_*.py:*/test_*.py:*_test.py:conftest.py:*/conftest.py"
JS_PATHS = "*.test.js:*/*.test.js:test/*:*/test/*"
NO_TEST = "the test command exited 5, no test ran"
PLACEHOLDER = "package.json's scripts.test is npm's placeholder"
# A repository's contract directory, under a name of the test's own: the
# module only ever receives the paths (WORKLOAD_CONTRACT, init's
# committed tickets), and core/ does not spell the real one (ci/app-free.sh).
CONTRACT = "contract"


def workload_env(baseline="", provenance=None):
    """A contract's workload.env as init leaves it (docs/adr/0150 §1)."""
    provenance = provenance or (
        "measurement: not measured: ./go init on 2026-12-30 at abc1234, in workbench, 3s: "
        f"the suite runs no test: {NO_TEST}. The mutation gate refuses every change under "
        "WORKLOAD_MUTATION_SCOPE until one is measured (docs/adr/0143 §1); ./go init or "
        "./go mutation-baseline measures it."
    )
    return (
        "# Provenance, inferred: uv.lock at the root\nWORKLOAD_LOCKFILES=uv.lock\n\n"
        f"# Provenance, {provenance}\nMUTATION_BASELINE={baseline}\n\n"
        "# Provenance, inferred: the package\nWORKLOAD_MUTATION_SCOPE=pkg/\n"
    )


def perimeter(text):
    return [ln[2:].strip().strip("`") for ln in spec.section(text, "## Perimeter") if ln.startswith("- ")]


class ProposalTest(unittest.TestCase):
    """§1, §2."""

    def setUp(self):
        self.repo = Repo(self)
        self.head = self.repo.commit({"pkg/__init__.py": "", "pyproject.toml": "[project]\nname='pkg'\n",
                                      "uv.lock": "version = 1\n"})
        self.contract = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.contract, True)

    def propose(self, stack="python", paths=PY_PATHS, evidence=NO_TEST, contract=None):
        return first_suite.propose(self.repo.dir, contract or self.contract, stack, evidence, "pkg/",
                                   "uv run --locked python3 -m unittest discover -q", paths, "2026-12-30",
                                   committed_tickets=os.path.join(self.repo.dir, CONTRACT, "tickets"))

    def read(self, path):
        with open(path, encoding="utf-8") as fh:
            return fh.read()

    def test_a_fresh_contract_gets_ticket_0001_in_its_tickets_directory(self):
        tid, path, created = self.propose()
        self.assertEqual((tid, created), ("0001", True))
        self.assertEqual(path, os.path.join(self.contract, "tickets", "0001.md"))
        self.assertTrue(os.path.isfile(path))

    def test_the_ticket_passes_the_spec_gate_and_waits_as_proposed(self):
        _, path, _ = self.propose()
        text = self.read(path)
        self.assertIsNone(spec.check(text, "0001"))
        self.assertTrue(text.startswith("# 0001 — "), text.splitlines()[0])
        self.assertEqual(spec.header(text).get("Status"), ["proposed"])
        for heading in ("## Problem", "## Acceptance criteria", "## Perimeter", "## First suite",
                        "## Notes for the implementer"):
            self.assertIsNotNone(spec.section(text, heading), heading)

    def test_the_first_suite_section_records_base_evidence_and_the_test_command(self):
        _, path, _ = self.propose()
        text = self.read(path)
        self.assertTrue(first_suite.marked(text))
        section = "\n".join(spec.section(text, "## First suite"))
        self.assertIn(self.head, section, "the base, as a full sha")
        self.assertIn(NO_TEST, section)
        self.assertIn("uv run --locked python3 -m unittest discover -q", section)
        self.assertIn(NO_TEST, "\n".join(spec.section(text, "## Problem")))
        self.assertIn("pkg/", "\n".join(spec.section(text, "## Problem")), "the scope the gate refuses")

    def test_the_perimeter_is_the_test_paths_when_the_command_needs_no_file(self):
        for stack in ("python", "go", "rust"):
            with self.subTest(stack):
                contract = tempfile.mkdtemp()
                self.addCleanup(shutil.rmtree, contract, True)
                _, path, _ = self.propose(stack=stack, contract=contract)
                text = self.read(path)
                self.assertEqual(perimeter(text), PY_PATHS.split(":"))
                self.assertEqual(first_suite.command_files(text), [])

    def test_the_perimeter_adds_the_test_commands_file_where_the_stack_has_one(self):
        cases = {
            "javascript": ({"package.json": "{}\n"}, ["package.json"]),
            "typescript": ({"package.json": "{}\n", "tsconfig.json": "{}\n"}, ["package.json"]),
            "java": ({"pom.xml": "<project/>\n"}, ["pom.xml"]),
            "kotlin": ({"build.gradle.kts": "\n"}, ["build.gradle.kts"]),
        }
        for stack, (files, named) in cases.items():
            with self.subTest(stack):
                self.repo.commit(files)
                contract = tempfile.mkdtemp()
                self.addCleanup(shutil.rmtree, contract, True)
                _, path, _ = self.propose(stack=stack, paths=JS_PATHS, contract=contract)
                text = self.read(path)
                self.assertEqual(perimeter(text), JS_PATHS.split(":") + named)
                self.assertEqual(first_suite.command_files(text), named)
                for f in files:
                    self.repo.git("rm", "-q", f)

    def test_the_perimeter_never_holds_a_lockfile_or_the_contract(self):
        self.repo.commit({"package.json": "{}\n", "package-lock.json": "{}\n"})
        _, path, _ = self.propose(stack="javascript", paths=JS_PATHS)
        for glob in perimeter(self.read(path)):
            self.assertNotIn("lock", glob)
            self.assertFalse(glob.startswith(CONTRACT), glob)
            self.assertNotIn("workload.env", glob)

    def test_the_id_is_the_next_free_one_in_the_contract_and_in_the_committed_tickets(self):
        os.makedirs(os.path.join(self.contract, "tickets"))
        for name in ("0001.md", "0002.intake.md"):
            with open(os.path.join(self.contract, "tickets", name), "w") as fh:
                fh.write("# x\n")
        self.assertEqual(self.propose()[0], "0003")
        contract = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, contract, True)
        self.repo.commit({f"{CONTRACT}/tickets/0007.md": "# 0007 — another\n"})
        self.assertEqual(self.propose(contract=contract)[0], "0008")

    def test_a_second_proposal_names_the_first_and_writes_nothing(self):
        tid, path, _ = self.propose()
        before = self.read(path)
        again = self.propose(evidence="something else")
        self.assertEqual(again, (tid, path, False))
        self.assertEqual(self.read(path), before)
        self.assertEqual(sorted(os.listdir(os.path.join(self.contract, "tickets"))), ["0001.md"])

    def test_a_first_suite_already_committed_in_the_repository_is_named(self):
        _, path, _ = self.propose()
        self.repo.commit({f"{CONTRACT}/tickets/0004.md": self.read(path).replace("# 0001", "# 0004", 1)})
        contract = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, contract, True)
        tid, named, created = self.propose(contract=contract)
        self.assertEqual((tid, created), ("0004", False))
        self.assertEqual(named, os.path.join(self.repo.dir, CONTRACT, "tickets", "0004.md"))
        self.assertFalse(os.path.exists(os.path.join(contract, "tickets")))


class BaseEvidenceTest(unittest.TestCase):
    """§3 and §4's first two conditions."""

    TICKET = "# 0001 — t\n\n## First suite\n\n- Evidence: x\n- Test command files: `package.json`\n"

    def test_a_marked_ticket_on_a_base_that_runs_no_test_gives_the_evidence(self):
        self.assertEqual(first_suite.exempt(self.TICKET, workload_env()), NO_TEST)

    def test_the_evidence_of_a_placeholder_keeps_its_dots(self):
        env = workload_env().replace(NO_TEST, PLACEHOLDER)
        self.assertEqual(first_suite.exempt(self.TICKET, env), PLACEHOLDER)

    def test_no_exemption_without_the_marker(self):
        self.assertIsNone(first_suite.exempt("# 0001 — t\n\n## Perimeter\n\n- `x`\n", workload_env()))
        self.assertIsNone(first_suite.exempt("", workload_env()))

    def test_no_exemption_on_a_base_with_a_baseline(self):
        self.assertIsNone(first_suite.exempt(self.TICKET, workload_env(baseline="0.42")))

    def test_no_exemption_for_another_reason_there_is_no_baseline(self):
        others = (
            "measurement: not measured: ./go init on 2026-12-30 at abc, in workbench, 9s: a score of 0.05 "
            "(1/20 mutants killed) is not above MUTATION_MARGIN 0.1, so a gate on it could refuse nothing. "
            "The mutation gate refuses every change under WORKLOAD_MUTATION_SCOPE until one is measured",
            "measurement: not measured: ./go init on 2026-12-30 at abc, in workbench, 9s: the mutation run "
            "failed: the suite does not pass, runs no test, or the tool failed (see stderr). The mutation gate "
            "refuses every change under WORKLOAD_MUTATION_SCOPE until one is measured",
            "measurement: not yet measured; ./go init measures it (docs/adr/0042 §6)",
        )
        for provenance in others:
            with self.subTest(provenance[:60]):
                self.assertIsNone(first_suite.exempt(self.TICKET, workload_env(provenance=provenance)))

    def test_no_exemption_without_a_committed_contract(self):
        self.assertIsNone(first_suite.exempt(self.TICKET, None))

    def test_the_command_files_are_the_ones_the_ticket_names(self):
        self.assertEqual(first_suite.command_files(self.TICKET), ["package.json"])
        self.assertEqual(first_suite.command_files("## First suite\n\n- Test command files: none\n"), [])


class CliTest(unittest.TestCase):
    """The two verbs the shell steps call (§4, §5); the steps themselves are
    BaseCheckTest's and PersonsMergeTest's."""

    def cli(self, *args, **env):
        got = subprocess.run(["python3", os.path.join(ROOT, "core", "first_suite.py"), *args], cwd=ROOT,
                             env=dict(os.environ, **env), capture_output=True, text=True, check=False)
        return got.returncode, got.stdout, got.stderr

    def test_anything_else_is_a_usage_error(self):
        for args in ((), ("marked", "x"), ("base-check", "0001"), ("merge-check", "0001", "7")):
            with self.subTest(args):
                rc, out, err = self.cli(*args)
                self.assertEqual((rc, out), (2, ""))
                self.assertIn("usage:", err)

    def test_a_ticket_the_tracker_does_not_give_is_no_first_suite(self):
        self.assertEqual(self.cli("base-check", "0001", "abc", TRACKER="")[0], 1)
        self.assertEqual(self.cli("merge-check", "0001", "7", "h1", TRACKER="")[:2], (0, ""))


class TestProofFirstSuiteTest(unittest.TestCase):
    """§3: GO, nothing ran, naming the first suite; the normal rule otherwise."""

    def setUp(self):
        self.repo = Repo(self)
        self.base = self.repo.commit({
            f"{CONTRACT}/workload.env": workload_env().replace(NO_TEST, PLACEHOLDER),
            "package.json": '{"scripts": {"test": "echo \\"Error: no test specified\\" && exit 1"}}\n',
            "src/index.js": "module.exports = 1;\n",
        })
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.env = {"WORKLOAD": self.repo.dir, "WORKLOAD_CONTRACT": os.path.join(self.repo.dir, CONTRACT),
                    "WORKLOAD_TEST_PATHS": JS_PATHS, "TEST_CMD": "npm test", "WORKLOAD_ATTACHED": "1"}
        self.ran, self.checked = [], []

    def ticket(self, text=None):
        path = os.path.join(self.tmp, "ticket.md")
        with open(path, "w") as fh:
            fh.write(text if text is not None else
                     "# 0001 — A first test suite\n\n## Perimeter\n\n- `test/*`\n- `package.json`\n\n"
                     "## First suite\n\n- Evidence: x\n- Test command files: `package.json`\n")
        return path

    def gate(self, head, base=None, **env):
        def run(cmd, cwd, child):
            self.ran.append(cmd)
            return 1

        def check():
            self.checked.append(1)
            return True, "workbench"
        try:
            return "GO", testproof.judge([base or self.base, head], env=dict(self.env, **env), check=check, run=run)
        except NoGo as no:
            return "NO-GO", no.reason

    def suite(self):
        return self.repo.commit({"test/index.test.js": "require('node:test');\n",
                                 "package.json": '{"scripts": {"test": "node --test"}}\n'})

    def test_a_first_suite_on_a_base_that_runs_no_test_is_go_and_runs_nothing(self):
        got = self.gate(self.suite(), GATES_TICKET=self.ticket())
        self.assertEqual(got, ("GO", f"nothing ran: a first suite, whose subject is the base itself ({PLACEHOLDER}; "
                                     "docs/adr/0154 §3)"))
        self.assertEqual((self.ran, self.checked), ([], []))

    def test_only_test_files_changed_names_the_first_suite_too(self):
        head = self.repo.commit({"test/index.test.js": "require('node:test');\n"})
        self.assertIn("a first suite, whose subject is the base itself", self.gate(head, GATES_TICKET=self.ticket())[1])

    def test_without_the_ticket_the_normal_rule_runs_the_tests_on_the_base(self):
        for env in ({}, {"GATES_TICKET": ""}, {"GATES_TICKET": os.path.join(self.tmp, "absent.md")},
                    {"GATES_TICKET": self.ticket("# 0001 — t\n\n## Perimeter\n\n- `test/*`\n")}):
            with self.subTest(env):
                self.ran.clear()
                got = self.gate(self.suite(), **env)
                # The normal rule's line, as ADR 0152 §1 counts the changed test files.
                self.assertEqual(got, ("GO", f"in workbench, the changed tests (1 file) fail on the base {self.base[:7]}"))
                self.assertEqual(self.ran, ["npm test"])

    def test_a_base_with_a_baseline_takes_the_normal_rule(self):
        base = self.repo.commit({f"{CONTRACT}/workload.env": workload_env(baseline="0.5")})
        got = self.gate(self.suite(), base=base, GATES_TICKET=self.ticket())
        self.assertNotIn("first suite", got[1])
        self.assertEqual(self.ran, ["npm test"])

    def test_a_file_that_is_neither_a_test_nor_a_named_command_file_takes_the_normal_rule(self):
        head = self.repo.commit({"test/index.test.js": "require('node:test');\n", "src/index.js": "module.exports = 2;\n"})
        got = self.gate(head, GATES_TICKET=self.ticket())
        self.assertNotIn("first suite", got[1])
        self.assertEqual(self.ran, ["npm test"])

    def test_a_command_file_the_ticket_does_not_name_takes_the_normal_rule(self):
        ticket = self.ticket("# 0001 — t\n\n## First suite\n\n- Evidence: x\n- Test command files: none\n")
        got = self.gate(self.suite(), GATES_TICKET=ticket)
        self.assertNotIn("first suite", got[1])


def _script(path, body):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        fh.write("#!/bin/sh\n" + body)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)


class ShellRoot:
    """A scratch root the shell steps run from: core/ is this checkout's,
    file by file, adapters/ are stubs that log their calls."""

    def __init__(self, test, stub_core=()):
        self.dir = tempfile.mkdtemp()
        test.addCleanup(shutil.rmtree, self.dir, True)
        os.makedirs(os.path.join(self.dir, "core"))
        for name in os.listdir(os.path.join(ROOT, "core")):
            if name not in stub_core:
                os.symlink(os.path.join(ROOT, "core", name), os.path.join(self.dir, "core", name))
        self.log = os.path.join(self.dir, "calls.log")
        self.bin = os.path.join(self.dir, "bin")

    def stub(self, rel, body):
        _script(os.path.join(self.dir, rel), f'printf "%s\\n" "{rel} $*" >> "{self.log}"\n' + body)

    def calls(self):
        try:
            with open(self.log) as fh:
                return fh.read()
        except FileNotFoundError:
            return ""

    def run(self, script, env):
        full = dict(ENV, PATH=f"{self.bin}:{os.environ['PATH']}", **env)
        got = subprocess.run(["sh", script], cwd=self.dir, env=full, capture_output=True, text=True, check=False)
        return got.returncode, got.stdout, got.stderr


class BaseCheckTest(unittest.TestCase):
    """§4: core/base-gates.sh does not judge a base that runs no test for a
    first suite, caches nothing, and judges every other case as before."""

    def setUp(self):
        self.repo = Repo(self)
        self.root = ShellRoot(self)
        self.root.stub("adapters/stub-host/clone-url.sh", f'printf "%s\\n" "{self.repo.dir}"\n')
        self.root.stub("adapters/stub-state/get.sh", "exit 1\n")
        self.root.stub("adapters/stub-state/put.sh", "cat >/dev/null\n")
        self.root.stub("bin/make", 'mkdir -p "$(printf "%s\\n" "$@" | sed -n "s/^GATES_OUT=//p")"\n'
                                   'echo "NO-GO: test — the test command failed (exit 5)"; exit 1\n')
        self.ticket = os.path.join(self.root.dir, "ticket.md")
        self.root.stub("adapters/stub-tracker/get.sh", f'cat "{self.ticket}"\n')

    def check(self, ticket_text, env_text):
        with open(self.ticket, "w") as fh:
            fh.write(ticket_text)
        sha = self.repo.commit({f"{CONTRACT}/workload.env": env_text, "pkg/__init__.py": ""})
        rc, _, err = self.root.run("core/base-gates.sh", {
            "CODE_HOST": "stub-host", "STATE_STORE": "stub-state", "TRACKER": "stub-tracker", "TICKET": "0001",
            "WORKLOAD": self.repo.dir, "WORKLOAD_CONTRACT": os.path.join(self.repo.dir, CONTRACT)})
        return rc, err, sha

    def test_a_first_suite_on_a_base_that_runs_no_test_is_not_judged(self):
        rc, err, sha = self.check(BaseEvidenceTest.TICKET, workload_env())
        self.assertEqual(rc, 0, err)
        self.assertIn(f"[assign] base {sha}: not judged: ticket 0001 is a first suite, and its base runs no test "
                      f"({NO_TEST}; docs/adr/0154 §4)", err)
        self.assertNotIn("bin/make", self.root.calls())
        self.assertNotIn("put.sh", self.root.calls(), "nothing cached")

    def test_any_other_ticket_on_that_base_waits(self):
        rc, err, _ = self.check("# 0001 — t\n\n## Perimeter\n\n- `x`\n", workload_env())
        self.assertEqual(rc, 1, err)
        self.assertIn("is red at", err)
        self.assertIn("bin/make", self.root.calls())

    def test_a_first_suite_on_a_base_with_a_baseline_is_judged(self):
        rc, err, _ = self.check(BaseEvidenceTest.TICKET, workload_env(baseline="0.5"))
        self.assertEqual(rc, 1, err)
        self.assertIn("is red at", err)


class PersonsMergeTest(unittest.TestCase):
    """§5: core/steps/merge.sh on a first suite merges nothing until the code
    host reports the PR merged; then it goes on as for any ticket."""

    def setUp(self):
        self.root = ShellRoot(self, stub_core=("mainline.py",))
        os.makedirs(os.path.join(self.root.dir, "core"), exist_ok=True)
        with open(os.path.join(self.root.dir, "core", "mainline.py"), "w") as fh:
            fh.write("import sys\nopen(sys.argv[0] + '.ran', 'w').close()\n")
        self.ticket = os.path.join(self.root.dir, "ticket.md")
        self.root.stub("adapters/stub-tracker/get.sh", f'cat "{self.ticket}"\n')
        self.root.stub("adapters/stub-host/merge.sh", 'echo "m1 h1"\n')
        self.doc = os.path.join(self.root.dir, "doc.json")
        with open(self.doc, "w") as fh:
            json.dump({"ci": {"head_sha": "h1"}}, fh)
        self.why = os.path.join(self.root.dir, "why")

    def merge(self, ticket_text, merged):
        with open(self.ticket, "w") as fh:
            fh.write(ticket_text)
        self.root.stub("adapters/stub-host/pr.sh", f"echo '{{\"number\": 7, \"merged\": {merged}}}'\n")
        return self.root.run("core/steps/merge.sh", {
            "TICKET": "0001", "PR_NUMBER": "7", "DOC_FILE": self.doc, "CODE_HOST": "stub-host",
            "TRACKER": "stub-tracker", "STEP_WHY": self.why, "MAP_FILE": ""})

    def test_an_open_first_suite_is_left_to_the_person(self):
        rc, out, err = self.merge(BaseEvidenceTest.TICKET, "false")
        self.assertEqual((rc, out), (1, ""), err)
        line = ("ticket 0001 is a first suite: the merge is yours (docs/adr/0154 §5); review PR #7, merge it at h1, "
                "then ./go resume TICKET=0001")
        self.assertIn(f"step-merge: {line}", err)
        with open(self.why) as fh:
            self.assertEqual(fh.read().strip(), line)
        self.assertNotIn("merge.sh", self.root.calls())
        self.assertFalse(os.path.exists(os.path.join(self.root.dir, "core", "mainline.py.ran")))

    def test_once_the_person_merged_it_the_step_goes_on(self):
        rc, out, err = self.merge(BaseEvidenceTest.TICKET, "true")
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["state"], "merged")
        self.assertIn("adapters/stub-host/merge.sh 7 h1", self.root.calls())

    def test_any_other_ticket_is_merged_by_the_step_without_asking_the_host(self):
        rc, out, err = self.merge("# 0001 — t\n\n## Perimeter\n\n- `x`\n", "false")
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["state"], "merged")
        self.assertNotIn("pr.sh", self.root.calls())


class OwnRecordingTest(unittest.TestCase):
    """§6: the crew replays an attached repository's own recording, and the
    replay's run names it."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.contract = os.path.join(self.tmp, "repo", CONTRACT)

    def test_an_attached_repository_with_a_recording_of_the_ticket_has_one(self):
        os.makedirs(os.path.join(self.contract, "fixtures", "0001", "dev-worker"))
        env = {"WORKLOAD_ATTACHED": "1", "WORKLOAD_CONTRACT": self.contract}
        got = crew_cmd.own_recordings(env, "0001", "dev-worker")
        self.assertEqual(str(got), os.path.join(self.contract, "fixtures"))

    def test_no_recording_of_this_ticket_or_role_is_none(self):
        os.makedirs(os.path.join(self.contract, "fixtures", "0001", "dev-worker"))
        env = {"WORKLOAD_ATTACHED": "1", "WORKLOAD_CONTRACT": self.contract}
        self.assertIsNone(crew_cmd.own_recordings(env, "0002", "dev-worker"))
        self.assertIsNone(crew_cmd.own_recordings(env, "0001", "test-reviewer"))

    def test_a_bundled_workload_never_uses_one(self):
        os.makedirs(os.path.join(self.contract, "fixtures", "0001", "dev-worker"))
        self.assertIsNone(crew_cmd.own_recordings({"WORKLOAD_CONTRACT": self.contract}, "0001", "dev-worker"))
        self.assertIsNone(crew_cmd.own_recordings({"WORKLOAD_ATTACHED": "1"}, "0001", "dev-worker"))

    def test_the_replay_applies_the_recording_and_names_where_it_came_from(self):
        ws = Repo(self)
        base = ws.commit({"pkg/__init__.py": ""})
        ws.commit({"test_pkg.py": "import unittest\n"}, "A first suite")
        patch = ws.git("format-patch", "-1", "--stdout")
        ws.git("reset", "-q", "--hard", base)
        fixture = os.path.join(self.contract, "fixtures", "0001", "dev-worker")
        os.makedirs(fixture)
        files = {"patch": patch + "\n", "pr.json": json.dumps({"title": "A first suite", "body": "b"}),
                 "run.json": json.dumps({"hand_written": True, "model": None})}
        for name, text in files.items():
            with open(os.path.join(fixture, name), "w") as fh:
                fh.write(text)
        out = os.path.join(self.tmp, "out")
        env = dict(ENV, TICKET="0001", ROLE="dev-worker", ATTEMPT="1", WORKSPACE=ws.dir, OUT=out,
                   REPLAY_FIXTURES=os.path.join(self.contract, "fixtures"), REPLAY_SOURCE=f"{CONTRACT}/fixtures")
        got = subprocess.run(["sh", os.path.join(ROOT, "adapters", "replay", "run.sh")], env=env,
                             capture_output=True, text=True, check=False)
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertTrue(os.path.isfile(os.path.join(ws.dir, "test_pkg.py")))
        with open(os.path.join(out, "run.json")) as fh:
            run = json.load(fh)
        self.assertEqual(run["source"], f"{CONTRACT}/fixtures/0001/dev-worker")
        self.assertIs(run["recorded"]["hand_written"], True)
        self.assertIsNone(run["model"])

    def test_without_one_the_replay_reads_this_checkouts_fixtures(self):
        ws = Repo(self)
        ws.commit({"a": ""})
        env = dict(ENV, TICKET="9999", ROLE="dev-worker", ATTEMPT="1", WORKSPACE=ws.dir,
                   OUT=os.path.join(self.tmp, "out"))
        env.pop("REPLAY_FIXTURES", None)
        got = subprocess.run(["sh", os.path.join(ROOT, "adapters", "replay", "run.sh")], env=env,
                             capture_output=True, text=True, check=False)
        self.assertEqual(got.returncode, 1)
        self.assertIn("no recorded fixture at fixtures/9999/dev-worker", got.stderr)


if __name__ == "__main__":
    unittest.main()
