"""ci/plugin.sh's (e), the catalogs (docs/adr/0155): what Anthropic's plugin
directory and Gemini CLI's extension gallery read. Kept out of ci/plugin.sh,
which is at its shell debt (docs/adr/0136). Run as a script, the way
ci/plugin.sh runs it:

    python3 -I ci/checks/catalogs.py ROOT check     every flaw, one per line, nothing when none
    python3 -I ci/checks/catalogs.py ROOT selftest  each planted defect must be named; what is not
    python3 -I ci/checks/catalogs.py ROOT version   the plugin's version: its manifest's, else pyproject's

check judges ROOT:
  - the Claude plugin against the directory's pre-submission checklist rows
    a file can show (https://claude.com/docs/plugins/pre-submission-checklist,
    read 2026-12-30): a name of at most 64 characters; description, version
    and license set; no email in the author or the marketplace's owner; a
    README of at least 40 words outside code blocks; at most 512 files, text
    or images only, each under 256 KiB; no system file or link; hook and MCP
    commands with no variable but ${CLAUDE_PLUGIN_ROOT}, no command
    substitution, wildcard, `..` or inline program. And the validator's icon
    rule: a square PNG of 512 to 2048 px, under 2 MB (ICON_MISSING, claude
    plugin validate --profile directory). Not the row on package launchers:
    run.sh keeps its uvx fallback, which the directory blocks; dropping it
    is the owner's one commit at submission time (docs/adr/0155 §2), and
    nothing here needs it present or absent;
  - run.sh on PATH shims: with a uvx and no lights-out-gates it either runs
    uvx at `lights-out-gates==<the plugin's version>` or prints the NO-GO
    line naming that version; with neither, the NO-GO line; a bare `mcp`
    with CLAUDE_PROJECT_DIR set reaches lights-out-gates as
    `mcp --repo <dir>`;
  - the Gemini manifest: a name of letters, digits and dashes (Gemini CLI
    refuses another), a semver version equal to the wrapper's version=;
  - the release asset package/gemini-extension.sh builds: gemini-extension.json
    at its root, valid, at the wrapper's version, and exactly the files of
    plugins/lights-out-gemini at HEAD;
  - package.yml's release job: it builds that asset with the script, and
    every `gh release create` attaches exactly one asset, it (Gemini CLI
    takes a release's single asset, else the source tarball).
selftest plants one defect per rule in a copy and wants each named, and
applies the owner's one commit (run.sh without its uvx fallback) to a copy
that must still pass.
"""
import copy, io, json, os, re, shutil, subprocess, sys, tarfile, tempfile, yaml

PLUGIN, GEMINI, MARKET = "plugins/lights-out", "plugins/lights-out-gemini", ".claude-plugin/marketplace.json"
PKG, SCRIPT, ASSET = ".github/workflows/package.yml", "package/gemini-extension.sh", "lights-out-gemini.tar.gz"
D = "directory"
NAME = re.compile(r"^[a-zA-Z0-9-]+$")
SEMVER = re.compile(r"^\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?(\+[0-9A-Za-z.-]+)?$")
SYSTEM = (".DS_Store", "Thumbs.db", "desktop.ini", "__MACOSX")
IMAGE = (b"\x89PNG", b"\xff\xd8\xff", b"GIF8", b"RIFF")
TOOLS = "git sh python3 grep awk sed cat tr head tail cut dirname basename env mkdir rm mktemp sort wc expr tee uname cp mv ls true false test".split()


def load(path):
    try:
        with open(path, encoding="utf-8") as h:
            return json.load(h)
    except (OSError, ValueError):
        return None


def git(root, *args):
    return subprocess.run(["git", "-C", root, *args], capture_output=True, check=True).stdout


def plugin_version(root):
    manifest = load(os.path.join(root, PLUGIN, ".claude-plugin/plugin.json"))
    if isinstance(manifest, dict) and "version" in manifest:
        return manifest["version"]
    m = re.search(r'^version\s*=\s*"([^"]+)"', open(os.path.join(root, "pyproject.toml"), encoding="utf-8").read(), re.M)
    return m.group(1) if m else ""


def wrapper_version(root):
    m = re.search(r"^version=(\S+)$", open(os.path.join(root, "lights-out"), encoding="utf-8").read(), re.M)
    return m.group(1) if m else None


def png_size(data):
    # (width, height) of a complete PNG, else None: signature, IHDR first, IEND last
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR" or data[-8:-4] != b"IEND":
        return None
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")


