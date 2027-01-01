"""Unit tests for core/init_plane.py and plane hooks in core/init.py (ADR 0100).

Strictly vendor-free and app-free: tests only generic container build files,
contract outputs, and workload keys without naming delivery/flag/code-host
vendors or bundled workloads.
"""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path

from core import init
from core import init_plane
from core.tests.gitrepo import Repo

ROOT = Path(__file__).resolve().parents[2]


def _make_python_repo(root: Path, container_name: str | None = None, container_text: str = "") -> None:
    (root / "pyproject.toml").write_text(
        '[project]\nname = "svc"\nversion = "0.1.0"\nrequires-python = ">=3.12"\n',
        encoding="utf-8",
    )
    (root / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    (root / "svc").mkdir(parents=True, exist_ok=True)
    (root / "svc" / "__init__.py").write_text("def ok(): return True\n", encoding="utf-8")
    (root / "tests").mkdir(parents=True, exist_ok=True)
    (root / "tests" / "test_svc.py").write_text("def test_ok(): assert True\n", encoding="utf-8")
    if container_name is not None:
        (root / container_name).write_text(container_text, encoding="utf-8")


class DetectContainerTest(unittest.TestCase):
    def test_returns_none_when_no_container_file_at_root(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "sub").mkdir()
            (root / "sub" / "Dockerfile").write_text("FROM python:3.13-slim\n", encoding="utf-8")
            self.assertIsNone(init_plane.detect_container(root))

    def test_prefers_containerfile_over_dockerfile(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Containerfile").write_text("FROM python:3.13-slim\nEXPOSE 5000\n", encoding="utf-8")
            (root / "Dockerfile").write_text("FROM node:24\nEXPOSE 3000\n", encoding="utf-8")
            info = init_plane.detect_container(root)
            self.assertIsNotNone(info)
            self.assertEqual(info["dockerfile"], "Containerfile")
            self.assertEqual(info["port"], 5000)

    def test_uses_dockerfile_when_containerfile_absent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Dockerfile").write_text("FROM node:24\nEXPOSE 3000/tcp 9090\n", encoding="utf-8")
            info = init_plane.detect_container(root)
            self.assertIsNotNone(info)
            self.assertEqual(info["dockerfile"], "Dockerfile")
            self.assertEqual(info["port"], 3000)
            self.assertTrue(info["port_explicit"])

    def test_defaults_port_to_8000_and_never_fabricates_healthz(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Containerfile").write_text("FROM python:3.13-slim\nEXPOSE $PORT\n", encoding="utf-8")
            info = init_plane.detect_container(root)
            self.assertIsNotNone(info)
            self.assertEqual(info["port"], 8000)
            self.assertFalse(info["port_explicit"])
            self.assertEqual(info["health_probe"], "tcp:8000")
            self.assertIsNone(info["health_path"])

    def test_extracts_healthcheck_http_paths_across_forms(self) -> None:
        cases = [
            (
                "shell_curl",
                "FROM python:3.13-slim\nEXPOSE 4000\nHEALTHCHECK --interval=5s CMD curl -f http://localhost:4000/health || exit 1\n",
                4000,
                "http:/health",
                "/health",
            ),
            (
                "exec_json",
                'FROM node:24\nEXPOSE 3000\nHEALTHCHECK CMD ["curl", "-fsS", "http://127.0.0.1:3000/readyz"]\n',
                3000,
                "http:/readyz",
                "/readyz",
            ),
            (
                "line_continuation",
                "FROM python:3.13-slim\nEXPOSE 8080\nHEALTHCHECK CMD \\\n  wget -q --spider http://localhost:8080/ok || exit 1\n",
                8080,
                "http:/ok",
                "/ok",
            ),
            (
                "root_url_without_slash",
                "FROM python:3.13-slim\nEXPOSE 8000\nHEALTHCHECK CMD curl -f http://localhost:8000 || exit 1\n",
                8000,
                "http:/",
                "/",
            ),
        ]
        for label, content, want_port, want_probe, want_path in cases:
            with self.subTest(label=label), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / "Containerfile").write_text(content, encoding="utf-8")
                info = init_plane.detect_container(root)
                self.assertEqual(info["port"], want_port)
                self.assertEqual(info["health_probe"], want_probe)
                self.assertEqual(info["health_path"], want_path)

    def test_falls_back_to_honest_tcp_when_healthcheck_unclear_or_none(self) -> None:
        cases = [
            ("none", "FROM python:3.13-slim\nEXPOSE 7000\nHEALTHCHECK NONE\n", 7000),
            ("non_http", "FROM python:3.13-slim\nEXPOSE 5432\nHEALTHCHECK CMD pg_isready\n", 5432),
            ("shell_var", "FROM python:3.13-slim\nEXPOSE 3000\nHEALTHCHECK CMD curl -f http://localhost:3000/$PATH || exit 1\n", 3000),
            ("hash_char", "FROM python:3.13-slim\nEXPOSE 3000\nHEALTHCHECK CMD curl -f http://localhost:3000/ok#frag\n", 3000),
        ]
        for label, content, want_port in cases:
            with self.subTest(label=label), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / "Dockerfile").write_text(content, encoding="utf-8")
                info = init_plane.detect_container(root)
                self.assertEqual(info["health_probe"], f"tcp:{want_port}")
                self.assertIsNone(info["health_path"])

    def test_detects_runtime_and_test_stages(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Containerfile").write_text(
                "FROM --platform=$BUILDPLATFORM python:3.13-slim AS runtime\n"
                "FROM runtime AS test\n",
                encoding="utf-8",
            )
            info = init_plane.detect_container(root)
            self.assertTrue(info["has_runtime"])
            self.assertTrue(info["has_test"])

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Dockerfile").write_text("FROM node:24 AS builder\nFROM node:24-slim\n", encoding="utf-8")
            info = init_plane.detect_container(root)
            self.assertFalse(info["has_runtime"])
            self.assertFalse(info["has_test"])


class ExposeVariablesTest(unittest.TestCase):
    """docs/adr/0143 §6: `detect_container` resolves `$VAR`, `${VAR}` and
    `${VAR:-default}` in EXPOSE from the ENV and ARG defaults of the same stage
    and the stages it is built from, as the Dockerfile format defines. A
    variable it cannot resolve is not a port. Manifests and compose files are
    not read."""

    def detect(self, dockerfile: str, **files: str) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Dockerfile").write_text(dockerfile, encoding="utf-8")
            for name, text in files.items():
                path = root / name.replace("__", "/")
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            return init_plane.detect_container(root)

    def assert_port(self, info: dict, port: int) -> None:
        self.assertEqual(info["port"], port)
        self.assertTrue(info["port_explicit"])
        self.assertEqual(info["health_probe"], f"tcp:{port}")

    def assert_not_a_port(self, info: dict) -> None:
        self.assertEqual(info["port"], 8000)
        self.assertFalse(info["port_explicit"])
        self.assertEqual(info["health_probe"], "tcp:8000")

    def test_env_and_arg_defaults_in_every_form_of_reference(self) -> None:
        cases = {
            "ENV with =, $VAR": "FROM busybox\nENV PORT=9898\nEXPOSE $PORT\n",
            "ENV with =, ${VAR}": "FROM busybox\nENV PORT=9898\nEXPOSE ${PORT}\n",
            "ENV with a space (the older form)": "FROM busybox\nENV PORT 9898\nEXPOSE $PORT\n",
            "ENV in quotes": 'FROM busybox\nENV PORT="9898"\nEXPOSE ${PORT}\n',
            "ARG with a default": "FROM busybox\nARG PORT=9898\nEXPOSE $PORT\n",
            "ARG with a default in quotes": 'FROM busybox\nARG PORT="9898"\nEXPOSE ${PORT}\n',
            "with a protocol": "FROM busybox\nENV PORT=9898\nEXPOSE ${PORT}/tcp\n",
            "among other ports": "FROM busybox\nENV PORT=9898\nEXPOSE ${PORT} 9090\n",
            "ENV among others on one line": "FROM busybox\nENV A=1 PORT=9898 B=2\nEXPOSE $PORT\n",
        }
        for label, text in cases.items():
            with self.subTest(label):
                self.assert_port(self.detect(text), 9898)

    def test_the_default_form_uses_the_default_only_when_the_variable_has_none(self) -> None:
        self.assert_port(self.detect("FROM busybox\nEXPOSE ${PORT:-8080}\n"), 8080)
        self.assert_port(self.detect("FROM busybox\nENV PORT=9000\nEXPOSE ${PORT:-8080}\n"), 9000)
        self.assert_port(self.detect("FROM busybox\nARG PORT=9000\nEXPOSE ${PORT:-8080}\n"), 9000)

    def test_a_later_value_replaces_an_earlier_one_and_a_later_line_is_not_seen(self) -> None:
        self.assert_port(self.detect("FROM busybox\nENV PORT=1111\nENV PORT=9898\nEXPOSE $PORT\n"), 9898)
        self.assert_not_a_port(self.detect("FROM busybox\nEXPOSE $PORT\nENV PORT=9898\n"))

    def test_a_stage_sees_the_environment_of_the_stages_it_is_built_from(self) -> None:
        text = "FROM busybox AS base\nENV PORT=9898\nFROM base AS runtime\nEXPOSE $PORT\n"
        info = self.detect(text)
        self.assert_port(info, 9898)
        self.assertTrue(info["has_runtime"])

    def test_a_stage_it_is_not_built_from_does_not_count(self) -> None:
        text = "FROM busybox AS build\nENV PORT=1111\nFROM busybox AS runtime\nEXPOSE $PORT\n"
        self.assert_not_a_port(self.detect(text))
        text = "FROM busybox AS build\nENV PORT=1111\nFROM busybox AS runtime\nENV PORT=3333\nEXPOSE $PORT\n"
        self.assert_port(self.detect(text), 3333)

    def test_a_variable_it_cannot_resolve_is_not_a_port(self) -> None:
        cases = {
            "undefined": "FROM busybox\nEXPOSE $PORT\n",
            "undefined, braces": "FROM busybox\nEXPOSE ${PORT}\n",
            "an ARG with no default": "FROM busybox\nARG PORT\nEXPOSE $PORT\n",
            "a value that is not a number": "FROM busybox\nENV PORT=http\nEXPOSE $PORT\n",
            "a value out of range": "FROM busybox\nENV PORT=70000\nEXPOSE $PORT\n",
            "a value of zero": "FROM busybox\nENV PORT=0\nEXPOSE $PORT\n",
            "a value that is another variable, unresolved": "FROM busybox\nENV PORT=$OTHER\nEXPOSE $PORT\n",
        }
        for label, text in cases.items():
            with self.subTest(label):
                self.assert_not_a_port(self.detect(text))

    def test_a_literal_port_is_still_a_port_and_the_first_one_counts(self) -> None:
        self.assert_port(self.detect("FROM busybox\nENV PORT=9898\nEXPOSE 7000\nEXPOSE $PORT\n"), 7000)

    def test_manifests_and_compose_files_are_not_read(self) -> None:
        info = self.detect(
            "FROM busybox\nCMD [\"app\"]\n",
            **{
                "docker-compose.yml": 'services:\n  app:\n    ports:\n      - "5000:5000"\n',
                "k8s__deploy.yaml": "spec:\n  containers:\n    - ports:\n        - containerPort: 7000\n",
                "compose.yaml": 'services:\n  app:\n    ports: ["6000:6000"]\n',
            },
        )
        self.assert_not_a_port(info)

    def test_the_resolved_port_is_what_the_plane_half_is_drafted_with(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            out = Path(tmp) / "contract"
            root.mkdir()
            (root / "Dockerfile").write_text("FROM busybox\nENV PORT=9898\nEXPOSE ${PORT}\n", encoding="utf-8")
            info = init_plane.detect_container(root)
            keys = init_plane.draft_plane(root, out, info, {})
            self.assertEqual(keys["WORKLOAD_PORT"][0], "9898")
            self.assertEqual(keys["WORKLOAD_HEALTH_PROBE"][0], "tcp:9898")


class DraftPlaneTest(unittest.TestCase):
    def test_writes_all_plane_files_and_returns_inferred_keys(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            out = Path(tmp) / "contract"
            root.mkdir()
            (root / "Dockerfile").write_text(
                "FROM python:3.13-slim AS runtime\nEXPOSE 3000\nHEALTHCHECK CMD curl -f http://localhost:3000/health || exit 1\n",
                encoding="utf-8",
            )
            info = init_plane.detect_container(root)
            keys = init_plane.draft_plane(root, out, info, {})

            compose_text = (out / "compose.yaml").read_text(encoding="utf-8")
            self.assertIn("backend:", compose_text)
            self.assertIn("image: localhost:5050/lights-out-backend:${APP_TAG:-latest}", compose_text)
            self.assertIn("context: ${WORKLOAD}", compose_text)
            self.assertIn("dockerfile: Dockerfile", compose_text)
            self.assertIn("target: runtime", compose_text)
            self.assertIn("backend-canary:", compose_text)
            self.assertIn("image: ${CANARY_IMAGE:-localhost:5050/lights-out-backend:latest}", compose_text)
            self.assertIn('profiles: ["canary"]', compose_text)
            self.assertIn("backend-test:", compose_text)
            self.assertIn('profiles: ["test"]', compose_text)
            self.assertNotIn("target: test", compose_text)
            # backend-canary must have no build: section.
            canary_block = compose_text.split("backend-canary:")[1].split("backend-test:")[0]
            self.assertNotIn("build:", canary_block)

            flags_data = json.loads((out / "flags" / "flags.json").read_text(encoding="utf-8"))
            self.assertEqual(set(flags_data.get("flags", {})), {"release-freeze"})
            rf = flags_data["flags"]["release-freeze"]
            self.assertEqual(rf["variants"], {"on": True, "off": False})
            self.assertEqual(rf["defaultVariant"], "off")

            smoke = out / "smoke.sh"
            load = out / "load.sh"
            self.assertTrue(smoke.is_file())
            self.assertTrue(load.is_file())
            self.assertTrue(smoke.stat().st_mode & stat.S_IXUSR)
            self.assertTrue(load.stat().st_mode & stat.S_IXUSR)
            smoke_text = smoke.read_text(encoding="utf-8")
            self.assertIn("$APP_URL/health", smoke_text)
            self.assertIn("2??|3??", smoke_text)
            load_text = load.read_text(encoding="utf-8")
            self.assertIn("$APP_URL$WORKLOAD_SAMPLE_PATH", load_text)
            # A name lookup may take two seconds (docs/adr/0159 §6).
            for text in (smoke_text, load_text):
                self.assertIn("--connect-timeout 3 --max-time 3", text)

            self.assertEqual(keys["CANARY_VERSION"][0], "0.2.0-canary")
            self.assertEqual(keys["WORKLOAD_KILL_SWITCH"][0], "")
            self.assertEqual(keys["WORKLOAD_HEALTH_PROBE"][0], "http:/health")
            self.assertEqual(keys["WORKLOAD_SAMPLE_PATH"][0], "/")
            self.assertEqual(keys["WORKLOAD_PORT"][0], "3000")
            for k, (val, prov) in keys.items():
                self.assertTrue(prov.startswith("inferred:"), f"{k}: {prov}")
                self.assertNotIn("$", val)
                self.assertNotIn("#", val)

    def test_omits_workload_port_when_8000_and_omits_missing_targets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            out = Path(tmp) / "contract"
            root.mkdir()
            (root / "Containerfile").write_text("FROM python:3.13-slim\nEXPOSE 8000\n", encoding="utf-8")
            info = init_plane.detect_container(root)
            keys = init_plane.draft_plane(root, out, info, {})
            self.assertNotIn("WORKLOAD_PORT", keys)
            self.assertEqual(keys["WORKLOAD_HEALTH_PROBE"][0], "tcp:8000")
            compose_text = (out / "compose.yaml").read_text(encoding="utf-8")
            self.assertNotIn("target:", compose_text)
            self.assertIn("$APP_URL/", (out / "smoke.sh").read_text(encoding="utf-8"))

    def test_preserves_existing_plane_files_in_contract_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            out = Path(tmp) / "contract"
            root.mkdir()
            (out / "flags").mkdir(parents=True)
            (root / "Containerfile").write_text("FROM python:3.13-slim\nEXPOSE 8000\n", encoding="utf-8")
            (out / "compose.yaml").write_text("# custom compose\n", encoding="utf-8")
            (out / "flags" / "flags.json").write_text('{"flags": {"custom": {}}}\n', encoding="utf-8")
            (out / "smoke.sh").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            (out / "load.sh").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")

            info = init_plane.detect_container(root)
            init_plane.draft_plane(root, out, info, {})

            self.assertEqual((out / "compose.yaml").read_text(encoding="utf-8"), "# custom compose\n")
            self.assertEqual((out / "flags" / "flags.json").read_text(encoding="utf-8"), '{"flags": {"custom": {}}}\n')
            self.assertEqual((out / "smoke.sh").read_text(encoding="utf-8"), "#!/bin/sh\nexit 0\n")
            self.assertEqual((out / "load.sh").read_text(encoding="utf-8"), "#!/bin/sh\nexit 0\n")


class InitHooksTest(unittest.TestCase):
    def test_write_draft_with_dockerfile_drafts_plane_and_workload_env(self) -> None:
        stacks = Path(__file__).resolve().parents[2] / "stacks"
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            out = Path(tmp) / "out"
            repo.mkdir()
            _make_python_repo(repo, "Dockerfile", "FROM python:3.13-slim\nEXPOSE 5000\n")

            err = io.StringIO()
            with redirect_stderr(err):
                stack = init.write_draft(repo, out, stacks, "2026-11-24", "abc1234")
            self.assertEqual(stack, "python")
            self.assertTrue((out / "compose.yaml").is_file())
            self.assertTrue((out / "flags" / "flags.json").is_file())
            self.assertTrue((out / "smoke.sh").is_file())
            self.assertTrue((out / "load.sh").is_file())

            env_text = (out / "workload.env").read_text(encoding="utf-8")
            self.assertIn("CANARY_VERSION=0.2.0-canary\n", env_text)
            self.assertIn("WORKLOAD_KILL_SWITCH=\n", env_text)
            self.assertIn("WORKLOAD_HEALTH_PROBE=tcp:5000\n", env_text)
            self.assertIn("WORKLOAD_SAMPLE_PATH=/\n", env_text)
            self.assertIn("WORKLOAD_PORT=5000\n", env_text)
            self.assertIn("# Provenance, inferred:", env_text)

    def test_write_draft_without_container_file_stays_gates_only_with_stderr_note(self) -> None:
        stacks = Path(__file__).resolve().parents[2] / "stacks"
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            out = Path(tmp) / "out"
            repo.mkdir()
            _make_python_repo(repo)

            err = io.StringIO()
            with redirect_stderr(err):
                init.write_draft(repo, out, stacks, "2026-11-24", "abc1234")
            self.assertFalse((out / "compose.yaml").exists())
            self.assertFalse((out / "flags").exists())
            self.assertIn("gates half only", err.getvalue())
            env_text = (out / "workload.env").read_text(encoding="utf-8")
            self.assertNotIn("WORKLOAD_PORT=", env_text)
            self.assertNotIn("WORKLOAD_HEALTH_PROBE=", env_text)

    def test_render_workload_env_preserves_committed_plane_and_port(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            _make_python_repo(repo)
            d = init.infer(repo)
            plane = {
                "CANARY_VERSION": ("0.2.0-canary", "inferred: default"),
                "WORKLOAD_KILL_SWITCH": ("", "inferred: empty"),
                "WORKLOAD_HEALTH_PROBE": ("tcp:3000", "inferred: tcp"),
                "WORKLOAD_SAMPLE_PATH": ("/", "inferred: root"),
                "WORKLOAD_PORT": ("3000", "inferred: EXPOSE 3000"),
            }
            committed = {
                "CANARY_VERSION": "0.9.0-rc1",
                "WORKLOAD_KILL_SWITCH": "freeze-it",
                "WORKLOAD_SAMPLE_PATH": "/api",
                "WORKLOAD_HEALTH_PROBE": "http:/ready",
                "WORKLOAD_PORT": "9099",
            }
            out = init.render_workload_env(d, committed, "2026-11-24", "deadbeef", plane=plane)
            self.assertIn("CANARY_VERSION=0.9.0-rc1\n", out)
            self.assertIn("WORKLOAD_KILL_SWITCH=freeze-it\n", out)
            self.assertIn("WORKLOAD_SAMPLE_PATH=/api\n", out)
            self.assertIn("WORKLOAD_HEALTH_PROBE=http:/ready\n", out)
            self.assertIn("WORKLOAD_PORT=9099\n", out)
            self.assertIn("# Provenance, kept:", out)

    def test_render_workload_env_upgrades_empty_gates_only_committed_keys_when_plane_drafted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            _make_python_repo(repo)
            d = init.infer(repo)
            plane = {
                "CANARY_VERSION": ("0.2.0-canary", "inferred: default"),
                "WORKLOAD_KILL_SWITCH": ("", "inferred: empty"),
                "WORKLOAD_HEALTH_PROBE": ("tcp:3000", "inferred: tcp"),
                "WORKLOAD_SAMPLE_PATH": ("/", "inferred: root"),
                "WORKLOAD_PORT": ("3000", "inferred: EXPOSE 3000"),
            }
            committed = {
                "CANARY_VERSION": "",
                "WORKLOAD_KILL_SWITCH": "",
                "WORKLOAD_SAMPLE_PATH": "",
            }
            out = init.render_workload_env(d, committed, "2026-11-24", "deadbeef", plane=plane)
            self.assertIn("CANARY_VERSION=0.2.0-canary\n", out)
            self.assertIn("WORKLOAD_HEALTH_PROBE=tcp:3000\n", out)
            self.assertIn("WORKLOAD_SAMPLE_PATH=/\n", out)
            self.assertIn("WORKLOAD_PORT=3000\n", out)


# --- docs/adr/0146 §3: the files the Dockerfile copies and git does not hold ---


def _norm(paths):
    """The sources as a Dockerfile writes them, without a leading ./ or a
    trailing /: the ADR names the paths, not how each is spelled."""
    return [re.sub(r"^\./", "", p).rstrip("/") for p in paths]


class MissingInputsTest(unittest.TestCase):
    """docs/adr/0146 §3: init compares every COPY and ADD source of the
    Dockerfile with what git tracks. Sources from another stage or a URL, or
    with a variable, are left out. `missing_inputs(repo, dockerfile)` lists
    the sources git does not hold, in the Dockerfile's order, once each, and
    is empty when the repository is not a git work tree."""

    def missing(self, dockerfile, tracked=(), untracked=(), name="Dockerfile"):
        repo = Repo(self)
        files = {name: dockerfile}
        files.update({path: "x\n" for path in tracked})
        repo.commit(files, "initial")
        for path in untracked:
            full = os.path.join(repo.dir, path)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w", encoding="utf-8") as fh:
                fh.write("not in git\n")
        return _norm(init_plane.missing_inputs(Path(repo.dir), name))

    def check(self, cases):
        for label, (text, tracked, untracked, want) in cases.items():
            with self.subTest(label):
                self.assertEqual(self.missing(text, tracked, untracked), want)

    def test_a_source_git_holds_is_not_missing_and_one_it_does_not_is(self):
        self.check({
            "tracked": ("FROM scratch\nCOPY app.jar /app.jar\n", ["app.jar"], [], []),
            "not there at all": ("FROM scratch\nCOPY app.jar /app.jar\n", [], [], ["app.jar"]),
            "there, and git does not hold it": ("FROM scratch\nCOPY app.jar /app.jar\n", [], ["app.jar"], ["app.jar"]),
            "in a directory": ("FROM scratch\nCOPY target/app.jar /app.jar\n", ["pom.xml"], ["target/app.jar"], ["target/app.jar"]),
            "ADD, a local file": ("FROM scratch\nADD app.tar /opt/\n", [], ["app.tar"], ["app.tar"]),
            "ADD, a tracked local file": ("FROM scratch\nADD app.tar /opt/\n", ["app.tar"], [], []),
            "lower case": ("FROM scratch\ncopy app.jar /app.jar\n", [], [], ["app.jar"]),
            "a comment is not an instruction": ("FROM scratch\n# COPY ghost.jar /g\nCOPY app.jar /a\n", ["app.jar"], [], []),
            "no COPY at all": ("FROM scratch\nRUN true\n", [], [], []),
        })

    def test_the_ignored_build_output_is_the_case_it_is_for(self):
        repo = Repo(self)
        repo.commit({".gitignore": "target/\n", "pom.xml": "<project/>\n",
                     "Dockerfile": "FROM scratch\nCOPY target/app.jar /app.jar\n"}, "initial")
        os.makedirs(os.path.join(repo.dir, "target"))
        with open(os.path.join(repo.dir, "target", "app.jar"), "w", encoding="utf-8") as fh:
            fh.write("built before\n")
        self.assertEqual(_norm(init_plane.missing_inputs(Path(repo.dir), "Dockerfile")), ["target/app.jar"])

    def test_a_directory_is_missing_when_git_holds_nothing_in_it(self):
        self.check({
            "tracked files below it": ("FROM scratch\nCOPY src /src\n", ["src/a.txt"], [], []),
            "with a trailing slash": ("FROM scratch\nCOPY src/ /src/\n", ["src/a.txt"], [], []),
            "nested": ("FROM scratch\nCOPY a/b /b\n", ["a/b/c/d.txt"], [], []),
            "only untracked files below it": ("FROM scratch\nCOPY build /b\n", ["pom.xml"], ["build/x.jar"], ["build"]),
            "a directory that is not there": ("FROM scratch\nCOPY out/ /o/\n", ["pom.xml"], [], ["out"]),
        })

    def test_a_glob_is_missing_when_git_holds_nothing_it_matches(self):
        self.check({
            "matches a tracked file": ("FROM scratch\nCOPY target/*.war /w/\n", ["target/a.war"], [], []),
            "matches nothing": ("FROM scratch\nCOPY target/*.war /w/\n", ["pom.xml"], [], ["target/*.war"]),
            "matches only an untracked file": ("FROM scratch\nCOPY target/*.war /w/\n", ["pom.xml"], ["target/a.war"], ["target/*.war"]),
            "a question mark": ("FROM scratch\nCOPY app-?.jar /w/\n", ["app-1.jar"], [], []),
        })

    def test_dot_is_the_whole_context_and_is_never_missing(self):
        self.check({
            ".": ("FROM scratch\nCOPY . /app\n", ["pom.xml"], [], []),
            "./": ("FROM scratch\nCOPY ./ /srv/\n", ["pom.xml"], [], []),
            "ADD .": ("FROM scratch\nADD . /app\n", ["pom.xml"], [], []),
        })

    def test_every_source_of_one_instruction_counts(self):
        self.check({
            "one of three": ("FROM scratch\nCOPY a.txt b.txt c.txt /d/\n", ["a.txt", "c.txt"], [], ["b.txt"]),
            "two of three": ("FROM scratch\nCOPY a.txt b.txt c.txt /d/\n", ["c.txt"], [], ["a.txt", "b.txt"]),
            "the destination is not a source": ("FROM scratch\nCOPY a.txt /nowhere/in/git\n", ["a.txt"], [], []),
        })

    def test_the_flags_of_the_instruction_are_not_sources(self):
        self.check({
            "chown": ("FROM scratch\nCOPY --chown=1000:1000 missing.jar /m.jar\n", [], [], ["missing.jar"]),
            "chown and chmod": ("FROM scratch\nCOPY --chown=app:app --chmod=644 missing.jar /m.jar\n", [], [], ["missing.jar"]),
            "link": ("FROM scratch\nCOPY --link missing.jar /m.jar\n", [], [], ["missing.jar"]),
            "all three, and a tracked source": ("FROM scratch\nCOPY --chown=1:1 --chmod=755 --link app.jar /a.jar\n", ["app.jar"], [], []),
            "ADD with chown": ("FROM scratch\nADD --chown=1:1 missing.tar /m\n", [], [], ["missing.tar"]),
        })

    def test_the_json_form_names_its_sources_and_not_its_destination(self):
        self.check({
            "one source": ('FROM scratch\nCOPY ["missing.jar", "/m.jar"]\n', [], [], ["missing.jar"]),
            "tracked": ('FROM scratch\nCOPY ["app.jar", "/a.jar"]\n', ["app.jar"], [], []),
            "two sources": ('FROM scratch\nCOPY ["a.jar", "b.jar", "/dir/"]\n', ["a.jar"], [], ["b.jar"]),
            "a space in a name": ('FROM scratch\nCOPY ["has space.txt", "/x"]\n', [], [], ["has space.txt"]),
            "the destination alone is not missing": ('FROM scratch\nCOPY ["a.jar", "/not/in/git"]\n', ["a.jar"], [], []),
        })

    def test_lines_that_continue_are_one_instruction(self):
        self.check({
            "a backslash": ("FROM scratch\nCOPY a.jar \\\n    missing.jar \\\n    /dst/\n", ["a.jar"], [], ["missing.jar"]),
            "the source on the next line": ("FROM scratch\nCOPY \\\n  missing.jar \\\n  /m.jar\n", [], [], ["missing.jar"]),
        })

    def test_a_source_from_another_stage_is_left_out(self):
        self.check({
            "named stage": ("FROM scratch AS build\nFROM scratch\nCOPY --from=build /out/app /app\n", [], [], []),
            "numbered stage": ("FROM scratch\nFROM scratch\nCOPY --from=0 /x /y\n", [], [], []),
            "an image": ("FROM scratch\nCOPY --from=docker.io/library/busybox:1 /bin/busybox /b\n", [], [], []),
            "with other flags": ("FROM scratch\nCOPY --chown=1:1 --from=build /out /o\n", [], [], []),
            "next to a source of the context": (
                "FROM scratch AS build\nFROM scratch\nCOPY --from=build /out/app /app\nCOPY missing.jar /m\n", [], [], ["missing.jar"]),
        })

    def test_a_url_is_left_out(self):
        self.check({
            "https": ("FROM scratch\nADD https://example.invalid/x.tgz /x\n", [], [], []),
            "http": ("FROM scratch\nADD http://example.invalid/x.tgz /x\n", [], [], []),
            "next to a local source": ("FROM scratch\nADD https://example.invalid/x.tgz missing.tar /x/\n", [], [], ["missing.tar"]),
        })

    def test_a_source_with_a_variable_is_left_out(self):
        self.check({
            "$VAR": ("FROM scratch\nARG ARTIFACT\nCOPY $ARTIFACT /x\n", [], [], []),
            "${VAR}": ("FROM scratch\nARG DIR=out\nCOPY ${DIR}/x /x\n", [], [], []),
            "inside a name": ("FROM scratch\nARG NAME=app\nCOPY target/${NAME}.jar /x\n", [], [], []),
            "${VAR:-default}": ("FROM scratch\nCOPY ${DIST:-dist}/x /x\n", [], [], []),
            "next to a source of the context": ("FROM scratch\nCOPY $A missing.jar /x/\n", [], [], ["missing.jar"]),
        })

    def test_a_heredoc_is_not_a_path(self):
        self.check({
            "a file written inline": ("FROM scratch\nCOPY <<EOF /etc/app.conf\nport=1\nEOF\n", [], [], []),
            "with a dash": ("FROM scratch\nCOPY <<-EOT /etc/app.conf\n\tport=1\nEOT\n", [], [], []),
            "an instruction after it still counts": (
                "FROM scratch\nCOPY <<EOF /etc/app.conf\nport=1\nEOF\nCOPY missing.jar /m\n", [], [], ["missing.jar"]),
        })

    def test_a_line_inside_a_heredoc_is_not_an_instruction(self):
        self.check({
            "a COPY line in the body of a COPY": (
                "FROM scratch\nCOPY <<EOF /etc/app.conf\nCOPY not-a-path /x\nEOF\nCOPY missing.jar /m\n", [], [], ["missing.jar"]),
            "a COPY line in the body of a RUN": (
                "FROM scratch\nRUN <<EOF\nCOPY not-a-path /x\nEOF\nCOPY missing.jar /m\n", [], [], ["missing.jar"]),
        })

    def test_the_order_is_the_dockerfiles_and_each_path_comes_once(self):
        self.check({
            "order": ("FROM scratch\nCOPY z.txt /z\nCOPY a.txt /a\nCOPY m.txt /m\n", [], [], ["z.txt", "a.txt", "m.txt"]),
            "duplicates": ("FROM scratch\nCOPY z.txt /z\nCOPY a.txt /a\nCOPY z.txt /z2\nCOPY a.txt z.txt /d/\n", [], [], ["z.txt", "a.txt"]),
        })

    def test_a_containerfile_is_read_as_well(self):
        self.assertEqual(self.missing("FROM scratch\nCOPY missing.jar /m\n", name="Containerfile"), ["missing.jar"])

    def test_nothing_is_known_when_the_repository_is_not_a_git_work_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "Dockerfile").write_text("FROM scratch\nCOPY missing.jar /m\n", encoding="utf-8")
            self.assertEqual(init_plane.missing_inputs(Path(tmp), "Dockerfile"), [])


def _workloads_rules_refuse(workload_env_path):
    """What ci/workloads.sh's rule (a) says of a workload.env, by running the
    very Python block the script runs on it: "" when it accepts the file."""
    text = (ROOT / "ci" / "workloads.sh").read_text(encoding="utf-8")
    keys = re.search(r"^expected_keys='([^']*)'", text, re.M).group(1)
    block = re.search(r"python3 - \"\$f\" \"\$expected_keys\" <<'PY'\n(.*?)\nPY\n", text, re.S).group(1)
    got = subprocess.run([sys.executable, "-", str(workload_env_path), keys], input=block, capture_output=True,
                         text=True, check=False)
    return got.stdout.strip() or ("" if got.returncode == 0 else got.stderr.strip())


MAVEN_FILES = {
    "pom.xml": "<project><modelVersion>4.0.0</modelVersion></project>\n",
    "src/main/java/com/example/Calc.java": "package com.example;\nclass Calc {}\n",
    "src/test/java/com/example/CalcTest.java": "package com.example;\nclass CalcTest {}\n",
    ".gitignore": "target/\n",
}

PETSTORE_LIKE = (
    "FROM eclipse-temurin:21-jre\n"
    "COPY target/jetty-home /jetty\n"
    "COPY target/*.war /jetty/webapps/app.war\n"
    "EXPOSE 8080\n"
)

FAKE_MVN = """#!/bin/sh
printf '%s\\n' "$*" >> "$FAKE_LOG"
echo "[INFO] BUILD noise on stdout"
mkdir -p target/jetty-home
echo start > target/jetty-home/start.jar
echo war > target/app.war
exit "${FAKE_MVN_RC:-0}"
"""


class ImageInputsScriptDraftTest(unittest.TestCase):
    """docs/adr/0146 §3: when every missing source is under a target/
    directory, pom.xml is at the root and no service is selected, init drafts
    image-inputs.sh: the Maven build with its output on stderr, then a tar of
    the missing paths on stdout; with `sh ./mvnw` when the wrapper is
    tracked. Only plain path characters go into the script; any other source
    is named, not drafted. In every other case init prints one line with the
    missing paths and drafts nothing."""

    def draft(self, dockerfile, files=None, service=None, preexisting=None, tracked_extra=None, untracked=None):
        repo = Repo(self)
        tree = dict(MAVEN_FILES)
        tree["Dockerfile"] = dockerfile
        tree.update(files or {})
        repo.commit(tree, "initial")
        for rel, text in (untracked or {}).items():
            Path(repo.dir, rel).parent.mkdir(parents=True, exist_ok=True)
            Path(repo.dir, rel).write_text(text, encoding="utf-8")
        out = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, out, True)
        if preexisting is not None:
            (out / "image-inputs.sh").write_text(preexisting, encoding="utf-8")
            (out / "image-inputs.sh").chmod(0o640)
        err = io.StringIO()
        with redirect_stderr(err):
            init.write_draft(repo.dir, str(out), str(ROOT / "stacks"), "2026-12-21", "abc1234", service=service)
        return repo, out, err.getvalue()

    def lines(self, out):
        return [ln.strip() for ln in (out / "image-inputs.sh").read_text(encoding="utf-8").splitlines()]

    def test_maven_with_missing_build_output_drafts_the_script(self):
        _, out, _ = self.draft(PETSTORE_LIKE)
        self.assertTrue((out / "image-inputs.sh").is_file())
        self.assertTrue((out / "image-inputs.sh").stat().st_mode & stat.S_IXUSR, "the script is executable")
        lines = self.lines(out)
        self.assertIn("mvn -B -ntp -DskipTests package >&2", lines)
        self.assertIn("tar -cf - -- target/jetty-home target/*.war", lines)
        self.assertLess(lines.index("mvn -B -ntp -DskipTests package >&2"),
                        lines.index("tar -cf - -- target/jetty-home target/*.war"))

    def test_the_tracked_wrapper_is_run_with_sh(self):
        _, out, _ = self.draft(PETSTORE_LIKE, files={"mvnw": "#!/bin/sh\necho wrapper\n"})
        lines = self.lines(out)
        self.assertIn("sh ./mvnw -B -ntp -DskipTests package >&2", lines)
        self.assertNotIn("mvn -B -ntp -DskipTests package >&2", lines)
        self.assertIn("tar -cf - -- target/jetty-home target/*.war", lines)

    def test_a_wrapper_git_does_not_hold_is_not_the_wrapper(self):
        _, out, _ = self.draft(PETSTORE_LIKE, untracked={"mvnw": "#!/bin/sh\necho wrapper\n"})
        lines = self.lines(out)
        self.assertIn("mvn -B -ntp -DskipTests package >&2", lines)
        self.assertFalse([ln for ln in lines if "mvnw" in ln and not ln.startswith("#")], lines)

    def test_only_the_sources_that_git_misses_are_in_the_tar_and_in_the_dockerfiles_order(self):
        text = (
            "FROM scratch AS build\nFROM eclipse-temurin:21-jre\n"
            "COPY pom.xml /p/pom.xml\n"
            "COPY target/b.jar /b.jar\n"
            "COPY --from=build /out/x /x\n"
            "ADD https://example.invalid/y.tgz /y\n"
            "COPY target/a.jar /a.jar\n"
            "COPY target/b.jar /b2.jar\n"
        )
        _, out, _ = self.draft(text)
        self.assertIn("tar -cf - -- target/b.jar target/a.jar", self.lines(out))

    def run_script(self, repo, out, **extra):
        """The drafted script, from the repository's root, with a Maven of the test's own."""
        bindir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, bindir, True)
        (bindir / "mvn").write_text(FAKE_MVN, encoding="utf-8")
        (bindir / "mvn").chmod(0o755)
        log = bindir / "mvn.log"
        env = {"PATH": f"{bindir}{os.pathsep}{os.environ['PATH']}", "FAKE_LOG": str(log), **extra}
        got = subprocess.run(["sh", str(out / "image-inputs.sh")], cwd=repo.dir, env=env, capture_output=True, check=False)
        return got, log

    def test_the_script_writes_a_tar_of_the_build_output_and_only_that_on_stdout(self):
        repo, out, _ = self.draft(PETSTORE_LIKE)
        got, log = self.run_script(repo, out)
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertEqual(log.read_text(encoding="utf-8").splitlines(), ["-B -ntp -DskipTests package"])
        with tarfile.open(fileobj=io.BytesIO(got.stdout)) as tf:
            names = {m.name.rstrip("/") for m in tf.getmembers()}
        self.assertIn("target/jetty-home/start.jar", names)
        self.assertIn("target/app.war", names)
        self.assertIn(b"BUILD noise on stdout", got.stderr, "the build's own output goes to stderr")

    def test_a_build_that_fails_does_not_give_a_good_tar(self):
        repo, out, _ = self.draft(PETSTORE_LIKE)
        bindir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, bindir, True)
        (bindir / "mvn").write_text("#!/bin/sh\necho 'BUILD FAILURE' >&2\nexit 1\n", encoding="utf-8")
        (bindir / "mvn").chmod(0o755)
        got = subprocess.run(["sh", str(out / "image-inputs.sh")], cwd=repo.dir,
                             env={"PATH": f"{bindir}{os.pathsep}{os.environ['PATH']}"}, capture_output=True, check=False)
        self.assertNotEqual(got.returncode, 0)

    def test_the_wrapper_is_what_runs_when_it_is_tracked(self):
        repo, out, _ = self.draft(PETSTORE_LIKE, files={"mvnw": FAKE_MVN.replace("$FAKE_LOG", "$FAKE_WRAPPER_LOG")})
        wrapper_log = Path(tempfile.mkdtemp(), "wrapper.log")
        self.addCleanup(shutil.rmtree, wrapper_log.parent, True)
        got, mvn_log = self.run_script(repo, out, FAKE_WRAPPER_LOG=str(wrapper_log))
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertEqual(wrapper_log.read_text(encoding="utf-8").splitlines(), ["-B -ntp -DskipTests package"])
        self.assertFalse(mvn_log.exists(), "the Maven on PATH was called although the repository has a wrapper")

    def assert_no_script_and_one_line_naming(self, out, err, *paths):
        self.assertFalse((out / "image-inputs.sh").exists(), "a script was drafted")
        named = [ln for ln in err.splitlines() if paths[0] in ln]
        self.assertEqual(len(named), 1, err)
        for path in paths:
            self.assertIn(path, named[0])

    def test_nothing_is_drafted_for_a_repository_that_is_not_maven(self):
        repo = Repo(self)
        repo.commit({
            "pyproject.toml": '[project]\nname = "svc"\nversion = "0.1.0"\nrequires-python = ">=3.12"\n',
            "uv.lock": "version = 1\n",
            "svc/__init__.py": "def ok(): return True\n",
            "tests/test_svc.py": "def test_ok(): assert True\n",
            "Dockerfile": "FROM python:3.13-slim\nCOPY target/app.jar /app.jar\nEXPOSE 8000\n",
        }, "initial")
        out = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, out, True)
        err = io.StringIO()
        with redirect_stderr(err):
            init.write_draft(repo.dir, str(out), str(ROOT / "stacks"), "2026-12-21", "abc1234")
        self.assert_no_script_and_one_line_naming(out, err.getvalue(), "target/app.jar")

    def test_nothing_is_drafted_when_the_pom_is_not_at_the_root(self):
        repo = Repo(self)
        repo.commit({
            "pyproject.toml": '[project]\nname = "svc"\nversion = "0.1.0"\nrequires-python = ">=3.12"\n',
            "uv.lock": "version = 1\n",
            "svc/__init__.py": "def ok(): return True\n",
            "tests/test_svc.py": "def test_ok(): assert True\n",
            "java/pom.xml": "<project/>\n",
            "Dockerfile": "FROM python:3.13-slim\nCOPY java/target/app.jar /app.jar\nEXPOSE 8000\n",
        }, "initial")
        out = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, out, True)
        err = io.StringIO()
        with redirect_stderr(err):
            init.write_draft(repo.dir, str(out), str(ROOT / "stacks"), "2026-12-21", "abc1234")
        self.assert_no_script_and_one_line_naming(out, err.getvalue(), "java/target/app.jar")

    def test_nothing_is_drafted_for_gradle(self):
        repo = Repo(self)
        repo.commit({
            "build.gradle": "plugins { id 'java' }\n",
            "gradle.lockfile": "empty=\n",
            "src/main/java/App.java": "class App {}\n",
            "Dockerfile": "FROM eclipse-temurin:21-jre\nCOPY build/libs/app.jar /app.jar\nEXPOSE 8080\n",
        }, "initial")
        out = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, out, True)
        err = io.StringIO()
        with redirect_stderr(err):
            init.write_draft(repo.dir, str(out), str(ROOT / "stacks"), "2026-12-21", "abc1234")
        self.assert_no_script_and_one_line_naming(out, err.getvalue(), "build/libs/app.jar")

    def test_one_source_outside_target_drafts_nothing_and_names_every_missing_path(self):
        text = "FROM eclipse-temurin:21-jre\nCOPY target/app.jar /app.jar\nCOPY config/prod.yml /etc/prod.yml\nEXPOSE 8080\n"
        _, out, err = self.draft(text)
        self.assert_no_script_and_one_line_naming(out, err, "target/app.jar", "config/prod.yml")

    def test_a_service_selected_drafts_nothing_and_names_the_missing_paths(self):
        files = {"svc/pom.xml": "<project/>\n", "svc/src/main/java/App.java": "class App {}\n"}
        _, out, err = self.draft("FROM eclipse-temurin:21-jre\nCOPY target/app.jar /app.jar\nEXPOSE 8080\n",
                                 files=files, service="svc")
        self.assert_no_script_and_one_line_naming(out, err, "target/app.jar")

    def test_a_source_that_is_not_plain_is_named_and_not_drafted(self):
        hostile = {
            "a semicolon": "target/a;id",
            "an ampersand": "target/a&&id",
            "a pipe": "target/a|b.jar",
            "a redirect": "target/a>b.jar",
            "parentheses": "target/a(b).jar",
        }
        for label, name in hostile.items():
            with self.subTest(label):
                text = f"FROM eclipse-temurin:21-jre\nCOPY target/ok.jar /ok.jar\nCOPY {name} /x.jar\nEXPOSE 8080\n"
                _, out, err = self.draft(text)
                self.assert_no_script_and_one_line_naming(out, err, "target/ok.jar", name)

    def test_a_source_that_is_not_plain_in_the_json_form_is_named_and_not_drafted(self):
        hostile = {
            "a space": "target/a b.jar",
            "a backtick": "target/`id`.jar",
            "a quote": "target/a'b.jar",
            "a newline-free dollar paren": "target/$(id).jar",
        }
        for label, name in hostile.items():
            with self.subTest(label):
                text = ('FROM eclipse-temurin:21-jre\nCOPY target/ok.jar /ok.jar\n'
                        f'COPY ["{name}", "/x.jar"]\nEXPOSE 8080\n')
                _, out, err = self.draft(text)
                if (out / "image-inputs.sh").exists():
                    script = (out / "image-inputs.sh").read_text(encoding="utf-8")
                    for danger in ("$(", "`", "'"):
                        self.assertNotIn(danger, script, "a name that is not plain went into the script")
                else:
                    self.assertIn("target/ok.jar", err)

    def test_a_dollar_paren_name_never_goes_into_the_script(self):
        text = "FROM eclipse-temurin:21-jre\nCOPY target/app.jar /app.jar\nCOPY target/$(id).jar /x.jar\nEXPOSE 8080\n"
        _, out, err = self.draft(text)
        if (out / "image-inputs.sh").exists():
            script = (out / "image-inputs.sh").read_text(encoding="utf-8")
            self.assertNotIn("$(", script)
            self.assertNotIn("`", script)
        else:
            self.assertIn("target/app.jar", err)

    def test_a_source_that_starts_with_a_dash_is_not_drafted(self):
        text = 'FROM eclipse-temurin:21-jre\nCOPY target/ok.jar /ok.jar\nCOPY ["-rf", "/x"]\nEXPOSE 8080\n'
        _, out, err = self.draft(text)
        self.assert_no_script_and_one_line_naming(out, err, "target/ok.jar", "-rf")

    def test_a_script_the_contract_already_has_is_kept(self):
        mine = "#!/bin/sh\n# written by the owner\ntar -cf - -- target/mine\n"
        _, out, _ = self.draft(PETSTORE_LIKE, preexisting=mine)
        self.assertEqual((out / "image-inputs.sh").read_text(encoding="utf-8"), mine)
        self.assertEqual(stat.S_IMODE((out / "image-inputs.sh").stat().st_mode), 0o640)

    def test_a_script_the_contract_already_has_is_kept_when_nothing_is_missing(self):
        mine = "#!/bin/sh\n# written by the owner\n"
        _, out, _ = self.draft("FROM scratch\nCOPY pom.xml /pom.xml\nEXPOSE 8080\n", preexisting=mine)
        self.assertEqual((out / "image-inputs.sh").read_text(encoding="utf-8"), mine)

    def test_nothing_missing_nothing_drafted_and_nothing_said(self):
        _, out, err = self.draft("FROM scratch\nCOPY pom.xml /pom.xml\nCOPY src /src\nEXPOSE 8080\n")
        self.assertFalse((out / "image-inputs.sh").exists())
        self.assertNotIn("image-inputs", err)

    def test_the_drafted_workload_env_passes_the_rules_of_the_workloads_gate(self):
        for label, kw in {
            "with the script": {"dockerfile": PETSTORE_LIKE},
            "without it": {"dockerfile": "FROM x\nCOPY config/prod.yml /p\nEXPOSE 8080\n"},
        }.items():
            with self.subTest(label):
                _, out, _ = self.draft(**kw)
                self.assertEqual(_workloads_rules_refuse(out / "workload.env"), "")


if __name__ == "__main__":
    unittest.main()
