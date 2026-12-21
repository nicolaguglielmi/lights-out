"""The python runner's own-code rule and sample (docs/adr/0147 §1, §2).

Written from the ADR, run through the real runner with cosmic-ray on a
package made here:

- §1: a whole-scope run (MUTATION_LINES unset or `all`) adds to cosmic-ray's
  excluded modules the `[run] omit` patterns of the repository's own
  coverage.py configuration (.coveragerc, setup.cfg `[coverage:run]`,
  tox.ini `[coverage:run]`, pyproject.toml `[tool.coverage.run]`, the first
  of them that has the section, in that order), a leading `*/` read as
  `**/` and a trailing `/*` as `/**`; a run over changed lines never leaves
  anything out.
- §2: MUTATION_SAMPLE=<n> with MUTATION_SEED=<seed> scores a uniform sample
  of n of the pending mutants, the same for the same seed, and the JSON
  line then carries `population`; with a population of at most n every
  mutant runs and the line has no `population`. A sample that is not a
  positive integer, or one without a seed, is refused before any tool runs.
  Shards do not change a sample's answer.
"""

import json
import os
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

RUNNER = Path(__file__).resolve().parents[1] / "runners" / "mutation.sh"
CMD = "python3 -m unittest discover -s tests -t ."

CALC = """\
def add(a, b):
    return a + b


def sub(a, b):
    return a - b


def is_positive(x):
    return x > 0


def is_small(x):
    return x < 10


def both(a, b):
    return a and b


def either(a, b):
    return a or b


def scale(a, b):
    return a * b // 2


def clamp(x, low, high):
    if x < low:
        return low
    if x > high:
        return high
    return x
"""

# The own-code tests need few mutants: add's, and the vendored module's.
SMALL_CALC = """\
def add(a, b):
    return a + b
"""

VENDORED = """\
def third_party(a, b):
    if a > b:
        return a - b
    return a + b
"""

# Exercises add and the vendored module, kills nothing else.
SOME_TESTS = """\
import unittest

from pkg.calc import add
from pkg.vendored.lib import third_party


class T(unittest.TestCase):
    def test_add(self):
        self.assertEqual(add(2, 3), 5)

    def test_runs_the_vendored_code(self):
        third_party(1, 2)
"""

# Runs SMALL_CALC and the vendored module, asserts nothing: both survive
# unless left out.
SMALL_NO_KILL = """\
import unittest

from pkg.calc import add
from pkg.vendored.lib import third_party


class T(unittest.TestCase):
    def test_runs_everything(self):
        add(1, 2)
        third_party(1, 2)
"""

# Runs every function, asserts nothing: every mutant that applies survives.
NO_KILL_TESTS = """\
import unittest

from pkg import calc
from pkg.vendored.lib import third_party


class T(unittest.TestCase):
    def test_runs_everything(self):
        calc.add(1, 2); calc.sub(1, 2); calc.is_positive(1); calc.is_small(1)
        calc.both(1, 0); calc.either(0, 1); calc.scale(2, 3); calc.clamp(5, 0, 9)
        third_party(1, 2)
"""


def make_repo(root: Path, tests: str, files: dict[str, str] | None = None, calc: str = CALC) -> Path:
    (root / "pkg" / "vendored").mkdir(parents=True)
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "calc.py").write_text(calc)
    (root / "pkg" / "vendored" / "__init__.py").write_text("")
    (root / "pkg" / "vendored" / "lib.py").write_text(VENDORED)
    (root / "tests").mkdir()
    (root / "tests" / "__init__.py").write_text("")
    (root / "tests" / "test_calc.py").write_text(tests)
    for name, text in (files or {}).items():
        (root / name).write_text(text)
    return root


class Run:
    def __init__(self, proc):
        self.rc, self.stdout, self.stderr = proc.returncode, proc.stdout, proc.stderr
        lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
        self.data = json.loads(lines[-1]) if proc.returncode == 0 and lines else None
        self.survivors = [ln for ln in proc.stderr.splitlines() if ln.startswith("SURVIVOR ")]

    def survivors_in(self, path: str) -> list[str]:
        return [s for s in self.survivors if s.split()[1].startswith(path + ":")]


def run(cwd: Path, **env: str) -> Run:
    full = {k: v for k, v in os.environ.items()
            if k not in ("MUTATION_LINES", "MUTATION_SAMPLE", "MUTATION_SEED", "MUTATION_SHARDS")}
    full["MUTATION_SHARDS"] = "1"
    full.update(env)
    return Run(subprocess.run(["sh", str(RUNNER), "pkg", CMD], cwd=cwd, env=full,
                              capture_output=True, text=True, timeout=900))


