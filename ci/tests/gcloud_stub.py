"""A stateful `gcloud` for the tests of the Google Cloud delivery.

What it does follows Google's documentation as recorded in docs/adr/0157
("Documented facts the decisions rest on", §8), not what the delivery scripts
expect: a phase runs after the command that starts it has returned, a first
release skips its canary phases, a second rollout queues behind the open one,
a tag is a traffic entry of its own, a revision holds only what the manifest
says. A command or a flag that is not here fails, so a script that needs a new
one needs a documented behaviour here first.

Two halves in one file: `Gcloud` is the tests' side (install, read, change the
state); `main` is the executable's, which `Gcloud` puts on PATH as `gcloud`.
Time is counted in gcloud calls, never in seconds: a phase ends after
`phase_calls` further calls.
"""

from __future__ import annotations

import copy
import fcntl
import hashlib
import json
import os
import re
import sys
import time

PHASES = ("canary-0", "canary-5", "canary-25", "stable")
OPEN = ("PENDING", "IN_PROGRESS", "CANCELLING")
EPOCH = 1798761600  # 2027-01-01T00:00:00Z; one gcloud call is one second

DEFAULTS = {
    "phase_calls": 3,          # further gcloud calls a phase stays IN_PROGRESS for
    "cancel_calls": 2,         # further gcloud calls a rollout stays CANCELLING for
    "phase_lands_on_cancel": False,  # a phase already running still takes effect after `rollouts cancel`
    "fail_phases": [],         # phases that end FAILED, with no effect on traffic
    "phase_percent": {},       # {"canary-0": 100}: a phase that SUCCEEDS with another canary percentage
    "ready": True,             # the service's Ready condition
    "tag_percent": None,       # what a tag's own traffic entry says: no percent, or 0
    "split_entries": False,    # one revision's percent over two entries, tag entries first
}

LOCATION_FLAGS = {"region", "project"}
RELEASE_FLAGS = LOCATION_FLAGS | {"delivery-pipeline"}
ROLLOUT_FLAGS = RELEASE_FLAGS | {"release"}
GLOBAL_FLAGS = {"format", "verbosity"}
GLOBAL_SWITCHES = {"quiet", "no-user-output-enabled"}
COMMANDS = {
    ("run", "services", "describe"): LOCATION_FLAGS,
    ("run", "services", "update-traffic"): LOCATION_FLAGS | {"to-revisions", "update-tags", "remove-tags"},
    ("run", "revisions", "describe"): LOCATION_FLAGS,
    ("deploy", "targets", "describe"): RELEASE_FLAGS,
    ("deploy", "releases", "create"): RELEASE_FLAGS | {
        "source", "skaffold-file", "images", "annotations", "labels", "description", "to-target",
        "gcs-source-staging-dir", "initial-rollout-phase-id", "initial-rollout-annotations", "initial-rollout-labels"},
    ("deploy", "rollouts", "list"): ROLLOUT_FLAGS | {"sort-by", "limit"},
    ("deploy", "rollouts", "describe"): ROLLOUT_FLAGS,
    ("deploy", "rollouts", "advance"): ROLLOUT_FLAGS | {"phase-id"},
    ("deploy", "rollouts", "cancel"): ROLLOUT_FLAGS,
}


class Refused(Exception):
    """What gcloud would print after ERROR: and exit 1 on."""


# --- the world: rollouts, phases, revisions, traffic ---------------------------------------------

def stamp(calls):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000000Z", time.gmtime(EPOCH + calls))


def digest_of(st, ref):
    """repo@sha256:… of an image reference: what a tag points at now, or its own digest."""
    if "@" in ref:
        repo, digest = ref.split("@", 1)
    else:
        repo, digest = ref, st["images"].get(ref) or "sha256:" + hashlib.sha256(ref.encode()).hexdigest()
    return re.sub(r":[^/:]*$", "", repo) + "@" + digest


def record(st):
    if not st["history"] or st["history"][-1]["split"] != st["split"]:
        st["history"].append({"call": st["calls"], "split": dict(st["split"])})


def serving(st):
    return max(st["split"], key=lambda r: st["split"][r])


