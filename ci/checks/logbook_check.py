# SPDX-License-Identifier: Apache-2.0
"""ci-logbook's checkers, one subcommand each (docs/adr/0094).

ci/logbook.sh runs `python3 ci/checks/logbook_check.py NAME ARGS...` from
whatever directory a case stands in, so relative paths are the caller's: exit 0
when the input holds, exit 1 with why on stdout. The gate runs each checker on a
bad input first and fails if it is accepted. `valid` and `snapshot` need
jsonschema, which the workbench lock carries (docs/adr/0047 §2).
"""

import ast, fnmatch, glob, hashlib, json, os, posixpath, re, sqlite3, sys


def die(msg):
    print(msg)
    sys.exit(1)


def load(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError) as exc:
        die(f"{path}: {exc}")


def schema_fault(schema):
    """Why SCHEMA is not itself a valid JSON schema, or None."""
    import jsonschema  # here, not above: most of a run's 200-odd starts ask for none (docs/adr/0093 §6)

    try:
        jsonschema.Draft202012Validator.check_schema(schema)
    except jsonschema.SchemaError as exc:
        return exc.message[:160]


def judge_schemas():
    """Every committed schema is itself a valid one: asked once a run, not
    again at each document (docs/adr/0093 §6), after a bad one is refused."""
    if not schema_fault({"type": "a logbook"}):
        die("the schema check accepted a type that is none; a gate that cannot fail is not a gate")
    files = sorted(glob.glob("core/logbook/*.schema.json"))
    if not files:
        die("no core/logbook/*.schema.json")
    for schema_file in files:
        fault = schema_fault(load(schema_file))
        if fault:
            die(f"{schema_file} is not a valid JSON schema: {fault}")


def validate(path):
    """The document against every committed schema of its own major."""
    import jsonschema

    doc = load(path)
    m = re.fullmatch(r"lights-out/logbook/(\d+)\.(\d+)", str(doc.get("schema") if isinstance(doc, dict) else None))
    if not m:
        die(f"{path}: `schema` is not lights-out/logbook/<major>.<minor>")
    files = sorted(glob.glob(f"core/logbook/{m.group(1)}.*.schema.json"))
    if not files:
        die(f"no core/logbook/{m.group(1)}.*.schema.json to validate {path} against")
    own = f"core/logbook/{m.group(1)}.{m.group(2)}.schema.json"
    if own not in files:
        die(f"{path} says {doc['schema']}, but {own} is not committed")
    for schema_file in files:
        schema = load(schema_file)
        errors = sorted(jsonschema.Draft202012Validator(schema).iter_errors(doc), key=lambda e: list(map(str, e.path)))
        if errors:
            e = errors[0]
            where = "/".join(map(str, e.path)) or "(top)"
            die(f"{path} does not validate against {schema_file}: {where}: {e.message[:160]}")
    return doc


def cmd_valid(path, *also):
    if "--schemas" in also:
        judge_schemas()
    validate(path)


def cmd_snapshot(path, tickets_dir):
    doc = validate(path)
    tickets = doc["tickets"]
    if isinstance(tickets, dict):
        die(f"{path}: tickets is unread ({tickets.get('error')}); a snapshot is taken from a plane that answered")
    for t in tickets:
        want = (t.get("spec") or {}).get("sha256")
        f = os.path.join(tickets_dir, t["id"] + ".md")
        if not os.path.isfile(f):
            die(f"{path}: ticket {t['id']} has no committed {f}")
        have = hashlib.sha256(open(f, "rb").read()).hexdigest()
        if want != have:
            die(f"{path}: ticket {t['id']} spec.sha256 is {want}, {f} is {have}; regenerate the snapshot")


def cmd_names(root):
    bad = []
    for d, dirs, files in os.walk(root):
        if os.path.abspath(d) == os.path.abspath(os.path.join(root, "snapshot")):
            dirs[:] = []
            continue
        for f in files:
            if f.endswith(".md"):
                continue
            p = os.path.join(d, f)
            try:
                text = open(p, encoding="utf-8").read()
            except (OSError, UnicodeDecodeError):
                continue
            for word in ("adapters/", ".crew/", "firestore", "STATE_STORE"):
                if word.lower() in text.lower():
                    bad.append(f"{p} names {word}")
    if bad:
        die("; ".join(bad))


