# ADR 0142 — A corpus of real repositories, run weekly, and the board that says where each one stops

- Status: accepted
- Amended by [ADR 0148](0148-a-go-mutant-runs-the-test-packages-that-link-it.md) (2026-12-22): the fifth board, run 51052536869, prints `GO: real-repos — 8/8 measured, control rolled back, 7 rolled back, 4 inits passed`; the target of 4 is met
- Amended by ADR 0143 (2026-12-11): `init` gets a fourth board result, `no-baseline` (exit 0, empty `MUTATION_BASELINE`), shown with its reason and not counted as an `init` that passed.
- Amended by [ADR 0147](0147-sampled-baseline-over-the-repositorys-own-code.md) (2026-12-21): the `board` line ends with `<c> inits passed`
- Amended by [ADR 0150](0150-a-suite-that-runs-no-test-says-so.md) (2026-12-26): the sixth board, run 51981652606, prints `GO: real-repos — 8/8 measured, control rolled back, 7 rolled back, 4 inits passed`; the three `no-baseline` rows say `the suite runs no test: <evidence>`
- Amended by [ADR 0154](0154-a-first-suite-proposed-as-a-ticket.md) (2026-12-30): a row may carry `first_suite`, shown in a column of its own; a `merged` one is not counted as an init that passed
- Date: 2026-12-10
- Milestone: M99
- Builds on: [ADR 0140](0140-wrapper-canary-from-the-users-repo.md) (the wrapper's canary and its live job), [ADR 0100](0100-init-drafts-the-plane-half.md) (the drafted plane half), [ADR 0098](0098-verify-from-the-proxy.md) (the SLO read at the proxy), [ADR 0108](0108-start-plan-wiring-wrapper-engine-gates-and-promote-clarity.md) (`--engine`), [ADR 0106](0106-unknown-repository-corpus.md) (the synthetic corpus, unchanged), [ADR 0088](0088-the-provider-scoreboard.md) (a board's conventions, another subject)

## Context

`wrapper-canary` takes one repository, written by us, from install to automatic rollback. The synthetic corpus (ADR 0106) has 36 shapes, also ours, and never starts the plane. Nothing says how far the wrapper gets on a repository we did not write. M99 measures that and fixes nothing: M100 does.

The owner approved eight repositories on 2026-12-10. On that day only `core/init.py`'s static draft was run on them: five drafted, three refused. Nothing was built or started. Reading the code since then shows that **a static draft is not a passed `lights-out init`**:

- `init` also measures the mutation baseline over the whole scope, and is NO-GO when it cannot. The Go and Java drafts name a toolchain image, so plain `lights-out init` refuses them for lack of the engine socket; `init --engine` is the product's opt-in.
- `uv-docker-example` has no tests. Its drafted command is `unittest discover`, which exits 5 when no test runs, so the baseline should fail.
- The baseline on `podinfo`, `pypiserver` and `swagger-petstore` may outlast any reasonable budget. Not measured.
- `up` and `smoke` print no `NO-GO:` line when they fail. Their reason is a stderr line (`ready: …`, `smoke: …`).
- A repository whose `origin` is on GitHub gets `CODE_HOST=github` (ADR 0101), and `up` then stops without a `GITHUB_TOKEN`. `wrapper-canary` has no remote, so it never saw this.

A run that ended at the first failed `init` would therefore leave the plane unmeasured on most of the eight. The owner decided on 2026-12-10 that it goes on when `init` left a draft. `up`, `smoke` and `release` do not read `MUTATION_BASELINE`, the value a failed measurement leaves empty (from the code, not from a run).

## Decision

