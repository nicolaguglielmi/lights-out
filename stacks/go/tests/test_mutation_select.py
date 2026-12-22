"""The Go stack's mutation runner selects, per mutant, the test packages that
link it (docs/adr/0148). Run for real on modules made here, through
`sh stacks/go/runners/mutation.sh . "<go test command>"`. Written from the
ADR, not from mutate.go.

The clauses these tests check, by ADR section:

- §1: selection applies to `go test` + flags starting with `-` + `./...` as
  the last token (`-tags=x` qualifies, `-tags x` does not). MUTATION_SELECT
  is unset, `on` or `off`; any other value is refused before anything runs,
  with nothing on stdout. If selection is off, the command does not match,
  or `go list` refuses the flags, every mutant runs the whole command, as
  before, and one stderr line says which case applied.
- §2: the clean run always has `-count=1` appended to GOFLAGS, so a warm
  test cache cannot shrink the timeout. Selection takes each package's
  clean time from its `ok <pkg> <t>s` line; a test package without one
  (`-json` in the command) turns selection off.
- §3: a test package links P when P is in the deps of its test binary; a
  mutated file belongs to the `./...` package whose directory holds it, and
  `go list` is given the command's flags (`-tags=x`).
- §4: a mutant in no package (a nested module, an ignored directory) runs
  nothing and survives; one no test package links is only compiled (a build
  failure excludes it, otherwise it survives and no test runs); otherwise
  its own package runs first, `-failfast -timeout=<10 x max(1 s, its clean
  time)>`, then, if that passes, the other test packages that link it, in
  one `go test`. A failure, a `-timeout` panic included, means killed.
- §5: every command runs in its own process group; when its main process
  exits the runner kills what is left of the group, after every run.
- §6: stderr accounts for the mutants that ran nothing, were only
  compiled, ran their own package only, and ran their own package and the
  others, plus the number of package timeouts and the slowest mutant with
  its time. Stdout stays one JSON line.
- "The score": selection never forges a kill; the score and the survivors
  are the whole command's.
- "Tests, from the spec": the ten bullets, one test (or a few) each.

The ADR leaves the accounting's wording open, so the tests read it
tolerantly: a count is the number next to the ADR's own words ("nothing",
"compiled", "own ... other", "package timeout"), the slowest mutant is the
line with "slowest" and a time in seconds, and the line that says the whole
command runs is found by "every mutant runs the whole". Everything else is
asserted on stdout, on the SURVIVOR lines, on the `mutant(s) excluded` line
(as in test_mutation_runner.py), on a log the tests append to, on
wall-clock time and on the process table.

Needs `go` on PATH: ci.yml's go-runner job runs this on a hosted runner.
One private GOCACHE and runner prefix serve the whole file, warmed once, so
that the timing tests do not pay for compiling the standard library cold.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

RUNNER = Path(__file__).resolve().parents[1] / "runners" / "mutation.sh"

GO_MOD = "module example.com/m\n\ngo 1.21\n"

# What the runner reads from the environment, plus what could change `go`.
CLEARED = (
    "MUTATION_LINES",
    "MUTATION_SAMPLE",
    "MUTATION_SEED",
    "MUTATION_SHARDS",
    "MUTATION_SELECT",
    "GOFLAGS",
    "GOWORK",
    "GO_RUNS_LOG",
    "NAP_MS",
    "KID_SLEEP",
)

# The line that says the whole command runs (ADR §1: "every mutant runs the
# whole command"); the wording after "whole" is not the ADR's.
WHOLE = re.compile(r"every mutant runs the whole", re.IGNORECASE)

_TMP: tempfile.TemporaryDirectory[str] | None = None
_CACHE = _PREFIX = _GOPATH = Path()


# --- the module-wide set-up: one private build cache, one runner binary ---


def setUpModule() -> None:
    global _TMP, _CACHE, _PREFIX, _GOPATH
    if shutil.which("go") is None:
        raise AssertionError("go is not on PATH; this suite runs in ci.yml's go-runner job")
    _TMP = tempfile.TemporaryDirectory(prefix="go-select-", ignore_cleanup_errors=True)
    root = Path(_TMP.name)
    _CACHE, _PREFIX, _GOPATH = root / "gocache", root / "bin", root / "gopath"
    # Compile what the fixtures import and build the runner once, so the
    # timing tests below measure tests and not a cold toolchain.
    warm = write_repo(
        root / "warm",
        {
            "go.mod": "module example.com/warm\n\ngo 1.21\n",
            "warm/warm.go": "package warm\n\nfunc Add(a, b int) int { return a + b }\n",
            "warm/warm_test.go": (
                "package warm\n\n"
                'import (\n    "os"\n    "os/exec"\n    "strconv"\n    "syscall"\n    "testing"\n    "time"\n)\n\n'
                "func TestWarm(t *testing.T) {\n"
                "    _, _, _, _, _ = os.Args, exec.Command, strconv.Itoa, syscall.Getpid, time.Now\n"
                '    if Add(1, 2) != 3 {\n        t.Fatal("add")\n    }\n}\n'
            ),
        },
    )
    proc = subprocess.run(
        ["sh", str(RUNNER), ".", "go test ./..."],
        cwd=warm,
        env=runner_env(),
        capture_output=True,
        text=True,
        check=False,
        timeout=900,
    )
    if proc.returncode != 0:
        raise AssertionError("the runner failed on the warm-up module:\n" + proc.stderr[-3000:])


def tearDownModule() -> None:
    if _TMP is not None:
        _TMP.cleanup()


def runner_env(**extra: str | None) -> dict[str, str]:
    """The environment of a run: GOFLAGS unset, a private GOCACHE, the local
    toolchain, one shard unless a test says otherwise. A value of None
    removes the variable."""
    env = {k: v for k, v in os.environ.items() if k not in CLEARED}
    env.update(
        LIGHTS_OUT_RUNNERS_PREFIX=str(_PREFIX),
        GOCACHE=str(_CACHE),
        GOPATH=str(_GOPATH),
        GOTOOLCHAIN="local",
        GOENV="off",
        MUTATION_SHARDS="1",
    )
    for key, value in extra.items():
        if value is None:
            env.pop(key, None)
        else:
            env[key] = value
    return env


# --- helpers -------------------------------------------------------------


def must(condition: object, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def write_repo(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return root


def manifest(root: Path) -> dict[str, str]:
    """Every file by relative path with its sha256, every directory as `dir`."""
    out: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        out[rel] = "dir" if path.is_dir() else hashlib.sha256(path.read_bytes()).hexdigest()
    return out


def expected_manifest(files: dict[str, str]) -> dict[str, str]:
    """What `manifest` returns for a tree holding exactly `files`."""
    out: dict[str, str] = {}
    for rel, text in files.items():
        out[rel] = hashlib.sha256(text.encode()).hexdigest()
        for parent in Path(rel).parents:
            if str(parent) != ".":
                out[parent.as_posix()] = "dir"
    return dict(sorted(out.items()))


def line_of(source: str, needle: str) -> int:
    """The 1-based line of the one line of `source` that holds `needle`."""
    hits = [n for n, line in enumerate(source.splitlines(), 1) if needle in line]
    must(len(hits) == 1, f"{needle!r} is on {len(hits)} lines of the fixture")
    return hits[0]


def scope_of(path: str, source: str, needle: str) -> str:
    """A MUTATION_LINES value: the one line of `source` that holds `needle`."""
    n = line_of(source, needle)
    return f"{path}={n}-{n}"


def accounting(stderr: str) -> dict[str, int]:
    """The ADR §6 counts, read by the ADR's own words, whatever the layout."""
    counts: dict[str, int] = {}
    for line in stderr.splitlines():
        if line.startswith("SURVIVOR ") or re.search(r"slowest", line, re.IGNORECASE):
            continue
        line = re.sub(r"(?i)(?:docs/)?adr[/ ]*\d+", " ", line)  # "docs/adr/0148", "ADR 0148"
        for clause in re.split(r"[,;]", line):
            low = clause.lower()
            if re.search(r"\bnothing\b", low):
                key, anchor = "nothing", "nothing"
            elif "compiled" in low:
                key, anchor = "compiled", "compiled"
            elif "timeout" in low and "package" in low:
                key, anchor = "timeouts", "timeout"
            elif re.search(r"\bown\b", low) and "other" in low:
                key, anchor = "own_and_others", "own"
            elif re.search(r"\bown\b", low):
                key, anchor = "own_only", "own"
            else:
                continue
            at = low.index(anchor)
            before = re.findall(r"\d+", clause[:at])
            after = re.findall(r"\d+", clause[at:])
            if before:
                counts[key] = int(before[-1])
            elif after:
                counts[key] = int(after[0])
    return counts