def add_revision(st, template):
    n = len(st["revisions"]) + 1
    name = "%s-%05d-%s" % (st["service"], n, "abcdefghijklmnopqrstuvwxyz"[n % 26] * 3)
    meta = copy.deepcopy(template.get("metadata") or {})
    system = {"serving.knative.dev/creator": "backend-executor@demo-proj.iam.gserviceaccount.com"}
    st["revisions"][name] = {
        "apiVersion": "serving.knative.dev/v1",
        "kind": "Revision",
        "metadata": {
            "name": name,
            "namespace": "000000000000",
            "annotations": {**(meta.get("annotations") or {}), **system},
            "labels": {**(meta.get("labels") or {}), "serving.knative.dev/service": st["service"],
                       "cloud.googleapis.com/location": st["region"]},
            "creationTimestamp": stamp(st["calls"]),
        },
        "spec": copy.deepcopy(template["spec"]),
        "status": {
            "conditions": [{"type": "Ready", "status": "True"}],
            "imageDigest": digest_of(st, template["spec"]["containers"][0]["image"]),
        },
    }
    return name


def phase_running(rollout):
    return next((p for p in rollout["phases"] if p["state"] == "IN_PROGRESS"), None)


def begin(st, rollout, phase):
    phase["state"] = "IN_PROGRESS"
    rollout["_left"] = st["options"]["phase_calls"]


def close(st, rollout, state):
    rollout["state"] = state
    rollout["deployEndTime"] = stamp(st["calls"])
    for p in rollout["phases"]:
        if p["state"] in ("PENDING", "IN_PROGRESS"):
            p["state"] = "ABORTED"


def start(st, rollout):
    """The first phase starts by itself. A target with no successful rollout has nothing to compare a
    canary with: its canary phases are SKIPPED, and `stable` waits to be advanced unless it was asked for."""
    rollout["state"] = "IN_PROGRESS"
    first = rollout["_initial"]
    if not any(r["state"] == "SUCCEEDED" and r["targetId"] == rollout["targetId"] for r in st["rollouts"]):
        for p in rollout["phases"][:-1]:
            p["state"] = "SKIPPED"
        if first == "stable":
            begin(st, rollout, rollout["phases"][-1])
        return
    for p in rollout["phases"]:
        if first in (None, p["id"]):
            begin(st, rollout, p)
            return
        p["state"] = "SKIPPED"


def start_next(st):
    for target in sorted({r["targetId"] for r in st["rollouts"]}):
        mine = [r for r in st["rollouts"] if r["targetId"] == target]
        if any(r["state"] in ("IN_PROGRESS", "CANCELLING") for r in mine):
            continue
        waiting = [r for r in mine if r["state"] == "PENDING"]
        if waiting:
            start(st, waiting[0])


def land(st, rollout, phase):
    """The phase's job ends: it fails, or the revision exists and the traffic is what the phase says."""
    opts = st["options"]
    if phase["id"] in opts["fail_phases"]:
        phase["state"] = "FAILED"
        close(st, rollout, "FAILED")
        return
    if "_revision" not in rollout:
        rollout["_stable"] = serving(st)
        manifest = st["releases"][rollout["_release"]]["rendered"]
        meta = manifest.get("metadata") or {}
        st["service_meta"]["annotations"] = {**(meta.get("annotations") or {}), **st["system_annotations"]}
        st["service_meta"]["labels"] = {**(meta.get("labels") or {}), "cloud.googleapis.com/location": st["region"]}
        st["service_meta"]["generation"] += 1
        st["template"] = copy.deepcopy(manifest["spec"]["template"])
        rollout["_revision"] = add_revision(st, st["template"])
        rollout["metadata"] = {"cloudRun": {"service": "projects/%s/locations/%s/services/%s" % (
            st["project"], st["region"], st["service"]), "revision": rollout["_revision"]}}
    new, old, last = rollout["_revision"], rollout["_stable"], phase["id"] == "stable"
    percent = opts["phase_percent"].get(phase["id"], 100 if last else int(phase["id"].split("-")[1]))
    st["split"] = {r: n for r, n in ((old, 100 - percent), (new, percent)) if n}
    st["tags"].pop("canary", None)
    if not last:
        st["tags"]["canary"] = new
    record(st)
    phase["state"] = "SUCCEEDED"
    if last and rollout["state"] == "IN_PROGRESS":
        close(st, rollout, "SUCCEEDED")


