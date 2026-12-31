#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
#
# deploy.sh (gcp-cloud-deploy): stages <image> as <version> at canary weight 0
# (docs/adr/0157 §2). The service is carried over as it is: Cloud Run keeps
# nothing of the previous revision that the manifest leaves out. On a target
# whose last rollout is not the revision that serves, that revision is
# released first, or Cloud Deploy would skip the canary phases and send this
# version to everyone.
set -eu
version=${1:?usage: deploy.sh <version> <image>}
image=${2:?usage: deploy.sh <version> <image>}
# shellcheck disable=SC1007 # CDPATH= neutralisation
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
# shellcheck source=/dev/null
. "$here/env.sh"
require_cli gcloud jq

case "$image" in
  localhost:*/*|localhost/*) fail "Cloud Run cannot pull $image; use REGISTRY=artifact-registry" ;;
  *.*/*) full_image=$image ;;
  *) full_image="$GCP_AR_HOST/$GCP_PROJECT/$image" ;;
esac

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

cat > "$tmp/skaffold.yaml" <<EOF
apiVersion: skaffold/v4beta7
kind: Config
metadata:
  name: $CLOUD_RUN_SERVICE
manifests:
  rawYaml:
    - service.yaml
deploy:
  cloudrun: {}
EOF

# manifest SERVICE_JSON VERSION: the service to apply (JSON is YAML). What the
# platform writes is dropped, by the list of gcloud's own exporter
# (command_lib/run/printers/export_printer.py, 596.0.0) plus the keys Cloud
# Deploy and Knative add. No traffic: Cloud Deploy's. No revision name: Cloud
# Run's. The version is an annotation, since a label takes no dots.
manifest() {
  printf '%s' "$1" | jq --arg name "$CLOUD_RUN_SERVICE" --arg v "$2" "$JQ_INGRESS"'
    def ours: . as $k
      | (["run.googleapis.com/client-name", "run.googleapis.com/client-version", "run.googleapis.com/creatorEmail",
          "run.googleapis.com/lastModifierEmail", "run.googleapis.com/operation-id"] | index($k)) == null
        and ($k | test("^(serving\\.knative\\.dev|client\\.knative\\.dev|cloud\\.googleapis\\.com|deploy\\.cloud\\.google\\.com|skaffold\\.dev)/") | not)
        and $k != "app.kubernetes.io/managed-by";
    def kept: (. // {}) | with_entries(select(.key | ours));
    def meta: {annotations: ((.annotations | kept) + {"lights-out.version": $v}), labels: (.labels | kept)};
    {apiVersion: "serving.knative.dev/v1", kind: "Service",
     metadata: ({name: $name} + (.metadata | meta)),
     spec: (.spec | del(.traffic) | .template |= {
       metadata: ((.metadata // {}) | meta),
       spec: (.spec | (.containers | ingress) as $i
         | .containers[$i].image = "app"
         | .containers[$i].env = ([.containers[$i].env[]? | select(.name != "APP_VERSION")] + [{name: "APP_VERSION", value: $v}]))})}
  '
}

# release PREFIX VERSION IMAGE FIRST_PHASE: one release from $tmp, and in $rel
# and $rollout what it started. An empty FIRST_PHASE is the pipeline's own.
release() {
  slug=$(printf '%s' "$2" | tr '[:upper:]' '[:lower:]' | tr -cd 'a-z0-9-' | cut -c1-16 | sed 's/-*$//')
  rel="$1-$(date -u +%Y%m%d%H%M%S)-${slug:-v}"
  gc "creating release $rel" deploy releases create "$rel" \
    --delivery-pipeline="$CLOUD_DEPLOY_PIPELINE" --source="$tmp" --images="app=$3" \
    --annotations="lights-out.version=$2" ${4:+"--initial-rollout-phase-id=$4"} \
    ${CLOUD_DEPLOY_SOURCE_BUCKET:+"--gcs-source-staging-dir=gs://$CLOUD_DEPLOY_SOURCE_BUCKET/source"} \
    --format=json >/dev/null || return 1
  made=$(rollouts "$rel") || return 1
  rollout=$(printf '%s' "$made" | jq -r 'last | .id // empty')
  [ -n "$rollout" ] || {
    printf 'deploy-gcp-cloud-deploy: release %s created no rollout\n' "$rel" >&2
    return 1
  }
}

svc=$(describe_service) || exit 1
stable_rev=$(field "$(traffic_state "$svc")" stable)
[ -n "$stable_rev" ] || fail "no revision serves traffic on $CLOUD_RUN_SERVICE; the first release needs one to compare with"
all=$(rollouts -) || exit 1
[ "$(printf '%s' "$all" | jq "$JQ_OPEN"'any(.[]; open)')" = false ] \
  || fail "a rollout is still open on $CLOUD_DEPLOY_TARGET and this one would wait behind it; run rollback.sh first"

released=$(printf '%s' "$all" | jq -r '
  [.[] | select(.state == "SUCCEEDED")] | sort_by(.deployEndTime // .createTime) | last
  | .metadata.cloudRun.revision // "" | split("/") | last // ""')
if [ "$released" != "$stable_rev" ]; then
  rev=$(describe_revision "$stable_rev") || exit 1
  serving=$(revision_version "$rev") || fail "revision $stable_rev says no version"
  serving_image=$(printf '%s' "$rev" | jq -r "$JQ_INGRESS"'.status.imageDigest // (.spec.containers | .[ingress].image)')
  printf '%s' "$svc" | jq --argjson r "$rev" '.spec.template = {metadata: ($r.metadata | {annotations, labels}), spec: $r.spec}' > "$tmp/serving.json"
  manifest "$(cat "$tmp/serving.json")" "$serving" > "$tmp/service.yaml"
  rm -f "$tmp/serving.json"
  release base "$serving" "$serving_image" stable || exit 1
  wait_phase "$rel" "$rollout" stable || exit 1
  now=$(describe_service) || exit 1
  stable_rev=$(field "$(traffic_state "$now")" stable)
fi

manifest "$svc" "$version" > "$tmp/service.yaml"
why=""
if ! release rel "$version" "$full_image" "" || ! wait_phase "$rel" "$rollout" canary-0; then
  why=told
else
  now=$(describe_service) || exit 1
  state=$(traffic_state "$now")
  if [ "$(field "$state" stable)" != "$stable_rev" ] || [ -z "$(field "$state" canary)" ] || [ "$(field "$state" weight)" != 0 ]; then
    why="after canary-0 the canary is $(field "$state" canary) at $(field "$state" weight) and $(field "$state" stable) serves, want 0 and $stable_rev"
  fi
fi
if [ -n "$why" ]; then
  gc "returning traffic to $stable_rev" run services update-traffic "$CLOUD_RUN_SERVICE" \
    --to-revisions="$stable_rev=100" --remove-tags=canary,previous --format=json >/dev/null 2>&1 || :
  sh "$here/rollback.sh" 2>/dev/null || :
  [ "$why" = told ] || fail "$why; rolled back"
  exit 1
fi
