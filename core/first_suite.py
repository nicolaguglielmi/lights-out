"""A first test suite, proposed as a ticket (docs/adr/0154): stdlib only.

    python3 core/first_suite.py base-check <ticket> <sha>
        exit 0 with the `[assign]` line on stderr when the ticket is a first
        suite and the contract committed at <sha> records that its suite
        runs no test; exit 1, silent, otherwise (core/base-gates.sh, §4)
    python3 core/first_suite.py merge-check <ticket> <pr number> <judged head>
        exit 0 unless the ticket is a first suite whose PR the code host
        does not report merged: then exit 1 with one `step-merge:` line on
        stderr and the reason in $STEP_WHY (core/steps/merge.sh, §5)

Both read the ticket through $TRACKER's get verb, run from the checkout's
root. init calls `propose` when its baseline ends `no-tests` (§1);
test-proof calls `exempt` (§3). A ticket is the file Tracker's Markdown, in
the contract's tickets directory; nothing here opens it or runs a role.
"""

import json
import os
import re
import subprocess  # nosec B404 - git and adapter verbs, explicit argv lists only
import sys

try:
    from . import spec
except ImportError:  # run as a script: core/ is sys.path[0]
    import spec

MARKER = "## First suite"
_BASELINE = re.compile(r"^MUTATION_BASELINE=(.*)$")
# init's provenance for a suite that runs no test (docs/adr/0150 §1).
_EVIDENCE = re.compile(r"the suite runs no test: (.*?)\. The mutation gate refuses")
_FIELD = re.compile(r"^- ([A-Z][A-Za-z -]*): (.*)$")

# The files that define the command TEST_CMD runs, per stack (§2). Measured
# on the board's three no-tests rows (run 51981652606): npm's placeholder
# lives in package.json, petstore's missing JUnit in pom.xml; Python's
# unittest discovery needs nothing. Every other stack: none.
COMMAND_FILES = {
    "javascript": ("package.json",),
    "typescript": ("package.json",),
    "java": ("pom.xml", "build.gradle", "build.gradle.kts"),
    "kotlin": ("pom.xml", "build.gradle", "build.gradle.kts"),
}


def section(text):
    """The lines of the ticket's `## First suite` section, or None."""
    return spec.section(text, MARKER)


def marked(text):
    return section(text) is not None


def fields(text):
    """{field: value} of the section's `- Field: value` lines, backticks dropped."""
    out = {}
    for line in section(text) or []:
        m = _FIELD.match(line.rstrip())
        if m:
            out[m.group(1)] = m.group(2).strip()
    return out


def command_files(text):
    """The test command's files the ticket names (§2), in order."""
    named = fields(text).get("Test command files", "")
    if named.strip() == "none":
        return []
    return [p.strip().strip("`") for p in named.split(",") if p.strip().strip("`")]


def base_evidence(workload_env):
    """The no-test evidence of a contract's workload.env text when its
    MUTATION_BASELINE is empty under init's `the suite runs no test`
    provenance (docs/adr/0150 §1), else None."""
    block = []
    for line in (workload_env or "").splitlines():
        if line.startswith("#"):
            block.append(line)
            continue
        m = _BASELINE.match(line.strip())
        if m:
            if m.group(1).strip():
                return None
            found = _EVIDENCE.search(" ".join(block))
            return found.group(1).strip() if found else None
        block = []
    return None


def exempt(ticket_text, workload_env):
    """The evidence when §3's first two conditions hold: the ticket is a
    first suite and the base's contract records a suite that runs no test."""
    if not ticket_text or not marked(ticket_text):
        return None
    return base_evidence(workload_env)


def committed(repo, commit, path):
    """The text of PATH at COMMIT in REPO, or None."""
    got = subprocess.run(  # nosec B603 B607 - explicit git argv list, shell=False
        ["git", "-C", repo, "show", f"{commit}:{path}"], capture_output=True, text=True, check=False
    )
    return got.stdout if got.returncode == 0 else None


def find(tickets_dir):
    """(id, path) of a first-suite ticket already in TICKETS_DIR, or None."""
    try:
        names = sorted(os.listdir(tickets_dir))
    except FileNotFoundError:
        return None
    for name in names:
        m = re.fullmatch(r"(\d{4})\.md", name)
        if not m:
            continue
        path = os.path.join(tickets_dir, name)
        try:
            with open(path, encoding="utf-8") as fh:
                if marked(fh.read()):
                    return m.group(1), path
        except OSError:
            continue
    return None


def files_for(stack, repo):
    """The test command's files of STACK that exist in REPO (§2)."""
    return [f for f in COMMAND_FILES.get(stack, ()) if os.path.isfile(os.path.join(repo, f))]


