"""MODEL_PROVIDER=local and ./go local-model, written from docs/adr/0158
(§1, §2, §6, §7, §8, §11), never from the implementation.

Kept in ci/tests/: they name the suggested model and a vendor's files, which
core/tests may not (ci/model-free.sh).
"""

import contextlib
import importlib.util
import io
import json
import os
import re
import subprocess  # nosec B404 - the scripts under test
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from core import local_model, spend

REPO = Path(__file__).resolve().parents[2]
PROVIDERS = json.loads((REPO / "profiles" / "providers.json").read_text(encoding="utf-8"))["providers"]
LOCAL = PROVIDERS["local"]
SUGGESTED = "muse-glimmer-1.5:30b"
GIB = 2**30
# What the engine's machine holds, on a Mac: ./go's suggestion for podman.
ENGINE = 6 * GIB


def env_file(path):
    lines = (REPO / path).read_text(encoding="utf-8").splitlines()
    return dict(ln.split("=", 1) for ln in lines if re.match(r"^[A-Z_][A-Z0-9_]*=", ln))


# The facts as core/hardware.sh writes them.
def mac(ram_gib=None, arch="arm64"):
    ram = f"RAM_BYTES={ram_gib * GIB}\n" if ram_gib else ""
    return f"OS=Darwin\nARCH={arch}\n{ram}ENGINE_BYTES={ENGINE}\n"


def linux(nvidia_mib=None, amd_bytes=None):
    gpu = f"NVIDIA_MIB={nvidia_mib}\n" if nvidia_mib else ""
    gpu += f"AMD_BYTES={amd_bytes}\n" if amd_bytes else ""
    return f"OS=Linux\nARCH=x86_64\nRAM_BYTES={64 * GIB}\n{gpu}ENGINE_BYTES={64 * GIB}\n"


class Verdict(unittest.TestCase):
    """§6: one line, GO or NO-GO; "fits" is one GPU >= 24 GB or Apple unified >= 48 GB."""

    def judge(self, facts, fits):
        rc, line, _ = local_model.verdict(facts, PROVIDERS)
        self.assertEqual(len(line.splitlines()), 1, line)
        if fits:
            self.assertEqual(rc, 0, line)
            self.assertTrue(line.startswith(f"GO: local-model — {SUGGESTED} fits"), line)
        else:
            self.assertEqual(rc, 1, line)
            self.assertTrue(line.startswith("NO-GO: local-model — "), line)
        return line

    def test_apple_unified_memory(self):
        for gib, fits in ((16, False), (32, False), (36, False), (48, True), (64, True)):
            with self.subTest(gib=gib):
                line = self.judge(mac(gib), fits)
                if not fits:
                    self.assertTrue(line.endswith("use a cloud provider"), line)

    def test_one_gpu(self):
        # MiB as nvidia-smi reports 16 and 24 GB cards, bytes as amdgpu does.
        for facts, fits in ((linux(16376), False), (linux(24564), True), (linux(23028), True),
                            (linux(amd_bytes=25753026560), True), (linux(amd_bytes=17163091968), False)):
            with self.subTest(facts=facts):
                line = self.judge(facts, fits)
                if not fits:
                    self.assertTrue(line.endswith("use a cloud provider"), line)

    def test_what_cannot_fit_or_be_read_says_so_and_names_the_cloud(self):
        for what, facts, said in (("no GPU on Linux", linux(), "GPU"),
                                  ("an Intel Mac", mac(64, arch="x86_64"), "GPU"),
                                  ("unreadable memory", mac(), "read"),
                                  ("nothing but the system", "OS=Linux\nARCH=x86_64\n", "read")):
            with self.subTest(what=what):
                line = self.judge(facts, False)
                self.assertIn(said, line)
                self.assertTrue(line.endswith("use a cloud provider"), line)

    def test_empty_facts_say_to_run_the_command(self):
        for facts in ("", "\n"):
            self.assertIn("./go local-model", self.judge(facts, False))


