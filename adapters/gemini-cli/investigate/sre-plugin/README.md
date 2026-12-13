# sre-plugin skills, as reference text

Two files from [GoogleCloudPlatform/sre-plugin](https://github.com/GoogleCloudPlatform/sre-plugin)
(Apache-2.0, `LICENSE` here), copied **unmodified** at the commit in `PIN`:

- `skills/investigation-entrypoint/SKILL.md`
- `skills/cloud-logging/SKILL.md`

The investigate entry of this harness (`../../investigate-entrypoint.sh`)
appends them, as reference text, after the headless prompt
`roles/ops-triage/investigate.md`, which overrides them where they assume
a person at a terminal (docs/adr/0141 §2, §3). The plugin itself is not
installed: no `policies/policy.toml` (it allows every `gcloud` command),
no MCP server, no scripts, and not the other skills —
`cloud-monitoring` needs a managed MCP server, `safe-sre-investigator`
is a setup lights-out does instead with its own viewer identity, and
`postmortem-generator` would be a second author of the post mortem that
ops-triage files.

The sums in `PIN` (docs/adr/0144 §3's format) are checked when the image
is built. To move the pin, copy
the two files and `LICENSE` again at the new commit, update `PIN`'s
header and sums, read the diff of each `SKILL.md` as a prompt change, and
run `./go harness-conformance CONFORMANCE_HARNESS=gemini-cli`
(docs/adr/0141 §10).
