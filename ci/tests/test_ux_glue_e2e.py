"""E2E integration tests for ADR 0108 UX Glue: start-plan -> Make/go, --engine Go/compose gates, and promote clarity.

Kept under ci/tests/ so core/tests/ stays strictly vendor-free, app-free, and model-free.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# core/tests/test_entrypoint_attach_dir.py makes and removes a test-<hex> directory
# in /tmp/lights-out/attached, which in the gates image is this checkout; a
# copy of ROOT made meanwhile must skip it, or the copy races its removal.
TRANSIENT = "test-" + "[0-9a-f]" * 32


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.name=test",
            "-c",
            "user.email=test@invalid",
            "-c",
            "commit.gpgsign=false",
            *args,
        ],
        check=True,
        capture_output=True,
        text=True,
    )


def _read_calls(log_path: Path) -> list[list[str]]:
    if not log_path.is_file():
        return []
    raw = log_path.read_bytes()
    calls: list[list[str]] = []
    for chunk in raw.split(b"\x00\x00"):
        if not chunk:
            continue
        args = [part.decode("utf-8", errors="replace") for part in chunk.split(b"\x00") if part]
        if args:
            calls.append(args)
    return calls


def _extract_mount_pairs(argv: list[str]) -> list[str]:
    mounts: list[str] = []
    i = 0
    while i < len(argv):
        if argv[i] == "-v" and i + 1 < len(argv):
            mounts.append(argv[i + 1])
            i += 2
        elif argv[i].startswith("-v="):
            mounts.append(argv[i][3:])
            i += 1
        else:
            i += 1
    return mounts


def _extract_env_flags(argv: list[str]) -> list[str]:
    envs: list[str] = []
    i = 0
    while i < len(argv):
        if argv[i] == "-e" and i + 1 < len(argv):
            envs.append(argv[i + 1])
            i += 2
        elif argv[i].startswith("-e="):
            envs.append(argv[i][3:])
            i += 1
        else:
            i += 1
    return envs


class GoRegistryEntryWaitTests(unittest.TestCase):
    """docs/adr/0143 §7: `./go up` writes the localhost:5050 registry entry
    (docs/adr/0025) and, only when it has just written it, sleeps 6 s before
    its next engine call: podman's API service exits after 5 s without a
    connection and reads the entry when it starts again. The line it writes
    adds what to do if another client keeps the service alive: restart it.

    The fake podman logs every call with whether the entry is there when the
    call starts, and a fake `sleep` logs itself in the same file, so the order
    of the two is the test's evidence."""

    @classmethod
    def setUpClass(cls) -> None:
        if not shutil.which("git"):
            raise unittest.SkipTest("git is required")
        cls.base = Path(tempfile.mkdtemp(prefix="go-registry-")).resolve()
        cls.addClassCleanup(shutil.rmtree, cls.base, True)
        cls.ws = cls.base / "repo"
        shutil.copytree(
            ROOT,
            cls.ws,
            ignore=shutil.ignore_patterns(".git", ".crew", ".attached", ".gates-out", "__pycache__", TRANSIENT),
        )
        _git(cls.ws, "init", "-q")
        _git(cls.ws, "add", "-A")
        _git(cls.ws, "commit", "-q", "-m", "snapshot")
        cls.tools = cls.base / "tools"
        cls.tools.mkdir()
        for tool in (
            "sh", "awk", "sed", "grep", "tr", "sort", "head", "tail", "cut", "cksum", "cat", "uname", "basename",
            "dirname", "mkdir", "rm", "mktemp", "id", "env", "wc", "stat", "date", "git", "cp", "tee", "printf",
            "ln", "tar", "find", "xargs", "expr",
        ):
            found = shutil.which(tool)
            if found:
                (cls.tools / tool).symlink_to(found)

    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp(prefix="home-", dir=self.base)).resolve()
        self.events = self.home / "events.log"
        bindir = self.home / "bin"
        bindir.mkdir()
        (bindir / "podman").write_text(
            f"""#!/bin/sh
written=no
[ -f "$HOME/.config/containers/registries.conf.d/999-lights-out-local.conf" ] && written=yes
[ -f "$HOME/machine-entry" ] && written=yes
printf 'podman %s | entry=%s\\n' "$*" "$written" >> {str(self.events)!r}
case "$*" in
  *"machine list"*) printf '%s' "${{FAKE_MACHINE_LIST:-}}"; exit 0 ;;
  *"machine ssh"*"test -f"*) [ -f "$HOME/machine-entry" ]; exit $? ;;
  *"machine ssh"*"tee"*) cat > "$HOME/machine-entry"; exit 0 ;;
  *"RemoteSocket.Path"*) printf '%s\\n' "$FAKE_SOCK"; exit 0 ;;
  *"RemoteSocket.Exists"*) printf 'true\\n'; exit 0 ;;
esac
exit 0
""",
            encoding="utf-8",
        )
        (bindir / "sleep").write_text(
            f"#!/bin/sh\nprintf 'sleep %s\\n' \"$*\" >> {str(self.events)!r}\n", encoding="utf-8"
        )
        for name in ("podman", "sleep"):
            (bindir / name).chmod(0o755)
        self.bindir = bindir
        self.sock_path = str(self.home / "podman.sock")
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(self.sock_path)
        self.addCleanup(srv.close)

    def go_up(self, **extra: str) -> subprocess.CompletedProcess[str]:
        env = {
            "PATH": f"{self.bindir}:{self.tools}",
            "HOME": str(self.home),
            "FAKE_SOCK": self.sock_path,
            # Not the point here: the preflight looks at this machine's memory and ports.
            "LIGHTS_OUT_PREFLIGHT_DONE": "1",
            **extra,
        }
        return subprocess.run(["sh", "./go", "up"], cwd=self.ws, env=env, capture_output=True, text=True, check=False)

    def log(self) -> list[str]:
        return self.events.read_text(encoding="utf-8").splitlines() if self.events.is_file() else []

    def assert_waited_once_right_after_the_write(self, log: list[str]) -> None:
        self.assertEqual(log.count("sleep 6"), 1, log)
        self.assertEqual([ln for ln in log if ln.startswith("sleep")], ["sleep 6"], log)
        first_after = next(i for i, ln in enumerate(log) if ln.startswith("podman") and ln.endswith("entry=yes"))
        self.assertEqual(log[first_after - 1], "sleep 6", f"the first engine call after the write has no wait before it: {log}")

    def test_the_entry_written_in_the_users_config_is_waited_for_once(self) -> None:
        res = self.go_up()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(
            (self.home / ".config/containers/registries.conf.d/999-lights-out-local.conf").is_file(), res.stderr
        )
        self.assert_waited_once_right_after_the_write(self.log())

    def test_the_entry_written_inside_the_machine_is_waited_for_once(self) -> None:
        res = self.go_up(FAKE_MACHINE_LIST="podman-machine-default*\n")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue((self.home / "machine-entry").is_file(), res.stderr)
        self.assert_waited_once_right_after_the_write(self.log())

    def test_a_second_up_finds_the_entry_and_does_not_wait(self) -> None:
        first = self.go_up()
        self.assertEqual(first.returncode, 0, first.stderr)
        self.events.unlink()
        second = self.go_up()
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertNotIn("sleep 6", self.log())
        self.assertFalse([ln for ln in self.log() if ln.startswith("sleep")], self.log())
        self.assertNotIn("wrote", second.stderr)

    def test_an_entry_somebody_else_wrote_is_not_waited_for(self) -> None:
        conf = self.home / ".config/containers/registries.conf.d/999-lights-out-local.conf"
        conf.parent.mkdir(parents=True)
        conf.write_text("# put here by someone else\n", encoding="utf-8")
        res = self.go_up()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse([ln for ln in self.log() if ln.startswith("sleep")], self.log())

    def test_the_wrote_line_says_what_to_do_if_another_client_keeps_the_service_alive(self) -> None:
        for label, extra in (("the user's config", {}), ("the machine", {"FAKE_MACHINE_LIST": "mach*\n"})):
            with self.subTest(label):
                shutil.rmtree(self.home / ".config", ignore_errors=True)
                (self.home / "machine-entry").unlink(missing_ok=True)
                res = self.go_up(**extra)
                wrote = [ln for ln in res.stderr.splitlines() if "wrote" in ln and "localhost:5050" in ln]
                self.assertEqual(len(wrote), 1, res.stderr)
                self.assertRegex(wrote[0], r"(?i)restart")