class Command(unittest.TestCase):
    """§6: the subtraction on stderr, one line on stdout."""

    def run_main(self, facts):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = local_model.main({"LIGHTS_OUT_HARDWARE": facts}, str(REPO / "profiles" / "providers.json"))
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), 1, out.getvalue())
        self.assertEqual(rc, 0 if lines[0].startswith("GO: ") else 1, lines[0])
        self.assertNotIn("\x1b", out.getvalue() + err.getvalue())
        return lines[0], [ln.removeprefix("local-model:").strip() for ln in err.getvalue().splitlines()]

    def test_the_subtraction_is_on_stderr(self):
        # 48 GiB is 51.5 GB: less 22 resident and the engine's 6.4 is 23.1. 36 GiB leaves 10.2.
        # A 24,564 MiB card is 25.8 GB: less 22 is 3.8.
        for facts, left in ((mac(48), r"23(\.1)? GB"), (mac(36), r"10(\.2)? GB"), (linux(24564), r"(3\.8|4) GB")):
            with self.subTest(facts=facts):
                line, said = self.run_main(facts)
                sums = [s for s in said if re.search(r" [-−] 22 GB\b.* = " + left, s)]
                self.assertTrue(sums, said)
                self.assertNotIn(" = ", line)

    def test_a_go_says_what_to_do(self):
        line, said = self.run_main(linux(24564))
        self.assertTrue(line.startswith("GO: "), line)
        text = "\n".join(said)
        self.assertIn("Apache 2.0", text)
        self.assertIn("19 GB", text)
        for source in LOCAL["hardware"]["sources"]:
            self.assertIn(source, text)
        for wanted in ("MODEL_PROVIDER=local", f"MODEL={SUGGESTED}", "AGENT_HARNESS=claude-code", "DECIDE=structured"):
            self.assertIn(wanted, said, "one .env line each")
        self.assertTrue([s for s in said if re.fullmatch(r"LOCAL_MODEL_URL=http://\S+", s)], said)


class Entry(unittest.TestCase):
    """§6: one model, and profiles/providers.json holds it and what it needs."""

    def test_the_local_entry(self):
        self.assertEqual(LOCAL["default_model"], SUGGESTED)
        need = LOCAL["hardware"]
        self.assertEqual((need["gpu_gb"], need["unified_gb"], need["resident_gb"]), (24, 48, 22))
        self.assertEqual((need["download_gb"], need["license"]), (19, "Apache 2.0"))
        self.assertIn(SUGGESTED, need["download"])
        self.assertTrue(need["sources"])
        for source in need["sources"]:
            self.assertTrue(source.startswith("https://"), source)
        self.assertRegex(need["checked"], r"^\d{4}-\d{2}-\d{2}$")

    def test_the_suggested_id_is_the_entrys(self):
        other = dict(PROVIDERS, local=dict(LOCAL, default_model="another-model:7b"))
        _, line, more = local_model.verdict(linux(24564), other)
        self.assertIn("another-model:7b fits", line)
        self.assertNotIn(SUGGESTED, line)
        self.assertIn("MODEL=another-model:7b", [m.strip() for m in more])


class Hardware(unittest.TestCase):
    """§6: core/hardware.sh only reads, KEY=VALUE, at most 30 lines; stubs stand for the host."""

    def read(self, stubs, drm=(), **env):
        with tempfile.TemporaryDirectory() as td:
            bindir = Path(td) / "bin"
            bindir.mkdir()
            for name, body in stubs.items():
                (bindir / name).write_text("#!/bin/sh\n" + body + "\n")
                (bindir / name).chmod(0o755)
            for n, size in enumerate(drm):
                card = Path(td) / "drm" / f"card{n}" / "device"
                card.mkdir(parents=True)
                (card / "mem_info_vram_total").write_text(f"{size}\n")
            done = subprocess.run(["/bin/sh", str(REPO / "core" / "hardware.sh")], capture_output=True, text=True,
                                  timeout=10, check=False,
                                  env={"PATH": f"{bindir}:/usr/bin:/bin", "DRM_DIR": str(Path(td) / "drm"), **env})
        self.assertEqual(done.returncode, 0, done.stderr)
        lines = done.stdout.splitlines()
        for line in lines:
            self.assertRegex(line, r"^[A-Z_]+=.+$")
        return done.stdout, dict(line.split("=", 1) for line in lines)

    def test_a_mac_under_rosetta(self):
        text, got = self.read({
            "uname": 'case "$1" in -s) echo Darwin ;; -m) echo x86_64 ;; esac',
            "sysctl": f'case "$2" in hw.optional.arm64) echo 1 ;; hw.memsize) echo {48 * GIB} ;; *) exit 1 ;; esac',
            "nvidia-smi": "exit 127",
            "podman": f'case "$*" in *.Host.MemTotal*) echo {ENGINE} ;; *) exit 1 ;; esac',
        })
        self.assertEqual(got, {"OS": "Darwin", "ARCH": "arm64", "RAM_BYTES": str(48 * GIB), "ENGINE_BYTES": str(ENGINE)})
        rc, line, _ = local_model.verdict(text, PROVIDERS)
        self.assertEqual(rc, 0, line)

    def test_linux_takes_the_largest_card_never_the_sum(self):
        # 12 and 16 GB make 28: a sum would fit, the largest alone does not.
        text, got = self.read({
            "uname": 'case "$1" in -s) echo Linux ;; -m) echo x86_64 ;; esac',
            "sysctl": "exit 1",
            "nvidia-smi": "printf '12288\\n16376\\n'",
            "docker": 'case "$*" in *"{{.MemTotal}}"*) echo 8000000000 ;; *) echo "no such field" >&2; exit 1 ;; esac',
        }, drm=(8 * GIB,), CONTAINER_ENGINE="docker")
        self.assertEqual((got["OS"], got["ARCH"]), ("Linux", "x86_64"))
        self.assertEqual((got["NVIDIA_MIB"], got["AMD_BYTES"]), ("16376", str(8 * GIB)))
        self.assertEqual(got["ENGINE_BYTES"], "8000000000")
        rc, line, _ = local_model.verdict(text, PROVIDERS)
        self.assertEqual(rc, 1, line)

    def test_a_figure_the_host_does_not_give_has_no_line(self):
        # nvidia-smi without its driver says so on stdout and exits 9.
        _, got = self.read({
            "uname": 'case "$1" in -s) echo Linux ;; -m) echo x86_64 ;; esac',
            "sysctl": "exit 1",
            "nvidia-smi": 'echo "NVIDIA-SMI has failed because it could not communicate with the NVIDIA driver."; exit 9',
            "podman": 'echo "cannot connect" >&2; exit 125',
        })
        # On Linux the memory is the host's own /proc/meminfo; elsewhere there is none to read.
        ram = {"RAM_BYTES"} if Path("/proc/meminfo").exists() else set()
        self.assertEqual(set(got), {"OS", "ARCH"} | ram, got)

    def test_it_stays_within_thirty_lines(self):
        self.assertLessEqual(len((REPO / "core" / "hardware.sh").read_text(encoding="utf-8").splitlines()), 30)


