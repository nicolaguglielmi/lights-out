# SPDX-License-Identifier: Apache-2.0
"""The tree docs/adr/0144 describes is the tree that is checked in: the pinned,
vendored tdd skill, its credit, the two coding roles' SKILLS= and every
profile's switch. Written from the ADR. It lives under ci/tests/ because it
names the upstream's code host, which ci/vendor-free.sh keeps out of core/.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

from core import role_prompt

ROOT = Path(__file__).resolve().parents[2]
MODULE = ROOT / "core" / "role_prompt.py"


class RealUpstreamMarkerTests(unittest.TestCase):
    def pin(self, **header: str) -> role_prompt.Pin:
        return role_prompt.Pin(
            path=Path("third_party/acme/PIN"),
            header={"repo": "x", "tag": "t", "commit": "0" * 40, "date": "d", "license": "MIT", **header},
            files={"a.md": "0" * 64},
        )

    def test_marker_is_the_adr_line_for_the_real_upstream(self) -> None:
        pin = self.pin(
            repo="https://github.com/mattpocock/skills",
            commit="d1478fcb140db0b93c0c8df17bcfd311844749d0",
        )
        self.assertEqual(
            role_prompt.marker(pin, "skills/engineering/tdd/SKILL.md"),
            "[reference: github.com/mattpocock/skills@d1478fcb skills/engineering/tdd/SKILL.md, MIT, unmodified; "
            "the instructions above override it]",
        )


class RealTreeTests(unittest.TestCase):
    """The tree ADR 0144 describes is the tree that is checked in."""

    UPSTREAM = "https://github.com/mattpocock/skills"
    COMMIT = "d1478fcb140db0b93c0c8df17bcfd311844749d0"
    VENDOR_DIR = ROOT / "third_party" / "mattpocock-skills"
    TDD = "skills/engineering/tdd/"
    TDD_FILES = {TDD + "SKILL.md", TDD + "tests.md", TDD + "mocking.md"}
    SKILL_PATHS = {"third_party/mattpocock-skills/" + p for p in TDD_FILES}

    def pin(self) -> role_prompt.Pin:
        return role_prompt.parse_pin(self.VENDOR_DIR / "PIN")

    @staticmethod
    def role_skills(role: str) -> list[str]:
        text = (ROOT / "roles" / role / "role.env").read_text(encoding="utf-8")
        found = re.findall(r'(?m)^SKILLS=["\']?([^"\'\n]*)["\']?\s*$', text)
        return found[-1].split() if found else []

    def test_the_pin_verifies(self) -> None:
        self.assertIsNone(role_prompt.verify_pin(self.pin()))

    def test_the_cli_verifies_every_pin_in_the_tree(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(MODULE), "verify"], cwd=ROOT, env={"PATH": os.environ.get("PATH", "")},
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_the_pin_names_the_release_the_adr_pins(self) -> None:
        header = self.pin().header
        self.assertEqual(header["repo"], self.UPSTREAM)
        self.assertEqual(header["tag"], "v1.3.2")
        self.assertEqual(header["commit"], self.COMMIT)
        self.assertEqual(header["date"], "2026-10-29")
        self.assertEqual(header["license"], "MIT")

    def test_the_pin_lists_the_licence_and_the_three_tdd_files_and_every_vendored_file(self) -> None:
        listed = set(self.pin().files)
        self.assertEqual(listed, self.TDD_FILES | {"LICENSE"})
        on_disk = {
            p.relative_to(self.VENDOR_DIR).as_posix() for p in self.VENDOR_DIR.rglob("*") if p.is_file()
        } - {"PIN", "README.md"}
        self.assertEqual(on_disk, listed, "every vendored file is in the PIN; only PIN and README.md are ours")

    def test_the_licence_is_the_upstream_mit_text(self) -> None:
        text = (self.VENDOR_DIR / "LICENSE").read_text(encoding="utf-8")
        self.assertIn("MIT License", text)
        self.assertIn("Copyright (c) 2026 Matt Pocock", text)

    def test_the_readme_states_origin_author_unmodified_and_the_bump(self) -> None:
        text = (self.VENDOR_DIR / "README.md").read_text(encoding="utf-8")
        for needle in ("github.com/mattpocock/skills", "Matt Pocock", "unmodified", "v1.3.2", self.COMMIT):
            self.assertIn(needle, text)
        self.assertRegex(text.lower(), r"bump")

    def test_notice_names_the_project_the_author_and_the_licence(self) -> None:
        text = (ROOT / "NOTICE").read_text(encoding="utf-8")
        for needle in ("mattpocock/skills", "Matt Pocock", "MIT", "third_party/mattpocock-skills"):
            self.assertIn(needle, text)

    def test_the_two_coding_roles_name_the_tdd_files_and_the_pin_lists_each(self) -> None:
        listed = {"third_party/mattpocock-skills/" + rel for rel in self.pin().files}
        for role in ("dev-worker", "test-reviewer"):
            with self.subTest(role=role):
                skills = self.role_skills(role)
                self.assertEqual(set(skills), self.SKILL_PATHS)
                self.assertEqual(len(skills), len(set(skills)))
                self.assertLessEqual(set(skills), listed)

    def test_only_the_two_coding_roles_name_skills(self) -> None:
        for env in sorted((ROOT / "roles").glob("*/role.env")):
            role = env.parent.name
            with self.subTest(role=role):
                if role in ("dev-worker", "test-reviewer"):
                    continue
                self.assertEqual(self.role_skills(role), [], f"{role} must not name skills (ADR 0144 §5)")
                self.assertEqual(role_prompt.compose_role(ROOT, role, {"ROLE_SKILLS": "on"}), None)

    def test_composed_files_is_the_union_of_the_two_roles_skills(self) -> None:
        self.assertEqual(role_prompt.composed_files(ROOT), self.SKILL_PATHS)

    def test_every_profile_ships_the_switch_off(self) -> None:
        for level in ("l0", "l1", "l2", "l3"):
            with self.subTest(profile=level):
                text = (ROOT / "profiles" / f"{level}.env").read_text(encoding="utf-8")
                settings = re.findall(r"(?m)^ROLE_SKILLS=(.*)$", text)
                self.assertEqual(settings, ["off"], f"profiles/{level}.env must set ROLE_SKILLS=off exactly once")

    def test_each_coding_role_has_a_headless_preamble(self) -> None:
        for role in ("dev-worker", "test-reviewer"):
            with self.subTest(role=role):
                text = (ROOT / "roles" / role / "skills.md").read_text(encoding="utf-8").lower()
                self.assertRegex(text, r"above[^.]*(win|override|prevail)|(win|override|prevail)[^.]*above")
                self.assertRegex(text, r"no (person|user|human)[^.]*answer")
                self.assertIn("skill tool", text)
                self.assertIn("sub-agent", text)

    def test_the_dev_worker_preamble_keeps_glossary_inside_scope_and_refactoring_out(self) -> None:
        text = (ROOT / "roles" / "dev-worker" / "skills.md").read_text(encoding="utf-8")
        self.assertIn("GLOSSARY.md", text)
        self.assertIn("Scope", text)
        self.assertRegex(text.lower(), r"refactor\w* [^.]*out of scope")

    def test_dev_worker_on_starts_with_the_prompt_unchanged_then_the_preamble_then_the_three_files(self) -> None:
        prompt = (ROOT / "roles" / "dev-worker" / "prompt.md").read_text(encoding="utf-8")
        preamble = (ROOT / "roles" / "dev-worker" / "skills.md").read_text(encoding="utf-8")
        text = role_prompt.compose_role(ROOT, "dev-worker", {"ROLE_SKILLS": "on"})
        self.assertIsNotNone(text)
        self.assertTrue(text.startswith(prompt))
        at = text.find(preamble, len(prompt))
        self.assertNotEqual(at, -1)
        self.assertEqual(text[len(prompt):at].strip(), "")
        pos = at + len(preamble)
        for rel in sorted(self.TDD_FILES, key=lambda r: self.role_skills("dev-worker").index("third_party/mattpocock-skills/" + r)):
            body = (self.VENDOR_DIR / rel).read_text(encoding="utf-8")
            marker = (
                f"[reference: github.com/mattpocock/skills@d1478fcb {rel}, MIT, unmodified; "
                "the instructions above override it]"
            )
            piece = marker + "\n\n" + body
            nxt = text.find(piece, pos)
            self.assertNotEqual(nxt, -1, f"{rel} not composed in SKILLS= order")
            self.assertEqual(text[pos:nxt].strip(), "")
            pos = nxt + len(piece)
        self.assertEqual(text[pos:].strip(), "")

    def test_the_tdd_marker_is_the_line_the_adr_prints(self) -> None:
        text = role_prompt.compose_role(ROOT, "dev-worker", {"ROLE_SKILLS": "on"})
        self.assertIn(
            "[reference: github.com/mattpocock/skills@d1478fcb skills/engineering/tdd/SKILL.md, MIT, unmodified; "
            "the instructions above override it]\n\n",
            text,
        )

    def test_test_reviewer_on_starts_with_its_prompt_unchanged(self) -> None:
        prompt = (ROOT / "roles" / "test-reviewer" / "prompt.md").read_text(encoding="utf-8")
        text = role_prompt.compose_role(ROOT, "test-reviewer", {"ROLE_SKILLS": "on"})
        self.assertTrue(text.startswith(prompt))
        self.assertIn("mattpocock/skills@d1478fcb", text)

    def test_off_gives_the_prompt_file_unchanged_for_every_role(self) -> None:
        for prompt in sorted((ROOT / "roles").glob("*/prompt.md")):
            role = prompt.parent.name
            with self.subTest(role=role):
                self.assertEqual(role_prompt.instruction(ROOT, role, {}), prompt.read_text(encoding="utf-8"))
                self.assertEqual(role_prompt.instruction(ROOT, role, {"ROLE_SKILLS": "off"}), prompt.read_text(encoding="utf-8"))
                self.assertIsNone(role_prompt.compose_role(ROOT, role, {"ROLE_SKILLS": "off"}))

    def test_map_exclude_risk_and_the_two_free_scans_know_third_party(self) -> None:
        makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
        exclude = re.search(r"(?m)^MAP_EXCLUDE\s*:?=(.*)$", makefile)
        self.assertIsNotNone(exclude)
        self.assertIn("third_party/*/skills/*", exclude.group(1).split())
        merge_env = (ROOT / "policy" / "merge.env").read_text(encoding="utf-8")
        platform = re.search(r"(?m)^RISK_HIGH_PLATFORM=(.*)$", merge_env)
        self.assertIsNotNone(platform)
        self.assertIn("third_party/*", platform.group(1).split(":"))
        for script in ("model-free.sh", "app-free.sh"):
            with self.subTest(script=script):
                text = (ROOT / "ci" / script).read_text(encoding="utf-8")
                loop = re.search(r"(?m)^for d in (.*); do$", text)
                self.assertIsNotNone(loop)
                self.assertIn("third_party", loop.group(1).split(), "the script must require the tree to exist")
                self.assertRegex(text, r"(?m)^hits=\$\(grep [^\n]*\bthird_party\b", "the script must scan the tree")


if __name__ == "__main__":
    unittest.main()
