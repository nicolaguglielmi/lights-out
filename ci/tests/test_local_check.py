"""Tests for adapters/claude-code/local/check.py, written from docs/adr/0158
§1, §4 and §5, never from the implementation.

One scripted server answers as each of Ollama, llama.cpp, LM Studio, vLLM and
a server nobody knows.
"""

import contextlib
import http.client
import importlib.util
import io
import json
import os
import socket
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
CHECK = ROOT / "adapters/claude-code/local/check.py"
MODEL = "m:1"
TOKEN = "tok-SECRET"

spec = importlib.util.spec_from_file_location("local_check", CHECK)
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)

ANSWER = (200, {"type": "message", "role": "assistant", "content": [{"type": "text", "text": "h"}]})
MISSING = (404, None)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        body = self.rfile.read(int(self.headers.get("content-length") or 0))
        self.server.seen.append((self.command, self.path, self.headers.get("authorization"), body))
        route = self.server.routes.get((self.command, self.path), self.server.default)
        status, obj = route(self.server) if callable(route) else route
        raw = b"" if obj is None else obj if isinstance(obj, bytes) else json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    do_POST = do_GET


def listing(*ids, **extra):
    return 200, {"object": "list", "data": [{"id": i, "object": "model", **extra} for i in ids]}


# The four and the unknown one, as the ADR and check.py's docstrings describe them:
# (routes, what an unknown path gets).

def ollama(caps=("completion", "tools"), remote="", context=65536, name=MODEL):
    show = {} if caps is None else {"capabilities": list(caps)}
    if remote:
        show["remote_host"] = remote
    loaded = [{"name": name, "model": name, "context_length": context}] if context else []
    return ({("GET", "/api/version"): (200, {"version": "0.40.26"}), ("GET", "/v1/models"): listing(name),
             ("POST", "/api/show"): (200, show), ("GET", "/api/ps"): (200, {"models": loaded}),
             ("POST", "/v1/messages"): ANSWER}, MISSING)


def llamacpp(tools=True, context=65536):
    props = {"total_slots": 1, "default_generation_settings": {} if context is None else {"n_ctx": context}}
    if tools is not None:
        props["chat_template_caps"] = {"supports_tools": tools, "supports_tool_calls": tools}
    return ({("GET", "/v1/models"): listing(MODEL), ("GET", "/props"): (200, props),
             ("POST", "/v1/messages"): ANSWER},
            (404, {"error": {"code": 404, "message": "File Not Found", "type": "not_found_error"}}))


def lmstudio(tools=True, context=65536):
    instances = [{"id": MODEL, "config": {"context_length": context}}] if context else []
    caps = {} if tools is None else {"trained_for_tool_use": tools}
    entry = {"type": "llm", "key": MODEL, "loaded_instances": instances, "capabilities": caps}
    return ({("GET", "/v1/models"): listing(MODEL), ("GET", "/api/v1/models"): (200, {"models": [entry]}),
             ("POST", "/v1/messages"): ANSWER},
            # LM Studio answers a path it does not have with a 200.
            (200, {"error": "Unexpected endpoint or method."}))


def vllm(context=65536):
    extra = {} if context is None else {"max_model_len": context}
    return ({("GET", "/v1/models"): listing(MODEL, owned_by="vllm", **extra), ("GET", "/version"): (200, {"version": "1"}),
             ("POST", "/v1/messages"): ANSWER}, (404, {"detail": "Not Found"}))


def unknown():
    return {("GET", "/v1/models"): listing(MODEL), ("POST", "/v1/messages"): ANSWER}, MISSING


DECLARING = {"Ollama": ollama, "llama.cpp": llamacpp, "LM Studio": lmstudio}
SETTING = {"Ollama": "OLLAMA_CONTEXT_LENGTH", "llama.cpp": "-c ", "LM Studio": "context length", "vLLM": "--max-model-len"}


def closed_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class Case(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.server.serve_forever, args=(0.01,), daemon=True).start()
        cls.port = cls.server.server_address[1]
        cls.url = "http://localhost:%d" % cls.port

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        # Where a container's name for this machine leads, here.
        patch = mock.patch.object(check, "HOST", "127.0.0.1")
        patch.start()
        self.addCleanup(patch.stop)
        self.serve(unknown())

    def serve(self, shape):
        self.server.routes, self.server.default = dict(shape[0]), shape[1]
        self.server.seen = []

    def messages(self):
        return [json.loads(body) for method, path, _, body in self.server.seen if path == "/v1/messages"]

    def ready(self, model=MODEL, run=False, **kw):
        return check.ready(self.url, model, run=run, **kw)

    def refusal(self, model=MODEL, run=False, url=None, token=""):
        with self.assertRaises(check.NotReady) as no:
            check.ready(url or self.url, model, token, run)
        message = str(no.exception)
        self.assertNotIn("\n", message)
        return message


