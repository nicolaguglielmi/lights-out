"""One contract at a JavaScript workspace's root (docs/adr/0160 §1, §2, §4, §6, §7).

Written from the decision: the suite is the root's `test`, unless it is npm's
placeholder, else its `test:unit`; the scope is `.`; nothing is guessed and
`node --test` is never drafted in a workspace; Bun comes from npm at the
version `packageManager` names; a Node range may name a minor.
"""

from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path

from core import epics, init

ROOT = Path(__file__).resolve().parents[2]
PLACEHOLDER = 'echo "Error: no test specified" && exit 1'
LOCKS = {
    "npm": ("package-lock.json", '{"lockfileVersion": 3, "packages": {}}\n'),
    "pnpm": ("pnpm-lock.yaml", "lockfileVersion: '9.0'\n"),
    "yarn": ("yarn.lock", "# yarn lockfile v1\n"),
    "bun": ("bun.lock", '{"lockfileVersion": 1, "packages": {}}\n'),
}


class Workspace(unittest.TestCase):
    def repo(self, root: dict | None = None, manager: str = "npm", services: dict | None = None, **files: str) -> Path:
        """A workspace with two packages; SERVICES gives each its package.json."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        repo = Path(tmp.name)
        services = services if services is not None else {"packages/a": {}, "apps/b": {}}
        lock, body = LOCKS[manager]
        tree = {lock: body, **files}
        manifest = {"name": "mono", "private": True, **(root or {})}
        if manager == "pnpm":
            tree["pnpm-workspace.yaml"] = "packages:\n  - 'packages/*'\n  - 'apps/*'\n"
        else:
            manifest.setdefault("workspaces", ["packages/*", "apps/*"])
        tree["package.json"] = json.dumps(manifest)
        for path, package in services.items():
            tree[f"{path}/package.json"] = json.dumps({"name": path.rsplit("/", 1)[-1], **package})
            tree[f"{path}/src/index.js"] = "export const x = 1;\n"
        for rel, text in tree.items():
            (repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (repo / rel).write_text(text, encoding="utf-8")
        return repo

    def refusal(self, repo: Path, service: str | None = None) -> str:
        with self.assertRaises(init.Undraftable) as caught:
            init.infer(repo, service=service)
        text = str(caught.exception)
        self.assertEqual(len(text.splitlines()), 1, text)
        return text


class OneContractAtTheRootTest(Workspace):
    def test_the_roots_suite_over_the_whole_repository(self) -> None:
        run = {"npm": "npm test", "pnpm": "corepack pnpm test", "yarn": "corepack yarn test"}
        for manager, suite in run.items():
            with self.subTest(manager=manager):
                d = init.infer(self.repo({"scripts": {"test": "vitest run"}}, manager))
                self.assertTrue(d["test_cmd"].endswith(f" && {suite}"), d["test_cmd"])
                self.assertIn(f'mutation.sh . "{suite}"', d["mutation_cmd"])
                self.assertEqual((d["scope"], d["test_root"], d["lockfiles"]), (".", "", LOCKS[manager][0]))
                self.assertIn(" .lights-out/runners/", " " + d["sast_cmd"].split(" ", 1)[1])
                self.assertTrue(d["sast_cmd"].endswith(" ."), d["sast_cmd"])

    def test_test_unit_is_taken_when_test_is_missing_or_the_placeholder(self) -> None:
        for scripts in ({"test:unit": "vitest run"}, {"test": PLACEHOLDER, "test:unit": "vitest run"}):
            with self.subTest(scripts=scripts):
                d = init.infer(self.repo({"scripts": scripts}, "pnpm"))
                self.assertTrue(d["test_cmd"].endswith(" && corepack pnpm run test:unit"), d["test_cmd"])
                self.assertIn("scripts.test:unit", d["test_cmd_evidence"])

    def test_test_wins_over_test_unit(self) -> None:
        d = init.infer(self.repo({"scripts": {"test": "a", "test:unit": "b"}}))
        self.assertTrue(d["test_cmd"].endswith(" && npm test"), d["test_cmd"])

    def test_the_stack_is_typescript_when_the_root_or_a_service_has_a_tsconfig(self) -> None:
        scripts = {"scripts": {"test": "vitest run"}}
        self.assertEqual(init.infer(self.repo(scripts))["stack"], "javascript")
        for where in ("tsconfig.json", "apps/b/tsconfig.json"):
            with self.subTest(where=where):
                self.assertEqual(init.infer(self.repo(scripts, **{where: "{}"}))["stack"], "typescript")

    def test_the_draft_says_it_is_a_workspace_and_sends_a_worker_to_its_directories(self) -> None:
        d = init.infer(self.repo({"scripts": {"test": "vitest run"}}))
        self.assertIn("workspaces with 2 services", d["scope_evidence"])
        self.assertEqual(sorted(d["scope_paths"]), ["apps/", "packages/"])

    def test_no_suite_at_the_root_is_a_refusal_that_says_what_is_there(self) -> None:
        text = self.refusal(self.repo(
            {"scripts": {"test:all": "x", "test:e2e": "y", "build": "z", "test": PLACEHOLDER}},
            services={"packages/a": {"scripts": {"test": "vitest run"}}, "apps/b": {}},
        ))
        for want in ("scripts.test", "test:all", "test:e2e", "INIT_SERVICE", "packages/a"):
            self.assertIn(want, text)
        self.assertNotIn("build", text)
        self.assertNotIn("apps/b", text, "a service with no suite is offered to INIT_SERVICE")

    def test_no_suite_anywhere_is_said_too(self) -> None:
        text = self.refusal(self.repo())
        self.assertIn("no service declares a suite", text)
        self.assertIn("none", text)

    def test_values_hold_nothing_make_would_expand_or_cut(self) -> None:
        for manager in LOCKS:
            d = init.infer(self.repo({"scripts": {"test:unit": "FOO=$BAR x # y"}}, manager))
            for key in ("test_cmd", "sast_cmd", "mutation_cmd"):
                self.assertNotRegex(d[key], r"[$#]", f"{manager} {key}")


class OneServiceTest(Workspace):
    def test_init_service_still_drafts_one_service(self) -> None:
        repo = self.repo({"scripts": {"test": "root"}}, services={"packages/a": {"scripts": {"test": "own"}}, "apps/b": {}})
        d = init.infer(repo, service="packages/a")
        self.assertEqual((d["test_root"], d["scope"]), ("packages/a/", "packages/a/src/"))
        self.assertTrue(d["test_cmd"].endswith(" && npm test"), d["test_cmd"])

    def test_node_test_is_never_drafted_for_a_service(self) -> None:
        for manager in LOCKS:
            with self.subTest(manager=manager):
                text = self.refusal(self.repo({"scripts": {"test": "root"}}, manager), service="apps/b")
                self.assertIn("apps/b/package.json", text)
                self.assertIn("scripts.test", text)

    def test_outside_a_workspace_the_default_stands(self) -> None:
        """Two projects side by side, each with its lock and no manifest at the root."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        repo = Path(tmp.name)
        for name in ("one", "two"):
            (repo / name / "src").mkdir(parents=True)
            (repo / name / "src/index.js").write_text("exports.x = 1;\n")
            (repo / name / "package.json").write_text("{}")
            (repo / name / "package-lock.json").write_text(LOCKS["npm"][1])
        self.assertTrue(init.infer(repo, service="one")["test_cmd"].endswith(" && node --test"))


