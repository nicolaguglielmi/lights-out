"""ci/package.sh's YAML judge (docs/adr/0045 §7-§8, 0057 §6-§7, 0064 §4,
0152 §3 and §5): package.yml, action.yml, the two shims and the workflow
`init --ci github` writes, as ci/package.sh's header lists them. Moved here
from its heredoc by docs/adr/0152, which grew it past ci/package.sh's shell
debt (docs/adr/0136). Run as a script, the way ci/package.sh runs it:

    python3 -I ci/checks/package_action.py ROOT check     every flaw, one per line, nothing when none
    python3 -I ci/checks/package_action.py ROOT selftest  each CASE's defect must be named; what is not

Its logic is unchanged by the move; its cases are its tests.
"""
import copy, glob, json, os, re, sys, yaml

root, mode = sys.argv[1], sys.argv[2]
PKG, ACT, OLD = ".github/workflows/package.yml", "action.yml", "action/action.yml"
SHIMS = ("actions/test-proof", "actions/test-integrity")
S = "github.server_url == 'https://github.com'"
TAG, DISP = r"startsWith\(github\.ref, 'refs/tags/v'\)", r"github\.event_name == 'workflow_dispatch'"
PUB = re.compile(re.escape(S) + r" && \((%s \|\| %s|%s \|\| %s)\)" % (TAG, DISP, DISP, TAG))
UP = "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9"  # v7.0.2, ADR 0064
AP = r"(\$GITHUB_ACTION_PATH|\$\{GITHUB_ACTION_PATH\}|\$\{\{\s*github\.action_path\s*\}\})"
TPL, REP = "surfaces/github-actions/lights-out.yml", "package/report.sh"
names = glob.glob(".github/workflows/*.y*ml", root_dir=root) + [ACT, OLD, TPL] + [s + "/action.yml" for s in SHIMS]
files = [s + "/README.md" for s in SHIMS]
m = re.search(r"^version=(.*)$", open(os.path.join(root, "lights-out")).read(), re.M)
d0 = {
    "yaml": {n: yaml.safe_load(open(os.path.join(root, n))) for n in names if os.path.isfile(os.path.join(root, n))},
    "version": m.group(1) if m else "",
    "files": {f for f in files if os.path.isfile(os.path.join(root, f))},
    "report": open(os.path.join(root, REP)).read() if os.path.isfile(os.path.join(root, REP)) else "",
}
Y = lambda d: d["yaml"]


def uses(j):
    return any(str(s.get("uses", "")).strip() == "./" for s in j.get("steps") or [])


def stale(j):
    return any(str(s.get("uses", "")).strip() == "./action" or str(s.get("uses", "")).startswith("./action/") for s in j.get("steps") or [])


def perm(p, k):
    return p == "write-all" or (isinstance(p, dict) and p.get(k) == "write")


def passes(v, i):
    return re.fullmatch(r"\$\{\{\s*inputs\.%s\s*\}\}" % re.escape(i), str(v).strip()) is not None


