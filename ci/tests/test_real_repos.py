"""The real-repository corpus and its board (docs/adr/0142, M99).

Spec: eight pinned repositories, five stages, one 1800 s budget for init and
another for the stages after it, a bad commit made by one generic Dockerfile
edit, infrastructure that gives no row, a board that is NO-GO for a missing or
tampered row, a failed control or a regression, and a weekly workflow that
runs third-party code with no token on GitHub-hosted runners only.

The driver is loaded from its path and driven with a fake host in a real
temporary git repository: no network, no container engine.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

ROOT = Path(__file__).resolve().parents[2]
ADR = ROOT / "docs/adr/0142-real-repository-corpus-and-coverage-scoreboard.md"
WORKFLOW = ROOT / ".github/workflows/real-repos.yml"
SCOREBOARD = ROOT / "docs/scoreboard"
DRIVER = ROOT / ".github/real_repos.py"


def _load():
    keep, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        spec = importlib.util.spec_from_file_location("real_repos_under_test", DRIVER)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.dont_write_bytecode = keep


rr = _load()
ENTRIES = rr.load_list()
RUNNER_HOME = "/" + "home" + "/runner"  # a runner's home, as the driver sees it
STAGES = ("init", "up", "smoke", "bad-commit", "rollback")
CONTROL_ENTRY = {"repository": "workloads/plain", "commit": "", "licence": "Apache-2.0", "stack": "python"}
META = {
    "measured_at": "2026-12-14",
    "run": "https://github.com/example/repo/actions/runs/1",
    "lights_out": {"version": "1.0.0", "commit": "a" * 40, "source": "build"},
}
INFRA = {
    "registry rate limit": "Error: reading manifest 2 in docker.io/library/caddy: toomanyrequests: "
    "You have reached your unauthenticated pull rate limit.",
    "registry 5xx": "Error: initializing source docker://ghcr.io/x/y:1: reading manifest 1: "
    "received unexpected HTTP status: 502 Bad Gateway",
    "name resolution": "Error: pinging container registry registry-1.docker.io: "
    "Get https://registry-1.docker.io/v2/: dial tcp: lookup registry-1.docker.io: Temporary failure in name resolution",
    "name resolution (go)": "dial tcp: lookup registry-1.docker.io on 127.0.0.53:53: server misbehaving",
    "disk full": "Error: writing blob: storing blob to file: write /var/tmp/x: no space left on device",
}


# --- the list -------------------------------------------------------------


class ListTest(unittest.TestCase):
    def test_the_list_is_the_adrs_table(self) -> None:
        table = {}
        for m in re.finditer(r"^\s*\| ([\w.-]+/[\w.-]+) \| `([0-9a-f]{40})` \| ([^|]+) \| (\w+) \|$", ADR.read_text(), re.M):
            table[m.group(1)] = {
                "repository": m.group(1),
                "commit": m.group(2),
                "licence": m.group(3).strip(),
                "stack": m.group(4),
            }
        self.assertEqual(len(table), 8)
        self.assertEqual(len(ENTRIES), 8)
        for e in ENTRIES:
            self.assertEqual({k: e[k] for k in ("repository", "commit", "licence", "stack")}, table[e["repository"]])
            self.assertRegex(e["commit"], r"^[0-9a-f]{40}$")
        self.assertEqual([e["repository"] for e in ENTRIES], list(table))

    def test_slug_and_matrix(self) -> None:
        self.assertEqual(rr.slug("traefik/whoami"), "traefik_whoami")
        proc = subprocess.run(
            [sys.executable, "-B", str(DRIVER), "matrix"], capture_output=True, text=True, check=False
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        jobs = json.loads(proc.stdout)["include"]
        self.assertEqual([j["name"] for j in jobs], [*(e["repository"] for e in ENTRIES), "control"])
        self.assertEqual([j["slug"] for j in jobs], [*(rr.slug(e["repository"]) for e in ENTRIES), "control"])


# --- measure, with a fake host in a real git repository -------------------

COMPOSE = "services:\n  backend:\n    build:\n      context: .\n      dockerfile: Dockerfile\n"
COMPOSE_TARGET = COMPOSE + "      target: app\n"
RECORD_OK = {"stages": [{"pct": 5, "verdict": "NO-GO: slo — error_rate 0.98 > 0.01"}]}
ROLLED_BACK = "NO-GO: launchpad — the canary breached error_rate at 5%, rolled back"


def ans(rc: int = 0, out: str = "", err: str = "", seconds: float = 1, timed_out: bool = False) -> "rr.Answer":
    return rr.Answer(rc, out, err, seconds, timed_out)


class FakeHost:
    """Answers by the lights-out arguments; a list is consumed one answer per call."""

    def __init__(self, script: dict, weight: int = 0) -> None:
        self.script, self.weight, self.events, self.calls = script, weight, [], []

    def run(self, argv, cwd, timeout):
        key = tuple(argv[1:])
        assert argv[0] == "lights-out", argv
        self.events.append(key)
        self.calls.append((key, Path(cwd), timeout))
        if key not in self.script:
            raise AssertionError(f"a stage ran that should not have: {key}")
        value = self.script[key]
        if isinstance(value, list):
            value = value.pop(0)
        return value() if callable(value) else value

    def remove_containers(self) -> None:
        self.events.append("remove_containers")

    def canary_weight(self) -> int:
        self.events.append("canary_weight")
        return self.weight


class MeasureCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        tmp = Path(self._tmp.name)
        self.repo, self.state = tmp / "repo", tmp / "state"
        self.repo.mkdir()
        self.state.mkdir()
        (self.repo / "Dockerfile").write_text('FROM python:3.12\nCOPY . .\nCMD ["python", "app.py"]\n')
        (self.repo / "app.py").write_text("print('hi')\n")
        for args in (
            ["init", "-q", "-b", "main"],
            ["config", "user.name", "t"],
            ["config", "user.email", "t@example.invalid"],
            ["config", "commit.gpgsign", "false"],
            ["add", "-A"],
            ["commit", "-q", "--no-verify", "-m", "start"],
        ):
            self.git(*args)

    def git(self, *args: str) -> str:
        done = subprocess.run(["git", "-C", str(self.repo), *args], capture_output=True, text=True, check=True)
        return done.stdout

    def draft(
        self,
        where: str = ".lights-out",
        compose: str | None = COMPOSE,
        port: int = 8080,
        baseline: str = "0.5",
        provenance: str = "",
    ) -> bytes:
        """A draft as init leaves it. Its MUTATION_BASELINE is a score unless
        the test says otherwise (docs/adr/0143 §10: init can now exit 0 with it
        empty, and the driver tells the two apart by it)."""
        d = self.state / where
        d.mkdir(parents=True, exist_ok=True)
        note = f"# Provenance, measurement: {provenance}\n" if provenance else ""
        (d / "workload.env").write_text(f"WORKLOAD_PORT={port}\n{note}MUTATION_BASELINE={baseline}\n")
        body = b""
        if compose is not None:
            body = compose.encode() + b"# drafted \xc3\xa9\r\n"
            (d / "compose.yaml").write_bytes(body)
        return body

    def record(self, record: dict | None = RECORD_OK) -> None:
        if record is not None:
            (self.state / "crew").mkdir(exist_ok=True)
            (self.state / "crew/release.json").write_text(json.dumps(record))

    def script(self, **over) -> dict:
        """Everything passes, unless overridden; None removes the stage."""
        base = {
            ("init", "--engine"): lambda: (self.draft(), ans())[1],
            ("up",): ans(),
            ("smoke",): [ans(), ans()],
            ("release",): lambda: (self.record(), ans(1, ROLLED_BACK + "\n"))[1],
        }
        keys = {"init": ("init", "--engine"), "up": ("up",), "smoke": ("smoke",), "release": ("release",)}
        for name, value in over.items():
            if value is None:
                del base[keys[name]]
            else:
                base[keys[name]] = value
        return base

    def measure(self, entry=ENTRIES[0], host: FakeHost | None = None, **over) -> tuple[dict, FakeHost]:
        host = host or FakeHost(self.script(**over))
        return rr.measure(entry, self.repo, self.state, host), host


class MeasureTest(MeasureCase):
    def test_all_five_stages_pass(self) -> None:
        row, host = self.measure()
        self.assertEqual((row["outcome"], row["stage"], row["line"]), ("rolled-back", None, ""))
        self.assertEqual(row["init"], {"result": "passed", "line": ""})
        self.assertEqual(row["port"], 8080)
        self.assertEqual(set(row["seconds"]), set(STAGES))
        self.assertEqual(rr.row_flaw(row, ENTRIES[0]), "")
        runs = [e for e in host.events if e != "canary_weight"]
        self.assertEqual(runs, [("init", "--engine"), ("up",), ("smoke",), ("release",), ("smoke",)])

    def test_the_bad_commit_is_the_drafted_ports_fault_stage(self) -> None:
        self.measure()
        self.assertIn(".lights-out/compose.yaml", self.git("ls-files").split())
        head = self.git("show", "HEAD:Dockerfile")
        self.assertIn('"--listen", ":8080"', head)
        self.assertIn("FROM lights-out-app", head)
        self.assertNotIn("lights-out-app", self.git("show", "HEAD~1:Dockerfile"))
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_init_is_called_as_init_engine_in_the_repository(self) -> None:
        _, host = self.measure(up=ans(1, err="ready: nothing answered"))
        key, cwd, timeout = host.calls[0]
        self.assertEqual(key, ("init", "--engine"))
        self.assertEqual(cwd, self.repo)
        self.assertEqual(timeout, 1800)

    def test_init_refused_with_no_draft_ends_at_init(self) -> None:
        line = "NO-GO: init — the toolchain image needs the engine socket"
        row, host = self.measure(init=ans(1, line + "\n"), up=None, smoke=None, release=None)
        self.assertEqual((row["outcome"], row["stage"], row["line"]), ("stopped", "init", line))
        self.assertEqual(row["init"], {"result": "stopped", "line": line})
        self.assertEqual(host.events, [("init", "--engine")])
        self.assertEqual(rr.row_flaw(row, ENTRIES[0]), "")

    def test_failed_init_with_a_plane_half_goes_on_and_commits_the_draft_unedited(self) -> None:
        line = "NO-GO: init — mutation baseline failed: no test ran"
        body = {}

        def init():
            body["compose"] = self.draft()
            return ans(1, line + "\n")

        row, host = self.measure(init=init)
        self.assertEqual(row["init"], {"result": "stopped", "line": line})
        self.assertEqual((row["outcome"], row["stage"]), ("rolled-back", None))
        committed = subprocess.run(
            ["git", "-C", str(self.repo), "show", "HEAD~1:.lights-out/compose.yaml"], capture_output=True, check=True
        ).stdout
        self.assertEqual(committed, body["compose"])
        self.assertEqual((self.repo / ".lights-out/compose.yaml").read_bytes(), body["compose"])
        self.assertIn(("up",), host.events)
        self.assertEqual(rr.row_flaw(row, ENTRIES[0]), "")

    def test_init_out_of_time_uses_the_draft_it_had_written_and_clears_containers_first(self) -> None:
        def init():
            self.draft("platform/.gates-attached/.lights-out")
            return ans(-9, seconds=1800, timed_out=True)

        row, host = self.measure(init=init)
        self.assertEqual(row["init"]["result"], "over-budget")
        self.assertEqual((row["outcome"], row["stage"]), ("rolled-back", None))
        self.assertTrue((self.repo / ".lights-out/compose.yaml").is_file())
        self.assertEqual(host.events.count("remove_containers"), 1)
        self.assertLess(host.events.index("remove_containers"), host.events.index(("up",)))
        self.assertLess(host.events.index(("init", "--engine")), host.events.index("remove_containers"))

    def test_init_out_of_time_with_no_draft_ends_at_init_over_budget(self) -> None:
        row, host = self.measure(init=ans(-9, seconds=1800, timed_out=True), up=None, smoke=None, release=None)
        self.assertEqual((row["outcome"], row["stage"]), ("over-budget", "init"))
        self.assertEqual(row["init"]["result"], "over-budget")
        self.assertEqual(host.events, [("init", "--engine"), "remove_containers"])
        self.assertEqual(rr.row_flaw(row, ENTRIES[0]), "")

    def test_a_gates_only_draft_does_not_go_on(self) -> None:
        def init():
            self.draft(compose=None)
            return ans(1, "NO-GO: init — baseline failed\n")

        row, host = self.measure(init=init, up=None, smoke=None, release=None)
        self.assertEqual((row["outcome"], row["stage"]), ("stopped", "init"))
        self.assertEqual(host.events, [("init", "--engine")])
        self.assertFalse((self.repo / ".lights-out").exists())

    def test_the_target_of_the_drafted_compose_is_the_stage_broken(self) -> None:
        (self.repo / "Dockerfile").write_text("FROM golang AS build\nRUN true\nFROM alpine AS app\nCMD [\"a\"]\nFROM alpine AS tests\nCMD [\"t\"]\n")
        self.git("commit", "-q", "--no-verify", "-am", "stages")
        self.measure(init=lambda: (self.draft(compose=COMPOSE_TARGET), ans())[1])
        head = self.git("show", "HEAD:Dockerfile")
        self.assertRegex(head, r"(?m)^FROM alpine AS lights-out-app$")
        self.assertRegex(head, r"(?m)^FROM lights-out-app AS app$")
        self.assertRegex(head, r"(?m)^FROM alpine AS tests$")

    def test_stops_at_up_and_records_the_drafted_port(self) -> None:
        err = "noise\nready: backend did not answer on :8080 within 180 s\n"
        row, host = self.measure(up=ans(1, err=err), smoke=None, release=None)
        self.assertEqual((row["outcome"], row["stage"]), ("stopped", "up"))
        self.assertEqual(row["line"], "ready: backend did not answer on :8080 within 180 s")
        self.assertEqual(row["port"], 8080)
        self.assertEqual(row["init"]["result"], "passed")
        self.assertNotIn(("smoke",), host.events)
        self.assertEqual(rr.row_flaw(row, ENTRIES[0]), "")

    def test_stops_at_smoke(self) -> None:
        row, host = self.measure(smoke=ans(1, err="smoke: GET / answered 404\n"), release=None)
        self.assertEqual((row["outcome"], row["stage"], row["line"]), ("stopped", "smoke", "smoke: GET / answered 404"))
        self.assertNotIn(("release",), host.events)

    def test_stops_before_a_verdict_at_five_percent(self) -> None:
        line = "NO-GO: launchpad — publish failed"
        cases = {
            "no release record": None,
            "a record with no verdict at 5%": {"stages": [{"pct": 5}]},
            "a record with a verdict only at 25%": {"stages": [{"pct": 25, "verdict": "GO: slo"}]},
        }
        for name, record in cases.items():
            with self.subTest(name):
                self.tearDown_state()
                row, _ = self.measure(
                    release=lambda record=record: (self.record(record), ans(1, line + "\n"))[1],
                )
                self.assertEqual((row["outcome"], row["stage"], row["line"]), ("stopped", "bad-commit", line))

    def tearDown_state(self) -> None:
        """A fresh state and repository for a sub-test."""
        self.setUp()

    def test_each_rollback_check_fails_on_its_own(self) -> None:
        def release(out: str = ROLLED_BACK + "\n", rc: int = 1, record: dict = RECORD_OK):
            return lambda: (self.record(record), ans(rc, out))[1]

        wrong_verdict = {"stages": [{"pct": 5, "verdict": "NO-GO: slo — latency_p99 3100 ms"}]}
        cases = {
            "exit code": dict(release=release(rc=0)),
            "an extra stdout line": dict(release=release(out=ROLLED_BACK + "\nbuilt in 40 s\n")),
            "no error_rate named": dict(release=release(out="NO-GO: launchpad — breached latency, rolled back\n")),
            "not rolled back": dict(release=release(out="NO-GO: launchpad — error_rate too high\n")),
            "verdict is not error_rate": dict(release=release(record=wrong_verdict)),
            "canary weight": dict(host_weight=5),
            "smoke red after": dict(smoke=[ans(), ans(1, err="smoke: GET / answered 502\n")]),
        }
        for name, over in cases.items():
            with self.subTest(name):
                self.tearDown_state()
                weight = over.pop("host_weight", 0)
                host = FakeHost(self.script(**over), weight=weight)
                row, _ = self.measure(host=host)
                self.assertEqual((row["outcome"], row["stage"]), ("stopped", "rollback"))
                self.assertTrue(row["line"])
                self.assertEqual(rr.row_flaw(row, ENTRIES[0]), "")

    def test_over_budget_in_a_plane_stage(self) -> None:
        timed = ans(-9, seconds=1800, timed_out=True)
        cases = {
            "up": dict(up=timed, smoke=None, release=None),
            "smoke": dict(smoke=timed, release=None),
            "bad-commit": dict(release=timed),
            "rollback": dict(smoke=[ans(), timed]),
        }
        for stage, over in cases.items():
            with self.subTest(stage):
                self.tearDown_state()
                row, _ = self.measure(**over)
                self.assertEqual((row["outcome"], row["stage"]), ("over-budget", stage))
                self.assertEqual(row["init"]["result"], "passed")
                self.assertEqual(rr.row_flaw(row, ENTRIES[0]), "")

    def test_the_plane_stages_share_one_budget_and_init_has_its_own(self) -> None:
        _, host = self.measure(
            init=lambda: (self.draft(), ans(seconds=1700))[1],
            up=ans(seconds=1000),
            smoke=[ans(seconds=300), ans()],
        )
        timeouts = {}
        for key, _, timeout in host.calls:
            timeouts.setdefault(key, []).append(timeout)
        self.assertEqual(timeouts[("init", "--engine")], [1800])
        self.assertEqual(timeouts[("up",)], [1800])
        self.assertAlmostEqual(timeouts[("smoke",)][0], 800, delta=1)
        self.assertAlmostEqual(timeouts[("release",)][0], 500, delta=1)

    def test_infrastructure_gives_no_row(self) -> None:
        stages = {
            "init": lambda err: dict(init=ans(125, err=err + "\n"), up=None, smoke=None, release=None),
            "up": lambda err: dict(up=ans(125, err=err + "\n"), smoke=None, release=None),
            "smoke": lambda err: dict(smoke=ans(125, err=err + "\n"), release=None),
            "release": lambda err: dict(release=ans(125, err=err + "\n")),
        }
        # Every pattern at `up`, and one pattern at every stage.
        cases = [(n, "up") for n in INFRA] + [("disk full", s) for s in stages if s != "up"]
        for name, stage in cases:
            with self.subTest(pattern=name, stage=stage):
                self.tearDown_state()
                with self.assertRaises(rr.Unmeasured):
                    self.measure(**stages[stage](INFRA[name]))

    def test_a_passing_command_with_an_outage_in_its_stderr_is_not_infrastructure(self) -> None:
        for name, err in INFRA.items():
            with self.subTest(name):
                self.tearDown_state()
                row, _ = self.measure(up=ans(0, err=err + "\n"))
                self.assertEqual(row["outcome"], "rolled-back")

    def test_an_ordinary_failure_is_data_not_infrastructure(self) -> None:
        for err in (
            "ready: backend did not answer on :80 within 180 s",
            "smoke: GET / returned 502",
            "Error: building at STEP 4/9: RUN make: exit status 2",
            # `up`'s own defect on podman (ADR 0142, Consequences), not an outage.
            "Error response from daemon: API returned a 500 (Internal Server Error) but provided no error-message",
        ):
            with self.subTest(err):
                self.assertEqual(rr.infrastructure(err), "")
        self.tearDown_state()
        row, _ = self.measure(up=ans(1, err="ready: backend did not answer\n"), smoke=None, release=None)
        self.assertEqual((row["outcome"], row["stage"]), ("stopped", "up"))

    def test_each_infrastructure_pattern_is_named(self) -> None:
        for name, err in INFRA.items():
            with self.subTest(name):
                self.assertTrue(rr.infrastructure(err))


NO_BASELINE_REASON = "the suite does not pass"
NO_BASELINE_LINE = (
    f"GO: init — python, draft in ~/state, no mutation baseline: {NO_BASELINE_REASON}; "
    "the mutation gate refuses every change under demo/ until one is measured; "
    "copy .lights-out/ into your repository and commit it"
)


class NoBaselineTest(MeasureCase):
    """docs/adr/0143 §10: `init` gets a fourth result, `no-baseline`: exit 0
    with an empty MUTATION_BASELINE. It is shown with its reason and is not
    counted as an init that passed, so §1 cannot raise that number. The
    infrastructure patterns are also applied to it, since an outage can now
    hide behind an exit 0."""

    def no_baseline(self, err: str = ""):
        def init():
            self.draft(baseline="", provenance=f"no baseline: {NO_BASELINE_REASON}")
            return ans(0, NO_BASELINE_LINE + "\n", err)

        return init

    def tearDown_state(self) -> None:
        """A fresh state and repository for a sub-test (as MeasureTest has it)."""
        self.setUp()

    def test_there_are_four_results(self) -> None:
        self.assertEqual(set(rr.INIT_RESULTS), {"passed", "stopped", "over-budget", "no-baseline"})
        self.assertEqual(len(rr.INIT_RESULTS), len(set(rr.INIT_RESULTS)))

    def test_exit_0_with_an_empty_baseline_is_no_baseline_with_its_reason_and_goes_on(self) -> None:
        row, host = self.measure(init=self.no_baseline())
        self.assertEqual(row["init"]["result"], "no-baseline")
        self.assertIn(NO_BASELINE_REASON, row["init"]["line"])
        self.assertEqual((row["outcome"], row["stage"]), ("rolled-back", None))
        self.assertIn(("up",), host.events)
        self.assertEqual(rr.row_flaw(row, ENTRIES[0]), "")
        self.assertTrue((self.repo / ".lights-out/compose.yaml").is_file(), "the draft is committed as it is")

    def test_exit_0_with_a_score_is_still_passed(self) -> None:
        row, _ = self.measure()
        self.assertEqual(row["init"], {"result": "passed", "line": ""})

    def test_it_is_not_an_init_that_passed(self) -> None:
        row, _ = self.measure(init=self.no_baseline())
        self.assertFalse(rr.passed_all(row))
        row, _ = self.measure()
        self.assertTrue(rr.passed_all(row))

    def test_a_stage_after_it_can_still_stop_and_the_row_keeps_both(self) -> None:
        row, host = self.measure(init=self.no_baseline(), up=ans(1, err="ready: backend did not answer\n"), smoke=None, release=None)
        self.assertEqual(row["init"]["result"], "no-baseline")
        self.assertEqual((row["outcome"], row["stage"]), ("stopped", "up"))
        self.assertEqual(rr.row_flaw(row, ENTRIES[0]), "")

    def test_the_infrastructure_patterns_apply_to_it(self) -> None:
        for name, err in INFRA.items():
            with self.subTest(name):
                self.tearDown_state()
                with self.assertRaises(rr.Unmeasured):
                    self.measure(init=self.no_baseline(err=err + "\n"), up=None, smoke=None, release=None)

    def test_an_init_that_passed_is_still_not_judged_by_its_stderr(self) -> None:
        """What an exit 0 with a baseline says on stderr is not an outage (as for every stage)."""
        for name, err in INFRA.items():
            with self.subTest(name):
                self.tearDown_state()

                def init(err=err):
                    self.draft()
                    return ans(0, "", err + "\n")

                row, _ = self.measure(init=init)
                self.assertEqual(row["init"]["result"], "passed")

    def test_no_baseline_with_nothing_on_stderr_is_data(self) -> None:
        row, _ = self.measure(init=self.no_baseline(err="init: stack python: package demo/\n"))
        self.assertEqual(row["init"]["result"], "no-baseline")


# --- the Dockerfile edit --------------------------------------------------


def fault_stage(text: str) -> str:
    """From the last stage, which must be the fault stage, to the end."""
    froms = [m.start() for m in re.finditer(r"(?im)^FROM\s", text)]
    last = text[froms[-1] :]
    assert last.lower().startswith("from lights-out-app"), last
    return last


class BreakDockerfileTest(unittest.TestCase):
    def check_fault(self, out: str, port: int = 8080) -> str:
        stage = fault_stage(out)
        self.assertIn(f'"--listen", ":{port}"', stage)
        self.assertRegex(stage, r"--from=docker\.io/library/caddy@sha256:[0-9a-f]{64} ")
        for line in stage.splitlines():
            if line.upper().startswith(("COPY", "ADD")):
                self.assertIn("--from=", line, "the fault stage copies from the build context")
        self.assertTrue(stage.rstrip().endswith("CMD []"))
        self.assertTrue(out.endswith("\n"))
        return stage

    def test_unnamed_last_stage(self) -> None:
        out = rr.break_dockerfile('FROM python:3.12\nCOPY . .\nCMD ["python", "a.py"]\n', 8080)
        self.assertRegex(out, r"(?m)^FROM python:3\.12 AS lights-out-app$")
        self.assertIn('CMD ["python", "a.py"]', out)
        self.check_fault(out)

    def test_named_last_stage_keeps_its_name_on_the_fault_stage(self) -> None:
        out = rr.break_dockerfile("FROM golang AS build\nRUN go build\nFROM alpine AS final\nCOPY --from=build /a /a\n", 80)
        self.assertRegex(out, r"(?m)^FROM alpine AS lights-out-app$")
        self.assertEqual(len(re.findall(r"(?m)^FROM lights-out-app AS final$", out)), 1)
        self.check_fault(out, 80)

    def test_target_in_the_middle_is_broken_and_the_stages_after_it_stay(self) -> None:
        text = "FROM golang AS build\nRUN go build\nFROM alpine AS app\nCMD [\"a\"]\nFROM alpine AS tests\nCMD [\"t\"]\n"
        out = rr.break_dockerfile(text, 9000, "app")
        self.assertRegex(out, r"(?m)^FROM alpine AS lights-out-app\nCMD \[\"a\"\]\n")
        self.assertRegex(out, r"(?m)^FROM lights-out-app AS app$")
        self.assertRegex(out, r"(?m)^FROM alpine AS tests$")
        self.assertLess(out.index("AS app"), out.index("AS tests"))
        self.assertEqual(out.count("--listen"), 1)
        self.assertIn('":9000"', out)

    def test_lowercase_from_as(self) -> None:
        out = rr.break_dockerfile("from rust as builder\nrun cargo build\nfrom debian as final\ncopy --from=builder /a /a\n", 3000)
        self.assertEqual(len(re.findall(r"(?im)^from\s+\S+\s+as\s+final$", out)), 1)
        self.assertRegex(fault_stage(out), r"(?i)^from lights-out-app as final")
        self.check_fault(out, 3000)

    def test_from_text_in_a_continued_run_and_in_a_heredoc_is_left_alone(self) -> None:
        text = (
            "FROM alpine AS base\n"
            "RUN echo one \\\n"
            "    FROM nothing AS decoy\n"
            "RUN <<EOF\n"
            "FROM another AS decoy2\n"
            "EOF\n"
            "CMD [\"x\"]\n"
        )
        out = rr.break_dockerfile(text, 8080)
        self.assertEqual(out.count("AS lights-out-app"), 1)
        self.assertIn("    FROM nothing AS decoy\n", out)
        self.assertIn("FROM another AS decoy2\nEOF\n", out)
        self.assertRegex(out, r"(?m)^FROM alpine AS lights-out-app$")
        self.check_fault(out)

    def test_scratch(self) -> None:
        out = rr.break_dockerfile('FROM scratch\nCOPY whoami /\nENTRYPOINT ["/whoami"]\n', 80)
        self.assertRegex(out, r"(?m)^FROM scratch AS lights-out-app$")
        stage = self.check_fault(out, 80)
        self.assertNotIn("/whoami", stage)

    def test_a_target_the_dockerfile_does_not_have_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            rr.break_dockerfile("FROM alpine AS a\n", 80, "nope")
        with self.assertRaises(ValueError):
            rr.break_dockerfile("# no stage\nRUN true\n", 80)

    def test_build_of_reads_the_backend_service(self) -> None:
        self.assertEqual(rr.build_of(COMPOSE), ("Dockerfile", ""))
        compose = "services:\n  backend:\n    build:\n      context: .\n      dockerfile: docker/Dockerfile.app\n      target: \"web\"\n"
        self.assertEqual(rr.build_of(compose), ("docker/Dockerfile.app", "web"))

    def test_contract_port(self) -> None:
        self.assertEqual(rr.contract_port("WORKLOAD_PORT=9090\n"), 9090)
        self.assertEqual(rr.contract_port("WORKLOAD_HEALTH_PROBE=tcp:8081\n"), 8081)
        self.assertEqual(rr.contract_port("OTHER=1\n"), 8000)


# --- reasons --------------------------------------------------------------


class ReasonTest(unittest.TestCase):
    def test_stdout_no_go_wins_over_stderr(self) -> None:
        got = rr.reason(1, "noise\nNO-GO: init — baseline failed\n", "ready: other\n")
        self.assertEqual(got, "NO-GO: init — baseline failed")

    def test_else_the_last_prefixed_stderr_line(self) -> None:
        err = "podman: pulling\nready: first\nsmoke: GET / answered 404\nsome trailing noise\n"
        self.assertEqual(rr.reason(1, "", err), "smoke: GET / answered 404")

    def test_an_adapters_own_line_is_the_reason(self) -> None:
        err = "lights-out: waiting for sqlite\npublish-zot: push lights-out-backend:sha-1 failed\nmake: *** [Makefile:438: up] Error 2\n"
        self.assertEqual(rr.reason(1, "", err), "publish-zot: push lights-out-backend:sha-1 failed")

    def test_nothing_of_its_own_still_gives_one_line(self) -> None:
        got = rr.reason(3, "", "just noise\n")
        self.assertTrue(got)
        self.assertNotIn("\n", got)

    def test_home_paths_ansi_and_control_characters_are_gone(self) -> None:
        got = rr.reason(1, f"NO-GO: init — \x1b[1mfailed\x1b[0m in {RUNNER_HOME}/work/r\x00\x07\tx\n", "")
        self.assertEqual(got, "NO-GO: init — failed in ~/work/r x")
        self.assertEqual(rr.clean(f"{RUNNER_HOME}/x and {RUNNER_HOME}2/y"), "~/x and ~/y")
        self.assertFalse(re.search(r"[\x00-\x1f\x7f]", rr.clean("a\r\nb\x1b[2Jc\x00")))
        self.assertNotIn("\n", rr.clean("a\nb"))


# --- the board ------------------------------------------------------------


def good(entry: dict, **over) -> dict:
    row = {k: entry[k] for k in ("repository", "commit", "licence", "stack")}
    row.update(
        init={"result": "passed", "line": ""},
        outcome="rolled-back",
        stage=None,
        line="",
        port=8080,
        seconds={"init": 30, "up": 60, "smoke": 5, "bad-commit": 120, "rollback": 5},
    )
    row.update(over)
    return row


def stopped(entry: dict, stage: str, **over) -> dict:
    over.setdefault("line", f"NO-GO: {stage} — it stopped here")
    return good(entry, outcome="stopped", stage=stage, **over)


class BoardCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.rows, self.out = self.tmp / "rows", self.tmp / "out"

    def put(self, rows: list[dict], control: dict | None = ...) -> None:
        if control is ...:
            control = good(CONTROL_ENTRY, port=8000)
        for entry, row in zip(ENTRIES, rows):
            self.write(f"row-{rr.slug(entry['repository'])}", row)
        if control is not None:
            self.write("row-control", control)

    def write(self, name: str, row) -> None:
        (self.rows / name).mkdir(parents=True, exist_ok=True)
        (self.rows / name / "row.json").write_text(json.dumps(row))

    def board(self, committed: dict | None = None) -> tuple[int, str]:
        return rr.make_board(self.rows, self.out, ENTRIES, committed, META)

    def no_files(self) -> None:
        self.assertFalse((self.out / "real-repos.json").exists())
        self.assertFalse((self.out / "real-repos.md").exists())


class BoardTest(BoardCase):
    def test_the_go_line_and_the_files(self) -> None:
        rows = [good(e) for e in ENTRIES[:5]] + [stopped(e, "up") for e in ENTRIES[5:]]
        self.put(rows)
        rc, line = self.board()
        self.assertEqual((rc, line), (0, "GO: real-repos — 8/8 measured, control rolled back, 5 rolled back, 8 inits passed"))
        board = json.loads((self.out / "real-repos.json").read_text())
        self.assertEqual(board["schema"], "lights-out/real-repos/1")
        self.assertEqual(set(board), {"schema", "scope", "measured_at", "run", "lights_out", "control", "rows"})
        self.assertEqual([r["repository"] for r in board["rows"]], [e["repository"] for e in ENTRIES])
        self.assertEqual((self.out / "real-repos.md").read_text(), rr.render(board))

    def test_zero_rolled_back_is_still_go(self) -> None:
        self.put([stopped(e, "init", init={"result": "stopped", "line": "NO-GO: init — refused"}) for e in ENTRIES])
        self.assertEqual(self.board()[1], "GO: real-repos — 8/8 measured, control rolled back, 0 rolled back, 0 inits passed")

    def test_a_missing_row_is_no_go_and_writes_nothing(self) -> None:
        self.put([good(e) for e in ENTRIES])
        (self.rows / f"row-{rr.slug(ENTRIES[3]['repository'])}/row.json").unlink()
        rc, line = self.board()
        self.assertEqual(rc, 1)
        self.assertRegex(line, r"^NO-GO: real-repos — ")
        self.assertIn(ENTRIES[3]["repository"], line)
        self.no_files()

    def test_a_missing_control_is_no_go(self) -> None:
        self.put([good(e) for e in ENTRIES], control=None)
        rc, line = self.board()
        self.assertEqual((rc, line.startswith("NO-GO: real-repos — ")), (1, True))
        self.assertIn("control", line)
        self.no_files()

    def test_a_control_that_did_not_pass_all_five_stages_is_no_go(self) -> None:
        for name, control in {
            "stopped": stopped(CONTROL_ENTRY, "smoke", port=8000),
            "init failed, rolled back": good(CONTROL_ENTRY, port=8000, init={"result": "stopped", "line": "NO-GO: init — x"}),
            "over budget": good(CONTROL_ENTRY, outcome="over-budget", stage="up", line="out of time", port=8000),
            "init without a baseline, rolled back": good(
                CONTROL_ENTRY, port=8000, init={"result": "no-baseline", "line": "no mutation baseline: x"}
            ),
        }.items():
            with self.subTest(name):
                self.put([good(e) for e in ENTRIES], control=control)
                rc, line = self.board()
                self.assertEqual(rc, 1)
                self.assertTrue(line.startswith("NO-GO: real-repos — "))
                self.assertIn("control", line)
                self.no_files()

    def test_each_tampered_field_is_refused(self) -> None:
        e = ENTRIES[0]
        tampered = {
            "another repository": good(e, repository="evil/other"),
            "another commit": good(e, commit="0" * 40),
            "another licence": good(e, licence="GPL-3.0"),
            "another stack": good(e, stack="cobol"),
            "an unknown field": {**good(e), "extra": 1},
            "a missing field": {k: v for k, v in good(e).items() if k != "port"},
            "init is not an object": good(e, init="passed"),
            "init has an unknown result": good(e, init={"result": "fine", "line": ""}),
            "init has an extra key": good(e, init={"result": "passed", "line": "", "x": 1}),
            "an unknown outcome": good(e, outcome="won"),
            "rolled back at a stage": good(e, stage="smoke"),
            "stopped without a stage": good(e, outcome="stopped", stage=None),
            "an unknown stage": good(e, outcome="stopped", stage="deploy", line="x"),
            "init stage, other init result": good(e, outcome="stopped", stage="init", line="x"),
            "a reason with a newline": stopped(e, "up", line="NO-GO: up\n| fake | row |"),
            "a reason with ANSI": stopped(e, "up", line="NO-GO: \x1b[31mred"),
            "an init reason with a home path": good(e, init={"result": "stopped", "line": f"NO-GO: init — {RUNNER_HOME}/x"}),
            "a boolean port": good(e, port=True),
            "port zero": good(e, port=0),
            "a port out of range": good(e, port=70000),
            "a string port": good(e, port="80"),
            "an unknown seconds key": good(e, seconds={"deploy": 1}),
            "negative seconds": good(e, seconds={"init": -1}),
            "fractional seconds": good(e, seconds={"init": 1.5}),
            "seconds is a list": good(e, seconds=[1]),
        }
        self.assertEqual(rr.row_flaw(good(e), e), "")
        for name, row in tampered.items():
            with self.subTest(name):
                self.assertNotEqual(rr.row_flaw(row, e), "")
        self.assertNotEqual(rr.row_flaw([], e), "")
        for name in ("an unknown field", "a boolean port", "another commit"):
            with self.subTest("board: " + name):
                self.put([tampered[name]] + [good(x) for x in ENTRIES[1:]])
                rc, line = self.board()
                self.assertEqual(rc, 1)
                self.assertTrue(line.startswith("NO-GO: real-repos — "))
                self.assertIn(e["repository"], line)
                self.no_files()

    def test_a_row_that_is_not_json_is_no_go(self) -> None:
        self.put([good(e) for e in ENTRIES])
        (self.rows / f"row-{rr.slug(ENTRIES[0]['repository'])}/row.json").write_text("{nope")
        self.assertEqual(self.board()[0], 1)
        self.no_files()

    def test_hostile_text_in_a_reason_cannot_break_the_table_or_add_markup(self) -> None:
        hostile = "a | b `c` [t](https://evil.example/x) <img src=x onerror=1> **bold** @someone"
        rows = [good(e) for e in ENTRIES]
        rows[2] = stopped(ENTRIES[2], "up", line=hostile, init={"result": "stopped", "line": hostile})
        self.put(rows)
        self.assertEqual(self.board()[0], 0)
        md = (self.out / "real-repos.md").read_text()
        table = [ln for ln in md.splitlines() if ln.startswith("| [")]
        self.assertEqual(len(table), 8)
        for ln in table:
            self.assertEqual(ln.count("|"), 8, ln)  # seven columns since ADR 0154 §8's first suite
        for bad in ("`", "](https://evil", "<img", "**bold**", "@someone", "[t]"):
            self.assertNotIn(bad, md)
        self.assertEqual(md.count("<"), 1, "only the generated-file comment may hold markup")

    def test_a_newline_in_a_reason_never_reaches_the_page(self) -> None:
        rows = [good(e) for e in ENTRIES]
        rows[0] = stopped(ENTRIES[0], "up", line="NO-GO: up\n| injected | row |")
        self.put(rows)
        rc, _ = self.board()
        self.assertEqual(rc, 1)
        self.no_files()


def no_baseline_row(entry: dict, **over) -> dict:
    return good(entry, init={"result": "no-baseline", "line": f"no mutation baseline: {NO_BASELINE_REASON}"}, **over)


class InitsPassedOnTheLineTest(BoardCase):
    """docs/adr/0147 §4: the GO line counts the inits that passed; a
    no-baseline is not one (ADR 0143 §10), nor a stopped or over-budget init,
    and the control is not a row."""

    def test_only_a_passed_init_is_counted(self) -> None:
        rows = [
            good(ENTRIES[0]),
            stopped(ENTRIES[1], "smoke"),
            no_baseline_row(ENTRIES[2]),
            no_baseline_row(ENTRIES[3]),
            stopped(ENTRIES[4], "init", init={"result": "stopped", "line": "NO-GO: init — refused"}),
            good(ENTRIES[5]),
            good(ENTRIES[6], outcome="over-budget", stage="init", line="stopped after 1800 s",
                 init={"result": "over-budget", "line": "stopped after 1800 s"}, port=None),
            good(ENTRIES[7]),
        ]
        self.put(rows)
        rc, line = self.board()
        self.assertEqual(rc, 0, line)
        self.assertTrue(line.endswith(", 4 inits passed"), line)

    def test_the_count_is_the_last_clause_and_the_rest_is_unchanged(self) -> None:
        self.put([good(e) for e in ENTRIES])
        rc, line = self.board()
        self.assertRegex(line, r"^GO: real-repos — 8/8 measured, control rolled back, 8 rolled back, \d+ inits passed$")


class NoBaselineBoardTest(BoardCase):
    """docs/adr/0143 §10: shown with its reason, not counted as an init that passed."""

    def test_a_board_with_one_is_written_and_shows_the_reason(self) -> None:
        self.put([no_baseline_row(ENTRIES[0])] + [good(e) for e in ENTRIES[1:]])
        rc, line = self.board()
        self.assertEqual((rc, line), (0, "GO: real-repos — 8/8 measured, control rolled back, 8 rolled back, 7 inits passed"))
        page = (self.out / "real-repos.md").read_text()
        self.assertIn(NO_BASELINE_REASON, page)
        board = json.loads((self.out / "real-repos.json").read_text())
        self.assertEqual(board["rows"][0]["init"]["result"], "no-baseline")
        self.assertEqual((self.out / "real-repos.md").read_text(), rr.render(board))

    def test_it_is_not_counted_among_the_inits_that_passed(self) -> None:
        self.put([no_baseline_row(e) for e in ENTRIES[:3]] + [good(e) for e in ENTRIES[3:]])
        self.assertEqual(self.board()[0], 0)
        page = (self.out / "real-repos.md").read_text()
        self.assertIn("8 of 8 reached the automatic rollback of a bad canary; 5 of them after an init that passed.", page)

    def test_a_control_with_no_baseline_is_not_a_control_that_passed(self) -> None:
        self.put([good(e) for e in ENTRIES], control=no_baseline_row(CONTROL_ENTRY, port=8000))
        rc, line = self.board()
        self.assertEqual(rc, 1)
        self.assertTrue(line.startswith("NO-GO: real-repos — "))
        self.assertIn("control", line)
        self.assertNotIn("refused", line, "the row is a valid row, only not a pass")
        self.no_files()

    def test_a_row_with_it_and_a_stop_is_a_row(self) -> None:
        self.put([no_baseline_row(ENTRIES[0], outcome="stopped", stage="up", line="NO-GO: up — it stopped here")]
                 + [good(e) for e in ENTRIES[1:]])
        rc, line = self.board()
        self.assertEqual(rc, 0, line)

    def test_a_result_that_is_none_of_the_four_is_still_refused(self) -> None:
        self.put([good(ENTRIES[0], init={"result": "no baseline", "line": ""})] + [good(e) for e in ENTRIES[1:]])
        rc, line = self.board()
        self.assertEqual(rc, 1)
        self.assertIn("init is malformed", line)
        self.no_files()


class RegressionTest(BoardCase):
    def committed(self, rows: list[dict]) -> dict:
        return {"rows": rows}

    def run_board(self, old: list[dict], new: list[dict]) -> tuple[int, str]:
        self.put(new)
        return self.board(self.committed(old))

    def all_good(self) -> list[dict]:
        return [good(e) for e in ENTRIES]

    def with_first(self, row: dict) -> list[dict]:
        return [row] + [good(e) for e in ENTRIES[1:]]

    def test_the_same_pin_stopping_earlier_is_red_and_still_writes_the_files(self) -> None:
        e = ENTRIES[0]
        rc, line = self.run_board(self.with_first(stopped(e, "smoke")), self.with_first(stopped(e, "up")))
        self.assertEqual(rc, 1)
        self.assertTrue(line.startswith("NO-GO: real-repos — "))
        self.assertIn(e["repository"], line)
        self.assertTrue((self.out / "real-repos.json").is_file())
        self.assertTrue((self.out / "real-repos.md").is_file())

    def test_a_rolled_back_pin_that_now_stops_is_red(self) -> None:
        e = ENTRIES[0]
        self.assertEqual(self.run_board(self.all_good(), self.with_first(stopped(e, "rollback")))[0], 1)

    def test_a_new_pin_has_no_history(self) -> None:
        e = ENTRIES[0]
        old = self.with_first(good({**e, "commit": "f" * 40}))
        rc, line = self.run_board(old, self.with_first(stopped(e, "init", init={"result": "stopped", "line": "NO-GO: init — x"})))
        self.assertEqual(rc, 0, line)

    def test_a_row_with_no_committed_board_is_no_regression(self) -> None:
        self.put(self.with_first(stopped(ENTRIES[0], "up")))
        self.assertEqual(self.board(None)[0], 0)

    def test_init_passed_then_stopped_is_red_even_if_the_rest_is_as_before(self) -> None:
        e = ENTRIES[0]
        new = good(e, init={"result": "stopped", "line": "NO-GO: init — baseline failed"})
        rc, line = self.run_board(self.all_good(), self.with_first(new))
        self.assertEqual(rc, 1)
        self.assertIn(e["repository"], line)

    def test_init_stopped_before_and_after_is_not_a_regression(self) -> None:
        e = ENTRIES[0]
        row = good(e, init={"result": "stopped", "line": "NO-GO: init — baseline failed"})
        self.assertEqual(self.run_board(self.with_first(row), self.with_first(row))[0], 0)

    def test_over_budget_is_not_a_regression(self) -> None:
        e = ENTRIES[0]
        slow = good(e, outcome="over-budget", stage="up", line="stopped after 1800 s")
        self.assertEqual(self.run_board(self.all_good(), self.with_first(slow))[0], 0)
        slow_init = good(
            e,
            outcome="over-budget",
            stage="init",
            line="stopped after 1800 s",
            init={"result": "over-budget", "line": "stopped after 1800 s"},
            port=None,
        )
        self.assertEqual(self.run_board(self.all_good(), self.with_first(slow_init))[0], 0)

    def test_stopping_at_the_same_stage_or_later_is_not_a_regression(self) -> None:
        e = ENTRIES[0]
        self.assertEqual(self.run_board(self.with_first(stopped(e, "smoke")), self.with_first(stopped(e, "smoke")))[0], 0)
        self.assertEqual(self.run_board(self.with_first(stopped(e, "up")), self.with_first(stopped(e, "rollback")))[0], 0)

    def test_an_improvement_is_green(self) -> None:
        e = ENTRIES[0]
        rc, line = self.run_board(self.with_first(stopped(e, "up")), self.all_good())
        self.assertEqual((rc, line), (0, "GO: real-repos — 8/8 measured, control rolled back, 8 rolled back, 8 inits passed"))

    def test_regressions_function_agrees(self) -> None:
        e = ENTRIES[0]
        self.assertTrue(rr.regressions([stopped(e, "up")], {"rows": [stopped(e, "smoke")]}))
        self.assertEqual(rr.regressions([stopped(e, "up")], None), [])
        self.assertEqual(rr.regressions([good(e)], {"rows": [stopped(e, "smoke")]}), [])


# --- the first suite (docs/adr/0154 §8) -----------------------------------

FIRST_SUITE_TICKET = "# 0001 — A first test suite for this repository\n\n- Status: proposed\n\n## First suite\n\n- Evidence: x\n"


class FirstSuiteMeasureTest(MeasureCase):
    """§8: each row says whether init proposed a first suite (the ticket it
    wrote into the draft), or whether the pinned commit carries one and init
    measured a baseline, which may be that suite's (merged); nothing else."""

    def init_writing(self, tickets: dict[str, str], baseline: str = ""):
        def init():
            self.draft(baseline=baseline, provenance=f"no baseline: {NO_BASELINE_REASON}" if not baseline else "")
            d = self.state / ".lights-out/tickets"
            d.mkdir(parents=True, exist_ok=True)
            for name, text in tickets.items():
                (d / name).write_text(text)
            return ans(0, (NO_BASELINE_LINE if not baseline else "GO: init — python") + "\n")

        return init

    def commit_ticket(self, name: str = "0003.md") -> None:
        (self.repo / ".lights-out/tickets").mkdir(parents=True)
        (self.repo / ".lights-out/tickets" / name).write_text(FIRST_SUITE_TICKET)
        self.git("add", "-A")
        self.git("commit", "-q", "--no-verify", "-m", "the contract, with a first suite")

    def test_a_proposal_init_wrote_is_proposed_with_its_ticket(self) -> None:
        row, _ = self.measure(init=self.init_writing({"0001.md": FIRST_SUITE_TICKET}))
        self.assertEqual(row["init"]["result"], "no-baseline")
        self.assertEqual(row["first_suite"], {"status": "proposed", "ticket": ".lights-out/tickets/0001.md"})
        self.assertEqual(rr.row_flaw(row, ENTRIES[0]), "")

    def test_a_ticket_without_the_section_is_no_proposal(self) -> None:
        row, _ = self.measure(init=self.init_writing({"0001.md": "# 0001 — another\n\n## Perimeter\n\n- `x`\n"}))
        self.assertIsNone(row["first_suite"])

    def test_no_proposal_is_none(self) -> None:
        row, _ = self.measure()
        self.assertIsNone(row["first_suite"])
        self.assertEqual(rr.row_flaw(row, ENTRIES[0]), "")

    def test_a_committed_first_suite_with_a_measured_baseline_is_merged(self) -> None:
        self.commit_ticket()
        row, _ = self.measure()
        self.assertEqual(row["init"]["result"], "passed")
        self.assertEqual(row["first_suite"], {"status": "merged", "ticket": ".lights-out/tickets/0003.md"})
        self.assertEqual(rr.row_flaw(row, ENTRIES[0]), "")

    def test_a_committed_first_suite_still_without_a_baseline_is_proposed(self) -> None:
        self.commit_ticket()
        row, _ = self.measure(init=self.init_writing({}))
        self.assertEqual(row["first_suite"], {"status": "proposed", "ticket": ".lights-out/tickets/0003.md"})