class MakeUpBuildsThenStartsTests(unittest.TestCase):
    """docs/adr/0143 §8: `make up` runs `compose build`, then `compose up -d`.
    A failed build says that an image did not build, that the error is above,
    and that lights-out builds the committed HEAD, so a file git does not hold
    is not there. The line about ports stays for a failed start.

    The compose of this test is a script that logs its arguments; the adapters'
    readiness scripts and the publish step are left out (PLANE_ADAPTERS, MAKE),
    since the order of the two compose calls is what is under test."""

    @classmethod
    def setUpClass(cls) -> None:
        if not shutil.which("make"):
            raise unittest.SkipTest("make is required")
        cls.base = Path(tempfile.mkdtemp(prefix="make-up-")).resolve()
        cls.addClassCleanup(shutil.rmtree, cls.base, True)
        cls.ws = cls.base / "repo"
        shutil.copytree(
            ROOT,
            cls.ws,
            ignore=shutil.ignore_patterns(".git", ".crew", ".attached", ".gates-out", "__pycache__", TRANSIENT),
        )
        (cls.ws / ".crew").mkdir()
        (cls.ws / ".crew" / "cosign.key").write_text("not a key, only there\n", encoding="utf-8")
        cls.log = cls.base / "compose.log"
        cls.compose = cls.base / "compose"
        cls.compose.write_text(
            f"""#!/bin/sh
printf '%s\\n' "$*" >> {str(cls.log)!r}
case "$1" in
  build) [ -z "${{FAKE_BUILD_FAILS:-}}" ] || {{ echo "ERROR: the build of backend failed: COPY target/ no such file" >&2; exit 1; }} ;;
  up) [ -z "${{FAKE_UP_FAILS:-}}" ] || {{ echo "ERROR: port is already allocated" >&2; exit 1; }} ;;
esac
exit 0
""",
            encoding="utf-8",
        )
        cls.compose.chmod(0o755)

    def make_up(self, **env: str) -> subprocess.CompletedProcess[str]:
        self.log.unlink(missing_ok=True)
        return subprocess.run(
            ["make", "--no-print-directory", "up", f"COMPOSE={self.compose}", "PLANE_ADAPTERS=", "MAKE=true", "READY_TIMEOUT=1"],
            cwd=self.ws,
            env={**os.environ, **env},
            capture_output=True,
            text=True,
            check=False,
        )

    def calls(self) -> list[list[str]]:
        return [ln.split() for ln in self.log.read_text(encoding="utf-8").splitlines()] if self.log.is_file() else []

    def test_it_builds_then_starts(self) -> None:
        res = self.make_up()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        calls = self.calls()
        self.assertEqual(len(calls), 2, calls)
        self.assertEqual(calls[0][0], "build", calls)
        self.assertEqual(calls[1][0], "up", calls)
        self.assertIn("-d", calls[1], calls)
        self.assertNotIn("--build", calls[1], "up builds again what build has just built")

    def test_a_failed_build_says_the_image_did_not_build_and_starts_nothing(self) -> None:
        res = self.make_up(FAKE_BUILD_FAILS="1")
        self.assertNotEqual(res.returncode, 0)
        self.assertEqual([c[0] for c in self.calls()], ["build"], "something was started after a failed build")
        self.assertIn("ERROR: the build of backend failed", res.stderr, "the engine's own error is not hidden")
        line = " ".join(res.stderr.split()).lower()
        self.assertIn("did not build", line)
        self.assertIn("above", line)
        self.assertIn("committed head", line)
        self.assertNotIn("port is already taken", line, "a failed build is not a port conflict")

    def test_a_failed_start_still_names_the_ports(self) -> None:
        res = self.make_up(FAKE_UP_FAILS="1")
        self.assertNotEqual(res.returncode, 0)
        self.assertEqual([c[0] for c in self.calls()], ["build", "up"])
        line = " ".join(res.stderr.split())
        self.assertIn("If a port is already taken", line)
        self.assertNotIn("did not build", line.lower())