def flaws(d):
    y = Y(d)
    a = y.get(ACT)
    root_inputs = (a or {}).get("inputs") or {} if isinstance(a, dict) else {}
    if OLD in y:
        yield "action/action.yml exists: the Action is action.yml at the repository root, and action/ is removed (ADR 0057 §6)"
    if not isinstance(a, dict) or (a.get("runs") or {}).get("using") != "composite":
        yield "action.yml (repository root) is missing or is not a composite action"
    else:
        steps = a["runs"].get("steps") or []
        run = "\n".join(str(s.get("run", "")) for s in steps)
        if re.search(AP + r"/\.\./", run):
            yield "action.yml reaches $GITHUB_ACTION_PATH/../: the wrapper is at the Action's own root (ADR 0057 §6)"
        elif not re.search(AP + r"/lights-out\"?(\s|$)", run):
            yield "action.yml does not run $GITHUB_ACTION_PATH/lights-out"
        if not re.search(r"inputs\.gates|inputs\['gates'\]", json.dumps(steps)):
            yield "action.yml does not choose the subcommand from its gates input"
        g = root_inputs.get("gates")
        if not isinstance(g, dict) or str(g.get("default")) != "all":
            yield "action.yml has no input gates whose default is all"
        if "summary.md" not in json.dumps(steps):
            yield "action.yml does not post the summary.md the image writes (ADR 0057 §6)"
        for p in re.findall(r"(?:GITHUB_API_URL\}?|api\.github\.com)(/[^\s\"'?]*)", run) + re.findall(r"\bgh\s+api\s+(\S+)", run):
            if not p.endswith("check-runs"):
                yield "action.yml calls %s, a permission beyond checks: write" % p
        # ADR 0152 §3: the comment is report.sh's, opt-in, and touches the pull request's comments only.
        for s in steps:
            if re.search(r"\bupsert\b", str(s.get("run", ""))) and "inputs.comment" not in str(s.get("if", "")):
                yield "action.yml posts the comment in a step that is not behind inputs.comment (ADR 0152 §3)"
        for p in re.findall(r"(?:GITHUB_API_URL\}?|api\.github\.com)(/[^\s\"'?]*)", d["report"]) + re.findall(r"\bgh\s+api\s+(\S+)", d["report"]):
            if not re.fullmatch(r"/repos/\$\{?GITHUB_REPOSITORY\}?/issues/(\$\{?pr\}?/comments|comments/\$\{?id\}?)", p):
                yield "package/report.sh calls %s, beyond the pull request's comments (ADR 0152 §3)" % p
        # ADR 0064 §4: the draft is uploaded at one pin, hidden files in, replacing a re-run's.
        ups = [s for s in steps if str(s.get("uses", "")).startswith("actions/upload-artifact@")]
        if not ups:
            yield "action.yml does not upload the draft with %s (ADR 0064 §4)" % UP
        for s in ups:
            w = s.get("with") or {}
            if str(w.get("include-hidden-files")).lower() != "true":
                yield "action.yml: the upload-artifact step lacks include-hidden-files: true; the draft is .lights-out/, hidden (ADR 0064 §4)"
            if str(w.get("overwrite")).lower() != "true":
                yield "action.yml: the upload-artifact step lacks overwrite: true; a re-run redrafts (ADR 0064 §4)"
    # No other ref of upload-artifact in the Action or its shims (ci.yml's own uploads are the repository's, not the Action's).
    for path, doc in y.items():
        if path.startswith(".github/workflows/"):
            continue
        for ref in re.findall(r"actions/upload-artifact@([^\s\"']+)", json.dumps(doc)):
            if ref != UP.split("@")[1]:
                yield "%s uses actions/upload-artifact@%s, want %s (ADR 0064 §4)" % (path, ref, UP)
    for path, doc in y.items():
        if not path.startswith(".github/workflows/"):
            continue
        for n, j in (doc.get("jobs") or {}).items():
            p = j.get("permissions", doc.get("permissions"))
            for k in ("packages", "id-token"):
                # ADR 0075 §2: the pypi job holds id-token: write too, for trusted publishing; never packages: write.
                # ADR 0128 §2: cloud-conformance.yml's conformance job holds id-token: write for keyless OIDC; never packages: write.
                if perm(p, k) and not (
                    (path == PKG and (n == "publish" or (n == "pypi" and k == "id-token")))
                    or (path == ".github/workflows/cloud-conformance.yml" and n == "conformance" and k == "id-token")
                ):
                    # The one other id-token: write is a GitHub Pages deploy (pages: write, site.yml), which signs nothing.
                    if k == "id-token" and path != PKG and isinstance(p, dict) and p.get("pages") == "write":
                        continue
                    yield "%s: job %s holds %s: write; only package.yml's publish may" % (path, n, k)
            if stale(j):
                yield "%s: job %s uses ./action, which is gone: the Action is ./ (ADR 0057 §6)" % (path, n)
            if uses(j) and not (isinstance(p, dict) and all(v == "none" or (k, v) in (("contents", "read"), ("checks", "write")) for k, v in p.items())):
                yield "%s: job %s uses ./ with permissions %s, want at most contents: read and checks: write" % (path, n, p)
    jobs = (y.get(PKG) or {}).get("jobs") or {}
    if "publish" not in jobs:
        yield "package.yml has no publish job"
    for n, j in jobs.items():
        c = re.sub(r"^\$\{\{(.*)\}\}$", r"\1", str(j.get("if", "")).strip()).strip()
        if n == "publish":
            if not PUB.fullmatch(c):
                yield "package.yml: job publish: if: %r is not the github.com guard and a v* tag or workflow_dispatch" % c
            if not perm(j.get("permissions"), "packages"):
                yield "package.yml: job publish has no packages: write"
            if not perm(j.get("permissions"), "id-token"):
                yield "package.yml: job publish has no id-token: write"
            pr = "\n".join(str(s.get("run", "")) for s in j.get("steps") or [])
            if not re.search(r"\bcosign\s+sign\b", pr):
                yield "package.yml: job publish does not run cosign sign (ADR 0057 §4)"
            if re.search(r"(^|\s)--key\b", pr, re.M) or re.search(r"COSIGN_PRIVATE_KEY|COSIGN_PASSWORD", json.dumps(j)):
                yield "package.yml: job publish signs with a key; the signing is keyless (ADR 0057 §4)"
        elif not re.fullmatch(re.escape(S) + r"( && [^|]*)?", c):
            yield "package.yml: job %s: if: %r is not the github.com guard (ADR 0039)" % (n, c)
    # ADR 0152 §5: the workflow init --ci github writes pins the release.
    tpl = y.get(TPL)
    if not isinstance(tpl, dict):
        yield "%s is missing (ADR 0152 §5)" % TPL
    else:
        want = "nicolaguglielmi/lights-out@v" + d["version"]
        got = [str(st.get("uses", "")) for j in (tpl.get("jobs") or {}).values() for st in j.get("steps") or []
               if str(st.get("uses", "")).startswith("nicolaguglielmi/lights-out")]
        if got != [want]:
            yield "%s: uses %s, want exactly one step using %r (v + the wrapper's version=)" % (TPL, got, want)
    for s in SHIMS:
        base, p = os.path.basename(s), s + "/action.yml"
        sh = y.get(p)
        if not isinstance(sh, dict):
            yield "%s is missing" % p
            continue
        if (sh.get("runs") or {}).get("using") != "composite":
            yield "%s is not a composite action" % p
        if s + "/README.md" not in d["files"]:
            yield "%s/README.md is missing" % s
        for k in ("name", "description"):
            if not str(sh.get(k) or "").strip():
                yield "%s has no %s" % (p, k)
        b = sh.get("branding")
        if not (isinstance(b, dict) and b.get("icon") and b.get("color")):
            yield "%s has no branding (icon and color)" % p
        st = (sh.get("runs") or {}).get("steps") or []
        if len(st) != 1:
            yield "%s: want exactly one step, it has %d" % (p, len(st))
        else:
            want = "nicolaguglielmi/lights-out@v" + d["version"]
            if str(st[0].get("uses", "")) != want:
                yield "%s: the step uses %r, want %r (v + the wrapper's version=)" % (p, st[0].get("uses"), want)
            w = st[0].get("with") or {}
            if str(w.get("gates")) != base:
                yield "%s: the step's with: gates is %r, want %r" % (p, w.get("gates"), base)
            for i in sh.get("inputs") or {}:
                if not passes(w.get(i, ""), i):
                    yield "%s: input %s is not passed through as ${{ inputs.%s }}" % (p, i, i)
            for i in w:
                if i not in root_inputs:
                    yield "%s: the step passes %s, which is not an input of the root action.yml" % (p, i)
        for i in sh.get("inputs") or {}:
            if i not in root_inputs:
                yield "%s: input %s is not an input of the root action.yml" % (p, i)


