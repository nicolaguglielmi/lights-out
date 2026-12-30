# workloads/untested

A repository whose suite runs no test, planted for [ADR 0154](../../docs/adr/0154-a-first-suite-proposed-as-a-ticket.md):
`./go demo-first-suite` makes it a repository of its own, attaches it, and
`./go init` ends with no mutation baseline, `the suite runs no test`, and
writes ticket 0001, the first suite lights-out proposes.

`.lights-out/fixtures/0001/dev-worker/` is that suite, **written by hand**
(`run.json` says `hand_written: true`; no model wrote it). At L0 the crew
replays a recording the repository carries in its own contract (ADR 0154
§6), so the tower can take ticket 0001 to a pull request with no key. On
any other repository the ticket needs L1.