# What console/serve.py may run (docs/adr/0047 §3, docs/adr/0055 §2,
# docs/adr/0059 §4, docs/adr/0090 §8, docs/adr/0125 §2, docs/adr/0149 §6).
SCRIPTS = {"core/logbook.sh", "core/promote.sh", "gates/spec.sh", "core/console_ops.sh"}
MAKES = {"answer", "request", "intake", "intake-confirm", "assign", "resume", "watch", "pause", "unpause", "close"}
GETS = {"/v1/logbook.json", "/v1/console.json", "/v1/events", "/v1/charts.json"}
WRITES = {
    "/v1/go-for-launch", "/v1/answer", "/v1/spec-check", "/v1/request",
    "/v1/intake", "/v1/intake-confirm",
    "/v1/assign", "/v1/resume", "/v1/watch-once", "/v1/rollback", "/v1/freeze",
    "/v1/pause", "/v1/close",
}
DRAG = r"(?:drag|dragstart|dragover|dragend|dragenter|dragleave|drop)"


def docstrings(tree):
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant):
                ids.add(id(body[0].value))
    return ids


def cmd_serve(path):
    tree = ast.parse(open(path, encoding="utf-8").read())
    skip = docstrings(tree)
    consts = [n.value for n in ast.walk(tree)
              if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in skip]
    found = set()
    for c in consts:
        found.update(re.findall(r"[\w./-]+\.sh\b", c))
    if found != SCRIPTS:
        die(f"{path} names the scripts {sorted(found)}; want exactly {sorted(SCRIPTS)}")
    for c in consts:
        if c in ("git", "curl", "jq", "docker", "podman", "docker-compose", "bash"):
            die(f"{path} names the program {c}; it starts {sorted(SCRIPTS)}, core/spec.py draft and make only")
    makes, drafts = set(), 0
    for n in ast.walk(tree):
        if not (isinstance(n, ast.List) and n.elts):
            continue
        head, rest = n.elts[0], n.elts[1:]
        word = head.value if isinstance(head, ast.Constant) else None
        if word == "make":
            targets = [e.value for e in rest if isinstance(e, ast.Constant) and not str(e.value).startswith("-") and "=" not in str(e.value)]
            if len(targets) != 1 or targets[0] not in MAKES:
                die(f"{path} runs make {targets}; `make answer`, `make request`, `make intake` and `make intake-confirm` are the recipes it may run")
            makes.add(targets[0])
        elif word == "sh":
            if not (rest and isinstance(rest[0], ast.Constant) and rest[0].value in SCRIPTS):
                die(f"{path} runs sh on {ast.dump(rest[0]) if rest else 'nothing'}; only {sorted(SCRIPTS)}")
        elif word in ("python3", "python") or (isinstance(head, ast.Attribute) and head.attr == "executable"):
            if [e.value if isinstance(e, ast.Constant) else None for e in rest[:2]] != ["core/spec.py", "draft"]:
                die(f"{path} runs python on something but `core/spec.py draft`; that is the one command it may run")
            drafts += 1
    if makes != MAKES:
        die(f"{path} runs make {sorted(makes)}; want exactly {sorted(MAKES)}")
    if not drafts:
        die(f"{path} never runs `python3 core/spec.py draft`; the spec check and the request write their draft with it")
    for n in ast.walk(tree):
        if isinstance(n, ast.keyword) and n.arg == "shell" and not (isinstance(n.value, ast.Constant) and n.value.value is False):
            die(f"{path} passes shell={ast.dump(n.value)}; argv only")
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "os" \
                and (n.attr in ("system", "popen") or n.attr.startswith(("exec", "spawn"))):
            die(f"{path} calls os.{n.attr}; the commands go through subprocess only")
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in ("do_PUT", "do_DELETE", "do_PATCH"):
            die(f"{path} defines {n.name}; POST is the only write")
    v1 = {c for c in consts if re.fullmatch(r"/v1/[\w.\-]+", c)}
    want = GETS | WRITES
    if v1 != want:
        die(f"{path} names the routes {sorted(v1)}; want exactly {sorted(want)}")
    posts = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "do_POST"]
    if len(posts) != 1:
        die(f"{path} has {len(posts)} do_POST; want 1")
    in_post = {n.value for n in ast.walk(posts[0]) if isinstance(n, ast.Constant) and isinstance(n.value, str)
               and n.value.startswith("/")}
    if in_post - WRITES:
        die(f"{path}: do_POST names {sorted(in_post - WRITES)}; the POST routes are {sorted(WRITES)}")