J = lambda d: Y(d)[PKG]["jobs"]
A = lambda d: next(j for j in J(d).values() if uses(j))
Q = lambda d: next(j for n, j in J(d).items() if n != "publish" and not uses(j))
SP, ST = SHIMS[0] + "/action.yml", SHIMS[1] + "/action.yml"


def other(d, **perms):
    Y(d)[".github/workflows/o.yml"] = {"jobs": {"x": {"permissions": perms, "steps": []}}}


def no_perms(d):
    A(d).pop("permissions")
    Y(d)[PKG].pop("permissions", None)


def runs(d, a, b):
    for s in Y(d)[ACT]["runs"]["steps"]:
        s["run"] = str(s.get("run", "")).replace(a, b)


def text(d, p, a, b):
    Y(d)[p] = json.loads(json.dumps(Y(d)[p]).replace(a, b))


def signs_with_key(d):
    for s in J(d)["publish"]["steps"]:
        s["run"] = str(s.get("run", "")).replace("cosign sign", "cosign sign --key cosign.key")


def upload_step(d):
    return next(s for s in Y(d)[ACT]["runs"]["steps"] if str(s.get("uses", "")).startswith("actions/upload-artifact@"))


def declare(d, p, name="zz", root_too=False, pass_as="${{ inputs.%s }}"):
    Y(d)[p].setdefault("inputs", {})[name] = {"description": "x", "required": False, "default": ""}
    if root_too:
        Y(d)[ACT].setdefault("inputs", {})[name] = {"description": "x", "required": False, "default": ""}
    if pass_as:
        Y(d)[p]["runs"]["steps"][0].setdefault("with", {})[name] = pass_as % name if "%s" in pass_as else pass_as


