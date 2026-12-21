"""Tests for core/image_inputs.py, written from docs/adr/0146 §2 and never from
the implementation.

The contract's optional `image-inputs.sh` makes what the Dockerfile copies and
git does not hold. `context(env, run, root)` returns the directory to build
from: WORKLOAD itself when the contract has no script, else a clone of the
workload's HEAD under `root`, keyed by the commit and the script, to which the
tar the script wrote is added. The tar is untrusted: a path the commit already
holds, a path through a link, a `.git` at any level, anything outside the
directory, is refused with a NoGo of one line, and nothing is left that a
later call would take for a good context.

Three ways to run it, one fake each:
  - `run`, the toolchain's image_run as the tests stand in for it, writes the
    tar the test hands it to the binary file it is given;
  - a `docker-compose` of the test's own on PATH, for the real image_run
    (the command line and the launchpad), which answers `run` with that tar;
  - the launchpad's scripts, faked at cmd_util as test_launchpad_publish.py
    does.
"""

from __future__ import annotations

import contextlib
import io
import os
import shutil
import socket
import subprocess  # nosec B404 - the tests run this checkout's own module and git
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

from core import cmd_util, image_inputs, launchpad_cmd
from core.gates import NoGo
from core.tests.gitrepo import Repo

ROOT = Path(__file__).resolve().parents[2]

SCRIPT_TEXT = "#!/bin/sh\ntar -cf - -- target/app.jar\n"


def make_tar(*members: tuple[str, ...]) -> bytes:
    """A tar of MEMBERS, each ("file", name, text), ("dir", name), ("symlink",
    name, target), ("hardlink", name, target) or ("fifo", name). Names are
    kept as given: absolute and `..` names are what the hostile tars need."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.PAX_FORMAT) as tf:
        for member in members:
            kind, name = member[0], member[1]
            info = tarfile.TarInfo(name)
            info.mtime = 0
            if kind == "file":
                data = member[2].encode("utf-8")
                info.size, info.mode = len(data), 0o644
                tf.addfile(info, io.BytesIO(data))
                continue
            if kind == "dir":
                info.type, info.mode = tarfile.DIRTYPE, 0o755
            elif kind == "symlink":
                info.type, info.linkname = tarfile.SYMTYPE, member[2]
            elif kind == "hardlink":
                info.type, info.linkname = tarfile.LNKTYPE, member[2]
            elif kind == "fifo":
                info.type = tarfile.FIFOTYPE
            else:
                raise ValueError(kind)
            tf.addfile(info)
    return buf.getvalue()


BENIGN = make_tar(("file", "target/app.jar", "JAR\n"))
BENIGN_MANY = make_tar(
    ("dir", "target/jetty-home"),
    ("file", "target/jetty-home/start.jar", "START\n"),
    ("file", "target/app.war", "WAR\n"),
    ("file", "target/.gitkeep", ""),
    ("file", "docs/generated.txt", "GENERATED\n"),
)


class FakeRun:
    """image_run's stand-in: writes PAYLOAD (bytes, or a function of the call
    number) to the open binary file it is given and returns RC."""

    def __init__(self, payload: Any = BENIGN, rc: int = 0) -> None:
        self.payload, self.rc = payload, rc
        self.calls: list[SimpleNamespace] = []

    def __call__(self, ref: str, cmd: str, env: dict[str, str], stdout: Any) -> int:
        self.calls.append(SimpleNamespace(ref=ref, cmd=cmd, env=dict(env)))
        data = self.payload(len(self.calls)) if callable(self.payload) else self.payload
        stdout.write(data)
        stdout.flush()
        return self.rc


class Fixture(unittest.TestCase):
    """A workload that is a git repository with one commit, a contract of its
    own (.lights-out/, not committed) holding the script, an engine socket,
    and a root to prepare under."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = Repo(self)
        self.sha = self.repo.commit(
            {
                "Dockerfile": "FROM scratch\nCOPY target/app.jar /app.jar\n",
                "pom.xml": "<project/>\n",
                "src/Main.java": "class Main {}\n",
                "docs/readme.txt": "docs\n",
                "README.md": "readme\n",
            },
            "initial",
        )
        # The contract is the repository's own .lights-out/, on disk and not
        # committed: the script is in the toolchain image's build context, and
        # a change to it is not a change of the commit.
        self.contract = Path(self.repo.dir) / ".lights-out"
        self.contract.mkdir()
        self.script = self.contract / image_inputs.SCRIPT
        self.script.write_text(SCRIPT_TEXT, encoding="utf-8")
        self.root = self.tmp / "ctx"
        self.sock = str(self.tmp / "s.sock")
        srv = socket.socket(socket.AF_UNIX)
        srv.bind(self.sock)
        self.addCleanup(srv.close)

    def env(self, **kw: str) -> dict[str, str]:
        env = {
            "WORKLOAD": self.repo.dir,
            "WORKLOAD_CONTRACT": str(self.contract),
            "TOOLCHAIN_IMAGE": "node:24",
            "WORKBENCH_IMAGE": "lo-workbench-test",
            "DOCKER_HOST": "unix://" + self.sock,
            "PATH": os.environ["PATH"],
            "HOME": str(self.tmp),
        }
        env.update(kw)
        return env

    def prepare(self, run: Any, env: dict[str, str] | None = None, root: Path | None = None) -> str:
        return image_inputs.context(env or self.env(), run=run, root=str(root or self.root))

    def under(self, directory: str, rel: str) -> Path:
        return Path(directory) / rel

    def files(self, directory: str) -> set[str]:
        base = Path(directory)
        return {
            str(p.relative_to(base))
            for p in base.rglob("*")
            if p.is_file() and ".git" not in p.relative_to(base).parts
        }

    def no_go(self, run: Any, env: dict[str, str] | None = None, root: Path | None = None) -> str:
        with self.assertRaises(NoGo) as no:
            self.prepare(run, env, root)
        reason = no.exception.reason
        self.assertTrue(reason.strip(), "a refusal that says nothing")
        self.assertNotIn("\n", reason, "the reason is one line")
        return reason


