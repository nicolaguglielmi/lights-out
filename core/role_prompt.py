#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compose a role's system text with pinned, vendored reference files (docs/adr/0144).

A role whose ``role.env`` names files in ``SKILLS=`` receives, when the
profile sets ``ROLE_SKILLS=on``:

1. ``roles/<role>/prompt.md``;
2. ``roles/<role>/skills.md``, the headless preamble lights-out writes;
3. for each file in ``SKILLS=`` (space-separated, from the repository root),
   a one-line marker naming its source, commit, path and licence, a blank
   line, then the file exactly as vendored.

Every vendored file sits under a directory holding a ``PIN`` (ADR 0144 §3):
``key=value`` lines (``repo``, ``tag``, ``commit``, ``date``, ``license``),
one blank line, then ``sha256sum`` lines relative to the PIN's directory.
A file a PIN does not list, or whose bytes do not match, is refused: the
composition fails closed.

    python3 core/role_prompt.py verify [PIN ...]
    python3 core/role_prompt.py compose --role ROLE --out FILE
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
from dataclasses import dataclass
from pathlib import Path

PIN_KEYS = ("repo", "tag", "commit", "date", "license")
SWITCH = "ROLE_SKILLS"
ADR = "docs/adr/0144"


class RolePromptError(Exception):
    """A refusal, worded for the one line a gate or step prints."""


@dataclass(frozen=True)
class Pin:
    path: Path
    header: dict[str, str]
    files: dict[str, str]  # path relative to the PIN's directory -> sha256 hex

    @property
    def root(self) -> Path:
        return self.path.parent


def parse_pin(path: Path) -> Pin:
    """Parse a PIN file; refuse a missing key, a missing blank line or a bad hash line."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise RolePromptError(f"{path}: unreadable ({exc.strerror})") from exc
    head, sep, body = text.partition("\n\n")
    if not sep:
        raise RolePromptError(f"{path}: no blank line between the header and the hashes ({ADR} §3)")
    header: dict[str, str] = {}
    for line in head.splitlines():
        if line.startswith("#"):
            continue
        key, eq, value = line.partition("=")
        if not eq or not key or not value:
            raise RolePromptError(f"{path}: header line '{line}' is not key=value ({ADR} §3)")
        header[key] = value
    missing = [k for k in PIN_KEYS if k not in header]
    if missing:
        raise RolePromptError(f"{path}: header lacks {', '.join(missing)} ({ADR} §3)")
    files: dict[str, str] = {}
    for line in body.splitlines():
        if not line.strip():
            continue
        digest, two, rel = line.partition("  ")
        if not two or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest) or not rel:
            raise RolePromptError(f"{path}: hash line '{line}' is not '<sha256>  <path>' ({ADR} §3)")
        if rel.startswith("/") or ".." in Path(rel).parts:
            raise RolePromptError(f"{path}: '{rel}' leaves the PIN's directory ({ADR} §3)")
        files[rel] = digest
    if not files:
        raise RolePromptError(f"{path}: lists no file ({ADR} §3)")
    return Pin(path=path, header=header, files=files)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_pin(pin: Pin) -> None:
    """Refuse the first listed file that is missing or whose bytes differ from the PIN."""
    for rel, digest in pin.files.items():
        target = pin.root / rel
        if not target.is_file():
            raise RolePromptError(f"{target}: listed in {pin.path} but missing ({ADR} §3)")
        if _sha256(target) != digest:
            raise RolePromptError(f"{target}: sha256 differs from {pin.path}; vendored files stay unmodified ({ADR} §2)")


def find_pins(repo_root: Path) -> list[Path]:
    """Every PIN where vendored text lives: third_party/ (ADR 0144 §2) and adapters/,
    for text an adapter alone appends (ADR 0141)."""
    pins: list[Path] = []
    for top in ("third_party", "adapters"):
        base = repo_root / top
        if base.is_dir():
            pins.extend(p for p in base.rglob("PIN") if p.is_file())
    return sorted(pins)


def composed_files(repo_root: Path) -> set[str]:
    """Every repo-relative path a roles/*/role.env names in SKILLS=: the vendored
    text that becomes part of a role's system prompt (ADR 0144 §3)."""
    named: set[str] = set()
    roles = repo_root / "roles"
    if roles.is_dir():
        for role_env in sorted(roles.glob("*/role.env")):
            named.update(_role_skills(repo_root, role_env.parent.name).split())
    return named


def _pin_for(repo_root: Path, file_path: Path) -> Pin:
    """The PIN in the nearest directory above ``file_path``, without leaving the repository."""
    root = repo_root.resolve()
    current = file_path.resolve().parent
    while True:
        candidate = current / "PIN"
        if candidate.is_file():
            return parse_pin(candidate)
        if current == root or root not in current.parents:
            break
        current = current.parent
    raise RolePromptError(f"{file_path}: no PIN above it; only pinned files are composed ({ADR} §3)")