def first_row(entry: dict, status: str, ticket: str = ".lights-out/tickets/0001.md", **over) -> dict:
    if status == "proposed":
        over.setdefault("init", {"result": "no-baseline", "line": f"no mutation baseline: {NO_BASELINE_REASON}"})
    return good(entry, first_suite={"status": status, "ticket": ticket}, **over)


class FirstSuiteBoardTest(BoardCase):
    """§8: a column of its own, never mixed with the repository's own
    baseline: a merged first suite is not an init that passed. Rows measured
    before ADR 0154 have no first_suite and are still rows."""

    def test_the_column_shows_proposed_and_merged_with_the_ticket(self) -> None:
        self.put([first_row(ENTRIES[0], "proposed"), first_row(ENTRIES[1], "merged", ".lights-out/tickets/0004.md")]
                 + [good(e) for e in ENTRIES[2:]])
        rc, line = self.board()
        self.assertEqual(rc, 0, line)
        md = (self.out / "real-repos.md").read_text()
        self.assertIn("| Repository | Stack | Init | After init | First suite | Port drafted | Minutes |", md)
        table = [ln for ln in md.splitlines() if ln.startswith("| [")]
        self.assertEqual(table[0].split(" | ")[4], "proposed: .lights-out/tickets/0001.md")
        self.assertEqual(table[1].split(" | ")[4], "merged: .lights-out/tickets/0004.md")
        self.assertEqual(table[2].split(" | ")[4], "")
        self.assertIn("**First suite:**", md)

    def test_a_merged_first_suite_is_not_an_init_that_passed(self) -> None:
        self.put([first_row(ENTRIES[0], "merged"), first_row(ENTRIES[1], "proposed")] + [good(e) for e in ENTRIES[2:]])
        rc, line = self.board()
        self.assertEqual((rc, line), (0, "GO: real-repos — 8/8 measured, control rolled back, 8 rolled back, 6 inits passed"))
        md = (self.out / "real-repos.md").read_text()
        self.assertIn("8 of 8 reached the automatic rollback of a bad canary; 6 of them after an init that passed.", md)

    def test_a_row_from_before_the_column_is_still_a_row_and_shows_an_empty_cell(self) -> None:
        rows = [good(e) for e in ENTRIES]
        self.assertNotIn("first_suite", rows[0])
        self.put(rows)
        rc, line = self.board()
        self.assertEqual((rc, line), (0, "GO: real-repos — 8/8 measured, control rolled back, 8 rolled back, 8 inits passed"))

    def test_a_malformed_first_suite_is_refused(self) -> None:
        bad = {
            "not an object": "proposed",
            "an unknown status": {"status": "opened", "ticket": ".lights-out/tickets/0001.md"},
            "a ticket outside the tickets directory": {"status": "proposed", "ticket": "../0001.md"},
            "a ticket id that is not four digits": {"status": "proposed", "ticket": ".lights-out/tickets/1.md"},
            "an extra key": {"status": "proposed", "ticket": ".lights-out/tickets/0001.md", "pr": 1},
            "merged without an init that passed": {"status": "merged", "ticket": ".lights-out/tickets/0001.md"},
        }
        for label, value in bad.items():
            with self.subTest(label):
                init = {"result": "no-baseline", "line": "no mutation baseline: x"}
                self.assertNotEqual(rr.row_flaw(good(ENTRIES[0], first_suite=value, init=init), ENTRIES[0]), "")