def cmd_index(path):
    src = open(path, encoding="utf-8").read()
    for banned in ("XMLHttpRequest", "sendBeacon", "<form"):
        if banned in src:
            die(f"{path} uses {banned}; the page reads with GET fetch and writes with POST fetch")
    # Drag and drop only for the one gesture (docs/adr/0079 §3, §5; the rest of
    # docs/adr/0059 §1 and 0068 §1 stands): `draggable` and the drag or drop
    # handlers may appear only inside a function of the page that is about the
    # launch (its body names "launch": the held card's, the two targets'), and
    # a `draggable` value must be conditional (`held ? "true" : null`), so a
    # card that is not the held release has none. The property, setAttribute,
    # a handler or attribute outside any function (markup), and a listener
    # named by a string are the same sites and take the same rule; prose and
    # the CSS selector `[draggable=...]` are not read.
    spans = [(m.start(), m.group(1)) for m in re.finditer(r"^function\s+(\w+)", src, re.M)]
    def enclosing(pos):
        start = max((s for s, _ in spans if s <= pos), default=None)
        if start is None:
            return None
        end = re.compile(r"^\}", re.M).search(src, start)
        end = end.end() if end else len(src)
        return src[start:end] if pos < end else None
    for form, what in ((r"(?<!\[)\bdraggable\s*[=:]", "a draggable attribute or key"),
                       (r"\.draggable\b", "the draggable property"),
                       (r"""\bsetAttribute\s*\(\s*['"`]draggable['"`]""", "setAttribute('draggable')"),
                       (r"\bon" + DRAG + r"\s*[=:]", "a drag or drop handler attribute or key"),
                       (r"""['"`]on""" + DRAG + r"""['"`]""", "a drag or drop handler named by a string"),
                       (r"""\baddEventListener\s*\(\s*['"`]""" + DRAG + r"""['"`]""", "a drag or drop listener")):
        for hit in re.finditer(form, src):
            body = enclosing(hit.start())
            line = src[src.rfind("\n", 0, hit.start()) + 1:src.find("\n", hit.end())]
            if body is None or "launch" not in body.lower():
                die(f"{path} has {what} ({hit.group(0).strip()}) outside the launch code; only the held release's card and its two targets may drag or take a drop")
            if what in ("the draggable property", "setAttribute('draggable')"):
                die(f"{path} has {what}; `draggable` is a conditional attribute of the held card only")
            value = re.match(r"draggable\s*[=:]\s*([^,}\n]*)", src[hit.start():]).group(1) if what == "a draggable attribute or key" else "?"
            if "?" not in value:
                die(f"{path} sets draggable with no condition ({line.strip()[:60]}); only the held release's card drags")
    posted = set()
    root_literals = re.findall(r"""(['"`])(/[A-Za-z0-9_.\-][^'"`\s]*)\1""", src)
    stray = sorted({lit for _, lit in root_literals if not lit.startswith("/v1/")})
    for m in re.finditer(r"\bfetch\s*\(", src):
        i, depth, j = m.end(), 1, m.end()
        while j < len(src) and depth:
            depth += {"(": 1, ")": -1}.get(src[j], 0)
            j += 1
        args = src[i:j - 1].strip()
        lit = re.match(r"""['"`](/[^'"`]*)""", args)
        if lit:
            if not lit.group(1).startswith("/v1/"):
                die(f"{path} fetches {lit.group(1)}; /v1/ paths only")
        elif re.match(r"""['"`]""", args):
            die(f"{path} fetches {args[:40]}; /v1/ paths only")
        elif stray:
            die(f"{path} fetches a computed URL next to the literal paths {stray}; /v1/ paths only")
        meth = re.search(r"\bmethod\s*:\s*(\S+)", args)
        goes = lit.group(1) if lit else ""
        if meth:
            if meth.group(1).strip("'\",`") != "POST":
                die(f"{path} fetches with method {meth.group(1)}; POST is the only write")
            if goes not in WRITES:
                die(f"{path}: a POST to {goes or args[:30]}; the POST routes are {sorted(WRITES)}")
            posted.add(goes)
        elif goes in WRITES:
            die(f"{path} fetches {goes} without method POST")
    for m in re.finditer(r"\bmethod\s*:\s*(\S+)", src):
        if m.group(1).strip("'\",`") != "POST":
            die(f"{path} has method {m.group(1)}; POST is the only write")
    if posted != WRITES:
        die(f"{path} POSTs to {sorted(posted)}; want a POST fetch to each of {sorted(WRITES)}")
    if "/v1/logbook.json" not in src:
        die(f"{path} never names /v1/logbook.json")