ACCOUNTING_KEYS = ("nothing", "compiled", "own_only", "own_and_others", "timeouts")


def slowest(stderr: str) -> tuple[str, float] | None:
    """The slowest-mutant line and the time on it, in seconds."""
    for line in stderr.splitlines():
        if not line.startswith("SURVIVOR ") and re.search(r"slowest", line, re.IGNORECASE):
            times = re.findall(r"(\d+(?:\.\d+)?)\s*s\b", line)
            if times:
                return line, float(times[-1])
    return None


class Run:
    def __init__(self, proc: subprocess.CompletedProcess[str], seconds: float):
        self.rc = proc.returncode
        self.stdout = proc.stdout
        self.stderr = proc.stderr
        self.seconds = seconds
        out = [ln for ln in proc.stdout.splitlines() if ln.strip()]
        self.data = json.loads(out[-1]) if proc.returncode == 0 and out else None
        err = proc.stderr.splitlines()
        self.survivors = [ln for ln in err if ln.startswith("SURVIVOR ")]
        m = re.search(r"(\d+) mutant\(s\) excluded", proc.stderr)
        self.excluded = int(m.group(1)) if m else 0
        self.whole_lines = [ln for ln in err if not ln.startswith("SURVIVOR ") and WHOLE.search(ln)]
        self.accounting = accounting(proc.stderr)
        self.slowest = slowest(proc.stderr)

    @property
    def engaged(self) -> bool:
        """Selection ran: the §6 accounting is there and no line says the
        whole command ran for every mutant."""
        return all(k in self.accounting for k in ACCOUNTING_KEYS) and not self.whole_lines

    def survivors_in(self, path: str) -> list[str]:
        return [s for s in self.survivors if s.split()[1].startswith(path + ":")]


