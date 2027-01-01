#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""relay: the one way from a harness to a model server of the user's own
(docs/adr/0158 §3). It runs beside core/egress.py in the `egress` container.

A model server's port is more than a model: Ollama's has /api/pull, which
takes a registry host from the caller, and llama.cpp downloads the media URLs
a message names. So the server's host:port is never in the proxy's list, and
this process forwards messages only. Per connection: one POST to /v1/messages
or /v1/messages/count_tokens, for the one model the run is set to (a server
may offer another that runs elsewhere), whose body is rebuilt from the fields
below. What could make the server fetch something is refused; a field it does
not know is left out and logged, never forwarded. The answer is streamed and
the connection closed: nothing can follow the first request.

Usage: relay.py <port>; EGRESS_DIR (default /work) holds `relay`, one line,
`<host>:<port> <model>`, written by core/egress.sh for a run that uses a
local model, removed for any other, read on every connection: without it
every request is a 403. One stderr line per decision: `ALLOW <host:port>`,
`REFUSE <why>`, `DROP <field>`, `FAIL <host:port> <error>`; never a value
from a request. Python standard library only.
"""
import http.client
import json
import os
import re
import socket
import sys
import threading

DIR = os.environ.get("EGRESS_DIR", "/work")
TARGET_FILE = os.path.join(DIR, "relay")
HEAD_MAX = 65536
HEAD_TIMEOUT_S = 30  # decision: core/egress.py's
BODY_MAX = 32 * 1024 * 1024  # external: the Messages API's own request limit, 32 MB
CONNECT_TIMEOUT_S = 10  # decision: core/egress.py's
TARGET = re.compile(r"([A-Za-z0-9.-]+):([0-9]{1,5}) (\S+)")
PATHS = ("/v1/messages", "/v1/messages?beta=true",
         "/v1/messages/count_tokens", "/v1/messages/count_tokens?beta=true")
ANSWER_HEADERS = ("content-type", "retry-after", "request-id")

# The request the pinned CLI sends (measured on 2.1.311, 2027-01-01) and the
# Messages API's documented sampling fields.
TOP = ("model", "max_tokens", "messages", "system", "stream", "tools", "tool_choice", "thinking", "output_config",
       "metadata", "temperature", "top_p", "top_k", "stop_sequences")
TOOL = ("name", "description", "input_schema", "strict", "cache_control")
BLOCKS = {
    "text": ("text", "cache_control"),
    "thinking": ("thinking", "signature"),
    "redacted_thinking": ("data",),
    "tool_use": ("id", "name", "input", "cache_control"),
    "tool_result": ("tool_use_id", "content", "is_error", "cache_control"),
    "image": ("source", "cache_control"),
    "document": ("source", "title", "context", "cache_control"),
}
# A source that carries its bytes; `url` and `file` are the server fetching.
SOURCES = {"base64": ("media_type", "data"), "text": ("media_type", "data"), "content": ("content",)}


class Refused(Exception):
    def __init__(self, why, status=400):
        super().__init__(why)
        self.status = status


def log(line):
    sys.stderr.write(line + "\n")
    sys.stderr.flush()


def destination():
    """(host, port, model) of the running run, or None."""
    try:
        with open(TARGET_FILE, encoding="utf-8") as fh:
            m = TARGET.fullmatch(fh.read().strip())
    except (OSError, UnicodeDecodeError):
        return None
    return (m.group(1), int(m.group(2)), m.group(3)) if m else None


# --- the body, rebuilt -----------------------------------------------------


def _once(pairs):
    out = dict(pairs)
    if len(out) != len(pairs):
        raise Refused("a repeated JSON key")
    return out


def _constant(name):
    raise Refused(f"{name} is not JSON")


def parse(raw):
    try:
        body = json.loads(raw.decode("utf-8"), object_pairs_hook=_once, parse_constant=_constant)
    except (ValueError, RecursionError):
        raise Refused("the body is not JSON") from None
    if not isinstance(body, dict):
        raise Refused("the body is not a JSON object")
    return body


def _known(obj, names, where, dropped):
    """OBJ's fields among NAMES; the others are noted in DROPPED."""
    dropped.extend(f"{where}{key}" for key in obj if key not in names and key != "type")
    return {key: obj[key] for key in names if key in obj}


def _source(source, dropped):
    kind = source.get("type") if isinstance(source, dict) else None
    if not isinstance(kind, str) or kind not in SOURCES:
        raise Refused("a content source that is not inline")
    out = {"type": kind, **_known(source, SOURCES[kind], "source.", dropped)}
    if "content" in out:
        out["content"] = _content(out["content"], dropped)
    return out


