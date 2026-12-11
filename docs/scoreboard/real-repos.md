# Real repositories: where lights-out stops

<!-- Rendered by .github/real_repos.py from real-repos.json; do not edit. -->

**1 of 8 reached the automatic rollback of a bad canary; 0 of them after an init that passed.**

How far lights-out gets on repositories its authors did not write, with no edit to its draft or to them. It measures lights-out's coverage, not the quality of these projects.

Measured 2026-12-10 with lights-out 1.0.0 (built from commit 97d80b268295), in [this run](https://github.com/nicolaguglielmi/lights-out/actions/runs/48527862309).

| Repository | Stack | Init | After init | Port drafted | Minutes |
|---|---|---|---|---|---|
| [traefik/whoami](https://github.com/traefik/whoami/tree/1ce75d01b6978863647da42557a707a479da3a51) | go | passed | **stopped at up**: publish-zot: push lights-out-backend:sha-0167a200e06d75bdf7cbdf41769ab9303ab9ab3e failed | 80 | 1.6 |
| [stefanprodan/podinfo](https://github.com/stefanprodan/podinfo/tree/1846c91c241ceee4f026ebfd90120ceff269f287) | go | **out of time**: stopped after 1800 s, its budget | **stopped at up**: ready: envoy-canary backend tcp:8000 not ready after 180s | 8000 | 35.0 |
| [mccutchen/go-httpbin](https://github.com/mccutchen/go-httpbin/tree/8b1bc1433750404fefd2a419cda3720d3088701b) | go | **failed**: NO-GO: init — go.mod found but no go.sum beside it: run &#96;go mod tidy&#96; and commit go.sum alongside go.mod | not run: no draft to go on with |  | 0.0 |
| [astral-sh/uv-docker-example](https://github.com/astral-sh/uv-docker-example/tree/593da3bb16d207d5d08038e53c0d0d6f615512d5) | python | **failed**: NO-GO: init — in workbench: MUTATION&#95;CMD could not be measured; the draft is in &#126;/.local/state/lights-out/uv-docker-example/.lights-out with MUTATION&#95;BASELINE empty, see stderr | rolled back | 8000 | 2.2 |
| [pypiserver/pypiserver](https://github.com/pypiserver/pypiserver/tree/066bc8b39ae9dd8890302f10e5e0c62b07489419) | python | **failed**: NO-GO: init — in workbench: MUTATION&#95;CMD could not be measured; the draft is in &#126;/.local/state/lights-out/pypiserver/.lights-out with MUTATION&#95;BASELINE empty, see stderr | **stopped at up**: ready: envoy-canary backend tcp:8000 not ready after 180s | 8000 | 6.3 |
| [psf/httpbin](https://github.com/psf/httpbin/tree/f7b02ae1c6f760a26d08e0e080097e6c9b2cc923) | python | **failed**: NO-GO: init — pyproject.toml found but no uv.lock beside it: the deps gate scans a lockfile (docs/adr/0015 §5); run &#96;uv lock&#96; and commit it | not run: no draft to go on with |  | 0.0 |
| [mendhak/docker-http-https-echo](https://github.com/mendhak/docker-http-https-echo/tree/184fd2ab87a9dfbac4d25f1260f6028df855aead) | javascript | **failed**: NO-GO: init — no javascript source directory found: looked for src/ and lib/ at the root | not run: no draft to go on with |  | 0.0 |
| [swagger-api/swagger-petstore](https://github.com/swagger-api/swagger-petstore/tree/5cb909fc7780bc708151bce0014939acba8b212a) | java | **failed**: NO-GO: init — in docker.io/library/maven:3.9-eclipse-temurin-21: MUTATION&#95;CMD could not be measured; the draft is in &#126;/.local/state/lights-out/swagger-petstore/.lights-out with MUTATION&#95;BASELINE empty, see stderr | **stopped at up**: lights-out: compose up failed (see above). If a port is already taken: the plane publishes 8080, 3000, 5050, 8016, 9090 and 9901 on the host (8085 and 8086 too with the emulators); ./go up and ./go demo move a busy one by themselves (docs/adr/0093), and APP&#95;PORT, CODE&#95;HOST&#95;PORT, METRICS&#95;PORT, DELIV… | 8080 | 0.3 |

## How to read it

- The stages are init, up, smoke, bad-commit and rollback. The commands are the ones in the user's guide, with two differences: init always runs with --engine, and the local copy has no remote.
- **Init failed, and the run went on:** init also measures a mutation baseline, and fails when it cannot. When it left a draft, the run commits that draft unedited and goes on. No guide tells a user to do this; it is here to measure the later stages.
- **No baseline:** init drafted the contract but could not measure a mutation baseline, so the mutation gate refuses every change under its scope until one is measured (ADR 0143). It is not counted as an init that passed.
- **The bad commit** is the same for every repository: a last stage on the repository's own Dockerfile that answers 500. It proves that a changed commit is built, signed, deployed and rolled back. It does not prove that a bug in the application's own code is caught.
- **Not measured:** a healthy release, so a false rollback would not show here.
- **Out of time:** 30 minutes for init, 30 for everything after it.
- **The control**, workloads/plain, passed all five stages in the same run.

The decisions are [ADR 0142](../adr/0142-real-repository-corpus-and-coverage-scoreboard.md) and [ADR 0143](../adr/0143-real-repository-fixes.md). The run is weekly; this page changes when a person commits its result.