class GoRunnerCase(unittest.TestCase):
    """A repository made from `files`, a runner that is run on it for real,
    and, after every run, a check that the tree is as it was before."""

    files: dict[str, str] = {}

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="go-select-case-", ignore_cleanup_errors=True)
        cls.addClassCleanup(cls._tmp.cleanup)
        cls.root = Path(cls._tmp.name)
        cls.repo = write_repo(cls.root / "repo", cls.files)
        cls.prepare()

    @classmethod
    def prepare(cls) -> None:
        """The runs several tests share."""

    @classmethod
    def run_runner(
        cls, command: str = "go test ./...", repo: Path | None = None, timeout: int = 600, **env: str | None
    ) -> Run:
        repo = repo or cls.repo
        before = manifest(repo)
        started = time.monotonic()
        proc = subprocess.run(
            ["sh", str(RUNNER), ".", command],
            cwd=repo,
            env=runner_env(**env),
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
        )
        run = Run(proc, time.monotonic() - started)
        must(manifest(repo) == before, f"the runner changed the tree of {repo} (`{command}`, {env})")
        return run

    def count(self, r: Run, key: str) -> int:
        """One of the ADR §6 counts; a failure, not a KeyError, when stderr has none."""
        self.assertIn(key, r.accounting, r.stderr[-2000:])
        return r.accounting[key]

    @classmethod
    def ok(cls, command: str = "go test ./...", repo: Path | None = None, **env: str | None) -> Run:
        r = cls.run_runner(command, repo, **env)
        must(r.rc == 0, f"`{command}` {env} exited {r.rc}:\n{r.stderr[-3000:]}")
        must(r.data is not None, f"no JSON line on stdout: {r.stdout!r}")
        must(len(r.stdout.splitlines()) == 1, f"stdout is not one line: {r.stdout!r}")
        return r


# --- the module most tests run on ----------------------------------------

# A test appends its name to the file GO_RUNS_LOG names, when set: the
# lines of that file say which tests ran, and how many times.
LOG_RUN = """
func logRun(name string) {
    path := os.Getenv("GO_RUNS_LOG")
    if path == "" {
        return
    }
    f, err := os.OpenFile(path, os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0o644)
    if err != nil {
        return
    }
    defer f.Close()
    f.WriteString(name + "\\n")
}
"""


def go_test_file(pkg: str, body: str, *imports: str) -> str:
    names = "\n".join(f'    "{i}"' for i in ("os", "testing", *imports))
    return f"package {pkg}\n\nimport (\n{names}\n)\n{LOG_RUN}\n{body}"


def ran(log: Path, name: str) -> int:
    """How many times the test `name` logged itself."""
    return log.read_text().splitlines().count(name) if log.exists() else 0


# Add and Max are tested by calc; Same by nobody in calc, but app's test
# calls it.
CALC = """package calc

func Add(a, b int) int { return a + b }

func Max(a, b int) int {
    if a > b {
        return a
    }
    return b
}

func Same(a, b int) bool { return a == b }
"""

# Two tests: TestMax is skipped under -short, and a `-run TestAdd` leaves it
# out.
CALC_TESTS = """func TestAdd(t *testing.T) {
    logRun("calc.TestAdd")
    if Add(2, 3) != 5 {
        t.Fatal("add")
    }
}

func TestMax(t *testing.T) {
    logRun("calc.TestMax")
    if testing.Short() {
        t.Skip("-short")
    }
    if Max(3, 2) != 3 || Max(2, 3) != 3 {
        t.Fatal("max")
    }
}
"""

# lib has no test of its own: only app's test reaches it.
LIB = """package lib

func Double(x int) int { return x * 2 }
"""

# app's test links calc and lib.
APP = """package app

import (
    "example.com/m/calc"
    "example.com/m/lib"
)

func Run(x int) int { return lib.Double(x) + 1 }

func Check(a, b int) bool { return calc.Same(a, b) }
"""

APP_TESTS = """func TestRun(t *testing.T) {
    logRun("app.TestRun")
    if Run(3) != 7 {
        t.Fatal("run")
    }
    if !Check(2, 2) || Check(2, 3) {
        t.Fatal("check")
    }
}
"""

# No test file, and nothing imports it: no test binary links it. Join's
# `+` becomes `-`, which does not compile on strings.
ORPHAN = """package orphan

func Mul(a, b int) int { return a * b }

func Join(a, b string) string { return a + b }
"""

# The module's tests; each logs once per run of its package.
TESTS_IN_MAIN = 3

# A directory `./...` skips because of its name, and a nested module: in no
# package of the run.
IGNORED = "package ignored\n\nfunc Mul(a, b int) int { return a * b }\n"
NESTED = "package x\n\nfunc Mul(a, b int) int { return a * b }\n"

MAIN = {
    "go.mod": GO_MOD,
    "calc/calc.go": CALC,
    "calc/calc_test.go": go_test_file("calc", CALC_TESTS),
    "lib/lib.go": LIB,
    "app/app.go": APP,
    "app/app_test.go": go_test_file("app", APP_TESTS),
    "orphan/orphan.go": ORPHAN,
    "_ignored/i.go": IGNORED,
    "nested/go.mod": "module example.com/nested\n\ngo 1.21\n",
    "nested/x/x.go": NESTED,
}


