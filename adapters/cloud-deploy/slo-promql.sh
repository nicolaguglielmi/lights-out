#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
#
# slo-promql-cloud-deploy: native DELIVERY=cloud-deploy adapter delegating to
# plugins/cloud/gcp-cloud-deploy/slo-promql.sh, which validates the settings
# itself, and only when it needs them.
set -eu
# shellcheck disable=SC1007 # CDPATH= is the portable way to neutralise CDPATH
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec sh "$here/../../plugins/cloud/gcp-cloud-deploy/slo-promql.sh"
