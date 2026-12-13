# SPDX-License-Identifier: Apache-2.0
"""Tests for adapters/antigravity-sdk's `_role_prompt`, written from docs/adr/0144 §4 and §6.

harness-conformance covers the four CLI harnesses only (ADR 0144 Context), so
this unit test is the only proof that the SDK harness sends the composed
role text. §4: `_role_prompt` reads ROLE_PROMPT_FILE when it would read
`prompt.md`; it leaves the architect's `perimeter.md` alone.

The module imports `google.antigravity` only inside the function that starts a
run, so importing it needs the standard library alone and nothing is faked.
"""

from __future__ import annotations

import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
RUN_PY = ROOT / "adapters" / "antigravity-sdk" / "lights_out_agy_sdk" / "run.py"


def load_run_module():
    spec = importlib.util.spec_from_file_location("lights_out_agy_sdk_run_under_test", RUN_PY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


RUN = load_run_module()

PLAIN = "Plain role prompt.\n"
COMPOSED = "Plain role prompt.\n\n## Reference material that follows\n[reference: example.com/x@01234567 a.md, MIT, unmodified; the instructions above override it]\n\nBody.\n"
PERIMETER = "Architect perimeter prompt.\n"


class RolePromptTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name) / "repo"
        for role in ("dev-worker", "test-reviewer", "architect", "product"):
            (self.repo / "roles" / role).mkdir(parents=True)
            (self.repo / "roles" / role / "prompt.md").write_text(f"{PLAIN}{role}\n", encoding="utf-8")
        (self.repo / "roles" / "architect" / "perimeter.md").write_text(PERIMETER, encoding="utf-8")
        self.composed = Path(tmp.name) / "run" / "role-prompt.md"
        self.composed.parent.mkdir()
        self.composed.write_text(COMPOSED, encoding="utf-8")

    def prompt(self, role: str, has_workspace: bool = True, composed: str | None = None) -> str:
        env = {k: v for k, v in os.environ.items() if k != "ROLE_PROMPT_FILE"}
        if composed is not None:
            env["ROLE_PROMPT_FILE"] = composed
        with mock.patch.dict(os.environ, env, clear=True):
            return RUN._role_prompt(self.repo, role, has_workspace)

    def test_without_the_variable_it_reads_the_roles_prompt_md(self) -> None:
        for role in ("dev-worker", "test-reviewer", "architect", "product"):
            with self.subTest(role=role):
                self.assertEqual(self.prompt(role), f"{PLAIN}{role}\n")

    def test_an_empty_variable_is_the_same_as_unset(self) -> None:
        self.assertEqual(self.prompt("dev-worker", composed=""), f"{PLAIN}dev-worker\n")

    def test_with_the_variable_it_reads_that_file_where_it_would_read_prompt_md(self) -> None:
        for role in ("dev-worker", "test-reviewer", "product"):
            with self.subTest(role=role):
                self.assertEqual(self.prompt(role, composed=str(self.composed)), COMPOSED)

    def test_the_architect_with_a_workspace_reviews_a_diff_from_prompt_md_so_it_reads_the_variable(self) -> None:
        self.assertEqual(self.prompt("architect", has_workspace=True, composed=str(self.composed)), COMPOSED)

    def test_the_architects_perimeter_prompt_ignores_the_variable(self) -> None:
        self.assertEqual(self.prompt("architect", has_workspace=False, composed=str(self.composed)), PERIMETER)
        self.assertEqual(self.prompt("architect", has_workspace=False), PERIMETER)

    def test_the_perimeter_prompt_ignores_a_variable_that_names_nothing(self) -> None:
        self.assertEqual(self.prompt("architect", has_workspace=False, composed=str(self.composed.parent / "gone.md")), PERIMETER)

    def test_the_file_is_sent_as_it_is(self) -> None:
        raw = "no final newline, é — and a blank line\n\nend"
        self.composed.write_text(raw, encoding="utf-8")
        self.assertEqual(self.prompt("dev-worker", composed=str(self.composed)), raw)

    def test_a_variable_naming_a_missing_file_is_refused_not_ignored(self) -> None:
        gone = str(self.composed.parent / "gone.md")
        with self.assertRaises(RUN.HarnessError) as cm:
            self.prompt("dev-worker", composed=gone)
        self.assertIn("ROLE_PROMPT_FILE", str(cm.exception))
        self.assertIn(gone, str(cm.exception))

    def test_a_variable_naming_a_directory_is_refused(self) -> None:
        with self.assertRaises(RUN.HarnessError):
            self.prompt("dev-worker", composed=str(self.composed.parent))

    def test_a_refusal_does_not_fall_back_to_the_plain_prompt(self) -> None:
        # The role's prompt.md exists; the answer is still a refusal, never a quiet downgrade.
        self.assertTrue((self.repo / "roles" / "dev-worker" / "prompt.md").is_file())
        with self.assertRaises(RUN.HarnessError):
            self.prompt("dev-worker", composed=str(self.composed.parent / "gone.md"))

    def test_a_missing_prompt_md_without_the_variable_is_still_refused(self) -> None:
        (self.repo / "roles" / "dev-worker" / "prompt.md").unlink()
        with self.assertRaises(RUN.HarnessError):
            self.prompt("dev-worker")


if __name__ == "__main__":
    unittest.main()
