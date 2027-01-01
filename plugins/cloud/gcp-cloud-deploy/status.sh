#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
#
# status.sh (gcp-cloud-deploy): emits exact 3-key JSON {stable, canary, weight},
# read from Cloud Run. After shift.sh 100 the released version is the canary at
# 100 for as long as the version before it carries the tag `previous`
# (docs/adr/0157 §3).
set -eu
# shellcheck disable=SC1007 # CDPATH= neutralisation
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
# shellcheck source=/dev/null
. "$here/env.sh"
require_cli gcloud jq

svc=$(describe_service) || exit 1
state=$(traffic_state "$svc")
stable_rev=$(field "$state" stable)
canary_rev=$(field "$state" canary)
[ -n "$stable_rev" ] || fail "no stable revision serves traffic on $CLOUD_RUN_SERVICE"

stable=$(resolve_revision_version "$stable_rev") || exit 1
canary=null
if [ -n "$canary_rev" ]; then
  canary=$(resolve_revision_version "$canary_rev") || exit 1
  canary=$(printf '%s' "$canary" | jq -R .)
fi

jq -cn --arg s "$stable" --argjson c "$canary" --argjson w "$(field "$state" weight)" \
  '{stable: $s, canary: $c, weight: $w}'