class WithoutTheScriptTests(Fixture):
    """§2: without the script nothing changes: the context is WORKLOAD."""

    def test_the_context_is_the_workload_itself_and_nothing_runs(self) -> None:
        self.script.unlink()
        run = FakeRun()
        env = self.env()
        self.assertEqual(self.prepare(run, env), env["WORKLOAD"])
        self.assertEqual(run.calls, [])
        self.assertFalse(self.root.exists(), "a directory was made for a workload with no script")

    def test_a_contract_directory_that_does_not_exist_is_the_same(self) -> None:
        env = self.env(WORKLOAD_CONTRACT=str(self.tmp / "no-such-contract"))
        run = FakeRun()
        self.assertEqual(self.prepare(run, env), env["WORKLOAD"])
        self.assertEqual(run.calls, [])

    def test_the_script_is_looked_up_by_its_name(self) -> None:
        self.assertEqual(image_inputs.SCRIPT, "image-inputs.sh")

    def test_the_bundled_workload_has_no_script_so_the_demo_builds_what_it_built(self) -> None:
        """The golden rule (docs/adr/0146, Consequences): the bundled app
        declares its port and has no script."""
        self.assertFalse((ROOT / "app" / image_inputs.SCRIPT).exists())
        run = FakeRun()
        env = self.env(WORKLOAD="app", WORKLOAD_CONTRACT="app")
        self.assertEqual(self.prepare(run, env), "app")
        self.assertEqual(run.calls, [])


