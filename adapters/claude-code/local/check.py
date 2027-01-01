#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""check: is the user's own model server ready for a run (docs/adr/0158 §4)?

It asks the server what it is, in order, and stops at the first thing that
is missing, in one line that says what to do. What a server does not tell is
"not stated", never passed. It changes nothing on the server; with --run it
also sends one short message, which makes the server load the model.

    check.py address         the server as a container reaches it, host:port,
                             from LOCAL_MODEL_URL (or MODEL_BASE_URL, the
                             conformance suite's); nothing is asked
    check.py ready [--run] [--text] [--url URL] [--model ID] [--token-stdin]
                             one JSON line on stdout: server, address, model,
                             tools, context, summary; with --text the summary

Exit 1 with one stderr line when it is not ready. The settings come from the
environment (LOCAL_MODEL_URL, MODEL, LOCAL_MODEL_TOKEN) unless given: the
egress container, where a coding run's calls leave from, has none of them.
Python standard library only.
"""
import argparse
import http.client
import json
import os
import re
import sys
from urllib.parse import urlsplit

HOST = "host.containers.internal"  # this machine, as a container names it
LOOPBACK = ("localhost", "127.0.0.1", "::1")
READ_S = 5  # decision, docs/adr/0046's probe: a server on this machine answers in far less
LOAD_S = 300  # decision: 19 GB read from a disk at 100 MB/s is 190 s
# External: Ollama asks for at least this for coding tools (docs.ollama.com/context-length, 2026-12-31).
MIN_CONTEXT = 64000
EXAMPLE = "http://localhost:11434"
UNREACHED = (
    "start it, and check the port. On Linux a server that listens on 127.0.0.1 only is not reachable from a "
    "container: with docker let it listen on docker's bridge address (usually 172.17.0.1), with rootless podman on "
    "this machine's own address behind a firewall rule; never on 0.0.0.0 without one (docs/adr/0158 §5)")
RAISE = {
    "Ollama": f"restart Ollama with OLLAMA_CONTEXT_LENGTH={MIN_CONTEXT}",
    "llama.cpp": f"restart llama-server with -c {MIN_CONTEXT}",
    "LM Studio": f"load the model again with a context length of {MIN_CONTEXT}",
    "vLLM": f"restart vLLM with --max-model-len {MIN_CONTEXT}",
}
PROBE_TOOL = {"name": "noop", "description": "Does nothing.",
              "input_schema": {"type": "object", "properties": {"x": {"type": "string"}}}}


class NotReady(Exception):
    """One line: what is missing and what to do."""


def address(url):
    """(host, port) a container reaches the server at, from its root URL."""
    shape = f"LOCAL_MODEL_URL must be your model server's root, http://<host>:<port>, for example {EXAMPLE}"
    if not (url or "").strip():
        raise NotReady(f"LOCAL_MODEL_URL is empty in .env: {shape}")
    try:
        u = urlsplit(url.strip())
        host, port = u.hostname, u.port or 80
    except ValueError:
        raise NotReady(shape) from None
    if u.scheme != "http" or "@" in u.netloc or u.path not in ("", "/") or u.query or u.fragment or not host:
        # The value is not repeated: it may hold a password.
        raise NotReady(f"{shape}; no path, no user, no https")
    if host in LOOPBACK:
        host = HOST
    if not re.fullmatch(r"[A-Za-z0-9.-]+", host):
        raise NotReady(f"{shape}; an IPv6 address is not supported")
    return host, port


def ask(where, path, body=None, token="", timeout=READ_S):
    """(status, the JSON value or None) of one request; OSError when nothing answers."""
    headers = {"Content-Type": "application/json", "Connection": "close"}
    if token:
        headers["Authorization"] = "Bearer " + token
    con = http.client.HTTPConnection(*where, timeout=timeout)
    try:
        con.request("GET" if body is None else "POST", path, None if body is None else json.dumps(body), headers)
        got = con.getresponse()
        raw = got.read(8 * 1024 * 1024)
    except http.client.HTTPException as exc:
        raise OSError(type(exc).__name__) from None
    finally:
        con.close()
    try:
        return got.status, json.loads(raw)
    except ValueError:
        return got.status, None


def _dict(value):
    return value if isinstance(value, dict) else {}


def _list(value):
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _whole(value):
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def _quiet(where, path, token, body=None):
    """A status question's JSON object, {} when this server has no such thing."""
    try:
        status, got = ask(where, path, body, token)
    except OSError:
        return {}
    return _dict(got) if status == 200 else {}


# --- what each server tells of itself, read 2026-12-31 in its own documentation ------------


def ollama_context(where, model, token):
    """The window the loaded model has, or the one Ollama is set to give it."""
    for m in _list(_quiet(where, "/api/ps", token).get("models")):
        if {model, model + ":latest"} & {m.get("name"), m.get("model")}:
            return _whole(m.get("context_length"))
    return _whole(_quiet(where, "/api/show", token, {"model": model}).get("serving_context_length"))


def identify(where, model, token, entry):
    """{server, tools, context}: tools True, False or None (not stated), context a number or None.
    ENTRY is the model's own in /v1/models."""
    if _quiet(where, "/api/version", token).get("version"):
        show = _quiet(where, "/api/show", token, {"model": model})
        if show.get("remote_host"):
            raise NotReady(f"{model} runs on {show['remote_host']}, not on this machine: choose a model Ollama runs here")
        caps = show.get("capabilities")
        return {"server": "Ollama", "tools": "tools" in caps if isinstance(caps, list) else None,
                "context": ollama_context(where, model, token)}
    props = _quiet(where, "/props", token)
    if "default_generation_settings" in props:
        caps = _dict(props.get("chat_template_caps"))
        told = [caps[k] for k in ("supports_tools", "supports_tool_calls") if isinstance(caps.get(k), bool)]
        return {"server": "llama.cpp", "tools": all(told) if told else None,
                "context": _whole(_dict(props["default_generation_settings"]).get("n_ctx"))}
    for m in _list(_quiet(where, "/api/v1/models", token).get("models")):
        loaded = _list(m.get("loaded_instances"))
        if model == m.get("key") or model in [i.get("id") for i in loaded]:
            told = _dict(m.get("capabilities")).get("trained_for_tool_use")
            sizes = [_whole(_dict(i.get("config")).get("context_length")) for i in loaded]
            return {"server": "LM Studio", "tools": told if isinstance(told, bool) else None,
                    "context": min([s for s in sizes if s], default=None)}
    if _whole(entry.get("max_model_len")):
        return {"server": "vLLM", "tools": None, "context": entry["max_model_len"]}
    return {"server": "an unknown server", "tools": None, "context": None}


# --- the steps of docs/adr/0158 §4, in order ------------------------------------------------


def listed(where, model, token):
    """MODEL's entry in /v1/models."""
    at = f"http://{where[0]}:{where[1]}"
    try:
        status, got = ask(where, "/v1/models", token=token)
    except OSError as exc:
        raise NotReady(f"no model server answers at {at} ({type(exc).__name__}): {UNREACHED}") from None
    if status in (401, 403):
        raise NotReady(f"the model server at {at} wants a token: set LOCAL_MODEL_TOKEN in .env")
    if status != 200 or not isinstance(_dict(got).get("data"), list):
        raise NotReady(f"what answers at {at} is not a model server: /v1/models gave {status}")
    entries = {str(m.get("id")): m for m in _list(got["data"])}
    for name in (model, model + ":latest"):
        if name in entries:
            return entries[name]
    has = ", ".join(sorted(entries)[:10]) or "no model"
    raise NotReady(f"{model} is not on the model server at {at}, which has {has}: download it there first (with "
                   f"Ollama, `ollama pull {model}`), or set MODEL to one it has")


def message(where, model, token):
    """One short message with a tool, as a run would send it: it loads the model."""
    body = {"model": model, "max_tokens": 1, "tools": [PROBE_TOOL], "messages": [{"role": "user", "content": "hi"}]}
    try:
        status, got = ask(where, "/v1/messages", body, token, LOAD_S)
    except TimeoutError:
        raise NotReady(f"{model} gave no answer in {LOAD_S} s: load it on the server first, then run again") from None
    except OSError as exc:
        raise NotReady(f"the model server closed on a first message ({type(exc).__name__}): read its log") from None
    if status == 200 and _dict(got).get("type") == "message":
        return
    error = _dict(got).get("error")
    said = str(_dict(error).get("message") or error or "").split("\n")[0][:200]
    if status in (404, 405) and not said:
        raise NotReady("the model server serves no /v1/messages, which Claude Code needs: update it (Ollama, llama.cpp, "
                       "LM Studio and vLLM have it)")
    raise NotReady(f"the model server refused a first message with a tool ({status}{': ' + said if said else ''})")


def ready(url, model, token="", run=False):
    """What the server says, or NotReady."""
    where = address(url)
    if not (model or "").strip():
        raise NotReady("MODEL is empty: set it in .env to a model your server has (./go local-model suggests one)")
    token = "" if token == "replace-me" else token
    entry = listed(where, model, token)
    got = identify(where, model, token, entry)
    if got["tools"] is False:
        raise NotReady(f"{model} does not declare tool use on {got['server']}, and the roles work through tools: choose "
                       "a model that does (./go local-model suggests one)")
    if run:
        message(where, model, token)
        got = identify(where, model, token, entry)
    context = got["context"]
    if context is not None and context < MIN_CONTEXT:
        raise NotReady(f"{model} has a context of {context} tokens and a run needs {MIN_CONTEXT}: "
                       f"{RAISE.get(got['server'], 'raise it on the server')}")
    size = f"context {context}" if context else (
        "context known once the model is loaded" if got["server"] in ("Ollama", "LM Studio") and not run
        else "context not stated")
    got.update(address=f"{where[0]}:{where[1]}", model=model)
    got["summary"] = (f"{got['server']} at {got['address']}, {model}, tool use "
                      f"{'declared' if got['tools'] else 'not stated'}, {size}")
    return got


def main(argv, env):
    p = argparse.ArgumentParser(prog="check.py")
    p.add_argument("what", choices=("address", "ready"))
    p.add_argument("--run", action="store_true")
    p.add_argument("--text", action="store_true")
    p.add_argument("--url", default=env.get("LOCAL_MODEL_URL", ""))
    p.add_argument("--model", default=env.get("MODEL", ""))
    p.add_argument("--token-stdin", action="store_true")
    a = p.parse_args(argv)
    try:
        if a.what == "address":
            print("%s:%d" % address(env.get("MODEL_BASE_URL") or a.url))
            return 0
        token = sys.stdin.read().strip() if a.token_stdin else env.get("LOCAL_MODEL_TOKEN", "")
        got = ready(a.url, a.model, token, a.run)
        print(got["summary"] if a.text else json.dumps(got))
        return 0
    except NotReady as no:
        print(f"local model: {no}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], os.environ))
