# ADR 0155 — The catalogs: the Gemini CLI extension as the release's one asset, and the Claude plugin ready for Anthropic's directory

- Status: accepted (built in an autonomous session the owner authorized on 2026-12-30; every choice below is the session's, recorded for the owner's review)
- Date: 2026-12-30
- Milestone: M114
- Amends: [ADR 0069](0069-the-agents-own-toolbelt.md) §7 (the server's arguments are `run.sh mcp`; the project comes from `CLAUDE_PROJECT_DIR` in its environment) and its amendment of 2026-11-11 §4 (the Gemini extension is also a release asset); the launch checklist's plan of a separate `lights-out-gemini` repository

## Context

A new user browses two catalogs: Gemini CLI's extension gallery and Anthropic's plugin directory. Neither lists lights-out today. What each asks was read on 2026-12-30.

**Gemini CLI.** The releasing guide ([geminicli.com/docs/extensions/releasing](https://geminicli.com/docs/extensions/releasing/), `docs/extensions/releasing.md` in google-gemini/gemini-cli, last changed 2026-10-28) says the gallery indexes public repositories with the topic `gemini-cli-extension`, finds `gemini-extension.json` through GitHub Code Search, crawls daily, and wants the manifest "in the absolute root of the repository or the release archive". A platform-independent extension provides "a single generic asset". The installer's source on `main` (`packages/cli/src/config/extensions/github.ts` and `extension-manager.ts`; latest release v0.74.1) does this with a GitHub URL: it fetches the latest release; it takes an asset named `{platform}.{arch}.…` or `{platform}.…`, else the only asset when the release has exactly one, else the release's source tarball; it extracts it and needs `gemini-extension.json` at the root (a lone top directory holding one is moved up). A manifest needs `name`, matching `^[a-zA-Z0-9-]+$`, and `version`; `gemini extensions validate` warns on a version that is not semver. So `gemini extensions install https://github.com/nicolaguglielmi/lights-out` fails today: v1.2.0 has no asset, its source tarball has no manifest at the root. The site carries a banner: Antigravity CLI replaced Gemini CLI on 2026-06-18 for unpaid and Google One users; paid API keys and Code Assist Standard and Enterprise keep it, and the repository is active (a commit on 2026-12-29).

**Anthropic's directory.** [Publish and distribute a plugin](https://code.claude.com/docs/en/plugins/publish.md): submissions go through [claude.ai/directory/manage](https://claude.ai/directory/manage) from a paid plan; `claude plugin validate --profile directory --strict` (2.1.305 or later) runs a subset of the directory's checks; and "If your organization isn't Verified, the directory refuses a plugin that includes certain components, such as a hook or a local MCP server." The [pre-submission checklist](https://claude.com/docs/plugins/pre-submission-checklist) lists what blocks, what is refused after submission and what is held for a reviewer. Against it, the plugin had:

1. no icon: `claude plugin validate ./plugins/lights-out --profile directory --strict` (Claude Code 2.1.337, the host's) failed on one warning, `ICON_MISSING`, exit 1. The portal takes the icon only on the plugin's first save;
2. `--repo ${CLAUDE_PROJECT_DIR}` in the MCP server's arguments: "no other variable" than `${CLAUDE_PLUGIN_ROOT}` in a hook's or a server's command blocks;
3. `uvx --from lights-out-gates==<version>` in `scripts/run.sh`: a launcher with a PyPI version blocks ("Can't confirm which Python code runs"), and for a Verified organization a launcher in a hook or a script is refused;
4. a hook and a local MCP server, refused unless the organization is Verified: an act outside this repository.

Everything else passes: the repository is 1,904 files and 438 directories, 5.1 MiB as `git archive` tar.gz and 6.0 MiB as zip, 17.6 MiB unpacked (measured 2026-12-30; the limits are 10,000 entries, 50 MiB and 256 MiB); no `.gitattributes`; the plugin's name, license, author (a name, no email), description and version are set. Expected and not refused: a reviewer hold on scripts that use variables and call each other ("Scripts the validator couldn't follow") and on `sh` as the server's command.

## Decision

1. **Gemini: the extension is the release's one asset.** `package/gemini-extension.sh OUT` is `git archive --format=tar.gz HEAD:plugins/lights-out-gemini`: the committed files, `gemini-extension.json` at the root. `package.yml`'s release job builds it on a tag and on a dispatch, checks that the archive's manifest has the release's version and lists it in the summary; at a `v*` tag `gh release create` attaches it, named `lights-out-gemini.tar.gz`, as the only asset (no `darwin`, `linux` or `win32` in the name: the installer's single-asset rule). An existing draft that lacks it gets it uploaded, and is otherwise left alone. The repository root gets no manifest, and there is no second repository. The extension keeps its name, `lights-out-gemini`. This takes effect when the next release's draft is published as Latest; until then the docs keep the clone route.
2. **Claude: one blocking finding fixed in the plugin, the other left to the owner.**
   - The server's arguments are `["${CLAUDE_PLUGIN_ROOT}/scripts/run.sh", "mcp"]`. `run.sh` turns a bare `mcp` into `mcp --repo "$CLAUDE_PROJECT_DIR"` when that is set, which the [manifest reference](https://code.claude.com/docs/en/plugins/manifest-reference.md) says Claude Code exports to a stdio server, and which the checklist itself names as the way a server finds the user's project; without it the server keeps its own default, the working directory.
   - `run.sh` keeps its `uvx` fallback, and ADR 0069 §3 stands. The owner's decision: the fallback spares every user an install step today, and the listing also waits on Verified status, which only the owner can request. The checklist blocks it (a launcher with a PyPI version: "Can't confirm which Python code runs"). Dropping it is one commit the owner makes at submission time, if they submit: delete the `if command -v uvx` block in `plugins/lights-out/scripts/run.sh`, copy the file over the Gemini copy, and say so in the plugin's README, `docs/use-on-your-repo.md` and `docs/reference.md` (`docs/launch/checklist.md` lists it). No check needs the fallback present or absent (§4).
3. **Claude: the listing.** An icon, `plugins/lights-out/assets/icon.png`, named by `"icon": "./assets/icon.png"`: the site's favicon mark (`site/index.html`) rendered at 512×512, the smallest size the validator's `ICON_MISSING` message accepts (512 to 2048 px, under 2 MB), 4×4 supersampled, 5,779 bytes. The plugin's README becomes the listing's text (the directory shows it): what the plugin adds, what it runs, reads and sends (nothing over the network but the `uvx` fetch from PyPI), how to install and remove it.
4. **The checks.** `ci/plugin.sh` gains (e), written as `ci/checks/catalogs.py` because the shell file is at its debt (ADR 0136; moving its `version_of` there as well lowers the debt from 821 to 811 code lines): the checklist's mechanically checkable rows on the plugin folder, each threshold the checklist's own (a name of at most 64 characters, a README of at least 40 words outside code blocks, at most 512 files, text or images only and each under 256 KiB (the checklist exempts images from that size; the check does not, a decision: the one image is 5,779 bytes), no system file or link, hook and server commands with no variable but `${CLAUDE_PLUGIN_ROOT}`, no command substitution, wildcard, `..` or inline program; not the launcher row, §2) and the validator's icon rule (a square PNG of 512 to 2048 px, under 2 MB); `run.sh` on PATH shims (with a `uvx` and no `lights-out-gates` it runs `uvx` at `lights-out-gates==<version>` or prints the NO-GO line naming that version; with neither, the line; a bare `mcp` reaches the package as `mcp --repo <dir>`), and the self-test applies the owner's commit of §2 to a copy that must still pass; the Gemini manifest's name, semver version and version equal to the wrapper's `version=`; and the archive `package/gemini-extension.sh` builds: its manifest at the root, valid, at the wrapper's version, and exactly the files of `plugins/lights-out-gemini` at HEAD; and package.yml's release job, built with that script, every `gh release create` attaching exactly one asset, `lights-out-gemini.tar.gz`. Each rule fails on a planted copy (`selftest`).
5. **The owner's acts.** The repository topic, publishing the release, asking for Verified status, dropping the `uvx` fallback (§2) (the portal's **Help and appeals**, a paid plan and a proven domain), the portal's submission and its data-handling and compliance answers. `docs/launch/checklist.md` lists them.

## Alternatives rejected

- **`gemini-extension.json` at the repository root.** The root becomes the extension: an install from a clone or a source tarball copies about 1,900 files, and `commands/`, `hooks/` and `scripts/` must move to the root, beside the Claude and Codex roots of `plugins/`.
- **A separate `lights-out-gemini` repository**, the checklist's plan since 2026-11-11. A copy to refresh at every release that no check sees; the releasing guide accepts a release archive.
- **Platform-named copies** (`darwin.…`, `linux.…`, `win32.…`). Three identical files, none for another platform; the guide asks for one generic asset.
- **Dropping the `uvx` fallback now**, this milestone's first cut. Every user would install the package before the first command, for a listing that also waits on Verified status; the owner keeps that choice for submission time.
- **`uv run --frozen` from a `uv.lock` in the plugin.** It is still held for a reviewer ("Runs a pinned npx or uvx package"), and it adds a lockfile to align with every release; installing the package is one command the NO-GO line prints.
- **`"network": {"hosts": []}`.** It clears a note of the validator, not a warning; the field needs Claude Code 2.1.328, and the pinned 2.1.311 strips it with a warning that fails `--strict`.
- **A directory variant without the hook and the server.** The hook is what stops a weakened test; dropping it is a product decision, the owner's.
- **`claude plugin validate` in CI.** The CLI is not in the workbench (ADR 0069 §9), and installing it on every run downloads it; `ci/plugin.sh` restates the rows, and this ADR records the validator's run.

## Consequences

- `gemini extensions install https://github.com/nicolaguglielmi/lights-out` and the gallery work from the next published release, not before; the docs say so.
- The release must keep exactly one asset: a second one makes the installer fall back to the source tarball, which fails. `ci/checks/catalogs.py` holds it.
- Until the owner drops the fallback, the portal's **Validate** marks it **Blocking**: the plugin is ready for the directory but for that commit and Verified status.
- With the hook and the local server, the directory refuses the plugin unless the owner's organization is Verified.
- A reviewer reads the scripts before the first version goes live.
- The gallery's audience is Gemini CLI's remaining users; whether `agy plugin import` (Antigravity CLI 1.5.31 lists it) brings the extension over was not tried.

## Verified here (2026-12-30)

- `claude plugin validate ./plugins/lights-out --profile directory --strict`, Claude Code 2.1.337: before, `ICON_MISSING` and exit 1; after, "These checks found nothing to report", `Validation passed`, exit 0. `claude plugin validate .` on the marketplace: passed. The local validator passes with the `uvx` fallback in `run.sh`; the portal's checklist is what blocks it.
- `package/gemini-extension.sh` on HEAD, extracted: the four entries at the root, and the host's Gemini CLI (0.28.2, not the pinned 0.61.0-preview.0) answered `gemini extensions validate`: "has been successfully validated".
- `ci/plugin.sh`, with `ci/checks/catalogs.py`: GO, every planted copy refused; each judge blinded in turn leaves its plants unnoticed.
- Not done: a real release, the gallery's crawl, the portal's **Validate**.

## Golden-rule check

`./go demo` gains nothing on its path. `./go ci` gains checks with no engine, network or key. Passes.
