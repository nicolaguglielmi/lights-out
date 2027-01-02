# ADR 0156 — Python without a lockfile: the repository's own pdm and Pipenv locks, or a lock init resolves and declares

- Status: accepted (M113, built on 2026-12-30 in an autonomous run the owner authorized; the owner approved landing it, and the reversal of ADR 0143 §5 and ADR 0146 §4, on 2026-12-30)
- Amended by [ADR 0161](0161-the-versions-a-python-repository-pins.md) (2027-01-02): the same, for a lock init resolved and for the other tools' locks
- Date: 2026-12-30
- Milestone: M113
- Amends:
  - [ADR 0102](0102-more-stacks-go-typescript-python-fallbacks.md) §1: two more Python locks, `pdm.lock` and `Pipfile.lock`, and no refusal for an unpinned `requirements.txt` (§1, §2).
  - [ADR 0143](0143-real-repository-fixes.md) §5 ("No uv.lock: no fix") and its rejected alternative "drafting a lockfile": init resolves a lock when the repository has none, and declares it (§2).
  - [ADR 0146](0146-observed-port-and-image-inputs.md) §4 ("httpbin: no fix", confirmed by the owner on 2026-12-21) and its rejected alternative "A drafted lock for httpbin": its first objection, a lock that goes stale under a green gate, is what §3 answers; its second, a rule that puts the lock where a Dockerfile wants `requirements.txt`, is still not made.
  - [ADR 0015](0015-pr-gates-at-m4.md) §5 as amended by [ADR 0032](0032-deps-gate-judges-the-diff.md): the deps gate refuses a change to what a manifest declares when the lock it judges is one init resolved from that manifest (§3).
  - [ADR 0106](0106-unknown-repository-corpus.md) §1: two of its negative shapes are now positive, and the corpus has 40 shapes (§5).

## Context

