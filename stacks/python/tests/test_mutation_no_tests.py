"""The python runner on a suite that runs no test (docs/adr/0150 §1, §2).

Written from the ADR: when the clean run without the coverage hook exits 5,
the code of unittest and pytest for "no test ran", the runner exits 1 before
any mutant and its last stdout line says so; the hook run's status alone
decides nothing. Runs the real runner, cosmic-ray included, on packages made
here.
"""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

RUNNER = Path(__file__).resolve().parents[1] / "runners" / "mutation.sh"
SUITE = "python3 -m unittest discover -s tests -t ."
NO_TESTS = {"error": "no-tests", "reason": "the test command exited 5, no test ran"}

CALC = "def add(a, b):\n    return a + b\n"

TEMPLATE = """\
import os
import unittest

from pkg.calc import add


class T(unittest.TestCase):
    def test_add(self):
        self.assertEqual(add(2, 3), {expected})
"""

PASSING = TEMPLATE.format(expected=5)
FAILING = TEMPLATE.format(expected=6)

# The coverage hook puts its own directory, `hook`, first on PYTHONPATH
# (docs/adr/0076 §1). These two suites differ under it.
UNDER_HOOK = """

def under_hook():
    return any(e.endswith("hook") for e in os.environ.get("PYTHONPATH", "").split(os.pathsep))
"""

EMPTY_UNDER_THE_HOOK_ONLY = PASSING + UNDER_HOOK + """

def load_tests(loader, tests, pattern):
    return unittest.TestSuite() if under_hook() else tests
"""

RED_UNDER_THE_HOOK_EMPTY_WITHOUT = PASSING + UNDER_HOOK + """

def load_tests(loader, tests, pattern):
    if under_hook():
        raise SystemExit(1)
    return unittest.TestSuite()
"""


def package(test, tests=None):
    """A repository with pkg/calc.py and, when TESTS is given, a test file."""
    tmp = tempfile.TemporaryDirectory(prefix="mutation-no-tests-")
    test.addClassCleanup(tmp.cleanup)
    root = Path(tmp.name)
    (root / "pkg").mkdir()
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "calc.py").write_text(CALC)
    (root / "tests").mkdir()
    (root / "tests" / "__init__.py").write_text("")
    if tests is not None:
        (root / "tests" / "test_calc.py").write_text(tests)
    return root


def run(cwd, select=None):
    env = dict(os.environ, MUTATION_SHARDS="1")
    for name in ("MUTATION_LINES", "MUTATION_SELECT", "MUTATION_SAMPLE", "PYTHONPATH"):
        env.pop(name, None)
    if select is not None:
        env["MUTATION_SELECT"] = select
    return subprocess.run(
        ["sh", str(RUNNER), "pkg", SUITE],
        cwd=cwd, env=env, capture_output=True, text=True, timeout=900,
    )


def last_line(result):
    lines = result.stdout.splitlines()
    return lines[-1] if lines else ""


class SuiteWithNoTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = package(cls)
        cls.results = {"selection on": run(root), "selection off": run(root, select="off")}

    def test_it_exits_1_and_the_last_line_says_no_test_ran(self):
        for label, result in self.results.items():
            with self.subTest(label):
                self.assertEqual(result.returncode, 1, result.stderr[-2000:])
                self.assertTrue(result.stdout.strip(), result.stderr[-2000:])
                self.assertEqual(json.loads(last_line(result)), NO_TESTS)

    def test_no_mutant_ran_and_there_is_no_score(self):
        for label, result in self.results.items():
            with self.subTest(label):
                self.assertNotIn("SURVIVOR ", result.stderr)
                self.assertNotIn('"score"', result.stdout)


class SuiteWithAPassingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = run(package(cls, PASSING))

    def test_it_scores_as_before_with_no_error_line(self):
        self.assertEqual(self.result.returncode, 0, self.result.stderr[-2000:])
        self.assertGreater(json.loads(last_line(self.result))["total"], 0)
        self.assertNotIn('"error"', self.result.stdout)


class SuiteWithAFailingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = run(package(cls, FAILING))

    def test_it_is_still_a_suite_that_does_not_pass(self):
        self.assertEqual(self.result.returncode, 1, self.result.stderr[-2000:])
        self.assertIn("does not pass", self.result.stderr)
        self.assertEqual(self.result.stdout.strip(), "")


class TheHookRunDecidesNothing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.empty_under_hook = run(package(cls, EMPTY_UNDER_THE_HOOK_ONLY))
        cls.empty_without = run(package(cls, RED_UNDER_THE_HOOK_EMPTY_WITHOUT))

    def test_exit_5_under_the_hook_alone_is_not_no_tests(self):
        result = self.empty_under_hook
        self.assertEqual(result.returncode, 1, result.stderr[-2000:])
        self.assertIn("passes without the coverage hook and fails with it", result.stderr)
        self.assertEqual(result.stdout.strip(), "")

    def test_exit_5_without_the_hook_is_no_tests_whatever_the_hook_run_gave(self):
        result = self.empty_without
        self.assertEqual(result.returncode, 1, result.stderr[-2000:])
        self.assertTrue(result.stdout.strip(), result.stderr[-2000:])
        self.assertEqual(json.loads(last_line(result)), NO_TESTS)


if __name__ == "__main__":
    unittest.main()
