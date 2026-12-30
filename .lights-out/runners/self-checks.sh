#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
#
# lights-out's own TEST_CMD (docs/adr/0049): `make ci`, every self-check
# `./go ci` runs (CI_CHECKS in the Makefile: shellcheck, the gate output
# contract, the unit tests, roles=6 and the rest), from the repository
# root, in the workbench the gates run in. `make gates` exports every
# make variable into the gate's environment (BASE, HEAD, WORKLOAD,
# GATES_OUT...), and the self-checks must see a cold checkout, as
# `./go ci` gives them: the environment is emptied but for what the
# workbench image itself sets
# (PATH, and git's safe.directory, workbench/Containerfile's ENV; without
# it ci/attach.sh's probe ran git blind). The exit code is the verdict
# (docs/adr/0042 §1). WORKBENCH_IMAGE is a name only here: `make ci` has
# no engine socket, and compose renders the plane's services with it
# (ci/workloads.sh). The gate's own WORKBENCH_IMAGE stays with the gate
# (docs/adr/0042, amendment 2026-12-30), so the checks name one of their
# own when the toolchain gives them none.
#
# The checks run in a clone of their own, outside /tmp/lights-out/attached,
# where the gates image keeps the checkout under judgment: some of the
# tests run package/entrypoint.sh from a copy, and the entrypoint clones
# into that path, which deleted the running checkout mid-suite (self,
# 2026-11-25, runs 45695306774 and 45698750939).
set -eu

work=$(mktemp -d)
# A copy, not a clone: test-proof runs this on a tree with uncommitted files.
cp -a "$(pwd -P)/." "$work/repo"
cd "$work/repo"
exec env -i PATH="$PATH" HOME=/tmp NO_COLOR=1 \
  GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=safe.directory GIT_CONFIG_VALUE_0='*' \
  WORKBENCH_IMAGE="${WORKBENCH_IMAGE:-localhost/lights-out-workbench:self-checks}" \
  make --no-print-directory ci
