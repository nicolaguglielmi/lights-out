"""`lights-out init --apply --ci <name>` (docs/adr/0152 §5): the workflow that
runs the lights-out Action on every pull request, written into the repository
next to the contract init applies, and committed with it under --commit.

    check(name, repo, force=False, root=None)  raises ValueError before anything is written
    write(name, repo, force=False, root=None)  -> [repo-relative paths written]

Which CI has a workflow init writes is data, not code: a surface directory
under ROOT (the lights-out tree init runs from) holds `init-ci.env`, with
CI_NAME (the value of --ci), CI_SOURCE (the workflow, relative to that
directory), CI_DEST (where it goes in the repository) and CI_NOTE (what init
says on stderr after writing it). core/ names no vendor (docs/adr/0024 §1):
another CI is another surface directory, zero edits here. The source is
copied byte for byte. No name is a no-op; a file already at the destination
and different is refused unless FORCE; a destination that resolves outside
the repository is refused. Stdlib only.
"""

import filecmp
import glob
import os
import shutil
import sys


def _manifests(root):
    found = {}
    for path in sorted(glob.glob(os.path.join(root or os.getcwd(), "surfaces", "*", "init-ci.env"))):
        cfg = {}
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                key, sep, value = line.strip().partition("=")
                if sep and not key.startswith("#"):
                    cfg[key] = value
        if cfg.get("CI_NAME") and cfg.get("CI_SOURCE") and cfg.get("CI_DEST"):
            found[cfg["CI_NAME"]] = (os.path.join(os.path.dirname(path), cfg["CI_SOURCE"]), cfg["CI_DEST"],
                                     cfg.get("CI_NOTE", ""))
    return found


def _plan(name, repo, force, root):
    known = _manifests(root)
    if name not in known:
        offered = ", ".join(sorted(known)) or "none"
        raise ValueError(f"--ci {name}: lights-out writes a workflow for {offered}; "
                         "the other CIs have recipes under surfaces/ in the lights-out repository (docs/adr/0058)")
    src, dest_rel, note = known[name]
    if not os.path.isfile(src):
        raise ValueError(f"--ci {name}: {os.path.basename(src)} is not in this lights-out tree")
    top = os.path.realpath(repo)
    dest = os.path.join(top, dest_rel)
    if os.path.isabs(dest_rel) or not os.path.realpath(dest).startswith(top + os.sep):
        raise ValueError(f"--ci {name}: {dest_rel} resolves outside the repository")
    if os.path.exists(dest) and not force and not filecmp.cmp(src, dest, shallow=False):
        raise ValueError(f"--ci {name}: {dest_rel} exists and differs from lights-out's; --force replaces it")
    return src, dest, dest_rel, note


def check(name, repo, force=False, root=None):
    if name is not None:
        _plan(name, repo, force, root)


def write(name, repo, force=False, root=None):
    if name is None:
        return []
    src, dest, dest_rel, note = _plan(name, repo, force, root)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    shutil.copyfile(src, dest)
    print(f"init: wrote {dest_rel}" + (f": {note}" if note else ""), file=sys.stderr)
    return [dest_rel]
