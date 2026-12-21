"""The files the Dockerfile copies and git does not hold (docs/adr/0146 §2).

    python3 -m core.image_inputs     # prints the directory to build from

A contract may have a script, `image-inputs.sh`, that makes them: it runs from
the repository's root in the throwaway image of the toolchain, and writes a
tar to stdout. The directory is then a clone of the workload's HEAD under
.crew/image-context/ with the tar's files added, one for each commit and
script. Without the script it is WORKLOAD, unchanged.

The tar comes from third-party code. It is unpacked in a directory of its own
with tarfile's `data` filter, and merged into the clone only where the clone
has nothing: it cannot change a file of the commit, write through a link, or
touch a .git. The clone gets its final name last, so one that was refused or
interrupted is never taken for a good one.
"""

import hashlib
import os
import shutil
import sys
import tarfile
import tempfile

from core.gates import DEVNULL, PIPE, NoGo, proc, toolchain

SCRIPT = "image-inputs.sh"
ROOT = ".crew/image-context"


def _git(where, *args):
    got = proc(["git", "-C", where, *args], stdin=DEVNULL, stdout=PIPE)
    if got.returncode != 0:
        raise NoGo("git %s failed in %s" % (args[0], where))
    return got.stdout.decode("utf-8", "surrogateescape").rstrip("\n")


def _image(env):
    """The image the script runs in: never this container (ADR 0146 §2)."""
    kind = toolchain.form(env.get("TOOLCHAIN_IMAGE", ""))
    if kind == "compose":
        raise NoGo("%s needs TOOLCHAIN_IMAGE to be an image or workbench, not %s" % (SCRIPT, env["TOOLCHAIN_IMAGE"]))
    return toolchain.need(env, "WORKBENCH_IMAGE") if kind == "workbench" else env["TOOLCHAIN_IMAGE"]


def _merge(src, dst, rel=""):
    """Move what SRC holds into DST, only where DST has nothing."""
    for name in sorted(os.listdir(src)):
        path = os.path.join(rel, name)
        if name.lower() == ".git":
            raise NoGo("%s wrote %s: a .git is never an input" % (SCRIPT, path))
        a, b = os.path.join(src, name), os.path.join(dst, name)
        a_dir = os.path.isdir(a) and not os.path.islink(a)
        if os.path.lexists(b):
            if not (a_dir and os.path.isdir(b) and not os.path.islink(b)):
                raise NoGo("%s wrote %s, which the commit already holds" % (SCRIPT, path))
            _merge(a, b, path)
        elif a_dir:
            os.mkdir(b)
            _merge(a, b, path)
            shutil.copystat(a, b)
        else:
            os.rename(a, b)


def _unpack(tar, dest):
    try:
        with tarfile.open(tar) as archive:
            names = {os.path.normpath(m.name).lstrip("/"): m for m in archive.getmembers()}
            for name in names:
                while name := os.path.dirname(name):
                    if name in names and names[name].issym():
                        raise NoGo("%s wrote a path through the link %s" % (SCRIPT, name))
            archive.extractall(dest, filter="data")
    except (tarfile.TarError, OSError, EOFError, ValueError) as exc:
        raise NoGo("%s: its output is not a tar this can unpack: %s" % (SCRIPT, exc)) from None
    if not os.listdir(dest):
        raise NoGo("%s wrote an empty tar" % SCRIPT)


def context(env, run=toolchain.image_run, root=ROOT):
    """The directory to build the workload's image from."""
    workload = toolchain.need(env, "WORKLOAD")
    contract = toolchain.need(env, "WORKLOAD_CONTRACT")
    script = os.path.join(contract, SCRIPT)
    if not os.path.isfile(script):
        return workload
    image = _image(env)
    top = os.path.realpath(_git(workload, "rev-parse", "--show-toplevel"))
    inside = os.path.relpath(os.path.realpath(workload), top)
    rel = os.path.relpath(os.path.realpath(contract), os.path.realpath(workload))
    if rel.startswith(".."):
        raise NoGo("%s is outside the workload: %s" % (script, workload))
    head = _git(workload, "rev-parse", "HEAD")
    with open(script, "rb") as fh:
        digest = hashlib.sha256(image.encode() + b"\0" + fh.read()).hexdigest()[:12]
    root = os.path.abspath(root)
    done = os.path.join(root, "%s-%s" % (head, digest))
    if not os.path.isdir(done):
        shutil.rmtree(root, ignore_errors=True)  # other commits' contexts, and what an interrupted run left
        os.makedirs(root)
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            tar, out, clone = (os.path.join(tmp, n) for n in ("out.tar", "out", "clone"))
            os.mkdir(out)
            with open(tar, "wb") as fh:
                rc = run(image, "sh ./" + os.path.join(rel, SCRIPT), dict(env, WORKLOAD_TEST_ROOT=""), fh)
            if rc != 0:
                raise NoGo("%s failed in %s (exit %d; the error is above)" % (SCRIPT, image, rc))
            _unpack(tar, out)
            _git(tmp, "clone", "-q", top, clone)
            _git(clone, "checkout", "-q", "--detach", head)
            _merge(out, os.path.join(clone, inside))
            os.rename(clone, done)
    return os.path.normpath(os.path.join(done, inside))


def main():
    try:
        print(context(dict(os.environ)))
    except NoGo as no:
        print("image-inputs: " + no.reason, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