class Agreement(unittest.TestCase):
    """§1, §2, Conformance: one name, one variable, one harness, everywhere."""

    def test_the_provider(self):
        self.assertEqual((LOCAL["harnesses"], LOCAL["default_harness"]), (["claude-code"], "claude-code"))
        self.assertEqual((LOCAL["env_var"], LOCAL["url_var"]), ("", "LOCAL_MODEL_URL"))
        self.assertRegex(LOCAL["url_example"], r"^http://[^/@]+$")
        self.assertTrue((REPO / LOCAL["check"]).is_file(), LOCAL["check"])

    def test_the_conformance_file(self):
        found = sorted(str(p.relative_to(REPO)) for p in REPO.glob("adapters/*/conformance.local.env"))
        self.assertEqual(found, ["adapters/claude-code/conformance.local.env"])
        got = env_file(found[0])
        self.assertEqual(set(got), {"PROVIDER", "MODEL", "KEY_VAR", "THINKING_PATH", "EGRESS", "URL_VAR"})
        self.assertEqual((got["PROVIDER"], got["URL_VAR"], got["KEY_VAR"], got["EGRESS"], got["MODEL"]),
                         ("local", LOCAL["url_var"], "LOCAL_MODEL_TOKEN", "egress:3129", SUGGESTED))

    def test_the_thinking_map(self):
        got = env_file("adapters/claude-code/thinking.env")
        self.assertEqual([got.get(f"LOCAL_{x}") for x in ("LOW", "MEDIUM", "HIGH")], ["low", "medium", "high"])

    def test_env_example_has_both_variables_and_no_value(self):
        got = env_file(".env.example")
        self.assertEqual((got.get("LOCAL_MODEL_URL"), got.get("LOCAL_MODEL_TOKEN")), ("", ""))

    def test_the_console_wizard(self):
        for path in ("console/src/06-hive-wizard.js", "console/index.html"):
            with self.subTest(path=path):
                text = (REPO / path).read_text(encoding="utf-8")
                block = re.search(r"const HIVE_PROVIDERS = \{\n(.*?)\n\};", text, re.S).group(1)
                entry = re.search(r"^\s*local:\s*\{(.*)\},?$", block, re.M)
                self.assertIsNotNone(entry, block)
                got = dict(re.findall(r'(\w+):\s*"([^"]*)"', entry.group(1)))
                self.assertEqual((got.get("harness"), got.get("urlVar"), got.get("envVar")),
                                 (LOCAL["default_harness"], LOCAL["url_var"], ""))


