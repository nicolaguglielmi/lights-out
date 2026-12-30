# lights-out test-integrity

Checks that a pull request does not weaken the tests (a deleted test file, fewer assertions, a new skip or only marker), and that the tests kill the mutants on the lines the pull request changes. It runs test-weakening, then mutation on the changed lines.

This Action is one part of [lights-out](https://github.com/nicolaguglielmi/lights-out), the safety system for a dark factory of AI coding agents. It is a thin wrapper over the lights-out Action, `gates: test-integrity`, at the same version.

## Usage

```yaml
permissions:
  contents: read
  checks: write
steps:
  - uses: actions/checkout@v7
    with:
      fetch-depth: 0
  - uses: nicolaguglielmi/test-integrity@v1.2.0
```

That repository holds a copy of this Action at the same version, for its Marketplace page. The same Action from the lights-out repository:

```yaml
  - uses: nicolaguglielmi/lights-out/actions/test-integrity@v1.2.0
```

`fetch-depth: 0` is needed: the Action judges the range from the pull request's base, and a shallow checkout does not hold it. The Action prints one `GO` or `NO-GO` line and posts it as a check run on the pull request's head commit. Linux runners only: it needs docker.

The line carries its evidence, for example `GO: test-integrity — 1 test file changed, none weakened; 6/7 mutants on changed lines killed (0.857 >= 0.800)`; the check's summary has each gate's own line, with where it ran, and ends with a footer naming the lights-out version that judged. `fail-on: never` makes the run advisory: a NO-GO is posted as a neutral check and the job stays green. GitHub counts a neutral check as passing, so make the check required only with the default, `no-go`. `comment: true`, with `pull-requests: write`, keeps one comment on the pull request up to date: each run edits it, none adds another. Both inputs come with the lights-out release after 1.2.0 ([ADR 0152](https://github.com/nicolaguglielmi/lights-out/blob/main/docs/adr/0152-the-action-people-adopt.md)).

## Inputs

| Input | Default | What it is |
|---|---|---|
| `base` | empty | The base of the range judged. Default the pull request's base, else the parent of the checked-out commit. |
| `head` | empty | The head of the range judged. Default the checked-out commit. |
| `sha` | empty | The commit the check run is posted on. Default the pull request's head, else `github.sha`. |
| `path` | `.` | The repository's directory, relative to the workspace. |
| `image` | empty | The lights-out gates image. Default the one the pinned lights-out version names. |
| `name` | `lights-out test-integrity` | The check run's name. |
| `fail-on` | `no-go` | `no-go` fails the job and the check on a NO-GO; `never` makes the run advisory: a NO-GO is a neutral check and the job stays green. |
| `comment` | `false` | `true` keeps one comment on the pull request up to date with the line and the footer. Needs `pull-requests: write`. |
| `token` | `github.token` | The token that posts the check run, and the comment when `comment` is `true`. |

## Outputs

| Output | What it is |
|---|---|
| `line` | The one GO/NO-GO line. |
| `verdict` | `GO` or `NO-GO`. |
| `check_url` | The check run's URL, when it was posted. |
| `comment_url` | The comment's URL, when `comment` is `true` and it was posted or edited. |

## What it needs

A committed `.lights-out/` contract in your repository: the test command, the test paths and the mutation command and baseline. A range is judged by the contract at its base, so on a repository with none the first check is NO-GO: `NO-GO: test-integrity — the repository has no .lights-out/workload.env committed; lights-out init drafts one`. That check also carries the fix: the Action drafts the contract from the pull request's base with `lights-out init`, shows its three small files in the check's summary, attaches the whole draft to the run as an artifact, and prints the two commands that commit it (`gh run download`, then `git add .lights-out && git commit`). One commit, and the next check is judged. To draft it on your machine instead, use the `lights-out` wrapper: see [the first check](https://github.com/nicolaguglielmi/lights-out/blob/main/docs/use-on-your-repo.md#from-a-pull-request-the-actions-first-check) and [use lights-out on your repository](https://github.com/nicolaguglielmi/lights-out/blob/main/docs/use-on-your-repo.md).

A pull request from a fork has a read-only token, so the check run is not posted. The job's own status carries the verdict. A range is judged by the contract at its base, so a pull request cannot loosen what judges it.

## License

Apache License 2.0, as lights-out. The source of this Action is `actions/test-integrity/` in [the lights-out repository](https://github.com/nicolaguglielmi/lights-out).
