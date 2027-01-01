"""docs/adr/0157: the Google Cloud delivery, through the real scripts, against a `gcloud` that behaves as
Google documents (ci/tests/gcloud_stub.py) and a Prometheus that evaluates the queries
(ci/tests/fake_promql.py). Written from the ADR, never from the scripts.

Every script is held to its port at each call: nothing on stdout from a verb that is not asked for
something, nothing on stderr when it succeeds, exactly one line when it does not.
"""

from __future__ import annotations

import http.server
import json
import os
import re
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from ci.tests.fake_promql import FakePrometheus, Query, revision_series
from ci.tests.gcloud_stub import Gcloud

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = "plugins/cloud/gcp-cloud-deploy"
ADAPTER = "adapters/cloud-deploy"
IMAGE = "europe-west1-docker.pkg.dev/demo-proj/apps/backend@sha256:" + "a" * 64
OLD, NEW = "0.1.0", "0.2.0-rc1"
PRINTS = ("status.sh", "canary-url.sh", "slo-promql.sh")
# What gcloud's own exporter leaves out of a service (docs/adr/0157 §2).
EXPORTER_DROPS = ("creationTimestamp", "generation", "resourceVersion", "selfLink", "uid")
EXPORTER_DROPS_ANNOTATIONS = (
    "serving.knative.dev/creator", "serving.knative.dev/lastModifier", "run.googleapis.com/client-name",
    "run.googleapis.com/client-version", "run.googleapis.com/creatorEmail", "run.googleapis.com/lastModifierEmail",
    "run.googleapis.com/operation-id")


class DeliveryCase(unittest.TestCase):
    DIR = PLUGIN

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.app_url = "http://127.0.0.1:9"  # nobody answers; ReadyCase serves one
        self.gcloud = None
        workload = self.root / "workload"
        workload.mkdir()
        self.base = {"PATH": "%s:%s" % (self.root / "bin", os.environ["PATH"]), "HOME": str(self.root)}
        self.env = {
            **self.base, "WORKLOAD": str(workload), "APP_URL": self.app_url, "READY_TIMEOUT": "2",
            "GCP_PROJECT": "demo-proj", "GCP_REGION": "europe-west1", "CLOUD_DEPLOY_PIPELINE": "backend-pipe",
            "CLOUD_DEPLOY_TARGET": "prod", "CLOUD_RUN_SERVICE": "backend", "CLOUD_DEPLOY_POLL_INTERVAL": "1",
        }

    def tearDown(self):
        # docs/adr/0157 §3: `targets rollback` waits behind the rollout it should undo.
        if self.gcloud:
            self.assertEqual(self.gcloud.calls("deploy", "targets", "rollback"), [])

    def stub(self, **options):
        self.gcloud = Gcloud(self.root / "bin", self.root / "state.json", self.root / "gcloud.log", self.app_url, **options)
        return self.gcloud

    def script(self, name, *args, env=None, **changes):
        env = {**(self.env if env is None else env), **changes}
        return subprocess.run(["sh", "%s/%s" % (self.DIR, name), *args], cwd=ROOT, env=env, capture_output=True,
                              text=True, check=False, timeout=120)

    def ok(self, name, *args, **changes):
        r = self.script(name, *args, **changes)
        self.assertEqual((r.returncode, r.stderr), (0, ""), "%s %s\n%s" % (name, " ".join(args), r.stdout))
        if name not in PRINTS:
            self.assertEqual(r.stdout, "", "%s %s must print nothing on stdout" % (name, " ".join(args)))
        return r.stdout

    def fails(self, name, *args, **changes):
        r = self.script(name, *args, **changes)
        self.assertNotEqual(r.returncode, 0, "%s %s was accepted" % (name, " ".join(args)))
        self.assertEqual(r.stdout, "")
        self.assertEqual(len(r.stderr.splitlines()), 1, "%s %s: want one line on stderr, got:\n%s" % (name, " ".join(args), r.stderr))
        self.assertTrue(r.stderr.strip())
        return r.stderr

    def assert_status(self, stable, canary, weight):
        got = json.loads(self.ok("status.sh"))
        self.assertEqual(got, {"stable": stable, "canary": canary, "weight": weight})
        self.assertIs(type(got["weight"]), int)

    def assert_back_to(self, version):
        """All the traffic on VERSION, no tag of a release left, nothing open."""
        g = self.gcloud
        self.assertEqual((g.split_by_version(), g.tags(), g.open_rollouts()), ({version: 100}, {}, []))
        self.assert_status(version, None, 0)

    def deployed(self, version=NEW, **options):
        g = self.stub(**{"released": True, **options})
        self.ok("deploy.sh", version, IMAGE)
        return g


