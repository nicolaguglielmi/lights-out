# ADR 0160 — One contract at a JavaScript workspace's root, and the tools its suite needs

- Status: accepted (the owner approved the plan on 2027-01-02, after the measurements below)
- Date: 2027-01-02
- Milestone: M116
- Amends:
  - [ADR 0110](0110-stateful-monorepo-rust-java-and-js-managers.md) §3, item 4: Bun comes from npm, at the project's version, on the workbench (§4). §4 there: a JavaScript workspace with several services gets a contract at its root instead of a refusal (§1). Its refusal to guess a service stands.
  - [ADR 0119](0119-epics-dag-and-multi-service-monorepos.md) §4: `workspace.json` no longer records where the repository is on the machine that wrote it (§7).
  - [ADR 0042](0042-gates-anywhere-init-and-the-toolchain-contract.md) §6 and [ADR 0102](0102-more-stacks-go-typescript-python-fallbacks.md): where the JavaScript and TypeScript mutation runners keep Stryker's sandbox (§5), and how init reads `engines.node` (§6). ADR 0042 §2's throwaway image gets corepack's shims when the command uses corepack (§3).

## Context

The study of merged agent pull requests ([ADR 0153](0153-what-the-gates-say-about-agent-pull-requests.md)) stopped at init on 14 of 29. Seven of them are JavaScript workspaces: init found several services and asked for `INIT_SERVICE`. On 2027-01-02 those seven were measured on GitHub runners, at each pull request's base:

- **The change does not name a service.** The changed code is in one service in 4 of the 7, in several in 2, and outside every service in 1.
- **Most services have no suite of their own.** Of the 9 services touched, 3 declare a `test` script. For the other 6 init would have written `node --test` or `bun test`: tried on four repositories, it was red on three and green with no test run on the fourth.
- **The root has one.** Four roots declare `test`, one declares `test:unit`, one only `test:all`, one none.
- **Four defects of ours** stood between a correct contract and a verdict: `pnpm` is not on PATH, the project's version of Bun is ignored and the Bun image has no npm for the mutation runner, Stryker's sandbox cannot resolve what a workspace installs at the root, and `init --workspace` writes the repository's local path into a file meant to be committed. A fifth came up while building: init refused `engines.node` ranges that name a minor version, such as `^24.11`, so two of the seven would have stopped there.

## Decision

