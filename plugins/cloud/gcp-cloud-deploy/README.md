# GCP Cloud Deploy + Cloud Run Delivery Plugin

External Delivery plugin (`DELIVERY=outside/gcp-cloud-deploy`, or natively `DELIVERY=cloud-deploy`) driving Google Cloud Deploy's automated canary and Cloud Run's traffic split via `gcloud`. [ADR 0157](../../../docs/adr/0157-the-gcp-delivery-as-documented.md) says why each verb does what it does.

> Contract-tested locally against stub CLIs; live cloud conformance requires your own cloud account via `./go delivery-conformance DELIVERY=outside/gcp-cloud-deploy ADAPTERS_PATH=...` with `WORKBENCH_FLAVOUR=cloud`, or `PROFILE=l2` (below). The stub `gcloud` follows Google's documentation. On 2027-01-01 it ran on a real project, and the delivery suite passed there, six cases of six: [ADR 0159](../../../docs/adr/0159-what-the-first-live-run-on-google-cloud-changed.md) has the measurements and what had to change.

## Setup

Stage Terraform and OIDC templates into `.crew/cloud/gcp-cloud-deploy/`:

```sh
./go cloud-setup CLOUD=gcp-cloud-deploy
```

Review `infra/main.tf`, `infra/variables.tf`, and `infra/outputs.tf`, then apply with your `billing_account` and repository identity. `public_service` has no default, so Terraform asks: `true` lets anyone on the internet call the service, which lights-out's health probe needs unless `APP_URL` names an address it can reach. The first apply creates the service with a placeholder image; Cloud Deploy owns its revisions and its traffic from then on, and Terraform leaves both alone. `deletion_protection` (default `true`) must be `false` before a `terraform destroy`.

## What your application must do

- Listen on `0.0.0.0`, on `container_port` (default `8000`, the same default as `WORKLOAD_PORT`). Cloud Run also passes the port as `PORT`. A service created before this variable existed keeps its port: change it with `gcloud run services update <service> --port=<port>`.
- Answer its health check on a path that does not end in `z`: Cloud Run keeps some of those for itself, and `/healthz` gets Google's 404. Say which in `workload.env`, for example `WORKLOAD_HEALTH_PROBE=http:/health`.
- Build for `linux/amd64`, the only platform Cloud Run runs. `REGISTRY=artifact-registry` asks for it. On an Apple computer that means emulation, where `uv sync` crashes: build on an amd64 machine, such as a CI runner, or install the exported requirements with `pip`.

## A release from your computer

```sh
export CLOUDSDK_AUTH_ACCESS_TOKEN="$(gcloud auth print-access-token --impersonate-service-account=<deployer_service_account>)"
./go release PROFILE=l2 FLAGS=flags-file STATE_STORE= TRACKER=file
```

It needs the settings below and a signing key ([oci-registry](../../../adapters/oci-registry/README.md)). `PROFILE=l2` alone expects flagd, Firestore and GitHub issues. `FLAGS=flags-file` reads the release freeze from a file, an empty `STATE_STORE` keeps the state on disk, and `TRACKER=file` writes tickets here instead of opening issues. Your account needs the Service Account Token Creator role on the deployer.

## What a release does

1. `deploy.sh` reads the live service and carries it over: service account, environment, secrets, limits, scaling and ingress stay as they are. Only the image and the version change. The new revision gets no traffic.
2. When the revision that serves was not released by this pipeline (the first release, or after a rollback), `deploy.sh` first releases that same revision, straight to `stable`. Cloud Deploy skips the canary phases of a target's first release, and would send the new version to everyone.
3. `shift.sh 5`, `25` and `100` advance one phase each, wait for it, then read the traffic back from Cloud Run.
4. `rollback.sh` moves the traffic first, then cancels the open rollout.

After 100%, the version before keeps the Cloud Run tag `previous`, so a rollback has somewhere to go. **While that tag is there, the next release starts by returning to the previous version.** When you are satisfied with a release, keep it:

```sh
gcloud run services update-traffic <service> --region=<region> --project=<project> --remove-tags=previous
```

## What it is judged on

- **Cloud Run's own metrics (`METRICS=managed-prometheus`)**: `slo-promql.sh` renders the three queries over `run.googleapis.com/request_count` and `request_latencies`, by revision. Nothing to export, no proxy to add. A stage must last at least 240 seconds, because Google samples every 60 seconds and shows a sample up to 120 seconds later: set `STAGE_SECONDS=300`, as `profiles/l2.env` does.
- **OpenTelemetry metrics of your application**: with any other `METRICS`, `slo.promql` reads `http_server_request_duration_seconds_*` joined to `target_info`.
- **An Envoy of yours in front of the service**: `SLO_PROMQL=plugins/cloud/gcp-cloud-deploy/slo-ingress.promql` reads `envoy_cluster_upstream_rq_*`. Cloud Run alone does not export these.

