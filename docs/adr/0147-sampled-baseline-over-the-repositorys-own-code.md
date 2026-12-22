# ADR 0147 — The baseline measures the repository's own code, on a sample fixed before the run

- Status: accepted
- Amended by [ADR 0148](0148-a-go-mutant-runs-the-test-packages-that-link-it.md) (2026-12-22): the likely cause in "Measured" was wrong. The measured cause is mutants that hang, each running to 10x the whole cold clean run, above 900 s on the board. ADR 0148 fixes it, and podinfo passes on the fifth board (run 51052536869).
- Date: 2026-12-21
- Milestone: M104
- Amends: [ADR 0143](0143-real-repository-fixes.md) §2 (what the default run measures inside its 900 s), [ADR 0113](0113-zero-copy-init-apply-and-incremental-baseline.md) (the default mode), [ADR 0015](0015-pr-gates-at-m4.md) §3 (the baseline is no longer always the whole population), [ADR 0074](0074-judge-what-was-never-judged.md) (shards, now for Go too), [ADR 0102](0102-more-stacks-go-typescript-python-fallbacks.md) §2 (the Go runner), [ADR 0142](0142-real-repository-corpus-and-coverage-scoreboard.md) §11 (the board's line)

## Context

On the board of run 50863176445, three of the four `init`s that reach a baseline end `out of time after 900 s`: podinfo, go-httpbin (Go) and pypiserver (Python). The limit is the owner's (ADR 0143 §2) and stays.

- **Part of what they measure is not theirs.** whoami: 19 of 78 mutants are in generated `grpc/*.pb.go`, and all 19 survive. podinfo: 196 of 1,539 are in 24 files with Go's `// Code generated … DO NOT EDIT.` header. pypiserver: 3,626 of 4,891 are in a vendored `bottle.py`, which its own `.coveragerc` omits.
- **None fits by speed.** Per mutant on a GitHub runner: about 4.5 s for whoami, 11 s for go-httpbin, 15 to 25 s for podinfo (`pkg/api/http`'s tests alone take 12 s, mostly sleeping), up to 19 s for pypiserver. Each pypiserver mutant runs the whole suite: ADR 0076's selection records only `unittest.TestCase`, and pypiserver has 134 plain pytest functions. The Go runner runs `go test ./...` for every mutant, one after the other. Without generated code it is still 601 mutants for go-httpbin and 1,343 for podinfo.

ADR 0143 rejected "a score from the mutants finished in time". The runner works through the mutants file by file, so the ones finished first are not a fair sample. A sample drawn uniformly, with its size fixed before anything runs, is fair, and its error can be stated.

## Decision

1. **The baseline leaves out code the repository says is not its own.** This applies only to whole-scope runs (`MUTATION_LINES=all`), never to the PR gate's changed lines.
   - **Go:** the runner skips a file when a line matching `^// Code generated .* DO NOT EDIT\.$` comes before the package clause. That is Go's convention (go.dev/s/generatedcode).
   - **Python:** the runner adds to cosmic-ray's `excluded-modules` the `[run] omit` patterns of the repository's own coverage.py configuration: `.coveragerc`, `setup.cfg` `[coverage:run]`, `tox.ini` `[coverage:run]` and `pyproject.toml` `[tool.coverage.run]`, in the order coverage.py reads them. Two rules turn a pattern into a glob, as coverage.py documents them: a leading `*/` becomes `**/`, and a trailing `/*` becomes `/**`.
   - Both stay inside `stacks/`. Nothing in `core/` knows either convention.
2. **init's default baseline is a uniform sample of fixed size.**
   - **Size.** n = ⌈z² · 0.25 / h²⌉. h is `MUTATION_MARGIN`, read before the run from the same place init reads it today. z = 1.96, for 95 % confidence. 0.25 is p(1−p) at its largest. At h = 0.10 that gives 97. When h is 0, or the population P is at most n, every mutant runs and the score is exact, as today.
   - **The draw.** The seed is the full 40-character HEAD sha. Each mutant gets the SHA-256 of `<seed>:<key>`, and the n lowest are kept. The key is a stable description of the mutant: for Go, file, offset, operator and replacement; for Python, cosmic-ray's module path, operator and occurrence, never its uuid4 job id. The same commit therefore gives the same sample, whatever order the mutants are listed in. Python marks the mutants it does not draw as skipped, the way the shards already do.
   - **How the runner hears it.** init writes `MUTATION_SAMPLE=<n> MUTATION_SEED=<sha>` in front of the `timeout` it already puts around `MUTATION_CMD`. Only `MUTATION_LINES` crosses into a toolchain container, and the gate never builds this command, so the gate cannot sample.
   - **The runner's line.** A runner that drew a sample adds `"population": P` to its JSON line, and only then. `core/gates/mutation.py` and `core/mutation_baseline.py` read the line with `.get`, so an extra key is harmless. A line without `population` is treated as the whole population. That is what the Go and Python runners print without a sample, and what every other stack prints in M104, still under 900 s.
   - **Provenance.** The comment above `MUTATION_BASELINE` gains: `sample of n of P mutants (seed <sha12>), <killed>/<scored> killed, ±<w> at 95 %`. w = z · 0.5 / √scored (0.98 / √scored at 95 %), rounded up to two decimals. "Scored" is killed plus survived. Go compile errors and cosmic-ray's incompetent mutants are drawn but not scored, so w can come out above h, and the comment says so.
   - **What does not change.** The 900 s still applies: a sample that does not finish is `out of time`, and nothing partial is written. `--baseline-mode full` and `./go mutation-baseline` measure the whole population with no limit. `--baseline-mode incremental` is unchanged.
3. **The Go runner runs in shards, as ADR 0074 does for Python.**
   - The number of shards is `MUTATION_SHARDS` (default `runtime.NumCPU()`), never more than the number of mutants. A value that is not a positive integer is refused before anything runs.
   - Each shard tests its mutants in its own copy of the tree. The score and the survivors are the same as one sequential run's.
   - Even 97 mutants at 11 to 20 s each take longer than 900 s one at a time.
4. **The board counts the `init`s that pass:** `GO: real-repos — 8/8 measured, control rolled back, <n> rolled back, <c> inits passed`. A `no-baseline` is still not counted (ADR 0143 §10). An `init` that passed and is now stopped is still a regression (ADR 0142 §8).

## Alternatives rejected

- **Raising or removing the 900 s.** The limit is the owner's decision, and a user waits just as the board does.
- **`--baseline-mode incremental` on the board.** It leans toward recently changed files and hides what the default does (ADR 0142).
- **A score from the mutants finished in time.** Biased by order (ADR 0143).
- **Settings per repository.** That is hand-holding (ADR 0142 §5), and a stranger's repository has none.
- **Leaving generated code out at the gate too.** A PR could then exempt its own code by adding the header or an `omit` line, and it would be `GO` because nothing was left to judge. Deferred until the exclusion is read from the base, as gitleaks' fingerprints are (ADR 0074, 2026-11-12).
- **Leaving code out without sampling.** go-httpbin (601) and pypiserver (1,265) would still run out of time.
- **Sampling without leaving code out.** 74 % of pypiserver's sample would be Bottle's code, not pypiserver's.
- **Extending ADR 0076's selection to pytest, or selecting Go tests per package.** Both are real speedups, and both are bigger changes. Neither fits podinfo on its own: one package costs 12 s for every mutant that reaches it. Both are follow-ups.
- **Stratifying the sample by file.** More code, for a precision the gate cannot use, since it resolves only one margin.
- **The finite-population correction.** It saves 13 mutants on go-httpbin (84 instead of 97) and adds a formula to test. Without it the sample is a little larger than needed, which is the safe side.
- **A seeded random generator over the order the mutants are listed in.** cosmic-ray's job ids are uuid4, and the two runners list mutants differently. Ranking by hash does not depend on the order.
- **Drawing until n mutants are scored.** It runs one mutant after another, which works against the shards.

## Consequences

- **The one that will hurt: a sampled baseline is one draw, and it stays committed.** At 95 % it is within ±0.10 of the true score, so the gate's real margin lies between about 0 and 0.2. In 2.5 % of commits the baseline is more than 0.10 too high, and the gate then refuses honest changes until someone runs `./go mutation-baseline`. Re-running `init` on the same commit draws the same sample, so it does not fix this. The error is fixed per commit, not noise per PR.
- `GO: init` no longer means that every mutant ran. The provenance comment says so.
- A PR on generated or omitted code is still judged on its changed lines. A regenerated `.pb.go` is still likely to be `NO-GO`, as it is today.
- Editing `.coveragerc` changes what the next baseline measures. It does not change the gate.
- Each Go shard copies the tree. Under shards, a slowed test can hit the 10× timeout and count as killed, which pushes the score up and makes the gate stricter.
- A contract's copy of the runners from before this ADR ignores the sample and measures every mutant, as today. `workloads/minimal-go`'s copy has to stay identical to `stacks/go/runners/`.
- Golden rule: `./go demo` and `demo-gates` do not run `init`'s baseline, and the gate never samples. No key, no account.

| Number | Value | Provenance |
|---|---|---|
| Default baseline limit | 900 s | The owner's decision (2026-12-11), ADR 0143 §2 |
| Margin h | 0.10 | Decision, ADR 0015 §3: one score quantum; `policy/merge.env` |
| Confidence | 95 % (z = 1.96) | 95 %: the owner's decision (2026-12-21); 1.96 is the normal distribution's two-sided quantile for it (external) |
| p(1−p) | 0.25 | Arithmetic: its largest value, at p = 0.5 |
| Sample size | 97 | Arithmetic on the three rows above: ⌈96.04⌉ |
| Go shards | `NumCPU`, 4 on a hosted runner | Read at every run; 4 as ADR 0074's amendment measured |
| `init`s that must pass | 4 | The owner's decision (2026-12-21), from the predictions below |
| Rollbacks that must hold | 7 | The owner's decision (2026-12-21), ADR 0146's board |

## Acceptance

On the landing branch, the `board` job prints the line from §4 with `<n>` at least 7 and `<c>` at least 4. The committed board is that run's artifact. `./go ci`, `./go demo` and `wrapper-canary` are green. Each rule has a test written from this ADR, among them:

- the same seed gives the same sample, and P ≤ n runs everything;
- the gate's changed lines never sample and never exclude;
- a runner without `population` is recorded as the whole population.

Predictions:

| Repository | Population after §1 | `init` | Estimate on a runner |
|---|---|---|---|
| whoami | 59 (all, since 59 ≤ 97) | passed, about 16/59 = 0.27 | under 200 s |
| go-httpbin | 601 → 97 | passed, if its score is above 0.10 | 97 × 11 s / 4 ≈ 270 s, plus setup |
| pypiserver | 1,265 → 97 | passed, if its score is above 0.10 | 97 × 19 s / 4 ≈ 460 s, plus setup |
| podinfo | 1,343 → 97 | passed; **at risk** | 97 × 20 s / about 3 shards ≈ 650–750 s, plus about 100 s of setup |

A predicted `init` that does not pass is reported here with its reason. The target does not move to fit the run.

## Measured

The board of run 50921305238 (commit 234f22e), 2026-12-21: `GO: real-repos — 8/8 measured, control rolled back, 7 rolled back, 3 inits passed`. **The target of 4 is missed by one**: podinfo.

| Repository | `init` | Baseline | `init` time |
|---|---|---|---|
| whoami | passed | 16/59 = 0.27, the whole population | 182 s |
| go-httpbin | passed | 78/97 = 0.80, a sample of 97 of 601 | 216 s |
| pypiserver | passed | 94/97 = 0.97, a sample of 97 of 1,265 (`bottle.py` left out) | 140 s |
| podinfo | no baseline: out of time after 900 s | none; the runner had drawn 97 of 1,343 and started 4 shards | 1,007 s |

Why podinfo missed: the estimate assumed about 20 s per mutant and about three shards' worth of speedup. The run shows less: 97 mutants in 4 shards, about 25 per shard, plus the module download and the clean run, did not end inside 900 s. That puts each mutant above 30 s in its shard, against 15 to 19 s for one whole `go test ./...` measured alone. The runner prints no time per mutant, so the split is not measured. The likely cause is that the four shards share the runner's 4 vCPU while each `go test ./...` already builds and tests its packages in parallel, so sharding adds little here. The three rows that passed finished in under 4 minutes. The follow-up named under Alternatives, selecting Go tests by package, would let a mutant that cannot reach `pkg/api/http` skip its 12 s of tests; it is not in this ADR, and whether it is enough is not measured.