class DeployTest(DeliveryCase):
    def test_a_deploy_lands_at_weight_0_and_the_serving_revision_keeps_everything(self):
        g = self.stub(released=True)
        old = g.split()
        self.ok("deploy.sh", NEW, IMAGE)
        self.assertEqual(g.split(), old)
        self.assertEqual([h["split"] for h in g.state()["history"]], [old], "the traffic never moved")
        self.assert_status(OLD, NEW, 0)
        self.assertEqual(g.version(g.tags()["canary"]), NEW)
        self.assertEqual(g.state()["rollouts"][-1]["phases"][0], {"id": "canary-0", "state": "SUCCEEDED"})
        self.assertEqual(self.ok("canary-url.sh"), "https://canary---backend-stub.a.run.app\n")

    def test_the_deployed_image_is_the_one_asked_for(self):
        for n, image in enumerate((IMAGE, "localhost:5000/apps/backend:sha-%s" % ("b" * 40))):
            with self.subTest(image=image):
                g = self.stub(released=True)
                self.ok("deploy.sh", "0.2.%d" % n, image)
                containers = g.revision(g.tags()["canary"])["spec"]["containers"]
                self.assertEqual([c["image"] for c in containers], [image])

    def test_the_manifest_carries_the_service_forward(self):
        g = self.stub(released=True)
        before = g.state()
        old = g.revision(next(iter(g.split())))
        self.ok("deploy.sh", NEW, IMAGE)
        new = g.revision(g.tags()["canary"])
        (was,), (is_now,) = old["spec"].pop("containers"), new["spec"].pop("containers")
        env = {e["name"]: e for e in was.pop("env")}
        self.assertEqual({e["name"]: e for e in is_now.pop("env")}, {**env, "APP_VERSION": {"name": "APP_VERSION", "value": NEW}})
        self.assertIn("valueFrom", env["DB_PASSWORD"], "a secret is among them")
        self.assertEqual(is_now, {**was, "image": IMAGE})  # the limits and the port
        self.assertEqual(new["spec"], old["spec"])  # the runtime account, the concurrency, the timeout
        for key in ("autoscaling.knative.dev/minScale", "autoscaling.knative.dev/maxScale", "run.googleapis.com/cpu-throttling"):
            self.assertEqual(new["metadata"]["annotations"].get(key), old["metadata"]["annotations"][key], key)
        meta = g.state()["service_meta"]
        self.assertEqual(meta["annotations"].get("run.googleapis.com/ingress"), before["service_meta"]["annotations"]["run.googleapis.com/ingress"])
        self.assertEqual(meta["labels"].get("team"), "demo")

    def test_the_version_is_an_annotation_and_app_version_and_no_label(self):
        g = self.deployed()
        rev = g.revision(g.tags()["canary"])
        self.assertEqual(rev["metadata"]["annotations"].get("lights-out.version"), NEW)
        self.assertEqual(g.version(g.tags()["canary"]), NEW)
        manifest = g.releases()[-1]["manifest"]
        for labels in (manifest["metadata"].get("labels"), manifest["spec"]["template"].get("metadata", {}).get("labels")):
            self.assertEqual([k for k in labels or {} if "lights-out" in k], [])

    def test_app_version_is_added_to_a_service_that_has_none(self):
        g = self.stub(released=True)
        st = g.state()
        st["template"]["spec"]["containers"][0]["env"].pop(0)
        g.write(st)
        self.ok("deploy.sh", NEW, IMAGE)
        self.assertEqual(g.version(g.tags()["canary"]), NEW)

    def test_what_the_platform_writes_is_not_sent_back(self):
        manifest = self.deployed().releases()[-1]["manifest"]
        self.assertEqual([k for k in EXPORTER_DROPS if k in manifest["metadata"]], [])
        self.assertEqual([k for k in EXPORTER_DROPS_ANNOTATIONS if k in manifest["metadata"].get("annotations", {})], [])
        self.assertNotIn("status", manifest)

    def test_the_release_source_goes_to_the_bucket_that_is_named(self):
        g = self.stub(released=True)
        self.ok("deploy.sh", NEW, IMAGE, CLOUD_DEPLOY_SOURCE_BUCKET="demo-proj-backend-releases")
        self.assertEqual(g.releases()[-1]["staging_dir"], "gs://demo-proj-backend-releases/source")


