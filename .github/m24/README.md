# M24's bases, for the runner workflow

`.github/workflows/m24-skills.yml` runs M24's ten tenacity tickets twice, `ROLE_SKILLS=off` and `on` (ADR 0144, amendment A1). The tickets and the contract were committed on a clone of tenacity that no remote has, so this directory carries them as text:

- `tenacity.json`: the upstream repository and commit, each diff's sha256, the tree id each base must have, and the tickets in the order M24 ran them.
- `tenacity-b.diff`: from upstream `aac059c` to `df51380`, the base of the five tests-only tickets: `uv.lock`, four reviewed `# nosec` lines, the `.lights-out/` contract and tickets 01 to 05.
- `tenacity-c.diff`: from `df51380` to `eb254b1`, the base of the five production tickets: Anthropic's five phase B merges, tickets 06 to 10 and the contract's `MUTATION_CMD` fix.

`python3 .github/m24_skills.py prepare --work DIR` clones upstream, applies the two diffs in order and refuses any tree that is not the one in `tenacity.json`.

tenacity is by Julien Danjou and its contributors, under the Apache License 2.0 (https://github.com/jd/tenacity). The diffs carry a few lines of its code and its lock file; see `NOTICE`.

To change a base: rebuild it on a clone, `git diff --full-index --binary` it again, and update the sha256 and the tree in `tenacity.json` in the same commit.
