"""The stub `gcloud` and the fake Prometheus do what docs/adr/0157 records of Google's documentation.

A stub that is wrong makes every test above it worthless, which is how the plugin passed for so long
(docs/adr/0157, "Context"): these are the facts it must keep, each with the input it must refuse.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml

from ci.tests.fake_promql import BadQuery, Query, revision_series
from ci.tests.gcloud_stub import Gcloud, template

IMAGE = "repo.example/app@sha256:" + "a" * 64
SKAFFOLD = {"apiVersion": "skaffold/v4beta7", "kind": "Config", "manifests": {"rawYaml": ["service.yaml"]}, "deploy": {"cloudrun": {}}}


class StubCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def stub(self, **options):
        return Gcloud(self.root / "bin", self.root / "state.json", self.root / "log", "http://127.0.0.1:1", **options)

    def manifest(self, version="0.2.0", image=IMAGE):
        return {"apiVersion": "serving.knative.dev/v1", "kind": "Service", "metadata": {"name": "backend"},
                "spec": {"template": template(version, image, annotated=True)}}

    def create(self, gcloud, name="rel-1", *flags, manifest=None, skaffold=None, as_json=False):
        src = self.root / "src"
        src.mkdir(exist_ok=True)
        dump = json.dumps if as_json else yaml.safe_dump
        (src / "service.yaml").write_text(dump(manifest or self.manifest()), encoding="utf-8")
        (src / "skaffold.yaml").write_text(dump(skaffold or SKAFFOLD), encoding="utf-8")
        return gcloud.run("deploy", "releases", "create", name, "--source=%s" % src, *flags)

    def ok(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def refused(self, result, why):
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertRegex(result.stderr, why)

    def rollout(self, gcloud, name="rel-1"):
        """`rollouts describe`, itself one gcloud call: time goes by."""
        return json.loads(self.ok(gcloud.run("deploy", "rollouts", "describe", name + "-to-prod-0001", "--release=" + name, "--format=json")).stdout)

    def phases(self, gcloud, name="rel-1"):
        return {p["id"]: p["state"] for p in self.rollout(gcloud, name)["phases"]}

    def advance(self, gcloud, phase, name="rel-1"):
        return gcloud.run("deploy", "rollouts", "advance", name + "-to-prod-0001", "--release=" + name, "--phase-id=" + phase)

    def finish(self, gcloud, phase, name="rel-1"):
        for _ in range(10):
            if self.phases(gcloud, name)[phase] == "SUCCEEDED":
                return
        self.fail("%s did not end" % phase)


class PhaseTest(StubCase):
    def test_create_returns_before_the_first_phase_has_run(self):
        g = self.stub(released=True, phase_calls=3)
        old = g.split()
        self.ok(self.create(g))
        self.assertEqual(g.state()["rollouts"][-1]["phases"][0]["state"], "IN_PROGRESS")
        self.assertEqual(len(g.state()["revisions"]), 1)
        self.assertEqual([self.phases(g)["canary-0"] for _ in range(3)], ["IN_PROGRESS", "IN_PROGRESS", "SUCCEEDED"])
        self.assertEqual(g.split(), old)
        r = self.rollout(g)
        self.assertEqual((r["state"], r["phases"][1]), ("IN_PROGRESS", {"id": "canary-5", "state": "PENDING"}))
        self.assertEqual(g.tags(), {"canary": r["metadata"]["cloudRun"]["revision"]})

    def test_the_phases_in_order_and_the_tag_that_goes_at_stable(self):
        g = self.stub(released=True)
        old = next(iter(g.split()))
        self.ok(self.create(g))
        self.refused(self.advance(g, "canary-5"), "FAILED_PRECONDITION.*canary-0 IN_PROGRESS")
        self.finish(g, "canary-0")
        self.refused(self.advance(g, "canary-25"), "canary-5 PENDING")
        new = g.tags()["canary"]
        for phase, percent in (("canary-5", 5), ("canary-25", 25)):
            before = g.split()
            self.ok(self.advance(g, phase))
            self.assertEqual(g.split(), before, "advance returns before the traffic moves")
            self.finish(g, phase)
            self.assertEqual(g.split(), {old: 100 - percent, new: percent})
            self.assertEqual(g.tags(), {"canary": new})
        self.ok(self.advance(g, "stable"))
        self.finish(g, "stable")
        self.assertEqual((g.split(), g.tags(), g.open_rollouts()), ({new: 100}, {}, []))
        r = self.rollout(g)
        self.assertEqual(r["state"], "SUCCEEDED")
        self.assertGreater(r["deployEndTime"], r["createTime"])

    def test_a_first_release_skips_its_canary_phases_and_waits_at_stable(self):
        g = self.stub()
        self.ok(self.create(g))
        self.assertEqual(self.phases(g), {"canary-0": "SKIPPED", "canary-5": "SKIPPED", "canary-25": "SKIPPED", "stable": "PENDING"})
        self.ok(self.advance(g, "stable"))
        self.finish(g, "stable")
        self.assertEqual(g.split_by_version(), {"0.2.0": 100})

    def test_a_release_may_start_at_stable(self):
        for released in (False, True):
            with self.subTest(released=released):
                g = self.stub(released=released)
                self.ok(self.create(g, "rel-1", "--initial-rollout-phase-id=stable"))
                self.finish(g, "stable")
                self.assertEqual(self.phases(g)["canary-0"], "SKIPPED")
                self.assertEqual(g.split_by_version(), {"0.2.0": 100})

    def test_a_second_rollout_is_pending_until_the_first_closes(self):
        g = self.stub(released=True)
        self.ok(self.create(g))
        self.finish(g, "canary-0")
        self.ok(self.create(g, "rel-2"))
        self.assertEqual((self.rollout(g, "rel-2")["state"], self.phases(g, "rel-2")["canary-0"]), ("PENDING", "PENDING"))
        self.ok(g.run("deploy", "rollouts", "cancel", "rel-1-to-prod-0001", "--release=rel-1"))
        self.finish(g, "canary-0", "rel-2")
        self.assertEqual(self.rollout(g)["state"], "CANCELLED")

    def test_cancel_takes_time_and_moves_no_traffic(self):
        g = self.stub(released=True, cancel_calls=2)
        self.ok(self.create(g))
        self.finish(g, "canary-0")
        self.ok(self.advance(g, "canary-5"))
        self.finish(g, "canary-5")
        split = g.split()
        self.ok(g.run("deploy", "rollouts", "cancel", "rel-1-to-prod-0001", "--release=rel-1"))
        self.assertEqual([self.rollout(g)["state"] for _ in range(2)], ["CANCELLING", "CANCELLED"])
        self.assertEqual((g.split(), self.phases(g)["stable"]), (split, "ABORTED"))
        self.refused(g.run("deploy", "rollouts", "cancel", "rel-1-to-prod-0001", "--release=rel-1"), "CANCELLED")
        self.refused(self.advance(g, "canary-25"), "not IN_PROGRESS")

    def test_a_running_phase_may_still_land_after_the_cancel(self):
        for lands in (False, True):
            with self.subTest(lands=lands):
                g = self.stub(released=True, phase_calls=4, phase_lands_on_cancel=lands)
                old = next(iter(g.split()))
                self.ok(self.create(g))
                self.finish(g, "canary-0")
                self.ok(self.advance(g, "canary-5"))
                self.ok(g.run("deploy", "rollouts", "cancel", "rel-1-to-prod-0001", "--release=rel-1"))
                while self.rollout(g)["state"] != "CANCELLED":
                    pass
                self.assertEqual(g.split()[old], 95 if lands else 100)

    def test_injected_failures(self):
        g = self.stub(released=True, fail_phases=["canary-0"])
        split = g.split()
        self.ok(self.create(g))
        while g.open_rollouts():
            self.phases(g)
        self.assertEqual((self.rollout(g)["state"], self.phases(g)["canary-0"], g.split()), ("FAILED", "FAILED", split))
        g = self.stub(released=True, phase_percent={"canary-0": 100})
        self.ok(self.create(g))
        self.finish(g, "canary-0")
        self.assertEqual(g.split_by_version(), {"0.2.0": 100})


class ManifestTest(StubCase):
    def refuses(self, change, why):
        g = self.stub(released=True)
        doc = self.manifest()
        change(doc)
        self.refused(self.create(g, manifest=doc), why)
        self.assertEqual((g.releases(), g.open_rollouts()), ([], []))

    def test_labels_take_no_dots_and_annotations_do(self):
        self.refuses(lambda d: d["metadata"].update(labels={"lights-out.version": "x"}), "label lights-out.version")
        self.refuses(lambda d: d["metadata"].update(labels={"version": "0.2.0"}), "label version=0.2.0")
        self.refuses(lambda d: d["spec"]["template"]["metadata"].update(labels={"Team": "a"}), "label Team")
        g = self.stub(released=True)
        self.refused(self.create(g, "rel-1", "--labels=lights-out.version=1"), "--labels")
        doc = self.manifest()
        doc["metadata"]["labels"] = {"team": "a_b-1", "run.googleapis.com/x": "Any.thing"}
        self.ok(self.create(g, manifest=doc))

    def test_traffic_and_revision_name_are_not_the_manifests(self):
        self.refuses(lambda d: d["spec"].update(traffic=[{"latestRevision": True, "percent": 100}]), "spec.traffic")
        self.refuses(lambda d: d["spec"]["template"]["metadata"].update(name="backend-1"), "template.metadata.name")

    def test_annotations_and_env_values_are_strings(self):
        self.refuses(lambda d: d["spec"]["template"]["metadata"]["annotations"].update(v=1.0), "want a string")
        self.refuses(lambda d: d["spec"]["template"]["spec"]["containers"][0]["env"].append({"name": "A", "value": 1}), "want a string")

    def test_the_source_must_deploy_the_manifest_with_cloud_run(self):
        g = self.stub(released=True)
        for skaffold in ({"kind": "Config"}, {**SKAFFOLD, "deploy": {"kubectl": {}}}, {**SKAFFOLD, "manifests": {"rawYaml": ["other.yaml"]}}):
            self.refused(self.create(g, skaffold=skaffold), "skaffold.yaml")
        self.refused(g.run("deploy", "releases", "create", "rel-1", "--source=/nonexistent"), "Could not read")

    def test_a_revision_holds_only_what_the_manifest_says(self):
        g = self.stub(released=True)
        doc = {"apiVersion": "serving.knative.dev/v1", "kind": "Service", "metadata": {"name": "backend"},
               "spec": {"template": {"spec": {"containers": [{"image": "app", "env": [{"name": "APP_VERSION", "value": "0.2.0"}]}]}}}}
        self.ok(self.create(g, manifest=doc, as_json=True))
        self.finish(g, "canary-0")
        rev = g.revision(g.tags()["canary"])
        self.assertEqual(rev["spec"], doc["spec"]["template"]["spec"])
        self.assertEqual(list(rev["metadata"]["annotations"]), ["serving.knative.dev/creator"])
        self.assertNotIn("run.googleapis.com/ingress", g.state()["service_meta"]["annotations"])

    def test_images_replaces_the_image_of_that_name_and_no_other(self):
        for name, want in (("app-image", IMAGE), ("other", "app-image")):
            with self.subTest(name=name):
                g = self.stub(released=True)
                self.ok(self.create(g, "rel-1", "--images=%s=%s" % (name, IMAGE), manifest=self.manifest(image="app-image")))
                self.finish(g, "canary-0")
                self.assertEqual(g.revision(g.tags()["canary"])["spec"]["containers"][0]["image"], want)

    def test_release_flags_and_names(self):
        g = self.stub(released=True)
        self.ok(self.create(g, "rel-1", "--annotations=a.b=1.0,c=d", "--gcs-source-staging-dir=gs://demo/source"))
        release = g.releases()[0]
        self.assertEqual((release["annotations"], release["staging_dir"]), ({"a.b": "1.0", "c": "d"}, "gs://demo/source"))
        self.refused(self.create(g, "rel-1"), "ALREADY_EXISTS")
        self.refused(self.create(g, "rel-0.2.0"), "does not match")
        self.refused(self.create(g, "rel-2", "--initial-rollout-phase-id=canary-50"), "canary-50")
        self.refused(self.create(g, "rel-2", "--gcs-source-staging-dir=demo"), "gs://")


class ServiceTest(StubCase):
    def service(self, g):
        return json.loads(self.ok(g.run("run", "services", "describe", "backend", "--format=json")).stdout)

    def test_the_whole_service_with_what_the_platform_writes(self):
        doc = self.service(self.stub())
        self.assertEqual((doc["apiVersion"], doc["kind"]), ("serving.knative.dev/v1", "Service"))
        for key in ("creationTimestamp", "generation", "resourceVersion", "selfLink", "uid", "annotations", "labels"):
            self.assertIn(key, doc["metadata"])
        spec = doc["spec"]["template"]["spec"]
        self.assertEqual(sorted(spec), ["containerConcurrency", "containers", "serviceAccountName", "timeoutSeconds"])
        self.assertIn("name", doc["spec"]["template"]["metadata"])
        self.assertEqual([t["percent"] for t in doc["status"]["traffic"]], [100])

    def test_a_tag_is_an_entry_of_its_own_and_a_percent_may_be_split(self):
        g = self.stub()
        rev = next(iter(g.split()))
        self.ok(g.run("run", "services", "update-traffic", "backend", "--update-tags=t=" + rev))
        entries = self.service(g)["status"]["traffic"]
        self.assertEqual(entries, [{"revisionName": rev, "percent": 100}, {"revisionName": rev, "tag": "t", "url": "https://t---backend-stub.a.run.app"}])
        g.set(tag_percent=0, split_entries=True)
        self.assertEqual([(e.get("tag"), e["percent"]) for e in self.service(g)["status"]["traffic"]], [("t", 0), (None, 50), (None, 50)])

    def test_update_traffic_is_applied_at_once(self):
        g = self.stub(released=True)
        old = next(iter(g.split()))
        self.ok(self.create(g))
        self.finish(g, "canary-0")
        new = g.tags()["canary"]
        self.ok(g.run("run", "services", "update-traffic", "backend", "--to-revisions=%s=20" % new))
        self.assertEqual(g.split(), {old: 80, new: 20})
        self.ok(g.run("run", "services", "update-traffic", "backend", "--to-revisions", old + "=100", "--remove-tags=canary,absent", "--update-tags=kept=" + new))
        self.assertEqual((g.split(), g.tags()), ({old: 100}, {"kept": new}))
        self.refused(g.run("run", "services", "update-traffic", "backend", "--to-revisions=nobody=100"), "nobody")
        self.refused(g.run("run", "services", "update-traffic", "backend"), "No traffic")

    def test_revisions_describe_is_that_revisions_own(self):
        g = self.stub(released=True)
        old = next(iter(g.split()))
        self.ok(self.create(g))
        self.finish(g, "canary-0")
        for rev, version in ((old, "0.1.0"), (g.tags()["canary"], "0.2.0")):
            doc = json.loads(self.ok(g.run("run", "revisions", "describe", rev, "--format=json")).stdout)
            self.assertEqual(doc["metadata"]["annotations"]["lights-out.version"], version)
            self.assertIn("serving.knative.dev/creator", doc["metadata"]["annotations"])
            self.assertRegex(doc["status"]["imageDigest"], r"^[^@:]+@sha256:[0-9a-f]{64}$")
        self.assertEqual(doc["status"]["imageDigest"], IMAGE)
        self.refused(g.run("run", "revisions", "describe", "nobody"), "NOT_FOUND")


class CommandLineTest(StubCase):
    def test_the_list_of_rollouts_is_not_newest_first(self):
        g = self.stub(released=True)
        for n in (1, 2, 3):
            self.ok(self.create(g, "rel-%d" % n))
            names = [r["name"].rsplit("/", 1)[-1] for r in json.loads(self.ok(
                g.run("deploy", "rollouts", "list", "--release=-", "--format=json")).stdout)]
            self.assertEqual(len(names), n + 1)
            self.assertNotEqual(names[0], "rel-%d-to-prod-0001" % n)
        self.assertNotEqual(names[-1], "rel-3-to-prod-0001")
        out = self.ok(g.run("deploy", "rollouts", "list", "--release=-", "--sort-by=~createTime", "--limit=1", "--format=value(name)")).stdout
        self.assertTrue(out.endswith("/rel-3-to-prod-0001\n"), out)
        self.assertEqual(len(json.loads(self.ok(g.run("deploy", "rollouts", "list", "--release=rel-1", "--format=json")).stdout)), 1)

    def test_unknown_commands_flags_and_places_fail(self):
        g = self.stub()
        before = g.split()
        for args, why in (
                (("deploy", "targets", "rollback", "prod"), "Invalid choice"),
                (("deploy", "rollouts", "retry-job", "x"), "Invalid choice"),
                (("run", "services", "replace", "x.yaml"), "Invalid choice"),
                (("run", "services", "describe", "backend", "--to-latest"), "unrecognized arguments: --to-latest"),
                (("run", "services", "describe", "other"), "NOT_FOUND")):
            with self.subTest(args=args):
                self.refused(g.run(*args), why)
        bare = subprocess.run([str(g.bin / "gcloud"), "run", "services", "describe", "backend", "--project=demo-proj"], capture_output=True, text=True)
        self.refused(bare, "region None")
        self.assertEqual((g.split(), len(g.calls("deploy", "targets", "rollback"))), (before, 1))

    def test_it_writes_on_stderr_when_it_succeeds_and_on_stdout_when_it_changes_something(self):
        g = self.stub()
        rev = next(iter(g.split()))
        for args in (("run", "services", "describe", "backend"), ("run", "services", "update-traffic", "backend", "--to-revisions=%s=100" % rev)):
            r = self.ok(g.run(*args))
            self.assertGreater(len(r.stderr.splitlines()), 1)
            self.assertTrue(r.stdout)
        self.assertGreater(len(g.run("run", "services", "describe", "other").stderr.splitlines()), 1)


class FakePrometheusTest(unittest.TestCase):
    SERIES = revision_series("r1", ok=9.0, errors=1.0, p95_ms=200) + revision_series("r2", ok=4.0, p95_ms=100) + \
        revision_series("r1", service="other", errors=50.0)
    COUNT = 'run_googleapis_com:request_count{monitored_resource="cloud_run_revision",service_name="backend"%s}'

    def ask(self, text):
        return {tuple(sorted(labels.items())): round(v, 6) for labels, v in Query(text, self.SERIES).value}

    def test_the_operators_the_queries_are_made_of(self):
        rate = "sum by (revision_name) (rate(%s[300s]))"
        r1, r2 = (("revision_name", "r1"),), (("revision_name", "r2"),)
        self.assertEqual(self.ask(rate % (self.COUNT % "")), {r1: 10.0, r2: 4.0})
        errors = rate % (self.COUNT % ',response_code_class="5xx"')
        self.assertEqual(self.ask("%s / %s" % (errors, rate % (self.COUNT % ""))), {r1: 0.1})
        self.assertEqual(self.ask("(%s or 0 * %s)" % (errors, rate % (self.COUNT % ""))), {r1: 1.0, r2: 0.0})
        named = 'label_replace(%s, "service_version", "1.0", "revision_name", "r1")' % (rate % (self.COUNT % ""))
        self.assertEqual(self.ask("sum by (service_version) (%s)" % named), {(("service_version", "1.0"),): 10.0, (): 4.0})
        join = '%s * on (revision_name) group_left (service_version) label_replace(vector(1), "revision_name", "r2", "", "")'
        self.assertEqual(self.ask(join % (rate % (self.COUNT % ""))), {r2: 4.0})
        bucket = 'histogram_quantile(0.95, sum by (revision_name, le) (rate(run_googleapis_com:request_latencies_bucket{monitored_resource="cloud_run_revision",service_name="backend"}[300s]))) / 1000'
        self.assertEqual(self.ask(bucket), {r1: 0.2, r2: 0.1})
        self.assertEqual(self.ask("count(%s)" % (self.COUNT % "")), {(): 3.0})
        self.assertEqual(Query(rate % (self.COUNT % ""), []).ranges, {"300s"})

    def test_what_it_refuses(self):
        for text in ('rate(run_googleapis_com:request_count{service_name="backend"}[300s])', "count(run_googleapis_com:request_count)",
                     "rate(" + self.COUNT % "" + ")", "holt_winters(x[5m], 1, 1)", "sum(x) sum(y)", "sum by (a) (x"):
            with self.subTest(text=text), self.assertRaises(BadQuery):
                Query(text, self.SERIES)


if __name__ == "__main__":
    unittest.main()
