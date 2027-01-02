# SPDX-License-Identifier: Apache-2.0
"""core-toolchain (docs/adr/0042 §2, §4): where a workload's declared command
runs. core/toolchain.sh keeps the two functions its callers source and calls
this module (docs/adr/0084, amendment A3):

    python3 -P -m core.gates.toolchain preflight   # where, or the NO-GO reason; exit 0 or 1
    python3 -P -m core.gates.toolchain run CMD     # CMD's exit code, or 125

`preflight` checks the form of TOOLCHAIN_IMAGE (the workload's contract), the
socket an engine form needs and the plane half a compose form needs, and
prints where the command will run: the text a gate puts on its GO line
(docs/adr/0042 §3), also written to $GATES_OUT/toolchain.where for `make
gates`' own line. `run` runs CMD, one `sh -c` line, with MUTATION_LINES
carried into CMD's environment and nothing of lights-out's (docs/adr/0042,
amendment 2026-12-30): the engine forms pass the gate's environment to
docker-compose only, never to the container, and write `$` as `$$` in the
compose file they generate; the workbench form keeps the names KEEP and
KEEP_PREFIXES list, never a credential-shaped one, and of git's
environment-scoped config only its safe.directory entries. CMD's stdout
is the caller's stdout (a gate captures it: the runner's one JSON line), its
stderr passes through, and the exit is CMD's -- or 125, with one
"toolchain:" line on stderr, when the form is malformed or an image build
failed. It never prints a contract line: a caller captures or redirects its
stdout, where a contract line would be lost.

Three forms of TOOLCHAIN_IMAGE:
  workbench            in this container, in-process, no engine: from
                       $WORKLOAD/$WORKLOAD_TEST_ROOT, with uv and npm caches
                       under .crew/cache/ of the caller's directory and the
                       repository's venv outside its tree.
                       UV_PYTHON_DOWNLOADS=never: a Python the workbench lacks
                       fails loudly instead of being downloaded. Not a
                       sandbox: CMD shares the gate's container and files.
                       Under
                       TOOLCHAIN_ISOLATE=1 (core/steps/ci.sh: the tower never
                       runs a PR's tests in its own container) it is the image
                       form below on the workbench image.
  compose:<service>    a profile-test service of the contract's compose
                       fragment, built and run under its own project name, in
                       the image's own working directory, torn down after.
  <image reference>    a throwaway image built through compose from an inline
                       Containerfile -- FROM <ref>, COPY . /work -- so nothing
                       of the host is bind-mounted (the compose client sends
                       the context over the socket) and CMD cannot write into
                       the clone. Named volumes keep the uv and npm caches.
The two engine forms need the socket ./go mounts; for gates, init and
mutation-baseline it is optional (docs/adr/0042 §4), so its absence is a
NO-GO naming it, never a silent in-process run. Each image build is apart
from its run: `run --build` would put the build's log on stdout, where the
caller reads the runner's line.
"""

import os
import re
import shutil
import stat
import sys
import tempfile
import zlib

from core.gates import DEVNULL, PIPE, NoGo, proc

PROJECT = "lo-toolchain"
IMAGE_REF = r"[a-z0-9]([a-z0-9._/-]*[a-z0-9])?(:[A-Za-z0-9._-]+)?(@sha256:[0-9a-f]{64})?"


def form(image):
    """workbench, compose or image, from TOOLCHAIN_IMAGE; NoGo naming the value otherwise."""
    if not image:
        raise NoGo("TOOLCHAIN_IMAGE is empty (docs/adr/0042 §2)")
    if image == "workbench":
        return "workbench"
    if image == "compose:":
        raise NoGo("TOOLCHAIN_IMAGE=compose: names no service")
    if image.startswith("compose:"):
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", image[len("compose:"):]):
            raise NoGo("TOOLCHAIN_IMAGE=%s is not compose:<service>" % image)
        return "compose"
    if re.fullmatch(IMAGE_REF, image):
        return "image"
    raise NoGo("TOOLCHAIN_IMAGE=%s is none of workbench, compose:<service> or an image reference" % image)


def socket_path(env):
    """The engine socket ./go mounted (DOCKER_HOST, unix:// or a path), or ''."""
    sock = env.get("DOCKER_HOST") or ""
    if sock.startswith("unix://"):
        sock = sock[len("unix://"):]
    try:
        return sock if sock and stat.S_ISSOCK(os.stat(sock).st_mode) else ""
    except OSError:
        return ""


def need(env, key):
    if not env.get(key):
        raise NoGo("%s not set; run this via ./go, not directly" % key)
    return env[key]