class Address(unittest.TestCase):
    def test_loopback_becomes_the_containers_name_for_this_machine(self):
        for url in ("http://localhost:11434", "http://127.0.0.1:11434", "http://[::1]:11434"):
            with self.subTest(url):
                self.assertEqual(check.address(url), ("host.containers.internal", 11434))

    def test_another_host_is_kept_and_the_port_is_optional(self):
        self.assertEqual(check.address("http://box.example:8080"), ("box.example", 8080))
        self.assertEqual(check.address("http://192.168.1.9"), ("192.168.1.9", 80))

    def test_anything_but_the_root_over_http_is_refused_without_repeating_it(self):
        cases = ["https://refused-host:1", "http://refused-host:1/v1", "http://refused-user:refused-pw@h:1",
                 "http://refused-user@h:1", "http://[fe80::1234]:1", "http://refused-host:1?k=v",
                 "ftp://refused-host", "refused-host:11434", "http://", "http://refused-host:99999",
                 "http://refused-host:port"]
        for url in cases:
            with self.subTest(url):
                with self.assertRaises(check.NotReady) as no:
                    check.address(url)
                message = str(no.exception)
                self.assertNotIn("\n", message)
                self.assertIn("LOCAL_MODEL_URL", message)
                self.assertIn("http://<host>", message)
                for part in (url if url != "http://" else "refused", "refused-host", "refused-user",
                             "refused-pw", "fe80"):
                    self.assertNotIn(part, message)