1. **One contract, at the root, with the suite the root declares.** When the root is a JavaScript workspace (`package.json`'s `workspaces`, or `pnpm-workspace.yaml`) with more than one service and no `INIT_SERVICE`, init drafts the contract of the root:
   - **The suite** is the root's `scripts.test`, unless it is npm's placeholder, else its `scripts.test:unit`. No other name is tried: `test:all` or `test:e2e` may need a browser, an account or an hour, and which one proves the code is the repository's to say.
   - **The scope** is `.`, as for a package without `src/` (ADR 0143 §5): the suite runs on the whole repository, and one of the seven changes was outside every service. The runners leave out tests, `node_modules` and the contract directory.
   - **The stack** is TypeScript when the root or a service has a `tsconfig.json`, else JavaScript.
   - **Neither script** is a refusal that lists the root's `test*` scripts and the services that declare a suite of their own.
   - `INIT_SERVICE=<service>` still drafts one service's contract.

2. **`node --test` is never drafted inside a workspace.** A service selected with `INIT_SERVICE` needs its own `test` or `test:unit`; without one init refuses and says how to go on. A command that passes with no test run is worse than a refusal. A repository that is not a workspace keeps the default of ADR 0042.

3. **`pnpm` and `yarn` are on PATH.** The workbench and gates images run `corepack enable` at build time, and so does the throwaway image of an image reference when the command goes through corepack. A workspace's scripts call `pnpm` by name. corepack picks the version in `packageManager`, as before. Nothing is enabled on a machine where the suite runs outside a container.

4. **Bun comes from npm, on the workbench.** `TEST_CMD` is `npx -y -p bun@<version> bun install --frozen-lockfile && npx -y -p bun@<version> bun run test`, and the mutation runner is started the same way, once, so that each mutant's run finds `bun` on PATH. The version is `packageManager`'s, the service's or the root's, else the newest 1.x. Node and npm are there for the runners, and a Bun project no longer needs the engine when its `engines.node` admits the workbench.

5. **Stryker's sandbox sits in the directory the command runs from,** `.lights-out-stryker/`, with a `.gitignore` that hides it from git; the runner removes it when it ends, and removes what a killed run left before it starts. From there a package's imports resolve up the tree to the root's `node_modules`, and from a temporary directory they do not. Stryker names the mutant under test in an environment variable, and runs the suite once per mutant: the runner sets `TURBO_ENV_MODE=loose`, `TURBO_FORCE=true` and `NX_SKIP_NX_CACHE=true`, because a task runner that hides undeclared variables, or replays a cached result, reports every mutant as survived. The TypeScript runner accepts the scope `.` and drops changed files that are not code, as the JavaScript one does (ADR 0143 §5).

6. **`engines.node` is read with its minor.** The workbench is compared at its full version, `workbench/Containerfile`'s `NODE_VERSION`. A candidate image is a major's tag, so it stands for that major's newest release.

7. **`workspace.json` has no `repo` key.** It was the repository's absolute path, nothing read it, and the file is committed with the contract.

## Alternatives rejected

- **Choosing the service from the change.** It fails on 3 of the 7 (several services, or none), a contract is committed once and not per change, and 6 of the 9 services have no suite to run.
- **One contract per service, and gates that pick among them.** `init --workspace` writes such contracts (ADR 0119) and no gate reads them. Reading them would put a choice of contract in front of eight gates, for suites most services do not have.
- **The services' directories as the scope.** It needs a list where the contract has one path, and it would pass the change to a build script outside every service without judging it.
- **`inPlace` for Stryker.** It also makes a package's tests see the mutants of another, which the sandbox does not. But it rewrites the repository's own files, and a run that is killed, as init's is at 900 s, would leave them mutated.
- **Node copied into the Bun image.** It keeps the engine as a requirement and adds an image of ours to maintain.
- **`corepack enable` in `TEST_CMD`.** With `TEST_ON_HOST=1` ([ADR 0061](0061-gates-without-a-container.md)) it would change the user's own installation.

## Consequences

- Of the seven, init now drafts five and refuses two: electron-builder, whose root declares only `test:all` and `test:linux`, and elements, whose root declares no suite.
- A drafted contract is not a green one. Measured with this build on the five: `test` and `test-proof` are GO on freelens and sakutto. compass-calendar is red for a test of its own that expects a date in 2026, react for Playwright's browsers and a package that must be built first, pascal for 3 tests of about 25,000, not the same ones in two runs. A root suite that needs what the image lacks is the next step, an ADR of its own.
- None of the five has a mutation baseline. On freelens and sakutto the suite passes and Stryker then stops at a TypeScript file its parser cannot read (an `accessor` field with a decorator, an async arrow with a typed parameter inside a conditional). One such file is enough, and the change is refused, not passed.
- The mutation gate holds a slow suite back. init measures a baseline within 900 s, the JavaScript runners score the whole scope, and with scope `.` and no baseline every change is refused, documentation included (ADR 0143, Consequences). `--baseline-mode incremental` measures the recently changed files without that limit.
- In the sandbox a package imports its sibling from the real tree: a mutant is killed by its own package's tests, never by another's. The score is lower than the suite deserves, in the baseline and in the gate alike.
- A Cargo, Gradle or Maven workspace with several members still asks for `INIT_SERVICE`: none was among the seven, so nothing was measured.
- `init --workspace` refuses a workspace where a JavaScript service declares no suite, where it used to write `node --test`.
- The runners in `.lights-out/runners/` are copies: a repository gets these when it runs init again.

## Provenance

| Value | Provenance |
|---|---|
| 7 of 14 stops are JavaScript workspaces; 4, 2 and 1 by where the change is; 3 of 9 services with a `test` script; the roots' scripts | Measurement: the seven pull requests of `.github/agent-prs.json` at their bases, 2027-01-02 |
| `node --test` and `bun test` red on three, green with 0 tests on one; `pnpm: not found`; one red test under Bun 1.5.0 and none under 1.3.14 | Measurement: GitHub runners, lights-out 1.4.0, runs 53283512186 and 53285012995 |
| The five with this build; in a small workspace, 2 of 4 mutants killed in a package where Stryker did not start before, 4 of 6 from the root, and through Turborepo 4 of 6 with the variables and 0 of 6 without | Measurement: GitHub runners, run 53299257900, 2027-01-02 |
| `TURBO_ENV_MODE`, `TURBO_FORCE`, `NX_SKIP_NX_CACHE`; strict mode passes only declared variables | External: Turborepo's run and system variable references, Nx's environment variable reference, read on 2027-01-02 |
| Node 24.21.0 | External: `NODE_VERSION` in `workbench/Containerfile`; a test holds the two together |
| 900 s | ADR 0143 §2 |
