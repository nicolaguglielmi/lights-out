#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
#
# rollback.sh (gcp-cloud-deploy): all traffic back to the stable revision, and
# no rollout left open (docs/adr/0157 §3). The traffic moves first, on Cloud
# Run itself: `targets rollback` would wait behind the rollout it should undo.
# Idempotent: with no canary, no promotion to return from and no open rollout
# it changes nothing.
set -eu
# shellcheck disable=SC1007 # CDPATH= neutralisation
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
# shellcheck source=/dev/null
. "$here/env.sh"
require_cli gcloud jq

svc=$(describe_service) || exit 1
state=$(traffic_state "$svc")
stable_rev=$(field "$state" stable)
[ -n "$stable_rev" ] || fail "no stable revision to return to on $CLOUD_RUN_SERVICE"

to_stable() {
  gc "returning traffic to $stable_rev" run services update-traffic "$CLOUD_RUN_SERVICE" \
    --to-revisions="$stable_rev=100" --remove-tags=canary,previous --format=json >/dev/null
}

[ "$(field "$state" marked)" = false ] || to_stable || exit 1

# Close what is open, or the next release waits behind it. A refused cancel is
# not judged here: the list below is.
deadline=$(( $(date +%s) + CLOUD_DEPLOY_PHASE_TIMEOUT ))
asked=" "
while :; do
  all=$(rollouts -) || exit 1
  open=$(printf '%s' "$all" | jq -r "$JQ_OPEN"'.[] | select(open) | "\(.release) \(.id) \(.state)"')
  [ -n "$open" ] || break
  while read -r rel id st; do
    case "$st$asked" in CANCELLING*|*" $id "*) continue ;; esac
    asked="$asked$id "
    gc "cancelling $id" deploy rollouts cancel "$id" --release="$rel" \
      --delivery-pipeline="$CLOUD_DEPLOY_PIPELINE" >/dev/null 2>&1 </dev/null || :
  done <<EOF
$open
EOF
  [ "$(date +%s)" -lt "$deadline" ] \
    || fail "traffic is on $stable_rev, but a rollout is still open after ${CLOUD_DEPLOY_PHASE_TIMEOUT}s: $(printf '%s' "$open" | tr '\n' ' ')"
  sleep "$CLOUD_DEPLOY_POLL_INTERVAL"
done

# A phase that was already running may have moved traffic after the first move.
svc=$(describe_service) || exit 1
state=$(traffic_state "$svc")
if [ "$(field "$state" marked)" = true ] || [ "$(field "$state" stable)" != "$stable_rev" ]; then
  to_stable || exit 1
  svc=$(describe_service) || exit 1
  state=$(traffic_state "$svc")
fi
[ "$(field "$state" weight)" = 0 ] && [ "$(field "$state" stable)" = "$stable_rev" ] \
  || fail "canary weight still $(field "$state" weight), $(field "$state" stable) serves, want $stable_rev"
