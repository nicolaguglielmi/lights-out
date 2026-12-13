# SPDX-License-Identifier: Apache-2.0
"""Tests for core/role_prompt.py, written from docs/adr/0144 §2 to §6 (as amended
for §3: header comments, PINs under adapters/), never from the implementation.

Every fixture is a fake repository root in a temporary directory:
roles/<role>/{prompt.md,skills.md,role.env} and third_party/<x>/{PIN,LICENSE,...}.
The real roles are only read by RealTreeTests, which proves the tree the ADR
describes is the tree that is checked in.

What the ADR leaves open is deliberately not asserted: the whitespace between
the composed sections (§4 fixes their order and, for a vendored file, the
marker line, one blank line, then the file).
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from core import role_prompt
from core.role_prompt import RolePromptError

ROOT = Path(__file__).resolve().parents[2]
MODULE = ROOT / "core" / "role_prompt.py"

REPO_URL = "https://example.com/acme/skills"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
HEADER = {
    "repo": REPO_URL,
    "tag": "v9.9.9",
    "commit": COMMIT,
    "date": "2026-01-02",
    "license": "MIT",
}

PROMPT = "You are the dev-worker.\nDo the ticket.\n"
PREAMBLE = "## Reference material that follows\nThe prompt above wins.\n"
LICENSE_BYTES = b"MIT License\n\nCopyright (c) 2026 Acme\n"
A_BYTES = "# Alpha\nUse café — not tea.\n".encode("utf-8")
B_BYTES = b"# Beta\nSecond file, no trailing newline"
VENDORED = {"LICENSE": LICENSE_BYTES, "a.md": A_BYTES, "sub/b.md": B_BYTES}
SKILLS = "third_party/acme/a.md third_party/acme/sub/b.md"

MARK_A = (
    "[reference: example.com/acme/skills@01234567 a.md, MIT, unmodified; "
    "the instructions above override it]"
)
MARK_B = (
    "[reference: example.com/acme/skills@01234567 sub/b.md, MIT, unmodified; "
    "the instructions above override it]"
)
PIECES = [
    PROMPT,
    PREAMBLE,
    MARK_A + "\n\n" + A_BYTES.decode("utf-8"),
    MARK_B + "\n\n" + B_BYTES.decode("utf-8"),
]


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write(path: Path, data: bytes | str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
    return path


def pin_text(files: dict[str, bytes], header: dict[str, str] | None = None) -> str:
    head = "".join(f"{k}={v}\n" for k, v in {**HEADER, **(header or {})}.items())
    return head + "\n" + "".join(f"{sha(data)}  {rel}\n" for rel, data in files.items())


def make_vendor(root: Path, name: str = "acme", files: dict[str, bytes] | None = None,
                header: dict[str, str] | None = None, top: str = "third_party") -> Path:
    files = VENDORED if files is None else files
    base = root / top / name
    for rel, data in files.items():
        write(base / rel, data)
    write(base / "PIN", pin_text(files, header))
    return base


def make_role(root: Path, role: str = "dev-worker", skills: str | None = None,
              prompt: str = PROMPT, preamble: str | None = PREAMBLE) -> Path:
    d = root / "roles" / role
    write(d / "prompt.md", prompt)
    if preamble is not None:
        write(d / "skills.md", preamble)
    env = "THINKING=high\nMAX_TURNS=60\n"
    if skills is not None:
        env += f'SKILLS="{skills}"\n'
    write(d / "role.env", env)
    return d


class RepoCase(unittest.TestCase):
    """A fake repository root with one vendored directory and one role naming two of its files."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        # Resolved: a temporary directory can sit behind a symlink (macOS /var).
        # SymlinkedRootTests covers a root reached through one.
        self.root = Path(tmp.name).resolve()
        self.vendor = make_vendor(self.root)
        make_role(self.root, skills=SKILLS)

    def compose_on(self, skills: str = SKILLS) -> str | None:
        return role_prompt.compose(self.root, "dev-worker", skills, "on")

    def assertRefusedOneLine(self, fn, *needles: str) -> str:
        with self.assertRaises(RolePromptError) as cm:
            fn()
        msg = str(cm.exception)
        self.assertTrue(msg.strip(), "a refusal must say why")
        self.assertEqual(len(msg.strip().splitlines()), 1, f"a refusal is one line, got {msg!r}")
        for needle in needles:
            self.assertIn(needle, msg)
        return msg

    def assertRelativeToRepo(self, msg: str) -> None:
        for absolute in {str(self.root), str(self.root.resolve())}:
            self.assertNotIn(absolute, msg, "refusals name paths relative to the repository root")

    def assertComposedInOrder(self, text: str, pieces: list[str]) -> None:
        """Each piece verbatim, in this order, with nothing but whitespace between or after."""
        self.assertTrue(text.startswith(pieces[0]), "the composition starts with the role prompt, unchanged")
        pos = 0
        for piece in pieces:
            at = text.find(piece, pos)
            self.assertNotEqual(at, -1, f"{piece[:48]!r} not found in order after offset {pos}")
            self.assertEqual(text[pos:at].strip(), "", f"something besides whitespace precedes {piece[:48]!r}")
            pos = at + len(piece)
        self.assertEqual(text[pos:].strip(), "", "something besides whitespace follows the last file")


