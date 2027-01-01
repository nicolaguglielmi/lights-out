# Native Cloud Deploy + Cloud Run Delivery Adapter (`DELIVERY=cloud-deploy`)

Native L2/L3 `Delivery` port adapter (`profiles/l2.env`, `profiles/l3.env`) delegating Cloud Deploy (automated canary, [ADR 0157](../../docs/adr/0157-the-gcp-delivery-as-documented.md)) and Cloud Run revision management to [gcp-cloud-deploy](../../plugins/cloud/gcp-cloud-deploy/README.md).

> Contract-tested in CI (`ci/tests/test_managed_cloud_conformance.py`) against a stateful stub `gcloud` that follows Google's documentation; live Cloud Deploy rollouts require your own GCP project, keyless OIDC identity, and `./go delivery-conformance PROFILE=l2`.

## Required configuration

- `GCP_PROJECT` (or `GOOGLE_CLOUD_PROJECT`, must not be empty or `replace-me`)
- `GCP_REGION` (or `GOOGLE_CLOUD_LOCATION`)
- `CLOUD_DEPLOY_PIPELINE`

Optional: `CLOUD_DEPLOY_TARGET` (default `prod`), `CLOUD_RUN_SERVICE` (default `backend`), `CLOUD_DEPLOY_SOURCE_BUCKET`, `CLOUD_DEPLOY_PHASE_TIMEOUT` (default `900`), `GCP_AR_HOST`, `READY_TIMEOUT` (default `180`), `APP_URL`, `CANARY_URL`, `WORKLOAD_HEALTH_PROBE` (default `http:/healthz`, which Cloud Run does not serve: set a path that does not end in `z`).

## Verbs

- `ready.sh`: verifies Cloud Deploy target, Cloud Run service readiness, and HTTP health probe.
- `status.sh`: emits exact 3-key JSON `{"stable": "...", "canary": ... , "weight": 0..100}`.
- `deploy.sh <version> <image>`: carries the live service over with `<image>` and `<version>`, at weight `0`; releases the serving revision first when the pipeline has not.
- `shift.sh <5|25|100>`: advances the Cloud Deploy rollout one phase, waits for it, and reads the canary weight back from Cloud Run.
- `canary-url.sh`: prints the direct canary revision tag URL.
- `rollback.sh`: returns `100%` of the traffic to stable, then cancels the open rollout. Idempotent.
- `slo-promql.sh`: with `METRICS=managed-prometheus`, the three SLO queries over Cloud Run's own metrics; with any other, `slo.promql`.
- `slo.promql`: OTel app SLO queries (`traffic`, `error_rate`, `latency_p95`) with `target_info`.
