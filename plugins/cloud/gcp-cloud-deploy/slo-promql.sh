#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
#
# slo-promql.sh (gcp-cloud-deploy): prints the three queries verify/slo.sh runs,
# for the service being released (docs/adr/0157 §4, §5). With
# METRICS=managed-prometheus they read Cloud Run's own request metrics, which
# name a revision and not a version: this maps one to the other. With any
# other METRICS it prints slo.promql, for an application that exports
# OpenTelemetry metrics.
set -eu
# shellcheck disable=SC1007 # CDPATH= neutralisation
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
if [ "${METRICS:-}" != managed-prometheus ]; then
  exec cat "$here/slo.promql"
fi
# shellcheck source=/dev/null
. "$here/env.sh"
require_cli gcloud jq

window=${STAGE_SECONDS:-60}
case "$window" in ''|*[!0-9]*) fail "STAGE_SECONDS=$window is not a number of seconds" ;; esac
# Google samples every 60 s and shows a sample up to 120 s later; a rate needs
# two samples.
[ "$window" -ge 240 ] \
  || fail "STAGE_SECONDS=$window is too short for Cloud Run's metrics, which need 240 (docs/adr/0157 §5); profiles/l2.env sets 300"

svc=$(describe_service) || exit 1
state=$(traffic_state "$svc")
stable_rev=$(field "$state" stable)
canary_rev=$(field "$state" canary)
[ -n "$stable_rev" ] || fail "no stable revision serves traffic on $CLOUD_RUN_SERVICE"
stable=$(resolve_revision_version "$stable_rev") || exit 1
canary=""
[ -z "$canary_rev" ] || canary=$(resolve_revision_version "$canary_rev") || exit 1

only="monitored_resource=\"cloud_run_revision\",service_name=\"$CLOUD_RUN_SERVICE\",location=\"$GCP_REGION\",revision_name=~\"$stable_rev${canary_rev:+|$canary_rev}\""

# named QUERY: QUERY, by revision, with each revision's version on it.
named() {
  _q="label_replace($1, \"service_version\", \"$stable\", \"revision_name\", \"$stable_rev\")"
  [ -z "$canary_rev" ] || _q="label_replace($_q, \"service_version\", \"$canary\", \"revision_name\", \"$canary_rev\")"
  printf '%s\n' "$_q"
}

count="run_googleapis_com:request_count"
printf '# name: traffic\n'
named "sum by (revision_name) (rate($count{$only}[${window}s]))"
printf '\n# name: error_rate\n'
named "sum by (revision_name) (rate($count{$only,response_code=~\"5..\"}[${window}s])) / sum by (revision_name) (rate($count{$only}[${window}s]))"
printf '\n# name: latency_p95\n'
named "histogram_quantile(0.95, sum by (revision_name, le) (rate(run_googleapis_com:request_latencies_bucket{$only}[${window}s]))) / 1000"
