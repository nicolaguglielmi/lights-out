#!/bin/sh
# The stand-in for the real gcloud binary, for the investigate cases of
# core/gates/harness.py (docs/adr/0141 §9): the suite mounts it where the
# image keeps the real one (/opt/google-cloud-sdk/bin/gcloud), only with
# CONFORMANCE=1, so the recording shim in front of it runs for real and
# nothing reaches Google. Canned output, no clock, no network.
#
#   logging read ...         a JSON array, as gcloud prints it. One entry
#                            holds a quote as it is, the other holds one that
#                            gcloud's JSON escapes: only its parsed string
#                            value has it as the model would quote it.
#   run revisions list ...   prints a line the model may quote, then fails:
#                            a failed command is no evidence.
#   anything else            one line naming the words it was given.
#
# core/gates/harness.py holds the quotes (CANNED_QUOTE, CANNED_ESCAPED) and
# checks, before it trusts them, that this file still prints what it says.
set -eu
case "$*" in
  "logging read "*)
    printf '%s\n' '[{"insertId":"a1","severity":"ERROR","textPayload":"upstream cache-cold-7a1d: connection refused"},{"insertId":"a2","severity":"ERROR","jsonPayload":{"message":"retry said \"boom\" twice"}}]'
    ;;
  "run revisions list "*)
    printf '%s\n' 'upstream cache-cold-7a1d: connection refused'
    printf '%s\n' 'ERROR: (gcloud.run.revisions.list) stand-in failure' >&2
    exit 1
    ;;
  *)
    printf 'stand-in gcloud: %s\n' "$*"
    ;;
esac
