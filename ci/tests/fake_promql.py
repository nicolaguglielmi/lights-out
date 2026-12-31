"""A Prometheus for the tests: enough PromQL to answer the SLO queries, over Cloud Run's own metrics.

The queries of docs/adr/0157 §4 are judged by what they answer, not by how they are written, so this
evaluates them: selectors, rate, sum/count by, label_replace, histogram_quantile, the arithmetic and set
operators with on/ignoring and group_left. Anything else is refused by name. What it holds for a metric of
Google's is what Google documents: a selector without `monitored_resource` is refused, `request_latencies`
is in milliseconds, and a series names its revision, never its version.
"""

from __future__ import annotations

import http.server
import json
import math
import re
import threading
from urllib.parse import parse_qs, urlparse

TOKEN = re.compile(r'\s*(?:(?P<str>"(?:[^"\\]|\\.)*")|(?P<num>\d+(?:\.\d+)?(?:e-?\d+)?(?![a-zA-Z0-9_:.]))|(?P<id>[a-zA-Z_:][a-zA-Z0-9_:]*)'
                   r'|(?P<dur>\d+[smh](?:\d+[smh])*)|(?P<op>=~|!~|!=|==|>=|<=|[-+*/(){}\[\],=<>]))')
LEVELS = (("or",), ("and", "unless"), ("+", "-"), ("*", "/"))
AGGREGATES = {"sum": sum, "count": len, "max": max, "min": min}


class BadQuery(Exception):
    pass


def revision_series(revision, *, service="backend", ok=0.0, errors=0.0, p95_ms=None):
    """One revision's request metrics as Cloud Run writes them: per-second rates by response class, and a
    latency distribution whose 95th percentile is P95_MS milliseconds."""
    base = {"monitored_resource": "cloud_run_revision", "service_name": service, "revision_name": revision,
            "location": "europe-west1", "configuration_name": service}
    name = "run_googleapis_com:request_count"
    out = [({"__name__": name, **base, "response_code_class": c, "response_code": code}, rate)
           for c, code, rate in (("2xx", "200", ok), ("5xx", "500", errors)) if rate]
    if p95_ms is not None:
        for le, share in (("%g" % (p95_ms / 2), 0.5), ("%g" % p95_ms, 0.95), ("%g" % (p95_ms * 4), 1.0), ("+Inf", 1.0)):
            out.append(({"__name__": "run_googleapis_com:request_latencies_bucket", **base, "le": le}, (ok + errors) * share))
    return out