class FirstReleaseTest(DeliveryCase):
    def assert_baseline(self, release, digest):
        """RELEASE is the serving revision's own image, version and configuration, straight to stable."""
        self.assertEqual(release["initial_phase"], "stable")
        g = self.gcloud
        rollout = next(r for r in g.state()["rollouts"] if r["_release"] == release["name"])
        self.assertEqual(rollout["state"], "SUCCEEDED")
        rev = g.revision(rollout["_revision"])
        self.assertEqual(rev["status"]["imageDigest"], digest)
        self.assertEqual(g.version(rollout["_revision"]), OLD)
        self.assertEqual(rev["metadata"]["annotations"].get("lights-out.version"), OLD)
        self.assertEqual(release["manifest"]["metadata"]["annotations"].get("run.googleapis.com/ingress"), "internal-and-cloud-load-balancing")
        self.assertNotIn("serving.knative.dev/creator", release["manifest"]["spec"]["template"]["metadata"].get("annotations", {}))
        return rev

    def test_on_a_first_release_the_serving_revision_goes_out_first(self):
        g = self.stub()
        first = g.revision(next(iter(g.split())))
        self.ok("deploy.sh", NEW, IMAGE)
        self.assertEqual(len(g.releases()), 2)
        self.assert_baseline(g.releases()[0], first["status"]["imageDigest"])
        self.assertIn(g.releases()[1]["initial_phase"], (None, "canary-0"))
        self.assertEqual({json.dumps(s) for s in g.history_by_version()}, {json.dumps({OLD: 100})}, "the new version never had traffic")
        self.assert_status(OLD, NEW, 0)
        self.ok("shift.sh", "5")
        self.assert_status(OLD, NEW, 5)

    def test_it_is_the_image_that_serves_even_when_its_tag_has_moved(self):
        g = self.stub()
        digest = g.revision(next(iter(g.split())))["status"]["imageDigest"]
        st = g.state()
        st["images"][Gcloud.IMAGE] = "sha256:" + "f" * 64
        g.write(st)
        self.ok("deploy.sh", NEW, IMAGE)
        self.assert_baseline(g.releases()[0], digest)

    def test_it_is_the_configuration_that_serves_and_not_a_later_one(self):
        g = self.stub()
        st = g.state()
        st["template"]["spec"]["containers"][0]["env"][1]["value"] = "debug"  # a later revision nobody sent traffic to
        g.write(st)
        self.ok("deploy.sh", NEW, IMAGE)
        rev = self.assert_baseline(g.releases()[0], g.revision(next(iter(st["split"])))["status"]["imageDigest"])
        self.assertIn({"name": "LOG_LEVEL", "value": "warn"}, rev["spec"]["containers"][0]["env"])
        self.assertEqual(rev["spec"]["serviceAccountName"], "backend-runtime@demo-proj.iam.gserviceaccount.com")

    def test_a_release_on_another_target_is_not_one_on_this(self):
        g = self.stub(released=True)
        st = g.state()
        st["rollouts"][0]["targetId"] = "staging"
        g.write(st)
        self.ok("deploy.sh", NEW, IMAGE)
        self.assertEqual(len(g.releases()), 2)
        self.assertEqual(g.releases()[0]["initial_phase"], "stable")

    def test_none_when_the_last_successful_rollout_is_what_serves(self):
        g = self.deployed()
        self.assertEqual(len(g.releases()), 1)

    def test_one_more_after_a_promotion_was_rolled_back(self):
        g = self.deployed()
        digest = g.revision(next(iter(g.split())))["status"]["imageDigest"]
        for percent in ("5", "25", "100"):
            self.ok("shift.sh", percent)
        self.ok("rollback.sh")
        self.assert_back_to(OLD)
        seen = len(g.state()["history"])
        self.ok("deploy.sh", "0.3.0", IMAGE)
        self.assertEqual(len(g.releases()), 3)
        self.assert_baseline(g.releases()[1], digest)
        self.assertEqual([s for s in g.history_by_version()[seen:] if s != {OLD: 100}], [])
        self.assert_status(OLD, "0.3.0", 0)


