"""Regression tests: envoy-canary's readiness probes run when the probe image has its own entrypoint.

Spec (found by the wrapper-canary job, ADR 0140; probes from ADR 0098 §3-4):
under the wrapper, the compose `probe` service is the full lights-out image,
whose ENTRYPOINT is the lights-out entrypoint script. A probe that runs
`docker-compose run ... probe python3 ...` hands `python3` to that entrypoint as
a command word, which it does not know: it exits 1 and `lights-out up` on an
uninstrumented workload failed its readiness in 3 s. So neither
`adapters/envoy-canary/ready.sh` (the `tcp` probe) nor
`adapters/envoy-canary/deploy.sh` may depend on the image's entrypoint to run
python3.

The fake `docker-compose` below behaves like that image. Run without an
entrypoint override it fails the way the lights-out entrypoint does on an
unknown command (NO-GO line, exit 1); with `--entrypoint python3` it runs the
remaining arguments, stdin passed through, with the real python3. The probe's
own socket connect is then real, against a TCP or HTTP listener started here.
What a Compose network's DNS does for the service names the probes dial
(`backend`, `backend-canary`) is stood in for by a `sitecustomize.py` on the
python3 the fake starts, which resolves those names to 127.0.0.1; the probe
script itself is not touched. A fake `curl` answers ENVOY_ADMIN_URL/ready, and
a fake `jq` stands in for the override file deploy.sh writes.
"""

from __future__ import annotations

import http.server
import os
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
READY = ROOT / "adapters" / "envoy-canary" / "ready.sh"
DEPLOY = ROOT / "adapters" / "envoy-canary" / "deploy.sh"

TOOLS = ("sleep", "mktemp", "rm", "cat")

FAKE_COMPOSE = """#!/bin/sh
# Compose, whose `probe` service is an image with its own ENTRYPOINT.
printf '%s\\n' "$*" >> @LOG@
while [ "$#" -gt 0 ]; do
  case "$1" in
    --profile) shift 2 ;;
    *) break ;;
  esac
done
sub=${1:-}
[ "$#" -gt 0 ] && shift
case "$sub" in
  up) exit 0 ;;
  run) ;;
  *) printf 'fake docker-compose: unsupported subcommand %s\\n' "$sub" >&2; exit 64 ;;
esac
entrypoint=
while [ "$#" -gt 0 ]; do
  case "$1" in
    --entrypoint) entrypoint=$2; shift 2 ;;
    --entrypoint=*) entrypoint=${1#--entrypoint=}; shift ;;
    -*) shift ;;
    *) break ;;
  esac
done
service=${1:-}
[ "$#" -gt 0 ] && shift
if [ "$service" != probe ]; then
  printf 'fake docker-compose: no such service: %s\\n' "$service" >&2
  exit 64
fi
if [ -z "$entrypoint" ]; then
  # The image's own ENTRYPOINT receives the command word and does not know it.
  printf "NO-GO: lights-out -- unknown command '%s'\\n" "${1:-}"
  exit 1
fi
case "$entrypoint" in
  python3) exec @PYTHON@ "$@" ;;
  *) printf 'fake docker-compose: no %s in the probe image\\n' "$entrypoint" >&2; exit 127 ;;
esac
"""

SITECUSTOMIZE = """\
import os
import socket

_hosts = dict(kv.split("=", 1) for kv in os.environ.get("FAKE_COMPOSE_HOSTS", "").split(",") if kv)
_getaddrinfo = socket.getaddrinfo


def getaddrinfo(host, *args, **kwargs):
    return _getaddrinfo(_hosts.get(host, host), *args, **kwargs)


socket.getaddrinfo = getaddrinfo
"""


class _TcpListener:
    """Accepts connections and remembers that one arrived."""

    def __init__(self) -> None:
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(8)
        self.sock.settimeout(0.1)
        self.port = self.sock.getsockname()[1]
        self.accepted = threading.Event()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self.sock.accept()
            except (TimeoutError, OSError):
                continue
            self.accepted.set()
            conn.close()

    def close(self) -> None:
        self._stop.set()
        self._thread.join(timeout=2)
        self.sock.close()


