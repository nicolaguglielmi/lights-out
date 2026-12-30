# ADR 0152 — The Action people adopt: evidence on the title, an advisory mode, a sticky comment, a badge and a whole workflow

- Status: accepted (built in an autonomous session the owner authorized on 2026-12-30; every choice below is the session's, recorded for the owner's review)
- Date: 2026-12-30
- Milestone: M110
- Amends: [ADR 0042](0042-gates-anywhere-init-and-the-toolchain-contract.md) §3 (where it ran stays on each gate's own line, not on the lines that title a check); [ADR 0016](0016-risk-model-and-merge-policy.md) §4 (the line's words for the decision, not the decision); [ADR 0057](0057-the-stepped-way-in.md) §6 (the Action's inputs, steps and REST paths); [ADR 0064](0064-the-first-run-drafts-the-contract.md) (the first check is neutral, not red, under the opt-in `fail-on: never`); [ADR 0074](0074-judge-what-was-never-judged.md) §3 (the mutation GO line's shape); [ADR 0093](0093-the-first-run-flawless.md), amendment of 2026-12-14 §3 (`help --all` leaves five research commands to `help --dev`)

## Context

The goal: a team that adds the root Action (or one of the two standalone ones) to its pull requests gets value on day one, is never red on its first trial, sees the evidence, and leaves lights-out's name in its pull requests and README. An audit on 2026-12-30 found six gaps, each checked against the code before this ADR:

1. **The GO lines hide the evidence.** `core/gates/mutation.py` returns `in <where>` on GO; the killed/total count and the threshold appear only on a NO-GO. The check titles of package.yml's own Action test (run 52637140969, 2026-12-29) read `GO: gates — risk low, auto-merge, in workbench`, which reads as if lights-out merges the pull request, and `GO: test-proof — in workbench; in workbench, the changed tests fail on the base 3851f2a`: the entrypoint joins each gate's detail, and both carry the same `in workbench`.
2. **No advisory mode.** `action.yml`'s last step exits 1 on any NO-GO. A team cannot try the Action without turning a pull request red.
3. **No attribution.** Nothing in a pull request names lights-out but the check's name.
4. **No badge** a user can add to a README.
5. **No complete workflow file.** The docs show `permissions:` and `steps:`, never a file to copy.
6. **`help --all` lists research commands** (`m24-check`, `map-brief-eval`, `jury`, `reviewer-eval`, `demo-loop`) beside the ones a user runs.

## Decision

1. **The evidence goes on the GO lines.**
   - **mutation** (`core/gates/mutation.py`): a GO after a run reads `in <where>, <killed>/<total> mutants on changed lines killed (<score> >= <threshold>)`, with the score and the threshold to three decimals, the same numbers a NO-GO already gives (`… (<score> < <threshold>)`); `, <n> lines judged at <shas>` (ADR 0074 §3) now follows the numbers. A run whose score counts no mutant (none made, or every one excluded as skipped, untested or incompetent) reads `in <where>, no mutant scored on the changed lines`; nothing to mutate stays `in <where>[, …], nothing ran`. `mutation.json` gains `threshold`, `MUTATION_BASELINE - MUTATION_MARGIN` rounded to three decimals: the number the score was held to.
   - **test-proof** (`core/gates/testproof.py`): `in <where>, the changed tests (<n> file[s]) fail on the base <short>`. It counts files: the test command's exit code is the verdict (ADR 0042 §1), so the gate cannot count failing test cases without parsing a tool's output.
   - **The lines that title a check** do not repeat where it ran. `make gates` prints `GO: gates — risk <level>, eligible for auto-merge` or `…, needs review`, then `; mutation <killed>/<total> killed (<score> >= <threshold>)` or `; mutation: no mutant scored on the changed lines` when the range ran mutation. The decision values in `risk.json`, `verdict.env`, the logbook and `policy/merge.env` stay `auto-merge` and `review`, and so does the risk gate's own line, `GO: risk — low, auto-merge`, which the tower's and the logbook's tests read: only the aggregate line's words change, because it is the check's title, what reads as a merge. `test-proof` and `test-integrity` join their gates' details with each detail's leading `in <where>` removed.
   - **Amends ADR 0042 §3.** Where the toolchain ran stays on each gate's own line (`GO: test — in workbench`, the sast, mutation and test-proof lines, every NO-GO reason) and so in the check's summary, which lists those lines one per gate. Only the aggregate lines, the check titles, drop it.