# --- the committed board --------------------------------------------------


class CommittedBoardTest(unittest.TestCase):
    def test_the_committed_page_is_the_render_of_the_committed_json(self) -> None:
        js, md = SCOREBOARD / "real-repos.json", SCOREBOARD / "real-repos.md"
        if not js.exists() and not md.exists():
            self.skipTest("no committed board yet: it comes from the first real run (ADR 0142 §11)")
        self.assertTrue(js.is_file(), "real-repos.md is committed without its real-repos.json")
        self.assertTrue(md.is_file(), "real-repos.json is committed without its real-repos.md")
        board = json.loads(js.read_text(encoding="utf-8"))
        self.assertEqual(md.read_bytes(), rr.render(board).encode("utf-8"))
        self.assertEqual(board["schema"], "lights-out/real-repos/1")
        by_name = {e["repository"]: e for e in ENTRIES}
        self.assertEqual([r["repository"] for r in board["rows"]], list(by_name))
        for row in board["rows"]:
            self.assertEqual(rr.row_flaw(row, by_name[row["repository"]]), "", row["repository"])
        self.assertEqual(rr.row_flaw(board["control"], CONTROL_ENTRY), "")
        self.assertEqual((board["control"]["outcome"], board["control"]["init"]["result"]), ("rolled-back", "passed"))