class DeployFailsClosedTest(DeliveryCase):
    def test_when_canary_0_fails(self):
        self.stub(released=True, fail_phases=["canary-0"])
        self.fails("deploy.sh", NEW, IMAGE)
        self.assert_back_to(OLD)

    def test_when_canary_0_moves_traffic(self):
        for percent in (5, 100):
            with self.subTest(percent=percent):
                g = self.stub(released=True, phase_percent={"canary-0": percent})
                self.fails("deploy.sh", NEW, IMAGE)
                self.assertIn(percent, [s.get(NEW) for s in g.history_by_version()], "the case did not happen")
                self.assert_back_to(OLD)

    def test_when_canary_0_does_not_end(self):
        self.stub(released=True, phase_calls=10**6, cancel_calls=1)
        self.fails("deploy.sh", NEW, IMAGE, CLOUD_DEPLOY_PHASE_TIMEOUT="3")
        self.assert_back_to(OLD)

    def test_when_the_serving_revisions_own_release_fails(self):
        g = self.stub(fail_phases=["stable"])
        self.fails("deploy.sh", NEW, IMAGE)
        self.assertNotIn(NEW, [g.version(r) for r in g.state()["revisions"]])
        self.assert_back_to(OLD)

    def test_when_canary_0_moves_traffic_on_a_first_release(self):
        self.stub(phase_percent={"canary-0": 100})
        self.fails("deploy.sh", NEW, IMAGE)
        self.assert_back_to(OLD)

    def test_refused_while_a_rollout_is_open(self):
        g = self.deployed()
        before = len(g.releases())
        self.fails("deploy.sh", "0.9.9", IMAGE)
        self.assertEqual(len(g.releases()), before)


class ShiftTest(DeliveryCase):
    def test_5_25_100_in_order_each_waited_for_and_read_back(self):
        g = self.deployed(phase_calls=6)
        for percent, phase in ((5, "canary-5"), (25, "canary-25"), (100, "stable")):
            self.ok("shift.sh", str(percent))
            self.assertEqual(g.split_by_version(), {k: v for k, v in ((OLD, 100 - percent), (NEW, percent)) if v})
            phases = {p["id"]: p["state"] for p in g.state()["rollouts"][-1]["phases"]}
            self.assertEqual(phases[phase], "SUCCEEDED")
            self.assert_status(OLD, NEW, percent)
        self.assertEqual(g.open_rollouts(), [])

    def test_the_status_reads_every_shape_of_the_traffic_list(self):
        self.stub(released=True, tag_percent=0, split_entries=True)
        self.assert_status(OLD, None, 0)
        self.ok("deploy.sh", NEW, IMAGE)
        self.assert_status(OLD, NEW, 0)
        for percent in (5, 25, 100):
            self.ok("shift.sh", str(percent))
            self.assert_status(OLD, NEW, percent)
        self.ok("rollback.sh")
        self.assert_back_to(OLD)

    def test_any_other_percentage_is_refused(self):
        g = self.deployed()
        for args in (("0",), ("50",), ("101",), ("-5",), ("abc",), ("",), ()):
            with self.subTest(args=args):
                self.fails("shift.sh", *args)
        self.assertEqual(g.calls("deploy", "rollouts", "advance"), [])
        self.assert_status(OLD, NEW, 0)

    def test_refused_with_no_rollout_in_progress(self):
        g = self.stub(released=True)
        self.fails("shift.sh", "5")
        self.ok("deploy.sh", NEW, IMAGE)
        self.ok("rollback.sh")
        self.fails("shift.sh", "5")
        self.assertEqual(g.split_by_version(), {OLD: 100})

    def test_a_stage_cannot_be_jumped(self):
        g = self.deployed()
        for percent in ("25", "100"):
            self.fails("shift.sh", percent)
        self.assertEqual(g.history_by_version(), [{OLD: 100}])

    def test_refused_when_the_phase_fails(self):
        self.deployed(fail_phases=["canary-5"])
        self.fails("shift.sh", "5")
        self.ok("rollback.sh")
        self.assert_back_to(OLD)

    def test_refused_when_the_phase_succeeds_and_the_traffic_is_not_there(self):
        self.deployed(phase_percent={"canary-5": 0})
        self.fails("shift.sh", "5")

    def test_a_phase_that_does_not_end_is_given_up_on(self):
        g = self.deployed()
        g.set(phase_calls=10**6)
        self.fails("shift.sh", "5", CLOUD_DEPLOY_PHASE_TIMEOUT="3")
        self.ok("rollback.sh")
        self.assert_back_to(OLD)


