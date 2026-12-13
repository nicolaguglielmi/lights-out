# ADR 0141 — An opt-in, read-only GCP investigation for the ops-triage role: two pinned sre-plugin skills as prompt text, run by the gemini-cli harness behind a recording gcloud shim under a viewer identity; a finding enters the incident document only as evidence whose quote a recorded command printed

- Status: proposed
- Date: 2026-12-07
- Milestone: M101
- Amends: [ADR 0044](0044-incident-in-postmortem-out.md) §1, §3, §5 (optional `evidence`/`investigation` keys, the `evidence:<n>` anchor); [ADR 0109](0109-continuous-orchestration-auto-incident-and-alert-webhook.md) §1 (`AUTO_INVESTIGATE_ON_ROLLBACK`); [ADR 0041](0041-claude-code-and-codex-harnesses.md) §11 (two guard patterns); [ADR 0104](0104-cloud-delivery-plugins-and-outside-conformance.md) §1 (an investigator identity in `gcp-cloud-deploy/infra`); plan §4, `AgentHarness` row (`gemini-cli` gains an optional `investigate.sh`).

## Context

The owner wants GoogleCloudPlatform/sre-plugin (Apache-2.0) to be usable by the ops role when lights-out delivers on GCP (L2/L3). It should run as an opt-in, read-only, pinned investigation step whose output enters the incident document as evidence. ops-triage (ADK) still files the post mortem. It is not an export into the plugin's format, it does not replace ops-triage, and it adds no seventh role.

**Verified in code (this checkout, 2026-12-07).**
- `core/incident.py` writes `{kind, name, window, release, alerts, logs, chain, traces?}` and is deterministic.
- `core/ops_loop.on_rollback` also adds `exemplars` and redacted logs. It runs `AUTO_POSTMORTEM_ON_ROLLBACK` as a non-fatal skip, and `core/triage.mitigate` calls it.
- `core/postmortem.py anchor_evidence` knows `release`, `pr`, `merge`, `ticket`, `log`, `alert` and `trace`.
- ADR 0044 §3: "The model writes no times."
- ops-triage runs `HARNESS=adk` (`roles/ops-triage/role.env`, `TIMEOUT_S=900`). Its input is the incident document, and replay keys on that document's canonical JSON (ADR 0020 §2).
- `adapters/gemini-cli` (pinned 0.61.0-preview.0) installs the role prompt as `~/.gemini/GEMINI.md`, runs `gemini -p … --approval-mode yolo`, puts `guard.sh` on every tool, and leaves only through `core/egress.sh`.
- `adapters/claude-code` (2.1.311) runs `--tools Bash,Edit,Read,Write --setting-sources user --strict-mcp-config`.
- Neither image has gcloud. `guard.sh` is byte-identical in four adapters.
- `ci/vendor-free.sh` bans `cloud[ _-]?deploy` in `core/`, so core cannot test DELIVERY for GCP.
- `profiles/l2.env` and `profiles/l3.env` set `MODEL_PROVIDER=gemini`, `AGENT_HARNESS=gemini-cli` and `DELIVERY=cloud-deploy`.
- `plugins/cloud/gcp-cloud-deploy/infra/main.tf` has a runtime SA, a deployer SA (`clouddeploy.releaser`, `run.developer`, `artifactregistry.writer`) and a GitHub WIF binding.

**Read at the pin (commit `1af0c19efd6854e3d818633b1d42830c4a6455bf`, tag 0.1.25, 2026-12-04).**
- `policies/policy.toml` allows `gcloud` with no argument filter.
- `safe-sre-investigator` setup grants `roles/viewer`, `roles/iam.securityReviewer`, `roles/storage.objectViewer` and `roles/monitoring.dashboardEditor` (a write role). It keeps a key file under `~/.config/gcloud`, and it cites `setup_safe_kubectl.sh` and `k8s_readonly_role.yaml`, which are absent at the pin.
- The skills assume a user: they ask for the project, ask for approval, spawn a background subagent (`invoke_subagent`), file bugs with `gh` and propose a Google Doc.
- `cloud-monitoring` requires the `google-monitoring` MCP server. `cloud-logging` falls back to `timeout 60 gcloud logging read`.
- `postmortem-generator` writes a model-authored `timeline.csv` in US/Pacific time.
- Upstream has no NOTICE file. The plugin's `GEMINI.md` is guidance for the plugin's own contributors.

## Decision