class CommittedCostAndLimits(unittest.TestCase):
    """§7, §8: the committed price table and role files."""

    def test_local_is_unmetered(self):
        prices, unread = spend.load_prices(str(REPO / "profiles" / "prices.json"))
        self.assertIsNone(unread)
        stopped = {"harness": "claude-code", "provider": "local", "model": "any:1b", "replayed": False}
        self.assertEqual(spend.cost(stopped, prices, "2027-01-02"), (0, None))
        self.assertEqual(spend.cost_basis(stopped, prices, "2027-01-02"), "unmetered")

    def test_the_coding_roles_get_an_hour_and_keep_their_token_budget(self):
        for role in ("dev-worker", "architect", "test-reviewer"):
            with self.subTest(role=role):
                keys = spend.role_keys(str(REPO / "roles" / role / "role.env"))
                self.assertEqual(spend.role_limit(keys, "TIMEOUT_S", "local"), 3600)
                self.assertEqual(spend.role_limit(keys, "TIMEOUT_S", "anthropic"), int(keys["TIMEOUT_S"]))
                self.assertEqual(spend.token_budget(keys, "local"), int(keys["TOKEN_BUDGET"]))


class Wrapper(unittest.TestCase):
    """§11: lights-out passes the two variables by name, and its doctor names the address."""

    URL = "http://sentinel-address.invalid:1"
    TOKEN = "sentinel-token-value"

    def wrapper(self, *args, **env):
        with tempfile.TemporaryDirectory() as td:
            engine, log = Path(td) / "podman", Path(td) / "calls"
            engine.write_text('#!/bin/sh\nfor a; do printf "%s\\n" "$a" >> "$STUB_LOG"; done\n'
                              'case "$1" in version) echo 5.0 ;; image) echo 1.0 ;; esac\n')
            engine.chmod(0o755)
            done = subprocess.run(
                ["/bin/sh", str(REPO / "lights-out"), *args], cwd=td, capture_output=True, text=True, timeout=10,
                check=False, env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": td, "STUB_LOG": str(log),
                                  "CONTAINER_ENGINE": str(engine), "LIGHTS_OUT_OUT": str(Path(td) / "out"), **env})
            return done, log.read_text().splitlines() if log.exists() else []

    def test_the_two_variables_travel_by_name(self):
        done, argv = self.wrapper("triage", "ALERT=alert.json", PROFILE="l1", MODEL_PROVIDER="local",
                                  MODEL=SUGGESTED, LOCAL_MODEL_URL=self.URL, LOCAL_MODEL_TOKEN=self.TOKEN)
        self.assertEqual(done.returncode, 0, done.stderr)
        named = {b for a, b in zip(argv, argv[1:]) if a == "-e"}
        self.assertLessEqual({"LOCAL_MODEL_URL", "LOCAL_MODEL_TOKEN"}, named, argv)
        self.assertFalse([a for a in argv if "sentinel" in a], "a value on the command line")

    def test_doctor_wants_the_address_not_a_key(self):
        done, _ = self.wrapper("doctor", PROFILE="l1", MODEL_PROVIDER="local", GEMINI_API_KEY="k")
        self.assertEqual((done.returncode, done.stdout.strip()), (1, "NO-GO: doctor — key"), done.stderr)
        self.assertIn("LOCAL_MODEL_URL", done.stderr)
        done, _ = self.wrapper("doctor", PROFILE="l1", MODEL_PROVIDER="local", LOCAL_MODEL_URL=self.URL)
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "GO: doctor"), done.stderr)
        self.assertNotIn("sentinel", done.stdout + done.stderr)


