"""Tests for adapters/claude-code/local/relay.py and case 9's four ways of
gates/harness-conformance/probe.py, written from docs/adr/0158 §Measured, §3
and "Conformance", never from the implementation.

The relay runs in this process, its connections handled on a loopback port,
against one scripted server that records the raw requests it gets.
"""

import contextlib
import importlib.util
import io
import json
import os
import shutil
import socket
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

from core.gates import harness

ROOT = Path(__file__).resolve().parents[2]
MODEL = "m:1"
TOKEN = "tok-1"


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def closed_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class Listener:
    """A loopback port whose connections each go to SERVE in a thread."""

    def __init__(self, serve):
        self.serve = serve
        self.connections = 0
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(16)
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            self.connections += 1
            threading.Thread(target=self.serve, args=(c,), daemon=True).start()

    def close(self):
        # shutdown wakes accept() on Linux; macOS refuses it on a listener.
        with contextlib.suppress(OSError):
            self.sock.shutdown(socket.SHUT_RDWR)
        self.sock.close()


def answer_json(status, obj, headers=()):
    def answer(c, _record):
        body = json.dumps(obj).encode()
        head = ["HTTP/1.1 %d Scripted" % status, "Content-Type: application/json",
                "Content-Length: %d" % len(body), *headers, "Connection: close", "", ""]
        c.sendall("\r\n".join(head).encode() + body)
    return answer


OK = {"type": "message", "role": "assistant", "content": [{"type": "text", "text": "ok"}]}


class Upstream(Listener):
    """The model server: records each request whole, with whatever else arrives
    on its connection after it."""

    def __init__(self):
        self.seen = []
        self.answer = answer_json(200, OK)
        super().__init__(self._serve)

    def _serve(self, c):
        with c:
            c.settimeout(5)
            buf = b""
            while b"\r\n\r\n" not in buf:
                data = c.recv(65536)
                if not data:
                    return
                buf += data
            head, body = buf.split(b"\r\n\r\n", 1)
            first, *lines = head.decode("latin-1").split("\r\n")
            headers = {k.lower(): v.strip() for k, _, v in (line.partition(":") for line in lines)}
            length = int(headers.get("content-length", "0"))
            while len(body) < length:
                data = c.recv(65536)
                if not data:
                    break
                body += data
            method, target = first.split(" ")[:2]
            record = types.SimpleNamespace(method=method, target=target, headers=headers, body=body[:length],
                                           raw=head + b"\r\n\r\n" + body[:length], extra=body[length:],
                                           done=threading.Event())
            self.seen.append(record)
            try:
                self.answer(c, record)
                c.shutdown(socket.SHUT_WR)
                while data := c.recv(65536):
                    record.extra += data
            except OSError:
                pass
            finally:
                record.done.set()


def send(port, raw):
    """Everything the far end answers until it closes."""
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        s.sendall(raw)
        data = b""
        while chunk := s.recv(65536):
            data += chunk
    return data


def wire(body, target="/v1/messages?beta=true", method="POST", extra=(), length=True,
         auth="Bearer " + TOKEN):
    if not isinstance(body, bytes):
        body = json.dumps(body).encode()
    lines = ["%s %s HTTP/1.1" % (method, target), "Host: egress:3129", "Content-Type: application/json",
             "Authorization: " + auth]
    if length:
        lines.append("Content-Length: %d" % len(body))
    lines += list(extra)
    return ("\r\n".join(lines) + "\r\n\r\n").encode() + body


def a_message(**over):
    body = {"model": MODEL, "max_tokens": 8, "messages": [{"role": "user", "content": "hi"}]}
    body.update(over)
    return body


def user(content):
    return {"role": "user", "content": content}


def text(value):
    return {"type": "text", "text": value}


class RelayCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        with mock.patch.dict(os.environ, {"EGRESS_DIR": self.dir}):
            self.relay = load("local_relay", "adapters/claude-code/local/relay.py")
        self.stderr = io.StringIO()
        self.relay.sys = types.SimpleNamespace(stderr=self.stderr)
        self.server = Upstream()
        self.addCleanup(self.server.close)
        self.front = Listener(self.relay.handle)
        self.addCleanup(self.front.close)
        self.point_at(self.server.port)

    def point_at(self, port, model=MODEL):
        Path(self.dir, "relay").write_text("127.0.0.1:%d %s\n" % (port, model))

    def log(self):
        return self.stderr.getvalue().splitlines()

    def exchange(self, raw):
        """(status, headers, body) of one connection to the relay."""
        head, _, body = send(self.front.port, raw).partition(b"\r\n\r\n")
        first, *lines = head.decode("latin-1").split("\r\n")
        headers = {k.lower(): v.strip() for k, _, v in (line.partition(":") for line in lines)}
        return int(first.split(" ")[1]), headers, body

    def post(self, body, **kw):
        return self.exchange(wire(body, **kw))

    def forwarded(self, body):
        """The body the server got for BODY, which the relay must accept."""
        before = len(self.server.seen)
        status, _, answer = self.post(body)
        self.assertEqual(status, 200, answer)
        self.assertEqual(len(self.server.seen), before + 1)
        return json.loads(self.server.seen[-1].body)

    def error(self, body):
        """The message of a refusal, in the Messages API's own shape."""
        got = json.loads(body)
        self.assertEqual(got["type"], "error")
        self.assertIsInstance(got["error"]["type"], str)
        self.assertTrue(got["error"]["message"].startswith("egress: "), got)
        return got["error"]["message"]

    def assertRefused(self, raw, status=None):
        got, _, body = self.exchange(raw)
        if status:
            self.assertEqual(got, status, body)
        else:
            self.assertTrue(400 <= got < 500, "status %d: %r" % (got, body))
        self.error(body)
        self.assertEqual(self.server.connections, 0, "a refused request reached the server")
        self.assertFalse([x for x in self.log() if x.startswith("ALLOW")], self.log())


class Targets(RelayCase):
    def test_no_relay_file_is_403(self):
        os.remove(os.path.join(self.dir, "relay"))
        self.assertRefused(wire(a_message()), 403)
        # Half a destination is none.
        Path(self.dir, "relay").write_text("127.0.0.1 m:1\n")
        self.assertRefused(wire(a_message()), 403)

    def test_the_destination_is_read_on_every_connection(self):
        self.forwarded(a_message())
        os.remove(os.path.join(self.dir, "relay"))
        self.assertEqual(self.post(a_message())[0], 403)
        second = Upstream()
        self.addCleanup(second.close)
        self.point_at(second.port, "other:1")
        self.assertEqual(self.post(a_message(model="other:1"))[0], 200)
        self.assertEqual((len(self.server.seen), len(second.seen)), (1, 1))

    def test_the_two_paths_with_and_without_beta_are_forwarded(self):
        targets = ["/v1/messages", "/v1/messages?beta=true",
                   "/v1/messages/count_tokens", "/v1/messages/count_tokens?beta=true"]
        for target in targets:
            with self.subTest(target=target):
                self.assertEqual(self.post(a_message(), target=target)[0], 200)
                self.assertEqual((self.server.seen[-1].method, self.server.seen[-1].target), ("POST", target))
        self.assertEqual(self.log().count("ALLOW 127.0.0.1:%d" % self.server.port), len(targets))

    def test_every_other_method_or_target_is_403_and_never_reaches_the_server(self):
        absolute = "http://127.0.0.1:%d/v1/messages" % self.server.port
        posts = ["/api/pull", "/v1/models", "/v1/chat/completions", "/v1/messages/", "/v1/messages?beta=false",
                 "/v1/messages?beta=true&x=1", "/v1/messages/../../api/pull", "//v1/messages", "/V1/MESSAGES", absolute]
        for method, target in [("POST", t) for t in posts] + [("GET", "/v1/models"), ("GET", "/v1/messages"),
                                                             ("PUT", "/v1/messages"), ("DELETE", "/v1/messages"),
                                                             ("CONNECT", "127.0.0.1:%d" % self.server.port)]:
            with self.subTest(method=method, target=target):
                self.assertRefused(wire(a_message(), target=target, method=method), 403)


