"""Admission of an investigation into the incident document (docs/adr/0141 §6): stdlib only.

An investigation run leaves, in its OUT directory, the model's final
message (final.md) and run.json, and, in a commands directory the model's
container sees only through the recording shim's fixed path, the record
every gcloud call left (<n>.json, <n>.out). A finding the
model reports enters the document only when the command it cites exists,
was not refused, exited 0, and printed the quote verbatim. Nothing else
the model wrote enters as evidence, and no time it wrote enters at all
(docs/adr/0044 §3). Deterministic: the same document and run directory
give the same bytes. Names no vendor: `source` and `model` are copied as
data from the adapter's run.json.

    python3 core/investigate.py admit <incident.json> <out-dir> <commands-dir> <dest.json>

Exit 0 writes dest and prints a one-line summary; exit 1 prints the
reason on stdout and writes nothing.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from typing import Any

CONFIDENCE = ("high", "medium", "low")
FENCE = re.compile(r"```json[ \t]*\n(.*?)\n```", re.DOTALL)


class Refused(Exception):
    pass


def final_object(text: str) -> dict[str, Any]:
    """The final message as one JSON object: the whole message, or its single json fence."""
    stripped = text.strip()
    try:
        obj = json.loads(stripped)
    except ValueError:
        fences = FENCE.findall(stripped)
        if len(fences) != 1:
            raise Refused(f"the final message is not one JSON object and holds {len(fences)} json fences, not 1") from None
        try:
            obj = json.loads(fences[0])
        except ValueError as e:
            raise Refused(f"the final message's json fence is not JSON ({e})") from None
    if not isinstance(obj, dict):
        raise Refused("the final message is not a JSON object")
    hypothesis = obj.get("hypothesis")
    if not isinstance(hypothesis, str) or not hypothesis.strip():
        raise Refused('the final message has no "hypothesis"')
    if obj.get("confidence") not in CONFIDENCE:
        raise Refused('the final message\'s "confidence" is not high, medium or low')
    if not isinstance(obj.get("evidence"), list):
        raise Refused('the final message\'s "evidence" is not a list')
    return obj


def commands(record_dir: str) -> dict[int, dict[str, Any]]:
    """The shim's record: {n: {n, argv, exit, refused, out}}; out is the bytes decoded as UTF-8."""
    found: dict[int, dict[str, Any]] = {}
    if not os.path.isdir(record_dir):
        return found
    for entry in sorted(os.listdir(record_dir)):
        stem, ext = os.path.splitext(entry)
        if ext != ".json" or not stem.isdigit():
            continue
        try:
            with open(os.path.join(record_dir, entry), encoding="utf-8") as f:
                meta = json.load(f)
        except (OSError, ValueError):
            continue
        if not isinstance(meta, dict) or meta.get("n") != int(stem):
            continue
        out_path = os.path.join(record_dir, f"{stem}.out")
        try:
            with open(out_path, "rb") as f:
                raw = f.read()
        except OSError:
            raw = b""
        meta["out"] = raw.decode("utf-8", errors="replace")
        meta["output_sha256"] = hashlib.sha256(raw).hexdigest()
        found[int(stem)] = meta
    return found


def strings_of(value: Any):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from strings_of(v)
    elif isinstance(value, list):
        for v in value:
            yield from strings_of(v)


def printed(quote: str, out: str) -> bool:
    """The quote is in the raw output, or in one string value when the output is JSON."""
    if quote in out:
        return True
    try:
        parsed = json.loads(out)
    except ValueError:
        return False
    return any(quote in s for s in strings_of(parsed))


def judge(finding: Any, record: dict[int, dict[str, Any]]) -> str | None:
    """None when the finding is admitted, otherwise the reason it is not."""
    if not isinstance(finding, dict):
        return "is not an object"
    claim, quote, n = finding.get("claim"), finding.get("quote"), finding.get("command")
    if not isinstance(claim, str) or not claim.strip():
        return "has no claim"
    if not isinstance(quote, str) or not quote.strip():
        return "has no quote"
    if not isinstance(n, int) or isinstance(n, bool):
        return "names no command number"
    meta = record.get(n)
    if meta is None:
        return f"cites command {n}, which no recorded call has"
    if meta.get("refused"):
        return f"cites command {n}, which the shim refused"
    if meta.get("exit") != 0:
        return f"cites command {n}, which exited {meta.get('exit')}"
    if not printed(quote, meta["out"]):
        return f"quotes text command {n} did not print"
    return None


def admit(incident_path: str, out_dir: str, record_dir: str) -> tuple[dict[str, Any], str]:
    with open(incident_path, "rb") as f:
        raw = f.read()
    doc = json.loads(raw)
    if "investigation" in doc:
        raise Refused(f"{incident_path} is already investigated")
    try:
        with open(os.path.join(out_dir, "final.md"), encoding="utf-8") as f:
            final = final_object(f.read())
    except OSError:
        raise Refused(f"no final message at {out_dir}/final.md") from None
    try:
        with open(os.path.join(out_dir, "run.json"), encoding="utf-8") as f:
            run = json.load(f)
    except (OSError, ValueError):
        raise Refused(f"no run.json at {out_dir}") from None
    record = commands(record_dir)

    evidence, rejected = [], []
    for i, finding in enumerate(final["evidence"], 1):
        reason = judge(finding, record)
        if reason is not None:
            rejected.append({"finding": i, "reason": f"finding {i} {reason}"})
            continue
        meta = record[finding["command"]]
        evidence.append({"claim": finding["claim"].strip(), "command": meta.get("argv"),
                         "exit": meta.get("exit"), "output_sha256": meta["output_sha256"],
                         "quote": finding["quote"]})
    if not evidence:
        first = rejected[0]["reason"] if rejected else "the final message lists no finding"
        raise Refused(f"no finding admitted out of {len(final['evidence'])}: {first}")

    doc["evidence"] = evidence
    doc["investigation"] = {
        "source": run.get("source"), "harness": run.get("harness"),
        "provider": run.get("provider"), "model": run.get("model"),
        "hypothesis": final["hypothesis"].strip(), "confidence": final["confidence"],
        "commands": len(record), "refused": sum(1 for m in record.values() if m.get("refused")),
        "rejected": rejected, "input_sha256": hashlib.sha256(raw).hexdigest(),
    }
    summary = (f"{len(evidence)} evidence admitted, {len(rejected)} rejected, {len(record)} commands "
               f"({run.get('source') or 'unknown source'}, {run.get('harness') or '?'} {run.get('model') or '?'})")
    return doc, summary


def main(argv: list[str]) -> int:
    if len(argv) != 6 or argv[1] != "admit":
        print("usage: core/investigate.py admit <incident.json> <out-dir> <commands-dir> <dest.json>")
        return 1
    try:
        doc, summary = admit(argv[2], argv[3], argv[4])
    except (Refused, OSError, ValueError) as e:
        print(e)
        return 1
    with open(argv[5], "w", encoding="utf-8") as f:
        f.write(json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
    print(summary)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