class Case(unittest.TestCase):
    """Every runner invocation of the class, each in its own copy of the
    package, run once in setUpClass: the first alone (it syncs the runners'
    environment), the others at once, one per processor."""

    SCENARIOS: dict[str, tuple[str, dict[str, str], str, dict[str, str]]] = {}

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="mutation-sample-")
        root = Path(cls._tmp.name)
        jobs = []
        for i, (key, (tests, files, calc, env)) in enumerate(cls.SCENARIOS.items()):
            jobs.append((key, make_repo(root / str(i), tests, files, calc), env))
        cls.runs = {}
        first, rest = jobs[0], jobs[1:]
        cls.runs[first[0]] = run(first[1], **first[2])
        with ThreadPoolExecutor(max_workers=max(1, min(4, os.cpu_count() or 1))) as pool:
            for key, result in zip([k for k, _, _ in rest], pool.map(lambda j: run(j[1], **j[2]), rest)):
                cls.runs[key] = result

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def ok(self, key: str) -> Run:
        r = self.runs[key]
        self.assertEqual(r.rc, 0, r.stderr[-3000:])
        self.assertIsNotNone(r.data, r.stdout)
        return r


CONFIGS = {
    ".coveragerc": {".coveragerc": "[run]\nomit = pkg/vendored/*\n"},
    "setup.cfg": {"setup.cfg": "[metadata]\nname = demo\n\n[coverage:run]\nomit =\n    pkg/vendored/*\n"},
    "tox.ini": {"tox.ini": "[tox]\nenvlist = py\n\n[coverage:run]\nomit = pkg/vendored/*\n"},
    "pyproject.toml": {"pyproject.toml": '[project]\nname = "demo"\n\n[tool.coverage.run]\nomit = ["pkg/vendored/*"]\n'},
    "a leading */": {".coveragerc": "[run]\nomit =\n    */vendored/*\n"},
    "a literal path, among others": {".coveragerc": "[run]\nomit =\n    nothing/here.py,\n    pkg/vendored/lib.py\n"},
}


class OwnCodeTest(Case):
    """docs/adr/0147 §1."""

    SCENARIOS = {
        "none": (SMALL_NO_KILL, {}, SMALL_CALC, {}),
        **{f"config {label}": (SOME_TESTS, files, SMALL_CALC, {}) for label, files in CONFIGS.items()},
        "all": (SOME_TESTS, CONFIGS[".coveragerc"], SMALL_CALC, {"MUTATION_LINES": "all"}),
        "changed lines": (SOME_TESTS, CONFIGS[".coveragerc"], SMALL_CALC, {"MUTATION_LINES": "pkg/vendored/lib.py=1-4"}),
        "first": (SMALL_NO_KILL, {
            ".coveragerc": "[run]\nomit = pkg/calc.py\n",
            "pyproject.toml": '[project]\nname = "demo"\n\n[tool.coverage.run]\nomit = ["pkg/vendored/*"]\n',
        }, SMALL_CALC, {}),
        "passed over": (SOME_TESTS, {
            "setup.cfg": "[metadata]\nname = demo\n",
            "tox.ini": "[tox]\nenvlist = py\n\n[coverage:run]\nomit = pkg/vendored/*\n",
        }, SMALL_CALC, {}),
    }

    def test_without_a_configuration_both_are_mutated(self):
        r = self.ok("none")
        self.assertTrue(r.survivors_in("pkg/vendored/lib.py"), r.survivors)
        self.assertTrue(r.survivors_in("pkg/calc.py"), r.survivors)

    def test_each_configuration_leaves_the_omitted_code_out_of_a_whole_scope_run(self):
        for label in CONFIGS:
            with self.subTest(label):
                r = self.ok(f"config {label}")
                self.assertFalse(r.survivors_in("pkg/vendored/lib.py"), r.survivors)
                self.assertGreater(r.data["total"], 0, r.stderr[-3000:])

    def test_mutation_lines_all_is_a_whole_scope_run(self):
        r = self.ok("all")
        self.assertFalse(r.survivors_in("pkg/vendored/lib.py"), r.survivors)
        self.assertGreater(r.data["total"], 0, r.stderr[-3000:])

    def test_changed_lines_in_omitted_code_are_still_mutated(self):
        r = self.ok("changed lines")
        self.assertGreater(r.data["total"], 0, r.stderr[-3000:])
        self.assertTrue(r.survivors_in("pkg/vendored/lib.py"), r.survivors)

    def test_coveragerc_is_read_whenever_it_exists_as_coverage_py_reads_it(self):
        r = self.ok("first")
        self.assertFalse(r.survivors_in("pkg/calc.py"), r.survivors)
        self.assertTrue(r.survivors_in("pkg/vendored/lib.py"), r.survivors)

    def test_a_configuration_without_the_section_is_passed_over(self):
        r = self.ok("passed over")
        self.assertFalse(r.survivors_in("pkg/vendored/lib.py"), r.survivors)


