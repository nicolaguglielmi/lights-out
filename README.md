# lights-out

**Your AI agents ship code. Who checks it?**

lights-out judges every pull request an agent opens with numbers, not opinions: the tests a change adds must fail without it, the mutants on its changed lines must die, and nothing may leave the files its ticket declares. What passes takes 5% of the traffic, rolls itself back on errors, and waits for one human GO before 100%. With Claude Code, Codex or Gemini CLI at the keyboard.

A lights-out factory runs in the dark because its safety systems are trusted. This is that system, for a factory of AI coding agents.

| 1. Add the Action to your pull requests | 2. Read GO or NO-GO, with the number | 3. Let the canary roll back |
|---|---|---|
| One check run per pull request, one line per gate: risk, secrets, weakened tests, dependencies, static analysis, tests, mutation, test-proof. | `NO-GO: mutation — 5/8 mutants on changed lines killed (0.625 < 0.666); survivors on stderr`, the line that stopped Claude Code's first live run. | The merged change takes 5% of real traffic beside stable. A bad error rate or p95 rolls it back, nobody paged. 100% waits for a person. |

**Try the gates on your repository.** You need podman or docker, and git:

```sh
uv tool install lights-out-gates   # the lights-out wrapper and the light tier, Python 3.11+
cd ~/code/your-repo
lights-out doctor                  # engine, git, image, key: one line each
lights-out init --apply --commit   # drafts .lights-out/, the contract the gates read, and commits it
lights-out gates                   # the eight gates on the last commit
lights-out test-proof              # or one gate: the tests a change adds must fail on its base
```

**Or watch the whole loop** on the app that ships with it, from a ticket to a canary that rolls itself back, with no account and no API key:

```sh
git clone https://github.com/nicolaguglielmi/lights-out.git && cd lights-out && ./go demo
```

<p><img src="docs/assets/demo-replay.svg" alt="A terminal replay of ./go demo: seven numbered steps, a canary at 5% judged and rolled back by itself on its error rate, ticket 0001 taken from a request through eight gates to a merge, a canary and a rollback, and the last line GO: demo, milestone M9, 441s to rollback" width="100%"></p>

