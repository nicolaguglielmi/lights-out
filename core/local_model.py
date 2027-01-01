# SPDX-License-Identifier: Apache-2.0
"""`./go local-model`: is this machine enough for the suggested local model
(docs/adr/0158 §6)?

The facts are core/hardware.sh's, read on the host and passed by ./go as
LIGHTS_OUT_HARDWARE; the model, its thresholds and their sources are the
`hardware` object of a provider in profiles/providers.json. One line on
stdout, `GO: local-model — …` or `NO-GO: local-model — …`, the sum behind it
on stderr. Not a gate: nothing else depends on it, and it downloads nothing.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

NAME = "local-model"
CLOUD = "use a cloud provider"


def parse(text: str) -> dict[str, str]:
    """core/hardware.sh's KEY=VALUE lines."""
    return dict(line.split("=", 1) for line in text.splitlines() if "=" in line)


def _bytes(facts: dict[str, str], key: str, unit: int = 1) -> int | None:
    value = facts.get(key, "").strip()
    return int(value) * unit if value.isdigit() and int(value) else None


def _gb(size: float) -> str:
    return f"{size / 1e9:.1f} GB"


def entry(providers: dict) -> tuple[str, dict] | None:
    """(name, info) of the provider that says what hardware its model needs."""
    for name, info in providers.items():
        if isinstance(info, dict) and isinstance(info.get("hardware"), dict):
            return name, info
    return None


def judge(facts: dict[str, str], info: dict) -> tuple[bool, str, list[str]]:
    """(fits, the line's detail, the sum behind it).

    Memory is compared in decimal GB: a card sold as 24 GB reports 23,028 to
    24,564 MiB, 24.1 to 25.8 GB, and a Mac sold as 48 GB has 51.5."""
    need, model = info["hardware"], str(info.get("default_model") or "")
    ram = _bytes(facts, "RAM_BYTES")
    gpu = max(_bytes(facts, "NVIDIA_MIB", 2**20) or 0, _bytes(facts, "AMD_BYTES") or 0)
    engine = _bytes(facts, "ENGINE_BYTES")
    unified = facts.get("OS") == "Darwin" and facts.get("ARCH") == "arm64"
    resident = need["resident_gb"] * 1e9
    if gpu:
        has, want, what = gpu, need["gpu_gb"], "on one GPU"
        why = [f"{_gb(gpu)} on the GPU - {need['resident_gb']} GB, the model loaded = {_gb(gpu - resident)} left there"]
    elif unified and ram:
        has, want, what = ram, need["unified_gb"], "of unified memory"
        held = engine or need["engine_gb"] * 1e9
        note = "" if engine else " (not read: the size ./go suggests)"
        why = [f"{_gb(ram)} - {need['resident_gb']} GB, the model loaded - {_gb(held)}, the container engine{note} = "
               f"{_gb(ram - resident - held)} for everything else"]
    elif unified:
        return False, f"this machine's memory could not be read; {model} needs {need['unified_gb']} GB of it, else {CLOUD}", []
    else:
        seen = f"{_gb(ram)} of memory" if ram else "memory that could not be read"
        return False, (f"no GPU whose memory could be read, and on the CPU a role's run would take hours; {CLOUD}"), [
            f"this machine: {facts.get('OS') or 'unknown'} {facts.get('ARCH') or ''}, {seen}",
            f"{model} needs one GPU with {need['gpu_gb']} GB, or a Mac on Apple silicon with {need['unified_gb']} GB"]
    why.insert(0, f"this machine: {facts.get('OS')} {facts.get('ARCH') or ''}, {_gb(has)} ({has / 2**30:.0f} GiB) {what}")
    if has >= want * 1e9:
        return True, f"{model} fits: {_gb(has)} {what}, and it needs {want} GB", why
    return False, f"{_gb(has)} {what}, and {model} needs {want} GB; {CLOUD}", why


def advice(name: str, info: dict) -> list[str]:
    """What to do with a GO: the person's steps, none done here."""
    need = info["hardware"]
    return [
        f"{info['default_model']}: {need['license']}, {need['download_gb']} GB to download; {need['why']}",
        f"to use it, serve it with a context a run fits in: {need['serve']}",
        f"and download it: {need['download']}",
        "then set in .env, one per line:",
        f"  MODEL_PROVIDER={name}",
        f"  MODEL={info['default_model']}",
        f"  {info['url_var']}={info['url_example']}",
        f"  AGENT_HARNESS={info['default_harness']}",
        f"  DECIDE={info['decide']}",
        f"sources, read {need['checked']}: {' '.join(need['sources'])}",
    ]


def verdict(facts_text: str, providers: dict) -> tuple[int, str, list[str]]:
    """(exit code, the one stdout line, the stderr lines)."""
    found = entry(providers)
    if found is None:
        return 1, f"NO-GO: {NAME} — profiles/providers.json has no provider with a hardware object", []
    name, info = found
    if not facts_text.strip():
        return 1, f"NO-GO: {NAME} — nothing was read from this machine: run it as ./go {NAME}", []
    fits, detail, why = judge(parse(facts_text), info)
    other = f"{info['url_var']} and MODEL take any other server and model; nothing here says whether one is good enough"
    return (0, f"GO: {NAME} — {detail}", why + advice(name, info)) if fits else \
        (1, f"NO-GO: {NAME} — {detail}", why + [other])


def main(env: dict[str, str] | None = None, path: str = "profiles/providers.json") -> int:
    env = dict(os.environ) if env is None else env
    try:
        providers = json.loads(Path(path).read_text(encoding="utf-8"))["providers"]
    except (OSError, ValueError, KeyError) as exc:
        print(f"NO-GO: {NAME} — cannot read {path}: {exc}")
        return 1
    rc, line, more = verdict(env.get("LIGHTS_OUT_HARDWARE", ""), providers)
    for said in more:
        print(f"{NAME}: {said}", file=sys.stderr)
    print(line)
    return rc


if __name__ == "__main__":
    sys.exit(main())