class SelectionTest(GoRunnerCase):
    """§3, §4, §6 and the score, on one module with a package that has its
    own tests (calc), one that has none and app's test links (lib), one no
    test binary links (orphan), a nested module and an ignored directory."""

    files = MAIN

    @classmethod
    def prepare(cls) -> None:
        cls.off = cls.ok(MUTATION_SELECT="off")
        cls.variants = {
            "unset, 1 shard": cls.ok(),
            "on, 1 shard": cls.ok(MUTATION_SELECT="on"),
            "unset, 3 shards": cls.ok(MUTATION_SHARDS="3"),
            "on, 3 shards": cls.ok(MUTATION_SELECT="on", MUTATION_SHARDS="3"),
        }

    def test_the_reference_run_has_kills_survivors_and_a_mutant_that_does_not_compile(self) -> None:
        # What the runs below are compared with has something to lose.
        self.assertGreater(self.off.data["killed"], 0)
        self.assertGreater(self.off.data["survived"], 0)
        self.assertGreaterEqual(self.off.excluded, 1)
        self.assertEqual(len(self.off.whole_lines), 1, self.off.stderr[-2000:])

    def test_score_and_survivors_are_the_same_with_selection_on_or_unset_with_1_and_3_shards(self) -> None:
        for label, r in self.variants.items():
            with self.subTest(label):
                self.assertEqual(r.stdout, self.off.stdout)
                self.assertEqual(sorted(r.survivors), sorted(self.off.survivors))
                self.assertEqual(r.excluded, self.off.excluded)

    def test_selection_is_what_ran_in_those_runs(self) -> None:
        for label, r in self.variants.items():
            with self.subTest(label):
                self.assertEqual(r.whole_lines, [], r.stderr[-2000:])
                self.assertTrue(r.engaged, r.stderr[-2000:])

    def test_the_accounting_is_the_same_in_every_shard_count(self) -> None:
        self.assertEqual(self.variants["unset, 3 shards"].accounting, self.variants["unset, 1 shard"].accounting)

    def test_a_function_in_a_package_no_test_binary_links_survives_having_run_nothing(self) -> None:
        scope = scope_of("orphan/orphan.go", ORPHAN, "return a * b")
        logs = {label: self.root / f"orphan-{label}.log" for label in ("on", "off")}
        on = self.ok(MUTATION_LINES=scope, GO_RUNS_LOG=str(logs["on"]))
        off = self.ok(MUTATION_LINES=scope, MUTATION_SELECT="off", GO_RUNS_LOG=str(logs["off"]))
        self.assertEqual(on.stdout, off.stdout)
        self.assertEqual((on.data["total"], on.data["survived"]), (1, 1))
        self.assertEqual(len(on.survivors_in("orphan/orphan.go")), 1, on.survivors)
        # Under off the mutant runs the whole command, every test once;
        # under selection it ran no test: the clean run's lines are all
        # the log holds.
        lines_on = len(logs["on"].read_text().splitlines())
        lines_off = len(logs["off"].read_text().splitlines())
        self.assertEqual(lines_on, TESTS_IN_MAIN, "only the clean run runs tests")
        self.assertEqual(lines_off, 2 * TESTS_IN_MAIN)
        # The accounting: only compiled, nothing else.
        self.assertEqual(
            {k: self.count(on, k) for k in ACCOUNTING_KEYS},
            {"nothing": 0, "compiled": 1, "own_only": 0, "own_and_others": 0, "timeouts": 0},
            on.stderr[-2000:],
        )

    def test_a_mutant_in_such_a_package_that_does_not_compile_is_excluded_as_with_off(self) -> None:
        join = line_of(ORPHAN, "return a + b")
        scope = "orphan/orphan.go=1-50"  # Mul compiles, Join's does not
        on = self.ok(MUTATION_LINES=scope)
        off = self.ok(MUTATION_LINES=scope, MUTATION_SELECT="off")
        self.assertEqual(off.excluded, 1, off.stderr[-2000:])
        self.assertEqual(on.excluded, off.excluded)
        self.assertEqual(on.stdout, off.stdout)
        self.assertEqual(sorted(on.survivors), sorted(off.survivors))
        self.assertEqual(len(on.survivors_in("orphan/orphan.go")), 1, on.survivors)
        self.assertNotIn(f"SURVIVOR orphan/orphan.go:{join}", " ".join(on.survivors))
        self.assertGreaterEqual(self.count(on, "compiled"), 1)

    def test_a_package_tested_only_through_another_package_s_tests_has_its_mutants_killed(self) -> None:
        scope = "lib/lib.go=1-9"
        on = self.ok(MUTATION_LINES=scope)
        off = self.ok(MUTATION_LINES=scope, MUTATION_SELECT="off")
        self.assertGreaterEqual(on.data["total"], 1)
        self.assertEqual(on.data["killed"], on.data["total"], on.stderr[-2000:])
        self.assertEqual(on.survivors, [])
        self.assertEqual(on.stdout, off.stdout)
        self.assertTrue(on.engaged, on.stderr[-2000:])

    def test_a_mutant_runs_its_own_package_and_stops_there_when_that_kills_it(self) -> None:
        scope = scope_of("calc/calc.go", CALC, "return a + b")
        logs = {label: self.root / f"own-{label}.log" for label in ("on", "off")}
        on = self.ok(MUTATION_LINES=scope, GO_RUNS_LOG=str(logs["on"]))
        off = self.ok(MUTATION_LINES=scope, MUTATION_SELECT="off", GO_RUNS_LOG=str(logs["off"]))
        self.assertEqual((on.data["total"], on.data["killed"]), (1, 1))
        self.assertEqual(on.stdout, off.stdout)
        # calc's TestAdd ran for the clean run and for the mutant; app's
        # test, which links calc too, ran for the clean run only. The whole
        # command runs it for the mutant as well.
        self.assertEqual(ran(logs["on"], "calc.TestAdd"), 2)
        self.assertEqual(ran(logs["on"], "app.TestRun"), 1)
        self.assertEqual(ran(logs["off"], "app.TestRun"), 2)
        self.assertEqual(
            tuple(self.count(on, k) for k in ("own_only", "own_and_others", "nothing")), (1, 0, 0)
        )

    def test_a_mutant_that_survives_its_own_package_is_killed_by_the_package_that_links_it(self) -> None:
        # calc has no test for Same; app's test calls it.
        scope = scope_of("calc/calc.go", CALC, "return a == b")
        logs = {label: self.root / f"others-{label}.log" for label in ("on", "off")}
        on = self.ok(MUTATION_LINES=scope, GO_RUNS_LOG=str(logs["on"]))
        off = self.ok(MUTATION_LINES=scope, MUTATION_SELECT="off", GO_RUNS_LOG=str(logs["off"]))
        self.assertEqual((on.data["total"], on.data["killed"], on.data["survived"]), (1, 1, 0), on.stderr[-2000:])
        self.assertEqual(on.stdout, off.stdout)
        # calc's tests passed (they ran for the clean run and for the mutant),
        # then app's test ran for the mutant and failed.
        self.assertEqual(ran(logs["on"], "calc.TestAdd"), 2)
        self.assertEqual(ran(logs["on"], "app.TestRun"), 2)
        self.assertEqual(
            tuple(self.count(on, k) for k in ("own_only", "own_and_others", "nothing")), (0, 1, 0)
        )

    def test_a_mixed_scope_gives_the_whole_command_s_answer(self) -> None:
        scope = "app/app.go=1-20 calc/calc.go=1-20 lib/lib.go=1-9"
        on = self.ok(MUTATION_LINES=scope, MUTATION_SHARDS="3")
        off = self.ok(MUTATION_LINES=scope, MUTATION_SELECT="off", MUTATION_SHARDS="3")
        self.assertEqual(on.stdout, off.stdout)
        self.assertEqual(sorted(on.survivors), sorted(off.survivors))
        self.assertTrue(on.survivors_in("calc/calc.go"), "Max's `>=` is equivalent here and must survive")
        self.assertEqual(on.survivors_in("lib/lib.go") + on.survivors_in("app/app.go"), [])

    def test_a_mutant_in_a_nested_module_or_an_ignored_directory_runs_nothing_and_survives(self) -> None:
        scope = "nested/x/x.go=1-9 _ignored/i.go=1-9"
        on = self.ok(MUTATION_LINES=scope)
        off = self.ok(MUTATION_LINES=scope, MUTATION_SELECT="off")
        self.assertEqual(on.stdout, off.stdout)
        self.assertEqual(sorted(on.survivors), sorted(off.survivors))
        self.assertEqual(len(on.survivors_in("nested/x/x.go")), 1, on.survivors)
        self.assertEqual(len(on.survivors_in("_ignored/i.go")), 1, on.survivors)
        self.assertEqual(self.count(on, "nothing"), 2, on.stderr[-2000:])
        self.assertEqual(self.count(on, "compiled"), 0)

    def test_stdout_is_one_json_line_and_stderr_names_the_slowest_mutant(self) -> None:
        for label, r in self.variants.items():
            with self.subTest(label):
                self.assertEqual(len(r.stdout.splitlines()), 1)
                self.assertEqual(sorted(r.data), ["killed", "score", "survived", "total"])
                self.assertIsNotNone(r.slowest, r.stderr[-2000:])

    def test_the_tree_is_left_as_it_was(self) -> None:
        # Whole scope, 3 shards, every kind of mutant: killed, survived,
        # excluded, nothing run.
        self.ok(MUTATION_SHARDS="3")
        self.assertEqual(manifest(self.repo), expected_manifest(MAIN))