class TheDemoStartsThePlaneOnceTests(unittest.TestCase):
    """docs/adr/0093 §3, amended 2027-01-02: `make e2e` on its own brings the
    plane up first; in `make demo` the plane is up by then, whoever started it,
    and no stage starts it, builds it or publishes its image a second time.

    The make of this test logs each target it is asked for and whether it was
    told the plane is up; the adapters and the audit are left to fail or not,
    since what each stage asks for is what is under test."""

    def setUp(self) -> None:
        if not shutil.which("make"):
            self.skipTest("make is required")
        self.base = Path(tempfile.mkdtemp(prefix="plane-once-")).resolve()
        self.addCleanup(shutil.rmtree, self.base, True)
        self.log = self.base / "make.log"
        self.make = self.base / "make"
        self.make.write_text(
            f"""#!/bin/sh
for a in "$@"; do case "$a" in -*|*=*) ;; *) printf '%s %s\\n' "$a" "${{LIGHTS_OUT_PLANE_UP:-0}}" >> {str(self.log)!r} ;; esac; done
""",
            encoding="utf-8",
        )
        self.make.chmod(0o755)
        (self.base / "ci.rc").write_text("0\n", encoding="utf-8")
        for name in ("ci.out", "ci.err"):
            (self.base / name).write_text("", encoding="utf-8")

    def asked(self, goal: str, **env: str) -> list[str]:
        clean = {k: v for k, v in os.environ.items() if k not in ("LIGHTS_OUT_PLANE_UP", "MAKEFLAGS", "MFLAGS", "MAKELEVEL")}
        subprocess.run(
            [
                "make",
                "--no-print-directory",
                goal,
                f"MAKE={self.make}",
                f"DEMO_DIR={self.base}",
                f"REPLAY_TICKETS={self.base / 'tickets'}",
                f"RELEASE_RECORD={self.base / 'release.json'}",
                "STATE_STORE=none",
                "DEMO_BUDGET_SECONDS=0",
            ],
            cwd=ROOT,
            env={**clean, "LIGHTS_OUT_CI_DIR": str(self.base), **env},
            capture_output=True,
            text=True,
            check=False,
        )
        return self.log.read_text(encoding="utf-8").splitlines() if self.log.is_file() else []

    def test_e2e_alone_starts_the_plane_first(self) -> None:
        self.assertEqual(self.asked("e2e")[:1], ["up 0"])

    def test_e2e_told_the_plane_is_up_does_not_start_it(self) -> None:
        self.assertNotIn("up 1", self.asked("e2e", LIGHTS_OUT_PLANE_UP="1"))

    def test_the_demo_on_a_plane_go_started_never_starts_it(self) -> None:
        asked = self.asked("demo", LIGHTS_OUT_PLANE_UP="1")
        self.assertIn("e2e 1", asked)
        self.assertNotIn("up", [line.split()[0] for line in asked])

    def test_the_demo_on_its_own_starts_it_once_and_says_so_to_e2e(self) -> None:
        asked = self.asked("demo")
        self.assertEqual([line.split()[0] for line in asked].count("up"), 1, asked)
        self.assertLess(asked.index("up 0"), asked.index("smoke 0"))
        self.assertIn("e2e 1", asked)


