# mattpocock/skills, vendored

The files under `skills/` come from [mattpocock/skills](https://github.com/mattpocock/skills) by Matt Pocock, published at [aihero.dev/skills](https://www.aihero.dev/skills). They are copied **unmodified** at tag `v1.3.2`, commit `d1478fcb140db0b93c0c8df17bcfd311844749d0`. `LICENSE` is the upstream MIT licence, verbatim. `PIN` names the repository, tag, commit, date and licence, then gives the sha256 of every file here. `./go ci` checks those hashes, so a file edited by hand fails the build.

## What is here and why

Only `skills/engineering/tdd/` (`SKILL.md`, `tests.md`, `mocking.md`). Its rules are red before green, a test that fails without the fix, and no tautological or implementation-coupled tests. That is the bar the dev-worker already works to, and the anti-patterns are what the test-reviewer must catch. [ADR 0144](../../docs/adr/0144-vendored-engineering-skills-for-coding-roles.md) §1 says why every other upstream skill is left out.

## How the roles receive it

The text is written for an interactive session with a person. The roles run headless, so the files are never edited. Instead, `core/role_prompt.py` composes, on the host:

1. the role's `prompt.md`;
2. the role's `skills.md`, a short preamble written by lights-out that says the role prompt wins, that no user will answer, and that there is no Skill tool;
3. each file the role's `SKILLS=` names in its `role.env`, after a one-line marker naming this repository, the commit, the path and the licence.

Every coding harness receives that same text as its system instruction. It is on only with `ROLE_SKILLS=on`: every profile ships `off` until ADR 0144 §8 has measured the effect.

## Bumping the pin

A bump is its own commit:

1. Copy the files again, unmodified, from the new tag.
2. Rewrite `PIN` with the new tag, commit and date, and the new hashes.
3. Review the text diff as a prompt change.
4. Run `./go ci` and `./go harness-conformance`, then the live reviewer-eval leg of ADR 0144 §8 before merging.

Changing the subset is an amendment to ADR 0144.