# --- the workflow ---------------------------------------------------------


class WorkflowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.doc = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
        cls.jobs = cls.doc["jobs"]
        cls.on = cls.doc["on"] if "on" in cls.doc else cls.doc[True]

    def steps(self):
        for name, job in self.jobs.items():
            for step in job.get("steps") or []:
                yield name, step

    def test_every_job_runs_on_the_literal_github_runner(self) -> None:
        self.assertTrue(self.jobs)
        for name, job in self.jobs.items():
            self.assertEqual(job.get("runs-on"), "ubuntu-latest", name)

    def test_never_triggered_by_a_pull_request(self) -> None:
        self.assertFalse({"pull_request", "pull_request_target"} & set(self.on))
        self.assertIn("workflow_dispatch", self.on)

    def test_permissions_are_contents_read_and_no_job_widens_them(self) -> None:
        self.assertEqual(self.doc["permissions"], {"contents": "read"})
        for name, job in self.jobs.items():
            self.assertEqual(job.get("permissions", {"contents": "read"}), {"contents": "read"}, name)

    def test_every_checkout_drops_its_credentials(self) -> None:
        checkouts = [s for _, s in self.steps() if str(s.get("uses", "")).startswith("actions/checkout@")]
        self.assertTrue(checkouts)
        for step in checkouts:
            self.assertIs(step.get("with", {}).get("persist-credentials"), False)

    def test_no_secret_or_token_in_any_job(self) -> None:
        blob = json.dumps(self.jobs)
        for needle in ("secrets.", "GITHUB_TOKEN", "GH_TOKEN"):
            self.assertNotIn(needle, blob)
        self.assertNotIn("github.token", blob.lower())

    def test_actions_are_pinned_to_full_shas(self) -> None:
        uses = [str(s["uses"]) for _, s in self.steps() if "uses" in s]
        self.assertTrue(uses)
        for ref in uses:
            self.assertRegex(ref, r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}( |$)", ref)

    def test_fail_fast_is_off_on_the_matrix(self) -> None:
        matrixed = [j for j in self.jobs.values() if "strategy" in j]
        self.assertTrue(matrixed)
        for job in matrixed:
            self.assertIs(job["strategy"].get("fail-fast"), False)

    def test_weekly_cron_and_push_ignores_main(self) -> None:
        self.assertEqual(self.on["schedule"], [{"cron": "37 4 * * 1"}])
        self.assertEqual(self.on["push"].get("branches-ignore"), ["main"])
        self.assertNotIn("branches", self.on["push"])

    def test_no_expression_interpolated_into_a_run(self) -> None:
        runs = [str(s["run"]) for _, s in self.steps() if "run" in s]
        self.assertTrue(runs)
        for run in runs:
            self.assertNotIn("${{", run)