class Query:
    """Evaluates one instant query over SERIES, [(labels, per-second rate)]."""

    def __init__(self, text, series):
        self.series, self.pos, self.tokens = series, 0, []
        self.ranges = set()
        at = 0
        while text[at:].strip():
            m = TOKEN.match(text, at)
            if not m:
                raise BadQuery("cannot read %r" % text[at:at + 30])
            self.tokens.append((m.lastgroup, m.group(m.lastgroup)))
            at = m.end()
        self.value = self.binary(0)
        if self.peek():
            raise BadQuery("unexpected %r" % self.peek())

    def peek(self):
        return self.tokens[self.pos][1] if self.pos < len(self.tokens) else ""

    def take(self, want=None, kind=None):
        if self.pos >= len(self.tokens):
            raise BadQuery("the query ends early")
        got_kind, got = self.tokens[self.pos]
        if (want and got != want) or (kind and got_kind != kind):
            raise BadQuery("want %s, got %r" % (want or kind, got))
        self.pos += 1
        return json.loads(got) if got_kind == "str" else got

    def names(self):
        out = []
        self.take("(")
        while self.peek() != ")":
            out.append(self.take(kind="id"))
            if self.peek() == ",":
                self.take()
        self.take(")")
        return out

    def binary(self, level):
        if level == len(LEVELS):
            return self.atom()
        left = self.binary(level + 1)
        while self.peek() in LEVELS[level]:
            op, match, keep = self.take(), None, None
            if self.peek() in ("on", "ignoring"):
                match = (self.take(), self.names())
            if self.peek() in ("group_left", "group_right"):
                if self.take() == "group_right":
                    raise BadQuery("group_right is not known here")
                keep = self.names() if self.peek() == "(" else []
            left = self.combine(op, left, self.binary(level + 1), match, keep)
        return left

    @staticmethod
    def key(labels, match):
        how, names = match or ("ignoring", [])
        return frozenset((k, v) for k, v in labels.items() if k != "__name__" and (k in names) == (how == "on"))

    def combine(self, op, a, b, match, keep):
        if op in ("or", "and", "unless"):
            right = {self.key(labels, match) for labels, _ in b}
            if op == "or":
                left = {self.key(labels, match) for labels, _ in a}
                return a + [x for x in b if self.key(x[0], match) not in left]
            return [x for x in a if (self.key(x[0], match) in right) == (op == "and")]

        def calc(x, y):
            if op == "/":
                return x / y if y else (math.nan if not x or math.isnan(x) else math.inf)
            return {"+": x + y, "-": x - y, "*": x * y}[op]

        def bare(labels):
            return {k: v for k, v in labels.items() if k != "__name__"}
        if isinstance(a, float) or isinstance(b, float):
            if isinstance(a, float) and isinstance(b, float):
                return calc(a, b)
            if isinstance(b, float):
                return [(bare(labels), calc(v, b)) for labels, v in a]
            return [(bare(labels), calc(a, v)) for labels, v in b]
        ones, out, seen = {}, [], set()
        for labels, v in b:
            if self.key(labels, match) in ones:
                raise BadQuery("many-to-many matching: the right side has two series for one key")
            ones[self.key(labels, match)] = (labels, v)
        for labels, v in a:
            k = self.key(labels, match)
            if k not in ones:
                continue
            if keep is None and k in seen:
                raise BadQuery("many-to-one matching must be explicit (group_left)")
            seen.add(k)
            got = bare(labels) if keep is not None or not match else dict(k) if match[0] == "on" else bare(labels)
            got.update({n: ones[k][0][n] for n in keep or [] if n in ones[k][0]})
            out.append((got, calc(v, ones[k][1])))
        return out

    def atom(self):
        kind, tok = self.tokens[self.pos] if self.pos < len(self.tokens) else ("", "")
        if tok == "(":
            self.take()
            value = self.binary(0)
            self.take(")")
            return value
        if kind == "num":
            return float(self.take())
        if tok == "{" or kind == "id":
            after = self.tokens[self.pos + 1][1] if self.pos + 1 < len(self.tokens) else ""
            if kind == "id" and (after == "(" or tok in AGGREGATES):
                return self.call(self.take())
            return self.selector()
        raise BadQuery("unexpected %r" % tok)

    def selector(self):
        """An instant selector; `rate` reads the range after it."""
        tests = []
        if self.peek() != "{":
            tests.append(("__name__", "=", self.take(kind="id")))
        if self.peek() == "{":
            self.take()
            while self.peek() != "}":
                name = self.take()
                if self.peek() in ("=", "!=", "=~", "!~"):
                    tests.append((name, self.take(), self.take(kind="str")))
                else:
                    tests.append(("__name__", "=", name))
                if self.peek() == ",":
                    self.take()
            self.take("}")
        name = next((v for k, op, v in tests if k == "__name__" and op == "="), "")
        if "_googleapis_com:" in name and not any(k == "monitored_resource" and op == "=" for k, op, _ in tests):
            raise BadQuery("metric %s is associated with more than one monitored resource type; "
                           "the query needs a monitored_resource selector" % name)

        def holds(labels, k, op, v):
            got = labels.get(k, "")
            return {"=": got == v, "!=": got != v}[op] if op in ("=", "!=") else bool(re.fullmatch(v, got)) == (op == "=~")
        return [(dict(labels), v) for labels, v in self.series if all(holds(labels, *t) for t in tests)]

    def call(self, name):
        if name in AGGREGATES:
            by = self.names() if self.peek() == "by" and self.take() else None
            self.take("(")
            vector = self.binary(0)
            self.take(")")
            if by is None and self.peek() == "by":
                self.take()
                by = self.names()
            groups = {}
            for labels, v in vector:
                groups.setdefault(tuple((k, labels[k]) for k in by or [] if labels.get(k)), []).append(v)
            return [(dict(k), float(AGGREGATES[name](vs))) for k, vs in groups.items()]
        self.take("(")
        if name == "rate":
            vector = self.selector()
            self.take("[")
            self.ranges.add(self.take(kind="dur"))
            self.take("]")
            out = [({k: v for k, v in labels.items() if k != "__name__"}, v) for labels, v in vector]
        elif name == "label_replace":
            vector, args = self.binary(0), []
            for _ in range(4):
                self.take(",")
                args.append(self.take(kind="str"))
            dst, repl, src, regex = args
            out = []
            for labels, v in vector:
                m = re.fullmatch(regex, labels.get(src, ""))
                if m:
                    labels = {**labels, dst: m.expand(re.sub(r"\$\{?(\d+)\}?", r"\\\1", repl))}
                out.append(({k: x for k, x in labels.items() if x}, v))
            if len({frozenset(labels.items()) for labels, _ in out}) != len(out):
                raise BadQuery("vector cannot contain metrics with the same labelset")
        elif name == "histogram_quantile":
            q = self.binary(0)
            self.take(",")
            out = self.quantile(q, self.binary(0))
        elif name == "vector":
            out = [({}, self.binary(0))]
        else:
            raise BadQuery("unknown function %s" % name)
        self.take(")")
        return out

    @staticmethod
    def quantile(q, vector):
        groups = {}
        for labels, v in vector:
            if "le" in labels:
                key = tuple(sorted((k, x) for k, x in labels.items() if k != "le"))
                groups.setdefault(key, []).append((math.inf if labels["le"] == "+Inf" else float(labels["le"]), v))
        out = []
        for key, buckets in groups.items():
            buckets.sort()
            rank, low, below, value = q * buckets[-1][1], 0.0, 0.0, math.nan
            for le, count in buckets:
                if count >= rank and count:
                    value = low if le == math.inf else low + (le - low) * (rank - below) / ((count - below) or 1)
                    break
                low, below = le, count
            out.append((dict(key), value))
        return out