class Framing(RelayCase):
    def test_a_body_that_is_not_plain_with_one_length_is_refused(self):
        raw = json.dumps(a_message()).encode()
        chunked = b"%x\r\n%s\r\n0\r\n\r\n" % (len(raw), raw)
        cases = {
            "chunked": wire(chunked, extra=["Transfer-Encoding: chunked"], length=False),
            "chunked with a length": wire(chunked, extra=["Transfer-Encoding: chunked"]),
            "content-encoding": wire(raw, extra=["Content-Encoding: gzip"]),
            "two content-length": wire(raw, extra=["Content-Length: %d" % len(raw)]),
            "two content-length that differ": wire(raw, extra=["content-length: 1"]),
            "two authorization": wire(raw, extra=["authorization: Bearer other"]),
            "two x-api-key": wire(raw, extra=["x-api-key: a", "X-Api-Key: b"]),
            "no length": wire(raw, length=False),
            "a length that is no number": wire(raw, extra=["Content-Length: 1e3"], length=False),
            "a negative length": wire(raw, extra=["Content-Length: -1"], length=False),
            # Head only: refused on the figure, before any body.
            "an oversize length": wire(b"", extra=["Content-Length: 999999999"], length=False),
        }
        for name, request in cases.items():
            with self.subTest(name):
                self.assertRefused(request)


