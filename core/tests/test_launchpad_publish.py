"""Tests for the launchpad's publish step and its stable refusal, written from
docs/adr/0140 §1-§3 and never from the implementation:

  §1  When verify.sh fails for a CANARY_TAG that equals APP_TAG (the tag of
      the workload's checked-out HEAD), the launchpad runs the registry's
      publish.sh once for that tag, with its stdout captured so the gate
      prints one line, then verifies again. A failure at either step is a
      launchpad NO-GO.
  §2  A tag that verifies is deployed as its verified digest and never
      rebuilt. An explicit CANARY_TAG that is not APP_TAG is never built: an
      absent or unsigned image there is `NO-GO: launchpad - unsigned image`.
  §3  The launchpad refuses, before any build or deploy, to release the
      stable `up` published (the tag in .crew/stable-tag) as its own canary,
      unless WORKLOAD_KILL_SWITCH is set. A missing record refuses nothing.

Calling convention, the one of core/tests/test_shell_debt_zero.py: the
registry, delivery, flags and metrics scripts are faked at cmd_util.run_sh
and cmd_util.run_py, keyed on the script path suffix. STABLE_TAG_FILE points
at a temporary file standing in for .crew/stable-tag, so the checkout's own
record is never read. A fake routes its stdout the way cmd_util.run_cmd
routes a real child's (captured, sent to stderr, dropped, or inherited), so a
script the launchpad runs without capturing its stdout would leak into the
gate's output here as it would live.
"""

from __future__ import annotations

import contextlib
import io
import subprocess  # nosec B404 - the stubs return synthetic CompletedProcess objects
import sys
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from unittest import mock

from core import cmd_util, launchpad_cmd

VERSION = "0.2.0-canary"
HEAD_TAG = "sha-0123456789abcdef0123456789abcdef01234567"
OLD_STABLE_TAG = "sha-fedcba9876543210fedcba9876543210fedcba98"
OTHER_TAG = "sha-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
SIGNED = "localhost:5050/backend@sha256:" + "1" * 64
REBUILT = "localhost:5050/backend@sha256:" + "2" * 64
PUBLISH_NOISE = "PUBLISH-NOISE: building layer 3/9"


def _cp(rc: int = 0, stdout: str = "", stderr: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=["stub"], returncode=rc, stdout=stdout, stderr=stderr)


def _deliver(proc: subprocess.CompletedProcess[str], kwargs: dict[str, Any]) -> subprocess.CompletedProcess[str]:
    """Route a fake child's stdout as cmd_util.run_cmd routes a real one's."""
    if kwargs.get("capture_stdout"):
        return proc
    if kwargs.get("stdout_to_stderr"):
        sys.stderr.write(proc.stdout)
    elif not kwargs.get("suppress_stdout"):
        sys.stdout.write(proc.stdout)
    return _cp(proc.returncode, "", proc.stderr)


@dataclass
class Result:
    rc: object
    stdout: str
    stderr: str
    calls: list[tuple[str, tuple[str, ...]]]

    def args_of(self, suffix: str) -> list[tuple[str, ...]]:
        """The argument tuples of every call to a script whose path ends in suffix."""
        return [args for script, args in self.calls if script.endswith(suffix)]

    def sequence(self, *suffixes: str) -> list[str]:
        """The suffixes among those given, in the order their scripts were called."""
        return [
            next(s for s in suffixes if script.endswith(s))
            for script, _args in self.calls
            if any(script.endswith(s) for s in suffixes)
        ]


