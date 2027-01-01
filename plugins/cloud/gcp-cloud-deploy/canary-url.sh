#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
#
# canary-url.sh (gcp-cloud-deploy): prints the direct canary tag URL on stdout.
set -eu
# shellcheck disable=SC1007 # CDPATH= neutralisation
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
# shellcheck source=/dev/null
. "$here/env.sh"
require_cli gcloud jq

url=${CANARY_URL:-}
if [ -z "$url" ]; then
  svc=$(describe_service) || exit 1
  url=$(printf '%s' "$svc" | jq -r '[.status.traffic[]? | select(.tag == "canary") | .url] | first // empty')
fi
[ -n "$url" ] || fail "no canary tag URL found on Cloud Run service $CLOUD_RUN_SERVICE"
printf '%s\n' "$url"
