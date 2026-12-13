#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
#
# The gemini-cli harness's read-only investigation on Google Cloud
# (docs/adr/0141 §1, §4, §5, §7), the workbench side; core/investigate_cmd.py
# runs it. In order: refuses outside Google Cloud before reading any key;
# checks the model, the key, the coordinates and the token file; asks
# Google (projects.testIamPermissions, the token on curl's stdin) whether
# the token can write, and refuses if it can; opens the egress proxy to
# the provider and the three read APIs; runs one headless turn in the
# gemini-cli-investigate service with the token mounted read-only and the
# shim's record directory mounted where only the shim writes; then writes
# OUT/final.md and OUT/run.json from the transcript, as run.sh does, and
# refuses if the key or the token reached any artefact. Adapter convention
# (docs/adr/0012 §6): silent on success, one stderr line and exit 1.
set -eu
: "${INCIDENT_FILE:?INCIDENT_FILE not set}"
: "${OUT:?OUT not set}"
: "${COMMANDS_DIR:?COMMANDS_DIR not set}"
: "${THINKING:?THINKING not set}"
: "${MAX_TURNS:?MAX_TURNS not set}"
: "${TIMEOUT_S:?TIMEOUT_S not set}"
: "${TOKEN_BUDGET:?TOKEN_BUDGET not set}"
me=harness-gemini-cli-investigate

# Google Cloud only, decided before any key or token is read (§7.3).
case "${DELIVERY:-}" in
  cloud-deploy|outside/gcp-cloud-deploy) ;;
  *)
    printf '%s: DELIVERY=%s is not on Google Cloud; the investigation reads Cloud Logging, Cloud Run and Cloud Deploy with a viewer identity and runs only with DELIVERY=cloud-deploy or outside/gcp-cloud-deploy (docs/adr/0141)\n' "$me" "${DELIVERY:-}" >&2
    exit 1
    ;;
esac

[ "${MODEL_PROVIDER:-}" = gemini ] || { printf '%s: MODEL_PROVIDER=%s is not gemini; this harness runs gemini only (docs/adr/0041 §2)\n' "$me" "${MODEL_PROVIDER:-}" >&2; exit 1; }
[ -n "${MODEL:-}" ] || { printf '%s: MODEL is empty; set the exact model id in the profile or .env (docs/adr/0040 §1)\n' "$me" >&2; exit 1; }
case "${GEMINI_API_KEY:-}" in
  ""|replace-me) printf '%s: MODEL_PROVIDER=gemini needs a real GEMINI_API_KEY in .env (see .env.example)\n' "$me" >&2; exit 1 ;;
esac

# The coordinates, as plugins/cloud/gcp-cloud-deploy/env.sh reads them.
GCP_PROJECT=${GCP_PROJECT:-${GOOGLE_CLOUD_PROJECT:-}}
GCP_REGION=${GCP_REGION:-${GOOGLE_CLOUD_LOCATION:-}}
CLOUD_RUN_SERVICE=${CLOUD_RUN_SERVICE:-backend}
CLOUD_DEPLOY_PIPELINE=${CLOUD_DEPLOY_PIPELINE:-}
case "$GCP_PROJECT" in ""|replace-me) printf '%s: GCP_PROJECT (or GOOGLE_CLOUD_PROJECT) is empty or a placeholder\n' "$me" >&2; exit 1 ;; esac
[ -n "$GCP_REGION" ] || { printf '%s: GCP_REGION (or GOOGLE_CLOUD_LOCATION) is empty\n' "$me" >&2; exit 1; }
[ -n "$CLOUD_DEPLOY_PIPELINE" ] || { printf '%s: CLOUD_DEPLOY_PIPELINE is empty\n' "$me" >&2; exit 1; }
export GCP_PROJECT GCP_REGION CLOUD_RUN_SERVICE CLOUD_DEPLOY_PIPELINE