def cmd_adrs(logbook, mapfile):
    """The logbook's `adrs` and each ticket's `adrs` against the map at MAPFILE
    (docs/adr/0059 §3), worked out again here from the map's rows with sqlite3
    and fnmatch: an ADR's files are the paths it cites that exist, its adrs and
    tickets the ones it mentions or that mention it, plus the logbook's tickets
    its files govern; a ticket's ADRs are those one of whose files one of its
    globs matches."""
    book = load(logbook)
    db = sqlite3.connect(f"file:{mapfile}?mode=ro", uri=True)
    try:
        sha = db.execute("SELECT value FROM meta WHERE key = 'sha'").fetchone()[0]
        nodes = {i: (k, n, t) for i, k, n, t in db.execute("SELECT id, kind, name, title FROM node")}
        docs = {i: (s, t) for i, s, t in db.execute("SELECT node, status, text FROM doc")}
        cited = {}
        for src, target in db.execute("SELECT src, target FROM cite WHERE kind = 'path' AND ok = 1"):
            cited.setdefault(src, set()).add(target)
        mentions = set(db.execute("SELECT src, dst FROM edge WHERE kind = 'mentions'"))
    finally:
        db.close()
    adr_ids = sorted((posixpath.basename(n)[:4], i) for i, (k, n, _) in nodes.items() if k == "adr")
    number = {i: num for num, i in adr_ids}
    tickets = book.get("tickets") if isinstance(book.get("tickets"), list) else []

    def governs(adr, ticket):
        globs = ticket.get("perimeter")
        return isinstance(globs, list) and any(fnmatch.fnmatchcase(f, g) for f in cited.get(adr, ()) for g in globs)

    items = []
    for num, i in adr_ids:
        by_mention, tied = set(), set()
        for src, dst in mentions:
            if i in (src, dst):
                other = dst if src == i else src
                if nodes[other][0] == "adr" and other != i:
                    by_mention.add(number[other])
                if nodes[other][0] == "ticket":
                    tied.add(nodes[other][1])
        tied |= {t["id"] for t in tickets if governs(i, t)}
        items.append({"number": num, "path": nodes[i][1], "title": nodes[i][2], "status": docs[i][0],
                      "text": docs[i][1], "files": sorted(cited.get(i, ())), "tickets": sorted(tied),
                      "adrs": sorted(by_mention)})
    got = book.get("adrs")
    if not isinstance(got, dict) or set(got) != {"map_sha", "items"}:
        die(f"{logbook}: adrs is {json.dumps(got)[:120]}; the map at {mapfile} was readable, want {{map_sha, items}}")
    if got["map_sha"] != sha:
        die(f"{logbook}: adrs.map_sha is {got['map_sha']}, the map says {sha}")
    if not isinstance(got["items"], list) or [i.get("number") if isinstance(i, dict) else i for i in got["items"]] != [i["number"] for i in items]:
        die(f"{logbook}: adrs.items are numbered {[i.get('number') if isinstance(i, dict) else i for i in got['items']] if isinstance(got['items'], list) else got['items']}, "
            f"the map holds {[i['number'] for i in items]}, in that order")
    for have, want in zip(got["items"], items):
        if set(have) != set(want):
            die(f"{logbook}: adrs item {want['number']} has the keys {sorted(have)}, want {sorted(want)}")
        for key in want:
            if have[key] != want[key]:
                die(f"{logbook}: adrs item {want['number']} {key} is {json.dumps(have[key], ensure_ascii=False)[:100]}, "
                    f"the map's rules give {json.dumps(want[key], ensure_ascii=False)[:100]}")
    for t in tickets:
        want = [num for num, i in adr_ids if governs(i, t)]
        if t.get("adrs") != want:
            die(f"{logbook}: ticket {t['id']} adrs is {json.dumps(t.get('adrs'))}, the perimeter {json.dumps(t.get('perimeter'))} gives {want}")


def cmd_unread(logbook, needle=""):
    """No usable map: `adrs` is {ok: false, error} and no ticket has an ADR."""
    book = load(logbook)
    got = book.get("adrs")
    if not (isinstance(got, dict) and set(got) == {"ok", "error"} and got["ok"] is False
            and isinstance(got["error"], str) and got["error"]):
        die(f"{logbook}: adrs is {json.dumps(got)[:120]}, want {{ok: false, error: <why>}}")
    if needle not in got["error"]:
        die(f"{logbook}: adrs.error is {got['error']!r}, want it to mention {needle!r}")
    for t in book.get("tickets") if isinstance(book.get("tickets"), list) else []:
        if t.get("adrs") != []:
            die(f"{logbook}: ticket {t['id']} has adrs {json.dumps(t.get('adrs'))}, want [] with no map")


