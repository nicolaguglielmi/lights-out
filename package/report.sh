#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
#
# What lights-out leaves in a pull request and a README (docs/adr/0152 §2-§4),
# in one place for the Action, which runs it on the runner (POSIX sh, curl and
# jq: no python3 asked of a runner), and the image's init, which prints the
# badge. Markdown on stdout; a usage error exits 2.
#
#   report.sh footer VERSION        the footer of the check summary, the job summary and the comment
#   report.sh badge                 the static "gated by lights-out" badge, a Markdown line for a README
#   report.sh advisory              the note that opens an advisory run's summary (fail-on: never)
#   report.sh comment NAME FILE     the sticky comment's body: its marker line, then FILE, cut at
#                                   60,000 bytes (GitHub takes 65,536 characters in a comment)
#   report.sh upsert BODY PR        edit the pull request's one comment whose first line is BODY's
#                                   first line, else post one; prints its URL. Needs GH_TOKEN,
#                                   GITHUB_API_URL and GITHUB_REPOSITORY. Reads at most 10 pages of
#                                   100 comments (100 is the API's largest page; 10 is a decision).
set -eu
repo=https://github.com/nicolaguglielmi/lights-out
usage() { sed -n 's/^#   report\.sh /usage: report.sh /p' "$0" >&2; exit 2; }

case "${1:-}" in
  footer)
    [ $# -eq 2 ] && [ -n "$2" ] || usage
    printf '<sub>Judged by [lights-out](%s) %s · [what each gate means](%s/blob/main/docs/reference.md#pr-gates) · [add the badge](%s/blob/main/docs/use-on-your-repo.md#the-badge)</sub>\n' \
      "$repo" "$2" "$repo" "$repo" ;;
  badge)
    [ $# -eq 1 ] || usage
    printf '[![gated by lights-out](https://img.shields.io/badge/gated_by-lights--out-1f2328)](%s)\n' "$repo" ;;
  advisory)
    [ $# -eq 1 ] || usage
    # shellcheck disable=SC2016 # the backticks are Markdown
    printf '> **Advisory run** (`fail-on: never`): a NO-GO here does not fail the job, and its check is neutral. `fail-on: no-go` enforces it.\n' ;;
  comment)
    [ $# -eq 3 ] && [ -f "$3" ] || usage
    # An HTML comment cannot hold "--": the name is kept readable, not escaped.
    printf '<!-- lights-out-comment: %s -->\n' "$(printf '%s' "$2" | sed 's/--*/-/g')"
    head -c 60000 "$3"
    [ "$(wc -c < "$3")" -le 60000 ] || printf '\n\n(cut at 60,000 bytes: the check run has the whole summary)\n' ;;
  upsert)
    [ $# -eq 3 ] && [ -f "$2" ] && [ -n "$3" ] || usage
    : "${GH_TOKEN:?}" "${GITHUB_API_URL:?}" "${GITHUB_REPOSITORY:?}"
    body=$2
    pr=$3
    marker=$(head -n 1 "$body")
    resp=$(mktemp)
    req=$(mktemp)
    trap 'rm -f "$resp" "$req"' EXIT
    api() {
      curl -sS -o "$resp" -w '%{http_code}' -H "Authorization: Bearer $GH_TOKEN" \
        -H "Accept: application/vnd.github+json" -H "X-GitHub-Api-Version: 2022-11-28" "$@"
    }
    id=""
    page=1
    while [ "$page" -le 10 ]; do
      code=$(api "$GITHUB_API_URL/repos/$GITHUB_REPOSITORY/issues/$pr/comments?per_page=100&page=$page") || code=000
      [ "$code" = 200 ] || { printf 'report.sh: listing the comments of #%s answered HTTP %s\n' "$pr" "$code" >&2; cat "$resp" >&2 || :; exit 1; }
      id=$(jq -r --arg m "$marker" 'map(select((.body // "") | startswith($m))) | .[0].id // empty' "$resp")
      [ -z "$id" ] && [ "$(jq length "$resp")" -ge 100 ] || break
      page=$((page + 1))
    done
    jq -n --rawfile b "$body" '{body: $b}' > "$req"
    if [ -n "$id" ]; then
      want=200
      code=$(api -X PATCH "$GITHUB_API_URL/repos/$GITHUB_REPOSITORY/issues/comments/$id" --data-binary "@$req") || code=000
    else
      want=201
      code=$(api -X POST "$GITHUB_API_URL/repos/$GITHUB_REPOSITORY/issues/$pr/comments" --data-binary "@$req") || code=000
    fi
    [ "$code" = "$want" ] || { printf 'report.sh: writing the comment on #%s answered HTTP %s\n' "$pr" "$code" >&2; cat "$resp" >&2 || :; exit 1; }
    jq -r .html_url "$resp" ;;
  *) usage ;;
esac