2. **An advisory mode: the input `fail-on`.** `no-go`, the default and today's behaviour, fails the job and posts a `failure` check on a NO-GO. `never` posts a NO-GO as a `neutral` check, leaves the step green with a warning annotation, and opens the summary with one line: `Advisory run (fail-on: never): a NO-GO here does not fail the job, and its check is neutral. fail-on: no-go enforces it.` Any other value is a NO-GO naming it, enforced: a typo fails closed. Amends ADR 0064 only under this opt-in: GitHub counts a `neutral` check as passing a required check, so the docs say to make the check required only with `no-go`.
3. **Attribution: a footer, and an opt-in sticky comment.**
   - **The footer.** The Action ends the summary it posts, the check's summary and the job's, with `<sub>Judged by [lights-out](…) <version> · [what each gate means](…/docs/reference.md#pr-gates) · [add the badge](…/docs/use-on-your-repo.md#the-badge)</sub>`. The version is the Action's own wrapper `version=`. The links point at `main`.
   - **The comment**, `comment: true` (default `false`), needs `pull-requests: write`. Its first line is a marker, `<!-- lights-out-comment: <check name> -->`; the Action looks for a comment that starts with it among the pull request's first 1,000 comments (10 pages of 100) and edits it, and posts one only when there is none, so one comment per check name lives on a pull request whatever the number of runs. The body is the marker and the summary as posted: the advisory line when advisory, the title, one line per gate with the mutation score, a NO-GO's first details, and the footer, cut at 60,000 bytes. With no pull request in the event (a push, a dispatch) nothing is posted: the body is rendered, printed to the log and left in the `comment_file` output (print mode). A fork's read-only token gets a warning, as the check post does.
   - **One place for the words.** `package/report.sh` renders the footer, the badge, the advisory line and the comment, and does the upsert, in POSIX sh with curl and jq: the Action already asks the runner for those and docker, and does not ask for python3. The image runs the same file for the badge.
   - **The REST surface stays narrow.** `action.yml` still calls only `check-runs` itself; the comment paths (`issues/<pr>/comments`, `issues/comments/<id>`) are `report.sh`'s only, called from one step behind `inputs.comment`. `ci/package.sh` checks both and fails on its own copies with one defect each.
4. **A badge, and no service behind it.**
   - **Static:** `[![gated by lights-out](https://img.shields.io/badge/gated_by-lights--out-1f2328)](https://github.com/nicolaguglielmi/lights-out)`. A GO `lights-out init` prints it on stderr, and init's summary, which the Action's first check shows with the draft, has a section with it. The colour `1f2328` is a decision (GitHub's dark text colour, beside the Action's `gray-dark` branding).
   - **Dynamic:** shields.io's "GitHub branch check runs" badge, `https://img.shields.io/github/check-runs/<owner>/<repo>/<branch>?nameFilter=lights-out%20gates`, is documented, not printed: init does not reliably know the owner, the repository and the default branch. Checked on 2026-12-30 against shields.io's own example (`badges/shields`, `master`, `nameFilter=test-lint`): it answered `checks: passing`. Its source (`services/github/github-check-runs.service.js`, read the same day) counts only `cancelled`, `failure`, `startup_failure` and `timed_out` as failing, so an advisory NO-GO, `neutral`, reads `passing`; the docs say so.
