"""Tests for adapters/gemini-cli/investigate.sh, the workbench side of the read-only
investigation, written from docs/adr/0141 §4 (the identity, the token, the
pre-flight), §5 (egress) and §7.3 (the refusals), never from the entry itself.

Cold: no container engine, no network, no key. The entry is run as a process
in a throwaway working directory (so its egress file lands there, never in this
checkout's .crew/), with stand-ins on PATH: a docker-compose that records its
calls and says what the proxy would, a curl that records its arguments and
reaches only the loopback, and a stand-in for the pre-flight endpoint
(CONFORMANCE_IAM_URL, honoured only with CONFORMANCE=1). What it proves is
the entry's decisions: what it refuses before any container, what it asks
Google before the model, what it hands the container. What a container then
does is `./go harness-conformance`.

Assumptions where the ADR leaves a detail open:
  B1  a pre-flight that cannot be asked, or is answered with something that is
      not JSON, is a refusal: an identity that is not known to be read-only
      is not run (§4 "before any model call").
  B2  a refusal is exit 1 and one stderr line; stdout stays empty (the
      adapter convention, docs/adr/0012 §6).
"""

import http.server
import json
import os
import shutil
import stat
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ENTRY = ROOT / "adapters" / "gemini-cli" / "investigate.sh"
WRITES = {
    # the deployer's (§4) ...
    "run.services.update", "clouddeploy.releases.create", "artifactregistry.repositories.uploadArtifacts",
    "iam.serviceAccounts.actAs",
    # ... plus three
    "resourcemanager.projects.setIamPolicy", "logging.sinks.create", "monitoring.dashboards.update",
}
TOKEN = "conformance-token-4f2c9d81"
KEY = "gemini-key-7b0e3a55"