1. **The list is data:** `.github/real-repos.json`, one entry per repository with `repository`, `commit` (full sha), `licence` and `stack`. No third-party file is copied into this repository. Adding, removing or replacing a repository is the owner's decision. A pin moves in a commit of its own that says why, never because the old one stopped, and its row starts again with no history.

   | Repository | Commit | Licence | Stack |
   |---|---|---|---|
   | traefik/whoami | `1ce75d01b6978863647da42557a707a479da3a51` | Apache-2.0 | go |
   | stefanprodan/podinfo | `1846c91c241ceee4f026ebfd90120ceff269f287` | Apache-2.0 | go |
   | mccutchen/go-httpbin | `8b1bc1433750404fefd2a419cda3720d3088701b` | MIT | go |
   | astral-sh/uv-docker-example | `593da3bb16d207d5d08038e53c0d0d6f615512d5` | MIT or Apache-2.0 | python |
   | pypiserver/pypiserver | `066bc8b39ae9dd8890302f10e5e0c62b07489419` | MIT and zlib | python |
   | psf/httpbin | `f7b02ae1c6f760a26d08e0e080097e6c9b2cc923` | MIT or ISC | python |
   | mendhak/docker-http-https-echo | `184fd2ab87a9dfbac4d25f1260f6028df855aead` | MIT | javascript |
   | swagger-api/swagger-petstore | `5cb909fc7780bc708151bce0014939acba8b212a` | Apache-2.0 | java |

2. **Five stages, in order. `init` is judged on its own; after it, the first stage that does not pass ends the run.**

   | Stage | Passes when |
   |---|---|
   | `init` | `lights-out init --engine` exits 0 |
   | `up` | `lights-out up` exits 0 |
   | `smoke` | `lights-out smoke` exits 0 |
   | `bad-commit` | after §4's commit, `lights-out release` built, published and deployed the canary, and the release record holds a verdict at 5% |
   | `rollback` | ADR 0140 §6's checks: exit 1, one stdout line naming `error_rate` and `rolled back`, last verdict `NO-GO: slo — error_rate `, canary weight 0, `smoke` green again |

   **A failed `init` is recorded as failed, and the run goes on with the draft it left** when that draft has the plane half (`compose.yaml`), committed with `git add .lights-out` and not edited. The draft is the one `init` hands over or, when `init` ran out of time, the one it had written before measuring the baseline. With no such draft the run ends at `init`. The board shows `init`'s result in a column of its own, and its headline counts apart the repositories that reached `rollback` with `init` passed, so a rollback after a failed `init` never reads as a user's clean path.

3. **Three outcomes, and "not measured".** `init` is `passed`, `stopped` or `over-budget`. The row's `outcome` is:
   - `rolled-back`: the four stages after `init` passed;
   - `stopped`: lights-out failed at `stage`. `line` is its own reason: the stdout `NO-GO:` line, else the last stderr line with a lights-out prefix;
   - `over-budget`: §9's budget ran out during `stage`. It counts as neither a pass nor a refusal, but it is shown, because a user would have waited too.

   **Infrastructure gives no row.** That is any failure before the first `lights-out` command (podman, clone, image build, fetching the pin), a lost runner, or a failed command whose stderr matches a short closed list in the driver (registry rate limit, registry 5xx, name resolution, disk full), each with a test. That repository's job is then red and "re-run failed jobs" measures it again. A green job means measured, not passed. An outage the list misses shows up as `stopped`; the log is in the artifact, and a person reads the board before committing it (§7).

4. **The bad commit is one generic edit to the repository's own Dockerfile**, in the local copy. The stage the contract builds (`target:` in the drafted `compose.yaml`, else the last) is renamed, and a stage with its old name is inserted right after it:

   ```dockerfile
   FROM lights-out-app
   COPY --from=docker.io/library/caddy@sha256:<digest> /usr/bin/caddy /lights-out-fault
   ENTRYPOINT ["/lights-out-fault", "respond", "--listen", ":<port>", "--status", "500", "--body", "fault"]
   CMD []
   ```

   - It needs no shell or libc from the image, so `scratch` (whoami) and distroless (go-httpbin) should work. It copies nothing from the build context, because two of the eight have an allowlist `.dockerignore`. It replaces any entrypoint, and keeps the image's user, so port 80 is as bindable as it was for the app (whoami runs as root).
   - `<port>` is the contract's, the one the stable just passed `smoke` on.
   - **It reaches the SLO.** `deploy.sh` only opens a TCP connection when the probe is `tcp:<port>`, which is what init drafts without an HTTP `HEALTHCHECK`; none of the eight has one. DAST is off by default. `load.sh` then requests `/`, and `verify/slo.sh` compares 5xx rates at the proxy. A repository with an HTTP `HEALTHCHECK` would fail at staging instead, and the board would say so at `bad-commit`.
   - **What it proves:** a changed HEAD of this repository builds through its own Dockerfile, is signed and deployed on its port, and is rolled back on 5xx while its stable keeps serving. **What it does not:** the app's own process does not run in the canary, so it says nothing about a bug in the app's code. The board states this.
   - **No healthy release in M99.** It is the only check for a false rollback, such as a slow JVM start against the latency limit, but it is a sixth stage the owner did not ask for. It is worth adding once several repositories reach `rollback`.