1. **No port, no adapter, no role.**
   - ops-triage gains a second prompt, `roles/ops-triage/investigate.md`.
   - The `gemini-cli` AgentHarness gains an optional second entry, `investigate.sh`, beside `run.sh`. It is an optional verb, the way the Tracker gained `put`.
   - `./go investigate INCIDENT=<file>` (`core/investigate_cmd.py`) runs `adapters/$AGENT_HARNESS/investigate.sh`.
   - M101 writes this entry for `gemini-cli` only, the harness of L2/L3. The prompt layout does not depend on the harness.
2. **What is loaded: two skills as text, not the plugin.**
   - `adapters/gemini-cli/investigate/sre-plugin/` vendors, unmodified, `skills/investigation-entrypoint/SKILL.md`, `skills/cloud-logging/SKILL.md` and `LICENSE`.
   - It also holds a `PIN` file (repo, commit, tag, date, sha256 of each file, checked by `sha256sum -c` at image build) and a README that states origin, "unmodified" and why only these two.
   - The entrypoint writes `GEMINI.md` = `investigate.md` followed by the two skill texts, labelled as reference that the rules above override.
   - Not loaded, each for a reason:
     - `cloud-monitoring` (needs MCP, see Alternatives);
     - `safe-sre-investigator` (its job is a setup we must not run);
     - `postmortem-generator` (a second author of the post mortem, model times, `gh` bugs, Google Docs);
     - `policy.toml`, the scripts, and the plugin's `GEMINI.md`.
   - No MCP server: the guard denies every `mcp_` call.
3. **The headless prompt.** It says that no user will answer, and gives the answers the skills ask for: `GCP_PROJECT`, `GCP_REGION`, `CLOUD_RUN_SERVICE` and `CLOUD_DEPLOY_PIPELINE` (the variables `gcp-cloud-deploy/env.sh` already reads), the UTC window, the release, and the incident id, which is the incident `name`.
   - It forbids:
     - investigation-entrypoint steps 2, 5 and 6 (subagents, actuation, re-discovery);
     - any mitigation or write command;
     - bug filing, Google Docs and MCP;
     - the skills' scripts (not installed);
     - `gcloud auth` and `gcloud config`.
   - It also forbids writing any time outside a quote.
   - The final message is one JSON object, or the content of a single `json` code fence: `{hypothesis, confidence: high|medium|low, evidence: [{claim, command: <n>, quote}]}`.
