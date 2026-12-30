# ADR 0146 — The port nobody declared, and the files the Dockerfile copies that git does not hold

- Status: accepted
- Amended by [ADR 0156](0156-python-without-a-lockfile.md) (2026-12-30): §4 is reversed for every Python repository with no lock, httpbin included: init resolves one into the contract, and the deps gate refuses a lock whose manifest declares something else at HEAD; no rule puts it where a Dockerfile wants `requirements.txt`, so httpbin's image still does not build
- Date: 2026-12-21
- Milestone: M103
- Amends: [ADR 0143](0143-real-repository-fixes.md) §6 (the port) and §8, with its rejected alternative on `target/`; [ADR 0100](0100-init-drafts-the-plane-half.md) (what init drafts)

## Context

Five of the eight repositories of the board ([ADR 0142](0142-real-repository-corpus-and-coverage-scoreboard.md)) reach the rollback, the same five in the runs of 2026-12-11, 12-14 and 12-21, with the control green each time. Three stop earlier:

- **podinfo** has no `EXPOSE`. init drafts 8000, and the app listens on 9898, a default in its Go code.
- **swagger-petstore** copies `target/jetty-home` and `target/*.war`, which `mvn package` makes and `.gitignore` excludes.
- **httpbin** has no lockfile, and its Dockerfile adds a `requirements.txt` that only its CI generates.

The first two are common shapes, not oddities of these repositories: `EXPOSE` is optional documentation, and a Java Dockerfile often copies the jar or war of a build that ran before it.

## Decision

1. **init observes the port when the Dockerfile declares none.** Only when there is an engine socket, `detect_container` resolved no `EXPOSE`, and the committed contract has neither `WORKLOAD_PORT` nor `WORKLOAD_HEALTH_PROBE`. After the draft is written and before the baseline, init builds `backend` as `up` would, starts it alone under a compose project of its own (`lo-observe`), and scans it from the plane's `probe` service. No port is published.
   - **One open port, the same in two scans in a row:** it goes in the draft as `WORKLOAD_PORT` and `WORKLOAD_HEALTH_PROBE=tcp:<port>`, under `# Provenance, measurement: …`. An `http:` probe from a `HEALTHCHECK` is kept. 8000, the default, is written as the probe only, as today.
   - **Anything else:** the draft is unchanged, its comment says why, and init goes on. The cases are several ports (the comment lists them), none within 180 s, an image that does not build, and a container that exits.
   - Whatever happens, the project is taken down.
   - `up` still never changes port by itself. The scan is the one `ready.sh` had, moved to `core/portscan.py`, which both run in the probe container.

2. **An optional script in the contract, `image-inputs.sh`, makes what the Dockerfile copies and git does not hold.** It runs from the repository's root, in the throwaway image of the toolchain (ADR 0042 §2), never in lights-out's own container: a `workbench` toolchain gives it the workbench image. A `compose:` toolchain is refused with a line. It writes a tar to stdout and everything else to stderr.
   - `core/image_inputs.py` clones the workload's HEAD to `.crew/image-context/<key>`, where the key covers the commit and the script, adds the tar's files, and prints the directory. `up`, `publish` and `release` build the repository's own Dockerfile from it. The same key is prepared once.
   - **The tar is untrusted.** It is unpacked in a directory of its own with Python's `data` filter, then merged. A path the commit already holds, a path through a link, or a `.git` at any level is refused, and nothing is built.
   - Without the script nothing changes: the context is `WORKLOAD`.

3. **init drafts the script for Maven, and names the files otherwise.** init compares every `COPY` and `ADD` source of the Dockerfile with what git tracks. Sources from another stage or a URL, or with a variable, are left out. When every missing source is under a `target/` directory, `pom.xml` is at the root and no service is selected, it drafts:

   ```sh
   mvn -B -ntp -DskipTests package >&2
   tar -cf - -- target/jetty-home target/*.war
   ```

   with `sh ./mvnw` when the wrapper is tracked. Only plain path characters go into the script; any other source is named, not drafted. In every other case init prints one line with the missing paths and drafts nothing.

4. **httpbin: no fix.** ADR 0143 §5 stands, and the owner confirmed it on 2026-12-21. The board keeps the row, with its reason.

## Alternatives rejected

- **`up` adopts the port it finds.** The contract would no longer say what runs.
- **The lowest of several ports.** A guess that reads as evidence.
- **Reading the port from the source or the manifests.** Rejected in 0143 for the manifests; a flag's default in the code is the same guess, once per language.
- **New `workload.env` keys for the build command.** They change the v1 key set. An optional script has a precedent, `crew-prepare.sh`.
- **A Containerfile of ours in the contract, with a build stage.** It is a copy of the repository's Dockerfile that drifts from it, and the image deployed would no longer be theirs.
- **Compose `additional_contexts`.** The plane pins the classic builder, which has none.
- **Running Maven in the clone.** It runs third-party code beside the signing key.
- **A drafted lock for httpbin.** The versions do resolve, with every extra together. But the deps gate reads only the lockfile, so a drafted lock goes stale under a green gate unless the gate learns to compare it, and a third rule, that puts the lock where the Dockerfile wants `requirements.txt`, would serve one repository. The project's own README says that an image from a regenerated file is untested.

## Consequences

- **The one that will hurt:** with `image-inputs.sh`, the same commit can give different images. petstore's build downloads the `main` branch of swagger-ui. The signature and the SBOM attest the bytes built here, not that the commit determines them, and the deps gate does not see that download.
- `init --engine` now starts the application, not only its tests, when no port is declared. It costs one image build, which `up` reuses, and at most 180 s.
- An application that opens a second port later than two equal scans is recorded with the first one. The draft is still the user's to review, and `up` fails with the ports it finds.
- `-DskipTests` means that a build whose package needs its tests to run fails at `up`. The gates run the tests.
- 0143 refused to build `target/` because lights-out would judge files the repository does not have. The gates still judge only what git holds. The script is committed by the user and has the trust of a `RUN` line in the Dockerfile.
- A lights-out older than this one ignores the script and stops at the build, as today.
- Golden rule: the bundled app declares its port and has no script, so `./go demo` is unchanged. No key, no account.

| Number | Value | Provenance |
|---|---|---|
| Wait for a port | 180 s | `READY_TIMEOUT`'s value in the Makefile, the time `up` already gives the same container |
| Scans that must agree | 2 | Decision: the smallest number that can disagree |
| Rollbacks required | 7 | The owner's decision (2026-12-21), from the predictions below |

## Acceptance

On the landing branch the `board` job of `real-repos.yml` prints `GO: real-repos — 8/8 measured, control rolled back, <n> rolled back` with `<n>` at least 7, and the committed `docs/scoreboard/real-repos.*` files are that run's artifact. `./go ci`, `./go demo` and `wrapper-canary` are green on the runners. Each rule above has a test written from this ADR.

The table is a **prediction**.

| Repository | After `init` | Why |
|---|---|---|
| whoami, go-httpbin, pypiserver, docker-http-https-echo | rolled back | Unchanged: `EXPOSE` resolves |
| uv-docker-example | rolled back | 8000, now observed |
| podinfo | **rolled back** | One listener by default, 9898 |
| swagger-petstore | **rolled back** | `mvn package` makes both paths |
| httpbin | not run | §4 |

A predicted rollback that does not happen is reported here with its reason. The target does not move to fit the run.

**Result, 2026-12-21** (run 50863176445): `GO: real-repos — 8/8 measured, control rolled back, 7 rolled back`. Every row is as predicted.
