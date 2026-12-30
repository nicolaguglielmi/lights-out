# ADR 0143 — What the first real-repository board found, and the smallest fix for each

- Status: accepted
- Date: 2026-12-11
- Milestone: M100
- Amended by [ADR 0146](0146-observed-port-and-image-inputs.md) (2026-12-21): with an engine, `init` observes the port that a Dockerfile does not declare (§6); a file the Dockerfile copies and git does not hold, such as `target/`, can come from the contract's optional `image-inputs.sh` (§8 and its rejected alternative)
- Amended by [ADR 0147](0147-sampled-baseline-over-the-repositorys-own-code.md) (2026-12-21): inside the same 900 s, the default baseline scores a uniform sample of mutants fixed before the run, over the repository's own code (§2)
- Amended by [ADR 0150](0150-a-suite-that-runs-no-test-says-so.md) (2026-12-26): §1 gains a fifth reason, `the suite runs no test: <evidence>`, when a runner finds no test on its clean run (Python: exit 5; Java: fresh JUnit reports that count 0); §5's npm placeholder, still not fixed, now has that reason of its own
- Amended by [ADR 0154](0154-a-first-suite-proposed-as-a-ticket.md) (2026-12-30): lights-out still writes no test on its own; on `no-tests` `init` also writes a ticket into the contract that proposes a first suite, which nothing starts
- Amended by [ADR 0156](0156-python-without-a-lockfile.md) (2026-12-30): §5's "No uv.lock: no fix" and the rejected alternative "drafting a lockfile" are reversed; init resolves a lock into the contract, never the repository's tree, and the deps gate says it judges a lock lights-out resolved
- Amends: [ADR 0042](0042-gates-anywhere-init-and-the-toolchain-contract.md) §2 and §6 (python3 in the throwaway image; init without a baseline), [ADR 0100](0100-init-drafts-the-plane-half.md) (the drafted port), [ADR 0113](0113-zero-copy-init-apply-and-incremental-baseline.md) (the default baseline has a time limit), [ADR 0043](0043-github-code-host-and-attached-release.md) and [ADR 0101](0101-origin-remote-as-codehost.md) (`ready.sh` without a token), [ADR 0142](0142-real-repository-corpus-and-coverage-scoreboard.md) (a fourth `init` result)

## Context

The first board (run 48527862309): 8 measured, 1 rolled back, 1 `init` passed. Its logs and the code show three more things.

- **The one `init` that passed wrote a gate that cannot refuse.** whoami's baseline is 0 (0 of 19 mutants killed). The mutation gate passes a score of at least `MUTATION_BASELINE - MUTATION_MARGIN`, here -0.10.
- **The Go scope misses the code.** `_find_go_scope` takes `pkg/`, `internal/`, `cmd/`, then the first subdirectory, and the root last. On whoami that is `grpc/`, two generated files, while the program is at the root. On go-httpbin it would be `internal/`, two test helpers, while the server is in `httpbin/`. A change outside the scope is `GO` by absence of subject.
- **An empty baseline already fails closed.** `core/gates/mutation.py` answers `NO-GO: mutation — MUTATION_BASELINE is empty` as soon as a range adds or changes a line in the scope, and `GO`, nothing run, when it does not. The contract check accepts an empty value.

Two repositories cannot reach the rollback unedited. swagger-petstore's Dockerfile copies `target/`, which its `.gitignore` excludes. httpbin's adds a `requirements.txt` that only its CI generates. lights-out builds the committed HEAD, so neither image can be built.

## Decision