4. **Read-only comes from identity. Three layers, and IAM is the boundary.**
   - **IAM.** `infra/main.tf` gains a `<service>-investigator` SA with exactly `roles/logging.viewer`, `roles/run.viewer` and `roles/clouddeploy.viewer`. It gets no `roles/viewer`, no monitoring role, no private-log role and no key.
     - `investigator_members` (default empty) get `roles/iam.serviceAccountTokenCreator` on it.
     - The repo's WIF principal set gets `roles/iam.workloadIdentityUser` on it.
   - **Token.**
     - `INVESTIGATE_TOKEN_FILE` holds a short-lived access token minted outside lights-out:
       - locally, the user's `gcloud auth print-access-token --impersonate-service-account=<investigator>` (default lifetime 3600 s);
       - in CI, the auth action with `token_format: access_token`.
     - It is mounted read-only at `/run/secrets/gcp-access-token` (a path the guard already denies), as `CLOUDSDK_AUTH_ACCESS_TOKEN_FILE`.
     - `investigate.sh` refuses `GOOGLE_APPLICATION_CREDENTIALS`. It never passes `GCP_ACCESS_TOKEN` or `CLOUDSDK_AUTH_ACCESS_TOKEN` to the container, and it never mounts ADC.
   - **Pre-flight, in the workbench, before any model call.** `POST cloudresourcemanager…/v3/projects/<p>:testIamPermissions`, token on curl's stdin (ADR 0128), checks a fixed list of write permissions:
     - the deployer's (`run.services.update`, `clouddeploy.releases.create`, `artifactregistry.repositories.uploadArtifacts`, `iam.serviceAccounts.actAs`);
     - plus `resourcemanager.projects.setIamPolicy`, `logging.sinks.create` and `monitoring.dashboards.update`.

     If any of them is granted, the run refuses. This catches the likeliest mistake: the user's own token.
   - **Defense in depth.**
     - The `gcloud` on PATH is our shim. It allows only `list|describe|read` verbs of the `logging`, `run` and `deploy` groups.
     - The shared `guard.sh` adds `google-cloud-sdk` (the real binary's path) and `crew-commands` (the record directory).
5. **Recording shim and egress.**
   - For every call, the shim:
     - allocates `n` atomically (`mkdir`);
     - writes `n.json` `{n, argv, exit, refused}`, `n.out` and `n.err` to `/var/log/crew-commands` (the host's `<run>/commands`);
     - prints `[command n]` on stderr;
     - passes stdout through.
   - Refused calls are recorded too.
   - Egress, through ADR 0046's proxy, allows the provider, `logging.googleapis.com:443`, `run.googleapis.com:443`, `${GCP_REGION}-run.googleapis.com:443` and `clouddeploy.googleapis.com:443`.
   - `CLOUDSDK_CORE_DISABLE_PROMPTS=1`, the update check off and usage reporting off. If gcloud ignores `HTTPS_PROXY`, the `proxy/*` properties are set.
6. **Admission (`core/investigate.py`, stdlib, vendor-free, deterministic).**
   - A finding is admitted when:
     - command `n` exists, was not refused and exited 0;
     - `claim` and `quote` are non-empty;
     - `quote` is a substring of `n.out`, or of one string value of it when `n.out` parses as JSON. That second case covers the escaping in gcloud's JSON.
   - Every other finding is listed with its reason in `investigation.rejected`; none is dropped silently.
   - The document gains two keys:
     - `evidence: [{claim, command: argv, exit, output_sha256, quote}]`;
     - `investigation: {source, harness, provider, model, hypothesis, confidence, commands, refused, rejected, input_sha256}`. `source` (`sre-plugin@<sha>`) and `model` (the served id) are copied as data from the adapter's `run.json`, so core names no vendor.
   - No model time enters. A quote carries the API's own timestamp when it has one.
   - "At least one admitted" is part of the definition, not a threshold. With zero admitted the result is `NO-GO` and the incident is not rewritten.
   - `core/postmortem.py` accepts the two optional keys and the anchor `evidence:<n>`. That anchor prints `$ <argv>` and the quote verbatim; otherwise P6 reads `names no evidence in the incident`.
   - `roles/ops-triage/prompt.md` gains that anchor, and the post mortem header gains one investigation line.
7. **Surface, refusals, the auto path and budgets.**
   - `./go investigate INCIDENT=<file>` runs these steps:
     1. It validates the document (P1–P3 of ADR 0044).
     2. It finds the entry; a missing entry gives `NO-GO: investigate — AGENT_HARNESS=<h> has no investigate entry; adapters/gemini-cli has one (docs/adr/0141)`, with the second part discovered by glob.
     3. It runs the entry into `.crew/investigations/<name>/`. Before reading any key, the entry refuses on DELIVERY: `NO-GO: investigate — DELIVERY=<d> is not on Google Cloud; the investigation reads Cloud Logging, Cloud Run and Cloud Deploy with a viewer identity and runs only with DELIVERY=cloud-deploy or outside/gcp-cloud-deploy (docs/adr/0141)`. The entry's last stderr line is the reason.
     4. It admits.
     5. It writes `$INCIDENT_OUT/<name>.json`, never the input in place.
     6. It prints `GO: investigate — <k> evidence admitted, <r> rejected, <c> commands (<source>, <harness> <model>): <path>`.
   - A rollback starts a paid run only with `AUTO_INVESTIGATE_ON_ROLLBACK=on`. It defaults to `off`, and `core/start.py` never turns it on. It runs after the incident and before the optional post mortem, as a non-fatal skip like ADR 0109's.
   - Budgets go in `roles/ops-triage/role.env`: `INVESTIGATE_TIMEOUT_S=900`, `INVESTIGATE_MAX_TURNS=30`, `INVESTIGATE_TOKEN_BUDGET=2000000`, with THINKING as the role's (`low`).
8. **Determinism and replay.**
   - The harness run is not deterministic. Its directory is the file the incident document reads.
   - Admission over the same document and directory gives the same bytes.
   - A document that was never investigated keeps today's bytes and its replay keys.
   - An investigated document is a new ops-triage input, so at L0 it gets ADR 0044's "no recording" NO-GO.
9. **Proof.**
   - **Cold, in `./go ci`:** `core/tests/test_investigate.py` checks admission rules, rejection reasons, the fence, zero-admitted, byte identity and an unchanged un-investigated document. There are also the evidence anchor in the post mortem tests, `AUTO_INVESTIGATE_ON_ROLLBACK` on and off, and the investigator roles in `ci/tests/test_cloud_plugins.py`.
   - **Engine, in `./go harness-conformance`:** new cases for an adapter that has `investigate.sh`. They run against the scripted model, a declared stub downstream gcloud with canned output, and a stub IAM endpoint. They cover:
     - the DELIVERY and token refusals;
     - the pre-flight refusal;
     - a shim refusal that is recorded;
     - guard denials;
     - one forged quote rejected and one real quote admitted;
     - the token absent from every artefact;
     - the budget stops.
   - **Live:** only on the owner's test project, run locally, after the owner approves the estimate (§Provenance). Its artefacts stay in `.crew/` because the outputs carry project ids. An amendment records the counts, tokens and cost.
10. **Pin bump.** A bump is its own commit with these steps: re-copy the files at the new commit, update `PIN`, review the SKILL.md diff as a prompt change, pass `./go harness-conformance`, and do a live run before merge.

## Alternatives rejected

- **Exporting our post mortem into the plugin's format:** the goal is evidence in. A second format out would be a second document to keep true.
- **Replacing ops-triage:** that loses the anchors, the Tracker tickets and `adk eval`. The plugin also asks a user and files `gh` bugs.
- **A seventh role:** `ci/roles.sh` forbids it. **A new port, or an `sre-plugin` adapter:** plan §4 forbids adapters outside its table, and a port needs two implementations.
- **Loading the plugin or extension** (`claude --plugin-dir`, `gemini extensions link`): it would load all of `skills/`, including `gcp-mcp-setup`, which generates API keys, and the safe-sre setup. It would also depend on each CLI's loader, consent and Skill-tool behaviour at our pins. Prompt text does not.
- **Running safe-sre-investigator's setup:** it grants a write role and keeps a key file.
- **Trusting `policy.toml`:** it allows every gcloud command, and yolo mode bypasses policy anyway.
- **Read-only by prompt or shim alone:** both are string filters. **`roles/viewer`:** it reads the whole project. Three service viewers cover what the prompt allows.
- **The managed Logging or Monitoring MCP:** the documented roles are `roles/logging.admin` or `roles/monitoring.admin` plus `roles/mcp.toolUser`, and MCP results would bypass the shim's record.
- **The model's timeline converted from US/Pacific and windowed:** it needs tz data and a "near the window" threshold with no provenance, and it breaks ADR 0044 §3.
- **Running on the host:** the host has only podman, git and a shell, and the user's full credentials are in reach there.
- **Fetching at build by sha:** it needs network and a trusted archive checksum, and a bump becomes invisible in review. Two vendored text files are smaller.
- **An `INVESTIGATE=sre-plugin` selector:** it has one value, and it would put the vendor in core. **A Claude Code entry now:** L2/L3 run gemini-cli, and there is one paid live run.
- **Committing the live run as a fixture:** it contains private project data (CLAUDE.md).

## Consequences

- **The one that hurts: production logs and resource descriptions leave GCP for the model provider.**
  - They land in a local incident document.
  - `logging.viewer` reads every non-data-access log in the project, not only the service's.
  - The README must say so before anyone turns it on.
- **An admitted quote proves a command printed it, not that the claim is true** (ADR 0044's limit, again). The record is also written inside the model's container: a model that deliberately writes there through an obfuscated path defeats the check. The guard stops only the plain path.
- **The investigation cannot read time series.** Metrics evidence stays the canary's own SLO numbers in the incident until a viewer-only MCP path is proven live.
- **Recordings warn.** The `prompt.md` change makes the ops-triage recordings warn until the owner re-records them (`./go record-evals PROFILE=l1 ROLES=ops_triage`).
- **The investigate image is about 200 MB larger** (the gcloud archive). It is built only by `./go investigate` and the conformance run. Bundled Python on arm64 is unverified.
- **The egress host set is unmeasured until the live run.** A `DENY` line names any host that is missing.
- **The token outlives the run** (3600 s against 900 s) in a file the user owns.
- **The guard's `.env` substring can false-deny filters** such as `jsonPayload.environment`.

## Golden-rule check

`./go demo` gains no stage, and `./go ci` stays cold. At L0 `AGENT_HARNESS=replay` has no entry, so the result is one NO-GO line and no container, key or GCP account is needed. gcloud exists only in a stage that nothing at L0 builds. **Passes.**

## Done when

- `./go ci` passes.
- `./go demo` is green and unchanged.
- `./go harness-conformance CONFORMANCE_HARNESS=gemini-cli` prints `GO: harness-conformance`.
- `./go investigate INCIDENT=fixtures/incidents/demo-rollback.json` prints exactly the L0 NO-GO line and exits 1, with the fixture byte-identical.
- With `PROFILE=l1`, the same command prints the DELIVERY NO-GO line with no key set.
- The owner, after approving the spend: `./go investigate PROFILE=l2 INCIDENT=<incident> INVESTIGATE_TOKEN_FILE=<file>` prints `GO: investigate — …`, and `./go postmortem INCIDENT=<same>` prints GO with at least one `evidence:` anchor. Then the status becomes `accepted`.

## Provenance

| Number | Value | From |
|---|---|---|
| `INVESTIGATE_TIMEOUT_S` | 900 s | Inherited: `roles/ops-triage/role.env` (plan §2) |
| `INVESTIGATE_MAX_TURNS` | 30 | Decision: half the dev-worker's 60. An investigation reads; it does not edit and test. Re-set from the live run's `run.json` |
| `INVESTIGATE_TOKEN_BUDGET` | 2,000,000 | Measurement × decision: 63,415 tokens a call on Gemini (M24, `roles/dev-worker/role.env`) × 30 = 1,902,450, rounded up |
| Live run estimate | about $0.25 | Scaled from `role.env`'s "3,900,000 tokens ≈ $0.48 at the cached price". The owner approves it before the run |
| Token lifetime | 3600 s | External: the gcloud default (`print-access-token --lifetime`) |

## Verified on the web (2026-12-07)

- Claude Code `--plugin-dir` loads a session-only `@inline` plugin (code.claude.com/docs/en/plugins/cli-reference, …/plugins/loading). Not used.
- Gemini CLI ignores `allow` and yolo in extension policies; `extensions install` takes `--consent` (geminicli.com/docs/extensions/reference, updated 2026-11-25; describes a newer CLI than our pin). Not used.
- gcloud: `CLOUDSDK_AUTH_ACCESS_TOKEN_FILE` and `auth/access_token_file`, plus the `roles/iam.serviceAccountTokenCreator` requirement (docs.cloud.google.com/sdk/docs/authorizing). The default lifetime is 3600 s and the maximum is 43200 s with the org policy (…/sdk/gcloud/reference/auth/print-access-token).
- Managed MCP: `https://logging.googleapis.com/mcp` and `https://monitoring.googleapis.com/mcp` accept OAuth (IAM) or API keys, and list admin roles plus `mcp.toolUser` (…/logging/docs/use-logging-mcp, …/monitoring/docs/use-monitoring-mcp).
- The roles exist: `logging.viewer` (…/iam/docs/roles-permissions/logging), `run.viewer` (…/run/docs/reference/iam/roles), `clouddeploy.viewer`, including rollouts and releases (…/deploy/docs/iam-roles-permissions), and `monitoring.viewer` (…/iam/docs/roles-permissions/monitoring).
- `projects.testIamPermissions` takes `POST …/v3/projects/*:testIamPermissions` (…/resource-manager/reference/rest/v3/projects/testIamPermissions).
- **Not verified:** whether gcloud honours `HTTPS_PROXY`; bundled Python on the arm64 archive; whether `logging.viewer` suffices for the Logging MCP.

## Amendments

### Amendment 2026-12-13 (M101 build)

The decision above stands. The build differs from the text in these places.

1. **Owner's approval, 2026-12-13.** The owner approved three departures: the two skills ship as prompt text, the investigation runs on the `gemini-cli` harness only, and there is no Cloud Monitoring.
2. **The Google Cloud CLI pin.** The CLI is pinned by the multi-arch index digest of Google's image `gcr.io/google.com/cloudsdktool/google-cloud-cli:595.0.0-slim` (looked up 2026-12-13) and copied into the `investigate` stage of the image. It is not a `release.env` archive with a sha256 per architecture. An adapter's `release.env` is reserved by `ci/harness-shape.sh` for the harness CLI's own pin.
3. **Where the output lives.** The investigated document is written to `.crew/investigations/<name>/incident.json`, beside the run, never over the input. The shim's record lives in `.crew/investigations/<name>/commands`, a sibling of `OUT`, mounted at `/var/log/crew-commands`. The model's `OUT` mount never exposes it.
4. **The record's shape.** The shim records argv with `gcloud` as its first element.
5. **A third guard pattern.** The guard gained `CLOUDSDK_`, which covers gcloud's settings, the token file path included.
6. **Conformance seams.** They are `CONFORMANCE_GCLOUD` and `CONFORMANCE_IAM_URL`, honoured only with `CONFORMANCE=1`.
7. **Clone only.** `./go investigate` is a clone-only command (`core/cli.py`, `surface="clone"`). The `lights-out` wrapper refuses it and names `./go`, because it needs compose and the engine.
