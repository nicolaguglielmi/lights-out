#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
#
# ci-core-tests: unit tests for core/risk.py (docs/adr/0016 §7). stdlib
# unittest, no engine, no pytest. Needs no range, unlike the gates/*.sh PR
# gates: this runs cold, every time, like every other ci/*.sh self-check.
set -eu
name=core-tests
. ci/lib.sh

# core/tests and ci/tests, every test case dealt round-robin into eight
# batches per CPU, as many batches at once as there are CPUs (docs/adr/0093
# §6, amended 2026-11-25): one after the other they took 386 s of the
# demo's budget on a runner, and the six slowest cases sit in one module.
# Ids are dotted from the repo root, as under `unittest discover -t .`; a
# module that fails to import shows up as a failing id. A class with a
# setUpClass of its own is dealt whole: case by case, each batch that held
# one of its cases built the same fixture again (amended 2027-01-01).
#
# The python stack's runners, run for real (docs/adr/0074, amendment of
# 2026-11-11; docs/adr/0076), go first in the same queue, a module a batch:
# after the others they ran alone, 136 s on a runner with its other CPUs
# idle (docs/adr/0093 §6, amended 2027-01-01).
cpus=$(getconf _NPROCESSORS_ONLN 2>/dev/null || echo 2)
python3 - "$cpus" <<'PY' | xargs -P "$cpus" -L 1 python3 -m unittest >&2 || nogo "unittest reported failures"
import sys, unittest
from pathlib import Path
# No module found: a discover that fails, never a silent nothing.
for m in sorted(p.name for p in Path("stacks/python/tests").glob("test_*.py")) or ["test_*.py"]:
    print("discover -s stacks/python/tests -t stacks/python -p", m, "--durations 3")
def ids(s):
    for t in s:
        if isinstance(t, unittest.TestSuite):
            yield from ids(t)
        elif type(t).setUpClass.__func__ is unittest.TestCase.setUpClass.__func__:
            yield t.id()
        else:
            yield f"{type(t).__module__}.{type(t).__qualname__}"
every = list(dict.fromkeys(i for d in ("core/tests", "ci/tests") for i in ids(unittest.defaultTestLoader.discover(d, top_level_dir="."))))
n = 8 * int(sys.argv[1])
for b in range(n):
    if every[b::n]:
        print("--durations 3", " ".join(every[b::n]))
PY

go