class PreparedContextTests(Fixture):
    """§2: the HEAD of the workload, cloned under root, plus the tar's files."""

    def test_the_directory_is_absolute_and_directly_under_root(self) -> None:
        got = self.prepare(FakeRun())
        self.assertTrue(os.path.isabs(got), got)
        self.assertEqual(Path(got).resolve().parent, self.root.resolve())
        self.assertTrue(os.path.isdir(got))

    def test_it_holds_what_the_commit_holds_and_what_the_tar_added(self) -> None:
        got = self.prepare(FakeRun(BENIGN_MANY))
        self.assertEqual(self.under(got, "pom.xml").read_text(), "<project/>\n")
        self.assertEqual(self.under(got, "src/Main.java").read_text(), "class Main {}\n")
        self.assertEqual(self.under(got, "docs/readme.txt").read_text(), "docs\n")
        self.assertEqual(self.under(got, "target/jetty-home/start.jar").read_text(), "START\n")
        self.assertEqual(self.under(got, "target/app.war").read_text(), "WAR\n")
        self.assertTrue(self.under(got, "target/.gitkeep").is_file(), "a name that merely starts with .git is not a .git")

    def test_a_new_file_may_go_in_a_directory_the_commit_has(self) -> None:
        got = self.prepare(FakeRun(BENIGN_MANY))
        self.assertEqual(self.under(got, "docs/generated.txt").read_text(), "GENERATED\n")
        self.assertEqual(self.under(got, "docs/readme.txt").read_text(), "docs\n")

    def test_it_is_the_commit_not_the_working_tree(self) -> None:
        """lights-out builds the committed HEAD (docs/adr/0143 §8): an edit
        that is not committed, and a file git does not hold, are not in it."""
        (Path(self.repo.dir) / "README.md").write_text("EDITED, NOT COMMITTED\n", encoding="utf-8")
        (Path(self.repo.dir) / "scratch.txt").write_text("untracked\n", encoding="utf-8")
        got = self.prepare(FakeRun())
        self.assertEqual(self.under(got, "README.md").read_text(), "readme\n")
        self.assertFalse(self.under(got, "scratch.txt").exists())

    def test_a_contract_committed_in_the_repository_is_in_it_too(self) -> None:
        self.repo.commit({".lights-out/workload.env": "A=1\n"}, "contract")  # git add -A: the script too
        self.assertIn(".lights-out/image-inputs.sh", self.repo.git("ls-files"))
        got = self.prepare(FakeRun())
        self.assertEqual(self.under(got, ".lights-out/image-inputs.sh").read_text(), SCRIPT_TEXT)
        self.assertEqual(self.under(got, "target/app.jar").read_text(), "JAR\n")

    def test_the_default_root_is_dot_crew_image_context_under_the_working_directory(self) -> None:
        cwd = self.tmp / "cwd"
        cwd.mkdir()
        before = os.getcwd()
        os.chdir(cwd)
        self.addCleanup(os.chdir, before)
        got = image_inputs.context(self.env(), run=FakeRun())
        self.assertEqual(Path(got).resolve().parent, (cwd / ".crew" / "image-context").resolve())


class WhereTheScriptRunsTests(Fixture):
    """§2: it runs from the repository's root, in the throwaway image of the
    toolchain, never in lights-out's own container."""

    def test_an_image_toolchain_runs_it_in_that_image(self) -> None:
        run = FakeRun()
        self.prepare(run, self.env(TOOLCHAIN_IMAGE="docker.io/library/maven:3.9-eclipse-temurin-21"))
        self.assertEqual(len(run.calls), 1)
        self.assertEqual(run.calls[0].ref, "docker.io/library/maven:3.9-eclipse-temurin-21")

    def test_a_workbench_toolchain_gives_it_the_workbench_image(self) -> None:
        run = FakeRun()
        self.prepare(run, self.env(TOOLCHAIN_IMAGE="workbench"))
        self.assertEqual(len(run.calls), 1)
        self.assertEqual(run.calls[0].ref, "lo-workbench-test")

    def test_a_compose_toolchain_is_refused_with_a_line_and_nothing_runs(self) -> None:
        run = FakeRun()
        reason = self.no_go(run, self.env(TOOLCHAIN_IMAGE="compose:backend-test"))
        self.assertIn("compose", reason.lower())
        self.assertEqual(run.calls, [])
        self.assertFalse(self.root.exists() and os.listdir(self.root), "something was prepared before the refusal")

    def test_the_command_names_the_script(self) -> None:
        run = FakeRun()
        self.prepare(run)
        self.assertIn(image_inputs.SCRIPT, run.calls[0].cmd)

    def test_it_runs_from_the_root_of_the_repository_not_from_the_test_root(self) -> None:
        run = FakeRun()
        self.prepare(run, self.env(WORKLOAD_TEST_ROOT="src"))
        seen = run.calls[0]
        self.assertTrue(
            not seen.env.get("WORKLOAD_TEST_ROOT") or "cd " in seen.cmd,
            f"the script would start in the test root: {seen.env.get('WORKLOAD_TEST_ROOT')!r} {seen.cmd!r}",
        )

    def test_it_is_given_the_workload_in_its_environment(self) -> None:
        run = FakeRun()
        self.prepare(run)
        self.assertEqual(run.calls[0].env["WORKLOAD"], self.repo.dir)