class FakePrometheus:
    """/api/v1/query over `series`, a list the test fills. With TOKEN, any other Authorization is a 401."""

    def __init__(self, test, token=None):
        self.series, self.queries, self.auth, self.token = [], [], [], token
        fake = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_args):
                return

            def do_GET(self):  # noqa: N802
                url = urlparse(self.path)
                fake.auth.append(self.headers.get("Authorization", ""))
                if fake.token and fake.auth[-1] != "Bearer " + fake.token:
                    return self.answer(401, {"status": "error", "error": "unauthorized"})
                if url.path != "/api/v1/query":
                    return self.answer(404, {"status": "error", "error": "not found"})
                text = parse_qs(url.query).get("query", [""])[0]
                fake.queries.append(text)
                try:
                    return self.answer(200, fake.ask(text))
                except BadQuery as exc:
                    return self.answer(400, {"status": "error", "errorType": "bad_data", "error": str(exc)})

            def answer(self, code, doc):
                body = json.dumps(doc).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        test.addCleanup(server.server_close)
        test.addCleanup(server.shutdown)
        self.url = "http://127.0.0.1:%d" % server.server_port

    def ask(self, text):
        value = Query(text, self.series).value
        vector = [({}, value)] if isinstance(value, float) else value
        return {"status": "success", "data": {"resultType": "vector", "result": [
            {"metric": labels, "value": [1, "NaN" if math.isnan(v) else repr(v)]} for labels, v in vector]}}

    def by_version(self, text):
        """{service_version: value} of a query's answer; a series with no version is left out."""
        return {labels["service_version"]: v for labels, v in Query(text, self.series).value if "service_version" in labels}