class PromotedTest(DeliveryCase):
    def promoted(self):
        g = self.deployed()
        for percent in ("5", "25", "100"):
            self.ok("shift.sh", percent)
        self.assertEqual(g.split_by_version(), {NEW: 100})
        self.assertEqual({t: g.version(r) for t, r in g.tags().items()}, {"previous": OLD})
        return g

    def test_until_a_person_closes_it_a_rollback_returns_to_the_previous_version(self):
        self.promoted()
        self.assert_status(OLD, NEW, 100)
        for _ in range(2):
            self.ok("rollback.sh")
            self.assert_back_to(OLD)

    def test_a_stable_phase_that_lands_after_the_timeout_can_still_be_rolled_back(self):
        g = self.deployed()
        self.ok("shift.sh", "5")
        self.ok("shift.sh", "25")
        g.set(phase_calls=10**6)
        self.fails("shift.sh", "100", CLOUD_DEPLOY_PHASE_TIMEOUT="3")
        st = g.state()
        st["rollouts"][-1]["_left"] = 1  # the job ends now, after shift.sh gave up
        g.write(st)
        g.run("run", "services", "describe", "backend", "--format=json")
        self.assertEqual(g.split_by_version(), {NEW: 100}, "the phase did not land")
        self.assert_status(OLD, NEW, 100)
        self.ok("rollback.sh")
        self.assert_back_to(OLD)

    def test_once_the_tag_is_removed_the_new_version_is_the_stable_one(self):
        g = self.promoted()
        r = g.run("run", "services", "update-traffic", "backend", "--remove-tags=previous")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assert_status(NEW, None, 0)
        before = g.state()
        self.ok("rollback.sh")
        self.assertEqual((g.split(), g.tags(), g.open_rollouts()), (before["split"], {}, []))
        self.assertEqual(g.state()["history"], before["history"])
        self.assert_status(NEW, None, 0)


class RollbackTest(DeliveryCase):
    def test_mid_canary_the_traffic_moves_before_the_cancel(self):
        for stages in ((), ("5", "25")):
            with self.subTest(stages=stages):
                g = self.deployed()
                old = max(g.split(), key=g.split().get)
                for percent in stages:
                    self.ok("shift.sh", percent)
                mark = len(g.calls())
                self.ok("rollback.sh")
                calls = [" ".join(c).replace("--to-revisions ", "--to-revisions=") for c in g.calls()[mark:]]
                moves = [i for i, c in enumerate(calls) if c.startswith("run services update-traffic") and "--to-revisions=%s=100" % old in c]
                cancels = [i for i, c in enumerate(calls) if c.startswith("deploy rollouts cancel")]
                self.assertTrue(moves and cancels, calls)
                self.assertLess(moves[0], cancels[0], calls)
                self.assert_back_to(OLD)
                self.ok("rollback.sh")
                self.assert_back_to(OLD)

    def test_with_nothing_to_undo_it_succeeds_and_changes_nothing(self):
        for released in (True, False):
            with self.subTest(released=released):
                g = self.stub(released=released)
                before = g.split()
                self.ok("rollback.sh")
                self.assertEqual((g.split(), g.tags(), g.releases()), (before, {}, []))

    def test_a_running_phase_that_moves_traffic_after_the_first_move(self):
        g = self.deployed()
        self.ok("shift.sh", "5")
        g.set(phase_calls=20, phase_lands_on_cancel=True)
        rollout = g.state()["rollouts"][-1]
        r = g.run("deploy", "rollouts", "advance", rollout["name"].rsplit("/", 1)[-1], "--release=" + rollout["_release"], "--phase-id=canary-25")
        self.assertEqual(r.returncode, 0, r.stderr)
        seen = len(g.state()["history"])
        self.ok("rollback.sh")
        self.assertEqual(g.history_by_version()[seen:], [{OLD: 100}, {OLD: 75, NEW: 25}, {OLD: 100}])
        self.assert_back_to(OLD)

    def test_a_rollout_queued_behind_the_open_one_is_closed_too(self):
        g = self.deployed()
        src = self.root / "by-hand"
        src.mkdir()
        (src / "service.yaml").write_text(json.dumps(g.releases()[-1]["rendered"]), encoding="utf-8")
        (src / "skaffold.yaml").write_text(json.dumps({"apiVersion": "skaffold/v4beta7", "kind": "Config",
                                                       "manifests": {"rawYaml": ["service.yaml"]}, "deploy": {"cloudrun": {}}}), encoding="utf-8")
        r = g.run("deploy", "releases", "create", "by-hand", "--source=%s" % src)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(g.open_rollouts()), 2)
        self.ok("rollback.sh")
        self.assert_back_to(OLD)

    def test_the_next_deploy_works_even_of_the_same_version(self):
        g = self.deployed()
        self.ok("shift.sh", "5")
        self.ok("rollback.sh")
        for version in ("0.3.0", NEW):
            self.ok("deploy.sh", version, IMAGE)
            self.assert_status(OLD, version, 0)
            self.ok("rollback.sh")
            self.assert_back_to(OLD)
        self.assertEqual(len(g.releases()), 3, "a cancelled canary asks for no extra release")


class ReadyCase(DeliveryCase):
    """With a service that answers `self.health`."""

    def setUp(self):
        super().setUp()
        self.health = 200
        case = self

        class Health(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_args):
                return

            def do_GET(self):  # noqa: N802
                body = b'{"status": "ok", "version": "0.1.0"}'
                self.send_response(case.health)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Health)
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.app_url = self.env["APP_URL"] = "http://127.0.0.1:%d" % server.server_port


