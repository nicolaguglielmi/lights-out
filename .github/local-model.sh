#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
#
# The local-model job (docs/adr/0158, "Conformance"): the real adapters
# against a real model server on this machine, no scripted model.
#   sh .github/local-model.sh serve ollama|llama.cpp   on the runner: the
#       server, pinned, where a container reaches it, with a small model,
#       and a .env for it
#   sh .github/local-model.sh run     in the workbench (./go shell): one
#       dev-worker run that must write a file with its tools, one Decide
#       answer, and a model the server does not have, refused in one line
# It proves the plumbing. The model is 2.7 GB on a CPU: it says nothing of
# what the suggested one can do with a ticket.
set -eu
model=qwen3.5:2b
ollama=v0.40.26
ollama_sha=af4d3fd9162092b20626fcf1c28903d45fffe4b32a58a10343121467122a802d
llama=b13876
llama_sha=c6d9e1fc078b2e0de8321f014c93356b2495ccc4522482e255e5f45b161c4fe5
# docker's bridge address, as docs/adr/0158 §5 advises: 127.0.0.1 is not
# reached from a container here, and 0.0.0.0 would be the whole network.
bridge=172.17.0.1

fetch() {  # URL SHA256 FILE
  curl -fsSL --retry 3 -o "$3" "$1"
  printf '%s  %s\n' "$2" "$3" | sha256sum -c - >&2
}

serve() {
  mkdir -p "$RUNNER_TEMP/server"
  cd "$RUNNER_TEMP/server"
  fetch "https://github.com/ollama/ollama/releases/download/$ollama/ollama-linux-amd64.tar.zst" "$ollama_sha" ollama.tar.zst
  tar --zstd -xf ollama.tar.zst
  OLLAMA_HOST=$bridge:11434 OLLAMA_CONTEXT_LENGTH=64000 nohup ./bin/ollama serve > "$1.log" 2>&1 &
  pid=$!
  sleep 4
  OLLAMA_HOST=$bridge:11434 ./bin/ollama pull "$model" > pull.log 2>&1 || { tail -n 5 pull.log >&2; exit 1; }
  port=11434
  if [ "$1" = llama.cpp ]; then
    # The same file, served by the server whose chat template refused the
    # CLI's system message (docs/adr/0158, "Measured").
    kill "$pid"
    fetch "https://github.com/ggml-org/llama.cpp/releases/download/$llama/llama-$llama-bin-ubuntu-x64.tar.gz" "$llama_sha" llama.tar.gz
    mkdir -p llama
    tar -xf llama.tar.gz -C llama
    bin=$(find "$PWD/llama" -name llama-server -type f | head -n 1)
    blob=$(find "$HOME/.ollama/models/blobs" -type f -size +1G | head -n 1)
    port=9931
    # The sampling Ollama's library sets for this model, and an end to its
    # thinking: without one a yes/no question was still thinking after 600 s.
    LD_LIBRARY_PATH=$(dirname "$bin") nohup "$bin" -m "$blob" --jinja -c 64000 --host "$bridge" --port "$port" \
      --alias "$model" --temp 1 --top-k 20 --top-p 0.95 --presence-penalty 1.5 --reasoning-budget 512 > "$1.log" 2>&1 &
    n=0
    until curl -sf "http://$bridge:$port/health" > /dev/null; do
      n=$((n + 1)); [ "$n" -lt 120 ] || { tail -n 20 "$1.log" >&2; exit 1; }
      sleep 1
    done
  fi
  cd "$OLDPWD"
  printf '%s\n' MODEL_PROVIDER=local "MODEL=$model" "LOCAL_MODEL_URL=http://localhost:$port" \
    AGENT_HARNESS=claude-code DECIDE=structured > .env
}

