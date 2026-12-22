# ADR 0148 — A Go mutant runs the test packages that link it, each under its own package's timeout

- Status: accepted
- Date: 2026-12-22
- Milestone: M105
- Amends: [ADR 0015](0015-pr-gates-at-m4.md) §3 (the timeout, per package under selection), [ADR 0147](0147-sampled-baseline-over-the-repositorys-own-code.md) (the cause in Measured), [ADR 0076](0076-a-mutant-runs-the-tests-that-reach-it.md) (its Go counterpart), [ADR 0102](0102-more-stacks-go-typescript-python-fallbacks.md) §2 (the Go runner)

## Context

podinfo's `init` (stefanprodan/podinfo at 1846c91) ran out of its 900 s (ADR 0143 §2, the owner's decision) on a sample of 97 in 4 shards (ADR 0147). ADR 0147 guessed CPU contention between shards. Measured on 2026-12-22 (arm64, 8 cores, Go 1.27, cold GOCACHE, the pin as seed), the cause is different:

- **Hangs, not contention.** The runner on main, 1 shard: 3,993 s. 4 of the 97 mutants hang (`cmd/podcli/echo_grpc.go`, `pkg/api/grpc/echo.go`, `pkg/api/http/server.go`, `pkg/token/remote.go`). Each runs to the runner's timeout, 10× the *whole* clean run: 41 s cold here, so 410 s each and 1,640 s in all. On the board the clean run compiles cold on 4 vCPU and downloads modules, so that timeout is above 900 s. One hanging mutant alone keeps its shard past `init`'s limit.
- **Slow, not hung.** 7 more mutants took 61 to 187 s because one package's tests waited on internal timeouts (`pkg/token`: 151 s, against 1.7 s clean).
- **Package selection alone saves little.** `go list -test -deps` shows that the test binaries of `pkg/api/http`, `cmd/podcli` and `cmd/podinfo` link almost every package of the module. Go's test cache already skips packages a mutant cannot reach.
- **A cached clean run breaks the timeout.** With a warm test cache the clean run took 0.85 s, so the timeout fell to its 10 s floor and every mutant counted as a timeout kill.

What saves the time is a timeout per test package that bounds the tests and not the compile. Selecting by package is what makes that timeout possible.

## Decision

1. **When selection applies.** The test command, split on blanks, is `go`, `test`, then zero or more tokens that start with `-`, then `./...` as the last token. The default command `go test ./...` qualifies. A flag whose value is a separate token (`-tags x`) does not, and `-tags=x` does. `MUTATION_SELECT` is unset, `on` or `off`. Any other value is refused before anything runs, with nothing on stdout, as in ADR 0076. If selection is `off`, the command does not match, or `go list` refuses the flags, every mutant runs the whole command, as before this ADR, and one stderr line says which case applied. Selection applies to every run of the runner, the gate's changed lines and the baseline alike.
2. **The clean run.** It always runs with `-count=1` appended to `GOFLAGS`, whether or not selection applies. A cached clean run measures nothing. Under selection, each package's clean time comes from its `ok <pkg> <t>s` line. If `go list` names a test package that has no such line (`-json` in the command, for example), selection is off. The whole-run timeout stays at 10× the clean run with a 1 s floor (ADR 0015 §3), around every command the runner starts. On the fallback path it is the only bound. Under selection it is a backstop.
3. **The link map.** After the clean run, the runner calls `go list -test -deps -json <the command's flags> ./...` once. A test package is a package of `./...` with test files. It links package P when P appears in the deps of its test binary, with or without a ` [T.test]` suffix. A mutated file belongs to the `./...` package whose directory holds it.
4. **A mutant's runs.**
   - **No package** (a nested module or an ignored directory): nothing runs and the mutant survives, as under `./...` today.
   - **No test package links it:** the runner compiles its package with the command's flags and writes no binary. A build failure excludes the mutant. Otherwise it survives and no test runs.
   - **Otherwise, first its own package**, if it has tests: `go test <flags> -failfast -timeout=<10 × max(1 s, its clean time)> <pkg>`. **Then, if that passes**, the other test packages that link it run in one `go test` with `-failfast` and a `-timeout` of 10× the largest of their clean times (floor 1 s). A failure, including a `-timeout` panic, means killed. `[build failed]` and `[setup failed]` still exclude. A pass means survived.
   - `-timeout` bounds the test binary's run, never the compile. That is why the cost of a hang falls from 10× a cold whole run (above 900 s on the board) to 10× one package's tests (at most 140 s on podinfo, for `pkg/api/http`).