class PreparedOnceTests(Fixture):
    """§2: the key covers the commit and the script; the same key is prepared
    once."""

    def test_the_same_key_is_prepared_once(self) -> None:
        run = FakeRun()
        first = self.prepare(run)
        again = FakeRun(b"", rc=1)  # would refuse if it were asked
        second = self.prepare(again)
        self.assertEqual(second, first)
        self.assertEqual(len(run.calls), 1)
        self.assertEqual(again.calls, [])
        self.assertEqual(self.under(second, "target/app.jar").read_text(), "JAR\n")

    def test_a_script_that_changed_is_prepared_again(self) -> None:
        run = FakeRun(lambda n: make_tar(("file", "target/app.jar", f"BUILD {n}\n")))
        first = self.prepare(run)
        self.script.write_text(SCRIPT_TEXT + "# changed\n", encoding="utf-8")
        second = self.prepare(run)
        self.assertEqual(len(run.calls), 2)
        self.assertNotEqual(second, first)
        self.assertEqual(self.under(second, "target/app.jar").read_text(), "BUILD 2\n")

    def test_a_new_commit_is_prepared_again(self) -> None:
        run = FakeRun(lambda n: make_tar(("file", "target/app.jar", f"BUILD {n}\n")))
        first = self.prepare(run)
        self.repo.commit({"README.md": "second commit\n"}, "second")
        second = self.prepare(run)
        self.assertEqual(len(run.calls), 2)
        self.assertNotEqual(second, first)
        self.assertEqual(self.under(second, "README.md").read_text(), "second commit\n")
        self.assertEqual(self.under(second, "target/app.jar").read_text(), "BUILD 2\n")

    def test_another_workload_is_another_key(self) -> None:
        other = Repo(self)
        other.commit({"Dockerfile": "FROM scratch\n", "other.txt": "other\n"}, "other")
        (Path(other.dir) / ".lights-out").mkdir()
        (Path(other.dir) / ".lights-out" / image_inputs.SCRIPT).write_text(SCRIPT_TEXT, encoding="utf-8")
        run = FakeRun()
        first = self.prepare(run)
        second = self.prepare(run, self.env(WORKLOAD=other.dir, WORKLOAD_CONTRACT=str(Path(other.dir) / ".lights-out")))
        self.assertNotEqual(first, second)
        self.assertEqual(len(run.calls), 2)
        self.assertTrue(self.under(second, "other.txt").is_file())
        self.assertFalse(self.under(second, "pom.xml").exists())