class Steps(Case):
    """§4's table, a row each; the first failure stops it."""

    def test_settings_name_the_variable_and_the_shape(self):
        message = self.refusal(url=" ")
        self.assertIn("LOCAL_MODEL_URL", message)
        self.assertIn("http://<host>", message)
        self.assertIn("MODEL", self.refusal(model=""))
        self.assertEqual(self.server.seen, [])

    def test_no_answer_says_the_address_tried_and_how_to_bind(self):
        url = "http://127.0.0.1:%d" % closed_port()
        message = self.refusal(url=url)
        for part in (url, "bridge", "docker", "podman", "firewall"):
            self.assertIn(part, message)

    def test_what_answers_but_is_no_model_server(self):
        for answer in (MISSING, (200, b"<html>hello</html>"), (500, {"data": []})):
            with self.subTest(status=answer[0]):
                self.serve(({("GET", "/v1/models"): answer}, MISSING))
                self.assertIn("http://127.0.0.1:%d" % self.port, self.refusal())

    def test_a_server_that_wants_a_token_names_the_variable(self):
        for status in (401, 403):
            with self.subTest(status=status):
                self.serve(({("GET", "/v1/models"): (status, {"error": "no"})}, MISSING))
                message = self.refusal(token=TOKEN)
                self.assertIn("LOCAL_MODEL_TOKEN", message)
                self.assertNotIn(TOKEN, message)

    def test_a_model_that_is_not_listed_says_what_the_server_has(self):
        self.serve(({("GET", "/v1/models"): listing("other:7", "second:2"), ("POST", "/v1/messages"): ANSWER}, MISSING))
        message = self.refusal(run=True)
        for part in (MODEL, "other:7", "second:2"):
            self.assertIn(part, message)
        self.assertEqual(self.messages(), [])

    def test_ollama_must_run_the_model_on_this_machine(self):
        self.serve(ollama(remote="https://remote.example:443"))
        self.assertIn("runs on https://remote.example:443, not on this machine", self.refusal(run=True))
        self.assertEqual(self.messages(), [])

    def test_a_model_that_does_not_declare_tools_is_refused(self):
        shapes = {"Ollama": ollama(caps=("completion",)), "llama.cpp": llamacpp(tools=False),
                  "LM Studio": lmstudio(tools=False)}
        for name, shape in shapes.items():
            with self.subTest(name):
                self.serve(shape)
                self.assertIn("%s does not declare tool use" % MODEL, self.refusal(run=True))
                self.assertEqual(self.messages(), [], "the first failure stops it")

    def test_only_a_run_sends_the_one_token_message(self):
        self.ready()
        self.assertEqual(self.messages(), [])
        self.ready(run=True)
        [sent] = self.messages()
        self.assertEqual((sent["model"], sent["max_tokens"]), (MODEL, 1))

    def test_a_server_with_no_messages_api(self):
        self.serve(({("GET", "/v1/models"): listing(MODEL)}, MISSING))
        self.assertIn("serves no /v1/messages", self.refusal(run=True).replace("`", ""))

    def test_the_servers_error_to_the_message_is_given_in_one_line(self):
        error = {"type": "error", "error": {"type": "api_error", "message": "out of memory\nTraceback: ..."}}
        self.server.routes[("POST", "/v1/messages")] = (500, error)
        self.assertIn("out of memory", self.refusal(run=True))

    def test_a_context_under_64000_says_the_value_and_the_setting(self):
        shapes = {"Ollama": ollama, "llama.cpp": llamacpp, "LM Studio": lmstudio, "vLLM": vllm}
        for name, shape in shapes.items():
            with self.subTest(name):
                self.serve(shape(context=63999))
                for run in (False, True):
                    message = self.refusal(run=run)
                    self.assertIn("63999", message)
                    self.assertIn(SETTING[name], message)
                self.serve(shape(context=64000))
                self.assertEqual(self.ready(run=True)["context"], 64000)

    def test_the_context_is_read_once_the_message_has_loaded_the_model(self):
        for name, shape, path in (("Ollama", ollama, "/api/ps"), ("LM Studio", lmstudio, "/api/v1/models")):
            with self.subTest(name):
                self.serve(shape(context=None))
                loaded = shape(context=4096)[0][("GET", path)]

                def load(server, path=path, loaded=loaded):
                    server.routes[("GET", path)] = loaded
                    return ANSWER

                self.server.routes[("POST", "/v1/messages")] = load
                self.assertIn("4096", self.refusal(run=True))

    def test_ollamas_name_without_a_tag_gets_the_context_check_too(self):
        # MODEL=tiny is listed as tiny:latest, and loaded under that name.
        self.serve(ollama(name="tiny:latest", context=4096))
        self.assertIn("4096", self.refusal(model="tiny", run=True))

    def test_reads_have_5_seconds_and_the_message_300(self):
        waits = []
        real = http.client.HTTPConnection.request

        def request(con, method, url, *args, **kw):
            waits.append((url, con.timeout))
            return real(con, method, url, *args, **kw)

        self.serve(ollama())
        with mock.patch.object(http.client.HTTPConnection, "request", request):
            self.ready(run=True)
        self.assertEqual({t for url, t in waits if url == "/v1/messages"}, {300})
        self.assertEqual({t for url, t in waits if url != "/v1/messages"}, {5})


class Stated(Case):
    """What a server tells is reported; what it does not is "not stated", never passed."""

    def test_a_declaring_server_is_named_with_its_tools_and_context(self):
        for name, shape in DECLARING.items():
            with self.subTest(name):
                self.serve(shape())
                got = self.ready(run=True)
                self.assertEqual((got["server"], got["tools"], got["context"]), (name, True, 65536))
                self.assertEqual((got["model"], got["address"]), (MODEL, "127.0.0.1:%d" % self.port))
                for part in (name, MODEL, "tool use declared", "65536"):
                    self.assertIn(part, got["summary"])

    def test_tool_support_on_vllm_or_an_unknown_server_is_not_stated(self):
        for name, shape in (("vLLM", vllm()), ("unknown", unknown())):
            with self.subTest(name):
                self.serve(shape)
                got = self.ready(run=True)
                self.assertIsNone(got["tools"])
                self.assertIn(name, got["server"])
                self.assertIn("tool use not stated", got["summary"])
                self.assertNotIn("declared", got["summary"])

    def test_a_field_a_declaring_server_leaves_out_is_not_stated(self):
        shapes = {"Ollama": ollama(caps=None), "llama.cpp": llamacpp(tools=None), "LM Studio": lmstudio(tools=None)}
        for name, shape in shapes.items():
            with self.subTest(name):
                self.serve(shape)
                got = self.ready(run=True)
                self.assertEqual((got["server"], got["tools"]), (name, None))
                self.assertNotIn("declared", got["summary"])

    def test_a_context_no_server_reports_is_not_stated_and_not_refused(self):
        shapes = {"llama.cpp": llamacpp(context=None), "vLLM": vllm(context=None), "unknown": unknown(),
                  "Ollama": ollama(context=None), "LM Studio": lmstudio(context=None)}
        for name, shape in shapes.items():
            with self.subTest(name):
                self.serve(shape)
                got = self.ready(run=True)
                self.assertIsNone(got["context"])
                self.assertIn("context not stated", got["summary"])

    def test_before_a_run_an_unloaded_model_has_no_context_yet(self):
        for name, shape in (("Ollama", ollama(context=None)), ("LM Studio", lmstudio(context=None))):
            with self.subTest(name):
                self.serve(shape)
                got = self.ready()
                self.assertIsNone(got["context"])
                self.assertRegex(got["summary"], "context (not stated|known once the model is loaded)")