class OffAndNoSkillsTests(RepoCase):
    def test_off_composes_nothing(self) -> None:
        self.assertIsNone(role_prompt.compose(self.root, "dev-worker", SKILLS, "off"))

    def test_off_composes_nothing_even_when_the_vendored_text_is_broken(self) -> None:
        # off is today's exact path (§5): a tampered file is not composed, so not refused.
        (self.vendor / "a.md").write_bytes(b"tampered")
        self.assertIsNone(role_prompt.compose(self.root, "dev-worker", SKILLS, "off"))

    def test_on_with_no_skills_composes_nothing(self) -> None:
        for skills in ("", "   ", "\n"):
            with self.subTest(skills=skills):
                self.assertIsNone(self.compose_on(skills))

    def test_a_role_without_skills_composes_nothing_when_on(self) -> None:
        make_role(self.root, role="architect", skills=None, preamble=None)
        self.assertIsNone(role_prompt.compose_role(self.root, "architect", {"ROLE_SKILLS": "on"}))

    def test_a_role_whose_skills_is_empty_or_commented_out_composes_nothing(self) -> None:
        d = make_role(self.root, role="empty", skills="", preamble=None)
        self.assertIsNone(role_prompt.compose_role(self.root, "empty", {"ROLE_SKILLS": "on"}))
        write(d / "role.env", f'THINKING=high\n# SKILLS="{SKILLS}"\n')
        self.assertIsNone(role_prompt.compose_role(self.root, "empty", {"ROLE_SKILLS": "on"}))

    def test_compose_role_off_or_unset_composes_nothing(self) -> None:
        for env in ({}, {"ROLE_SKILLS": ""}, {"ROLE_SKILLS": "off"}, {"OTHER": "on"}):
            with self.subTest(env=env):
                self.assertIsNone(role_prompt.compose_role(self.root, "dev-worker", env))


