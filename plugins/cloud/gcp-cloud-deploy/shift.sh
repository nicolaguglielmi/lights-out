#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
#
# shift.sh (gcp-cloud-deploy): moves canary traffic to 5, 25 or 100 percent by
# advancing the open Cloud Deploy rollout, waits for the phase to end, then
# reads the traffic back from Cloud Run (docs/adr/0157 §3).
set -eu
percent=${1:?usage: shift.sh <canary-percent>}
# shellcheck disable=SC1007 # CDPATH= neutralisation
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
# shellcheck source=/dev/null
. "$here/env.sh"
require_cli gcloud jq

case "$percent" in
  5|25) phase=canary-$percent ;;
  100) phase=stable ;;
  *) fail "invalid canary percent $percent (allowed: 5, 25, 100, the pipeline's phases)" ;;
esac

svc=$(describe_service) || exit 1
state=$(traffic_state "$svc")
stable_rev=$(field "$state" stable)
[ -n "$(field "$state" canary)" ] || fail "no canary on $CLOUD_RUN_SERVICE; deploy first"
[ -n "$stable_rev" ] || fail "no stable revision serves traffic on $CLOUD_RUN_SERVICE"
[ "$(field "$state" weight)" != "$percent" ] || exit 0

all=$(rollouts -) || exit 1
open=$(printf '%s' "$all" | jq -r --arg p "$phase" '[.[] | select(.state == "IN_PROGRESS")] | last // empty
  | "\(.release) \(.id) \([.phases[]? | select(.id == $p) | .state] | first // "absent")"')
[ -n "$open" ] || fail "no rollout in progress on $CLOUD_DEPLOY_TARGET; deploy first"
read -r rel rollout at <<EOF
$open
EOF

tag_previous() {
  gc "tagging $stable_rev as previous" run services update-traffic "$CLOUD_RUN_SERVICE" \
    --update-tags="previous=$stable_rev" --format=json >/dev/null
}

# At stable Cloud Deploy takes the canary tag off. The version before keeps a
# tag of ours, or nothing would say where a rollback goes: set before the
# advance, so that a phase that lands after our time ran out finds it there.
[ "$percent" != 100 ] || tag_previous || exit 1

# Not PENDING: an earlier call already advanced it, and only the wait is left.
[ "$at" != PENDING ] || gc "advancing $rollout to $phase" deploy rollouts advance "$rollout" --release="$rel" \
  --delivery-pipeline="$CLOUD_DEPLOY_PIPELINE" --phase-id="$phase" >/dev/null || exit 1
wait_phase "$rel" "$rollout" "$phase" || exit 1

# Whether the phase keeps a tag it did not set is not documented.
if [ "$percent" = 100 ]; then
  svc=$(describe_service) || exit 1
  [ "$(printf '%s' "$svc" | jq '[.status.traffic[]?.tag] | index("previous") != null')" = true ] || tag_previous || exit 1
fi

svc=$(describe_service) || exit 1
state=$(traffic_state "$svc")
[ "$(field "$state" weight)" = "$percent" ] && [ "$(field "$state" stable)" = "$stable_rev" ] \
  || fail "Cloud Run reports canary weight $(field "$state" weight) and stable $(field "$state" stable) after $phase, want $percent and $stable_rev"
