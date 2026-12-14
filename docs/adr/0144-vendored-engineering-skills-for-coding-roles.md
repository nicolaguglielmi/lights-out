# ADR 0144 — Vendored engineering skills for the coding roles: one pinned, unmodified, credited skill (`tdd`) composed host-side after the role prompt, behind `ROLE_SKILLS`, off until measured

- Status: accepted (2026-12-13). The vendoring, the pin, the composition and the switch are in; the default stays `off` until §8's dev-worker leg runs, deferred by the owner on 2026-12-13. Amendment A1 (2026-12-13) adds the runner workflow that measures it.
- Note (2026-12-14): A1 dispatched once on Gemini (m24-skills.yml run 49243856204): `GO: m24-skills — off 7/10 merged, 1 at TOKEN_BUDGET, $2.11 ledger; on 8/10 merged, 1 at TOKEN_BUDGET, $2.47 ledger`. `on` merged no fewer tickets and the test-reviewer leg showed no regression, so §8's rule flips L1–L3 to `on`; the profiles still say `off` until the owner confirms the flip.
- Date: 2026-12-13
- Milestone: M102
- Amends: [ADR 0141](0141-sre-plugin-investigation-source.md) §2 and §10 (one `PIN` format, checked in `./go ci` as well as at image build); [ADR 0020](0020-adk-agents-and-go-for-launch-at-m7.md) §6 (the prompts check also reads vendored text); [ADR 0137](0137-labeled-diff-reviewer-and-catch-rate-eval.md) (the eval loads the composed instruction). Follows [ADR 0054](0054-the-project-map.md) §5 for the switch.

## Context

The owner wants the engineering skills published by Matt Pocock (github.com/mattpocock/skills, MIT, "Copyright (c) 2026 Matt Pocock") vendored with credit, so the roles that write and judge code use them in production runs. The pin is the latest release, tag `v1.3.2`, commit `d1478fcb140db0b93c0c8df17bcfd311844749d0` (2026-10-29). Upstream `main` is 56 commits ahead, with unreleased edits to `tdd` and `code-review`.

**Verified in code (this checkout, 2026-12-13).**
- Only `dev-worker` changes code. That includes network members (`adapters/network/run.sh`) and rework attempts. `test-reviewer` and `architect` read a diff and return a verdict. ops-triage, product and release run on ADK.
- The role prompt reaches the model as system text:
  - `gemini-cli` and `antigravity-cli` copy `/roles/$ROLE/prompt.md` to `GEMINI.md` (`entrypoint.sh:37`, `:45`);
  - `codex` copies it to `AGENTS.md` (`:42`);
  - `claude-code` passes it as `--append-system-prompt` (`:78`), with `--tools Bash,Edit,Read,Write` and no Skill tool;
  - `antigravity-sdk` uses `_role_prompt` → `system_instructions`.
- Each CLI `run.sh` passes the container an explicit `-e` list. It mounts only the run's directory under `/crew`, and `/roles` read-only. A new variable or file therefore needs a line in `run.sh` as well as in the entrypoint. `antigravity-sdk` runs on the host.
- The user turn is `input.md`, composed by `core/crew_cmd.py:184-210` and by `core/step_review.py` for reviews. `core/reviewer_eval.py:408-419` reads `prompt.md` directly.
- `roles/dev-worker/prompt.md` limits reads to the brief's Scope and forbids the network. A skill must therefore be text the model receives, not a file it may open.
- A directory under `roles/` without `role.env` breaks `core/tests/test_network.py:809` and `ci/console-ui.py:3517`/`:3873`. (`core/thresholds.py:390` skips such a directory; source: this checkout.)
- `ci/checks/prompts.py:147` bans gate names in `roles/*/*.md`. `tdd/SKILL.md` line 31 says "the spec", and `spec` is `gates/spec.sh`.
- `harness-conformance` covers the CLI harnesses only: `gemini-cli`, `claude-code`, `codex` and `antigravity-cli` (`core/gates/harness.py:237`). `antigravity-sdk` has no test of `_role_prompt`.
- The profiles set `MAP_BRIEF=off` at every level "until M24 measures it" (`profiles/l*.env:18-19`).