# --- §1: the shapes of command that do not select, and the refusal --------


class FallbackTest(GoRunnerCase):
    """§1 and §2: the command does not match, or `go list` refuses its flags,
    or its output has no `ok` lines: every mutant runs the whole command, one
    stderr line says so, and the score is the whole command's."""

    files = MAIN
    # Add, Max and Same of calc; lib, which only app's test kills.
    scope = "calc/calc.go=1-20 lib/lib.go=1-9"

    @classmethod
    def prepare(cls) -> None:
        cls.base = cls.ok(MUTATION_LINES=cls.scope, MUTATION_SELECT="off", MUTATION_SHARDS="4")

    def check_whole(self, command: str) -> Run:
        env = {"MUTATION_LINES": self.scope, "MUTATION_SHARDS": "4"}
        r = self.ok(command, **env)
        off = self.ok(command, MUTATION_SELECT="off", **env)
        self.assertEqual(len(r.whole_lines), 1, r.stderr[-2000:])
        self.assertTrue(off.whole_lines, off.stderr[-2000:])
        self.assertEqual(r.stdout, off.stdout)
        self.assertEqual(sorted(r.survivors), sorted(off.survivors))
        self.assertEqual(r.excluded, off.excluded)
        return r

    def test_the_default_command_selects(self) -> None:
        r = self.ok(MUTATION_LINES=self.scope, MUTATION_SHARDS="4")
        self.assertTrue(r.engaged, r.stderr[-2000:])
        self.assertEqual(r.stdout, self.base.stdout)

    def test_short_is_a_flag_go_list_refuses(self) -> None:
        r = self.check_whole("go test -short ./...")
        # -short skips TestMax: its mutants survive, which only the whole
        # command with -short can say.
        self.assertLess(r.data["killed"], self.base.data["killed"])

    def test_a_run_pattern_in_a_separate_token_does_not_match(self) -> None:
        r = self.check_whole("go test -run TestAdd ./...")
        self.assertLess(r.data["killed"], self.base.data["killed"])
        self.assertTrue(r.survivors_in("lib/lib.go"), "app's test is not in the run")

    def test_a_run_pattern_as_one_token_is_a_flag_go_list_refuses(self) -> None:
        r = self.check_whole("go test -run=TestAdd ./...")
        self.assertLess(r.data["killed"], self.base.data["killed"])

    def test_a_flag_with_its_value_in_a_separate_token_does_not_match(self) -> None:
        r = self.check_whole("go test -tags x ./...")
        self.assertEqual(r.stdout, self.base.stdout)  # the tag changes nothing here

    def test_a_package_pattern_other_than_dot_dot_dot_does_not_match(self) -> None:
        r = self.check_whole("go test ./calc/...")
        # app's test is not in the command: lib's mutant survives.
        self.assertTrue(r.survivors_in("lib/lib.go"), r.survivors)
        self.assertGreater(r.data["survived"], self.base.data["survived"])

    def test_json_output_has_no_ok_lines_to_take_the_clean_times_from(self) -> None:
        r = self.check_whole("go test -json ./...")
        self.assertEqual(r.stdout, self.base.stdout)

    def test_an_explicit_off_says_so_on_one_line(self) -> None:
        self.assertEqual(len(self.base.whole_lines), 1, self.base.stderr[-2000:])
        self.assertRegex(self.base.whole_lines[0], r"MUTATION_SELECT|\boff\b")


