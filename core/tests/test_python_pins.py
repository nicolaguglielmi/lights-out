"""The versions a Python repository pins for uv (docs/adr/0161).

Written from the decision: uv refuses to start when `required-version` does
not admit it, and looks for the Python `.python-version` names, whatever
requires-python admits. A drafted command gets past both, only when it has
to, and says so in the contract.
"""

from __future__ import annotations

import re
import shlex
import tempfile
import unittest
from pathlib import Path

from core import init

ROOT = Path(__file__).resolve().parents[2]
UV_LOCK = 'version = 1\nrequires-python = ">=3.11"\n\n[[package]]\nname = "pytest"\nversion = "9.0.0"\n'
LOCKS = {
    "uv": {"uv.lock": UV_LOCK},
    "poetry": {"poetry.lock": ""},
    "pdm": {"pdm.lock": ""},
    "requirements": {"requirements.txt": "flask==3.1.0\n"},
    "resolved": {"requirements.txt": "flask\n"},
}


class PinsTest(unittest.TestCase):
    def draft(self, lock: str = "uv", requires: str = ">=3.11", uv: str | None = None, **files: str) -> dict:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        repo = Path(tmp.name)
        pyproject = f'[project]\nname = "demo"\nversion = "0.1"\nrequires-python = "{requires}"\n'
        if uv is not None:
            pyproject += f'[tool.uv]\nrequired-version = "{uv}"\n'
        tree = {"pyproject.toml": pyproject, "demo/__init__.py": "", "tests/test_x.py": "", **LOCKS[lock], **files}
        for rel, text in tree.items():
            (repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (repo / rel).write_text(text, encoding="utf-8")
        return init.infer(repo)

    def commands(self, d: dict) -> list[str]:
        """The suite, and the suite the mutation runner is given."""
        inner = shlex.split(d["mutation_cmd"].rsplit("mutation.sh ", 1)[1])[1]
        return [d["test_cmd"], inner if "uv" in inner else d["mutation_cmd"]]

    def test_no_pin_is_the_plain_command(self) -> None:
        self.assertTrue(self.draft()["test_cmd"].startswith("uv run --locked pytest "))

    def test_a_python_the_workbench_has_changes_nothing(self) -> None:
        self.assertNotIn("--python", self.draft(**{".python-version": "3.13\n"})["test_cmd"])

    def test_another_python_is_replaced_by_the_one_requires_python_admits(self) -> None:
        for pin in ("3.13.3", "3.12", "cpython-3.11.9", "# ours\n\n3.12.1  # exact\n3.11\n"):
            for lock in LOCKS:
                with self.subTest(pin=pin, lock=lock):
                    d = self.draft(lock, **{".python-version": pin})
                    self.assertEqual(d["toolchain"], "workbench")
                    for cmd in self.commands(d):
                        self.assertIn("uv run --python 3.13 --", cmd)
                    self.assertIn(".python-version asks for", d["test_cmd_evidence"])

    def test_an_image_is_asked_for_its_own_python(self) -> None:
        d = self.draft(requires=">=3.11,<3.13", **{".python-version": "3.11.4"})
        self.assertIn("python3.12-", d["toolchain"])
        self.assertIn("uv run --python 3.12 ", d["test_cmd"])
        self.assertNotIn("--python", self.draft(requires=">=3.11,<3.13", **{".python-version": "3.12"})["test_cmd"])

    def test_a_uv_the_workbench_is_not_comes_from_pypi(self) -> None:
        for wanted, spec in ((">=0.13.4", ">=0.13.4"), (">=0.13.0, <0.14.0", ">=0.13.0,<0.14.0"), ("0.11.3", "==0.11.3"),
                             ("==0.13.*", "==0.13.*")):
            for lock in LOCKS:
                with self.subTest(wanted=wanted, lock=lock):
                    d = self.draft(lock, uv=wanted)
                    for cmd in self.commands(d):
                        self.assertIn(f"uv tool run --from 'uv{spec}' uv run --", cmd)
                    self.assertIn("required-version", d["test_cmd_evidence"])

    def test_a_uv_the_workbench_satisfies_changes_nothing(self) -> None:
        self.assertTrue(self.draft(uv=">=0.5")["test_cmd"].startswith("uv run --locked"))

    def test_an_images_uv_is_not_ours_to_know_so_a_required_one_is_always_named(self) -> None:
        d = self.draft(requires=">=3.14", uv=">=0.5,<0.13")
        self.assertIn("python3.14-", d["toolchain"])
        self.assertIn("uv tool run --from 'uv>=0.5,<0.13' uv run ", d["test_cmd"])

    def test_uv_toml_wins_over_pyproject(self) -> None:
        d = self.draft(uv=">=0.13", **{"uv.toml": 'required-version = ">=0.14"\n'})
        self.assertIn("'uv>=0.14'", d["test_cmd"])
        self.assertTrue(self.draft(uv=">=0.13", **{"uv.toml": ""})["test_cmd"].startswith("uv run --locked"))

    def test_a_version_init_cannot_read_is_a_refusal_not_a_command(self) -> None:
        for wanted in ("latest", ">=0.13'; touch x; '", ">=0.13 || $(id)"):
            with self.subTest(wanted=wanted), self.assertRaises(init.Undraftable) as caught:
                self.draft(uv=wanted)
            self.assertIn("required-version", str(caught.exception))

    def test_the_workbenchs_uv_is_its_containerfiles(self) -> None:
        text = (ROOT / "workbench/Containerfile").read_text(encoding="utf-8")
        self.assertEqual(".".join(map(str, init.WORKBENCH_UV)), re.search(r"^ARG UV_VERSION=(\S+)$", text, re.M).group(1))


if __name__ == "__main__":
    unittest.main()