## Decision

1. **Subset: `skills/engineering/tdd/` only.** It covers red before green, a test that fails without the fix, and the tautological and implementation-coupled anti-patterns. That is the bar `prompt.md`, `test-proof` and mutation already set, and the anti-patterns are what `test-reviewer` must catch. The files are `SKILL.md`, `tests.md` and `mocking.md` (about 7.3 KB), plus the upstream `LICENSE`. Each other skill is left out for a reason:

   | Upstream skill | Fit | Why not now |
   |---|---|---|
   | codebase-design | architect, later | It pushes deepening and refactors against "smallest change". DESIGN-IT-TWICE spawns parallel sub-agents. A candidate for the architect after §8 |
   | diagnosing-bugs | dev-worker, later | 8.7 KB. Its phases cost turns under `MAX_TURNS`, and it drives curl, a dev server, a HITL script and "ask the user". A candidate after §8 |
   | code-review | no | Needs a git fixed point, an issue tracker and two parallel sub-agents. Only its smell list fits |
   | pr | no | Credits a third author (Humanlayer). Its author-written "merge danger" competes with the computed risk score in front of the reviewer |
   | implement, implement-spec | no | Commit, fetch tickets and run the loop: the platform's job |
   | research, prototype, wizard | no | Network and a background agent; throwaway HTML; `gh` secrets and `.env` |
   | domain-modeling, grill-with-docs | no | Write `GLOSSARY.md` and ADRs outside the ticket's perimeter |
   | ask-matt, triage, to-spec, to-tickets, wayfinder, setup-matt-pocock-skills, improve-codebase-architecture, retro | no | User-invoked; an issue tracker or an interactive session |
   | productivity/, misc/, in-progress/, deprecated/ | no | Not code production (`git-guardrails` installs hooks) |

2. **Location and credit.** `third_party/mattpocock-skills/` holds:
   - the upstream paths, byte-identical (`skills/engineering/tdd/…`);
   - `LICENSE`, verbatim;
   - `PIN` (§3);
   - a `README.md` that states the origin, the author, that the files are unmodified, why only this subset, and how to bump.

   The root `NOTICE` gains one paragraph naming the project, the author and the MIT licence. The files cannot carry a header, because that would break the hashes. The credit therefore goes in a **marker line emitted at composition**, before each file:

   `[reference: github.com/mattpocock/skills@d1478fcb skills/engineering/tdd/SKILL.md, MIT, unmodified; the instructions above override it]`

   - Not under `roles/`: see Context. Not under `adapters/`: the text is the same for every harness.
   - `MAP_EXCLUDE` gains `third_party/*/skills/*`, so docs-drift never judges or tickets upstream prose.
   - `ci/model-free.sh` and `ci/app-free.sh` add `third_party` to the trees they scan.
   - `policy/merge.env` `RISK_HIGH_PLATFORM` gains `third_party/*`. Text a model obeys is platform.

3. **One `PIN` format, for this ADR and ADR 0141.**
   - The header is `key=value` lines: `repo`, `tag`, `commit`, `date`, `license`.
   - Then one blank line.
   - Then `sha256sum` lines (`<hex>  <path>`) for every vendored file, `LICENSE` included, with paths relative to the `PIN`'s directory.
   - ADR 0141's image build checks it with `sed '1,/^$/d' PIN | sha256sum -c --strict`.
   - Header lines starting with `#` are comments.
   - `core/role_prompt.py verify` parses the same file. Two places call it:
     - the composer, before every composition, which fails closed;
     - `ci/checks/prompts.py`, for every `PIN` under `third_party/` and `adapters/` (where ADR 0141 keeps text only its adapter appends).
   - The prompts check also word-scans, with its existing rules, every pinned file a role's `SKILLS=` composes into a role prompt. Pinned text an adapter appends on its own (ADR 0141) is hash-checked, not word-scanned: it never reaches a role's `prompt.md` position. The only exception for composed files is one word, `spec`, with this ADR as the reason. A bump that brings in "mutation" or "gate" fails `./go ci`.
   - No new gate, Makefile target or `CI_CHECKS` line.