5. **No hand-holding.** No contract edit, no fix to the repository, the same commands for all. Two departures from what a user types, both printed on the board: `--engine` on every `init`, and a local copy with **no remote**, so nothing can be pushed upstream and `up` does not ask for a GitHub token. A refusal shows init's line. A wrong port shows the drafted port and where `up` stopped, never the right port, which we would have to write by hand.

6. **A control.** The same driver runs on a copy of `workloads/plain` in its own job. If it does not pass all five stages, the harness is broken and the board is NO-GO. Without it, eight repositories stopped at `init` would look the same as a driver that cannot get further. It is not a row.

7. **What is measured, and how it is published.** The wheel and full image are built from the checked-out commit, as in `wrapper-canary`: the published 1.0.0 lacks ADR 0140's `release`. The board records `version`, `commit` and `source: build`. The run moves to the published wheel and image (`source: published`) with the first release that ships ADR 0140.

   The last job, `board`, merges the rows into `docs/scoreboard/real-repos.json` and renders `docs/scoreboard/real-repos.md` from it. It prints the table in the run's summary and uploads both files. **A person commits them; no workflow writes to the repository.** The JSON has `schema` (`lights-out/real-repos/1`), `scope`, `measured_at`, `run` (URL), `lights_out`, `control` and `rows`: §1's fields plus `init` (`result` and `line`), `outcome`, `stage` (null when rolled back), `line`, `port` and `seconds` per stage. The runner's home directory is written `~`. `scope` says that the board measures lights-out's coverage, not the projects' quality. A unit test renders the committed JSON and compares it with the committed page. Reasons are escaped plain text, since they can carry third-party output and `docs-drift` reads backticked text as citations.

8. **When `board` is red:** a repository was not measured, the control did not pass all five stages, or a repository with the same pin does worse than on the committed board: it is `stopped` at an earlier stage, or its `init` is `stopped` where it had passed. Being stopped is otherwise data. A regression is accepted by committing the new board. The workflow is not a landing gate.

9. **Time.** 1800 s for `init`, and 1800 s in total for the lights-out commands after it. The driver enforces both itself, because a step killed by `timeout-minutes` writes no row. An `init` that runs out is stopped with every container it started, so that the plane does not compete with it; the driver therefore refuses to run outside a GitHub runner.

10. **Safety.** `.github/workflows/real-repos.yml` runs weekly, on `workflow_dispatch`, and on a push to a branch other than `main` that touches its own files (a dispatch needs the file on the default branch). It never runs on `pull_request`.
    - `runs-on: ubuntu-latest` as a literal, never `SELF_RUNNER`. A test checks this. `./go ci`, which `self` may run on the self-hosted runner, tests the driver on fakes and never fetches a listed repository.
    - One matrix job per repository, `fail-fast: false`.
    - `permissions: contents: read`, checkout with `persist-credentials: false`, no secret, and no token in any step's environment (the wrapper forwards `GITHUB_TOKEN` when it is set).
    - Third-party output goes to a log file, never to the step's stdout, where it could carry workflow commands. `board` treats rows as data and checks every field.
    - Nothing is sent upstream: no issue, pull request or push.