def preflight(env):
    """Where the command will run, written to $GATES_OUT/toolchain.where; NoGo
    on a contract error."""
    need(env, "WORKLOAD")
    image = env.get("TOOLCHAIN_IMAGE", "")
    kind = form(image)
    where = image
    if kind == "workbench":
        where = "workbench (isolated)" if env.get("TOOLCHAIN_ISOLATE") == "1" else "workbench"
        if where != "workbench":
            need(env, "WORKBENCH_IMAGE")
    out = env.get("GATES_OUT")
    if out and os.path.isdir(out):
        with open(os.path.join(out, "toolchain.where"), "w", encoding="utf-8") as fh:
            fh.write(where + "\n")
    if where == "workbench":
        return where
    if not socket_path(env):
        raise NoGo("in %s: the engine socket is not available and %s" % (where, {
            "workbench": "TOOLCHAIN_ISOLATE=1 needs the engine",
            "compose": "the compose form needs the engine; run with podman or docker up, or set TOOLCHAIN_IMAGE=workbench",
            "image": "an image needs the engine; run with podman or docker up, or set TOOLCHAIN_IMAGE=workbench "
                     "(with the lights-out wrapper: init --engine, docs/adr/0143 §1)",
        }[kind]))
    if kind == "compose" and not os.path.isfile(os.path.join(need(env, "WORKLOAD_CONTRACT"), "compose.yaml")):
        raise NoGo("in %s: %s has no compose.yaml; the compose form needs the plane half of the contract "
                   "(docs/adr/0042 §7)" % (image, env["WORKLOAD_CONTRACT"]))
    return where


# What the workbench form keeps of the gate's environment (docs/adr/0042,
# amendment 2026-12-30): exact names, then families by prefix. Where each
# comes from is in the amendment.
KEEP = frozenset((
    # The process: POSIX.1-2017 chapter 8, with USER and LANGUAGE.
    "PATH", "HOME", "USER", "LOGNAME", "TERM", "TMPDIR", "TZ", "LANG", "LANGUAGE",
    # The network: what podman passes into a container from the host
    # (podman-run(1), --http-proxy), and the trust stores of OpenSSL,
    # requests and curl.
    "HTTP_PROXY", "HTTPS_PROXY", "FTP_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "ftp_proxy", "no_proxy",
    "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE",
    # The CI marker every CI service sets.
    "CI",
    # The workbench and gates images' own ENV, lights-out's and git's aside.
    "DEBIAN_FRONTEND",
    # The stacks' homes and caches (stacks/).
    "JAVA_HOME", "MAVEN_OPTS", "GRADLE_USER_HOME", "GOPATH", "GOROOT", "GOCACHE", "GOMODCACHE", "GOFLAGS",
    "GOPROXY", "CARGO_HOME", "RUSTUP_HOME", "GEM_HOME", "GEM_PATH", "COMPOSER_HOME",
))
KEEP_PREFIXES = ("LC_", "PYTHON", "PIP_", "UV_", "NODE_", "npm_config_", "NPM_CONFIG_", "DOTNET_")
CREDENTIAL = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL")


def credential(name):
    """True for a name that looks like a credential, kept family or not."""
    upper = name.upper()
    return bool(CREDENTIAL.search(upper)) or "AUTH" in upper.split("_")


def git_safe_directories(env):
    """The safe.directory entries of git's environment-scoped config
    (GIT_CONFIG_COUNT, GIT_CONFIG_KEY_<n>, GIT_CONFIG_VALUE_<n>), renumbered
    from 0; nothing when there are none."""
    try:
        count = int(env.get("GIT_CONFIG_COUNT", "0"))
    except ValueError:
        count = 0
    values = [env.get("GIT_CONFIG_VALUE_%d" % i, "") for i in range(count)
              if env.get("GIT_CONFIG_KEY_%d" % i, "").lower() == "safe.directory"]
    out = {}
    for i, value in enumerate(values):
        out["GIT_CONFIG_KEY_%d" % i] = "safe.directory"
        out["GIT_CONFIG_VALUE_%d" % i] = value
    if values:
        out["GIT_CONFIG_COUNT"] = str(len(values))
    return out