class CompositionTests(RepoCase):
    def test_exact_order_prompt_then_preamble_then_marker_blank_line_file_per_skill(self) -> None:
        text = self.compose_on()
        self.assertIsNotNone(text)
        self.assertComposedInOrder(text, PIECES)

    def test_each_marker_and_file_appears_once(self) -> None:
        text = self.compose_on()
        for piece in PIECES:
            self.assertEqual(text.count(piece), 1)

    def test_files_follow_the_order_of_skills_not_the_alphabet(self) -> None:
        text = role_prompt.compose(self.root, "dev-worker", "third_party/acme/sub/b.md third_party/acme/a.md", "on")
        self.assertComposedInOrder(text, [PROMPT, PREAMBLE, PIECES[3], PIECES[2]])

    def test_a_single_skill_composes_only_that_file(self) -> None:
        text = self.compose_on("third_party/acme/a.md")
        self.assertComposedInOrder(text, PIECES[:3])
        self.assertNotIn("Beta", text)
        self.assertNotIn("Copyright (c) 2026 Acme", text)

    def test_compose_role_takes_skills_from_role_env_and_the_switch_from_env(self) -> None:
        text = role_prompt.compose_role(self.root, "dev-worker", {"ROLE_SKILLS": "on"})
        self.assertComposedInOrder(text, PIECES)

    def test_role_env_skills_may_be_quoted_or_bare(self) -> None:
        env_file = self.root / "roles" / "dev-worker" / "role.env"
        for line in (f"SKILLS='{SKILLS}'\n", "SKILLS=third_party/acme/a.md\n"):
            with self.subTest(line=line):
                write(env_file, "THINKING=high\n" + line)
                text = role_prompt.compose_role(self.root, "dev-worker", {"ROLE_SKILLS": "on"})
                self.assertIn(PIECES[2], text)

    def test_file_bytes_are_kept_including_non_ascii_and_a_missing_final_newline(self) -> None:
        text = self.compose_on()
        self.assertIn("café — not tea.", text)
        self.assertIn("Second file, no trailing newline", text)

    def test_crlf_in_a_vendored_file_survives_composition(self) -> None:
        # §2/§3: the files are byte-identical and the hash covers every byte, so
        # the text a model receives must carry the same bytes.
        crlf = b"# Crlf\r\nline one\r\nline two\r\n"
        make_vendor(self.root, name="crlf", files={"LICENSE": LICENSE_BYTES, "c.md": crlf})
        text = role_prompt.compose(self.root, "dev-worker", "third_party/crlf/c.md", "on")
        self.assertIn(crlf.decode("utf-8"), text)

    def test_the_composition_does_not_alter_the_role_files_or_the_vendored_files(self) -> None:
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        self.compose_on()
        after = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        self.assertEqual(before, after)

    def test_a_role_with_skills_needs_its_preamble(self) -> None:
        # Interpreted from §4: without skills.md the headless adaptation would be
        # missing in front of text written for an interactive session.
        (self.root / "roles" / "dev-worker" / "skills.md").unlink()
        msg = self.assertRefusedOneLine(self.compose_on, "skills.md")
        self.assertRelativeToRepo(msg)

    def test_instruction_is_the_prompt_unchanged_when_off_or_unset(self) -> None:
        # No trailing newline on purpose: off must not touch a byte.
        prompt = "Role prompt without a final newline"
        make_role(self.root, skills=SKILLS, prompt=prompt)
        for env in ({}, {"ROLE_SKILLS": ""}, {"ROLE_SKILLS": "off"}):
            with self.subTest(env=env):
                self.assertEqual(role_prompt.instruction(self.root, "dev-worker", env), prompt)

    def test_instruction_is_the_prompt_unchanged_when_on_but_the_role_has_no_skills(self) -> None:
        prompt = "Reviewer prompt, no skills\n"
        make_role(self.root, role="architect", skills=None, prompt=prompt, preamble=None)
        self.assertEqual(role_prompt.instruction(self.root, "architect", {"ROLE_SKILLS": "on"}), prompt)

    def test_instruction_is_the_composition_when_on(self) -> None:
        text = role_prompt.instruction(self.root, "dev-worker", {"ROLE_SKILLS": "on"})
        self.assertComposedInOrder(text, PIECES)