# --- init's containers, after it runs out of time (§9) --------------------


class RemoveContainersTest(unittest.TestCase):
    """A fake podman: `rm` fails as it does on a container that is already
    stopping (real-repos run 48495690933, podinfo), and the container is
    gone `LINGER` listings later."""

    PODMAN = """#!/bin/sh
d=$(dirname "$0")
case "$1" in
  ps) n=$(($(cat "$d/n") + 1)); echo "$n" > "$d/n"; [ "$n" -gt "$LINGER" ] || echo f2256158da06 ;;
  rm) exit 125 ;;
esac
"""

    def remove(self, linger: int, tries: int) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "n").write_text("0", encoding="utf-8")
            fake = Path(tmp, "podman")
            fake.write_text(self.PODMAN, encoding="utf-8")
            fake.chmod(0o755)
            env = {"PATH": f"{tmp}:{os.environ['PATH']}", "LINGER": str(linger)}
            with mock.patch.dict(os.environ, env), mock.patch.object(rr.time, "sleep"):
                rr.Host(Path(tmp, "run.log")).remove_containers(tries)

    def test_a_container_already_stopping_is_waited_for(self) -> None:
        self.remove(linger=2, tries=5)

    def test_one_that_never_goes_is_infrastructure_and_gives_no_row(self) -> None:
        with self.assertRaises(rr.Unmeasured):
            self.remove(linger=99, tries=3)


# --- the command line -----------------------------------------------------


class CommandLineTest(unittest.TestCase):
    def test_measure_refuses_outside_a_github_runner(self) -> None:
        env = {k: v for k, v in os.environ.items() if k != "GITHUB_ACTIONS"}
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("control", ENTRIES[0]["repository"]):
                with self.subTest(name):
                    proc = subprocess.run(
                        [sys.executable, str(DRIVER), "measure", name, "--work", f"{tmp}/w", "--out", f"{tmp}/o"],
                        env=env,
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(proc.returncode, 1)
                    self.assertEqual(len(proc.stdout.splitlines()), 1, proc.stdout)
                    self.assertTrue(proc.stdout.startswith("NO-GO: "))
                    self.assertFalse(Path(tmp, "w").exists())


if __name__ == "__main__":
    unittest.main()