class TheTarIsUntrustedTests(Fixture):
    """§2: it is unpacked in a directory of its own with Python's data
    filter, then merged. A path the commit already holds, a path through a
    link, or a `.git` at any level is refused, and nothing is built.

    Every hostile tar below must be refused with a one-line NoGo; nothing may
    be written outside the directory or in the workload; and nothing may be
    left that a later call, with the same commit and script, would take for a
    good context: it must run the script again and get the good tar's files,
    with the commit's own files as the commit has them."""

    COMMIT = {"Dockerfile", "pom.xml", "README.md", "docs/readme.txt", "src/Main.java"}

    def escapes(self) -> dict[str, bytes]:
        return {
            "a path with ..": make_tar(("file", "../escape.txt", "HOSTILE")),
            "a path that goes up from inside": make_tar(("file", "target/../../escape.txt", "HOSTILE")),
            "a symlink to an absolute path": make_tar(("symlink", "target/link", "/etc")),
            "a symlink that leaves the directory": make_tar(("symlink", "target/link", "../../..")),
            "a hardlink to an absolute path": make_tar(("hardlink", "target/h", "/etc/passwd")),
            "a hardlink that leaves the directory": make_tar(("hardlink", "target/h", "../../etc/passwd")),
            "a pipe": make_tar(("fifo", "target/fifo")),
        }

    def through_links(self) -> dict[str, bytes]:
        return {
            "a file written through a link to a directory of the commit": make_tar(
                ("symlink", "lnk", "docs"), ("file", "lnk/evil.txt", "HOSTILE")
            ),
            "a file written through a link inside target/": make_tar(
                ("symlink", "target/lnk", "../docs"), ("file", "target/lnk/evil.txt", "HOSTILE")
            ),
            "a file written through a link to a directory the tar has": make_tar(
                ("dir", "docs"), ("symlink", "lnk", "docs"), ("file", "lnk/evil.txt", "HOSTILE")
            ),
        }

    def git_directories(self) -> dict[str, bytes]:
        return {
            ".git/config": make_tar(("file", ".git/config", "HOSTILE")),
            "a .git directory": make_tar(("dir", ".git")),
            "a .git file": make_tar(("file", ".git", "gitdir: /elsewhere")),
            "a .git below a directory": make_tar(("file", "sub/.git/hooks/post-checkout", "HOSTILE")),
            "a .git deeper still": make_tar(("file", "a/b/.git/HEAD", "HOSTILE")),
        }

    def what_the_commit_holds(self) -> dict[str, bytes]:
        return {
            "a tracked file overwritten": make_tar(("file", "pom.xml", "HOSTILE")),
            "a tracked file below a directory overwritten": make_tar(("file", "docs/readme.txt", "HOSTILE")),
            "a tracked file replaced by a directory": make_tar(("dir", "README.md"), ("file", "README.md/x", "HOSTILE")),
            "a path below a tracked file": make_tar(("file", "README.md/x", "HOSTILE")),
            "a tracked directory replaced by a file": make_tar(("file", "docs", "HOSTILE")),
            "a good file after a bad one": make_tar(("file", "target/app.jar", "JAR"), ("file", "pom.xml", "HOSTILE")),
        }

    def everything_under(self, directory: Path) -> list[str]:
        return [str(p) for p in directory.rglob("*")] if directory.exists() else []

    def assert_refused_and_left_nothing(self, payload: bytes) -> None:
        status_before = self.repo.git("status", "--porcelain")
        with tempfile.TemporaryDirectory(dir=self.tmp) as sub:
            root = Path(sub) / "ctx"
            run = FakeRun(payload)
            self.no_go(run, root=root)
            self.assertEqual(len(run.calls), 1)
            self.assertEqual(
                [p for p in self.everything_under(self.tmp) if os.path.basename(p) == "escape.txt"], [],
                "a file went where the tar's name said",
            )
            self.assertEqual(self.repo.git("status", "--porcelain"), status_before, "the workload was touched")
            self.assertEqual((Path(self.repo.dir) / "pom.xml").read_text(), "<project/>\n")
            for leftover in self.everything_under(root):
                if os.path.isfile(leftover) and not os.path.islink(leftover):
                    with open(leftover, "rb") as fh:
                        self.assertNotIn(b"HOSTILE", fh.read(), leftover)
            good = FakeRun(BENIGN)
            got = self.prepare(good, root=root)
            self.assertEqual(len(good.calls), 1, "a later call was served from what the refusal left")
            self.assertEqual(self.under(got, "pom.xml").read_text(), "<project/>\n")
            self.assertEqual(self.under(got, "docs/readme.txt").read_text(), "docs\n")
            self.assertEqual(self.files(got) - self.COMMIT, {"target/app.jar"})
            self.assertEqual(self.under(got, "target/app.jar").read_text(), "JAR\n")

    def assert_every_one_refused(self, cases: dict[str, bytes]) -> None:
        for label, payload in cases.items():
            with self.subTest(label):
                self.assert_refused_and_left_nothing(payload)

    def test_a_name_that_leaves_the_directory_a_link_that_does_and_a_pipe_are_refused(self) -> None:
        self.assert_every_one_refused(self.escapes())

    def test_a_path_through_a_link_is_refused(self) -> None:
        self.assert_every_one_refused(self.through_links())

    def test_a_git_at_any_level_is_refused(self) -> None:
        self.assert_every_one_refused(self.git_directories())

    def test_a_path_the_commit_already_holds_is_refused(self) -> None:
        self.assert_every_one_refused(self.what_the_commit_holds())

    def test_an_absolute_path_is_refused_or_kept_inside_the_directory(self) -> None:
        """Python's data filter strips the leading slash and extracts below the
        directory instead of refusing (docs/adr/0146 §2 names the filter and
        says nothing more of absolute names): what must hold is that nothing
        lands where the name says."""
        target = self.tmp / "abs-escape.txt"
        try:
            got = self.prepare(FakeRun(make_tar(("file", str(target), "HOSTILE"))))
        except NoGo as no:
            self.assertNotIn("\n", no.reason)
        else:
            self.assertEqual(Path(got).resolve().parent, self.root.resolve())
        self.assertFalse(target.exists(), "a file went where an absolute name said")