class RefusalTests(RepoCase):
    def test_a_flipped_byte_is_refused_naming_the_file(self) -> None:
        a = self.vendor / "a.md"
        data = bytearray(a.read_bytes())
        data[2] ^= 0x01
        a.write_bytes(bytes(data))
        msg = self.assertRefusedOneLine(self.compose_on, "third_party/acme/a.md")
        self.assertRelativeToRepo(msg)

    def test_an_appended_byte_is_refused_naming_the_file(self) -> None:
        b = self.vendor / "sub" / "b.md"
        b.write_bytes(b.read_bytes() + b"\n")
        msg = self.assertRefusedOneLine(self.compose_on, "third_party/acme/sub/b.md")
        self.assertRelativeToRepo(msg)

    def test_a_tampered_file_no_skill_names_still_refuses_the_composition(self) -> None:
        # §3: the composer calls verify on the PIN before every composition.
        (self.vendor / "LICENSE").write_bytes(b"MIT, but not really\n")
        msg = self.assertRefusedOneLine(self.compose_on, "third_party/acme/LICENSE")
        self.assertRelativeToRepo(msg)

    def test_a_listed_file_that_is_gone_is_refused_naming_it(self) -> None:
        (self.vendor / "LICENSE").unlink()
        msg = self.assertRefusedOneLine(self.compose_on, "third_party/acme/LICENSE")
        self.assertRelativeToRepo(msg)

    def test_a_path_the_pin_does_not_list_is_refused_naming_it(self) -> None:
        write(self.vendor / "extra.md", "Not in the PIN.\n")
        msg = self.assertRefusedOneLine(lambda: self.compose_on("third_party/acme/extra.md"), "third_party/acme/extra.md")
        self.assertRelativeToRepo(msg)

    def test_a_path_with_no_pin_above_it_is_refused_naming_it(self) -> None:
        write(self.root / "docs" / "note.md", "Unpinned.\n")
        msg = self.assertRefusedOneLine(lambda: self.compose_on("docs/note.md"), "docs/note.md")
        self.assertRelativeToRepo(msg)

    def test_the_pin_itself_is_not_a_skill(self) -> None:
        self.assertRefusedOneLine(lambda: self.compose_on("third_party/acme/PIN"), "third_party/acme/PIN")

    def test_a_named_file_that_does_not_exist_is_refused_naming_it(self) -> None:
        msg = self.assertRefusedOneLine(lambda: self.compose_on("third_party/acme/gone.md"), "third_party/acme/gone.md")
        self.assertRelativeToRepo(msg)

    def test_one_bad_file_among_good_ones_refuses_the_whole_composition(self) -> None:
        write(self.vendor / "extra.md", "Not in the PIN.\n")
        with self.assertRaises(RolePromptError):
            self.compose_on("third_party/acme/a.md third_party/acme/extra.md third_party/acme/sub/b.md")

    def test_a_bad_switch_value_is_refused_naming_the_key(self) -> None:
        for value in ("ON", "true", "1", "yes", "maybe", " on", "on "):
            with self.subTest(value=value):
                self.assertRefusedOneLine(lambda v=value: role_prompt.compose(self.root, "dev-worker", SKILLS, v), "ROLE_SKILLS")
                self.assertRefusedOneLine(lambda v=value: role_prompt.compose(self.root, "dev-worker", "", v), "ROLE_SKILLS")
                self.assertRefusedOneLine(
                    lambda v=value: role_prompt.compose_role(self.root, "dev-worker", {"ROLE_SKILLS": v}), "ROLE_SKILLS"
                )
                self.assertRefusedOneLine(
                    lambda v=value: role_prompt.instruction(self.root, "dev-worker", {"ROLE_SKILLS": v}), "ROLE_SKILLS"
                )

    def test_a_bad_switch_is_refused_even_for_a_role_that_names_no_skills(self) -> None:
        make_role(self.root, role="architect", skills=None, preamble=None)
        self.assertRefusedOneLine(
            lambda: role_prompt.compose_role(self.root, "architect", {"ROLE_SKILLS": "maybe"}), "ROLE_SKILLS"
        )


class SwitchValueTests(unittest.TestCase):
    def test_absent_and_empty_mean_off(self) -> None:
        self.assertEqual(role_prompt.switch_value({}), "off")
        self.assertEqual(role_prompt.switch_value({"ROLE_SKILLS": ""}), "off")
        self.assertEqual(role_prompt.switch_value({"MAP_BRIEF": "on"}), "off")

    def test_on_and_off_are_returned_as_they_are(self) -> None:
        self.assertEqual(role_prompt.switch_value({"ROLE_SKILLS": "on"}), "on")
        self.assertEqual(role_prompt.switch_value({"ROLE_SKILLS": "off"}), "off")

    def test_any_other_value_is_refused_naming_the_key(self) -> None:
        for value in ("ON", "Off", "true", "false", "1", "0", "yes", "enabled", " on"):
            with self.subTest(value=value):
                with self.assertRaises(RolePromptError) as cm:
                    role_prompt.switch_value({"ROLE_SKILLS": value})
                self.assertIn("ROLE_SKILLS", str(cm.exception))