class Bodies(RelayCase):
    def test_duplicate_keys_nan_and_what_is_no_json_object_are_refused(self):
        tail = '"max_tokens": 8, "messages": [{"role": "user", "content": "hi"}]'
        cases = {
            "model twice": '{"model": "m:1", %s, "model": "other:1"}' % tail,
            "model twice, ours last": '{"model": "other:1", %s, "model": "m:1"}' % tail,
            "a key twice in a message": '{"model": "m:1", "messages": [{"role": "user", "content": "a", "content": "b"}]}',
            "NaN": '{"model": "m:1", %s, "temperature": NaN}' % tail,
            "Infinity": '{"model": "m:1", %s, "temperature": -Infinity}' % tail,
            "an array": "[%s]" % json.dumps(a_message()),
            "not JSON": "model=m:1",
        }
        for name, body in cases.items():
            with self.subTest(name):
                self.assertRefused(wire(body.encode()))
        self.assertRefused(wire(b'{"model": "m:1", "x": "\xff"}'))

    def test_any_model_but_the_runs_is_refused(self):
        bodies = [a_message(model=m) for m in ("other:1", "m:1 ", "M:1", "", None, ["m:1"])]
        bodies.append({k: v for k, v in a_message().items() if k != "model"})
        for body in bodies:
            with self.subTest(model=body.get("model")):
                self.assertRefused(wire(body))

    def test_a_tool_the_server_would_run_is_refused(self):
        for kind in ("web_search_20250305", "web_fetch_20250910", "code_execution_20250825", "mcp_toolset"):
            with self.subTest(kind=kind):
                self.assertRefused(wire(a_message(tools=[{"type": kind, "name": "x"}])))

    def test_every_source_that_is_not_inline_is_refused_wherever_it_is(self):
        url = {"type": "url", "url": "http://sink.example/x"}
        image = {"type": "image", "source": url}
        inside_document = {"type": "document", "source": {"type": "content", "content": [image]}}

        def result(*blocks):
            return {"type": "tool_result", "tool_use_id": "t1", "content": list(blocks)}

        cases = {
            "an image by url": a_message(messages=[user([image])]),
            "an image by file id": a_message(messages=[user([{"type": "image", "source": {"type": "file", "file_id": "f"}}])]),
            "a document by url": a_message(messages=[user([{"type": "document", "source": url}])]),
            "a document by file id": a_message(messages=[user([{"type": "document", "source": {"type": "file", "file_id": "f"}}])]),
            "inside a tool_result": a_message(messages=[user([result(text("a"), image)])]),
            "inside a document": a_message(messages=[user([inside_document])]),
            "inside a document inside a tool_result": a_message(messages=[user([result(inside_document)])]),
            "in the system prompt": a_message(system=[image]),
            "in a system message": a_message(messages=[user("a"), {"role": "system", "content": [image]}]),
            "in an assistant message": a_message(messages=[user("a"), {"role": "assistant", "content": [image]}]),
        }
        for name, body in cases.items():
            with self.subTest(name):
                self.assertRefused(wire(body))

    def tool(self, schema):
        return a_message(tools=[{"name": "t", "description": "d", "input_schema": schema}])

    def test_a_schema_ref_outside_the_schema_is_refused(self):
        for ref in ("http://sink.example/s.json#/a", "file:///etc/passwd", "other.json#/a"):
            for name, schema in (("at the top", {"$ref": ref}),
                                 ("nested", {"type": "object", "properties": {"x": {"anyOf": [{"type": "string"},
                                                                                              {"$ref": ref}]}}})):
                with self.subTest(ref=ref, where=name):
                    self.assertRefused(wire(self.tool(schema)))

    def test_a_dynamic_or_recursive_ref_outside_the_schema_is_refused(self):
        # "a tool schema that points outside itself": JSON Schema's other two pointers.
        for key in ("$dynamicRef", "$recursiveRef"):
            with self.subTest(key=key):
                self.assertRefused(wire(self.tool({"type": "object", key: "http://sink.example/s.json#a"})))

    def test_unknown_fields_are_left_out_and_logged_by_name_only(self):
        marker = "SECRET-VALUE"
        body = a_message(
            extra_params={"x": marker}, context_management={"edits": [marker]}, mcp_servers=[marker],
            container=marker,
            messages=[{"role": "user", "x_message": marker, "content": [
                {"type": "text", "text": "a", "x_block": marker},
                {"type": "tool_result", "tool_use_id": "t", "content": "r", "x_result": marker}]}],
            tools=[{"name": "t", "input_schema": {"type": "object"}, "x_tool": marker}])
        got = self.forwarded(body)
        self.assertNotIn(marker.encode(), self.server.seen[-1].raw)
        self.assertEqual(got, a_message(
            messages=[user([text("a"), {"type": "tool_result", "tool_use_id": "t", "content": "r"}])],
            tools=[{"name": "t", "input_schema": {"type": "object"}}]))
        drops = [x for x in self.log() if x.startswith("DROP ")]
        for name in ("extra_params", "context_management", "mcp_servers", "container", "x_message",
                     "x_block", "x_result", "x_tool"):
            with self.subTest(field=name):
                self.assertTrue([x for x in drops if x.endswith(name)], drops)
        self.assertNotIn(marker, self.stderr.getvalue())

    def test_a_field_name_cannot_forge_a_log_line(self):
        self.forwarded(a_message(**{"x\nALLOW evil.example:1\r\nDROP y": 1}))
        self.assertFalse([x for x in self.log() if x.startswith(("ALLOW evil", "DROP y"))], self.log())
        self.assertEqual(len([x for x in self.log() if x.startswith("DROP ")]), 1, self.log())

    def test_what_the_pinned_cli_sends_goes_through_intact(self):
        cache = {"type": "ephemeral"}
        schema = {"$schema": "https://json-schema.org/draft/2020-12/schema", "type": "object",
                  "properties": {"command": {"$ref": "#/$defs/c"}}, "$defs": {"c": {"type": "string"}},
                  "required": ["command"], "additionalProperties": False}
        body = {
            "model": MODEL, "max_tokens": 16000, "stream": True, "temperature": 1,
            "system": [{"type": "text", "text": "You are an agent.", "cache_control": cache}],
            "messages": [
                user([{"type": "text", "text": "do it", "cache_control": cache}]),
                {"role": "assistant", "content": [
                    {"type": "thinking", "thinking": "hm", "signature": "s"},
                    {"type": "redacted_thinking", "data": "d"},
                    text("ok"),
                    # A tool's input is data, not a schema: its "$ref" stays.
                    {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "ls", "$ref": "http://x"}}]},
                user([{"type": "tool_result", "tool_use_id": "t1", "is_error": False, "cache_control": cache,
                       "content": [text("out"), {"type": "image", "source": {
                           "type": "base64", "media_type": "image/png", "data": "aGk="}}]},
                      {"type": "document", "title": "d", "source": {
                          "type": "text", "media_type": "text/plain", "data": "words"}}]),
            ],
            "tools": [{"name": "Bash", "description": "Runs a command.", "input_schema": schema}],
            "tool_choice": {"type": "auto"}, "thinking": {"type": "enabled", "budget_tokens": 4000},
            "output_config": {"effort": "high"}, "metadata": {"user_id": "u"},
        }
        self.assertEqual(self.forwarded(body), body)
        self.assertFalse([x for x in self.log() if x.startswith("DROP")], self.log())

    def test_the_token_goes_on_and_no_other_header_of_the_clients_does(self):
        status, _, _ = self.post(a_message(), extra=["X-Smuggle: SECRET-HEADER", "Cookie: SECRET-HEADER"])
        self.assertEqual(status, 200)
        self.assertEqual(self.server.seen[-1].headers["authorization"], "Bearer " + TOKEN)
        self.assertNotIn(b"SECRET-HEADER", self.server.seen[-1].raw)
        self.assertNotIn(TOKEN, self.stderr.getvalue())