# The identity (§4): a short-lived access token for the investigator
# service account, minted by the user outside lights-out; never a key file,
# never ADC.
[ -z "${GOOGLE_APPLICATION_CREDENTIALS:-}" ] || { printf '%s: GOOGLE_APPLICATION_CREDENTIALS is set; the investigation takes only a short-lived token in INVESTIGATE_TOKEN_FILE, never a key file (docs/adr/0141 §4)\n' "$me" >&2; exit 1; }
tok=${INVESTIGATE_TOKEN_FILE:-}
[ -n "$tok" ] || { printf '%s: INVESTIGATE_TOKEN_FILE is not set; write a token for the investigator service account to a file under .crew/, e.g. gcloud auth print-access-token --impersonate-service-account=<investigator> > .crew/investigate-token (docs/adr/0141 §4)\n' "$me" >&2; exit 1; }
[ -f "$tok" ] && [ -s "$tok" ] || { printf '%s: INVESTIGATE_TOKEN_FILE=%s is not a non-empty file\n' "$me" "$tok" >&2; exit 1; }
tok=$(CDPATH='' cd -- "$(dirname -- "$tok")" && pwd)/$(basename -- "$tok")

# The pre-flight (§4): the token must hold none of these write permissions.
# CONFORMANCE_IAM_URL is the conformance suite's seam, honoured only with
# CONFORMANCE=1, as MODEL_BASE_URL is (docs/adr/0041 §7).
iam_url=https://cloudresourcemanager.googleapis.com
[ "${CONFORMANCE:-}" = 1 ] && [ -n "${CONFORMANCE_IAM_URL:-}" ] && iam_url=$CONFORMANCE_IAM_URL
writes='["run.services.update","clouddeploy.releases.create","artifactregistry.repositories.uploadArtifacts","iam.serviceAccounts.actAs","resourcemanager.projects.setIamPolicy","logging.sinks.create","monitoring.dashboards.update"]'
granted=$(printf 'Authorization: Bearer %s\n' "$(tr -d '\r\n' < "$tok")" \
  | curl -fsS --max-time 30 -H @- -H 'Content-Type: application/json' \
      --data "{\"permissions\": $writes}" \
      "$iam_url/v3/projects/$GCP_PROJECT:testIamPermissions" 2>/dev/null) \
  || { printf '%s: the pre-flight permission check on project %s failed; is the token current (one hour) and for this project? (docs/adr/0141 §4)\n' "$me" "$GCP_PROJECT" >&2; exit 1; }
held=$(printf '%s' "$granted" | jq -r '(.permissions // []) | join(", ")' 2>/dev/null) \
  || { printf '%s: the pre-flight permission check answered something that is not JSON\n' "$me" >&2; exit 1; }
[ -z "$held" ] || { printf '%s: the token can write (%s); mint it for the investigator service account, which only reads (docs/adr/0141 §4)\n' "$me" "$held" >&2; exit 1; }

# shellcheck disable=SC1007
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
thinking_key="GEMINI_$(printf '%s' "$THINKING" | tr '[:lower:]' '[:upper:]')"
GEMINI_THINKING_LEVEL=$(grep "^${thinking_key}=" "$here/thinking.env" | head -n1 | cut -d= -f2)
[ -n "$GEMINI_THINKING_LEVEL" ] || { printf '%s: %s has no %s= line (docs/adr/0040 §2)\n' "$me" "$here/thinking.env" "$thinking_key" >&2; exit 1; }
export GEMINI_THINKING_LEVEL