def _sampled(n: str, seed: str, **env: str):
    return (NO_KILL_TESTS, {}, CALC, {"MUTATION_SAMPLE": n, "MUTATION_SEED": seed, **env})


class SampleTest(Case):
    """docs/adr/0147 §2, on a suite that kills nothing: the survivors are the
    scored mutants."""

    SCENARIOS = {
        "whole": (NO_KILL_TESTS, {}, CALC, {}),
        "a": _sampled("6", "a" * 40),
        "b1": _sampled("6", "b" * 40),
        "b2": _sampled("6", "b" * 40),
        "c": _sampled("6", "c" * 40),
        "d": _sampled("6", "d" * 40),
        "f1": _sampled("6", "f" * 40, MUTATION_SHARDS="1"),
        "f3": _sampled("6", "f" * 40, MUTATION_SHARDS="3"),
        "large": _sampled("100000", "1" * 40),
        "bad zero": _sampled("0", "a" * 40),
        "bad negative": _sampled("-3", "a" * 40),
        "bad word": _sampled("many", "a" * 40),
        "bad no seed": (NO_KILL_TESTS, {}, CALC, {"MUTATION_SAMPLE": "5"}),
    }

    def test_the_whole_run_has_no_population_and_enough_mutants(self):
        whole = self.ok("whole")
        self.assertNotIn("population", whole.data)
        self.assertGreater(whole.data["total"], 12, "the fixture's population is too small to sample")
        self.assertEqual(whole.data["killed"], 0)

    def test_a_sample_scores_at_most_n_mutants_and_names_the_population(self):
        r = self.ok("a")
        self.assertGreaterEqual(r.data["population"], self.ok("whole").data["total"])
        self.assertGreater(r.data["population"], 6)
        self.assertGreater(r.data["total"], 0)
        self.assertLessEqual(r.data["total"], 6)
        self.assertEqual(len(r.survivors), r.data["total"])

    def test_the_same_seed_draws_the_same_sample(self):
        a, b = self.ok("b1"), self.ok("b2")
        self.assertEqual(a.stdout, b.stdout)
        self.assertEqual(sorted(a.survivors), sorted(b.survivors))

    def test_another_seed_draws_another_sample(self):
        self.assertNotEqual(sorted(self.ok("c").survivors), sorted(self.ok("d").survivors))

    def test_the_sample_is_a_subset_of_the_whole_run(self):
        remaining = list(self.ok("whole").survivors)
        for s in self.ok("a").survivors:
            self.assertIn(s, remaining)
            remaining.remove(s)

    def test_shards_do_not_change_a_sample(self):
        one, three = self.ok("f1"), self.ok("f3")
        self.assertEqual(one.stdout, three.stdout)
        self.assertEqual(sorted(one.survivors), sorted(three.survivors))

    def test_a_population_no_larger_than_the_sample_runs_every_mutant(self):
        whole, r = self.ok("whole"), self.ok("large")
        self.assertEqual(r.stdout, whole.stdout)
        self.assertNotIn("population", r.data)
        self.assertEqual(sorted(r.survivors), sorted(whole.survivors))

    def test_a_bad_sample_is_refused_before_any_tool_runs(self):
        for key in ("bad zero", "bad negative", "bad word", "bad no seed"):
            with self.subTest(key):
                r = self.runs[key]
                self.assertNotEqual(r.rc, 0, r.stdout)
                self.assertEqual(r.stdout.strip(), "")
                self.assertIn("MUTATION_SEED" if key == "bad no seed" else "MUTATION_SAMPLE", r.stderr)
                self.assertNotIn("Ran ", r.stderr, "the suite ran")


if __name__ == "__main__":
    unittest.main()