class RefusalTest(GoRunnerCase):
    """§1: a MUTATION_SELECT that is not unset, on or off is refused before
    anything runs."""

    files = {
        "go.mod": GO_MOD,
        "p/p.go": "package p\n\nfunc Add(a, b int) int { return a + b }\n",
        "p/p_test.go": (
            'package p\n\nimport "testing"\n\n'
            'func TestAdd(t *testing.T) {\n    if Add(1, 2) != 3 {\n        t.Fatal("add")\n    }\n}\n'
        ),
    }

    def test_a_select_value_that_is_not_on_or_off_is_refused_before_anything_runs(self) -> None:
        for value in ("maybe", "ON", "1", "true", "selected"):
            with self.subTest(value):
                r = self.run_runner(MUTATION_SELECT=value)
                self.assertNotEqual(r.rc, 0, r.stdout)
                self.assertEqual(r.stdout, "")
                self.assertIn("MUTATION_SELECT", r.stderr)
                self.assertNotIn("ok  \texample.com/m", r.stderr, "the suite ran")
                self.assertEqual(r.survivors, [])

    def test_on_and_off_are_accepted(self) -> None:
        for value in ("on", "off"):
            with self.subTest(value):
                r = self.ok(MUTATION_SELECT=value)
                self.assertEqual(r.data["total"], r.data["killed"] + r.data["survived"])


# --- §1 and §3: the flags reach `go list` ---------------------------------


class TagsTest(GoRunnerCase):
    """-tags=x qualifies for selection and `go list` is given it: a package
    that exists only under tag x, linked by a test that has no tag."""

    files = {
        "go.mod": GO_MOD,
        "ext/ext_x.go": "//go:build x\n\npackage ext\n\nfunc Twice(a int) int { return a * 2 }\n",
        "use/use.go": (
            'package use\n\nimport "example.com/m/ext"\n\n'
            "func Quad(a int) int { return ext.Twice(a) + ext.Twice(a) }\n"
        ),
        "use/use_test.go": (
            'package use\n\nimport "testing"\n\n'
            'func TestQuad(t *testing.T) {\n    if Quad(3) != 12 {\n        t.Fatal("quad")\n    }\n}\n'
        ),
    }
    command = "go test -tags=x ./..."

    def test_the_fixture_needs_the_tag(self) -> None:
        proc = subprocess.run(
            ["go", "test", "./..."], cwd=self.repo, env=runner_env(), capture_output=True, text=True, check=False
        )
        self.assertNotEqual(proc.returncode, 0, "the module builds without the tag: the tests below prove nothing")

    def test_the_mutants_of_a_file_built_only_under_a_tag_are_judged_as_with_off(self) -> None:
        on = self.ok(self.command)
        off = self.ok(self.command, MUTATION_SELECT="off")
        self.assertEqual(on.stdout, off.stdout)
        self.assertEqual(sorted(on.survivors), sorted(off.survivors))
        self.assertEqual(on.excluded, off.excluded)

    def test_the_test_that_links_the_tagged_package_kills_its_mutants(self) -> None:
        on = self.ok(self.command)
        self.assertGreaterEqual(on.data["total"], 2)  # ext's `*`, use's `+`
        self.assertEqual(on.data["killed"], on.data["total"], on.stderr[-2000:])
        self.assertEqual(on.survivors, [])

    def test_selection_ran_and_did_not_fall_back_to_the_whole_command(self) -> None:
        on = self.ok(self.command)
        self.assertTrue(on.engaged, on.stderr[-2000:])