def tick(st):
    """One gcloud call has gone by."""
    st["calls"] += 1
    for r in st["rollouts"]:
        phase = phase_running(r)
        if phase:
            r["_left"] -= 1
            if r["_left"] <= 0:
                land(st, r, phase)
        elif r["state"] == "CANCELLING":
            r["_cancel"] -= 1
            if r["_cancel"] <= 0:
                close(st, r, "CANCELLED")
    start_next(st)


# --- the commands --------------------------------------------------------------------------------

def pairs(text):
    out = {}
    for item in filter(None, (text or "").split(",")):
        if "=" not in item:
            raise Refused("argument: Bad syntax for dict arg: [%s]" % item)
        key, value = item.split("=", 1)
        out[key.strip()] = value.strip()
    return out


def check_labels(labels, where):
    for key, value in (labels or {}).items():
        if re.match(r"^([a-z0-9-]+\.)+[a-z]+/", key):  # run.googleapis.com/…, serving.knative.dev/…
            continue
        if not re.fullmatch(r"[a-z][a-z0-9_-]{0,62}", key) or not re.fullmatch(r"[a-z0-9_-]{0,63}", str(value)):
            raise Refused("INVALID_ARGUMENT: %s: label %s=%s: keys and values can only contain lowercase letters, "
                          "numeric characters, underscores and dashes" % (where, key, value))


def check_strings(mapping, where):
    for key, value in (mapping or {}).items():
        if not isinstance(value, str):
            raise Refused("INVALID_ARGUMENT: %s: %s: want a string, got %r" % (where, key, value))


