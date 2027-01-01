# ADR 0157 — The Google Cloud delivery as Google documents it: a canary that starts at 0 %, a rollback that moves traffic first, and Cloud Run's own metrics

- Status: accepted (written on 2026-12-31 after a review against the documentation; the owner accepted it the same day, the tag `previous` of §3 included; first run on Google Cloud on 2027-01-01: [ADR 0159](0159-what-the-first-live-run-on-google-cloud-changed.md) §8 answers the questions below)
- Date: 2026-12-31
- Milestone: M119
- Amends:
  - [ADR 0027](0027-l2-on-gcp-terraform-and-cloud-deploy.md) §3 and §4: the pipeline, the verb mapping and the first deployment (§1, §2, §3).
  - [ADR 0104](0104-cloud-delivery-plugins-and-outside-conformance.md) and [ADR 0128](0128-managed-l2-l3-cloud-adapters-and-live-conformance.md): what the stub `gcloud` must do for the contract tests to count (§8).
  - [ADR 0107](0107-cloud-registry-flags-and-proxy-slos.md): on Google Cloud the default SLO queries are Cloud Run's, not Envoy's (§4).
  - [ADR 0028](0028-workbench-cloud-image-split.md) §1 and §2, never built until now: `workbench/cloud/Containerfile` holds gcloud and not terraform (§6).
  - [ADR 0057](0057-the-stepped-way-in.md) §8: `./go doctor --level l2` lists the cloud toolchain as lacking only in a tree without that file (§6).

## Context

`plugins/cloud/gcp-cloud-deploy` passes its tests and has never run on Google Cloud. Preparing that run, the plugin was read against the documentation and against the source of gcloud 596.0.0 (2026-12-31). It would not have completed a release:

1. The pipeline's custom canary stops at 25 %. Google requires a last phase named `stable` at 100 %.
2. Cloud Deploy starts a rollout's first phase by itself, so `deploy.sh` would land at 5 %, while the port says a deploy lands at 0 (ADR 0013 §4). On a target's first release Cloud Deploy skips the canary phases, so that release would take all the traffic unjudged.
3. The Cloud Run service refuses unauthenticated requests, so every probe gets a 403.
4. The pipeline runs as the default Compute Engine account, to which the Terraform grants nothing.
5. gcloud is not in the image `./go` runs, and `./go` does not pass it the pipeline's settings.
6. No metric reaches the queries. Cloud Run does not export Prometheus metrics by itself, so `verify/slo.sh` would answer "no traffic" and roll back every canary.
7. The service manifest `deploy.sh` writes has an image and one variable. Cloud Run keeps nothing of the previous revision that the manifest leaves out, so the runtime account, the environment, the secrets, the limits and the ingress setting would be lost.

The tests did not see any of this because the stub `gcloud` did what the scripts expected: an instant advance, a canary at 0, an instant rollback.

Documented facts the decisions rest on:

- `canaryDeployment.percentages` accepts 0 ("each integer n is 0 <= n < 100"). The phases are `canary-<n>`, then `stable`. `canaryRevisionTags` tags the canary "while the canary phase is in progress".
- `gcloud deploy rollouts advance` and `releases create` return before the phase has run. A phase ends as `SUCCEEDED`, `FAILED`, `ABORTED` or `SKIPPED`.
- `gcloud deploy targets rollback` creates a rollout. With another one in progress on the target, a new rollout is `PENDING`: "waiting for an earlier Rollout(s) to complete on this Target".
- Cloud Run's request metrics are "sampled every 60 seconds. After sampling, data is not visible for up to 120 seconds". They are readable in PromQL on the endpoint `managed-prometheus` already uses, with a mandatory `monitored_resource` selector.

## Decision

1. **The pipeline is an automated canary at 0, 5 and 25 %.** `canary_deployment { percentages = [0, 5, 25] }` with automatic traffic control and `canary_revision_tags = ["canary"]`; `stable` is implicit. 5 and 25 are the launchpad's stages (ADR 0013 §4), a constraint. The port's four verbs and the staging DAST scan stay as they are.
2. **`deploy.sh` carries the service forward and never sends an unjudged version to users.**
   - The manifest is the service's current one, as `gcloud run services describe` returns it, with the image, `APP_VERSION` and the `lights-out.version` annotation replaced. What the platform writes is dropped, by the list gcloud's own exporter uses. There is no traffic stanza and no revision name: Cloud Deploy owns the first, Cloud Run the second. The version is no longer a label: Google Cloud labels accept no dots.
   - When the last successful rollout is not the revision that serves (the first release ever, or the first after a promotion was rolled back), `deploy.sh` first releases the serving revision's own image and configuration straight to `stable` (`--initial-rollout-phase-id=stable`). Then the canary has something to be compared with, and its phases are not skipped.
   - It returns when `canary-0` has succeeded and the revision that served before still has all the traffic. Otherwise it rolls back and fails. With a rollout still open on the target it refuses to start: the new one would wait behind it.
