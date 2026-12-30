#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
#
# package/gemini-extension.sh OUT (docs/adr/0155 §1): the Gemini CLI
# extension as the release asset the gallery and `gemini extensions install
# https://github.com/nicolaguglielmi/lights-out` read: a .tar.gz of
# plugins/lights-out-gemini/ at HEAD, its files at the archive's root,
# gemini-extension.json among them. The release attaches it as its only
# asset: Gemini CLI takes a release's single asset when none is named for a
# platform. Run from the lights-out repository's root; OUT ends in .tar.gz.
set -eu
out=${1:?usage: package/gemini-extension.sh OUT.tar.gz}
case $out in
  *.tar.gz) ;;
  *) echo "package/gemini-extension.sh: $out does not end in .tar.gz" >&2; exit 1 ;;
esac
git archive --format=tar.gz --output="$out" HEAD:plugins/lights-out-gemini
