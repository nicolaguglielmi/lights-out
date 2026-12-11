"""The javascript mutation runner at scope `.` (docs/adr/0143 §5, M100).

Spec: a JavaScript repository with no `src/` or `lib/` is drafted with the
directory of package.json's `main`, or of `index.js`, as its scope, and a
module at the root has the scope `.`. "With scope `.` the runners leave out
tests, `node_modules` and the contract directory, and ignore changed files
that are not JavaScript."

What is observed is what the runner hands StrykerJS: a stand-in `stryker` in
the runner's tools prefix writes the configuration it was given to a file, and
a report with no mutant. Nothing is installed and nothing is mutated. The
patterns are read the way StrykerJS reads them (`mutate`, with `!` to leave
out, and `ignorePatterns`), and a path is judged left out unless a pattern
would take it under both readings of a leading dot: a directory such as
`.lights-out` is left out by the matcher's own rule or by the runner's, and
the test does not say which.

Not covered here: the SAST runner, whose exclusions may sit in the config
eslint reads and not in what it is called with.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / "stacks" / "javascript" / "runners" / "mutation.sh"

FAKE_STRYKER = """#!/usr/bin/env node
const fs = require("node:fs");
const config = JSON.parse(fs.readFileSync(process.argv[3], "utf8"));
fs.writeFileSync(process.env.FAKE_STRYKER_CONFIG, JSON.stringify(config));
fs.writeFileSync(config.jsonReporter.fileName, JSON.stringify({ files: {} }));
"""

# The tests of a JavaScript repository, as init drafts them (core/init.py's JAVASCRIPT_TEST_PATHS).
FILES = {
    "index.js": "module.exports = 1;\n",
    "util.mjs": "export const x = 1;\n",
    "lib/helper.js": "module.exports = 2;\n",
    "server/routes.cjs": "module.exports = 3;\n",
    "lib/helper.test.js": "test('x', () => {});\n",
    "test/index.js": "test('y', () => {});\n",
    "server/test/routes.js": "test('z', () => {});\n",
    "node_modules/dep/index.js": "module.exports = 4;\n",
    ".lights-out/runners/score.mjs": "export {};\n",
    "README.md": "# demo\n",
    "docs/guide.md": "# guide\n",
    "package.json": '{"name": "demo", "main": "index.js"}\n',
}
JAVASCRIPT = ("index.js", "util.mjs", "lib/helper.js", "server/routes.cjs")
LEFT_OUT = (
    "lib/helper.test.js",
    "test/index.js",
    "server/test/routes.js",
    "node_modules/dep/index.js",
    ".lights-out/runners/score.mjs",
    "README.md",
    "docs/guide.md",
    "package.json",
)


def _regex(pattern: str) -> re.Pattern[str]:
    out, i = "", 0
    while i < len(pattern):
        c = pattern[i]
        if pattern.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif pattern.startswith("**", i):
            out += ".*"
            i += 2
        elif c == "*":
            out += "[^/]*"
            i += 1
        elif c == "?":
            out += "[^/]"
            i += 1
        elif c == "{":
            j = pattern.index("}", i)
            out += "(?:" + "|".join(re.escape(a) for a in pattern[i + 1 : j].split(",")) + ")"
            i = j + 1
        else:
            out += re.escape(c)
            i += 1
    return re.compile(out + r"\Z")


def _matches(pattern: str, path: str, dot: bool) -> bool:
    pattern = pattern.removeprefix("./")
    if not dot and any(seg.startswith(".") for seg in path.split("/")) and "/." not in "/" + pattern:
        return False
    return bool(_regex(pattern).match(path))


def _taken(config: dict, path: str, dot: bool) -> bool:
    """Whether StrykerJS would mutate PATH: the patterns in order, `!` leaving a file out."""
    taken = False
    for pattern in config.get("mutate", []):
        negated = pattern.startswith("!")
        if _matches(pattern.removeprefix("!").split(":", 1)[0], path, dot):
            taken = not negated
    if any(_matches(p, path, dot) for p in config.get("ignorePatterns", [])):
        taken = False
    return taken


@unittest.skipUnless(shutil.which("node"), "node is not on PATH")
class MutationRunnerAtScopeDotTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="js-scope-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = self.tmp / "repo"
        for rel, text in FILES.items():
            path = self.repo / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        self.prefix = self.tmp / "prefix"
        stryker = self.prefix / "node_modules" / ".bin" / "stryker"
        stryker.parent.mkdir(parents=True)
        stryker.write_text(FAKE_STRYKER, encoding="utf-8")
        stryker.chmod(0o755)
        self.config = self.tmp / "config.json"

    def run_runner(self, scope: str, lines: str | None = None) -> dict:
        env = {
            "PATH": os.environ["PATH"],
            "HOME": str(self.tmp),
            "LIGHTS_OUT_RUNNERS_PREFIX": str(self.prefix),
            "FAKE_STRYKER_CONFIG": str(self.config),
        }
        if lines is not None:
            env["MUTATION_LINES"] = lines
        done = subprocess.run(
            ["sh", str(RUNNER), scope, "true"], cwd=self.repo, env=env, capture_output=True, text=True, check=False, timeout=120
        )
        self.assertEqual(done.returncode, 0, f"stdout: {done.stdout!r} stderr: {done.stderr!r}")
        self.assertEqual(len(done.stdout.splitlines()), 1, done.stdout)
        return json.loads(self.config.read_text(encoding="utf-8"))

    def test_the_whole_module_is_mutated_but_its_tests_and_what_is_not_its_own(self) -> None:
        config = self.run_runner(".")
        for path in JAVASCRIPT:
            for dot in (True, False):
                self.assertTrue(_taken(config, path, dot), f"{path} is not mutated (dot={dot}): {config['mutate']}")
        for path in LEFT_OUT:
            self.assertFalse(
                _taken(config, path, True) and _taken(config, path, False),
                f"{path} is mutated: {config['mutate']} {config.get('ignorePatterns')}",
            )

    def test_the_same_with_all_lines_named_and_with_a_trailing_slash(self) -> None:
        for scope, lines in ((".", "all"), ("./", None)):
            with self.subTest(scope=scope, lines=lines):
                config = self.run_runner(scope, lines)
                self.assertTrue(_taken(config, "index.js", True))
                self.assertFalse(_taken(config, "node_modules/dep/index.js", True) and _taken(config, "node_modules/dep/index.js", False))

    def test_changed_lines_in_files_that_are_not_javascript_or_not_its_own_are_ignored(self) -> None:
        changed = " ".join(
            f"{path}=1-2"
            for path in (
                "index.js",
                "README.md",
                "docs/guide.md",
                "package.json",
                "lib/helper.test.js",
                "node_modules/dep/index.js",
                ".lights-out/runners/score.mjs",
                "lib/helper.js",
            )
        )
        config = self.run_runner(".", changed)
        files = sorted(entry.split(":", 1)[0].removeprefix("./") for entry in config["mutate"] if not entry.startswith("!"))
        self.assertEqual(files, ["index.js", "lib/helper.js"], config["mutate"])
        for entry in config["mutate"]:
            self.assertRegex(entry, r"^(?:\./)?(?:index\.js|lib/helper\.js):1-2$")

    def test_a_directory_scope_is_what_it_was(self) -> None:
        config = self.run_runner("lib")
        self.assertTrue(_taken(config, "lib/helper.js", True))
        self.assertFalse(_taken(config, "index.js", True), "a file outside the scope is mutated")
        config = self.run_runner("lib", "lib/helper.js=3-4")
        self.assertEqual(config["mutate"], ["lib/helper.js:3-4"])


if __name__ == "__main__":
    unittest.main()