class Command(Case):
    def call(self, argv, env, stdin=""):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO(stdin)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = check.main(argv, env)
        return code, out.getvalue(), err.getvalue()

    def test_ready_prints_one_json_line_or_with_text_the_summary(self):
        env = {"LOCAL_MODEL_URL": self.url, "MODEL": MODEL}
        code, out, err = self.call(["ready"], env)
        self.assertEqual((code, err, out.count("\n")), (0, "", 1))
        got = json.loads(out)
        self.assertEqual(set(got), {"server", "address", "model", "tools", "context", "summary"})
        code, out, err = self.call(["ready", "--text"], env)
        self.assertEqual((code, out), (0, got["summary"] + "\n"))

    def test_the_token_from_stdin_or_the_environment_is_sent_and_never_printed(self):
        env = {"LOCAL_MODEL_URL": self.url, "MODEL": MODEL}
        for name, argv, extra, stdin in (("stdin", ["--token-stdin"], {}, TOKEN + "\n"),
                                         ("environment", [], {"LOCAL_MODEL_TOKEN": TOKEN}, "")):
            with self.subTest(name):
                self.serve(ollama())
                code, out, err = self.call(["ready", "--run", *argv], {**env, **extra}, stdin)
                self.assertEqual(code, 0, err)
                self.assertEqual({auth for _, _, auth, _ in self.server.seen}, {"Bearer " + TOKEN})
                self.assertNotIn(TOKEN, out + err)
                self.server.routes[("GET", "/v1/models")] = listing("other:7")
                code, out, err = self.call(["ready", *argv], {**env, **extra}, stdin)
                self.assertEqual(code, 1)
                self.assertNotIn(TOKEN, out + err)

    def test_with_no_token_none_is_sent(self):
        self.ready(run=True)
        self.assertEqual({auth for _, _, auth, _ in self.server.seen}, {None})

    def test_address_prints_host_and_port_and_asks_nothing(self):
        code, out, err = self.call(["address"], {"LOCAL_MODEL_URL": self.url})
        self.assertEqual((code, out, err), (0, "127.0.0.1:%d\n" % self.port, ""))
        # The conformance suite's seam wins over the user's setting.
        code, out, _ = self.call(["address"], {"LOCAL_MODEL_URL": self.url, "MODEL_BASE_URL": "http://stub:8089"})
        self.assertEqual((code, out), (0, "stub:8089\n"))
        code, out, err = self.call(["address"], {"LOCAL_MODEL_URL": "https://refused-host"})
        self.assertEqual((code, out, err.count("\n")), (1, "", 1))
        self.assertNotIn("refused-host", err)
        self.assertEqual(self.server.seen, [])


class Script(unittest.TestCase):
    def test_a_refusal_exits_1_with_one_line_on_stderr_and_nothing_on_stdout(self):
        env = {"PATH": os.environ.get("PATH", ""), "MODEL": MODEL,
               "LOCAL_MODEL_URL": "http://refused-user:refused-pw@box.example:1"}
        done = subprocess.run([sys.executable, str(CHECK), "ready"], env=env, capture_output=True, text=True,
                              timeout=30)
        self.assertEqual((done.returncode, done.stdout, done.stderr.count("\n")), (1, "", 1), done.stderr)
        self.assertIn("LOCAL_MODEL_URL", done.stderr)
        self.assertNotIn("refused-", done.stderr)


if __name__ == "__main__":
    unittest.main()