def compose(tid, base, evidence, scope, test_cmd, test_paths, command, today):
    """The ticket's Markdown (§1, §2)."""
    perimeter = [g for g in test_paths.split(":") if g] + list(command)
    named = ", ".join(f"`{f}`" for f in command) if command else "none"
    change = (
        f"plus {named} where the test command cannot run a test without a change there"
        if command
        else "and nothing else: the test command runs a new test file as it is"
    )
    lines = [
        f"# {tid} — A first test suite for this repository",
        "",
        "- Status: proposed",
        f"- Found: {today}, by `./go init` (docs/adr/0154 §1)",
        "",
        "## Problem",
        "",
        f"`./go init` found that this repository's suite runs no test: {evidence}.",
        "Without a test that runs, no mutation baseline can be measured, and the",
        f"mutation gate refuses every change under `{scope}` (docs/adr/0143 §1).",
        "",
        "lights-out writes no test on its own (docs/adr/0143). This ticket",
        "proposes one: a characterization suite of the repository's public",
        "behaviour, the behaviour the code has today, written by the dev-worker",
        "as a pull request that you review and merge yourself. Nothing runs",
        "until you start it: `./go request TICKET=" + tid + "`.",
        "",
        "## Acceptance criteria",
        "",
        "Given the repository at the pull request's head",
        f"When the test command runs (`{test_cmd}`)",
        "Then at least one test runs, every test passes, and the command exits 0.",
        "",
        "Given the same head",
        "When `./go mutation-baseline` runs over the mutation scope",
        "Then its score is above MUTATION_MARGIN.",
        "",
        "Given the pull request",
        "When its changed files are listed",
        "Then each one is a new test file or one of the test command's files below.",
        "",
        "## Perimeter",
        "",
        *[f"- `{g}`" for g in perimeter],
        "",
        MARKER,
        "",
        f"- Base: {base}",
        f"- Evidence: {evidence}",
        f"- Test command: `{test_cmd}`",
        f"- Test command files: {named}",
        "",
        "## Notes for the implementer",
        "",
        "- Characterize, do not change: every test passes on the code as it is.",
        "  A test that would assert a bug is left out and named in the pull",
        "  request's body instead; the fix is another ticket.",
        "- Test the public behaviour: what a user of the repository calls or",
        "  requests, not private helpers.",
        f"- Add new test files only, {change}.",
        "- Aim at the mutation scope: a test that kills no mutant there does",
        "  not raise the baseline.",
        "",
    ]
    return "\n".join(lines)


def propose(repo, contract, stack, evidence, scope, test_cmd, test_paths, today, committed_tickets=None):
    """Write the first-suite ticket into CONTRACT/tickets (§1): (id, path,
    created). An existing first-suite ticket there, or in COMMITTED_TICKETS
    (the repository's own, when the draft is written elsewhere), is named,
    not rewritten; the id is free in both, since a draft outside the clone
    is copied over the committed directory."""
    tickets = os.path.join(contract, "tickets")
    dirs = [tickets] + ([committed_tickets] if committed_tickets else [])
    for where in dirs:
        already = find(where)
        if already is not None:
            return already[0], already[1], False
    head = subprocess.run(  # nosec B603 B607 - explicit git argv list, shell=False
        ["git", "-C", repo, "rev-parse", "HEAD"], capture_output=True, text=True, check=False
    )
    base = head.stdout.strip() if head.returncode == 0 else "unknown"
    os.makedirs(tickets, exist_ok=True)
    tid = max(spec.next_id(d) for d in dirs)
    path = os.path.join(tickets, f"{tid}.md")
    text = compose(tid, base, evidence, scope, test_cmd, test_paths, files_for(stack, repo), today)
    with open(path, "x", encoding="utf-8") as fh:
        fh.write(text)
    return tid, path, True


def ticket_text(env, ticket):
    """TICKET's text from the Tracker the profile names, or None."""
    got = subprocess.run(  # nosec B603 B607 - an adapter verb, explicit argv list, shell=False
        ["sh", f"adapters/{env.get('TRACKER', '')}/get.sh", ticket],
        capture_output=True, text=True, check=False, env=env,
    )
    return got.stdout if got.returncode == 0 and env.get("TRACKER") else None


def base_check(env, ticket, sha):
    """§4: the line when TICKET is a first suite and the contract committed
    at SHA records a suite that runs no test, else None."""
    text = ticket_text(env, ticket)
    workload = env.get("WORKLOAD", "")
    if text is None or not marked(text) or not workload:
        return None
    prefix = subprocess.run(  # nosec B603 B607 - explicit git argv list, shell=False
        ["git", "-C", env.get("WORKLOAD_CONTRACT") or workload, "rev-parse", "--show-prefix"],
        capture_output=True, text=True, check=False,
    )
    if prefix.returncode != 0:
        return None
    evidence = exempt(text, committed(workload, sha, f"{prefix.stdout.strip()}workload.env"))
    if evidence is None:
        return None
    return (f"[assign] base {sha}: not judged: ticket {ticket} is a first suite, and its base runs no test "
            f"({evidence}; docs/adr/0154 §4)")


def merge_check(env, ticket, number, judged):
    """§5: None when the step may go on; the reason it may not otherwise."""
    text = ticket_text(env, ticket)
    if text is None or not marked(text):
        return None
    got = subprocess.run(  # nosec B603 B607 - an adapter verb, explicit argv list, shell=False
        ["sh", f"adapters/{env.get('CODE_HOST', '')}/pr.sh", number],
        capture_output=True, text=True, check=False, env=env,
    )
    try:
        merged = json.loads(got.stdout).get("merged") is True if got.returncode == 0 else None
    except (ValueError, AttributeError):
        merged = None
    if merged is None:
        return f"could not read PR #{number} from {env.get('CODE_HOST', '')}"
    if merged:
        return None
    return (f"ticket {ticket} is a first suite: the merge is yours (docs/adr/0154 §5); review PR #{number}, "
            f"merge it at {judged}, then ./go resume TICKET={ticket}")


def main(argv, env=None):
    env = dict(os.environ if env is None else env)
    if len(argv) == 3 and argv[0] == "base-check":
        line = base_check(env, argv[1], argv[2])
        if line is None:
            return 1
        print(line, file=sys.stderr)
        return 0
    if len(argv) == 4 and argv[0] == "merge-check":
        why = merge_check(env, argv[1], argv[2], argv[3])
        if why is None:
            return 0
        print(f"step-merge: {why}", file=sys.stderr)
        if env.get("STEP_WHY"):
            with open(env["STEP_WHY"], "w", encoding="utf-8") as fh:
                fh.write(why + "\n")
        return 1
    print("usage: first_suite.py base-check <ticket> <sha> | merge-check <ticket> <pr number> <judged head>",
          file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
