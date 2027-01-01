#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
#
# ready.sh (gcp-cloud-deploy): verifies Cloud Deploy target, Cloud Run service
# Ready=True, and HTTP health probe. Silent on exit 0; 1 stderr line on exit 1.
set -eu
# shellcheck disable=SC1007 # CDPATH= neutralisation
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
# shellcheck source=/dev/null
. "$here/env.sh"
require_cli gcloud jq curl

probe=${WORKLOAD_HEALTH_PROBE:-http:/healthz}
case "$probe" in
  http:/*) probe_path=${probe#http:} ;;
  *) probe_path=/healthz ;;
esac

start=$(date +%s)
svc_state="absent"
check_url=""
code=none
while :; do
  if gcloud deploy targets describe "$CLOUD_DEPLOY_TARGET" \
      --delivery-pipeline="$CLOUD_DEPLOY_PIPELINE" \
      --region="$GCP_REGION" --project="$GCP_PROJECT" --format=json >/dev/null 2>&1 \
     && svc_json=$(gcloud run services describe "$CLOUD_RUN_SERVICE" \
      --region="$GCP_REGION" --project="$GCP_PROJECT" --format=json 2>/dev/null); then
    svc_state=$(printf '%s' "$svc_json" | jq -r '[.status.conditions[]? | select(.type == "Ready") | .status] | first // "Unknown"')
    svc_url=$(printf '%s' "$svc_json" | jq -r '.status.url // empty')
    check_url=${APP_URL:-$svc_url}
    if [ "$svc_state" = "True" ] && [ -n "$check_url" ]; then
      code=$(curl -sS -o /dev/null -w '%{http_code}' --connect-timeout 5 --max-time 10 "$check_url$probe_path" 2>/dev/null) || :
      case "$code" in 2??|3??) exit 0 ;; esac
    fi
  fi
  [ $(( $(date +%s) - start )) -lt "$READY_TIMEOUT" ] || break
  sleep "$CLOUD_DEPLOY_POLL_INTERVAL"
done
hint=""
case "$code" in
  401|403) hint="; the service wants a login: set public_service = true in the Terraform, or APP_URL to an address lights-out can reach (docs/adr/0157 §7)" ;;
  404)
    case "$probe_path" in
      *z) hint="; Cloud Run keeps paths that end in z for itself: answer on another and set WORKLOAD_HEALTH_PROBE, for example http:/health" ;;
    esac ;;
esac
printf 'ready: gcp-cloud-deploy not ready after %ss (service %s Ready=%s url=%s http=%s)%s\n' \
  "$READY_TIMEOUT" "$CLOUD_RUN_SERVICE" "$svc_state" "${check_url:-none}" "$code" "$hint" >&2
exit 1