def readme_words(text):
    words, fenced = 0, False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        elif not fenced and not line.startswith(("    ", "\t")):
            words += len(line.split())
    return words


def directory_flaws(root):
    plugin = os.path.join(root, PLUGIN)
    manifest = load(os.path.join(plugin, ".claude-plugin/plugin.json"))
    if not isinstance(manifest, dict):
        return [f"{D}: {PLUGIN}/.claude-plugin/plugin.json does not load"]
    out = []
    name = manifest.get("name")
    if not isinstance(name, str) or len(name) > 64:
        out.append(f"{D}: plugin.json name {name!r} is not text of at most 64 characters")
    for key in ("description", "version", "license"):
        if not (isinstance(manifest.get(key), str) and manifest[key].strip()):
            out.append(f"{D}: plugin.json has no {key}")
    if isinstance(manifest.get("author"), dict) and "email" in manifest["author"]:
        out.append(f"{D}: plugin.json author has an email: the listing shows a name only")
    market = load(os.path.join(root, MARKET))
    if isinstance(market, dict) and isinstance(market.get("owner"), dict) and "email" in market["owner"]:
        out.append(f"{D}: marketplace.json owner has an email: the listing shows a name only")
    icon = manifest.get("icon")
    if not (isinstance(icon, str) and icon.startswith("./") and ".." not in icon.split("/")):
        out.append(f"{D}: plugin.json has no icon, a ./ path inside the plugin (ICON_MISSING)")
    else:
        p = os.path.join(plugin, icon[2:])
        data = open(p, "rb").read() if os.path.isfile(p) else b""
        size = png_size(data)
        if size is None:
            out.append(f"{D}: the icon {icon} is not a complete PNG")
        elif size[0] != size[1] or not 512 <= size[0] <= 2048:
            out.append(f"{D}: the icon {icon} is {size[0]}x{size[1]}, want square, 512 to 2048 px")
        elif len(data) >= 2_000_000:
            out.append(f"{D}: the icon {icon} is {len(data)} bytes, want under 2 MB")
    readme = os.path.join(plugin, "README.md")
    words = readme_words(open(readme, encoding="utf-8").read()) if os.path.isfile(readme) else 0
    if words < 40:
        out.append(f"{D}: {PLUGIN}/README.md has {words} words outside code blocks, want at least 40")
    count = 0
    for dirpath, dirnames, filenames in os.walk(plugin):
        for n in dirnames + filenames:
            full = os.path.join(dirpath, n)
            rel = os.path.relpath(full, root)
            if n in SYSTEM:
                out.append(f"{D}: {rel} is a macOS or Windows system file")
            if os.path.islink(full):
                out.append(f"{D}: {rel} is a symbolic link")
        for n in filenames:
            count += 1
            full = os.path.join(dirpath, n)
            data = open(full, "rb").read()
            if data.startswith(IMAGE):
                continue
            try:
                data.decode("utf-8")
            except UnicodeDecodeError:
                out.append(f"{D}: {os.path.relpath(full, root)} is neither text nor a PNG, JPEG, GIF or WebP image")
            if len(data) >= 256 * 1024:
                out.append(f"{D}: {os.path.relpath(full, root)} is {len(data)} bytes, want under 256 KiB")
    if count > 512:
        out.append(f"{D}: the plugin holds {count} files, want 512 or fewer")
    commands = []
    hooks = load(os.path.join(plugin, "hooks/hooks.json"))
    for groups in (hooks.get("hooks") or {}).values() if isinstance(hooks, dict) else []:
        for g in groups if isinstance(groups, list) else []:
            for h in (g.get("hooks") or []) if isinstance(g, dict) else []:
                commands.append(("hooks.json", [h.get("command")] + list(h.get("args") or [])))
    mcp = load(os.path.join(plugin, ".mcp.json"))
    for sname, srv in (mcp.get("mcpServers") or {}).items() if isinstance(mcp, dict) else []:
        commands.append((f".mcp.json {sname}", [srv.get("command")] + list(srv.get("args") or [])))
    for where, words in commands:
        for w in map(str, words):
            other = sorted({v for v in re.findall(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)", w) if v != "CLAUDE_PLUGIN_ROOT"})
            if other:
                out.append(f"{D}: {where}: the command names {', '.join(other)}, want no variable but CLAUDE_PLUGIN_ROOT")
            if re.search(r"\$\(|`|[*?]", w) or ".." in w.split("/") or w in ("-c", "-e"):
                out.append(f"{D}: {where}: {w!r} is a command substitution, a wildcard, a .. or an inline program")
    return out


def resolver_flaws(plugin, version):
    with tempfile.TemporaryDirectory() as t:
        bare, spy, echo = (os.path.join(t, d) for d in ("bare", "spy", "echo"))
        for d in (bare, spy, echo):
            os.mkdir(d)
        for tool in TOOLS:
            found = shutil.which(tool)
            if found:
                write_exe(os.path.join(bare, tool), f'#!/bin/sh\nexec {found} "$@"\n')
        ran = os.path.join(t, "uvx.ran")
        write_exe(os.path.join(spy, "uvx"), f'#!/bin/sh\nprintf \'%s\\n\' "$*" > "{ran}"\nexit 0\n')
        write_exe(os.path.join(echo, "lights-out-gates"), f'#!/bin/sh\nif [ "${{1:-}}" = version ]; then echo "lights-out-gates {version} (a spy)"; exit 0; fi\nprintf \'%s\\n\' "$*"\n')
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_PROJECT_DIR"}
        run = os.path.join(plugin, "scripts/run.sh")
        want = f"NO-GO: lights-out — lights-out-gates {version} not found"
        for path in (f"{spy}:{bare}", bare):
            r = subprocess.run([shutil.which("sh"), run, "--light", "STAGED=1"], env=dict(env, PATH=path), stdin=subprocess.DEVNULL, capture_output=True, text=True)
            said = (r.stdout + r.stderr).strip()
            if os.path.exists(ran):
                args = open(ran, encoding="utf-8").read().split()
                os.remove(ran)
                if f"lights-out-gates=={version}" not in args or args[-2:] != ["--light", "STAGED=1"]:
                    return [f"run.sh: with a uvx and no lights-out-gates it ran uvx {' '.join(args)!r}, want lights-out-gates=={version} and the arguments"]
            elif r.returncode != 1 or not said.startswith(want):
                return [f"run.sh: no lights-out-gates{'' if path == bare else ', a uvx'}: exit {r.returncode}, {said!r}, want uvx at {version} or exit 1 and {want!r}"]
        project = os.path.join(t, "the project")
        r = subprocess.run([shutil.which("sh"), run, "mcp"], env=dict(env, PATH=f"{echo}:{bare}", CLAUDE_PROJECT_DIR=project), stdin=subprocess.DEVNULL, capture_output=True, text=True)
        if r.stdout.strip() != f"mcp --repo {project}":
            return [f"run.sh: a bare mcp with CLAUDE_PROJECT_DIR set reached lights-out-gates as {r.stdout.strip()!r}"]
    return []


def write_exe(path, text):
    with open(path, "w", encoding="utf-8") as h:
        h.write(text)
    os.chmod(path, 0o755)


def gemini_flaws(root):
    manifest = load(os.path.join(root, GEMINI, "gemini-extension.json")) or {}
    return manifest_flaws(manifest, wrapper_version(root), "gemini-extension.json")


def manifest_flaws(manifest, wrapper, where):
    name, version = manifest.get("name"), manifest.get("version")
    out = []
    if not (isinstance(name, str) and NAME.match(name)):
        out.append(f"{where}: name {name!r} is not letters, digits and dashes (Gemini CLI refuses it)")
    if not (isinstance(version, str) and SEMVER.match(version)):
        out.append(f"{where}: version {version!r} is not semver (gemini extensions validate warns)")
    elif version != wrapper:
        out.append(f"{where}: version is {version}, the wrapper's version= is {wrapper} (docs/adr/0155 §1)")
    return out


def archive_flaws(archive, root):
    try:
        with tarfile.open(archive, "r:gz") as tf:
            files = {m.name.removeprefix("./"): tf.extractfile(m).read() for m in tf.getmembers() if m.isfile()}
    except (OSError, tarfile.TarError) as error:
        return [f"{ASSET}: it does not open as a .tar.gz: {error}"]
    want = {w[len(GEMINI) + 1:] for w in git(root, "ls-tree", "-r", "--name-only", "HEAD", GEMINI).decode().split()}
    out = []
    if "gemini-extension.json" not in files:
        out.append(f"{ASSET}: gemini-extension.json is not at its root")
    else:
        try:
            out += manifest_flaws(json.loads(files["gemini-extension.json"]), wrapper_version(root), f"{ASSET}'s gemini-extension.json")
        except ValueError as error:
            out.append(f"{ASSET}: its gemini-extension.json is not JSON: {error}")
    out += [f"{ASSET}: {GEMINI}/{n} is not at its root" for n in sorted(want - set(files))]
    out += [f"{ASSET}: it holds {n}, which {GEMINI} at HEAD does not" for n in sorted(set(files) - want)]
    out += [f"{ASSET}: its {n} differs from {GEMINI}/{n} at HEAD" for n in sorted(want & set(files)) if files[n] != git(root, "show", f"HEAD:{GEMINI}/{n}")]
    return out


def live(r):
    # what a run executes: the text an echo prints (a dry run shows commands) is not run
    return re.sub(r"""\becho\s+("(?:[^"\\]|\\.)*"|'[^']*')""", "echo", str(r or ""))


def release_flaws(workflow):
    runs = [live(s.get("run")) for s in ((workflow.get("jobs") or {}).get("release") or {}).get("steps") or []]
    out = []
    if not any(f"sh {SCRIPT}" in r for r in runs):
        out.append(f"{PKG}: job release does not build the Gemini CLI extension with {SCRIPT} (docs/adr/0155 §1)")
    for line in [l for r in runs for l in r.splitlines() if "gh release create" in l] or [""]:
        assets = re.findall(r"\S+\.(?:tar\.gz|tgz|zip|whl)\b", line)
        if len(assets) != 1 or not assets[0].strip('"').endswith("/" + ASSET):
            out.append(f"{PKG}: job release: gh release create attaches {assets or 'nothing'}, want exactly one asset, {ASSET} (docs/adr/0155 §1)")
    return out


def check(root):
    out = directory_flaws(root) + resolver_flaws(os.path.join(root, PLUGIN), plugin_version(root)) + gemini_flaws(root)
    with tempfile.TemporaryDirectory() as t:
        r = subprocess.run(["sh", SCRIPT, os.path.join(t, ASSET)], cwd=root, capture_output=True, text=True)
        out += [f"{SCRIPT} failed: {r.stderr.strip()[:200]}"] if r.returncode else archive_flaws(os.path.join(t, ASSET), root)
    return out + release_flaws(yaml.safe_load(open(os.path.join(root, PKG), encoding="utf-8")))


def edit(p, fn):
    if p.endswith(".json"):
        d = load(p)
        fn(d)
        text = json.dumps(d, indent=2)
    else:
        text = fn(open(p, encoding="utf-8").read())
    with open(p, "w", encoding="utf-8") as h:
        h.write(text)


def square_png(w, h):
    import struct, zlib
    raw = b"".join(b"\0" + b"\0\0\0\xff" * w for _ in range(h))
    chunk = lambda k, d: struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def plant_archive(root, out, mode):
    names = git(root, "ls-tree", "-r", "--name-only", "HEAD", GEMINI).decode().split()
    with tarfile.open(out, "w:gz") as tf:
        for full in names:
            n = full[len(GEMINI) + 1:]
            if mode == "short" and n == "scripts/run.sh":
                continue
            data = git(root, "show", f"HEAD:{full}")
            info = tarfile.TarInfo(("lights-out-gemini/" if mode == "nested" else "") + n)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))