`SLO_PROMQL`, when set, always wins.

- **Remote Registry & Flags**: pair with `REGISTRY=artifact-registry`, or `REGISTRY=oci-registry` (`OCI_REGISTRY_REPO=europe-west1-docker.pkg.dev/<project>/<repo>/<service>`, see [oci-registry](../../../adapters/oci-registry/README.md)), and daemonless `FLAGS=flags-file` ([flags-file](../../../adapters/flags-file/README.md)) or `FLAGS=flags-http` ([flags-http](../../../adapters/flags-http/README.md)). See [ADR 0107](../../../docs/adr/0107-cloud-registry-flags-and-proxy-slos.md).

## Required environment variables

- `GCP_PROJECT` (or `GOOGLE_CLOUD_PROJECT`, must not be empty or `replace-me`)
- `GCP_REGION` (or `GOOGLE_CLOUD_LOCATION`)
- `CLOUD_DEPLOY_PIPELINE`

Optional: `CLOUD_DEPLOY_TARGET` (default `prod`), `CLOUD_RUN_SERVICE` (default `backend`), `CLOUD_DEPLOY_SOURCE_BUCKET` (the Terraform output `release_source_bucket`; without it gcloud wants to create a bucket, which the deployer may not), `CLOUD_DEPLOY_PHASE_TIMEOUT` (default `900` seconds for one phase), `GCP_AR_HOST`, `READY_TIMEOUT` (default `180`), `APP_URL` (the Terraform output `cloud_run_url`), `CANARY_URL`.

`gcloud` is not in the default workbench image. `./go` builds a second one with it, `workbench/cloud/Containerfile`, for `PROFILE=l2`, `PROFILE=l3` or `WORKBENCH_FLAVOUR=cloud`. Only there does it pass these variables and the token in.

## Authentication and security

- Keyless OIDC only via Workload Identity Federation (`ci/github-oidc.yml`, `ci/gitlab-oidc.yml`). `./go` hands the container one short-lived token, `CLOUDSDK_AUTH_ACCESS_TOKEN`, and never your gcloud configuration.
- `env.sh` refuses `GOOGLE_APPLICATION_CREDENTIALS` and refuses static credential files (`*.json` service account keys, `*.pem`, `.aws/credentials`) inside `$WORKLOAD`.
- Three identities. The deployer releases: Cloud Deploy releaser, Cloud Run developer, Artifact Registry writer, Monitoring viewer, and the right to act as the other two. The executor is what Cloud Deploy runs as: job runner, Cloud Run developer, Artifact Registry reader. The runtime account runs the service. The Compute Engine default account is not used.
- A monthly `google_billing_budget` (default `50` USD) alerts at `50%` and `100%`. It does not stop spending.

## Read-only investigator (opt-in)

The Terraform also creates `<service_name>-investigator`, a service account for `./go investigate` ([ADR 0141](../../../docs/adr/0141-sre-plugin-investigation-source.md)). It is not the deployer. It holds three viewer roles and nothing else: Logs Viewer (`logging.viewer`), Cloud Run Viewer (`run.viewer`) and Cloud Deploy Viewer (`clouddeploy.viewer`). `logging.viewer` reads every non-data-access log in the project, and the investigation sends what it reads to the model provider.

- `investigator_members` (default empty) lists the principals that may mint a short-lived token for it, through the Service Account Token Creator role, for example `["user:you@example.com"]`.
- The same Workload Identity pool may use it from `github_repository`, through a Workload Identity User binding.
- The output `investigator_service_account` is its email.

Mint a token as in the README at the repository root. In CI, use the auth action with `token_format: access_token` and the investigator as `service_account`, and write the token to the file `INVESTIGATE_TOKEN_FILE` names. Never create a key for it.

## Conformance

See [ADR 0104](../../../docs/adr/0104-cloud-delivery-plugins-and-outside-conformance.md) and [ADR 0058](../../../docs/adr/0058-outside-adapters-and-other-cis-as-surfaces.md). Run live against your GCP project:

```sh
export CLOUDSDK_AUTH_ACCESS_TOKEN="$(gcloud auth print-access-token --impersonate-service-account=<deployer_service_account>)"
./go delivery-conformance PROFILE=l2 FLAGS=flags-file STATE_STORE= CONFORMANCE_GOOD_VERSION=<a version the kill switch does not name>
```

It releases several times and waits for every phase. The service must already serve a version of your application, not the placeholder. `FLAGS=flags-file` writes a file on your computer, which a service on Cloud Run does not read: `CONFORMANCE_GOOD_VERSION` is the healthy version the suite promotes instead of turning the kill switch off (ADR 0159 §5). The promotion asks the profile's model for its brief, so the model's key (`GEMINI_API_KEY`) must be in `.env` or in the environment.
