#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
#
# crew-investigate: the container side of the gemini-cli harness's
# read-only investigation (docs/adr/0141 §3, §5). Writes GEMINI.md as the
# headless prompt (roles/ops-triage/investigate.md), the coordinates and
# the two pinned sre-plugin skills as reference text; the same hooks as the
# coding worker (guard on every tool, the token budget); gcloud's identity
# is the token file investigate.sh mounted read-only, never ADC, never a
# key; then one headless `gemini -p`. The transcript goes to CREW_OUT, the
# command record to /var/log/crew-commands (the shim's fixed path).
set -eu
: "${CREW_OUT:?CREW_OUT not set}"
: "${CREW_INCIDENT:?CREW_INCIDENT not set}"
: "${MAX_TURNS:?MAX_TURNS not set}"
: "${TIMEOUT_S:?TIMEOUT_S not set}"
: "${TOKEN_BUDGET:?TOKEN_BUDGET not set}"
: "${MODEL:?MODEL not set}"
: "${GEMINI_THINKING_LEVEL:?GEMINI_THINKING_LEVEL not set}"
: "${GCP_PROJECT:?GCP_PROJECT not set}"
: "${GCP_REGION:?GCP_REGION not set}"
: "${CLOUD_RUN_SERVICE:?CLOUD_RUN_SERVICE not set}"
: "${CLOUD_DEPLOY_PIPELINE:?CLOUD_DEPLOY_PIPELINE not set}"
export CREW_OUT TOKEN_BUDGET

token=/run/secrets/gcp-access-token
[ -r "$token" ] || { printf 'crew-investigate: no readable token at %s\n' "$token" >&2; exit 1; }
[ -d /var/log/crew-commands ] || { printf 'crew-investigate: /var/log/crew-commands is not mounted\n' >&2; exit 1; }

# gcloud: a throwaway config, the token file as its only credential, no
# prompts, no update check, no usage reporting, and the egress proxy as
# its proxy as well as through HTTPS_PROXY (whether gcloud honours the
# latter is unverified, docs/adr/0141 §Verified).
CLOUDSDK_CONFIG=/tmp/crew-gcloud
CLOUDSDK_AUTH_ACCESS_TOKEN_FILE=$token
CLOUDSDK_CORE_PROJECT=$GCP_PROJECT
CLOUDSDK_CORE_DISABLE_PROMPTS=1
CLOUDSDK_COMPONENT_MANAGER_DISABLE_UPDATE_CHECK=1
CLOUDSDK_CORE_DISABLE_USAGE_REPORTING=1
CLOUDSDK_PROXY_TYPE=http
CLOUDSDK_PROXY_ADDRESS=egress
CLOUDSDK_PROXY_PORT=3128
export CLOUDSDK_CONFIG CLOUDSDK_AUTH_ACCESS_TOKEN_FILE CLOUDSDK_CORE_PROJECT CLOUDSDK_CORE_DISABLE_PROMPTS \
  CLOUDSDK_COMPONENT_MANAGER_DISABLE_UPDATE_CHECK CLOUDSDK_CORE_DISABLE_USAGE_REPORTING \
  CLOUDSDK_PROXY_TYPE CLOUDSDK_PROXY_ADDRESS CLOUDSDK_PROXY_PORT
mkdir -p "$CLOUDSDK_CONFIG" "$HOME/.gemini" "$CREW_OUT"

window_from=$(jq -r '.window.from' "$CREW_INCIDENT")
window_to=$(jq -r '.window.to' "$CREW_INCIDENT")
# shellcheck disable=SC2016 # the backticks are Markdown, not command substitution
{
  cat /roles/ops-triage/investigate.md
  printf '\n## Coordinates\n\n'
  printf -- '- Incident id: `%s` (the incident document is at `%s`)\n' "$(jq -r '.name' "$CREW_INCIDENT")" "$CREW_INCIDENT"
  printf -- '- Window, UTC: from `%s` to `%s`\n' "$window_from" "$window_to"
  printf -- '- Release: `%s`, verdict `%s`, stable `%s`\n' \
    "$(jq -r '.release.version' "$CREW_INCIDENT")" "$(jq -r '.release.verdict' "$CREW_INCIDENT")" "$(jq -r '.release.stable // "unknown"' "$CREW_INCIDENT")"
  printf -- '- Project: `%s`\n- Region: `%s`\n- Cloud Run service: `%s`\n- Cloud Deploy delivery pipeline: `%s`\n' \
    "$GCP_PROJECT" "$GCP_REGION" "$CLOUD_RUN_SERVICE" "$CLOUD_DEPLOY_PIPELINE"
  for skill in investigation-entrypoint cloud-logging; do
    printf '\n---\n\n<!-- reference: sre-plugin skills/%s/SKILL.md, unmodified, /opt/sre-plugin/PIN -->\n\n' "$skill"
    cat "/opt/sre-plugin/skills/$skill/SKILL.md"
  done
} > "$HOME/.gemini/GEMINI.md"
cp "$HOME/.gemini/GEMINI.md" "$CREW_OUT/prompt.md"

# The coding worker's settings (entrypoint.sh): the alias carries the
# thinking level, the web tools are off, the guard sees every tool and the
# budget hooks every model call. No MCP server: the guard denies mcp_*.
jq -n \
  --arg thinking "$GEMINI_THINKING_LEVEL" \
  --arg model "$MODEL" \
  --argjson maxTurns "$MAX_TURNS" \
  '{
    security: {auth: {selectedType: "gemini-api-key"}},
    model: {name: $model, maxSessionTurns: $maxTurns},
    modelConfigs: {customAliases: {($model): {extends: "chat-base-3", modelConfig: {model: $model, generateContentConfig: {thinkingConfig: {thinkingLevel: $thinking}}}}}},
    tools: {exclude: ["web_fetch", "google_web_search"]},
    hooks: {
      BeforeTool: [{matcher: "*", hooks: [{name: "guard", type: "command", command: "/opt/gemini-cli-hooks/guard.sh"}]}],
      BeforeModel: [{matcher: "*", hooks: [{name: "budget-before", type: "command", command: "/opt/gemini-cli-hooks/budget-before.sh"}]}],
      AfterModel: [{matcher: "*", hooks: [{name: "budget-after", type: "command", command: "/opt/gemini-cli-hooks/budget-after.sh"}]}]
    }
  }' > "$HOME/.gemini/settings.json"
CREW_MCP_ALLOW=""
export CREW_MCP_ALLOW

mkdir -p /tmp/crew-investigation
cd /tmp/crew-investigation
rc=0
timeout "$TIMEOUT_S" gemini \
  -p "Investigate the incident described in your instructions, read-only, and end with the JSON object they ask for." \
  --approval-mode yolo \
  --skip-trust \
  --output-format stream-json \
  -m "$MODEL" \
  > "$CREW_OUT/transcript.jsonl" 2> "$CREW_OUT/stderr.log" || rc=$?
printf '%s' "$rc" > "$CREW_OUT/exit_code"
exit "$rc"