4. **Composition, host-side, one module.** `core/role_prompt.py` (stdlib, names no vendor) writes `role-prompt.md` into the run's directory. The file holds, in order:
   - `roles/<role>/prompt.md`;
   - `roles/<role>/skills.md`, a short headless preamble written by lights-out;
   - for each path in the role's `SKILLS=` (`role.env`, space-separated, from the repo root), a marker, a blank line, then the file's bytes as they are. Sections are joined by one newline. A path that leaves the repository is refused.

   The preamble rules:
   - The rules above win.
   - No user will answer: the ticket and the brief are the answers. Seams come from the acceptance criteria, with no confirmation step.
   - There is no Skill tool and there are no sub-agents. Skills the text names are not available.
   - `GLOSSARY.md` and ADRs are read only inside Scope.
   - Refactoring is out of scope.

   `skills.md` sits under `roles/*/`, so the prompts check, app-free and model-free already judge it.

   Who calls it:
   - `crew_cmd.py` and `step_review.py` call it and set `ROLE_PROMPT_FILE` (a host path) in the run's environment.
   - Each CLI `run.sh` mounts that file read-only at `/crew-role/prompt.md` when the variable is set. Each entrypoint reads that path if it exists, and `/roles/$ROLE/prompt.md` otherwise.
   - Network members inherit the variable, and the mount needs no copy.
   - `antigravity-sdk`'s `_role_prompt` reads `ROLE_PROMPT_FILE` when it would read `prompt.md`.
   - `reviewer_eval._load_role_instruction` calls the composer, so the eval sends the instruction text production sends. It does not go through the harness, as before.

5. **Switch: `ROLE_SKILLS=on|off`.** Any other value is a NO-GO naming the key, like `MAP_BRIEF` (`crew_cmd.py:179-182`).
   - With `off`, nothing is composed, no variable is set, and every harness runs today's exact path.
   - **`off` in all four profiles** until §8 has run. ADR 0054 §5's rule holds: the default changes on numbers, not before.
   - The owner turns it on with `ROLE_SKILLS=on` in `.env` or on one command. L0's replay reads no prompt.
   - `SKILLS=` is set for `dev-worker` and `test-reviewer` only.

6. **Proof.**
   - `core/tests/test_role_prompt.py`, written from this ADR, covers:
     - `off` composes nothing;
     - `on` with no `SKILLS` composes nothing;
     - the exact byte order;
     - a tampered byte refused, naming the file;
     - a path the `PIN` does not list refused;
     - a bad switch value refused.
   - The prompts check proves it can fail on a planted pinned file naming "mutation" and on a planted hash mismatch.
   - `./go harness-conformance` gains one case per CLI harness: with `ROLE_PROMPT_FILE` set, the scripted model's first request carries the marker after the role prompt's first line; unset, it does not.
   - A unit test covers `antigravity-sdk`'s `_role_prompt`, which the suite does not reach.

7. **Budgets unchanged** until §8 re-measures them (Provenance).

