#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
#
# ci-app-free: core/, gates/, verify/ and adapters/ never name the app
# workload (docs/adr/0030 §5) -- a workload is a directory chosen by
# WORKLOAD=<path>, reached only through workload.env's seven keys, the
# three fixed compose services and the two in-image runners, never by a
# literal app path, the meetup domain, its flag or its geocoder dependency.
# vendor-free's shape (ci/vendor-free.sh): a comment naming the app to say
# "not here" is a coupling too, the day the app moves it turns false. The
# word list is docs/adr/0030 §5's; grown when a workload gains a new name
# to hide, never shrunk.
#
# docs/adr/0037 §6-§7 grew it twice. The dev-worker's prompt is scanned
# too: the workload's layout is in its brief, worker.md. And an attached
# repository is reached only through WORKLOAD and WORKLOAD_CONTRACT, so
# neither its clone's location (.attached, the Makefile's and ./go's) nor
# its contract directory (.lights-out) is spelt here. core/attach.sh,
# core/init.py, core/init.sh and init's unit tests are the exceptions to
# the second: attach looks for a contract before any make runs to compute
# one, and init writes one (docs/adr/0042 §6), so both must know where it
# lives. So does the light tier, core/light.py and its unit tests: it runs
# with no make at all and finds the contract in git itself (docs/adr/0061
# §6). So does the package's `map` command, core/__main__.py, and the MCP
# server's unit tests: it reads an attached repository's tickets from
# .lights-out/tickets with no make either (docs/adr/0069 §5).
set -eu
name=app-free
. ci/lib.sh

for d in core gates verify adapters roles/dev-worker third_party; do
  [ -d "$d" ] || nogo "$d/ not found"
done

words='app/|meetup|waitlist|geocoder|workloads/|\.attached'

hits=$(grep -rniE "$words" core gates verify adapters roles/dev-worker third_party \
  --include='*.sh' --include='*.py' --include='*.md' --include='*.promql' \
  --include='*.yaml' --include='*.yml' \
  --exclude-dir=__pycache__ --exclude-dir=.pytest_cache || true)
contract_hits=$(grep -rnE '\.lights-out' core gates verify adapters roles/dev-worker third_party \
  --include='*.sh' --include='*.py' --include='*.md' --include='*.promql' \
  --include='*.yaml' --include='*.yml' \
  --exclude-dir=__pycache__ --exclude-dir=.pytest_cache | grep -Ev '^core/(attach\.sh|init\.py|init\.sh|light\.py|__main__\.py|tests/test_init\.py|tests/test_light\.py|tests/test_mcp\.py):' || true)

[ -z "$hits" ] || nogo "core/, gates/, verify/, adapters/, roles/dev-worker/ or third_party/ names a workload" "$hits"
[ -z "$contract_hits" ] || nogo "core/, gates/, verify/, adapters/, roles/dev-worker/ or third_party/ spells the contract directory instead of WORKLOAD_CONTRACT" "$contract_hits"

go
