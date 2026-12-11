# Real repositories: where lights-out stops

<!-- Rendered by .github/real_repos.py from real-repos.json; do not edit. -->

**5 of 8 reached the automatic rollback of a bad canary; 1 of them after an init that passed.**

How far lights-out gets on repositories its authors did not write, with no edit to its draft or to them. It measures lights-out's coverage, not the quality of these projects.

Measured 2026-12-11 with lights-out 1.0.0 (built from commit d5a29962018e), in [this run](https://github.com/nicolaguglielmi/lights-out/actions/runs/48779341937).

| Repository | Stack | Init | After init | Port drafted | Minutes |
|---|---|---|---|---|---|
| [traefik/whoami](https://github.com/traefik/whoami/tree/1ce75d01b6978863647da42557a707a479da3a51) | go | passed | rolled back | 80 | 9.5 |
| [stefanprodan/podinfo](https://github.com/stefanprodan/podinfo/tree/1846c91c241ceee4f026ebfd90120ceff269f287) | go | **no baseline**: out of time after 900 s; run init again with --baseline-mode incremental, or --baseline-mode full, which has no limit | **stopped at up**: ready: envoy-canary backend tcp:8000 not ready after 180s; the container listens on 9898: set WORKLOAD&#95;PORT=9898 and WORKLOAD&#95;HEALTH&#95;PROBE=tcp:9898 in .lights-out/workload.env and commit | 8000 | 20.4 |
| [mccutchen/go-httpbin](https://github.com/mccutchen/go-httpbin/tree/8b1bc1433750404fefd2a419cda3720d3088701b) | go | **no baseline**: out of time after 900 s; run init again with --baseline-mode incremental, or --baseline-mode full, which has no limit | rolled back | 8080 | 17.7 |
| [astral-sh/uv-docker-example](https://github.com/astral-sh/uv-docker-example/tree/593da3bb16d207d5d08038e53c0d0d6f615512d5) | python | **no baseline**: the mutation run failed: the suite does not pass, runs no test, or the tool failed (see stderr) | rolled back | 8000 | 2.1 |
| [pypiserver/pypiserver](https://github.com/pypiserver/pypiserver/tree/066bc8b39ae9dd8890302f10e5e0c62b07489419) | python | **no baseline**: out of time after 900 s; run init again with --baseline-mode incremental, or --baseline-mode full, which has no limit | rolled back | 8080 | 19.8 |
| [psf/httpbin](https://github.com/psf/httpbin/tree/f7b02ae1c6f760a26d08e0e080097e6c9b2cc923) | python | **failed**: NO-GO: init — pyproject.toml found but no uv.lock beside it: the deps gate scans a lockfile (docs/adr/0015 §5); run &#96;uv lock&#96; and commit it | not run: no draft to go on with |  | 0.0 |
| [mendhak/docker-http-https-echo](https://github.com/mendhak/docker-http-https-echo/tree/184fd2ab87a9dfbac4d25f1260f6028df855aead) | javascript | **no baseline**: the mutation run failed: the suite does not pass, runs no test, or the tool failed (see stderr) | rolled back | 8080 | 2.4 |
| [swagger-api/swagger-petstore](https://github.com/swagger-api/swagger-petstore/tree/5cb909fc7780bc708151bce0014939acba8b212a) | java | **no baseline**: a score of 0.0 (0/78 mutants killed) is not above MUTATION&#95;MARGIN 0.1, so a gate on it could refuse nothing | **stopped at up**: lights-out: an image did not build (the error is above). lights-out builds the committed HEAD: a file git does not hold, such as a build output the Dockerfile copies, is not there (docs/adr/0143 §8). | 8080 | 6.5 |

## How to read it

- The stages are init, up, smoke, bad-commit and rollback. The commands are the ones in the user's guide, with two differences: init always runs with --engine, and the local copy has no remote.
- **Init failed, and the run went on:** init also measures a mutation baseline, and fails when it cannot. When it left a draft, the run commits that draft unedited and goes on. No guide tells a user to do this; it is here to measure the later stages.
- **No baseline:** init drafted the contract but could not measure a mutation baseline, so the mutation gate refuses every change under its scope until one is measured (ADR 0143). It is not counted as an init that passed.
- **The bad commit** is the same for every repository: a last stage on the repository's own Dockerfile that answers 500. It proves that a changed commit is built, signed, deployed and rolled back. It does not prove that a bug in the application's own code is caught.
- **Not measured:** a healthy release, so a false rollback would not show here.
- **Out of time:** 30 minutes for init, 30 for everything after it.
- **The control**, workloads/plain, passed all five stages in the same run.

The decisions are [ADR 0142](../adr/0142-real-repository-corpus-and-coverage-scoreboard.md) and [ADR 0143](../adr/0143-real-repository-fixes.md). The run is weekly; this page changes when a person commits its result.