class ReadyAndErrorsTest(ReadyCase):
    def test_ready(self):
        self.stub()
        self.ok("ready.sh")

    def test_a_403_names_public_access(self):
        self.stub()
        self.health = 403
        line = self.fails("ready.sh")
        self.assertIn("403", line)
        self.assertIn("public_service", line)
        self.health = 500
        self.assertNotIn("public_service", self.fails("ready.sh"))

    def test_a_404_on_a_path_cloud_run_keeps_for_itself_says_so(self):
        """docs/adr/0159 §4."""
        self.stub()
        self.health = 404
        self.assertIn("WORKLOAD_HEALTH_PROBE", self.fails("ready.sh"))
        self.assertNotIn("WORKLOAD_HEALTH_PROBE", self.fails("ready.sh", WORKLOAD_HEALTH_PROBE="http:/health"))

    def test_when_gcloud_fails_there_is_one_line_and_nothing_on_stdout(self):
        self.stub(released=True)
        for args in (("status.sh",), ("canary-url.sh",), ("deploy.sh", NEW, IMAGE), ("shift.sh", "5"), ("rollback.sh",), ("ready.sh",)):
            with self.subTest(script=args[0]):
                self.fails(*args, CLOUD_RUN_SERVICE="absent")
        self.fails("slo-promql.sh", CLOUD_RUN_SERVICE="absent", METRICS="managed-prometheus", STAGE_SECONDS="300")


class SloPromqlTest(DeliveryCase):
    MANAGED = {"METRICS": "managed-prometheus", "STAGE_SECONDS": "300"}

    def queries(self, **changes):
        out = self.ok("slo-promql.sh", **{**self.MANAGED, **changes})
        blocks = [b.splitlines() for b in out.rstrip("\n").split("\n\n")]
        self.assertEqual([b[0] for b in blocks], ["# name: traffic", "# name: error_rate", "# name: latency_p95"])
        self.assertEqual([len(b) for b in blocks], [2, 2, 2], out)
        return dict(zip(("traffic", "error_rate", "latency_p95"), (b[1] for b in blocks)))

    def series(self, old, new=None):
        got = revision_series(old, ok=9.0, errors=1.0, p95_ms=200) + revision_series("elsewhere-00001-xyz", service="elsewhere", errors=70.0, p95_ms=9000)
        return got + (revision_series(new, ok=4.0, p95_ms=100) if new else [])

    def answers(self, queries, series):
        out = {}
        for name, text in queries.items():
            out[name] = {labels.get("service_version"): round(v, 6) for labels, v in Query(text, series).value}
        return out

    def test_the_three_queries_answer_per_version_over_the_stage(self):
        g = self.deployed()
        self.ok("shift.sh", "5")
        new = g.tags()["canary"]
        old = next(r for r in g.split() if r != new)
        queries = self.queries()
        for name, metric in (("traffic", "run_googleapis_com:request_count"), ("error_rate", "run_googleapis_com:request_count"),
                             ("latency_p95", "run_googleapis_com:request_latencies_bucket")):
            selectors = re.findall(r"(run_googleapis_com:\w+)\s*\{([^}]*)\}", queries[name])
            self.assertEqual({m for m, _ in selectors}, {metric}, name)
            for _, labels in selectors:
                self.assertIn('monitored_resource="cloud_run_revision"', labels, name)
                self.assertIn('service_name="backend"', labels, name)
            self.assertEqual(Query(queries[name], []).ranges, {"300s"}, name)
        got = self.answers(queries, self.series(old, new))
        self.assertEqual(got["error_rate"].pop(NEW, 0.0), 0.0)  # no errors is no series or 0: verify/slo.sh reads both
        self.assertEqual(got, {
            "traffic": {OLD: 10.0, NEW: 4.0},
            "error_rate": {OLD: 0.1},
            "latency_p95": {OLD: 0.2, NEW: 0.1},  # seconds; the metric is in milliseconds
        })

    def test_with_no_canary_and_after_a_promotion(self):
        g = self.stub(released=True)
        old = next(iter(g.split()))
        self.assertEqual(self.answers(self.queries(), self.series(old))["traffic"], {OLD: 10.0})
        self.ok("deploy.sh", NEW, IMAGE)
        new = g.tags()["canary"]
        for percent in ("5", "25", "100"):
            self.ok("shift.sh", percent)
        self.assertEqual(self.answers(self.queries(), self.series(old, new))["traffic"], {OLD: 10.0, NEW: 4.0})

    def test_a_stage_shorter_than_the_metrics_need_is_refused(self):
        self.stub(released=True)
        for seconds in ("239", "60", "0", "abc"):
            with self.subTest(seconds=seconds):
                line = self.fails("slo-promql.sh", **{**self.MANAGED, "STAGE_SECONDS": seconds})
                self.assertIn("STAGE_SECONDS", line)
        self.assertEqual(Query(self.queries(STAGE_SECONDS="240")["traffic"], []).ranges, {"240s"})

    def test_with_other_metrics_it_is_the_static_file_and_asks_google_nothing(self):
        g = self.stub(released=True)
        want = (ROOT / self.DIR / "slo.promql").read_text(encoding="utf-8")
        for metrics in ("promql", "prometheus", None):
            with self.subTest(metrics=metrics):
                env = {**self.base, "STAGE_SECONDS": "60", **({"METRICS": metrics} if metrics else {})}
                self.assertEqual(self.ok("slo-promql.sh", env=env), want)
        self.assertEqual(g.calls(), [])

    def test_it_is_executable_and_shellcheck_clean(self):
        path = ROOT / self.DIR / "slo-promql.sh"
        self.assertTrue(os.access(path, os.X_OK), path)
        r = subprocess.run(["shellcheck", "-s", "sh", "--color=never", str(path)], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout)