5. **Process group.** Every command runs in its own process group, as today. When its main process exits, the runner kills what is left of the group before it waits for the output, after every run and not only at a timeout. One `cmd/podinfo` test that execs its own binary left an orphan after a `-timeout` panic. An orphan that holds the output pipe keeps the run open until the backstop fires.
6. **Accounting on stderr:** counts of mutants that ran nothing, were only compiled, ran their own package only, and ran their own package and the others. It also gives the number of package timeouts and the slowest mutant with its time. Stdout stays one JSON line.
7. **Unchanged:** ADR 0147's sample of 97, its seed and shards, the generated-code exclusion, and sampling only for `init`'s baseline. Neither the 900 s nor the sample size moves. Nothing enters `core/`, because packages and test binaries are Go's concepts and stay in `stacks/go/runners/`.

## The score

Selection runs, for each mutant, test packages that `go test ./...` also runs. Their `-timeout` is never longer than the whole run's. A mutant it reports killed failed a test that the whole command also runs. The score can rise in one case only: a mutant slows a package more than 10× its clean time, yet the package would still pass within the old bound. That now counts as a timeout kill and was a survivor before. No such mutant was seen on podinfo.

The score can fall only when a test kills a mutant without linking its package. There are two such cases. The first is a test that builds or runs another package from source at test time (`go build`, `go run`, `exec` of a fresh binary). Main has this blind spot already, because Go's test cache reuses the result of a test binary that did not change. The second is new: a test that opens a `.go` file of a package it does not link and reads it as data. The test cache would see that file change, and selection does not. A fall is a `NO-GO` that should not have been, never a `GO` that should not have been.

## Measured

The same machine and sample as in Context. The prototypes are not this ADR's code.

| Runner | Shards | Wall clock | Survivors |
|---|---|---|---|
| main (whole command per mutant) | 1 | 3,993 s | 18 |
| A: one linking package at a time, cheapest first, stop at the first failure | 1 | 1,868 s | the same 18, line for line |
| C: own package, then the others in one `go test` | 1 | 1,531 s | the same 18; 4 compile errors excluded as on main |
| D: C plus `-failfast` | 4 | 574 s (the clean run 94 s of it) | 17: one more kill, `pkg/api/http/echo.go:229`, from a `cmd/podcli` test that failed in 3.1 s under the four shards' load, not a timeout |
| This ADR as implemented | 4 | 490 s | the same 18 as main, line for line; 75 of 93 killed, 4 compile errors excluded; 4 package timeouts; the slowest mutant 66.7 s |

Board estimate before the run (4 vCPU, cold, module download included): about 650 to 1,100 s, about 850 s at the centre. go-httpbin's board `init` took 216 s for the 97 that one shard on this machine runs in about 390 s, a ratio of 0.55; C's 1,531 s at that ratio is about 850 s. D used 1,551 CPU-seconds here; about half of each mutant's time is waiting on tests, which a slower CPU does not stretch. Noise: another workload used about 1.3 cores during the prototype runs, and the load average stood near 45 during the implemented one. An earlier run of the implemented runner, under a load near 47, took 665 s and killed three more mutants (`pkg/api/http/echo.go:229` and `:288`, `pkg/api/http/echows.go:74`). Those are timing-sensitive tests failing under overload, as in D. The quieter run did not kill them.