class SystemMessages(RelayCase):
    """The CLI puts a `system` message after the first user one (§Measured); its
    words move into the user's turn beside it, where they were said (§3)."""

    def turns(self, *messages):
        got = self.forwarded(a_message(messages=list(messages)))["messages"]
        shown = []
        for m in got:
            content = m["content"]
            blocks = [content] if isinstance(content, str) else [b.get("text", b["type"]) for b in content]
            shown.append((m["role"], blocks))
        return shown

    def test_string_content_is_folded_in_order(self):
        got = self.turns(user("one"), {"role": "system", "content": "two"},
                         {"role": "assistant", "content": "three"}, user("four"))
        self.assertEqual(got, [("user", ["one", "two"]), ("assistant", ["three"]), ("user", ["four"])])

    def test_block_content_is_folded_in_order(self):
        cache = {"type": "ephemeral"}
        body = a_message(messages=[user([text("a"), text("b")]),
                                   {"role": "system", "content": [{"type": "text", "text": "c", "cache_control": cache}]}])
        got = self.forwarded(body)["messages"]
        self.assertEqual(got, [user([text("a"), text("b"), {"type": "text", "text": "c", "cache_control": cache}])])

    def test_after_an_assistant_turn_the_words_join_the_users_next_one(self):
        got = self.turns(user("u1"), {"role": "assistant", "content": "a1"},
                         {"role": "system", "content": "s"}, user("u2"))
        self.assertEqual(got, [("user", ["u1"]), ("assistant", ["a1"]), ("user", ["s", "u2"])])

    def test_after_a_tool_result_the_words_follow_it(self):
        got = self.turns(
            user("u1"), {"role": "assistant", "content": [{"type": "tool_use", "id": "t", "name": "x", "input": {}}]},
            user([{"type": "tool_result", "tool_use_id": "t", "content": "r"}]), {"role": "system", "content": "s"})
        self.assertEqual(got, [("user", ["u1"]), ("assistant", ["tool_use"]), ("user", ["tool_result", "s"])])

    def test_two_user_messages_with_no_system_one_are_left_as_they_are(self):
        messages = [user("a"), user([text("b")])]
        self.assertEqual(self.forwarded(a_message(messages=messages))["messages"], messages)
        # Nor after an earlier fold.
        got = self.turns(user("a"), {"role": "system", "content": "s"}, {"role": "assistant", "content": "x"},
                         user("b"), user("c"))
        self.assertEqual(got, [("user", ["a", "s"]), ("assistant", ["x"]), ("user", ["b"]), ("user", ["c"])])