`./go init` drafts a Python contract only when the repository pins its dependencies: `pyproject.toml` with `uv.lock` or `poetry.lock`, or a `requirements.txt` where every line is `==`. On anything else it stops with `Undraftable`. Many real repositories are in that set: a `pyproject.toml` with no lock at all (the board's httpbin stops there, ADR 0143), PDM's `pdm.lock`, Pipenv's `Pipfile` and `Pipfile.lock`, or a `requirements.txt` with ranges. For a Python user, the first command fails.

ADR 0143 §5 kept the refusal because the deps gate needs pinned versions (ADR 0015 §5). It rejected drafting a lockfile because lights-out would then judge files the repository does not have, and ADR 0146 §4 kept it for httpbin because a drafted lock goes stale under a green gate. The owner's roadmap for M113 takes the other side: resolve the lock, say so everywhere it matters, and have the gate refuse a lock its manifest no longer matches. These facts were checked on 2026-12-30 with the tools the workbench pins:

- osv-scanner 2.6.0 reads `pdm.lock` and `Pipfile.lock` (exit 0 on clean locks, 128 with "No package sources found" on a lock with no package). It reads a requirements file whose name contains `requirements` and ends in `.txt`, wherever it sits, but not `requirements.lock` (exit 127, no extractor).
- `uv pip compile <manifest> --universal --python-version 3.13` resolves a bare `pyproject.toml` (a dynamic `version` included) and a ranged `requirements.txt`. It writes nothing beside the manifest unless the project's dependencies are dynamic: then setuptools writes `<name>.egg-info` into the tree. A requirement whose marker cannot hold for that Python, such as `tomli; python_version < "3.11"`, resolves with `--offline` and an empty cache.
- `pdm install --check --frozen-lockfile` installs from `pdm.lock` into an in-project `.venv` and fails when the lock no longer matches `pyproject.toml`; `pdm sync` does not check. `pipenv install --deploy --dev` with `PIPENV_VENV_IN_PROJECT=1` installs from `Pipfile.lock` into `.venv` and aborts when the lock is out of date. Both run from `uv run --no-project --with <tool>`, as Poetry does today (ADR 0102's provenance), with `VIRTUAL_ENV` unset.

## Decision

1. **A lock the repository owns is used as it is.** Precedence at the root, after `uv.lock` and `poetry.lock` (unchanged):
   - **`pyproject.toml` + `pdm.lock`**: `WORKLOAD_LOCKFILES=pdm.lock`; `TEST_CMD` is `uv run --no-project --with pdm env -u VIRTUAL_ENV python -m pdm install --check --frozen-lockfile && .venv/bin/python -m pytest <tests> -q -p no:cacheprovider`; `MUTATION_CMD` runs the same install, then the runner.
   - **`Pipfile` + `Pipfile.lock`** (with or without `pyproject.toml`): `WORKLOAD_LOCKFILES=Pipfile.lock`; `TEST_CMD` is `uv run --no-project --with pipenv env -u VIRTUAL_ENV PIPENV_VENV_IN_PROJECT=1 python -m pipenv install --deploy --dev && .venv/bin/python -m pytest …`. The toolchain's Python comes from the Pipfile's `[requires] python_version` when it has one.
   - **`Pipfile` without `Pipfile.lock`**, and no `requirements.txt`: refused, naming `pipenv lock`. uv cannot read a Pipfile, so there is nothing to resolve it with.
   - A package under `src/` gets `env PYTHONPATH=src` in front of pytest, as with Poetry.
   Then a fully pinned `requirements.txt`, unchanged.

2. **No lock: init resolves one, in the contract, and declares it.** For a `requirements.txt` with a line that is not `==`, and for a `pyproject.toml` with none of the locks above and no `requirements.txt`:
   - **Where.** init copies the manifest alone into a temporary directory and runs `uv pip compile <manifest> --universal --python-version <X.Y> --no-header --quiet` there, adding `--all-extras` and one `--group` per `[dependency-groups]` entry for a `pyproject.toml`. `<X.Y>` is the toolchain's Python: the workbench's 3.13, or the image init chose. Nothing runs in the repository's tree, so a project with dynamic dependencies, or a `requirements.txt` that points at other files, fails to resolve and is refused with uv's error and the fix (commit a lock, or pin with `==`). Before calling uv, `-r`, `-c` and `-e` lines in `requirements.txt` are refused by name. A `pyproject.toml` with neither `[project]` nor `[tool.poetry]` declares nothing to resolve and is refused.
   - **What.** The result goes to `<contract>/resolved-requirements.txt`, never into the repository's own files. Its first lines say that lights-out resolved it, not the repository, from which manifest, on which date and commit, with which uv and Python, and that the deps gate judges it. Its last header line is `# lights-out-resolved-from: <manifest> sha256:<fingerprint>`, the manifest's path from the repository root.
   - **The contract.** `WORKLOAD_LOCKFILES=<contract>/resolved-requirements.txt`, under a `# Provenance, resolved:` comment that says the same. `TEST_CMD` is the pinned `requirements.txt` form of ADR 0102, `uv run --no-project --with-requirements <contract>/resolved-requirements.txt --with pytest python -m pytest …`.
   - **Said plainly.** init prints a line saying the dependency gate judges a lock lights-out resolved, not one the repository pins, and its final GO line says it too. `./go doctor` (on the attached repository) and `lights-out doctor` (in the current repository) print the same as one `deps` item when the contract holds a resolved lock.

3. **The deps gate never passes a manifest it did not see.** When a lockfile it judges carries the `lights-out-resolved-from` line, the gate computes the fingerprint of that manifest at HEAD. If the manifest is gone or its fingerprint differs, the gate says NO-GO. The lock describes what the manifest declared when init ran, and only init can resolve it again: the contract is not the change's to edit. Otherwise the gate judges the lock as it judges any lock (ADR 0032). Its GO line says `on <lock>, a lock lights-out resolved; the repository pins none`, and stderr says it on every run. The fingerprint is a SHA-256: of the file's bytes for `requirements.txt`, and for `pyproject.toml`, of the canonical JSON of what the resolver reads, which is `project.requires-python`, `dependencies`, `optional-dependencies` and `dynamic`, `dependency-groups`, `tool.poetry`'s `dependencies`, `dev-dependencies` and `group`, and `tool.uv`. An edit to the version or to another tool's settings does not invalidate the lock.

4. **One module for the format.** `core/resolved_lock.py` resolves, writes the header and reads it back, and computes the fingerprint. init writes the format and the deps gate reads it, so neither can drift from the other.

5. **The corpus.** `neg-unpinned-requirements` and `neg-pyproject-no-uv-lock` become the positive shapes `python-requirements-unpinned` and `python-pyproject-no-lock`. In the fast mode their only dependency is one whose marker cannot hold on 3.13, so the resolution runs for real and offline, as ADR 0106 requires. In `CORPUS_FULL=1` they also declare pytest, resolved from the index. New: `python-pdm-lib` and `python-pipenv-lib`, whose locks are real and checked by their tools, and the negatives `neg-pipfile-no-lock` and `neg-pyproject-no-project`. That is 40 shapes.

## Alternatives rejected

- **Refusing, as today.** It is honest, and it leaves the first command of a Python user failing on a repository that declares its dependencies plainly. The refusal stays where nothing can be resolved: a Pipfile alone, or a pyproject with no project table.
- **Writing the lock into the repository's tree (`uv lock` beside `pyproject.toml`).** It is a file the repository did not choose, at the path its own tools read. `uv run --locked` would then use it as the repository's own lock, and the next `git status` shows a change nobody made. The contract directory is lights-out's.
- **A ticket asking the person to add a lock.** It is the right next step, and it is in the refusal messages and in init's line. As the only answer, though, it gates every check on a chore. The resolved lock is judged meanwhile, and the header names the command that replaces it.
- **Resolving again at every gate run.** It would see a new dependency, but the verdict would then depend on the index on the day of the run. The base side would be a snapshot and the head side a fresh resolution, so the diff would carry upstream releases the change did not make. A snapshot plus the fingerprint refusal judges only what the change declares.
- **A `pylock.toml` (PEP 751) or a copied `uv.lock` in the contract.** `uv run --locked` reads a `uv.lock` only beside its `pyproject.toml`, and the gates and the runners already run the pinned-requirements form. A requirements file is what both uv and osv-scanner read without a new path.
- **A new `workload.env` key to mark the lock.** The contract has exactly twelve keys (ci/workloads.sh), and the lock's own header goes wherever the lock goes, the deps gate's copy at the base and at HEAD included.

## Consequences

- `./go init` drafts every Python repository that declares its dependencies in `pyproject.toml`, `requirements.txt`, or a PDM or Pipenv lock. The board's httpbin is out by the owner's decision, and its image does not build either, so the board does not move.
- A repository with a resolved lock cannot take a new dependency through a ticket: deps says NO-GO until a person runs init again and commits the new contract. That is the price of judging only what was seen, and the NO-GO says so.
- The resolved lock is a snapshot. A dependency's new release with an advisory is not in it. It shows up when init resolves again, or when the repository commits a lock of its own.
- `--universal` with the toolchain's Python as the floor: the lock covers every platform, so the deps gate judges dependencies that only Windows or macOS install, as `uv.lock` already does.
- The workspace mode (`--workspace`) writes one resolved lock per service draft, each named `resolved-requirements.txt` in its own contract directory. Applying two of them into one `.lights-out/` is not covered.
- ADR 0153's study of agent pull requests, judged with lights-out 1.2.0, stopped at init on a `requirements.txt` in 3 of 29: two list unpinned dependencies, which init now resolves (not re-run on them), and one includes `-r requirements.runtime.txt`, which init still refuses by name. Resolving `-r` and `-c` includes would mean copying every file they name and fingerprinting them all; it is not done here.
- pytest still comes from `--with pytest` at run time when the manifest does not declare it, as in the pinned `requirements.txt` form, and the deps gate does not judge it.

## Provenance

| Value | Provenance |
|---|---|
| `--python-version` 3.13 for the workbench | External: the workbench's python3 (`WORKBENCH_PYTHON` in `core/init.py`, read from `workbench/Containerfile`) |
| osv-scanner reads `*requirements*.txt` anywhere, not `requirements.lock`; `pdm.lock` and `Pipfile.lock` exit 0 or 128 | Measurement: osv-scanner 2.6.0, the workbench's pin, on 2026-12-30 |
| `pdm install --check --frozen-lockfile` and `pipenv install --deploy --dev` fail on a stale lock; `pdm sync` does not | Measurement: pdm 2.30.1 and pipenv 2026.20.0 through `uv run --with`, uv 0.12.17, on 2026-12-30 |
| A marker-excluded requirement resolves offline | Measurement: `uv pip compile --offline` with an empty `UV_CACHE_DIR`, uv 0.12.17, on 2026-12-30 |
| 40 corpus shapes | Decision: ADR 0129's 36, plus two positive and two negative shapes (§5) |
