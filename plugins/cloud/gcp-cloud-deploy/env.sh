#!/bin/sh
# shellcheck disable=SC2034 # variables here are consumed by sourcing verb scripts
# SPDX-License-Identifier: Apache-2.0
#
# gcp-cloud-deploy env.sh: validates Cloud Run / Cloud Deploy settings and
# refuses static credentials in env or $WORKLOAD. Sourced by plugin verbs.
set -eu

# The verb that sources this file, for its one stderr line.
verb=${0##*/}
verb=${verb%.sh}

GCP_PROJECT=${GCP_PROJECT:-${GOOGLE_CLOUD_PROJECT:-}}
GCP_REGION=${GCP_REGION:-${GOOGLE_CLOUD_LOCATION:-}}
CLOUD_DEPLOY_PIPELINE=${CLOUD_DEPLOY_PIPELINE:-}
CLOUD_DEPLOY_TARGET=${CLOUD_DEPLOY_TARGET:-prod}
CLOUD_RUN_SERVICE=${CLOUD_RUN_SERVICE:-backend}
GCP_AR_HOST=${GCP_AR_HOST:-${GCP_REGION}-docker.pkg.dev}
READY_TIMEOUT=${READY_TIMEOUT:-180}
CLOUD_DEPLOY_POLL_INTERVAL=${CLOUD_DEPLOY_POLL_INTERVAL:-1}
# Seconds one Cloud Deploy phase, or the closing of a rollout, may take
# (docs/adr/0157 §3: a decision, until a live run measures it).
CLOUD_DEPLOY_PHASE_TIMEOUT=${CLOUD_DEPLOY_PHASE_TIMEOUT:-900}
CLOUD_DEPLOY_SOURCE_BUCKET=${CLOUD_DEPLOY_SOURCE_BUCKET:-}

if [ -z "$GCP_PROJECT" ] || [ "$GCP_PROJECT" = "replace-me" ]; then
  printf 'gcp-cloud-deploy: GCP_PROJECT (or GOOGLE_CLOUD_PROJECT) is empty or placeholder\n' >&2
  exit 1
fi
if [ -z "$GCP_REGION" ]; then
  printf 'gcp-cloud-deploy: GCP_REGION (or GOOGLE_CLOUD_LOCATION) is empty\n' >&2
  exit 1
fi
if [ -z "$CLOUD_DEPLOY_PIPELINE" ]; then
  printf 'gcp-cloud-deploy: CLOUD_DEPLOY_PIPELINE is empty\n' >&2
  exit 1
fi

if [ -n "${GOOGLE_APPLICATION_CREDENTIALS:-}" ]; then
  printf 'gcp-cloud-deploy: GOOGLE_APPLICATION_CREDENTIALS is set; use keyless OIDC Workload Identity instead of static JSON keys\n' >&2
  exit 1
fi

check_no_static_creds() {
  _wl=${WORKLOAD:-}
  [ -n "$_wl" ] && [ -d "$_wl" ] || return 0
  _found=$(find "$_wl" -maxdepth 4 \
    \( -name .git -o -name node_modules -o -name .venv -o -name __pycache__ \) -prune -o \
    -type f \( \
      -path '*/.aws/credentials' -o -path '*/.aws/config' -o \
      -name '*credentials*.json' -o -name '*service-account*.json' -o -name '*service_account*.json' -o \
      -name '*-key.json' -o -name '*.pem' -o -name '*.p12' -o -name '*.pfx' -o \
      -name 'hcloud-token*' -o -name '*kubeconfig*' \
    \) -print 2>/dev/null | head -n 1 || true)
  if [ -n "$_found" ]; then
    printf 'gcp-cloud-deploy: static credential file refused in WORKLOAD: %s\n' "$_found" >&2
    exit 1
  fi
  _json_hit=$(find "$_wl" -maxdepth 4 \
    \( -name .git -o -name node_modules -o -name .venv -o -name __pycache__ \) -prune -o \
    -type f -name '*.json' ! -name 'package-lock.json' -print 2>/dev/null | while IFS= read -r _jf; do
      if grep -Eq '"type"[[:space:]]*:[[:space:]]*"service_account"|"private_key_id"[[:space:]]*:|"client_secret"[[:space:]]*:|"clientSecret"[[:space:]]*:|"aws_secret_access_key"[[:space:]]*:' "$_jf" 2>/dev/null; then
        printf '%s\n' "$_jf"
        break
      fi
    done || true)
  if [ -n "$_json_hit" ]; then
    printf 'gcp-cloud-deploy: static credential JSON file refused in WORKLOAD: %s\n' "$_json_hit" >&2
    exit 1
  fi
}

check_no_static_creds

require_cli() {
  for _tool in "$@"; do
    command -v "$_tool" >/dev/null 2>&1 || {
      _hint=""
      [ "$_tool" != gcloud ] || _hint=" (./go brings it with PROFILE=l2 or WORKBENCH_FLAVOUR=cloud)"
      printf 'gcp-cloud-deploy: %s is not on PATH%s\n' "$_tool" "$_hint" >&2
      exit 1
    }
  done
}

# fail MESSAGE: a verb's one stderr line, and exit 1.
fail() {
  printf '%s-gcp-cloud-deploy: %s\n' "$verb" "$*" >&2
  exit 1
}

# gc WHAT ARGS...: one gcloud call. gcloud writes progress on stderr even
# when it succeeds, so its stderr is kept and becomes one line on failure.
gc() {
  _what=$1
  shift
  _err=$(mktemp)
  if gcloud "$@" --region="$GCP_REGION" --project="$GCP_PROJECT" --quiet 2>"$_err"; then
    rm -f "$_err"
    return 0
  fi
  _why=$(tr '\n' ' ' <"$_err" | cut -c1-500)
  rm -f "$_err"
  printf '%s-gcp-cloud-deploy: %s failed: %s\n' "$verb" "$_what" "${_why:-gcloud gave no reason}" >&2
  return 1
}

describe_service() {
  gc "reading Cloud Run service $CLOUD_RUN_SERVICE" run services describe "$CLOUD_RUN_SERVICE" --format=json
}

# traffic_state SERVICE_JSON: {stable, canary, weight, marked} by revision
# name (docs/adr/0157 §3). A revision's share is the sum of its entries: a
# tag is an entry of its own, with no percent. The canary is the revision
# tagged `canary`; after a promotion, the one that serves while another is
# tagged `previous`. marked says that either tag is there.
traffic_state() {
  printf '%s' "$1" | jq -c '
    (.status.traffic // []) as $t
    | def share($r): [$t[] | select(.revisionName == $r) | .percent // 0] | add // 0;
      def tagged($n): [$t[] | select(.tag == $n) | .revisionName] | first;
      def serving($not): [$t[] | .revisionName | select(. != null and . != $not)] | unique
        | map({r: ., p: share(.)} | select(.p > 0)) | max_by(.p) | .r?;
      tagged("canary") as $c | tagged("previous") as $p
    | (if $c != null then {stable: serving($c), canary: $c}
       elif $p != null then {stable: $p, canary: serving($p)}
       else {stable: serving(null), canary: null} end)
    | . + {weight: (if .canary == null then 0 else share(.canary) end), marked: ($c != null or $p != null)}'
}

# field JSON KEY: one key of traffic_state, empty for null.
field() { printf '%s' "$1" | jq -r --arg k "$2" '.[$k] | if . == null then "" else . end'; }

describe_revision() {
  gc "reading Cloud Run revision $1" run revisions describe "$1" --format=json
}

# The container that takes the requests: the one with ports, else the first.
JQ_INGRESS='def ingress: (map(has("ports")) | index(true)) // 0;'

revision_version() {
  printf '%s' "$1" | jq -er "$JQ_INGRESS"'
    (.spec.containers // []) as $c | ($c[$c | ingress] // {}) as $i
    | .metadata.annotations["lights-out.version"]
      // ([$i.env[]? | select(.name == "APP_VERSION") | .value] | first)
      // ($i.image | split("@")[1] // (split(":") | last))'
}

# resolve_revision_version REVISION: the version it was released as.
resolve_revision_version() {
  _rev_json=$(describe_revision "$1") || return 1
  revision_version "$_rev_json" || {
    printf '%s-gcp-cloud-deploy: revision %s says no version\n' "$verb" "$1" >&2
    return 1
  }
}

# rollouts RELEASE: this target's rollouts, oldest first; RELEASE is - for
# every release of the pipeline. The order gcloud lists them in is not said.
rollouts() {
  _all=$(gc "listing rollouts of $CLOUD_DEPLOY_PIPELINE" deploy rollouts list --release="$1" \
    --delivery-pipeline="$CLOUD_DEPLOY_PIPELINE" --format=json) || return 1
  printf '%s' "$_all" | jq -c --arg t "$CLOUD_DEPLOY_TARGET" '
    [.[] | select(.targetId == $t)
     | . + {id: (.name | split("/") | last), release: (.name | split("/") | .[index("releases") + 1])}]
    | sort_by(.createTime)'
}

JQ_OPEN='def open: .state | IN("PENDING", "PENDING_APPROVAL", "PENDING_RELEASE", "IN_PROGRESS", "CANCELLING");'

# wait_phase RELEASE ROLLOUT PHASE: until PHASE has succeeded. A phase that
# ends any other way, a rollout that closes before it, or the time running
# out is one stderr line and exit 1.
wait_phase() {
  _deadline=$(( $(date +%s) + CLOUD_DEPLOY_PHASE_TIMEOUT ))
  while :; do
    _ro=$(gc "reading rollout $2" deploy rollouts describe "$2" --release="$1" \
      --delivery-pipeline="$CLOUD_DEPLOY_PIPELINE" --format=json) || return 1
    _phase=$(printf '%s' "$_ro" | jq -r --arg p "$3" '[.phases[]? | select(.id == $p) | .state] | first // "absent"')
    _state=$(printf '%s' "$_ro" | jq -r '.state // "unknown"')
    [ "$_phase" != SUCCEEDED ] || return 0
    case "$_phase:$_state" in
      FAILED:*|ABORTED:*|SKIPPED:*|*:FAILED|*:CANCELLED|*:CANCELLING|*:HALTED|*:APPROVAL_REJECTED|*:SUCCEEDED)
        printf '%s-gcp-cloud-deploy: phase %s of rollout %s is %s, the rollout %s: %s\n' "$verb" "$3" "$2" \
          "$_phase" "$_state" "$(printf '%s' "$_ro" | jq -r '.failureReason // "no reason given"' | tr '\n' ' ')" >&2
        return 1 ;;
    esac
    [ "$(date +%s)" -lt "$_deadline" ] || {
      printf '%s-gcp-cloud-deploy: phase %s of rollout %s is still %s after %ss\n' "$verb" "$3" "$2" \
        "$_phase" "$CLOUD_DEPLOY_PHASE_TIMEOUT" >&2
      return 1
    }
    sleep "$CLOUD_DEPLOY_POLL_INTERVAL"
  done
}
