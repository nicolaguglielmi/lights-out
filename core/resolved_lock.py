"""A lock lights-out resolved for a repository that pins none (docs/adr/0156): stdlib only.

init writes it into the contract (`resolve`, `header`); the deps gate reads
it back (`declared`) and refuses a change to the manifest it was resolved
from (`fingerprint`). One module, so the two never read different formats.
"""

import hashlib
import json
import os
import shutil
import subprocess  # nosec B404 - uv with an explicit argv list, in a scratch directory
import tempfile
import tomllib

NAME = "resolved-requirements.txt"
MARK = "# lights-out-resolved-from: "

# What uv's resolver reads from a pyproject.toml (docs/adr/0156 §3): a change
# anywhere else in the file does not make the lock stale.
_PROJECT_KEYS = ("requires-python", "dependencies", "optional-dependencies", "dynamic")
_POETRY_KEYS = ("dependencies", "dev-dependencies", "group")


class Unresolvable(Exception):
    """uv could not resolve the manifest on its own; one line saying why."""


def fingerprint(manifest, data):
    """`sha256:<hex>` of what MANIFEST (a path) declares, given its bytes."""
    if os.path.basename(manifest) == "pyproject.toml":
        try:
            doc = tomllib.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, tomllib.TOMLDecodeError):
            doc = None
        if isinstance(doc, dict):
            project = doc.get("project") or {}
            tool = doc.get("tool") or {}
            poetry = tool.get("poetry") or {}
            picked = {
                "project": {k: project[k] for k in _PROJECT_KEYS if k in project},
                "dependency-groups": doc.get("dependency-groups"),
                "tool.poetry": {k: poetry[k] for k in _POETRY_KEYS if k in poetry},
                "tool.uv": tool.get("uv"),
            }
            data = json.dumps(picked, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return "sha256:" + hashlib.sha256(data).hexdigest()


def declared(text):
    """(manifest, fingerprint) from a resolved lock's header, or None."""
    for line in text.splitlines():
        if line.startswith(MARK):
            parts = line[len(MARK):].split()
            if len(parts) == 2:
                return parts[0], parts[1]
        elif line and not line.startswith("#"):
            break
    return None


def header(manifest, fp, today, commit, uv_version, python, scope):
    """The comment lines a resolved lock opens with (docs/adr/0156 §2)."""
    return (
        f"# {NAME}: a lock lights-out resolved, not one this repository pins (docs/adr/0156).\n"
        f"# lights-out init resolved {manifest} on {today} at {commit} with {uv_version},\n"
        f"# for Python {python} on every platform{scope}.\n"
        f"# The deps gate judges this file, and refuses a change to what {manifest} declares\n"
        f"# until init resolves it again. A lock of the repository's own replaces it.\n"
        f"{MARK}{manifest} {fp}\n"
    )


def resolve(repo, manifest, python, today, commit, groups=()):
    """The text of a resolved lock for REPO/MANIFEST, MANIFEST being the
    path from the repository's root that the header records.

    uv runs in a scratch directory holding a copy of the manifest alone,
    never in the repository's tree (docs/adr/0156 §2).
    """
    uv = shutil.which("uv")
    if uv is None:
        raise Unresolvable(f"{manifest} pins no lock and uv is not on PATH to resolve one; run init through ./go or lights-out")
    with open(os.path.join(repo, manifest), "rb") as fh:
        data = fh.read()
    name = os.path.basename(manifest)
    argv = [uv, "pip", "compile", name, "--universal", "--python-version", python, "--no-header", "--quiet"]
    scope = ""
    if name == "pyproject.toml":
        argv.append("--all-extras")
        for g in groups:
            argv += ["--group", g]
        scope = ", every extra and dependency group included"
    env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
    with tempfile.TemporaryDirectory(prefix="lights-out-resolve-") as tmp:
        with open(os.path.join(tmp, name), "wb") as fh:
            fh.write(data)
        got = subprocess.run(  # nosec B603 - uv's absolute path, an argv list, shell=False
            argv, cwd=tmp, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False
        )
        ver = subprocess.run(  # nosec B603 - uv's absolute path, an argv list, shell=False
            [uv, "--version"], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False
        )
    if got.returncode != 0:
        lines = [ln.strip() for ln in (got.stderr or got.stdout).splitlines() if ln.strip()]
        why = next((ln for ln in lines if ln.lower().startswith("error")), lines[0] if lines else f"exit {got.returncode}")
        raise Unresolvable(
            f"uv could not resolve {manifest} on its own ({why}): commit a lock "
            "(uv lock, poetry lock, pdm lock) or pin every dependency with =="
        )
    uv_version = " ".join(ver.stdout.split()[:2]) or "uv"
    return header(manifest, fingerprint(manifest, data), today, commit, uv_version, python, scope) + got.stdout