# --- §4: the package's own bound ------------------------------------------


class PackageTimeoutTest(GoRunnerCase):
    """§4: `-timeout=<10 x max(1 s, the package's clean time)>`, the package's
    own and not a linking package's. slow's test sleeps 5 s and links fast;
    fast's own test takes nothing. A mutant that makes fast's test loop
    forever is killed at fast's bound, 10 x 1 s, and not at slow's, 10 x 5 s,
    which is also about what the whole-run backstop is (10 x the clean run,
    5 s and a little)."""

    files = {
        "go.mod": GO_MOD,
        "fast/fast.go": (
            "package fast\n\n"
            "func Count(n int) int {\n"
            "    i := 0\n"
            "    for i < n {\n"
            "        i = i + 1\n"
            "    }\n"
            "    return i\n"
            "}\n"
        ),
        "fast/fast_test.go": (
            'package fast\n\nimport "testing"\n\n'
            'func TestCount(t *testing.T) {\n    if Count(3) != 3 {\n        t.Fatal("count")\n    }\n}\n'
        ),
        "slow/slow.go": 'package slow\n\nimport "example.com/m/fast"\n\nfunc Run() int { return fast.Count(3) }\n',
        "slow/slow_test.go": (
            'package slow\n\nimport (\n    "testing"\n    "time"\n)\n\n'
            "func TestRun(t *testing.T) {\n"
            "    time.Sleep(5 * time.Second)\n"
            '    if Run() != 3 {\n        t.Fatal("run")\n    }\n}\n'
        ),
    }
    # `i = i - 1` never reaches n: the loop does not end.
    scope = scope_of("fast/fast.go", files["fast/fast.go"], "i = i + 1")

    @classmethod
    def prepare(cls) -> None:
        cls.hang = cls.ok(MUTATION_LINES=cls.scope)

    def test_a_mutant_that_hangs_a_fast_package_is_killed(self) -> None:
        self.assertEqual((self.hang.data["total"], self.hang.data["killed"]), (1, 1), self.hang.stderr[-2000:])
        self.assertEqual(self.hang.survivors, [])

    def test_it_is_killed_within_the_fast_package_s_bound_and_not_the_slow_package_s(self) -> None:
        # The clean run takes 5 s and the hang runs to fast's 10 s: 15 s and
        # what go list and the compiles add, warm. Slow's bound would make
        # it 5 + 50 s, the backstop's 5 + 55 s.
        self.assertGreaterEqual(self.hang.seconds, 15, "the clean run and the hang cannot be shorter")
        self.assertLess(self.hang.seconds, 35, self.hang.stderr[-2000:])

    def test_stderr_counts_the_package_timeout_and_names_the_slowest_mutant_and_its_time(self) -> None:
        self.assertTrue(self.hang.engaged, self.hang.stderr[-2000:])
        self.assertEqual(self.count(self.hang, "timeouts"), 1)
        self.assertIsNotNone(self.hang.slowest, self.hang.stderr[-2000:])
        line, seconds = self.hang.slowest
        self.assertIn("fast/fast.go", line)
        self.assertGreaterEqual(seconds, 9)
        self.assertLess(seconds, 30, line)  # not slow's 50 s, not the backstop's 55 s

    def test_the_hang_ran_in_its_own_package_and_nowhere_else(self) -> None:
        n = {k: self.count(self.hang, k) for k in ACCOUNTING_KEYS}
        self.assertEqual((n["nothing"], n["compiled"]), (0, 0))
        self.assertEqual(n["own_only"] + n["own_and_others"], 1)


# --- §2: the clean run is never served from the test cache ----------------