class Doctor(unittest.TestCase):
    """§4: `./go doctor` asks the server from a container, on `local` only."""

    def doctor(self, env_file, engine_run):
        """doctor.sh --level l1 in a tree with ENV_FILE as its .env and a stub engine."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for part in ("ci", "core", "workbench", "profiles", "adapters"):
                (root / part).symlink_to(REPO / part)
            (root / ".env").write_text(env_file, encoding="utf-8")
            engine = root / "docker"
            engine.write_text(f'#!/bin/sh\ncase "$1" in run) shift; printf "%s " "$@" >> "{root}/ran"; {engine_run} ;; esac\n',
                              encoding="utf-8")
            engine.chmod(0o755)
            env = {k: v for k, v in os.environ.items()
                   if k not in ("WORKLOAD_CONTRACT", "PROFILE") and not k.startswith("LOCAL_MODEL")}
            env.update(PATH=f"{root}:{env['PATH']}", CONTAINER_ENGINE="docker", NO_COLOR="1")
            got = subprocess.run(["sh", "core/doctor.sh", "--level", "l1"], cwd=root, env=env, capture_output=True,
                                 text=True, check=False)
            ran = (root / "ran").read_text(encoding="utf-8") if (root / "ran").exists() else ""
        line = next((ln for ln in got.stderr.splitlines() if ln.split()[1:2] == ["model"]), "")
        return got, line, ran

    SET = ("MODEL_PROVIDER=local\nMODEL=m:1\nAGENT_HARNESS=claude-code\nDECIDE=structured\n"
           "LOCAL_MODEL_URL=http://localhost:1\nLOCAL_MODEL_TOKEN=tok-1\n")

    def test_what_the_server_says_is_shown(self):
        got, line, ran = self.doctor(self.SET, "echo 'a server at h:1, m:1'")
        self.assertIn("ok, a server at h:1, m:1", line, got.stderr)
        self.assertNotIn("model", got.stdout)
        # docker needs the host's name; the token goes by name, never on a command line.
        self.assertIn("--add-host host.containers.internal:host-gateway", ran)
        self.assertNotIn("tok-1", ran + got.stderr + got.stdout)

    def test_a_refusal_fails_with_its_own_line(self):
        got, line, _ = self.doctor(self.SET, "echo 'local model: no model server answers' >&2; exit 1")
        self.assertIn("FAIL, local model: no model server answers", line, got.stderr)
        self.assertEqual(got.returncode, 1)
        self.assertRegex(got.stdout, r"\ANO-GO: doctor — .*model.*\n\Z")

    def test_the_settings_local_cannot_run_with(self):
        for name, value, said in (("AGENT_HARNESS", "codex", "AGENT_HARNESS=claude-code"),
                                  ("DECIDE", "gemini-decision", "DECIDE=structured")):
            env_file = re.sub(rf"(?m)^{name}=.*$", f"{name}={value}", self.SET)
            got, line, ran = self.doctor(env_file, "echo asked")
            self.assertIn("FAIL", line, got.stderr)
            self.assertIn(said, line)
            self.assertEqual(ran, "", "nothing is asked of the server")


class Decide(unittest.TestCase):
    """§2, §8: DECIDE=structured on `local`, with LiteLLM's answer scripted."""

    def asked(self, provider, env):
        calls = []

        def completion(**kw):
            calls.append(kw)
            message = types.SimpleNamespace(content='{"q": {"p_yes": 0.9}}')
            return types.SimpleNamespace(choices=[types.SimpleNamespace(message=message)], usage=None, model="m:1")

        class Refusal(RuntimeError):
            pass

        routes = {"local": ("openai/m:1", "http://h:1/v1")}
        model = types.SimpleNamespace(
            BadProvider=Refusal, NoKey=Refusal, NoModel=Refusal, ThinkingMapMissing=Refusal,
            provider_from_env=lambda: (provider, "m:1", "local"), thinking_map=lambda p, level: level,
            litellm_route=lambda p, m: routes.get(p, (f"{p}/{m}", None)))
        spec = importlib.util.spec_from_file_location("structured_decide", REPO / "adapters/structured/decide.py")
        decide = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(decide)
        request = '{"input": "x", "questions": {"q": {"type": "yes_no", "instructions": "y?"}}}'
        fakes = {"litellm": types.SimpleNamespace(completion=completion),
                 "lights_out_adk": types.SimpleNamespace(model=model), "lights_out_adk.model": model}
        clean = {k: v for k, v in os.environ.items() if k not in ("DECIDE_TIMEOUT_S", "MODEL_BASE_URL")}
        out = io.StringIO()
        with mock.patch.dict(sys.modules, fakes), mock.patch.dict(os.environ, {**clean, **env}, clear=True), \
                mock.patch.object(sys, "stdin", io.StringIO(request)), contextlib.redirect_stdout(out):
            self.assertEqual(decide.main(), 0)
        self.assertEqual(json.loads(out.getvalue())["provider"], provider)
        return calls[0]

    def test_it_asks_the_users_server_and_waits_ten_minutes(self):
        call = self.asked("local", {})
        self.assertEqual((call["model"], call["api_base"], call["timeout"]), ("openai/m:1", "http://h:1/v1", 600))
        self.assertEqual(self.asked("local", {"DECIDE_TIMEOUT_S": "30"})["timeout"], 30)

    def test_another_provider_keeps_its_wait_and_its_own_address(self):
        call = self.asked("zai", {})
        self.assertEqual((call["model"], call["api_base"], call["timeout"]), ("zai/m:1", None, 120))



if __name__ == "__main__":
    unittest.main()