class _HttpServer:
    """Answers every GET with 200 and remembers the paths asked for."""

    def __init__(self) -> None:
        self.paths: list[str] = []
        paths = self.paths

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                paths.append(self.path)
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"ok")

            def log_message(self, *_args):
                return

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self._thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self._thread.join(timeout=2)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class ProbeImageWithOwnEntrypointBase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="envoy-probe-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)

        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        for tool in TOOLS:
            found = shutil.which(tool)
            self.assertIsNotNone(found, f"{tool} is not on PATH")
            (self.bin / tool).symlink_to(found)

        self.compose_log = self.tmp / "compose.log"
        self.curl_log = self.tmp / "curl.log"
        self._script(
            "docker-compose",
            FAKE_COMPOSE.replace("@LOG@", shlex.quote(str(self.compose_log))).replace("@PYTHON@", shlex.quote(sys.executable)),
        )
        self._script("curl", f"#!/bin/sh\nprintf '%s\\n' \"$*\" >> {shlex.quote(str(self.curl_log))}\nexit 0\n")
        self._script("jq", "#!/bin/sh\nprintf '{}\\n'\n")

        self.site = self.tmp / "site"
        self.site.mkdir()
        (self.site / "sitecustomize.py").write_text(SITECUSTOMIZE, encoding="utf-8")

    def _script(self, name: str, text: str) -> None:
        path = self.bin / name
        path.write_text(text, encoding="utf-8")
        path.chmod(0o755)

    def _listener(self) -> _TcpListener:
        listener = _TcpListener()
        self.addCleanup(listener.close)
        return listener

    def _env(self, extra: dict[str, str]) -> dict[str, str]:
        env = {
            "PATH": str(self.bin),
            "HOME": str(self.tmp),
            "PYTHONPATH": str(self.site),
            "FAKE_COMPOSE_HOSTS": "backend=127.0.0.1,backend-canary=127.0.0.1",
        }
        env.update(extra)
        return env

    def _sh(self, script: Path, args: list[str], extra_env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["/bin/sh", str(script), *args],
            cwd=self.tmp, env=self._env(extra_env), capture_output=True, text=True, check=False, timeout=60,
        )

    def _compose(self, args: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(self.bin / "docker-compose"), *args],
            cwd=self.tmp, env=self._env({}), capture_output=True, text=True, check=False, timeout=60,
        )

    def _compose_calls(self) -> list[str]:
        return self.compose_log.read_text(encoding="utf-8").splitlines() if self.compose_log.is_file() else []


