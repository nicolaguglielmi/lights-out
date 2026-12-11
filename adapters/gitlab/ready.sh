#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
#
# ready-gitlab: polls the API with the token on stdin (never argv), not a
# gate (docs/adr/0012 §6): silent on success, one stderr line and exit 1 on
# timeout. In remote mode (GITLAB_PROJECT_PATH set) verifies project access;
# in local conformance mode verifies /api/v4/version with the seeded token.
set -eu
# shellcheck disable=SC1007 # CDPATH= is the portable way to neutralise CDPATH
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
# Remote mode with no token: up must not stop for it (docs/adr/0143 §9).
# One line, no network call; every other verb still refuses without one.
if [ -n "${GITLAB_PROJECT_PATH:-}" ] && { [ -z "${GITLAB_TOKEN:-}" ] || [ "$GITLAB_TOKEN" = replace-me ]; }; then
  printf 'ready: gitlab: no GITLAB_TOKEN in .env; up goes on, tickets and pull requests (merge requests) on %s will need one (docs/adr/0143 §9)\n' "$GITLAB_PROJECT_PATH" >&2
  exit 0
fi
# shellcheck source=adapters/gitlab/env.sh
. "$here/env.sh"
: "${READY_TIMEOUT:=60}"
probe_url="$GITLAB_API/version"
if [ -n "${GITLAB_PROJECT_PATH:-}" ]; then
  probe_url="$GITLAB_PROJECT"
fi
i=0
while :; do
  if api -f "$probe_url" >/dev/null 2>&1; then
    exit 0
  fi
  i=$((i + 1))
  [ "$i" -lt "$READY_TIMEOUT" ] || break
  sleep 1
done
printf 'ready: gitlab not ready after %ss: GET %s\n' "$READY_TIMEOUT" "$probe_url" >&2
exit 1