class TheScriptFailingTests(Fixture):
    """§2: it writes a tar to stdout; whatever else is not a tar, or a script
    that failed, is a refusal."""

    def assert_clean_refusal(self, run: FakeRun) -> str:
        reason = self.no_go(run)
        again = FakeRun(BENIGN)
        got = self.prepare(again)
        self.assertEqual(len(again.calls), 1, "a later call was served from what the refusal left")
        self.assertEqual(self.under(got, "target/app.jar").read_text(), "JAR\n")
        return reason

    def test_a_script_that_fails_after_a_valid_tar_is_a_refusal(self) -> None:
        for rc in (1, 2, 125, 127):
            with self.subTest(rc=rc):
                shutil.rmtree(self.root, ignore_errors=True)
                self.assert_clean_refusal(FakeRun(BENIGN, rc=rc))

    def test_an_empty_stdout_is_a_refusal(self) -> None:
        self.assert_clean_refusal(FakeRun(b""))

    def test_garbage_on_stdout_is_a_refusal(self) -> None:
        self.assert_clean_refusal(FakeRun(b"BUILD SUCCESS\n" * 200))

    def test_a_tar_that_stops_in_the_middle_of_a_file_is_a_refusal(self) -> None:
        whole = make_tar(("file", "target/app.jar", "X" * 5000))
        self.assert_clean_refusal(FakeRun(whole[: 512 + 1500]))

    def test_the_same_failing_script_is_asked_again_not_remembered(self) -> None:
        failing = FakeRun(b"", rc=1)
        self.no_go(failing)
        self.no_go(failing)
        self.assertEqual(len(failing.calls), 2)


# --- the command line and the launchpad, through the real image_run ----------

FAKE_COMPOSE = """#!/bin/sh
printf '%s\\n' "$*" >> "$FAKE_LOG"
case " $* " in
  *" build "*) exit 0 ;;
  *" run "*) [ -z "${FAKE_TAR:-}" ] || cat "$FAKE_TAR"; exit "${FAKE_RUN_RC:-0}" ;;
esac
exit 0
"""


class EngineFixture(Fixture):
    """The fake docker-compose of the engine forms, answering `run` with the
    tar in FAKE_TAR, and a working directory of its own."""

    def setUp(self) -> None:
        super().setUp()
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        (self.bin / "docker-compose").write_text(FAKE_COMPOSE, encoding="utf-8")
        (self.bin / "docker-compose").chmod(0o755)
        self.log = self.tmp / "compose.log"
        self.cwd = self.tmp / "cwd"
        self.cwd.mkdir()
        self.tar_file = self.tmp / "answer.tar"

    def answer(self, payload: bytes, rc: int = 0) -> dict[str, str]:
        self.tar_file.write_bytes(payload)
        return {"FAKE_TAR": str(self.tar_file), "FAKE_RUN_RC": str(rc), "FAKE_LOG": str(self.log)}

    def engine_env(self, **kw: str) -> dict[str, str]:
        env = self.env(PATH=str(self.bin) + os.pathsep + os.environ["PATH"], PYTHONPATH=str(ROOT))
        env.update(kw)
        return env

    def compose_calls(self) -> list[str]:
        return self.log.read_text(encoding="utf-8").splitlines() if self.log.is_file() else []

    def run_calls(self) -> list[str]:
        return [c for c in self.compose_calls() if " run " in f" {c} "]


