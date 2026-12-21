# ADR 0145 — Seeded, blind model seats: the generator and the reviewer drawn from the configured providers by a recorded seed, behind `JURY_DRAW`, off until measured; the process evaluator is a deterministic check, and its LLM layer waits for a third key

- Status: accepted (the owner, 2026-12-17: the design and stage 0 of §7; stages 1–3 each wait for their own yes)
- Note (2026-12-17, stage 0): `core/reviewer_eval.py --mode live --provider anthropic --scope combined`, `claude-sonnet-5-5`, one pass over the 12 cases. Seven verdicts parsed: 4/4 defective caught, 0/3 clean flagged. Five replies (05, 06, 08, 09, 12) opened with a tool-call line (`<invoke name="bash">`), not a verdict: the role prompt is written for a harness with tools and the eval's single call offers none. They are unscored, not misses. 31,910 input and 25,626 output tokens, $0.32 at `profiles/prices.json` list; case 05 alone wrote 18,422 output tokens. On §7's bar, 4/6 caught and 0/6 flagged passes, but on 7 of 12 cases, so stage 0 is not yet a fair comparison with Gemini's 12/12 parsed.
- Note (2026-12-19, stage 0 completed): `core/reviewer_eval.py` now appends `SINGLE_CALL_NOTE` (a single call, no tools, verdict first) to the system text of every live call; the user prompt is unchanged, so the L0 replay's `input_sha256` holds. The five cases rerun with it all parsed and all matched their labels. Twelve of twelve: **6/6 defective caught, 0/6 clean flagged** (Gemini: 5/6, 0/6, missing 06's DROP COLUMN, which the migration gate catches). Stage 0 passes. Caveat: seven verdicts come from the first pass, without the note, and Gemini's run had none. Spend over both passes, the five wasted calls included: 44,397 input and 28,573 output tokens, **$0.37** list. Recorded in `docs/scoreboard/reviewer-catch-rate.json`.
- Note (2026-12-19, stages 1 and 2): the Anthropic legs (m24-skills.yml run 50515714766, after a first dispatch stopped every ticket at clarify for want of `DECIDE=structured`, $0) merged 10/10 with `ROLE_SKILLS` off ($0.75 ledger) and 10/10 on ($0.85), which is also ADR 0144 §8's Anthropic data. The Gemini diffs came from the ticket documents in run 49243856204's artifacts. `.github/m24_skills.py crossed` reviewed the 35 gates-passed diffs (15 Gemini, 20 Anthropic) with both vendors: 32 have two verdicts, 29 agree, 3 disagree, and on 3 Gemini returned 504 twice on three passes, so they have no Gemini verdict. In all 3 disagreements Anthropic asked for changes and Gemini approved; 2 of them are Gemini-authored, so the author's vendor approved (S candidates), and 1 is Anthropic-authored. S, C and F wait for the owner's blind adjudication of those 3 diffs: at most S = 2, C ≤ 1. Spend $0.76 for the priced calls, plus an earlier attempt that crashed before the journal existed (at most one pass, about $0.80). `docs/scoreboard/seats-crossed-review.json`.
- Note (2026-12-21, §7's rule applied): the owner judged the 3 disagreements "needed, fine, fine".
  - diff-1, `gemini-on-tenacity-03` (Gemini-authored, Gemini approved, Anthropic asked for changes): needed, so **S = 1**.
  - diff-2, `gemini-on-tenacity-04` (Gemini-authored, Gemini approved, Anthropic asked for changes): fine, so **F = 1**.
  - diff-3, `anthropic-on-tenacity-09` (Anthropic-authored, Anthropic asked for changes, Gemini approved): fine. The other vendor approved a fine diff, so C stays 0; the author's own vendor asked for changes it did not need, which no letter of §7 counts.
  - **S = 1, C = 0, F = 1.** The rule needs S ≥ 2 and S > C, and stage 3 has not run, so `seeded` does not become the default: `JURY_DRAW` stays `fixed` at every level. With 32 judged diffs this is a null result, not evidence that self-preference is absent (§7). The 29 agreements were not adjudicated.
  - **Caveat 1, not fully blind.** Before judging, the owner read a summary saying that Anthropic asked for changes and Gemini approved in all 3 disagreements, and on the sheet the reviewer asking for changes is Y on every diff, so the owner knew who Y was. The seeded order put the same vendor at X on all 3 (a 1-in-4 draw). A later sheet should hide the verdict direction from any summary the judge reads first, and draw X and Y so a run cannot be read off them.
  - **Caveat 2, the fact check is not vendor-neutral.** The owner judged after a fact check by a Claude (Anthropic) model: on tenacity-03 the criterion says "each a float" and the test only uses `==`, so Y's objection holds; on tenacity-04 `tenacity._utils.override` exists upstream since a099996 (#682), so Y's ImportError claim is wrong; on tenacity-09 `copy()` carries `enabled` (tenacity/__init__.py:320), so Y's first point is wrong, and the shared statistics dict predates the change. The checked facts are in upstream's code, but the checker is the vendor of one of the two reviewers.
- Date: 2026-12-17
- Milestone: none yet
- Amends: [ADR 0130](0130-cross-provider-jury-and-outside-harness.md) §1 (the selection may be seeded, and the generator joins it); [ADR 0144](0144-vendored-engineering-skills-for-coding-roles.md) A1 (the M24 workflow gains the draw, a review overlay and a crossed review). Follows [ADR 0054](0054-the-project-map.md) §5 for the switch.

## Context

The owner: "In the code-generation phase, three parts — a generator, a reviewer and a process evaluator — should each run on a different model, picked at random, so no part shares a model's bias with another and generation and review are blind to each other."

**Verified in code (main at b82c632, 2026-12-17).**
- `core/jury.py` picks the reviewer **deterministically**: `JURY_PROVIDER`, else the first configured alternate in `profiles/providers.json` order. It acts on medium and high risk only, with at least `JURY_MIN_PROVIDERS = 2` keys present (boolean presence). `core/step_review.py:204-208` and `:343-349` then override `MODEL_PROVIDER`, `MODEL` and the harness for the review run.
- The generator always runs on the profile's pair. `core/crew_cmd.py:71` picks the harness before the clone. `core/spend.py` `token_budget` already reads `TOKEN_BUDGET_<PROVIDER>`. dev-worker sets only `TOKEN_BUDGET_GEMINI`, so every other provider gets `TOKEN_BUDGET=2600000`.
- Review runs only on PRs that are not auto-merged: medium and high by default (`core/risk.py:157-158`, `policy/merge.env`). Only `test-reviewer` reviews PRs (`core/step_ci.py:251`). `architect` runs at intake, in the perimeter step, on ADK (`core/steps/perimeter.sh`). ADR 0021 §4 still holds.
- **Blindness already holds for explicit identity, in both directions.**
  - The review input is the ticket, the instructions, the diff and a tail (`core/agents.py:426-438`).
  - The rework file the generator reads is `CHANGES-REQUESTED — <role>` and the reviewer's reason (`core/step_rework.py:50-93`).
  - The author's `.crew/<ticket>/out` is not mounted in the review run, and every harness commits as `lights-out-crew`.
  - Residual channels remain: commit messages in the reviewer's clone (a run with no final message gets a WIP message that reads "tool calls" on gemini-cli and "turns" on claude-code), model-written commit titles, and code style.
- A review verdict cannot contradict the gates: a ticket reaches `review` only from a gates GO (`core/step_ci.py:232-237`).
- **M24's ten tenacity tickets were all low risk, so no review ran** (`docs/scoreboard/m24-tenacity.json`, scope). Each leg chains its merges into the next base. `.github/workflows/m24-skills.yml` gives each leg one key and keeps artifacts 30 days, so run 49243856204's artifacts expire on 2027-01-13.
- With two keys, today's `auto` jury already gives author ≠ reviewer on every reviewed PR. What the simple version lacks is exactly what the owner asks for:
  - the generator never varies;
  - the reviewer is always the same alternate;
  - nothing ranks a third seat.

## Decision

1. **Seats, not roles.** There are three seats:
   - generator: `dev-worker`, for the assign step and every rework, with one seat per ticket;
   - reviewer: `test-reviewer`;
   - evaluator: see §4.

   No seventh role. No new module: the draw is a function in `core/jury.py`, which already owns the pool, key presence and each provider's defaults.

2. **The draw.** `JURY_DRAW=fixed|seeded`. Any other value is refused in one line.
   - `fixed` is today's behaviour, byte for byte.
   - `seeded`:
     - **pool:** the providers whose key is present (jury's rule), narrowed by `JURY_POOL` (comma list) if it is set;
     - **seed:** `JURY_SEED` if it is set, else the base sha at attempt 1;
     - **ranking:** pool sorted by `sha256("<seed>:<ticket>:<provider>")` hex, ascending; generator = rank 0, reviewer = rank 1, or rank 0 when the pool has one provider.
   - The ticket is part of the key, so a fixed `JURY_SEED` still varies from ticket to ticket. `JURY_SEED` makes the draw independent of the base, which re-runs and paired legs need.
   - A drawn provider equal to `MODEL_PROVIDER` keeps the profile's `MODEL` and `AGENT_HARNESS`. Any other provider gets its `default_model`/`default_harness` from `providers.json` (jury's existing `_provider_defaults` rule). Budgets are unchanged (`token_budget`).
   - Under `seeded`, these are refused in one line rather than silently ranked: `JURY_PROVIDER`/`JURY_MODEL`/`JURY_HARNESS` (use `JURY_POOL`), and `AGENT_HARNESS=network`.

3. **Record.**
   - When: `crew_cmd.py` draws once at attempt 1, after the clone, and writes `.crew/<ticket>/seats.json`. `core/steps/assign.sh` merges it into the ticket document as `seats`. `step_rework.py` hands it back, and a rework never redraws.
   - Shape: `{draw, seed, seed_source, pool, ranked, generator: {provider, model, harness}, reviewer: {…}, independence: distinct|none, reason}`.
   - Under `seeded`, `step_review.py` takes the reviewer from `seats`, and the review's `jury` record carries it.
   - `core/provenance.py` and `core/logbook.py` carry `seats` additively. Where it is absent, nothing changes (ADR 0130 §2's rule).
   - `ranked` keeps rank 2 for §4 without a schema change.
   - At low risk the recorded reviewer never runs. That is normal.

4. **The process evaluator is deterministic, inside the steps, and not a gate.** Gates judge a PR range in the workbench and never see the ticket document.
   - **What was drawn is what ran.** After the generator run, `crew_cmd.py` refuses (`NO-GO: crew — …`) if `run.json`'s provider is not `seats.generator.provider`. After the review run, `step_review.py` fails closed on the same check against `seats.reviewer`.
   - **Distinct as far as the pool allows** is a property of the draw. Tests prove it, and `independence` records it.
   - **Blindness is proven by construction:** the review input and the rework file are byte-identical whether `seats` is present or absent.
   - **No verdict-against-gates check:** the state machine already makes it impossible (Context).
   - **The LLM layer is deferred to an amendment that needs a third provider key.** It would be: `architect` on rank 2, medium and high risk only, its verdict one line among the gates and never the judge. Actions has two secrets, so it cannot run live, and an unproven step that is off by default is dead code.

5. **Degradation.** `JURY_CROSS_PROVIDER` keeps its meaning.

   | Pool | `auto` | `strict` |
   |---|---|---|
   | L0 / replay | no draw, no `seats`, demo unchanged | refused, as today |
   | 1 key | generator = reviewer; `independence: none`, with a reason | refused |
   | 2 keys | generator ≠ reviewer | same |
   | 3+ keys | all ranked distinct; rank 2 recorded, unused until §4's amendment | same |

6. **Switch.** `JURY_DRAW=fixed` in all four profiles until §7 has run. Only the default changes on numbers.

7. **Proof, before `accepted`.** The two-legged reviewer A/B on M24 is replaced, for three reasons:
   - no review runs on those tickets;
   - chained bases make the legs diverge after the first different merge;
   - the generator is not deterministic, so "same draw" does not mean "same diff".

   Bias needs the **same diff reviewed by both vendors**. Each dispatch needs the owner's yes.
   - **Stage 0.** `./go reviewer-eval --mode live`, run with the Anthropic reviewer on the 12 cases (never measured: ADR 0137 recorded it as blocked on billing). It passes if the Anthropic reviewer catches ≥ 4/6 and flags ≤ 1/6 clean. Gemini's figures are 5/6 and 0/6.
   - **Stage 1.** Authored diffs from both vendors:
     - Gemini: the 15 gates-passed diffs of run 49243856204, which must be fetched before 2027-01-13;
     - Anthropic: one dispatch of `m24-skills.yml` with `provider=anthropic`. Its two legs also give ADR 0144 §8 its Anthropic data.
   - **Stage 2, the measurement.** Every gates-passed diff (about 35) is reviewed by both vendors through `core/reviewer_eval.py`'s live path, on identical input.
     - The owner adjudicates each discordant diff blind: the two reasons are labelled X/Y in seeded order and the vendor is hidden.
     - S = diffs where the author's own vendor approved and the owner says changes were needed. C = the same count for the other vendor. F = changes requested by the other vendor on a diff the owner calls fine.
   - **Stage 3, the wiring.** One `seeded` leg on the ten tickets, with both keys and a fixed `JURY_SEED`.
     - `prepare` adds one recorded commit after the tree check, setting `RISK_SIZE_MEDIUM_LINES=1` in tenacity's `.lights-out/policy.env`. That is stricter, so `core/policy.py` accepts it silently, and every non-empty PR then goes to review.
     - Green means every seat ran as drawn and §4's checks gave GO. Merge counts are reported but not compared, because the generator mix confounds them (Anthropic 10/10, Gemini 7/10).
   - **Rule (pre-registered).**
     - `seeded` becomes the default at L1–L3 only if all of these hold: Stage 0 passes; S ≥ 2 and S > C; Stage 3 is green; and the owner confirms. The owner's confirmation is required because whether to draw the generator is a value choice that no stage measures.
     - Otherwise the default stays `fixed`, and the result, null or not, goes to `docs/scoreboard/`.
     - F ≥ 2 is reported as the rework cost of cross-review.
     - With about 35 diffs, only a large, consistent self-preference can show. A null result is not evidence that there is no bias.

   | Stage | Estimate (cached / ledger) | Uncached worst | Hard cap |
   |---|---|---|---|
   | 0: 12 calls, Anthropic | about $0.50 | about $1.50 | 12 calls, `attempts=1` |
   | 1: Gemini diffs | $0 (artifacts) | — | — |
   | 1: Anthropic, two legs | about $2 a leg | unknown (see Provenance) | `SPEND_BUDGET_DAY_USD=10` a leg: $20 |
   | 2: about 70 calls | about $2.60 | about $5.30 | about 70 calls |
   | 3: seeded leg, 10 tickets | about $5 | about $30 | `SPEND_BUDGET_DAY_USD=15`: $15 |
   | **Total** | **about $12** | — | **about $42** |

   A third key (OpenAI or Z.ai) would add: §4's LLM layer run live, a 3×3 crossed review instead of 2×2, and `independence` across three seats.

8. **Files** (implementation scope, for approval).
   - Changed:
     - `core/jury.py`: the draw, the `JURY_DRAW` parse, `inspect` shows `seats`;
     - `core/crew_cmd.py`: the draw at attempt 1, the harness chosen after the clone, the generator check;
     - `core/steps/assign.sh`: one `jq` argument; if that would breach `ci/shell-boundary.sh`, the merge goes in `core/tower.py task` instead;
     - `core/step_rework.py`: hands `seats` back;
     - `core/step_review.py`: reviewer from `seats`, the reviewer check;
     - `core/provenance.py`, `core/logbook.py`: pass `seats` through;
     - `profiles/l0.env`–`l3.env`: `JURY_DRAW=fixed`, with provenance;
     - `go`: pass `JURY_DRAW`, `JURY_SEED` and `JURY_POOL`;
     - `.github/m24_skills.py` and its workflow: `--draw`, `--seed`, the overlay, a `crossed` subcommand, both keys for the `seeded` leg only. Extended rather than copied: same bases, tree check and leg loop.
   - Tests, written from this ADR:
     - `core/tests/test_jury.py`: ranking vectors, the degradation table, seed sources, `JURY_POOL`, refusals;
     - new `core/tests/test_seats.py`: no redraw on rework, the mismatch NO-GO, byte-identical inputs, provenance and logbook unchanged when `seats` is absent;
     - `ci/tests/test_m24_skills.py`.
   - Docs:
     - `README.md`: one bullet beside `ROLE_SKILLS`;
     - `docs/reference.md`: the jury section;
     - `docs/production.md`: the knob table;
     - `docs/PLAN.md`: a §5 note (Italian);
     - `ROADMAP.md`;
     - `site/index.html`: one "off until measured" line;
     - results: `docs/scoreboard/reviewer-catch-rate.json` (stage 0) and a new `seats-crossed-review.json` (stage 2).
   - No console change.

## Alternatives rejected

- **A seventh "evaluator" role:** `ci/roles.sh` and `core/network.py` fix six, and the evaluator needs no new prompt.
- **True randomness (`os.urandom`, time):** a draw nobody can recompute cannot be audited.
- **`random.Random(seed).shuffle`:** it depends on CPython's algorithm, so a test written from the spec cannot state the expected order. sha256 can.
- **Round-robin:** the predictable pattern the owner wants to avoid, and it needs shared counter state.
- **A seed from the base alone:** paired legs and re-runs diverge with the base. **A global seed alone:** every ticket gets the same ranking.
- **A runtime scan of inputs for provider names:** lights-out's own tickets name providers, so it would fire on legitimate text. Blindness is a property of the builders, and tests prove it.
- **An LLM evaluator as the final judge, or at low risk:** gates judge (gate contract). At low risk there is no review to evaluate, and the call costs money.
- **Same vendor, different models, as independence:** they share training bias, and it would need model lists in `providers.json`. Deferred.
- **Default `seeded` before measuring:** ADR 0054 §5, and ADR 0144's precedent.
- **A separate `core/seats.py`:** it would duplicate jury's pool and defaults for about 20 lines.

## Consequences

- **The one that hurts:** a ticket's outcome now depends on a draw the operator did not pick. Measured merge rates differ by vendor (M24: Anthropic 10/10, Gemini 7/10), and so do cost and the budgets: every non-Gemini dev-worker gets a budget measured on Gemini at M9. Re-running a ticket on a new base may switch vendor, and "why did it fail" starts with reading `seats`.
- **Unverified:** whether the plane builds every harness a draw can land on. The first draw onto an unbuilt harness pays for its build (jury already has this exposure).
- The residual blindness channels (commit text, style) stay open, recorded and not scrubbed.
- §7 has little power, as ADR 0144 §8 did.

## Golden-rule check

L0 sets `JURY_DRAW=fixed`, and replay never draws. `./go demo` gains no stage, key or second. **Passes.**

## Provenance

| Number | Value | From |
|---|---|---|
| `JURY_DRAW` default | `fixed` | Decision: ADR 0054 §5, the default changes on numbers |
| Distinct generator and reviewer | ≥ 2 keys | ADR 0130 `JURY_MIN_PROVIDERS` |
| LLM evaluator | ≥ 3 keys | Decision: three distinct seats |
| Stage 0 bar | ≥ 4/6 caught, ≤ 1/6 flagged | Gemini 5/6, 0/6 (ADR 0137), less one case (ADR 0144 §8: one case is noise) |
| S ≥ 2, S > C | — | Decision: a single case is an anecdote |
| `RISK_SIZE_MEDIUM_LINES=1` (stage 3) | 1 | Decision: every non-empty PR goes to review, for the experiment only |
| Stage 0 cost | about $0.50 | ADR 0137's measured 69,675 tokens (24,023 input, 45,652 output and thoughts) at Anthropic's $2/$10 (`profiles/prices.json`); 3× thinking for the worst case |
| Stage 1, Anthropic | about $2 a leg | 2026-11-11: ≤ $1.83 list for ten tickets (`m24-tenacity.json`). Its token counts (29k–187k per run) look like they exclude cache reads, so the cap is the only ceiling to trust |
| Stage 2, per call | about $0.02 Gemini, about $0.055 Anthropic | ADR 0137: $0.189/12 measured, plus up to 6,000 context tokens (the eval's 24,000-byte cap), priced at `profiles/prices.json` |
| Stage 3, review | about $0.16 Gemini, about $0.32 Anthropic (uncached $0.89 / $2.36) | 1,154,977 tokens a review (M9, `roles/test-reviewer/role.env`) at M24's 93% cached ratio (`roles/dev-worker/role.env`) |
| Stage 3, generator | about $0.21 a ticket on Gemini, ≤ $0.18 on Anthropic | Gemini: run 49243856204, $2.11 ledger for ten tickets. Anthropic: the 2026-11-11 list figure above |
| Artifact deadline | 2027-01-13 | `m24-skills.yml` `retention-days: 30` from 2026-12-14 |
