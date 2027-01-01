#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
#
# core-doctor (docs/adr/0045 §4): `./go doctor`, on the host, before
# anything is built, because its first subject is the engine ./go needs.
# One stderr line per item: the engine (it answers; podman's machine and
# API socket), git, the workbench image, the plane's host ports (free, or
# held by the lights-out compose project itself), and the key the chosen
# profile needs (named, never shown) or, for a model server of the user's
# own, what it answers (docs/adr/0158 §4), and on an attached repository the
# lock its deps gate judges when lights-out resolved it (docs/adr/0156).
# Then the one stdout line of the gate
# output contract: GO, or NO-GO naming the items that fail. Uses only what
# the host prerequisites guarantee (an engine, git, a POSIX shell); a port
# probe uses nc, lsof or ss when the host has one and says when it has none.
#
# --level <l0|l1|l2|l3> (docs/adr/0057 §8): what that level still lacks,
# read from profiles/<level>.env. The items above with PROFILE=<level>,
# then every adapter the profile names that has no adapters/<name>/
# (designed, not built), and for the cloud levels the cloud toolchain
# (docs/adr/0028). The last line counts what is missing.
set -eu
name=doctor
. ci/lib.sh

level=""
while [ $# -gt 0 ]; do
  case "$1" in
    --level) [ $# -ge 2 ] || nogo "--level needs one of l0 l1 l2 l3"; level=$2; shift 2 ;;
    --level=*) level=${1#--level=}; shift ;;
    *) nogo "'$1' is not an argument of doctor; --level <l0|l1|l2|l3>" ;;
  esac
done
if [ -n "$level" ]; then
  case "$level" in l0|l1|l2|l3) ;; *) nogo "--level $level is not one of l0 l1 l2 l3" ;; esac
  [ -f "profiles/$level.env" ] || nogo "--level $level has no profiles/$level.env"
  PROFILE=$level
fi

bad=""
nmiss=0
item() { printf 'doctor: %-9s %s\n' "$1" "$2" >&2; }
fail() { item "$1" "FAIL, $2"; bad="$bad $1"; nmiss=$((nmiss + 1)); }

# The engine, picked the way ./go picks it.
engine=""
if [ -n "${CONTAINER_ENGINE:-}" ]; then
  if command -v "$CONTAINER_ENGINE" >/dev/null 2>&1; then
    engine=$CONTAINER_ENGINE
  else
    fail engine "CONTAINER_ENGINE=$CONTAINER_ENGINE is not on PATH"
  fi
elif command -v podman >/dev/null 2>&1; then
  engine=podman
elif command -v docker >/dev/null 2>&1; then
  engine=docker
else
  fail engine "no podman or docker on PATH; install podman (reference) or docker"
fi
answers=""
if [ -n "$engine" ]; then
  v=$("$engine" version --format '{{.Client.Version}}' 2>/dev/null) || v="?"
  if "$engine" info >/dev/null 2>&1; then
    answers=1
    extra=""
    if [ "$engine" = podman ]; then
      if [ "$(podman info --format '{{.Host.RemoteSocket.Exists}}' 2>/dev/null)" = true ]; then
        extra=", API socket present"
      else
        extra=", no API socket (plane targets need it: systemctl --user enable --now podman.socket)"
      fi
    fi
    item engine "ok, $engine $v, answers$extra"
  else
    case "$engine:$(uname -s)" in
      podman:Darwin|podman:MINGW*|podman:MSYS*) fail engine "podman $v does not answer: podman machine start (or podman machine init first)" ;;
      *) fail engine "$engine $v does not answer ('$engine info' fails): start the $engine daemon or service" ;;
    esac
  fi
fi

if command -v git >/dev/null 2>&1; then
  item git "ok, $(git --version)"
else
  fail git "git is not on PATH"
fi

# The workbench image, tagged the way ./go tags it.
tag=$(cat workbench/Containerfile workbench/pyproject.toml workbench/uv.lock | cksum | cut -d' ' -f1)
if [ -n "$answers" ]; then
  if "$engine" image inspect "localhost/lights-out-workbench:$tag" >/dev/null 2>&1; then
    item workbench "ok, localhost/lights-out-workbench:$tag is built"
  else
    item workbench "ok, not built yet: the first ./go command builds it (3-6 minutes)"
  fi
fi

# The plane's host ports (README, "If something goes wrong").
envval() { sed -n "s/^$1=//p" .env 2>/dev/null | tail -1; }
# A port .env sets, else one ./go's preflight moved (docs/adr/0093 §1d),
# else the default.
port() {
  v=$(envval "$1"); [ -n "$v" ] || v=$(sed -n "s/^$1=//p" .crew/ports.env 2>/dev/null | tail -1)
  printf '%s' "${v:-$2}"
}
app_port=$(port APP_PORT 8080)
plane_list="$(port CODE_HOST_PORT 3000) 5050 $(port FLAGS_PORT 8016)"
probe=""
if command -v nc >/dev/null 2>&1; then probe=nc
elif command -v lsof >/dev/null 2>&1; then probe=lsof
elif command -v ss >/dev/null 2>&1; then probe=ss
fi
plane_ports=""
if [ -n "$answers" ]; then
  plane_ports=$("$engine" ps --filter label=com.docker.compose.project=lights-out --format '{{.Ports}}' 2>/dev/null || true)