def service_document(st):
    percent, tags = [], []
    for rev, n in st["split"].items():
        parts = [n // 2, n - n // 2] if st["options"]["split_entries"] and n > 1 else [n]
        percent += [{"revisionName": rev, "percent": part} for part in parts]
    for tag, rev in sorted(st["tags"].items()):
        entry = {"revisionName": rev, "tag": tag, "url": st["tag_url"].replace("TAG", tag)}
        if st["options"]["tag_percent"] is not None:
            entry["percent"] = st["options"]["tag_percent"]
        tags.append(entry)
    status = tags + percent if st["options"]["split_entries"] else percent + tags
    ready = "True" if st["options"]["ready"] else "False"
    latest = list(st["revisions"])[-1]
    return {
        "apiVersion": "serving.knative.dev/v1",
        "kind": "Service",
        "metadata": {"name": st["service"], **copy.deepcopy(st["service_meta"])},
        "spec": {"template": copy.deepcopy(st["template"]),
                 "traffic": [{k: v for k, v in e.items() if k != "url"} for e in status]},
        "status": {
            "conditions": [{"type": t, "status": ready} for t in ("Ready", "ConfigurationsReady", "RoutesReady")],
            "latestCreatedRevisionName": latest,
            "latestReadyRevisionName": latest,
            "observedGeneration": st["service_meta"]["generation"],
            "traffic": status,
            "url": st["url"],
        },
    }


def update_traffic(st, name, o):
    if not any(k in o for k in ("to-revisions", "update-tags", "remove-tags")):
        raise Refused("No traffic configuration change requested.")
    update, percents = pairs(o.get("update-tags")), pairs(o.get("to-revisions"))
    for rev in list(update.values()) + list(percents):
        if rev not in st["revisions"]:
            raise Refused("NOT_FOUND: Revision '%s' of service '%s' not found" % (rev, name))
    # The tags change first, then the percentages.
    for tag in filter(None, o.get("remove-tags", "").split(",")):
        st["tags"].pop(tag, None)
    st["tags"].update(update)
    if percents:
        if not all(re.fullmatch(r"\d+", v) and int(v) <= 100 for v in percents.values()):
            raise Refused("argument --to-revisions: Traffic percentage value is not between 0 and 100.")
        new = {r: int(v) for r, v in percents.items()}
        rest = 100 - sum(new.values())
        others = {r: n for r, n in st["split"].items() if r not in new}
        if rest < 0 or (rest and not others):
            raise Refused("INVALID_ARGUMENT: Over or under 100%% of traffic is specified: %s" % o["to-revisions"])
        if rest:
            total, left = sum(others.values()), rest
            for i, (r, n) in enumerate(others.items()):
                new[r] = left if i == len(others) - 1 else rest * n // total
                left -= new[r]
        st["split"] = {r: n for r, n in new.items() if n}
        record(st)
    return service_document(st)["status"]["traffic"]


def read_source(o):
    import yaml
    src = o.get("source", ".")
    docs = []
    for rel in (o.get("skaffold-file", "skaffold.yaml"), "service.yaml"):
        try:
            with open(os.path.join(src, rel), encoding="utf-8") as fh:
                docs.append(yaml.safe_load(fh))
        except (OSError, yaml.YAMLError) as exc:
            raise Refused("Could not read %s in the source: %s" % (rel, str(exc).replace("\n", " "))) from None
        if not isinstance(docs[-1], dict):
            raise Refused("%s is not a mapping" % rel)
    return docs


def release_create(st, name, o):
    if not re.fullmatch(r"[a-z]([a-z0-9-]{0,61}[a-z0-9])?", name):
        raise Refused("INVALID_ARGUMENT: release ID %r does not match [a-z]([a-z0-9-]{0,61}[a-z0-9])?" % name)
    if name in st["releases"]:
        raise Refused("ALREADY_EXISTS: Resource 'releases/%s' already exists" % name)
    if o.get("to-target", st["target"]) != st["target"]:
        raise Refused("NOT_FOUND: target %s" % o["to-target"])
    initial = o.get("initial-rollout-phase-id")
    if initial is not None and initial not in PHASES:
        raise Refused("INVALID_ARGUMENT: phase %s is not one of the rollout's" % initial)
    staging = o.get("gcs-source-staging-dir", "gs://%s_clouddeploy/source" % st["pipeline"])
    if not staging.startswith("gs://"):
        raise Refused("--gcs-source-staging-dir %s is not a gs:// directory" % staging)
    for flag in ("labels", "initial-rollout-labels"):
        check_labels(pairs(o.get(flag)), "--" + flag)

    skaffold, manifest = read_source(o)
    raw = (skaffold.get("manifests") or {}).get("rawYaml") or []
    if (skaffold.get("kind") != "Config" or not str(skaffold.get("apiVersion", "")).startswith("skaffold/")
            or "service.yaml" not in [os.path.basename(str(p)) for p in raw] or "cloudrun" not in (skaffold.get("deploy") or {})):
        raise Refused("skaffold.yaml does not deploy service.yaml with the cloudrun deployer")

    meta, spec = manifest.get("metadata") or {}, manifest.get("spec") or {}
    template = spec.get("template") or {}
    tmeta, tspec = template.get("metadata") or {}, template.get("spec") or {}
    if manifest.get("kind") != "Service" or manifest.get("apiVersion") != "serving.knative.dev/v1" or meta.get("name") != st["service"]:
        raise Refused("service.yaml is not the Cloud Run service %s" % st["service"])
    if "traffic" in spec:
        raise Refused("INVALID_ARGUMENT: spec.traffic is set: Cloud Deploy controls the traffic of an automated canary")
    if "name" in tmeta:
        raise Refused("INVALID_ARGUMENT: spec.template.metadata.name is set: the revision's name is Cloud Run's")
    check_labels(meta.get("labels"), "metadata.labels")
    check_labels(tmeta.get("labels"), "spec.template.metadata.labels")
    check_strings(meta.get("annotations"), "metadata.annotations")
    check_strings(tmeta.get("annotations"), "spec.template.metadata.annotations")
    containers = tspec.get("containers") or []
    if not containers or not all(c.get("image") for c in containers):
        raise Refused("INVALID_ARGUMENT: spec.template.spec.containers: an image is required")
    for c in containers:
        for e in c.get("env") or []:
            if "value" in e and not isinstance(e["value"], str):
                raise Refused("INVALID_ARGUMENT: env %s: want a string, got %r" % (e.get("name"), e["value"]))

    images, rendered = pairs(o.get("images")), copy.deepcopy(manifest)
    for c in rendered["spec"]["template"]["spec"]["containers"]:
        c["image"] = images.get(c["image"], c["image"])
    st["releases"][name] = {"manifest": manifest, "rendered": rendered, "images": images, "staging_dir": staging,
                            "annotations": pairs(o.get("annotations")), "initial_phase": initial, "call": st["calls"]}
    parent = "projects/%s/locations/%s/deliveryPipelines/%s/releases/%s" % (st["project"], st["region"], st["pipeline"], name)
    st["rollouts"].append({
        "name": "%s/rollouts/%s-to-%s-0001" % (parent, name, st["target"]),
        "targetId": st["target"], "createTime": stamp(st["calls"]), "state": "PENDING",
        "phases": [{"id": p, "state": "PENDING"} for p in PHASES], "_release": name, "_initial": initial,
    })
    start_next(st)
    return {"name": parent}


def public(rollout):
    return {k: v for k, v in rollout.items() if not k.startswith("_")}


def rollouts_list(st, o):
    if not o.get("release"):
        raise Refused("argument --release: Must be specified.")
    found = [public(r) for r in st["rollouts"] if o["release"] in ("-", r["_release"])]
    # The order is nobody's to rely on: never newest first, and with three or more not newest last either.
    if len(found) > 2:
        found[-2], found[-1] = found[-1], found[-2]
    if "sort-by" in o:
        key = o["sort-by"].lstrip("~")
        found.sort(key=lambda r: str(r.get(key, "")), reverse=o["sort-by"].startswith("~"))
    return found[:int(o["limit"])] if "limit" in o else found


def rollout_named(st, name, o):
    release = name.split("/releases/")[1].split("/")[0] if "/releases/" in name else o.get("release")
    for r in st["rollouts"]:
        if r["name"].endswith("/releases/%s/rollouts/%s" % (release, name.rsplit("/", 1)[-1])):
            return r
    raise Refused("NOT_FOUND: Resource 'releases/%s/rollouts/%s' was not found" % (release, name))


def advance(st, name, o):
    r = rollout_named(st, name, o)
    ids = [p["id"] for p in r["phases"]]
    if o.get("phase-id") not in ids:
        raise Refused("INVALID_ARGUMENT: --phase-id %s is not a phase of the rollout" % o.get("phase-id"))
    i = ids.index(o["phase-id"])
    if r["state"] != "IN_PROGRESS":
        raise Refused("FAILED_PRECONDITION: rollout %s is %s, not IN_PROGRESS" % (name, r["state"]))
    if r["phases"][i]["state"] != "PENDING" or any(p["state"] not in ("SUCCEEDED", "SKIPPED") for p in r["phases"][:i]):
        raise Refused("FAILED_PRECONDITION: rollout %s cannot be advanced to phase %s: %s" % (
            name, ids[i], ", ".join("%s %s" % (p["id"], p["state"]) for p in r["phases"])))
    begin(st, r, r["phases"][i])
    return {}


def cancel(st, name, o):
    r = rollout_named(st, name, o)
    if r["state"] not in ("PENDING", "IN_PROGRESS"):
        raise Refused("FAILED_PRECONDITION: rollout %s is %s and cannot be cancelled" % (name, r["state"]))
    r["state"], r["_cancel"] = "CANCELLING", st["options"]["cancel_calls"]
    phase = phase_running(r)
    if phase and not st["options"]["phase_lands_on_cancel"]:
        phase["state"] = "ABORTED"
    return {}


def run_command(st, cmd, name, o):
    if o.get("region") != st["region"] or o.get("project") != st["project"]:
        raise Refused("NOT_FOUND: region %s of project %s has none of it" % (o.get("region"), o.get("project")))
    if cmd[0] == "deploy" and o.get("delivery-pipeline", st["pipeline"] if cmd[1] == "targets" else None) != st["pipeline"]:
        raise Refused("NOT_FOUND: delivery pipeline %s" % o.get("delivery-pipeline"))
    if cmd[:2] == ("run", "services") and name != st["service"]:
        raise Refused("NOT_FOUND: Cannot find service [%s]" % name)
    if cmd == ("run", "services", "describe"):
        return service_document(st)
    if cmd == ("run", "services", "update-traffic"):
        return update_traffic(st, name, o)
    if cmd == ("run", "revisions", "describe"):
        if name not in st["revisions"]:
            raise Refused("NOT_FOUND: Cannot find revision [%s]" % name)
        return st["revisions"][name]
    if cmd == ("deploy", "targets", "describe"):
        if name != st["target"]:
            raise Refused("NOT_FOUND: target %s" % name)
        return {"targetId": name, "name": "projects/%s/locations/%s/targets/%s" % (st["project"], st["region"], name),
                "run": {"location": "projects/%s/locations/%s" % (st["project"], st["region"])}}
    if cmd == ("deploy", "releases", "create"):
        return release_create(st, name, o)
    if cmd == ("deploy", "rollouts", "list"):
        return rollouts_list(st, o)
    if cmd == ("deploy", "rollouts", "describe"):
        return public(rollout_named(st, name, o))
    return {"advance": advance, "cancel": cancel}[cmd[2]](st, name, o)


def parse(args):
    cmd, words, o = tuple(a for a in args[:3]), [], {}
    if cmd not in COMMANDS:
        raise Refused("Invalid choice: '%s'." % " ".join(args[:3]))
    rest = list(args[3:])
    while rest:
        arg = rest.pop(0)
        if arg == "-q":
            arg = "--quiet"
        if not arg.startswith("--"):
            words.append(arg)
            continue
        flag, eq, value = arg[2:].partition("=")
        if flag in GLOBAL_SWITCHES and not eq:
            o[flag] = True
        elif flag in COMMANDS[cmd] | GLOBAL_FLAGS:
            if not eq and not rest:
                raise Refused("argument --%s: expected one argument" % flag)
            o[flag] = value if eq else rest.pop(0)
        else:
            raise Refused("unrecognized arguments: %s" % arg)
    if len(words) != (0 if cmd[2] == "list" else 1):
        raise Refused("argument: want one resource name, got %s" % words)
    return cmd, words[0] if words else "", o


def render(answer, fmt):
    if fmt == "json":
        return json.dumps(answer, indent=2) + "\n"
    if fmt in ("none", "disable"):
        return ""
    if fmt is None:
        return "result: %s\n" % json.dumps(answer)
    m = re.fullmatch(r"value\(([A-Za-z0-9_.,\s]+)\)", fmt)
    if not m:
        raise Refused("--format=%s: this stub prints json, value(key.key,…), none or its default" % fmt)
    lines = []
    for item in answer if isinstance(answer, list) else [answer]:
        cells = []
        for path in m.group(1).split(","):
            value = item
            for key in path.strip().split("."):
                value = value.get(key) if isinstance(value, dict) else None
            cells.append("" if value is None else str(value))
        lines.append("\t".join(cells) + "\n")
    return "".join(lines)


def main(argv):
    state_path, log_path, yaml_dir, args = argv[0], argv[1], argv[2], argv[3:]
    sys.path.append(yaml_dir)
    with open(state_path, "r+", encoding="utf-8") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        with open(log_path, "a", encoding="utf-8") as log:
            log.write(json.dumps(args) + "\n")
        st = json.load(fh)
        tick(st)
        try:
            cmd, name, o = parse(args)
            fmt = o.pop("format", None)
            if "no-user-output-enabled" not in o:
                sys.stderr.write("Working on %s...\n...done.\n" % " ".join(cmd))
            before = copy.deepcopy(st)
            try:
                out = render(run_command(st, cmd, name, o), fmt)
            except Refused:
                st = before
                raise
            sys.stdout.write("" if "no-user-output-enabled" in o else out)
            code = 0
        except Refused as no:
            sys.stderr.write("ERROR: (gcloud.%s) %s\nSee the documentation for details.\n" % (".".join(args[:3]), no))
            code = 1
        fh.seek(0)
        fh.truncate()
        json.dump(st, fh)
    return code


# --- the tests' side -----------------------------------------------------------------------------

def template(version, image, *, annotated=False, name=None):
    """A service's spec.template with everything a release must carry forward."""
    meta = {"annotations": {
        "autoscaling.knative.dev/minScale": "1",
        "autoscaling.knative.dev/maxScale": "7",
        "run.googleapis.com/cpu-throttling": "false",
        "run.googleapis.com/client-name": "terraform",
    }}
    if annotated:
        meta["annotations"]["lights-out.version"] = version
    if name:
        meta["name"] = name
    return {
        "metadata": meta,
        "spec": {
            "serviceAccountName": "backend-runtime@demo-proj.iam.gserviceaccount.com",
            "containerConcurrency": 40,
            "timeoutSeconds": 120,
            "containers": [{
                "image": image,
                "ports": [{"name": "http1", "containerPort": 8080}],
                "env": [
                    {"name": "APP_VERSION", "value": version},
                    {"name": "LOG_LEVEL", "value": "warn"},
                    {"name": "DB_PASSWORD", "valueFrom": {"secretKeyRef": {"name": "demo-db", "key": "latest"}}},
                ],
                "resources": {"limits": {"cpu": "1", "memory": "512Mi"}},
            }],
        },
    }


class Gcloud:
    """Installs the stub and reads what it holds. `released=False` is the day after `terraform apply`:
    a revision that serves, no annotation of ours on it, and no rollout on the target. `released=True`
    is a target whose last successful rollout is the revision that serves."""

    IMAGE = "us-docker.pkg.dev/cloudrun/container/hello:latest"

    def __init__(self, bin_dir, state_file, log_file, app_url, *, released=False, version="0.1.0", **options):
        self.bin, self.state_file, self.log_file = bin_dir, state_file, log_file
        unknown = set(options) - set(DEFAULTS)
        assert not unknown, "no such option of the stub: %s" % sorted(unknown)
        st = {
            "project": "demo-proj", "region": "europe-west1", "pipeline": "backend-pipe", "target": "prod",
            "service": "backend", "url": app_url, "tag_url": "https://TAG---backend-stub.a.run.app",
            "calls": 0, "options": {**copy.deepcopy(DEFAULTS), **options}, "images": {}, "revisions": {}, "split": {},
            "tags": {}, "history": [], "releases": {}, "rollouts": [],
            "system_annotations": {
                "serving.knative.dev/creator": "someone@example.com",
                "serving.knative.dev/lastModifier": "someone@example.com",
                "run.googleapis.com/client-name": "terraform",
                "run.googleapis.com/client-version": "1.0",
                "run.googleapis.com/creatorEmail": "someone@example.com",
                "run.googleapis.com/lastModifierEmail": "someone@example.com",
                "run.googleapis.com/operation-id": "00000000-0000-0000-0000-000000000000",
                "run.googleapis.com/ingress-status": "internal-and-cloud-load-balancing",
            },
        }
        st["service_meta"] = {
            "namespace": "000000000000",
            "annotations": {"run.googleapis.com/ingress": "internal-and-cloud-load-balancing", **st["system_annotations"]},
            "labels": {"team": "demo", "cloud.googleapis.com/location": st["region"]},
            "creationTimestamp": "2026-12-01T09:00:00.000000Z", "generation": 1, "resourceVersion": "AAY0abc",
            "selfLink": "/apis/serving.knative.dev/v1/namespaces/000000000000/services/backend",
            "uid": "11111111-1111-1111-1111-111111111111",
        }
        st["template"] = template(version, self.IMAGE, annotated=released, name="backend-00001-bbb")
        rev = add_revision(st, st["template"])
        st["split"] = {rev: 100}
        record(st)
        if released:
            parent = "projects/%s/locations/%s/deliveryPipelines/%s/releases/seed" % (st["project"], st["region"], st["pipeline"])
            st["releases"]["seed"] = {}
            st["rollouts"].append({
                "name": parent + "/rollouts/seed-to-prod-0001", "targetId": "prod", "state": "SUCCEEDED",
                "createTime": "2026-12-01T10:00:00.000000Z", "deployEndTime": "2026-12-01T10:05:00.000000Z",
                "phases": [{"id": p, "state": "SKIPPED"} for p in PHASES[:-1]] + [{"id": "stable", "state": "SUCCEEDED"}],
                "metadata": {"cloudRun": {"revision": rev}}, "_release": "seed", "_initial": None,
            })
        self.write(st)
        self.log_file.write_text("", encoding="utf-8")
        import yaml
        yaml_dir = os.path.dirname(os.path.dirname(os.path.abspath(yaml.__file__)))
        bin_dir.mkdir(parents=True, exist_ok=True)
        exe = bin_dir / "gcloud"
        # Imported, not run as a file, so that the bytecode is kept: the delivery's tests call it hundreds of times.
        run = "import sys; sys.path.insert(0, sys.argv.pop(1)); from gcloud_stub import main; sys.exit(main(sys.argv[1:]))"
        exe.write_text("#!/bin/sh\nexec '%s' -S -E -c '%s' '%s' '%s' '%s' '%s' \"$@\"\n" % (
            sys.executable, run, os.path.dirname(os.path.abspath(__file__)), state_file, log_file, yaml_dir), encoding="utf-8")
        exe.chmod(0o755)
        # The scripts' own clock: a second passes when one of them sleeps for it, and at no other time. A timeout
        # is then a number of polls, the same on a slow machine, and nobody waits for it.
        clock = bin_dir / "clock"
        clock.write_text("0\n", encoding="utf-8")
        for name, body in (
            ("sleep", "read -r t < '%s'\necho $((t + ${1%%.*})) > '%s'\n" % (clock, clock)),
            ("date", "[ \"$*\" = +%%s ] || PATH=/usr/bin:/bin exec date \"$@\"\nread -r t < '%s'\necho $((%d + t))\n" % (clock, EPOCH)),
        ):
            (bin_dir / name).write_text("#!/bin/sh\n" + body, encoding="utf-8")
            (bin_dir / name).chmod(0o755)

    # reading
    def state(self):
        return json.loads(self.state_file.read_text(encoding="utf-8"))

    def write(self, st):
        self.state_file.write_text(json.dumps(st), encoding="utf-8")

    def calls(self, *prefix):
        """Every argv so far, or those that start with PREFIX."""
        lines = [json.loads(line) for line in self.log_file.read_text(encoding="utf-8").splitlines()]
        return [c for c in lines if tuple(c[:len(prefix)]) == prefix]

    def split(self):
        return self.state()["split"]

    def tags(self):
        return self.state()["tags"]

    def revision(self, name):
        return self.state()["revisions"][name]

    def version(self, name):
        """The version a revision says it is: its APP_VERSION."""
        env = self.revision(name)["spec"]["containers"][0]["env"]
        return next(e["value"] for e in env if e["name"] == "APP_VERSION")

    def split_by_version(self, split=None):
        out = {}
        for rev, n in (self.split() if split is None else split).items():
            out[self.version(rev)] = out.get(self.version(rev), 0) + n
        return out

    def history_by_version(self):
        """Every traffic split there has been, by version, in order."""
        return [self.split_by_version(h["split"]) for h in self.state()["history"]]

    def open_rollouts(self):
        return [r["name"].rsplit("/", 1)[-1] for r in self.state()["rollouts"] if r["state"] in OPEN]

    def releases(self):
        """The releases made through `gcloud`, oldest first."""
        return [{"name": name, **r} for name, r in self.state()["releases"].items() if r]

    # changing
    def set(self, **options):
        assert not set(options) - set(DEFAULTS), options
        st = self.state()
        st["options"].update(options)
        self.write(st)

    def run(self, *args):
        """A person's own `gcloud`, on the service's region and project."""
        import subprocess
        extra = ["--region=europe-west1", "--project=demo-proj"]
        if args[0] == "deploy":
            extra.append("--delivery-pipeline=backend-pipe")
        return subprocess.run([str(self.bin / "gcloud"), *args, *extra], capture_output=True, text=True, check=False)