*Replay of [GitHub Actions run 52380198854](https://github.com/nicolaguglielmi/lights-out/actions/runs/52380198854) (the `stranger` workflow's demo job on a clean runner), timed by the run's own log and sped up 25×. Every line is the terminal's; the runner's path is shortened and long lines wrapped.*

[![ci](https://github.com/nicolaguglielmi/lights-out/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/nicolaguglielmi/lights-out/actions/workflows/ci.yml) [![PyPI](https://img.shields.io/pypi/v/lights-out-gates)](https://pypi.org/project/lights-out-gates/) [![License](https://img.shields.io/github/license/nicolaguglielmi/lights-out)](LICENSE)

**In your agent:** in Claude Code, `claude plugin marketplace add nicolaguglielmi/lights-out`, then `claude plugin install lights-out@lights-out`: the light tier as `/lights-out:gates`, and a hook that stops a commit the gates refuse. Codex and Gemini CLI have the same: [the Codex plugin](docs/use-on-your-repo.md#the-codex-plugin), [the Gemini CLI extension](docs/use-on-your-repo.md#the-gemini-cli-extension). Listings in Anthropic's plugin directory and the Gemini CLI gallery are not up yet ([from a catalog](docs/use-on-your-repo.md#from-a-catalog)).

<details>
<summary><b>Eight words this README uses</b></summary>

| Word | What it means here |
|---|---|
| **perimeter** | The files a ticket says its change may touch. A diff with one file outside opens no pull request. |
| **contract** | `.lights-out/` in your repository: the test command, the mutation scope and baseline, the runners, your thresholds. A pull request is judged by the contract at its base, so it cannot loosen what judges it. |
| **toolchain** | Where your tests run when a gate needs them: the workbench, an image you name, or a service of your `compose.yaml` (`TOOLCHAIN_IMAGE`). |
| **workbench** | lights-out's own container, with Python, Node, git and the gates' tools. `./go` runs everything in it, so your machine needs only podman or docker, git and a shell. |
| **plane** | The services a release runs on, locally: a code host, Envoy for the canary, Prometheus, flags, a registry and the app. `./go up` starts it, `./go down` stops it. |
| **tower** | The state machine that moves each ticket from the request to the release, one step at a time. Only the tower moves a ticket. |
| **band** | One of the four groups of the tower's states on the console's kanban: spec, build, test, release. A person can pause a band. |
| **L0 / L1** | The levels. L0 replays model answers recorded once: no key, no cost, what `./go demo` runs. L1 runs the agents live on your model key. L2 and L3, on Google Cloud, are optional. |

</details>

## Next to what you may already use

| | What it does | What it does not do |
|---|---|---|
| **AI review bots** (CodeRabbit, PR-Agent) | A model reads the diff and writes review comments and suggestions. | Its verdict is a model's reading, not a number you can run again; it does not show that a new test fails without the change. |
| **Mutation tools** (Stryker, mutmut) | Change your code in small ways and count how many changes your tests catch. | They measure the tests, not the rest of the change (secrets, dependencies, scope) or the release. lights-out runs one under its mutation gate: Stryker for JavaScript and TypeScript, cosmic-ray for Python. |
| **Guardrail libraries** (Guardrails AI, NeMo Guardrails) | Check what a model says or calls at runtime: structure, topics, personal data. | They do not judge the code an agent writes or the release it ships. |
| **Argo Rollouts** | Canary and blue-green delivery on Kubernetes, with analysis and automatic rollback. | It starts after the merge and does not judge the pull request. lights-out can drive it as its delivery (`DELIVERY=argo-rollouts`). |
| **lights-out** | Numeric gates before the merge, a perimeter per ticket, a canary after it that rolls itself back, one human GO. | It does not review code for meaning, so it sits beside a review bot, not in place of one. It is proven on few real repositories so far (below). |

## What is real and what is recorded

- **Real:** the gates, the signed build, the canary, the metrics, the rollback and the audit chain. Nothing in them is simulated.
- **Recorded:** without a key no model is called. The agents replay answers recorded once against the Gemini API (`fixtures/`); `./go demo-rework`, `./go demo-network` and `./go demo-mainline` replay patches written by hand and say `model none`. With a key and `PROFILE=l1` the agents run live.
- **Live, on Claude:** the first live run (`claude-code`, ticket 0001, 2026-11-04) is the gates doing their job: the coding role's change was stopped by the mutation gate, 5 of 8 mutants killed, 0.625 under the 0.666 threshold. Nothing merged.
- **Live, on a repository not written for lights-out:** ten small, low-risk tickets on tenacity, once per provider. Claude Code merged 10 of 10, two through a mutation rework; Gemini CLI merged 7, the other three stopped at `TOKEN_BUDGET` with no PR. One run each, no review, no human gate: not a benchmark ([the dataset](docs/scoreboard/m24-tenacity.json)).
- **Eight open-source repositories, every week:** on the latest board (2026-12-26) 7 of 8 reach the automatic rollback of a bad canary; init passes on 4 of 8; on 3 more the repository has no test that runs, so init drafts a contract with no mutation baseline, and says so. The first board, 2026-12-10, had 1 of 8. [The board](docs/scoreboard/real-repos.md) says where each one stops. "7 of 8" is not "any repository".
- **Pull requests written by coding agents:** 29 merged ones, by Copilot, Devin, Claude and Cursor, replayed through the gates on pinned commits. 6 could be judged: init stopped on 14 (unpinned requirements, several services in one repository, no source directory found) and the suite failed in our container on 9. Test-weakening refused 2 of 15; test-proof and mutation refused none. [The study](docs/scoreboard/agent-prs.md) ([ADR 0153](docs/adr/0153-what-the-gates-say-about-agent-pull-requests.md)) judges neither the agents nor the projects.
- **The Action** is proven on lights-out itself and on one repository that is not, [a small probe](https://github.com/nicolaguglielmi/lights-out-probe/pull/1), with the published image pulled in the job.
- **lights-out judges itself:** every push and pull request here runs the Action on its own change, with the contract in [`.lights-out/`](.lights-out/workload.env) and a judge built from the base. Its test gate is `make ci`, every self-check the repository has; SAST and mutation cover `core/`, about a quarter of the code's lines, against a measured baseline of 0.39. The shell, about a fifth, has no mutation score: there is no mutation tool for POSIX sh.
- **Not yet:** nothing needed a review or the human gate on a codebase not written for lights-out; OpenAI and Z.ai were not run live; the coding harnesses' network stays open, because each must reach its provider. For plane commands `./go` hands its toolchain container your engine's socket, which is full control of the engine: run it where that is acceptable.

Every item, level by level: [the reference](docs/reference.md#what-is-real-and-what-is-recorded).

## Quick start: the demo

**You need** podman or docker, and git. Nothing else: no account, no key, no cloud.

| Your machine | Install once |
|---|---|
| macOS | `brew install podman`, then `podman machine init --cpus 4 --memory 6144` |
| Linux | `sudo apt-get install -y podman` (or `dnf`), then `systemctl --user enable --now podman.socket` |
| Docker | Nothing to set when podman is not installed. With both, put `CONTAINER_ENGINE=docker` before `./go`. |

`./go` uses `CONTAINER_ENGINE` when it is set, else podman, else docker. Tested: podman on Linux (the `stranger` workflow) and on macOS, docker on Linux (the dev container, in the same workflow). Docker Desktop on macOS is not tested.

```sh
git clone https://github.com/nicolaguglielmi/lights-out.git
cd lights-out
./go demo
```

`./go demo` checks your machine first: it starts a stopped podman machine, and moves a port another program holds to a free one and tells you which. Then one line per step, as in the replay above. At the end it opens the run's own console on ticket 0001: the request, the spec gate, the pull request and its eight gates, the merge, the canary at 5%, and the rollback with its reason. [The same page for the latest run on main](https://nicolaguglielmi.github.io/lights-out/console/snapshot.html#ticket/0001) needs nothing installed.

**How long.** On a clean GitHub runner, cold, with the toolchain image built in the run and ports 3000 and 8080 held by other servers, `./go demo` took 441 s to `GO: demo` in the replayed run, and 441–586 s over the ten green runs of the `stranger` workflow between 2026-12-24 and 2026-12-29. The first line's "About … on this machine" is an estimate: the last run's times on that machine, or fixed defaults on the first. Everything the tools print is in `.crew/demo/run.log`; `LIGHTS_OUT_VERBOSE=1 ./go demo` shows it as it goes.

**Nothing installed?** [![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/nicolaguglielmi/lights-out?quickstart=1) runs the same `./go demo` in your browser. It needs a GitHub account and uses your Codespaces quota (a 4-core machine); then `./go console` and the forwarded port 8098.

**Then, on your own repository:** `./go try ~/code/your-repo` drafts its contract, runs the eight gates on its last commit, and prints the three commands that keep the draft.

<details>
<summary><b>Every <code>./go</code> command</b>, beyond the demo</summary>

```sh
./go start           # guided setup (Junior or Expert), writes a non-secret .crew/start-plan.env
./go next            # inspect repo, contract, tickets and logbook; print the exact next step ([MODE=junior|expert] [--json])
./go cloud-setup     # stage Terraform and OIDC workflows for a cloud Delivery plugin: CLOUD=<provider> [SLO_MODE=proxy|otel]
./go registry-conformance  # six-case Registry suite on REGISTRY (zot or oci-registry)
./go flags-conformance     # six-case Flags suite on FLAGS (flags-file, flags-http, or flagd)
./go corpus          # verify 40 synthetic repository shapes across eleven stacks, monorepos and stateful templates
./go watch           # continuous tower orchestrator draining EVENT_BUS: [ONCE=1] [POLL_S=<sec>]
./go alert-webhook   # normalize an alert JSON payload or serve a fail-closed HTTP webhook on localhost:8097: [ALERT_FILE=<json>]
./go auto-incident   # generate a deterministic incident JSON from a rolled-back .crew/release.json
./go demo-seam-plain # attach an uninstrumented workload and prove the proxy SLO rollback with no app /metrics
./go demo-triage     # an alert becomes ranked hypotheses, 3 seconds, nothing to start
./go demo-mainline   # main stays green without a queue: a moved perimeter goes to rework, a red main is bisected and the culprit reverted
./go incident        # build an incident document from the last release record: NAME= FROM= TO= [LOGS=<file>] [TICKET=<id>]
./go postmortem INCIDENT=<file>   # an incident document becomes a post mortem and tickets
./go demo-postmortem # replay the post mortem of the demo-rollback incident (needs a recording, see below)
./go record-postmortem PROFILE=l1 # record that answer once, with your Gemini key
./go up              # start the local plane (about 15 s once downloaded)
./go demo-rollback   # just the self-rollback, about a minute
./go demo-dast       # the passive DAST scan at staging both ways: a leaky canary rolled back; pulls a 1.2 GB scanner, off in ./go demo
./go board           # the pipeline explained, and live while the plane runs: localhost:8099
./go map             # the project map: tickets, files, tests, ADRs and pages of one commit, in .crew/map.sqlite
./go console         # the console: kanban, specs, a new-request editor, each ticket's timeline, post mortems, go-for-launch: localhost:8098
./go request TICKET=<id>   # start a ticket before the code: the product role asks or confirms, then the spec gate
./go answer TICKET=<id> ANSWER="<text>"   # answer its open question, then the product role again
./go pause BAND=build REASON="<text>"     # the tower holds the band's steps (spec, build, test, release)
./go unpause BAND=build REASON="<text>"   # lift it and request the held steps again
./go close TICKET=<id> OUTCOME=dropped REASON="<text>"   # close a ticket at rest: dropped, superseded or pivoted
./go down            # stop everything
```

</details>

## From zero to hero

Seven levels, each asking a little more than the one before, each ending on the one line that proves you got there. [The tutorial](docs/tutorial.md#from-zero-to-hero) opens with them, every command and output from a real run.

| Level | What you do | Time |
|---|---|---|
| [0. See it](docs/tutorial.md#level-0-see-it) | [The frozen console](https://nicolaguglielmi.github.io/lights-out/console/snapshot.html#ticket/0001) of a real run: a canary rolled back by itself. Or [the site](https://nicolaguglielmi.github.io/lights-out/), [a video tour](https://nicolaguglielmi.github.io/lights-out/media/overview.mp4) and [the board](https://nicolaguglielmi.github.io/lights-out/board/) | 1 min |
| [1. Run the demo](docs/tutorial.md#level-1-run-the-demo) | `./go demo`, [above](#quick-start-the-demo): the same, on your machine or in a codespace | 7–10 min |
| [2. The gates on your repository](docs/tutorial.md#level-2-the-gates-on-your-repository) | `./go try`, the wrapper, or the Action on a pull request ([below](#gates-on-your-repository)) | about 15 min |
| [3. Your thresholds, a ticket, the intake](docs/tutorial.md#level-3-your-thresholds-a-ticket-the-intake) | `policy.env`, a ticket's perimeter, `./go intake` | about 30 min |
| [4. Your service in the plane](docs/tutorial.md#level-4-your-service-in-the-plane) | a canary of your code, rolled back by itself | 1–2 h |
| [5. Live agents at L1](docs/tutorial.md#level-5-live-agents-at-l1) | agents on your tickets, with a budget and the provider you choose ([below](#agents-on-your-repository)) | about 30 min |
| [6. Your CI/CD](docs/tutorial.md#level-6-your-cicd) | Flagger, GitLab CI, Jenkins ([below](#toward-production)) | it depends |

## Gates on your repository

The Action posts the gates on every pull request as one check run, with one line per gate in its summary ([on the Marketplace](https://github.com/marketplace/actions/lights-out-gates)):

```yaml
permissions:
  contents: read
  checks: write
steps:
  - uses: actions/checkout@v7
    with:
      fetch-depth: 0
  - uses: nicolaguglielmi/lights-out@v1.4.0
```

The gates read a contract committed in your repository, `.lights-out/`, and judge a range by the contract at its base. On a repository with none, the first check is NO-GO, because nothing may judge without a contract at the base. That check also carries the fix: a contract drafted from the base, its three small files in the check's summary, the whole draft attached to the run, and the two commands that commit it. One commit, and the next check is judged.

**Or start advisory.** Copy [`surfaces/github-actions/lights-out.yml`](surfaces/github-actions/lights-out.yml) into `.github/workflows/`, or let `lights-out init --apply --ci github --commit` write and commit it with the contract. With `fail-on: never` a NO-GO is a neutral check and the job stays green, and `comment: true` keeps one comment on the pull request up to date. The title carries the evidence, as in the Action's own test: `GO: gates — risk low, eligible for auto-merge; mutation 1/1 killed (1.000 >= 0.900)`. The Action merges nothing. A repository it judges can say so:

```md
[![gated by lights-out](https://img.shields.io/badge/gated_by-lights--out-1f2328)](https://github.com/nicolaguglielmi/lights-out)
```

`gates: test-proof` or `gates: test-integrity` runs one part. Each is also an Action of its own, `nicolaguglielmi/lights-out/actions/test-proof@v1.4.0` and `nicolaguglielmi/lights-out/actions/test-integrity@v1.4.0`, with a Marketplace page of its own (`nicolaguglielmi/test-proof`, `nicolaguglielmi/test-integrity`). On [the probe's pull request](https://github.com/nicolaguglielmi/lights-out-probe/pull/1), each in a job of its own with the first pull of the published 0.3.0 image inside the time, the Action posted its check in 27 s, `test-proof` in 14 s and `test-integrity` in 25 s ([probe run 42589663783](https://github.com/nicolaguglielmi/lights-out-probe/actions/runs/42589663783), 2026-11-09). [The guide](docs/use-on-your-repo.md#the-action) has the details.

**On your machine**, the `lights-out` wrapper runs `init` and the gates from the gates image, `ghcr.io/nicolaguglielmi/lights-out-gates:1.4.0` (amd64 and arm64, about 190 MB to download), inside your repository, with the commands at the top of this page. `uv tool install lights-out-gates` installs it with the light tier. Without Python, the wrapper alone is one POSIX `sh` file:

```sh
mkdir -p ~/.local/bin   # any directory on your PATH
curl -fsSL -o ~/.local/bin/lights-out https://raw.githubusercontent.com/nicolaguglielmi/lights-out/v1.4.0/lights-out
chmod +x ~/.local/bin/lights-out
```

On a clean GitHub runner, with the image built in the job, `lights-out init` took 19 s and `lights-out gates` 7 s on `workloads/minimal/` as a repository of its own (the `stranger` workflow's package job, in the replayed run). Init recognizes eleven stacks: Python, JavaScript, TypeScript, Go, Rust, Java, Kotlin, .NET, PHP, Ruby and Swift; the weekly board covers four of them on real repositories.

- **Each command prints one line**, named for itself. `lights-out help` lists the first day's commands, `lights-out help --all` every one. `lights-out gates` judges the last commit, a range (`BASE=` and `HEAD=`), or what is staged (`STAGED=1`).
- **Your repository is mounted read-only**, except for `init --apply` and `genesis`, which say so on stderr. The gate commands never mount your engine's socket; the opt-in plane and workflow commands do, with a one-line notice ([the reference](docs/reference.md#the-image-the-wrapper-and-the-action)).
- **The images are signed keyless** with Sigstore, through GitHub's OIDC token; [the reference](docs/reference.md#the-image-the-wrapper-and-the-action) has the `cosign verify` command. Tags are mutable: to pin the image, set `LIGHTS_OUT_IMAGE` to its digest (in the Action, the `image` input).
- **Without an engine**, once the contract is committed, `lights-out-gates --light` (or `uvx lights-out-gates --light`, with no install) runs the gates that need only git and Python in under a second, and its line names the four that need the image.
- **With git alone**, [a `pre-commit` and a `pre-push` hook](docs/use-on-your-repo.md#plain-git-hooks) run the light tier before each commit and the full gates before each push. [The hook recipes](docs/use-on-your-repo.md#hook-recipes-for-coding-agents) run them before a coding agent commits.

## Agents on your repository

From a clone of lights-out (or with `lights-out start` and `lights-out next`):

```sh
./go start                   # guided setup, Junior or Expert
./go next                    # inspect the current state and print the exact next command
./go init ~/code/your-repo   # attaches a clone of HEAD and drafts .lights-out/ in the clone
./go gates                   # judges the last commit: no plane, no key, no engine socket when the toolchain is the workbench
```

`./go init` never writes to your repository (a JavaScript workspace gets one contract at its root; `INIT_SERVICE=<subdir>` targets one service of a monorepo). It infers the stack, writes `workload.env` with a provenance line over every value, plus `worker.md`, `policy.env` and the stack's runners, and measures `MUTATION_BASELINE` over the whole scope, on a sample of mutants when the scope is large. With a `Containerfile` or `Dockerfile` it also drafts the plane half: `compose.yaml`, flags, `smoke.sh` and `load.sh`. Copy `.attached/.lights-out/` into your repository and commit it. On the workbench, `./go gates` runs your repository's tests in lights-out's container, on this machine: attach only a repository you would run here.

- **Works:** the eight gates on the gates half alone. With the plane half, the canary and its rollback on your stable image, judged by the thresholds in `.lights-out/policy.env`. A change to `.lights-out/` never merges on its own.
- **Needs a model.** There are no recordings of your code, so on your repository the agents run at L1 only: `GEMINI_API_KEY` for the coding roles (the free tier), or `AGENT_HARNESS=claude-code` with `ANTHROPIC_API_KEY`, or `AGENT_HARNESS=codex` with `OPENAI_API_KEY`, or `AGENT_HARNESS=claude-code MODEL_PROVIDER=zai` with `ZAI_API_KEY`. The dev-worker may spend up to 2.6M tokens per run, 3.9M on Gemini (`roles/dev-worker/role.env`).
- **Or a model on your own machine.** `MODEL_PROVIDER=local` runs the roles on a server of yours (Ollama, llama.cpp, LM Studio, vLLM): no key, no account. `./go local-model` says whether this machine is enough and which model. Set `AGENT_HARNESS=claude-code` and `DECIDE=structured` with it ([the steps](docs/use-on-your-repo.md#a-model-on-your-own-machine)). Only the plumbing is tested, with scripted servers and a 2.7 GB model that wrote one file: a ticket has never been finished on a local model here, so its quality and its time are unknown, LM Studio, vLLM and macOS are read and not run, and Anthropic does not support Claude Code with other vendors' models.
- **No tests? A first suite, proposed.** When your suite runs no test, init writes a ticket into the draft that proposes one, new test files plus the test command's file, and starts nothing. Started, the agents and the gates take it to a pull request whose merge is yours (`./go demo-first-suite`, [ADR 0154](docs/adr/0154-a-first-suite-proposed-as-a-ticket.md)).
- **Your own orchestrator:** OpenHands, Paperclip or Gas Town can call the gates as a fail-closed check before a merge: [OpenHands](surfaces/orchestrators/openhands.md), [Paperclip](surfaces/orchestrators/paperclip.md), [Gas Town](surfaces/orchestrators/gastown.md). They are recipes, tested against the CLI's contract, not run against live servers of those tools.

`test-reviewer.md` and `architect.md` in the contract's `roles/` add instructions to a reviewer, and `mcp.json` gives the dev-worker MCP servers ([customize the agents](docs/use-on-your-repo.md#agents)). [The guide](docs/use-on-your-repo.md) says what `.lights-out/` holds, what each key says, what the plane needs and how to write tickets.

## The console

<p><img src="https://nicolaguglielmi.github.io/lights-out/media/console-kanban.jpg" alt="The console's kanban: lists for the tower's states under four bands, Spec, Build, Test and review, Release, a card per ticket with its labels, whose turn it is and who has the ball"></p>

`./go console` serves it on localhost:8098: a kanban where every card says whose turn it is, a role's or yours, each ticket's timeline from the request to the release, an overview of what waits for a person, and [the agent network, replayed](https://nicolaguglielmi.github.io/lights-out/media/network.mp4) (`./go network` prints the same in the terminal). A person can pause a band, so the tower moves no ticket into or through it, and close a ticket at rest with an outcome and a reason; the kanban itself moves no card. [The reference](docs/reference.md#the-console) describes every screen.

**Ops without the plane:** `./go postmortem` turns an incident document into a post mortem whose timeline entries are anchored to ids the document holds, and files every action item as a ticket. An anchored timeline is not a true one: the check stops invented releases and log lines, not a wrong story about real ones ([the tutorial](docs/tutorial.md#ops)).

## Toward production

What exists today, each opt-in, none yet run end to end on a repository of yours:

- **Pull requests on GitHub.** With `CODE_HOST=github` and a token, the pull request lands on your GitHub repository instead of the plane's Gitea. There is no deploy to your production.
- **Delivery on Kubernetes:** `DELIVERY=argo-rollouts` drives your Rollout with kubectl ([its README](adapters/argo-rollouts/README.md)); `DELIVERY=flagger` keeps Flagger's own analysis and rollback and holds its promotion for go-for-launch ([its README](adapters/flagger/README.md)). Both pass the same conformance suite on a k3s node beside the plane.
- **Your CI as a surface:** [Jenkins](surfaces/jenkins/Jenkinsfile), [GitLab CI](surfaces/gitlab-ci/.gitlab-ci.yml) and [CircleCI](surfaces/circleci/config.yml) post the gates' line as a commit status. Each is proven locally (`./go demo-jenkins`, `./go demo-gitlab-ci`, `./go demo-circleci`), not on a real controller.
- **GitLab as a code host:** `CODE_HOST=gitlab`, proven by `./go gitlab-conformance`. The full tower on GitLab does not fit beside the plane on a 4.5 GiB VM.
- **An adapter of your own,** outside the repository, admitted only when its port's conformance suite said GO on its exact bytes (`ADAPTERS_PATH`).
- **Cloud delivery plugins** for GCP, AWS, Azure and Hetzner (`plugins/cloud/`, `./go cloud-setup`), contract-tested against stub CLIs; live runs need your own cloud account. Google Cloud ran on a real project on 2027-01-01: a broken version at 5% was rolled back by itself ([measurements](docs/adr/0159-what-the-first-live-run-on-google-cloud-changed.md)).
- **Your metrics:** `./go verify METRICS_URL=<any Prometheus-compatible endpoint>` judges your own canary with the active `slo.promql`.
- **An incident investigation on Google Cloud,** read-only, guided by two SRE skills of [GoogleCloudPlatform/sre-plugin](https://github.com/GoogleCloudPlatform/sre-plugin), by Riccardo Carlesso (program lead) and the plugin's contributors (`./go investigate`, on the `gemini-cli` harness). A finding enters the incident only if a recorded `gcloud` command printed its quote. Off unless you ask; run against a real project on 2027-01-01 ([how, and what it reads](docs/production.md#8-an-investigation-on-google-cloud-opt-in)).

Two commands say how far you are:

```sh
./go doctor --level l2        # what L2 still lacks, one line per item, then NO-GO or GO
./go production-readiness     # GO only when delivery, metrics, secrets and the human gate all hold
```

At L0 it is NO-GO by construction. [Toward production](docs/production.md) has every key behind these decisions, its default and where the default comes from.

## If something goes wrong

Run `./go doctor` first: one line per item (the engine, its API socket, git, the workbench image, the plane's ports, and whether the key your profile needs is set, by name, never the value), then `GO: doctor` or `NO-GO: doctor — <items>`.

| You see | Do this |
|---|---|
| `preflight: ports  3000 is held by …: the code host moves to 3001` | Nothing: `./go demo` and `./go up` moved it and wrote it to `.crew/ports.env`. A port you set in `.env` is never moved. |
| `NO-GO: preflight — port 5050 … cannot move` | The registry's port is part of every image's name. Stop what holds it (the line names it), then run again. |
| `NO-GO: preflight — a lights-out plane started from <dir> is running` | Run `./go down` in that directory first: one plane at a time. |
| `Cannot allocate memory`, or everything crawls | `podman machine stop`, `podman machine set --memory 6144`, `podman machine start` |
| `GO: demo … a first run: over the 900s budget, reported, not judged` | Everything worked; the first download and build were slow. Later runs are judged against the 900 s. |
| `NO-GO: demo — rollback reached, but … > 900s budget` | The engine is usually short of memory or CPU, or other containers are running. `./go down`, then `./go demo` again. |
| `NO-GO: launchpad — …: cannot judge: …` | Prometheus could not answer, so the canary was rolled back without a verdict. `./go down`, then `./go demo`; if it repeats, open an issue with the line. |
| Every `./go up` recreates every container (podman 4.9.3, the Ubuntu 24.04 package) | A bug of that podman's Docker-compatible API, not of your plane; the demo works with it. |
| Anything else | `./go down`, then `./go demo` again. Still stuck? Open an issue with `.crew/demo/run.log`. |

## Next

- [The tutorial: the demo read stage by stage, then your own repository](docs/tutorial.md)
- [How it works, every command, every level, the coding harnesses](docs/reference.md)
- [Architecture](docs/ARCHITECTURE.md) and the [design decisions](docs/adr/)
- [Contributing](CONTRIBUTING.md), [roadmap](ROADMAP.md) and [ideas, in Discussions](https://github.com/nicolaguglielmi/lights-out/discussions/categories/ideas)

## Credits

lights-out builds on other people's work, copied unmodified, pinned by commit and under its own license:

- [GoogleCloudPlatform/sre-plugin](https://github.com/GoogleCloudPlatform/sre-plugin) (Apache-2.0): the two SRE skills behind `./go investigate`, by Riccardo Carlesso (program lead) and the plugin's contributors.
- [mattpocock/skills](https://github.com/mattpocock/skills) (MIT): the `tdd` skill the coding roles can carry.

## License

Apache License 2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE). Third-party files under `third_party/` keep their own licence, next to them.
