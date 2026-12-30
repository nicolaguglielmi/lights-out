# lights-out for Claude Code

Numeric gates for the code your agent writes, in the session. Each answer
is one line, `GO` or `NO-GO` with the reason, from the light tier of
[lights-out](https://github.com/nicolaguglielmi/lights-out): the gates that
need only git and Python. Risk and test-weakening always run; perimeter
and spec with a ticket; your tests and test-proof (a new test must fail
without the change) with `TEST_ON_HOST=1`. The line names the gates that
did not run.

Install from this repository's marketplace:

    claude plugin marketplace add nicolaguglielmi/lights-out
    claude plugin install lights-out@lights-out

The plugin runs the `lights-out-gates` package at the plugin's version.
Install it once; without it, the plugin fetches it through `uvx` if you
have uv:

    uv tool install lights-out-gates

## What it adds

- `/lights-out:gates [KEY=VALUE ...]`: the light gates on the staged
  changes, or on the keys you give. One line, which Claude reports as it
  is. You type it; Claude never runs it on its own.
- `/lights-out:spec <file>`: the spec gate on a draft. One line.
- A `PreToolUse` hook on Bash. Before Claude runs `git commit`, in a
  repository whose last commit has `.lights-out/workload.env`, the light
  gates judge the staged changes and a NO-GO stops the commit. In any other
  repository, and for any other command, it does nothing.
- A read-only MCP server, `lights-out-gates mcp`, with four tools: which
  ADRs govern a path, which tests cover it, which tickets touched it, and
  the spec gate on a draft's text. It reads the project map that
  `lights-out-gates map` writes inside `.git`.

## What it runs, reads and sends

Everything runs on your machine, through the plugin's three shell scripts
in `scripts/`. They run `lights-out-gates` from your PATH when its version
is the plugin's; otherwise, when `uvx` is on your PATH, they run
`uvx --from lights-out-gates==<version>`, which downloads that version of
the package from PyPI; with neither, they answer one NO-GO line. They run
`git` in the repository you are in. They read the repository and the
staged changes, and with `TEST_ON_HOST=1` the gates run your repository's
own test command (`TEST_CMD` in `.lights-out/workload.env`). They write
nothing into your repository or your settings. Apart from that PyPI
download, the plugin opens no network connection and sends no data
anywhere; your test command does what it does. It needs no account and no
key.

To remove it, uninstall it; its hook and server go with it:

    claude plugin uninstall lights-out@lights-out

The full guide is
[Use lights-out on your repository](https://github.com/nicolaguglielmi/lights-out/blob/main/docs/use-on-your-repo.md),
section "The Claude Code plugin". Licensed under Apache-2.0.