class _LaunchpadCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def launch(
        self,
        *,
        canary_tag: str,
        verify: list[tuple[int, str]],
        app_tag: str = HEAD_TAG,
        publish_rc: int = 0,
        stable_tag: str | None = OLD_STABLE_TAG,
        kill_switch: str | None = None,
    ) -> Result:
        """Run the launchpad once.

        verify is the script of verify.sh, one (exit code, stdout) per call; a
        call beyond it fails the test. stable_tag is what the stand-in for
        .crew/stable-tag holds, or None for no such file. kill_switch None
        leaves WORKLOAD_KILL_SWITCH out of the environment altogether.
        """
        stable_file = self.tmp / "stable-tag"
        if stable_tag is not None:
            stable_file.write_text(stable_tag + "\n", encoding="utf-8")
        env = {
            "CANARY_VERSION": VERSION,
            "CANARY_TAG": canary_tag,
            "APP_TAG": app_tag,
            "DELIVERY": "mockdel",
            "METRICS": "mockmet",
            "REGISTRY": "mockreg",
            "FLAGS": "mockflags",
            "STAGE_SECONDS": "0",
            "STABLE_TAG_FILE": str(stable_file),
        }
        if kill_switch is not None:
            env["WORKLOAD_KILL_SWITCH"] = kill_switch

        scripted = list(verify)
        calls: list[tuple[str, tuple[str, ...]]] = []

        def fake_sh(script: object, *args: str, **kwargs: Any) -> subprocess.CompletedProcess[str]:
            s = str(script)
            calls.append((s, args))
            if s.endswith("status.sh"):
                proc = _cp(0, stdout='{"stable": "v1.0.0"}')
            elif s.endswith("evaluate.sh"):
                proc = _cp(0, stdout="false")
            elif s.endswith("verify.sh"):
                if not scripted:
                    raise AssertionError("verify.sh was called more often than the case scripts")
                rc, out = scripted.pop(0)
                proc = _cp(rc, stdout=out)
            elif s.endswith("publish.sh"):
                proc = _cp(publish_rc, stdout=PUBLISH_NOISE + "\n")
            elif s.endswith("sbom.sh"):
                proc = _cp(0, stdout="sha256:sbom")
            elif s.endswith("verify/slo.sh"):
                proc = _cp(0, stdout="GO: slo", stderr="slo: err=0%\n")
            else:
                proc = _cp(0)
            return _deliver(proc, kwargs)

        def fake_py(script: object, *args: str, **kwargs: Any) -> subprocess.CompletedProcess[str]:
            calls.append((str(script), args))
            if args and args[0] == "stage":
                return _deliver(_cp(0, stdout='[{"pct": 5}]'), kwargs)
            return _deliver(_cp(0), kwargs)

        out = io.StringIO()
        err = io.StringIO()
        with mock.patch.object(cmd_util, "run_sh", side_effect=fake_sh), \
             mock.patch.object(cmd_util, "run_py", side_effect=fake_py), \
             contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc: object = launchpad_cmd.main([], env=env, sleep_fn=lambda _s: None)
            except SystemExit as exc:
                rc = exc.code
        return Result(rc, out.getvalue(), err.getvalue(), calls)

    def assert_go(self, r: Result) -> None:
        self.assertEqual(r.rc, 0, r.stdout + r.stderr)
        self.assertEqual(r.stdout, "GO: launchpad\n")
        self.assertNotIn(PUBLISH_NOISE, r.stdout)

    def assert_nogo(self, r: Result, reason: str | None = None) -> str:
        """One NO-GO line from the launchpad, exit 1, no colour; returns the reason."""
        self.assertEqual(r.rc, 1, r.stdout + r.stderr)
        self.assertEqual(len(r.stdout.splitlines()), 1, r.stdout)
        self.assertTrue(r.stdout.endswith("\n"), repr(r.stdout))
        prefix = "NO-GO: launchpad — "
        self.assertTrue(r.stdout.startswith(prefix), r.stdout)
        self.assertNotIn("\x1b", r.stdout)
        self.assertNotIn(PUBLISH_NOISE, r.stdout)
        got = r.stdout[len(prefix):-1]
        if reason is not None:
            self.assertEqual(got, reason)
        return got

    def assert_nothing_built_or_deployed(self, r: Result) -> None:
        self.assertEqual(r.args_of("publish.sh"), [])
        self.assertEqual(r.args_of("deploy.sh"), [])
        self.assertEqual(r.args_of("shift.sh"), [])


