# SPDX-License-Identifier: Apache-2.0
"""Run WORKLOAD_MUTATION_SCOPE baseline once in the configured toolchain."""

from __future__ import annotations

import json
import os
import sys
import time
from typing import Sequence

try:
    from . import cmd_util
except ImportError:
    import cmd_util

_GATE = "mutation-baseline"


_KIND = {"kind": "failed"}


def _fail(msg: str) -> None:
    # Under ./go init (LIGHTS_OUT_INIT_BASELINE=1) the reason also goes to
    # stdout as one JSON line, for init's own line (docs/adr/0143 §1).
    if os.environ.get("LIGHTS_OUT_INIT_BASELINE") == "1":
        sys.stdout.write(json.dumps({"error": _KIND["kind"], "reason": msg}) + "\n")
        sys.stdout.flush()
    cmd_util.fail_msg(_GATE, msg)


def _no_tests(stdout: str) -> str | None:
    """The evidence of a runner's last-line `{"error": "no-tests", "reason": ...}`, or None."""
    lines = [ln for ln in (stdout or "").splitlines() if ln.strip()]
    if not lines:
        return None
    try:
        data = json.loads(lines[-1])
    except ValueError:
        return None
    if not isinstance(data, dict) or data.get("error") != "no-tests":
        return None
    reason = data.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        return None
    return " ".join(reason.split())


def _fail_with(msg: str, reason: str) -> None:
    # As _fail, with the runner's evidence as the JSON line's reason.
    if os.environ.get("LIGHTS_OUT_INIT_BASELINE") == "1":
        sys.stdout.write(json.dumps({"error": _KIND["kind"], "reason": reason}) + "\n")
        sys.stdout.flush()
    cmd_util.fail_msg(_GATE, msg)


def main(argv: Sequence[str] | None = None, env: dict[str, str] | None = None) -> int:
    """Validate env, execute MUTATION_CMD over the full scope, and emit summary + JSON."""
    _ = argv
    cur_env = dict(os.environ if env is None else env)
    cmd_util.need_env(cur_env, "WORKLOAD", "WORKLOAD not set; run this via ./go, not directly")
    mutation_cmd = cur_env.get("MUTATION_CMD", "")
    if not mutation_cmd:
        _fail("MUTATION_CMD is empty (docs/adr/0042 §1)")
    scope = cur_env.get("WORKLOAD_MUTATION_SCOPE", "")
    if not scope:
        _fail("WORKLOAD_MUTATION_SCOPE is empty")

    pre = cmd_util.run_sh("core/toolchain-run.sh", "--preflight", env=cur_env, capture_stdout=True)
    where = pre.stdout.strip()
    if pre.returncode != 0:
        cmd_util.nogo(_GATE, where or "the toolchain preflight failed; see stderr")

    sys.stderr.write(f"mutation-baseline: {mutation_cmd} over {scope}, in {where}\n")
    sys.stderr.flush()

    run_env = dict(cur_env)
    run_env["MUTATION_LINES"] = cur_env.get("MUTATION_LINES") or "all"

    t0 = int(time.time())
    proc = cmd_util.run_sh("core/toolchain-run.sh", mutation_cmd, env=run_env, capture_stdout=True)
    elapsed = int(time.time()) - t0

    # 124 (timeout, ./go init's limit) and 125 (the toolchain) pass through:
    # init tells them apart from a run that failed (docs/adr/0143 §1, §2).
    if proc.returncode in (124, 125):
        _KIND["kind"] = "timeout" if proc.returncode == 124 else "toolchain"
        sys.stderr.write(f"{_GATE}: in {where}: MUTATION_CMD exited {proc.returncode}; nothing measured\n")
        if os.environ.get("LIGHTS_OUT_INIT_BASELINE") == "1":
            sys.stdout.write(json.dumps({"error": _KIND["kind"], "reason": f"exit {proc.returncode}"}) + "\n")
        sys.stdout.flush()
        sys.stderr.flush()
        raise SystemExit(proc.returncode)
    if proc.returncode != 0:
        # A runner that found no test says so on its last line
        # (docs/adr/0150 §1); anything else is a run that failed.
        said = _no_tests(proc.stdout)
        if said is not None:
            _KIND["kind"] = "no-tests"
            _fail_with(f"in {where}: the suite runs no test: {said}; nothing measured", said)
        _fail(f"in {where}: MUTATION_CMD failed (exit {proc.returncode}); nothing measured")

    non_empty = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    last = non_empty[-1] if non_empty else ""

    bad_line = (
        f"in {where}: the run did not report total, killed and a numeric score "
        f"on its last stdout line: {last}; nothing measured"
    )
    try:
        data = json.loads(last)
    except ValueError:
        _fail(bad_line)
    if not isinstance(data, dict):
        _fail(bad_line)

    total = data.get("total")
    killed = data.get("killed")
    score = data.get("score")
    if (
        total is None
        or isinstance(total, bool)
        or not isinstance(total, (int, float))
        or killed is None
        or killed is False
        or not isinstance(score, (int, float))
        or isinstance(score, bool)
    ):
        _fail(bad_line)

    if total <= 0:
        _KIND["kind"] = "no-mutants"
        _fail(f"in {where}: 0 mutants in {scope}; nothing measured")

    sys.stdout.write(f"{last}\n")
    sys.stdout.flush()
    sys.stderr.write(
        f"mutation-baseline: {killed}/{total} killed, score={score}, {elapsed}s wall time, in {where}\n"
    )
    sys.stderr.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
