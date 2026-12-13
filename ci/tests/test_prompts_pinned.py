# SPDX-License-Identifier: Apache-2.0
"""Tests for the pinned-text extension of ci/checks/prompts.py, written from
docs/adr/0144 §3 and §6 (as amended: PINs under third_party/ and adapters/,
word scan only for the pinned files a role's SKILLS= composes, '#' header
comments), never from the implementation.

Every tree is a temporary directory. The one assertion about the real tree is
that it is clean, and that the exception for the word "spec" is needed there.
"""

from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ci.checks import prompts

ROOT = Path(__file__).resolve().parents[2]

# Gate names as gates/*.sh has them; "spec" is gates/spec.sh (ADR 0144 Context).
GATES = ["mutation", "risk", "sast", "spec", "test-proof"]
TARGETS = ["ci", "help", "test"]

HEADER = "repo=https://example.com/acme/skills\ntag=v1\ncommit=" + "0" * 40 + "\ndate=2026-01-02\nlicense=MIT\n"


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


class Tree(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.rules = prompts.build_rules(GATES, TARGETS)

    def pin(self, files: dict[str, str], name: str = "x", top: str = "third_party",
            bad_hash: str | None = None, header: str = HEADER) -> Path:
        """Vendor FILES under TOP/NAME with a PIN; BAD_HASH replaces the first file's digest."""
        base = self.root / top / name
        lines = []
        for i, (rel, text) in enumerate(files.items()):
            write(base / rel, text)
            lines.append(f"{bad_hash if (bad_hash and i == 0) else sha(text)}  {rel}\n")
        write(base / "PIN", header + "\n" + "".join(lines))
        return base

    def name_in_skills(self, *paths: str, role: str = "dev-worker") -> None:
        write(self.root / "roles" / role / "role.env", "THINKING=high\n" + f'SKILLS="{" ".join(paths)}"\n')

    def scan(self) -> list[str]:
        return prompts.scan_pinned(self.root, self.rules)


class ComposedPinnedTextTests(Tree):
    def test_a_composed_pinned_file_naming_mutation_is_a_finding(self) -> None:
        self.pin({"x.md": "Run the mutation suite before you stop.\n"})
        self.name_in_skills("third_party/x/x.md")
        findings = self.scan()
        self.assertEqual(len(findings), 1, findings)
        self.assertIn("third_party/x/x.md", findings[0])
        self.assertIn('"mutation"', findings[0])

    def test_the_words_the_adr_names_are_findings_in_composed_pinned_text(self) -> None:
        # ADR 0144 §3: a bump that brings in "mutation" or "gate" fails ./go ci.
        for body, word in (
            ("Run the mutation suite.\n", "mutation"),
            ("A gate decides.\n", "gate"),
            ("Then run ./go ci to see.\n", "./go ci"),
            ("Scan with gitleaks.\n", "gitleaks"),
        ):
            with self.subTest(word=word):
                self.pin({"x.md": body})
                self.name_in_skills("third_party/x/x.md")
                findings = self.scan()
                self.assertEqual(len(findings), 1, findings)
                self.assertIn(f'"{word}"', findings[0])

    def test_clean_composed_pinned_text_is_no_finding(self) -> None:
        self.pin({"x.md": "Write the test first. Watch it fail. Then get it to pass.\n"})
        self.name_in_skills("third_party/x/x.md")
        self.assertEqual(self.scan(), [])

    def test_the_same_file_no_role_names_is_not_word_scanned(self) -> None:
        self.pin({"x.md": "Run the mutation suite before you stop.\n"})
        self.assertEqual(self.scan(), [], "no roles/*/role.env names it")
        self.name_in_skills("third_party/other/y.md")
        self.assertEqual(self.scan(), [], "a role names some other file")

    def test_a_file_a_role_names_is_scanned_wherever_the_role_is(self) -> None:
        self.pin({"x.md": "Run the mutation suite.\n"})
        self.name_in_skills("third_party/x/x.md", role="test-reviewer")
        self.assertEqual(len(self.scan()), 1)

    def test_only_the_named_file_of_a_pin_is_scanned(self) -> None:
        self.pin({"clean.md": "Write the test first.\n", "dirty.md": "Run the mutation suite.\n"})
        self.name_in_skills("third_party/x/clean.md")
        self.assertEqual(self.scan(), [])
        self.name_in_skills("third_party/x/clean.md", "third_party/x/dirty.md")
        findings = self.scan()
        self.assertEqual(len(findings), 1)
        self.assertIn("third_party/x/dirty.md", findings[0])

    def test_a_non_md_file_no_role_names_is_not_word_scanned(self) -> None:
        # The upstream LICENSE is pinned and hashed, never word-scanned.
        self.pin({"LICENSE": "mutation gate ./go ci gitleaks make\n", "x.md": "Write the test first.\n"})
        self.name_in_skills("third_party/x/x.md")
        self.assertEqual(self.scan(), [])

    def test_a_non_md_file_a_role_composes_is_word_scanned(self) -> None:
        # §3: every pinned file a role's SKILLS= composes, not only .md ones.
        self.pin({"notes.txt": "Run the mutation suite.\n"})
        self.name_in_skills("third_party/x/notes.txt")
        findings = self.scan()
        self.assertEqual(len(findings), 1, findings)
        self.assertIn("third_party/x/notes.txt", findings[0])

    def test_findings_name_paths_relative_to_the_repository_root(self) -> None:
        self.pin({"x.md": "Run the mutation suite.\n"})
        self.name_in_skills("third_party/x/x.md")
        for finding in self.scan():
            self.assertNotIn(str(self.root), finding)


class SpecWordTests(Tree):
    BODY = "Write the spec as a test, then see it fail.\n"

    def test_spec_is_allowed_in_a_composed_pinned_file(self) -> None:
        self.pin({"x.md": self.BODY})
        self.name_in_skills("third_party/x/x.md")
        self.assertEqual(self.scan(), [])

    def test_spec_is_still_banned_in_roles_text(self) -> None:
        self.assertEqual(prompts.check_text(self.BODY, self.rules), "spec")

    def test_the_pinned_rules_are_the_rules_without_spec_and_nothing_else(self) -> None:
        pinned = prompts.pinned_rules(self.rules)
        self.assertNotIn("spec", [r[0] for r in pinned])
        self.assertEqual([r for r in self.rules if r[0] != "spec"], pinned)
        self.assertIn("mutation", [r[0] for r in pinned])
        self.assertIn("gate", [r[0] for r in pinned])

    def test_spec_next_to_a_banned_word_is_still_a_finding(self) -> None:
        self.pin({"x.md": self.BODY + "Then run the mutation suite.\n"})
        self.name_in_skills("third_party/x/x.md")
        findings = self.scan()
        self.assertEqual(len(findings), 1, findings)
        self.assertIn('"mutation"', findings[0])

    def test_the_fixture_gate_names_are_real_gates(self) -> None:
        stems = {p.stem for p in (ROOT / "gates").glob("*.sh")}
        self.assertLessEqual({"spec", "mutation", "risk", "sast"}, stems)


class HashTests(Tree):
    def test_a_hash_mismatch_is_a_finding_naming_the_file(self) -> None:
        self.pin({"x.md": "Write the test first.\n"}, bad_hash="f" * 64)
        findings = self.scan()
        self.assertEqual(len(findings), 1, findings)
        self.assertIn("third_party/x/x.md", findings[0])
        self.assertNotIn(str(self.root), findings[0])

    def test_a_hash_mismatch_is_a_finding_even_when_no_role_names_the_file(self) -> None:
        self.pin({"x.md": "Write the test first.\n"}, bad_hash="f" * 64)
        self.assertEqual(len(self.scan()), 1)

    def test_a_hash_mismatch_in_a_non_md_file_is_a_finding(self) -> None:
        self.pin({"LICENSE": "MIT\n"}, bad_hash="f" * 64)
        self.assertEqual(len(self.scan()), 1)

    def test_a_file_edited_after_pinning_is_a_finding(self) -> None:
        base = self.pin({"x.md": "Write the test first.\n"})
        (base / "x.md").write_text("Write the test first. Edited.\n", encoding="utf-8")
        findings = self.scan()
        self.assertEqual(len(findings), 1, findings)
        self.assertIn("third_party/x/x.md", findings[0])

    def test_a_listed_file_that_is_missing_is_a_finding(self) -> None:
        base = self.pin({"x.md": "Write the test first.\n", "LICENSE": "MIT\n"})
        (base / "LICENSE").unlink()
        findings = self.scan()
        self.assertEqual(len(findings), 1, findings)
        self.assertIn("LICENSE", findings[0])

    def test_a_malformed_pin_is_a_finding_not_a_crash(self) -> None:
        write(self.root / "third_party" / "x" / "PIN", "repo=r\n")
        findings = self.scan()
        self.assertEqual(len(findings), 1, findings)
        self.assertIn("third_party/x/PIN", findings[0])

    def test_a_pin_under_adapters_with_a_bad_hash_is_a_finding(self) -> None:
        self.pin({"x.md": "Write the test first.\n"}, name="sre", top="adapters", bad_hash="f" * 64)
        findings = self.scan()
        self.assertEqual(len(findings), 1, findings)
        self.assertIn("adapters/sre/x.md", findings[0])

    def test_a_pin_under_adapters_with_good_hashes_is_no_finding(self) -> None:
        self.pin({"x.md": "Write the test first.\n", "LICENSE": "MIT\n"}, name="sre", top="adapters")
        self.assertEqual(self.scan(), [])

    def test_pinned_text_an_adapter_appends_is_hash_checked_not_word_scanned(self) -> None:
        # §3: no role's SKILLS= names it, so it never reaches a role's prompt.
        self.pin({"x.md": "Run the mutation suite and the gate.\n"}, name="sre", top="adapters")
        self.assertEqual(self.scan(), [])

    def test_header_comments_in_a_pin_do_not_make_it_a_finding(self) -> None:
        self.pin({"x.md": "Write the test first.\n"}, header="# vendored by hand\n" + HEADER + "# end of header\n")
        self.assertEqual(self.scan(), [])

    def test_every_pin_is_checked_and_each_problem_is_reported(self) -> None:
        self.pin({"a.md": "Run the mutation suite.\n"}, name="one")
        self.name_in_skills("third_party/one/a.md")
        self.pin({"b.md": "Write the test first.\n"}, name="two", bad_hash="f" * 64)
        self.pin({"c.md": "Write the test first.\n"}, name="sre", top="adapters", bad_hash="e" * 64)
        findings = self.scan()
        self.assertEqual(len(findings), 3, findings)
        for needle in ("third_party/one/a.md", "third_party/two/b.md", "adapters/sre/c.md"):
            self.assertTrue(any(needle in f for f in findings), f"{needle} missing from {findings}")

    def test_a_tree_with_no_pin_has_no_finding(self) -> None:
        self.assertEqual(self.scan(), [])
        (self.root / "third_party").mkdir()
        self.assertEqual(self.scan(), [])


class SelfTestCanFailTests(Tree):
    """A gate that cannot fail is not a gate (ADR 0144 §6): the planted inputs must be caught."""

    def test_the_pinned_self_test_passes_when_the_check_works(self) -> None:
        self.assertIsNone(prompts.pinned_self_test(self.rules))

    def test_it_fails_when_the_scan_sees_nothing(self) -> None:
        with mock.patch.object(prompts, "scan_pinned", return_value=[]):
            msg = prompts.pinned_self_test(self.rules)
        self.assertIsNotNone(msg)
        self.assertIn("mutation", msg)

    def test_it_fails_when_a_hash_mismatch_cannot_be_seen(self) -> None:
        with mock.patch.object(prompts.role_prompt, "verify_pin", lambda pin: None):
            msg = prompts.pinned_self_test(self.rules)
        self.assertIsNotNone(msg)
        self.assertRegex(msg.lower(), r"hash|sha256|mismatch")


class JudgeTests(unittest.TestCase):
    """The whole check on a small tree: roles/*/*.md, then the pinned text."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        write(self.root / "roles" / "dev-worker" / "prompt.md", "Read the ticket. Change only what it asks for.\n")
        write(self.root / "roles" / "dev-worker" / "skills.md", "The prompt above wins. Do the smallest change.\n")
        write(self.root / "roles" / "dev-worker" / "role.env", "THINKING=high\n")
        # Every hand tool is named by some gate, so there is no drift to report.
        write(self.root / "gates" / "spec.sh", "#!/bin/sh\n# " + " ".join(prompts.HAND_TOOLS) + "\n")
        write(self.root / "gates" / "mutation.sh", "#!/bin/sh\n")
        patcher = mock.patch.object(prompts, "read_make_targets", return_value=["ci", "help"])
        patcher.start()
        self.addCleanup(patcher.stop)

    def vendor(self, body: str, name: str = "x", top: str = "third_party", named: bool = True, bad_hash: bool = False) -> None:
        digest = "f" * 64 if bad_hash else sha(body)
        write(self.root / top / name / "x.md", body)
        write(self.root / top / name / "PIN", HEADER + "\n" + f"{digest}  x.md\n")
        if named:
            write(self.root / "roles" / "dev-worker" / "role.env", f'THINKING=high\nSKILLS="{top}/{name}/x.md"\n')

    def test_a_clean_tree_is_go(self) -> None:
        self.assertEqual(prompts.judge(self.root), ("", True))

    def test_a_clean_tree_with_composed_pinned_text_is_go(self) -> None:
        self.vendor("Write the test first. Watch it fail.\n")
        self.assertEqual(prompts.judge(self.root), ("", True))

    def test_spec_is_banned_in_a_roles_file(self) -> None:
        write(self.root / "roles" / "dev-worker" / "prompt.md", "Read the spec. Change only what it asks for.\n")
        text, ok = prompts.judge(self.root)
        self.assertFalse(ok)
        self.assertIn('roles/dev-worker/prompt.md names "spec"', text)

    def test_spec_is_banned_in_the_preamble_too(self) -> None:
        write(self.root / "roles" / "dev-worker" / "skills.md", "The prompt above wins. Write the spec.\n")
        text, ok = prompts.judge(self.root)
        self.assertFalse(ok)
        self.assertIn('roles/dev-worker/skills.md names "spec"', text)

    def test_the_preamble_is_judged_like_any_roles_file(self) -> None:
        write(self.root / "roles" / "dev-worker" / "skills.md", "Run the mutation suite.\n")
        text, ok = prompts.judge(self.root)
        self.assertFalse(ok)
        self.assertIn('roles/dev-worker/skills.md names "mutation"', text)

    def test_spec_is_allowed_in_composed_pinned_text(self) -> None:
        self.vendor("Write the spec as a test.\n")
        self.assertEqual(prompts.judge(self.root), ("", True))

    def test_a_composed_pinned_file_naming_mutation_fails_the_check(self) -> None:
        self.vendor("Run the mutation suite.\n")
        text, ok = prompts.judge(self.root)
        self.assertFalse(ok)
        self.assertIn("third_party/x/x.md", text.splitlines()[0])
        self.assertIn("mutation", text.splitlines()[0])

    def test_the_same_file_no_role_names_passes(self) -> None:
        self.vendor("Run the mutation suite.\n", named=False)
        self.assertEqual(prompts.judge(self.root), ("", True))

    def test_a_hash_mismatch_fails_the_check(self) -> None:
        self.vendor("Write the test first.\n", bad_hash=True)
        text, ok = prompts.judge(self.root)
        self.assertFalse(ok)
        self.assertIn("third_party/x/x.md", text.splitlines()[0])

    def test_a_hash_mismatch_under_adapters_fails_the_check(self) -> None:
        self.vendor("Write the test first.\n", name="sre", top="adapters", named=False, bad_hash=True)
        text, ok = prompts.judge(self.root)
        self.assertFalse(ok)
        self.assertIn("adapters/sre/x.md", text.splitlines()[0])

    def test_the_check_refuses_when_its_own_pinned_self_test_cannot_fail(self) -> None:
        with mock.patch.object(prompts, "scan_pinned", return_value=[]):
            text, ok = prompts.judge(self.root)
        self.assertFalse(ok)
        self.assertIn("mutation", text)


class RealTreeTests(unittest.TestCase):
    def rules(self) -> list[tuple[str, str, bool]]:
        gates = sorted(p.stem for p in (ROOT / "gates").glob("*.sh") if p.stem != "test")
        return prompts.build_rules(gates, TARGETS)

    def test_the_real_pinned_text_passes_the_check(self) -> None:
        self.assertEqual(prompts.scan_pinned(ROOT, self.rules()), [])

    def test_the_real_pinned_self_test_passes(self) -> None:
        self.assertIsNone(prompts.pinned_self_test(self.rules()))

    def test_the_spec_exception_is_what_lets_the_real_tdd_skill_through(self) -> None:
        # ADR 0144 Context: tdd/SKILL.md says "the spec", and spec is gates/spec.sh.
        text = (ROOT / "third_party" / "mattpocock-skills" / "skills" / "engineering" / "tdd" / "SKILL.md").read_text(encoding="utf-8")
        self.assertEqual(prompts.check_text(text, self.rules()), "spec")
        self.assertIsNone(prompts.check_text(text, prompts.pinned_rules(self.rules())))


if __name__ == "__main__":
    unittest.main()