11. **Accepted when** the `board` job of `real-repos.yml` is green on the landing branch and its stdout is the one line `GO: real-repos — 8/8 measured, control rolled back, <n> rolled back`, the two committed `docs/scoreboard/real-repos.*` files are byte-identical to that run's artifact, and `./go ci` and `./go demo` are green on the runners. `<n>` may be 0.

12. **Out of scope:** fixing init or anything else the run finds (M100), the PR gates on these repositories, model-backed roles, GCP, contacting upstream. Init's own baseline is the one place their tests run, because the product runs them there.

## Alternatives rejected

- **A patch per repository making `/` return 500.** It proves more, since the app's own code serves the error. But it is eight edits in four languages to redo at every pin, and none would be exercised until its repository reaches `release`. The control exercises the generic edit every week. At the proxy the two errors are the same.
- **A final stage with only the fault server.** The builder could skip the app's stages, so the canary would prove nothing about this repository's build.
- **Breaking the build or the start command.** It stops at publish or staging, never at the SLO.
- **Ending the run at a failed `init`.** Simpler, and closer to a user who stops there. But the later stages would stay unmeasured on real code, and M100 would learn only about `init`.
- **`--baseline-mode incremental`.** It would hide the failure of the default command, which M100 has to fix.
- **Plain `init` first, then `--engine`.** The first answer is known from the code for every toolchain image.
- **Calling a timeout infrastructure.** A baseline that never finishes would be "not measured" every week, and the board would hide it.
- **A bot branch or pull request, or a Pages page.** The first needs a write token in a workflow that runs third-party code. The second puts the board outside `docs/scoreboard/` and adds a renderer.
- **Extending `core/corpus.py` or `core/scoreboard.py`.** One is offline and engine-free by design, the other compares model providers. This is a workflow's helper, not product code, so it sits beside `.github/plan.sh`.

## Consequences

- **The one that will hurt:** the first board may show `init` failing on most rows and few rollbacks. That is the finding, but it is a poor page to show.
- A row that goes on after a failed `init` measures a path no document tells a user to take. The board says so.
- The committed board is as old as its last commit. It carries its date and run; the weekly result is in the run's summary.
- **A row can change with timing, not with code.** On podman, `up` writes the `localhost:5050` entry that lets it push to the plane's registry, but a podman API service that has already read its registry configuration does not read it again before it exits, after about 5 s idle. `init --engine` on a toolchain image leaves that service running, so an `up` right after it can fail its push with an empty 500: whoami rolled back in run 48495690933 and stopped at `up` in runs 48513933640 and 48520596214, on the same pin. An experiment on a runner reproduced it (run 48527269583). It is a lights-out defect, so the row says `stopped`, and M100 fixes it.
- Pins fix the source, not the build: base images, `npm install` and `apk` float. A red regression may come from upstream.
- **The first board** (run 48527862309): 8 of 8 measured, 1 rolled back, after an `init` that had failed. The control passed. whoami is the only `init` that passed.
- The board does not show that plain `init` refuses a toolchain image, nor that `up` needs a token with a GitHub `origin`. Both are handed to M100 here.
- The fault stage works on podman with `scratch` (whoami, run 48495690933) and on a Debian image. Distroless is not verified: go-httpbin stops at `init`.
- GitHub disables a schedule after 60 days without activity in a public repository.
- Golden rule: `./go demo` is untouched. No key, no GCP account.

| Number | Value | Provenance |
|---|---|---|
| Repositories | 8 | Owner's decision, 2026-12-10, within the plan's 5–10 |
| Cadence | weekly, `37 4 * * 1` | Weekly is the owner's decision; the minute is a choice, clear of the 03:23 and 03:41 runs |
| Budget per repository | 1800 s for `init`, 1800 s after it | Owner's decision, 2026-12-10; `workloads/plain` took 138 s for both (ADR 0140) |
| Stage hold, readiness | 60 s, 180 s | Unchanged (ADR 0013 §2; `READY_TIMEOUT` in the Makefile) |