class AdapterTest(ReadyCase):
    """The wrappers of DELIVERY=cloud-deploy run the plugin's own scripts, so one release through all of
    them, and a refusal, is what is left to prove (./go demo pays for every case here)."""

    DIR = ADAPTER

    def test_a_release_through_every_wrapper(self):
        g = self.stub(released=True)
        self.ok("ready.sh")
        self.ok("deploy.sh", NEW, IMAGE)
        self.assertEqual(self.ok("canary-url.sh"), "https://canary---backend-stub.a.run.app\n")
        self.ok("shift.sh", "5")
        self.assert_status(OLD, NEW, 5)
        self.assertEqual(self.ok("slo-promql.sh", METRICS="managed-prometheus", STAGE_SECONDS="300").count("# name: "), 3)
        self.ok("rollback.sh")
        self.assert_back_to(OLD)
        self.assertEqual(len(g.releases()), 1)

    def test_a_refusal_comes_through_in_one_line(self):
        self.stub(released=True)
        for args in (("deploy.sh", NEW, IMAGE), ("shift.sh", "5"), ("rollback.sh",)):
            with self.subTest(script=args[0]):
                self.fails(*args, CLOUD_RUN_SERVICE="absent")
        self.fails("slo-promql.sh", METRICS="managed-prometheus", STAGE_SECONDS="60")