run() {
  CREW_UID=$(id -u) CREW_GID=$(id -g)
  LOCAL_MODEL_URL=$(sed -n 's/^LOCAL_MODEL_URL=//p' .env)
  HARNESS_BASE_IMAGE=$WORKBENCH_IMAGE
  WORKLOAD=workloads/minimal
  WORKLOAD_CONTRACT=$WORKLOAD/.lights-out
  COMPOSE_FILE=compose.yaml:$WORKLOAD_CONTRACT/compose.yaml
  export CREW_UID CREW_GID LOCAL_MODEL_URL HARNESS_BASE_IMAGE WORKLOAD WORKLOAD_CONTRACT COMPOSE_FILE
  run=$PWD/.crew/local-model
  rm -rf "$run"
  mkdir -p "$run/ws" "$run/out" "$run/none"
  git -C "$run/ws" init -q
  git -C "$run/ws" -c user.name=ci -c user.email=ci@lights-out.invalid commit -q --allow-empty -m base
  printf '%s\n' 'With the Write tool, write the file hello.txt in the current directory. Its only content is the word hello. Then answer: done.' \
    'There is nothing else to read, test or change.' > "$run/ticket.md"
  MODEL_PROVIDER=local MODEL=$model ROLE=dev-worker TICKET=local TICKET_FILE=$run/ticket.md WORKSPACE=$run/ws
  BASE=$(git -C "$run/ws" rev-parse HEAD)
  OUT=$run/out THINKING=low MAX_TURNS=12 TIMEOUT_S=1200 TOKEN_BUDGET=1000000 ATTEMPT=1
  export MODEL_PROVIDER MODEL ROLE TICKET TICKET_FILE WORKSPACE BASE OUT THINKING MAX_TURNS TIMEOUT_S TOKEN_BUDGET ATTEMPT

  # First what must be refused: it costs no model time.
  if MODEL=nobody/has-this OUT=$run/none sh adapters/claude-code/run.sh < /dev/null > "$run/refused" 2>&1; then
    echo "NO-GO: local-model — a model the server does not have was not refused"; exit 1
  fi
  grep '^local model: nobody/has-this is not on the model server' "$run/refused" ||
    { cat "$run/refused" >&2; echo "NO-GO: local-model — the refusal does not say the model is missing"; exit 1; }

  # Three tries: a model this small calls the tool well and may still name
  # another directory (2027-01-01). What is judged is the adapter's patch.
  try=0
  while :; do
    try=$((try + 1)) rc=0
    sh adapters/claude-code/run.sh < /dev/null || rc=$?
    docker-compose --profile crew logs --no-color egress > "$run/egress.log" 2>&1 || :
    jq -c . "$run/out/run.json" || :
    cat "$run/out/hooks.log" "$run/out/final.md" 2> /dev/null || :
    jq -c 'select(.type == "assistant") | .message.content[] | select(.type == "tool_use") | [.name, .input]' \
      "$run/out/transcript.jsonl" || :
    grep -E 'ALLOW|REFUSE|DROP|FAIL' "$run/egress.log" | sed 's/^[^|]*| *//' | sort | uniq -c || :
    if grep -q DROP "$run/egress.log"; then echo "NO-GO: local-model — the relay left a field of the CLI out"; exit 1; fi
    # Out of turns is the model lost in a directory it made up: it costs a
    # try. Any other exit is the adapter's or the server's.
    [ "$rc" -eq 0 ] ||
      jq -e 'select(.type == "result" and .subtype == "error_max_turns")' "$run/out/transcript.jsonl" > /dev/null ||
      { echo "NO-GO: local-model — run.sh exited $rc"; exit 1; }
    if grep -q '^+hello' "$run/out/patch"; then break; fi
    [ "$try" -lt 3 ] || { echo "NO-GO: local-model — three runs ended and none wrote hello.txt in the workspace"; exit 1; }
  done
  docker-compose --profile crew rm -sf egress > /dev/null 2>&1 || :

  # Three tries again: on Ollama nothing ends this model's thinking, and the
  # same question took 148 s, 309 s and more than 600 s (docs/adr/0158,
  # "Measured"). A try gets 400 s, so that the three fit the job's 45 minutes.
  try_q=0
  until printf '%s' '{"input":"The build is green.","questions":{"q":{"type":"yes_no","instructions":"Is the build green?"}}}' |
    DECIDE_TIMEOUT_S=400 sh adapters/structured/decide.sh > "$run/decide.json" 2> "$run/decide.err"; do
    cat "$run/decide.err" >&2
    try_q=$((try_q + 1))
    # Only the time limit is the model's: any other refusal is ours.
    grep -q Timeout "$run/decide.err" && [ "$try_q" -lt 3 ] ||
      { echo "NO-GO: local-model — DECIDE=structured got no answer"; exit 1; }
  done
  cat "$run/decide.json"
  echo "GO: local-model — hello.txt written through the relay at try $try, $(jq -r '.tokens.total' "$run/out/run.json") tokens, $(jq -r .duration_s "$run/out/run.json") s"
}

case "${1:-}" in
  serve) serve "$2" ;;
  run) run ;;
  *) echo "usage: local-model.sh serve ollama|llama.cpp | run" >&2; exit 2 ;;
esac