def cmd_mapset(mapfile, key, value):
    """Change a meta value of a copy of the map, to make a map the readers must refuse."""
    db = sqlite3.connect(mapfile)
    db.execute("UPDATE meta SET value = ? WHERE key = ?", (value, key))
    db.commit()
    db.close()


NUM = re.compile(r"^[0-9]+(\.[0-9]+)?$")
KEY = re.compile(r"^([A-Z][A-Z0-9_]*)=(.*)$")
PROV = re.compile(r"^#\s*Provenance, (decision|external|measurement):")


def cmd_prov(mode, *paths):
    """mode all: every numeric key; mode baseline: MUTATION_BASELINE only."""
    bad = []
    for p in paths:
        lines = open(p, encoding="utf-8").read().splitlines()
        for n, raw in enumerate(lines):
            m = KEY.match(raw.strip())
            if not m or not NUM.match(m.group(2).strip()):
                continue
            if mode == "baseline" and m.group(1) != "MUTATION_BASELINE":
                continue
            above, ok = n - 1, False
            while above >= 0 and lines[above].strip().startswith("#"):
                ok = ok or bool(PROV.match(lines[above].strip()))
                above -= 1
            if not ok:
                bad.append(f"{p}:{n + 1} {m.group(1)}")
    if bad:
        die("numeric keys without a '# Provenance, decision|external|measurement:' line directly above: " + ", ".join(bad))


# The tower's table as the console embeds it (docs/adr/0063 §2, the board's
# twin: ci/board.sh a): `next` is core/tower.py's NEXT, `who` names every step
# of PRECONDITION and no other, each with a sentence that carries no number of
# its own, and the four bands' states, concatenated, are the reader's COLUMNS.
# docs/adr/0149 §1, §8: `bands` is a copy of core/tower.py's BANDS, and `role`
# names the roles/ directory of each step an agent runs, no other step.
def cmd_machine(path):
    page = open(path, encoding="utf-8").read()
    m = re.search(r'<script type="application/json" id="tower-machine">(.*?)</script>', page, re.S)
    if not m:
        die(f"{path} embeds no tower-machine table (<script type=application/json id=tower-machine>)")
    try:
        machine = json.loads(m.group(1))
    except ValueError as exc:
        die(f"{path}: tower-machine is not JSON: {exc}")
    if not isinstance(machine, dict):
        die("tower-machine is not an object")
    sys.path.insert(0, "core")
    import tower
    import logbook
    if machine.get("next") != tower.NEXT:
        die(f"next: console {machine.get('next')} vs core/tower.py {tower.NEXT}")
    who = machine.get("who")
    if not isinstance(who, dict):
        die(f"who is {who!r}, want an object of one sentence per step")
    if sorted(who) != sorted(tower.PRECONDITION):
        die(f"who names {sorted(who)}, core/tower.py's steps are {sorted(tower.PRECONDITION)}")
    for step, sentence in who.items():
        if not isinstance(sentence, str) or not sentence.strip():
            die(f"who[{step}] is {sentence!r}, want a non-empty sentence")
        if re.search(r"[0-9]", sentence):
            die(f"who[{step}] carries a digit: {sentence!r}; numbers come from the logbook")
    actor = machine.get("actor")
    if not isinstance(actor, dict):
        die(f"actor is {actor!r}, want an object of one actor per step")
    if sorted(actor) != sorted(tower.PRECONDITION):
        die(f"actor names {sorted(actor)}, core/tower.py's steps are {sorted(tower.PRECONDITION)}")
    actors = ("product", "architect", "spec", "dev", "gates", "reviewer", "tower", "canary")
    for step, who_acts in actor.items():
        if who_acts not in actors:
            die(f"actor[{step}] is {who_acts!r}, want one of {', '.join(actors)}")
    bands = machine.get("bands")
    if not isinstance(bands, list) or [b.get("band") if isinstance(b, dict) else None for b in bands] != ["spec", "build", "test", "release"]:
        die(f"bands are {bands!r}, want spec, build, test, release in that order")
    for b in bands:
        if not isinstance(b.get("name"), str) or not b["name"].strip() or not isinstance(b.get("states"), list):
            die(f"band {b.get('band')} has no name or no list of states")
    states = [s for b in bands for s in b["states"]]
    if states != list(logbook.COLUMNS):
        die(f"the bands' states {states} are not core/logbook.py's COLUMNS {list(logbook.COLUMNS)}")
    if bands != tower.BANDS:
        die(f"bands are {bands}, core/tower.py's BANDS are {tower.BANDS}")
    role = machine.get("role")
    if not isinstance(role, dict):
        die(f"role is {role!r}, want an object of one roles/ directory per step an agent runs")
    for step, name in role.items():
        if step not in tower.PRECONDITION:
            die(f"role names the step {step!r}, which core/tower.py does not have")
        if not isinstance(name, str) or not os.path.isfile(os.path.join("roles", name, "role.env")):
            die(f"role[{step}] is {name!r}, not a directory of roles/")
    if role != ROLE:
        die(f"role differs at {sorted(k for k in set(role) | set(ROLE) if role.get(k) != ROLE.get(k))}: {role}, want {ROLE}")


