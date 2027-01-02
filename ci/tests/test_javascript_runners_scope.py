"""The javascript and typescript mutation runners at scope `.`, and where
they keep Stryker's sandbox (docs/adr/0143 §5, M100; docs/adr/0160 §5, M116).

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

The sandbox is in the directory the command runs from, hidden from git, and
gone when the runner ends; what a killed run left is gone before the suite
runs. The task runners' caches are off and their variables pass through.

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
TYPESCRIPT_RUNNER = ROOT / "stacks" / "typescript" / "runners" / "mutation.sh"

FAKE_STRYKER = """#!/usr/bin/env node
const fs = require("node:fs");
const config = JSON.parse(fs.readFileSync(process.argv[3], "utf8"));
const ignored = `${config.tempDirName}/.gitignore`;
config.seen = {
  sandbox: fs.readdirSync("."),
  ignore: fs.existsSync(ignored) ? fs.readFileSync(ignored, "utf8") : null,
  env: ["TURBO_FORCE", "TURBO_ENV_MODE", "NX_SKIP_NX_CACHE"].map((k) => process.env[k] ?? null),
};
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
class RunnerCase(unittest.TestCase):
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

    runner = RUNNER

    def run_runner(self, scope: str, lines: str | None = None, suite: str = "true") -> dict | None:
        """What Stryker was given, or None when the runner did not start it."""
        self.config.unlink(missing_ok=True)
        env = {
            "PATH": os.environ["PATH"],
            "HOME": str(self.tmp),
            "LIGHTS_OUT_RUNNERS_PREFIX": str(self.prefix),
            "FAKE_STRYKER_CONFIG": str(self.config),
        }
        if lines is not None:
            env["MUTATION_LINES"] = lines
        done = subprocess.run(
            ["sh", str(self.runner), scope, suite], cwd=self.repo, env=env, capture_output=True, text=True, check=False, timeout=120
        )
        self.assertEqual(done.returncode, 0, f"stdout: {done.stdout!r} stderr: {done.stderr!r}")
        self.assertEqual(len(done.stdout.splitlines()), 1, done.stdout)
        self.score = json.loads(done.stdout)
        return json.loads(self.config.read_text(encoding="utf-8")) if self.config.exists() else None


class MutationRunnerAtScopeDotTest(RunnerCase):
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


class TypeScriptRunnerAtScopeDotTest(RunnerCase):
    """docs/adr/0160 §5: the typescript runner takes the scope `.` too."""

    runner = TYPESCRIPT_RUNNER
    FILES = {
        "index.ts": "export const a = 1;\n",
        "packages/ui/src/view.tsx": "export const b = 1;\n",
        "packages/api/src/server.mts": "export const c = 1;\n",
        "packages/api/src/old.cts": "export const d = 1;\n",
        "packages/api/src/types.d.ts": "export type T = 1;\n",
        "packages/api/src/server.test.ts": "test('x', () => {});\n",
        "packages/api/src/server.spec.ts": "test('x', () => {});\n",
        "packages/api/src/__tests__/all.ts": "test('x', () => {});\n",
        "packages/api/test/all.ts": "test('x', () => {});\n",
        "packages/api/node_modules/dep/index.ts": "export const e = 1;\n",
        ".lights-out/runners/x.ts": "export {};\n",
    }
    CODE = ("index.ts", "packages/ui/src/view.tsx", "packages/api/src/server.mts", "packages/api/src/old.cts")

    def setUp(self) -> None:
        super().setUp()
        for rel, text in self.FILES.items():
            (self.repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / rel).write_text(text, encoding="utf-8")

    def test_the_whole_module_is_mutated_but_its_tests_and_what_is_not_its_own(self) -> None:
        config = self.run_runner(".")
        for path in self.FILES:
            taken = [_taken(config, path, dot) for dot in (True, False)]
            self.assertEqual(all(taken), path in self.CODE, f"{path}: {config['mutate']}")

    def test_the_same_with_all_lines_named_and_with_a_trailing_slash(self) -> None:
        for scope, lines in ((".", "all"), ("./", None)):
            with self.subTest(scope=scope, lines=lines):
                self.assertTrue(_taken(self.run_runner(scope, lines), "index.ts", True))

    def test_changed_lines_in_files_that_are_not_javascript_or_not_its_own_are_ignored(self) -> None:
        config = self.run_runner(".", " ".join(f"{p}=1-2" for p in (*self.FILES, "README.md", "package.json", "lib/helper.js")))
        self.assertEqual(sorted(config["mutate"]), sorted(f"{p}:1-2" for p in (*self.CODE, "lib/helper.js")))

    def test_a_directory_scope_is_what_it_was(self) -> None:
        config = self.run_runner("packages/api/src")
        self.assertTrue(_taken(config, "packages/api/src/server.mts", True))
        self.assertFalse(_taken(config, "index.ts", True), "a file outside the scope is mutated")


class SandboxTest(RunnerCase):
    """docs/adr/0160 §5, for both runners."""

    def each(self):
        for runner, line in ((RUNNER, "index.js=1-1"), (TYPESCRIPT_RUNNER, "src/a.ts=1-1")):
            self.runner = runner
            with self.subTest(runner=runner.parts[-3]):
                yield line

    def test_the_sandbox_is_where_the_command_runs_hidden_from_git_and_gone_after(self) -> None:
        for line in self.each():
            config = self.run_runner(".", line)
            where = config["tempDirName"]
            self.assertEqual(Path(where).name, where, "not in the directory the command runs from")
            self.assertEqual((config["seen"]["ignore"] or "").split(), ["*"])
            self.assertFalse((self.repo / where).exists(), "the sandbox was left behind")

    def test_what_a_killed_run_left_is_gone_before_the_suite_runs(self) -> None:
        for line in self.each():
            where = self.run_runner(".", line)["tempDirName"]
            (self.repo / where / "sandbox-1").mkdir(parents=True)
            self.run_runner(".", line, suite=f"test ! -e {where}")
            self.assertFalse((self.repo / where).exists())

    def test_task_runners_pass_the_mutant_on_and_replay_nothing(self) -> None:
        for line in self.each():
            self.assertEqual(self.run_runner(".", line)["seen"]["env"], ["true", "loose", "true"])

    def test_no_code_among_the_changed_lines_is_no_mutant_and_no_stryker(self) -> None:
        for _ in self.each():
            self.assertIsNone(self.run_runner(".", "README.md=1-1 test/index.js=1-2"))
            self.assertEqual(self.score["total"], 0)


if __name__ == "__main__":
    unittest.main()