8. **Measurement, before `accepted`.** Both legs need the owner's key and an approved spend.
   - **test-reviewer:** `./go reviewer-eval --mode live` with `ROLE_SKILLS` off, then on. Same 12 cases, same model.
   - **dev-worker:** M24's ten tenacity tickets at the same bases on `gemini-3.8-flash`, **both legs re-run**, off and on. The 2026-11-14 baseline (7/10, three stopped at `TOKEN_BUDGET` 2,600,000) ran before `TOKEN_BUDGET_GEMINI=3900000` existed, so it is not comparable.
   - The comparison covers merged on the first attempt, reworks, NO-GO by gate (test-proof, mutation, test-weakening), turns and tokens per ticket.
   - The commit that records both legs flips L1–L3 to `on`, unless `on` merges fewer tickets, or the reviewer catches fewer defective cases or flags more clean ones.

   *Measured 2026-12-13, test-reviewer leg* ([`role-skills-reviewer.json`](../scoreboard/role-skills-reviewer.json), `gemini-3.8-flash`, live, `--scope reviewer`). The nine test-reviewer cases ran in both legs; the three architect cases carry no `SKILLS=` and get the same text either way. Calls that ended in `504 DEADLINE_EXCEEDED` were re-run alone, and the first completed answer counts.

   | Leg | Defective caught | Clean flagged | Input tokens (9 calls) | Total tokens |
   |---|---|---|---|---|
   | off | 5/5 | 0/4 | 19,112 | 39,856 |
   | on | 5/5 | 0/4 | 38,264 | 58,696 |

   No gain and no regression: the reviewer already caught every defective test-reviewer case without the skill, so this suite cannot show a gain (Consequences). The cost is measured: 19,152 more input tokens over 9 calls, 2,128 a call, against the 2,100 estimated in Provenance. The dev-worker leg is the one that can show an effect.

   *Dev-worker leg: not measured yet, deferred by the owner on 2026-12-13.* Two reasons:
   - **Cost.** The 2026-11-14 Gemini leg cost $3.58 at the cached price, $8.78 in the tower's ledger and $20.88 at the uncached list price. Two legs come to about $7, $18 or $42, above the roughly $10 the owner approved for §8 on every basis but the cached one.
   - **Where it runs.** Each leg runs the full local plane, Gitea and the `gemini-cli` containers included, for about two hours. That breaks the rule that heavy container work runs on GitHub's runners and not on the owner's machine, and no workflow runs M24 on a runner.

   The way to measure it is a runner workflow for M24: the ten tenacity tickets at their bases, one leg per `ROLE_SKILLS` value, with the logbooks ingested by `./go m24-check`. That workflow is its own milestone, and it needs the owner's go on its spend. Until it runs, `ROLE_SKILLS` stays `off` in every profile, and turning it on is the owner's choice per run.

9. **Pin bump**, as ADR 0141 §10:
   - its own commit;
   - re-copy the files unmodified and update `PIN`;
   - review the text diff as a prompt change;
   - `./go ci` (hashes and words) and `./go harness-conformance`;
   - the reviewer-eval live leg before merge.

   A change to the subset is an amendment here.

## Amendment A1 (2026-12-13): the dev-worker leg on GitHub's runners

The owner asked for the runner workflow §8 names, built but not dispatched: every dispatch spends the key, and the owner says yes to each one.

A1. **`.github/workflows/m24-skills.yml`, `workflow_dispatch` only.** Two jobs at once, `ROLE_SKILLS=off` and `ROLE_SKILLS=on`, each on its own GitHub-hosted runner:
   - `prepare` rebuilds tenacity at M24's two bases (below);
   - `./go up` brings the plane up on docker;
   - `leg` runs the ten tickets in M24's order (03 05 01 04 02 from base b, then 06 08 07 09 10 from base c), one `./go request TICKET=<id> PROFILE=l1 ROLE_SKILLS=<value>` each, on the pair `profiles/providers.json` names for the provider picked (`gemini` by default, `anthropic` the other choice), under `SPEND_BUDGET_TICKET_USD` and `SPEND_BUDGET_DAY_USD` (inputs, default 5 and 25, the budgets of the 2026-11-14 leg). A merge is fetched from the plane's Gitea and the workload re-attached before the next ticket, as M24 did; a ticket with no merge leaves the base where it was. No `./go resume`: one request per ticket, and the tower's own rework loop is part of what is measured.
   - Each leg uploads `leg.json` (per ticket: state, merge, stop, attempt, dev-worker tokens, ledger USD), the runs' `run.json`, `stop`, `exit_code` and `tokens`, the tower's ticket documents, `./go spend` and its log.
   - `compare` prints one line, `GO: m24-skills — off M/10 merged, S at TOKEN_BUDGET, $X ledger; on …`, and is NO-GO when a leg left no `leg.json` or the two legs did not run the same tickets, pair and bases.
   - The driver is `.github/m24_skills.py` (stdlib), beside `.github/real_repos.py`: the logic is in Python, not in the workflow's shell. `leg` refuses to start outside a GitHub runner. The key goes, from the provider's repository secret, into the environment of the `leg` step alone.

