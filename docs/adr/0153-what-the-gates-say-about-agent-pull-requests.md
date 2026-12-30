# ADR 0153 — What the gates say about pull requests written by coding agents

- Status: accepted (decided on 2026-12-30 by the M112 session, under the owner's authorization to work that night without stopping for approval; the owner reviews it at landing)
- Date: 2026-12-30
- Milestone: M112
- Origin: [the adoption roadmap](../plans/adoption-roadmap-2026-11.md) §K8, the catch-rate study
- Builds on: [ADR 0142](0142-real-repository-corpus-and-coverage-scoreboard.md) (a pinned corpus of repositories we did not write, a board a person commits, the budgets, the safety of a workflow that runs third-party code), [ADR 0053](0053-tests-that-prove-and-tickets-that-wait.md) (test-proof), [ADR 0015](0015-pr-gates-at-m4.md) (the gates), [ADR 0016](0016-risk-model-and-merge-policy.md) (risk), [ADR 0061](0061-gates-without-a-container.md) (the light tier), [ADR 0064](0064-the-first-run-drafts-the-contract.md) (the contract at the base judges), [ADR 0057](0057-the-stepped-way-in.md) §5 (`test-proof` and `test-integrity`), [ADR 0143](0143-real-repository-fixes.md) and [ADR 0150](0150-a-suite-that-runs-no-test-says-so.md) (init with no baseline)

## Context

K8 asks for the number a launch article and a talk open with: run the gates over public pull requests written by coding agents and publish what each gate would have said, with the dataset. The gates that judge a diff are deterministic, so the study needs no model and no key.

It is not a catch rate in the strict sense. A catch rate needs a label per pull request: defective or not. The pull requests here were merged, so someone accepted them, and no label says which of them were wrong. What can be measured honestly is what each gate says, and why. A NO-GO on a merged pull request is what lights-out would have said before the merge. It is not proof of a defect.

What is identifiable on GitHub on 2026-12-30 (counted with the search API that day, merged public pull requests by author):

| Author account | Merged pull requests | Identifiable |
|---|---|---|
| `copilot-swe-agent` (GitHub Copilot coding agent) | 1,511,573 | yes, a GitHub App |
| `devin-ai-integration` (Devin) | 291,426 | yes, a GitHub App |
| `google-labs-jules` (Jules) | 195,266 | yes, a GitHub App |
| `claude` (the Claude GitHub App, which runs Claude Code) | 85,928 | yes, a GitHub App |
| `cursor` (Cursor's background agents) | 41,872 | yes, a GitHub App |
| `codegen-sh`, `amazon-q-developer`, `factory-droid`, `codeflash-ai` | 3,737; 1,106; 526; 363 | yes, but each under 5,000 |
| Codex | — | no: `chatgpt-codex-connector` authored 0 merged pull requests; Codex opens them under the person's own account. A `codex` label is on 5,333 merged pull requests from 2026-11-01 to 2026-12-15, and anyone can set a label |
| Claude Code from a terminal | — | no: the pull request is the person's; the body line and the `Co-Authored-By` trailer are text anyone can type, and a squash merge moves the trailer |

An App's login cannot be used by a person, so the author field is the one signal that needs no trust.

## Decision

1. **The corpus rule, fixed before the first run.** `.github/agent_prs.py select` applies it once, through `gh api` (read-only GraphQL search, the pull request's files, the root tree, and one REST compare), and writes `.github/agent-prs.json`: the rule, the count of pull requests examined and rejected per reason in each cell, and the selection. The file is the corpus. Running `select` again on another day can give another corpus; a new corpus is a new study, in a commit of its own.
   - **Author:** one of the five Apps with more than 40,000 merged pull requests in the table above: `copilot-swe-agent`, `devin-ai-integration`, `google-labs-jules`, `claude`, `cursor`. The author login is the only identification.
   - **When:** merged, public, between 2026-11-01 and 2026-12-15. The search returns at most 1,000 results a query, so the window is read in 7-day slices, newest first, and within a slice newest created first, the two languages of a stack merged by creation time.
   - **Repository:** GitHub's primary language Python (stack `python`), or TypeScript or JavaScript (stack `javascript`); not a fork, not archived; an SPDX licence among `MIT`, `Apache-2.0`, `BSD-2-Clause`, `BSD-3-Clause`, `ISC`, `0BSD`, `Unlicense`, `Zlib`; at least 100 stars when selected; at most 500,000 KB on GitHub's disk count.
   - **Pull request:** at most 100 changed files, all of them listed; at least one test file and one code file of the stack that is not a test (Python: `tests/`, `test/`, `test_*.py`, `*_test.py`, `conftest.py`; JavaScript and TypeScript: `__tests__/`, `tests/`, `test/`, `*.test.*`, `*.spec.*`; code is `.py`, or `.js`, `.jsx`, `.ts`, `.tsx` and their `c`/`m` forms, `.d.ts` excluded). A pull request that changes code and its tests is the one all five gates of §2 have something to judge.
   - **What init reads:** the root of the merge-base holds `uv.lock`, `poetry.lock` or `requirements.txt` (Python), or `package.json` with `package-lock.json`, `pnpm-lock.yaml`, `yarn.lock` or `bun.lock` (JavaScript and TypeScript). These are the stacks where init and the runners are strongest (`core/stacks.py`). The study therefore measures pull requests on repositories lights-out says it supports, not all agent pull requests; the board says so.
   - **At most one pull request per repository**, so that no project weighs twice; and **four per agent and stack**, 40 in all. A cell that the window cannot fill stays short, and the file says by how much.
   - **Pins:** `base` is the merge-base of the pull request's base and head (the compare API), `head` the pull request's head commit. The judge is pinned too: `lights-out-gates==1.2.0` from PyPI and the full lights-out image of 1.2.0 by digest, both published on 2026-12-28. The full image, not the gates image: the wrapper runs every `--engine` command in it, and the gates image refuses `init --engine` (found by the first control run, 52642601230). The study replays: the same pins, the same version, the same commands.

2. **What is measured, per pull request.** A local copy is fetched at both pins with no remote. `lights-out init --engine` drafts the contract on the base (`--engine` on every run, as ADR 0142 §5 does). The draft is committed unedited on the base (B′), and the head's tree with the same draft is committed as a child of B′ (H′): the range B′..H′ is exactly the pull request's diff, judged by the draft at its base (ADR 0064). Then three commands, in order, sharing one budget:
   - `lights-out-gates --light BASE=B′ HEAD=H′`: **risk** (the level, the decision, and its own `risk:` line);
   - `lights-out test-proof --engine`: **test** (the suite on the head), then **test-proof** (the changed tests on the base must fail);
   - `lights-out test-integrity --engine`: **test-weakening**, then **mutation** on the changed lines (the mutants and the score from `mutation.json`).

   Per gate the row records the verdict, the reason, and the gate's own line; plus init's result and line, and the seconds per command. secrets, deps and sast are not measured: they judge the diff's dependencies and code, not its tests, and K8 asks about the tests.

3. **Three verdicts, and every pull request counted.**
   - **GO** and **NO-GO** are the gate's own line. A GO that says `nothing ran` (no test changed under the contract's paths, no changed line in the mutation scope) is shown as such.
   - **Not run** says why: `init` (no contract was drafted, or init ran out of time), `budget`, `stopped-earlier` (the gate before it in the same command did not say GO), or `could-not-judge`: a NO-GO whose line matches one of these, a closed list in the driver, each with a test: `the toolchain itself failed`, `the toolchain preflight failed`, `the engine socket is not available`, `has no compose\.yaml`, `needs the engine socket`, `is empty \(docs/adr/`, `MUTATION_BASELINE`, `mutation run failed before scoring`, `WORKLOAD_MUTATION_SCOPE`, `is not inside a git repository`, `could not (?:list|read|take)`, `git worktree add on the base failed`, `the repository has no \.lights-out/workload\.env committed`, `core/risk\.py could not classify`. These say lights-out could not judge here, not that the change fails.
   - A pull request is **judged** when init drafted a contract (passed or no baseline) and the suite passed on its head. Every other one is **not built or run**, counted with where it stopped: init failed, init out of time, the suite failed on the head, the suite could not run. A suite that fails on a merged head here is never counted as a catch: the study cannot tell our container from a red head.
   - **Infrastructure gives no row**, as in ADR 0142 §3: a failure before the first lights-out command, or a command whose stderr matches real-repos' closed list. That job is red, and "re-run failed jobs" measures it again. The board waits for every row.

4. **A control.** The same driver runs on a copy of `workloads/plain` whose pull request adds a route and the test that proves it. It must say GO on all five gates, with something to judge for test-proof and mutation; otherwise the harness is broken and the board is NO-GO. Without it, forty pull requests stopped at init would look the same as a driver that cannot get further.

5. **The board.** The `board` job merges the rows into `docs/scoreboard/agent-prs.json` (schema `lights-out/agent-prs/1`: `scope`, `measured_at`, `run`, `selected_at`, `lights_out`, `summary`, `control`, `rows`) and renders `docs/scoreboard/agent-prs.md` from it: the headline, gate by gate (how many said GO or NO-GO, GO, NO-GO, not run), where the others stopped, and one row per pull request (repository and link, agent, init and its reason, then test, test-proof, test-weakening, mutation, risk, each GO, NO-GO or not run with its reason; a gate that did not run because init stopped says `not run: init`, once init has said why). Its stdout is one line:

   `GO: agent-prs — <m>/<n> measured, control GO; <j> of <n> judged, <n−j> did not build or run; <a>/<ja> test-proof NO-GO, <b>/<jb> test-weakening NO-GO, <c>/<jc> mutation NO-GO; risk sent <r>/<jr> to review`

   where each denominator is the number of pull requests on which that gate said GO or NO-GO. It is NO-GO when a row is missing or refused (every field is checked, as in ADR 0142 §7) or the control did not pass. **A person commits the two files, byte-identical to the artifact of a named run; no workflow writes to the repository.** A unit test renders the committed JSON and compares it with the committed page.

6. **What the study claims, and what it does not.**
   - It is **our own study**, and the page says so in its first paragraph.
   - It judges **no author and no project**, and makes **no claim about any agent's quality in general**. The board publishes **no rate per agent**: four pull requests per cell cannot carry one, and the subject is the gates.
   - **Build and run failures are counted and shown, never dropped.** The headline gives both numbers.
   - The tone is neutral; every row links its pull request, and nothing else names a person. A NO-GO is explained by the gate's own words, with the reading in the page's "How to read it" (for instance, a refactor's tests pass on its base on purpose).
   - Nothing is sent upstream: no issue, comment, pull request, star or push. The repositories are cloned read-only.

7. **Time and cost.** 1,800 s for init and 1,800 s for the three commands after it, the owner's budgets for the same kind of run (ADR 0142 §9), enforced by the driver; the job's own `timeout-minutes` is 75, above both. One job per pull request and one for the control, plus the list and the board, on GitHub-hosted runners, free for a public repository; no model is called.

8. **Safety.** `.github/workflows/agent-prs.yml` is ADR 0142 §10's workflow, with two changes: it has no schedule, and a push to a branch other than `main` that changes the workflow runs the control alone (a dispatch needs the workflow known to GitHub; the push registers it and proves the harness), and the control's job fails unless the control passes (§4). The board needs every row, so it runs only for a dispatch of the whole corpus. The full study is a `workflow_dispatch`, with an `only` input for a subset. `runs-on: ubuntu-latest` as a literal, `permissions: contents: read`, checkout with `persist-credentials: false`, no secret, no token in any step, actions pinned by sha, third-party output to a log file and never to stdout; never on `pull_request`.

9. **Accepted when** the workflow ran on the runners on the pinned corpus, its `board` job printed the GO line, the two committed `docs/scoreboard/agent-prs.*` files are byte-identical to that run's artifact, this ADR states the numbers (below), and ci, self, stranger, podman, package and site are green on the branch tip.

## Results

**The run.** Run 52655566881, dispatched on 2026-12-30 on this branch with the published 1.2.0: the 29 pull requests and the control measured, 32 jobs green, and the `board` job's line:

`GO: agent-prs — 29/29 measured, control GO; 6 of 29 judged, 23 did not build or run; 0/6 test-proof NO-GO, 2/15 test-weakening NO-GO, 0/8 mutation NO-GO; risk sent 5/15 to review`

The committed `docs/scoreboard/agent-prs.json` and `docs/scoreboard/agent-prs.md` are that run's `agent-prs-board` artifact, byte for byte. The first full run, 52645380781, on the same corpus and pins, printed the same line and gave every row the same verdicts; only one mutation score moved (613 mutants, 0.556 then 0.550, both GO). Its page repeated `not run:` and init's own prefix in every cell, so the rendering was fixed and the study run again, rather than a page re-rendered by hand.

**The selection**, on 2026-12-30 (501 API calls): 29 of the rule's 40. "Examined" counts the pull requests read, newest first, until the cell filled or the window ran out; a licence rejection is a repository with no licence GitHub recognises or one outside the eight.

| Agent | Stack | Examined | Selected | Most rejections |
|---|---|---|---|---|
| copilot-swe-agent | Python | 242 | 4 | licence 142, stars 68 |
| copilot-swe-agent | JavaScript/TypeScript | 52 | 4 | licence 39, stars 8 |
| devin-ai-integration | Python | 2,281 | 4 | stars 1,274, licence 930 |
| devin-ai-integration | JavaScript/TypeScript | 1,762 | 4 | licence 1,138, stars 553 |
| google-labs-jules | Python | 481 | 0 | licence 381, stars 66, fork 32 |
| google-labs-jules | JavaScript/TypeScript | 897 | 0 | licence 800, stars 63 |
| claude | Python | 2,908 | 4 | licence 1,611, stars 977 |
| claude | JavaScript/TypeScript | 1,110 | 4 | licence 915, stars 178 |
| cursor | Python | 1,825 | 1 | licence 1,177, stars 490 |
| cursor | JavaScript/TypeScript | 465 | 4 | licence 381, stars 66 |

Jules has no pull request in the window that passes the rule, and Cursor one in Python. The cells stay short: the rule was fixed before the data, and it is not relaxed after it.

**What the gates said.**

- **6 of 29 judged; 23 did not build or run.** init stopped on 14: seven repositories are workspaces with several services (four `package.json` workspaces, three `pnpm-workspace.yaml`), three have a `requirements.txt` with unpinned dependencies, two have no JavaScript source directory init finds, two no Python package init finds. On 9 more, init drafted a contract and the suite failed on the merged head in init's container. These are lights-out's limits, not the pull requests': init refuses layouts it cannot draft, and a suite that passes upstream may need services, secrets or a setup the container does not have. None is counted as a catch.
- **test-proof: 0 NO-GO of 6.** On every judged pull request, the changed tests fail on the base: they prove the change.
- **test-weakening: 2 NO-GO of 15.** One pull request loses assertions in a test file, and one adds a skip marker. These pull requests have no lights-out ticket, so nothing declares a removal under `## Removes tests`, and both count. Both are among the nine whose suite failed here.
- **mutation: 0 NO-GO of 8.** Two scored their changed lines, both GO (613 mutants at 0.550, 67 at 0.493); six had no changed line in the contract's mutation scope. It could not judge 5 more, because init measured no baseline, and 2 stopped after test-weakening's NO-GO.
- **risk: 5 of 15 to review**, every one `medium` on size; 10 `low`, routed to auto-merge.
- **The control** said GO on all five gates in both runs, test-proof on its base and mutation on 8 mutants at 0.875.

**What it says.** On the six pull requests the gates could judge, they found nothing to refuse: each came with tests that fail without its change, and none weakened a test. The sample is small, and it is the sample lights-out supports today, not agent pull requests in general. The larger number is coverage: init drafted a contract for 15 of 29, and the suite ran green for 6. Workspaces with several services, `requirements.txt` with includes or unpinned lines, and source layouts init does not find come before any question about the agents.

## Alternatives rejected

- **A true catch rate, from reverted pull requests as labels.** K8 names "merged and later reverted or not". Finding the revert of a pull request reliably (a revert commit, a later fix, a squash) is a study of its own, and the label it gives is weak: most defects are fixed forward. The study measures what the gates say; a labelled follow-up can reuse its rows.
- **`lights-out gates`, the eight in one command.** It stops at the first NO-GO, so a risk or secrets NO-GO would hide test-proof. The three commands give each gate its own verdict, in the order the product runs them.
- **lights-out built from the branch.** The study would measure a version no user has, and would change with every commit. The published 1.2.0 is what a reader can run.
- **No stars threshold.** Most agent pull requests on GitHub are in personal repositories with no stars (of the first 50 Copilot pull requests in Python in the window, two repositories had more than 10). The threshold is a choice, not a measure: it keeps projects with outside users.
- **Picking pull requests by hand.** Unreviewable, and an invitation to pick the ones that make the point.
- **Codex by its label, Claude Code by its trailer or body line.** Both are text a person types. A study about agents needs an author no person can be.
- **Requiring a human approval (`review:approved`).** It would make the corpus "what reviewers let through", a stronger story, but Copilot's pull requests are often merged without a separate approval (319 Python pull requests with one in the window, against 2,498 merged), so the cells would be unequal for a reason that is a workflow, not a quality.
- **More pull requests.** The number is bounded by one night on the free plan (§ Provenance); a second study can take more with the same driver.

## Consequences

- **The headline may be mostly "not built or run".** Init refuses repositories without the files it reads, and suites that need services, keys or a network fail in a container. That is a finding about lights-out's coverage, and the page shows it next to the gates' numbers.
- **A NO-GO will be read as a verdict on a project.** The page's first paragraph and its "How to read it" say what a NO-GO means and what it does not; the rows link the pull requests and nothing else names anyone.
- **The corpus ages.** Stars change, branches go, repositories are archived or deleted. The pins keep the commits fetchable as long as GitHub keeps them; a pull request that can no longer be fetched gives no row and holds the board, which says so.
- **Pins fix the source, not the build.** `npm ci` and `uv sync` read lockfiles, but base images and the network float: a rerun can differ, and the page carries its run.
- Golden rule: `./go demo` is untouched. The study needs no key and no account.

## Provenance

| Number | Value | Provenance |
|---|---|---|
| Agents | 5 | Measured on 2026-12-30: the Apps with more than 40,000 merged public pull requests (the table in Context); the next has 3,737 |
| Merge window | 2026-11-01 to 2026-12-15 | Decision: the six weeks before the study, ending two weeks before it so that a pull request had time to be reverted or followed up |
| Slice | 7 days | Constraint: GitHub's search returns at most 1,000 results a query; a week of the busiest cell (Devin, Python) is about 3,000, so a slice reads the newest 1,000 of it |
| Per agent and stack | 4, so 40 pull requests and 41 jobs | Decision: the largest balanced sample whose worst case ends within one night on the free plan: GitHub runs 20 concurrent jobs, so three waves of at most 75 minutes, under 4 hours |
| Stars | at least 100 | Decision: keeps projects with outside users (see Alternatives); not a measure |
| Repository size | at most 500,000 KB | Constraint and decision: a hosted runner has 14 GB of disk for the clone, the lights-out image, the toolchain images and two worktrees; half a gigabyte leaves room |
| Changed files | at most 100 | Constraint: one GraphQL page of files; every file must be seen to apply the test and code rule |
| Budgets | 1,800 s for init, 1,800 s after it | The owner's decision for the same kind of run, 2026-12-10 (ADR 0142 §9) |
| Job ceiling | 75 minutes | Derived: the two budgets (60 minutes) plus the setup, about 5 minutes in real-repos' jobs, with margin |
| Licences | 8 SPDX ids | Decision: the permissive licences of the OSI list that GitHub reports by SPDX id |
