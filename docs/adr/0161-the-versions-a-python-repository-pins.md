# ADR 0161 — The versions a Python repository pins for uv

- Status: proposed (2027-01-02, for the owner; the plan that names it was approved the same day)
- Date: 2027-01-02
- Milestone: M117
- Amends: [ADR 0042](0042-gates-anywhere-init-and-the-toolchain-contract.md) §6, [ADR 0102](0102-more-stacks-go-typescript-python-fallbacks.md) §1 and [ADR 0156](0156-python-without-a-lockfile.md): how a drafted command calls uv.

## Context

In the study of merged agent pull requests ([ADR 0153](0153-what-the-gates-say-about-agent-pull-requests.md)) three of the Python suites that were red in our image never started. uv stopped them:

- `required-version` in `pyproject.toml` or `uv.toml`: ``Required uv version `>=0.13.4` does not match the running version `0.12.13` `` (prefect, otari).
- `.python-version`: `No interpreter found for Python 3.13.3` (truss). The workbench has 3.13 at another patch, `requires-python` admits it, and the toolchain never downloads a Python (`UV_PYTHON_DOWNLOADS=never`).

The second is not rare. `uv init` writes a `.python-version` with the developer's minor version, so a project that says 3.12 and admits 3.13 meets the same stop.

## Decision

1. **A `required-version` the toolchain's uv does not meet is taken from PyPI.** The drafted command starts with `uv tool run --from 'uv<specifier>' uv run`, which gives the newest release the specifier admits. `uv tool run` does not apply `required-version` to itself. On the workbench this happens only when its own uv is not admitted. In an image the tag decides the uv, so a declared version is always named. `uv.toml` wins over `pyproject.toml`, as in uv. A specifier init cannot read is a refusal.

2. **A `.python-version` that is not the toolchain's X.Y is overridden with `--python X.Y`.** `requires-python` still chooses where the suite runs, as before. The file's first request is compared with the Python found there.

3. **Both are said in the contract,** in the comment above `TEST_CMD`, with the version the repository asked for.

4. The rule is one function, used by every Python shape: `uv.lock`, `poetry.lock`, `pdm.lock`, `Pipfile.lock`, a pinned `requirements.txt`, and a lock init resolved.

## Alternatives rejected

- **A newer uv in the workbench.** It fixes two projects until the next one asks for a later version or for an older one.
- **Letting uv download the exact Python.** It would follow the file to the patch, but a suite would then fetch an interpreter on every cold run, and the tower's workers have no network for it. Someone who wants it sets an image.
- **`.python-version` as the choice of toolchain.** A project that asks for 3.12 and admits 3.13 would need the engine and an image, where today it needs neither.
- **`--no-config`.** It gets past `required-version` by ignoring the whole of the project's uv configuration, its indexes included.

## Consequences

- The suite may run on a Python the project admits but does not use every day. When it is red only there, set `TOOLCHAIN_IMAGE` to an image with the version it does use.
- The first run with another uv downloads it from PyPI into the cache.
- A contract drafted before this keeps its command until init runs again.

## Provenance

| Value | Provenance |
|---|---|
| The three stops and their messages | Measurement: run 52655566881, 2026-12-30 |
| The three start with this build. truss: 2180 tests pass, 211 fail because they call `docker`, which the workbench does not have. prefect: 1545 pass, then one wants a Redis. otari: its integration tests want a database | Measurement: GitHub runners, run 53300222068, 2027-01-02 |
| `uv tool run` ignores `required-version`; `--python` wins over `.python-version` | Measurement: uv 0.12.17, offline, 2027-01-02 |
| uv 0.12.13, Python 3.13 | External: `workbench/Containerfile`; a test holds the uv version to it |
