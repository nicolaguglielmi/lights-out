"""Specification tests for core/stacks.py (ADR 0102).

Strictly vendor-free and app-free: tests Go, TypeScript, and Python
poetry/requirements fallbacks, refusal messages, precedence, and provenance
on temporary repositories.
"""

from __future__ import annotations

import fnmatch
import json
import tempfile
import unittest
from pathlib import Path

from core import init, stacks


def _write(root: Path, files: dict[str, str]) -> Path:
    for rel, content in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    return root


def _parse_env(text: str) -> tuple[dict[str, str], dict[str, list[str]]]:
    values: dict[str, str] = {}
    blocks: dict[str, list[str]] = {}
    block: list[str] = []
    for line in text.splitlines():
        if line.startswith("#"):
            block.append(line)
        elif not line.strip():
            block = []
        else:
            key, sep, val = line.partition("=")
            assert sep, f"not KEY=VALUE: {line!r}"
            values[key] = val
            blocks[key] = block
            block = []
    return values, blocks


class GoInferenceTest(unittest.TestCase):
    def test_infer_go_with_pkg_and_sum(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _write(
                Path(tmp),
                {
                    "go.mod": "module example.com/demo\n\ngo 1.24.2\n",
                    "go.sum": "",
                    "pkg/calc/calc.go": "package calc\nfunc Add(a, b int) int { return a + b }\n",
                    "pkg/calc/calc_test.go": "package calc\nimport \"testing\"\nfunc TestAdd(t *testing.T) {}\n",
                    "cmd/server/main.go": "package main\nfunc main() {}\n",
                },
            )
            d = stacks.infer_go(repo)
            self.assertEqual(d["stack"], "go")
            self.assertEqual(d["toolchain"], "docker.io/library/golang:1.24")
            self.assertIn("digest", d["toolchain_evidence"].lower())
            self.assertEqual(d["lockfiles"], "go.mod")
            # docs/adr/0143 §5: the scope is the module, whatever its layout.
            self.assertEqual(d["scope"], ".")
            self.assertEqual(d["test_root"], "")
            self.assertEqual(d["test_paths"], "*_test.go:*/*_test.go")
            self.assertEqual(d["test_cmd"], "go test ./...")
            self.assertIn("sast.sh .", d["sast_cmd"])
            self.assertIn('mutation.sh . "go test ./..."', d["mutation_cmd"])

    def test_go_scope_is_the_module_whatever_the_layout(self) -> None:
        """docs/adr/0143 §5, the owner's decision of 2026-12-11: a Go module is
        every package below its go.mod. It used to be pkg/, internal/, cmd/, the
        first subdirectory, and the root last: on go-httpbin that was two test
        helpers, with the server in httpbin/, and a change outside the scope is
        GO by absence of subject."""
        layouts = {
            "code at the root and in pkg/": ("main.go", "pkg/calc/calc.go"),
            "code at the root and in internal/": ("main.go", "internal/svc/svc.go"),
            "code at the root and in grpc/": ("main.go", "grpc/gen/service.pb.go"),
            "the root, internal/ helpers and the server in httpbin/": (
                "main.go",
                "internal/testing/assert/assert.go",
                "httpbin/handlers.go",
            ),
            "pkg/ only": ("pkg/calc/calc.go",),
            "internal/ and cmd/": ("internal/svc/svc.go", "cmd/cli/main.go"),
            "a service/ directory and a directory of tests": ("onlytests/x_test.go", "service/api.go"),
            "the root only": ("main.go",),
        }
        for label, paths in layouts.items():
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                files = {"go.mod": "module example.com/demo\n\ngo 1.23\n", "go.sum": ""}
                files.update({p: "package x\n" for p in paths})
                d = stacks.infer_go(_write(Path(tmp), files))
                self.assertEqual(d["scope"], ".")
                self.assertIn("sast.sh .", d["sast_cmd"])
                self.assertIn('mutation.sh . "go test ./..."', d["mutation_cmd"])

    def test_go_missing_sum_raises_undraftable_naming_tidy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _write(
                Path(tmp),
                {
                    # docs/adr/0143 §5: with a require there is a go.sum to commit.
                    "go.mod": "module example.com/demo\n\ngo 1.24\n\nrequire example.com/dep v1.2.3\n",
                    "main.go": "package main\nfunc main() {}\n",
                },
            )
            with self.assertRaises(init.Undraftable) as ctx:
                stacks.infer_go(repo)
            msg = str(ctx.exception)
            self.assertIn("go.sum", msg)
            self.assertIn("go mod tidy", msg)

    def test_go_without_a_require_and_without_a_sum_is_drafted(self) -> None:
        """docs/adr/0143 §5: Go writes no go.sum for a module with no
        dependencies, so `go mod tidy` could not be followed."""
        with tempfile.TemporaryDirectory() as tmp:
            repo = _write(
                Path(tmp),
                {
                    "go.mod": "module example.com/whoami\n\ngo 1.24\n",
                    "main.go": "package main\nfunc main() {}\n",
                    "grpc/service.pb.go": "package grpc\n",
                },
            )
            d = stacks.infer_go(repo)
            self.assertEqual(d["stack"], "go")
            self.assertEqual(d["lockfiles"], "go.mod")
            self.assertEqual(d["scope"], ".")
            self.assertEqual(d["test_cmd"], "go test ./...")

    def test_go_with_a_require_and_without_a_sum_is_refused_naming_go_sum_and_tidy(self) -> None:
        """docs/adr/0143 §5, the single-line form and the block form: with any
        require, the refusal stays."""
        forms = {
            "single line": "require example.com/dep v1.2.3\n",
            "block": "require (\n\texample.com/a v1.0.0\n\texample.com/b v2.1.0\n)\n",
            "block of indirect requirements": "require (\n\texample.com/a v1.0.0 // indirect\n)\n",
            "single line with a comment": "require example.com/dep v1.2.3 // indirect\n",
        }
        for label, require in forms.items():
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                repo = _write(
                    Path(tmp),
                    {
                        "go.mod": f"module example.com/demo\n\ngo 1.24\n\n{require}",
                        "main.go": "package main\nfunc main() {}\n",
                    },
                )
                with self.assertRaises(init.Undraftable) as ctx:
                    stacks.infer_go(repo)
                msg = str(ctx.exception)
                self.assertIn("go.sum", msg)
                self.assertIn("go mod tidy", msg)

    def test_go_a_require_with_a_sum_is_drafted(self) -> None:
        for require in ("require example.com/dep v1.2.3\n", "require (\n\texample.com/a v1.0.0\n)\n"):
            with self.subTest(require=require), tempfile.TemporaryDirectory() as tmp:
                repo = _write(
                    Path(tmp),
                    {
                        "go.mod": f"module example.com/demo\n\ngo 1.24\n\n{require}",
                        "go.sum": "example.com/dep v1.2.3 h1:x=\n",
                        "main.go": "package main\nfunc main() {}\n",
                    },
                )
                self.assertEqual(stacks.infer_go(repo)["stack"], "go")

    def test_go_the_word_require_outside_a_directive_is_not_a_require(self) -> None:
        """The refusal is for a require directive: a module path or a comment
        that holds the word is not one."""
        with tempfile.TemporaryDirectory() as tmp:
            repo = _write(
                Path(tmp),
                {
                    "go.mod": (
                        "module example.com/require/demo\n\ngo 1.24\n\n"
                        "// this module does not require anything\n"
                    ),
                    "main.go": "package main\nfunc main() {}\n",
                },
            )
            self.assertEqual(stacks.infer_go(repo)["stack"], "go")

    def test_go_missing_version_directive_raises_undraftable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _write(
                Path(tmp),
                {
                    "go.mod": "module example.com/demo\n",
                    "go.sum": "",
                    "main.go": "package main\n",
                },
            )
            with self.assertRaises(init.Undraftable):
                stacks.infer_go(repo)

    def test_go_test_paths_match_only_go_tests(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _write(
                Path(tmp),
                {
                    "go.mod": "module example.com/demo\n\ngo 1.24\n",
                    "go.sum": "",
                    "main.go": "package main\n",
                },
            )
            globs = stacks.infer_go(repo)["test_paths"].split(":")
            for p in ("main_test.go", "pkg/calc/calc_test.go", "cmd/server/main_test.go"):
                self.assertTrue(any(fnmatch.fnmatchcase(p, g) for g in globs), p)
            for p in ("main.go", "pkg/calc/calc.go", "pkg/testing_helper.go"):
                self.assertFalse(any(fnmatch.fnmatchcase(p, g) for g in globs), p)


class TypeScriptInferenceTest(unittest.TestCase):
    def test_infer_ts_workbench_without_scripts_test(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _write(
                Path(tmp),
                {
                    "package.json": json.dumps({"name": "ts-demo", "type": "module"}),
                    "tsconfig.json": json.dumps({"compilerOptions": {"strict": True}}),
                    "package-lock.json": json.dumps({"name": "ts-demo", "lockfileVersion": 3, "packages": {}}),
                    "src/calc.ts": "export const add = (a: number, b: number): number => a + b;\n",
                    "test/calc.test.ts": "import { test } from 'node:test';\n",
                },
            )
            d = stacks.infer_typescript(repo)
            self.assertEqual(d["stack"], "typescript")
            self.assertEqual(d["toolchain"], "workbench")
            self.assertEqual(d["lockfiles"], "package-lock.json")
            self.assertEqual(d["scope"], "src/")
            self.assertEqual(d["test_cmd"], "npm ci && node --test")
            self.assertIn("sast.sh src", d["sast_cmd"])
            self.assertIn('npm ci && sh ', d["mutation_cmd"])
            self.assertIn('mutation.sh src "node --test"', d["mutation_cmd"])
            self.assertEqual(d["test_paths"], "test/*:*/test/*:*.test.*:*.spec.*:*-test.*:*_test.*")

    def test_infer_ts_with_scripts_test_and_node_engine_image(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _write(
                Path(tmp),
                {
                    "package.json": json.dumps(
                        {
                            "name": "ts-demo",
                            "scripts": {"test": "node --test"},
                            "engines": {"node": "^20"},
                        }
                    ),
                    "tsconfig.json": "{}",
                    "package-lock.json": json.dumps({"name": "ts-demo", "lockfileVersion": 3, "packages": {}}),
                    "lib/mod.ts": "export const x: number = 1;\n",
                },
            )
            d = stacks.infer_typescript(repo)
            self.assertEqual(d["toolchain"], "docker.io/library/node:20")
            self.assertEqual(d["scope"], "lib/")
            self.assertEqual(d["test_cmd"], "npm ci && npm test")
            self.assertIn('mutation.sh lib "npm test"', d["mutation_cmd"])

    def test_ts_missing_lockfile_raises_undraftable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _write(
                Path(tmp),
                {
                    "package.json": json.dumps({"name": "ts-demo"}),
                    "tsconfig.json": "{}",
                    "src/calc.ts": "export const x = 1;\n",
                },
            )
            with self.assertRaises(init.Undraftable) as ctx:
                stacks.infer_typescript(repo)
            self.assertIn("package-lock.json", str(ctx.exception))


def _node_repo(root: Path, package: dict, files: dict[str, str], tsconfig: bool = False) -> Path:
    base = {
        "package.json": json.dumps(package),
        "package-lock.json": json.dumps({"name": "demo", "lockfileVersion": 3, "packages": {}}),
    }
    if tsconfig:
        base["tsconfig.json"] = "{}"
    base.update(files)
    return _write(root, base)


class JavaScriptScopeTest(unittest.TestCase):
    """docs/adr/0143 §5: JavaScript without src/ or lib/ takes the directory
    of package.json's `main`, or of index.js, npm's default, if that file is
    committed; otherwise the refusal stays. The scope of a module at the root
    is `.`, as Go's; a directory's is its name and a slash, as src/'s."""

    def scope_of(self, package: dict, files: dict[str, str]) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            return stacks.infer_javascript(_node_repo(Path(tmp), package, files))

    def test_src_and_lib_still_come_first(self) -> None:
        d = self.scope_of({"name": "demo", "main": "server/index.js"}, {"src/a.js": "x\n", "server/index.js": "x\n"})
        self.assertEqual(d["scope"], "src/")
        d = self.scope_of({"name": "demo", "main": "server/index.js"}, {"lib/a.js": "x\n", "server/index.js": "x\n"})
        self.assertEqual(d["scope"], "lib/")

    def test_main_in_a_directory_gives_that_directory(self) -> None:
        for main in ("server/index.js", "./server/index.js"):
            with self.subTest(main=main):
                d = self.scope_of({"name": "demo", "main": main}, {"server/index.js": "module.exports = 1;\n"})
                self.assertEqual(d["scope"], "server/")
                self.assertIn("sast.sh server", d["sast_cmd"])
                self.assertIn('mutation.sh server "', d["mutation_cmd"])

    def test_main_at_the_root_gives_the_root(self) -> None:
        for main in ("index.js", "./app.js", "app.js"):
            with self.subTest(main=main):
                name = main.removeprefix("./")
                d = self.scope_of({"name": "demo", "main": main}, {name: "module.exports = 1;\n"})
                self.assertIn(d["scope"], (".", "./"))
                self.assertTrue(d["sast_cmd"].endswith("sast.sh ."), d["sast_cmd"])
                self.assertIn('mutation.sh . "', d["mutation_cmd"])

    def test_no_main_and_an_index_js_at_the_root_gives_the_root(self) -> None:
        d = self.scope_of({"name": "demo"}, {"index.js": "module.exports = 1;\n"})
        self.assertIn(d["scope"], (".", "./"))
        self.assertTrue(d["sast_cmd"].endswith("sast.sh ."), d["sast_cmd"])
        self.assertIn('mutation.sh . "', d["mutation_cmd"])

    def test_neither_file_is_still_refused_as_before(self) -> None:
        cases = {
            "no main, no index.js": ({"name": "demo"}, {"README.md": "x\n"}),
            "a main that is not there, no index.js": ({"name": "demo", "main": "server/index.js"}, {"README.md": "x\n"}),
            "no main, an index.js in a subdirectory only": ({"name": "demo"}, {"server/index.js": "x\n"}),
        }
        for label, (package, files) in cases.items():
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                repo = _node_repo(Path(tmp), package, files)
                with self.assertRaises(init.Undraftable) as ctx:
                    stacks.infer_javascript(repo)
                self.assertIn("src/", str(ctx.exception))
                self.assertIn("lib/", str(ctx.exception))

    def test_the_rest_of_the_draft_is_what_it_was(self) -> None:
        d = self.scope_of({"name": "demo", "scripts": {"test": "node --test"}}, {"index.js": "module.exports = 1;\n"})
        self.assertEqual(d["stack"], "javascript")
        self.assertEqual(d["lockfiles"], "package-lock.json")
        self.assertEqual(d["test_cmd"], "npm ci && npm test")

    def test_npms_placeholder_test_script_is_not_replaced_by_another_command(self) -> None:
        """docs/adr/0143 §5, no fix: `npm test` fails because the project says
        it has no tests; another command would be a suite that passes on
        nothing."""
        placeholder = 'echo "Error: no test specified" && exit 1'
        d = self.scope_of({"name": "demo", "scripts": {"test": placeholder}}, {"src/index.js": "module.exports = 1;\n"})
        self.assertEqual(d["test_cmd"], "npm ci && npm test")
        self.assertIn('"npm test"', d["mutation_cmd"])


NPM_PLACEHOLDER = 'echo "Error: no test specified" && exit 1'


class NpmPlaceholderIsRecordedTest(unittest.TestCase):
    """docs/adr/0150 §2: the node inference records, as `no_tests_evidence`,
    that `scripts.test` is exactly npm's placeholder, for JavaScript and for
    TypeScript. The drafted commands are what they were (docs/adr/0143 §5)."""

    EVIDENCE = "package.json's scripts.test is npm's placeholder"

    def drafts(self, **package):
        """The (language, draft) pairs of one package.json."""
        for language, infer, tsconfig, source in (
            ("javascript", stacks.infer_javascript, False, "src/index.js"),
            ("typescript", stacks.infer_typescript, True, "src/index.ts"),
        ):
            with tempfile.TemporaryDirectory() as tmp:
                repo = _node_repo(Path(tmp), {"name": "demo", **package}, {source: "x\n"}, tsconfig=tsconfig)
                yield language, infer(repo)

    def test_the_placeholder_is_recorded(self) -> None:
        for language, d in self.drafts(scripts={"test": NPM_PLACEHOLDER}):
            with self.subTest(language):
                self.assertEqual(d.get("no_tests_evidence"), self.EVIDENCE)

    def test_the_commands_are_what_another_test_script_gets(self) -> None:
        other = dict(self.drafts(scripts={"test": "vitest run"}))
        for language, d in self.drafts(scripts={"test": NPM_PLACEHOLDER}):
            with self.subTest(language):
                self.assertEqual(d["test_cmd"], "npm ci && npm test")
                self.assertIn('"npm test"', d["mutation_cmd"])
                self.assertEqual(d["test_cmd"], other[language]["test_cmd"])
                self.assertEqual(d["mutation_cmd"], other[language]["mutation_cmd"])

    def test_any_other_script_records_nothing(self) -> None:
        for script in (
            "node --test",
            "exit 1",
            'echo "Error: no test specified"',
            'echo "Error: no test specified" && exit 0',
            "echo 'Error: no test specified' && exit 1",
            NPM_PLACEHOLDER + " && node --test",
            "node --test || " + NPM_PLACEHOLDER,
        ):
            for language, d in self.drafts(scripts={"test": script}):
                with self.subTest(language=language, script=script):
                    self.assertIsNone(d.get("no_tests_evidence"))

    def test_no_test_script_records_nothing(self) -> None:
        for package in ({}, {"scripts": {}}, {"scripts": {"lint": NPM_PLACEHOLDER}}):
            for language, d in self.drafts(**package):
                with self.subTest(language=language, package=package):
                    self.assertIsNone(d.get("no_tests_evidence"))


class TypeScriptScopeUnchangedTest(unittest.TestCase):
    """docs/adr/0143 §5: TypeScript is unchanged, its `main` is normally build
    output: without src/ or lib/ the refusal stays, main or index.js or not."""

    def test_no_src_or_lib_is_refused_whatever_main_or_index_say(self) -> None:
        cases = {
            "main is build output": ({"name": "demo", "main": "dist/index.js"}, {"dist/index.js": "x\n"}),
            "an index.js at the root": ({"name": "demo"}, {"index.js": "x\n"}),
            "a main in a source directory": ({"name": "demo", "main": "server/index.ts"}, {"server/index.ts": "x\n"}),
        }
        for label, (package, files) in cases.items():
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                repo = _node_repo(Path(tmp), package, files, tsconfig=True)
                with self.assertRaises(init.Undraftable) as ctx:
                    stacks.infer_typescript(repo)
                self.assertIn("src/", str(ctx.exception))
                self.assertIn("lib/", str(ctx.exception))

    def test_src_is_still_the_scope(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _node_repo(Path(tmp), {"name": "demo", "main": "dist/index.js"}, {"src/a.ts": "x\n"}, tsconfig=True)
            self.assertEqual(stacks.infer_typescript(repo)["scope"], "src/")


class PythonFallbackInferenceTest(unittest.TestCase):
    def test_infer_poetry_without_uv_lock(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _write(
                Path(tmp),
                {
                    "pyproject.toml": (
                        "[tool.poetry]\n"
                        'name = "demo-poetry"\n'
                        'version = "0.1.0"\n'
                        "[tool.poetry.dependencies]\n"
                        'python = "^3.12"\n'
                    ),
                    "poetry.lock": "package = []\n",
                    "demo_poetry/__init__.py": "def add(a, b): return a + b\n",
                    "tests/test_demo.py": "def test_add(): assert True\n",
                },
            )
            d = stacks.infer_python_fallback(repo)
            self.assertEqual(d["stack"], "python")
            self.assertEqual(d["lockfiles"], "poetry.lock")
            self.assertEqual(d["scope"], "demo_poetry/")
            self.assertEqual(d["toolchain"], "workbench")
            self.assertIn("pytest", d["test_cmd"])
            self.assertIn("sast.sh demo_poetry", d["sast_cmd"])
            self.assertIn("mutation.sh demo_poetry", d["mutation_cmd"])
            self.assertIn("pytest", d["mutation_cmd"])

    def test_infer_poetry_incompatible_python_chooses_image(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _write(
                Path(tmp),
                {
                    "pyproject.toml": (
                        "[tool.poetry]\n"
                        'name = "oldpy"\n'
                        "[tool.poetry.dependencies]\n"
                        'python = "~3.11"\n'
                    ),
                    "poetry.lock": "package = []\n",
                    "oldpy/__init__.py": "",
                },
            )
            d = stacks.infer_python_fallback(repo)
            self.assertEqual(d["toolchain"], "ghcr.io/astral-sh/uv:python3.11-trixie-slim")

    def test_infer_pinned_requirements_txt(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _write(
                Path(tmp),
                {
                    "requirements.txt": (
                        "# production pins\n"
                        "\n"
                        "fastapi==0.141.1  # framework\n"
                        'uvicorn[standard]==0.34.0 ; python_version >= "3.10"\n'
                        "httpx==\\\n"
                        "  0.28.1\n"
                    ),
                    "mypkg/__init__.py": "def f(): return 1\n",
                    "tests/test_f.py": "def test_f(): assert True\n",
                },
            )
            d = stacks.infer_python_fallback(repo)
            self.assertEqual(d["stack"], "python")
            self.assertEqual(d["lockfiles"], "requirements.txt")
            self.assertEqual(d["scope"], "mypkg/")
            self.assertEqual(d["toolchain"], "workbench")
            self.assertIn("pytest", d["test_cmd"])
            self.assertIn("sast.sh mypkg", d["sast_cmd"])
            self.assertIn("mutation.sh mypkg", d["mutation_cmd"])

    def test_unpinned_requirements_txt_is_resolved_not_refused(self) -> None:
        """ADR 0156 §2 reverses ADR 0102 §1's refusal: init resolves a lock instead."""
        with tempfile.TemporaryDirectory() as tmp:
            repo = _write(
                Path(tmp),
                {
                    "requirements.txt": "fastapi==0.141.1\nflask\nrequests>=2.31\n",
                    "mypkg/__init__.py": "",
                    "tests/test_f.py": "def test_f(): assert True\n",
                },
            )
            d = stacks.infer_python_fallback(repo, runners_dir="contract/runners")
            self.assertEqual(d["lockfiles"], "contract/resolved-requirements.txt")
            self.assertEqual(d["resolve"]["manifest"], "requirements.txt")
            self.assertEqual(d["resolve"]["recorded"], "requirements.txt")


class PythonWithoutARepositoryLockTest(unittest.TestCase):
    """docs/adr/0156: pdm and Pipenv locks used as they are; no lock, one resolved into the contract."""

    def test_pdm_lock_is_the_lockfile_and_pdm_installs_it_checked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _write(
                Path(tmp),
                {
                    "pyproject.toml": '[project]\nname = "p"\nrequires-python = ">=3.13"\ndependencies = []\n',
                    "pdm.lock": "# This file is @generated by PDM.\n",
                    "p/__init__.py": "",
                    "tests/test_p.py": "def test_p(): assert True\n",
                },
            )
            d = stacks.infer_python_fallback(repo)
            self.assertEqual(d["lockfiles"], "pdm.lock")
            self.assertNotIn("resolve", d)
            self.assertIn("pdm install --check --frozen-lockfile", d["test_cmd"])
            self.assertIn(".venv/bin/python -m pytest tests", d["test_cmd"])
            self.assertIn("pdm install --check --frozen-lockfile", d["mutation_cmd"])
            self.assertEqual(d["toolchain"], "workbench")

    def test_pipfile_lock_is_the_lockfile_and_pipenv_deploys_it(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _write(
                Path(tmp),
                {
                    "Pipfile": '[packages]\n\n[dev-packages]\npytest = "*"\n\n[requires]\npython_version = "3.11"\n',
                    "Pipfile.lock": "{}\n",
                    "lib/__init__.py": "",
                    "tests/test_lib.py": "def test_lib(): assert True\n",
                },
            )
            d = stacks.infer_python_fallback(repo)
            self.assertEqual(d["lockfiles"], "Pipfile.lock")
            self.assertNotIn("resolve", d)
            self.assertIn("PIPENV_VENV_IN_PROJECT=1", d["test_cmd"])
            self.assertIn("pipenv install --deploy --dev", d["test_cmd"])
            self.assertIn(".venv/bin/python -m pytest tests", d["test_cmd"])
            self.assertEqual(d["toolchain"], "ghcr.io/astral-sh/uv:python3.11-trixie-slim")
            self.assertEqual(init.infer(repo)["lockfiles"], "Pipfile.lock")

    def test_src_layout_runs_pytest_with_src_on_the_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _write(
                Path(tmp),
                {
                    "pyproject.toml": '[project]\nname = "srcpkg"\ndependencies = []\n',
                    "pdm.lock": "",
                    "src/srcpkg/__init__.py": "",
                    "tests/test_s.py": "def test_s(): assert True\n",
                },
            )
            d = stacks.infer_python_fallback(repo)
            self.assertIn("env PYTHONPATH=src .venv/bin/python -m pytest", d["test_cmd"])

    def test_pipfile_without_its_lock_is_refused_naming_pipenv_lock(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _write(Path(tmp), {"Pipfile": '[packages]\nflask = "*"\n', "app_pkg/__init__.py": ""})
            with self.assertRaises(init.Undraftable) as ctx:
                init.infer(repo)
            self.assertIn("pipenv lock", str(ctx.exception))

    def test_precedence_uv_poetry_pdm_pipfile_then_requirements(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _write(
                Path(tmp),
                {
                    "pyproject.toml": '[project]\nname = "p"\n',
                    "uv.lock": "version = 1\n",
                    "poetry.lock": "package = []\n",
                    "pdm.lock": "",
                    "Pipfile": "[packages]\n",
                    "Pipfile.lock": "{}\n",
                    "requirements.txt": "requests==2.32.5\n",
                    "p/__init__.py": "",
                },
            )
            for lock in ("uv.lock", "poetry.lock", "pdm.lock", "Pipfile.lock"):
                self.assertEqual(init.infer(repo)["lockfiles"], lock)
                (repo / lock).unlink()
            self.assertEqual(init.infer(repo)["lockfiles"], "requirements.txt")

    def test_pyproject_alone_names_a_resolved_lock_in_the_contract(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _write(
                Path(tmp),
                {
                    "pyproject.toml": (
                        '[project]\nname = "bare"\nrequires-python = ">=3.11"\ndependencies = ["httpx"]\n\n'
                        '[dependency-groups]\ndev = ["pytest"]\nlint = ["ruff"]\n'
                    ),
                    "bare/__init__.py": "",
                    "tests/test_b.py": "def test_b(): assert True\n",
                },
            )
            d = stacks.infer_python_fallback(repo, runners_dir="contract/runners")
            self.assertEqual(d["lockfiles"], "contract/resolved-requirements.txt")
            self.assertEqual(d["resolve"]["manifest"], "pyproject.toml")
            self.assertEqual(d["resolve"]["groups"], ["dev", "lint"])
            self.assertEqual(d["resolve"]["python"], "3.13")
            self.assertIn("--with-requirements contract/resolved-requirements.txt", d["test_cmd"])
            self.assertIn("--with-requirements contract/resolved-requirements.txt", d["mutation_cmd"])
            self.assertIn("not one the repository pins", d["lockfiles_evidence"])

    def test_resolved_lock_follows_the_toolchain_python(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _write(
                Path(tmp),
                {"pyproject.toml": '[project]\nname = "old"\nrequires-python = "~=3.11.0"\n', "old/__init__.py": ""},
            )
            d = stacks.infer_python_fallback(repo, runners_dir="contract/runners")
            self.assertEqual(d["toolchain"], "ghcr.io/astral-sh/uv:python3.11-trixie-slim")
            self.assertEqual(d["resolve"]["python"], "3.11")

    def test_pyproject_with_nothing_to_resolve_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _write(Path(tmp), {"pyproject.toml": "[tool.ruff]\nline-length = 100\n", "x/__init__.py": ""})
            with self.assertRaises(init.Undraftable) as ctx:
                init.infer(repo)
            self.assertIn("[project]", str(ctx.exception))

    def test_unpinned_requirements_pointing_at_other_files_are_refused_by_name(self) -> None:
        for line in ("-r base.txt", "-c constraints.txt", "-e ."):
            with self.subTest(line=line), tempfile.TemporaryDirectory() as tmp:
                repo = _write(Path(tmp), {"requirements.txt": f"flask\n{line}\n", "m/__init__.py": ""})
                with self.assertRaises(init.Undraftable) as ctx:
                    init.infer(repo)
                self.assertIn(line.split()[0], str(ctx.exception))

    def test_service_lock_lives_in_the_workspace_contract(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _write(
                Path(tmp),
                {
                    "services/api/requirements.txt": "flask\n",
                    "services/api/api/__init__.py": "",
                    "services/api/tests/test_api.py": "def test_api(): assert True\n",
                    "services/web/package.json": '{"name": "web"}',
                    "services/web/package-lock.json": '{"name": "web", "lockfileVersion": 3, "packages": {}}',
                },
            )
            d = init.infer(repo, service="services/api")
            self.assertEqual(d["resolve"]["recorded"], "services/api/requirements.txt")
            self.assertEqual(d["resolve"]["lock"], d["lockfiles"])
            self.assertFalse(d["lockfiles"].startswith("services/"), d["lockfiles"])
            self.assertTrue(d["lockfiles"].endswith("/resolved-requirements.txt"), d["lockfiles"])
            self.assertIn("--with-requirements ../../", d["test_cmd"])


class PrecedenceAndProvenanceTest(unittest.TestCase):
    def test_precedence_uv_poetry_requirements_go_ts_js(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _write(
                Path(tmp),
                {
                    "pyproject.toml": '[project]\nname = "p"\n',
                    "uv.lock": "version = 1\n",
                    "poetry.lock": "package = []\n",
                    "requirements.txt": "requests==2.32.5\n",
                    "go.mod": "module example.com/m\n\ngo 1.24\n",
                    "go.sum": "",
                    "package.json": '{"name": "n"}',
                    "tsconfig.json": "{}",
                    "package-lock.json": '{"name": "n", "lockfileVersion": 3, "packages": {}}',
                    "p/__init__.py": "",
                    "src/a.ts": "export const a = 1;\n",
                    "main.go": "package main\n",
                },
            )
            self.assertEqual(init.infer(repo)["lockfiles"], "uv.lock")

            (repo / "uv.lock").unlink()
            self.assertEqual(init.infer(repo)["lockfiles"], "poetry.lock")

            (repo / "poetry.lock").unlink()
            self.assertEqual(init.infer(repo)["lockfiles"], "requirements.txt")

            (repo / "pyproject.toml").unlink()
            (repo / "requirements.txt").unlink()
            self.assertEqual(init.infer(repo)["stack"], "go")

            (repo / "go.mod").unlink()
            (repo / "go.sum").unlink()
            self.assertEqual(init.infer(repo)["stack"], "typescript")

            (repo / "tsconfig.json").unlink()
            self.assertEqual(init.infer(repo)["stack"], "javascript")

    def test_rendered_workload_env_has_provenance_and_no_make_hazards(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _write(
                Path(tmp),
                {
                    "go.mod": "module example.com/demo\n\ngo 1.24\n",
                    "go.sum": "",
                    "pkg/calc/calc.go": "package calc\n",
                },
            )
            d = init.infer(repo)
            rendered = init.render_workload_env(d, {}, "2026-11-24", "abc1234")
            values, blocks = _parse_env(rendered)
            self.assertEqual(len(values), 12)
            for key, blk in blocks.items():
                self.assertTrue(any(ln.startswith("# Provenance,") for ln in blk), key)
            for key, val in values.items():
                self.assertNotIn("$", val, key)
                self.assertNotIn("#", val, key)


if __name__ == "__main__":
    unittest.main()