5. **A whole workflow, and `lights-out init --apply --ci github`.**
   - **`surfaces/github-actions/lights-out.yml`:** `on: pull_request`, one concurrency group per pull request that cancels the older run, `ubuntu-latest`, `contents: read`, `checks: write` and `pull-requests: write`, `actions/checkout` pinned by commit (v7.0.1, the repository's own pin) with `fetch-depth: 0`, and the Action at `nicolaguglielmi/lights-out@v<the wrapper's version=>` with `fail-on: never` and `comment: true`. The template is advisory because its first run must not turn a pull request red; its header says how to enforce. `ci/package.sh` requires the pin to equal the wrapper's `version=`, so the release commit moves it with the two shims.
   - **`--ci github`** copies that file, byte for byte, to `.github/workflows/lights-out.yml`, through `core/init_ci.py` and one call-site in `core/init.py`'s driver, after the contract is applied and before `--commit`, which commits both. It needs `--apply`, the only mode that writes into the repository (ADR 0113); a draft lands in `LIGHTS_OUT_OUT`. It is not offered with `--workspace`, refuses a different file already there unless `--force`, refuses a destination that resolves outside the repository, and knows `github` only: the other CIs have recipes under `surfaces/` (ADR 0058). The wrapper, the entrypoint, `./go` and `core/cli.py` accept the flag (ADR 0112's parity).
6. **`help --dev`.** The five research and benchmark commands leave `help --all` for `help --dev`; they still run, and completion still offers them. `help --all` points to `help --dev`.

## Alternatives rejected

- **Dropping `in <where>` from every gate line.** ADR 0042 §3's reason stands: a NO-GO in `compose:backend-test` and one in `workbench` are different fixes. Only the titles lose it.
- **Keeping the where in the title and adding the numbers after it.** The checks list cuts titles short, and where it ran is the least useful word there.
- **Renaming the decision `auto-merge`.** It is a policy key (`RISK_AUTO_MERGE_LEVELS`) and a value in verdict files, logbooks, fixtures and tickets; the line's words are the problem.
- **Advisory as a `failure` check under a green job.** The pull request still shows a red check.
- **Advisory as `success` or `skipped`.** Both misstate the verdict; `neutral` is GitHub's conclusion for a result that informs without deciding.
- **`fail-on: never` as the Action's default.** Existing required checks would start passing on a NO-GO without anyone choosing it. The template opts in instead, in a file the user reads before committing.
- **A new comment on every run.** It buries the pull request's conversation.
- **Finding the comment by its author** (`github-actions[bot]`). A custom token posts under another login; the marker works for both.
- **Rendering in Python.** The runner would need python3.
- **The footer in the entrypoint's `summary.md`.** On the first run the Action composes the summary (the line, init's summary, then the commands that commit the draft); a footer from the image would sit before the commands.
- **A hosted badge endpoint that reads verdicts.** A service to run and a privacy surface; shields.io covers both badges.
- **`--ci github` without `--apply`, into `LIGHTS_OUT_OUT`.** A second place to copy from, outside `.lights-out/`; the first run's draft artifact must stay `.lights-out/` and nothing else (ADR 0064 §4).
- **A copy of the workflow inside the wrapper.** Two copies to keep equal.
- **Removing the research commands.** The M24 workflow and the evaluations run them.
- **`comment: true` by default.** It needs `pull-requests: write`, which no existing caller grants: every one of them would get a warning per run.

## Consequences

- **The one that will hurt:** until the release that ships them, `fail-on`, `comment` and `init --ci github` exist on `main` only. The template and the two shims pin `v1.2.0`, where both inputs are unknown: GitHub warns, ignores them and enforces. The release commit moves the pins; the published wrapper gains `--ci` with it.
- Two runs of one check on one pull request can still race to post two comments. The template's concurrency group cancels the older run; another workflow with the same check name would not.
- A `neutral` check passes a required check. The docs say so beside `fail-on`.
- `./go gates`, the tower's logs and `try` print the new words. The transcripts in the tutorial and the board's sample lines show the old ones until they are updated.
- The footer's links point at `main`, so they can be ahead of the version that judged.
- **Numbers and where they come from:** 60,000 bytes for the comment's summary: GitHub rejects a comment body over 65,536 characters (its API's error says so), less a margin for the marker and the cut note (the margin is a decision). 10 pages of 100 comments: 100 is the API's largest page; 10 is a decision. The badge colour: a decision.