class SloSourceTest(unittest.TestCase):
    """docs/adr/0157 §4: verify/slo.sh takes SLO_PROMQL, then the adapter's slo-promql.sh, then its slo.promql."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name in ("verify", "ci", "core", "policy", "app"):
            (self.root / name).symlink_to(ROOT / name)
        self.adapter = self.root / "adapters" / "stagehand"
        self.adapter.mkdir(parents=True)
        for source in ("named", "static", "script"):
            text = "\n\n".join("# name: %s\n%s_%s" % (q, source, q) for q in ("traffic", "error_rate", "latency_p95")) + "\n"
            path = self.root / (source + ".promql") if source != "static" else self.adapter / "slo.promql"
            path.write_text(text, encoding="utf-8")
        self.script("cat script.promql")
        self.asked = self.root / "asked"
        (self.root / "query.sh").write_text(
            'printf \'%s\\n\' "$1" >> asked\n'
            'printf \'{"status":"success","data":{"result":[{"metric":{"service_version":"v1"},"value":[1,"1"]},'
            '{"metric":{"service_version":"v2"},"value":[1,"1"]}]}}\'\n', encoding="utf-8")

    def script(self, body):
        path = self.adapter / "slo-promql.sh"
        path.write_text("#!/bin/sh\necho ran >> ran\n%s\n" % body, encoding="utf-8")
        path.chmod(0o755)

    def judge(self, **env):
        self.asked.unlink(missing_ok=True)
        (self.root / "ran").unlink(missing_ok=True)
        base = {"PATH": os.environ["PATH"], "HOME": str(self.root), "WORKLOAD_CONTRACT": "app", "DELIVERY": "stagehand",
                "METRICS": "promql", "METRICS_QUERY": "query.sh", "CANARY_VERSION": "v2", "STABLE_VERSION": "v1", "STAGE_SECONDS": "300"}
        r = subprocess.run(["sh", "verify/slo.sh"], cwd=self.root, env={**base, **env}, capture_output=True, text=True, timeout=60)
        self.assertEqual(len(r.stdout.splitlines()), 1, r.stdout + r.stderr)
        return r, self.asked.read_text(encoding="utf-8").split() if self.asked.exists() else []

    def queries(self, source):
        return ["%s_%s" % (source, q) for q in ("traffic", "error_rate", "latency_p95")]

    def test_the_order_of_the_three(self):
        r, asked = self.judge(SLO_PROMQL="named.promql")
        self.assertEqual((r.stdout, asked), ("GO: slo\n", self.queries("named")))
        self.assertFalse((self.root / "ran").exists(), "slo-promql.sh ran though SLO_PROMQL names a file")
        r, asked = self.judge()
        self.assertEqual((r.stdout, asked), ("GO: slo\n", self.queries("script")))
        (self.adapter / "slo-promql.sh").unlink()
        r, asked = self.judge()
        self.assertEqual((r.stdout, asked), ("GO: slo\n", self.queries("static")))

    def test_a_script_that_fails_cannot_judge_and_nothing_takes_its_place(self):
        for body in ("echo 'no such service' >&2; echo second >&2; exit 3", "cat script.promql; exit 1"):
            with self.subTest(body=body):
                self.script(body)
                r, asked = self.judge()
                self.assertEqual((r.returncode, asked), (1, []), r.stdout)
                self.assertTrue(r.stdout.startswith("NO-GO: slo — cannot judge: "), r.stdout)

    def test_a_script_that_prints_no_query_is_no_go(self):
        self.script(":")
        r, asked = self.judge()
        self.assertEqual((r.returncode, asked), (1, []))
        self.assertTrue(r.stdout.startswith("NO-GO: slo — "), r.stdout)

    def test_with_no_versions_it_is_no_go_before_the_script_runs(self):
        for key in ("CANARY_VERSION", "STABLE_VERSION"):
            r, asked = self.judge(**{key: ""})
            self.assertEqual((r.returncode, asked), (1, []))
            self.assertFalse((self.root / "ran").exists())


class VerdictTest(DeliveryCase):
    """The whole judgement at L2: the launchpad's gate, the native adapter, Cloud Run's own metrics."""

    DIR = ADAPTER

    def judge(self, series, **changes):
        prometheus = FakePrometheus(self, token="tok-demo")
        prometheus.series = series
        env = {**self.env, "WORKLOAD_CONTRACT": "app", "DELIVERY": "cloud-deploy", "METRICS": "managed-prometheus",
               "METRICS_URL": prometheus.url, "MANAGED_PROMETHEUS_ACCESS_TOKEN": "tok-demo", "STAGE_SECONDS": "300",
               "STABLE_VERSION": OLD, "CANARY_VERSION": NEW, **changes}
        r = subprocess.run(["sh", "verify/slo.sh"], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(len(r.stdout.splitlines()), 1, r.stdout + r.stderr)
        self.assertEqual(r.returncode, 0 if r.stdout == "GO: slo\n" else 1)
        self.assertNotIn("tok-demo", r.stdout + r.stderr)
        return r, prometheus

    def test_go_and_no_go_on_cloud_runs_own_metrics(self):
        g = self.deployed()
        self.ok("shift.sh", "5")
        new = g.tags()["canary"]
        old = next(r for r in g.split() if r != new)
        stable = revision_series(old, ok=19.0, p95_ms=120)
        r, prometheus = self.judge(stable + revision_series(new, ok=1.0, p95_ms=110))
        self.assertEqual(r.stdout, "GO: slo\n", r.stderr)
        self.assertEqual(len(prometheus.queries), 3)
        self.assertRegex(r.stderr, r"latency_p95 canary\(0\.2\.0-rc1\)=0\.110 stable\(0\.1\.0\)=0\.120")
        for why, series, reason in (
                ("errors", revision_series(new, ok=0.5, errors=0.5, p95_ms=110), "error_rate"),
                ("latency", revision_series(new, ok=1.0, p95_ms=5000), "latency_p95"),
                ("no canary traffic", [], "no traffic from canary")):
            with self.subTest(why=why):
                r, _ = self.judge(stable + series)
                self.assertTrue(r.stdout.startswith("NO-GO: slo — " + reason), r.stdout)

    def test_a_stage_too_short_to_judge_is_no_go(self):
        self.deployed()
        r, prometheus = self.judge([], STAGE_SECONDS="60")
        self.assertTrue(r.stdout.startswith("NO-GO: slo — cannot judge: "), r.stdout)
        self.assertIn("STAGE_SECONDS", r.stdout)
        self.assertEqual(prometheus.queries, [])


if __name__ == "__main__":
    unittest.main()
