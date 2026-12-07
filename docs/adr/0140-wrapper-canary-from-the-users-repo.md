# ADR 0140 — The canary from the wrapper: release the commit you are on

- Status: accepted
- Note (2026-12-07): accepted on the first green `wrapper-canary` run; see the amendment below.
- Date: 2026-12-06
- Milestone: M98
- Builds on: [ADR 0013](0013-launchpad-canary-verify-rollback-at-l0.md), [ADR 0025](0025-release-artefact-build-sign-verify.md), [ADR 0037](0037-attach-a-repository.md), [ADR 0098](0098-verify-from-the-proxy.md), [ADR 0100](0100-init-drafts-the-plane-half.md), [ADR 0105](0105-plane-and-workflow-from-wrapper.md)

## Context

Every wrapper plane verb re-attaches the committed HEAD of the current directory and runs `make <verb> WORKLOAD=.attached` (ADR 0105 §3). `lights-out up` publishes `APP_TAG=sha-<HEAD>` as stable. A user then commits a change and runs `lights-out release`: `CANARY_TAG` defaults to `sha-<new HEAD>`, which nothing has built, SBOM-attested, signed or pushed, so the launchpad stops at `verify.sh` with `NO-GO: launchpad — unsigned image`. `publish` is not a wrapper verb. Only the repository's own demos plant a canary, with `make publish TAG=… WORKLOAD=<dir>`. The main use, releasing my commit as a canary, does not work from the wrapper, and no live wrapper `up` + `release` has ever run. Plane verbs are tested only against fake engines.

## Decision

1. **The launchpad publishes the HEAD it was asked to release.** In `core/launchpad_cmd.py`, after the status and freeze checks: when `verify.sh <CANARY_TAG>` fails and `CANARY_TAG` equals `APP_TAG` (the tag of the workload's checked-out HEAD), it runs `adapters/$REGISTRY/publish.sh <CANARY_TAG>`, which builds, attests the SBOM, signs and pushes. Its stdout is captured, so the one-line contract holds. It then verifies again. A failure at either step is a launchpad NO-GO, as today. So `git commit && lights-out release` works, and `./go release` on an attached repository works too.
2. **A signed tag is never rebuilt.** If `verify.sh` passes, the launchpad deploys the verified digest as it is. An explicit `CANARY_TAG` that is not `APP_TAG` is never built: an absent or unsigned image there is still `NO-GO: launchpad — unsigned image` (ADR 0025 §6, delivery-conformance case 5).
3. **The stable is not released as its own canary.** `make up` writes the tag it published to `.crew/stable-tag`. The launchpad refuses, before any build or deploy, when `CANARY_TAG` equals that tag and `WORKLOAD_KILL_SWITCH` is empty. The refusal is one line saying the HEAD is the stable that `up` published, and to commit a change or `git switch` to the branch to release. With a kill switch, the same image under another version can behave differently, which is what `demo-rollback` relies on (ADR 0013 §6), so that case is still allowed.
4. **A branch is released with `git switch <branch>`.** No `REF=` key: attach already clones the checked-out HEAD (ADR 0037). Uncommitted changes are never released, and attach already warns about them.
5. **`CANARY_VERSION` is unchanged.** It defaults to the contract's value (`0.2.0-canary` in init's draft, ADR 0100), and `CANARY_VERSION=` overrides it. The image digest in the release record identifies the build.
6. **The live proof** is a new job, `wrapper-canary`, in `.github/workflows/stranger.yml`. It runs on podman on `ubuntu-latest` and uses the same `plan` gating as its sibling jobs. Before the clock starts, the job installs podman and enables its socket, clones the pushed commit, builds the wheel and the full image `localhost/lights-out:dev` (`./go package`), and copies `workloads/plain` without `.lights-out/` into a fresh git repository outside the clone. Then it **deletes the clone**. The user side is one step, with `LIGHTS_OUT_IMAGE=localhost/lights-out:dev` standing in for the unpublished image:
   - `uv tool install` the wheel;
   - `lights-out init`, then copy and commit the draft;
   - `lights-out up`;
   - `lights-out release` on the unchanged HEAD: exit 1 and the step-3 refusal;
   - a commit that makes `/` return 500 (the edit in `broken.patch`, made inline);
   - `lights-out release`: exit 1, exactly one stdout line starting `NO-GO: launchpad — ` that names `error_rate` and `rolled back`; the release record's last verdict starts with `NO-GO: slo — error_rate `; `weights.canary` on the plane's delivery admin port is `0`;
   - `lights-out smoke`: exit 0.

   The job is a workflow, not a gate. It asserts on the wrapper's own one-line outputs.