endpoint=${MODEL_BASE_URL:-}
gemini_base_url=${endpoint:-https://generativelanguage.googleapis.com}
provider_hosts=$(grep '^EGRESS=' "$here/conformance.env" | head -n1 | cut -d= -f2-)
sh core/egress.sh "$provider_hosts logging.googleapis.com:443 run.googleapis.com:443 $GCP_REGION-run.googleapis.com:443 clouddeploy.googleapis.com:443" || exit 1

# The conformance suite's stand-in for the real gcloud binary behind the
# shim (docs/adr/0141 §9), honoured only with CONFORMANCE=1.
set --
if [ "${CONFORMANCE:-}" = 1 ] && [ -n "${CONFORMANCE_GCLOUD:-}" ]; then
  set -- -v "$CONFORMANCE_GCLOUD:/opt/google-cloud-sdk/bin/gcloud:ro"
fi

source="sre-plugin@$(grep '^COMMIT=' "$here/investigate/sre-plugin/PIN" | cut -d= -f2 | cut -c1-12)"
mkdir -p "$OUT" "$COMMANDS_DIR"
rm -f "$OUT/stop"
input_sha256=$(sha256sum "$INCIDENT_FILE" | cut -d' ' -f1)
start=$(date +%s)
container_rc=0
docker-compose --profile crew run --rm --build \
  -e CREW_OUT=/crew/investigation/out \
  -e CREW_INCIDENT=/crew/investigation/incident.json \
  -e MAX_TURNS -e TIMEOUT_S -e TOKEN_BUDGET \
  -e MODEL -e GEMINI_THINKING_LEVEL \
  -e GOOGLE_GEMINI_BASE_URL="$gemini_base_url" \
  -e GCP_PROJECT -e GCP_REGION -e CLOUD_RUN_SERVICE -e CLOUD_DEPLOY_PIPELINE \
  -v "$OUT:/crew/investigation/out" \
  -v "$INCIDENT_FILE:/crew/investigation/incident.json:ro" \
  -v "$COMMANDS_DIR:/var/log/crew-commands" \
  -v "$tok:/run/secrets/gcp-access-token:ro" \
  "$@" \
  gemini-cli-investigate >&2 || container_rc=$?
duration=$(( $(date +%s) - start ))

stopped=$(cat "$OUT/stop" 2>/dev/null || true)
if [ "$stopped" != TOKEN_BUDGET ] && [ "$container_rc" -ne 0 ]; then
  reason="gemini exited $container_rc"
  case "$container_rc" in
    124) reason="over TIMEOUT_S ($TIMEOUT_S s)" ;;
    53) reason="over MAX_TURNS ($MAX_TURNS)" ;;
    *)
      err=$(jq -rs '[.[] | select(.type == "result" and .status == "error")] | last | (.error.message // empty)' \
        "$OUT/transcript.jsonl" 2>/dev/null || true)
      [ -n "$err" ] && reason="$reason: $err"
      ;;
  esac
  printf '%s: %s\n' "$me" "$reason" >&2
  exit 1
fi

# The final answer and the stats, read as run.sh reads them (the shapes
# are the pinned CLI's, verified there).
response=$(jq -rs '
    . as $arr
  | ([$arr[] | select(.type == "tool_use" or .type == "tool_result")] | length) as $n
  | if $n == 0 then
      [$arr[] | select(.type == "message" and .role == "assistant") | .content] | join("")
    else
      ($arr | to_entries | map(select(.value.type == "tool_use" or .value.type == "tool_result")) | last | .key) as $lastToolIdx
      | [$arr[($lastToolIdx + 1):][] | select(.type == "message" and .role == "assistant") | .content] | join("")
    end
  ' "$OUT/transcript.jsonl" 2>/dev/null || true)
stats=$(jq -cs '[.[] | select(.type == "result")] | last | .stats // {}' "$OUT/transcript.jsonl" 2>/dev/null) || stats='{}'
turns=$(jq -rs '[.[] | select(.type == "message" and .role == "user")] | length' "$OUT/transcript.jsonl" 2>/dev/null) || turns=null
model_served=$(printf '%s' "$stats" | jq -r '(.models // {}) | to_entries | max_by(.value.total_tokens // 0) | .key // "unknown"')
printf '%s' "$stats" | jq \
  --arg harness gemini-cli --arg provider "$MODEL_PROVIDER" --arg model "$model_served" --arg thinking "$THINKING" \
  --arg source "$source" --argjson turns "$turns" --arg insha "$input_sha256" \
  --argjson duration "$duration" --argjson exitCode "$container_rc" --arg endpoint "$endpoint" \
  '{harness: $harness, provider: $provider, model: $model, thinking: $thinking, source: $source, turns: $turns,
    tokens: ({input: (.input_tokens // null), output: (.output_tokens // null), total: (.total_tokens // null)}
             + (if .cached == null then {} else {cached: .cached} end)),
    duration_s: $duration, exit_code: $exitCode, input_sha256: $insha}
    + (if $endpoint == "" then {} else {endpoint: $endpoint} end)' > "$OUT/run.json"
if [ "$stopped" = TOKEN_BUDGET ]; then
  printf '%s: over TOKEN_BUDGET (%s)\n' "$me" "$TOKEN_BUDGET" >&2
  exit 1
fi
[ -n "$response" ] || { printf '%s: no trailing assistant message after the last tool call\n' "$me" >&2; exit 1; }
printf '%s\n' "$response" > "$OUT/final.md"

# No credential in what is kept (docs/adr/0017 §3): the key or the token.
for secret in "$GEMINI_API_KEY" "$(tr -d '\r\n' < "$tok")"; do
  if grep -rFl -- "$secret" "$OUT" "$COMMANDS_DIR" >/dev/null 2>&1; then
    printf '%s: a credential appears in the run artefacts under %s; refusing to admit the run\n' "$me" "$OUT" >&2
    exit 1
  fi
done
