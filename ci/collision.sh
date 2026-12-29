#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
#
# ci-collision: two tickets on disjoint files that break main together, run
# by the real runner at --workers 2, against the same two tickets when the
# second waits (docs/adr/0151). No plane, no engine, no key. Logic lives in
# ci/checks/collision.py (docs/adr/0094).
set -eu
name=collision
. ci/lib.sh

verdict ci.checks.collision "$@"
