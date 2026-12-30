#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
#
# harness-replay: replays the one recorded run of <ticket>/<role> instead
# of calling a model (docs/adr/0017 §2). At L0 the worker replays the
# recorded PR of the one real L1 run; it does not re-execute any tool
# call. A replayed run never claims tokens it did not spend: run.json
# reports the recorded numbers, not new ones. A fixture with a non-empty
# `patch` is a writing role's PR, applied with `git am`; a fixture with
# `final.md` (a reading role's verdict, whatever `patch` its own harness
# run happened to also write — a reviewer's workspace starts at the PR's
# own head, so `format-patch` there is empty by construction, docs/adr/
# 0021 §2's fix) is copied as-is, nothing applied. `-s`, not `-f`: an
# empty `patch` file (every run gets one, even a reading role's) must not
# route here. Attempt n > 1 of a rework (docs/adr/0038 §8) replays
# fixtures/<ticket>/<role>/attempt-<n>/, applied on the head the previous
# attempt left. Adapter convention (docs/adr/0012 §6): not a gate, silent
# on success, one stderr line and exit 1 on failure.
set -eu
: "${ROLE:?ROLE not set}"
: "${TICKET:?TICKET not set}"
: "${WORKSPACE:?WORKSPACE not set}"
: "${OUT:?OUT not set}"
: "${ATTEMPT:=1}"

# shellcheck disable=SC1007 # CDPATH= is the portable way to neutralise CDPATH
here=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
rel="$TICKET/$ROLE"
[ "$ATTEMPT" -le 1 ] || rel="$rel/attempt-$ATTEMPT"
# An attached repository's own recordings, when core/crew.sh found them in
# its contract (docs/adr/0154 §6); this checkout's fixtures/ otherwise.
fixtures=${REPLAY_FIXTURES:-$here/fixtures}
source_dir=${REPLAY_SOURCE:-fixtures}
fixture="$fixtures/$rel"

mkdir -p "$OUT"

# The repository's MCP servers (docs/adr/0073 §8): nothing runs here, so
# nothing is translated, but a recording made under another declaration
# (or under none) is refused before anything is applied.
if [ -n "${CREW_MCP:-}" ]; then
  [ -f "$CREW_MCP/decl.json" ] || { printf 'harness-replay: CREW_MCP=%s holds no decl.json (docs/adr/0073 §7)\n' "$CREW_MCP" >&2; exit 1; }
  mkdir -p "$OUT/mcp"
  [ "$CREW_MCP" = "$OUT/mcp" ] || cp "$CREW_MCP/decl.json" "$OUT/mcp/decl.json"
  FIXTURE_RUN_JSON="$fixture/run.json" sh "$here/adapters/replay/mcp.sh" "$OUT/mcp/decl.json" "$OUT/mcp" "$WORKSPACE" || exit 1
fi

if [ -f "$fixture/final.md" ] && [ ! -s "$fixture/patch" ]; then
  for f in input.md final.md run.json transcript.jsonl hooks.log; do
    [ -f "$fixture/$f" ] && cp "$fixture/$f" "$OUT/$f"
  done
elif [ -s "$fixture/patch" ] && [ -f "$fixture/pr.json" ]; then
  for f in patch pr.json final.md run.json transcript.jsonl hooks.log; do
    [ -f "$fixture/$f" ] && cp "$fixture/$f" "$OUT/$f"
  done
  if ! git -C "$WORKSPACE" -c user.name=lights-out-crew -c user.email=crew@lights-out.invalid \
      am "$fixture/patch" >&2; then
    git -C "$WORKSPACE" am --abort >&2 || true
    printf 'harness-replay: %s/%s/patch does not apply to this workspace\n' "$source_dir" "$rel" >&2
    exit 1
  fi
else
  printf 'harness-replay: no recorded fixture at %s/%s; record one with ./go record TICKET=%s PROFILE=l1\n' "$source_dir" \
    "$rel" "$TICKET" >&2
  exit 1
fi

recorded='{}'
[ -f "$fixture/run.json" ] && recorded=$(cat "$fixture/run.json")
jq -n --argjson recorded "$recorded" --arg source "$source_dir/$rel" \
  '{harness: "replay", model: null, source: $source, recorded: $recorded}' > "$OUT/run.json"