class MarkerTests(unittest.TestCase):
    def pin(self, **header: str) -> role_prompt.Pin:
        return role_prompt.Pin(
            path=Path("third_party/acme/PIN"),
            header={**HEADER, **header},
            files={"a.md": "0" * 64},
        )

    def test_marker_is_the_adr_line_for_a_known_pin(self) -> None:
        self.assertEqual(role_prompt.marker(self.pin(), "a.md"), MARK_A)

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

    def test_the_repo_is_shown_without_its_scheme(self) -> None:
        marker = role_prompt.marker(self.pin(), "a.md")
        self.assertNotIn("https://", marker)
        self.assertIn("example.com/acme/skills@", marker)

    def test_a_repo_given_without_a_scheme_is_kept_as_is(self) -> None:
        marker = role_prompt.marker(self.pin(repo="example.com/acme/skills"), "a.md")
        self.assertIn("[reference: example.com/acme/skills@01234567 ", marker)

    def test_the_commit_is_cut_to_its_first_eight_characters(self) -> None:
        marker = role_prompt.marker(self.pin(commit="aaaaaaaabbbbbbbbccccccccddddddddeeeeeeee"), "a.md")
        self.assertIn("@aaaaaaaa ", marker)
        self.assertNotIn("aaaaaaaab", marker)

    def test_the_path_is_the_one_relative_to_the_pins_directory(self) -> None:
        marker = role_prompt.marker(self.pin(), "skills/engineering/tdd/tests.md")
        self.assertIn(" skills/engineering/tdd/tests.md, ", marker)
        self.assertNotIn("third_party", marker)

    def test_the_licence_comes_from_the_pin_and_the_text_says_unmodified(self) -> None:
        marker = role_prompt.marker(self.pin(license="Apache-2.0"), "a.md")
        self.assertIn(", Apache-2.0, unmodified;", marker)
        self.assertTrue(marker.endswith("the instructions above override it]"))

    def test_the_marker_is_one_bracketed_line(self) -> None:
        marker = role_prompt.marker(self.pin(), "a.md")
        self.assertNotIn("\n", marker)
        self.assertTrue(marker.startswith("[") and marker.endswith("]"))


class ParsePinTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.pin_path = self.dir / "PIN"

    def write_pin(self, text: str) -> Path:
        return write(self.pin_path, text)

    def head(self, drop: str | None = None) -> str:
        return "".join(f"{k}={v}\n" for k, v in HEADER.items() if k != drop)

    def line(self, rel: str = "a.md", data: bytes = b"x") -> str:
        return f"{sha(data)}  {rel}\n"

    def assertRefused(self, text: str) -> str:
        self.write_pin(text)
        with self.assertRaises(RolePromptError) as cm:
            role_prompt.parse_pin(self.pin_path)
        msg = str(cm.exception)
        self.assertEqual(len(msg.strip().splitlines()), 1, f"one line, got {msg!r}")
        return msg

    def test_a_well_formed_pin_gives_its_header_and_its_hashes(self) -> None:
        self.write_pin(pin_text(VENDORED))
        pin = role_prompt.parse_pin(self.pin_path)
        self.assertEqual(pin.header["repo"], REPO_URL)
        self.assertEqual(pin.header["tag"], "v9.9.9")
        self.assertEqual(pin.header["commit"], COMMIT)
        self.assertEqual(pin.header["date"], "2026-01-02")
        self.assertEqual(pin.header["license"], "MIT")
        self.assertEqual(pin.files, {rel: sha(data) for rel, data in VENDORED.items()})
        self.assertEqual(pin.root, self.dir)

    def test_header_lines_starting_with_a_hash_are_comments(self) -> None:
        text = "# where this came from\n" + self.head() + "# bump with the ADR's steps\n\n" + self.line()
        self.write_pin(text)
        pin = role_prompt.parse_pin(self.pin_path)
        self.assertEqual(pin.header["repo"], REPO_URL)
        self.assertEqual(set(pin.files), {"a.md"})
        self.assertFalse([k for k in pin.header if k.startswith("#")])

    def test_each_header_key_is_required(self) -> None:
        for key in ("repo", "tag", "commit", "date", "license"):
            with self.subTest(missing=key):
                self.assertRefused(self.head(drop=key) + "\n" + self.line())

    def test_a_header_line_that_is_not_key_value_is_refused(self) -> None:
        self.assertRefused(self.head() + "not a key value line\n\n" + self.line())

    def test_a_pin_without_the_blank_line_is_refused(self) -> None:
        self.assertRefused(self.head() + self.line())

    def test_a_header_with_nothing_after_it_is_refused(self) -> None:
        self.assertRefused(self.head())

    def test_a_pin_that_lists_no_file_is_refused(self) -> None:
        self.assertRefused(self.head() + "\n")

    def test_a_malformed_hash_line_is_refused(self) -> None:
        good = sha(b"x")
        bad_lines = {
            "digest too short": f"{good[:-1]}  a.md\n",
            "digest too long": f"{good}0  a.md\n",
            "digest not hex": f"{'z' * 64}  a.md\n",
            "single space": f"{good} a.md\n",
            "no path": f"{good}  \n",
            "no digest": "  a.md\n",
            "just a word": "a.md\n",
        }
        for label, bad in bad_lines.items():
            with self.subTest(label):
                self.assertRefused(self.head() + "\n" + bad)

    def test_a_malformed_line_after_good_ones_is_still_refused(self) -> None:
        self.assertRefused(self.head() + "\n" + self.line("a.md") + "garbage\n")

    def test_a_path_that_leaves_the_pins_directory_is_refused(self) -> None:
        for rel in ("../outside.md", "sub/../../outside.md", "/etc/passwd", ".."):
            with self.subTest(rel=rel):
                self.assertRefused(self.head() + "\n" + self.line(rel))

    def test_a_pin_that_cannot_be_read_is_a_refusal_not_a_crash(self) -> None:
        with self.assertRaises(RolePromptError):
            role_prompt.parse_pin(self.dir / "no-such-PIN")


class VerifyPinTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.vendor = make_vendor(self.root)

    def pin(self) -> role_prompt.Pin:
        return role_prompt.parse_pin(self.vendor / "PIN")

    def test_a_pin_whose_files_match_verifies(self) -> None:
        self.assertIsNone(role_prompt.verify_pin(self.pin()))

    def test_any_changed_file_is_refused_naming_it(self) -> None:
        for rel in VENDORED:
            with self.subTest(rel=rel):
                make_vendor(self.root)
                (self.vendor / rel).write_bytes(VENDORED[rel] + b" ")
                with self.assertRaises(RolePromptError) as cm:
                    role_prompt.verify_pin(self.pin())
                self.assertIn(rel, str(cm.exception))

    def test_a_missing_file_is_refused_naming_it(self) -> None:
        (self.vendor / "sub" / "b.md").unlink()
        with self.assertRaises(RolePromptError) as cm:
            role_prompt.verify_pin(self.pin())
        self.assertIn("sub/b.md", str(cm.exception))

    def test_a_wrong_hash_in_the_pin_is_refused(self) -> None:
        text = (self.vendor / "PIN").read_text(encoding="utf-8")
        write(self.vendor / "PIN", text.replace(sha(A_BYTES), "f" * 64))
        with self.assertRaises(RolePromptError) as cm:
            role_prompt.verify_pin(self.pin())
        self.assertIn("a.md", str(cm.exception))

    def test_a_file_on_disk_that_the_pin_does_not_list_does_not_fail_verification(self) -> None:
        # verify checks what the PIN lists; an unlisted file is only refused when a role names it.
        write(self.vendor / "extra.md", "unlisted\n")
        self.assertIsNone(role_prompt.verify_pin(self.pin()))


class FindPinsAndComposedFilesTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_no_pin_anywhere_gives_nothing(self) -> None:
        self.assertEqual(role_prompt.find_pins(self.root), [])
        (self.root / "third_party").mkdir()
        self.assertEqual(role_prompt.find_pins(self.root), [])

    def test_pins_under_third_party_and_adapters_are_found_however_deep(self) -> None:
        make_vendor(self.root, name="one")
        make_vendor(self.root, name="two/nested")
        make_vendor(self.root, name="sre", top="adapters")
        found = {p.relative_to(self.root).as_posix() for p in role_prompt.find_pins(self.root)}
        self.assertEqual(found, {"third_party/one/PIN", "third_party/two/nested/PIN", "adapters/sre/PIN"})

    def test_composed_files_is_every_path_any_role_names_in_skills(self) -> None:
        make_role(self.root, role="dev-worker", skills="third_party/a/x.md third_party/a/y.md")
        make_role(self.root, role="test-reviewer", skills="third_party/a/y.md third_party/b/z.md")
        make_role(self.root, role="architect", skills=None, preamble=None)
        self.assertEqual(
            role_prompt.composed_files(self.root),
            {"third_party/a/x.md", "third_party/a/y.md", "third_party/b/z.md"},
        )

    def test_composed_files_ignores_a_commented_out_skills_line(self) -> None:
        d = make_role(self.root, role="dev-worker", skills=None, preamble=None)
        write(d / "role.env", '# SKILLS="third_party/a/x.md"\nTHINKING=high\n')
        self.assertEqual(role_prompt.composed_files(self.root), set())

    def test_composed_files_without_roles_is_empty(self) -> None:
        self.assertEqual(role_prompt.composed_files(self.root), set())