class CommandLineTests(EngineFixture):
    """`python3 -m core.image_inputs`: the directory on stdout and exit 0, or
    nothing on stdout, one `image-inputs: ...` line last on stderr, exit 1."""

    def cli(self, **extra: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "core.image_inputs"],
            cwd=self.cwd,
            env=self.engine_env(**extra),
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )

    def test_the_directory_on_stdout_and_exit_0(self) -> None:
        res = self.cli(**self.answer(BENIGN_MANY))
        self.assertEqual(res.returncode, 0, res.stderr)
        lines = res.stdout.splitlines()
        self.assertEqual(len(lines), 1, res.stdout)
        got = lines[0]
        self.assertTrue(os.path.isabs(got), got)
        self.assertEqual(Path(got).resolve().parent, (self.cwd / ".crew" / "image-context").resolve())
        self.assertEqual(self.under(got, "target/app.war").read_text(), "WAR\n")
        self.assertEqual(self.under(got, "pom.xml").read_text(), "<project/>\n")

    def test_the_script_ran_in_the_throwaway_image_of_the_toolchain(self) -> None:
        res = self.cli(**self.answer(BENIGN))
        self.assertEqual(res.returncode, 0, res.stderr)
        calls = self.run_calls()
        self.assertEqual(len(calls), 1, self.compose_calls())
        self.assertIn(image_inputs.SCRIPT, calls[0])
        self.assertIn(" toolchain ", f" {calls[0]} ")

    def test_a_second_call_prepares_nothing_again(self) -> None:
        first = self.cli(**self.answer(BENIGN))
        second = self.cli(**self.answer(BENIGN))
        self.assertEqual((first.returncode, second.returncode), (0, 0))
        self.assertEqual(second.stdout, first.stdout)
        self.assertEqual(len(self.run_calls()), 1)

    def test_without_the_script_the_workload_itself_and_no_engine_call(self) -> None:
        self.script.unlink()
        res = self.cli(**self.answer(BENIGN))
        self.assertEqual((res.returncode, res.stdout), (0, self.repo.dir + "\n"), res.stderr)
        self.assertEqual(self.compose_calls(), [])
        self.assertFalse((self.cwd / ".crew").exists())

    def test_a_refusal_prints_nothing_on_stdout_and_its_line_last_on_stderr(self) -> None:
        cases = {
            "a hostile tar": lambda: self.answer(make_tar(("file", ".git/config", "HOSTILE"))),
            "a script that fails": lambda: self.answer(BENIGN, rc=3),
            "an empty stdout": lambda: self.answer(b""),
            "a compose toolchain": lambda: {**self.answer(BENIGN), "TOOLCHAIN_IMAGE": "compose:backend-test"},
        }
        for label, answer in cases.items():
            with self.subTest(label):
                shutil.rmtree(self.cwd / ".crew", ignore_errors=True)
                res = self.cli(**answer())
                self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
                self.assertEqual(res.stdout, "")
                last = res.stderr.rstrip("\n").splitlines()[-1]
                self.assertTrue(last.startswith("image-inputs: "), res.stderr)
                self.assertGreater(len(last), len("image-inputs: "))

    def test_a_refusal_leaves_no_context_for_the_next_call(self) -> None:
        bad = self.cli(**self.answer(make_tar(("file", "pom.xml", "HOSTILE"))))
        self.assertEqual(bad.returncode, 1, bad.stderr)
        good = self.cli(**self.answer(BENIGN))
        self.assertEqual(good.returncode, 0, good.stderr)
        got = good.stdout.strip()
        self.assertEqual(self.under(got, "pom.xml").read_text(), "<project/>\n")
        self.assertEqual(len(self.run_calls()), 2, "the second call was served from what the first left")