class ProbeImageFakeBehavesLikeTheLightsOutImageTests(ProbeImageWithOwnEntrypointBase):
    """The fake must reproduce the defect, or the tests below prove nothing."""

    def test_python3_without_an_entrypoint_override_fails_as_an_unknown_command(self) -> None:
        res = self._compose(["run", "--rm", "-T", "--no-deps", "probe", "python3", "-c", "print(1)"])
        self.assertEqual(res.returncode, 1, res.stderr)
        self.assertTrue(res.stdout.startswith("NO-GO: "), res.stdout)
        self.assertIn("unknown command 'python3'", res.stdout)

    def test_entrypoint_python3_runs_the_remaining_args_with_stdin_passed_through(self) -> None:
        res = subprocess.run(
            [str(self.bin / "docker-compose"), "run", "--rm", "-T", "--no-deps", "--entrypoint", "python3",
             "probe", "-", "a", "b"],
            input="import sys\nprint(sys.argv[1:])\n",
            cwd=self.tmp, env=self._env({}), capture_output=True, text=True, check=False, timeout=60,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout.strip(), "['a', 'b']")

    def test_the_name_the_probe_dials_resolves_to_the_local_listener(self) -> None:
        listener = self._listener()
        res = subprocess.run(
            [str(self.bin / "docker-compose"), "run", "--entrypoint", "python3", "probe", "-c",
             f"import socket; socket.create_connection(('backend', {listener.port}), timeout=2).close()"],
            cwd=self.tmp, env=self._env({}), capture_output=True, text=True, check=False, timeout=60,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(listener.accepted.wait(2), "the connect to `backend` never reached the listener")


class ReadyTcpProbeTests(ProbeImageWithOwnEntrypointBase):
    """ready.sh, WORKLOAD_HEALTH_PROBE=tcp[:port]: Envoy's admin answers, then the backend's port accepts."""

    ENVOY_ADMIN = "http://envoy-admin.test:9901"

    def _ready(self, probe: str, **extra: str) -> subprocess.CompletedProcess[str]:
        env = {"WORKLOAD_HEALTH_PROBE": probe, "ENVOY_ADMIN_URL": self.ENVOY_ADMIN, "READY_TIMEOUT": "10", **extra}
        return self._sh(READY, [], env)

    def test_tcp_port_probe_connects_although_the_probe_image_has_its_own_entrypoint(self) -> None:
        listener = self._listener()
        res = self._ready(f"tcp:{listener.port}")
        self.assertEqual(res.returncode, 0, f"stdout: {res.stdout!r} stderr: {res.stderr!r}")
        self.assertEqual(res.stdout, "")
        self.assertTrue(listener.accepted.is_set(), "the probe never connected to the backend port")
        self.assertTrue(any(c.startswith("run ") for c in self._compose_calls()), self._compose_calls())
        self.assertIn(f"{self.ENVOY_ADMIN}/ready", self.curl_log.read_text(encoding="utf-8"))

    def test_bare_tcp_probe_dials_the_workload_port(self) -> None:
        listener = self._listener()
        res = self._ready("tcp", WORKLOAD_PORT=str(listener.port))
        self.assertEqual(res.returncode, 0, f"stdout: {res.stdout!r} stderr: {res.stderr!r}")
        self.assertTrue(listener.accepted.is_set(), "the probe never connected to the workload port")

    def test_tcp_probe_still_fails_when_nothing_listens(self) -> None:
        port = _free_port()
        res = self._ready(f"tcp:{port}", READY_TIMEOUT="1")
        self.assertEqual(res.returncode, 1, f"stdout: {res.stdout!r} stderr: {res.stderr!r}")
        self.assertEqual(res.stdout, "")
        self.assertNotEqual(res.stderr.strip(), "", "a timeout must say why on stderr")


# What the probe's python3 sees of the network, for the tests below: only the
# ports in FAKE_ONLY_PORTS accept (the machine this runs on has services of its
# own, which a scan of every port would find), and the ports tried are written
# to FAKE_TRIED_LOG when the process ends.
PORT_GUARD = """
import atexit

_only = {int(p) for p in os.environ.get("FAKE_ONLY_PORTS", "").split(",") if p}
_tried = set()
_connect = socket.socket.connect
_connect_ex = socket.socket.connect_ex


def _port(address):
    return address[1] if isinstance(address, tuple) and len(address) >= 2 else None


def _connect_guarded(self, address):
    port = _port(address)
    if port is not None:
        _tried.add(port)
        if _only and port not in _only:
            raise ConnectionRefusedError(111, "Connection refused")
    return _connect(self, address)


def _connect_ex_guarded(self, address):
    port = _port(address)
    if port is not None:
        _tried.add(port)
        if _only and port not in _only:
            return 111
    return _connect_ex(self, address)


socket.socket.connect = _connect_guarded
socket.socket.connect_ex = _connect_ex_guarded


def _dump():
    path = os.environ.get("FAKE_TRIED_LOG")
    if path and _tried:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(" ".join(str(p) for p in sorted(_tried)) + "\\n")


atexit.register(_dump)
"""


class ReadyTcpProbeNamesThePortTests(ProbeImageWithOwnEntrypointBase):
    """docs/adr/0143 §6: when the TCP probe runs out of time, the probe
    container, already on the plane's network, tries every port of `backend`
    once, and ready.sh ends with one of

      ...tcp:8000 not ready after 180s; the container listens on 9898: set
        WORKLOAD_PORT=9898 and WORKLOAD_HEALTH_PROBE=tcp:9898 in
        .lights-out/workload.env and commit
      ...; the container listens on no port the plane can reach

    It needs nothing from the image, so it works on `scratch`: the probe is the
    plane's own image run with its python3, as the tests above have it. `up`
    never switches port by itself: the contract is what was committed."""

    ENVOY_ADMIN = "http://envoy-admin.test:9901"

    def setUp(self) -> None:
        super().setUp()
        with open(self.site / "sitecustomize.py", "a", encoding="utf-8") as fh:
            fh.write(PORT_GUARD)
        self.tried_log = self.tmp / "tried.log"

    def _ready(self, probe: str, only: list[int], **extra: str) -> subprocess.CompletedProcess[str]:
        env = {
            "WORKLOAD_HEALTH_PROBE": probe,
            "ENVOY_ADMIN_URL": self.ENVOY_ADMIN,
            "READY_TIMEOUT": "1",
            "FAKE_ONLY_PORTS": ",".join(str(p) for p in only),
            "FAKE_TRIED_LOG": str(self.tried_log),
            **extra,
        }
        return self._sh(READY, [], env)

    def _unlisted_port(self, other: int) -> int:
        port = _free_port()
        while port == other:
            port = _free_port()
        return port

    def _tried(self) -> set[int]:
        tried: set[int] = set()
        if self.tried_log.is_file():
            for line in self.tried_log.read_text(encoding="utf-8").splitlines():
                tried.update(int(p) for p in line.split())
        return tried

    def test_it_names_the_port_the_container_listens_on(self) -> None:
        listener = self._listener()
        wrong = self._unlisted_port(listener.port)
        res = self._ready(f"tcp:{wrong}", [listener.port])
        self.assertEqual(res.returncode, 1, f"stdout: {res.stdout!r} stderr: {res.stderr!r}")
        self.assertEqual(res.stdout, "")
        self.assertEqual(len(res.stderr.splitlines()), 1, res.stderr)
        want = (
            f"tcp:{wrong} not ready after 1s; the container listens on {listener.port}: "
            f"set WORKLOAD_PORT={listener.port} and WORKLOAD_HEALTH_PROBE=tcp:{listener.port} in "
        )
        self.assertIn(want, res.stderr)
        self.assertRegex(res.stderr, r" in \S*workload\.env and commit\n$")

    def test_the_bare_tcp_probe_names_8000_as_the_one_it_waited_for(self) -> None:
        listener = self._listener()
        res = self._ready("tcp", [listener.port])
        self.assertEqual(res.returncode, 1, f"stdout: {res.stdout!r} stderr: {res.stderr!r}")
        self.assertIn(
            f"tcp:8000 not ready after 1s; the container listens on {listener.port}: "
            f"set WORKLOAD_PORT={listener.port} and WORKLOAD_HEALTH_PROBE=tcp:{listener.port} in ",
            res.stderr,
        )

    def test_a_container_that_listens_on_no_port_the_plane_can_reach(self) -> None:
        wrong = _free_port()
        elsewhere = self._unlisted_port(wrong)
        res = self._ready(f"tcp:{wrong}", [elsewhere])
        self.assertEqual(res.returncode, 1, f"stdout: {res.stdout!r} stderr: {res.stderr!r}")
        self.assertEqual(res.stdout, "")
        self.assertEqual(len(res.stderr.splitlines()), 1, res.stderr)
        self.assertIn(
            f"tcp:{wrong} not ready after 1s; the container listens on no port the plane can reach",
            res.stderr,
        )
        self.assertNotIn("WORKLOAD_PORT=", res.stderr)

    def test_every_port_of_backend_is_tried(self) -> None:
        listener = self._listener()
        wrong = self._unlisted_port(listener.port)
        self._ready(f"tcp:{wrong}", [listener.port])
        tried = self._tried()
        missing = [p for p in range(1, 65536) if p not in tried]
        self.assertEqual(missing[:5], [], f"{len(missing)} ports were never tried")

    def test_a_probe_that_connects_says_nothing_and_scans_nothing(self) -> None:
        listener = self._listener()
        res = self._ready(f"tcp:{listener.port}", [listener.port])
        self.assertEqual((res.returncode, res.stdout, res.stderr), (0, "", ""))
        self.assertLess(len(self._tried()), 100, "a probe that connected still went through every port")

    def test_the_admin_not_ready_is_still_the_admins_line(self) -> None:
        self._script("curl", "#!/bin/sh\nexit 22\n")
        res = self._ready(f"tcp:{_free_port()}", [])
        self.assertEqual(res.returncode, 1)
        self.assertIn("envoy-canary admin not ready after 1s", res.stderr)
        self.assertNotIn("the container listens", res.stderr)


class DeployProbeTests(ProbeImageWithOwnEntrypointBase):
    """deploy.sh <version> <image>: starts backend-canary, then probes it from the `probe` service."""

    IMAGE = "app@sha256:" + "0" * 64

    def _deploy(self, **extra: str) -> subprocess.CompletedProcess[str]:
        return self._sh(DEPLOY, ["v1", self.IMAGE], {"READY_TIMEOUT": "10", **extra})

    def test_default_http_probe_reaches_the_canary_although_the_probe_image_has_its_own_entrypoint(self) -> None:
        server = _HttpServer()
        self.addCleanup(server.close)
        res = self._deploy(WORKLOAD_PORT=str(server.port))
        self.assertEqual(res.returncode, 0, f"stdout: {res.stdout!r} stderr: {res.stderr!r}")
        self.assertIn("/healthz", server.paths)
        calls = self._compose_calls()
        self.assertTrue(any(c.startswith("--profile canary up ") and "backend-canary" in c for c in calls), calls)
        self.assertTrue(any(c.startswith("run ") for c in calls), calls)

    def test_tcp_probe_connects_although_the_probe_image_has_its_own_entrypoint(self) -> None:
        listener = self._listener()
        res = self._deploy(WORKLOAD_HEALTH_PROBE=f"tcp:{listener.port}")
        self.assertEqual(res.returncode, 0, f"stdout: {res.stdout!r} stderr: {res.stderr!r}")
        self.assertTrue(listener.accepted.is_set(), "the probe never connected to the canary's port")

    def test_probe_still_fails_when_nothing_listens(self) -> None:
        port = _free_port()
        res = self._deploy(WORKLOAD_HEALTH_PROBE=f"tcp:{port}", READY_TIMEOUT="1")
        self.assertEqual(res.returncode, 1, f"stdout: {res.stdout!r} stderr: {res.stderr!r}")
        self.assertNotEqual(res.stderr.strip(), "", "a failed probe must say why on stderr")


if __name__ == "__main__":
    unittest.main()