A2. **The bases travel as text.** The ten tickets and the contract live on commits of the owner's tenacity clone (df51380 and eb254b1) that no remote has. `.github/m24/` holds two `git diff --binary` files, from upstream `aac059c` (jd/tenacity, Apache-2.0) to df51380 and from df51380 to eb254b1, and `tenacity.json`: upstream, commit, each diff's sha256, each resulting tree id and the tickets in order. `prepare` clones upstream, applies each diff and refuses any tree that is not the one recorded, so the runner's bases have the same trees as the commits M24 ran on. The diffs hold the contract, the ten tickets, the two lock files, the four reviewed `# nosec` lines and Anthropic's five phase B merges; every author is a noreply or `.invalid` address. About 0.6 MB, nearly all of it the two `uv.lock` files.

A3. **What it compares.** Merged tickets, `TOKEN_BUDGET` stops and the ledger, the three numbers the 2026-11-14 leg was read on; the per-ticket rows carry the rest (attempts, dev-worker tokens). `./go m24-check` judges §14 across providers and is not the tool for one provider off against on. The flip rule of §8 is unchanged.

A4. **Cost per leg, estimated before any run.** On Gemini (`gemini-3.8-flash`, $0.75/M input, $0.075/M cached, $3.75/M output, `profiles/prices.json`), from the 2026-11-14 leg, scaled:
   - merged tickets: 7 runs, about $9.06 at the uncached list price (derived from the 2026-11-14 measurement: $20.88 in all, less the six budget-stopped runs, $11.82);
   - tickets that stop on budget: at most 3,900,000 input tokens a run (`TOKEN_BUDGET_GEMINI`), about $2.93 each, one run each;
   - so about $18 a leg at the uncached list price and about $3–4 at the cached price, the 2026-11-14 ratio (3.58 / 20.88); `on` adds about 2,128 input tokens a call, about $0.80 a leg uncached;
   - two legs: about $7–8 cached and about $38 uncached, derived from the lines above. `SPEND_BUDGET_DAY_USD` caps each leg's ledger.
   - On Anthropic the 2026-11-11 phases B and C cost at most $1.83 for the ten tickets at the list price, with 10/10 merged: cheaper, and nearer the ceiling, so less able to show a gain.
   - Runner minutes: two jobs of 350 minutes each at most, because a hosted job stops at six hours (source: GitHub's limits); the repository is public, so they are not billed.

A5. **Not proven here.** The workflow has not run: whether the plane, the L1 harness containers and the tenacity runners fit a hosted runner's disk and six hours is the first dispatch's finding. `ci/tests/test_m24_skills.py` proves the driver and the workflow's shape from this amendment: the order, the trees and their refusals, the pair with no model id, the one line, and a key that reaches one step.

Alternatives rejected for A1–A2:
- **The leg on the owner's machine:** two hours of full plane a leg, the reason §8 deferred it.
- **A public fork of tenacity with the two bases:** a second repository to keep, published under the owner's account; the diffs keep everything in this one and verify the same trees.
- **A `git bundle`:** exact commit ids, but a binary nobody reviews; the tree check gives the same guarantee in text.
- **Re-running `./go resume` on a budget stop, as on 2026-11-14:** a human action, and 0 of 3 then.
- **Both legs in one job, one after the other:** twice the wall time, past six hours.

## Alternatives rejected

- **Native loading** (Skill tool, `--plugin-dir`, `gemini extensions`, Codex skills): each loader works differently at our pins. claude-code runs without the Skill tool under `--setting-sources user`. ADR 0141 rejected the same.
- **Files the worker opens on demand:** the prompt limits reads to Scope, and a model may never open them.
- **Appending to `input.md`, as `MAP_BRIEF` does, which needs no adapter change:** the dumb option, and it fails three ways.
  - `adapters/network/run.sh` copies and may auto-split `TICKET_FILE` (`core/spec_split.py`) on its `## ` headings, and the skill text has its own.
  - In the user turn, "confirm with the user" reads as part of the ticket.
  - The eval sends role text as system instruction, so it would measure a different placement from production.
- **A headless rewrite of the skill:** byte identity is lost, so the hashes prove nothing and every bump becomes a merge. The preamble carries the adaptation instead.
- **Fetching by sha at build or run:** it needs network, and a bump becomes invisible in review (ADR 0141).
- **Tracking upstream `main`:** unreleased edits to the very files loaded.
- **The whole `engineering/` bucket, or `diagnosing-bugs` and `codebase-design` now:** unmeasured prompt changes that conflict with "smallest change" and the turn cap.
- **Default `on` before measuring:** see §5. Three of ten Gemini tickets already ended at a budget, and red before green costs turns.
- **A new `ci/vendored.sh` gate:** a wrapper, a target and a `CI_CHECKS` line for a check that belongs where model-facing text is already judged.

## Consequences

- **The one that hurts:** a second author's text, written for an interactive session with a human, now steers the only role that writes code. Two of its rules (confirm seams with the user; read `GLOSSARY.md` and ADRs) contradict ours, and only prose in `skills.md` overrides them. A model can ignore prose, and only §8 shows whether it does. Every upstream release we take is a prompt change.
- **On Gemini, the turn cap stops being the stop.** About 2,100 more tokens a call × 60 gives 3,930,900, over `TOKEN_BUDGET_GEMINI` (3,900,000), so a 60-call run stops on budget about one call early. The `role.env` comment saying the turn cap binds becomes false by about 31k until §8 re-measures it.
- §8 has little statistical power: 10 tickets, and 6 + 6 cases where the reviewer already catches 5/6. It can show a regression of more than one case, not a gain.
- **The landing PR is high risk.** It touches `adapters/`, `roles/`, `core/` and `policy/`, so it goes to second review.
- **Unverified here:** how the published full image packs `roles/`. It must carry `third_party/` the same way.
- Recordings and `./go demo` are unchanged: L0 is `off`, and replay reads no prompt.

## Golden-rule check

L0 sets `ROLE_SKILLS=off`, and `AGENT_HARNESS=replay` reads no prompt. `./go demo` gains no stage and no second. `./go ci` gains a hash check over four files inside an existing check. No key, account or network is needed. **Passes.**

## Done when

- `./go ci` passes. `./go demo` is green and unchanged.
- `./go harness-conformance` prints `GO` for each CLI harness.
- §8's test-reviewer leg is recorded (done, 2026-12-13). The dev-worker leg and any change of default wait for a dispatch of `.github/workflows/m24-skills.yml` (A1), which needs the owner's yes on its spend. The first dispatch (2026-12-14, run 49243856204) gave off 7/10, on 8/10.

## Provenance

| Number | Value | From |
|---|---|---|
| Vendored text | about 7.3 KB, about 1,900 tokens | Measurement of the three files at the pin; tokens at 4 bytes a token, an estimate that §8 replaces with `run.json` |
| Extra per call | about 2,100 tokens, measured 2,128 | Estimate: the text above plus the preamble and markers (about 0.8 KB); measured on the test-reviewer, §8 (19,152 input tokens over 9 calls) |
| dev-worker, default provider | 2,435,115 + 32 × 2,100 = 2,502,315 < 2,600,000 | Measurement: M9 (`roles/dev-worker/role.env`), 32 calls |
| dev-worker, Gemini | (63,415 + 2,100) × 60 = 3,930,900 > 3,900,000 | Measurement: M24's heaviest call cost (`role.env`) × `MAX_TURNS` |
| test-reviewer | 1,154,977 + 27 × 2,100 = 1,211,677 < 1,500,000 | Measurement: M9 (`roles/test-reviewer/role.env`), 27 calls |
| §8 dev-worker spend | about $10 (20 attempts × $0.48) plus reworks | Scaled from `role.env`'s cached price; the owner approves it first |
| Pin | `v1.3.2` | Decision: the latest upstream release tag |
