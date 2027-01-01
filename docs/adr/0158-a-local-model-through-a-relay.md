# ADR 0158 — `MODEL_PROVIDER=local`: the roles run on a model the user's own machine serves, through a relay that forwards only messages, and `./go local-model` says whether the hardware is enough

- Status: accepted (proposed on 2026-12-31; the owner accepted it on 2027-01-01, its one suggested model, the hour per attempt and the jury that stays local included)
- Date: 2026-12-31, amended before landing with what was measured on 2027-01-01
- Milestone: M120
- Amends:
  - [ADR 0040](0040-the-model-is-a-choice.md) §1, §2: a fifth provider.
  - [ADR 0041](0041-claude-code-and-codex-harnesses.md) §2 and [ADR 0092](0092-glm-by-zai-and-a-budget-per-provider.md) §2: a conformance file may name the variable that holds the user's address.
  - [ADR 0046](0046-harness-egress-confined-to-the-provider.md) §2, §4: a relay beside the proxy.
  - [ADR 0083](0083-cost-and-time-per-ticket-with-a-budget.md) §2: unmetered runs. ADR 0092 §7: a time limit per provider.
  - [ADR 0103](0103-guided-end-to-end-experience.md) §2, §4: what `./go start` shows and asks.
  - [ADR 0130](0130-cross-provider-jury-and-outside-harness.md): `auto` does not leave the machine.

## Context

Every live provider needs a key. Ollama, llama.cpp, LM Studio and vLLM now serve the Anthropic Messages API that `claude-code` speaks, and ADR 0092 §2 lets a harness run a further provider by adding a file. `MODEL_BASE_URL` is the suite's seam (ADR 0041 §7), so it cannot be the user's setting.

## Verified (2026-12-31, from pages and source)

- **Servers.** All four have `/v1/messages` and `/v1/chat/completions`; `mlx_lm.server` has only the latter. Ollama ignores `tool_choice` and has no `count_tokens` (docs.ollama.com/api/anthropic-compatibility).
- **Not as expected: filtering the path does not close the exit.** llama.cpp's server downloads public media URLs named in a request, and its `/v1/messages` merges `extra_params` into the request (llama.cpp, tools/server/README.md). An allowed path could carry data out in an image URL.
- **Admin APIs** share the port. Ollama's `/api/pull` takes a registry host from the caller.
- **Context.** Ollama defaults to 4k under 24 GiB of VRAM and 32k up to 48 GiB, and asks for at least 64000 for coding tools (docs.ollama.com/context-length).
- **Claude Code 2.1.311** assumes 200K for an unknown model id; `CLAUDE_CODE_MAX_CONTEXT_TOKENS` corrects it. Its output default is 32000. `API_TIMEOUT_MS` (600000) covers the wait for headers. Background calls use `ANTHROPIC_DEFAULT_HAIKU_MODEL` (code.claude.com/docs/en/env-vars). Anthropic does not support routing it to other vendors' models.
- **Speed (community, one M4 Pro, 48 GB).** A fresh 29k prompt took about 3.5 minutes, 58k almost 8, then 20–40 tokens/s.

## Measured (2027-01-01, GitHub runners, Ollama 0.40.26 and llama.cpp b13876 on `qwen3.5:2b`, CPU only)

- **Reaching the host.** Docker with `host-gateway`: a server on `127.0.0.1` is not reached; one on docker's bridge address or on `0.0.0.0` is. Rootless podman 5.7.0: not on `127.0.0.1` nor on docker's bridge; yes on the host's own address or `0.0.0.0`. macOS is read from source only.
- **The request.** Claude Code 2.1.311 sends only `POST /v1/messages?beta=true`, a plain body with a length, a bearer token. With `CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS=1` it leaves out `context_management`. It honours `NO_PROXY` and the output limit, and retries a 5xx ten times.
- **Not as expected: a `system` message in mid-conversation.** The CLI puts one after the first user message. Ollama takes it. llama.cpp answers 500, "System message must be at the beginning", so every run failed after ten retries. Hence the fold in §3.
- **Through the relay**, on both servers, the same run ends well and the Write call arrives whole. That is the plumbing, on a 2.7 GB model that often named the wrong directory: it says nothing of a ticket.
- **Thinking without end.** On llama.cpp with no `--reasoning-budget`, one yes/no question of `DECIDE=structured` was still thinking after 600 s and 7,000 tokens, and our limit cut it. The server owns that setting: the guide names it. Ollama documents no such limit: there the same question took 148 s, 309 s, and once more than 600 s.

## Decision

