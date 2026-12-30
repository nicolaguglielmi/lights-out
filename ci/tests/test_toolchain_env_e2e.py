"""docs/adr/0042, amendment 2026-12-30 (M118), end to end: the test command's
environment through the real `make gates GATES=test`. Written from the
amendment, never from core/gates/toolchain.py.

The workload is a git repository of its own, so its contract is its
.lights-out/, and its one commit is judged. It uses the workbench form, and
its TEST_CMD writes the names in its environment, never a value. Before the
Makefile, make reads a file that holds one .env-style line
(SOME_API_KEY=fake-value), as `-include .env` holds it after the profile.
The other variables come from where they come from in a real run: the
profile gives MODEL; the Makefile gives APP_URL and COMPOSE_FILE;
CODE_HOST=github adds the credential helper at git config index 1; make's
own environment holds a proxy and the image's safe.directory entry. The
command must see PATH, HOME, the proxy, MUTATION_LINES and the
safe.directory entry, and none of the others.

The control runs the same make against a stand-in toolchain module that
hands the command the gate's whole environment. It must show every planted
name. That proves the names really are in the gate's environment, so this
case can fail. The stand-in keeps the module's command line
(core/toolchain.sh's header: `preflight` prints where, `run CMD` runs CMD
from $WORKLOAD/$WORKLOAD_TEST_ROOT).

Kept under ci/tests/: it names a code host and a key, which core/ never does.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WANT = ("PATH", "HOME", "HTTPS_PROXY", "MUTATION_LINES", "GIT_CONFIG_KEY_0")
LEAKS = ("SOME_API_KEY", "MODEL", "MODEL_PROVIDER", "APP_URL", "COMPOSE_FILE", "GIT_CONFIG_KEY_1", "MAKEFLAGS",
         "MAKELEVEL", "WORKLOAD", "TEST_CMD", "TOOLCHAIN_IMAGE", "PROFILE", "CODE_HOST", "toolchain_root")

STAND_IN = '''import os
import subprocess
import sys

if sys.argv[1] == "preflight":
    print("workbench")
    sys.exit(0)
where = os.path.join(os.environ["WORKLOAD"], os.environ.get("WORKLOAD_TEST_ROOT", ""))
sys.exit(subprocess.run(["sh", "-c", sys.argv[2]], cwd=where).returncode)
'''


@unittest.skipUnless(shutil.which("make") and shutil.which("git"), "needs make and git")
class TestCommandEnvironmentThroughMake(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.t, True)
        self.names = self.t / "names"
        self.wl = self.t / "wl"
        (self.wl / ".lights-out").mkdir(parents=True)
        (self.wl / ".lights-out" / "workload.env").write_text(
            "TOOLCHAIN_IMAGE=workbench\nWORKLOAD_TEST_ROOT=\n"
            f"TEST_CMD=awk 'BEGIN {{ for (k in ENVIRON) print k }}' > '{self.names}'\n", encoding="utf-8")
        for args in (("init", "-q", "-b", "main"), ("add", "-A"), ("commit", "-q", "-m", "contract")):
            subprocess.run(["git", "-C", str(self.wl), "-c", "user.name=test", "-c", "user.email=test@invalid",
                            "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)
        (self.t / "dotenv.mk").write_text("SOME_API_KEY=fake-value\n", encoding="utf-8")

    def names_under(self, toolchain_root):
        """The names TEST_CMD saw, `make gates GATES=test` run from this
        checkout with the toolchain module of TOOLCHAIN_ROOT."""
        env = {"PATH": os.environ["PATH"], "HOME": str(self.t), "HTTPS_PROXY": "http://proxy.invalid:3128",
               "toolchain_root": str(toolchain_root), "GIT_CONFIG_COUNT": "1",
               "GIT_CONFIG_KEY_0": "safe.directory", "GIT_CONFIG_VALUE_0": "*"}
        got = subprocess.run(["make", "--no-print-directory", "-s", "-f", str(self.t / "dotenv.mk"), "-f", "Makefile",
                              "gates", "GATES=test", f"WORKLOAD={self.wl}", "CODE_HOST=github", "BASE=", "HEAD=",
                              f"GATES_OUT={self.t / 'gates-out'}"],
                             cwd=ROOT, env=env, capture_output=True, text=True, timeout=600, check=False)
        self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertTrue(got.stdout.startswith("GO: gates"), got.stdout)
        return set(self.names.read_text(encoding="utf-8").split())

    def test_the_command_gets_what_it_needs_and_nothing_of_lights_outs(self):
        names = self.names_under(ROOT)
        self.assertEqual([n for n in WANT if n not in names], [])
        self.assertEqual([n for n in LEAKS if n in names], [])

    def test_the_control_a_toolchain_that_passes_everything_shows_every_planted_name(self):
        stand_in = self.t / "stand-in"
        (stand_in / "core" / "gates").mkdir(parents=True)
        (stand_in / "core" / "__init__.py").write_text("", encoding="utf-8")
        (stand_in / "core" / "gates" / "__init__.py").write_text("", encoding="utf-8")
        (stand_in / "core" / "gates" / "toolchain.py").write_text(STAND_IN, encoding="utf-8")
        names = self.names_under(stand_in)
        self.assertEqual([n for n in LEAKS if n not in names], [])


@unittest.skipUnless(shutil.which("docker-compose"), "docker-compose is not on PATH")
class ImageFormComposeReadsNothingOfTheGate(unittest.TestCase):
    """The amendment's §4 through compose itself: the compose file the image
    form generates, with a changed file named after a planted variable,
    renders without that variable's value. The control renders the same
    file with every `$$` undone and must show the value, so compose really
    interpolates from the environment it is given."""

    LINES = "src/a${PLANTED_FAKE_KEY}b.py=1-1 src/$PLANTED_FAKE_KEY.py=2-2"

    def test_compose_reads_no_value_of_the_gates_environment(self):
        from core.gates import toolchain

        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        os.makedirs(d + "/ctx")
        env = dict(os.environ, PLANTED_FAKE_KEY="fake-value")

        def config(text):
            with open(d + "/compose.yaml", "w", encoding="utf-8") as fh:
                fh.write(text)
            got = subprocess.run(["docker-compose", "-p", "probe", "-f", d + "/compose.yaml", "config"], env=env,
                                 capture_output=True, text=True, cwd=d, check=False)
            self.assertEqual(got.returncode, 0, got.stderr)
            return got.stdout

        _, compose = toolchain.image_files("node:24", d + "/ctx", d + "/Containerfile", "", self.LINES)
        self.assertIn("fake-value", config(compose.replace("$$", "$")))
        self.assertNotIn("fake-value", config(compose))


if __name__ == "__main__":
    unittest.main()