RUN = "plugins/lights-out/scripts/run.sh"
UVX = 'if command -v uvx >/dev/null 2>&1; then\n  exec uvx --quiet --from "lights-out-gates==$version" lights-out-gates "$@"\nfi\n'


def without_uvx(s):
    # the owner's one commit at submission time (docs/adr/0155 §2)
    return s.replace(UVX, "", 1)
TREE = [  # (what is planted, the file under the copy, its change, the words the flaw must hold)
    ("an author email", PLUGIN + "/.claude-plugin/plugin.json", lambda d: d["author"].update(email="someone@example.invalid"), "author has an email"),
    ("an owner email", MARKET, lambda d: d["owner"].update(email="someone@example.invalid"), "owner has an email"),
    ("no license", PLUGIN + "/.claude-plugin/plugin.json", lambda d: d.pop("license"), "has no license"),
    ("no icon", PLUGIN + "/.claude-plugin/plugin.json", lambda d: d.pop("icon"), "ICON_MISSING"),
    ("a short README", PLUGIN + "/README.md", lambda s: "# lights-out\n\nGates in the session.\n\n    " + "word " * 60 + "\n", "words outside code blocks"),
    ("a server argument with CLAUDE_PROJECT_DIR", PLUGIN + "/.mcp.json", lambda d: d["mcpServers"]["lights-out"]["args"].extend(["--repo", "${CLAUDE_PROJECT_DIR}"]), "names CLAUDE_PROJECT_DIR"),
    ("an inline program in the hook", PLUGIN + "/hooks/hooks.json", lambda d: next(iter(d["hooks"].values()))[0]["hooks"][0].update(command="sh", args=["-c", "true"]), "inline program"),
    ("an underscore in the Gemini name", GEMINI + "/gemini-extension.json", lambda d: d.update(name="lights_out_gemini"), "letters, digits and dashes"),
    ("a Gemini version that is not semver", GEMINI + "/gemini-extension.json", lambda d: d.update(version="1.2"), "not semver"),
    ("another wrapper version", "lights-out", lambda s: re.sub(r"(?m)^version=.*$", "version=0.0.0", s), "the wrapper's version= is 0.0.0"),
]