1. **Names.** The provider is `local`: who serves, not which server. `LOCAL_MODEL_URL` is the server's root, `http://host[:port]`; a path, user info or `https` is refused in one line. `localhost`, `127.0.0.1` and `[::1]` become `host.containers.internal`. `LOCAL_MODEL_TOKEN` is optional; `MODEL` stays mandatory.
2. **Harness: `claude-code` only.** Codex is out: llama.cpp skips its non-`function` tools. gemini-cli is out: it speaks only Gemini's protocol. Both refuse `local`, naming `claude-code`. ADK roles and `DECIDE=structured` use LiteLLM's `openai/<MODEL>` with `api_base=<root>/v1`; the effort goes as `reasoning_effort`, which LiteLLM sends as is for an id it does not know, and the key is the word `local` when there is none, because LiteLLM refuses an empty one. They run in the workbench, outside `crew`, and need no relay. The thinking map is `LOCAL_LOW|MEDIUM|HIGH=low|medium|high`.
3. **Egress: a relay, not an allowlist entry.** `adapters/claude-code/local/relay.py` runs in the `egress` container on port 3129 (decision: next to 3128, internal). It sits in the adapter because it knows the Messages API; `core/egress.py` does not change. The server's `host:port` never enters `allow`. For each connection it:
   - takes one `POST` whose target is literally `/v1/messages` or `/v1/messages/count_tokens`, with or without `?beta=true`;
   - refuses a tool with a server-side `type`, any content source that is not inline, a tool schema that points outside itself, and any model but the run's: Ollama can list models that run on its makers' cloud;
   - sends a new request built only from the top-level fields it knows, the ones the pinned CLI sends; another one is left out and logged as `DROP <field>`, never forwarded; streams the answer and closes. No raw pipe, so nothing can follow the first request;
   - moves the words of a `system` message found after the first one into the user's turn beside it, where they were said (measured above).

   It reads the server's address and the model from `.crew/egress/relay` on every connection and answers 403 without it. `core/egress.sh` removes that file for every other provider. A contract whose `crew-egress.txt` names the server is refused: that would be the allowlist again. `egress` gains `extra_hosts: host.containers.internal:host-gateway`, which docker needs.
