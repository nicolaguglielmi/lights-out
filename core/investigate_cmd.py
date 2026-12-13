# SPDX-License-Identifier: Apache-2.0
"""./go investigate INCIDENT=<file> (docs/adr/0141 §7).

Validates the incident document, runs the profile's AgentHarness entry
`adapters/$AGENT_HARNESS/investigate.sh` into .crew/investigations/<name>/,
admits what the run's recorded commands printed (core/investigate.py), and
writes the investigated document beside the run, never over the input.
One line on stdout: GO: investigate — <summary>: <path>, or NO-GO with the
reason. The entry refuses outside its cloud (docs/adr/0141 §7.3); core
names no vendor and only relays the entry's last stderr line.
"""

from __future__ import annotations

import glob
import json
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Sequence

try:
    from . import cmd_util
except ImportError:
    import cmd_util

_GATE = "investigate"
_ROLE = "ops-triage"
_ADAPTER_PREFIX = re.compile(r"^harness-[a-z0-9-]+: ")


def _entries() -> list[str]:
    return sorted(Path(p).parent.name for p in glob.glob("adapters/*/investigate.sh"))


def main(argv: Sequence[str] | None = None, env: dict[str, str] | None = None) -> int:
    _ = argv
    cur_env = dict(os.environ if env is None else env)
    incident_file = cmd_util.need_env(
        cur_env, "INCIDENT", "INCIDENT not set; ./go investigate INCIDENT=<file>", gate=_GATE
    )
    harness = cmd_util.need_env(
        cur_env, "AGENT_HARNESS", "AGENT_HARNESS not set; run this via ./go, not directly", gate=_GATE
    )
    if not Path(incident_file).is_file():
        cmd_util.nogo(_GATE, f"no incident at {incident_file}")
    val = cmd_util.run_py("core/postmortem.py", "validate", incident_file, env=cur_env, capture_stdout=True)
    if val.returncode != 0:
        cmd_util.nogo(_GATE, val.stdout.rstrip("\r\n"))
    doc = json.loads(Path(incident_file).read_text(encoding="utf-8"))
    if "investigation" in doc:
        cmd_util.nogo(_GATE, f"{incident_file} is already investigated; investigate the incident it was built from")

    entry = Path("adapters") / harness / "investigate.sh"
    if not entry.is_file():
        have = ", ".join(f"adapters/{e}" for e in _entries()) or "no adapter"
        cmd_util.nogo(_GATE, f"AGENT_HARNESS={harness} has no investigate entry; {have} has one (docs/adr/0141)")

    run_dir = Path(cur_env.get("INVESTIGATE_OUT") or ".crew/investigations") / doc["name"]
    if run_dir.exists():
        shutil.rmtree(run_dir)
    out = run_dir / "out"
    out.mkdir(parents=True)
    (run_dir / "commands").mkdir()
    given = run_dir / "incident.in.json"
    shutil.copyfile(incident_file, given)

    role_env = cmd_util.parse_env_file(Path("roles") / _ROLE / "role.env")
    run_env = dict(cur_env)
    run_env.update({
        "ROLE": _ROLE,
        "INCIDENT_FILE": str(given.resolve()),
        "OUT": str(out.resolve()),
        "COMMANDS_DIR": str((run_dir / "commands").resolve()),
        "THINKING": role_env.get("THINKING", ""),
        "TIMEOUT_S": role_env.get("INVESTIGATE_TIMEOUT_S", ""),
        "MAX_TURNS": role_env.get("INVESTIGATE_MAX_TURNS", ""),
        "TOKEN_BUDGET": role_env.get("INVESTIGATE_TOKEN_BUDGET", ""),
    })
    rc, _ = cmd_util.run_tee(["sh", str(entry)], run_dir / "investigate.log", env=run_env)
    if rc != 0:
        lines = [ln for ln in (run_dir / "investigate.log").read_text(encoding="utf-8").splitlines() if ln.strip()]
        # An adapter's one stderr line is "<adapter>: <reason>" (docs/adr/0012 §6);
        # the NO-GO line carries the reason (docs/adr/0141 §7.3).
        reason = _ADAPTER_PREFIX.sub("", lines[-1], count=1) if lines else f"{entry} exited {rc} without a reason"
        cmd_util.nogo(_GATE, reason)

    dest = run_dir / "incident.json"
    adm = cmd_util.run_py("core/investigate.py", "admit", str(given), str(out), str(run_dir / "commands"), str(dest),
                          env=cur_env, capture_stdout=True)
    if adm.returncode != 0:
        cmd_util.nogo(_GATE, adm.stdout.rstrip("\r\n"))
    return cmd_util.go(_GATE, f"{adm.stdout.strip()}: {dest}")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
