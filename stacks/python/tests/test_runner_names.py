"""The python runners' file names (docs/adr/0150, amendment of 2026-12-26 §3).

Python puts a script's own directory first on sys.path, so a file beside the
runners that is named like a standard library module can be imported in its
place: select.py shadowed `select`, which `socket` imports. The coverage
selector is reach.py.

Only stacks/python/runners is read here. Its copy, .lights-out/runners, is
the one self swaps for the base's before it runs these tests (docs/adr/0049
§1), and ci/init.sh already holds it byte-identical to this one at HEAD.
"""

import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
COPIES = ("stacks/python/runners",)

# What a script in the directory argv[1] sees: that directory first on
# sys.path, then `socket`, which imports `selectors` and so `select`.
PROBE = """\
import sys
sys.path.insert(0, sys.argv[1])
import socket, select
print(getattr(select, "__file__", None) or "built-in")
"""


class RunnerNamesTest(unittest.TestCase):
    def test_no_runner_is_named_like_a_standard_library_module(self):
        for copy in COPIES:
            with self.subTest(copy):
                names = {path.stem for path in (ROOT / copy).glob("*.py")}
                self.assertIn("reach", names)
                self.assertEqual(sorted(names & sys.stdlib_module_names), [])

    def test_a_script_beside_the_runners_gets_the_standard_select(self):
        # Fails on a shadowing file only where `select` is not built into the
        # interpreter; the name check above holds everywhere.
        for copy in COPIES:
            with self.subTest(copy):
                proc = subprocess.run(
                    [sys.executable, "-I", "-B", "-c", PROBE, str(ROOT / copy)],
                    capture_output=True, text=True, check=False, timeout=60,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
                imported = proc.stdout.strip()
                if imported != "built-in":
                    self.assertNotEqual(Path(imported).resolve().parent, (ROOT / copy).resolve())

    def test_mutation_sh_starts_reach_py(self):
        for copy in COPIES:
            with self.subTest(copy):
                lines = (ROOT / copy / "mutation.sh").read_text(encoding="utf-8").splitlines()
                code = "\n".join(line for line in lines if not line.lstrip().startswith("#"))
                self.assertIn("reach.py", code)
                self.assertNotIn("select.py", code)


if __name__ == "__main__":
    unittest.main()