The board of run 51052536869 (commit 8ad02f7), 2026-12-22: `GO: real-repos — 8/8 measured, control rolled back, 7 rolled back, 4 inits passed`. **podinfo's `init` passes**: 75/93 = 0.81, a sample of 97 of 1,343, the mutation run 434 s of the 900, in 4 shards on the runner's 4 vCPU. Its stderr: 0 ran nothing, 0 only compiled, 84 ran their own package only, 11 ran their own package and the others, 2 ran the others only; 4 package timeouts; the slowest mutant 51.5 s. The score is the one measured on the developer machine. The other Go rows got faster with the same scores: whoami 16/59 in 52 s (182 s for the whole `init` on the fourth board, 55 s now), go-httpbin 78/97 in 112 s (`init` 216 s before, 115 s now).

## Tests, from the spec

`stacks/go/tests/test_mutation_runner.py`, on a module made by the test, through the real runner:

- the score line and the survivors are the same with `MUTATION_SELECT=on` and `off`, with 1 and 3 shards;
- a function in a package no test binary links survives having run nothing, and a mutant there that does not compile is excluded, as with `off`;
- a package tested only through another package's tests: its mutant is killed by those tests;
- a mutant that makes a fast package's test sleep is killed within that package's bound, not within a slower linking package's bound;
- `go test -tags=x ./...` with a file built only under `x` selects the packages that link it;
- `go test -short ./...` and `go test -run X ./...` run the whole command, with one stderr line and the same score;
- `MUTATION_SELECT=maybe` is refused, with nothing on stdout;
- with a warm test cache before the run, the score equals a cold run's;
- a test that leaves a child process behind leaves none after the runner exits;
- the tree is left as it was.

## Alternatives rejected

- **Per-test selection from coverage, as in ADR 0076.** Go has no per-test coverage context, so it would mean one run per test function.
- **Package selection with only the whole-run timeout.** Measured, it saves little, and the four hangs still run past 900 s on the board. The hang is the cost.
- **One `go test` over the whole selected set, under the largest clean time.** The `pkg/token` mutant at 151 s would still run to 140 s, which is `pkg/api/http`'s bound.
- **One package at a time (prototype A).** It gives the same answer and was slower than C here (1,868 s against 1,531 s).
- **`-overlay` instead of copied trees.** Tests that write into their package directory would collide across shards.
- **`-trimpath` to share the build cache across shards.** It changes the file paths that tests see at runtime and may assert on, and the measurement does not need it.
- **Stripping test-only flags before `go list`.** It means keeping a list of cmd/go's flags, and the default command has none.
- **A mutant that nothing links survives without a compile.** A compile error would move from excluded to survived.
- **Raising the 900 s or shrinking the sample.** Both are out of scope, and there is no new provenance for either.
- **`-vet=off`.** It changes which mutants are excluded.

## Consequences

- **The one that will hurt: a hang still costs 10× the slowest linking package's tests.** That is bounded by the repository, not by the runner. A repository whose `cmd/` tests link everything and take 100 s clean pays 1,000 s for each hanging mutant, and its `init` runs out of time as podinfo's did. The speedup here comes from the timeout per package, not from skipping packages.
- Package clean times come from one clean run with `-p` set to the number of processors. Under shards, a CPU-bound package can pass 10× its time and count as a kill (ADR 0147 already says so).
- The runner now reads `go list -json` (`Deps`, `TestGoFiles`, `XTestGoFiles`, `Dir`) and `go test`'s `ok` lines. Both are documented formats.
- `workloads/minimal-go`'s copy of the runner stays identical to `stacks/go/runners/`. A repository that ran `init` before this ADR keeps its old copy until `init` copies the runners again.

## Golden-rule check

`./go demo` does not run the Go runner, so nothing in the demo path changes and it needs no account and no key.

| Number | Value | Provenance |
|---|---|---|
| `init`'s baseline limit | 900 s | The owner's decision, ADR 0143 §2 |
| Sample size | 97 | Arithmetic, ADR 0147 §2 |
| Timeout per test package | 10 × max(1 s, its clean time) | ADR 0015 §3's decision applied per package; the 1 s floor comes from ADR 0102 |
| Whole-run backstop | 10 × max(1 s, the clean run) | ADR 0015 §3, unchanged |