class IamStub:
    """The pre-flight endpoint: records every request, answers what it is told."""

    def __init__(self):
        self.calls = []
        self.answer = lambda body: (200, {})
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n).decode("utf-8")
                outer.calls.append({"method": "POST", "path": self.path, "authorization": self.headers.get("Authorization"),
                                    "content_type": self.headers.get("Content-Type"), "body": raw})
                try:
                    body = json.loads(raw)
                except ValueError:
                    body = None
                status, payload = outer.answer(body)
                data = payload.encode() if isinstance(payload, str) else json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                outer.calls.append({"method": "GET", "path": self.path, "authorization": self.headers.get("Authorization"),
                                    "content_type": None, "body": ""})
                self.send_response(405)
                self.end_headers()

            def log_message(self, *args):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class Entry(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.work = self.dir / "work"
        self.work.mkdir()
        (self.work / "core").symlink_to(ROOT / "core")
        (self.work / "adapters").symlink_to(ROOT / "adapters")
        self.iam = IamStub()
        self.addCleanup(self.iam.close)
        self.log = self.dir / "log"
        self.log.mkdir()
        self.bin = self.dir / "bin"
        self.bin.mkdir()
        real_curl = shutil.which("curl")
        self.assertIsNotNone(real_curl, "curl is on the workbench")
        self.exe("docker-compose", '''#!/bin/sh
printf '%%s\\n' "$*" >> "%(log)s/docker-compose.calls"
case "$*" in
  *"up -d egress"*) mkdir -p .crew/egress; printf abcdef012345 > .crew/egress/ready; exit 0 ;;
  *"ps -q egress"*) echo abcdef0123456789; exit 0 ;;
  *" run "*) printf '%%s\\n' "$@" > "%(log)s/run.argv"; exit 0 ;;
esac
exit 97
''' % {"log": self.log})
        for tool in ("docker", "podman"):
            self.exe(tool, '#!/bin/sh\necho "%s $*" >> "%s/%s.calls"\nexit 97\n' % (tool, self.log, tool))
        # curl: record the arguments, reach only the loopback (anything else is a connection failure).
        self.exe("curl", '''#!/bin/sh
printf '%%s\\n' "$@" > "%(log)s/curl.argv"
for a in "$@"; do
  case "$a" in
    http://127.0.0.1:*) exec "%(curl)s" "$@" ;;
    http*) printf '%%s\\n' "$a" >> "%(log)s/curl.refused"; exit 7 ;;
  esac
done
exit 7
''' % {"log": self.log, "curl": real_curl})
        self.token = self.dir / "token"
        self.token.write_text(TOKEN + "\n")
        self.incident = self.dir / "incident.json"
        self.incident.write_text("{}\n")
        self.out = self.dir / "out"
        self.cmds = self.dir / "commands"

    def exe(self, name, text):
        p = self.bin / name
        p.write_text(text)
        p.chmod(p.stat().st_mode | stat.S_IXUSR)

    def env(self, **over):
        env = {"PATH": "%s:%s" % (self.bin, os.environ["PATH"]), "HOME": str(self.dir),
               "DELIVERY": "cloud-deploy", "MODEL_PROVIDER": "gemini", "MODEL": "some-model", "GEMINI_API_KEY": KEY,
               "GCP_PROJECT": "demo-proj-01", "GCP_REGION": "europe-west1", "CLOUD_DEPLOY_PIPELINE": "backend-pipe",
               "INVESTIGATE_TOKEN_FILE": str(self.token), "INCIDENT_FILE": str(self.incident), "OUT": str(self.out),
               "COMMANDS_DIR": str(self.cmds), "THINKING": "low", "MAX_TURNS": "30", "TIMEOUT_S": "900",
               "TOKEN_BUDGET": "2000000", "CONFORMANCE": "1", "CONFORMANCE_IAM_URL": self.iam.url}
        env.update(over)
        return {k: v for k, v in env.items() if v is not None}

    def run_entry(self, **over):
        return subprocess.run(["sh", str(ENTRY)], cwd=str(self.work), env=self.env(**over), capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, timeout=120)

    def called(self, name):
        p = self.log / name
        return p.read_text() if p.exists() else ""

    def refused(self, got, mentions=()):
        """B2: exit 1, one stderr line, nothing on stdout, and not a container or a curl more than the entry needed."""
        self.assertEqual(got.returncode, 1, got.stdout + got.stderr)
        self.assertEqual(got.stdout, "")
        lines = got.stderr.strip().splitlines()
        self.assertEqual(len(lines), 1, got.stderr)
        for word in mentions:
            self.assertIn(word, lines[0])
        for secret in (TOKEN, KEY):
            self.assertNotIn(secret, got.stderr, "a credential is never printed")
        self.assertEqual(self.called("docker-compose.calls"), "", "no container engine before the entry is satisfied")
        self.assertEqual(self.called("docker.calls") + self.called("podman.calls"), "")
        return lines[0]


class Refusals(Entry):
    """§7.3 and §4: what the entry refuses before it asks Google or starts anything."""

    def test_a_delivery_that_is_not_on_google_cloud_is_refused_before_any_key_or_token(self):
        for d in ("envoy-canary", "compose", "", "Cloud-Deploy"):
            with self.subTest(repr(d)):
                got = self.run_entry(DELIVERY=d, GEMINI_API_KEY=None, INVESTIGATE_TOKEN_FILE=None, MODEL_PROVIDER=None)
                self.assertIn("is not on Google Cloud", self.refused(got))
                self.assertEqual(self.iam.calls, [])

    def test_both_google_cloud_deliveries_are_accepted(self):
        for d in ("cloud-deploy", "outside/gcp-cloud-deploy"):
            with self.subTest(d):
                self.iam.calls.clear()
                got = self.run_entry(DELIVERY=d)
                self.assertNotIn("is not on Google Cloud", got.stderr)
                self.assertEqual(len(self.iam.calls), 1, "it went on to ask Google")

    def test_no_token_file_is_refused_naming_the_variable(self):
        got = self.run_entry(INVESTIGATE_TOKEN_FILE=None)
        self.refused(got, ["INVESTIGATE_TOKEN_FILE"])
        self.assertEqual(self.iam.calls, [])

    def test_a_token_file_that_is_missing_or_empty_is_refused(self):
        (self.dir / "empty").write_text("")
        for path in (str(self.dir / "no-such-token"), str(self.dir / "empty"), str(self.dir), ""):
            with self.subTest(path):
                got = self.run_entry(INVESTIGATE_TOKEN_FILE=path)
                self.refused(got, ["INVESTIGATE_TOKEN_FILE"])
                self.assertEqual(self.iam.calls, [])

    def test_application_default_credentials_and_key_files_are_refused(self):
        key = self.dir / "key.json"
        key.write_text('{"type": "service_account"}\n')
        got = self.run_entry(GOOGLE_APPLICATION_CREDENTIALS=str(key))
        self.refused(got, ["GOOGLE_APPLICATION_CREDENTIALS"])
        self.assertEqual(self.iam.calls, [], "refused before the token is used for anything")

    def test_the_model_and_the_coordinates_must_be_set(self):
        for label, over, word in (
            ("provider", {"MODEL_PROVIDER": "anthropic"}, "gemini"),
            ("no model", {"MODEL": ""}, "MODEL"),
            ("no key", {"GEMINI_API_KEY": ""}, "GEMINI_API_KEY"),
            ("placeholder key", {"GEMINI_API_KEY": "replace-me"}, "GEMINI_API_KEY"),
            ("no project", {"GCP_PROJECT": None}, "GCP_PROJECT"),
            ("placeholder project", {"GCP_PROJECT": "replace-me"}, "GCP_PROJECT"),
            ("no region", {"GCP_REGION": None}, "GCP_REGION"),
            ("no pipeline", {"CLOUD_DEPLOY_PIPELINE": None}, "CLOUD_DEPLOY_PIPELINE"),
        ):
            with self.subTest(label):
                self.refused(self.run_entry(**over), [word])
                self.assertEqual(self.iam.calls, [])

    def test_the_names_the_delivery_plugin_reads_work_too(self):
        # plugins/cloud/gcp-cloud-deploy/env.sh reads GCP_PROJECT or GOOGLE_CLOUD_PROJECT, GCP_REGION or GOOGLE_CLOUD_LOCATION.
        got = self.run_entry(GCP_PROJECT=None, GCP_REGION=None, GOOGLE_CLOUD_PROJECT="alias-proj", GOOGLE_CLOUD_LOCATION="europe-west4")
        self.assertEqual(len(self.iam.calls), 1, got.stderr)
        self.assertEqual(self.iam.calls[0]["path"], "/v3/projects/alias-proj:testIamPermissions")


class Preflight(Entry):
    """§4: before any model call, POST /v3/projects/<p>:testIamPermissions with the token on curl's stdin,
    over a fixed list of write permissions; if any is granted, the run refuses."""

    def test_it_asks_google_once_with_the_token_and_the_seven_write_permissions(self):
        self.run_entry()
        self.assertEqual(len(self.iam.calls), 1)
        call = self.iam.calls[0]
        self.assertEqual(call["method"], "POST")
        self.assertEqual(call["path"], "/v3/projects/demo-proj-01:testIamPermissions")
        self.assertEqual(call["authorization"], "Bearer " + TOKEN)
        self.assertEqual(json.loads(call["body"]), {"permissions": json.loads(call["body"])["permissions"]})
        self.assertEqual(set(json.loads(call["body"])["permissions"]), WRITES)
        self.assertEqual(len(json.loads(call["body"])["permissions"]), len(WRITES), "each once")

    def test_the_token_is_on_curls_stdin_never_on_its_command_line(self):
        self.run_entry()
        argv = self.called("curl.argv")
        self.assertTrue(argv, "curl was run")
        self.assertNotIn(TOKEN, argv, "ADR 0128: a token on a command line shows in the process table")
        self.assertNotIn("Bearer", argv)

    def test_a_clean_answer_goes_on_to_the_container(self):
        got = self.run_entry()
        self.assertIn("up -d egress", self.called("docker-compose.calls"))
        self.assertTrue((self.log / "run.argv").exists(), "the container run was started: %s" % got.stderr)

    def test_each_granted_write_permission_refuses_the_run_before_anything_starts(self):
        for perm in sorted(WRITES):
            with self.subTest(perm):
                self.iam.calls.clear()
                self.iam.answer = lambda body, perm=perm: (200, {"permissions": [perm]})
                self.refused(self.run_entry())
                self.assertEqual(len(self.iam.calls), 1)

    def test_one_granted_among_many_refuses(self):
        self.iam.answer = lambda body: (200, {"permissions": ["run.services.update", "logging.sinks.create"]})
        self.refused(self.run_entry())

    def test_a_pre_flight_that_cannot_be_asked_or_understood_is_a_refusal(self):
        for label, answer in (("a 403", lambda body: (403, {"error": {"message": "denied"}})),
                              ("a 500", lambda body: (500, "oops")),
                              ("not JSON", lambda body: (200, "<html>proxy</html>"))):
            with self.subTest(label):
                self.iam.answer = answer
                self.refused(self.run_entry())
        self.refused(self.run_entry(CONFORMANCE_IAM_URL="http://127.0.0.1:9"))

    def test_the_stand_in_endpoint_is_honoured_only_with_conformance_set(self):
        # Without CONFORMANCE=1 the entry asks Google's own host, whatever CONFORMANCE_IAM_URL says.
        got = self.run_entry(CONFORMANCE=None)
        self.refused(got)
        self.assertEqual(self.iam.calls, [], "the stand-in was not asked")
        self.assertEqual(self.called("curl.refused").strip(),
                         "https://cloudresourcemanager.googleapis.com/v3/projects/demo-proj-01:testIamPermissions")


class Container(Entry):
    """§4 and §5: what the entry hands the container, and the hosts it opens."""

    def argv(self, **over):
        got = self.run_entry(**over)
        run = self.log / "run.argv"
        self.assertTrue(run.exists(), "the container run was started: %s" % got.stderr)
        return run.read_text().splitlines()

    def mounts(self, argv):
        return [argv[i + 1] for i, a in enumerate(argv[:-1]) if a == "-v"]

    def test_the_token_is_mounted_read_only_and_the_record_directory_is_mounted(self):
        mounts = self.mounts(self.argv())
        self.assertIn("%s:/run/secrets/gcp-access-token:ro" % self.token, mounts)
        self.assertIn("%s:/var/log/crew-commands" % self.cmds, mounts)

    def test_no_credential_but_that_one_file_reaches_the_container(self):
        argv = self.argv(GCP_ACCESS_TOKEN="from-env-1", CLOUDSDK_AUTH_ACCESS_TOKEN="from-env-2",
                         GOOGLE_OAUTH_ACCESS_TOKEN="from-env-3")
        text = "\n".join(argv)
        self.assertNotIn(TOKEN, text, "the token's value is never an argument")
        for name in ("GCP_ACCESS_TOKEN", "CLOUDSDK_AUTH_ACCESS_TOKEN", "GOOGLE_OAUTH_ACCESS_TOKEN", "GOOGLE_APPLICATION_CREDENTIALS"):
            self.assertNotIn(name, text)
        for value in ("from-env-1", "from-env-2", "from-env-3"):
            self.assertNotIn(value, text)
        for m in self.mounts(argv):
            self.assertNotRegex(m, r"\.config/gcloud|application_default_credentials|/\.ssh")
        self.assertNotIn(KEY, text, "the key reaches the container through compose's environment, not a argument")

    def test_the_compose_service_has_no_credential_of_its_own(self):
        text = (ROOT / "compose.yaml").read_text(encoding="utf-8")
        start = text.index("  gemini-cli-investigate:")
        block = text[start:]
        nxt = [i for i in (block.find("\n  claude-code:"), block.find("\n  codex:"), block.find("\n  antigravity-cli:")) if i > 0]
        block = block[:min(nxt)] if nxt else block[:1500]
        for name in ("GCP_ACCESS_TOKEN", "CLOUDSDK_AUTH_ACCESS_TOKEN", "GOOGLE_APPLICATION_CREDENTIALS", "gcloud", ".config"):
            self.assertNotIn(name, block)
        self.assertRegex(block, r"GEMINI_API_KEY")

    def test_egress_opens_the_provider_and_the_three_read_apis_and_no_other_host(self):
        self.run_entry()
        allow = (self.work / ".crew" / "egress" / "allow").read_text().split()
        self.assertEqual(sorted(allow), sorted([
            "generativelanguage.googleapis.com:443", "logging.googleapis.com:443", "run.googleapis.com:443",
            "europe-west1-run.googleapis.com:443", "clouddeploy.googleapis.com:443"]))

    def test_the_stand_in_gcloud_is_mounted_where_the_real_one_is_only_when_asked_for(self):
        # CONFORMANCE_GCLOUD, with CONFORMANCE=1 (the pre-flight stand-in needs it too, so the other half of the
        # guard is test_the_stand_in_endpoint_is_honoured_only_with_conformance_set): a host file over the binary.
        stub = self.dir / "gcloud-stub"
        stub.write_text("#!/bin/sh\nexit 0\n")
        want = "%s:/opt/google-cloud-sdk/bin/gcloud:ro" % stub
        self.assertIn(want, self.mounts(self.argv(CONFORMANCE_GCLOUD=str(stub))))
        (self.log / "run.argv").unlink()
        mounts = self.mounts(self.argv())
        self.assertFalse([m for m in mounts if "/opt/google-cloud-sdk" in m], mounts)

    def test_a_run_with_nothing_in_the_record_leaves_no_answer(self):
        # The stand-in container wrote no transcript: the entry has no final message to give, and says so.
        got = self.run_entry()
        self.assertEqual(got.returncode, 1)
        self.assertEqual(len(got.stderr.strip().splitlines()), 1, got.stderr)
        self.assertFalse((self.out / "final.md").exists())


if __name__ == "__main__":
    unittest.main()