fi
if [ -z "$probe" ]; then
  item ports "not checked: no nc, lsof or ss on this host"
else
  taken=""
  # The emulators' ports only when the profile, or .env, names an emulator
  # adapter: at L0 and L1 the store and the bus are files (docs/adr/0060 §3).
  emu_ports=""
  case "$(envval EVENT_BUS)$(envval STATE_STORE)$(grep -E '^(EVENT_BUS|STATE_STORE)=' "profiles/${PROFILE:-l0}.env" 2>/dev/null)" in
    *-emulator*) emu_ports="8085 8086" ;;
  esac
  # shellcheck disable=SC2086 # emu_ports is two ports or nothing
  for p in $plane_list $emu_ports $(port METRICS_PORT 9090) $(port DELIVERY_ADMIN_PORT 9901) "$app_port"; do
    case "$probe" in
      nc) nc -z 127.0.0.1 "$p" >/dev/null 2>&1 || continue ;;
      lsof) lsof -nP -iTCP:"$p" -sTCP:LISTEN >/dev/null 2>&1 || continue ;;
      ss) ss -ltnH 2>/dev/null | awk '{print $4}' | grep -q ":$p\$" || continue ;;
    esac
    case "$plane_ports" in *":$p->"*) continue ;; esac
    taken="$taken $p"
  done
  if [ -n "$taken" ]; then
    fail ports "in use by something other than the lights-out plane:$taken (./go demo and ./go up move a busy one, 5050 aside, to a free port by themselves)"
  else
    moved=""; [ ! -s .crew/ports.env ] || moved=", moved off a busy default in .crew/ports.env: $(grep -v '^#' .crew/ports.env | tr '\n' ' ')"
    item ports "ok, $plane_list${emu_ports:+ $emu_ports} $(port METRICS_PORT 9090) $(port DELIVERY_ADMIN_PORT 9901) $app_port free or held by the lights-out plane ($probe)$moved"
  fi
fi

# A model server of the user's own (docs/adr/0158 §4), a provider whose file
# has URL_VAR: no key but an address, on the one harness that runs it, and
# asked from a container, where a run's calls leave from.
own_server() {
  runs=$(basename "$(dirname "$pfile")")
  url_var=$(sed -n 's/^URL_VAR=//p' "$pfile")
  token_var=$(sed -n 's/^KEY_VAR=//p' "$pfile")
  check=$(dirname "$pfile")/$provider
  if [ "$harness" != "$runs" ]; then
    fail model "MODEL_PROVIDER=$provider runs on AGENT_HARNESS=$runs, not $harness: set it in .env"
  elif [ "$(mval DECIDE)" != structured ]; then
    fail model "DECIDE=$(mval DECIDE) asks another provider's model: with MODEL_PROVIDER=$provider set DECIDE=structured in .env"
  elif [ -z "$answers" ] || ! "$engine" image inspect "localhost/lights-out-workbench:$tag" >/dev/null 2>&1; then
    item model "not asked yet: $url_var is checked from the workbench, once it is built"
  else
    hosts=""; [ "$engine" != docker ] || hosts="--add-host host.containers.internal:host-gateway"
    label=""; [ ! -d /sys/fs/selinux ] || label=,z
    # shellcheck disable=SC2086 # hosts is two words or none
    if said=$(export "$url_var=$(mval "$url_var")" "$token_var=$(mval "$token_var")" "MODEL=$(mval MODEL)"
        "$engine" run --rm $hosts -e "$url_var" -e "$token_var" -e MODEL -v "$PWD/$check:/check:ro$label" \
          "localhost/lights-out-workbench:$tag" python3 -I /check/check.py ready --text 2>&1); then
      item model "ok, $said"
    else
      fail model "$(printf '%s\n' "$said" | tail -n 1)"
    fi
  fi
}

# The key. L0 replays and needs none; above it, the profile's provider and
# coding harness name theirs, .env overriding the profile as in the Makefile.
profile=${PROFILE:-l0}
if [ ! -f "profiles/$profile.env" ]; then
  fail key "PROFILE=$profile has no profiles/$profile.env"