class WarmCacheTest(GoRunnerCase):
    """§2: `-count=1` on the clean run, selection or not. nap's test sleeps
    for NAP_MS ms (6,000: 3 s clean), and the one mutant, `/` becoming `*`,
    makes it 12 s: longer than 10 s, well under 10 x 3 s, and the test still
    passes. Run `go test ./...` first with NAP_MS unset and the test cache
    holds nap's result; a runner that times its clean run from that cache
    measures 0 s, floors the bound at 10 s and counts the mutant killed by
    timeout.

    NAP_MS is read with syscall.Getenv, which go test's cache does not
    record, so the warm-up run with no nap serves the run with one (the
    class checks that it does)."""

    NAP = (
        'package nap\n\nimport "time"\n\n'
        "func Nap(total time.Duration, parts int) { time.Sleep(total / time.Duration(parts)) }\n"
    )
    files = {
        "go.mod": GO_MOD,
        "nap/nap.go": NAP,
        "nap/nap_test.go": (
            'package nap\n\nimport (\n    "strconv"\n    "syscall"\n    "testing"\n    "time"\n)\n\n'
            "func TestNap(t *testing.T) {\n"
            "    var total time.Duration\n"
            '    if v, ok := syscall.Getenv("NAP_MS"); ok {\n'
            "        ms, err := strconv.Atoi(v)\n"
            "        if err != nil {\n            t.Fatal(err)\n        }\n"
            "        total = time.Duration(ms) * time.Millisecond\n"
            "    }\n"
            "    Nap(total, 2)\n}\n"
        ),
    }
    scope = scope_of("nap/nap.go", NAP, "time.Sleep(total")

    @classmethod
    def prepare(cls) -> None:
        cls.repos = {"unset": cls.repo, "off": write_repo(cls.root / "repo-off", cls.files)}
        for repo in cls.repos.values():
            cls.warm(repo)
        # Both runs sleep and share nothing but the build cache.
        with ThreadPoolExecutor(2) as pool:
            futures = {
                name: pool.submit(
                    cls.ok,
                    repo=repo,
                    MUTATION_LINES=cls.scope,
                    MUTATION_SELECT=None if name == "unset" else "off",
                    NAP_MS="6000",
                )
                for name, repo in cls.repos.items()
            }
            cls.runs = {name: f.result() for name, f in futures.items()}

    @classmethod
    def warm(cls, repo: Path) -> None:
        for nap, label in ((None, "the warm-up"), ("6000", "a run with a nap")):
            proc = subprocess.run(
                ["go", "test", "./..."], cwd=repo, env=runner_env(NAP_MS=nap), capture_output=True, text=True, check=False
            )
            must(proc.returncode == 0, proc.stdout + proc.stderr)
        # The precondition of the whole class: the cache served the run with a nap.
        must("(cached)" in proc.stdout, f"the test cache did not serve {label}: " + proc.stdout + proc.stderr)

    def assert_survived(self, name: str) -> None:
        r = self.runs[name]
        self.assertEqual((r.data["total"], r.data["killed"], r.data["survived"]), (1, 0, 1), r.stderr[-2000:])
        self.assertEqual(len(r.survivors_in("nap/nap.go")), 1, r.survivors)

    def test_with_a_warm_test_cache_a_slow_mutant_that_passes_survives_under_selection(self) -> None:
        self.assert_survived("unset")
        self.assertTrue(self.runs["unset"].engaged, self.runs["unset"].stderr[-2000:])
        self.assertEqual(self.count(self.runs["unset"], "timeouts"), 0)

    def test_with_a_warm_test_cache_the_whole_command_gives_the_same_score(self) -> None:
        self.assert_survived("off")

    def test_the_two_agree(self) -> None:
        self.assertEqual(self.runs["unset"].stdout, self.runs["off"].stdout)
        self.assertEqual(self.runs["unset"].survivors, self.runs["off"].survivors)


# --- §5: no orphan outlives the runner ------------------------------------


def processes_running(marker: str) -> list[int]:
    out = subprocess.run(["ps", "-A", "-ww", "-o", "pid=,args="], capture_output=True, text=True, check=True).stdout
    pids = []
    for line in out.splitlines():
        pid, _, args = line.strip().partition(" ")
        if pid.isdigit() and int(pid) != os.getpid() and marker in args:
            pids.append(int(pid))
    return pids


def wait_until_gone(marker: str, seconds: float = 3.0) -> list[int]:
    deadline = time.monotonic() + seconds
    while True:
        left = processes_running(marker)
        if not left or time.monotonic() >= deadline:
            return left
        time.sleep(0.1)


def kill_all(marker: str) -> None:
    for pid in processes_running(marker):
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


class ChildProcessTest(GoRunnerCase):
    """§5: a test starts `sleep <n>`, never waits for it, and exits. n is
    unique to the run, so the process table says whether it outlived the
    runner. The child does not take the test binary's stdout: go test waits
    a minute for a pipe an orphan holds and then fails by itself ("Test I/O
    incomplete"), which no runner can shorten from outside."""

    files = {
        "go.mod": GO_MOD,
        "kid/kid.go": "package kid\n\nfunc Add(a, b int) int { return a + b }\n",
        "kid/kid_test.go": (
            'package kid\n\nimport (\n    "os"\n    "os/exec"\n    "testing"\n)\n\n'
            "func TestAdd(t *testing.T) {\n"
            '    if secs := os.Getenv("KID_SLEEP"); secs != "" {\n'
            '        c := exec.Command("sleep", secs)\n'
            "        if err := c.Start(); err != nil {\n            t.Fatal(err)\n        }\n"
            "    }\n"
            '    if Add(2, 3) != 5 {\n        t.Fatal("add")\n    }\n}\n'
        ),
    }

    def test_a_child_process_a_test_leaves_behind_does_not_outlive_the_runner(self) -> None:
        scope = scope_of("kid/kid.go", self.files["kid/kid.go"], "return a + b")
        for label, select in (("selection", None), ("off", "off")):
            with self.subTest(label):
                seconds = str(7_000_000 + secrets.randbelow(900_000))
                marker = f"sleep {seconds}"
                self.addCleanup(kill_all, marker)
                r = self.ok(MUTATION_LINES=scope, MUTATION_SELECT=select, KID_SLEEP=seconds)
                self.assertEqual((r.data["total"], r.data["killed"]), (1, 1), r.stderr[-2000:])
                self.assertEqual(wait_until_gone(marker), [], "a child of a test outlived the runner")

    def test_the_fixture_does_leave_a_child_when_nothing_cleans_up(self) -> None:
        # The test above can fail: run go test by hand and the child stays.
        seconds = str(7_900_000 + secrets.randbelow(90_000))
        marker = f"sleep {seconds}"
        self.addCleanup(kill_all, marker)
        proc = subprocess.run(
            ["go", "test", "-count=1", "./..."],
            cwd=self.repo,
            env=runner_env(KID_SLEEP=seconds),
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue(processes_running(marker), "the fixture leaves no child, so the test above proves nothing")


if __name__ == "__main__":
    unittest.main()