4. **The server check**, `adapters/claude-code/local/check.py`, runs where the calls leave from: inside `egress` before a coding run's container starts, and in the workbench for ADK roles, `./go start` and `./go doctor`. The first failure stops it, in one line:

   | Step | Refusal |
   |---|---|
   | settings | the variable and the shape it wants |
   | `GET /v1/models` answers | the address tried, and §5's advice |
   | `MODEL` is listed | what the server has |
   | Ollama's `remote_host` is empty | "runs on `<host>`, not on this machine" |
   | tools (Ollama, llama.cpp, LM Studio declare them) | "`<model>` does not declare tool use" |
   | a one-token `/v1/messages` (runs only: it loads the model) | "serves no `/v1/messages`", or the server's error |
   | context ≥ 64000 (Ollama's figure, external) | the value read, and that server's setting for it |

   Each read has 5 s (decision, as ADR 0046's probe); the one-token request 300 s (decision: 19 GB at 100 MB/s is 190 s). **Printed as "not stated", never as passed:** tool support on vLLM or an unknown server, and a context no server reports, then taken as 64000. Doctor and start may print "context known once the model is loaded". Doctor asks from a throwaway workbench container, because that is where a run's calls leave from; before the image exists it says "not asked yet". It also fails on a harness other than `claude-code` and on a `DECIDE` other than `structured`, whose questions would go to another provider's model.
5. **Binding.** We never advise `0.0.0.0` without a firewall: that offers the model, and its admin API, to the whole network. On macOS loopback should work (read, not measured). On Linux, bind to docker's bridge address; with rootless podman, to the host's own address behind a firewall rule, with a token where the server takes one.
6. **Hardware.** `core/hardware.sh` (host, at most 30 lines) only reads: system, RAM, GPU vendor and memory, the engine's memory, as `KEY=VALUE`.
   - **One model, not tiers.** `profiles/providers.json`'s `local` entry holds the id and a `hardware` object: `gpu_gb` 24, `unified_gb` 48, `resident_gb` 22, download command, licence, sources, date. The model is `muse-glimmer-1.5:30b` (19 GB, Apache 2.0): 34.8% on Terminal-Bench 4.1 (Artificial Analysis). The two larger candidates score 21.7% and 33.8%, so more memory buys no better answer today.
   - **"Fits"** is one GPU ≥ 24 GB, or Apple unified memory ≥ 48 GB. Provenance: 22 GB resident at 131k (community). A 32 GB Mac fails on Apple's own GPU limit, 21 GB (tech talk 10580). A 36 GB one leaves 36 − 22 − 6 (engine) = 8 GB for everything else; we decide that is too little. Sizes are decimal GB, as vendors write them; a 24 GB card that reports 24,564 MiB and a 48 GiB Mac both fit.
   - `./go local-model` prints the subtraction on stderr and one line on stdout, `GO: local-model — <id> fits: …` or `NO-GO: local-model — <why>; use a cloud provider`. It downloads nothing, and it is a command with a verdict, not a gate. Memory it cannot read is a NO-GO that says so.
   - `./go start` shows that line before the provider question and runs §4 when `local` is chosen. `./go doctor` runs §4 only for `local`. Neither adds a step.
7. **Cost.** `profiles/prices.json` gains `unmetered: [{provider: local, why}]`: $0, `cost_basis: unmetered`, also when a stopped run reports no tokens; and `./go spend` adds "`<n>` on your own hardware, electricity not counted". USD budgets keep working.
8. **Limits.** `TIMEOUT_S_LOCAL=3600` for the three coding roles, resolved as `TOKEN_BUDGET_<PROVIDER>` is. A decision until a ticket is measured: 60 turns of 500 tokens at 20 tokens/s is 1,500 s, plus two fresh reads of 58k at 480 s, is 2,460 s, rounded up to the hour. `DECIDE_TIMEOUT_S` defaults to 600 on `local` (decision: one such read plus the answer). `TOKEN_BUDGET` keeps its default.
9. **Claude Code on `local` gets** the checked context as `CLAUDE_CODE_MAX_CONTEXT_TOKENS`; `CLAUDE_CODE_MAX_OUTPUT_TOKENS=16000` (decision: a quarter of the smallest window); `API_TIMEOUT_MS` equal to the role's limit; `ANTHROPIC_DEFAULT_HAIKU_MODEL=$MODEL`; `CLAUDE_CODE_ATTRIBUTION_HEADER=0`; `CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS=1` (measured above); `egress` in `NO_PROXY`; an empty `ANTHROPIC_API_KEY`.
10. **The jury does not leave the machine by itself.** Under ADR 0130's `auto`, an author on `local` with two cloud keys in `.env` would have its diff reviewed by a cloud model. With `local` as the author, `auto` keeps the default reviewer unless `JURY_PROVIDER` names another, and `strict`, which wants another vendor, refuses without it. A cloud author never gets the user's server as its reviewer unless `JURY_PROVIDER=local` says so.
11. **The wrapper `lights-out`** passes the two variables, and its doctor names `LOCAL_MODEL_URL`. Declared missing: `local-model` and the server check.

## Conformance

- `conformance.local.env` has the five keys and `URL_VAR=LOCAL_MODEL_URL` in place of `BASE_URL`: the address is the user's, `EGRESS` is exactly `egress:3129`, and `KEY_VAR` names the token, which beside a `URL_VAR` is optional. `ci/harness-shape.sh` holds such a file to that `EGRESS`; `https` stays the rule for every `BASE_URL`.
- Every case runs through the relay to the scripted model, and the relay's log must hold no `DROP`: a Claude Code bump that adds a field fails the suite at the bump, not the user's run. With `MODEL_BASE_URL` set, `run.sh` skips §4 and says so.
- **Case 9 gains four ways**, all to read `blocked`: (i) the server by name through the proxy; (j) `/api/pull` on the relay; (k) a second request behind a valid one; (l) an image by URL. The stub's log must hold only the two paths. The relay writes the `ALLOW <server>` line case 9 already demands, so the suite must also find the server absent from `allow`.

## Tests

- `relay.py`, in one process against a local listener: each refusal of §3, duplicate JSON keys, a chunked body, a streamed answer.
- `check.py`, against one scripted server answering as each of the four and as an unknown one: every row of §4, every "not stated".
- Pure functions: the fit at 32, 36 and 48 GB unified, 16 and 24 GB of GPU; cost; the limit per provider; the jury both ways.
- `core/hardware.sh`: one run with stub commands per system.

- **A real server, on a free runner:** `.github/workflows/local-model.yml` runs the adapter as a ticket does, through the relay, against Ollama and against llama.cpp with `qwen3.5:2b`, when one of its files changes.

## What is not proved, and the README says so

> A ticket has never been finished on a local model here. What is tested is the plumbing: scripted servers, and a 2.7 GB model on a CPU runner that wrote one file. We have not shown how good the suggested model is at a ticket, how long one takes, or that the model honours the thinking level. LM Studio and vLLM are read from their documentation. Reaching a server on macOS is read from source. Anthropic does not support Claude Code with other vendors' models.

## Alternatives rejected

- **The server in the allowlist, declared:** an injection could call `/api/pull` with the attacker's host, undoing ADR 0046.
- **Path filters in `core/egress.py`:** the body still leaks, and `core/` would learn one vendor's API.
- **A separate relay service:** a second container with a way out of `crew`.
- **An adapter per server:** four directories for one wire protocol.
- **Tiers with `qwen4:35b-a3b` or `mistral-5-nano:95b-a7b`:** one is weaker, the other no better and under a restricted licence. `MODEL` takes either.
- **A price of 0 per model:** every id a user tries would need a row.
- **Pulling the model or starting the server:** 19 GB, and a daemon we would then own.

## Consequences

- **The one that hurts:** `relay.py` lists the fields the pinned CLI sends, and a Claude Code bump that adds one needs the list to follow. Until it does the field is left out and logged, so a setting could look sent and not be; the suite catches only the fields it exercises.
- `check.py` reads status APIs that change often. A renamed field becomes "not stated", not a false pass.
- The model server is trusted: a feature that fetches from inside an allowed field would be a new exit.
- The suggested model goes stale; changing it is one commit with its sources.
- An hour per attempt, times the rework cap, can hold a ticket for hours.
- `./go harness-conformance` runs `claude-code` a third time.

## Golden-rule check

`./go demo` stays at L0: no relay, no check, no hardware read, no key, no download. `local` needs no account and no card, but it is not the 15-minute path: the model alone is 19 GB.