class PublishTheHeadTests(_LaunchpadCase):
    """ADR 0140 §1 and §2."""

    def test_absent_head_tag_is_published_once_verified_again_and_released(self) -> None:
        r = self.launch(
            canary_tag=HEAD_TAG,
            app_tag=HEAD_TAG,
            verify=[(1, ""), (0, REBUILT)],
        )
        self.assert_go(r)
        self.assertEqual(r.args_of("publish.sh"), [(HEAD_TAG,)])
        self.assertEqual(r.args_of("verify.sh"), [(HEAD_TAG,), (HEAD_TAG,)])
        # Publish happens between the two verifications, and the release
        # deploys what the second one printed.
        self.assertEqual(
            r.sequence("verify.sh", "publish.sh", "deploy.sh"),
            ["verify.sh", "publish.sh", "verify.sh", "deploy.sh"],
        )
        self.assertEqual(r.args_of("deploy.sh"), [(VERSION, REBUILT)])
        # The release goes on through both stages.
        self.assertEqual(r.args_of("shift.sh"), [("5",), ("25",)])

    def test_publish_runs_after_the_status_and_freeze_checks(self) -> None:
        r = self.launch(canary_tag=HEAD_TAG, verify=[(1, ""), (0, REBUILT)])
        self.assert_go(r)
        order = r.sequence("status.sh", "evaluate.sh", "publish.sh")
        before_publish = order[: order.index("publish.sh")]
        self.assertIn("status.sh", before_publish)
        self.assertIn("evaluate.sh", before_publish)

    def test_signed_head_tag_is_deployed_as_it_is_and_never_rebuilt(self) -> None:
        r = self.launch(canary_tag=HEAD_TAG, app_tag=HEAD_TAG, verify=[(0, SIGNED)])
        self.assert_go(r)
        self.assertEqual(r.args_of("publish.sh"), [])
        self.assertEqual(r.args_of("verify.sh"), [(HEAD_TAG,)])
        self.assertEqual(r.args_of("deploy.sh"), [(VERSION, SIGNED)])

    def test_signed_explicit_tag_that_is_not_head_is_deployed_as_it_is(self) -> None:
        r = self.launch(canary_tag=OTHER_TAG, app_tag=HEAD_TAG, verify=[(0, SIGNED)])
        self.assert_go(r)
        self.assertEqual(r.args_of("publish.sh"), [])
        self.assertEqual(r.args_of("verify.sh"), [(OTHER_TAG,)])
        self.assertEqual(r.args_of("deploy.sh"), [(VERSION, SIGNED)])

    def test_explicit_tag_that_is_not_head_and_does_not_verify_is_never_built(self) -> None:
        r = self.launch(canary_tag=OTHER_TAG, app_tag=HEAD_TAG, verify=[(1, "")])
        self.assert_nogo(r, "unsigned image")
        self.assertEqual(r.args_of("verify.sh"), [(OTHER_TAG,)])
        self.assert_nothing_built_or_deployed(r)

    def test_failed_publish_is_a_nogo_and_nothing_is_deployed(self) -> None:
        r = self.launch(canary_tag=HEAD_TAG, verify=[(1, "")], publish_rc=1)
        self.assert_nogo(r)
        self.assertEqual(r.args_of("publish.sh"), [(HEAD_TAG,)])
        self.assertEqual(r.args_of("verify.sh"), [(HEAD_TAG,)])
        self.assertEqual(r.args_of("deploy.sh"), [])
        self.assertEqual(r.args_of("shift.sh"), [])

    def test_published_but_still_unverifiable_is_unsigned_image_and_nothing_is_deployed(self) -> None:
        r = self.launch(canary_tag=HEAD_TAG, verify=[(1, ""), (1, "")])
        self.assert_nogo(r, "unsigned image")
        self.assertEqual(r.args_of("publish.sh"), [(HEAD_TAG,)])
        self.assertEqual(r.args_of("verify.sh"), [(HEAD_TAG,), (HEAD_TAG,)])
        self.assertEqual(r.args_of("deploy.sh"), [])
        self.assertEqual(r.args_of("shift.sh"), [])


class StableRefusalTests(_LaunchpadCase):
    """ADR 0140 §3."""

    def test_the_stable_is_refused_as_its_own_canary_without_a_kill_switch(self) -> None:
        for label, kill_switch in (("unset", None), ("empty", "")):
            with self.subTest(kill_switch=label):
                r = self.launch(
                    canary_tag=HEAD_TAG,
                    app_tag=HEAD_TAG,
                    stable_tag=HEAD_TAG,
                    kill_switch=kill_switch,
                    verify=[],
                )
                reason = self.assert_nogo(r)
                self.assertIn("stable", reason)
                self.assertIn("commit", reason)
                self.assertIn("git switch", reason)
                self.assertEqual(r.args_of("verify.sh"), [])
                self.assert_nothing_built_or_deployed(r)

    def test_the_stable_is_refused_by_its_tag_even_when_head_has_moved_on(self) -> None:
        r = self.launch(
            canary_tag=OLD_STABLE_TAG,
            app_tag=HEAD_TAG,
            stable_tag=OLD_STABLE_TAG,
            verify=[],
        )
        reason = self.assert_nogo(r)
        self.assertIn("git switch", reason)
        self.assertEqual(r.args_of("verify.sh"), [])
        self.assert_nothing_built_or_deployed(r)

    def test_with_a_kill_switch_the_stable_may_be_released_under_another_version(self) -> None:
        r = self.launch(
            canary_tag=HEAD_TAG,
            app_tag=HEAD_TAG,
            stable_tag=HEAD_TAG,
            kill_switch="outage",
            verify=[(0, SIGNED)],
        )
        self.assert_go(r)
        self.assertEqual(r.args_of("publish.sh"), [])
        self.assertEqual(r.args_of("deploy.sh"), [(VERSION, SIGNED)])

    def test_a_canary_that_is_not_the_stable_is_not_refused(self) -> None:
        r = self.launch(
            canary_tag=HEAD_TAG,
            app_tag=HEAD_TAG,
            stable_tag=OLD_STABLE_TAG,
            verify=[(0, SIGNED)],
        )
        self.assert_go(r)
        self.assertEqual(r.args_of("deploy.sh"), [(VERSION, SIGNED)])

    def test_a_missing_stable_tag_file_refuses_nothing(self) -> None:
        self.assertFalse((self.tmp / "stable-tag").exists())
        r = self.launch(
            canary_tag=HEAD_TAG,
            app_tag=HEAD_TAG,
            stable_tag=None,
            verify=[(0, SIGNED)],
        )
        self.assert_go(r)
        self.assertEqual(r.args_of("deploy.sh"), [(VERSION, SIGNED)])


if __name__ == "__main__":
    unittest.main()