class MakeBuildsFromThePreparedContextTests(unittest.TestCase):
    """docs/adr/0146 §2: when the contract has `image-inputs.sh`, `make up`
    and `make publish` build with WORKLOAD set to the directory
    `python3 -m core.image_inputs` prints; without the script WORKLOAD is what
    it was and that command is not run; a preparation that fails fails the
    target before any build.

    The compose of this test logs its arguments and the WORKLOAD it was run
    with; a `python3` first on PATH logs itself, answers `-m core.image_inputs`
    with a directory of the test's own (or refuses) and runs the real one for
    anything else; the registry is an adapter of the test's own whose publish
    logs WORKLOAD. All three write to one log, so the order is the evidence."""

    TAG = "sha-0123456789abcdef"

    @classmethod
    def setUpClass(cls) -> None:
        if not shutil.which("make"):
            raise unittest.SkipTest("make is required")
        cls.base = Path(tempfile.mkdtemp(prefix="make-ctx-")).resolve()
        cls.addClassCleanup(shutil.rmtree, cls.base, True)
        cls.ws = cls.base / "repo"
        shutil.copytree(
            ROOT,
            cls.ws,
            ignore=shutil.ignore_patterns(".git", ".crew", ".attached", ".gates-out", "__pycache__", TRANSIENT),
        )
        (cls.ws / ".crew").mkdir()
        (cls.ws / ".crew" / "cosign.key").write_text("not a key, only there\n", encoding="utf-8")
        cls.events = cls.base / "events.log"
        cls.compose = cls.base / "compose"
        cls.compose.write_text(
            f"""#!/bin/sh
printf 'compose %s|%s\\n' "${{WORKLOAD-unset}}" "$*" >> {str(cls.events)!r}
case "$1" in
  build) [ -z "${{FAKE_BUILD_FAILS:-}}" ] || exit 1 ;;
esac
exit 0
""",
            encoding="utf-8",
        )
        cls.compose.chmod(0o755)
        real_python = shutil.which("python3")
        if not real_python:
            raise unittest.SkipTest("python3 is required")
        cls.pybin = cls.base / "pybin"
        cls.pybin.mkdir()
        (cls.pybin / "python3").write_text(
            f"""#!/bin/sh
printf 'python %s\\n' "$*" >> {str(cls.events)!r}
case "$*" in
  *image_inputs*)
    [ -z "${{FAKE_PREP_FAILS:-}}" ] || {{ echo "image-inputs: the test refuses this" >&2; exit 1; }}
    printf '%s\\n' "$FAKE_CONTEXT"
    exit 0 ;;
esac
exec {real_python!r} "$@"
""",
            encoding="utf-8",
        )
        (cls.pybin / "python3").chmod(0o755)
        registry = cls.ws / "adapters" / "fakereg"
        registry.mkdir()
        (registry / "publish.sh").write_text(
            f"printf 'publish %s|%s\\n' \"$WORKLOAD\" \"$*\" >> {str(cls.events)!r}\n", encoding="utf-8"
        )

    def setUp(self) -> None:
        self.events.unlink(missing_ok=True)
        self.script = self.ws / "app" / "image-inputs.sh"
        self.addCleanup(self.script.unlink, True)

    def with_script(self) -> Path:
        """The contract has the script, and the directory the preparation prints
        is a directory of the test's own (what a clone of the workload holds)."""
        self.script.write_text("#!/bin/sh\ntar -cf - -- target/app.jar\n", encoding="utf-8")
        context = Path(tempfile.mkdtemp(prefix="context-", dir=self.base)).resolve()
        shutil.copytree(self.ws / "app", context, dirs_exist_ok=True)
        return context

    def make(self, *args: str, context: Path | None = None, **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["make", "--no-print-directory", *args, f"COMPOSE={self.compose}", "PLANE_ADAPTERS=", "READY_TIMEOUT=1",
             "REGISTRY=fakereg"],
            cwd=self.ws,
            env={**os.environ, "PATH": f"{self.pybin}{os.pathsep}{os.environ['PATH']}", "FAKE_CONTEXT": str(context or ""),
                 **env},
            capture_output=True,
            text=True,
            check=False,
        )

    def log(self) -> list[str]:
        return self.events.read_text(encoding="utf-8").splitlines() if self.events.is_file() else []

    def preparations(self) -> list[int]:
        return [i for i, ln in enumerate(self.log()) if ln.startswith("python") and "image_inputs" in ln]

    def compose_calls(self, verb: str) -> list[tuple[int, str]]:
        """(position in the log, WORKLOAD) of each compose call whose first argument is VERB."""
        found = []
        for i, ln in enumerate(self.log()):
            if ln.startswith("compose "):
                workload, _, args = ln[len("compose "):].partition("|")
                if args.split()[:1] == [verb]:
                    found.append((i, workload))
        return found

    def publishes(self) -> list[tuple[str, str]]:
        return [tuple(ln[len("publish "):].split("|", 1)) for ln in self.log() if ln.startswith("publish ")]  # type: ignore[misc]

    def test_up_builds_from_the_prepared_directory_after_preparing_it(self) -> None:
        context = self.with_script()
        res = self.make("up", "MAKE=true", context=context)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        prep = self.preparations()
        self.assertTrue(prep, self.log())
        builds = self.compose_calls("build")
        self.assertEqual(len(builds), 1, self.log())
        self.assertEqual(os.path.realpath(builds[0][1]), str(context), "the image was built from another directory")
        self.assertLess(min(prep), builds[0][0], "the build came before the preparation")

    def test_up_without_the_script_builds_from_the_workload_and_never_asks_for_a_context(self) -> None:
        res = self.make("up", "MAKE=true")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        builds = self.compose_calls("build")
        self.assertEqual(len(builds), 1, self.log())
        self.assertEqual(builds[0][1], "app", "WORKLOAD is not what it was")
        self.assertEqual(self.preparations(), [], "python was asked for a context of a workload with no script")

    def test_a_failed_preparation_fails_up_before_any_build(self) -> None:
        context = self.with_script()
        res = self.make("up", "MAKE=true", context=context, FAKE_PREP_FAILS="1")
        self.assertNotEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(self.compose_calls("build"), [], "an image was built after a refused preparation")
        self.assertEqual(self.compose_calls("up"), [], "the plane was started after a refused preparation")
        self.assertIn("image-inputs: the test refuses this", res.stderr, "the reason is not shown")

    def test_publish_builds_from_the_prepared_directory(self) -> None:
        context = self.with_script()
        res = self.make("publish", f"TAG={self.TAG}", context=context)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(len(self.publishes()), 1, self.log())
        workload, args = self.publishes()[0]
        self.assertEqual(os.path.realpath(workload), str(context))
        self.assertEqual(args, self.TAG)

    def test_publish_without_the_script_builds_from_the_workload(self) -> None:
        res = self.make("publish", f"TAG={self.TAG}")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(self.publishes(), [("app", self.TAG)])
        self.assertEqual(self.preparations(), [])

    def test_a_failed_preparation_fails_publish_before_the_registry_is_asked(self) -> None:
        context = self.with_script()
        res = self.make("publish", f"TAG={self.TAG}", context=context, FAKE_PREP_FAILS="1")
        self.assertNotEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(self.publishes(), [], "an image was published after a refused preparation")
        self.assertIn("image-inputs: the test refuses this", res.stderr)

    def test_up_publishes_the_stable_from_the_prepared_directory_too(self) -> None:
        """`up` ends by publishing the stable (docs/adr/0025 §3): the same
        image, from the same directory."""
        context = self.with_script()
        res = self.make("up", context=context)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(len(self.publishes()), 1, self.log())
        self.assertEqual(os.path.realpath(self.publishes()[0][0]), str(context))
        self.assertEqual(os.path.realpath(self.compose_calls("build")[0][1]), str(context))