def selftest(root):
    failed = []
    with tempfile.TemporaryDirectory() as t:
        for what, rel, change, want in TREE:
            c = os.path.join(t, re.sub(r"\W+", "-", what))
            for part in ("plugins", ".claude-plugin"):
                shutil.copytree(os.path.join(root, part), os.path.join(c, part), symlinks=True)
            shutil.copy(os.path.join(root, "lights-out"), c)
            edit(os.path.join(c, rel), change)
            got = "\n".join(directory_flaws(c) + gemini_flaws(c))
            if want not in got:
                failed.append(f"it cannot fail: {what} -> [{got[:160]}]")
        c = os.path.join(t, "files")
        shutil.copytree(os.path.join(root, PLUGIN), os.path.join(c, PLUGIN))
        with open(os.path.join(c, PLUGIN, "assets/icon.png"), "wb") as h:
            h.write(square_png(512, 256))
        open(os.path.join(c, PLUGIN, ".DS_Store"), "wb").close()
        os.symlink("README.md", os.path.join(c, PLUGIN, "link.md"))
        with open(os.path.join(c, PLUGIN, "blob.bin"), "wb") as h:
            h.write(b"\xff\xfe\x00" * 90000)
        got = "\n".join(directory_flaws(c))
        for want in ("want square", "system file", "symbolic link", "neither text nor", "want under 256 KiB"):
            if want not in got:
                failed.append(f"it cannot fail: the planted files lack {want!r} -> [{got[:160]}]")
        version = plugin_version(root)
        c = os.path.join(t, "owner")
        shutil.copytree(os.path.join(root, PLUGIN), c)
        if UVX in open(os.path.join(c, "scripts/run.sh"), encoding="utf-8").read():
            edit(os.path.join(c, "scripts/run.sh"), without_uvx)
            got = resolver_flaws(c, version)
            if got:
                failed.append(f"the owner's one commit, run.sh without uvx, fails: {got[0]}")
        for what, change in (("a run.sh whose uvx pins no version", lambda s: s.replace('"lights-out-gates==$version"', "lights-out-gates", 1)),
                             ("a run.sh that drops CLAUDE_PROJECT_DIR", lambda s: s.replace('  set -- mcp --repo "$CLAUDE_PROJECT_DIR"\n', "  :\n", 1))):
            c = os.path.join(t, re.sub(r"\W+", "-", what))
            shutil.copytree(os.path.join(root, PLUGIN), c)
            before = open(os.path.join(c, "scripts/run.sh"), encoding="utf-8").read()
            edit(os.path.join(c, "scripts/run.sh"), change)
            if open(os.path.join(c, "scripts/run.sh"), encoding="utf-8").read() == before or not resolver_flaws(c, version):
                failed.append(f"it cannot fail: {what}")
        for mode in ("nested", "short"):
            out = os.path.join(t, f"{mode}.tar.gz")
            plant_archive(root, out, mode)
            if not archive_flaws(out, root):
                failed.append(f"it cannot fail: an archive that is {mode}")
        good = yaml.safe_load(open(os.path.join(root, PKG), encoding="utf-8"))
        for what, change in (("release does not build the asset", lambda s: s.replace(f"sh {SCRIPT}", "true")),
                             ("release attaches no asset", lambda s: s.replace(f' "$RUNNER_TEMP/{ASSET}"', "")),
                             ("release attaches a second asset", lambda s: s.replace(f' "$RUNNER_TEMP/{ASSET}"', f' "$RUNNER_TEMP/{ASSET}" dist/extra.whl'))):
            d = copy.deepcopy(good)
            steps = d["jobs"]["release"]["steps"]
            for s in steps:
                if "run" in s:
                    s["run"] = change(s["run"])
            if not release_flaws(d):
                failed.append(f"it cannot fail: {what}")
    return failed


if __name__ == "__main__":
    root, mode = sys.argv[1], sys.argv[2]
    if mode == "version":
        print(plugin_version(root))
    else:
        print("\n".join(check(root) if mode == "check" else selftest(root)))