7. **The 30-minute threshold.** The user-side step, from install to automatic rollback, must finish within 30 minutes. This is the **owner's decision** (M98 framing, 2026-12-06), not a measurement. It is enforced by `timeout-minutes: 30` on that single step. The step also prints its measured elapsed seconds to the job summary. The first green runs' times are recorded here as an amendment.
8. **Out of scope:** a real OSS corpus and scoreboard (M99), fixing init's refusals (M100), L2/L3 registries, and the GitHub end-to-end of ADR 0043 §5. If `lights-out init` refuses on `workloads/plain`, M98 stops and reports it. It does not hand-write the contract.

## Alternatives rejected

- **A `publish` wrapper verb run first:** two commands for one intent. Forgetting the first gives the very failure being fixed. It also means a new verb in two allowlists, completions and parity tests.
- **`REF=<branch|sha>` on release:** a 30th allowlisted key and a checkout inside attach, for what `git switch` already does.
- **Publish in `package/entrypoint.sh`:** fixes only the wrapper, not `./go release` on an attached repository. The entrypoint does not know `REGISTRY`.
- **Publish in the Makefile `release` prelude:** it would build after `load.sh` starts and before the freeze check, and it could not be unit-tested offline the way `launchpad_cmd.py` is.
- **Always rebuild, or publish whenever verify fails:** a retry would get a new digest under the same tag, and an explicit tag's unsigned image would be silently replaced with a build of HEAD.
- **Refuse stable == canary unconditionally:** breaks `demo-rollback` and `demo-seam`, which deliberately release the stable image under a kill-switch-targeted version.
- **Default `CANARY_VERSION` to the tag:** changes a frozen contract key (ADR 0138) and the version the demo flags target.
- **`workloads/minimal` as the user repository:** it needs a flags daemon at startup and has no `/`, so init's drafted smoke and load fail. `workloads/plain` is stdlib only and already the uninstrumented proof (ADR 0098 §8). An inline repository would be a third untested workload.
- **The job in `package.yml`, or a scheduled run against PyPI and ghcr:** `package.yml` runs docker, not the reference engine. The published 1.0.0 lacks this change, so a scheduled run would be red by construction. The published variant follows the release that ships M98.

## Consequences

- `release` can now include a full image build, SBOM and signature before staging. A slow build looks like a hung release, and `load.sh` (started by the Makefile) sends traffic to the stable meanwhile.
- A tag that verifies is frozen until `down` (zot has no volume). A non-hermetic build keeps its first bytes.
- `.crew/stable-tag` is a second record of the stable, next to `status.sh`. After a promote, or on an L2 delivery, it can diverge, and the refusal is only as good as that file.
- The wrapper's plane path has never run live. Expect the first runs to find defects (rootless socket, host-mirrored platform). They are fixed in M98, each with a test.
- Every full push to `stranger.yml` pays for one more full-image build plus a plane. Not measured yet.
- Golden rule: `./go demo` keeps working. Its tags verify, so the launchpad never publishes, and its workloads have a kill switch, so the refusal never applies. No key, no GCP account.

| Number | Value | Provenance |
|---|---|---|
| User-side budget | 30 min | Owner's decision, M98 framing, 2026-12-06; measured 138 s on the first green run (amendment below) |
| Stage hold | 60 s | Unchanged, `STAGE_SECONDS` (ADR 0013 §2) |

## Amendment (2026-12-07): the first live runs

The first `wrapper-canary` run (stranger.yml run 47812001081, on podman, `ubuntu-latest`) failed at `lights-out up` and found two defects the fake-engine tests could not see. Both are fixed in M98, each with a regression test:

- **Rootless podman could not push to the plane's Zot.** `./go up` writes the `localhost:5050` insecure-registry entry (ADR 0025, amended 2026-09-20); the wrapper's `up` did not. It now writes the same entry, inside the podman machine where there is one, else in the user's own `registries.conf.d`.
- **The TCP readiness probe never ran under the wrapper.** The compose `probe` service runs `WORKBENCH_IMAGE`, which under the wrapper is the full image, and that image's entrypoint took `python3` for an unknown command: `up` on an uninstrumented workload failed its readiness in 3 s. `envoy-canary`'s `ready.sh` and `deploy.sh` now pass `--entrypoint python3`.

The second run (stranger.yml run 47814208815, at 99596cb) was green. The user-side step took **138 s** against the 1800 s budget: install 0 s (the wheel was built before the clock), `init` 28 s (baseline 20/28 mutants, 26 s), `up` 33 s, the stable refused in 2 s, `release` 73 s (build, SBOM, signature and push of the broken commit, staging, the NO-GO at 5% after the 60 s hold, the rollback), `smoke` 2 s. The image build before the clock took 44 s. One run is not a distribution: the budget stays the owner's 30 minutes, and later runs' times are in each run's summary.