def _content(content, dropped):
    """A string, or a list of blocks of the kinds above, each rebuilt."""
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        raise Refused("content is neither text nor a list of blocks")
    out = []
    for block in content:
        kind = block.get("type") if isinstance(block, dict) else None
        if not isinstance(kind, str) or kind not in BLOCKS:
            raise Refused("a content block of a kind that is not forwarded")
        kept = {"type": kind, **_known(block, BLOCKS[kind], f"{kind}.", dropped)}
        if "source" in kept:
            kept["source"] = _source(kept["source"], dropped)
        if kind == "tool_result" and "content" in kept:
            kept["content"] = _content(kept["content"], dropped)
        out.append(kept)
    return out


def _messages(messages, dropped):
    if not isinstance(messages, list):
        raise Refused("messages is not a list")
    out = []
    for m in messages:
        if not isinstance(m, dict) or m.get("role") not in ("user", "assistant", "system"):
            raise Refused("a message with no known role")
        kept = _known(m, ("role", "content"), "message.", dropped)
        kept["content"] = _content(kept.get("content"), dropped)
        out.append(kept)
    return _folded(out)


def _folded(messages):
    """The CLI puts a `system` message after the first user one, and a local
    chat template may refuse it there ("System message must be at the
    beginning": Qwen's on llama.cpp, measured 2027-01-01, a 500 on every
    call). Its words stay where they are, inside the user's turn."""
    out = []
    joins = False  # the last message took a system one, or was one
    for m in messages:
        system = m["role"] == "system"
        role = "user" if system else m["role"]
        if out and role == "user" == out[-1]["role"] and (system or joins):
            out[-1]["content"] = _blocks(out[-1]["content"]) + _blocks(m["content"])
        else:
            out.append({"role": role, "content": m["content"]})
            joins = False
        joins = joins or system
    return out


def _blocks(content):
    return [{"type": "text", "text": content}] if isinstance(content, str) else content


def _local_schema(value):
    """A schema may point inside itself only: no `$ref` to fetch."""
    if isinstance(value, dict):
        for key in ("$ref", "$dynamicRef", "$recursiveRef"):
            if isinstance(value.get(key), str) and not value[key].startswith("#"):
                raise Refused("a tool schema that points outside itself")
        for v in value.values():
            _local_schema(v)
    elif isinstance(value, list):
        for v in value:
            _local_schema(v)


def _tools(tools, dropped):
    if not isinstance(tools, list):
        raise Refused("tools is not a list")
    out = []
    for t in tools:
        if not isinstance(t, dict) or t.get("type", "custom") != "custom":
            raise Refused("a tool the server would run")
        _local_schema(t.get("input_schema"))
        out.append(_known(t, TOOL, "tool.", dropped))
    return out


def rebuild(raw, model):
    """(the body to send, the fields left out) from the bytes received."""
    dropped = []
    body = parse(raw)
    try:
        out = _known(body, TOP, "", dropped)
        if "type" in body:
            dropped.append("type")
        if out.get("model") != model:
            raise Refused("a model other than the one this run is set to")
        out["messages"] = _messages(out.get("messages"), dropped)
        if "system" in out:
            out["system"] = _content(out["system"], dropped)
        if "tools" in out:
            out["tools"] = _tools(out["tools"], dropped)
        return json.dumps(out).encode(), sorted(set(dropped))
    except RecursionError:
        raise Refused("the body is nested too deep") from None


# --- one connection --------------------------------------------------------


def read_request(c):
    """(path, headers as {name: value}, body) of the connection's one request."""
    buf = b""
    while b"\r\n\r\n" not in buf:
        data = c.recv(65536)
        if not data:
            return None
        buf += data
        if len(buf) > HEAD_MAX and b"\r\n\r\n" not in buf[:HEAD_MAX]:
            raise Refused("request head too large")
    head, body = buf.split(b"\r\n\r\n", 1)
    first, *lines = head.decode("latin-1").split("\r\n")
    parts = first.split(" ")
    if len(parts) != 3 or parts[0] != "POST" or parts[1] not in PATHS or not parts[2].startswith("HTTP/1."):
        raise Refused("only a POST of messages is forwarded", 403)
    headers = {}
    for line in lines:
        name, sep, value = line.partition(":")
        name = name.lower()
        if not sep or not re.fullmatch(r"[a-z0-9_-]+", name) or "\n" in line or "\r" in line:
            raise Refused("a malformed header")
        if name in headers and name in ("content-length", "authorization", "x-api-key"):
            raise Refused(f"a repeated {name} header")
        headers[name] = value.strip()
    if "transfer-encoding" in headers or "content-encoding" in headers:
        raise Refused("an encoded body")
    length = headers.get("content-length", "")
    if not re.fullmatch(r"[0-9]{1,9}", length):
        raise Refused("no content-length")
    length = int(length)
    if length > BODY_MAX:
        raise Refused("the body is too large", 413)
    while len(body) < length:
        data = c.recv(min(65536, length - len(body)))
        if not data:
            return None
        body += data
    # What came after the body, if anything, is never read.
    return parts[1], headers, body[:length]