1. **init hands over a draft without a baseline, and says so.** When the toolchain started but gave no usable baseline, init leaves `MUTATION_BASELINE` empty, writes the reason in its provenance comment, runs the contract check and exits 0 (the owner's decision, 2026-12-11, as is counting a score not above `MUTATION_MARGIN` as no baseline):

   `GO: init — <stack>, draft in <path>, no mutation baseline: <reason>; the mutation gate refuses every change under <scope> until one is measured; copy …`

   - The reasons: the suite does not pass or runs no test, the run failed, no mutants, out of time (§2), or a score not above `MUTATION_MARGIN`, which could refuse nothing.
   - Still NO-GO: a repository init cannot draft, no engine socket, a toolchain image that does not build (exit 125), a draft that fails the contract check. The socket refusal now names `--engine`, which stays opt-in (ADR 0108).
   - The gate's verdict does not change. Its line gains the way out: `MUTATION_BASELINE is empty: no baseline was measured; run init again once the suite runs`.
   - On an attached repository the gate leaves the contract directory out of its diff. Otherwise, with scope `.`, the change that brings the baseline would be refused for not having one.

2. **The default baseline stops after 900 s.** init runs `MUTATION_CMD` under `timeout`, inside the toolchain, so nothing is left running. The reason then names the two ways on: `--baseline-mode incremental`, or `--baseline-mode full`, which given explicitly has no limit. No partial score is ever written. `./go mutation-baseline` has no limit.

3. **python3 in the throwaway toolchain image.** Seven stacks' runners need it (java, kotlin, dotnet, php, ruby, rust, swift), and the Maven image init drafts has none. When the contract's `runners/` holds a `.py` file, the generated Containerfile installs python3 with apt, before `COPY`, if the image lacks it. Without apt or root the build goes on, and the runner says python3 is missing, as today.

   The image is built from what git tracks or would track, plus the contract directory, in a copy, and not from the workload's root. A repository's own `.dockerignore` is for its app's image: go-httpbin's `.*` dropped `.lights-out/` from the toolchain's, and the mutation run found no runner (the board's first run, 2026-12-11). When git's `.gitignore` also covers the contract, init's line says to commit it with `git add -f .lights-out`.

4. **pytest where the project declares it.** If `pytest` is not in `project.dependencies` or a default group (`dev`, or `tool.uv.default-groups`), but is in another dependency group or an extra, the drafted commands are `uv run --locked --group <g> pytest …` or `--extra <e>`. `uv run` installs only the default groups.

5. **What init refuses.**
   - **go.mod without go.sum:** accepted when go.mod has no `require` directive. Go writes no go.sum for a module with no dependencies, so "run `go mod tidy`" could not be followed. With any `require`, the refusal stays. The deps gate is unchanged: it scans go.mod and never reads go.sum, so the pull request that adds the first dependency is scanned.
   - **Go scope: `.`, the module.** A Go module is every package below its go.mod. Both runners already skip tests, `vendor/`, `testdata/` and dot directories. The owner's decision (2026-12-11).
   - **JavaScript without `src/` or `lib/`:** the scope is the directory of package.json's `main`, or of `index.js`, npm's default, if that file is committed. Otherwise the refusal stays. With scope `.` the runners leave out tests, `node_modules` and the contract directory, and ignore changed files that are not JavaScript. TypeScript is unchanged: its `main` is normally build output.
   - **npm's placeholder test script: no fix.** `npm test` fails because the project says it has no tests. Another command would be a suite that passes on nothing.
   - **No uv.lock: no fix.** The deps gate needs pinned versions (ADR 0015 §5), and the refusal names the command.

6. **The port comes from the Dockerfile only.** `detect_container` resolves `$VAR`, `${VAR}` and `${VAR:-default}` in `EXPOSE` from the `ENV` and `ARG` defaults of the same stage and the stages it is built from, as the Dockerfile format defines. A variable it cannot resolve is not a port. Manifests and compose files are not read.

   When the TCP probe runs out of time, the probe container, already on the plane's network, tries every port of `backend` once, and `ready.sh` ends with one of:
   - `…tcp:8000 not ready after 180s; the container listens on 9898: set WORKLOAD_PORT=9898 and WORKLOAD_HEALTH_PROBE=tcp:9898 in .lights-out/workload.env and commit`
   - `…; the container listens on no port the plane can reach`

   It needs nothing from the image, so it works on `scratch`. `up` never switches port by itself: the contract is what was committed.

7. **`up` waits once after writing the registry entry.** In `lights-out` and `go`, only when the `localhost:5050` file has just been written, sleep 6 s before the next engine call. podman's API service exits after 5 s without a connection and reads the entry when it starts again. The "wrote" line adds what to do if another client keeps the service alive: restart it.

8. **`up` builds, then starts.** `compose build`, then `compose up -d`. A failed build says that an image did not build, that the error is above, and that lights-out builds the committed HEAD, so a file git does not hold is not there. The line about ports stays for a failed start.

9. **A GitHub or GitLab `origin` no longer stops `up`.** Today attach writes `CODE_HOST=github` to `.crew/remote.env`, which overrides the profile; `up` starts the whole plane, then fails at `adapters/github/ready.sh` for lack of `GITHUB_TOKEN`. With no token, `ready.sh` (github, and gitlab in remote mode) now prints one line, that tickets and pull requests will need it, and exits 0 with no network call. A token that is refused still fails. Every other verb still refuses without one. `wrapper-canary` gets a github.com `origin` and no token, to prove it.

