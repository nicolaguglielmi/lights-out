"""Two tickets never hold the same file (docs/adr/0053 §5): stdlib only.

    python3 core/assign.py <ticket>      TRACKER and STATE_STORE from the profile

Run by core/steps/assign.sh before anything is cloned. Reads the ticket
from the Tracker and its `## Perimeter` (core/perimeter.sh's rules), and
the StateStore document perimeters/held, {"tickets": {<id>: [<glob>, ...]}},
written by earlier assigns, and beside it {"claims": {<id>: <n>}}, the
number of history entries each ticket's document had when its assign
admitted it (docs/adr/0151, amendment 2026-12-30). A listed ticket holds
its perimeter while its own document is in a HOLDING state (a PR is open,
or merged and not yet checked on main, docs/adr/0056), or while it is
`opened` with exactly its claim count of history entries: its assign is
still running, since the tower appends one entry when a step ends. The
read, the check and the write happen under an exclusive flock on
PERIMETERS_LOCK (default .crew/perimeters.lock), so two assigns of a fleet
(docs/adr/0120) never miss each other. When no
holder's glob overlaps one of this ticket's, the ticket's entry is written
(holders that no longer hold are dropped) and the exit is 0. Otherwise one
line names the holder and the two globs, nothing is written, and the exit
is 1: the tower records the failed attempt, the document stays `opened`,
and `./go resume` asks again (docs/adr/0034). Every line is on stderr: the
step's stdout is its JSON.
"""

import contextlib
import fcntl
import fnmatch
import json
import os
import subprocess  # nosec B404 - only for PIPE; tower.py's sh() runs the verbs
import sys

try:
    from .tower import compact, sh, text
except ImportError:  # run as a script: core/ is on sys.path
    from tower import compact, sh, text

COLLECTION, DOC = "perimeters", "held"
LOCK = os.path.join(".crew", "perimeters.lock")
# From pr-opened until main is checked: the open, unmerged states of
# core/tower.py's table, needs-human, where the rework cap leaves an open
# PR, and merged, which the main check can send back to ci-failed by a
# revert (docs/adr/0056, amending docs/adr/0053 §5).
HOLDING = ("pr-opened", "ci-failed", "ci-passed", "review", "needs-human", "merged")
WILD = "*?["


def say(line):
    print(line, file=sys.stderr, flush=True)


def perimeter(ticket_text):
    """The list items of `## Perimeter`, backticks dropped."""
    found, out = False, []
    for line in ticket_text.splitlines():
        if line.startswith("## "):
            if found:
                break
            found = line.startswith("## Perimeter")
            continue
        if found and line.startswith("- "):
            out.append(line[2:].strip().replace("`", ""))
    return out


def literal_prefix(glob):
    cut = [i for i in (glob.find(c) for c in WILD) if i >= 0]
    return glob[:min(cut)] if cut else glob


def literal_suffix(glob):
    cut = max(glob.rfind(c) for c in "*?]")
    return glob[cut + 1:]


def overlaps(a, b):
    """Could one path match both globs? Never False when one does."""
    a_lit, b_lit = literal_prefix(a) == a, literal_prefix(b) == b
    if a_lit and b_lit:
        return a == b
    if a_lit or b_lit:
        literal, glob = (a, b) if a_lit else (b, a)
        return fnmatch.fnmatchcase(literal, glob)
    pa, pb, sa, sb = literal_prefix(a), literal_prefix(b), literal_suffix(a), literal_suffix(b)
    return (pa.startswith(pb) or pb.startswith(pa)) and (sa.endswith(sb) or sb.endswith(sa))


class Refused(Exception):
    pass


def store_get(store, collection, doc_id):
    """The document, or None when absent; Refused when the store did not answer."""
    got = sh(f"adapters/{store}/get.sh", collection, doc_id, stdout=subprocess.PIPE, text=True)
    if got.returncode == 1:
        return None
    if got.returncode != 0:
        raise Refused(f"the store did not answer for {collection}/{doc_id}")
    try:
        return json.loads(got.stdout)
    except ValueError:
        raise Refused(f"{collection}/{doc_id} is not JSON") from None


@contextlib.contextmanager
def locked(path):
    """One assign at a time reads and writes perimeters/held (docs/adr/0151, amendment §3)."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def holding(doc, claim):
    """Why the holder's document holds its perimeter, or "" (docs/adr/0151, amendment §2)."""
    state = text(doc.get("state"))
    if state in HOLDING:
        return state
    if state == "opened" and isinstance(claim, int) and not isinstance(claim, bool) \
            and len(doc.get("history") or []) == claim:
        return "opened, its assign running"
    return ""


def claim(ticket, env):
    got = sh(f"adapters/{env['TRACKER']}/get.sh", ticket, stdout=subprocess.PIPE, text=True)
    if got.returncode != 0:
        raise Refused(f"{env['TRACKER']} has no ticket {ticket}")
    mine = perimeter(got.stdout)
    if not mine:
        raise Refused(f"{ticket} has no ## Perimeter: what it would hold is unknown (docs/adr/0021 §5)")
    store = env["STATE_STORE"]
    with locked(env.get("PERIMETERS_LOCK") or LOCK):
        record = store_get(store, COLLECTION, DOC) or {}
        held = record.get("tickets") or {}
        claims = record.get("claims") or {}
        keep, kept_claims = {}, {}
        for holder, globs in sorted(held.items()):
            if holder == ticket:
                continue
            why = holding(store_get(store, "tickets", holder) or {}, claims.get(holder))
            if not why:
                continue
            keep[holder] = globs
            if holder in claims:
                kept_claims[holder] = claims[holder]
            for a in mine:
                for b in globs:
                    if overlaps(a, b):
                        raise Refused(f"{ticket} waits: its perimeter overlaps {holder}'s ({a} ~ {b}), "
                                      f"held while {holder} is {why}; ./go resume TICKET={ticket} "
                                      f"once {holder} is on a green main")
        keep[ticket] = mine
        kept_claims[ticket] = len((store_get(store, "tickets", ticket) or {}).get("history") or [])
        put = sh(f"adapters/{store}/put.sh", COLLECTION, DOC,
                 input=compact({"tickets": keep, "claims": kept_claims}) + "\n", text=True)
        if put.returncode != 0:
            raise Refused(f"could not write {COLLECTION}/{DOC}")
    say(f"[assign] {ticket} holds {len(mine)} perimeter glob{'s' if len(mine) > 1 else ''}; "
        f"{len(keep) - 1} other open ticket{'s' if len(keep) != 2 else ''} hold theirs")


def main(argv, env=None):
    env = os.environ if env is None else env
    if len(argv) != 1 or not argv[0]:
        say("usage: assign.py <ticket>")
        return 2
    for var in ("TRACKER", "STATE_STORE"):
        if not env.get(var):
            say(f"assign: {var} not set; run this via ./go, not directly")
            return 2
    try:
        claim(argv[0], env)
    except Refused as refused:
        say(f"[assign] {refused}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