CASES = [
    ("a job that uses ./ holds packages: write", lambda d: A(d)["permissions"].update(packages="write"), "uses ./ with"),
    ("a job that uses ./ sets no permissions", no_perms, "uses ./ with"),
    ("a job that uses ./ holds contents: write", lambda d: A(d)["permissions"].update(contents="write"), "uses ./ with"),
    ("a job still uses ./action", lambda d: A(d)["steps"].append({"uses": "./action"}), "which is gone"),
    ("another job holds packages: write", lambda d: Q(d).update(permissions={"packages": "write"}), "holds packages: write; only package.yml's publish"),
    ("another workflow holds packages: write", lambda d: other(d, packages="write"), "holds packages: write; only package.yml's publish"),
    ("another job holds id-token: write", lambda d: Q(d).update(permissions={"id-token": "write"}), "holds id-token: write; only package.yml's publish"),
    ("another workflow holds id-token: write", lambda d: other(d, **{"id-token": "write"}), "holds id-token: write; only package.yml's publish"),
    ("a package.yml job holds pages: write and id-token: write", lambda d: Q(d).update(permissions={"pages": "write", "id-token": "write"}), "holds id-token: write; only package.yml's publish"),
    ("another workflow's job holds id-token: write and nothing for Pages", lambda d: other(d, **{"id-token": "write", "contents": "read"}), "holds id-token: write; only package.yml's publish"),
    ("pypi holds packages: write", lambda d: J(d).setdefault("pypi", {"if": S, "steps": []}).update(permissions={"id-token": "write", "packages": "write"}), "job pypi holds packages: write; only package.yml's publish"),
    ("a job named pypi in another workflow holds id-token: write", lambda d: Y(d).update({".github/workflows/o.yml": {"jobs": {"pypi": {"permissions": {"id-token": "write"}, "steps": []}}}}), "job pypi holds id-token: write; only package.yml's publish"),
    ("a workflow holds write-all", lambda d: Y(d)[PKG].update(permissions="write-all"), "only package.yml's publish"),
    ("publish runs on every push", lambda d: J(d)["publish"].update({"if": S}), "job publish: if"),
    ("publish: && and || ungrouped", lambda d: J(d)["publish"].update({"if": S + " && startsWith(github.ref, 'refs/tags/v') || github.event_name == 'workflow_dispatch'"}), "job publish: if"),
    ("publish without packages: write", lambda d: J(d)["publish"]["permissions"].pop("packages"), "no packages: write"),
    ("publish without id-token: write", lambda d: J(d)["publish"]["permissions"].pop("id-token"), "no id-token: write"),
    ("publish does not run cosign sign", lambda d: text(d, PKG, "cosign sign", "cosign verify"), "does not run cosign sign"),
    ("publish signs with a key", signs_with_key, "keyless"),
    ("a job without the github.com guard", lambda d: Q(d).pop("if"), "ADR 0039"),
    ("a job whose guard has an ||", lambda d: Q(d).update({"if": S + " || github.event_name == 'push'"}), "ADR 0039"),
    ("action.yml is not composite", lambda d: Y(d)[ACT]["runs"].update(using="node20"), "composite"),
    ("action.yml is gone", lambda d: Y(d).pop(ACT), "missing or is not a composite"),
    ("action/action.yml is back", lambda d: Y(d).update({OLD: {"runs": {"using": "composite"}}}), "action/action.yml exists"),
    ("action.yml reaches ../lights-out", lambda d: runs(d, "/lights-out", "/../lights-out"), "reaches $GITHUB_ACTION_PATH/../"),
    ("action.yml does not run its own lights-out", lambda d: runs(d, "/lights-out", "/x"), "does not run $GITHUB_ACTION_PATH/lights-out"),
    ("action.yml ignores its gates input", lambda d: text(d, ACT, "inputs.gates", "inputs.base"), "does not choose the subcommand"),
    ("action.yml has no gates input", lambda d: Y(d)[ACT]["inputs"].pop("gates"), "default is all"),
    ("action.yml's gates defaults to test-proof", lambda d: Y(d)[ACT]["inputs"]["gates"].update(default="test-proof"), "default is all"),
    ("action.yml does not post summary.md", lambda d: text(d, ACT, "summary.md", "details.txt"), "summary.md"),
    ("action.yml calls another REST path", lambda d: runs(d, "check-runs", "issues/1/comments"), "beyond"),
    ("the upload is a different ref", lambda d: upload_step(d).update(uses="actions/upload-artifact@v4"), "want actions/upload-artifact@cf430e0"),
    ("the upload is a tag of the same action", lambda d: upload_step(d).update(uses=UP.replace("cf430e030ddbb5b0abf93d22962f4752f3646cd9", "v7")), "want actions/upload-artifact@cf430e0"),
    ("a shim uploads at another ref", lambda d: Y(d)[SP]["runs"]["steps"].append({"uses": "actions/upload-artifact@v4"}), "actions/test-proof/action.yml uses actions/upload-artifact@v4"),
    ("the upload skips hidden files", lambda d: upload_step(d)["with"].pop("include-hidden-files"), "include-hidden-files"),
    ("the upload sets include-hidden-files: false", lambda d: upload_step(d)["with"].update({"include-hidden-files": False}), "include-hidden-files"),
    ("the upload does not overwrite", lambda d: upload_step(d)["with"].pop("overwrite"), "overwrite"),
    ("action.yml uploads nothing", lambda d: Y(d)[ACT]["runs"].update(steps=[s for s in Y(d)[ACT]["runs"]["steps"] if not str(s.get("uses", "")).startswith("actions/upload-artifact@")]), "does not upload the draft"),
    ("a job that uses ./ holds actions: read", lambda d: A(d)["permissions"].update(actions="read"), "uses ./ with"),
    ("a job that uses ./ holds pull-requests: write", lambda d: A(d)["permissions"].update({"pull-requests": "write"}), "uses ./ with"),
    ("action.yml calls the artifacts API", lambda d: Y(d)[ACT]["runs"]["steps"].append({"shell": "sh", "run": "gh api repos/o/r/actions/artifacts"}), "beyond"),
    ("the comment step loses its inputs.comment guard", lambda d: next(s for s in Y(d)[ACT]["runs"]["steps"] if s.get("id") == "comment").pop("if"), "not behind inputs.comment"),
    ("report.sh merges the pull request", lambda d: d.update(report=d["report"].replace("issues/comments/$id", "pulls/$pr/merge")), "beyond the pull request's comments"),
    ("report.sh lists the repository's issues", lambda d: d.update(report=d["report"].replace("issues/$pr/comments?", "issues?")), "beyond the pull request's comments"),
    ("the workflow template is gone", lambda d: Y(d).pop(TPL), "lights-out.yml is missing"),
    ("the workflow template pins another version", lambda d: text(d, TPL, "nicolaguglielmi/lights-out@v" + d["version"], "nicolaguglielmi/lights-out@v0.0.1"), "want exactly one step using"),
    ("the workflow template pins a branch", lambda d: text(d, TPL, "nicolaguglielmi/lights-out@v" + d["version"], "nicolaguglielmi/lights-out@main"), "want exactly one step using"),
    ("test-proof's action.yml is gone", lambda d: Y(d).pop(SP), "actions/test-proof/action.yml is missing"),
    ("test-integrity's action.yml is gone", lambda d: Y(d).pop(ST), "actions/test-integrity/action.yml is missing"),
    ("test-proof is not composite", lambda d: Y(d)[SP]["runs"].update(using="node20"), "not a composite"),
    ("test-proof has no README", lambda d: d["files"].discard(SHIMS[0] + "/README.md"), "actions/test-proof/README.md is missing"),
    ("test-integrity has no README", lambda d: d["files"].discard(SHIMS[1] + "/README.md"), "actions/test-integrity/README.md is missing"),
    ("test-proof has no name", lambda d: Y(d)[SP].pop("name"), "has no name"),
    ("test-integrity has no description", lambda d: Y(d)[ST].pop("description"), "has no description"),
    ("test-proof has no branding", lambda d: Y(d)[SP].pop("branding"), "has no branding"),
    ("test-integrity has a branding with no color", lambda d: Y(d)[ST]["branding"].pop("color"), "has no branding"),
    ("test-proof has two steps", lambda d: Y(d)[SP]["runs"]["steps"].append({"run": "true", "shell": "sh"}), "exactly one step"),
    ("test-integrity has no step", lambda d: Y(d)[ST]["runs"].update(steps=[]), "exactly one step"),
    ("test-proof uses another version", lambda d: Y(d)[SP]["runs"]["steps"][0].update(uses="nicolaguglielmi/lights-out@v0.0.1"), "want 'nicolaguglielmi/lights-out@v"),
    ("test-integrity uses a branch", lambda d: Y(d)[ST]["runs"]["steps"][0].update(uses="nicolaguglielmi/lights-out@main"), "want 'nicolaguglielmi/lights-out@v"),
    ("test-proof uses the old path", lambda d: Y(d)[SP]["runs"]["steps"][0].update(uses="nicolaguglielmi/lights-out/action@v" + d["version"]), "want 'nicolaguglielmi/lights-out@v"),
    ("the wrapper's version moved on, the shims did not", lambda d: d.update(version="9.9.9"), "want 'nicolaguglielmi/lights-out@v9.9.9'"),
    ("test-proof passes gates: all", lambda d: Y(d)[SP]["runs"]["steps"][0]["with"].update(gates="all"), "with: gates is 'all'"),
    ("test-integrity passes test-proof's gates", lambda d: Y(d)[ST]["runs"]["steps"][0]["with"].update(gates="test-proof"), "with: gates is 'test-proof'"),
    ("test-proof declares an input it does not pass", lambda d: declare(d, SP, root_too=True, pass_as=None), "input zz is not passed through"),
    ("test-integrity passes an input as a literal", lambda d: declare(d, ST, root_too=True, pass_as="literal"), "input zz is not passed through"),
    ("test-proof passes another input's value", lambda d: declare(d, SP, root_too=True, pass_as="${{ inputs.base }}"), "input zz is not passed through"),
    ("test-proof declares an input the root has not", lambda d: declare(d, SP), "is not an input of the root action.yml"),
    ("test-integrity passes an input it did not declare", lambda d: Y(d)[ST]["runs"]["steps"][0]["with"].update(qq="${{ inputs.qq }}"), "the step passes qq"),
]
if mode == "check":
    print("\n".join(flaws(d0)))
else:
    for desc, mutate, want in CASES:
        d = copy.deepcopy(d0)
        mutate(d)
        got = "\n".join(flaws(d))
        if want not in got:
            print("it cannot fail: %s -> [%s]" % (desc, got[:160]))
            break