# Which role runs which step (docs/adr/0149 §8, the names fixed at build); spec,
# ci, merge and mainline run no role.
ROLE = {"interview": "product", "intake-answer": "product", "clarify": "product", "answer": "product",
        "perimeter": "architect", "assign": "dev-worker", "rework": "dev-worker",
        "review": "test-reviewer", "release": "release"}


# And the same, against what was spent: every spend entry the tower recorded
# names the step's role.
def cmd_spendroles(page, *docs):
    m = re.search(r'<script type="application/json" id="tower-machine">(.*?)</script>', open(page, encoding="utf-8").read(), re.S)
    if not m:
        die(f"{page} embeds no tower-machine table")
    role = json.loads(m.group(1)).get("role") or {}
    seen = [(e.get("step"), e.get("role")) for d in docs for e in (load(d).get("spend") or [])]
    if not seen:
        die("no spend entry to compare the page's role with; the check would prove nothing")
    bad = sorted({(s, r) for s, r in seen if role.get(s) != r}, key=str)
    if bad:
        die("; ".join(f"step {s} was spent as {r}, the page's role says {role.get(s)}" for s, r in bad))


# The network screen's words as the console embeds them (docs/adr/0071 §5, the
# tower table's twin): the copy is `core/network.py --table`, its roles are the
# directories of roles/ that hold a role.env and its gates the Makefile's
# `GATES :=` line, in order. ROOT is where core/, roles/ and the Makefile are.
def cmd_words(path, root="."):
    import subprocess
    page = open(path, encoding="utf-8").read()
    m = re.search(r'<script type="application/json" id="network-words">(.*?)</script>', page, re.S)
    if not m:
        die(f"{path} embeds no network-words table (<script type=application/json id=network-words>)")
    try:
        words = json.loads(m.group(1))
    except ValueError as exc:
        die(f"{path}: network-words is not JSON: {exc}")
    if not isinstance(words, dict):
        die("network-words is not an object")
    roles = sorted(os.path.basename(os.path.dirname(f)) for f in glob.glob(os.path.join(root, "roles", "*", "role.env")))
    mk = re.search(r"^GATES := (.*)$", open(os.path.join(root, "Makefile"), encoding="utf-8").read(), re.M)
    if not mk:
        die("the Makefile has no `GATES :=` line")
    gates = mk.group(1).split()
    if words.get("roles") != roles:
        die(f"roles: console {words.get('roles')} vs the directories of roles/ {roles}")
    if words.get("gates") != gates:
        die(f"gates: console {words.get('gates')} vs the Makefile's GATES {gates}")
    ran = subprocess.run([sys.executable, "core/network.py", "--table"], cwd=root, capture_output=True, text=True)
    if ran.returncode != 0:
        die(f"core/network.py --table exited {ran.returncode}: {ran.stderr.strip()[:200]}")
    try:
        table = json.loads(ran.stdout)
    except ValueError as exc:
        die(f"core/network.py --table is not JSON: {exc}")
    if table.get("roles") != roles or table.get("gates") != gates:
        die(f"core/network.py's TABLE has roles {table.get('roles')} and gates {table.get('gates')}, "
            f"want the directories of roles/ {roles} and the Makefile's GATES {gates}")
    if words != table:
        die(f"network-words is not `core/network.py --table`: differs at "
            f"{sorted(k for k in set(words) | set(table) if words.get(k) != table.get(k))}")


if __name__ == "__main__":
    globals()["cmd_" + sys.argv[1]](*sys.argv[2:])