3. **`shift.sh` waits, `rollback.sh` does not queue.**
   - `shift.sh` advances the rollout in progress, waits for the phase to end, then reads the traffic back. A phase is given 900 seconds (`CLOUD_DEPLOY_PHASE_TIMEOUT`). Provenance: a decision, to be replaced by a measurement on the first live run.
   - `rollback.sh` first sends all the traffic to the stable revision with `gcloud run services update-traffic`, then cancels every rollout still open on the target and waits for them to close, then reads the traffic again, because a job already running may have moved it. `targets rollback` is not used.
   - After `shift.sh 100` the previous revision keeps the tag `previous`, set before the last advance so that a phase which lands after a timeout finds it there. While it does, `status.sh` answers `{stable: previous, canary: released, weight: 100}` and `rollback.sh` returns to it. This is what Argo Rollouts and Flagger do here (ADR 0051 §3, ADR 0095 §3): a person closes the promotion, by removing the tag with the command in the plugin's README. **Until they do, the next release starts by returning to the previous version**, because the launchpad opens with a rollback at every level.
4. **The verdict reads Cloud Run's own request metrics.** With `METRICS=managed-prometheus` the plugin renders the three queries for the service being released, from `run.googleapis.com/request_count` and `request_latencies`, and maps each revision to its version. No agent, sidecar or application change is needed.
   - This is a new optional file in a Delivery adapter, `slo-promql.sh`, like `canary-url.sh`: it prints the three named queries. `verify/slo.sh` and `production-readiness` use `SLO_PROMQL` first, then this file, then `slo.promql`. A static file cannot do it: the metrics carry a revision's name, not its version.
   - With any other `METRICS`, it prints `slo.promql` unchanged, so an application that exports OpenTelemetry metrics works as before.
5. **A stage lasts as long as the metrics need.** The query window is `STAGE_SECONDS`. `slo-promql.sh` refuses less than 240: 60 s of sampling, up to 120 s before a sample is visible, and 60 s more because a rate needs two samples (provenance: Google's documented figures). `profiles/l2.env` and `l3.env` set 300 (provenance: a decision, one more sample than the minimum). L0 and L1 keep 60.
6. **gcloud arrives with the profile that needs it.** `workbench/cloud/Containerfile` is the workbench plus gcloud, copied from Google's image at the digest `adapters/gemini-cli/Containerfile` already pins. `WORKBENCH_FLAVOUR=cloud` in a profile, or in the environment for a run at another profile, makes `./go` build and use it, and only then does `./go` pass the pipeline's settings and the short-lived access token, by name. Terraform stays out: no script here runs it. A clone that runs the demo downloads nothing more.
7. **Terraform creates what the pipeline needs.**
   - An executor account, separate from the deployer: `clouddeploy.jobRunner`, `run.developer`, `artifactregistry.reader`, and permission to act as the runtime account only. The deployer may act as the executor.
   - The deployer also gets `monitoring.viewer`, to read the metrics of §4. The investigator still does not (ADR 0141 §4).
   - An Artifact Registry repository, and a private bucket for release sources, so the deployer needs no storage role on the project.
   - `public_service`, a boolean **without a default**: the person who applies says whether the service answers anyone on the internet. With `false`, lights-out's probes need an `APP_URL` they can reach.
   - Terraform ignores later changes to the service's template and traffic, which are the pipeline's.
8. **The stub follows the documentation.** One stateful `gcloud` stub, shared by the tests, with asynchronous phases, queued rollouts, skipped canary phases on a first release, a tag that goes away at `stable`, and a revision that holds only what the manifest says. Unknown commands and flags fail. CI also validates the Terraform against the provider's schema.

## What only a live run can say

- That `canary-0` leaves the serving revision at 100 % on Cloud Run. The documentation allows the percentage and does not describe the phase. `deploy.sh` checks it and fails closed.
- That a rollout waiting for an advance can be cancelled at once.
- Whether a phase keeps a Cloud Run tag it did not set. `shift.sh 100` sets `previous` before the advance and again after the phase if it is gone.
- How long a phase takes, and how soon traffic moves after `update-traffic`.
- That rolling back leaves Cloud Deploy able to start the next canary; §2's extra release is there for the case where it is not.

ADR 0141 and ADR 0128 keep their status until then.

## Alternatives rejected

- **A custom canary with a `canary-0` phase:** the documentation states the 0 range for the automated canary and not for the custom one.
- **Changing the port so a deploy may land at 5 %:** it removes the staging scan at every level to suit one vendor.
- **`targets rollback`:** it waits behind the rollout it should undo, then runs a deploy. A bad canary would keep its traffic for minutes.
- **Treating `stable` as final, so a rollback after it does nothing:** a person who presses rollback after promoting expects the old version back.
- **A Prometheus sidecar or OpenTelemetry in the application:** more to run and pay for, and it asks for a change in a repository lights-out only judges.
- **gcloud in the base workbench:** 368 MB (measured at M7, ADR 0028) on every clone, for a tool L0 never runs.
- **`public_service` with a default:** `true` would open a service nobody meant to open; `false` would fail later, at the first probe, far from the choice.

## Consequences

- A release at L2 takes at least 10 minutes of stages (two of 300 s) plus Cloud Deploy's own jobs. A second release waiting for the first gives up after 900 s (`RELEASE_TRAIN_TIMEOUT_S`), which is now less than one release; at L2 releases do not queue.
- The first release, and the first after a promotion was rolled back, run one more rollout.
- `deploy.sh` depends on `gcloud run services describe` returning the whole service. A field Cloud Run adds and refuses on write would break a release at `canary-0`, before any traffic.