def answer_error(c, status, why):
    """The refusal in the Messages API's own shape, so the CLI prints it."""
    kind = {403: "permission_error", 413: "request_too_large"}.get(
        status, "api_error" if status >= 500 else "invalid_request_error")
    body = json.dumps({"type": "error", "error": {"type": kind, "message": "egress: " + why}}).encode()
    try:
        c.sendall(b"HTTP/1.1 %d Refused\r\nContent-Type: application/json\r\nContent-Length: %d\r\n"
                  b"Connection: close\r\n\r\n" % (status, len(body)) + body)
    except OSError:
        pass


def forward(c, path, headers, body, host, port):
    name = f"{host}:{port}"
    up = http.client.HTTPConnection(host, port, timeout=CONNECT_TIMEOUT_S)
    try:
        try:
            up.connect()
            # A model may think for minutes before its first byte: the CLI's own
            # limit (API_TIMEOUT_MS) and the run's stop the wait, not this.
            up.sock.settimeout(None)
            send = {"Content-Type": "application/json", "Connection": "close",
                    "Anthropic-Version": headers.get("anthropic-version") or "2023-06-01"}
            send.update({k: headers[k] for k in ("authorization", "x-api-key") if headers.get(k)})
            up.request("POST", path, body, send)
            log("ALLOW " + name)
            got = up.getresponse()
        except (OSError, http.client.HTTPException) as exc:
            log(f"FAIL {name} {type(exc).__name__}")
            return answer_error(c, 502, f"the model server {name} did not answer ({type(exc).__name__})")
        head = [f"HTTP/1.1 {got.status} {http.client.responses.get(got.status, 'Answer')}"]
        head += [f"{k}: {got.getheader(k)}" for k in ANSWER_HEADERS if got.getheader(k)]
        c.sendall(("\r\n".join(head) + "\r\nconnection: close\r\n\r\n").encode("latin-1", "replace"))
        while data := got.read1(65536):
            c.sendall(data)
    except (OSError, http.client.HTTPException):
        pass  # the CLI went away, or the server did mid-answer: the close says so
    finally:
        up.close()


def finish(c):
    """Close so that the answer arrives: a close with bytes unread is a reset,
    which can take the answer with it. What is drained here is thrown away."""
    try:
        c.shutdown(socket.SHUT_WR)
        c.settimeout(1)  # decision: a client that has its answer closes at once
        for _ in range(BODY_MAX // 65536):
            if not c.recv(65536):
                break
    except OSError:
        pass
    c.close()


def handle(c):
    try:
        c.settimeout(HEAD_TIMEOUT_S)
        to = destination()
        if to is None:
            raise Refused("no local model is set for this run", 403)
        request = read_request(c)
        if request is None:
            return
        path, headers, raw = request
        body, dropped = rebuild(raw, to[2])
        for field in dropped:
            log("DROP " + re.sub(r"[^A-Za-z0-9_.-]", "?", field)[:80])
        c.settimeout(None)
        forward(c, path, headers, body, to[0], to[1])
    except Refused as no:
        log(f"REFUSE {no}")
        answer_error(c, no.status, str(no))
    except OSError:
        pass
    finally:
        finish(c)


def main():
    port = int(sys.argv[1])
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    # All interfaces, as core/egress.py: reachable on `crew` and `default`
    # only, no published port (docs/adr/0046 §2).
    s.bind(("0.0.0.0", port))  # nosec B104 - container-internal, no published port, ADR 0158 §3
    s.listen(128)
    log("relay: listening on %d" % port)
    while True:
        c, _ = s.accept()
        threading.Thread(target=handle, args=(c,), daemon=True).start()


if __name__ == "__main__":
    main()