class BunTest(Workspace):
    def test_bun_is_the_projects_version_from_npm_on_the_workbench(self) -> None:
        d = init.infer(self.repo({"scripts": {"test": "x"}, "packageManager": "bun@1.3.14+sha512.ab"}, "bun"))
        self.assertEqual(d["toolchain"], "workbench")
        self.assertEqual(
            d["test_cmd"], "npx -y -p bun@1.3.14 bun install --frozen-lockfile && npx -y -p bun@1.3.14 bun run test")
        self.assertIn('npx -y -p bun@1.3.14 sh .lights-out/runners/mutation.sh . "bun run test"', d["mutation_cmd"])
        self.assertIn("1.3.14", d["toolchain_evidence"])

    def test_a_service_takes_the_roots_version(self) -> None:
        repo = self.repo({"packageManager": "bun@1.3.14"}, "bun", {"packages/a": {"scripts": {"test": "x"}}, "apps/b": {}})
        self.assertIn("bun@1.3.14 bun run test", init.infer(repo, service="packages/a")["test_cmd"])

    def test_no_version_is_the_newest_1x_and_is_said(self) -> None:
        d = init.infer(self.repo({"scripts": {"test": "x"}}, "bun"))
        self.assertIn("npx -y -p bun@1 bun run test", d["test_cmd"])
        self.assertIn("newest 1.x", d["toolchain_evidence"])

    def test_an_engine_range_the_workbench_does_not_admit_is_an_image(self) -> None:
        d = init.infer(self.repo({"scripts": {"test": "x"}, "engines": {"node": "^22"}}, "bun"))
        self.assertEqual(d["toolchain"], "docker.io/library/node:22")


class NodeRangeTest(unittest.TestCase):
    def test_the_workbenchs_version_is_its_containerfiles(self) -> None:
        text = (ROOT / "workbench/Containerfile").read_text(encoding="utf-8")
        pinned = re.search(r"^ARG NODE_VERSION=(\S+)$", text, re.MULTILINE).group(1)
        self.assertEqual(".".join(map(str, init.WORKBENCH_NODE_VERSION)), pinned)
        self.assertEqual(init.WORKBENCH_NODE, init.WORKBENCH_NODE_VERSION[0])

    def test_a_range_may_name_a_minor(self) -> None:
        for text, version, want in (
            ("^22.18 || ^24.11 || >=26", (24, 21, 0), True),
            ("^22.23.4 || ^24.22.1", (24, 21, 0), False),
            (">=24.21.1", (24, 21, 0), False),
            ("24.21.0", (24, 21, 0), True),
            ("<24.21", (24, 21, 0), False),
            ("<=24", (24, 21, 0), True),
            ("~24.21", (24, 21, 0), True),
            ("~24.20", (24, 21, 0), False),
        ):
            with self.subTest(text=text, version=version):
                self.assertIs(init.node_admits(text, version), want)

    def test_a_major_stands_for_its_newest_release(self) -> None:
        self.assertTrue(init.node_admits("^22.23.4 || ^24.22.1", 24))
        self.assertTrue(init.node_admits(">=22.12.0", 22))
        self.assertFalse(init.node_admits("24.3.0", 24))
        self.assertFalse(init.node_admits("<24.5", 24))


class WorkspaceManifestTest(Workspace):
    def test_it_says_nothing_of_the_machine_that_wrote_it(self) -> None:
        own = {"scripts": {"test": "x"}}
        repo = self.repo(services={"packages/a": own, "apps/b": own})
        out = tempfile.TemporaryDirectory()
        self.addCleanup(out.cleanup)
        epics.build_workspace_manifest(str(repo), out_dir=out.name, today="2027-01-02")
        for path in Path(out.name).rglob("*"):
            if path.is_file():
                self.assertNotIn(str(repo), path.read_text(encoding="utf-8"), path.name)


del Workspace

if __name__ == "__main__":
    unittest.main()