10. **The board keeps its meaning.** `init` gets a fourth result, `no-baseline`: exit 0 with an empty `MUTATION_BASELINE`. It is shown with its reason and is **not** counted as an `init` that passed, so §1 cannot raise that number. The infrastructure patterns are also applied to it, since an outage can now hide behind an exit 0.

## Alternatives rejected

- **init stays NO-GO without a baseline.** It protects nothing more, since the gate refuses either way, and it tells a project without tests that a usable draft failed.
- **A default baseline, 0, or a score from the mutants finished in time.** Each is a number nobody measured.
- **Incremental by default.** It limits files, not time: podinfo's suite takes about 12 s per mutant.
- **The port from `containerPort` or compose `ports`.** A manifest describes one deployment, and nothing ties it to this Dockerfile. A wrong guess costs the same 180 s and looks like evidence.
- **Reading `/proc/net/tcp` in the app's container.** `scratch` and distroless have nothing to read it with.
- **Writing the registry entry at `init --engine`.** It changes the engine's configuration for a command that pushes nothing, and does not help a service already running.
- **Retrying the push, or restarting the podman service.** A retry hides other push failures; a restart can cut off someone else's build.
- **Building `target/` for the user, or drafting a lockfile.** lights-out would be judging files the repository does not have.

## Consequences

- **The one that will hurt:** `GO: init` no longer means the mutation gate is usable. With scope `.` and no baseline, even a change to the README is refused, because the gate looks at paths, not languages. The line says "every change under `.`", and `next` already points at the missing baseline.
- Scope `.` makes Go baselines slower, so more of them will end at the time limit, and a documentation change runs the suite once to find no mutant.
- Contracts already committed keep their scope, runners and baseline, a baseline of 0 included.
- On an image without python3, the gates run on that image plus its distribution's python3, and need the network the first time.
- `workloads/minimal-java` committed `MUTATION_BASELINE=1.0` as a decision, on an image where its runner could not start. Measured by M100 on a runner, it was 0/6: `CalcTest` was a `main()`, so `mvn test` ran no test. It is now a JUnit 5 test with the boundary cases, and it measures 6/6 killed, score 1.0.
- §7 rests on a race seen on Linux. A podman machine was not tested.
- Golden rule: `./go demo` still needs no key and no account. It goes through §7 (6 s, once per machine) and §8.

| Number | Value | Provenance |
|---|---|---|
| Default baseline limit | 900 s | The owner's decision (2026-12-11): the plan's 15 minutes (§2); it also fits the board's 1800 s for `init` |
| Wait after writing the entry | 6 s | podman's default `service_timeout`, 5 s (containers.conf), plus 1 s, the owner's decision (2026-12-11) |
| Lowest usable baseline | above `MUTATION_MARGIN` | Arithmetic on the gate's own rule; no new number |
| Rollbacks required | 5 | The owner's decision (2026-12-11), from the predictions below |

## Acceptance

On the landing branch, the `board` job of `real-repos.yml` prints `GO: real-repos — 8/8 measured, control rolled back, <n> rolled back` with `<n>` at least 5, and the committed `docs/scoreboard/real-repos.*` files are that run's artifact. In it:

- only httpbin is stopped at `init`, and no `init` is `over-budget`;
- podinfo's line names port 9898, and petstore's says that an image did not build.

`./go ci`, `./go demo` and `wrapper-canary` are green on the runners. Each rule above has a test written from this ADR, including: a go.mod with `require` and no go.sum is refused; an empty baseline is NO-GO on a changed line in the scope; a timed-out run leaves the key empty.

The table is a **prediction**, except where a run is named.

| Repository | `init` | After `init` | Why |
|---|---|---|---|
| whoami | passed or no-baseline | **rolled back** | §7; it rolled back in run 48495690933 |
| podinfo | no-baseline, out of time | stopped at `up` | No `EXPOSE`; §6 names the port, nobody edits the draft. Not counted |
| go-httpbin | passed or no-baseline | **rolled back** | §5; literal `EXPOSE 8080`. Its release stage has never run |
| uv-docker-example | no-baseline, no tests | **rolled back** | It already does (run 48527862309) |
| pypiserver | passed or no-baseline | **rolled back** | §6 gives 8080; §4 lets the suite start |
| httpbin | refused, no uv.lock | not run | No fix, and its image cannot be built. Not counted |
| docker-http-https-echo | no-baseline, placeholder test | **rolled back** | §5 and §6 give a draft on 8080 |
| swagger-petstore | passed or no-baseline | stopped at `up` | Needs `target/`. Not counted |

A predicted rollback that does not happen is reported here with its reason. The target does not move to fit the run.