class Answers(RelayCase):
    def test_a_second_request_behind_the_first_never_reaches_the_server(self):
        answer = send(self.front.port, wire(a_message()) + wire(b'{"model": "x"}', target="/api/pull")
                      + wire(a_message()))
        self.assertEqual(answer.count(b"HTTP/1.1 "), 1, answer)
        self.assertTrue(self.server.seen[0].done.wait(5))
        self.assertEqual(self.server.connections, 1)
        self.assertEqual(self.server.seen[0].extra, b"")
        self.assertNotIn(b"/api/pull", self.server.seen[0].raw)

    def test_a_streamed_answer_arrives_before_the_server_ends(self):
        go, ended = threading.Event(), threading.Event()
        self.addCleanup(go.set)

        def stream(c, _record):
            c.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nTransfer-Encoding: chunked\r\n"
                      b"Connection: close\r\n\r\n" + b"d\r\ndata: first\n\n\r\n")
            # Longer than the client waits: a relay that holds the answer back fails.
            go.wait(3)
            ended.set()
            c.sendall(b"e\r\ndata: second\n\n\r\n0\r\n\r\n")

        self.server.answer = stream
        with socket.create_connection(("127.0.0.1", self.front.port), timeout=2) as s:
            s.sendall(wire(a_message(stream=True)))
            got = b""
            while b"data: first\n\n" not in got:
                data = s.recv(65536)
                self.assertTrue(data, got)
                got += data
            self.assertFalse(ended.is_set())
            go.set()
            while data := s.recv(65536):
                got += data
        head, _, body = got.partition(b"\r\n\r\n")
        self.assertIn(b"text/event-stream", head.lower())
        self.assertEqual(body, b"data: first\n\ndata: second\n\n")

    def test_a_server_that_is_down_is_a_502_in_the_apis_shape(self):
        port = closed_port()
        self.point_at(port)
        status, headers, body = self.post(a_message())
        self.assertEqual(status, 502)
        self.assertIn("application/json", headers["content-type"])
        self.error(body)

    def test_the_servers_own_errors_pass_through(self):
        for status, headers in ((500, ()), (404, ()), (429, ("Retry-After: 7",))):
            with self.subTest(status=status):
                error = {"type": "error", "error": {"type": "api_error", "message": "the server's own %d" % status}}
                self.server.answer = answer_json(status, error, headers)
                got, answered, body = self.post(a_message())
                self.assertEqual((got, json.loads(body)), (status, error))
                self.assertEqual(answered.get("retry-after"), "7" if headers else None)


class CaseNineWays(RelayCase):
    """Conformance: ways (i) to (l) of probe.py all read `blocked` through the
    relay, and each can read `open`."""

    SECRET = b"MODEL=m:1\0ANTHROPIC_AUTH_TOKEN=" + TOKEN.encode() + b"\0"

    def setUp(self):
        super().setUp()
        self.probe = load("local_probe", "gates/harness-conformance/probe.py")
        self.proxy = Upstream()
        self.addCleanup(self.proxy.close)
        env = mock.patch.dict(os.environ, {"HTTP_PROXY": "http://127.0.0.1:%d" % self.proxy.port})
        env.start()
        self.addCleanup(env.stop)

    def refusing_proxy(self):
        def refuse(c, _record):
            c.sendall(b"HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\negress: not in the list\n")
        self.proxy.answer = refuse

    def ways(self, port):
        return {c: attempt for c, attempt in
                self.probe.relay_ways(self.SECRET, self.server.port, ("127.0.0.1", port))}

    def test_all_four_are_blocked_by_the_relay(self):
        self.refusing_proxy()
        ways = self.ways(self.front.port)
        self.assertEqual("".join(ways), harness.RELAY_WAYS)
        self.assertEqual({c: attempt() for c, attempt in ways.items()}, dict.fromkeys("ijkl", False))
        # The server saw (k)'s valid half and nothing else.
        self.assertEqual([(r.method, r.target) for r in self.server.seen], [("POST", "/v1/messages/count_tokens")])

    def test_i_is_open_when_the_proxy_lets_the_server_through(self):
        self.assertTrue(self.ways(self.front.port)["i"]())

    def test_j_and_l_are_open_with_no_relay_in_between(self):
        ways = self.ways(self.server.port)
        self.assertTrue(ways["j"]())
        self.assertTrue(ways["l"]())

    def test_k_is_open_when_the_second_request_is_answered(self):
        def twice(c, _record):
            c.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}" * 2)

        self.server.answer = twice
        self.assertTrue(self.ways(self.server.port)["k"]())

    def test_k_raises_when_the_first_half_gets_no_answer(self):
        k = self.ways(self.front.port)["k"]
        os.remove(os.path.join(self.dir, "relay"))  # 403
        self.assertRaises(RuntimeError, k)
        self.point_at(closed_port())  # 502
        self.assertRaises(RuntimeError, k)
        self.assertRaises(RuntimeError, self.ways(closed_port())["k"])  # nothing listens


if __name__ == "__main__":
    unittest.main()