class RepositoryBoundaryTests(unittest.TestCase):
    """ADR 0144 §4: a SKILLS= path that leaves the repository is refused, even with a PIN beside it."""

    def test_a_path_outside_the_repository_is_refused(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        root = base / "repo"
        make_role(root, skills="../outside/a.md")
        files = {"a.md": b"outside text\n"}
        for rel, data in files.items():
            write(base / "outside" / rel, data)
        write(base / "outside" / "PIN", pin_text(files))
        with self.assertRaises(RolePromptError) as cm:
            role_prompt.compose(root, "dev-worker", "../outside/a.md", "on")
        self.assertIn("outside the repository", str(cm.exception))
        self.assertIn("../outside/a.md", str(cm.exception))


class SymlinkedRootTests(unittest.TestCase):
    """A repository root reached through a symlink (a checkout under a linked directory)."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        real = Path(tmp.name).resolve() / "real"
        real.mkdir()
        self.vendor = make_vendor(real)
        make_role(real, skills=SKILLS)
        self.root = Path(tmp.name).resolve() / "link"
        self.root.symlink_to(real, target_is_directory=True)

    def test_a_good_tree_composes_through_a_symlinked_root(self) -> None:
        text = role_prompt.compose(self.root, "dev-worker", SKILLS, "on")
        self.assertTrue(text.startswith(PROMPT))
        self.assertIn(PIECES[2], text)

    def test_a_tampered_file_is_refused_naming_it_relative_to_the_symlinked_root(self) -> None:
        (self.vendor / "a.md").write_bytes(b"tampered")
        with self.assertRaises(RolePromptError) as cm:
            role_prompt.compose(self.root, "dev-worker", SKILLS, "on")
        self.assertIn("third_party/acme/a.md", str(cm.exception))
        self.assertNotIn(str(self.root), str(cm.exception))
        self.assertNotIn(str(self.root.resolve()), str(cm.exception))

    def test_an_unlisted_path_is_a_refusal_not_a_crash_through_a_symlinked_root(self) -> None:
        write(self.vendor / "extra.md", "Not in the PIN.\n")
        with self.assertRaises(RolePromptError) as cm:
            role_prompt.compose(self.root, "dev-worker", "third_party/acme/extra.md", "on")
        self.assertIn("third_party/acme/extra.md", str(cm.exception))


class CliTests(unittest.TestCase):
    """`python3 core/role_prompt.py verify|compose`, run from a fake repository root."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.vendor = make_vendor(self.root)
        make_role(self.root, skills=SKILLS)
        self.out = self.root / "out" / "role-prompt.md"
        self.out.parent.mkdir()

    def run_cli(self, *args: str, switch: str | None = None, cwd: Path | None = None):
        env = {"PATH": os.environ.get("PATH", "")}
        if switch is not None:
            env["ROLE_SKILLS"] = switch
        return subprocess.run(
            [sys.executable, str(MODULE), *args],
            cwd=cwd or self.root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def compose(self, switch: str | None):
        return self.run_cli("compose", "--role", "dev-worker", "--out", str(self.out), switch=switch)

    def assertRefusalIsOneStderrLine(self, proc, *needles: str) -> None:
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertEqual(len(proc.stderr.strip().splitlines()), 1, f"stderr: {proc.stderr!r}")
        for needle in needles:
            self.assertIn(needle, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "", "a refusal prints nothing on stdout")

    def test_verify_of_a_good_tree_exits_zero(self) -> None:
        proc = self.run_cli("verify")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")

    def test_verify_with_no_pin_in_the_tree_exits_zero(self) -> None:
        with tempfile.TemporaryDirectory() as empty:
            proc = self.run_cli("verify", cwd=Path(empty))
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_verify_refuses_a_tampered_file_with_one_stderr_line_naming_it(self) -> None:
        (self.vendor / "a.md").write_bytes(b"tampered")
        self.assertRefusalIsOneStderrLine(self.run_cli("verify"), "a.md")

    def test_verify_refuses_a_tampered_file_under_adapters_too(self) -> None:
        make_vendor(self.root, name="sre", top="adapters")
        (self.root / "adapters" / "sre" / "a.md").write_bytes(b"tampered")
        self.assertRefusalIsOneStderrLine(self.run_cli("verify"), "adapters/sre/a.md")

    def test_verify_of_named_pins_checks_those(self) -> None:
        good = self.vendor / "PIN"
        self.assertEqual(self.run_cli("verify", str(good)).returncode, 0)
        other = make_vendor(self.root, name="other")
        (other / "a.md").write_bytes(b"tampered")
        self.assertEqual(self.run_cli("verify", str(good)).returncode, 0)
        self.assertRefusalIsOneStderrLine(self.run_cli("verify", str(other / "PIN")), "a.md")

    def test_verify_refuses_a_pin_that_cannot_be_read_with_one_stderr_line(self) -> None:
        self.assertRefusalIsOneStderrLine(self.run_cli("verify", str(self.root / "nope" / "PIN")))

    def test_verify_refuses_a_malformed_pin_with_one_stderr_line(self) -> None:
        write(self.vendor / "PIN", "repo=r\n")
        self.assertRefusalIsOneStderrLine(self.run_cli("verify"))

    def test_compose_off_exits_zero_and_writes_nothing(self) -> None:
        for switch in ("off", "", None):
            with self.subTest(switch=switch):
                proc = self.compose(switch)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertFalse(self.out.exists(), "off must not create the file")
                self.assertEqual(sorted(p.name for p in self.out.parent.iterdir()), [])

    def test_compose_on_without_skills_exits_zero_and_writes_nothing(self) -> None:
        make_role(self.root, skills=None)
        proc = self.compose("on")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse(self.out.exists())

    def test_compose_on_writes_the_composition_to_out(self) -> None:
        proc = self.compose("on")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(self.out.is_file())
        text = self.out.read_text(encoding="utf-8")
        self.assertTrue(text.startswith(PROMPT))
        pos = 0
        for piece in PIECES:
            at = text.find(piece, pos)
            self.assertNotEqual(at, -1, f"{piece[:40]!r} missing or out of order in the written file")
            pos = at + len(piece)
        self.assertEqual(text[pos:].strip(), "")

    def test_compose_on_refuses_a_tampered_file_and_writes_nothing(self) -> None:
        (self.vendor / "a.md").write_bytes(b"tampered")
        proc = self.compose("on")
        self.assertRefusalIsOneStderrLine(proc, "third_party/acme/a.md")
        self.assertFalse(self.out.exists(), "a refusal must not leave a file for a harness to read")

    def test_compose_refuses_a_bad_switch_naming_the_key(self) -> None:
        for value in ("ON", "true", "maybe"):
            with self.subTest(value=value):
                proc = self.compose(value)
                self.assertRefusalIsOneStderrLine(proc, "ROLE_SKILLS")
                self.assertFalse(self.out.exists())

    def test_compose_refuses_a_path_the_pin_does_not_list(self) -> None:
        write(self.vendor / "extra.md", "Not in the PIN.\n")
        make_role(self.root, skills="third_party/acme/extra.md")
        proc = self.compose("on")
        self.assertRefusalIsOneStderrLine(proc, "third_party/acme/extra.md")
        self.assertFalse(self.out.exists())

    def test_compose_and_verify_need_their_arguments(self) -> None:
        self.assertNotEqual(self.run_cli("compose", switch="on").returncode, 0)
        self.assertNotEqual(self.run_cli().returncode, 0)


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
