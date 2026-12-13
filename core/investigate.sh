#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# core-investigate: wrapper delegating to core/investigate_cmd.py (docs/adr/0141).
set -eu
exec python3 core/investigate_cmd.py "$@"