def workbench_env(env, cache):
    """CMD's environment in the workbench form: the kept names of ENV that
    do not look like a credential, git's safe.directory entries, then the
    toolchain's own settings."""
    run_env = {k: v for k, v in env.items() if (k in KEEP or k.startswith(KEEP_PREFIXES)) and not credential(k)}
    run_env.update(git_safe_directories(env))
    run_env.update(MUTATION_LINES=env.get("MUTATION_LINES", ""), UV_PYTHON_DOWNLOADS="never", UV_LINK_MODE="copy",
                   UV_CACHE_DIR=cache + "/uv", UV_PROJECT_ENVIRONMENT=venv_dir(cache, env["WORKLOAD"]),
                   npm_config_cache=cache + "/npm", NO_COLOR="1")
    return run_env


def venv_dir(cache, workload):
    """The workload's venv under the cache, one per workload, outside its tree."""
    return "%s/venv/%d" % (cache, zlib.crc32(os.path.realpath(workload).encode()))


# Runners written in Python need python3 (java, kotlin, dotnet, php, ruby,
# rust, swift): installed with apt when the image lacks it; without apt or
# root the build goes on and the runner names what is missing (docs/adr/
# 0143 §3).
PYTHON3_LAYER = ("RUN command -v python3 >/dev/null 2>&1 || { command -v apt-get >/dev/null 2>&1 "
                 "&& apt-get update -qq && apt-get install -y -qq --no-install-recommends python3 >/dev/null "
                 "&& rm -rf /var/lib/apt/lists/*; } || true\n")


# A command that starts with `corepack pnpm` runs scripts that call `pnpm` by
# its name: corepack's shims go on PATH, in the throwaway image only
# (docs/adr/0160 §3). Without corepack or root the build goes on.
COREPACK_LAYER = "RUN command -v corepack >/dev/null 2>&1 && corepack enable || true\n"


def runners_need_python(contract):
    """True when the contract's runners/ hold a .py file."""
    runners = os.path.join(contract or "", "runners")
    if not contract or not os.path.isdir(runners):
        return False
    return any(f.endswith(".py") for _, _, files in os.walk(runners) for f in files)


def literal(value):
    """VALUE as compose reads it literally: every `$` doubled, so compose
    interpolates nothing of its own environment, the gate's, into it."""
    return value.replace("$", "$$")


def image_files(ref, context, containerfile, test_root, mutation_lines, python3=False, corepack=False):
    """(Containerfile, compose.yaml) of the throwaway image: build context the
    workload's root, nothing of the host mounted, the caches named volumes."""
    context, containerfile, test_root, mutation_lines = map(literal, (context, containerfile, test_root,
                                                                      mutation_lines))
    cf = "FROM %s\n%s%sCOPY . /work\nWORKDIR /work\n" % (
        ref, PYTHON3_LAYER if python3 else "", COREPACK_LAYER if corepack else "")
    compose = """services:
  toolchain:
    build:
      context: %s
      dockerfile: %s
    working_dir: /work/%s
    environment:
      MUTATION_LINES: %s
      UV_LINK_MODE: copy
      NO_COLOR: "1"
    volumes:
      - lo-toolchain-uv:/root/.cache/uv
      - lo-toolchain-npm:/root/.npm
volumes:
  lo-toolchain-uv: {}
  lo-toolchain-npm: {}
""" % (context, containerfile, test_root, mutation_lines)
    return cf, compose


def compose(env, *args, **kw):
    return proc(["docker-compose", *args], env=env, **kw).returncode


def say(line):
    print("toolchain: " + line, file=sys.stderr, flush=True)


def build_context(workload, contract, dest):
    """The image's build context: what git tracks or would track under the
    workload, plus the contract directory, copied into DEST. A repository's
    own .dockerignore (".*", say) is for its app's image: it must not drop
    the runners from the toolchain's (docs/adr/0143 §3). Not a git work
    tree: the workload's root, as before."""
    workload = os.path.realpath(workload)
    got = proc(["git", "-C", workload, "ls-files", "-z", "-c", "-o", "--exclude-standard"],
               stdout=PIPE, stderr=DEVNULL)
    if got.returncode != 0:
        return workload
    paths = [p for p in got.stdout.decode("utf-8", "surrogateescape").split("\0") if p]
    rel = os.path.relpath(os.path.realpath(contract), workload) if contract else ""
    if rel and rel != "." and not rel.startswith(".."):
        for root, _, files in os.walk(os.path.join(workload, rel)):
            paths += [os.path.relpath(os.path.join(root, f), workload) for f in files]
    for path in dict.fromkeys(paths):
        if path in (".dockerignore", ".containerignore"):
            continue
        src, dst = os.path.join(workload, path), os.path.join(dest, path)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if os.path.islink(src):
            os.symlink(os.readlink(src), dst)
        elif os.path.isdir(src):  # a submodule
            shutil.copytree(src, dst, symlinks=True, dirs_exist_ok=True)
        elif os.path.isfile(src):
            shutil.copy2(src, dst)
    return dest