def marker(pin: Pin, rel: str) -> str:
    repo = pin.header["repo"].removeprefix("https://").removeprefix("http://")
    return (
        f"[reference: {repo}@{pin.header['commit'][:8]} {rel}, {pin.header['license']}, unmodified; "
        "the instructions above override it]"
    )


def switch_value(env: dict[str, str]) -> str:
    raw = env.get(SWITCH, "")
    value = raw or "off"
    if value not in ("on", "off"):
        raise RolePromptError(f"{SWITCH} is '{raw}': on or off ({ADR} §5)")
    return value


def compose(repo_root: Path, role: str, skills: str, switch: str) -> str | None:
    """The composed system text, or None when the switch is off or the role names no file.

    Refusals name paths relative to ``repo_root``.
    """
    try:
        return _compose(repo_root, role, skills, switch)
    except RolePromptError as err:
        text = str(err)
        for prefix in {str(repo_root.resolve()) + "/", str(repo_root) + "/"}:
            text = text.replace(prefix, "")
        raise RolePromptError(text) from None


def _compose(repo_root: Path, role: str, skills: str, switch: str) -> str | None:
    if switch not in ("on", "off"):
        raise RolePromptError(f"{SWITCH} is '{switch}': on or off ({ADR} §5)")
    entries = skills.split()
    if switch == "off" or not entries:
        return None
    role_dir = repo_root / "roles" / role
    prompt = role_dir / "prompt.md"
    preamble = role_dir / "skills.md"
    for needed in (prompt, preamble):
        if not needed.is_file():
            raise RolePromptError(f"{needed.relative_to(repo_root)} not found; a role with SKILLS= needs both ({ADR} §4)")
    parts = [prompt.read_text(encoding="utf-8"), preamble.read_text(encoding="utf-8")]
    verified: set[Path] = set()
    for entry in entries:
        target = repo_root / entry
        if repo_root.resolve() not in target.resolve().parents:
            raise RolePromptError(f"{entry}: named in roles/{role}/role.env SKILLS= but outside the repository ({ADR} §4)")
        if not target.is_file():
            raise RolePromptError(f"{entry}: named in roles/{role}/role.env SKILLS= but missing ({ADR} §4)")
        pin = _pin_for(repo_root, target)
        if pin.path not in verified:
            verify_pin(pin)
            verified.add(pin.path)
        rel = target.resolve().relative_to(pin.root.resolve()).as_posix()
        if rel not in pin.files:
            raise RolePromptError(f"{entry}: not listed in {pin.path.relative_to(repo_root.resolve())} ({ADR} §3)")
        # Bytes, decoded as they are: read_text() would turn CRLF into LF (§2: unmodified).
        parts.append(marker(pin, rel) + "\n\n" + target.read_bytes().decode("utf-8"))
    return "\n".join(p if p.endswith("\n") else p + "\n" for p in parts)


def _role_skills(repo_root: Path, role: str) -> str:
    role_env = repo_root / "roles" / role / "role.env"
    skills = ""
    if role_env.is_file():
        for line in role_env.read_text(encoding="utf-8").splitlines():
            if line.startswith("SKILLS="):
                skills = line.split("=", 1)[1].strip().strip('"').strip("'")
    return skills


def compose_role(repo_root: Path, role: str, env: dict[str, str]) -> str | None:
    """compose() with the role's own SKILLS= and the switch from ``env``."""
    return compose(repo_root, role, _role_skills(repo_root, role), switch_value(env))


def instruction(repo_root: Path, role: str, env: dict[str, str]) -> str:
    """What the role receives as system text: the composition when on, else prompt.md as is."""
    composed = compose_role(repo_root, role, env)
    if composed is not None:
        return composed
    return (repo_root / "roles" / role / "prompt.md").read_text(encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("verify", help="check PIN files (default: every PIN under third_party/)")
    v.add_argument("pins", nargs="*")
    c = sub.add_parser("compose", help="write the composed text for a role, or nothing when off")
    c.add_argument("--role", required=True)
    c.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    repo_root = Path.cwd()
    try:
        if args.cmd == "verify":
            pins = [Path(p) for p in args.pins] or find_pins(repo_root)
            for p in pins:
                verify_pin(parse_pin(p))
            return 0
        composed = compose_role(repo_root, args.role, dict(os.environ))
        if composed is not None:
            Path(args.out).write_text(composed, encoding="utf-8")
            print(args.out)
        return 0
    except RolePromptError as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