class LaunchpadPublishTests(EngineFixture):
    """The launchpad publishes the checked-out HEAD when the registry has not
    got it (docs/adr/0140 §1): with the contract's script, from the prepared
    directory (docs/adr/0146 §2); without it, from WORKLOAD as before."""

    HEAD_TAG = "sha-0123456789abcdef0123456789abcdef01234567"
    REBUILT = "localhost:5050/backend@sha256:" + "2" * 64

    def launch(self, **extra: str) -> SimpleNamespace:
        calls: list[tuple[str, tuple[str, ...], dict[str, str]]] = []
        verifies = [(1, ""), (0, self.REBUILT)]

        def cp(rc: int = 0, stdout: str = "") -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(args=["stub"], returncode=rc, stdout=stdout, stderr="")

        def deliver(proc: subprocess.CompletedProcess[str], kwargs: dict[str, Any]) -> subprocess.CompletedProcess[str]:
            if kwargs.get("capture_stdout"):
                return proc
            if kwargs.get("stdout_to_stderr"):
                sys.stderr.write(proc.stdout)
            elif not kwargs.get("suppress_stdout"):
                sys.stdout.write(proc.stdout)
            return cp(proc.returncode)

        def fake_sh(script: object, *args: str, **kwargs: Any) -> subprocess.CompletedProcess[str]:
            s = str(script)
            calls.append((s, args, dict(kwargs.get("env") or {})))
            if s.endswith("status.sh"):
                proc = cp(0, '{"stable": "v1.0.0"}')
            elif s.endswith("evaluate.sh"):
                proc = cp(0, "false")
            elif s.endswith("verify.sh"):
                rc, out = verifies.pop(0)
                proc = cp(rc, out)
            elif s.endswith("sbom.sh"):
                proc = cp(0, "sha256:sbom")
            elif s.endswith("verify/slo.sh"):
                proc = cp(0, "GO: slo")
            else:
                proc = cp(0)
            return deliver(proc, kwargs)

        def fake_py(script: object, *args: str, **kwargs: Any) -> subprocess.CompletedProcess[str]:
            calls.append((str(script), args, dict(kwargs.get("env") or {})))
            if args and args[0] == "stage":
                return deliver(cp(0, '[{"pct": 5}]'), kwargs)
            return deliver(cp(0), kwargs)

        env = self.engine_env(
            CANARY_VERSION="0.2.0-canary",
            CANARY_TAG=self.HEAD_TAG,
            APP_TAG=self.HEAD_TAG,
            DELIVERY="mockdel",
            METRICS="mockmet",
            REGISTRY="mockreg",
            FLAGS="mockflags",
            STAGE_SECONDS="0",
            STABLE_TAG_FILE=str(self.tmp / "no-stable-tag"),
            **extra,
        )
        before = os.getcwd()
        os.chdir(self.cwd)
        out, err = io.StringIO(), io.StringIO()
        try:
            with mock.patch.object(cmd_util, "run_sh", side_effect=fake_sh), \
                    mock.patch.object(cmd_util, "run_py", side_effect=fake_py), \
                    mock.patch.dict(os.environ, env), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                try:
                    rc: object = launchpad_cmd.main([], env=env, sleep_fn=lambda _s: None)
                except SystemExit as exc:
                    rc = exc.code
        finally:
            os.chdir(before)
        return SimpleNamespace(rc=rc, stdout=out.getvalue(), stderr=err.getvalue(), calls=calls)

    def publishes(self, r: SimpleNamespace) -> list[tuple[str, tuple[str, ...], dict[str, str]]]:
        return [c for c in r.calls if c[0].endswith("publish.sh")]

    def test_with_the_script_the_publish_builds_from_the_prepared_directory(self) -> None:
        r = self.launch(**self.answer(BENIGN))
        self.assertEqual(r.rc, 0, r.stdout + r.stderr)
        self.assertEqual(r.stdout, "GO: launchpad\n")
        published = self.publishes(r)
        self.assertEqual(len(published), 1, r.calls)
        _, args, env = published[0]
        self.assertEqual(args, (self.HEAD_TAG,))
        workload = env["WORKLOAD"]
        self.assertNotEqual(os.path.realpath(workload), os.path.realpath(self.repo.dir))
        self.assertEqual(Path(workload).resolve().parent, (self.cwd / ".crew" / "image-context").resolve())
        self.assertEqual(self.under(workload, "target/app.jar").read_text(), "JAR\n")
        self.assertEqual(self.under(workload, "pom.xml").read_text(), "<project/>\n")
        self.assertEqual(len(self.run_calls()), 1, self.compose_calls())

    def test_without_the_script_the_workload_is_what_it_was_and_the_engine_is_not_called(self) -> None:
        self.script.unlink()
        r = self.launch(**self.answer(BENIGN))
        self.assertEqual(r.rc, 0, r.stdout + r.stderr)
        published = self.publishes(r)
        self.assertEqual(len(published), 1, r.calls)
        self.assertEqual(published[0][2]["WORKLOAD"], self.repo.dir)
        self.assertEqual(self.compose_calls(), [])
        self.assertFalse((self.cwd / ".crew" / "image-context").exists())

    def test_a_refused_preparation_is_a_nogo_before_any_publish(self) -> None:
        cases = {
            "a hostile tar": lambda: self.answer(make_tar(("file", ".git/config", "HOSTILE"))),
            "a script that fails": lambda: self.answer(BENIGN, rc=1),
        }
        for label, answer in cases.items():
            with self.subTest(label):
                shutil.rmtree(self.cwd / ".crew", ignore_errors=True)
                r = self.launch(**answer())
                self.assertEqual(r.rc, 1, r.stdout + r.stderr)
                self.assertEqual(len(r.stdout.splitlines()), 1, r.stdout)
                self.assertTrue(r.stdout.startswith("NO-GO: launchpad — "), r.stdout)
                self.assertEqual(self.publishes(r), [], "something was published after a refused preparation")
                self.assertEqual([c for c in r.calls if c[0].endswith("deploy.sh")], [])


if __name__ == "__main__":
    unittest.main()