def image_run(ref, cmd, env, stdout):
    tc = tempfile.mkdtemp()
    try:
        workload = os.path.realpath(env["WORKLOAD"])
        context = build_context(workload, env.get("WORKLOAD_CONTRACT", ""), os.path.join(tc, "context"))
        cf, yaml = image_files(ref, context, tc + "/Containerfile",
                               env.get("WORKLOAD_TEST_ROOT", ""), env.get("MUTATION_LINES", ""),
                               python3=runners_need_python(env.get("WORKLOAD_CONTRACT", "")),
                               corepack=bool(re.search(r"(^|[\s\"'])corepack\s", cmd)))
        for name, text in (("Containerfile", cf), ("compose.yaml", yaml)):
            with open(os.path.join(tc, name), "w", encoding="utf-8") as fh:
                fh.write(text)
        files = ("-p", PROJECT, "-f", tc + "/compose.yaml")
        if compose(env, *files, "build", "toolchain", stdin=DEVNULL, stdout=2) != 0:
            say("the image build on %s failed" % ref)
            return 125
        rc = compose(env, *files, "run", "--rm", "-T", "toolchain", "sh", "-c", cmd, stdin=DEVNULL, stdout=stdout)
        compose(env, *files, "down", "--remove-orphans", stdin=DEVNULL, stdout=DEVNULL, stderr=DEVNULL)
        return rc
    finally:
        shutil.rmtree(tc, ignore_errors=True)


def run(cmd, env, stdout=None):
    """CMD where TOOLCHAIN_IMAGE says: its exit code, or 125 when the toolchain failed."""
    try:
        kind = form(env.get("TOOLCHAIN_IMAGE", ""))
    except NoGo as no:
        say(no.reason)
        return 125
    if kind == "workbench" and env.get("TOOLCHAIN_ISOLATE") == "1":
        return image_run(env.get("WORKBENCH_IMAGE", ""), cmd, env, stdout)
    if kind == "image":
        return image_run(env["TOOLCHAIN_IMAGE"], cmd, env, stdout)
    if kind == "compose":
        svc = env["TOOLCHAIN_IMAGE"][len("compose:"):]
        test = ("-p", PROJECT, "--profile", "test")
        if compose(env, *test, "build", svc, stdin=DEVNULL, stdout=2) != 0:
            say("the %s image build failed" % svc)
            return 125
        rc = compose(env, *test, "run", "--rm", "-T", "-e", "MUTATION_LINES=" + env.get("MUTATION_LINES", ""), svc,
                     "sh", "-c", cmd, stdin=DEVNULL, stdout=stdout)
        compose(env, *test, "down", "-v", "--remove-orphans", stdin=DEVNULL, stdout=DEVNULL, stderr=DEVNULL)
        return rc
    cache = os.path.join(os.getcwd(), ".crew/cache")
    for d in ("uv", "npm", "venv"):
        os.makedirs(os.path.join(cache, d), exist_ok=True)
    where = os.path.join(env["WORKLOAD"], env.get("WORKLOAD_TEST_ROOT", ""))
    if not os.path.isdir(where):
        say("%s is not a directory: the workload's test root (WORKLOAD_TEST_ROOT)" % where)
        return 125
    return proc(["sh", "-c", cmd], cwd=where, env=workbench_env(env, cache), stdout=stdout).returncode


def main(argv):
    env = dict(os.environ)
    # core/toolchain.sh put this checkout on PYTHONPATH to import this module;
    # CMD gets the caller's PYTHONPATH back, never lights-out's core/. The one
    # entry it added is dropped wherever it sits: something that wraps every
    # Python process (a coverage hook, docs/adr/0076) may have put itself first.
    root = os.path.realpath(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    parts = env.get("PYTHONPATH", "").split(":")
    at = next((i for i, p in enumerate(parts) if p and os.path.realpath(p) == root), None)
    if at is not None:
        del parts[at]
        if any(parts):
            env["PYTHONPATH"] = ":".join(parts)
        else:
            del env["PYTHONPATH"]
    if argv[:1] == ["preflight"]:
        try:
            print(preflight(env))
            return 0
        except NoGo as no:
            print(no.reason)
            return 1
    if len(argv) == 2 and argv[0] == "run":
        return run(argv[1], env)
    say("usage: python3 -m core.gates.toolchain preflight | run CMD")
    return 125


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
