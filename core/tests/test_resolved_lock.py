"""Tests for core/resolved_lock.py, written from docs/adr/0156 §2-§4, never
from the implementation.

A resolved lock opens with a header that says lights-out resolved it, from
which manifest, when, at which commit, with which uv and for which Python,
and ends its header with `# lights-out-resolved-from: <manifest> sha256:<fp>`.
The fingerprint is the manifest's bytes for a requirements file, and for a
pyproject.toml only what uv's resolver reads. uv runs on a copy of the
manifest alone, so the repository's tree is never written. What the two
doctors say about it is ci/tests/test_doctor_resolved_lock.py.
"""

import os
import shutil
import tempfile
import unittest
from unittest import mock

from core import resolved_lock


def _repo(test, files):
    root = tempfile.mkdtemp()
    test.addCleanup(shutil.rmtree, root, True)
    for rel, text in files.items():
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
    return root


def _tree(root):
    return sorted(os.path.relpath(os.path.join(d, f), root) for d, _, fs in os.walk(root) for f in fs)


BASE = '[project]\nname = "demo"\nversion = "0.1.0"\nrequires-python = ">=3.13"\ndependencies = ["httpx>=0.27"]\n'


class FingerprintTest(unittest.TestCase):
    def fp(self, text, name="pyproject.toml"):
        return resolved_lock.fingerprint(name, text.encode())

    def test_it_is_a_sha256(self):
        self.assertRegex(self.fp(BASE), r"^sha256:[0-9a-f]{64}$")

    def test_a_requirements_file_is_fingerprinted_byte_for_byte(self):
        self.assertNotEqual(self.fp("httpx\n", "requirements.txt"), self.fp("httpx \n", "requirements.txt"))
        self.assertEqual(self.fp("httpx\n", "sub/requirements.txt"), self.fp("httpx\n", "requirements.txt"))

    def test_pyproject_changes_outside_what_uv_resolves_do_not_count(self):
        for label, other in (
            ("a comment", "# hello\n" + BASE),
            ("the version", BASE.replace('"0.1.0"', '"0.2.0"')),
            ("another tool's table", BASE + "\n[tool.ruff]\nline-length = 100\n"),
            ("the description", BASE.replace("[project]\n", '[project]\ndescription = "x"\n')),
        ):
            with self.subTest(label):
                self.assertEqual(self.fp(BASE), self.fp(other))

    def test_pyproject_changes_to_what_uv_resolves_count(self):
        for label, other in (
            ("dependencies", BASE.replace('["httpx>=0.27"]', '["httpx>=0.28"]')),
            ("requires-python", BASE.replace(">=3.13", ">=3.12")),
            ("optional-dependencies", BASE + '\n[project.optional-dependencies]\ncli = ["click"]\n'),
            ("dependency-groups", BASE + '\n[dependency-groups]\ndev = ["pytest"]\n'),
            ("tool.uv", BASE + '\n[tool.uv]\nconstraint-dependencies = ["h11<1"]\n'),
            ("dynamic", BASE.replace("[project]\n", '[project]\ndynamic = ["dependencies"]\n')),
            ("tool.poetry dependencies", BASE + '\n[tool.poetry.dependencies]\nrich = "^13"\n'),
        ):
            with self.subTest(label):
                self.assertNotEqual(self.fp(BASE), self.fp(other))


class HeaderTest(unittest.TestCase):
    def test_the_header_says_who_resolved_what_when_and_ends_with_the_mark(self):
        fp = resolved_lock.fingerprint("pyproject.toml", BASE.encode())
        text = resolved_lock.header("pyproject.toml", fp, "2026-12-30", "abc1234", "uv 0.12.13", "3.13", "")
        lines = text.splitlines()
        self.assertTrue(all(ln.startswith("#") for ln in lines))
        self.assertIn("lights-out resolved", lines[0])
        self.assertIn("not one this repository pins", lines[0])
        for word in ("2026-12-30", "abc1234", "uv 0.12.13", "3.13", "deps gate"):
            self.assertIn(word, text)
        self.assertEqual(lines[-1], f"# lights-out-resolved-from: pyproject.toml {fp}")

    def test_declared_reads_the_mark_back(self):
        fp = resolved_lock.fingerprint("requirements.txt", b"httpx\n")
        text = resolved_lock.header("svc/requirements.txt", fp, "2026-12-30", "abc", "uv", "3.13", "") + "httpx==0.28.1\n"
        self.assertEqual(resolved_lock.declared(text), ("svc/requirements.txt", fp))

    def test_a_lock_without_the_mark_declares_nothing(self):
        self.assertIsNone(resolved_lock.declared("httpx==0.28.1\n"))
        self.assertIsNone(resolved_lock.declared(""))

    def test_the_mark_counts_only_in_the_header(self):
        text = "httpx==0.28.1\n# lights-out-resolved-from: requirements.txt sha256:00\n"
        self.assertIsNone(resolved_lock.declared(text))


class ResolveTest(unittest.TestCase):
    """uv on the host or in the workbench; a manifest with nothing to fetch
    for Python 3.13, so no index is needed."""

    def setUp(self):
        if shutil.which("uv") is None:
            self.fail("uv is not on PATH: the workbench has it (workbench/Containerfile)")

    def test_a_pyproject_resolves_into_a_declared_lock_and_the_tree_is_untouched(self):
        root = _repo(self, {
            "pyproject.toml": '[project]\nname = "demo"\nversion = "0.1.0"\nrequires-python = ">=3.13"\n'
                              'dependencies = [\'tomli>=1.1; python_version < "3.11"\']\n',
            "demo/__init__.py": "",
        })
        before = _tree(root)
        text = resolved_lock.resolve(root, "pyproject.toml", "3.13", "2026-12-30", "abc1234")
        self.assertEqual(_tree(root), before)
        with open(os.path.join(root, "pyproject.toml"), "rb") as fh:
            want = ("pyproject.toml", resolved_lock.fingerprint("pyproject.toml", fh.read()))
        self.assertEqual(resolved_lock.declared(text), want)
        self.assertIn("abc1234", text)
        self.assertNotIn("tomli", "".join(ln for ln in text.splitlines() if not ln.startswith("#")))

    def test_a_requirements_file_in_a_service_is_recorded_from_the_repository_root(self):
        root = _repo(self, {"services/api/requirements.txt": 'tomli>=1.1; python_version < "3.11"\n'})
        text = resolved_lock.resolve(root, "services/api/requirements.txt", "3.13", "2026-12-30", "abc")
        self.assertEqual(resolved_lock.declared(text)[0], "services/api/requirements.txt")

    def test_what_uv_refuses_is_unresolvable_with_uv_s_error(self):
        root = _repo(self, {"requirements.txt": "flask >=< 2\n"})
        with self.assertRaises(resolved_lock.Unresolvable) as ctx:
            resolved_lock.resolve(root, "requirements.txt", "3.13", "2026-12-30", "abc")
        self.assertIn("uv could not resolve requirements.txt", str(ctx.exception))
        self.assertIn("==", str(ctx.exception), "the fix is named")

    def test_without_uv_it_is_unresolvable_and_says_so(self):
        root = _repo(self, {"requirements.txt": "flask\n"})
        empty = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, empty, True)
        with mock.patch.dict(os.environ, {"PATH": empty}):
            with self.assertRaises(resolved_lock.Unresolvable) as ctx:
                resolved_lock.resolve(root, "requirements.txt", "3.13", "2026-12-30", "abc")
        self.assertIn("uv", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