else
  pval() { v=$(envval "$1"); [ -n "$v" ] || v=$(sed -n "s/^$1=//p" "profiles/$profile.env" | tail -1); printf '%s' "$v"; }
  # The model's settings: .env, then ./go start's plan when it was made for
  # this level (as the Makefile reads it), then the profile.
  plan=.crew/start-plan.env; grep -qx "START_PROFILE=$profile" "$plan" 2>/dev/null || plan=/dev/null
  mval() { v=$(envval "$1"); [ -n "$v" ] || v=$(sed -n "s/^$1=//p" "$plan" | tail -1); [ -n "$v" ] || v=$(pval "$1"); printf '%s' "$v"; }
  harness=$(mval AGENT_HARNESS)
  provider=$(mval MODEL_PROVIDER)
  if [ "$harness" = replay ]; then
    item key "ok, none needed at $profile: the agents replay recordings"
  else
    # The variable's name is the adapter's (adapters/<harness>/conformance.env
    # or conformance.<provider>.env, KEY_VAR where PROVIDER matches, docs/adr/
    # 0092 §2): core/ names no key (ci/model-free.sh).
    pfile=""
    for f in adapters/*/conformance.env adapters/*/conformance.*.env; do
      [ -n "$pfile" ] || [ ! -f "$f" ] || [ "$(sed -n 's/^PROVIDER=//p' "$f")" != "$provider" ] || pfile=$f
    done
    need=""
    [ -z "$pfile" ] || need=$(sed -n 's/^KEY_VAR=//p' "$pfile")
    hfile=adapters/$harness/conformance.env
    for f in "adapters/$harness"/conformance.*.env; do
      [ -f "$f" ] && [ "$(sed -n 's/^PROVIDER=//p' "$f")" = "$provider" ] && hfile=$f
    done
    [ ! -f "$hfile" ] || need="$need $(sed -n 's/^KEY_VAR=//p' "$hfile")"
    # shellcheck disable=SC2086 # a list of names, split on purpose
    need=$(printf '%s\n' $need | sort -u | tr '\n' ' ')
    need=${need% }
    missing=""
    for k in $need; do
      v=$(envval "$k")
      [ -n "$v" ] && [ "$v" != replace-me ] || missing="$missing $k"
    done
    if [ -n "$pfile" ] && grep -q '^URL_VAR=.' "$pfile"; then
      own_server
    elif [ -n "$missing" ]; then
      fail key "$profile ($provider, $harness) needs$missing in .env, set to a real key"
    else
      item key "ok, $need set in .env for $profile ($provider, $harness)"
    fi
  fi
fi

# The lock the attached repository's deps gate judges, when lights-out
# resolved it because the repository pins none (docs/adr/0156 §2): said,
# never a failure. ./go passes the contract as WORKLOAD_CONTRACT.
lock=${WORKLOAD_CONTRACT:-}/resolved-requirements.txt
if [ -n "${WORKLOAD_CONTRACT:-}" ] && [ -f "$lock" ]; then
  from=$(sed -n 's/^# lights-out-resolved-from: \([^ ]*\) .*/\1/p' "$lock" | head -n 1)
  on=$(sed -n 's/^# lights-out init resolved .* on \([0-9][0-9-]*\) at .*/\1/p' "$lock" | head -n 1)
  item deps "ok, the dependency gate judges resolved-requirements.txt, a lock lights-out resolved${on:+ on $on} from ${from:-the manifest}, not one the repository pins (docs/adr/0156)"
fi

[ -n "$level" ] || { [ -z "$bad" ] || nogo "${bad# }"; go; }

# --level: the adapters the profile names, each a directory under adapters/
# or designed and not built; .env overrides the profile, as in the Makefile.
for port in CODE_HOST TRACKER EVENT_BUS STATE_STORE ORCHESTRATOR DELIVERY METRICS FLAGS REGISTRY AGENT_HARNESS; do
  a=$(pval "$port")
  if [ -z "$a" ]; then
    fail "$port" "profiles/$level.env names no adapter"
  elif [ -d "adapters/$a" ]; then
    item "$port" "ok, $a (adapters/$a)"
  else
    fail "$port=$a" "designed, not built: there is no adapters/$a/"
  fi
done
# The cloud levels (docs/adr/0028, 0157 §6): gcloud lives in a cloud flavour
# of the workbench, which ./go builds for a profile that asks for it. An
# adapter's credentials are the adapter's to declare, never named here
# (ci/vendor-free.sh, docs/adr/0045 §4): a missing adapter is the item.
case "$level" in
  l2|l3)
    if [ -f workbench/cloud/Containerfile ]; then
      item toolchain "ok, workbench/cloud/Containerfile (gcloud)"
    else
      fail toolchain "no workbench/cloud/Containerfile: gcloud is not in the workbench (docs/adr/0028, 0157 §6)"
    fi ;;
esac

[ "$nmiss" -eq 0 ] || nogo "$level lacks $nmiss:$(printf '%s' "$bad" | sed 's/ /, /g; s/^, / /')"
go_with "$level has what its profile names"