class StartPlanEndToEndWiringTests(unittest.TestCase):
    """Verify ./go start output auto-wires real Makefile and ./go host resolution."""

    def setUp(self) -> None:
        if not shutil.which("make"):
            self.fail("make is required")
        self.tmp = Path(tempfile.mkdtemp(prefix="ux-start-e2e-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)

        self.ws = self.tmp / "repo"
        shutil.copytree(
            ROOT,
            self.ws,
            ignore=shutil.ignore_patterns(".git", ".crew", ".attached", ".gates-out", "__pycache__", TRANSIENT),
        )
        _git(self.ws, "init", "-q")
        _git(self.ws, "add", "-A")
        _git(self.ws, "commit", "-q", "-m", "snapshot")

    def _setup_fake_podman(self) -> tuple[Path, Path, Path]:
        tools = self.tmp / "tools"
        if not tools.exists():
            tools.mkdir()
            for tool in (
                "sh", "awk", "sed", "grep", "tr", "sort", "head", "tail", "cut", "cksum",
                "cat", "uname", "basename", "dirname", "mkdir", "rm", "mktemp", "id",
                "env", "wc", "stat", "date", "git",
            ):
                found = shutil.which(tool)
                if found:
                    (tools / tool).symlink_to(found)
        bindir = self.tmp / "bin"
        bindir.mkdir(exist_ok=True)
        go_log = self.tmp / "go-podman.log"
        podman = bindir / "podman"
        podman.write_text(
            f"""#!/bin/sh
for a do printf '%s\\0' "$a" >> {str(go_log)!r}; done
printf '\\0' >> {str(go_log)!r}
case "$*" in
  *"RemoteSocket.Path"*) printf '/tmp/fake-podman.sock\\n'; exit 0 ;;
  *"RemoteSocket.Exists"*) printf 'true\\n'; exit 0 ;;
  *"Client.Version"*) printf '5.0.0\\n'; exit 0 ;;
esac
exit 0
""",
            encoding="utf-8",
        )
        podman.chmod(0o755)
        return bindir, tools, go_log

    def test_start_plan_wires_cloud_plugin_and_provider_into_makefile_and_go(self) -> None:
        (self.ws / ".env").write_text("ANTHROPIC_API_KEY=sk-ant-test-value\n", encoding="utf-8")
        res_start = subprocess.run(
            [
                "sh",
                "core/start.sh",
                "start",
                "--non-interactive",
                "--preset",
                "strict",
                "--provider",
                "anthropic",
                "--harness",
                "claude-code",
                "--delivery",
                "gcp-cloud-deploy",
                "--ticket-budget-usd",
                "4.00",
                "--day-budget-usd",
                "16.00",
            ],
            cwd=self.ws,
            env={
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                "HOME": str(self.tmp),
                "LIGHTS_OUT_DOCTOR_RC": "0",
                "LIGHTS_OUT_DOCTOR_OUT": "GO: doctor",
                "LIGHTS_OUT_DOCTOR_ERR": "",
            },
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res_start.returncode, 0, res_start.stdout + res_start.stderr)
        plan = (self.ws / ".crew" / "start-plan.env").read_text(encoding="utf-8")
        self.assertIn("DELIVERY=outside/gcp-cloud-deploy", plan)
        self.assertIn("MODEL=claude-sonnet-5-5", plan)
        self.assertIn(f"ADAPTERS_PATH={(self.ws / 'plugins' / 'cloud').resolve()}", plan)

        # cloud-setup, next, and start remain runnable even before delivery-conformance admits outside/gcp-cloud-deploy
        res_cs = subprocess.run(
            ["make", "--no-print-directory", "cloud-setup", "CLOUD=gcp-cloud-deploy"],
            cwd=self.ws,
            env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(self.tmp)},
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res_cs.returncode, 0, res_cs.stdout + res_cs.stderr)
        self.assertTrue(res_cs.stdout.startswith("GO: cloud-setup — gcp-cloud-deploy"))

        # Make exposes start-plan values when not in demo/ci/e2e/corpus, while up still enforces admission
        probe_mk = self.ws / "ux-probe.mk"
        probe_mk.write_text(
            "include Makefile\n.PHONY: dump\n"
            "dump:\n\t@printf '%s|%s|%s|%s|%s|%s|%s\\n' "
            "\"$(PROFILE)\" \"$(MODEL_PROVIDER)\" \"$(MODEL)\" \"$(AGENT_HARNESS)\" \"$(DELIVERY)\" \"$(DECIDE)\" \"$(ADAPTERS_PATH)\"\n",
            encoding="utf-8",
        )
        res_dump = subprocess.run(
            ["make", "--no-print-directory", "-f", "ux-probe.mk", "dump"],
            cwd=self.ws,
            env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(self.tmp)},
            capture_output=True,
            text=True,
            check=False,
        )
        # Note: dump is not exempted from ADMIT, so it must be refused until conformance runs;
        # next IS exempted from ADMIT and sees the wired env!
        self.assertNotEqual(res_dump.returncode, 0)
        self.assertIn("delivery-conformance GO", res_dump.stderr)

        res_next = subprocess.run(
            ["make", "--no-print-directory", "next", "NEXT_ARGS=--json"],
            cwd=self.ws,
            env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(self.tmp)},
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res_next.returncode, 0, res_next.stdout + res_next.stderr)
        info = json.loads(res_next.stdout)
        self.assertEqual(info["provider"]["name"], "anthropic")
        self.assertEqual(info["provider"]["harness"], "claude-code")
        self.assertEqual(info["provider"]["profile"], "l1")

        # Verify ./go does NOT force PROFILE=l0 and DOES mount ADAPTERS_PATH from start-plan.env
        bindir, tools, go_log = self._setup_fake_podman()
        go_log.unlink(missing_ok=True)
        res_go = subprocess.run(
            ["sh", "./go", "next", "--json"],
            cwd=self.ws,
            env={"PATH": f"{bindir}:{tools}", "HOME": str(self.tmp)},
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res_go.returncode, 0, res_go.stderr)
        argv = next(c for c in _read_calls(go_log) if c and c[0] == "run")
        envs = _extract_env_flags(argv)
        mounts = _extract_mount_pairs(argv)
        self.assertNotIn("PROFILE=l0", envs)
        cloud_dir = str((self.ws / "plugins" / "cloud").resolve())
        self.assertIn(f"ADAPTERS_PATH={cloud_dir}", envs)
        self.assertTrue(
            any(m == f"{cloud_dir}:{cloud_dir}:ro" or m.startswith(f"{cloud_dir}:{cloud_dir}:ro,") for m in mounts),
            mounts,
        )

    def test_start_with_cloud_delivery_keeps_init_try_gates_attached_and_baseline_unblocked(self) -> None:
        (self.ws / ".env").write_text("ANTHROPIC_API_KEY=sk-ant-test-value\n", encoding="utf-8")
        res_start = subprocess.run(
            [
                "sh",
                "core/start.sh",
                "start",
                "--non-interactive",
                "--preset",
                "strict",
                "--provider",
                "anthropic",
                "--harness",
                "claude-code",
                "--delivery",
                "gcp-cloud-deploy",
            ],
            cwd=self.ws,
            env={
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                "HOME": str(self.tmp),
                "LIGHTS_OUT_DOCTOR_RC": "0",
                "LIGHTS_OUT_DOCTOR_OUT": "GO: doctor",
                "LIGHTS_OUT_DOCTOR_ERR": "",
            },
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res_start.returncode, 0, res_start.stdout + res_start.stderr)
        self.assertIn("DELIVERY=outside/gcp-cloud-deploy", (self.ws / ".crew" / "start-plan.env").read_text(encoding="utf-8"))

        # Stage a real repository without .lights-out/ at .attached (step 2 of ./go start's printed workflow)
        att = self.ws / ".attached"
        shutil.copytree(ROOT / "workloads" / "minimal-js", att, ignore=shutil.ignore_patterns(".lights-out"))
        _git(att, "init", "-q")
        _git(att, "add", "-A")
        _git(att, "commit", "-q", "-m", "initial")

        make_env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(self.tmp),
            "WORKBENCH_IMAGE": os.environ.get("WORKBENCH_IMAGE", "localhost/lights-out-workbench:4150781479"),
        }
        res_init = subprocess.run(
            ["make", "--no-print-directory", "init", "WORKLOAD=.attached", "ATTACHED=.attached"],
            cwd=self.ws,
            env=make_env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res_init.returncode, 0, res_init.stdout + res_init.stderr)
        self.assertTrue(res_init.stdout.startswith("GO: init — "), res_init.stdout)

        res_attached = subprocess.run(
            ["make", "--no-print-directory", "attached", "WORKLOAD=.attached", "ATTACHED=.attached"],
            cwd=self.ws,
            env=make_env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res_attached.returncode, 0, res_attached.stdout + res_attached.stderr)
        self.assertTrue(res_attached.stdout.startswith("GO: attached — "), res_attached.stdout)

        # Add a commit after drafting the contract so make gates judges a clean diff
        (att / "README.md").write_text("# sample\n", encoding="utf-8")
        _git(att, "add", "-A")
        _git(att, "commit", "-q", "-m", "add lights-out contract and docs")
        res_gates = subprocess.run(
            ["make", "--no-print-directory", "gates", "WORKLOAD=.attached", "ATTACHED=.attached"],
            cwd=self.ws,
            env=make_env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res_gates.returncode, 0, res_gates.stdout + res_gates.stderr)
        self.assertTrue(res_gates.stdout.startswith("GO: gates — "), res_gates.stdout)

        res_mb = subprocess.run(
            ["make", "--no-print-directory", "-n", "mutation-baseline", "WORKLOAD=.attached", "ATTACHED=.attached"],
            cwd=self.ws,
            env=make_env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res_mb.returncode, 0, f"mutation-baseline: {res_mb.stdout} {res_mb.stderr}")

        # Explicit CLI outside/* on gates MUST still be refused (ADR 0058)
        cloud_dir = str((self.ws / "plugins" / "cloud").resolve())
        res_cli_outside = subprocess.run(
            [
                "make",
                "--no-print-directory",
                "-n",
                "gates",
                "WORKLOAD=.attached",
                "ATTACHED=.attached",
                "DELIVERY=outside/gcp-cloud-deploy",
                f"ADAPTERS_PATH={cloud_dir}",
            ],
            cwd=self.ws,
            env=make_env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(res_cli_outside.returncode, 0)
        self.assertIn("delivery-conformance GO", res_cli_outside.stderr)

        # Plane goals (like up) MUST still refuse unproven start-plan outside/* until conformance runs
        res_up = subprocess.run(
            ["make", "--no-print-directory", "-n", "up", "WORKLOAD=.attached", "ATTACHED=.attached"],
            cwd=self.ws,
            env=make_env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(res_up.returncode, 0)
        self.assertIn("delivery-conformance GO", res_up.stderr)

        # ./go wrapper skips start-plan ADAPTERS_PATH mount and PROFILE pinning on gates
        bindir, tools, go_log = self._setup_fake_podman()
        go_log.unlink(missing_ok=True)
        res_go_gates = subprocess.run(
            ["sh", "./go", "gates"],
            cwd=self.ws,
            env={"PATH": f"{bindir}:{tools}", "HOME": str(self.tmp)},
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res_go_gates.returncode, 0, res_go_gates.stderr)
        argv = next(c for c in _read_calls(go_log) if c and c[0] == "run")
        envs = _extract_env_flags(argv)
        self.assertFalse(any(e.startswith("ADAPTERS_PATH=") for e in envs), envs)
        self.assertNotIn("PROFILE=l0", envs)

        # Real make try runs recursive $(MAKE) init and $(MAKE) gates cleanly even with cloud DELIVERY in start-plan.env
        res_try = subprocess.run(
            ["make", "--no-print-directory", "try", "WORKLOAD=.attached", "ATTACHED=.attached"],
            cwd=self.ws,
            env={**make_env, "TRY_SOURCE": str(att)},
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res_try.returncode, 0, res_try.stdout + res_try.stderr)
        self.assertTrue(res_try.stdout.startswith("GO: try — "), res_try.stdout)


class WrapperEngineGatesWorkloadE2ETests(unittest.TestCase):
    """Verify real package/entrypoint.sh gates --engine on Go and Compose workloads + ci/package.sh."""

    def setUp(self) -> None:
        if not shutil.which("make"):
            self.fail("make is required")
        self.tmp = Path(tempfile.mkdtemp(prefix="ux-engine-e2e-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)

        self.img_root = self.tmp / "opt-lights-out"
        shutil.copytree(
            ROOT,
            self.img_root,
            ignore=shutil.ignore_patterns(".git", ".crew", ".attached", ".gates-out", "__pycache__", TRANSIENT),
        )
        (self.img_root / ".crew").mkdir(exist_ok=True)
        self.plat = self.tmp / "out" / "platform"
        self.crew = self.tmp / "out" / "crew"
        self.out = self.tmp / "out"
        self.plat.mkdir(parents=True)
        self.crew.mkdir(parents=True)

    def _make_workload_repo(self, src_rel: str) -> Path:
        repo = self.tmp / f"repo-{Path(src_rel).name}"
        shutil.copytree(ROOT / src_rel, repo)
        _git(repo, "init", "-q")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", "initial")
        # Add a small doc commit so HEAD~1 exists
        (repo / "README.md").write_text("# changed\n", encoding="utf-8")
        _git(repo, "add", "README.md")
        _git(repo, "commit", "-q", "-m", "second")
        return repo

    def test_custom_toolchain_refusal_mentions_go_and_engine_flag(self) -> None:
        go_repo = self._make_workload_repo("workloads/minimal-go")
        env = dict(
            os.environ,
            LIGHTS_OUT_IMAGE_ROOT=str(self.img_root),
            LIGHTS_OUT_REPO_DIR=str(go_repo),
            LIGHTS_OUT_VERSION="0.8.1",
            LIGHTS_OUT_FLAVOUR="gates",
        )
        # Note: package/entrypoint.sh writes to /out/gates when default gates runs;
        # without /out writable we test via lights-out or check refusal before /out/gates write.
        # In Podman workbench /out may not exist, so create /tmp/out? No, run refusal test only if /out writable or stub.
        res = subprocess.run(
            ["sh", str(self.img_root / "package" / "entrypoint.sh"), "gates"],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("./go gates", res.stdout)
        self.assertIn("lights-out gates --engine", res.stdout)
        self.assertIn("needs the engine socket", res.stdout)

        # --engine on gates flavour is refused naming the full image
        res_flavour = subprocess.run(
            ["sh", str(self.img_root / "package" / "entrypoint.sh"), "gates", "--engine"],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res_flavour.returncode, 1, res_flavour.stdout + res_flavour.stderr)
        self.assertIn("gates image", res_flavour.stdout)

    def test_engine_gates_stages_platform_and_runs_go_toolchain_with_socket(self) -> None:
        go_repo = self._make_workload_repo("workloads/minimal-go")
        sock = self.tmp / "engine.sock"
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(str(sock))
        self.addCleanup(srv.close)

        bindir = self.tmp / "fake-compose-bin"
        bindir.mkdir()
        dc_log = self.tmp / "dc.log"
        dc = bindir / "docker-compose"
        dc.write_text(
            f"""#!/bin/sh
printf '%s\\n' "$*" >> {str(dc_log)!r}
case " $* " in
  *" build "*) exit 0 ;;
  *" run "*)
    for a do last="$a"; done
    case "$last" in
      *"sast.sh"*) printf '{{"findings": 0, "items": []}}\\n' ;;
      *"mutation.sh"*) printf '{{"killed": 8, "total": 10, "score": 0.8}}\\n' ;;
      *) echo "ok" ;;
    esac
    exit 0 ;;
esac
exit 0
""",
            encoding="utf-8",
        )
        dc.chmod(0o755)

        # Override Makefile inside img_root to invoke real core.gates.toolchain + emit GATES_OUT/lines
        (self.img_root / "Makefile").write_text(
            "GATES := test\n"
            "WORKLOAD_REPO := $(shell git -C '$(WORKLOAD)' rev-parse --show-toplevel 2>/dev/null)\n"
            "ifeq ($(WORKLOAD_REPO),$(shell git rev-parse --show-toplevel 2>/dev/null))\n"
            "WORKLOAD_CONTRACT := $(WORKLOAD)\n"
            "else\n"
            "WORKLOAD_CONTRACT := $(WORKLOAD)/.lights-out\n"
            "endif\n"
            "include $(WORKLOAD_CONTRACT)/workload.env\n"
            "export\n"
            ".PHONY: gates\n"
            "gates:\n"
            "\t@mkdir -p \"$(GATES_OUT)\"; \\\n"
            "\twhere=$$(PYTHONPATH=$$(pwd) python3 -P -m core.gates.toolchain preflight) || { printf 'NO-GO: gates — %s\\n' \"$$where\"; exit 1; }; \\\n"
            "\tPYTHONPATH=$$(pwd) python3 -P -m core.gates.toolchain run 'go test ./...' >/dev/null || { printf 'NO-GO: gates — test failed\\n'; exit 1; }; \\\n"
            "\tprintf 'GO: test — in %s\\n' \"$$where\" > \"$(GATES_OUT)/lines\"; \\\n"
            "\tprintf 'GO: gates — risk low, auto, in %s\\n' \"$$where\"\n",
            encoding="utf-8",
        )
        res = subprocess.run(
            ["sh", str(self.img_root / "package" / "entrypoint.sh"), "gates", "--engine"],
            env={
                "PATH": f"{bindir}:{os.environ.get('PATH', '/usr/bin:/bin')}",
                "HOME": str(self.tmp),
                "LIGHTS_OUT_IMAGE_ROOT": str(self.img_root),
                "LIGHTS_OUT_REPO_DIR": str(go_repo),
                "LIGHTS_OUT_VERSION": "0.8.1",
                "LIGHTS_OUT_REVISION": "ux-glue-test",
                "LIGHTS_OUT_FLAVOUR": "full",
                "LIGHTS_OUT_PLATFORM_DIR": str(self.plat),
                "LIGHTS_OUT_CREW_DIR": str(self.crew),
                "LIGHTS_OUT_CONTAINER_OUT": str(self.out),
                "DOCKER_HOST": f"unix://{sock}",
            },
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertTrue(res.stdout.startswith("GO: gates — risk low, auto, in docker.io/library/golang:"), res.stdout)
        self.assertTrue((self.plat / ".gates-attached" / ".lights-out" / "workload.env").is_file())
        self.assertTrue((self.out / "gates" / "summary.md").is_file())
        self.assertTrue(dc_log.is_file(), "docker-compose was not invoked for Go toolchain")

        # Also verify compose:<service> (workloads/minimal) runs through staged platform dir with --engine
        dc_log.unlink(missing_ok=True)
        min_repo = self._make_workload_repo("workloads/minimal")
        res_min = subprocess.run(
            ["sh", str(self.img_root / "package" / "entrypoint.sh"), "gates", "--engine"],
            env={
                "PATH": f"{bindir}:{os.environ.get('PATH', '/usr/bin:/bin')}",
                "HOME": str(self.tmp),
                "LIGHTS_OUT_IMAGE_ROOT": str(self.img_root),
                "LIGHTS_OUT_REPO_DIR": str(min_repo),
                "LIGHTS_OUT_VERSION": "0.8.1",
                "LIGHTS_OUT_REVISION": "ux-glue-test",
                "LIGHTS_OUT_FLAVOUR": "full",
                "LIGHTS_OUT_PLATFORM_DIR": str(self.plat),
                "LIGHTS_OUT_CREW_DIR": str(self.crew),
                "LIGHTS_OUT_CONTAINER_OUT": str(self.out),
                "DOCKER_HOST": f"unix://{sock}",
            },
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res_min.returncode, 0, res_min.stdout + res_min.stderr)
        self.assertEqual(res_min.stdout.strip(), "GO: gates — risk low, auto, in compose:backend-test")
        dc_calls = dc_log.read_text(encoding="utf-8")
        self.assertIn("build backend-test", dc_calls)
        self.assertIn("run --rm -T", dc_calls)

    def test_entrypoint_start_with_cloud_delivery_then_gates_engine_succeeds(self) -> None:
        go_repo = self._make_workload_repo("workloads/minimal-go")
        sock = self.tmp / "engine.sock"
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(str(sock))
        self.addCleanup(srv.close)

        bindir = self.tmp / "fake-compose-bin"
        bindir.mkdir()
        dc_log = self.tmp / "dc-real-make.log"
        dc = bindir / "docker-compose"
        dc.write_text(
            f"""#!/bin/sh
printf '%s\\n' "$*" >> {str(dc_log)!r}
case " $* " in
  *" build "*) exit 0 ;;
  *" run "*)
    for a do last="$a"; done
    case "$last" in
      *"sast.sh"*) printf '{{"findings": 0, "items": []}}\\n' ;;
      *"mutation.sh"*) printf '{{"killed": 8, "total": 10, "score": 0.8}}\\n' ;;
      *) echo "ok" ;;
    esac
    exit 0 ;;
esac
exit 0
""",
            encoding="utf-8",
        )
        dc.chmod(0o755)

        common_env = {
            "PATH": f"{bindir}:{os.environ.get('PATH', '/usr/bin:/bin')}",
            "HOME": str(self.tmp),
            "LIGHTS_OUT_IMAGE_ROOT": str(self.img_root),
            "LIGHTS_OUT_REPO_DIR": str(go_repo),
            "LIGHTS_OUT_VERSION": "0.8.1",
            "LIGHTS_OUT_REVISION": "ux-glue-test",
            "LIGHTS_OUT_FLAVOUR": "full",
            "LIGHTS_OUT_PLATFORM_DIR": str(self.plat),
            "LIGHTS_OUT_CREW_DIR": str(self.crew),
            "LIGHTS_OUT_CONTAINER_OUT": str(self.out),
            "LIGHTS_OUT_DOCTOR_RC": "0",
            "LIGHTS_OUT_DOCTOR_OUT": "GO: doctor",
            "LIGHTS_OUT_DOCTOR_ERR": "",
            "DOCKER_HOST": f"unix://{sock}",
        }

        res_start = subprocess.run(
            [
                "sh",
                str(self.img_root / "package" / "entrypoint.sh"),
                "start",
                "--non-interactive",
                "--preset",
                "junior",
                "--provider",
                "replay",
                "--harness",
                "replay",
                "--delivery",
                "gcp-cloud-deploy",
            ],
            env=common_env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res_start.returncode, 0, res_start.stdout + res_start.stderr)
        self.assertIn("DELIVERY=outside/gcp-cloud-deploy", (self.crew / "start-plan.env").read_text(encoding="utf-8"))

        # With real Makefile inside staged platform dir, gates --engine must ignore start-plan.env
        # and avoid failing ADMIT on DELIVERY=outside/gcp-cloud-deploy.
        res_gates = subprocess.run(
            ["sh", str(self.img_root / "package" / "entrypoint.sh"), "gates", "--engine"],
            env=common_env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res_gates.returncode, 0, res_gates.stdout + res_gates.stderr)
        self.assertNotIn("is refused", res_gates.stderr)
        self.assertTrue(res_gates.stdout.startswith("GO: gates — "), res_gates.stdout)
        self.assertTrue((self.out / "gates" / "summary.md").is_file())
        self.assertTrue(dc_log.is_file(), "docker-compose was not invoked during gates --engine")

    def test_ci_package_catches_engine_flag_defect(self) -> None:
        # That ci/package.sh passes on this tree is the `package` check's own
        # verdict, in the same `./go ci` (docs/adr/0093 §6, amended
        # 2026-12-11). Here: a wrapper whose --engine opts into nothing.
        if not shutil.which("shellcheck"):
            self.fail("shellcheck not on PATH")
        try:
            import yaml  # noqa: F401
        except ImportError:
            self.fail("PyYAML not installed")

        lo = self.img_root / "lights-out"
        text = lo.read_text(encoding="utf-8")
        mutated = text.replace('[ "$a" != --engine ] || engine_gates=1', ":", 1)
        self.assertNotEqual(mutated, text)
        lo.write_text(mutated, encoding="utf-8")
        bad = subprocess.run(["sh", "ci/package.sh"], cwd=self.img_root, capture_output=True, text=True, check=False)
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertEqual(len(bad.stdout.splitlines()), 1, bad.stdout)
        self.assertRegex(bad.stdout, r"^NO-GO: package — wrapper: engine-gates '[a-z-]+ --engine' did not mount the engine socket\n$")
        self.assertIn("engine-gates 'gates --engine' did not pass LIGHTS_OUT_ENGINE_GATES=1", bad.stderr)


if __name__ == "__main__":
    unittest.main()
