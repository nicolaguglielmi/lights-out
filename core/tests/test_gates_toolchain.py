"""Tests for core/gates/toolchain.py, written from docs/adr/0042 §2-§4 and §7,
docs/adr/0084's amendment of 2026-11-16 (A3) and core/toolchain.sh's header,
never from the implementation.

The three forms of TOOLCHAIN_IMAGE; the preflight's NO-GOs, each naming what
is missing; where the command ran, for the gate's line and for `make gates`;
and the run: the workbench form in-process, the two engine forms through a
docker-compose of the test's own on PATH, which records what it was asked.
"""

import os
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest

from core.gates import NoGo, toolchain

DIGEST = "docker.io/library/node:24@sha256:" + "0123456789abcdef" * 4

FAKE_COMPOSE = """#!/bin/sh
printf '%s\\n' "$*" >> "$FAKE_LOG"
case " $* " in
  *" build "*) [ -z "${FAKE_BUILD_FAILS:-}" ] || exit 1; echo built ;;
  *" run "*) echo "ran in the engine"; exit "${FAKE_RUN_RC:-0}" ;;
esac
"""


class Tmp(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.wl = os.path.join(self.dir, "wl")
        os.makedirs(self.wl + "/sub")
        os.makedirs(self.wl + "/.contract")
        self.sock = os.path.join(self.dir, "s.sock")
        s = socket.socket(socket.AF_UNIX)
        s.bind(self.sock)
        self.addCleanup(s.close)

    def env(self, **kw):
        env = {"WORKLOAD": self.wl, "WORKLOAD_CONTRACT": self.wl + "/.contract", "WORKBENCH_IMAGE": "lo-workbench-test"}
        env.update(kw)
        return env


class Form(unittest.TestCase):
    def test_the_three_forms(self):
        self.assertEqual(toolchain.form("workbench"), "workbench")
        self.assertEqual(toolchain.form("compose:backend-test"), "compose")
        for ref in ("node:24", "docker.io/library/node:24", DIGEST, "ghcr.io/astral-sh/uv:python3.12-trixie-slim"):
            self.assertEqual(toolchain.form(ref), "image", ref)

    def test_an_unknown_form_names_the_value(self):
        with self.assertRaises(NoGo) as no:
            toolchain.form("")
        self.assertIn("TOOLCHAIN_IMAGE is empty (docs/adr/0042 §2)", no.exception.reason)
        with self.assertRaises(NoGo) as no:
            toolchain.form("compose:")
        self.assertIn("TOOLCHAIN_IMAGE=compose: names no service", no.exception.reason)
        with self.assertRaises(NoGo) as no:
            toolchain.form("compose:a b")
        self.assertIn("TOOLCHAIN_IMAGE=compose:a b is not compose:<service>", no.exception.reason)
        for bad in ("Not An Image", "node 24", "Docker.IO/Library/Node:24", "docker.io/library/node:24@sha256:abc",
                    "-node", "node-"):
            with self.assertRaises(NoGo) as no:
                toolchain.form(bad)
            self.assertIn("TOOLCHAIN_IMAGE=%s is none of workbench, compose:<service> or an image reference" % bad,
                          no.exception.reason)


class Socket(Tmp):
    def test_the_socket_docker_host_names(self):
        self.assertEqual(toolchain.socket_path({"DOCKER_HOST": "unix://" + self.sock}), self.sock)
        self.assertEqual(toolchain.socket_path({"DOCKER_HOST": self.sock}), self.sock)
        open(self.dir + "/file", "w").close()
        for dh in (None, "", "unix://" + self.dir + "/missing.sock", self.dir + "/file", "unix://" + self.dir):
            env = {} if dh is None else {"DOCKER_HOST": dh}
            self.assertEqual(toolchain.socket_path(env), "", dh)


class Preflight(Tmp):
    def test_workbench_needs_no_engine_and_says_where(self):
        out = self.dir + "/gout"
        os.makedirs(out)
        self.assertEqual(toolchain.preflight(self.env(TOOLCHAIN_IMAGE="workbench", GATES_OUT=out)), "workbench")
        with open(out + "/toolchain.where") as fh:
            self.assertEqual(fh.read(), "workbench\n")
        self.assertEqual(toolchain.preflight(self.env(TOOLCHAIN_IMAGE="workbench", GATES_OUT=self.dir + "/none")),
                         "workbench")

    def test_isolated_workbench_needs_the_engine(self):
        env = self.env(TOOLCHAIN_IMAGE="workbench", TOOLCHAIN_ISOLATE="1")
        with self.assertRaises(NoGo) as no:
            toolchain.preflight(env)
        self.assertEqual(no.exception.reason,
                         "in workbench (isolated): the engine socket is not available and TOOLCHAIN_ISOLATE=1 needs the engine")
        self.assertEqual(toolchain.preflight(dict(env, DOCKER_HOST="unix://" + self.sock)), "workbench (isolated)")
        del env["WORKBENCH_IMAGE"]
        with self.assertRaises(NoGo) as no:
            toolchain.preflight(dict(env, DOCKER_HOST="unix://" + self.sock))
        self.assertIn("WORKBENCH_IMAGE not set", no.exception.reason)

    def test_engine_forms_without_a_socket_name_the_socket_and_the_value(self):
        open(self.wl + "/.contract/compose.yaml", "w").close()
        for value in ("compose:backend-test", "node:24", DIGEST):
            with self.assertRaises(NoGo) as no:
                toolchain.preflight(self.env(TOOLCHAIN_IMAGE=value))
            self.assertTrue(no.exception.reason.startswith("in %s: the engine socket is not available" % value),
                            no.exception.reason)
            self.assertIn("set TOOLCHAIN_IMAGE=workbench", no.exception.reason)
            self.assertEqual(toolchain.preflight(self.env(TOOLCHAIN_IMAGE=value, DOCKER_HOST="unix://" + self.sock)), value)

    def test_an_image_without_a_socket_says_how_init_gets_one(self):
        """docs/adr/0143 §1: the socket refusal now names `--engine`, which
        stays opt-in (ADR 0108)."""
        with self.assertRaises(NoGo) as no:
            toolchain.preflight(self.env(TOOLCHAIN_IMAGE="node:24"))
        self.assertIn("--engine", no.exception.reason)
        self.assertIn("the engine socket is not available", no.exception.reason)
        self.assertNotIn("\n", no.exception.reason)

    def test_compose_needs_the_plane_half_of_the_contract(self):
        with self.assertRaises(NoGo) as no:
            toolchain.preflight(self.env(TOOLCHAIN_IMAGE="compose:x", DOCKER_HOST="unix://" + self.sock))
        self.assertEqual(no.exception.reason, "in compose:x: %s/.contract has no compose.yaml; the compose form needs "
                         "the plane half of the contract (docs/adr/0042 §7)" % self.wl)

    def test_the_workload_must_be_named(self):
        env = self.env(TOOLCHAIN_IMAGE="workbench")
        del env["WORKLOAD"]
        with self.assertRaises(NoGo) as no:
            toolchain.preflight(env)
        self.assertEqual(no.exception.reason, "WORKLOAD not set; run this via ./go, not directly")
        with self.assertRaises(NoGo) as no:
            toolchain.preflight(self.env())
        self.assertIn("TOOLCHAIN_IMAGE is empty", no.exception.reason)


class Run(Tmp):
    def setUp(self):
        super().setUp()
        self.cwd = os.getcwd()
        self.addCleanup(os.chdir, self.cwd)
        self.bin = self.dir + "/bin"
        os.makedirs(self.bin)
        with open(self.bin + "/docker-compose", "w") as fh:
            fh.write(FAKE_COMPOSE)
        os.chmod(self.bin + "/docker-compose", 0o755)
        self.log = self.dir + "/compose.log"
        self.caller = self.dir + "/caller"
        os.makedirs(self.caller)
        os.chdir(self.caller)

    def run_cmd(self, cmd, **kw):
        out = self.dir + "/out"
        env = self.env(PATH=self.bin + ":" + os.environ["PATH"], FAKE_LOG=self.log, **kw)
        with open(out, "w") as fh:
            rc = toolchain.run(cmd, env, stdout=fh)
        with open(out) as fh:
            return rc, fh.read()

    def calls(self):
        with open(self.log) as fh:
            return fh.read().splitlines()

    def test_workbench_runs_from_the_test_root_with_its_environment(self):
        rc, out = self.run_cmd('pwd -P; echo "ml=$MUTATION_LINES"; echo "uvdl=$UV_PYTHON_DOWNLOADS"; '
                               'echo "nc=$NO_COLOR"; echo "venv=$UV_PROJECT_ENVIRONMENT"; exit 7',
                               TOOLCHAIN_IMAGE="workbench", WORKLOAD_TEST_ROOT="sub", MUTATION_LINES="src/a.py:1-3")
        self.assertEqual(rc, 7)
        lines = out.splitlines()
        self.assertEqual(lines[0], os.path.realpath(self.wl + "/sub"))
        self.assertEqual(lines[1:4], ["ml=src/a.py:1-3", "uvdl=never", "nc=1"])
        self.assertTrue(lines[4].startswith("venv=" + os.path.realpath(self.caller) + "/.crew/cache/venv/")
                        or lines[4].startswith("venv=" + self.caller + "/.crew/cache/venv/"), lines[4])
        for d in ("uv", "npm", "venv"):
            self.assertTrue(os.path.isdir(self.caller + "/.crew/cache/" + d), d)
        self.assertFalse(os.path.exists(self.log), "the workbench form called the engine")

    def test_workbench_with_no_test_root_and_no_mutation_lines(self):
        rc, out = self.run_cmd('pwd -P; echo "ml=[${MUTATION_LINES-unset}]"', TOOLCHAIN_IMAGE="workbench")
        self.assertEqual(rc, 0)
        self.assertEqual(out.splitlines(), [os.path.realpath(self.wl), "ml=[]"])

    def test_the_venv_is_one_per_workload(self):
        a = toolchain.venv_dir("/c", self.wl)
        self.assertEqual(a, toolchain.venv_dir("/c", self.wl))
        self.assertNotEqual(a, toolchain.venv_dir("/c", self.dir))
        self.assertTrue(a.startswith("/c/venv/"))

    def test_a_test_root_that_is_not_there_is_the_toolchain_failing(self):
        rc, _ = self.run_cmd("true", TOOLCHAIN_IMAGE="workbench", WORKLOAD_TEST_ROOT="missing")
        self.assertEqual(rc, 125)

    def test_compose_builds_apart_runs_under_its_own_project_and_tears_down(self):
        rc, out = self.run_cmd("make test", TOOLCHAIN_IMAGE="compose:backend-test", MUTATION_LINES="all",
                               FAKE_RUN_RC="3")
        self.assertEqual(rc, 3)
        self.assertEqual(out, "ran in the engine\n")
        calls = self.calls()
        self.assertEqual(calls[0], "-p lo-toolchain --profile test build backend-test")
        self.assertEqual(calls[1], "-p lo-toolchain --profile test run --rm -T -e MUTATION_LINES=all backend-test sh -c make test")
        self.assertEqual(calls[2], "-p lo-toolchain --profile test down -v --remove-orphans")

    def test_a_failed_build_is_125_and_runs_nothing(self):
        for image in ("compose:backend-test", "node:24"):
            os.path.exists(self.log) and os.remove(self.log)
            rc, out = self.run_cmd("make test", TOOLCHAIN_IMAGE=image, FAKE_BUILD_FAILS="1")
            self.assertEqual(rc, 125, image)
            self.assertNotIn("ran in the engine", out)
            self.assertFalse([c for c in self.calls() if " run " in " %s " % c], image)

    def test_an_image_is_a_throwaway_built_from_the_workload(self):
        rc, out = self.run_cmd("npm test", TOOLCHAIN_IMAGE=DIGEST, WORKLOAD_TEST_ROOT="sub")
        self.assertEqual((rc, out), (0, "ran in the engine\n"))
        calls = self.calls()
        self.assertEqual(len(calls), 3)
        for call, verb in zip(calls, ("build toolchain", "run --rm -T toolchain sh -c npm test", "down --remove-orphans")):
            self.assertTrue(call.startswith("-p lo-toolchain -f "), call)
            self.assertTrue(call.endswith("/compose.yaml " + verb), call)
        tmp = calls[0].split(" -f ")[1].split(" ")[0]
        self.assertFalse(os.path.exists(tmp), "the throwaway compose file was left behind")

    def test_isolated_workbench_is_the_image_form_on_the_workbench_image(self):
        rc, _ = self.run_cmd("true", TOOLCHAIN_IMAGE="workbench", TOOLCHAIN_ISOLATE="1")
        self.assertEqual(rc, 0)
        self.assertIn("build toolchain", self.calls()[0])

    def test_a_bad_form_at_run_time_is_125(self):
        rc, _ = self.run_cmd("true", TOOLCHAIN_IMAGE="node 24")
        self.assertEqual(rc, 125)


CAPTURING_COMPOSE = """#!/bin/sh
printf '%s\\n' "$*" >> "$FAKE_LOG"
prev=
for a do
  [ "$prev" = -f ] && file=$a
  prev=$a
done
case " $* " in
  *" build "*)
    for df in $(sed -n 's/^ *dockerfile: *//p' "$file"); do cp "$df" "$FAKE_CONTAINERFILE"; done
    echo built ;;
  *" run "*) echo "ran in the engine"; exit "${FAKE_RUN_RC:-0}" ;;
esac
"""

# What a Containerfile's RUN lines need to be run by a test: no python3, no
# apt of the host's, an `id` that says what the test says.
SANDBOX_TOOLS = ("sh", "cat", "grep", "sed", "tr", "cut", "head", "tail", "uname", "mkdir", "rm", "env", "dirname",
                 "basename", "awk", "printf", "echo", "true", "false", "tee", "sort", "wc", "ls", "touch", "cp", "mv",
                 "chmod", "test", "[", "expr", "sleep", "date", "find", "xargs", "which", "command")


class Python3InTheThrowawayImage(Tmp):
    """docs/adr/0143 §3: seven stacks' runners need python3 and the Maven
    image init drafts has none. When the contract's runners/ holds a .py file,
    the generated Containerfile installs python3 with apt, before COPY, if the
    image lacks it. Without apt or root the build goes on, and the runner says
    python3 is missing, as today."""

    IMAGE = "docker.io/library/maven:3.9-eclipse-temurin-21"

    def setUp(self):
        super().setUp()
        self.cwd = os.getcwd()
        self.addCleanup(os.chdir, self.cwd)
        self.bin = self.dir + "/bin"
        os.makedirs(self.bin)
        with open(self.bin + "/docker-compose", "w") as fh:
            fh.write(CAPTURING_COMPOSE)
        os.chmod(self.bin + "/docker-compose", 0o755)
        self.log = self.dir + "/compose.log"
        self.caller = self.dir + "/caller"
        os.makedirs(self.caller)
        os.chdir(self.caller)

    def run_cmd(self, cmd, **kw):
        env = self.env(PATH=self.bin + ":" + os.environ["PATH"], FAKE_LOG=self.log, **kw)
        with open(self.dir + "/out", "w") as fh:
            return toolchain.run(cmd, env, stdout=fh), None

    def containerfile(self, runners, image=None):
        """The Containerfile the build was given, with RUNNERS (name -> text,
        or None for no runners/) in the contract."""
        d = self.wl + "/.contract/runners"
        shutil.rmtree(d, True)
        if runners is not None:
            os.makedirs(d)
            for name, text in runners.items():
                with open(os.path.join(d, name), "w") as fh:
                    fh.write(text)
        seen = self.dir + "/Containerfile.seen"
        rc, _ = self.run_cmd("true", TOOLCHAIN_IMAGE=image or self.IMAGE, FAKE_CONTAINERFILE=seen)
        self.assertEqual(rc, 0)
        with open(seen) as fh:
            return fh.read()

    @staticmethod
    def instructions(text):
        """[(KEYWORD, rest)] of a Containerfile, continuation lines joined."""
        joined = text.replace("\\\n", " ")
        out = []
        for line in joined.splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                word, _, rest = line.partition(" ")
                out.append((word.upper(), rest.strip()))
        return out

    def runs_before_copy(self, text):
        found = []
        for word, rest in self.instructions(text):
            if word == "COPY":
                return found
            if word == "RUN":
                found.append(rest)
        self.fail("no COPY in the Containerfile:\n" + text)

    def sandbox(self, python3=False, apt=True, apt_fails=False, uid="0"):
        """A PATH of basic tools and only what the test grants; its apt log."""
        box = tempfile.mkdtemp(dir=self.dir)
        for tool in SANDBOX_TOOLS:
            found = shutil.which(tool)
            if found:
                os.symlink(found, os.path.join(box, tool))
        fakes = {"id": 'echo "$FAKE_UID"\n', "whoami": 'echo root\n'}
        if python3:
            fakes["python3"] = "exit 0\n"
        if apt:
            fakes["apt-get"] = fakes["apt"] = 'printf "%s %s\\n" "$(basename "$0")" "$*" >> "$APT_LOG"\n[ -z "$APT_FAILS" ] || exit 100\n'
        for name, body in fakes.items():
            with open(os.path.join(box, name), "w") as fh:
                fh.write("#!/bin/sh\n" + body)
            os.chmod(os.path.join(box, name), 0o755)
        log = box + ".apt"
        return box, log, {"PATH": box, "APT_LOG": log, "APT_FAILS": "1" if apt_fails else "", "FAKE_UID": uid,
                          "HOME": box}

    def execute(self, text, **grants):
        box, log, env = self.sandbox(**grants)
        status = []
        for body in self.runs_before_copy(text):
            got = subprocess.run(["/bin/sh", "-c", body], env=env, cwd=box, capture_output=True, text=True)
            status.append(got.returncode)
        calls = open(log).read().splitlines() if os.path.exists(log) else []
        return status, calls

    def test_a_python_runner_gets_python3_installed_before_copy(self):
        for runner in ("score.py", "select.py"):
            with self.subTest(runner=runner):
                text = self.containerfile({"mutation.sh": "echo\n", runner: "print()\n"})
                kinds = [w for w, _ in self.instructions(text)]
                self.assertEqual(kinds[0], "FROM")
                self.assertIn("RUN", kinds[:kinds.index("COPY")], text)
                self.assertTrue(text.startswith("FROM %s\n" % self.IMAGE), text)
                self.assertIn("COPY . /work", text)
                self.assertIn("WORKDIR /work", text)

    def test_the_run_installs_python3_with_apt_when_the_image_lacks_it(self):
        text = self.containerfile({"score.py": "print()\n"})
        status, calls = self.execute(text, python3=False, apt=True)
        self.assertTrue(status and all(rc == 0 for rc in status), (status, text))
        self.assertTrue(any(" install " in " %s " % c and "python3" in c for c in calls), (calls, text))

    def test_it_installs_nothing_when_the_image_has_python3(self):
        text = self.containerfile({"score.py": "print()\n"})
        status, calls = self.execute(text, python3=True, apt=True)
        self.assertTrue(status and all(rc == 0 for rc in status), (status, text))
        self.assertEqual(calls, [], "apt was called on an image that has python3")

    def test_without_apt_the_build_goes_on(self):
        text = self.containerfile({"score.py": "print()\n"})
        status, _ = self.execute(text, python3=False, apt=False)
        self.assertTrue(status and all(rc == 0 for rc in status), (status, text))

    def test_when_apt_fails_the_build_goes_on(self):
        text = self.containerfile({"score.py": "print()\n"})
        status, calls = self.execute(text, python3=False, apt=True, apt_fails=True)
        self.assertTrue(status and all(rc == 0 for rc in status), (status, text))
        self.assertTrue(calls, "apt was never tried")

    def test_without_root_the_build_goes_on(self):
        text = self.containerfile({"score.py": "print()\n"})
        status, _ = self.execute(text, python3=False, apt=True, uid="1000")
        self.assertTrue(status and all(rc == 0 for rc in status), (status, text))

    def test_no_python_runner_no_change_to_the_image(self):
        for runners in (None, {}, {"mutation.sh": "echo\n", "sast.sh": "echo\n"}, {"mutate.go": "package main\n"}):
            with self.subTest(runners=runners):
                text = self.containerfile(runners)
                self.assertEqual(text, "FROM %s\nCOPY . /work\nWORKDIR /work\n" % self.IMAGE)

    def test_it_is_the_image_form_that_changes_not_the_compose_form(self):
        """The compose form builds the contract's own service: its Containerfile is the project's."""
        d = self.wl + "/.contract/runners"
        os.makedirs(d, exist_ok=True)
        with open(d + "/score.py", "w") as fh:
            fh.write("print()\n")
        rc, _ = self.run_cmd("true", TOOLCHAIN_IMAGE="compose:backend-test", FAKE_CONTAINERFILE=self.dir + "/none")
        self.assertEqual(rc, 0)
        self.assertFalse(os.path.exists(self.dir + "/none"), "the compose form was given a Containerfile of lights-out's")


class ImageFiles(unittest.TestCase):
    def test_nothing_of_the_host_is_mounted_and_the_caches_are_volumes(self):
        cf, compose = toolchain.image_files("node:24", "/ctx", "/tmp/x/Containerfile", "sub", "src/a.py:1")
        self.assertEqual(cf, "FROM node:24\nCOPY . /work\nWORKDIR /work\n")
        for want in ("context: /ctx", "dockerfile: /tmp/x/Containerfile", "working_dir: /work/sub",
                     "MUTATION_LINES: src/a.py:1", "UV_LINK_MODE: copy", 'NO_COLOR: "1"',
                     "lo-toolchain-uv:/root/.cache/uv", "lo-toolchain-npm:/root/.npm"):
            self.assertIn(want, compose)
        self.assertNotIn(":/work", compose.replace("/work/sub", ""))


class CommandLine(Tmp):
    def env(self, **kw):
        """This process's environment without the toolchain's own keys (./go ci sets some), plus the test's."""
        base = {k: v for k, v in os.environ.items()
                if k not in ("WORKLOAD_TEST_ROOT", "TOOLCHAIN_ISOLATE", "TOOLCHAIN_IMAGE", "MUTATION_LINES", "DOCKER_HOST",
                             "GATES_OUT", "PYTHONPATH")}
        return dict(base, **super().env(**kw))

    def test_preflight_prints_where_or_the_reason(self):
        here = os.getcwd()
        env = self.env(TOOLCHAIN_IMAGE="workbench")
        got = subprocess.run([sys.executable, "-m", "core.gates.toolchain", "preflight"], cwd=here, env=env,
                             capture_output=True, text=True)
        self.assertEqual((got.returncode, got.stdout), (0, "workbench\n"))
        env["TOOLCHAIN_IMAGE"] = "node:24"
        env.pop("DOCKER_HOST", None)
        got = subprocess.run([sys.executable, "-m", "core.gates.toolchain", "preflight"], cwd=here, env=env,
                             capture_output=True, text=True)
        self.assertEqual(got.returncode, 1)
        self.assertEqual(len(got.stdout.splitlines()), 1)
        self.assertTrue(got.stdout.startswith("in node:24: the engine socket is not available"), got.stdout)

    def test_run_returns_the_commands_exit_and_a_bad_form_says_toolchain(self):
        env = self.env(TOOLCHAIN_IMAGE="workbench")
        got = subprocess.run([sys.executable, "-m", "core.gates.toolchain", "run", "echo out; echo err >&2; exit 4"],
                             cwd=os.getcwd(), env=env, capture_output=True, text=True)
        self.assertEqual((got.returncode, got.stdout, got.stderr), (4, "out\n", "err\n"))
        env["TOOLCHAIN_IMAGE"] = "compose:"
        got = subprocess.run([sys.executable, "-m", "core.gates.toolchain", "run", "true"], cwd=os.getcwd(), env=env,
                             capture_output=True, text=True)
        self.assertEqual((got.returncode, got.stdout), (125, ""))
        self.assertEqual(got.stderr, "toolchain: TOOLCHAIN_IMAGE=compose: names no service\n")

    def test_cmd_gets_the_callers_pythonpath_back(self):
        """core/toolchain.sh adds this checkout to PYTHONPATH; CMD gets the
        caller's entries back, in order, and never the checkout's, wherever it
        sits (what wraps every Python process, a coverage hook, may add more)."""
        root = os.getcwd()
        env = self.env(TOOLCHAIN_IMAGE="workbench")
        for given, want in ((root + ":/elsewhere", ["/elsewhere"]), (root, []), ("/mine", ["/mine"]),
                            ("/first:" + root + ":/last", ["/first", "/last"])):
            env["PYTHONPATH"] = given
            got = subprocess.run([sys.executable, "-m", "core.gates.toolchain", "run", 'echo "${PYTHONPATH-}"'],
                                 cwd=root, env=env, capture_output=True, text=True)
            entries = [e for e in got.stdout.strip().split(":") if e]
            self.assertNotIn(os.path.realpath(root), [os.path.realpath(e) for e in entries], given)
            if want:
                self.assertEqual(entries[-len(want):], want, given)

if __name__ == "__main__":
    unittest.main()


class BuildContext(Tmp):
    """docs/adr/0143 §3: the toolchain image is built from what git tracks or
    would track under the workload, plus the contract directory, and never
    from the repository's own .dockerignore or .containerignore."""

    def git(self, *args):
        subprocess.run(["git", "-C", self.wl, *args], check=True, capture_output=True)

    def write(self, rel, text="x\n"):
        path = os.path.join(self.wl, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def files(self, root):
        return sorted(os.path.relpath(os.path.join(d, f), root) for d, _, fs in os.walk(root) for f in fs)

    def test_tracked_and_trackable_files_and_the_contract_even_when_ignored(self):
        self.git("init", "-q")
        self.write(".gitignore", ".*\nbuild/\n")
        self.write(".dockerignore", ".*\n")
        self.write("main.go")
        self.write("new.go")
        self.write("build/out.bin")
        self.write(".contract/runners/mutate.py")
        self.git("add", "-f", ".gitignore", ".dockerignore", "main.go")
        ctx = toolchain.build_context(self.wl, self.wl + "/.contract", os.path.join(self.dir, "ctx"))
        got = self.files(ctx)
        self.assertIn(".contract/runners/mutate.py", got)
        self.assertIn("main.go", got)
        self.assertIn("new.go", got, "a file git would track is in the image")
        self.assertNotIn("build/out.bin", got, "a file git ignores is not")
        self.assertNotIn(".dockerignore", got, "the app's ignore file does not reach the toolchain build")

    def test_not_a_git_work_tree_is_built_from_the_workload_as_before(self):
        self.write("main.go")
        self.assertEqual(toolchain.build_context(self.wl, self.wl + "/.contract", os.path.join(self.dir, "ctx")),
                         os.path.realpath(self.wl))
