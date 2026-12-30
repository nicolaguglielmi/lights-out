# Real repositories: where lights-out stops

<!-- Rendered by .github/real_repos.py from real-repos.json; do not edit. -->

**7 of 8 reached the automatic rollback of a bad canary; 4 of them after an init that passed.**

How far lights-out gets on repositories its authors did not write, with no edit to its draft or to them. It measures lights-out's coverage, not the quality of these projects.

Measured 2026-12-26 with lights-out 1.1.0 (built from commit 4611ffda2654), in [this run](https://github.com/nicolaguglielmi/lights-out/actions/runs/51981652606).

| Repository | Stack | Init | After init | First suite | Port drafted | Minutes |
|---|---|---|---|---|---|---|
| [traefik/whoami](https://github.com/traefik/whoami/tree/1ce75d01b6978863647da42557a707a479da3a51) | go | passed | rolled back |  | 80 | 3.7 |
| [stefanprodan/podinfo](https://github.com/stefanprodan/podinfo/tree/1846c91c241ceee4f026ebfd90120ceff269f287) | go | passed | rolled back |  | 9898 | 13.1 |
| [mccutchen/go-httpbin](https://github.com/mccutchen/go-httpbin/tree/8b1bc1433750404fefd2a419cda3720d3088701b) | go | passed | rolled back |  | 8080 | 3.9 |
| [astral-sh/uv-docker-example](https://github.com/astral-sh/uv-docker-example/tree/593da3bb16d207d5d08038e53c0d0d6f615512d5) | python | **no baseline**: the suite runs no test: the test command exited 5, no test ran | rolled back |  | 8000 | 3.0 |
| [pypiserver/pypiserver](https://github.com/pypiserver/pypiserver/tree/066bc8b39ae9dd8890302f10e5e0c62b07489419) | python | passed | rolled back |  | 8080 | 7.9 |
| [psf/httpbin](https://github.com/psf/httpbin/tree/f7b02ae1c6f760a26d08e0e080097e6c9b2cc923) | python | **failed**: NO-GO: init — pyproject.toml found but no uv.lock beside it: the deps gate scans a lockfile (docs/adr/0015 §5); run &#96;uv lock&#96; and commit it | not run: no draft to go on with |  |  | 0.0 |
| [mendhak/docker-http-https-echo](https://github.com/mendhak/docker-http-https-echo/tree/184fd2ab87a9dfbac4d25f1260f6028df855aead) | javascript | **no baseline**: the suite runs no test: package.json's scripts.test is npm's placeholder | rolled back |  | 8080 | 2.3 |
| [swagger-api/swagger-petstore](https://github.com/swagger-api/swagger-petstore/tree/5cb909fc7780bc708151bce0014939acba8b212a) | java | **no baseline**: the suite runs no test: the clean run passed and its JUnit reports count 0 tests | rolled back |  | 8080 | 4.2 |

## How to read it

- The stages are init, up, smoke, bad-commit and rollback. The commands are the ones in the user's guide, with two differences: init always runs with --engine, and the local copy has no remote.
- **Init failed, and the run went on:** init also measures a mutation baseline, and fails when it cannot. When it left a draft, the run commits that draft unedited and goes on. No guide tells a user to do this; it is here to measure the later stages.
- **No baseline:** init drafted the contract but could not measure a mutation baseline, so the mutation gate refuses every change under its scope until one is measured (ADR 0143). It is not counted as an init that passed.
- **First suite:** when the suite runs no test, init proposes a first suite as a ticket in the draft (ADR 0154). *proposed* names that ticket; no run here opens it. *merged* means the repository carries a first-suite ticket and init measured a baseline: that baseline may be the suite lights-out proposed, so the row is not counted as an init that passed. An empty cell: nothing was proposed, or the row was measured before ADR 0154.
- **The bad commit** is the same for every repository: a last stage on the repository's own Dockerfile that answers 500. It proves that a changed commit is built, signed, deployed and rolled back. It does not prove that a bug in the application's own code is caught.
- **Not measured:** a healthy release, so a false rollback would not show here.
- **Out of time:** 30 minutes for init, 30 for everything after it.
- **The control**, workloads/plain, passed all five stages in the same run.

The decisions are [ADR 0142](../adr/0142-real-repository-corpus-and-coverage-scoreboard.md) and [ADR 0143](../adr/0143-real-repository-fixes.md). The run is weekly; this page changes when a person commits its result.
