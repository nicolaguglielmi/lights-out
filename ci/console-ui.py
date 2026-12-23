#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""console-ui: the console's interactions, proved in a browser (docs/adr/0059 §5).

    python3 ci/console-ui.py

Prints exactly one line on stdout, as every gate does (CLAUDE.md): `GO:
console-ui` or `NO-GO: console-ui — <why>`, exit 0 or 1; everything else goes
to stderr. It is not in `./go ci`: the workbench has no browser. It runs as a
job of .github/workflows/ci.yml, in the Playwright image site.yml pins.

Written from docs/adr/0059 and the DOM contract it names (and, for t-z, from
docs/adr/0071; for `agents`, from docs/adr/0073), not from console/index.html; aj-ap are written from docs/adr/0149 and the DOM
contract fixed with it for M106.
It starts console/serve.py itself, in snapshot mode, over
fixtures/logbook/golden-1.9.json, and drives it with Playwright. A closed
ticket has no card (docs/adr/0149 §8), so where a case below says every ticket
or every card, the board's are the logbook's tickets that are not closed:

  a. every interaction of the kanban in a scripted sequence (search, each
     filter, grouping, hiding the empty columns, collapsing, a click on a
     card, the arrows, Enter, Escape and `/`): after each step every card
     sits in the column the logbook puts it in, the cards shown are those the
     step's rule gives, the hash carries the view, and no POST was sent;
  b. a view set by interactions, read from location.hash and opened in a new
     page, draws the same lanes, columns, collapsed columns, cards and drawer;
     so does a hash written by hand;
  c. every screen's main text, #network's included, is the same under the system
     theme (light and dark), the light and the dark theme, and with localStorage
     refusing;
  d. the editor: its line is the one gates/spec.sh prints on its preview;
  e. the board's theme switch changes its theme and nothing it says;
  f. the ADR search, over a logbook read from this repository's own map,
     finds an ADR by its number, by a word of its title and by a file it
     cites;
  g. the board fits (docs/adr/0063 §1): at 1440x900 the page and the board do
     not scroll sideways, the empty columns are narrow and never collapsed,
     every column sits in its band under a band name in the logbook's order;
     at 390x844 the columns stack, the page does not scroll sideways and the
     nav is one line;
  h. the now line (§2): one on every card, in the drawer and on the timeline,
     the same text, its turn and words by the DOM contract's rules; "Your turn"
     exactly on 0009, 0007, 0004 and 0005 over the golden, plus the held
     canary of a logbook derived from it; the launch screen names that ticket;
  i. the overview's first panel, #your-turn, lists exactly those tickets;
  j. the timeline (§3): its rows are the logbook's, in order, its four stages
     are marked, a ticket opened directly skips Spec, and the back link opens
     the kanban with that card's drawer;
  k. the editor (§5): the gate's line and the Request button are in the
     viewport while a criterion has the focus, at both sizes; a save answered
     GO (intercepted: the server side is ci/logbook.sh's runtime check) clears
     the draft, disables Request and links the new ticket;
  l. the card's face (docs/adr/0068 §2): the labels (priority, feature with its
     hue), the title with the search's <mark>, the actor badge by the table's
     rule, the time in state against the reference "now", the rework pips;
  m. the card's back (§3): a modal dialog#card-back holding aside#drawer, focus
     in and the board inert, the now line, the strip and the compact rows equal
     the timeline's, the one action and the open question, Esc and a click on
     the backdrop close it and the focus returns to the card, full screen at
     390 px, no POST;
  n. "Your turn only" (§5): button#only-mine[aria-pressed], the cards, the hash
     key `turn=you` in its place in the key order, a page opened on that hash;
  o. the flight and the announcement (§4), on a LIVE console SIMULATED in the
     browser (page.route answers /v1/console.json with mode "live" and
     /v1/logbook.json first with the golden, then with one card moved): the
     moved card is marked, announced, and runs an animation unless the
     visitor prefers reduced motion;
  p. a long column scrolls inside itself with its header in view (§4);
  q. contrast and focus (§6), light and dark: every text in the board and in the
     open back against the first opaque background behind it (WCAG 2.1 AA), a
     focused card's outline at 3:1; the same for #network (an SVG text by its
     fill), every control the keyboard reaches there at 2 px and 3:1, and the
     replay label;
  r. the phone's band bar (§5);
  s. no drag but the held release's (docs/adr/0079 §3, which amends ADR 0059 §1 for
     that one gesture): over the golden no draggable attribute and no drag or drop
     handler or listener, on the board and on #network (which sends no POST either);
     over a logbook derived from it where the held release has a ticket (LIVE,
     simulated), only on that card and on the two targets;

  ac. the live canary (docs/adr/0080 §5): over the golden `section#canary` on #launch
     with one `.canary-stage[data-pct]` row per stage of the held record, `data-within`
     by delta <= max_delta, no running row, no #canary-rollback; over records derived at
     run time (a LIVE console SIMULATED as o does): the running row with the time left
     against read_at (and never below zero), "judged after N s" in a snapshot, the
     overview's section#canary at the top only while in progress, and on a rolled-back
     record #canary-rollback with the reason (the last stage's verdict when none) and the
     deciding stage marked data-decided; nothing POSTed;

ADR 0071, the governed network (every expectation is worked out from the golden's
own fields at run time; the CLI is core/network.py run as a subprocess):

  t. the route `#network[/<id>][?attempt=<n>&replay=1]` (keys in that order,
     defaults left out), the nav link, the default ticket (newest updated_at,
     ties to the highest id), select#net-ticket writing the link, a link opened
     in a new page drawing the same screen (same .net-fact set, same data-
     attributes), ?attempt=1 lighting attempt 1's gates, #network-words equal to
     `core/network.py --table`;
  u. section 2's contract for every golden ticket: section#net, #net-tower, the
     six .net-role and their data-ran, the .net-worker of each member (harness,
     model, replayed, hand-written), the .net-gate edges in run order then the
     Makefile's remaining GATES as not-run, #net-review, #net-rework only when
     there is a rework, the .net-stage nodes, #net-human; the stream (lines
     verbatim, the patch equal to the logbook's or its withheld reason); the
     tr.net-file rows with their tests, ADR links and holders;
  v. on logbooks derived from the golden: a patch over the cap shows
     data-truncated="true" and the CLI says so; an attempt rejected at perimeter
     shows one NO-GO edge and its withheld patch;
  w. the .net-fact texts of section#net are exactly the CLI's fact lines (the
     lines that start with a space) for each golden ticket at its default
     attempt, and for the default ticket;
  x. the replay, on Playwright's clock: label visible, data-row counting 0..N on
     the 2000 ms beat, data-replay=done with the static drawing at the end, no
     request sent, by the button and by ?replay=1;
  y. live, SIMULATED (page.route answers /v1/console.json with mode "live" and
     /v1/logbook.json first with a logbook derived from the golden where 0010 is
     at attempt 1 and ci-failed, then with the golden): net-new on what changed,
     #announce naming 0010, an animation unless prefers-reduced-motion, where
     none runs and the mark stays; the screen without an id follows the newest
     ticket;
  z. a 1.2 logbook (golden-1.2.json, a second console) draws the one
     .net-gate[data-gate=gates] and says the old_logbook sentence of the page's
     own #network-words, the perimeter still shown.

ADR 0073, what the contract gives the agents (every expectation is worked out
from the golden's own fields at run time):

  aa. ADR 0078 §4, the why of a NO-GO (every expectation is worked out from the
     golden's own fields at run time, the attempts left from its thresholds, the next
     move from the card's own now line): `button.why-open` on a NO-GO card and in the
     verdict cell of the timeline's `gates` and `rework` rows, the SVG `g.net-gate`
     and the stream's `li.net-line` of a NO-GO on #network (class why-open,
     role=button, tabindex=0, data-ticket, data-attempt) open the one modal
     dialog#why, by click and by focus + Enter, holding #why-line, #why-gate,
     #why-details (li, or one .withheld), #why-sast (tr with three td, or one
     .withheld; absent when the record has no sast list), #why-attempt, #why-left
     and #why-next; Esc and button.close close it and the focus returns to the
     opener; no POST; a card whose outcome is not NO-GO has no opener. Ticket 0003
     holds the sast and the test NO-GO, ticket 0002's withheld case opens from
     #network/0002?attempt=1.

  ab. ADR 0079 §3-§5, the human gate on the card, on a LIVE console SIMULATED in the
     browser over a logbook derived from the golden where ticket 0002's release is the
     held record's: over the golden no card drags (its pressable record has no ticket);
     over the derived one exactly one `.card[draggable="true"]` carries `data-launch`
     (0002's) and `#launch-drop` holds `button#drop-promote` and `button#drop-rollback`;
     Playwright's drag_to from the card onto the Rollback target opens the modal
     dialog#launch-confirm holding #lc-brief, #lc-thresholds (a data row per threshold
     judged by verify), #lc-stages (a row per stage), #lc-risk and #lc-gates; #lc-confirm
     is disabled while textarea#lc-reason is empty or blank for a rollback; no POST is
     sent before the confirmation, and the one sent then is {answer: NO-GO, version,
     held_at, brief_sha256, reason}; Enter on #drop-promote opens the same panel for GO,
     confirmable with no reason; the launch screen's #launch-go and #launch-nogo open it
     too and never call window.confirm; Esc and button.close close it and the focus
     returns to the opener.

  ad. the Overview's two panels (docs/adr/0082 and 0083, amendments of 2026-11-13): over
     the golden, section#dora before section#spend, #dora-window and one
     .dora-measure[data-key][data-measured] per measure in the ADR's order, each text the
     logbook's dora.lines verbatim; #spend-summary, ul#spend-tickets, ul#spend-roles,
     ul#spend-days (one li per line, in order) and #spend-budget, each the logbook's spend
     words verbatim; over logbooks derived from it, a measure not measured with
     data-measured=false and its reason, dora and spend unread with their errors and no
     rows, a 1.4 logbook (golden-1.4.json) with the sentence naming 1.5 and no rows, and
     ticket 0007 stopped by the budget with the budget's line in its now line in #your-turn;
     nothing POSTed.

  ae. the flow strip (docs/adr/0085 §6), over the golden in both themes: one ol.flow per card
     with the logbook's fourteen nodes (data-node, data-gate, data-verdict) in order, role=img and
     an aria-label naming each node and its verdict, no tab stop inside it, each node's title its
     line; on the back of 0010 and on #ticket/0010 and #ticket/0003 an ol.flow-detail (ol#flow on
     the timeline) whose nodes are tab stops, each with its .flow-why (aria-describedby) holding the
     logbook's line and data-seconds its seconds, the why shown on focus and on hover, every text at
     AA and the focus ring at 2 px and 3:1; Enter on 0003's NO-GO test node opens dialog#why and
     Esc gives the focus back to it; over golden-1.5.json no strip anywhere; nothing POSTed.

  af. the role matrix (docs/adr/0086 §2), over the golden in both themes: section#roles after
     #your-turn, #roles-summary the logbook's words, one tr.role-row[data-role] per role in order,
     td[data-provider] the configured provider, the provider cell starting with provider and model,
     the harness, the thinking, the state cell the row's line verbatim, a meter (value used, max
     budget, a label) exactly where both numbers are there and `no budget` where none; AA; no sideways
     scroll at 390 px; over golden-1.5.json the sentence naming 1.6 and no row.

  ag. the burn and the run in flight (docs/adr/0087 §5), over the golden in both themes: #spend-burn
     and #spend-projection the logbook's lines verbatim, data-over from burn.over, svg#spend-hours
     role=img labelled with the burn line and 24 rect.hour whose heights order as `hourly`,
     ul#spend-live one li per ticket in flight (`<id>: <line>`); the card in flight's span.live with
     data-warn, its line as aria-label and a meter, no span.live elsewhere, its back's .live-line;
     AA; over a derived logbook with a day limit under the projection data-over=true; over
     golden-1.5.json none of it; nothing POSTed.

  ah. the intakes (docs/adr/0090 §8), over the golden in both themes: section#intakes on
     #kanban holds one a.intake-card[data-intake] per logbook intake, in its order, each
     naming the tickets it became; Tab reaches a card and Enter opens #intake/<id>, whose
     div.proposed rows are the logbook's proposal with their check line and ticket link,
     and whose open question has an answer box with a label; AA for #intakes and for the
     intake screen; #request has #need with a labelled textarea and #start-intake, disabled
     in a snapshot. On a LIVE console SIMULATED over a logbook derived from the golden with
     the open intake at `proposed`: one radio group per proposed ticket, "edit" opens its
     labelled fields, and #confirm-intake POSTs /v1/intake-confirm {intake, decisions} with
     one decision per ticket in order (intercepted). No other POST; no sideways scroll at
     390 px.

  agents. the Thresholds screen's Agents panel prints the logbook's lines
     (docs/adr/0073 §10), and each card's back shows its task's MCP calls and
     its review's instructions, and no such row when they are null.

ADR 0149, a band paused, a ticket closed, a column's rules (every expectation
is worked out from the logbook's own fields at run time, over golden-1.9.json,
light and dark). g now measures the fit with the column rules drawn and without
a `closed` column, and q's AA contrast covers .band-paused, .col-rules and
#closed-count:

  aj. a paused band (§8): .band[data-paused=true] and its .band-paused, word for
     word from `pauses.bands`; no data-paused on any other band; at 390x844 the
     band bar says "<Band>, paused";
  ak. a card held by a pause: data-turn stopped, its now line naming the band
     and who paused it;
  al. closed tickets (§5, §8): no closed column and no card on the board,
     #closed-count and its link to #tickets, the ticket's row there and
     section#closed on its screen with the outcome, the reason, by, via and at;
  am. the column rules: .col-rules on every column that is not collapsed, the
     actor of NEXT[state] by the page's #tower-machine (checked against the
     tables), "at most N attempts" on ci-failed only, the skills of the step's
     role; over a derived logbook with another N, skills files and a role with
     none recorded;
  an. the writes, on a LIVE console SIMULATED as ab does, with a session that
     may operate: pause and unpause from the ops bar, close on the ticket screen
     only where §5 allows it, the confirm disabled until a reason is typed, one
     POST per confirmation (intercepted); no such control on the kanban, and
     none enabled in a snapshot;
  ao. Release paused (§4), over a logbook derived here from the golden: GO and
     #drop-promote refused with the pause's line and nothing sent, NO-GO and
     #drop-rollback as ADR 0079 has them;
  ap. golden-1.8.json, a second console: no pause mark, no closed count, no
     skills rule.

Every comparison is shown first to fail on a wrong input (self_checks, and
the probes in a_board and a_posts): a gate that cannot fail is not a gate.
"""
import datetime
import fnmatch
import json
import os
import pathlib
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request

NAME = "console-ui"
ROOT = pathlib.Path(__file__).resolve().parent.parent
GOLDEN = ROOT / "fixtures" / "logbook" / "golden-1.9.json"
GOLDEN_18 = ROOT / "fixtures" / "logbook" / "golden-1.8.json"  # before 1.9: no pauses, no skills (ap)
GOLDEN_15 = ROOT / "fixtures" / "logbook" / "golden-1.5.json"
GOLDEN_14 = ROOT / "fixtures" / "logbook" / "golden-1.4.json"
SCREENS = ["overview", "kanban", "tickets", "ticket/{id}", "specs", "request", "adrs", "incidents", "launch", "thresholds", "network", "network/0010"]
THEME_KEY = "lights-out.theme"
TIMEOUT_MS = 5000


class Fail(Exception):
    """A NO-GO: one line for stdout, the details already on stderr."""


def say(*parts):
    print(*parts, file=sys.stderr, flush=True)


def need(cond, why, *details):
    if not cond:
        for d in details:
            say(d)
        raise Fail(why)


# --- what a view is, and how the hash writes it (docs/adr/0059 §1) --------------

HASH_KEYS = ("q", "feature", "priority", "turn", "group", "empty", "collapsed", "card")


def enc(value):
    """encodeURIComponent, for the characters these views hold."""
    return urllib.parse.quote(value, safe="-_.!~*'()")


class View:
    """The page's one view; every interaction changes it and nothing else."""

    def __init__(self, **kw):
        self.q, self.feature, self.priority, self.turn, self.group, self.empty = "", "", "", "", "", ""
        self.collapsed, self.card = [], ""
        self.__dict__.update(kw)

    def hash(self):
        """#kanban?q=..&feature=..&priority=..&turn=you&group=..&empty=hide&collapsed=a,b&card=0005,
        keys in that order, the defaults left out."""
        parts = []
        for key in HASH_KEYS:
            value = getattr(self, key)
            if value:
                parts.append(f"{key}=" + (",".join(enc(v) for v in value) if key == "collapsed" else enc(value)))
        return "#kanban" + ("?" + "&".join(parts) if parts else "")


def read_hash(raw):
    """(keys in the order written, {key: value}) of a #kanban hash, decoded; collapsed is a list."""
    head, _, query = raw.partition("?")
    if head != "#kanban":
        return None, None
    keys, view = [], {}
    for pair in filter(None, query.split("&")):
        key, _, value = pair.partition("=")
        keys.append(key)
        if key == "collapsed":  # a, b joined by a comma, whether or not the comma is itself escaped
            view[key] = [s for v in value.split(",") for s in urllib.parse.unquote(v).split(",") if s]
        else:
            view[key] = urllib.parse.unquote(value)
    return keys, view


def view_problems(raw, view):
    """Why the hash RAW is not the view VIEW, or None."""
    keys, got = read_hash(raw)
    if keys is None:
        return f"location.hash is {raw!r}, want a #kanban hash"
    if keys != [k for k in HASH_KEYS if k in keys]:
        return f"the hash {raw!r} writes its keys out of order {keys}, want the order {list(HASH_KEYS)}"
    want = {k: getattr(view, k) for k in HASH_KEYS if getattr(view, k)}
    if "collapsed" in got:
        got["collapsed"] = sorted(got["collapsed"])
    if "collapsed" in want:
        want["collapsed"] = sorted(want["collapsed"])
    if got != want:
        return f"the hash {raw!r} says {got}, the view is {want}"
    if len(view.collapsed) <= 1 and raw != view.hash():
        return f"the hash is {raw!r}, want exactly {view.hash()!r}"
    return None


# --- the board, as the page draws it ------------------------------------------

BOARD_JS = """() => {
  const lane = (el) => { const l = el.closest('.lane[data-lane]'); return l ? l.dataset.lane : null; };
  const cols = [...document.querySelectorAll('.col[data-state]')].map((c) => ({
    state: c.dataset.state, lane: lane(c), collapsed: c.classList.contains('collapsed'),
    // textContent, not innerText: a column's words are the DOM's, and the
    // CSS that sets their case is presentation, like the theme.
    cards: [...c.querySelectorAll('.card[data-id]')].map((k) => k.dataset.id), text: c.textContent}));
  const drawer = document.querySelector('aside#drawer');
  const q = document.querySelector('input#kanban-q');
  const val = (n) => { const s = document.querySelector('main select[name=' + n + ']'); return s ? s.value : null; };
  const active = document.activeElement;
  const mine = document.querySelector('button#only-mine');
  return {only_mine: mine ? mine.getAttribute('aria-pressed') : null, cols, lanes: [...document.querySelectorAll('.lane[data-lane]')].map((l) => l.dataset.lane),
    drawer: drawer ? drawer.dataset.id : null, hash: location.hash, history: history.length,
    controls: {q: q ? q.value : null, feature: val('feature'), priority: val('priority'), group: val('group'), empty: val('empty')},
    active: active ? {tag: active.tagName, id: active.id, card: active.dataset ? active.dataset.id || null : null,
                      inCard: !!(active.closest && active.closest('.card[data-id]'))} : null};
}"""


def board_problems(board, col_of):
    """What is wrong with the cards on the board: a card outside the column the
    logbook puts it in, a card twice, a collapsed column that shows a card."""
    bad, seen = [], set()
    for col in board["cols"]:
        if col["collapsed"] and col["cards"]:
            bad.append(f"the collapsed column {col['state']} shows {col['cards']}")
        for card in col["cards"]:
            if card in seen:
                bad.append(f"card {card} is drawn twice")
            seen.add(card)
            if col_of.get(card) != col["state"]:
                bad.append(f"card {card} sits in the column {col['state']}, the logbook's is {col_of.get(card)}")
    return bad


def signature(board):
    """What a view draws: lanes, columns with their lane and collapse, the cards, the drawer."""
    return {"lanes": board["lanes"], "cols": [(c["lane"], c["state"], c["collapsed"], c["cards"]) for c in board["cols"]],
            "drawer": board["drawer"]}


def shown(board):
    return {card: col["state"] for col in board["cols"] for card in col["cards"]}


def matches(ticket, q="", feature="", priority="", turn="", you=()):
    """Whether the card of TICKET shows under the search Q and the filters:
    the search is over the id, the title and the perimeter, a path matching a
    card when one of its globs matches it (`*` crosses `/`) or contains it;
    TURN "you" keeps the tickets of YOU, the ids whose turn is a person's."""
    if feature and ticket.get("feature") != feature:
        return False
    if priority and ticket.get("priority") != priority:
        return False
    if turn == "you" and ticket["id"] not in you:
        return False
    if not q:
        return True
    low = q.lower()
    globs = ticket["perimeter"] if isinstance(ticket.get("perimeter"), list) else []
    return (low in ticket["id"].lower() or low in str(ticket.get("title") or "").lower()
            or any(low in g.lower() or fnmatch.fnmatchcase(q, g) for g in globs))


def text_diff(a, b):
    """The first line two texts differ at, for a message; None when they are the same."""
    if a == b:
        return None
    la, lb = a.splitlines(), b.splitlines()
    for i in range(max(len(la), len(lb))):
        x, y = (la[i] if i < len(la) else "<end>"), (lb[i] if i < len(lb) else "<end>")
        if x != y:
            return f"line {i + 1}: {x[:100]!r} against {y[:100]!r}"
    return "the texts differ in their line ends"


# --- processes ------------------------------------------------------------------

def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Served:
    """A server process of this repository, on a free loopback port, until the block ends."""

    def __init__(self, argv, env, probe):
        self.port = free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        self.log = tempfile.TemporaryFile()
        self.argv, self.env, self.probe = argv, dict(env), probe

    def __enter__(self):
        self.env.update(self.listen(self.port))
        self.proc = subprocess.Popen(self.argv, cwd=ROOT, env=self.env, stdout=subprocess.DEVNULL, stderr=self.log)
        for _ in range(100):
            if self.proc.poll() is not None:
                break
            try:
                urllib.request.urlopen(self.base + self.probe, timeout=1).close()
                return self
            except OSError:
                time.sleep(0.1)
        self.log.seek(0)
        err = self.log.read().decode(errors="replace")[-600:]
        self.proc.kill()
        raise Fail(f"{' '.join(self.argv[-1:])} did not answer on {self.base}{self.probe}: {err.strip()[-300:]}")

    def __exit__(self, *exc):
        self.proc.kill()
        self.proc.wait()
        self.log.close()

    @staticmethod
    def listen(port):
        return {}


class Console(Served):
    def __init__(self, logbook, **env):
        base = {k: v for k, v in os.environ.items() if not k.startswith("CONSOLE_")}
        super().__init__([sys.executable, str(ROOT / "console" / "serve.py")],
                         {**base, "CONSOLE_SNAPSHOT": str(logbook), **env}, "/v1/console.json")

    @staticmethod
    def listen(port):
        return {"CONSOLE_LISTEN": str(port), "CONSOLE_PORT": str(port)}


class Board(Served):
    def __init__(self):
        base = {k: v for k, v in os.environ.items() if not k.startswith(("BOARD_", "STATE_STORE"))}
        super().__init__([sys.executable, str(ROOT / "board" / "serve.py")], {**base, "BOARD_STATIC": "1"}, "/")

    @staticmethod
    def listen(port):
        return {"BOARD_LISTEN": str(port), "BOARD_PORT": str(port)}


def gate_line(markdown):
    """The one line gates/spec.sh prints on this Markdown, run in the repository."""
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as fh:
        fh.write(markdown)
    try:
        done = subprocess.run(["sh", "gates/spec.sh", fh.name], cwd=ROOT, capture_output=True, text=True, check=False)
    finally:
        os.unlink(fh.name)
    return done.stdout.strip()


# --- a page with watchers --------------------------------------------------------

class Tab:
    """A page that records what it asks for and what it throws."""

    def __init__(self, ctx, base):
        self.page, self.base = ctx.new_page(), base
        self.posts, self.foreign, self.errors, self.inflight = [], [], [], 0
        self.page.on("request", self._request)
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.page.on("response", self._done)
        self.page.on("requestfailed", self._done)

    def _request(self, r):
        path = urllib.parse.urlparse(r.url).path
        if r.method == "POST":
            self.posts.append(path)
            self.inflight += path == "/v1/spec-check"
        if not r.url.startswith(self.base) and not r.url.startswith(("data:", "about:", "blob:")):
            self.foreign.append(r.url)

    def _done(self, r):
        req = getattr(r, "request", r)
        if req.method == "POST" and urllib.parse.urlparse(req.url).path == "/v1/spec-check":
            self.inflight = max(0, self.inflight - 1)

    def audit(self, what, allow=()):
        need(not self.errors, f"{what}: the page threw {self.errors[0][:200] if self.errors else ''}", *self.errors)
        need(not self.foreign, f"{what}: the page asked the network for {self.foreign[:2]}")
        bad = [p for p in self.posts if p not in allow]
        need(not bad, f"{what}: the page sent a POST to {bad} ({'only ' + str(list(allow)) + ' allowed' if allow else 'no POST allowed'})")

    def load(self, hash_):
        self.page.goto(self.base + "/" + hash_)
        try:
            self.page.wait_for_selector("main h1", timeout=TIMEOUT_MS)
        except Exception:  # noqa: BLE001 - a page that draws no screen is a NO-GO that says what it threw
            raise Fail(f"the page drew no main h1 for {hash_} in {TIMEOUT_MS} ms; it threw {self.errors[:2] or 'nothing'}") from None

    def stable_text(self, what, selector="main", rounds=2, gap=400):
        """The text of SELECTOR once it has stopped changing."""
        last = None
        for _ in range(20):
            now = self.page.inner_text(selector)
            if now == last:
                rounds -= 1
                if rounds <= 0:
                    return now
            else:
                last, rounds = now, 1
            self.page.wait_for_timeout(gap // 2)
        raise Fail(f"{what}: the text of {selector} never settled")

    def wait(self, js, arg, what, timeout=TIMEOUT_MS):
        try:
            self.page.wait_for_function(js, arg=arg, timeout=timeout)
        except Exception as exc:  # noqa: BLE001 - a timeout becomes the NO-GO that names what was awaited
            raise Fail(f"{what}: {str(exc).splitlines()[0][:200]}") from None


# --- a. the kanban --------------------------------------------------------------

class Kanban:
    """The kanban screen, one step at a time, each step checked."""

    def __init__(self, tab, golden):
        self.tab, self.page = tab, tab.page
        self.tickets = drawn(golden)
        self.col_of = {c: col["state"] for col in golden["kanban"] for c in col["tickets"]}
        self.order = {col["state"]: col["tickets"] for col in golden["kanban"]}
        self.you = {i for i, e in turns_of(golden).items() if e["turn"] == "you"}
        self.view = View()

    def board(self):
        return self.page.evaluate(BOARD_JS)

    def expect(self, what, **kw):
        """Wait until the cards shown are the ones the rule gives, then check the board and the hash."""
        want = {t["id"] for t in self.tickets if matches(t, kw.get("q", self.view.q), kw.get("feature", self.view.feature),
                                                         kw.get("priority", self.view.priority), kw.get("turn", self.view.turn), self.you)}
        got = {}
        for _ in range(60):
            b = self.board()
            got = shown(b)
            if set(got) == want and not board_problems(b, self.col_of):
                break
            self.page.wait_for_timeout(50)
        need(set(got) == want, f"kanban, {what}: the cards shown are {sorted(got)}, want {sorted(want)}")
        self.check(what)
        return b

    def check(self, what):
        """The board and the hash after a step: the hash is allowed a moment to follow."""
        for _ in range(20):
            b = self.board()
            problem = view_problems(b["hash"], self.view)
            if problem is None:
                break
            self.page.wait_for_timeout(50)
        bad = board_problems(b, self.col_of)
        need(not bad, f"kanban, {what}: {bad[0] if bad else ''}", *bad)
        need(problem is None, f"kanban, {what}: {problem}")
        self.tab.audit(f"kanban, {what}")
        return b

    def search(self, q, what):
        self.view.q = q
        self.page.fill("input#kanban-q", q)
        return self.expect(what)

    def select(self, name, value, what, loose=False):
        """Choose VALUE in a select. A value the logbook's tickets do not carry (a
        'none' the page may offer) is not given a set of cards, only the invariants."""
        setattr(self.view, name, value)
        self.page.select_option(f"main select[name={name}]", value)
        if loose:
            self.page.wait_for_timeout(200)
            return self.check(what)
        return self.expect(what)

    def only_mine(self, on, what):
        """Press or release button#only-mine; its aria-pressed must say which."""
        self.view.turn = "you" if on else ""
        self.page.click("button#only-mine")
        self.tab.wait("want => { const b = document.querySelector('button#only-mine'); return !!b && b.getAttribute('aria-pressed') === want; }",
                      "true" if on else "false", f"kanban, {what}: button#only-mine never became aria-pressed={'true' if on else 'false'}")
        return self.expect(what)

    def options(self, name):
        return self.page.evaluate("n => [...document.querySelectorAll('main select[name=' + n + '] option')].map(o => o.value)", name)

    def toggle(self, state, what):
        """Click the toggle of a column (the first, when lanes repeat it)."""
        self.page.locator(f".col[data-state='{state}'] button.col-toggle").first.click()
        if state in self.view.collapsed:
            self.view.collapsed.remove(state)
        else:
            self.view.collapsed.append(state)
        self.tab.wait("([s, want]) => document.querySelector(\".col[data-state='\" + s + \"']\").classList.contains('collapsed') === want",
                      [state, state in self.view.collapsed], f"kanban, {what}: the column never {'collapsed' if state in self.view.collapsed else 'expanded'}")
        return self.check(what)

    def card(self, ident):
        return f".card[data-id='{ident}']"

    def open_card(self, ident, what):
        self.page.click(self.card(ident))
        self.view.card = ident
        self.drawer_is(ident, what)

    def drawer_is(self, ident, what):
        self.tab.wait("id => { const d = document.querySelector('aside#drawer'); return (d ? d.dataset.id : '') === id; }",
                      ident, f"kanban, {what}: the drawer of {ident} never showed" if ident else f"kanban, {what}: the drawer never closed")
        self.check(what)

    def key(self, key, what):
        self.page.keyboard.press(key)
        self.page.wait_for_timeout(120)
        return self.check(what)


def a_posts(browser, base):
    """The probe that makes 'no POST was sent' mean something: a POST the page
    makes is seen by the tab's watcher."""
    ctx = browser.new_context()
    tab = Tab(ctx, base)
    tab.load("#overview")
    tab.page.evaluate("fetch('/v1/answer', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'}).catch(() => 0)")
    tab.page.wait_for_timeout(300)
    need(tab.posts == ["/v1/answer"], f"the POST watcher did not see a POST the page made: {tab.posts}")
    need(not tab.foreign, f"the console asked the network for {tab.foreign}")
    ctx.close()
    # The same for a request off the origin, from a page with no content security policy.
    ctx = browser.new_context()
    tab = Tab(ctx, base)
    tab.page.set_content("<img src='http://assets.invalid/x.png'>")
    tab.page.wait_for_timeout(500)
    need(tab.foreign, "the network watcher did not see a request off the origin")
    ctx.close()


def a_board(browser, base, golden):
    ctx = browser.new_context(viewport={"width": 1600, "height": 900})
    tab = Tab(ctx, base)
    k = Kanban(tab, golden)
    tab.load("#kanban")
    start = k.board()
    h0 = start["history"]

    # The probe that makes the invariant mean something: a card moved to another
    # column by hand is a violation it must name.
    probe = json.loads(json.dumps(start))
    first = next(c for c in probe["cols"] if len(c["cards"]) > 0)
    other = next(c for c in probe["cols"] if c is not first)
    other["cards"].append(first["cards"].pop())
    need(board_problems(probe, k.col_of), "the board invariant accepted a card moved to another column")
    probe["cols"][0]["collapsed"], probe["cols"][0]["cards"] = True, ["x"]
    need(len(board_problems(probe, k.col_of)) >= 1, "the board invariant accepted a collapsed column that shows a card")

    # The default view: every ticket on its card, in the column and the order the logbook says.
    all_ids = {t["id"] for t in k.tickets}
    b = k.expect("the default view")
    need(set(shown(b)) == all_ids, f"kanban: the default view shows {sorted(shown(b))}, want every ticket {sorted(all_ids)}")
    for col in b["cols"]:
        want = k.order.get(col["state"])
        need(want is not None, f"kanban: the column {col['state']} is not one of the logbook's: {sorted(k.order)}")
        need(col["cards"] == want, f"kanban: the column {col['state']} holds {col['cards']}, the logbook's order is {want}")
    need(all(c["lane"] in ("", None) for c in b["cols"]) and set(b["lanes"]) <= {""}, f"kanban: not grouped, but the lanes are {b['lanes']}")
    need(k.view.hash() == "#kanban", "the default view is not the bare #kanban")

    # Search: the id, the title, and the perimeter, a path by a glob or by containing it.
    searches = ["waitlist", "app/backend/geocoder/cache.py", "router.py", "0009", "README", "zzz-nothing"]
    for q in searches:
        k.search(q, f"search {q!r}")
    need(shown(k.board()) == {}, "kanban: a search that matches nothing still shows cards")
    k.search("", "search cleared")
    need(set(shown(k.board())) == all_ids, "kanban: clearing the search does not bring every card back")
    need(any(matches(t, "app/backend/geocoder/cache.py") for t in k.tickets), "the golden has no ticket a glob matches: the search of a path proves nothing")

    # Each filter, each value it offers, alone and together.
    for name in ("feature", "priority"):
        values = k.options(name)
        carried = {t.get(name) for t in k.tickets if t.get(name)}
        need("" in values and carried <= set(values), f"kanban: the {name} filter offers {values}, want '' and {sorted(carried)}")
        for value in values:
            if value:
                k.select(name, value, f"{name} = {value}", loose=value not in carried)
        k.select(name, "", f"{name} cleared")
    feature = next((t["feature"] for t in k.tickets if t.get("feature") and t.get("priority")), None)
    if feature:
        prio = next(t["priority"] for t in k.tickets if t.get("feature") == feature)
        k.select("feature", feature, f"feature {feature}")
        k.select("priority", prio, f"feature {feature} and priority {prio}")
        k.search("a", "feature, priority and a search together")
        k.search("", "the search cleared")
        k.select("priority", "", "priority cleared")
        k.select("feature", "", "feature cleared")

    # Grouping: lanes by feature, by priority, and back.
    for group, field in (("feature", "feature"), ("priority", "priority")):
        b = k.select("group", group, f"grouped by {group}")
        lanes = set(b["lanes"])
        need(len(lanes) >= 2, f"kanban: grouped by {group}, the lanes are {sorted(lanes)}")
        for col in b["cols"]:
            for card in col["cards"]:
                t = next(t for t in k.tickets if t["id"] == card)
                if t.get(field):
                    need(col["lane"] == t[field], f"kanban: grouped by {group}, card {card} ({t[field]}) is in the lane {col['lane']!r}")
                else:
                    need(col["lane"] not in {x.get(field) for x in k.tickets if x.get(field)},
                         f"kanban: grouped by {group}, card {card} has none but sits in the lane {col['lane']!r}")
    b = k.select("group", "", "ungrouped")
    need(set(b["lanes"]) <= {""}, f"kanban: ungrouped, the lanes are {b['lanes']}")

    # Hiding the empty columns, and with a filter on.
    b = k.select("empty", "hide", "empty columns hidden")
    need(all(c["cards"] or c["collapsed"] for c in b["cols"]), "kanban: hiding the empty columns left one with no card")
    need({c["state"] for c in b["cols"]} == {k.col_of[i] for i in all_ids}, f"kanban: hiding the empty columns leaves {[c['state'] for c in b['cols']]}")
    if feature:
        k.select("feature", feature, "empty columns hidden and a feature")
        b = k.board()
        need(all(c["cards"] for c in b["cols"]), "kanban: hidden empties and a filter left an empty column")
        k.select("feature", "", "feature cleared again")
    k.select("empty", "", "empty columns shown")

    # Collapsing and expanding a column: its state and count only, no card.
    full = next(c for c in k.board()["cols"] if len(c["cards"]) >= 2)
    b = k.toggle(full["state"], f"collapse {full['state']}")
    col = next(c for c in b["cols"] if c["state"] == full["state"])
    need(col["collapsed"] and not col["cards"], f"kanban: {full['state']} collapsed still shows {col['cards']}")
    need(full["state"] in col["text"] and str(len(full["cards"])) in col["text"],
         f"kanban: the collapsed column shows {col['text']!r}, want its state {full['state']} and its count {len(full['cards'])}")
    b = k.toggle(full["state"], f"expand {full['state']}")
    col = next(c for c in b["cols"] if c["state"] == full["state"])
    need(not col["collapsed"] and col["cards"] == full["cards"], f"kanban: {full['state']} expanded shows {col['cards']}, want {full['cards']}")
    two = [c["state"] for c in k.board()["cols"] if c["cards"]][:2]
    for state in two:
        k.toggle(state, f"collapse {state} beside another")
    need(sorted(k.view.collapsed) == sorted(two) and sum(c["collapsed"] for c in k.board()["cols"]) == 2, f"kanban: two collapsed columns, the page shows {k.board()['hash']}")
    for state in two:
        k.toggle(state, f"expand {state} beside another")
    k.expect("both expanded")

    # A click on a card opens the drawer; Escape closes it; Enter opens it again.
    target = next((t["id"] for t in k.tickets if any(n not in t["id"] and n not in str(t.get("title")) for n in t.get("adrs") or [])), None)
    need(target, "the golden has no ticket governed by an ADR whose number is not in the ticket's own: the drawer's ADRs prove nothing")
    k.open_card(target, f"a click on card {target}")
    drawer = k.page.inner_text("aside#drawer")
    t = next(t for t in k.tickets if t["id"] == target)
    need(t["state"] in drawer, f"kanban: the drawer of {target} does not say its state {t['state']}", drawer[:300])
    need(k.page.locator(f"aside#drawer a[href='#ticket/{target}']").count() >= 1, f"kanban: the drawer of {target} links no #ticket/{target}", drawer[:300])
    for n in t["adrs"]:
        if n not in t["id"] and n not in str(t.get("title")):
            need(n in drawer, f"kanban: the drawer of {target} does not name ADR {n}, which governs its perimeter", drawer[:300])
    k.view.card = ""
    k.key("Escape", "Escape closes the drawer")
    k.drawer_is("", "after Escape")
    k.page.focus(k.card(target))
    need(k.board()["active"]["card"] == target, f"kanban: card {target} cannot be focused: {k.board()['active']}")
    k.page.keyboard.press("Enter")
    k.view.card = target
    k.drawer_is(target, "Enter opens the drawer of the focused card")
    k.view.card = ""
    k.key("Escape", "Escape closes it again")
    k.drawer_is("", "after Escape again")

    # The arrows: up and down inside a column, left and right across columns, and `/`.
    b = k.board()
    col = next(c for c in b["cols"] if len(c["cards"]) >= 2)
    one, two = col["cards"][0], col["cards"][1]
    k.page.focus(k.card(one))
    k.key("ArrowDown", "ArrowDown")
    need(k.board()["active"]["card"] == two, f"kanban: ArrowDown from {one} did not reach {two}: {k.board()['active']}")
    k.key("ArrowUp", "ArrowUp")
    need(k.board()["active"]["card"] == one, f"kanban: ArrowUp from {two} did not return to {one}: {k.board()['active']}")
    cols = [c for c in k.board()["cols"] if c["cards"]]
    need(len(cols) >= 2, "the golden has fewer than two columns with cards: the left and right arrows prove nothing")
    left = cols[0]

    def column_of_focus(now):
        found = [c["state"] for c in now["cols"] if now["active"] and now["active"]["card"] in c["cards"]]
        return [c["state"] for c in now["cols"]].index(found[0]) if found else None

    order = [c["state"] for c in k.board()["cols"]]
    k.page.focus(k.card(left["cards"][0]))
    k.key("ArrowRight", "ArrowRight")
    reached = column_of_focus(k.board())
    need(reached is not None and reached > order.index(left["state"]),
         f"kanban: ArrowRight from {left['cards'][0]} in {left['state']} did not reach a card in a column to its right: {k.board()['active']}")
    k.key("ArrowLeft", "ArrowLeft")
    back = column_of_focus(k.board())
    need(back is not None and back < reached, f"kanban: ArrowLeft from column {order[reached]} did not reach a card in a column to its left: {k.board()['active']}")
    k.page.focus(k.card(one))
    k.page.keyboard.press("/")
    k.page.wait_for_timeout(100)
    need(k.board()["active"]["id"] == "kanban-q", f"kanban: / did not focus the search: {k.board()['active']}")
    k.check("the / key")

    # The probe for the hash: interactions use replaceState, so none added a history entry.
    need(k.board()["history"] == h0, f"kanban: interactions added {k.board()['history'] - h0} history entries; they must replaceState")
    k.tab.audit("kanban, the whole sequence")

    # Back to the defaults: the hash is bare again.
    k.page.keyboard.press("Escape")
    k.page.fill("input#kanban-q", "")
    k.view = View(collapsed=[], card="")
    k.page.evaluate("location.hash = '#kanban'")
    k.expect("reset")
    ctx.close()


# --- b. a view in the link --------------------------------------------------------

def b_hash(browser, base, golden):
    ctx = browser.new_context(viewport={"width": 1600, "height": 900})
    tab = Tab(ctx, base)
    k = Kanban(tab, golden)
    tab.load("#kanban")
    k.search("app", "search app")
    k.select("group", "priority", "grouped by priority")
    k.select("empty", "hide", "empty columns hidden")
    states = [c["state"] for c in k.board()["cols"] if c["cards"]]
    pick = states[-1]
    k.toggle(pick, f"collapse {pick}")
    ident = next(c["cards"][0] for c in k.board()["cols"] if c["cards"] and c["state"] != pick)
    k.open_card(ident, f"open {ident}")
    raw = k.board()["hash"]
    expected = f"#kanban?q=app&group=priority&empty=hide&collapsed={enc(pick)}&card={ident}"
    need(raw == expected, f"b: the hash of the view is {raw!r}, want {expected!r}")
    first = signature(k.board())
    need(first["drawer"] == ident and any(c[2] for c in first["cols"]) and len(first["lanes"]) >= 2, f"b: the view is not what was set: {first}")

    # A new page on that hash draws the same.
    again = Tab(ctx, base)
    again.load(raw)
    again.wait("id => { const d = document.querySelector('aside#drawer'); return !!d && d.dataset.id === id; }", ident,
               "b: the new page never opened the drawer")
    second = Kanban(again, golden)
    other = signature(second.board())
    need(other == first, f"b: the page opened on {raw!r} draws {other}, the page that wrote it drew {first}")
    need(second.board()["controls"] == k.board()["controls"], f"b: the controls differ: {second.board()['controls']} against {k.board()['controls']}")
    bad = board_problems(second.board(), second.col_of)
    need(not bad, f"b: the page opened on the hash: {bad[0] if bad else ''}")
    again.audit("b, the page opened on a hash")

    # A reload keeps the view.
    again.page.reload()
    again.page.wait_for_selector("main h1", timeout=TIMEOUT_MS)
    again.wait("id => { const d = document.querySelector('aside#drawer'); return !!d && d.dataset.id === id; }", ident, "b: a reload lost the drawer")
    need(signature(second.board()) == first, "b: a reload does not draw the same board")

    # A hash written by hand, with the keys in the order the page writes them:
    # grouped by feature, the empty columns hidden, one column collapsed, and
    # the drawer of a card in another column open.
    opened = next(t for t in drawn(golden) if t.get("feature"))
    folded = golden_state(golden, next(t["id"] for t in drawn(golden) if golden_state(golden, t["id"]) != golden_state(golden, opened["id"])))
    hand = f"#kanban?group=feature&empty=hide&collapsed={enc(folded)}&card={opened['id']}"
    hand_tab = Tab(ctx, base)
    hand_tab.load(hand)
    hand_tab.wait("id => { const d = document.querySelector('aside#drawer'); return !!d && d.dataset.id === id; }", opened["id"],
                  "b: a hash written by hand did not open the drawer")
    hk = Kanban(hand_tab, golden)
    b = hk.board()
    want = {t["id"] for t in drawn(golden) if golden_state(golden, t["id"]) != folded}
    need(not board_problems(b, hk.col_of), f"b: the hash {hand!r}: {board_problems(b, hk.col_of)[:1]}")
    need(set(shown(b)) == want, f"b: the hash {hand!r} shows {sorted(shown(b))}, want every card but those of {folded}: {sorted(want)}")
    need(any(c["collapsed"] and c["state"] == folded for c in b["cols"]), f"b: the hash {hand!r} did not collapse {folded}")
    need(all(c["cards"] or c["collapsed"] for c in b["cols"]), f"b: the hash {hand!r} hides the empty columns, but one shows nothing")
    need(opened["feature"] in b["lanes"] and len(b["lanes"]) >= 2, f"b: the hash {hand!r} groups by feature, but the lanes are {b['lanes']}")
    hand_tab.audit("b, a hash written by hand")
    ctx.close()


def golden_state(golden, ident):
    return next(col["state"] for col in golden["kanban"] if ident in col["tickets"])


# --- c. the theme -----------------------------------------------------------------

STORAGE_THROWS = """
Object.defineProperty(window, 'localStorage', {configurable: true, get() { throw new DOMException('storage is refused', 'SecurityError'); }});
"""
VARIANTS = [
    # name, the OS's scheme, the switch's choice, the dataset the choice gives, storage works
    ("system, light OS", "light", None, None, True),
    ("system, dark OS", "dark", None, None, True),
    ("light, light OS", "light", "light", "light", True),
    ("dark, light OS", "light", "dark", "dark", True),
    ("light, dark OS", "dark", "light", "light", True),
    ("dark, dark OS", "dark", "dark", "dark", True),
    ("storage refused, dark chosen", "light", "dark", "dark", False),
    ("storage refused, nothing chosen", "dark", None, None, False),
]


def c_themes(browser, base, golden):
    tid = next((t["id"] for t in golden["tickets"] if t["id"] == "0009"), golden["tickets"][0]["id"])
    screens = [s.format(id=tid) for s in SCREENS]
    texts, backgrounds = {}, {}
    for name, scheme, choice, dataset, storage in VARIANTS:
        ctx = browser.new_context(color_scheme=scheme, viewport={"width": 1440, "height": 900})
        if not storage:
            ctx.add_init_script(STORAGE_THROWS)
        tab = Tab(ctx, base)
        for screen in screens:
            tab.page.goto("about:blank")
            tab.load("#" + screen)
            head = tab.page.evaluate("document.querySelector('select#theme') ? document.querySelector('select#theme').value : null")
            need(head is not None, f"c ({name}): {screen} has no select#theme in the header")
            options = tab.page.evaluate("[...document.querySelectorAll('select#theme option')].map(o => o.value)")
            need(sorted(options) == ["dark", "light", "system"], f"c ({name}): select#theme offers {options}, want system, light, dark")
            if choice and (screen == screens[0] or not storage):
                tab.page.select_option("select#theme", choice)
                tab.page.wait_for_timeout(100)
            got = tab.page.evaluate("document.documentElement.dataset.theme ?? null")
            need(got == dataset, f"c ({name}): on {screen}, data-theme is {got!r}, want {dataset!r}")
            if choice and storage:
                need(tab.page.evaluate("document.querySelector('select#theme').value") == choice,
                     f"c ({name}): the switch does not show the choice kept in localStorage on {screen}")
                kept = tab.page.evaluate(f"localStorage.getItem('{THEME_KEY}')")
                need(kept == choice, f"c ({name}): localStorage['{THEME_KEY}'] is {kept!r}, want {choice!r}")
            texts.setdefault(screen, {})[name] = tab.stable_text(f"c ({name}) {screen}")
            tab.audit(f"c ({name}) {screen}", allow=("/v1/spec-check",))
            if screen == "overview":
                backgrounds[name] = tab.page.evaluate("getComputedStyle(document.body).backgroundColor")
        ctx.close()
    # The same words in every theme, on every screen.
    probe = {"a": "one\ntwo", "b": "one\ntwo!"}
    need(text_diff(probe["a"], probe["b"]) is not None, "the text comparison does not see a changed word")
    for screen, by_variant in texts.items():
        base_name, base_text = next(iter(by_variant.items()))
        need(len(base_text.strip()) > 20, f"c: the {screen} screen says almost nothing: {base_text[:60]!r}")
        for name, text in by_variant.items():
            diff = text_diff(base_text, text)
            need(diff is None, f"c: {screen} reads differently under {name} than under {base_name}: {diff}")
    # And the theme is colour: light and dark differ, and `system` follows the OS.
    need(backgrounds["light, light OS"] != backgrounds["dark, light OS"],
         f"c: the light and dark themes paint the same background {backgrounds['light, light OS']}")
    need(backgrounds["system, light OS"] == backgrounds["light, light OS"], "c: system in a light OS is not the light theme")
    need(backgrounds["system, dark OS"] == backgrounds["dark, dark OS"], "c: system in a dark OS is not the dark theme")
    need(backgrounds["dark, light OS"] == backgrounds["dark, dark OS"], "c: the dark theme depends on the OS")
    need(backgrounds["storage refused, dark chosen"] == backgrounds["dark, dark OS"], "c: a switch that cannot store does not switch")


# --- d. the editor ------------------------------------------------------------------

GOOD = {"title": "A waiting list when a meetup is full", "context": "A full meetup refuses every further signup.",
        "criteria": [("a meetup at capacity", "a new member signs up", "they join the waiting list and see their position")],
        "perimeter": "app/backend/waitlist/*\ndocs/waitlist.md", "feature": "waiting-list", "priority": "P1"}


def draft(**change):
    return {**json.loads(json.dumps(GOOD)), **change}


# name, fields, the gate's verdict (`-` leaves the form of an empty field to the draft)
DRAFTS = [
    ("a draft the gate passes", draft(), "GO"),
    ("no context, feature or priority", draft(context="", feature="", priority=""), "GO"),
    ("two criteria", draft(criteria=[GOOD["criteria"][0], ("a waiting list with one member", "an attendee cancels", "the first member on the list becomes an attendee")]), "GO"),
    ("no criterion", draft(criteria=[]), "NO-GO"),
    ("a Then with no outcome", draft(criteria=[("a meetup at capacity", "a new member signs up", "")]), "NO-GO"),
    ("a vague outcome", draft(criteria=[("a meetup at capacity", "a new member signs up", "it works")]), "NO-GO"),
    ("a second criterion that is vague", draft(criteria=[GOOD["criteria"][0], ("x", "y", "it is handled correctly")]), "NO-GO"),
    ("no perimeter path", draft(perimeter=""), "NO-GO"),
    ("a Feature that is not a slug", draft(feature="Waiting List"), "NO-GO"),
    ("an empty Given", draft(criteria=[("", "a new member signs up", "they join the waiting list and see their position")]), "-"),
    ("an empty When", draft(criteria=[("a meetup at capacity", "", "they join the waiting list and see their position")]), "-"),
]


def fill_editor(page, fields):
    page.fill("input[name=title]", fields["title"])
    page.fill("textarea[name=context]", fields["context"])
    while page.locator(".criterion").count() < len(fields["criteria"]):
        page.click("button#add-criterion")
    for i, (given, when, then) in enumerate(fields["criteria"]):
        row = page.locator(".criterion").nth(i)
        row.locator("input[name=given]").fill(given)
        row.locator("input[name=when]").fill(when)
        row.locator("input[name=then]").fill(then)
    page.fill("textarea[name=perimeter]", fields["perimeter"])
    page.fill("input[name=feature]", fields["feature"])
    page.select_option("select[name=priority]", fields["priority"])


def typed(fields):
    """What a finished draft must show in its preview: every value typed, verbatim."""
    want = [fields["title"], fields["context"], fields["feature"], fields["priority"]]
    want += [v for row in fields["criteria"] for v in row]
    want += [line for line in fields["perimeter"].splitlines()]
    return [w for w in want if w]


def d_editor(browser, base, golden):
    ctx = browser.new_context(viewport={"width": 1440, "height": 1100})
    tab = Tab(ctx, base)
    probe_good, probe_bad = gate_line("# 0099 — x\n\n## Acceptance criteria\n\nGiven a\nWhen b\nThen the page shows c\n\n## Perimeter\n\n- `a/b`\n"), \
        gate_line("# 0099 — x\n\n## Acceptance criteria\n\nGiven a\nWhen b\nThen it works\n\n## Perimeter\n\n- `a/b`\n")
    need(probe_good == "GO: spec" and probe_bad.startswith("NO-GO: spec — "), f"gates/spec.sh does not tell a good spec from a vague one: {probe_good!r}, {probe_bad!r}")
    for name, fields, verdict in DRAFTS:
        tab.page.goto("about:blank")
        tab.load("#request")
        need(tab.page.locator("#l0-note").count() >= 1, "d: the golden's source.level is l0, but the editor has no #l0-note")
        need(tab.page.is_disabled("button#save"), "d: button#save is enabled in snapshot mode")
        need(sorted(tab.page.evaluate("[...document.querySelectorAll('select[name=priority] option')].map(o => o.value)"))
             == ["", "P0", "P1", "P2", "P3"], "d: select[name=priority] does not offer '', P0, P1, P2, P3")
        fill_editor(tab.page, fields)
        want = typed(fields)
        got_line = got_md = ""
        for _ in range(100):
            tab.page.wait_for_timeout(100)
            got_md = tab.page.text_content("#spec-preview") or ""
            got_line = tab.page.text_content("#spec-line") or ""
            if all(w in got_md for w in want) and re.match(r"(GO|NO-GO): spec", got_line) and tab.inflight == 0:
                tab.page.wait_for_timeout(400)
                if (tab.page.text_content("#spec-preview") or "") == got_md and (tab.page.text_content("#spec-line") or "") == got_line:
                    break
        need(all(w in got_md for w in want) and re.match(r"(GO|NO-GO): spec", got_line),
             f"d ({name}): the preview never showed the draft ({want}) with a gate line", f"preview: {got_md[:400]!r}", f"line: {got_line!r}")
        gate = gate_line(got_md)
        need(got_line == gate, f"d ({name}): #spec-line is {got_line!r}, gates/spec.sh says {gate!r} on #spec-preview", got_md)
        is_ = "GO" if gate == "GO: spec" else "NO-GO"
        need(verdict == "-" or is_ == verdict, f"d ({name}): the gate says {gate!r}, want {verdict}", got_md)
        tab.page.evaluate("document.querySelector('#save').click()")
        tab.page.wait_for_timeout(100)
        tab.audit(f"d ({name})", allow=("/v1/spec-check",))
    # One call per pause, not per key.
    tab.page.goto("about:blank")
    tab.load("#request")
    tab.page.wait_for_timeout(1000)
    n = len(tab.posts)
    tab.page.click("input[name=title]")
    tab.page.keyboard.type("Typed key by key", delay=25)
    tab.page.wait_for_timeout(1500)
    calls = len(tab.posts) - n
    need(1 <= calls <= 2, f"d: sixteen keystrokes 25 ms apart made {calls} spec checks, want one per pause")
    ctx.close()
    # No #l0-note above L0.
    with tempfile.TemporaryDirectory() as tmp:
        above = json.loads(json.dumps(golden))
        above["source"]["level"] = "l1"
        path = pathlib.Path(tmp) / "l1.json"
        path.write_text(json.dumps(above), encoding="utf-8")
        with Console(path) as c:
            ctx = browser.new_context()
            t = Tab(ctx, c.base)
            t.load("#request")
            t.page.wait_for_timeout(500)
            need(t.page.locator("#l0-note").count() == 0, "d: the editor says it is at L0 on a logbook whose source.level is l1")
            ctx.close()


# --- e. the board ---------------------------------------------------------------------

def e_board(browser):
    with Board() as b:
        ctx = browser.new_context(color_scheme="light", viewport={"width": 1600, "height": 900})
        tab = Tab(ctx, b.base)
        tab.page.goto(b.base + "/")
        tab.page.wait_for_selector("select#theme", timeout=TIMEOUT_MS)
        tab.page.wait_for_timeout(500)
        before = tab.page.inner_text("body")
        tab.page.wait_for_timeout(600)
        need(tab.page.inner_text("body") == before, "e: the board's text is not stable before the switch is touched")
        need(tab.page.evaluate("document.documentElement.dataset.theme ?? null") is None, "e: the board has a data-theme before anything is chosen")
        looks = {}
        for value in ("dark", "light", "system", "dark"):
            tab.page.select_option("select#theme", value)
            tab.page.wait_for_timeout(200)
            got = tab.page.evaluate("document.documentElement.dataset.theme ?? null")
            need(got == (None if value == "system" else value), f"e: the board's switch set to {value} leaves data-theme {got!r}")
            diff = text_diff(before, tab.page.inner_text("body"))
            need(diff is None, f"e: the board reads differently under {value}: {diff}")
            looks[value] = tab.page.evaluate("getComputedStyle(document.body).backgroundColor")
        need(looks["dark"] != looks["light"], f"e: the board's light and dark themes paint the same background {looks['dark']}")
        need(looks["system"] == looks["light"], "e: the board's system theme in a light OS is not the light theme")
        tab.page.select_option("select#theme", "dark")
        need(tab.page.evaluate(f"localStorage.getItem('{THEME_KEY}')") == "dark", f"e: the board keeps no '{THEME_KEY}'")
        tab.page.reload()
        tab.page.wait_for_selector("select#theme", timeout=TIMEOUT_MS)
        need(tab.page.evaluate("document.documentElement.dataset.theme ?? null") == "dark", "e: the board forgets the theme on reload")
        need(tab.page.evaluate("document.querySelector('select#theme').value") == "dark", "e: the board's switch does not show the kept theme")
        tab.audit("e, the board", allow=())
        ctx.close()
        ctx = browser.new_context(color_scheme="dark", viewport={"width": 1600, "height": 900})
        ctx.add_init_script(STORAGE_THROWS)
        tab = Tab(ctx, b.base)
        tab.page.goto(b.base + "/")
        tab.page.wait_for_selector("select#theme", timeout=TIMEOUT_MS)
        tab.page.select_option("select#theme", "light")
        need(tab.page.evaluate("document.documentElement.dataset.theme ?? null") == "light", "e: a board whose storage is refused cannot switch")
        ctx.close()


# --- f. the ADR search, over this repository's own map ----------------------------------

def f_adrs(browser):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        env = {k: v for k, v in os.environ.items() if k not in ("STATE_STORE", "DELIVERY", "MAP_FILE", "LOGBOOK_FILE")}
        targets = tmp / "targets.txt"
        targets.write_text("\n".join(sorted(set(re.findall(r"^([a-z][a-z0-9-]*):", (ROOT / "Makefile").read_text(encoding="utf-8"), re.M)))) + "\n",
                           encoding="utf-8")
        built = subprocess.run([sys.executable, "core/map.py", "build", "--repo", ".", "--rev", "HEAD", "--tickets", "tickets", "--targets", str(targets),
                                "--exclude", "docs/PLAN.md docs/plans/* .claude/*", "--out", str(tmp / "map.sqlite")],
                               cwd=ROOT, env=env, capture_output=True, text=True, check=False)
        need(built.returncode == 0, "f: core/map.py could not build this repository's map", built.stderr.strip()[-400:])
        made = subprocess.run([sys.executable, "core/logbook.py", "--out", str(tmp / "lb.json")], cwd=ROOT, capture_output=True, text=True, check=False,
                              env={**env, "MAP_FILE": str(tmp / "map.sqlite")})
        need(made.returncode == 0, "f: core/logbook.py could not write the logbook", made.stdout.strip()[-300:], made.stderr.strip()[-400:])
        book = json.loads((tmp / "lb.json").read_text(encoding="utf-8"))
        items = book.get("adrs", {}).get("items") if isinstance(book.get("adrs"), dict) else None
        need(items, f"f: the logbook has no ADR: {json.dumps(book.get('adrs'))[:200]}")
        numbers = {i["number"] for i in items}
        need({"0054", "0055"} <= numbers, f"f: the map does not hold ADR 0054 and 0055: {sorted(numbers)[:5]}")
        cited = next(i for i in items if i["number"] == "0055")["files"]
        need("core/spec.py" in cited, f"f: the map says ADR 0055 cites {cited}, not core/spec.py")
        with Console(tmp / "lb.json") as c:
            ctx = browser.new_context(viewport={"width": 1440, "height": 1000})
            tab = Tab(ctx, c.base)
            tab.load("#adrs")

            listing = "[...document.querySelectorAll('.adr[data-number]')].map((a) => a.dataset.number)"

            def results(q, what):
                """The ADR numbers listed once the list stops changing after the query is typed."""
                tab.page.fill("input#adr-q", q)
                last, same = None, 0
                for _ in range(40):
                    tab.page.wait_for_timeout(100)
                    got = tab.page.evaluate(listing)
                    same = same + 1 if got == last else 0
                    last = got
                    if same >= 2:
                        break
                tab.audit(f"f, {what}")
                return last

            first = results("0055", "the number")
            need(first and first[0] == "0055", f"f: searching 0055 lists {first[:5]} first, want 0055 first")
            need(tab.page.locator(".adr[data-number='0055'] a").count() >= 1, "f: the result for ADR 0055 links nothing (its files, tickets and ADRs are links)")
            for q in ("59", "ADR 0059", "0059"):
                got = results(q, f"the number {q}")
                need("0059" in got, f"f: searching {q!r} lists {got[:6]}, want 0059 among them")
            need("0054" in results("project map", "a word of the title"), "f: searching the title words 'project map' does not find ADR 0054")
            need("0054" in results("MAP PROJECT", "the title words, upside down and in capitals"),
                 "f: searching 'MAP PROJECT' does not find ADR 0054: every word, in one ADR, case ignored")
            # Case is ignored: a capitalised word an ADR never writes in lower case, searched in both.
            pick = next(((i["number"], w) for i in items for w in re.findall(r"\b[A-Z][a-z]{5,}\b", i["text"]) if w.lower() not in i["text"]), None)
            need(pick, "f: no ADR has a capitalised word it never writes in lower case: the case of a query proves nothing")
            for q in (pick[1].lower(), pick[1].upper()):
                need(pick[0] in results(q, f"the word {q}"), f"f: searching {q!r} does not find ADR {pick[0]}, which has {pick[1]!r}: case is ignored")
            need("0055" in results("core/spec.py", "a file it cites"), "f: searching the file core/spec.py does not find ADR 0055, which cites it")
            need(results("zzzzqqqq-nothing", "nothing") == [], "f: a query that matches nothing still lists ADRs")
            # The link: #adrs?q=<query> sets the query.
            tab.page.goto("about:blank")
            tab.load("#adrs?q=0055")
            tab.page.wait_for_timeout(600)
            need(tab.page.input_value("input#adr-q") == "0055", f"f: #adrs?q=0055 leaves the query {tab.page.input_value('input#adr-q')!r}")
            got = tab.page.evaluate(listing)
            need(got and got[0] == "0055", f"f: #adrs?q=0055 lists {got[:5]} first, want 0055")
            tab.audit("f, the link")
            ctx.close()
        # No map, no ADR: the screen says so (docs/adr/0059 §3).
        book["adrs"] = {"ok": False, "error": "no map at .crew/map.sqlite; build it with ./go map"}
        (tmp / "none.json").write_text(json.dumps(book), encoding="utf-8")
        with Console(tmp / "none.json") as c:
            ctx = browser.new_context()
            tab = Tab(ctx, c.base)
            tab.load("#adrs")
            tab.page.wait_for_timeout(400)
            need("./go map" in tab.page.inner_text("main"), "f: with no map, the ADR screen does not say to run ./go map")
            ctx.close()


# --- ADR 0063: whose turn it is ---------------------------------------------------------
# Written from docs/adr/0063 and its DOM contract, not from console/index.html.

def _load_tower():
    """core/tower.py, for its NEXT table, as ci/board.sh imports it (loaded by path: core/ stays off sys.path)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("lights_out_tower", ROOT / "core" / "tower.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


tower = _load_tower()

# The ADR's bands (§1): a state no band names goes under "other".
BAND_OF = {"requested": "spec", "questions": "spec", "spec-ready": "spec", "opened": "build", "pr-opened": "build",
           "review": "test", "ci-passed": "test", "ci-failed": "test", "needs-human": "test",
           "merged": "release", "main-green": "release", "held": "release", "rolled-back": "release"}
STAGES = ["spec", "build", "test", "release"]
# docs/adr/0149 §1: the bands a person pauses, in order, and their names.
BAND_NAMES = {"spec": "Spec", "build": "Build", "test": "Test and review", "release": "Release"}
# The ADR's numbers: a narrow column is 40 px, a card column at least 140 (§1,
# decisions); a few px of slack for rounding; the stack's "a few px" is 4.
NARROW_PX, WIDE_MIN_PX, SLACK_PX, STACK_PX = 40, 140, 0.5, 4
# §7: "Your turn" appears exactly on these over the golden.
YOUR_TURN_GOLDEN = ["0009", "0007", "0004", "0005"]
DESKTOP, PHONE = {"width": 1440, "height": 900}, {"width": 390, "height": 844}


def derive(golden, tmp):
    """Two logbooks derived from the golden, written to TMP (as d_editor derives an L1 one):
    held, where ticket 0002 is the held canary the launch record names, and holders, where
    ticket 0005 waits for ticket 0003's files."""
    held = json.loads(json.dumps(golden))
    two = next(t for t in held["tickets"] if t["id"] == "0002")
    two["release"]["version"] = held["launch"]["record"]["version"]
    two["outcome"] = {"verdict": "GO", "judge": "verify", "line": "GO: launchpad — held at 25%"}
    holders = json.loads(json.dumps(golden))
    next(t for t in holders["tickets"] if t["id"] == "0005")["wait"]["holders"] = ["0003"]
    # faces (ADR 0068 §2): a feature whose name holds an astral character (two UTF-16 code
    # units) and one with an accent, a priority on a ticket that had none, a ticket whose last
    # history entry is not its state (no time in state) and one with no attempt (no pips).
    faces = json.loads(json.dumps(golden))
    by_id = {t["id"]: t for t in faces["tickets"]}
    by_id["0005"]["feature"], by_id["0005"]["priority"] = "launch-\U0001F600", "P3"
    by_id["0004"]["feature"] = "été"
    by_id["0003"]["priority"] = "P2"
    by_id["0003"]["history"][-1]["state"] = "pr-opened"
    by_id["0007"]["attempt"] = None
    # long (§4): twenty more tickets in ci-failed, copies of 0003 under new ids.
    long = json.loads(json.dumps(golden))
    proto = next(t for t in long["tickets"] if t["id"] == "0003")
    column = next(c for c in long["kanban"] if c["state"] == "ci-failed")
    for n in range(20):
        copy = json.loads(json.dumps(proto))
        copy["id"] = f"{100 + n:04d}"
        long["tickets"].append(copy)
        column["tickets"].append(copy["id"])
    paths = {}
    for name, book in (("held", held), ("holders", holders), ("faces", faces), ("long", long)):
        paths[name] = tmp / f"{name}.json"
        paths[name].write_text(json.dumps(book), encoding="utf-8")
    return {"held": held, "holders": holders, "faces": faces, "long": long}, paths


def drawn(book):
    """The tickets the kanban draws: a closed ticket leaves the board (docs/adr/0149 §8)."""
    return [t for t in book["tickets"] if not t.get("closed")]


def drawn_states(book):
    """The columns the kanban draws: the logbook's, without `closed` (docs/adr/0149 §8)."""
    return [c["state"] for c in book["kanban"] if c["state"] != "closed"]


def paused_bands(book):
    """{band: its `pauses.bands` entry} of the paused ones; none in a logbook with no pauses."""
    bands = (book.get("pauses") or {}).get("bands") or []
    return {b["band"]: b for b in bands if b.get("paused")}


def pause_line(entry):
    """What a paused band's header says (docs/adr/0149 §8)."""
    return f"Paused by {entry['by']} via {entry['via']} since {entry['since']}: {entry['reason']}"


def expected_now(t, launch, max_attempts, who=None, paused=None):
    """What the now line of ticket T must be, by the first rule that matches (the DOM contract):
    {turn, contains, starts, href}. WHO is the page's own sentence per step, when it is known;
    PAUSED is paused_bands(), read for a ticket a pause holds (docs/adr/0149 §8)."""
    out, wait, state, ident = t.get("outcome") or {}, t.get("wait"), t["state"], t["id"]
    held = t.get("paused")
    if held:
        by = (paused or {})[held["band"]]["by"]
        return {"turn": "stopped", "contains": [f"the {BAND_NAMES[held['band']]} band is paused by {by}"], "starts": None, "href": None}
    if out.get("verdict") == "stranded" or wait:
        if (wait or {}).get("holders"):
            return {"turn": "stopped", "contains": [], "starts": None, "href": None}
        return {"turn": "you", "contains": [f"./go resume TICKET={ident}"], "starts": None, "href": None}
    questions = t.get("questions") or []
    if state == "questions" and questions and not questions[-1].get("answer"):
        who_asked = "spec gate's" if questions[-1].get("from") == "spec" else "product role's"
        return {"turn": "you", "contains": [who_asked], "starts": None, "href": f"#ticket/{ident}"}
    if state == "needs-human":
        # docs/adr/0083, amendment §4: a budget stop says the budget's line.
        said = [out["line"]] if out.get("stop") == "budget" and out.get("line") else []
        return {"turn": "you", "contains": said, "starts": None, "href": f"#ticket/{ident}"}
    if state == "held" and out.get("judge") == "human":
        return {"turn": "done", "contains": [], "starts": None, "href": None}
    record = (launch or {}).get("record") or {}
    if state == "held" and (t.get("release") or {}).get("version") == record.get("version") \
            and "promoted" not in record and "rejected" not in record:
        return {"turn": "you", "contains": ["go-for-launch"], "starts": None, "href": "#launch"}
    if state == "rolled-back":
        return {"turn": "done", "contains": [], "starts": None, "href": None}
    if state == "ci-failed":
        attempt = t.get("attempt") or 1
        return {"turn": "tower", "contains": ["dev-worker", f"attempt {attempt + 1} of {max_attempts}"], "starts": None, "href": None}
    if state in tower.NEXT and who:
        return {"turn": "tower", "contains": [], "starts": who[tower.NEXT[state]], "href": None}
    return {"turn": "tower", "contains": [], "starts": None, "href": None}


def max_attempts_of(book):
    return int(next(x["value"] for x in book["thresholds"] if x["key"] == "REWORK_MAX_ATTEMPTS"))


def turns_of(book):
    return {t["id"]: expected_now(t, book["launch"], max_attempts_of(book), paused=paused_bands(book)) for t in book["tickets"]}


def now_problems(got, exp):
    """Why a now line {turn, text, hrefs} is not EXP, or None. HREFS is checked when the caller passes it."""
    text = got["text"]
    if got["turn"] != exp["turn"]:
        return f"data-turn is {got['turn']!r}, want {exp['turn']!r}: {text[:120]!r}"
    if exp["turn"] == "you" and not text.startswith("Your turn"):
        return f"a line for a person's turn does not start with 'Your turn': {text[:120]!r}"
    if exp["turn"] != "you" and "Your turn" in text:
        return f"a line that is not a person's turn says 'Your turn': {text[:120]!r}"
    for needle in exp["contains"]:
        if needle not in text:
            return f"the line does not say {needle!r}: {text[:160]!r}"
    if exp["starts"] and not text.startswith(exp["starts"]):
        return f"the line does not start with {exp['starts']!r}: {text[:160]!r}"
    if exp["href"] and got.get("hrefs") is not None and got["hrefs"] != [exp["href"]]:
        return f"the line's action links {got['hrefs']}, want [{exp['href']!r}]"
    return None


def fit_problems(info, order):
    """What is wrong with the desktop board INFO (the geometry the page measured)."""
    bad = []
    if info["doc"]["sw"] > info["doc"]["cw"]:
        bad.append(f"the page scrolls sideways: scrollWidth {info['doc']['sw']} > clientWidth {info['doc']['cw']}")
    if info["board"] is None:
        bad.append("there is no .board")
    elif info["board"]["sw"] > info["board"]["cw"]:
        bad.append(f"the board scrolls sideways: scrollWidth {info['board']['sw']} > clientWidth {info['board']['cw']}")
    states = [c["state"] for c in info["cols"]]
    if states != order:
        bad.append(f"the columns in DOM order are {states}, the logbook's kanban order is {order}")
    if not any(c["empty"] for c in info["cols"]):
        bad.append("no column is .empty: the golden has columns with no card")
    for c in info["cols"]:
        if c["band"] is None:
            bad.append(f"the column {c['state']} sits in no .band[data-band]")
        elif c["band"] != BAND_OF.get(c["state"], "other"):
            bad.append(f"the column {c['state']} sits in band {c['band']!r}, the ADR's is {BAND_OF.get(c['state'], 'other')!r}")
        if not c["name"]:
            bad.append(f"the column {c['state']}'s band has no .band-name")
        if (c["cards"] == 0) != c["empty"]:
            bad.append(f"the column {c['state']} holds {c['cards']} cards and is {'' if c['empty'] else 'not '}.empty")
        if c["empty"] and c["collapsed"]:
            bad.append(f"the empty column {c['state']} is .collapsed: emptiness never collapses")
        if c["empty"] and c["w"] > NARROW_PX + SLACK_PX:
            bad.append(f"the empty column {c['state']} is {c['w']:.1f} px wide, at most {NARROW_PX}")
        if not c["empty"] and c["w"] < WIDE_MIN_PX - SLACK_PX:
            bad.append(f"the column {c['state']} holds cards and is {c['w']:.1f} px wide, at least {WIDE_MIN_PX}")
    return bad


def stack_problems(info):
    """What is wrong with the phone board INFO: sideways page scroll, columns side by side, a nav of several lines."""
    bad = []
    if info["doc"]["sw"] > info["doc"]["cw"]:
        bad.append(f"the page scrolls sideways: scrollWidth {info['doc']['sw']} > clientWidth {info['doc']['cw']}")
    lefts = info["lefts"]
    if not lefts or max(lefts) - min(lefts) > STACK_PX:
        bad.append(f"the columns do not stack: their left edges are {sorted(set(round(x) for x in lefts))}")
    tops = info["nav_tops"]
    if len(tops) < 5:
        bad.append(f"nav#nav holds {len(tops)} links")
    elif max(tops) - min(tops) > 2:
        bad.append(f"nav#nav is not one line: its links' tops are {sorted(set(round(x) for x in tops))}")
    return bad


def inside(rect, vw, vh):
    """Whether a rect that was measured (top, left, bottom, right, h) is inside a VW x VH viewport and has a size."""
    return bool(rect) and rect["h"] > 0 and rect["top"] >= 0 and rect["left"] >= 0 and rect["bottom"] <= vh and rect["right"] <= vw


FIT_JS = """() => {
  const board = document.querySelector('.board');
  const de = document.documentElement;
  return {doc: {sw: de.scrollWidth, cw: de.clientWidth},
    board: board ? {sw: board.scrollWidth, cw: board.clientWidth} : null,
    lefts: [...document.querySelectorAll('.col')].map((c) => c.getBoundingClientRect().left),
    nav_tops: [...document.querySelectorAll('nav#nav a')].map((a) => a.getBoundingClientRect().top),
    cols: [...document.querySelectorAll('.col[data-state]')].map((c) => {
      const band = c.closest('.band[data-band]');
      const name = band ? band.querySelector('.band-name') : null;
      return {state: c.dataset.state, band: band ? band.dataset.band : null, name: name ? name.textContent.trim() : '',
        empty: c.classList.contains('empty'), collapsed: c.classList.contains('collapsed'),
        cards: c.querySelectorAll('.card').length, w: c.getBoundingClientRect().width};
    })};
}"""
NOW_JS = """(sel) => [...document.querySelectorAll(sel)].map((n) => ({turn: n.dataset.turn || null,
  text: n.textContent.replace(/\\s+/g, ' ').trim(), hrefs: [...n.querySelectorAll('a.act[href]')].map((a) => a.getAttribute('href'))}))"""
CARDS_JS = """() => [...document.querySelectorAll('.card')].map((c) => ({id: c.dataset.id, nows: c.querySelectorAll('.now').length}))"""
TIMELINE_JS = """() => ({
  phases: [...document.querySelectorAll('tr[data-phase]')].map((r) => r.dataset.phase),
  band_rows: [...document.querySelectorAll('tr.band-row[data-band]')].map((r) => r.dataset.band),
  stages: [...document.querySelectorAll('ol#stages li')].map((l) => ({band: l.dataset.band, mark: l.dataset.mark, current: l.getAttribute('aria-current')})),
  lists: document.querySelectorAll('ol#stages').length,
  back: (document.querySelector('a#back-to-kanban') || {getAttribute: () => null}).getAttribute('href')})"""


def one_now(tab, selector, what):
    """The one now line SELECTOR finds, or a NO-GO that says how many it found."""
    found = tab.page.evaluate(NOW_JS, selector)
    need(len(found) == 1, f"{what}: {len(found)} .now lines under {selector}, want exactly one")
    return found[0]


def wait_for(tab, selector, what):
    tab.wait("s => !!document.querySelector(s)", selector, f"{what}: {selector} never appeared")


def draw_kanban(tab, what):
    tab.page.goto("about:blank")
    tab.load("#kanban")
    wait_for(tab, ".col[data-state]", what)
    wait_for(tab, ".card[data-id]", what)


# --- g. the board fits ---------------------------------------------------------------------

def g_fit(browser, bases, golden):
    order = drawn_states(golden)
    ctx = browser.new_context(viewport=DESKTOP)
    tab = Tab(ctx, bases["golden"])
    draw_kanban(tab, "g, 1440x900")
    tab.page.wait_for_timeout(300)
    info = tab.page.evaluate(FIT_JS)
    bad = fit_problems(info, order)
    need(not bad, f"g, 1440x900: {bad[0] if bad else ''}", *bad)
    # docs/adr/0149 §8: the fit is the board's with its column rules, which never widen a column.
    bare = tab.page.evaluate("() => [...document.querySelectorAll('.col[data-state]:not(.collapsed)')]"
                             ".filter((c) => !c.querySelector('.col-rules')).map((c) => c.dataset.state)")
    need(not bare and tab.page.locator(".col-rules [data-rule]").count() > 0,
         f"g, 1440x900: the fit is measured without the column rules: no .col-rules in {bare or 'any column with a rule'}")
    tab.audit("g, 1440x900")
    ctx.close()
    ctx = browser.new_context(viewport=PHONE)
    tab = Tab(ctx, bases["golden"])
    draw_kanban(tab, "g, 390x844")
    tab.page.wait_for_timeout(300)
    info = tab.page.evaluate(FIT_JS)
    bad = stack_problems(info)
    need(not bad, f"g, 390x844: {bad[0] if bad else ''}", *bad)
    tab.audit("g, 390x844")
    ctx.close()


# --- h. the now line -------------------------------------------------------------------------

def check_now_of(tab, base, name, book, ids):
    """Every card of BOOK holds one now line that is the rule's; for each of IDS the drawer's and the
    timeline's lines are one and the same text. The action's link is the card's and the drawer's: the
    timeline's head may point at its own screen another way."""
    turns = turns_of(book)
    draw_kanban(tab, f"h ({name})")
    cards = tab.page.evaluate(CARDS_JS)
    on_board = [t["id"] for t in drawn(book)]
    need(sorted(c["id"] for c in cards) == sorted(on_board),
         f"h ({name}): the cards are {sorted(c['id'] for c in cards)}, the tickets not closed are {sorted(on_board)}")
    for c in cards:
        need(c["nows"] == 1, f"h ({name}): card {c['id']} holds {c['nows']} .now lines, want exactly one")
    on_card = {}
    for ident in on_board:
        exp = turns[ident]
        got = one_now(tab, f".card[data-id='{ident}'] .now", f"h ({name}), card {ident}")
        problem = now_problems(got, exp)
        need(problem is None, f"h ({name}), card {ident}: {problem}")
        on_card[ident] = got["text"]
    for ident in ids:
        exp = turns[ident]
        tab.page.goto("about:blank")
        tab.load(f"#kanban?card={ident}")
        tab.wait("id => { const d = document.querySelector('aside#drawer'); return !!d && d.dataset.id === id; }", ident,
                 f"h ({name}): the drawer of {ident} never showed")
        got = one_now(tab, "aside#drawer .now", f"h ({name}), drawer {ident}")
        problem = now_problems(got, exp)
        need(problem is None, f"h ({name}), drawer {ident}: {problem}")
        need(got["text"] == on_card[ident], f"h ({name}), {ident}: the drawer says {got['text'][:100]!r}, the card says {on_card[ident][:100]!r}")
        tab.page.goto("about:blank")
        tab.load(f"#ticket/{ident}")
        wait_for(tab, "#ticket-now", f"h ({name}), timeline {ident}")
        got = one_now(tab, "#ticket-now .now", f"h ({name}), timeline {ident}")
        problem = now_problems({**got, "hrefs": None}, exp)
        need(problem is None, f"h ({name}), timeline {ident}: {problem}")
        need(got["text"] == on_card[ident], f"h ({name}), {ident}: the timeline says {got['text'][:100]!r}, the card says {on_card[ident][:100]!r}")
    tab.audit(f"h ({name})")
    return turns


def h_now(browser, bases, golden, books):
    ctx = browser.new_context(viewport=DESKTOP)
    tab = Tab(ctx, bases["golden"])
    turns = check_now_of(tab, bases["golden"], "golden", golden, [t["id"] for t in drawn(golden)])
    you = sorted(i for i, e in turns.items() if e["turn"] == "you")
    need(you == sorted(YOUR_TURN_GOLDEN), f"h: the golden's rules give {you} as a person's turn, the ADR names {sorted(YOUR_TURN_GOLDEN)}")
    # The launch screen of the golden: no ticket carries the record's version, and it names none.
    tab.page.goto("about:blank")
    tab.load("#launch")
    wait_for(tab, "#launch-ticket", "h, the golden's launch screen")
    need(tab.page.locator("#launch-ticket a[href^='#ticket/']").count() == 0,
         "h: the golden's launch screen links a ticket, but no ticket carries the record's version")
    ctx.close()
    # The held canary the launch record names: a person's turn, for go-for-launch, and the launch screen names it.
    ctx = browser.new_context(viewport=DESKTOP)
    tab = Tab(ctx, bases["held"])
    turns = check_now_of(tab, bases["held"], "held and pressable", books["held"], ["0002"])
    need(turns["0002"]["turn"] == "you" and turns["0002"]["href"] == "#launch", f"h: the held canary's rule gave {turns['0002']}")
    draw_kanban(tab, "h (held)")
    need(tab.page.locator(".card[data-id='0002'] .now a.act[href='#launch']").count() == 1, "h (held): card 0002 has no .now a.act[href='#launch']")
    tab.page.goto("about:blank")
    tab.load("#launch")
    wait_for(tab, "#launch-ticket", "h (held), the launch screen")
    need(tab.page.locator("#launch-ticket a[href='#ticket/0002']").count() == 1,
         "h (held): #launch-ticket does not link #ticket/0002, the ticket whose release is the record's")
    tab.audit("h (held), the launch screen")
    ctx.close()
    # A ticket that waits for holders is stopped, and nobody's turn.
    ctx = browser.new_context(viewport=DESKTOP)
    tab = Tab(ctx, bases["holders"])
    turns = check_now_of(tab, bases["holders"], "waiting for holders", books["holders"], ["0005"])
    need(turns["0005"]["turn"] == "stopped", f"h: the rule for a ticket with holders gave {turns['0005']}")
    ctx.close()


# --- i. the overview opens with what waits for a person --------------------------------------

def i_overview(browser, bases, golden, books):
    for name, key, book in (("golden", "golden", golden), ("held and pressable", "held", books["held"]),
                            ("waiting for holders", "holders", books["holders"])):
        base = bases[key]
        want = sorted(i for i, e in turns_of(book).items() if e["turn"] == "you")
        ctx = browser.new_context(viewport=DESKTOP)
        tab = Tab(ctx, base)
        tab.load("#overview")
        wait_for(tab, "#your-turn", f"i ({name})")
        first = tab.page.evaluate("() => document.querySelector('main .panel') === document.getElementById('your-turn')")
        need(first, f"i ({name}): #your-turn is not the first .panel in main")
        tab.page.wait_for_timeout(300)
        got = tab.page.evaluate("() => [...document.querySelectorAll('#your-turn li[data-id]')].map((l) => l.dataset.id)")
        need(sorted(got) == want, f"i ({name}): #your-turn lists {sorted(got)}, the tickets whose turn is a person's are {want}")
        tab.audit(f"i ({name})")
        ctx.close()


# --- ad. the delivery and spend panels (docs/adr/0082, 0083, amendments of 2026-11-13) ---------

DORA_KEYS = ["deployment_frequency", "lead_time", "change_fail_rate", "recovery_time"]
PANELS_JS = """() => {
  const txt = (el) => el ? el.textContent.replace(/\\s+/g, ' ').trim() : null;
  const all = [...document.querySelectorAll('main section, main .panel, main h2')];
  const dora = document.querySelector('main section#dora'), spend = document.querySelector('main section#spend');
  const lis = (id) => [...document.querySelectorAll('#' + id + ' > li')].map(txt);
  return {
    dora: !!dora, spend: !!spend,
    order: dora && spend ? all.indexOf(dora) < all.indexOf(spend) : null,
    after_you: dora ? all.indexOf(dora) > all.indexOf(document.getElementById('your-turn')) : null,
    dora_text: txt(dora), spend_text: txt(spend),
    window: txt(document.getElementById('dora-window')),
    measures: [...document.querySelectorAll('section#dora .dora-measure')].map((m) => ({key: m.dataset.key, measured: m.dataset.measured, text: txt(m)})),
    summary: txt(document.getElementById('spend-summary')),
    tickets: lis('spend-tickets'), roles: lis('spend-roles'), days: lis('spend-days'),
    budget: txt(document.getElementById('spend-budget')),
  };
}"""

NOW_0007_JS = """() => {
  const n = document.querySelector('#your-turn li[data-id="0007"] .now');
  return n ? n.textContent.replace(/\\s+/g, ' ').trim() : null;
}"""


def panel_expect(book):
    """What the two panels must hold over BOOK, from its own fields (the ADR's DOM contract)."""
    dora, spend = book.get("dora"), book.get("spend")
    out = {"dora": None, "spend": None}
    if isinstance(dora, dict) and dora.get("ok") is False:
        out["dora"] = {"error": dora["error"]}
    elif isinstance(dora, dict):
        out["dora"] = {"window": dora["lines"][0],
                       "measures": [{"key": k, "measured": "true" if dora["measures"][k]["measured"] else "false", "text": line}
                                    for k, line in zip(DORA_KEYS, dora["lines"][1:])]}
    else:
        out["dora"] = {"old": True}
    if isinstance(spend, dict) and spend.get("ok") is False:
        out["spend"] = {"error": spend["error"]}
    elif isinstance(spend, dict):
        kind = lambda word: [line for line in spend["lines"] if line.startswith(word + " ")]  # noqa: E731
        out["spend"] = {"summary": spend["summary"], "tickets": kind("ticket"), "roles": kind("role"), "days": kind("day"),
                        "budget": spend["lines"][-1]}
    else:
        out["spend"] = {"old": True}
    return out


def panel_problems(info, exp):
    """Why the panels INFO are not EXP, or None."""
    if not info["dora"] or not info["spend"]:
        return f"section#dora {info['dora']}, section#spend {info['spend']}: both must be on #overview"
    if not info["order"]:
        return "section#dora is not before section#spend"
    if not info["after_you"]:
        return "section#dora is not after #your-turn"
    d, s = exp["dora"], exp["spend"]
    if "error" in d:
        if d["error"] not in (info["dora_text"] or "") or info["measures"] or info["window"]:
            return f"dora unread: section#dora says {info['dora_text']!r} with {len(info['measures'])} measure(s), want the error {d['error']!r} and none"
    elif "old" in d:
        if "1.5" not in (info["dora_text"] or "") or info["measures"]:
            return f"a logbook before 1.5: section#dora says {info['dora_text']!r}, want the sentence naming 1.5 and no measure"
    else:
        if info["window"] != d["window"]:
            return f"#dora-window is {info['window']!r}, the logbook's line is {d['window']!r}"
        if info["measures"] != d["measures"]:
            return f"the measures are {info['measures']}, the logbook gives {d['measures']}"
    if "error" in s:
        if s["error"] not in (info["spend_text"] or "") or info["tickets"] or info["summary"]:
            return f"spend unread: section#spend says {info['spend_text']!r}, want the error {s['error']!r} and no line"
    elif "old" in s:
        if "1.5" not in (info["spend_text"] or "") or info["tickets"] or info["summary"]:
            return f"a logbook before 1.5: section#spend says {info['spend_text']!r}, want the sentence naming 1.5 and no line"
    else:
        for key in ("summary", "tickets", "roles", "days", "budget"):
            if info[key] != s[key]:
                return f"spend's {key} is {info[key]!r}, the logbook's words are {s[key]!r}"
    return None


def panel_books(golden):
    """Logbooks derived from the golden for ad: one measure not measured, both unread, and 0007 stopped
    by the budget."""
    unmeasured = json.loads(json.dumps(golden))
    why = "no failed release in the window carries its last stage's started_at (docs/adr/0080 adds it)"
    unmeasured["dora"]["measures"]["recovery_time"] = {"measured": False, "why": why}
    unmeasured["dora"]["lines"][4] = f"recovery time: not measured — {why}"
    unread_ = json.loads(json.dumps(golden))
    unread_["dora"] = {"ok": False, "error": "WINDOW_DAYS='x' is not a whole number of days, 1 or more"}
    unread_["spend"] = {"ok": False, "error": "adapters/stub-state/get.sh tickets 0003 exited 3: broken"}
    budget = json.loads(json.dumps(golden))
    line = "spend budget: this ticket spent $4.20, at or over SPEND_BUDGET_TICKET_USD=$4.00; the next attempt is not launched"
    seven = next(t for t in budget["tickets"] if t["id"] == "0007")
    seven["outcome"] = dict(seven["outcome"], stop="budget", line=line)
    return {"unmeasured": unmeasured, "unread": unread_, "budget": budget}, line


def self_checks_panels(golden):
    need(isinstance(golden.get("dora"), dict) and isinstance(golden.get("spend"), dict), "ad: the golden has no dora or no spend")
    exp = panel_expect(golden)
    good = {"dora": True, "spend": True, "order": True, "after_you": True, "dora_text": "", "spend_text": "",
            "window": exp["dora"]["window"], "measures": exp["dora"]["measures"], **{k: exp["spend"][k] for k in exp["spend"]}}
    need(panel_problems(good, exp) is None, f"ad self-check: a right panel is refused: {panel_problems(good, exp)}")
    for name, change in (("the order", {"order": False}), ("a measure's key", {"measures": [dict(m, key="x") for m in good["measures"]]}),
                         ("measured", {"measures": [dict(m, measured="true") for m in good["measures"][:3]] + [dict(good["measures"][3], measured="false")]}),
                         ("a line", {"tickets": good["tickets"][1:]}), ("the budget", {"budget": "budget: none"}),
                         ("the summary", {"summary": "9 tickets"}), ("the window", {"window": "window: 7 days"}),
                         ("no spend", {"spend": False})):
        need(panel_problems(dict(good, **change), exp) is not None, f"ad self-check: a panel with {name} wrong is accepted")
    books, _ = panel_books(golden)
    bad = dict(good, dora_text="", spend_text="")
    need(panel_problems(bad, panel_expect(books["unread"])) is not None, "ad self-check: unread panels showing rows are accepted")
    old = dict(good, measures=[], window=None, tickets=[], summary=None, dora_text="no measures", spend_text="no spend")
    need(panel_problems(old, panel_expect({})) is not None, "ad self-check: a 1.4 sentence that names no 1.5 is accepted")


def ad_panels(browser, golden, tmp):
    books, line = panel_books(golden)
    paths = {"golden": GOLDEN, "old": GOLDEN_14}
    for name, book in books.items():
        paths[name] = tmp / f"ad-{name}.json"
        paths[name].write_text(json.dumps(book), encoding="utf-8")
    old = json.loads(GOLDEN_14.read_text(encoding="utf-8"))
    for name, book in (("golden", golden), ("unmeasured", books["unmeasured"]), ("unread", books["unread"]), ("old", old),
                       ("budget", books["budget"])):
        with Console(paths[name]) as c:
            for size in (DESKTOP, PHONE):
                ctx = browser.new_context(viewport=size)
                tab = Tab(ctx, c.base)
                tab.load("#overview")
                wait_for(tab, "section#spend", f"ad ({name})")
                tab.page.wait_for_timeout(300)
                info = tab.page.evaluate(PANELS_JS)
                bad = panel_problems(info, panel_expect(book))
                need(bad is None, f"ad ({name}, {size['width']} px): {bad}")
                if name == "unmeasured":
                    need(info["measures"][3]["measured"] == "false", "ad (unmeasured): recovery_time is not data-measured=false")
                if name == "budget":
                    said = tab.page.evaluate(NOW_0007_JS)
                    need((said or "").startswith(f"Your turn: {line}; a person decides"),
                         f"ad (budget): 0007's now line in #your-turn is {said!r}, want it to say the budget's line")
                if size is PHONE:
                    wide = tab.page.evaluate("() => document.documentElement.scrollWidth > document.documentElement.clientWidth + 1")
                    need(not wide, f"ad ({name}): the Overview scrolls sideways at 390 px")
                tab.audit(f"ad ({name})")
                ctx.close()


# --- j. the timeline ----------------------------------------------------------------------------

def j_timeline(browser, bases, golden):
    ctx = browser.new_context(viewport=DESKTOP)
    tab = Tab(ctx, bases["golden"])
    turns = turns_of(golden)
    for t in golden["tickets"]:
        ident = t["id"]
        tab.page.goto("about:blank")
        tab.load(f"#ticket/{ident}")
        wait_for(tab, "tr[data-phase]", f"j, {ident}")
        info = tab.page.evaluate(TIMELINE_JS)
        want = [row["phase"] for row in t["timeline"]]
        need(info["phases"] == want, f"j, {ident}: the rows' phases are {info['phases']}, the logbook's timeline is {want}")
        need(info["band_rows"] and all(b in STAGES + ["other"] for b in info["band_rows"]),
             f"j, {ident}: the heading rows tr.band-row[data-band] are {info['band_rows']}")
        stages = info["stages"]
        need(info["lists"] == 1 and [s["band"] for s in stages] == STAGES,
             f"j, {ident}: ol#stages has the bands {[s['band'] for s in stages]} in {info['lists']} list(s), want {STAGES}")
        marks = [s["mark"] for s in stages]
        need(all(m in ("done", "now", "stopped", "ahead", "skipped") for m in marks), f"j, {ident}: the stage marks are {marks}")
        current = [s["band"] for s in stages if s["current"] == "step"]
        active = [s["band"] for s in stages if s["mark"] in ("now", "stopped")]
        need(current == active and len(active) <= 1,
             f"j, {ident}: aria-current='step' is on {current}, the stages marked now or stopped are {active}: exactly the one, or neither")
        # A state no band names sits under Other (ADR 0063 §1): the strip has no
        # band to mark for it, so only a ticket in one of the four bands must have one.
        if turns[ident]["turn"] != "done" and t["state"] in BAND_OF:
            need(len(active) == 1, f"j, {ident}: the turn is {turns[ident]['turn']} and no stage is marked now or stopped: {marks}")
        # A closed ticket's strip is not specified (docs/adr/0149 §8), nor is where its
        # back link leads: it has no card to open.
        if t["state"] not in BAND_OF and not t.get("closed"):
            need(not active, f"j, {ident}: its state {t['state']} is in no band, but the strip marks {active}")
        opened_directly = bool(t["history"]) and t["history"][0]["step"] == "open"
        need((stages[0]["mark"] == "skipped") == opened_directly,
             f"j, {ident}: {'opened directly' if opened_directly else 'requested'}, and spec is marked {stages[0]['mark']!r}")
        if ident == "0001":
            need(stages[3]["mark"] == "stopped", f"j, 0001: rolled back, and release is marked {stages[3]['mark']!r}, want 'stopped'")
        if t.get("closed"):
            tab.audit(f"j, {ident}")
            continue
        need(info["back"] == f"#kanban?card={ident}", f"j, {ident}: a#back-to-kanban links {info['back']!r}, want '#kanban?card={ident}'")
        tab.page.click("a#back-to-kanban")
        tab.wait("id => { const d = document.querySelector('aside#drawer'); return !!d && d.dataset.id === id; }", ident,
                 f"j, {ident}: the back link did not open the drawer of {ident}")
        keys, view = read_hash(tab.page.evaluate("location.hash"))
        need(view is not None and view.get("card") == ident, f"j, {ident}: after the back link the hash is {tab.page.evaluate('location.hash')!r}")
        tab.audit(f"j, {ident}")
    ctx.close()


# --- k. the editor keeps its verdict in view and files once ------------------------------------

RECTS_JS = """() => {
  const r = (s) => { const e = document.querySelector(s); if (!e) return null;
    const b = e.getBoundingClientRect(); return {top: b.top, left: b.left, bottom: b.bottom, right: b.right, h: b.height}; };
  return {vw: document.documentElement.clientWidth, vh: innerHeight, line: r('#spec-line'), save: r('button#save'), bar: r('#savebar')};
}"""
SPEC_LINE_JS = "() => /^(GO|NO-GO): spec/.test((document.querySelector('#spec-line') || {textContent: ''}).textContent)"


def k_editor(browser, bases):
    for name, size in (("1440x900", DESKTOP), ("390x844", PHONE)):
        ctx = browser.new_context(viewport=size)
        tab = Tab(ctx, bases["golden"])
        tab.load("#request")
        wait_for(tab, "#spec-line", f"k ({name})")
        fill_editor(tab.page, draft())
        tab.wait(SPEC_LINE_JS, None, f"k ({name}): #spec-line never showed the gate's line")
        tab.page.evaluate("window.scrollTo(0, 0)")
        tab.page.locator(".criterion").first.locator("input[name=then]").focus()
        tab.page.wait_for_timeout(300)
        rects = tab.page.evaluate(RECTS_JS)
        for what in ("line", "save"):
            need(inside(rects[what], rects["vw"], rects["vh"]),
                 f"k ({name}): {'#spec-line' if what == 'line' else 'button#save'} is at {rects[what]} with the focus in a criterion's Then, "
                 f"outside the {rects['vw']}x{rects['vh']} viewport")
        for part in ("#spec-chip", "#spec-line", "button#save"):
            need(tab.page.locator(f"#savebar {part}").count() == 1, f"k ({name}): #savebar does not hold {part}")
        tab.audit(f"k ({name})", allow=("/v1/spec-check",))
        ctx.close()
    # A save. The server side (what /v1/request writes, who it refuses) is ci/logbook.sh's runtime
    # check; this proves the page: a 200 {ticket, line: "GO: request", exit: 0} is intercepted here
    # with page.route, and the page must clear the draft, disable Request and link the new ticket.
    ctx = browser.new_context(viewport=DESKTOP)
    tab = Tab(ctx, bases["golden"])
    sent = []

    def answer(route):
        sent.append(route.request.post_data or "")
        route.fulfill(status=200, content_type="application/json", body=json.dumps({"ticket": "0099", "line": "GO: request", "exit": 0}))

    tab.page.route("**/v1/request", answer)
    tab.load("#request")
    fill_editor(tab.page, draft())
    tab.wait(SPEC_LINE_JS, None, "k, the save: #spec-line never showed the gate's line")
    need(tab.page.locator("#saved a#new-ticket").count() == 0, "k, the save: #saved links a new ticket before anything was saved")
    need(tab.page.input_value("input[name=title]") == GOOD["title"], "k, the save: the title is not in the form before the save")
    need(tab.page.is_disabled("button#save"), "k, the save: button#save is enabled in snapshot mode")
    tab.page.evaluate("() => { const b = document.querySelector('button#save'); b.disabled = false; b.click(); }")
    tab.wait("() => !!document.querySelector('#saved a#new-ticket')", None, "k, the save: #saved never linked the new ticket")
    need(tab.page.get_attribute("#saved a#new-ticket", "href") == "#ticket/0099",
         f"k, the save: a#new-ticket links {tab.page.get_attribute('#saved a#new-ticket', 'href')!r}, want '#ticket/0099'")
    need(len(sent) == 1 and GOOD["title"] in sent[0], f"k, the save: the page sent {len(sent)} request(s) to /v1/request, the first {sent[0][:120] if sent else ''!r}")
    need(tab.page.input_value("input[name=title]") == "", f"k, the save: the title is {tab.page.input_value('input[name=title]')!r} after a GO, want it cleared")
    need(tab.page.is_disabled("button#save"), "k, the save: button#save is enabled after a GO, want it disabled until the next edit")
    tab.audit("k, the save", allow=("/v1/spec-check", "/v1/request"))
    ctx.close()


# --- ADR 0068: the kanban that is looked at ------------------------------------------------
# Written from docs/adr/0068, its acceptance criteria in docs/PLAN.md and the DOM contract
# the task names, not from console/index.html.

ACTORS = ("product", "architect", "spec", "dev", "gates", "reviewer", "tower", "canary")
# §2: the actor of each step of core/tower.py's PRECONDITION.
ACTOR_OF_STEP = {"interview": "product", "intake-answer": "product", "perimeter": "architect", "clarify": "product", "answer": "product", "spec": "spec", "assign": "dev", "rework": "dev",
                 "ci": "gates", "review": "reviewer", "merge": "tower", "mainline": "tower", "release": "canary"}
MOVED_ID, MOVED_FROM, MOVED_TO = "0005", "opened", "pr-opened"
# Live, the age counts to the console's read_at: days after the golden's newest entry, so that it
# differs from the snapshot's reference.
READ_AT = "2026-11-12T08:10:07Z"
# Provenance, external: WCAG 2.1 SC 1.4.3 and 1.4.11 (ADR 0068 §6).
MIN_TEXT, MIN_LARGE, MIN_FOCUS = 4.5, 3.0, 3.0


def norm(text):
    return " ".join(str(text).split())


def actor_of(t, exp):
    """The badge of ticket T whose now line is EXP (§2): the table's actor of the step the tower
    requests when it is the tower's turn, else the turn itself; None for a state with no step."""
    if exp["turn"] != "tower":
        return exp["turn"]
    questions = t.get("questions") or []
    if t["state"] == "questions" and questions and questions[-1].get("answer"):
        step = "answer"
    else:
        step = tower.NEXT.get(t["state"])
    return ACTOR_OF_STEP[step] if step else None


def hue_of(name):
    """The sum of the UTF-16 code units of NAME, modulo 6 (§2)."""
    raw = name.encode("utf-16-le")
    return sum(int.from_bytes(raw[i:i + 2], "little") for i in range(0, len(raw), 2)) % 6


def parse_at(text):
    return datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))


def age_text(seconds):
    """Floor minutes below 60, else floor hours below 24, else floor days (§2)."""
    seconds = max(0, int(seconds))
    if seconds // 60 < 60:
        return f"{seconds // 60}m"
    if seconds // 3600 < 24:
        return f"{seconds // 3600}h"
    return f"{seconds // 86400}d"


def snapshot_ref(book):
    """The newest history `at` of every ticket: the snapshot's "now" (§2)."""
    return max(h["at"] for t in book["tickets"] for h in t["history"])


def expected_age(t, ref):
    """(datetime, text) of ticket T measured to REF, or None when the last history entry is not its state."""
    history = t.get("history") or []
    if not history or history[-1].get("state") != t["state"]:
        return None
    i = len(history)
    while i > 0 and history[i - 1].get("state") == t["state"]:
        i -= 1
    at = history[i]["at"]
    return at, age_text((parse_at(ref) - parse_at(at)).total_seconds())


def expected_pips(t, book):
    """(max, filled) from the thresholds' REWORK_MAX_ATTEMPTS and the ticket's attempt, or None."""
    try:
        top = int(next(x["value"] for x in book["thresholds"] if x["key"] == "REWORK_MAX_ATTEMPTS"))
        filled = t.get("attempt")
        if filled is None or isinstance(filled, bool):
            return None
        filled = int(filled)
    except (StopIteration, KeyError, TypeError, ValueError):
        return None
    return (top, filled) if top > 0 and filled >= 0 else None


def face_problems(face, t, exp, book, ref):
    """Why the card FACE (what the page drew) is not what ADR 0068 §2 says for ticket T, or []."""
    bad = []
    kinds = sorted(l["kind"] for l in face["labels"])
    want_kinds = sorted(k for k, v in (("priority", t.get("priority")), ("feature", t.get("feature"))) if v)
    if kinds != want_kinds:
        bad.append(f"the labels are {kinds}, the ticket has {want_kinds}")
    for label in face["labels"]:
        if label["kind"] == "priority" and label["text"] != t.get("priority"):
            bad.append(f"the priority label says {label['text']!r}, the ticket's is {t.get('priority')!r}")
        if label["kind"] == "feature":
            if label["text"] != t.get("feature"):
                bad.append(f"the feature label says {label['text']!r}, the ticket's is {t.get('feature')!r}")
            elif label["hue"] != str(hue_of(t["feature"])):
                bad.append(f"the feature {t['feature']!r} has data-hue {label['hue']!r}, the sum of its UTF-16 units mod 6 is {hue_of(t['feature'])}")
    if face["title"] is None or norm(t.get("title") or "") not in face["title"]:
        bad.append(f"the .title is {face['title']!r}, the ticket's name is {t.get('title')!r}")
    if face["nows"] != 1:
        bad.append(f"{face['nows']} .now lines, want one")
    want_actor = actor_of(t, exp)
    if face["who"] != ([want_actor] if want_actor else []):
        bad.append(f"the .who badges are {face['who']}, want {[want_actor] if want_actor else 'none'} (turn {exp['turn']}, state {t['state']})")
    age = expected_age(t, ref)
    if face["age"] != ([{"datetime": age[0], "text": age[1]}] if age else []):
        bad.append(f"the time.age is {face['age']}, want {[{'datetime': age[0], 'text': age[1]}] if age else 'none'}")
    pips = expected_pips(t, book)
    want_pips = [{"max": str(pips[0]), "filled": str(pips[1]), "pip": pips[0], "on": pips[1]}] if pips else []
    if face["pips"] != want_pips:
        bad.append(f"the .pips are {face['pips']}, want {want_pips or 'none'}")
    return bad


def mark_problems(face, t, q):
    """Why the <mark>s in the title of a card shown under the search Q are wrong: each is the match,
    case ignored, as many as the title holds; none for a card the perimeter or the id alone matched."""
    title, low = norm(t.get("title") or ""), q.lower()
    n = title.lower().count(low)
    if len(face["marks"]) != n:
        return f"the title {title!r} holds {n} match(es) of {q!r}, the page marks {len(face['marks'])}"
    if any(m.lower() != low for m in face["marks"]):
        return f"a <mark> says {face['marks']}, want only {q!r}, whatever the case"
    return None


FACE_JS = """() => [...document.querySelectorAll('.card[data-id]')].map((c) => {
  const title = c.querySelector('.title');
  return {id: c.dataset.id,
    labels: [...c.querySelectorAll('.label')].map((l) => ({kind: l.dataset.kind || null, hue: l.dataset.hue === undefined ? null : l.dataset.hue, text: l.textContent.trim()})),
    title: title ? title.textContent.replace(/\\s+/g, ' ').trim() : null,
    marks: title ? [...title.querySelectorAll('mark')].map((m) => m.textContent) : [],
    nows: c.querySelectorAll('.now').length,
    who: [...c.querySelectorAll('.who')].map((w) => (w.dataset.actor === undefined ? null : w.dataset.actor)),
    age: [...c.querySelectorAll('time.age')].map((a) => ({datetime: a.getAttribute('datetime'), text: a.textContent.trim()})),
    pips: [...c.querySelectorAll('.pips')].map((p) => ({max: p.dataset.max === undefined ? null : p.dataset.max,
      filled: p.dataset.filled === undefined ? null : p.dataset.filled,
      pip: p.querySelectorAll('.pip').length, on: p.querySelectorAll('.pip.on').length}))};
})"""


def check_faces(tab, book, what, ref=None):
    """Every card of BOOK has the face the ADR gives it, the age measured to REF (the snapshot's by default)."""
    turns, ref = turns_of(book), ref or snapshot_ref(book)
    faces = {f["id"]: f for f in tab.page.evaluate(FACE_JS)}
    need(sorted(faces) == sorted(t["id"] for t in drawn(book)), f"{what}: the cards are {sorted(faces)}")
    for t in drawn(book):
        bad = face_problems(faces[t["id"]], t, turns[t["id"]], book, ref)
        need(not bad, f"{what}, card {t['id']}: {bad[0] if bad else ''}", *bad)
    return faces


def l_face(browser, bases, golden, books):
    for scheme in ("light", "dark"):
        ctx = browser.new_context(color_scheme=scheme, viewport=DESKTOP)
        tab = Tab(ctx, bases["golden"])
        draw_kanban(tab, f"l ({scheme})")
        tab.page.wait_for_timeout(300)
        check_faces(tab, golden, f"l, the golden, {scheme}")
        tab.audit(f"l, the golden, {scheme}")
        ctx.close()
    # A logbook with an astral feature, an accent, a priority and no time in state or pips on some tickets.
    ctx = browser.new_context(viewport=DESKTOP)
    tab = Tab(ctx, bases["faces"])
    draw_kanban(tab, "l, faces")
    tab.page.wait_for_timeout(300)
    faces = check_faces(tab, books["faces"], "l, the derived logbook")
    need(faces["0003"]["age"] == [], "l: card 0003's last history entry is not its state, but it shows a time in state")
    need(faces["0007"]["pips"] == [], "l: card 0007 has no attempt, but it shows pips")
    tab.audit("l, the derived logbook")
    ctx.close()
    # The search wraps the match in <mark> inside the title, case ignored; a card the perimeter alone matched has none.
    ctx = browser.new_context(viewport=DESKTOP)
    tab = Tab(ctx, bases["golden"])
    draw_kanban(tab, "l, search")
    k = Kanban(tab, golden)
    marked = plain = False
    for q in ("waitlist", "WAITLIST", "app/backend/geocoder/cache.py", "readme", "0009"):
        tab.page.fill("input#kanban-q", q)
        want = {t["id"] for t in drawn(golden) if matches(t, q)}
        for _ in range(60):
            if set(shown(k.board())) == want:
                break
            tab.page.wait_for_timeout(50)
        need(set(shown(k.board())) == want, f"l, search {q!r}: the cards shown are {sorted(shown(k.board()))}, want {sorted(want)}")
        tab.page.wait_for_timeout(150)
        for f in tab.page.evaluate(FACE_JS):
            t = next(t for t in golden["tickets"] if t["id"] == f["id"])
            if f["id"] not in want:
                continue
            problem = mark_problems(f, t, q)
            need(problem is None, f"l, search {q!r}, card {f['id']}: {problem}")
            marked, plain = marked or bool(f["marks"]), plain or not f["marks"]
    need(marked and plain, "l: the searches never gave both a marked title and a card shown with no mark")
    tab.audit("l, search")
    ctx.close()


# --- m. the back of a card ----------------------------------------------------------------------

OPEN_JS = "() => { const d = document.querySelector('dialog#card-back'); return !!d && d.open; }"
CLOSED_JS = "() => { const d = document.querySelector('dialog#card-back'); return (!d || !d.open) && !document.querySelector('aside#drawer'); }"
BACK_JS = """(id) => {
  const d = document.querySelector('dialog#card-back');
  const txt = (n) => (n ? n.textContent.replace(/\\s+/g, ' ').trim() : null);
  const r = d ? d.getBoundingClientRect() : null;
  const board = document.querySelector('.board');
  const a = document.activeElement;
  return {exists: !!d, open: !!d && d.open, modal: !!d && d.matches(':modal'),
    drawers: document.querySelectorAll('aside#drawer').length,
    drawer: d && d.querySelector('aside#drawer') ? d.querySelector('aside#drawer').dataset.id : null,
    inside: !!d && d.contains(a),
    nows: d ? [...d.querySelectorAll('.nowbox .now')].map(txt) : [],
    acts: d ? [...d.querySelectorAll('.nowbox a.act')].map((x) => ({href: x.getAttribute('href'), primary: x.classList.contains('primary')})) : [],
    stage_lists: d ? d.querySelectorAll('ol.stages').length : 0,
    stages: d ? [...d.querySelectorAll('ol.stages li[data-band][data-mark]')].map((l) => ({band: l.dataset.band, mark: l.dataset.mark})) : [],
    phases: d ? [...d.querySelectorAll('ol.compact li[data-phase]')].map((l) => l.dataset.phase) : [],
    questions: d ? [...d.querySelectorAll('.question')].map(txt) : [],
    link: d ? d.querySelectorAll("a[href='#ticket/" + id + "']").length : 0,
    rect: r ? {w: r.width, h: r.height} : null, hash: location.hash, history: history.length,
    active: a ? {card: a.closest('.card[data-id]') ? a.closest('.card[data-id]').dataset.id : null, inBoard: !!(board && board.contains(a))} : null};
}"""
# The first card other than ID whose centre is on screen, and what is on top of that point.
INERT_JS = """(id) => {
  for (const c of document.querySelectorAll('.card[data-id]')) {
    if (c.dataset.id === id) continue;
    const b = c.getBoundingClientRect();
    const x = b.left + b.width / 2, y = b.top + b.height / 2;
    if (x < 0 || y < 0 || x >= innerWidth || y >= innerHeight) continue;
    const top = document.elementFromPoint(x, y);
    const hit = top && top.closest('.card[data-id]');
    return {found: true, other: c.dataset.id, card: hit ? hit.dataset.id : null};
  }
  return {found: false};
}"""


def back_problems(info, ident, now_text, stages, phases, exp, question):
    """Why the open back INFO of ticket IDENT is not ADR 0068 §3's: its card's now line NOW_TEXT, the
    timeline's STAGES and PHASES, EXP the rule's now line, QUESTION the open question's text or None."""
    bad = []
    if not info["exists"] or not info["open"]:
        return ["dialog#card-back is not open"]
    if not info["modal"]:
        bad.append("the dialog is open but not modal (it was not opened with showModal())")
    if info["drawers"] != 1 or info["drawer"] != ident:
        bad.append(f"{info['drawers']} aside#drawer in the page, the one in the dialog is for {info['drawer']!r}, want exactly one for {ident}")
    if not info["inside"]:
        bad.append("the focus is not inside the dialog")
    if len(info["nows"]) != 1 or info["nows"][0] != now_text:
        bad.append(f"the back's .nowbox .now is {info['nows']}, the card's is {now_text!r}")
    if info["stage_lists"] != 1 or info["stages"] != stages:
        bad.append(f"the back's strip is {info['stages']}, the timeline's ol#stages is {stages}")
    if info["phases"] != phases:
        bad.append(f"the compact rows are {info['phases']}, the logbook's timeline order is {phases}")
    if exp["href"]:
        if len(info["acts"]) != 1 or not info["acts"][0]["primary"] or info["acts"][0]["href"] != exp["href"]:
            bad.append(f"the nowbox's actions are {info['acts']}, want exactly one a.act.primary to {exp['href']!r}")
    elif len(info["acts"]) > 1:
        bad.append(f"the nowbox has {len(info['acts'])} actions, want at most one")
    if question and not any(question in q for q in info["questions"]):
        bad.append(f"no .question holds {question!r}: {info['questions']}")
    if info["link"] < 1:
        bad.append(f"no a[href='#ticket/{ident}'] in the back")
    return bad


def closed_problems(info, ident):
    """Why the board after the back of IDENT was closed is wrong: still open, a drawer left, a card= in
    the hash, the focus not on the card."""
    bad = []
    if info["open"]:
        bad.append("the dialog is still open")
    if info["drawers"]:
        bad.append("an aside#drawer is still in the DOM")
    if "card=" in info["hash"]:
        bad.append(f"the hash {info['hash']!r} still has card=")
    if not info["active"] or info["active"]["card"] != ident:
        bad.append(f"the focus is on {info['active']}, want the card {ident}")
    return bad


def open_back(tab, ident, how="click"):
    page = tab.page
    if how == "click":
        page.locator(f".card[data-id='{ident}'] .title").first.click()
    else:
        page.focus(f".card[data-id='{ident}']")
        page.keyboard.press("Enter")
    tab.wait(OPEN_JS, None, f"m, {ident}: dialog#card-back never opened ({how})")
    page.wait_for_timeout(500)  # the back scales in; a box is measured once it has
    return page.evaluate(BACK_JS, ident)


def close_back(tab, ident, how):
    if how == "Escape":
        tab.page.keyboard.press("Escape")
    else:
        tab.page.mouse.click(5, 5)  # outside the box: the back is at most 720 px wide at 1440
    tab.wait(CLOSED_JS, None, f"m, {ident}: the back never closed ({how})")
    tab.page.wait_for_timeout(150)
    info = tab.page.evaluate(BACK_JS, ident)
    bad = closed_problems(info, ident)
    need(not bad, f"m, {ident}, closed by {how}: {bad[0] if bad else ''}", *bad)
    return info


def m_back(browser, bases, golden):
    ctx = browser.new_context(viewport=DESKTOP)
    tab, tl = Tab(ctx, bases["golden"]), Tab(ctx, bases["golden"])
    turns = turns_of(golden)
    stages_of = {}
    for t in drawn(golden):
        tl.page.goto("about:blank")
        tl.load(f"#ticket/{t['id']}")
        wait_for(tl, "ol#stages li", f"m, the timeline of {t['id']}")
        stages_of[t["id"]] = [{"band": s["band"], "mark": s["mark"]} for s in tl.page.evaluate(TIMELINE_JS)["stages"]]
    draw_kanban(tab, "m")
    tab.page.wait_for_timeout(300)
    closed = tab.page.evaluate(BACK_JS, "0009")
    need(not closed["open"] and closed["drawers"] == 0, f"m: with no card opened, the dialog is open={closed['open']} and {closed['drawers']} aside#drawer are in the DOM")
    sensitive = tab.page.evaluate(INERT_JS, "0009")
    need(sensitive["found"] and sensitive["card"] == sensitive["other"],
         f"m: with the back closed, the point on card {sensitive.get('other')} does not hit a card: the inert probe proves nothing: {sensitive}")
    for t in drawn(golden):
        ident, exp = t["id"], turns[t["id"]]
        now_text = one_now(tab, f".card[data-id='{ident}'] .now", f"m, card {ident}")["text"]
        phases = [row["phase"] for row in t["timeline"]]
        qs = t.get("questions") or []
        question = qs[-1]["question"] if t["state"] == "questions" and qs and not qs[-1].get("answer") else None
        info = open_back(tab, ident)
        bad = back_problems(info, ident, now_text, stages_of[ident], phases, exp, question)
        need(not bad, f"m, the back of {ident}: {bad[0] if bad else ''}", *bad)
        need(info["hash"] == View(card=ident).hash(), f"m, the back of {ident}: the hash is {info['hash']!r}, want {View(card=ident).hash()!r}")
        w = info["rect"]["w"]
        need(w <= 720 + 1, f"m, the back of {ident} is {w:.0f} px wide at 1440, at most 720")
        inert = tab.page.evaluate(INERT_JS, ident)
        need(inert["found"] and inert["card"] is None, f"m, the back of {ident}: a point on card {inert.get('other')} still hits a card ({inert}): the board is not inert")
        close_back(tab, ident, "Escape")
        tab.audit(f"m, {ident}")
    # Enter on the focused card opens it; a click on the backdrop closes it.
    nine = next(t for t in golden["tickets"] if t["id"] == "0009")
    now_nine = one_now(tab, ".card[data-id='0009'] .now", "m, card 0009")["text"]
    info = open_back(tab, "0009", "Enter")
    bad = back_problems(info, "0009", now_nine, stages_of["0009"], [r["phase"] for r in nine["timeline"]], turns["0009"], nine["questions"][-1]["question"])
    need(not bad, f"m, Enter on 0009: {bad[0] if bad else ''}", *bad)
    close_back(tab, "0009", "backdrop")
    # The focus stays in the back: Tab never reaches the board.
    open_back(tab, "0009")
    for n in range(12):
        tab.page.keyboard.press("Tab")
        now = tab.page.evaluate(BACK_JS, "0009")
        need(now["active"] and not now["active"]["inBoard"], f"m: Tab number {n + 1} moved the focus into the board behind the back: {now['active']}")
    tab.page.keyboard.press("Escape")
    tab.wait(CLOSED_JS, None, "m: the back never closed after Tab")
    tab.audit("m, the back at 1440")
    ctx.close()
    # The phone: the back is the screen.
    ctx = browser.new_context(viewport=PHONE)
    tab = Tab(ctx, bases["golden"])
    draw_kanban(tab, "m, 390x844")
    info = open_back(tab, "0009")
    r = info["rect"]
    need(r["w"] >= PHONE["width"] - 1 and r["h"] >= PHONE["height"] - 1,
         f"m: at 390x844 the back is {r['w']:.0f}x{r['h']:.0f}, want the whole viewport {PHONE['width']}x{PHONE['height']}")
    tab.audit("m, 390x844")
    ctx.close()


# --- n. Your turn only ---------------------------------------------------------------------------

def n_only_mine(browser, bases, golden):
    ctx = browser.new_context(viewport=DESKTOP)
    tab = Tab(ctx, bases["golden"])
    k = Kanban(tab, golden)
    tab.load("#kanban")
    wait_for(tab, ".card[data-id]", "n")
    need(k.board()["only_mine"] == "false", f"n: button#only-mine has aria-pressed {k.board()['only_mine']!r} at the start, want 'false'")
    k.expect("n, the default view")
    h0 = k.board()["history"]
    b = k.only_mine(True, "Your turn only pressed")
    need(sorted(shown(b)) == sorted(YOUR_TURN_GOLDEN), f"n: pressed, the cards are {sorted(shown(b))}, want {sorted(YOUR_TURN_GOLDEN)}")
    need(b["hash"] == "#kanban?turn=you", f"n: pressed, the hash is {b['hash']!r}, want '#kanban?turn=you'")
    raw = b["hash"]
    # A page opened on that link shows the same, the button pressed.
    again = Tab(ctx, bases["golden"])
    again.load(raw)
    second = Kanban(again, golden)
    again.wait("() => { const b = document.querySelector('button#only-mine'); return !!b && b.getAttribute('aria-pressed') === 'true'; }", None,
               "n: a page opened on turn=you never showed button#only-mine pressed")
    for _ in range(40):
        if set(shown(second.board())) == set(YOUR_TURN_GOLDEN):
            break
        again.page.wait_for_timeout(50)
    need(sorted(shown(second.board())) == sorted(YOUR_TURN_GOLDEN), f"n: a page opened on {raw!r} shows {sorted(shown(second.board()))}")
    again.audit("n, the page opened on the link")
    # With the other keys, the order is q, feature, priority, turn, group, empty, collapsed, card.
    k.select("priority", "P0", "Your turn only and priority P0")
    k.select("group", "feature", "Your turn only, P0, grouped")
    k.select("empty", "hide", "Your turn only, P0, grouped, empties hidden")
    k.open_card("0009", "Your turn only, and a card open")
    need(k.board()["hash"] == "#kanban?priority=P0&turn=you&group=feature&empty=hide&card=0009",
         f"n: the combined hash is {k.board()['hash']!r}, want '#kanban?priority=P0&turn=you&group=feature&empty=hide&card=0009'")
    k.view.card = ""
    k.key("Escape", "Escape closes the back")
    k.select("empty", "", "empties shown")
    k.select("group", "", "ungrouped")
    k.select("priority", "", "priority cleared")
    b = k.only_mine(False, "Your turn only released")
    need(sorted(shown(b)) == sorted(t["id"] for t in drawn(golden)), f"n: released, the cards are {sorted(shown(b))}, want every ticket")
    need("turn" not in b["hash"], f"n: released, the hash is still {b['hash']!r}")
    need(b["history"] == h0, f"n: the toggle added {b['history'] - h0} history entries; it must replaceState")
    tab.audit("n, the whole sequence")
    ctx.close()


# --- o. the flight and the announcement ---------------------------------------------------------

RECORD_ANIMATE = """(() => { window.__animated = []; const orig = Element.prototype.animate;
  Element.prototype.animate = function (...args) { window.__animated.push({id: this.dataset ? this.dataset.id : null}); return orig.apply(this, args); }; })();"""
MOVED_JS = """(id) => {
  const c = document.querySelector(".card[data-id='" + id + "']");
  const col = c ? c.closest('.col[data-state]') : null;
  const a = document.getElementById('announce');
  return {moved: !!c && c.classList.contains('moved'), from: c && c.dataset.from !== undefined ? c.dataset.from : null,
    col: col ? col.dataset.state : null, live: a ? a.getAttribute('aria-live') : null,
    announce: a ? a.textContent.replace(/\\s+/g, ' ').trim() : null,
    animated: (window.__animated || []).filter((x) => x.id === id).length};
}"""


def moved_logbook(golden):
    """The golden with one card moved by the tower: MOVED_ID from MOVED_FROM to MOVED_TO."""
    book = json.loads(json.dumps(golden))
    next(t for t in book["tickets"] if t["id"] == MOVED_ID)["state"] = MOVED_TO
    for col in book["kanban"]:
        if MOVED_ID in col["tickets"]:
            col["tickets"].remove(MOVED_ID)
        if col["state"] == MOVED_TO:
            col["tickets"].append(MOVED_ID)
    return book


def flight_problems(info, reduced):
    """Why the board after the move is wrong: the card is not marked, from the old state, in the new
    column; the region is not polite or does not say the move; it animated (or not) against REDUCED."""
    bad = []
    if not info["moved"]:
        bad.append(f"card {MOVED_ID} is not .moved")
    if info["from"] != MOVED_FROM:
        bad.append(f"data-from is {info['from']!r}, want {MOVED_FROM!r}")
    if info["col"] != MOVED_TO:
        bad.append(f"the card sits in {info['col']!r}, want {MOVED_TO!r}")
    if info["live"] != "polite":
        bad.append(f"#announce has aria-live {info['live']!r}, want 'polite'")
    bad += announce_problems(info["announce"] or "")
    if reduced and info["animated"]:
        bad.append(f"with reduced motion the card ran {info['animated']} animation(s), want none")
    if not reduced and not info["animated"]:
        bad.append("without reduced motion the card ran no animation (Element.animate was never called on it)")
    return bad


def announce_problems(text):
    """The announcement names the id, the old state, then the new (ADR 0068 §4: "<id> moved from <old> to <new>")."""
    bad = []
    if MOVED_ID not in text or MOVED_FROM not in text or MOVED_TO not in text:
        bad.append(f"#announce says {text!r}, want {MOVED_ID}, {MOVED_FROM} and {MOVED_TO}")
    elif not text.find(MOVED_FROM) < text.find(MOVED_TO):
        bad.append(f"#announce says {text!r}: the old state {MOVED_FROM} does not come before the new {MOVED_TO}")
    return bad


def o_flight(browser, bases, golden):
    """A LIVE console, SIMULATED in the browser: page.route answers /v1/console.json with the real answer
    turned live (a mode and a read_at) and /v1/logbook.json with the golden, then with one card moved; the
    page polls every 2 s in live mode (ADR 0047 §4). The server is the snapshot server and is never asked."""
    real = json.loads(urllib.request.urlopen(bases["golden"] + "/v1/console.json", timeout=5).read())
    live = {**real, "mode": "live", "read_at": READ_AT}
    moved = moved_logbook(golden)
    # The recorder can see a call: a probe page that animates an element.
    ctx = browser.new_context()
    ctx.add_init_script(RECORD_ANIMATE)
    probe = ctx.new_page()
    probe.goto(bases["golden"] + "/v1/console.json")
    probe.evaluate("() => { const d = document.createElement('div'); d.dataset.id = 'probe'; document.body.append(d); d.animate([{opacity: 0}, {opacity: 1}], 10); }")
    need(probe.evaluate("window.__animated") == [{"id": "probe"}], f"o: the animation recorder did not see a call: {probe.evaluate('window.__animated')}")
    ctx.close()
    for reduced in (False, True):
        what = "o, reduced motion" if reduced else "o, motion"
        ctx = browser.new_context(viewport=DESKTOP, reduced_motion="reduce" if reduced else "no-preference")
        ctx.add_init_script(RECORD_ANIMATE)
        tab = Tab(ctx, bases["golden"])
        phase = {"moved": False}

        def console_route(route):
            route.fulfill(status=200, content_type="application/json", headers={"Cache-Control": "no-store"}, body=json.dumps(live))

        def logbook_route(route):
            route.fulfill(status=200, content_type="application/json",
                          headers={"Cache-Control": "no-store", "ETag": '"moved"' if phase["moved"] else '"golden"'},
                          body=json.dumps(moved if phase["moved"] else golden))

        tab.page.route("**/v1/console.json", console_route)
        tab.page.route("**/v1/logbook.json", logbook_route)
        draw_kanban(tab, what)
        tab.page.wait_for_timeout(600)
        need(tab.page.evaluate(MOVED_JS, MOVED_ID)["col"] == MOVED_FROM, f"{what}: card {MOVED_ID} did not start in {MOVED_FROM}")
        if not reduced:
            check_faces(tab, golden, f"{what}, ages in live mode", ref=READ_AT)
        phase["moved"] = True
        tab.wait("id => { const c = document.querySelector(\".card[data-id='\" + id + \"']\"); const a = document.getElementById('announce');"
                 " return !!c && c.classList.contains('moved') && !!a && a.textContent.trim() !== ''; }",
                 MOVED_ID, f"{what}: the moved card was never marked and announced within the polls", timeout=9000)
        tab.page.wait_for_timeout(100)
        info = tab.page.evaluate(MOVED_JS, MOVED_ID)
        bad = flight_problems(info, reduced)
        need(not bad, f"{what}: {bad[0] if bad else ''}", *bad)
        tab.audit(what)
        ctx.close()


# --- p. a long column -----------------------------------------------------------------------------

LONG_JS = """() => {
  const col = document.querySelector(".col[data-state='ci-failed']");
  const h3 = col ? col.querySelector('h3') : null;
  if (!col || !h3) return null;
  const before = {sh: col.scrollHeight, ch: col.clientHeight, overflow: getComputedStyle(col).overflowY};
  col.scrollTop = 400;
  const c = col.getBoundingClientRect(), h = h3.getBoundingClientRect();
  return {...before, top: col.scrollTop, gap: h.top - c.top, h3_top: h.top, vh: innerHeight, sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth};
}"""


def long_problems(info):
    """Why the long column INFO does not scroll inside itself with its header in view."""
    if info is None:
        return ["there is no .col[data-state=ci-failed] with an h3"]
    bad = []
    if not info["sh"] > info["ch"]:
        bad.append(f"the column is not taller inside than out: scrollHeight {info['sh']}, clientHeight {info['ch']}")
    if info["overflow"] not in ("auto", "scroll"):
        bad.append(f"the column's overflow-y is {info['overflow']!r}, want auto or scroll")
    if not info["top"] > 0:
        bad.append(f"scrollTop stayed {info['top']} after being set to 400")
    if abs(info["gap"]) > 2:
        bad.append(f"after scrolling, the h3 is {info['gap']:.1f} px from the column's top, want within 2")
    if not 0 <= info["h3_top"] < info["vh"]:
        bad.append(f"after scrolling, the h3's top is at {info['h3_top']:.0f}, outside the {info['vh']} px viewport")
    if info["sw"] > info["cw"]:
        bad.append(f"the page scrolls sideways: {info['sw']} > {info['cw']}")
    return bad


def p_long(browser, bases):
    ctx = browser.new_context(viewport=DESKTOP)
    tab = Tab(ctx, bases["long"])
    draw_kanban(tab, "p")
    tab.page.wait_for_timeout(300)
    info = tab.page.evaluate(LONG_JS)
    bad = long_problems(info)
    need(not bad, f"p, a column of 22 cards at 1440x900: {bad[0] if bad else ''}", *bad)
    tab.audit("p")
    ctx.close()


# --- q. contrast and focus ------------------------------------------------------------------------

def lum(rgb):
    """WCAG 2.1 relative luminance of an sRGB colour of three 0-255 channels."""
    def channel(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = rgb
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast(a, b):
    la, lb = lum(a), lum(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def is_large(px, weight):
    """WCAG's large text: 24 px, or 18.66 px (14 pt) bold."""
    return px >= 24 or (px >= 18.66 and weight >= 700)


def contrast_problems(items, where):
    """Why the measured texts ITEMS (fg and bg composited to opaque, size, weight, a background-image flag) fail AA."""
    bad = []
    for it in items:
        label = f"{where}: {it['tag']}.{it['cls']} {it['text']!r}"
        if it["image"]:
            bad.append(f"{label} sits over a background-image; the ADR wants solid backgrounds")
            continue
        need_ = MIN_LARGE if is_large(it["px"], it["weight"]) else MIN_TEXT
        ratio = contrast(it["fg"], it["bg"])
        if ratio + 1e-9 < need_:
            bad.append(f"{label} has contrast {ratio:.2f}:1, want {need_}:1 ({it['px']}px, weight {it['weight']}, "
                       f"rgb{tuple(round(c) for c in it['fg'])} on rgb{tuple(round(c) for c in it['bg'])})")
    return bad


def focus_problems(info):
    """Why the outline of a focused card INFO is not a visible one at 3:1 against the column's background."""
    if info is None:
        return ["the Tab key never reached a .card"]
    bad = []
    if info["style"] == "none":
        bad.append("the focused card has outline-style none")
    if info["width"] < 2:
        bad.append(f"the focused card's outline is {info['width']}px wide, want at least 2px")
    ratio = contrast(info["color"], info["bg"])
    if ratio + 1e-9 < MIN_FOCUS:
        bad.append(f"the focused card's outline has contrast {ratio:.2f}:1 against its column, want {MIN_FOCUS}:1")
    return bad


# Colour helpers shared by the two measures: any CSS colour to [r, g, b, a] (a canvas reads those that are
# not rgb()), the first opaque background up the chain with the translucent ones composited over it.
COLOR_JS = """
const cv = document.createElement('canvas'); cv.width = cv.height = 1;
const g2 = cv.getContext('2d', {willReadFrequently: true});
const parse = (c) => {
  const m = /^rgba?\\(\\s*([\\d.]+)[\\s,]+([\\d.]+)[\\s,]+([\\d.]+)(?:\\s*[,/]\\s*([\\d.]+)(%?))?\\s*\\)$/.exec(c);
  if (m) { let a = m[4] === undefined ? 1 : parseFloat(m[4]); if (m[5]) a /= 100; return [+m[1], +m[2], +m[3], a]; }
  g2.clearRect(0, 0, 1, 1); g2.fillStyle = '#000'; g2.fillStyle = c; g2.fillRect(0, 0, 1, 1);
  const d = g2.getImageData(0, 0, 1, 1).data; return [d[0], d[1], d[2], d[3] / 255];
};
const over = (f, b) => [0, 1, 2].map((i) => f[i] * f[3] + b[i] * (1 - f[3]));
const bgOf = (el) => {
  const layers = []; let image = false;
  for (let n = el; n && n.nodeType === 1; n = n.parentElement) {
    const s = getComputedStyle(n);
    if (s.backgroundImage !== 'none') image = true;
    const c = parse(s.backgroundColor);
    if (c[3] > 0) layers.push(c);
    if (c[3] >= 1) break;
  }
  let base = [255, 255, 255];
  if (layers.length && layers[layers.length - 1][3] >= 1) base = layers.pop().slice(0, 3);
  for (let i = layers.length - 1; i >= 0; i--) base = over(layers[i], base);
  return {rgb: base, image};
};
"""
MEASURE_JS = "(sel) => {" + COLOR_JS + """
  const root = document.querySelector(sel);
  if (!root) return null;
  const out = [];
  for (const el of [root, ...root.querySelectorAll('*')]) {
    if (!['SCRIPT', 'STYLE'].includes(el.tagName) && ![...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim() !== '')) continue;
    const s = getComputedStyle(el), r = el.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0 || s.visibility !== 'visible') continue;
    if (r.width < 2 && r.height < 2) continue;  // a visually hidden label
    if (el.closest('button:disabled, input:disabled, select:disabled, textarea:disabled, fieldset:disabled')) continue;
    let opacity = 1;
    for (let n = el; n && n.nodeType === 1; n = n.parentElement) opacity *= parseFloat(getComputedStyle(n).opacity);
    const bg = bgOf(el), fg = parse(s.color);
    out.push({tag: el.tagName.toLowerCase(), cls: String(el.getAttribute('class') || ''),
      text: [...el.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent.trim()).join(' ').slice(0, 40),
      fg: over([fg[0], fg[1], fg[2], fg[3] * opacity], bg.rgb), bg: bg.rgb, image: bg.image,
      px: parseFloat(s.fontSize), weight: parseInt(s.fontWeight, 10) || 400});
  }
  return out;
}"""
# The same walk over every element a selector matches: the column rules are one per column.
MEASURE_ALL_JS = MEASURE_JS.replace("const root = document.querySelector(sel);\n  if (!root) return null;",
                                    "const roots = [...document.querySelectorAll(sel)];").replace(
    "[root, ...root.querySelectorAll('*')]", "roots.flatMap((r) => [r, ...r.querySelectorAll('*')])")
NEW_TEXTS = (".band-paused", ".col-rules", "#closed-count")  # docs/adr/0149 §8, AA by ADR 0068 §6
FOCUS_JS = "() => {" + COLOR_JS + """
  const a = document.activeElement;
  const card = a && a.closest ? a.closest('.card[data-id]') : null;
  if (!card || a !== card) return null;
  const s = getComputedStyle(card), col = card.closest('.col') || card.parentElement;
  const bg = bgOf(col).rgb, c = parse(s.outlineColor);
  return {id: card.dataset.id, style: s.outlineStyle, width: parseFloat(s.outlineWidth), color: over(c, bg), bg};
}"""


def q_contrast(browser, bases):
    for scheme in ("light", "dark"):
        ctx = browser.new_context(color_scheme=scheme, viewport=DESKTOP)
        tab = Tab(ctx, bases["golden"])
        draw_kanban(tab, f"q ({scheme})")
        tab.page.wait_for_timeout(500)
        items = tab.page.evaluate(MEASURE_JS, ".board")
        need(items and len(items) >= 20, f"q ({scheme}): the walker found {len(items or [])} texts in .board, want a board's worth")
        bad = contrast_problems(items, f"q ({scheme}), the board")
        need(not bad, bad[0] if bad else "", *bad[:20])
        # docs/adr/0149: each new text is there to be measured, inside .board or not.
        for sel in NEW_TEXTS:
            items = tab.page.evaluate(MEASURE_ALL_JS, sel)
            need(items, f"q ({scheme}): {sel} has no visible text on the board: its contrast proves nothing")
            bad = contrast_problems(items, f"q ({scheme}), {sel}")
            need(not bad, bad[0] if bad else "", *bad[:20])
        # The keyboard reaches a card, and the card says so.
        tab.page.focus("#kanban-q")
        info = None
        for _ in range(40):
            tab.page.keyboard.press("Tab")
            info = tab.page.evaluate(FOCUS_JS)
            if info:
                break
        bad = focus_problems(info)
        need(not bad, f"q ({scheme}): {bad[0] if bad else ''}", *bad)
        # The open back.
        open_back(tab, "0009")
        items = tab.page.evaluate(MEASURE_JS, "dialog#card-back")
        need(items and len(items) >= 10, f"q ({scheme}): the walker found {len(items or [])} texts in the back, want the back's worth")
        bad = contrast_problems(items, f"q ({scheme}), the back of 0009")
        need(not bad, bad[0] if bad else "", *bad[:20])
        tab.audit(f"q ({scheme})")
        ctx.close()


# --- r. the phone's band bar --------------------------------------------------------------------

BAND_TOP_JS = "(b) => { const e = document.querySelector(\".band[data-band='\" + b + \"']\"); return e ? e.getBoundingClientRect().top : null; }"


def r_bands(browser, bases, golden):
    ctx = browser.new_context(viewport=DESKTOP)
    tab = Tab(ctx, bases["golden"])
    draw_kanban(tab, "r, 1440")
    shown_bar = tab.page.evaluate("() => [...document.querySelectorAll('.band-jump')].some((e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; })")
    need(not shown_bar, "r: the band bar is drawn at 1440, it belongs below 720 px")
    ctx.close()
    ctx = browser.new_context(viewport=PHONE)
    tab = Tab(ctx, bases["golden"])
    draw_kanban(tab, "r, 390x844")
    tab.page.wait_for_timeout(300)
    want = sorted({BAND_OF.get(t["state"], "other") for t in drawn(golden)})
    got = tab.page.evaluate("() => [...document.querySelectorAll('.band-jump button[data-band]')].map((b) => b.dataset.band)")
    need(sorted(got) == want and len(got) == len(set(got)), f"r: the band bar has {got}, want one button for each band that holds a card: {want}")
    tab.page.evaluate("() => window.scrollTo(0, 0)")
    before = tab.page.evaluate(BAND_TOP_JS, "release")
    need(before is not None and before >= PHONE["height"], f"r: the Release band is at {before} before the click, already in the viewport: the jump proves nothing")
    hash0, hist0 = tab.page.evaluate("[location.hash, history.length]")
    tab.page.click(".band-jump button[data-band='release']")
    top, last = None, None
    for _ in range(40):  # smooth scrolling: until two reads agree
        tab.page.wait_for_timeout(100)
        top = tab.page.evaluate(BAND_TOP_JS, "release")
        if top == last:
            break
        last = top
    need(top is not None and 0 <= top < PHONE["height"], f"r: after the click the Release band's top is at {top}, want inside [0, {PHONE['height']})")
    hash1, hist1 = tab.page.evaluate("[location.hash, history.length]")
    need((hash1, hist1) == (hash0, hist0), f"r: the jump changed the hash {hash0!r} -> {hash1!r} or the history {hist0} -> {hist1}")
    tab.audit("r")
    ctx.close()


# --- s. no drag -----------------------------------------------------------------------------------

RECORD_EVENTS = """(() => { window.__events = []; const orig = EventTarget.prototype.addEventListener;
  EventTarget.prototype.addEventListener = function (type, ...rest) { window.__events.push(String(type)); return orig.call(this, type, ...rest); }; })();"""


def drag_problems(events, draggable):
    """Why a session's registered event types and its [draggable=true] count mean a card can be dragged."""
    bad = [f"a listener for {t!r} was registered" for t in sorted(set(events)) if t == "drop" or t.startswith("drag")]
    if draggable:
        bad.append(f"{draggable} element(s) are draggable=true")
    return bad


def s_nodrag(browser, bases, held):
    ctx = browser.new_context(viewport=DESKTOP)
    ctx.add_init_script(RECORD_EVENTS)
    ctx.add_init_script(RECORD_DRAG)
    probe = ctx.new_page()
    probe.goto(bases["golden"] + "/v1/console.json")
    probe.evaluate("() => { document.addEventListener('dragstart', () => {}); document.addEventListener('drop', () => {}); }")
    seen = probe.evaluate("window.__events")
    need("dragstart" in seen and "drop" in seen, f"s: the listener recorder did not see a dragstart and a drop registered: {seen}")
    need(drag_problems(seen, 0), "s: a session that registered dragstart and drop is accepted")
    need(len(probe.evaluate("window.__dragl")) == 2, "s: the drag recorder did not see a dragstart and a drop registered")
    probe.evaluate("() => { const e = document.createElement('div'); e.ondrop = () => {}; e.setAttribute('draggable', 'true'); document.body.append(e); }")
    need(drag_scan_problems(probe.evaluate(DRAG_SCAN_JS)), "s: a page with a draggable element and an ondrop handler is accepted")
    tab = Tab(ctx, bases["golden"])
    draw_kanban(tab, "s")
    tab.page.wait_for_timeout(300)
    open_back(tab, "0009")
    tab.page.keyboard.press("Escape")
    tab.wait(CLOSED_JS, None, "s: the back never closed")
    tab.page.click("button#only-mine")
    tab.page.wait_for_timeout(200)
    tab.page.click("button#only-mine")
    tab.page.wait_for_timeout(200)
    events = tab.page.evaluate("window.__events")
    need(len(events) > 5, f"s: the recorder saw {len(events)} registrations in a whole session: it is not recording")
    bad = drag_problems(events, tab.page.evaluate("document.querySelectorAll('[draggable=true]').length"))
    need(not bad, f"s: {bad[0] if bad else ''}", *bad)
    bad = drag_scan_problems(tab.page.evaluate(DRAG_SCAN_JS))
    need(not bad, f"s: over the golden, {bad[0] if bad else ''}", *bad)
    tab.audit("s")
    ctx.close()
    # ADR 0079 §3: over the logbook where the held release has a ticket, the card and the two targets alone.
    book = launch_book(held)
    version = book["launch"]["record"]["version"]
    ctx, tab = launch_tab(browser, bases, book, [])
    draw_kanban(tab, "s, the held card")
    wait_for(tab, ".card[draggable='true']", "s, the held card")
    tab.page.wait_for_timeout(2500)  # a poll of the live console redraws the board: the rule holds across it
    open_back(tab, "0009")
    tab.page.keyboard.press("Escape")
    tab.wait(CLOSED_JS, None, "s, the held card: the back never closed")
    scan = tab.page.evaluate(DRAG_SCAN_JS)
    need(scan["draggable"] and scan["handlers"] + scan["listeners"], f"s, the held card: the page shows nothing that drags: {scan}")
    bad = drag_scan_problems(scan, version)
    need(not bad, f"s, the held card: {bad[0] if bad else ''}", *bad)
    tab.audit("s, the held card")
    ctx.close()


# --- aa. the why of a NO-GO (docs/adr/0078 §4) ---------------------------------------------------

WHY_WITHHELD = "withheld: the secrets gate did not say GO on attempt {}"  # ADR 0078 §3, word for word
WHY_OPEN_JS = "() => { const d = document.querySelector('dialog#why'); return !!d && d.open; }"
WHY_CLOSED_JS = "() => { const d = document.querySelector('dialog#why'); return !d || !d.open; }"
WHY_JS = """() => {
  const d = document.querySelector('dialog#why');
  const txt = (n) => (n ? n.textContent.replace(/\\s+/g, ' ').trim() : null);
  const q = (s) => (d ? d.querySelector(s) : null);
  const a = document.activeElement;
  const back = document.querySelector('dialog#card-back');
  const sast = q('#why-sast');
  return {count: document.querySelectorAll('dialog#why').length, open: !!d && d.open, modal: !!d && d.matches(':modal'),
    inside: !!d && d.contains(a), close: !!q('button.close'), card_back_open: !!back && back.open,
    line: txt(q('#why-line')), gate: txt(q('#why-gate')),
    details: d ? [...d.querySelectorAll('#why-details li:not(.withheld)')].map(txt) : [],
    details_withheld: d ? [...d.querySelectorAll('#why-details .withheld')].map(txt) : [],
    sast: sast ? {rows: [...sast.querySelectorAll('tr')].filter((r) => r.querySelector('td') && !r.querySelector('.withheld') && !r.classList.contains('withheld'))
                        .map((r) => [...r.querySelectorAll('td')].map(txt)),
                  withheld: [...sast.querySelectorAll('.withheld')].map(txt)} : null,
    attempt: txt(q('#why-attempt')), left: txt(q('#why-left')), next: txt(q('#why-next')),
    active: a ? {tag: a.tagName.toLowerCase(), ticket: a.dataset.ticket || null, attempt: a.dataset.attempt || null,
                 why: a.classList.contains('why-open'), scope: a.closest('tr[data-phase]') ? a.closest('tr[data-phase]').dataset.phase : null} : null};
}"""
OPENER_JS = """(el) => ({tag: el.tagName.toLowerCase(), ticket: el.dataset.ticket || null, attempt: el.dataset.attempt || null, why: el.classList.contains('why-open'),
  scope: el.closest('tr[data-phase]') ? el.closest('tr[data-phase]').dataset.phase : null})"""
NET_OPENERS_JS = """() => [...document.querySelectorAll('g.net-gate, li.net-line')].map((e) => ({kind: e.tagName.toLowerCase(), gate: e.dataset.gate || null,
  verdict: e.dataset.verdict || null, why: e.classList.contains('why-open'), role: e.getAttribute('role'), tabindex: e.getAttribute('tabindex'),
  ticket: e.dataset.ticket || null, attempt: e.dataset.attempt || null}))"""
ROW_OPENERS_JS = """() => [...document.querySelectorAll('tr[data-phase] .why-open')].map((b) => ({phase: b.closest('tr[data-phase]').dataset.phase,
  tag: b.tagName.toLowerCase(), ticket: b.dataset.ticket || null, attempt: b.dataset.attempt || null}))"""
CARD_OPENERS_JS = """() => [...document.querySelectorAll('.card[data-id]')].map((c) => ({id: c.dataset.id,
  openers: [...c.querySelectorAll('.why-open')].map((b) => ({tag: b.tagName.toLowerCase(), ticket: b.dataset.ticket || null, attempt: b.dataset.attempt || null}))}))"""


def why_record(t, n):
    """The logbook's `why` of ticket T's attempt N: a rework entry's, or the ci's when it is that attempt's."""
    for r in t.get("rework") or []:
        if r.get("attempt") == n and isinstance(r.get("why"), dict):
            return r["why"]
    ci = t.get("ci")
    if isinstance(ci, dict) and isinstance(ci.get("why"), dict) and ci["why"].get("attempt") == n:
        return ci["why"]
    return None


def why_expect(book, t, n, now_text):
    """What the panel must say for ticket T's attempt N (ADR 0078 §4), worked out from the golden's own fields."""
    w = why_record(t, n)
    if w is None:
        return None
    top = max_attempts_of(book)
    details = w["details"]
    sast = w.get("sast")
    if isinstance(sast, list):
        sast = {"rows": [[x["rule"], x["file"], str(x["line"])] for x in sast], "withheld": []}
    elif isinstance(sast, dict):
        sast = {"rows": [], "withheld": [sast["error"]]}
    else:
        sast = None
    return {"line": w["line"], "gate": w["gate"], "judge": w["judge"], "attempt": f"attempt {n}",
            "left": f"{max(0, top - n)} of {top} attempts left",
            "next": now_text if n == t.get("attempt") else f"sent back to the dev-worker: attempt {n + 1}",
            "details": [] if isinstance(details, dict) else list(details or []),
            "details_withheld": [details["error"]] if isinstance(details, dict) else [],
            "sast": sast}


def why_problems(info, exp):
    """Why the panel INFO (WHY_JS) is not what EXP says, or []."""
    bad = []
    if info["count"] != 1 or not info["open"]:
        bad.append(f"{info['count']} dialog#why, open={info['open']}: want exactly one, open")
    if not info["modal"]:
        bad.append("dialog#why is not modal (:modal)")
    if not info["inside"]:
        bad.append("the focus is not inside dialog#why")
    if not info["close"]:
        bad.append("dialog#why has no button.close")
    if info["card_back_open"]:
        bad.append("dialog#card-back opened too")
    if info["line"] != exp["line"]:
        bad.append(f"#why-line is {info['line']!r}, want {exp['line']!r}")
    names = [x for x in (exp["gate"], exp["judge"]) if x]
    if not info["gate"] or any(x not in info["gate"] for x in names):
        bad.append(f"#why-gate is {info['gate']!r}, want it to name {names}")
    if info["details"] != exp["details"]:
        bad.append(f"#why-details lists {info['details']}, want {exp['details']}")
    if info["details_withheld"] != exp["details_withheld"]:
        bad.append(f"#why-details withheld {info['details_withheld']}, want {exp['details_withheld']}")
    if exp["sast"] is None:
        if info["sast"] is not None:
            bad.append("#why-sast is present, but the record has no sast list")
    elif info["sast"] != exp["sast"]:
        bad.append(f"#why-sast is {info['sast']}, want {exp['sast']}")
    if info["attempt"] != exp["attempt"]:
        bad.append(f"#why-attempt is {info['attempt']!r}, want {exp['attempt']!r}")
    if info["left"] != exp["left"]:
        bad.append(f"#why-left is {info['left']!r}, want {exp['left']!r}")
    if not info["next"] or exp["next"] not in info["next"]:
        bad.append(f"#why-next is {info['next']!r}, want it to contain {exp['next']!r}")
    return bad


def timeline_openers(t):
    """(phase, ticket, attempt) of each opener the timeline of T must draw, in order: a `gates` row of a rejected
    attempt opens that attempt; a `rework` row (attempt n) names the rejection that sent it back, n-1."""
    out = []
    for row in t.get("timeline") or []:
        n = row.get("attempt")
        if not isinstance(n, int):
            continue
        if row["phase"] == "gates" and row.get("verdict") in ("ci-failed", "NO-GO") and why_record(t, n):
            out.append(("gates", t["id"], str(n)))
        elif row["phase"] == "rework" and why_record(t, n - 1):
            out.append(("rework", t["id"], str(n - 1)))
    return out


def net_opener_problems(rows, ident):
    """Every NO-GO gate node and stream line is an opener, and every opener is a NO-GO (ADR 0078 §4)."""
    bad = []
    for r in rows:
        nogo = r["verdict"] == "NO-GO"
        if nogo != r["why"]:
            bad.append(f"{r['kind']} (gate {r['gate']}, attempt {r['attempt']}) has data-verdict {r['verdict']!r} and why-open={r['why']}")
        if r["why"] and (r["role"] != "button" or r["tabindex"] != "0" or r["ticket"] != ident or not (r["attempt"] or "").isdigit()):
            bad.append(f"{r['kind']} opener is role={r['role']!r} tabindex={r['tabindex']!r} data-ticket={r['ticket']!r} data-attempt={r['attempt']!r}")
    return bad


def open_why(tab, loc, what, how):
    """Open dialog#why from the element LOC by a click, or by focus + Enter; the opener's signature and the panel."""
    sig = loc.evaluate(OPENER_JS)
    if how == "click":
        loc.click()
    else:
        loc.focus()
        tab.page.keyboard.press("Enter")
    tab.wait(WHY_OPEN_JS, None, f"aa, {what}: dialog#why never opened ({how})")
    tab.page.wait_for_timeout(300)
    return sig, tab.page.evaluate(WHY_JS)


def close_why(tab, how, sig, what):
    if how == "esc":
        tab.page.keyboard.press("Escape")
    else:
        tab.page.click("dialog#why button.close")
    tab.wait(WHY_CLOSED_JS, None, f"aa, {what}: dialog#why never closed ({how})")
    active = tab.page.evaluate(WHY_JS)["active"]
    need(active == {"tag": sig["tag"], "ticket": sig["ticket"], "attempt": sig["attempt"], "why": True, "scope": sig["scope"]},
         f"aa, {what}: after {how} the focus is on {active}, want the opener {sig}")


def see_why(tab, loc, book, t, n, now_text, what, how, closing):
    exp = why_expect(book, t, n, now_text)
    need(exp is not None, f"aa, {what}: the golden has no why for {t['id']} attempt {n}")
    sig, info = open_why(tab, loc, what, how)
    need(sig["ticket"] == t["id"] and sig["attempt"] == str(n), f"aa, {what}: the opener says ticket {sig['ticket']} attempt {sig['attempt']}, want {t['id']} {n}")
    bad = why_problems(info, exp)
    need(not bad, f"aa, {what} ({how}): {bad[0] if bad else ''}", *bad)
    close_why(tab, closing, sig, what)


def aa_why(browser, bases, golden):
    by_id = {t["id"]: t for t in golden["tickets"]}
    t3, t2 = by_id["0003"], by_id["0002"]
    ctx = browser.new_context(viewport=DESKTOP)
    tab = Tab(ctx, bases["golden"])
    # The card: only a NO-GO outcome has an opener, and it names its own ticket.
    draw_kanban(tab, "aa")
    tab.page.wait_for_timeout(300)
    for card in tab.page.evaluate(CARD_OPENERS_JS):
        verdict = (by_id[card["id"]].get("outcome") or {}).get("verdict")
        need(verdict == "NO-GO" or not card["openers"], f"aa: card {card['id']}'s outcome is {verdict!r}, but it has {len(card['openers'])} why-open")
        need(len(card["openers"]) <= 1 and all(o["tag"] == "button" and o["ticket"] == card["id"] for o in card["openers"]),
             f"aa: card {card['id']}'s openers are {card['openers']}: want at most one button.why-open with its own data-ticket")
    mine = next(c for c in tab.page.evaluate(CARD_OPENERS_JS) if c["id"] == "0003")
    need(len(mine["openers"]) == 1 and mine["openers"][0]["attempt"] == str(t3["ci"]["why"]["attempt"]),
         f"aa: card 0003 has {mine['openers']}, want one button.why-open for attempt {t3['ci']['why']['attempt']}")
    now_text = one_now(tab, ".card[data-id='0003'] .now", "aa, card 0003")["text"]
    opener = tab.page.locator(".card[data-id='0003'] button.why-open")
    for how, closing in (("click", "esc"), ("enter", "esc"), ("click", "button")):
        see_why(tab, opener, golden, t3, t3["ci"]["why"]["attempt"], now_text, "card 0003", how, closing)
    # The timeline: openers in the verdict cell of the gates and rework rows, in the logbook's order.
    for ident in ("0003", "0002", "0010"):
        tab.page.goto("about:blank")
        tab.load(f"#ticket/{ident}")
        wait_for(tab, "tr[data-phase]", f"aa, {ident}")
        got = [(o["phase"], o["ticket"], o["attempt"]) for o in tab.page.evaluate(ROW_OPENERS_JS)]
        want = timeline_openers(by_id[ident])
        need(got == want, f"aa, #ticket/{ident}: the openers are {got}, want {want}")
        need(all(o["tag"] == "button" for o in tab.page.evaluate(ROW_OPENERS_JS)), f"aa, #ticket/{ident}: an opener is not a button")
    need(timeline_openers(t2) == [], "aa: ticket 0002's history has no ci or rework step, but the golden's timeline wants openers")
    tab.page.goto("about:blank")
    tab.load("#ticket/0003")
    wait_for(tab, "tr[data-phase]", "aa, 0003")
    rows = tab.page.locator("tr[data-phase] button.why-open")
    for index, how in ((0, "click"), (1, "enter"), (2, "click")):  # gates:1, rework (opens 1), gates:2
        n = int(timeline_openers(t3)[index][2])
        see_why(tab, rows.nth(index), golden, t3, n, now_text, f"timeline row {index}", how, "esc" if index != 2 else "button")
    # The network: the node and the line are the openers themselves; ticket 0002's withheld case opens from its summary node.
    for ident in ("0003", "0010", "0002"):
        net_open(tab, f"#network/{ident}", f"aa, {ident}")
        bad = net_opener_problems(tab.page.evaluate(NET_OPENERS_JS), ident)
        need(not bad, f"aa, #network/{ident}: {bad[0] if bad else ''}", *bad)
    net_open(tab, "#network/0003", "aa, 0003")
    lines = sorted(r["attempt"] for r in tab.page.evaluate(NET_OPENERS_JS) if r["kind"] == "li" and r["why"])
    want = sorted(str(w["attempt"]) for w in [r.get("why") for r in t3["rework"]] + [t3["ci"]["why"]] if w)
    need(lines == want, f"aa, #network/0003: the stream's openers are for attempts {lines}, want {want}")
    nodes = [(r["gate"], r["attempt"]) for r in tab.page.evaluate(NET_OPENERS_JS) if r["kind"] == "g" and r["why"]]
    need(("test", "2") in nodes, f"aa, #network/0003: the gate nodes that open are {nodes}, want test at attempt 2")
    see_why(tab, tab.page.locator("li.net-line.why-open[data-attempt='1']"), golden, t3, 1, now_text, "network line, attempt 1", "click", "esc")
    see_why(tab, tab.page.locator("g.net-gate.why-open[data-gate='test'][data-attempt='2']"), golden, t3, 2, now_text, "network node, attempt 2", "enter", "esc")
    net_open(tab, "#network/0002?attempt=1", "aa, 0002")
    node = tab.page.locator("g.net-gate.why-open[data-gate='gates'][data-attempt='1']")
    need(node.count() == 1, f"aa, #network/0002?attempt=1: {node.count()} openers g.net-gate[data-gate=gates][data-attempt=1], want one")
    sig, info = open_why(tab, node, "network node, 0002", "enter")
    need(info["details"] == [] and info["details_withheld"] == [WHY_WITHHELD.format(1)],
         f"aa, ticket 0002 attempt 1: #why-details is {info['details']} / withheld {info['details_withheld']}, want one .withheld {WHY_WITHHELD.format(1)!r}")
    bad = why_problems(info, why_expect(golden, t2, 1, now_text))
    need(not bad, f"aa, ticket 0002 attempt 1: {bad[0] if bad else ''}", *bad)
    close_why(tab, "esc", sig, "network node, 0002")
    tab.audit("aa")
    ctx.close()


def self_checks_why(book):
    """aa's own comparisons, each shown to fail on a wrong input."""
    by_id = {t["id"]: t for t in book["tickets"]}
    t3, t2 = by_id["0003"], by_id["0002"]
    need(why_record(t3, 2) is not None and why_record(t3, 1) is not None and why_record(t2, 1) is not None,
         "the golden holds no why for 0003 attempts 1 and 2 or 0002 attempt 1: it is not a 1.4 logbook")
    need(timeline_openers(t3) == [("gates", "0003", "1"), ("rework", "0003", "1"), ("gates", "0003", "2")],
         f"0003's timeline openers are {timeline_openers(t3)}, want gates 1, rework (opens 1), gates 2")
    need(timeline_openers(t2) == [], "0002's timeline has openers")
    now = "Waiting for the dev-worker: attempt 3 of 4"
    first, second, old = why_expect(book, t3, 1, now), why_expect(book, t3, 2, now), why_expect(book, t2, 1, now)
    need(first["sast"] == {"rows": [["B602", "README.md", "7"], ["B105", "README.md", "9"]], "withheld": []} and first["left"] == "3 of 4 attempts left"
         and first["next"] == "sent back to the dev-worker: attempt 2", f"attempt 1's expectation is {first}")
    need(second["sast"] is None and second["left"] == "2 of 4 attempts left" and second["next"] == now and len(second["details"]) == 2,
         f"attempt 2's expectation is {second}")
    need(old["details_withheld"] == [WHY_WITHHELD.format(1)] and old["details"] == [], f"0002's expectation is {old}")

    def good(exp):
        return {"count": 1, "open": True, "modal": True, "inside": True, "close": True, "card_back_open": False, "line": exp["line"],
                "gate": f"{exp['gate'] or ''} {exp['judge']}", "details": list(exp["details"]), "details_withheld": list(exp["details_withheld"]),
                "sast": None if exp["sast"] is None else {"rows": [list(r) for r in exp["sast"]["rows"]], "withheld": list(exp["sast"]["withheld"])},
                "attempt": exp["attempt"], "left": exp["left"], "next": "Next: " + exp["next"], "active": None}
    for exp in (first, second, old):
        need(not why_problems(good(exp), exp), f"a good panel is refused: {why_problems(good(exp), exp)}")
    for what, change in (("another line", {"line": "NO-GO: x"}), ("no details", {"details": []}), ("an extra detail", {"details": ["a", "b", "c"]}),
                         ("a withheld nobody asked for", {"details_withheld": ["withheld"]}), ("no sast table", {"sast": None}),
                         ("a sast row changed", {"sast": {"rows": [["B602", "README.md", "8"], ["B105", "README.md", "9"]], "withheld": []}}),
                         ("another attempt", {"attempt": "attempt 3"}), ("no attempts left", {"left": None}), ("another count left", {"left": "1 of 4 attempts left"}),
                         ("another next move", {"next": "nothing"}), ("the dialog closed", {"open": False}), ("a second dialog", {"count": 2}),
                         ("a non-modal dialog", {"modal": False}), ("the focus outside", {"inside": False}), ("no close button", {"close": False}),
                         ("the card's back opened too", {"card_back_open": True}), ("no gate named", {"gate": ""})):
        need(why_problems({**good(first), **change}, first), f"a panel with {what} is accepted for attempt 1")
    need(why_problems({**good(second), "sast": {"rows": [], "withheld": []}}, second), "a sast table is accepted where the record has no sast list")
    need(why_problems({**good(old), "details": ["FAILED tests/test_w.py::test_join"], "details_withheld": []}, old), "shown details are accepted where they are withheld")
    row = {"kind": "li", "gate": "test", "verdict": "NO-GO", "why": True, "role": "button", "tabindex": "0", "ticket": "0003", "attempt": "2"}
    need(not net_opener_problems([row, {**row, "verdict": "GO", "why": False}], "0003"), "good network openers are refused")
    need(net_opener_problems([{**row, "why": False}], "0003"), "a NO-GO line with no opener is accepted")
    need(net_opener_problems([{**row, "verdict": "GO"}], "0003"), "an opener on a GO line is accepted")
    need(net_opener_problems([{**row, "role": None}], "0003") and net_opener_problems([{**row, "tabindex": None}], "0003")
         and net_opener_problems([{**row, "ticket": "0001"}], "0003") and net_opener_problems([{**row, "attempt": None}], "0003"),
         "an opener without its role, its tabindex, its ticket or its attempt is accepted")


# --- ab. the human gate on the card (docs/adr/0079 §3, §4, §5) ------------------------------------
# Written from docs/adr/0079 and the DOM contract the task names, not from console/index.html.

HELD_ID = "0002"
DRAG_NAMES = ["drag", "dragstart", "dragend", "dragenter", "dragover", "dragleave", "drop"]
# Records every drag or drop listener registered with addEventListener, with the object it was put on.
RECORD_DRAG = """(() => { window.__dragl = []; const orig = EventTarget.prototype.addEventListener;
  EventTarget.prototype.addEventListener = function (type, ...rest) {
    if (/^(drag|drop)/.test(String(type))) window.__dragl.push({type: String(type), target: this});
    return orig.call(this, type, ...rest); }; })();"""
# Every element with a draggable attribute, every one with an on-drag/drop property or attribute, every
# registered drag or drop listener: what each is, by id, card and data-launch.
DRAG_SCAN_JS = """() => {
  const names = %s;
  const desc = (e) => (e && e.nodeType === 1 ? {tag: e.tagName.toLowerCase(), id: e.id || null,
    card: e.classList.contains('card') ? (e.dataset.id || null) : null, launch: e.dataset.launch || null} : {tag: String(e), id: null, card: null, launch: null});
  const draggable = [], handlers = [];
  for (const e of document.querySelectorAll('*')) {
    if (e.hasAttribute('draggable')) draggable.push({...desc(e), value: e.getAttribute('draggable')});
    if (names.some((n) => e['on' + n] || e.hasAttribute('on' + n))) handlers.push(desc(e));
  }
  return {draggable, handlers, listeners: (window.__dragl || []).map((r) => ({type: r.type, ...desc(r.target)}))};
}""" % json.dumps(DRAG_NAMES)


def drag_scan_problems(scan, version=None):
    """Why a page's drag surface is wrong. VERSION None: any draggable, drag handler or drag listener is a
    problem. Else (ADR 0079 §3): `draggable="true"` only on the card HELD_ID with data-launch VERSION, and drag
    or drop handlers and listeners only on that card and on #drop-promote and #drop-rollback."""
    def card(d):
        return version is not None and d["card"] == HELD_ID and d["launch"] == version

    def target(d):
        return version is not None and d["id"] in ("drop-promote", "drop-rollback") and d["tag"] == "button"

    bad = []
    for d in scan["draggable"]:
        if not (card(d) and d["value"] == "true"):
            bad.append(f"draggable={d['value']!r} on {d}")
    for kind in ("handlers", "listeners"):
        for d in scan[kind]:
            if not (card(d) or target(d)):
                bad.append(f"a drag or drop {kind[:-1]} on {d}" + (f" ({d['type']})" if "type" in d else ""))
    return bad


def launch_book(held):
    """The derived logbook of derive() (0002 carries the held record's version) where 0002 also has a ci with a
    risk level and gate lines, copied from 0010's, so the panel's #lc-risk and #lc-gates have something to show."""
    book = json.loads(json.dumps(held))
    two = next(t for t in book["tickets"] if t["id"] == HELD_ID)
    ten = next(t for t in book["tickets"] if t["id"] == "0010")
    need(ten["ci"] and ten["ci"].get("risk_level") and ten["ci"].get("gates"), "ab: ticket 0010 has no ci with a risk level and gates to copy")
    two["ci"] = json.loads(json.dumps(ten["ci"]))
    return book


def launch_tab(browser, bases, book, sent, dialogs=None, size=DESKTOP, scheme="light"):
    """A LIVE console SIMULATED in the browser (as o does): page.route answers /v1/console.json with the real
    answer turned live and able to launch, /v1/logbook.json with BOOK, and /v1/go-for-launch with promote's line
    for the answer posted, recording each body in SENT. Window.confirm and friends are recorded in DIALOGS."""
    real = json.loads(urllib.request.urlopen(bases["golden"] + "/v1/console.json", timeout=5).read())
    live = {**real, "mode": "live", "read_at": READ_AT, "can_launch": True, "reason": None}
    ctx = browser.new_context(viewport=size, color_scheme=scheme)
    ctx.add_init_script(RECORD_DRAG)
    tab = Tab(ctx, bases["golden"])
    if dialogs is not None:
        tab.page.on("dialog", lambda d: (dialogs.append(f"{d.type}: {d.message}"), d.dismiss()))

    def console_route(route):
        route.fulfill(status=200, content_type="application/json", headers={"Cache-Control": "no-store"}, body=json.dumps(live))

    def logbook_route(route):
        # As the server does (ADR 0059 §1): the same bytes under the same ETag answer 304, so a poll redraws nothing.
        if route.request.headers.get("if-none-match") == '"launch"':
            route.fulfill(status=304, headers={"ETag": '"launch"'})
        else:
            route.fulfill(status=200, content_type="application/json", headers={"Cache-Control": "no-store", "ETag": '"launch"'}, body=json.dumps(book))

    def go_route(route):
        body = json.loads(route.request.post_data or "{}")
        sent.append(body)
        line = "GO: go-for-launch" if body.get("answer") == "GO" else "NO-GO: go-for-launch — human said NO-GO"
        route.fulfill(status=200, content_type="application/json", body=json.dumps({"line": line, "exit": 0 if body.get("answer") == "GO" else 1}))

    tab.page.route("**/v1/console.json", console_route)
    tab.page.route("**/v1/logbook.json", logbook_route)
    tab.page.route("**/v1/go-for-launch", go_route)
    return ctx, tab


LC_JS = """() => {
  const d = document.querySelector('dialog#launch-confirm');
  const txt = (n) => (n ? n.textContent.replace(/\\s+/g, ' ').trim() : null);
  const q = (s) => (d ? d.querySelector(s) : null);
  const rows = (s) => (d ? [...d.querySelectorAll(s + ' tr')].filter((r) => r.querySelector('td')).map(txt) : []);
  const a = document.activeElement;
  const box = q('textarea#lc-reason'), ok = q('button#lc-confirm');
  return {count: document.querySelectorAll('dialog#launch-confirm').length, open: !!d && d.open, modal: !!d && d.matches(':modal'),
    close: !!q('button.close'), brief: txt(q('#lc-brief')), thresholds: rows('#lc-thresholds'), stages: rows('#lc-stages'),
    risk: txt(q('#lc-risk')), gates: txt(q('#lc-gates')), gate_items: d ? [...d.querySelectorAll('#lc-gates li')].map(txt) : [],
    has_reason: !!box, confirm: !!ok, confirm_disabled: ok ? ok.disabled : null, text: txt(d),
    active: a ? a.id : null, inside: !!d && d.contains(a), others: document.querySelectorAll('dialog#launch-confirm, dialog.launch-confirm').length};
}"""
LC_OPEN_JS = "() => { const d = document.querySelector('dialog#launch-confirm'); return !!d && d.open; }"
LC_CLOSED_JS = "() => { const d = document.querySelector('dialog#launch-confirm'); return !d || !d.open; }"


def norm_text(text):
    return " ".join(str(text).split())


def lc_problems(info, book):
    """Why the panel does not hold what the decision rests on, worked out from the logbook BOOK."""
    bad = []
    L, rec = book["launch"], book["launch"]["record"]
    two = next(t for t in book["tickets"] if t["id"] == HELD_ID)
    if info["count"] != 1:
        bad.append(f"{info['count']} dialog#launch-confirm in the page, want 1")
    if not info["open"] or not info["modal"]:
        bad.append(f"the panel is open={info['open']}, modal={info['modal']}; want a modal dialog")
    if not info["close"]:
        bad.append("the panel has no button.close")
    brief = L["brief"]
    if norm_text(brief["text"]) not in (info["brief"] or ""):
        bad.append(f"#lc-brief does not hold the brief's text ({(info['brief'] or '')[:80]!r})")
    if brief["author"] not in (info["brief"] or "") or brief["sha256"] not in (info["brief"] or ""):
        bad.append("#lc-brief does not name the brief's author and sha256")
    verify = [t for t in book["thresholds"] if t["judge"] == "verify"]
    if not verify:
        bad.append("the logbook has no verify threshold: the check cannot work")
    if len(info["thresholds"]) != len(verify):
        bad.append(f"#lc-thresholds has {len(info['thresholds'])} data row(s), want {len(verify)} (the thresholds judged by verify)")
    else:
        for row, t in zip(info["thresholds"], verify):
            want = [t["key"], str(t["value"])] + ([t["provenance"]["text"]] if t.get("provenance") else [])
            miss = [w for w in want if w not in row]
            if miss:
                bad.append(f"the #lc-thresholds row for {t['key']} lacks {miss}: {row!r}")
    if len(info["stages"]) != len(rec["stages"]):
        bad.append(f"#lc-stages has {len(info['stages'])} data row(s), want {len(rec['stages'])} (every stage of the record)")
    else:
        for row, s in zip(info["stages"], rec["stages"]):
            want = [str(s["pct"]), s["verdict"]] + list(s["numbers"])
            miss = [w for w in want if w not in row]
            if miss:
                bad.append(f"the #lc-stages row for {s['pct']}% lacks {miss}: {row!r}")
    if two["ci"]["risk_level"] not in (info["risk"] or ""):
        bad.append(f"#lc-risk says {info['risk']!r}, want {two['ci']['risk_level']!r}")
    gate_text = info["gates"] or ""
    miss = [g["line"] for g in two["ci"]["gates"] if g["line"] not in gate_text]
    if miss:
        bad.append(f"#lc-gates lacks the gate line(s) {miss}")
    if not info["has_reason"] or not info["confirm"]:
        bad.append("the panel has no textarea#lc-reason or no button#lc-confirm")
    return bad


def drag_card(tab, card, target, **kw):
    """Playwright's drag_to, from a viewport that shows both CARD and TARGET: the card's bottom on the
    viewport's, so the target above it stays in view. A scroll in the middle of a native drag ends it
    before dragstart, and how far the page scrolls to show the card depends on how tall the board is."""
    tab.page.evaluate("(sel) => document.querySelector(sel).scrollIntoView({block: 'end'})", card)
    tab.page.wait_for_timeout(100)
    tab.page.locator(card).drag_to(tab.page.locator(target), **kw)


def lc_open(tab, what):
    tab.wait(LC_OPEN_JS, None, f"ab, {what}: dialog#launch-confirm never opened")
    tab.page.wait_for_timeout(300)
    return tab.page.evaluate(LC_JS)


def lc_closed(tab, what):
    tab.wait(LC_CLOSED_JS, None, f"ab, {what}: dialog#launch-confirm never closed")
    tab.page.wait_for_timeout(150)


def self_checks_launch(book):
    rec = book["launch"]["record"]
    version = rec["version"]
    card = {"tag": "div", "id": None, "card": HELD_ID, "launch": version, "value": "true"}
    target = {"tag": "button", "id": "drop-rollback", "card": None, "launch": None}
    good = {"draggable": [card], "handlers": [{**card}, {**target}], "listeners": [{**target, "type": "drop"}]}
    need(not drag_scan_problems(good, version), "ab: the held card and its targets are refused")
    need(drag_scan_problems(good, None), "ab: a page with a draggable card is accepted where none may drag")
    other = {**card, "card": "0009"}
    need(drag_scan_problems({**good, "draggable": [card, other]}, version), "ab: a second draggable card is accepted")
    need(drag_scan_problems({**good, "draggable": [{**card, "launch": None}]}, version), "ab: a draggable card with no data-launch is accepted")
    need(drag_scan_problems({**good, "draggable": [{**card, "value": "false"}]}, version), "ab: a draggable that is not 'true' is accepted")
    need(drag_scan_problems({**good, "handlers": [{**other}]}, version), "ab: a drag handler on another card is accepted")
    need(drag_scan_problems({**good, "listeners": [{"tag": "[object Window]", "id": None, "card": None, "launch": None, "type": "drop"}]}, version),
         "ab: a drop listener on the window is accepted")
    need(drag_scan_problems({**good, "listeners": [{**target, "id": "somewhere-else", "type": "dragover"}]}, version),
         "ab: a dragover listener on another button is accepted")
    # The panel's comparison refuses a panel that lacks what it must hold.
    two = next(t for t in book["tickets"] if t["id"] == HELD_ID)
    verify = [t for t in book["thresholds"] if t["judge"] == "verify"]
    info = {"count": 1, "open": True, "modal": True, "close": True,
            "brief": norm_text(book["launch"]["brief"]["text"]) + " " + book["launch"]["brief"]["author"] + " " + book["launch"]["brief"]["sha256"],
            "thresholds": [" ".join([t["key"], str(t["value"])] + ([t["provenance"]["text"]] if t.get("provenance") else [])) for t in verify],
            "stages": [" ".join([str(s["pct"]), s["verdict"]] + list(s["numbers"])) for s in rec["stages"]],
            "risk": two["ci"]["risk_level"], "gates": " ".join(g["line"] for g in two["ci"]["gates"]), "has_reason": True, "confirm": True}
    need(not lc_problems(info, book), f"ab: a good panel is refused: {lc_problems(info, book)[:1]}")
    for what, change in (("no brief", {"brief": ""}), ("no threshold rows", {"thresholds": []}), ("a missing stage", {"stages": info["stages"][:1]}),
                         ("no risk", {"risk": ""}), ("no gate lines", {"gates": ""}), ("a non-modal panel", {"modal": False}),
                         ("no reason box", {"has_reason": False}), ("two panels", {"count": 2})):
        need(lc_problems({**info, **change}, book), f"ab: a panel with {what} is accepted")


def ab_launch(browser, bases, golden, books):
    """ADR 0079 §3-§5: the one card that drags, the panel its drop and the launch screen's buttons open, and what is
    sent only when it is confirmed."""
    held = books["held"]
    book = launch_book(held)
    rec = book["launch"]["record"]
    version = rec["version"]
    self_checks_launch(book)
    need(version == golden["launch"]["record"]["version"] and book["launch"]["pressable"], "ab: the derived logbook has no pressable held record")
    # 1. Over the golden, where the pressable record 0.5.0-d has no ticket: nothing drags, no target is shown.
    ctx = browser.new_context(viewport=DESKTOP)
    ctx.add_init_script(RECORD_DRAG)
    tab = Tab(ctx, bases["golden"])
    draw_kanban(tab, "ab, the golden")
    tab.page.wait_for_timeout(300)
    need(tab.page.locator(".card[draggable]").count() == 0, "ab, the golden: a card is draggable although the held release has no ticket")
    need(tab.page.locator("#drop-promote, #drop-rollback").count() == 0, "ab, the golden: the drop targets are shown with no card to drop")
    bad = drag_scan_problems(tab.page.evaluate(DRAG_SCAN_JS))
    need(not bad, f"ab, the golden: {bad[0] if bad else ''}", *bad)
    tab.audit("ab, the golden")
    ctx.close()
    # 2. Over the derived logbook, served live: exactly one card drags, with two targets.
    sent = []
    ctx, tab = launch_tab(browser, bases, book, sent)
    draw_kanban(tab, "ab")
    tab.wait("() => document.querySelectorAll('.card[draggable=\"true\"]').length > 0", None, "ab: no .card[draggable=true] for the held release")
    tab.page.wait_for_timeout(300)
    cards = tab.page.evaluate("() => [...document.querySelectorAll('.card[draggable=\"true\"]')].map((c) => [c.dataset.id, c.dataset.launch])")
    need(cards == [[HELD_ID, version]], f"ab: the draggable cards are {cards}, want exactly [[{HELD_ID!r}, {version!r}]]")
    scan = tab.page.evaluate(DRAG_SCAN_JS)
    bad = drag_scan_problems(scan, version)
    need(not bad and len(scan["draggable"]) == 1, f"ab: {bad[0] if bad else 'draggable elements: ' + str(scan['draggable'])}", *bad)
    for sel in ("#launch-drop button#drop-promote", "#launch-drop button#drop-rollback"):
        need(tab.page.locator(sel).count() == 1, f"ab: {sel} is not in the page exactly once")
    # 3. The drag onto Rollback opens the panel and sends nothing.
    drag_card(tab, f".card[data-id='{HELD_ID}']", "#drop-rollback")
    info = lc_open(tab, "the drag onto Rollback")
    bad = lc_problems(info, book)
    need(not bad, f"ab, the drag: {bad[0] if bad else ''}", *bad)
    need(not sent and not tab.posts, f"ab, the drag: the drop sent {sent or tab.posts} before the confirmation")
    need(info["confirm_disabled"] is True, "ab, the drag: #lc-confirm is enabled with no reason for a rollback")
    tab.page.fill("textarea#lc-reason", "   ")
    tab.page.wait_for_timeout(150)
    need(tab.page.is_disabled("button#lc-confirm"), "ab, the drag: #lc-confirm is enabled with a blank reason for a rollback")
    reason = "p99 is too close to the limit"
    tab.page.fill("textarea#lc-reason", reason)
    tab.page.wait_for_timeout(150)
    need(tab.page.is_enabled("button#lc-confirm"), "ab, the drag: #lc-confirm is still disabled with a reason typed")
    need(not sent and not tab.posts, f"ab, the drag: typing the reason sent {sent or tab.posts}")
    tab.page.click("button#lc-confirm")
    tab.page.wait_for_timeout(500)
    need(len(sent) == 1, f"ab, the drag: confirming sent {len(sent)} request(s), want exactly 1")
    want = {"answer": "NO-GO", "version": version, "held_at": rec["held_at"], "brief_sha256": book["launch"]["brief"]["sha256"], "reason": reason}
    need({k: sent[0].get(k) for k in want} == want, f"ab, the drag: the POST body is {sent[0]}, want {want}")
    need("NO-GO: go-for-launch — human said NO-GO" in tab.page.evaluate(LC_JS)["text"], "ab, the drag: the panel does not show promote's answer line")
    tab.audit("ab, the drag", allow=("/v1/go-for-launch",))
    ctx.close()
    # 4. The keyboard alternative: Tab to #drop-promote, Enter. A promotion needs no reason.
    sent = []
    ctx, tab = launch_tab(browser, bases, book, sent)
    draw_kanban(tab, "ab, the keyboard")
    wait_for(tab, "button#drop-promote", "ab, the keyboard")
    tab.page.wait_for_timeout(300)
    tab.page.focus("button#drop-promote")
    tab.page.keyboard.press("Enter")
    info = lc_open(tab, "Enter on Promote")
    bad = lc_problems(info, book)
    need(not bad, f"ab, Enter on Promote: {bad[0] if bad else ''}", *bad)
    need(info["confirm_disabled"] is False, "ab, Enter on Promote: #lc-confirm is disabled with an empty reason for a promotion")
    need(not sent and not tab.posts, f"ab, Enter on Promote: the keypress sent {sent or tab.posts}")
    tab.page.click("button#lc-confirm")
    tab.page.wait_for_timeout(500)
    need(len(sent) == 1 and sent[0].get("answer") == "GO" and sent[0].get("version") == version and sent[0].get("reason") in (None, ""),
         f"ab, Enter on Promote: the POSTs are {sent}, want one GO for {version} with no reason")
    tab.audit("ab, Enter on Promote", allow=("/v1/go-for-launch",))
    ctx.close()
    # 5. Esc and button.close close the panel and the focus returns to the opener; nothing is sent. The Rollback
    # target needs a reason, so its panel opens with the confirmation disabled.
    sent = []
    ctx, tab = launch_tab(browser, bases, book, sent)
    draw_kanban(tab, "ab, closing")
    wait_for(tab, "button#drop-rollback", "ab, closing")
    tab.page.wait_for_timeout(300)
    for target, how in (("#drop-rollback", "Escape"), ("#drop-rollback", "button.close"), ("#drop-promote", "Escape"), ("#drop-promote", "button.close")):
        tab.page.focus(target)
        tab.page.keyboard.press("Enter")
        info = lc_open(tab, f"{target}, {how}")
        need(info["inside"], f"ab, {target}: the focus is not inside the panel when it opens")
        need(info["confirm_disabled"] is (target == "#drop-rollback"),
             f"ab, {target}: #lc-confirm disabled is {info['confirm_disabled']}, want {target == '#drop-rollback'}")
        if how == "Escape":
            tab.page.keyboard.press("Escape")
        else:
            tab.page.click("dialog#launch-confirm button.close")
        lc_closed(tab, f"{target}, {how}")
        active = tab.page.evaluate("document.activeElement && document.activeElement.id")
        need(active == target[1:], f"ab, {target}, closed by {how}: the focus is on {active!r}, want it back on {target}")
    need(not sent and not tab.posts, f"ab, closing: closing the panel sent {sent or tab.posts}")
    tab.audit("ab, closing")
    ctx.close()
    # 6. The launch screen's buttons open the same panel, and window.confirm is never called.
    sent, dialogs = [], []
    ctx, tab = launch_tab(browser, bases, book, sent, dialogs)
    tab.load("#launch")
    wait_for(tab, "#launch-go", "ab, the launch screen")
    tab.page.wait_for_timeout(300)
    for button, how, need_reason in (("#launch-go", "Escape", False), ("#launch-nogo", "button.close", True)):
        tab.page.click(button)
        info = lc_open(tab, f"the launch screen's {button}")
        bad = lc_problems(info, book)
        need(not bad, f"ab, {button}: {bad[0] if bad else ''}", *bad)
        need(info["confirm_disabled"] is need_reason, f"ab, {button}: #lc-confirm disabled is {info['confirm_disabled']}, want {need_reason}")
        if how == "Escape":
            tab.page.keyboard.press("Escape")
        else:
            tab.page.click("dialog#launch-confirm button.close")
        lc_closed(tab, f"{button}, {how}")
        active = tab.page.evaluate("document.activeElement && document.activeElement.id")
        need(active == button[1:], f"ab, {button}, closed by {how}: the focus is on {active!r}, want it back on {button}")
    need(not dialogs, f"ab: the launch screen called window dialogs: {dialogs}")
    need(not sent and not tab.posts, f"ab, the launch screen: opening and closing the panel sent {sent or tab.posts}")
    tab.audit("ab, the launch screen")
    ctx.close()


# --- ac. the live canary (docs/adr/0080 §5) ----------------------------------------------------------
# Written from docs/adr/0080 and the selectors it names (section#canary, .canary-stage[data-pct],
# [data-query], data-within, [data-running], #canary-rollback, data-decided), not from console/index.html.
# The golden's record and the records derived here are the only inputs; every expectation is worked out
# from the stages' own fields.

CANARY_JS = """() => {
  const txt = (n) => (n ? n.textContent.replace(/\\s+/g, ' ').trim() : null);
  const sec = [...document.querySelectorAll('section#canary')];
  const s = sec[0] || null;
  const rows = s ? [...s.querySelectorAll('.canary-stage')].map((r) => ({
    pct: r.getAttribute('data-pct'), running: r.hasAttribute('data-running'), decided: r.hasAttribute('data-decided'), text: txt(r),
    cells: [...r.querySelectorAll('[data-query]')].map((c) => {
      const w = c.hasAttribute('data-within') ? c : c.querySelector('[data-within]');
      return {query: c.getAttribute('data-query'), within: w ? w.getAttribute('data-within') : null, text: txt(c)};
    }),
    within_elsewhere: [...r.querySelectorAll('[data-within]')].map((w) => {
      const q = w.closest('[data-query]'); return q ? q.getAttribute('data-query') : null; })})) : [];
  const main = document.querySelector('main');
  const firstBlock = main ? [...main.querySelectorAll('section, .panel, h2')].find((e) => e.id !== 'canary' && !e.closest('#canary')) : null;
  const before = !!(s && firstBlock && (s.compareDocumentPosition(firstBlock) & Node.DOCUMENT_POSITION_FOLLOWING));
  const rb = [...document.querySelectorAll('#canary-rollback')];
  return {sections: sec.length, rows, rollback: rb.length, rollback_text: rb.length ? txt(rb[0]) : null,
    rollback_inside: rb.every((e) => !!e.closest('section#canary')), before_every_other_block: before || (!!s && !firstBlock), text: txt(s)};
}"""

CANARY_FLOAT = re.compile(r"-?\d+(?:\.\d+)?")


def canary_numbers(text):
    return [float(x) for x in CANARY_FLOAT.findall(text or "")]


def canary_hms(stamp):
    return stamp[11:19]


def canary_stage_problems(row, stage, decided=False):
    """Why a drawn row is not the record's STAGE (ADR 0080 §5): the percentage, the verdict, when it started and when
    it was judged, and for each slo entry of error_rate or latency_p95 the four numbers and data-within by delta <= max_delta."""
    bad = []
    if row["pct"] != str(stage["pct"]):
        bad.append(f"the row's data-pct is {row['pct']!r}, want {stage['pct']}")
    if row["running"]:
        bad.append("a recorded stage is drawn as the running one")
    if row["decided"] != decided:
        bad.append(f"data-decided is {row['decided']}, want {decided}")
    if norm_text(stage["verdict"]) not in row["text"]:
        bad.append(f"the verdict {stage['verdict']!r} is not in the row's text {row['text']!r}")
    for key in ("started_at", "judged_at"):
        if stage.get(key) and canary_hms(stage[key]) not in row["text"]:
            bad.append(f"{key} {stage[key]} (time {canary_hms(stage[key])}) is not in the row's text {row['text']!r}")
    for slo in stage.get("slo") or []:
        if slo["query"] not in ("error_rate", "latency_p95"):
            continue
        cells = [c for c in row["cells"] if c["query"] == slo["query"]]
        if len(cells) != 1:
            bad.append(f"{len(cells)} [data-query={slo['query']!r}] cells in the row, want 1")
            continue
        cell = cells[0]
        want = None if slo["delta"] is None or slo["max_delta"] is None else ("true" if slo["delta"] <= slo["max_delta"] else "false")
        if want is not None and cell["within"] != want:
            bad.append(f"{slo['query']}: data-within is {cell['within']!r}, want {want!r} (delta {slo['delta']}, max {slo['max_delta']})")
        shown = canary_numbers(cell["text"])
        for key in ("canary", "stable", "delta", "max_delta"):
            if slo[key] is not None and not any(abs(x - slo[key]) < 1e-9 for x in shown):
                bad.append(f"{slo['query']}: {key} {slo[key]} is not among the numbers {shown} of the cell {cell['text']!r}")
    stray = [q for q in row["within_elsewhere"] if q not in ("error_rate", "latency_p95")]
    if stray:
        bad.append(f"data-within outside the error_rate and latency_p95 cells: {stray}")
    return bad


def canary_left_problems(row, pct, left=None, judge_after_s=None):
    """The running row (ADR 0080 §5): the running percentage, and in live mode LEFT whole seconds (as a number of its
    own, never negative); in a snapshot 'judged after <judge_after_s> s'."""
    bad = []
    if not row["running"] or row["pct"] != str(pct):
        bad.append(f"the running row is {row['pct']!r}/{row['running']}, want data-pct {pct} and data-running")
    text = row["text"]
    if left is not None:
        if not re.search(r"(?<![\d:.\-])%d(?![\d:.])" % left, text):
            bad.append(f"{left} seconds left is not in the running row's text {text!r}")
        if re.search(r"(?<![\w])-\s?\d+(?:\.\d+)?\s*s\b", text):
            bad.append(f"the running row shows a negative time left: {text!r}")
        if re.search(r"judged after", text):
            bad.append(f"the live running row says 'judged after' ({text!r}), which is the snapshot's words")
    else:
        if f"judged after {judge_after_s} s" not in text:
            bad.append(f"the snapshot's running row does not say 'judged after {judge_after_s} s': {text!r}")
    return bad


def self_checks_canary():
    stage = {"pct": 25, "verdict": "NO-GO: launchpad — 25%: error_rate 0.050 → rolled back", "started_at": "2026-11-12T08:00:00Z",
             "judged_at": "2026-11-12T08:01:00Z",
             "slo": [{"query": "error_rate", "canary": 0.05, "stable": 0.0, "delta": 0.05, "max_delta": 0.01}]}
    row = {"pct": "25", "running": False, "decided": True, "text": stage["verdict"] + " 08:00:00 08:01:00",
           "cells": [{"query": "error_rate", "within": "false", "text": "canary 0.050 stable 0.000 Δ 0.050 max 0.01"}], "within_elsewhere": ["error_rate"]}
    need(not canary_stage_problems(row, stage, True), f"ac: a good row is refused: {canary_stage_problems(row, stage, True)}")
    for what, change, decided in (("the wrong pct", {"pct": "5"}, True), ("data-within true on a delta over its max", {"cells": [{**row["cells"][0], "within": "true"}]}, True),
                                  ("no data-within", {"cells": [{**row["cells"][0], "within": None}]}, True),
                                  ("no verdict", {"text": "08:00:00 08:01:00"}, True), ("no judged_at", {"text": stage["verdict"] + " 08:00:00"}, True),
                                  ("a missing max_delta", {"cells": [{**row["cells"][0], "text": "canary 0.050 stable 0.000 Δ 0.050"}]}, True),
                                  ("no cell", {"cells": []}, True), ("data-within on traffic", {"within_elsewhere": ["traffic"]}, True),
                                  ("the running flag", {"running": True}, True), ("data-decided where not wanted", {}, False)):
        need(canary_stage_problems({**row, **change}, stage, decided), f"ac: a row with {what} is accepted")
    need(canary_stage_problems({**row, "decided": False}, stage, True), "ac: a deciding stage without data-decided is accepted")
    run = {"pct": "25", "running": True, "decided": False, "text": "25% running 08:09:30 53 s left", "cells": [], "within_elsewhere": []}
    need(not canary_left_problems(run, 25, left=53), f"ac: a good running row is refused: {canary_left_problems(run, 25, left=53)}")
    for what, row2, kw in (("another time left", run, {"left": 54}), ("a negative time left", {**run, "text": "25% running -5 s left"}, {"left": 0}),
                           ("not running", {**run, "running": False}, {"left": 53}), ("another pct", {**run, "pct": "5"}, {"left": 53}),
                           ("the snapshot's words live", {**run, "text": run["text"] + " judged after 90 s"}, {"left": 53}),
                           ("no snapshot words", run, {"judge_after_s": 90})):
        need(canary_left_problems(row2, 25, **kw), f"ac: a running row with {what} is accepted")
    need(not canary_left_problems({**run, "text": "25% judged after 90 s"}, 25, judge_after_s=90), "ac: a good snapshot row is refused")


def canary_book(golden, record):
    book = json.loads(json.dumps(golden))
    book["launch"]["record"] = record
    book["launch"]["pressable"] = False
    book["launch"]["disabled_reason"] = f"release {record['version']} is {record['verdict']}"
    return book


def canary_tab(browser, bases, book, live):
    """The golden's console, the logbook BOOK served by page.route; LIVE is a dict {'read_at': ...} (a LIVE console
    SIMULATED as o does, console.json answered with mode live and that read_at, which the test may change) or None
    (the snapshot server's own console.json, which has no read_at)."""
    ctx = browser.new_context(viewport=DESKTOP)
    tab = Tab(ctx, bases["golden"])
    if live is not None:
        real = json.loads(urllib.request.urlopen(bases["golden"] + "/v1/console.json", timeout=5).read())
        tab.page.route("**/v1/console.json", lambda route: route.fulfill(
            status=200, content_type="application/json", headers={"Cache-Control": "no-store"},
            body=json.dumps({**real, "mode": "live", "read_at": live["read_at"]})))
    tab.page.route("**/v1/logbook.json", lambda route: route.fulfill(
        status=200, content_type="application/json", headers={"Cache-Control": "no-store"}, body=json.dumps(book)))
    return ctx, tab


def canary_info(tab, hash_, what):
    tab.load(hash_)
    wait_for(tab, "section#canary", what)
    tab.page.wait_for_timeout(300)
    return tab.page.evaluate(CANARY_JS)


def canary_running_row(tab):
    return next((r for r in tab.page.evaluate(CANARY_JS)["rows"] if r["running"]), None)


def ac_canary(browser, bases, golden):
    """ADR 0080 §5: over the golden the held record's stages, one row each, with data-within by delta <= max_delta, no
    running row, no rollback banner; over derived records the running row and its time left against the console's
    read_at, the overview's section at the top only while in progress, and the rollback with its reason and the
    deciding stage."""
    self_checks_canary()
    rec = golden["launch"]["record"]
    need(rec["verdict"] == "held" and len(rec["stages"]) >= 2 and all(st.get("slo") and st.get("judged_at") for st in rec["stages"]),
         "ac: the golden's launch record is not a held one with two stages that carry slo and judged_at")
    # 1. The golden: a held record.
    ctx = browser.new_context(viewport=DESKTOP)
    tab = Tab(ctx, bases["golden"])
    info = canary_info(tab, "#launch", "ac, the golden")
    need(info["sections"] == 1, f"ac, the golden: {info['sections']} section#canary on #launch, want 1")
    rows = [r for r in info["rows"] if not r["running"]]
    need(len(rows) == len(rec["stages"]) and len(info["rows"]) == len(rows),
         f"ac, the golden: {len(info['rows'])} .canary-stage rows ({len(rows)} not running), want {len(rec['stages'])} and no running row")
    need(all(r["pct"] is not None for r in info["rows"]), "ac, the golden: a .canary-stage row has no data-pct")
    for row, stage in zip(rows, rec["stages"]):
        bad = canary_stage_problems(row, stage, decided=False)
        need(not bad, f"ac, the golden, stage {stage['pct']}%: {bad[0] if bad else ''}", *bad)
        need(any(c["query"] == "error_rate" and c["within"] == "true" for c in row["cells"]),
             f"ac, the golden, stage {stage['pct']}%: no [data-query=error_rate] cell with data-within=true")
    need(not tab.page.locator("section#canary [data-running]").count(), "ac, the golden: a [data-running] row on a held record")
    need(info["rollback"] == 0, "ac, the golden: #canary-rollback on a held record")
    tab.page.goto(bases["golden"] + "/#overview")
    tab.page.wait_for_selector("#your-turn", timeout=TIMEOUT_MS)
    tab.page.wait_for_timeout(300)
    need(tab.page.locator("main section#canary").count() == 0, "ac, the golden: the overview shows section#canary on a record that is not in progress")
    tab.audit("ac, the golden")
    ctx.close()
    # 2. In progress, live, against read_at.
    first = rec["stages"][0]
    running = {"pct": 25, "started_at": "2026-11-12T08:09:30Z", "judge_after_s": 90}
    inprog = {"version": rec["version"], "stable": rec["stable"], "image": rec["image"], "stages": [first], "verdict": "in-progress",
              "held_at": None, "reason": None, "running": running}
    book = canary_book(golden, inprog)
    live = {"read_at": "2026-11-12T08:10:07Z"}  # 37 s into 90: 53 left
    ctx, tab = canary_tab(browser, bases, book, live)
    info = canary_info(tab, "#launch", "ac, in progress")
    need(info["sections"] == 1, f"ac, in progress: {info['sections']} section#canary on #launch, want 1")
    done = [r for r in info["rows"] if not r["running"]]
    runs = [r for r in info["rows"] if r["running"]]
    need(len(done) == 1 and len(runs) == 1, f"ac, in progress: {len(done)} stage rows and {len(runs)} running rows, want 1 and 1")
    bad = canary_stage_problems(done[0], first, decided=False)
    need(not bad, f"ac, in progress, the recorded stage: {bad[0] if bad else ''}", *bad)
    bad = canary_left_problems(runs[0], 25, left=53)
    need(not bad, f"ac, in progress, read_at {live['read_at']}: {bad[0] if bad else ''}", *bad)
    need(info["rollback"] == 0, "ac, in progress: #canary-rollback while the record is in progress")
    # The next poll carries a later read_at: the time left follows the server's clock, not the browser's.
    for read_at, left in (("2026-11-12T08:10:27Z", 33), ("2026-11-12T08:12:00Z", 0)):
        live["read_at"] = read_at
        row = None
        for _ in range(40):  # the page polls every 2 s (ADR 0047 §4)
            tab.page.wait_for_timeout(250)
            row = canary_running_row(tab)
            if row and not canary_left_problems(row, 25, left=left):
                break
        else:
            need(False, f"ac, in progress: after read_at moved to {read_at} the running row says {row and row['text']!r}, want {left} s left (never negative)")
    tab.audit("ac, in progress")
    # The overview: section#canary at the top while in progress.
    live["read_at"] = "2026-11-12T08:10:07Z"
    tab.page.goto(bases["golden"] + "/#overview")
    tab.page.wait_for_selector("section#canary", timeout=TIMEOUT_MS)
    tab.page.wait_for_timeout(300)
    ov = tab.page.evaluate(CANARY_JS)
    need(ov["sections"] == 1 and ov["before_every_other_block"], f"ac, the overview in progress: section#canary is {ov['sections']}x and "
         f"{'' if ov['before_every_other_block'] else 'not '}before every other section, panel and heading of main")
    need(any(r["running"] for r in ov["rows"]), "ac, the overview in progress: no running row in section#canary")
    tab.audit("ac, the overview in progress")
    ctx.close()
    # 3. In progress in a snapshot: no read_at, so 'judged after N s'.
    ctx, tab = canary_tab(browser, bases, book, None)
    info = canary_info(tab, "#launch", "ac, the snapshot")
    runs = [r for r in info["rows"] if r["running"]]
    need(len(runs) == 1, f"ac, the snapshot: {len(runs)} running rows, want 1")
    bad = canary_left_problems(runs[0], 25, judge_after_s=90)
    need(not bad, f"ac, the snapshot: {bad[0] if bad else ''}", *bad)
    tab.audit("ac, the snapshot")
    ctx.close()
    # 4. Rolled back: the reason and the deciding stage.
    nogo = {"pct": 25, "verdict": "NO-GO: launchpad — 25%: error_rate 0.050 → rolled back", "numbers": [
        "slo: error_rate canary(v)=0.050 stable(s)=0.000", "slo: latency_p95 canary(v)=0.300 stable(s)=0.100"],
        "started_at": "2026-11-12T08:01:05Z", "judged_at": "2026-11-12T08:02:07Z",
        "slo": [{"query": "error_rate", "canary": 0.05, "stable": 0.0, "delta": 0.05, "max_delta": 0.01},
                {"query": "latency_p95", "canary": 0.3, "stable": 0.1, "delta": 0.2, "max_delta": 0.5}]}
    edge = {**first, "slo": [{"query": "error_rate", "canary": 0.01, "stable": 0.0, "delta": 0.01, "max_delta": 0.01}]}  # delta == max: within
    back = {"version": rec["version"], "stable": rec["stable"], "image": rec["image"], "stages": [edge, nogo], "verdict": "rolled-back",
            "held_at": None, "reason": "25%: error_rate 0.050"}
    for what, record, want in (("with its reason", back, "25%: error_rate 0.050"),
                               ("from before the ADR, no reason", {k: v for k, v in back.items() if k != "reason"}, nogo["verdict"]),
                               ("with a null reason", {**back, "reason": None}, nogo["verdict"])):
        ctx, tab = canary_tab(browser, bases, canary_book(golden, record), None)
        info = canary_info(tab, "#launch", f"ac, rolled back {what}")
        need(info["rollback"] == 1 and info["rollback_inside"], f"ac, rolled back {what}: {info['rollback']} #canary-rollback inside section#canary, want 1")
        need("Rolled back automatically" in info["rollback_text"], f"ac, rolled back {what}: #canary-rollback does not say 'Rolled back automatically': {info['rollback_text']!r}")
        need(norm_text(want) in info["rollback_text"], f"ac, rolled back {what}: #canary-rollback does not hold {want!r}: {info['rollback_text']!r}")
        rows = [r for r in info["rows"] if not r["running"]]
        need(len(rows) == 2 and len(info["rows"]) == 2, f"ac, rolled back {what}: {len(info['rows'])} rows, want 2 and none running")
        for row, stage, decided in zip(rows, record["stages"], (False, True)):
            bad = canary_stage_problems(row, stage, decided)
            need(not bad, f"ac, rolled back {what}, stage {stage['pct']}%: {bad[0] if bad else ''}", *bad)
        need([c["within"] for c in rows[0]["cells"] if c["query"] == "error_rate"] == ["true"], f"ac, rolled back {what}: a delta equal to its max_delta is not within it")
        need([c["within"] for c in rows[1]["cells"] if c["query"] == "error_rate"] == ["false"], f"ac, rolled back {what}: the failing error_rate is within its max_delta")
        need([c["within"] for c in rows[1]["cells"] if c["query"] == "latency_p95"] == ["true"], f"ac, rolled back {what}: the latency within its max_delta is not within")
        need(not tab.page.locator("section#canary [data-running]").count(), f"ac, rolled back {what}: a running row on a final record")
        tab.page.goto(bases["golden"] + "/#overview")
        tab.page.wait_for_selector("#your-turn", timeout=TIMEOUT_MS)
        tab.page.wait_for_timeout(300)
        need(tab.page.locator("main section#canary").count() == 0, f"ac, rolled back {what}: the overview shows section#canary on a final record")
        tab.audit(f"ac, rolled back {what}")
        ctx.close()


def t_agents(browser, bases, golden):
    """ADR 0073 §10: the Thresholds screen's Agents panel prints the logbook's lines verbatim, the same text `./go agents` prints."""
    lines = (golden.get("agents") or {}).get("lines")
    need(isinstance(lines, list) and lines, f"agents: the golden has no agents lines: {json.dumps(golden.get('agents'))[:200]}")
    ctx = browser.new_context(viewport=DESKTOP)
    tab = Tab(ctx, bases["golden"])
    tab.load("#thresholds")
    tab.page.wait_for_selector("h2:text-is('Agents')", timeout=5000)
    shown_text = tab.page.evaluate("() => { const h = [...document.querySelectorAll('h2')].find((x) => x.textContent === 'Agents'); const pre = h && h.nextElementSibling && h.nextElementSibling.querySelector('pre'); return pre ? pre.textContent : null; }")
    need(shown_text == "\n".join(lines), f"agents: the Agents panel shows {shown_text!r}, the logbook's lines are {lines!r}")
    # The ticket's back shows the review's instructions and run.json's mcp.calls; nothing when null.
    both = [t for t in drawn(golden) if len(expected_agent_rows(t)) == 2]
    need(both, "agents: no golden ticket has both a task's mcp and a review's instructions: the back's check proves nothing")
    draw_kanban(tab, "agents")
    for t in drawn(golden):
        open_back(tab, t["id"])
        got = tab.page.evaluate(BACK_ROWS_JS)
        want = expected_agent_rows(t)
        seen = {k: v for k, v in got.items() if k in AGENT_ROWS}
        need(seen == want, f"agents, the back of {t['id']}: its agent rows are {seen}, want {want}")
        close_back(tab, t["id"], "Escape")
    ctx.close()


AGENT_ROWS = ("MCP", "Reviewer instructions")
BACK_ROWS_JS = """() => Object.fromEntries([...document.querySelectorAll('dialog#card-back aside#drawer dl > dt')]
  .map((dt) => [dt.textContent.trim(), dt.nextElementSibling ? dt.nextElementSibling.textContent.replace(/\\s+/g, ' ').trim() : null]))"""


def expected_agent_rows(t):
    """ADR 0073 §10, the back's rows from ticket T: `MCP` lists the dev-worker's calls as
    `server.tool ×count`, and `Reviewer instructions` names the file, its sha256's first 12 hex and
    the base's first 7; a null `mcp` or `instructions` gives no row."""
    out = {}
    mcp = (t.get("task") or {}).get("mcp")
    if mcp:
        out["MCP"] = ", ".join(f"{c['server']}.{c['tool']} ×{c['count']}" for c in mcp.get("calls") or []) or "declared, no calls"
    ins = (t.get("review") or {}).get("instructions")
    if ins:
        out["Reviewer instructions"] = f"{ins['file']} (sha256 {ins['sha256'][:12]}, from base {ins['base'][:7]})"
    return out


# --- ADR 0071: the governed network, on screen and in text ---------------------------------
# Written from docs/adr/0071 (§2 the DOM contract, §3 live and replay, §5 the words, §6
# degradation, §8 proof) and the interface contract fixed with it, never from
# console/index.html or core/network.py. Every expectation is computed from the golden's own
# fields at run time (the logbook 1.3 shape is in the ADR §1), and the CLI's view is the one
# `python3 core/network.py --logbook <file> --ticket <id>` prints.

GOLDEN_12 = ROOT / "fixtures" / "logbook" / "golden-1.2.json"
NETWORK_TICKET = "0010"
REPLAY_LABEL = "Replay of the recorded logbook: nothing is running"
BEAT_MS = 2000  # ADR 0071 §3: one timeline row per 2 s (provenance there: one live poll, a decision)
MARK_MS = 4000  # ADR 0059 §1 / 0071 §3: the live mark lasts 4 s
CLOCK_T0 = 1_800_000_000_000  # a fixed epoch, in ms, for page.clock
TRUNCATED_BYTES = 70000  # over the cap of 65,536 (contract-0071: PATCH_CAP); only "larger than the text" matters to the probe
SHORT = {"true": True, "false": False}


def makefile_gates():
    """The Makefile's `GATES :=` list, in order."""
    found = re.search(r"^GATES\s*:=\s*(.*)$", (ROOT / "Makefile").read_text(encoding="utf-8"), re.M)
    need(found and found.group(1).split(), "the Makefile has no `GATES :=` line")
    return found.group(1).split()


def roles_dirs():
    return sorted(p.name for p in (ROOT / "roles").iterdir() if p.is_dir())


def version_of(book):
    """'1.3' of 'lights-out/logbook/1.3'."""
    return book["schema"].rsplit("/", 1)[1]


def default_ticket(book):
    """The ticket with the newest updated_at (null last), ties to the highest id (ADR 0071 §2)."""
    return max(book["tickets"], key=lambda t: (t.get("updated_at") is not None, t.get("updated_at") or "", t["id"]))["id"]


def attempts_of(t):
    got = {x["attempt"] for x in t.get("tasks") or [] if x.get("attempt") is not None}
    got |= {r["attempt"] for r in t.get("rework") or [] if r.get("attempt") is not None}
    if t.get("attempt") is not None:
        got.add(t["attempt"])
    return sorted(got)


def gates_of(t, n, latest):
    """The gates of attempt N (contract-0071): the rework entry of that attempt, else the ticket's ci when N is
    the latest attempt, else none."""
    for r in t.get("rework") or []:
        if r.get("attempt") == n:
            return r.get("gates")
    if n == latest and t.get("ci"):
        return t["ci"].get("gates")
    return None


def task_of(t, n, latest):
    for x in t.get("tasks") or []:
        if x.get("attempt") == n:
            return x
    return t.get("task") if n == latest else None


def release_of(book, t):
    version = (t.get("release") or {}).get("version")
    return next((r for r in book.get("releases") or [] if version and r.get("version") == version), None)


def stage_verdict(raw):
    return "NO-GO" if str(raw).startswith("NO-GO") else "GO"


def gates_of_pairs(rows, table_gates):
    ran = {r["gate"] for r in rows}
    return [(r["gate"], r["verdict"]) for r in rows] + [(g, "not-run") for g in table_gates if g not in ran]


def expect_net(book, tid, attempt, table_gates, roles):
    """What section#net must say for ticket TID at ATTEMPT (None: the latest), from the record alone."""
    t = next(x for x in book["tickets"] if x["id"] == tid)
    atts = attempts_of(t)
    latest = atts[-1] if atts else None
    n = attempt if attempt is not None else latest
    rows = [r for r in (gates_of(t, n, latest) or []) if r.get("gate")]
    gate_pairs = gates_of_pairs(rows, table_gates)
    # A judge recorded with no gate lines (before 1.3 recorded them): one
    # summary edge with its verdict, as for a 1.2 logbook (docs/adr/0071 §6);
    # eight `not-run` edges would draw history the record does not hold. A
    # rework entry the reviewer or main's check wrote followed a gates GO.
    back = next((r for r in t.get("rework") or [] if r.get("attempt") == n), None)
    judge = back if back is not None else (t.get("ci") if n == latest and isinstance(t.get("ci"), dict) else None)
    if judge is not None and judge.get("gates") is None:
        v = ("GO" if back.get("judge") != "gates" else "NO-GO") if back is not None else judge.get("verdict")
        gate_pairs = [("gates", v if v in ("GO", "NO-GO") else "not-run")]
    named = {x.get("role") for x in t.get("tasks") or []} | {(t.get("task") or {}).get("role"), (t.get("review") or {}).get("role")}
    if (t.get("product") or {}).get("consulted"):
        named.add("product")
    task = task_of(t, n, latest)
    if task is None:
        workers = None
    elif task.get("members"):
        workers = [{"worker": m["id"], "harness": m.get("harness") or "", "model": m.get("model") or "", "replayed": m.get("replayed"),
                    "hand": m.get("hand_written") is True} for m in task["members"]]
    else:
        workers = [{"worker": None, "harness": task.get("harness") or "", "model": task.get("model") or "", "replayed": task.get("replayed"), "hand": False}]
    top = next((x["value"] for x in book.get("thresholds") or [] if x.get("key") == "REWORK_MAX_ATTEMPTS"), None)
    rel = release_of(book, t)
    answer = (rel or {}).get("answer")
    if answer:
        human = {"verdict": answer["answer"], "contains": [answer["by"], answer["via"]]}
    elif rel and rel.get("verdict") == "held":
        human = {"verdict": "waiting", "contains": []}
    else:
        human = {"verdict": "not-reached", "contains": []}
    stream = []
    for a in reversed(atts):
        task_a = task_of(t, a, latest) or {}
        patch = task_a.get("patch")
        if isinstance(patch, dict) and "text" in patch:
            shown_patch = ("text", patch["text"], bool(patch.get("truncated")))
        elif isinstance(patch, dict) and patch.get("ok") is False:
            shown_patch = ("withheld", patch["error"])
        else:
            shown_patch = None
        stream.append({"attempt": str(a), "open": a == n, "patch": shown_patch, "members": [m["id"] for m in task_a.get("members") or []],
                       "lines": [(r["gate"], r["verdict"], r["line"]) for r in (gates_of(t, a, latest) or []) if r.get("gate")]})
    return {"ticket": tid, "version": version_of(book), "attempt": n, "roles": sorted(roles), "ran": {r: r in named for r in roles},
            "workers": workers, "gates": gate_pairs, "gate_attempt": "" if n is None else str(n),
            # The graph lights the attempt shown (docs/adr/0071 §2, `attempt`):
            # the record's review belongs to the latest; an earlier attempt was
            # sent back by the reviewer, or never reached it.
            "review": "changes-requested" if any(r.get("attempt") == n and r.get("judge") == "review" for r in t.get("rework") or [])
                      else ((t.get("review") or {}).get("verdict") if n == latest else "not-reached"),
            "rework": {"count": str(len(t["rework"])), "max": None if top is None else str(top)} if t.get("rework") else None,
            "stages": [(str(s["pct"]), stage_verdict(s["verdict"])) for s in (rel or {}).get("stages") or []],
            "human": human, "stream": stream, "files": t.get("files"), "perimeter": t.get("perimeter")}


def expect_net_old(book, tid):
    """A 1.2 logbook (ADR 0071 §6): one summary edge, from the rework entry's line or ci.verdict; gates None when the record has neither."""
    t = next(x for x in book["tickets"] if x["id"] == tid)
    atts = attempts_of(t)
    latest = atts[-1] if atts else None
    entry = next((r for r in t.get("rework") or [] if r.get("attempt") == latest), None)
    if entry is not None:
        verdict = stage_verdict(entry.get("line") or "")
    elif t.get("ci"):
        verdict = t["ci"].get("verdict")
    else:
        return {"gates": None, "perimeter": t.get("perimeter")}
    return {"gates": [("gates", verdict)], "perimeter": t.get("perimeter")}


NET_JS = """() => {
  const s = document.querySelector('section#net');
  if (!s) return null;
  const norm = (x) => x.replace(/\\s+/g, ' ').trim();
  const a = (e, n) => (e ? e.getAttribute(n) : null);
  const q = (sel) => [...s.querySelectorAll(sel)];
  const out = (e) => !e.closest('#net-stream');
  const one = (sel) => document.querySelector(sel);
  const shown = (e) => !!e && !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length) && getComputedStyle(e).visibility !== 'hidden';
  const label = one('#net-replay-label');
  const rework = one('#net-rework'), human = one('#net-human'), review = one('#net-review');
  const sel = one('select#net-ticket');
  return {ticket: a(s, 'data-ticket'), schema: a(s, 'data-schema'), replay: a(s, 'data-replay'), row: a(s, 'data-row'),
    tower: !!one('#net-tower'),
    roles: q('.net-role').map((e) => ({role: a(e, 'data-role'), ran: a(e, 'data-ran')})),
    workers: q('.net-worker').filter(out).map((e) => ({worker: a(e, 'data-worker'), harness: a(e, 'data-harness'), model: a(e, 'data-model'),
      replayed: a(e, 'data-replayed'), hand: a(e, 'data-hand-written')})),
    gates: q('.net-gate').filter(out).map((e) => ({gate: a(e, 'data-gate'), verdict: a(e, 'data-verdict'), attempt: a(e, 'data-attempt')})),
    review: review ? a(review, 'data-verdict') : null,
    rework: rework ? {count: a(rework, 'data-count'), max: a(rework, 'data-max')} : null,
    stages: q('.net-stage').map((e) => ({pct: a(e, 'data-pct'), verdict: a(e, 'data-verdict')})),
    human: human ? {verdict: a(human, 'data-verdict'), text: norm(human.textContent)} : null,
    stream: q('ol#net-stream > li.net-attempt').map((li) => {
      const d = li.querySelector('details.net-patch'), pre = d ? d.querySelector('pre') : null;
      return {attempt: a(li, 'data-attempt'), text: norm(li.textContent),
        lines: [...li.querySelectorAll('li.net-line')].map((l) => ({gate: a(l, 'data-gate'), verdict: a(l, 'data-verdict'), text: l.textContent.trim()})),
        patch: d ? {truncated: a(d, 'data-truncated'), open: d.open, text: pre ? pre.textContent : null} : null};
    }),
    files: q('tr.net-file').map((r) => {
      const t = r.querySelector('.net-tests'), d = r.querySelector('.net-adrs');
      return {path: a(r, 'data-path'), glob: a(r, 'data-glob'), member: a(r, 'data-member'), held: a(r, 'data-held-by'),
        tests: t ? norm(t.textContent) : null, adrs: d ? [...d.querySelectorAll('a[href]')].map((x) => x.getAttribute('href')) : null};
    }),
    facts: q('.net-fact').map((e) => norm(e.textContent)),
    text: norm(s.textContent), stream_text: norm((one('#net-stream') || {textContent: ''}).textContent),
    label: label ? {visible: shown(label), text: norm(label.textContent)} : null,
    select: sel ? {value: sel.value, options: [...sel.options].map((o) => o.value)} : null};
}"""


def net_info(tab):
    return tab.page.evaluate(NET_JS)


def net_open(tab, hash_, what):
    """Load the screen at HASH and wait until it has drawn a ticket."""
    tab.page.goto("about:blank")
    tab.load(hash_)
    wait_for(tab, "section#net[data-ticket]", what)
    tab.page.wait_for_timeout(300)
    return net_info(tab)


def net_problems(info, exp):
    """Why the screen INFO (what NET_JS read) is not what EXP says (§2), or [] when it is."""
    if info is None:
        return ["there is no section#net"]
    bad = []

    def eq(what, got, want):
        if got != want:
            bad.append(f"{what} is {got!r}, want {want!r}")

    eq("section#net data-ticket", info["ticket"], exp["ticket"])
    if not (info["schema"] or "").endswith(exp["version"]):
        bad.append(f"section#net data-schema is {info['schema']!r}, want the logbook's {exp['version']}")
    if not info["tower"]:
        bad.append("there is no #net-tower")
    eq("the .net-role[data-role] nodes", sorted(r["role"] for r in info["roles"]), exp["roles"])
    eq("the roles' data-ran", {r["role"]: r["ran"] for r in info["roles"]}, {r: str(v).lower() for r, v in exp["ran"].items()})
    if exp["workers"] is not None:
        got = sorted(info["workers"], key=lambda w: w["worker"] or "")
        want = sorted(exp["workers"], key=lambda w: w["worker"] or "")
        if len(got) != len(want):
            bad.append(f"the graph draws {len(got)} .net-worker, the record has {len(want)}")
        for g, w in zip(got, want):
            if w["worker"] is not None:
                eq("a .net-worker's data-worker", g["worker"], w["worker"])
            eq(f"worker {w['worker']}: data-harness", g["harness"] or "", w["harness"])
            eq(f"worker {w['worker']}: data-model", g["model"] or "", w["model"])
            eq(f"worker {w['worker']}: data-hand-written", g["hand"] == "true", w["hand"])
            if w["replayed"] is not None:
                eq(f"worker {w['worker']}: data-replayed", SHORT.get(g["replayed"]), bool(w["replayed"]))
    eq("the .net-gate edges (gate, verdict) in order", [(g["gate"], g["verdict"]) for g in info["gates"]], exp["gates"])
    for g in info["gates"]:
        if g["attempt"] is None:
            bad.append(f"the edge {g['gate']} has no data-attempt")
        elif g["verdict"] != "not-run" and g["attempt"] != exp["gate_attempt"]:
            bad.append(f"the edge {g['gate']} says data-attempt {g['attempt']!r}, the attempt lit is {exp['gate_attempt']}")
    if exp["review"] is not None:
        eq("#net-review data-verdict", info["review"], exp["review"])
    eq("#net-rework (data-count, data-max), drawn only when the record has a rework",
       None if info["rework"] is None else (info["rework"]["count"], info["rework"]["max"]),
       None if exp["rework"] is None else (exp["rework"]["count"], exp["rework"]["max"]))
    eq("the .net-stage nodes (data-pct, data-verdict)", [(s["pct"], s["verdict"]) for s in info["stages"]], exp["stages"])
    if info["human"] is None:
        bad.append("there is no #net-human")
    else:
        eq("#net-human data-verdict", info["human"]["verdict"], exp["human"]["verdict"])
        for word in exp["human"]["contains"]:
            if word not in info["human"]["text"]:
                bad.append(f"#net-human says {info['human']['text']!r}, want it to name {word!r}")
    eq("the attempts of ol#net-stream, newest first", [s["attempt"] for s in info["stream"]], [s["attempt"] for s in exp["stream"]])
    for got, want in zip(info["stream"], exp["stream"]):
        n = want["attempt"]
        eq(f"attempt {n}: its li.net-line (gate, verdict, text)", [(x["gate"], x["verdict"], x["text"]) for x in got["lines"]], want["lines"])
        for member in want["members"]:
            if member not in got["text"]:
                bad.append(f"attempt {n}: the stream entry does not name its worker {member!r}")
        patch = got["patch"]
        if want["patch"] is not None:
            if patch is None:
                bad.append(f"attempt {n}: no details.net-patch")
            elif want["patch"][0] == "text":
                eq(f"attempt {n}: the patch text", patch["text"], want["patch"][1])
                eq(f"attempt {n}: data-truncated", patch["truncated"], str(want["patch"][2]).lower())
            elif want["patch"][1] not in (patch["text"] or ""):
                bad.append(f"attempt {n}: the withheld patch says {(patch['text'] or '')[:120]!r}, want the reason {want['patch'][1]!r}")
        if patch is not None:
            eq(f"attempt {n}: its details.net-patch open", patch["open"], want["open"])
    if exp["files"] is not None:
        rows = {f["path"]: f for f in info["files"]}
        eq("the tr.net-file paths", sorted(rows), sorted(f["path"] for f in exp["files"]))
        for f in exp["files"]:
            r = rows.get(f["path"])
            if r is None:
                continue
            eq(f"{f['path']}: data-glob", r["glob"] or "", f["glob"] or "")
            eq(f"{f['path']}: data-member", r["member"] or "", f["member"] or "")
            eq(f"{f['path']}: data-held-by", sorted(set(re.findall(r"[0-9A-Za-z-]+", r["held"] or ""))), sorted(f["held_by"] or []))
            if r["tests"] is None or r["adrs"] is None:
                bad.append(f"{f['path']}: the row has no .net-tests or no .net-adrs cell")
                continue
            for test in f["tests"] or []:
                if test not in r["tests"]:
                    bad.append(f"{f['path']}: .net-tests says {r['tests']!r}, want it to name {test}")
            if f["adrs"] is not None:
                eq(f"{f['path']}: the links of .net-adrs", sorted(r["adrs"]), sorted(f"#adr/{n}" for n in f["adrs"]))
    if not info["facts"]:
        bad.append("the screen has no .net-fact")
    return bad


def net_old_problems(info, exp, sentence):
    """§6: a 1.2 logbook draws the one summary edge, says it records no patches or gate lines (stream and files), shows the perimeter."""
    if info is None:
        return ["there is no section#net"]
    bad = []
    if exp["gates"] is not None:
        got = [(g["gate"], g["verdict"]) for g in info["gates"]]
        if got != exp["gates"]:
            bad.append(f"the .net-gate edges are {got}, a 1.2 logbook has the one {exp['gates']}")
    if sentence not in info["stream_text"]:
        bad.append(f"#net-stream does not say {sentence!r}: {info['stream_text'][:160]!r}")
    if info["text"].count(sentence) < 2:
        bad.append(f"the sentence {sentence!r} is said {info['text'].count(sentence)} time(s) in section#net, want the stream's and the files'")
    perimeter = exp["perimeter"]
    if isinstance(perimeter, dict) and perimeter.get("ok") is False:
        # An unread perimeter (a ticket with no `## Perimeter`): its reason is shown instead.
        if perimeter.get("error", "") not in info["text"]:
            bad.append(f"the perimeter could not be read, and the screen does not say why: {perimeter.get('error')!r}")
        perimeter = []
    for glob in perimeter or []:
        if glob not in info["text"]:
            bad.append(f"the perimeter {glob!r} is not shown")
    if any(s["lines"] for s in info["stream"]):
        bad.append("a 1.2 logbook has no gate lines, but the stream lists some")
    return bad


# --- the CLI's view: the facts are the lines that start with a space -----------------------

def cli_run(path, ticket=None, attempt=None):
    argv = [sys.executable, "core/network.py", "--logbook", str(path)]
    if ticket:
        argv += ["--ticket", ticket]
    if attempt:
        argv += ["--attempt", str(attempt)]
    done = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True, check=False)
    need(done.returncode == 0, f"core/network.py {' '.join(argv[2:])} exited {done.returncode}", done.stderr.strip()[-300:])
    return done.stdout


def cli_facts(text):
    """The set of fact lines of a view: every line that starts with a space, stripped, whitespace collapsed; the patch
    block (between the two marker lines at column 0) holds no fact."""
    facts, inside = set(), False
    for line in text.splitlines():
        if re.match(r"--- patch of attempt \d+ ---$", line):
            inside = True
        elif line == "--- end of patch ---":
            inside = False
        elif not inside and line.startswith(" ") and line.strip():
            facts.add(" ".join(line.split()))
    return facts


def fact_problems(page, cli):
    """Why the .net-fact texts of the page are not the CLI's fact lines, or []."""
    page, cli = set(page), set(cli)
    bad = [f"the page says, the CLI does not: {x[:140]!r}" for x in sorted(page - cli)[:5]]
    bad += [f"the CLI says, the page does not: {x[:140]!r}" for x in sorted(cli - page)[:5]]
    if not cli:
        bad.append("the CLI printed no fact line (a line that starts with a space)")
    return bad


def net_hash(ticket="", attempt="", replay=False):
    """#network[/<id>][?attempt=<n>&replay=1]: keys in this order, defaults left out."""
    query = ([f"attempt={attempt}"] if attempt else []) + (["replay=1"] if replay else [])
    return "#network" + (f"/{ticket}" if ticket else "") + ("?" + "&".join(query) if query else "")


def net_hash_problems(raw, want):
    if raw == want:
        return None
    return f"location.hash is {raw!r}, want exactly {want!r} (keys in the order attempt, replay; defaults left out)"


def table_words(tab):
    """The page's #network-words, parsed, checked against what the CLI prints with --table."""
    raw = tab.page.evaluate("() => { const e = document.getElementById('network-words'); return e ? e.textContent : null; }")
    need(raw, "the page has no script#network-words")
    words = json.loads(raw)
    done = subprocess.run([sys.executable, "core/network.py", "--table"], cwd=ROOT, capture_output=True, text=True, check=False)
    need(done.returncode == 0, "core/network.py --table failed", done.stderr.strip()[-300:])
    need(json.loads(done.stdout) == words, "#network-words is not what core/network.py --table prints")
    need(words["roles"] == roles_dirs() and words["gates"] == makefile_gates(), f"the table's roles {words['roles']} and gates {words['gates']} are not roles/ and the Makefile's GATES")
    need("old_logbook" in words["words"] and "not_run" in words["words"], f"the table's words have {sorted(words['words'])}, want old_logbook and not_run")
    return words


# --- derived logbooks (as derive() does): over the cap, rejected at perimeter, early ---------------

def derive_net(golden, tmp):
    """Logbooks derived from the golden, written to TMP: trunc (ticket 0010's last patch is over the cap), perimeter (its last
    attempt was rejected at the perimeter gate, its patch withheld) and early (0010 is at attempt 1, ci-failed; 0009 is no longer
    the newest ticket), the live simulation's first answer."""
    trunc = json.loads(json.dumps(golden))
    t = next(x for x in trunc["tickets"] if x["id"] == NETWORK_TICKET)
    last = t["tasks"][-1]
    need(isinstance(last.get("patch"), dict) and "text" in last["patch"], f"the golden's ticket {NETWORK_TICKET} has no shown patch on its last attempt")
    last["patch"] = {**last["patch"], "bytes": TRUNCATED_BYTES, "truncated": True}
    if isinstance(t.get("task"), dict) and isinstance(t["task"].get("patch"), dict):
        t["task"]["patch"] = dict(last["patch"])
    perimeter = json.loads(json.dumps(golden))
    t = next(x for x in perimeter["tickets"] if x["id"] == NETWORK_TICKET)
    line = "NO-GO: perimeter — app/backend/other.py is outside the declared perimeter"
    t["ci"] = {**t["ci"], "verdict": "NO-GO", "failed": "perimeter", "line": line, "gates": [{"gate": "perimeter", "verdict": "NO-GO", "line": line}]}
    t["tasks"][-1]["patch"] = {"ok": False, "error": f"withheld: the secrets gate did not say GO on attempt {t['tasks'][-1]['attempt']}"}
    if isinstance(t.get("task"), dict) and "patch" in t["task"]:
        t["task"]["patch"] = dict(t["tasks"][-1]["patch"])
    early = json.loads(json.dumps(golden))
    t = next(x for x in early["tickets"] if x["id"] == NETWORK_TICKET)
    first = t["rework"][0]
    cut = t["history"][2]["at"]
    t["state"], t["attempt"] = "ci-failed", 1
    t["history"] = t["history"][:3]
    t["timeline"] = [r for r in t["timeline"] if r.get("at") is not None and r["at"] <= cut]
    t["tasks"] = t["tasks"][:1]
    t["task"] = {k: v for k, v in t["tasks"][0].items() if k != "attempt"}
    t["rework"], t["review"], t["merge"], t["release"], t["outcome"] = [], None, None, None, None
    t["ci"] = {**t["ci"], "verdict": "NO-GO", "failed": "mutation", "line": first["line"], "head_sha": first["head_sha"], "gates": first["gates"]}
    t["updated_at"] = cut
    t["files"] = [f for f in t["files"] if 1 in f["attempts"]]
    for f in t["files"]:
        f["attempts"] = [1]
    for col in early["kanban"]:
        if NETWORK_TICKET in col["tickets"]:
            col["tickets"].remove(NETWORK_TICKET)
        if col["state"] == "ci-failed":
            col["tickets"].append(NETWORK_TICKET)
    next(x for x in early["tickets"] if x["id"] == default_ticket(golden))["updated_at"] = "2026-11-02T00:00:00Z"
    paths = {}
    for name, book in (("net-trunc", trunc), ("net-perimeter", perimeter), ("net-early", early)):
        paths[name] = tmp / f"{name}.json"
        paths[name].write_text(json.dumps(book), encoding="utf-8")
    return {"trunc": trunc, "perimeter": perimeter, "early": early}, paths


# --- t. the route, the nav link, the default ticket, the select, the link reopened ----------------

def t_route(browser, bases, book):
    gates, roles = makefile_gates(), roles_dirs()
    ids = [x["id"] for x in book["tickets"]]
    default = default_ticket(book)
    need(default != NETWORK_TICKET, f"t: the golden's newest ticket is {NETWORK_TICKET}: the default ticket and an explicit one prove nothing apart")
    ctx = browser.new_context(viewport=DESKTOP)
    tab = Tab(ctx, bases["golden"])
    tab.load("#overview")
    need(tab.page.locator("nav#nav a[data-s=network]").count() == 1, "t: nav#nav has no a[data-s=network] (exactly one)")
    tab.page.click("nav#nav a[data-s=network]")
    wait_for(tab, "section#net[data-ticket]", "t, the nav link")
    tab.page.wait_for_timeout(300)
    info = net_info(tab)
    problem = net_hash_problems(tab.page.evaluate("location.hash"), net_hash())
    need(problem is None, f"t, the nav link: {problem}")
    need(info["ticket"] == default, f"t: #network shows ticket {info['ticket']!r}, the newest updated_at (ties to the highest id) is {default}")
    need(info["select"] and info["select"]["value"] == default and sorted(info["select"]["options"]) == sorted(ids),
         f"t: select#net-ticket is {info['select']}, want {default} chosen among {sorted(ids)}")
    bad = net_problems(info, expect_net(book, default, None, gates, roles))
    need(not bad, f"t, the default ticket {default}: {bad[0] if bad else ''}", *bad)
    table_words(tab)
    # The select writes the link (ADR 0071 §2): a ticket that is not the default, then the link reopened in a new page.
    other = next(i for i in ids if i not in (default, NETWORK_TICKET))
    tab.page.select_option("select#net-ticket", other)
    tab.wait("id => { const s = document.querySelector('section#net'); return !!s && s.dataset.ticket === id; }", other, f"t: choosing {other} did not draw it")
    tab.page.wait_for_timeout(300)
    problem = net_hash_problems(tab.page.evaluate("location.hash"), net_hash(other))
    need(problem is None, f"t, the select: {problem}")
    first = net_info(tab)
    again = Tab(ctx, bases["golden"])
    second = net_open(again, net_hash(other), "t, the link reopened")
    need(first == second, f"t: the link {net_hash(other)} reopened in a new page draws another screen: {text_diff(json.dumps(first, indent=1), json.dumps(second, indent=1))}")
    again.audit("t, the link reopened")
    # An attempt in the link lights that attempt (0010's first was rejected at mutation).
    n1 = net_open(again, net_hash(NETWORK_TICKET, attempt=1), "t, ?attempt=1")
    problem = net_hash_problems(again.page.evaluate("location.hash"), net_hash(NETWORK_TICKET, attempt=1))
    need(problem is None, f"t, ?attempt=1: {problem}")
    exp1 = expect_net(book, NETWORK_TICKET, 1, gates, roles)
    need(("mutation", "NO-GO") in exp1["gates"] and ("test-proof", "not-run") in exp1["gates"],
         f"t: the golden's attempt 1 of {NETWORK_TICKET} is not a mutation NO-GO with test-proof not run: {exp1['gates']}")
    bad = net_problems(n1, exp1)
    need(not bad, f"t, {NETWORK_TICKET} at attempt 1: {bad[0] if bad else ''}", *bad)
    latest = net_open(again, net_hash(NETWORK_TICKET), "t, 0010 at its latest attempt")
    need([g["verdict"] for g in n1["gates"]] != [g["verdict"] for g in latest["gates"]], "t: ?attempt=1 lights the same gates as the latest attempt")
    again.page.reload()
    again.page.wait_for_selector("section#net[data-ticket]", timeout=TIMEOUT_MS)
    again.page.wait_for_timeout(300)
    need(net_info(again) == latest, "t: a reload draws another screen")
    again.audit("t, ?attempt=1")
    tab.audit("t")
    ctx.close()


# --- u. the contract of §2 for every golden ticket, the files, and the stream ------------------------

def u_contract(browser, bases, book):
    gates, roles = makefile_gates(), roles_dirs()
    ctx = browser.new_context(viewport=DESKTOP)
    tab = Tab(ctx, bases["golden"])
    seen = {"gates": 0, "workers": 0, "rework": 0, "stages": 0, "human": set(), "patch": set(), "files": 0}
    for t in book["tickets"]:
        ident = t["id"]
        info = net_open(tab, net_hash(ident), f"u, {ident}")
        exp = expect_net(book, ident, None, gates, roles)
        bad = net_problems(info, exp)
        need(not bad, f"u, {ident}: {bad[0] if bad else ''}", *bad)
        seen["gates"] += sum(g["verdict"] != "not-run" for g in info["gates"])
        seen["workers"] += len(info["workers"])
        seen["rework"] += info["rework"] is not None
        seen["stages"] += len(info["stages"])
        seen["human"].add(info["human"]["verdict"])
        seen["patch"] |= {x["patch"][0] for x in exp["stream"] if x["patch"]}
        seen["files"] += len(info["files"])
        tab.audit(f"u, {ident}")
    # The golden must hold what the checks above need, or they prove nothing.
    need(seen["gates"] and seen["workers"] and seen["rework"] and seen["stages"] and seen["files"], f"u: the golden is too thin for the contract: {seen}")
    need({"GO", "not-reached"} <= seen["human"], f"u: the golden's human gates are {sorted(seen['human'])}, want GO and not-reached among them")
    need(seen["patch"] == {"text", "withheld"}, f"u: the golden's patches are {sorted(seen['patch'])}, want a shown one and a withheld one")
    # The ADR's network ticket, by name (§8): its members, rework, stages, human gate.
    info = net_open(tab, net_hash(NETWORK_TICKET), "u, the network ticket")
    need(sorted(w["worker"] for w in info["workers"]) == ["impl", "tests"], f"u: {NETWORK_TICKET} draws the workers {[w['worker'] for w in info['workers']]}, want impl and tests")
    byid = {w["worker"]: w for w in info["workers"]}
    need(byid["impl"]["model"] == "gemini-3.8-flash" and byid["impl"]["hand"] != "true" and not byid["tests"]["model"] and byid["tests"]["hand"] == "true",
         f"u: {NETWORK_TICKET}'s workers are {byid}: impl on gemini-3.8-flash, tests hand-written with no model")
    need(info["stages"] == [{"pct": "5", "verdict": "GO"}, {"pct": "25", "verdict": "GO"}], f"u: {NETWORK_TICKET}'s stages are {info['stages']}, want 5 and 25, GO")
    need(info["human"]["verdict"] == "GO" and "bob" in info["human"]["text"] and "cli" in info["human"]["text"],
         f"u: {NETWORK_TICKET}'s human gate is {info['human']}, want GO by bob through cli")
    need(info["rework"] is not None and info["rework"]["count"] == "1", f"u: {NETWORK_TICKET}'s rework is {info['rework']}, want count 1")
    need([g["verdict"] for g in info["gates"]] == ["GO"] * len(gates), f"u: {NETWORK_TICKET}'s latest attempt is {[g['verdict'] for g in info['gates']]}, want eight GO")
    need(info["review"] == "approved", f"u: {NETWORK_TICKET}'s review is {info['review']!r}, want approved")
    ran = {r["role"] for r in info["roles"] if r["ran"] == "true"}
    need({"dev-worker", "test-reviewer"} <= ran, f"u: {NETWORK_TICKET}'s roles that ran are {sorted(ran)}")
    rolled = net_open(tab, net_hash("0001"), "u, the rollback")
    need(rolled["stages"] == [{"pct": "5", "verdict": "NO-GO"}] and rolled["human"]["verdict"] == "not-reached",
         f"u: 0001's stages {rolled['stages']} and human gate {rolled['human']}: want 5% NO-GO and not-reached")
    inflight = net_open(tab, net_hash("0004"), "u, the attempt in flight")
    need(any(s["patch"] and "withheld" in (s["patch"]["text"] or "") for s in inflight["stream"]), f"u: 0004's attempt in flight does not show its patch as withheld: {inflight['stream']}")
    tab.audit("u")
    ctx.close()


# --- v. derived logbooks: a patch over the cap, an attempt rejected at perimeter ---------------------

def v_derived(browser, nbooks, npaths):
    gates, roles = makefile_gates(), roles_dirs()
    with Console(npaths["net-trunc"]) as c:
        ctx = browser.new_context(viewport=DESKTOP)
        tab = Tab(ctx, c.base)
        info = net_open(tab, net_hash(NETWORK_TICKET), "v, a patch over the cap")
        exp = expect_net(nbooks["trunc"], NETWORK_TICKET, None, gates, roles)
        need(exp["stream"][0]["patch"][2] is True, "v: the derived logbook's last patch is not truncated")
        bad = net_problems(info, exp)
        need(not bad, f"v, a patch over the cap: {bad[0] if bad else ''}", *bad)
        need(info["stream"][0]["patch"]["truncated"] == "true", f"v: the truncated patch says data-truncated={info['stream'][0]['patch']['truncated']!r}, want 'true'")
        need(info["stream"][-1]["patch"]["truncated"] == "false", "v: an untruncated patch says data-truncated other than 'false'")
        said = re.compile(r"truncat|cut off|cut at|70000|70,000", re.I)
        out = cli_run(npaths["net-trunc"], NETWORK_TICKET)
        need(any(said.search(f) for f in cli_facts(out)), "v: the CLI does not say, in a fact line, that the patch is truncated")
        need(any(said.search(f) for f in info["facts"]), "v: the screen does not say, in a .net-fact, that the patch is truncated")
        bad = fact_problems(info["facts"], cli_facts(out))
        need(not bad, f"v, a patch over the cap: the .net-fact set is not the CLI's: {bad[0] if bad else ''}", *bad)
        tab.audit("v, a patch over the cap")
        ctx.close()
    with Console(npaths["net-perimeter"]) as c:
        ctx = browser.new_context(viewport=DESKTOP)
        tab = Tab(ctx, c.base)
        info = net_open(tab, net_hash(NETWORK_TICKET), "v, rejected at perimeter")
        exp = expect_net(nbooks["perimeter"], NETWORK_TICKET, None, gates, roles)
        need(exp["gates"][0] == ("perimeter", "NO-GO") and len(exp["gates"]) == 1 + len(gates), f"v: the derived expectation is {exp['gates']}")
        bad = net_problems(info, exp)
        need(not bad, f"v, rejected at perimeter: {bad[0] if bad else ''}", *bad)
        need([g["verdict"] for g in info["gates"]].count("NO-GO") == 1 and info["gates"][0]["gate"] == "perimeter",
             f"v: an attempt rejected at perimeter draws {[(g['gate'], g['verdict']) for g in info['gates']]}, want one NO-GO edge, perimeter, first")
        need("withheld" in (info["stream"][0]["patch"]["text"] or ""), f"v: the rejected attempt's patch says {info['stream'][0]['patch']}, want the reason it is withheld")
        out = cli_run(npaths["net-perimeter"], NETWORK_TICKET)
        bad = fact_problems(info["facts"], cli_facts(out))
        need(not bad, f"v, rejected at perimeter: the .net-fact set is not the CLI's: {bad[0] if bad else ''}", *bad)
        tab.audit("v, rejected at perimeter")
        ctx.close()


# --- w. every .net-fact is a line of the CLI's view ---------------------------------------------------

def w_cli(browser, bases, book):
    ctx = browser.new_context(viewport=DESKTOP)
    tab = Tab(ctx, bases["golden"])
    for t in book["tickets"]:
        info = net_open(tab, net_hash(t["id"]), f"w, {t['id']}")
        out = cli_run(GOLDEN, t["id"])
        first = out.splitlines()[0] if out else ""
        need(first.startswith(f"ticket {t['id']} — "), f"w: the CLI's first line for {t['id']} is {first!r}")
        bad = fact_problems(info["facts"], cli_facts(out))
        need(not bad, f"w, {t['id']}: the .net-fact set is not the CLI's fact lines: {bad[0] if bad else ''}", *bad)
        tab.audit(f"w, {t['id']}")
    # With no ticket the CLI and the screen choose the same one (the newest updated_at).
    info = net_open(tab, net_hash(), "w, the default ticket")
    out = cli_run(GOLDEN)
    first = out.splitlines()[0] if out else ""
    need(first.startswith(f"ticket {default_ticket(book)} — "), f"w: the CLI's default ticket is not {default_ticket(book)}: {first!r}")
    bad = fact_problems(info["facts"], cli_facts(out))
    need(not bad, f"w, the default ticket: {bad[0] if bad else ''}", *bad)
    ctx.close()


# --- x. the replay, on Playwright's clock -------------------------------------------------------------

def replay_problems(info, replay, row, static, final_count, last_count):
    """Why the screen INFO is not at ROW rows revealed with data-replay REPLAY: the label, the facts against the STATIC
    drawing's, the rework count against its final value and the one before it."""
    bad = []
    if info["replay"] != replay:
        bad.append(f"data-replay is {info['replay']!r}, want {replay!r}")
    if info["row"] != str(row):
        bad.append(f"data-row is {info['row']!r}, want {row}")
    label = info["label"]
    if not label or not label["visible"] or label["text"] != REPLAY_LABEL:
        bad.append(f"#net-replay-label is {label}, want it visible and reading {REPLAY_LABEL!r}")
    extra = set(info["facts"]) - set(static)
    if extra:
        bad.append(f"the replay shows a fact the static drawing does not hold: {sorted(extra)[0][:120]!r}")
    if replay == "done" and set(info["facts"]) != set(static):
        bad.append(f"the final frame lacks {sorted(set(static) - set(info['facts']))[:1]}: it must equal the static drawing")
    if replay == "on" and row == 0 and set(info["facts"]) == set(static):
        bad.append("at row 0 the replay already shows the whole drawing")
    count = int(info["rework"]["count"]) if info["rework"] else 0
    if count > final_count or count < last_count:
        bad.append(f"the rework count is {count} at row {row}: it counts the rows revealed so far (final {final_count}, previous {last_count})")
    if replay == "done" and count != final_count:
        bad.append(f"the final rework count is {count}, want {final_count}")
    return bad


def drive_replay(tab, rows, static, final_count, what):
    """Advance the paused clock one beat at a time: after 1999 ms nothing moved, after 2000 ms one more row; the last row is
    followed by data-replay=done (within one more beat); the label is visible throughout."""
    clock, last = tab.page.clock, 0
    for i in range(rows):
        info = net_info(tab)
        bad = replay_problems(info, "on", i, static, final_count, last)
        need(not bad, f"{what}, before beat {i + 1}: {bad[0] if bad else ''}", *bad)
        last = int(info["rework"]["count"]) if info["rework"] else 0
        clock.run_for(BEAT_MS - 1)
        tab.page.wait_for_timeout(30)
        early = net_info(tab)
        need(early["row"] == str(i), f"{what}: {BEAT_MS - 1} ms into beat {i + 1} data-row is {early['row']!r}, want {i}: the beat is {BEAT_MS} ms")
        clock.run_for(1)
        tab.page.wait_for_timeout(30)
    info = net_info(tab)
    if info["replay"] != "done":
        clock.run_for(BEAT_MS)
        tab.page.wait_for_timeout(30)
        info = net_info(tab)
    bad = replay_problems(info, "done", rows, static, final_count, last)
    need(not bad, f"{what}, after {rows} rows: {bad[0] if bad else ''}", *bad)
    return info


def x_replay(browser, bases, book):
    t = next(x for x in book["tickets"] if x["id"] == NETWORK_TICKET)
    rows = len(t["timeline"])
    final_count = len(t["rework"])
    need(rows >= 4, f"x: {NETWORK_TICKET}'s timeline has {rows} rows: the replay proves nothing")
    # The probe that makes 'no request was sent' mean something: a fetch a page makes is seen by the recorder.
    ctx = browser.new_context()
    seen = []
    probe = ctx.new_page()
    probe.on("request", lambda r: seen.append(r.url))
    probe.goto(bases["golden"] + "/v1/console.json")
    probe.evaluate("() => fetch('/v1/console.json').then(() => 0)")
    probe.wait_for_timeout(300)
    need(len(seen) >= 2, f"x: the request recorder saw {len(seen)} requests of a page that made two")
    ctx.close()
    # By the button.
    ctx = browser.new_context(viewport=DESKTOP)
    tab = Tab(ctx, bases["golden"])
    tab.page.clock.install(time=CLOCK_T0 / 1000)  # Playwright for Python takes seconds
    info = net_open(tab, net_hash(NETWORK_TICKET), "x, the static drawing")
    static = info["facts"]
    need(info["replay"] == "off" and not (info["label"] and info["label"]["visible"]),
         f"x: before it is asked, the screen is data-replay={info['replay']!r} with the label {info['label']}: want off and no visible label")
    need(tab.page.locator("#net-replay").count() == 1, "x: there is no #net-replay button")
    tab.page.clock.pause_at((tab.page.evaluate("Date.now()") + 20) / 1000)
    requests = []
    tab.page.on("request", lambda r: requests.append(f"{r.method} {r.url}"))
    tab.page.click("#net-replay")
    tab.wait("() => { const s = document.querySelector('section#net'); return !!s && s.dataset.replay === 'on'; }", None, "x: #net-replay did not start the replay")
    tab.page.wait_for_timeout(50)
    raw = tab.page.evaluate("location.hash")
    need(net_hash_problems(raw, net_hash(NETWORK_TICKET)) is None or net_hash_problems(raw, net_hash(NETWORK_TICKET, replay=True)) is None,
         f"x: pressing the replay leaves the hash {raw!r}")
    final = drive_replay(tab, rows, static, final_count, "x, the button")
    need(final["label"]["visible"], "x: the replay label went away when the replay ended")
    need(not requests, f"x: the replay sent {len(requests)} request(s): {requests[:3]}")
    tab.audit("x, the button")
    ctx.close()
    # By the link.
    ctx = browser.new_context(viewport=DESKTOP)
    tab = Tab(ctx, bases["golden"])
    tab.page.clock.install(time=CLOCK_T0 / 1000)  # Playwright for Python takes seconds
    tab.page.goto("about:blank")
    # Paused before the load: the beat counts from the moment the page starts
    # the replay, which is then the clock's own, not a race with this script.
    tab.page.clock.pause_at((tab.page.evaluate("Date.now()") + 20) / 1000)
    tab.load(net_hash(NETWORK_TICKET, replay=True))
    wait_for(tab, "section#net[data-replay=on]", "x, ?replay=1 did not start the replay")
    start = net_info(tab)
    need(start["row"] == "0", f"x, ?replay=1: data-row is {start['row']!r} a moment after the load, want 0")
    drive_replay(tab, rows, static, final_count, "x, ?replay=1")
    tab.audit("x, ?replay=1")
    ctx.close()


# --- y. live, SIMULATED ---------------------------------------------------------------------------------

NET_ANIMATE = """(() => { window.__netAnimated = [];
  const note = (el) => { if (el && el.closest && el.closest('section#net')) window.__netAnimated.push(String(el.getAttribute('class') || el.tagName)); };
  const orig = Element.prototype.animate;
  Element.prototype.animate = function (...args) { note(this); return orig.apply(this, args); };
  for (const type of ['animationstart', 'transitionrun']) window.addEventListener(type, (e) => note(e.target), true); })();"""
NET_NEW_JS = "() => [...document.querySelectorAll('section#net .net-new')].length"
NET_ANNOUNCE_JS = """() => { const a = document.getElementById('announce');
  return {live: a ? a.getAttribute('aria-live') : null, text: a ? a.textContent.replace(/\\s+/g, ' ').trim() : null, animated: (window.__netAnimated || []).length}; }"""


def live_problems(marked, announce, reduced):
    """Why the screen after a new logbook is not marked, announced and (un)animated as §3 says."""
    bad = []
    if marked < 1:
        bad.append("no element of section#net carries the class net-new")
    if announce["live"] != "polite":
        bad.append(f"#announce has aria-live {announce['live']!r}, want 'polite'")
    if NETWORK_TICKET not in (announce["text"] or ""):
        bad.append(f"#announce says {announce['text']!r}, want it to name ticket {NETWORK_TICKET}")
    if reduced and announce["animated"]:
        bad.append(f"with reduced motion {announce['animated']} animation(s) ran in section#net, want none")
    if not reduced and not announce["animated"]:
        bad.append("without reduced motion nothing in section#net animated (no Element.animate, no CSS animation, no transition)")
    return bad


def y_live(browser, bases, golden, nbooks):
    """A LIVE console, SIMULATED in the browser: ctx.route answers /v1/console.json with the real answer turned live (a mode and a
    read_at) and /v1/logbook.json first with a logbook derived from the golden where ticket 0010 is at attempt 1, ci-failed, then
    with the golden. The snapshot server behind is never asked; the page polls every 2 s in live mode (ADR 0047 §4)."""
    real = json.loads(urllib.request.urlopen(bases["golden"] + "/v1/console.json", timeout=5).read())
    live = {**real, "mode": "live", "read_at": READ_AT}
    early, gates, roles = nbooks["early"], makefile_gates(), roles_dirs()
    need(default_ticket(early) != default_ticket(golden), "y: the early logbook and the golden have the same default ticket")
    for reduced in (False, True):
        what = "y, reduced motion" if reduced else "y, motion"
        ctx = browser.new_context(viewport=DESKTOP, reduced_motion="reduce" if reduced else "no-preference")
        ctx.add_init_script(NET_ANIMATE)
        phase = {"moved": False}
        ctx.route("**/v1/console.json", lambda route: route.fulfill(status=200, content_type="application/json", headers={"Cache-Control": "no-store"}, body=json.dumps(live)))
        ctx.route("**/v1/logbook.json", lambda route: route.fulfill(
            status=200, content_type="application/json", headers={"Cache-Control": "no-store", "ETag": '"golden"' if phase["moved"] else '"early"'},
            body=json.dumps(golden if phase["moved"] else early)))
        pinned = Tab(ctx, bases["golden"])
        net_open(pinned, net_hash(NETWORK_TICKET), f"{what}, the pinned ticket")
        following = Tab(ctx, bases["golden"])
        info = net_open(following, net_hash(), f"{what}, the default ticket")
        need(info["ticket"] == default_ticket(early), f"{what}: #network shows {info['ticket']!r}, the early logbook's default is {default_ticket(early)}")
        before = net_info(pinned)
        bad = net_problems(before, expect_net(early, NETWORK_TICKET, None, gates, roles))
        need(not bad, f"{what}, the early drawing of {NETWORK_TICKET}: {bad[0] if bad else ''}", *bad)
        n_new = pinned.page.evaluate(NET_NEW_JS)
        need(len(before["stream"]) == 1 and n_new == 0, f"{what}: before the move the stream has {len(before['stream'])} attempt(s) and {n_new} marked elements")
        pinned.page.evaluate("window.__netAnimated = []")
        phase["moved"] = True
        pinned.wait("() => document.querySelectorAll('section#net .net-new').length > 0", None,
                    f"{what}: nothing in section#net was ever marked net-new within the polls", timeout=9000)
        pinned.page.wait_for_timeout(100)
        marked = pinned.page.evaluate(NET_NEW_JS)
        pinned.wait("() => { const a = document.getElementById('announce'); return !!a && a.textContent.trim() !== ''; }", None, f"{what}: #announce said nothing", timeout=9000)
        bad = live_problems(marked, pinned.page.evaluate(NET_ANNOUNCE_JS), reduced)
        need(not bad, f"{what}: {bad[0] if bad else ''}", *bad)
        pinned.wait("() => document.querySelectorAll(\"ol#net-stream > li.net-attempt[data-attempt='2']\").length === 1", None,
                    f"{what}: the new attempt never joined the stream", timeout=9000)
        # With reduced motion the mark stays and only the motion goes (docs/adr/
        # 0071 §3, ADR 0059 §1's mark): it was drawn above, with no animation
        # (live_problems); like any mark it lasts MARK_MS.
        pinned.wait("() => document.querySelectorAll('section#net .net-new').length === 0", None,
                    f"{what}: the mark never went away (it lasts {MARK_MS} ms)", timeout=MARK_MS + 5000)
        bad = net_problems(net_info(pinned), expect_net(golden, NETWORK_TICKET, None, gates, roles))
        need(not bad, f"{what}, the drawing after the poll: {bad[0] if bad else ''}", *bad)
        following.wait("t => { const s = document.querySelector('section#net'); return !!s && s.dataset.ticket === t; }", default_ticket(golden),
                       f"{what}: the screen without an id did not follow the newest ticket to {default_ticket(golden)}", timeout=9000)
        sel = following.page.evaluate("document.querySelector('select#net-ticket').value")
        need(sel == default_ticket(golden), f"{what}: after following, select#net-ticket is {sel!r}, want {default_ticket(golden)}")
        pinned.audit(what)
        following.audit(what)
        ctx.close()


# --- z. the 1.2 degradation -------------------------------------------------------------------------------

def z_old(browser, book12):
    with Console(GOLDEN_12) as c:
        ctx = browser.new_context(viewport=DESKTOP)
        tab = Tab(ctx, c.base)
        info = net_open(tab, net_hash(), "z, a 1.2 logbook")
        words = table_words(tab)
        sentence = words["words"]["old_logbook"].format(version=version_of(book12))
        need("1.2" in sentence, f"z: the old_logbook sentence is {sentence!r}: it names no version")
        need(info["ticket"] == default_ticket(book12), f"z: #network over 1.2 shows {info['ticket']!r}, want {default_ticket(book12)}")
        checked = 0
        for t in book12["tickets"]:
            info = net_open(tab, net_hash(t["id"]), f"z, {t['id']}")
            exp = expect_net_old(book12, t["id"])
            bad = net_old_problems(info, exp, sentence)
            need(not bad, f"z, {t['id']}: {bad[0] if bad else ''}", *bad)
            if exp["gates"] is not None:
                need([g["gate"] for g in info["gates"]] == ["gates"], f"z, {t['id']}: the 1.2 edges are {[g['gate'] for g in info['gates']]}, want the one .net-gate[data-gate=gates]")
                checked += 1
            tab.audit(f"z, {t['id']}")
        need(checked >= 3, f"z: only {checked} 1.2 tickets have a ci or a rework line: the summary edge is hardly proved")
        ctx.close()
    with Console(GOLDEN) as c:
        ctx = browser.new_context(viewport=DESKTOP)
        tab = Tab(ctx, c.base)
        info = net_open(tab, net_hash(NETWORK_TICKET), "z, the 1.3 golden")
        need(sentence not in info["text"], f"z: the 1.3 golden says the 1.2 sentence {sentence!r}")
        ctx.close()


# --- s. (the network's part) no POST, no drag --------------------------------------------------------------

def net_nodrag(browser, bases):
    ctx = browser.new_context(viewport=DESKTOP)
    ctx.add_init_script(RECORD_EVENTS)
    tab = Tab(ctx, bases["golden"])
    net_open(tab, net_hash(NETWORK_TICKET), "s, the network")
    tab.page.click("#net-replay")
    tab.page.wait_for_timeout(300)
    tab.page.select_option("select#net-ticket", "0003")
    tab.page.wait_for_timeout(300)
    events = tab.page.evaluate("window.__events")
    need(len(events) > 5, f"s: the recorder saw {len(events)} registrations in a whole session on #network: it is not recording")
    bad = drag_problems(events, tab.page.evaluate("document.querySelectorAll('[draggable]').length"))
    need(not bad, f"s, #network: {bad[0] if bad else ''}", *bad)
    tab.audit("s, #network")
    ctx.close()


# --- q. (the network's part) contrast and focus -----------------------------------------------------------

# SVG text is painted with `fill`, not `color`: the walker reads the fill there.
NET_MEASURE_JS = MEASURE_JS.replace("fg = parse(s.color)", "fg = parse(el instanceof SVGElement && s.fill !== 'none' ? s.fill : s.color)")
NET_FOCUS_JS = "() => {" + COLOR_JS + """
  const a = document.activeElement;
  if (!a || a === document.body || !a.closest || !a.closest('main')) return null;
  const s = getComputedStyle(a), bg = bgOf(a).rgb, c = parse(s.outlineColor);
  return {tag: a.tagName.toLowerCase(), id: a.id, style: s.outlineStyle, width: parseFloat(s.outlineWidth), color: over(c, bg), bg};
}"""


def q_network(browser, bases):
    need(NET_MEASURE_JS != MEASURE_JS, "q: the network's walker reads the same colour as the board's: SVG text would be measured by `color`")
    for scheme in ("light", "dark"):
        ctx = browser.new_context(color_scheme=scheme, viewport=DESKTOP)
        tab = Tab(ctx, bases["golden"])
        net_open(tab, net_hash(NETWORK_TICKET), f"q ({scheme}), the network")
        items = tab.page.evaluate(NET_MEASURE_JS, "section#net")
        need(items and len(items) >= 30, f"q ({scheme}): the walker found {len(items or [])} texts in section#net, want a network's worth")
        bad = contrast_problems(items, f"q ({scheme}), #network")
        need(not bad, bad[0] if bad else "", *bad[:20])
        # Focus: every control the keyboard reaches in main has a 2 px outline at 3:1 (§6).
        tab.page.focus("select#net-ticket")
        stops = []
        for _ in range(60):
            info = tab.page.evaluate(NET_FOCUS_JS)
            if info:
                stops.append(info)
            tab.page.keyboard.press("Tab")
            if not tab.page.evaluate("() => !!document.activeElement && !!document.activeElement.closest && !!document.activeElement.closest('main')"):
                break
        need(len(stops) >= 3, f"q ({scheme}): the keyboard reached {len(stops)} controls in #network, want at least 3 (the ticket select, the replay button, a patch)")
        need(any(s["tag"] == "summary" for s in stops), f"q ({scheme}): the keyboard never reached a details.net-patch summary: {[s['tag'] for s in stops]}")
        for s in stops:
            bad = focus_problems(s)
            need(not bad, f"q ({scheme}): the focused {s['tag']}#{s['id']} on #network: {bad[0] if bad else ''}", *bad)
        # The label of the replay is text too.
        tab.page.click("#net-replay")
        tab.page.wait_for_timeout(100)
        items = tab.page.evaluate(NET_MEASURE_JS, "#net-replay-label")
        need(items, f"q ({scheme}): the replay label has no measurable text")
        bad = contrast_problems(items, f"q ({scheme}), the replay label")
        need(not bad, bad[0] if bad else "", *bad)
        tab.audit(f"q ({scheme}), #network")
        ctx.close()


# --- the checks that the checks themselves can fail ------------------------------------

def self_checks():
    agent = {"task": {"mcp": {"calls": [{"server": "notes", "tool": "search_notes", "count": 1}]}},
             "review": {"instructions": {"file": ".lights-out/roles/test-reviewer.md", "sha256": "abcdef1234567890", "base": "1a2b3c4d5e"}}}
    need(expected_agent_rows(agent) == {"MCP": "notes.search_notes ×1",
                                        "Reviewer instructions": ".lights-out/roles/test-reviewer.md (sha256 abcdef123456, from base 1a2b3c4)"},
         f"the back's agent rows are wrong: {expected_agent_rows(agent)}")
    need(expected_agent_rows({"task": {"mcp": None}, "review": {"instructions": None}}) == {}, "a null mcp or instructions gives a row")
    v = View(q="a/b c", feature="venues", collapsed=["ci-failed", "held"], card="0005")
    need(v.hash() == "#kanban?q=a%2Fb%20c&feature=venues&collapsed=ci-failed,held&card=0005", f"the hash writer is wrong: {v.hash()}")
    need(View().hash() == "#kanban", "the default view is not the bare #kanban")
    need(view_problems(v.hash(), v) is None, "a hash is not accepted for its own view")
    need(view_problems("#kanban?feature=venues&q=a", View(q="a", feature="venues")), "a hash with its keys out of order is accepted")
    need(view_problems("#kanban?q=b", View(q="a")), "a hash that says another search is accepted")
    need(view_problems("#kanban", View(q="a")), "a hash that omits the search is accepted")
    need(view_problems("#overview", View()), "a hash of another screen is accepted for the kanban")
    need(view_problems("#kanban?q=a&card=1", View(q="a")), "a hash with an extra key is accepted")
    need(read_hash("#kanban?collapsed=a%2Cb,c")[1] == {"collapsed": ["a", "b", "c"]}, "a collapsed list is not read with its comma, escaped or not")
    need(view_problems("#kanban?collapsed=b,a", View(collapsed=["a", "b"])) is None, "two collapsed columns are an ordered pair")
    need(view_problems("#kanban?collapsed=a", View(collapsed=["a", "b"])), "a hash with one collapsed column is accepted for two")
    need(not matches({"id": "0001", "title": "x", "perimeter": ["a/*"]}, q="b/c"), "a search for a path no glob matches matches")
    need(matches({"id": "0001", "title": "x", "perimeter": ["a/*"]}, q="a/b/c"), "a glob that crosses / does not match a path")
    need(matches({"id": "0001", "title": "Tidy", "perimeter": {"ok": False}}, q="tid"), "a title is not searched")
    need(not matches({"id": "0001", "title": "x", "perimeter": [], "feature": "f"}, feature="g"), "a filter on another feature matches")
    need(signature({"lanes": [""], "cols": [], "drawer": "1"}) != signature({"lanes": [""], "cols": [], "drawer": None}), "the signature ignores the drawer")
    need(text_diff("a\nb", "a\nc") and text_diff("a", "a") is None, "the text comparison is wrong")
    need(gate_line("# 1\n") .startswith("NO-GO: spec"), "gates/spec.sh does not refuse an empty spec")
    # ADR 0063: the rules and the comparisons of g-k, each shown to fail.
    book = json.loads(GOLDEN.read_text(encoding="utf-8"))
    turns = turns_of(book)
    by_id03 = next(t for t in book["tickets"] if t["id"] == "0003")  # at attempt 2 since ADR 0078's stub: the next is attempt 3
    need(sorted(i for i, e in turns.items() if e["turn"] == "you") == sorted(YOUR_TURN_GOLDEN), f"the now rules give {turns} over the golden")
    need(turns["0003"]["contains"] == ["dev-worker", f"attempt {by_id03['attempt'] + 1} of 4"] and turns["0008"]["contains"] == ["dev-worker", "attempt 2 of 4"],
         f"the rework line's words are {turns['0003']['contains']}")
    need(turns["0009"]["contains"] == ["spec gate's"] and turns["0009"]["href"] == "#ticket/0009", f"the question's rule is {turns['0009']}")
    need(turns["0001"]["turn"] == "done" and turns["0002"]["turn"] == "done", "a rolled-back and a human-judged held ticket are not done")
    you = {"turn": "you", "text": "Your turn: the spec gate's question", "hrefs": ["#ticket/0009"]}
    need(now_problems(you, turns["0009"]) is None, "a good line for a question is refused")
    need(now_problems({**you, "turn": "tower"}, turns["0009"]), "a line with the wrong data-turn is accepted")
    need(now_problems({**you, "text": "The spec gate's question"}, turns["0009"]), "a you line without 'Your turn' is accepted")
    need(now_problems({**you, "turn": "tower", "text": "Your turn to wait"}, turns["0003"]), "a tower line that says 'Your turn' is accepted")
    need(now_problems({**you, "text": "Your turn: the product role's question"}, turns["0009"]), "a question line that names the wrong asker is accepted")
    need(now_problems({**you, "hrefs": []}, turns["0009"]), "a line without its action is accepted")
    held = json.loads(json.dumps(book))
    two = next(t for t in held["tickets"] if t["id"] == "0002")
    two["release"]["version"] = held["launch"]["record"]["version"]
    two["outcome"] = {"verdict": "GO", "judge": "verify", "line": "GO: launchpad — held at 25%"}
    need(expected_now(two, held["launch"], 4)["turn"] == "you" and expected_now(two, held["launch"], 4)["href"] == "#launch",
         "a held ticket of the record's version is not a person's turn")
    held["launch"]["record"]["promoted"] = True
    need(expected_now(two, held["launch"], 4)["turn"] != "you", "a held ticket whose record was answered is still a person's turn")
    five = next(t for t in book["tickets"] if t["id"] == "0005")
    need(expected_now({**five, "wait": {**five["wait"], "holders": ["0003"]}}, book["launch"], 4)["turn"] == "stopped", "a ticket with holders is not stopped")
    order = [c["state"] for c in book["kanban"]]
    cols = [{"state": s, "band": BAND_OF.get(s, "other"), "name": "x", "empty": s != "held", "collapsed": False,
             "cards": 0 if s != "held" else 1, "w": 40 if s != "held" else 300} for s in order]
    fit = {"doc": {"sw": 1400, "cw": 1400}, "board": {"sw": 1300, "cw": 1300}, "cols": cols}
    need(fit_problems(fit, order) == [], f"a board that fits is refused: {fit_problems(fit, order)}")
    for what, bad in (("a page that scrolls sideways", {**fit, "doc": {"sw": 1500, "cw": 1400}}),
                      ("a board that scrolls sideways", {**fit, "board": {"sw": 1500, "cw": 1300}}),
                      ("columns out of the logbook's order", {**fit, "cols": cols[::-1]}),
                      ("an empty column that is wide", {**fit, "cols": [{**cols[0], "w": 41}] + cols[1:]}),
                      ("an empty column that is collapsed", {**fit, "cols": [{**cols[0], "collapsed": True}] + cols[1:]}),
                      ("a column with cards that is not marked", {**fit, "cols": [{**cols[0], "empty": False}] + cols[1:]}),
                      ("a column outside every band", {**fit, "cols": [{**cols[0], "band": None}] + cols[1:]}),
                      ("a column in the wrong band", {**fit, "cols": [{**cols[0], "band": "release"}] + cols[1:]}),
                      ("a band with no name", {**fit, "cols": [{**cols[0], "name": ""}] + cols[1:]}),
                      ("a column with cards that is narrow", {**fit, "cols": [{**c, "w": 100} if c["state"] == "held" else c for c in cols]})):
        need(fit_problems(bad, order), f"fit: {what} is accepted")
    phone = {"doc": {"sw": 390, "cw": 390}, "lefts": [10, 10, 11], "nav_tops": [5] * 6}
    need(stack_problems(phone) == [], f"a phone board that stacks is refused: {stack_problems(phone)}")
    for what, bad in (("a page that scrolls sideways", {**phone, "doc": {"sw": 900, "cw": 390}}),
                      ("columns side by side", {**phone, "lefts": [10, 200, 400]}),
                      ("a nav of two lines", {**phone, "nav_tops": [5, 5, 5, 40, 40, 40]}),
                      ("a nav of no links", {**phone, "nav_tops": []})):
        need(stack_problems(bad), f"stack: {what} is accepted")
    box = {"top": 700, "left": 10, "bottom": 740, "right": 300, "h": 40}
    need(inside(box, 1440, 900) and not inside({**box, "top": 880, "bottom": 920}, 1440, 900) and not inside({**box, "h": 0}, 1440, 900)
         and not inside(None, 1440, 900) and not inside({**box, "right": 500}, 390, 844), "the viewport test does not tell inside from outside")
    self_checks_0068(book)
    self_checks_0071()


def self_checks_0068(book):
    """ADR 0068's rules and comparisons (l-s), each shown to fail on a wrong input."""
    # The view: `turn` sits between priority and group.
    v = View(q="a", feature="f", priority="P0", turn="you", group="feature", empty="hide", collapsed=["held"], card="0009")
    need(v.hash() == "#kanban?q=a&feature=f&priority=P0&turn=you&group=feature&empty=hide&collapsed=held&card=0009", f"the hash writer is wrong with turn: {v.hash()}")
    need(view_problems(v.hash(), v) is None, "a hash with turn is not accepted for its own view")
    need(view_problems("#kanban?turn=you&priority=P0", View(priority="P0", turn="you")), "turn before priority is accepted")
    need(view_problems("#kanban?group=feature&turn=you", View(group="feature", turn="you")), "turn after group is accepted")
    need(view_problems("#kanban", View(turn="you")), "a hash with no turn is accepted for a view with it")
    need(view_problems("#kanban?turn=you", View()), "a hash with turn is accepted for a view without it")
    need(matches({"id": "0009", "title": "x"}, turn="you", you=("0009",)) and not matches({"id": "0003", "title": "x"}, turn="you", you=("0009",)),
         "the turn filter does not tell a person's ticket from the tower's")
    need(matches({"id": "0003", "title": "x"}, turn="", you=("0009",)), "no turn filter still hides a ticket")
    # The actor table and the badge's rule.
    need(set(ACTOR_OF_STEP) == set(tower.PRECONDITION) and set(ACTOR_OF_STEP.values()) <= set(ACTORS), "the actor table of this suite is not core/tower.py's steps")
    by_id = {t["id"]: t for t in book["tickets"]}
    turns = turns_of(book)
    want = {"0001": "done", "0002": "done", "0003": "dev", "0004": "you", "0005": "you", "0007": "you", "0008": "dev", "0009": "you", "0010": "done"}
    want.update({t["id"]: "stopped" for t in book["tickets"] if t.get("paused")})  # docs/adr/0149 §8
    got = {t["id"]: actor_of(t, turns[t["id"]]) for t in drawn(book)}
    need(got == want, f"the badge rule gives {got}, want {want}")
    answered = {"id": "9", "state": "questions", "questions": [{"question": "q", "answer": "a"}]}
    need(actor_of(answered, {"turn": "tower"}) == "product", "an answered question is not the product role's turn")
    need(actor_of({"id": "9", "state": "pr-opened"}, {"turn": "tower"}) == "gates" and actor_of({"id": "9", "state": "merged"}, {"turn": "tower"}) == "tower"
         and actor_of({"id": "9", "state": "main-green"}, {"turn": "tower"}) == "canary" and actor_of({"id": "9", "state": "review"}, {"turn": "tower"}) == "reviewer"
         and actor_of({"id": "9", "state": "spec-ready"}, {"turn": "tower"}) == "spec" and actor_of({"id": "9", "state": "requested"}, {"turn": "tower"}) == "product",
         "the badge of a tower step is wrong")
    need(actor_of({"id": "9", "state": "held"}, {"turn": "tower"}) is None, "a state with no step has a badge")
    need(actor_of({"id": "9", "state": "assigned"}, {"turn": "stopped"}) == "stopped", "a stopped ticket's badge is not stopped")
    # The hue: UTF-16 code units, not code points.
    need(hue_of("abc") == 0 and hue_of("a") == 1 and hue_of("") == 0, "the hue of a plain name is wrong")
    need(hue_of("\U0001F600") == 1 and ord("\U0001F600") % 6 == 4, "the hue of an astral character is not its two code units' sum")
    # The age: the boundaries, the run, the reference.
    need([age_text(s) for s in (0, 59, 3599, 3600, 86399, 86400, 3 * 86400 + 85000)] == ["0m", "0m", "59m", "1h", "23h", "1d", "3d"], "the age's units are wrong")
    ref = snapshot_ref(book)
    two_histories = {"tickets": [{"history": [{"at": "2026-01-01T00:00:00Z"}]}, {"history": [{"at": "2026-02-01T00:00:00Z"}, {"at": "2025-01-01T00:00:00Z"}]}]}
    need(snapshot_ref(two_histories) == "2026-02-01T00:00:00Z", "the snapshot's reference is not the newest `at` of every ticket")
    then = "2026-11-07T08:10:07Z"  # 0009's own newest entry
    need(expected_age(by_id["0004"], then) == ("2026-11-03T09:01:00Z", "3d"), f"the age of 0004 is {expected_age(by_id['0004'], then)}: the run of assigned starts at 09:01")
    need(expected_age(by_id["0009"], then) == (then, "0m"), f"the age of 0009 is {expected_age(by_id['0009'], then)}")
    stale = json.loads(json.dumps(by_id["0003"]))
    stale["history"][-1]["state"] = "pr-opened"
    need(expected_age(stale, ref) is None, "a ticket whose last history entry is not its state has an age")
    need(expected_age(by_id["0009"], READ_AT)[1] == "5d", f"the live age is {expected_age(by_id['0009'], READ_AT)}")
    need(expected_pips(by_id["0007"], book) == (4, 4) and expected_pips(by_id["0001"], book) == (4, 1) and expected_pips(by_id["0003"], book) == (4, by_id["0003"]["attempt"]),
         "the pips are wrong: 0007 (4, 4), 0001 (4, 1), 0003 (4, its attempt)")
    self_checks_why(book)
    need(expected_pips(by_id["0001"], {"thresholds": []}) is None and expected_pips({**by_id["0001"], "attempt": "x"}, book) is None, "unreadable pips are not left out")
    # The face: every ticket's good face is accepted; each wrong one is refused.

    def good_face(t, exp, ref):
        labels = ([{"kind": "priority", "hue": None, "text": t["priority"]}] if t.get("priority") else []) + \
                 ([{"kind": "feature", "hue": str(hue_of(t["feature"])), "text": t["feature"]}] if t.get("feature") else [])
        age, pips, who = expected_age(t, ref), expected_pips(t, book), actor_of(t, exp)
        return {"id": t["id"], "labels": labels, "title": norm(t["title"]), "marks": [], "nows": 1, "who": [who] if who else [],
                "age": [{"datetime": age[0], "text": age[1]}] if age else [],
                "pips": [{"max": str(pips[0]), "filled": str(pips[1]), "pip": pips[0], "on": pips[1]}] if pips else []}
    for t in book["tickets"]:
        bad = face_problems(good_face(t, turns[t["id"]], ref), t, turns[t["id"]], book, ref)
        need(bad == [], f"a good face of {t['id']} is refused: {bad}")
    nine, seven, two = by_id["0009"], by_id["0007"], by_id["0002"]
    face9, face7, face2 = good_face(nine, turns["0009"], ref), good_face(seven, turns["0007"], ref), good_face(two, turns["0002"], ref)
    for what, face, t in (("a priority label missing", {**face9, "labels": face9["labels"][1:]}, nine),
                          ("a label of another kind", {**face9, "labels": face9["labels"] + [{"kind": "owner", "hue": None, "text": "x"}]}, nine),
                          ("a wrong hue", {**face9, "labels": [face9["labels"][0], {**face9["labels"][1], "hue": str((hue_of("waiting-list") + 1) % 6)}]}, nine),
                          ("a wrong priority text", {**face9, "labels": [{**face9["labels"][0], "text": "P1"}, face9["labels"][1]]}, nine),
                          ("a title that is not the name", {**face9, "title": "other"}, nine),
                          ("two now lines", {**face9, "nows": 2}, nine),
                          ("a wrong actor", {**face9, "who": ["tower"]}, nine),
                          ("no actor", {**face9, "who": []}, nine),
                          ("a badge for a state with no step", {**face2, "who": ["tower"]}, two),
                          ("a wrong time", {**face9, "age": [{"datetime": "2026-11-07T08:10:07Z", "text": "99d"}]}, nine),
                          ("a time on a ticket that has none", {**face9, "age": []}, nine),
                          ("pips of another size", {**face7, "pips": [{**face7["pips"][0], "pip": 3}]}, seven),
                          ("pips filled wrong", {**face7, "pips": [{**face7["pips"][0], "on": 2}]}, seven),
                          ("pips where there is no attempt", {**face9, "pips": face7["pips"]}, nine)):
        need(face_problems(face, t, turns[t["id"]], book, ref), f"face: {what} is accepted")
    need(mark_problems({"marks": ["Wait"]}, {"title": "Add a waitlist"}, "wait") is None, "a mark of the match is refused")
    need(mark_problems({"marks": []}, {"title": "Add a waitlist"}, "wait"), "a title that holds the match and shows no mark is accepted")
    need(mark_problems({"marks": ["wait"]}, {"title": "Tidy the README"}, "wait"), "a mark on a title that does not hold the match is accepted")
    need(mark_problems({"marks": ["waitl"]}, {"title": "Add a waitlist"}, "wait"), "a mark wider than the match is accepted")
    # The back.
    exp9 = turns["0009"]
    stages = [{"band": b, "mark": "done"} for b in STAGES]
    good = {"exists": True, "open": True, "modal": True, "drawers": 1, "drawer": "0009", "inside": True, "nows": ["Your turn"], "acts": [{"href": "#ticket/0009", "primary": True}],
            "stage_lists": 1, "stages": stages, "phases": ["a", "b"], "questions": ["no ## Perimeter section"], "link": 1,
            "rect": {"w": 700, "h": 800}, "hash": "#kanban?card=0009", "history": 1, "active": {"card": None, "inBoard": False}}
    args = ("0009", "Your turn", stages, ["a", "b"], exp9, "no ## Perimeter section")
    need(back_problems(good, *args) == [], f"a good back is refused: {back_problems(good, *args)}")
    for what, bad in (("a closed dialog", {**good, "open": False}), ("a dialog that is not modal", {**good, "modal": False}),
                      ("a drawer of another ticket", {**good, "drawer": "0007"}), ("two drawers", {**good, "drawers": 2}),
                      ("the focus outside", {**good, "inside": False}), ("another now line", {**good, "nows": ["The tower"]}),
                      ("two now lines", {**good, "nows": ["Your turn", "Your turn"]}), ("another strip", {**good, "stages": stages[::-1]}),
                      ("other rows", {**good, "phases": ["b", "a"]}), ("no action", {**good, "acts": []}),
                      ("an action that is not primary", {**good, "acts": [{"href": "#ticket/0009", "primary": False}]}),
                      ("an action to elsewhere", {**good, "acts": [{"href": "#launch", "primary": True}]}),
                      ("two actions", {**good, "acts": good["acts"] * 2}), ("no question text", {**good, "questions": []}),
                      ("no link to the timeline", {**good, "link": 0})):
        need(back_problems(bad, *args), f"back: {what} is accepted")
    closed = {"open": False, "drawers": 0, "hash": "#kanban", "active": {"card": "0009"}}
    need(closed_problems(closed, "0009") == [], f"a closed back is refused: {closed_problems(closed, '0009')}")
    for what, bad in (("still open", {**closed, "open": True}), ("a drawer left", {**closed, "drawers": 1}), ("card= left", {**closed, "hash": "#kanban?card=0009"}),
                      ("the focus on another card", {**closed, "active": {"card": "0003"}}), ("the focus nowhere", {**closed, "active": None})):
        need(closed_problems(bad, "0009"), f"closed: {what} is accepted")
    # The flight and the announcement.
    moved = {"moved": True, "from": MOVED_FROM, "col": MOVED_TO, "live": "polite", "announce": f"{MOVED_ID} moved from {MOVED_FROM} to {MOVED_TO}", "animated": 2}
    need(flight_problems(moved, False) == [] and flight_problems({**moved, "animated": 0}, True) == [], "a good flight is refused")
    for what, bad, reduced in (("a card not marked", {**moved, "moved": False}, False), ("a wrong data-from", {**moved, "from": "review"}, False),
                               ("the card in the old column", {**moved, "col": MOVED_FROM}, False), ("a region that is not polite", {**moved, "live": "assertive"}, False),
                               ("an empty announcement", {**moved, "announce": ""}, False),
                               ("an announcement that swaps the states", {**moved, "announce": f"{MOVED_ID} moved from {MOVED_TO} to {MOVED_FROM}"}, False),
                               ("an announcement with no id", {**moved, "announce": f"moved from {MOVED_FROM} to {MOVED_TO}"}, False),
                               ("no animation without reduced motion", {**moved, "animated": 0}, False),
                               ("an animation with reduced motion", moved, True)):
        need(flight_problems(bad, reduced), f"flight: {what} is accepted")
    mv = moved_logbook(book)
    need(next(c for c in mv["kanban"] if c["state"] == MOVED_TO)["tickets"] == [MOVED_ID] and MOVED_ID not in next(c for c in mv["kanban"] if c["state"] == MOVED_FROM)["tickets"]
         and next(t for t in mv["tickets"] if t["id"] == MOVED_ID)["state"] == MOVED_TO, "the moved logbook does not move the card")
    # The long column.
    okcol = {"sh": 2000, "ch": 800, "overflow": "auto", "top": 400, "gap": 0, "h3_top": 60, "vh": 900, "sw": 1440, "cw": 1440}
    need(long_problems(okcol) == [], f"a good long column is refused: {long_problems(okcol)}")
    for what, bad in (("a column that does not overflow", {**okcol, "sh": 800}), ("overflow visible", {**okcol, "overflow": "visible"}),
                      ("a column that does not scroll", {**okcol, "top": 0}), ("a header that scrolled away", {**okcol, "gap": -400, "h3_top": -340}),
                      ("a header below the viewport", {**okcol, "h3_top": 950, "gap": 0}), ("a page that scrolls sideways", {**okcol, "sw": 1500}), ("no column", None)):
        need(long_problems(bad), f"long column: {what} is accepted")
    # Contrast: the formula on known pairs, and each way to fail.
    need(abs(contrast((0, 0, 0), (255, 255, 255)) - 21) < 1e-9, "black on white is not 21:1")
    need(abs(contrast((255, 255, 255), (0, 0, 0)) - 21) < 1e-9, "the contrast depends on the order")
    need(abs(contrast((0x76, 0x76, 0x76), (255, 255, 255)) - 4.54) < 0.01, f"#767676 on white is {contrast((0x76, 0x76, 0x76), (255, 255, 255)):.3f}, want about 4.54")
    need(contrast((0x77, 0x77, 0x77), (255, 255, 255)) < 4.5, "#777777 on white reaches 4.5:1")
    need(is_large(24, 400) and is_large(18.66, 700) and not is_large(18.66, 400) and not is_large(18, 700) and not is_large(14, 700), "the large-text rule is wrong")
    ink = {"tag": "p", "cls": "x", "text": "t", "image": False, "px": 14, "weight": 400}
    need(contrast_problems([{**ink, "fg": (0x76, 0x76, 0x76), "bg": (255, 255, 255)}], "w") == [], "text at 4.54:1 is refused")
    need(contrast_problems([{**ink, "fg": (0x80, 0x80, 0x80), "bg": (255, 255, 255)}], "w"), "grey 14px text at 3.95:1 is accepted")
    need(contrast_problems([{**ink, "fg": (0x80, 0x80, 0x80), "bg": (255, 255, 255), "px": 24}], "w") == [], "large text at 3.95:1 is refused")
    need(contrast_problems([{**ink, "fg": (0x95, 0x95, 0x95), "bg": (255, 255, 255), "px": 24}], "w"), "large text at 2.9:1 is accepted")
    need(contrast_problems([{**ink, "fg": (0, 0, 0), "bg": (255, 255, 255), "image": True}], "w"), "a text over a background-image is accepted")
    outline = {"style": "solid", "width": 2.0, "color": (0, 0, 0), "bg": (255, 255, 255)}
    need(focus_problems(outline) == [], f"a good focus ring is refused: {focus_problems(outline)}")
    for what, bad in (("no outline", {**outline, "style": "none"}), ("a 1px outline", {**outline, "width": 1.0}),
                      ("a pale outline", {**outline, "color": (0xcc, 0xcc, 0xcc)}), ("no card reached", None)):
        need(focus_problems(bad), f"focus: {what} is accepted")
    # No drag.
    need(drag_problems(["click", "keydown"], 0) == [], "a session with no drag listener is refused")
    for what, events, draggable in (("dragstart", ["click", "dragstart"], 0), ("dragover", ["dragover"], 0), ("drop", ["drop"], 0), ("draggable", ["click"], 1)):
        need(drag_problems(events, draggable), f"no drag: {what} is accepted")


def self_checks_0071():
    """ADR 0071: the expectations and every comparison of t-z, each shown to fail on a wrong input. They run over a small logbook
    written here, not over the golden: the golden is the reader's output, and these checks must stand before it exists."""
    import copy
    gates = ["risk", "secrets", "mutation", "test-proof"]
    roles = ["architect", "dev-worker", "ops-triage", "product", "release", "test-reviewer"]
    err = "withheld: the secrets gate did not say GO on attempt 2"
    row = lambda g, v, d="": {"gate": g, "verdict": v, "line": f"{v}: {g}" + (f" — {d}" if d else "")}  # noqa: E731
    mini = {"schema": "lights-out/logbook/1.3", "thresholds": [{"key": "REWORK_MAX_ATTEMPTS", "value": "4"}],
            "releases": [{"version": "1.0", "ticket": "0010", "verdict": "held", "answer": {"answer": "GO", "by": "bob", "via": "cli"},
                          "stages": [{"pct": 5, "verdict": "GO"}, {"pct": 25, "verdict": "GO"}]},
                         {"version": "2.0", "ticket": "0011", "verdict": "held", "answer": None, "stages": [{"pct": 5, "verdict": "NO-GO: x — y"}]}],
            "tickets": [
                {"id": "0010", "title": "T", "updated_at": "2026-01-02T00:00:00Z", "attempt": 2, "state": "held", "perimeter": ["a/*"],
                 "tasks": [{"role": "dev-worker", "attempt": 1, "harness": "network", "model": None,
                            "members": [{"id": "a", "harness": "replay", "model": "m", "replayed": True, "hand_written": None},
                                        {"id": "b", "harness": "replay", "model": None, "replayed": True, "hand_written": True}],
                            "patch": {"text": "diff A\n", "bytes": 7, "truncated": False}},
                           {"role": "dev-worker", "attempt": 2, "harness": "network", "model": None,
                            "members": [{"id": "a", "harness": "replay", "model": "m", "replayed": True, "hand_written": None},
                                        {"id": "b", "harness": "replay", "model": None, "replayed": True, "hand_written": True}],
                            "patch": {"ok": False, "error": err}}],
                 "rework": [{"attempt": 1, "gates": [row("risk", "GO", "low"), row("mutation", "NO-GO", "3 survived")]}],
                 "ci": {"gates": [row("risk", "GO"), row("secrets", "GO"), row("mutation", "GO")]},
                 "review": {"role": "test-reviewer", "verdict": "approved"}, "product": {"consulted": False}, "release": {"version": "1.0"},
                 "files": [{"path": "a/x.py", "glob": "a/*", "member": "a", "attempts": [1, 2], "tests": ["t/x.py"], "adrs": ["0005"], "held_by": ["0002"]}]},
                {"id": "0011", "title": "U", "updated_at": "2026-01-01T00:00:00Z", "attempt": None, "state": "held", "perimeter": ["b/*"],
                 "tasks": [], "rework": [], "ci": None, "review": None, "product": {"consulted": True}, "release": {"version": "2.0"}, "files": []},
                {"id": "0012", "title": "V", "updated_at": "2026-01-02T00:00:00Z", "attempt": None, "state": "opened", "perimeter": [],
                 "tasks": [], "rework": [], "ci": None, "review": None, "product": None, "release": None, "files": None}]}
    need(default_ticket(mini) == "0012", f"the default ticket of the small logbook is {default_ticket(mini)}: ties go to the highest id")
    mini["tickets"][2]["updated_at"] = None
    need(default_ticket(mini) == "0010", "a ticket with no updated_at is not last")
    need(attempts_of(mini["tickets"][0]) == [1, 2] and attempts_of(mini["tickets"][1]) == [], "the attempts are wrong")
    need(version_of(mini) == "1.3", "the version is wrong")
    need(len(makefile_gates()) == 8 and "mutation" in makefile_gates() and len(roles_dirs()) == 6, f"the Makefile's gates {makefile_gates()} or roles/ {roles_dirs()} are not read")
    exp = expect_net(mini, "0010", None, gates, roles)
    need(exp["gates"] == [("risk", "GO"), ("secrets", "GO"), ("mutation", "GO"), ("test-proof", "not-run")], f"the gates of the latest attempt are {exp['gates']}")
    need(expect_net(mini, "0010", 1, gates, roles)["gates"] == [("risk", "GO"), ("mutation", "NO-GO"), ("secrets", "not-run"), ("test-proof", "not-run")],
         "the gates of attempt 1 are not the rework entry's, then the rest as not-run")
    need([r for r, v in exp["ran"].items() if v] == ["dev-worker", "test-reviewer"], f"the roles that ran are {exp['ran']}")
    need(expect_net(mini, "0011", None, gates, roles)["human"]["verdict"] == "waiting" and expect_net(mini, "0011", None, gates, roles)["stages"] == [("5", "NO-GO")]
         and expect_net(mini, "0012", None, gates, roles)["human"]["verdict"] == "not-reached" and expect_net(mini, "0011", None, gates, roles)["ran"]["product"],
         "a held release with no answer is not waiting, or a NO-GO stage is a GO, or a ticket with no release is reached, or product did not run")
    info = {"ticket": "0010", "schema": "lights-out/logbook/1.3", "tower": True,
            "roles": [{"role": r, "ran": "true" if r in ("dev-worker", "test-reviewer") else "false"} for r in roles],
            "workers": [{"worker": "a", "harness": "replay", "model": "m", "replayed": "true", "hand": "false"},
                        {"worker": "b", "harness": "replay", "model": "", "replayed": "true", "hand": "true"}],
            "gates": [{"gate": g, "verdict": v, "attempt": "2"} for g, v in exp["gates"]],
            "review": "approved", "rework": {"count": "1", "max": "4"},
            "stages": [{"pct": "5", "verdict": "GO"}, {"pct": "25", "verdict": "GO"}],
            "human": {"verdict": "GO", "text": "Held at 25%: answered GO by bob through cli"},
            "stream": [{"attempt": "2", "text": "attempt 2 a b", "lines": [{"gate": g, "verdict": "GO", "text": f"GO: {g}"} for g in ("risk", "secrets", "mutation")],
                        "patch": {"truncated": None, "open": True, "text": err}},
                       {"attempt": "1", "text": "attempt 1 a b",
                        "lines": [{"gate": "risk", "verdict": "GO", "text": "GO: risk — low"}, {"gate": "mutation", "verdict": "NO-GO", "text": "NO-GO: mutation — 3 survived"}],
                        "patch": {"truncated": "false", "open": False, "text": "diff A\n"}}],
            "files": [{"path": "a/x.py", "glob": "a/*", "member": "a", "held": "0002", "tests": "t/x.py", "adrs": ["#adr/0005"]}],
            "facts": ["a fact"], "label": None, "replay": "off", "row": None}
    need(net_problems(info, exp) == [], f"a screen that is what the record says is refused: {net_problems(info, exp)}")
    need(net_problems(None, exp), "a page with no section#net is accepted")

    def mutated(what, change):
        bad = copy.deepcopy(info)
        change(bad)
        need(net_problems(bad, exp), f"net_problems accepts {what}")

    mutated("another ticket", lambda i: i.update(ticket="0011"))
    mutated("a schema of another version", lambda i: i.update(schema="lights-out/logbook/1.2"))
    mutated("no tower", lambda i: i.update(tower=False))
    mutated("five roles", lambda i: i["roles"].pop())
    mutated("a role that ran, dark", lambda i: i["roles"][1].update(ran="false"))
    mutated("a role that did not run, lit", lambda i: i["roles"][0].update(ran="true"))
    mutated("a worker on another model", lambda i: i["workers"][0].update(model="x"))
    mutated("a worker with a model that has none", lambda i: i["workers"][1].update(model="m"))
    mutated("a hand-written worker not marked", lambda i: i["workers"][1].update(hand="false"))
    mutated("a model-run worker marked hand-written", lambda i: i["workers"][0].update(hand="true"))
    mutated("a replayed worker not marked", lambda i: i["workers"][0].update(replayed="false"))
    mutated("a missing worker", lambda i: i["workers"].pop())
    mutated("another harness", lambda i: i["workers"][0].update(harness="adk"))
    mutated("a gate with the wrong verdict", lambda i: i["gates"][0].update(verdict="NO-GO"))
    mutated("a gate that ran, not-run", lambda i: i["gates"][1].update(verdict="not-run"))
    mutated("gates out of the order run", lambda i: i["gates"].reverse())
    mutated("a missing not-run gate", lambda i: i["gates"].pop())
    mutated("an edge with no attempt", lambda i: i["gates"][0].update(attempt=None))
    mutated("an edge of another attempt", lambda i: i["gates"][0].update(attempt="1"))
    mutated("another review verdict", lambda i: i.update(review="changes-requested"))
    mutated("no rework loop", lambda i: i.update(rework=None))
    mutated("another rework count", lambda i: i["rework"].update(count="2"))
    mutated("no rework max", lambda i: i["rework"].update(max=None))
    mutated("a canary stage missing", lambda i: i["stages"].pop())
    mutated("a stage with the wrong verdict", lambda i: i["stages"][0].update(verdict="NO-GO"))
    mutated("no human gate", lambda i: i.update(human=None))
    mutated("a human gate waiting", lambda i: i["human"].update(verdict="waiting"))
    mutated("a human gate that does not say who", lambda i: i["human"].update(text="Held at 25%: answered GO through cli"))
    mutated("a stream oldest first", lambda i: i["stream"].reverse())
    mutated("a changed gate line", lambda i: i["stream"][1]["lines"][1].update(text="NO-GO: mutation — 4 survived"))
    mutated("a line with another verdict", lambda i: i["stream"][1]["lines"][1].update(verdict="GO"))
    mutated("a missing line", lambda i: i["stream"][0]["lines"].pop())
    mutated("a stream entry that names no worker", lambda i: i["stream"][0].update(text="attempt 2"))
    mutated("a changed patch", lambda i: i["stream"][1]["patch"].update(text="diff B\n"))
    mutated("a truncated flag that is wrong", lambda i: i["stream"][1]["patch"].update(truncated="true"))
    mutated("no patch", lambda i: i["stream"][1].update(patch=None))
    mutated("a withheld patch with another reason", lambda i: i["stream"][0]["patch"].update(text="nothing"))
    mutated("the wrong patch open", lambda i: i["stream"][1]["patch"].update(open=True))
    mutated("a file row of another glob", lambda i: i["files"][0].update(glob="b/*"))
    mutated("a file row of another member", lambda i: i["files"][0].update(member="b"))
    mutated("a file held by another", lambda i: i["files"][0].update(held="0003"))
    mutated("a file with no test", lambda i: i["files"][0].update(tests="none"))
    mutated("an ADR link that is not #adr/NNNN", lambda i: i["files"][0].update(adrs=["#adrs?q=0005"]))
    mutated("a file with no ADR link", lambda i: i["files"][0].update(adrs=[]))
    mutated("a file row missing", lambda i: i.update(files=[]))
    mutated("a screen with no fact", lambda i: i.update(facts=[]))
    # A network ticket's tests: files with no row is a problem only when the record has files.
    need(net_problems({**info, "files": []}, {**exp, "files": None}) == [], "a record with unread files still demands file rows")
    # §6: the 1.2 degradation.
    sentence = "this logbook (1.2) records no patches or gate lines"
    old = {"gates": [{"gate": "gates", "verdict": "NO-GO", "attempt": "1"}], "stream_text": f"attempt 1 {sentence}", "text": f"{sentence} a/* {sentence}",
           "stream": [{"lines": []}]}
    exp_old = {"gates": [("gates", "NO-GO")], "perimeter": ["a/*"]}
    need(net_old_problems(old, exp_old, sentence) == [], f"a good 1.2 screen is refused: {net_old_problems(old, exp_old, sentence)}")
    for what, bad in (("two edges", {**old, "gates": old["gates"] + [{"gate": "risk", "verdict": "GO", "attempt": "1"}]}),
                      ("another verdict", {**old, "gates": [{"gate": "gates", "verdict": "GO", "attempt": "1"}]}),
                      ("a stream that does not say it", {**old, "stream_text": "attempt 1"}),
                      ("a sentence said once", {**old, "text": f"{sentence} a/*"}),
                      ("no perimeter", {**old, "text": f"{sentence} {sentence}"}),
                      ("gate lines in a 1.2 stream", {**old, "stream": [{"lines": [{"gate": "risk"}]}]})):
        need(net_old_problems(bad, exp_old, sentence), f"the 1.2 check accepts {what}")
    need(net_old_problems(None, exp_old, sentence), "a 1.2 check accepts a page with no section#net")
    t12 = {"id": "1", "attempt": 2, "rework": [{"attempt": 2, "line": "NO-GO: gates — x"}], "ci": {"verdict": "GO"}, "tasks": [], "perimeter": []}
    need(expect_net_old({"tickets": [t12]}, "1")["gates"] == [("gates", "NO-GO")] and expect_net_old({"tickets": [{**t12, "rework": []}]}, "1")["gates"] == [("gates", "GO")]
         and expect_net_old({"tickets": [{**t12, "rework": [], "ci": None}]}, "1")["gates"] is None, "the 1.2 summary edge's rule is wrong")
    # The CLI's facts: the lines that start with a space, outside the patch block.
    view = "ticket 0010 — T · attempt 2\ngraph\n  role dev-worker: ran\n   gate risk:   GO\nstream\n  attempt 2\n--- patch of attempt 2 ---\n  not a fact\n--- end of patch ---\nfiles by perimeter\n  a/x.py\n"
    need(cli_facts(view) == {"role dev-worker: ran", "gate risk: GO", "attempt 2", "a/x.py"}, f"the CLI's facts are read as {sorted(cli_facts(view))}")
    need(fact_problems(["a"], ["a"]) == [] and fact_problems(["a", "b"], ["a"]) and fact_problems(["a"], ["a", "b"]) and fact_problems([], []),
         "the fact comparison does not see an extra, a missing or an empty set")
    # The link.
    need(net_hash() == "#network" and net_hash("0010") == "#network/0010" and net_hash("0010", 1) == "#network/0010?attempt=1"
         and net_hash("0010", 1, True) == "#network/0010?attempt=1&replay=1" and net_hash("", "", True) == "#network?replay=1", "the link writer is wrong")
    need(net_hash_problems("#network/0010?attempt=1", net_hash("0010", 1)) is None and net_hash_problems("#network/0010?replay=1&attempt=1", net_hash("0010", 1, True))
         and net_hash_problems("#network/0010", net_hash()) and net_hash_problems("#kanban", net_hash()), "the link comparison is wrong")
    # The replay.
    static = ["a", "b", "c"]
    on = {"replay": "on", "row": "1", "label": {"visible": True, "text": REPLAY_LABEL}, "facts": ["a"], "rework": {"count": "0"}}
    need(replay_problems(on, "on", 1, static, 1, 0) == [], f"a good replay frame is refused: {replay_problems(on, 'on', 1, static, 1, 0)}")
    done = {**on, "replay": "done", "row": "5", "facts": static, "rework": {"count": "1"}}
    need(replay_problems(done, "done", 5, static, 1, 0) == [], f"a good final frame is refused: {replay_problems(done, 'done', 5, static, 1, 0)}")
    for what, frame, args in (("another state", {**on, "replay": "done"}, ("on", 1)), ("another row", {**on, "row": "2"}, ("on", 1)),
                              ("no label", {**on, "label": None}, ("on", 1)), ("a hidden label", {**on, "label": {"visible": False, "text": REPLAY_LABEL}}, ("on", 1)),
                              ("another label", {**on, "label": {"visible": True, "text": "Replay"}}, ("on", 1)),
                              ("a fact the static drawing lacks", {**on, "facts": ["a", "z"]}, ("on", 1)),
                              ("a final frame that lacks a fact", {**done, "facts": ["a", "b"]}, ("done", 5)),
                              ("a whole drawing at row 0", {**on, "row": "0", "facts": static}, ("on", 0)),
                              ("a rework count above its final", {**on, "rework": {"count": "2"}}, ("on", 1)),
                              ("a final rework count that is short", {**done, "rework": {"count": "0"}}, ("done", 5))):
        need(replay_problems(frame, args[0], args[1], static, 1, 0), f"the replay check accepts {what}")
    need(replay_problems({**on, "rework": {"count": "0"}}, "on", 1, static, 1, 1), "a rework count that went back is accepted")
    # Live.
    announce = {"live": "polite", "text": "0010 attempt 2: mutation NO-GO", "animated": 2}
    need(live_problems(1, announce, False) == [] and live_problems(1, {**announce, "animated": 0}, True) == [], "a good live answer is refused")
    for what, args in (("no mark", (0, announce, False)), ("an assertive region", (1, {**announce, "live": "assertive"}, False)),
                       ("an announcement that does not name the ticket", (1, {**announce, "text": "something moved"}, False)),
                       ("motion that did not run", (1, {**announce, "animated": 0}, False)), ("motion under reduced motion", (1, announce, True))):
        need(live_problems(*args), f"the live check accepts {what}")
    # The colour the walker reads on SVG text, and the files the screen draws.
    need(NET_MEASURE_JS != MEASURE_JS and "s.fill" in NET_MEASURE_JS, "the network's contrast walker does not read an SVG text's fill")
    need(NET_MEASURE_JS.count(": s.color)") == 1 and "parse(s.color)" not in NET_MEASURE_JS, "the network's walker lost the colour of HTML text")


# --- ae. the flow strip (docs/adr/0085 §6) -------------------------------------------------------

FLOW_NAMES = {"ticket": "ticket", "perimeter": "perimeter", "pr": "PR", "canary": "canary", "human": "human gate", "full": "100%"}
FLOW_WORDS = {"GO": "GO", "NO-GO": "NO-GO", "running": "running", "not-reached": "not reached"}


def flow_name(n):
    return n["gate"] if n["node"] == "gate" else FLOW_NAMES[n["node"]]


def flow_label(flow):
    """The strip's accessible name on a card's face: every node's name and verdict, in order."""
    return "Flow: " + ", ".join(f"{flow_name(n)} {FLOW_WORDS[n['verdict']]}" for n in flow)


def flow_expect(flow):
    return [{"node": n["node"], "gate": n["gate"] or "", "verdict": n["verdict"]} for n in flow]


FACE_FLOW_JS = """() => [...document.querySelectorAll('.card[data-id]')].map((c) => {
  const ol = c.querySelector('ol.flow');
  if (!ol) return {id: c.dataset.id, strip: null};
  return {id: c.dataset.id, role: ol.getAttribute('role'), label: ol.getAttribute('aria-label'),
    focusable: [...ol.querySelectorAll('[tabindex], a, button')].length,
    nodes: [...ol.querySelectorAll('li.flow-node')].map((li) => ({node: li.dataset.node, gate: li.dataset.gate || '',
      verdict: li.dataset.verdict, title: li.getAttribute('title')}))};
})"""
DETAIL_FLOW_JS = """(sel) => {
  const ol = document.querySelector(sel);
  if (!ol) return null;
  return [...ol.querySelectorAll('li.flow-node')].map((li) => {
    const id = li.getAttribute('aria-describedby'), why = id ? document.getElementById(id) : null;
    return {node: li.dataset.node, gate: li.dataset.gate || '', verdict: li.dataset.verdict, tabindex: li.getAttribute('tabindex'),
      seconds: li.dataset.seconds === undefined ? null : Number(li.dataset.seconds),
      text: li.textContent.replace(/\\s+/g, ' ').trim(), why: why ? why.textContent.replace(/\\s+/g, ' ').trim() : null,
      inside: why ? li.contains(why) : false};
  });
}"""
WHY_SHOWN_JS = """(sel) => {
  const li = document.querySelector(sel);
  const why = li && li.getAttribute('aria-describedby') ? document.getElementById(li.getAttribute('aria-describedby')) : null;
  if (!why) return null;
  const s = getComputedStyle(why), r = why.getBoundingClientRect();
  return {shown: s.display !== 'none' && s.visibility === 'visible' && r.width > 0 && r.height > 0, text: why.textContent.replace(/\\s+/g, ' ').trim()};
}"""
FLOW_FOCUS_JS = "() => {" + COLOR_JS + """
  const a = document.activeElement;
  if (!a || !a.classList.contains('flow-node')) return null;
  const s = getComputedStyle(a);
  const bg = bgOf(a.parentElement).rgb, c = parse(s.outlineColor);
  return {node: a.dataset.node, gate: a.dataset.gate || '', style: s.outlineStyle, width: parseFloat(s.outlineWidth), color: over(c, bg), bg};
}"""


def node_sel(scope, n):
    gate = f"[data-gate='{n['gate']}']" if n["node"] == "gate" else ""
    return f"{scope} li.flow-node[data-node='{n['node']}']{gate}"


def detail_problems(got, flow, where):
    """Why the detailed strip GOT is not the logbook's FLOW: nodes, tab stops, the why's text, the time."""
    if got is None:
        return [f"{where}: no strip"]
    bad = []
    if [{k: g[k] for k in ("node", "gate", "verdict")} for g in got] != flow_expect(flow):
        bad.append(f"{where}: the nodes are {[(g['node'], g['gate'], g['verdict']) for g in got]}, the logbook's are {flow_expect(flow)}")
        return bad
    for g, n in zip(got, flow):
        name = flow_name(n)
        if g["tabindex"] != "0":
            bad.append(f"{where}: node {name} is not a tab stop (tabindex {g['tabindex']!r})")
        if (n["line"] or None) != (g["why"] or None) or (n["line"] and not g["inside"]):
            bad.append(f"{where}: node {name}'s .flow-why is {g['why']!r}, the logbook's line is {n['line']!r}")
        if not g["text"].startswith(name):
            bad.append(f"{where}: node {name}'s text {g['text']!r} does not start with its name")
        if g["seconds"] != n["seconds"]:
            bad.append(f"{where}: node {name} has data-seconds {g['seconds']}, the logbook's seconds are {n['seconds']}")
    return bad


def self_checks_flow(golden):
    t10 = next(t for t in golden["tickets"] if t["id"] == "0010")
    need(len(t10.get("flow") or []) == 14, "ae: the golden's 0010 has no fourteen-node flow")
    label = flow_label(t10["flow"])
    need(label.startswith("Flow: ticket GO, perimeter GO, risk GO") and label.endswith("human gate GO, 100% GO"), f"ae self-check: the label is {label!r}")
    good = [{"node": n["node"], "gate": n["gate"] or "", "verdict": n["verdict"], "tabindex": "0", "seconds": n["seconds"],
             "text": flow_name(n) + " ✓", "why": n["line"], "inside": True} for n in t10["flow"]]
    need(detail_problems(good, t10["flow"], "x") == [], f"ae self-check: a right strip is refused: {detail_problems(good, t10['flow'], 'x')}")
    for what, change in (("a swapped node", lambda g: g[3:4] + g[2:3]), ("no tab stop", lambda g: [dict(g[0], tabindex=None)]),
                         ("another why", lambda g: [dict(g[0], why="x")]), ("a lost time", lambda g: [dict(g[1], seconds=None)]),
                         ("an unnamed node", lambda g: [dict(g[0], text="✓")])):
        bad_strip = list(good)
        if what == "a swapped node":
            bad_strip[2], bad_strip[3] = good[3], good[2]
        else:
            first = change(good)[0]
            i = next(i for i, g in enumerate(good) if g["node"] == first["node"] and g["gate"] == first["gate"])
            bad_strip[i] = first
        need(detail_problems(bad_strip, t10["flow"], "x"), f"ae self-check: a strip with {what} is accepted")


def ae_flow(browser, bases, golden):
    by_id = {t["id"]: t for t in golden["tickets"]}
    for scheme in ("light", "dark"):
        ctx = browser.new_context(color_scheme=scheme, viewport=DESKTOP)
        tab = Tab(ctx, bases["golden"])
        draw_kanban(tab, f"ae ({scheme})")
        tab.page.wait_for_timeout(300)
        faces = tab.page.evaluate(FACE_FLOW_JS)
        need(len(faces) == len(drawn(golden)), f"ae ({scheme}): {len(faces)} cards, the golden has {len(drawn(golden))} tickets not closed")
        for f in faces:
            t = by_id[f["id"]]
            need(f.get("nodes") is not None, f"ae ({scheme}): card {f['id']} has no ol.flow")
            got = [{k: n[k] for k in ("node", "gate", "verdict")} for n in f["nodes"]]
            need(got == flow_expect(t["flow"]), f"ae ({scheme}): card {f['id']}'s nodes are {got}, the logbook's are {flow_expect(t['flow'])}")
            need(f["role"] == "img" and f["label"] == flow_label(t["flow"]),
                 f"ae ({scheme}): card {f['id']}'s strip is role {f['role']!r} labelled {f['label']!r}, want img and {flow_label(t['flow'])!r}")
            need(f["focusable"] == 0, f"ae ({scheme}): card {f['id']}'s strip has {f['focusable']} tab stops; the card is the board's unit")
            titles = [n["title"] for n in f["nodes"]]
            want = [n["line"] or FLOW_WORDS[n["verdict"]] for n in t["flow"]]
            need(titles == want, f"ae ({scheme}): card {f['id']}'s titles are {titles}, want the lines {want}")
        # The back of 0010: every node a tab stop with its why.
        open_back(tab, "0010")
        bad = detail_problems(tab.page.evaluate(DETAIL_FLOW_JS, "dialog#card-back ol.flow-detail"), by_id["0010"]["flow"], f"ae ({scheme}), the back of 0010")
        need(not bad, bad[0] if bad else "", *bad)
        tab.audit(f"ae ({scheme}), the board")
        # The timeline of 0010 and of 0003: the why on focus and on hover, its contrast, the focus ring.
        for ident in ("0010", "0003"):
            t = by_id[ident]
            tab.load(f"#ticket/{ident}")
            wait_for(tab, "ol#flow", f"ae ({scheme}), #ticket/{ident}")
            bad = detail_problems(tab.page.evaluate(DETAIL_FLOW_JS, "ol#flow"), t["flow"], f"ae ({scheme}), #ticket/{ident}")
            need(not bad, bad[0] if bad else "", *bad)
            for n in t["flow"]:
                sel = node_sel("ol#flow", n)
                tab.page.focus(sel)
                shown = tab.page.evaluate(WHY_SHOWN_JS, sel)
                if n["line"]:
                    need(shown and shown["shown"] and shown["text"] == n["line"],
                         f"ae ({scheme}), #ticket/{ident}: focus on {flow_name(n)} shows {shown}, want its line {n['line']!r}")
                ring = tab.page.evaluate(FLOW_FOCUS_JS)
                bad = focus_problems(ring and {"style": ring["style"], "width": ring["width"], "color": ring["color"], "bg": ring["bg"]})
                need(not bad, f"ae ({scheme}), #ticket/{ident}, {flow_name(n)} focused: {bad[0] if bad else ''}".replace("card", "node"), *bad)
                items = tab.page.evaluate(MEASURE_JS, "ol#flow")
                bad = contrast_problems(items, f"ae ({scheme}), #ticket/{ident} with {flow_name(n)} focused")
                need(not bad, bad[0] if bad else "", *bad[:10])
            tab.page.focus("#back-to-kanban")
            hovered = next(n for n in t["flow"] if n["line"])
            tab.page.hover(node_sel("ol#flow", hovered))
            shown = tab.page.evaluate(WHY_SHOWN_JS, node_sel("ol#flow", hovered))
            need(shown and shown["shown"], f"ae ({scheme}), #ticket/{ident}: hovering {flow_name(hovered)} does not show its why")
        # A NO-GO gate node with a why opens it, by Enter, and Esc gives the focus back.
        test = next(n for n in by_id["0003"]["flow"] if n["gate"] == "test")
        sel = node_sel("ol#flow", test)
        tab.page.focus(sel)
        tab.page.keyboard.press("Enter")
        tab.wait(WHY_OPEN_JS, None, f"ae ({scheme}): Enter on 0003's test node did not open dialog#why")
        tab.page.keyboard.press("Escape")
        tab.wait(WHY_CLOSED_JS, None, f"ae ({scheme}): dialog#why never closed")
        back = tab.page.evaluate("() => { const a = document.activeElement; return a ? [a.dataset.node, a.dataset.gate] : null; }")
        need(back == ["gate", "test"], f"ae ({scheme}): after Esc the focus is on {back}, want 0003's test node")
        tab.audit(f"ae ({scheme})")
        ctx.close()
    # A logbook before 1.6 draws no strip.
    with Console(GOLDEN_15) as old:
        ctx = browser.new_context(viewport=DESKTOP)
        tab = Tab(ctx, old.base)
        draw_kanban(tab, "ae (1.5)")
        n = tab.page.evaluate("() => document.querySelectorAll('.flow').length")
        need(n == 0, f"ae (1.5): a 1.5 logbook draws {n} flow strip(s), want none")
        tab.load("#ticket/0010")
        wait_for(tab, "#ticket-now", "ae (1.5), #ticket/0010")
        need(tab.page.evaluate("() => document.querySelectorAll('.flow').length") == 0, "ae (1.5): the timeline draws a strip over a 1.5 logbook")
        tab.audit("ae (1.5)")
        ctx.close()


# --- af. the role matrix (docs/adr/0086 §2) ------------------------------------------------------

ROLES_JS = """() => {
  const sec = document.querySelector('section#roles'), you = document.querySelector('#your-turn');
  if (!sec) return null;
  const txt = (n) => (n ? n.textContent.replace(/\\s+/g, ' ').trim() : null);
  return {after_you: !!you && !!(you.compareDocumentPosition(sec) & Node.DOCUMENT_POSITION_FOLLOWING),
    text: txt(sec), summary: txt(sec.querySelector('#roles-summary')),
    rows: [...sec.querySelectorAll('table#role-matrix tr.role-row')].map((r) => {
      const m = r.querySelector('meter');
      const cell = (c) => txt(r.querySelector('td.' + c));
      return {role: r.dataset.role, provider: r.querySelector('td[data-provider]') ? r.querySelector('td[data-provider]').dataset.provider : null,
        provider_text: txt(r.querySelector('td[data-provider]')), harness: cell('harness'), thinking: cell('thinking'),
        tokens: cell('tokens'), state: cell('state'),
        meter: m ? {value: Number(m.getAttribute('value')), max: Number(m.getAttribute('max')), label: m.getAttribute('aria-label')} : null};
    })};
}"""


def role_problems(info, book):
    if info is None:
        return ["no section#roles on #overview"]
    if "roles" not in book:
        return [] if "1.6" in info["text"] and not info["rows"] else [f"a logbook before 1.6: section#roles says {info['text']!r} with {len(info['rows'])} row(s)"]
    bad = []
    if not info["after_you"]:
        bad.append("section#roles is not after #your-turn")
    if info["summary"] != book["roles_summary"]:
        bad.append(f"#roles-summary is {info['summary']!r}, the logbook's is {book['roles_summary']!r}")
    rows = book["roles"]
    if [r["role"] for r in info["rows"]] != [r["role"] for r in rows]:
        return bad + [f"the rows are {[r['role'] for r in info['rows']]}, the logbook's {[r['role'] for r in rows]}"]
    for got, r in zip(info["rows"], rows):
        c = r["configured"] or {}
        if got["provider"] != (c.get("provider") or ""):
            bad.append(f"{r['role']}: data-provider {got['provider']!r}, configured {c.get('provider')!r}")
        if c.get("provider") and c.get("model") and not (got["provider_text"] or "").startswith(f"{c['provider']} {c['model']}"):
            bad.append(f"{r['role']}: the provider cell {got['provider_text']!r} does not start with {c['provider']} {c['model']}")
        if (got["harness"], got["thinking"]) != (c.get("harness") or "—", c.get("thinking") or "—"):
            bad.append(f"{r['role']}: harness and thinking {got['harness']!r}, {got['thinking']!r}, want {c.get('harness')!r}, {c.get('thinking')!r}")
        if got["state"] != r["line"]:
            bad.append(f"{r['role']}: the state cell {got['state']!r}, the logbook's line {r['line']!r}")
        both = isinstance(r["used"], int) and isinstance(r["budget"], int)
        if both and not (got["meter"] and got["meter"]["max"] == r["budget"] and got["meter"]["value"] == min(r["used"], r["budget"]) and got["meter"]["label"]):
            bad.append(f"{r['role']}: the meter is {got['meter']}, want value {r['used']} of {r['budget']} with a label")
        if not both and got["meter"]:
            bad.append(f"{r['role']}: a meter with used {r['used']} and budget {r['budget']}")
        if r["budget"] is None and "no budget" not in (got["tokens"] or ""):
            bad.append(f"{r['role']}: the tokens cell {got['tokens']!r} does not say no budget")
        if both and f"{r['used']:,} of {r['budget']:,}" not in (got["tokens"] or ""):
            bad.append(f"{r['role']}: the tokens cell {got['tokens']!r} does not say {r['used']:,} of {r['budget']:,}")
    return bad


def self_checks_roles(golden):
    need(isinstance(golden.get("roles"), list) and len(golden["roles"]) == 6, "af: the golden has no six roles")
    good = {"after_you": True, "text": "", "summary": golden["roles_summary"], "rows": [
        {"role": r["role"], "provider": (r["configured"] or {}).get("provider") or "",
         "provider_text": f"{r['configured']['provider']} {r['configured']['model']}", "harness": r["configured"]["harness"] or "—",
         "thinking": r["configured"]["thinking"] or "—", "state": r["line"],
         "tokens": (f"{r['used']:,} of {r['budget']:,}" if isinstance(r["used"], int) and isinstance(r["budget"], int)
                    else "no budget" if r["budget"] is None else f"of {r['budget']:,}"),
         "meter": {"value": min(r["used"], r["budget"]), "max": r["budget"], "label": "x"}
         if isinstance(r["used"], int) and isinstance(r["budget"], int) else None} for r in golden["roles"]]}
    need(role_problems(good, golden) == [], f"af self-check: a right matrix is refused: {role_problems(good, golden)}")
    for what, change in (("the order", lambda g: g["rows"].reverse()), ("the summary", lambda g: g.update(summary="6 roles")),
                         ("a line", lambda g: g["rows"][1].update(state="idle")), ("a meter", lambda g: g["rows"][1].update(meter=None)),
                         ("a provider", lambda g: g["rows"][0].update(provider="")), ("the place", lambda g: g.update(after_you=False))):
        bad = json.loads(json.dumps(good))
        change(bad)
        need(role_problems(bad, golden), f"af self-check: a matrix with {what} wrong is accepted")


def af_roles(browser, bases, golden):
    for scheme in ("light", "dark"):
        ctx = browser.new_context(color_scheme=scheme, viewport=DESKTOP)
        tab = Tab(ctx, bases["golden"])
        tab.load("#overview")
        wait_for(tab, "section#roles", f"af ({scheme})")
        bad = role_problems(tab.page.evaluate(ROLES_JS), golden)
        need(not bad, f"af ({scheme}): {bad[0] if bad else ''}", *bad)
        items = tab.page.evaluate(MEASURE_JS, "section#roles")
        bad = contrast_problems(items, f"af ({scheme}), section#roles")
        need(not bad, bad[0] if bad else "", *bad[:10])
        tab.audit(f"af ({scheme})")
        ctx.close()
    ctx = browser.new_context(viewport=PHONE)
    tab = Tab(ctx, bases["golden"])
    tab.load("#overview")
    wait_for(tab, "section#roles", "af (390 px)")
    wide = tab.page.evaluate("() => document.documentElement.scrollWidth > document.documentElement.clientWidth + 1")
    need(not wide, "af: the Overview scrolls sideways at 390 px with the role matrix")
    ctx.close()
    with Console(GOLDEN_15) as old:
        ctx = browser.new_context(viewport=DESKTOP)
        tab = Tab(ctx, old.base)
        tab.load("#overview")
        wait_for(tab, "section#roles", "af (1.5)")
        bad = role_problems(tab.page.evaluate(ROLES_JS), json.loads(GOLDEN_15.read_text(encoding="utf-8")))
        need(not bad, f"af (1.5): {bad[0] if bad else ''}", *bad)
        tab.audit("af (1.5)")
        ctx.close()


# --- ag. the burn, the projection and the run in flight (docs/adr/0087 §5) -----------------------

BURN_JS = """() => {
  const txt = (n) => (n ? n.textContent.replace(/\\s+/g, ' ').trim() : null);
  const p = document.querySelector('#spend-projection'), svg = document.querySelector('svg#spend-hours');
  return {burn: txt(document.querySelector('#spend-burn')), projection: txt(p), over: p ? p.dataset.over : null,
    svg: svg ? {role: svg.getAttribute('role'), label: svg.getAttribute('aria-label'),
      bars: [...svg.querySelectorAll('rect.hour')].map((r) => ({hour: Number(r.dataset.hour), height: Number(r.getAttribute('height'))}))} : null,
    live: [...document.querySelectorAll('ul#spend-live li')].map(txt)};
}"""
LIVE_FACE_JS = """() => [...document.querySelectorAll('.card[data-id]')].map((c) => {
  const b = c.querySelector('span.live');
  return {id: c.dataset.id, live: b ? {warn: b.dataset.warn, label: b.getAttribute('aria-label'), meter: !!b.querySelector('meter')} : null};
})"""


def burn_problems(info, book):
    s = book.get("spend") or {}
    if "burn" not in s:
        return [] if not info["burn"] and not info["svg"] and not info["live"] else [f"a logbook before 1.6 shows a burn: {info}"]
    lines = s["lines"]
    want_burn = next(l for l in lines if l.startswith("burn: "))
    want_proj = next(l for l in lines if l.startswith("projection: "))
    bad = []
    if info["burn"] != want_burn:
        bad.append(f"#spend-burn is {info['burn']!r}, the logbook's line is {want_burn!r}")
    if info["projection"] != want_proj:
        bad.append(f"#spend-projection is {info['projection']!r}, the logbook's line is {want_proj!r}")
    b = s["burn"]
    want_over = "" if b is None or b["over"] is None else str(b["over"]).lower()
    if info["over"] != want_over:
        bad.append(f"#spend-projection has data-over {info['over']!r}, want {want_over!r}")
    if b is not None:
        svg = info["svg"]
        if not svg or svg["role"] != "img" or svg["label"] != want_burn:
            bad.append(f"svg#spend-hours is {svg and {k: svg[k] for k in ('role', 'label')}}, want role img labelled with the burn line")
        elif [x["hour"] for x in svg["bars"]] != list(range(24)):
            bad.append(f"svg#spend-hours has bars {[x['hour'] for x in svg['bars']]}, want 0 to 23")
        else:
            hourly = b["hourly"]
            for i in range(24):
                for j in range(24):
                    if hourly[i] > hourly[j] and not svg["bars"][i]["height"] > svg["bars"][j]["height"]:
                        bad.append(f"bar {i} ({hourly[i]}) is not taller than bar {j} ({hourly[j]})")
                        break
    want_live = [f"{t['id']}: {t['live']['line']}" for t in book["tickets"] if t.get("live")]
    if info["live"] != want_live:
        bad.append(f"ul#spend-live holds {info['live']}, want {want_live}")
    return bad


def burn_books(golden):
    over = json.loads(json.dumps(golden))
    b = over["spend"]["burn"]
    b.update(limit_usd=10.0, over=True)
    over["spend"]["limits"]["SPEND_BUDGET_DAY_USD"] = 10.0
    over["spend"]["lines"] = [l if not l.startswith("projection: ") else
                              l.replace("SPEND_BUDGET_DAY_USD no limit", "SPEND_BUDGET_DAY_USD=$10.00: over") for l in over["spend"]["lines"]]
    return {"over": over}


def self_checks_burn(golden):
    s = golden["spend"]
    good = {"burn": next(l for l in s["lines"] if l.startswith("burn: ")), "projection": next(l for l in s["lines"] if l.startswith("projection: ")),
            "over": "", "svg": {"role": "img", "label": next(l for l in s["lines"] if l.startswith("burn: ")),
                                "bars": [{"hour": i, "height": 1 + 20 * v} for i, v in enumerate(s["burn"]["hourly"])]},
            "live": [f"{t['id']}: {t['live']['line']}" for t in golden["tickets"] if t.get("live")]}
    need(good["live"], "ag: the golden has no run in flight")
    need(burn_problems(good, golden) == [], f"ag self-check: a right panel is refused: {burn_problems(good, golden)}")
    for what, change in (("the burn line", {"burn": "burn: x"}), ("data-over", {"over": "true"}), ("no live", {"live": []}),
                         ("flat bars", {"svg": dict(good["svg"], bars=[{"hour": i, "height": 1} for i in range(24)])}),
                         ("23 bars", {"svg": dict(good["svg"], bars=good["svg"]["bars"][:23])})):
        need(burn_problems(dict(good, **change), golden), f"ag self-check: a panel with {what} wrong is accepted")


def ag_burn(browser, bases, golden, tmp):
    paths = {}
    for name, book in burn_books(golden).items():
        paths[name] = tmp / f"ag-{name}.json"
        paths[name].write_text(json.dumps(book), encoding="utf-8")
    for scheme in ("light", "dark"):
        ctx = browser.new_context(color_scheme=scheme, viewport=DESKTOP)
        tab = Tab(ctx, bases["golden"])
        tab.load("#overview")
        wait_for(tab, "#spend-burn", f"ag ({scheme})")
        bad = burn_problems(tab.page.evaluate(BURN_JS), golden)
        need(not bad, f"ag ({scheme}): {bad[0] if bad else ''}", *bad)
        items = tab.page.evaluate(MEASURE_JS, "section#spend")
        bad = contrast_problems(items, f"ag ({scheme}), section#spend")
        need(not bad, bad[0] if bad else "", *bad[:10])
        # The card and the back of the ticket in flight.
        draw_kanban(tab, f"ag ({scheme})")
        tab.page.wait_for_timeout(300)
        by_id = {t["id"]: t for t in golden["tickets"]}
        for f in tab.page.evaluate(LIVE_FACE_JS):
            t = by_id[f["id"]]
            if t.get("live"):
                need(f["live"] and f["live"]["warn"] == str(t["live"]["warn"]).lower() and f["live"]["label"] == t["live"]["line"] and f["live"]["meter"],
                     f"ag ({scheme}): card {f['id']}'s span.live is {f['live']}, want data-warn {t['live']['warn']}, its line and a meter")
            else:
                need(f["live"] is None, f"ag ({scheme}): card {f['id']} has a span.live with no run in flight")
        flying = next(t for t in golden["tickets"] if t.get("live"))
        open_back(tab, flying["id"])
        said = tab.page.evaluate("() => { const p = document.querySelector('dialog#card-back .live-line'); return p ? p.textContent.replace(/\\s+/g, ' ').trim() : null; }")
        need(said == flying["live"]["line"], f"ag ({scheme}): the back of {flying['id']} says {said!r}, want its run in flight's line")
        tab.audit(f"ag ({scheme})")
        ctx.close()
    with Console(paths["over"]) as over:
        ctx = browser.new_context(viewport=DESKTOP)
        tab = Tab(ctx, over.base)
        tab.load("#overview")
        wait_for(tab, "#spend-projection", "ag (over)")
        bad = burn_problems(tab.page.evaluate(BURN_JS), burn_books(golden)["over"])
        need(not bad, f"ag (over): {bad[0] if bad else ''}", *bad)
        tab.audit("ag (over)")
        ctx.close()
    with Console(GOLDEN_15) as old:
        ctx = browser.new_context(viewport=DESKTOP)
        tab = Tab(ctx, old.base)
        tab.load("#overview")
        wait_for(tab, "section#spend", "ag (1.5)")
        bad = burn_problems(tab.page.evaluate(BURN_JS), json.loads(GOLDEN_15.read_text(encoding="utf-8")))
        need(not bad, f"ag (1.5): {bad[0] if bad else ''}", *bad)
        draw_kanban(tab, "ag (1.5)")
        need(tab.page.evaluate("() => document.querySelectorAll('span.live').length") == 0, "ag (1.5): a 1.5 logbook draws a run in flight")
        tab.audit("ag (1.5)")
        ctx.close()


# --- ah. the intakes (docs/adr/0090 §8) ------------------------------------------------------------

INTAKES_JS = """() => [...document.querySelectorAll('section#intakes a.intake-card')].map((a) => ({
  id: a.dataset.intake, href: a.getAttribute('href'), label: a.getAttribute('aria-label'),
  fan: [...a.querySelectorAll('.fan .mono')].map((n) => n.textContent.trim())}))"""
INTAKE_SCREEN_JS = """() => ({
  h1: (document.querySelector('main h1') || {}).textContent || '',
  rows: [...document.querySelectorAll('#proposal div.proposed')].map((d) => ({n: Number(d.dataset.n),
    text: d.textContent.replace(/\\s+/g, ' '), links: [...d.querySelectorAll('a[href^="#ticket/"]')].map((a) => a.getAttribute('href'))})),
  open: [...document.querySelectorAll('main h2')].some((n) => n.textContent.trim() === 'Open question'),
  answer: (() => { const t = document.querySelector('main textarea[aria-label]'); return t ? t.getAttribute('aria-label') : null; })(),
  radios: [...document.querySelectorAll('#proposal fieldset')].map((f) => [...f.querySelectorAll('input[type=radio]')].map((r) => r.value)),
  unlabelled: [...document.querySelectorAll('main input, main textarea, main select')].filter((el) =>
    !(el.labels && el.labels.length) && !el.getAttribute('aria-label') && !el.closest('label')).map((el) => el.id || el.name || el.tagName),
})"""


def ah_intakes(browser, bases, golden):
    intakes = golden.get("intakes")
    need(isinstance(intakes, list) and intakes, "ah: the golden holds no intake to draw")
    for scheme in ("light", "dark"):
        ctx = browser.new_context(color_scheme=scheme, viewport=DESKTOP)
        tab = Tab(ctx, bases["golden"])
        tab.load("#kanban")
        wait_for(tab, "section#intakes a.intake-card", f"ah ({scheme})")
        cards = tab.page.evaluate(INTAKES_JS)
        need([c["id"] for c in cards] == [i["id"] for i in intakes],
             f"ah ({scheme}): the intake cards are {[c['id'] for c in cards]}, the logbook's intakes {[i['id'] for i in intakes]}")
        for c, i in zip(cards, intakes):
            need(c["href"] == "#intake/" + i["id"], f"ah: intake {i['id']}'s card links {c['href']}")
            need(c["fan"] == list(i.get("tickets") or []), f"ah: intake {i['id']}'s card names {c['fan']}, its tickets are {i.get('tickets')}")
            need(c["label"] and i["state"] in c["label"], f"ah: intake {i['id']}'s card has no label naming its state")
        bad = contrast_problems(tab.page.evaluate(MEASURE_JS, "section#intakes"), f"ah ({scheme}), section#intakes")
        need(not bad, bad[0] if bad else "", *bad[:10])
        # The keyboard: Tab reaches an intake card, Enter opens its screen.
        tab.page.focus("body")
        reached = None
        for _ in range(300):
            tab.page.keyboard.press("Tab")
            reached = tab.page.evaluate("() => document.activeElement && document.activeElement.dataset ? document.activeElement.dataset.intake || null : null")
            if reached:
                break
        need(reached, f"ah ({scheme}): Tab never reached an intake card")
        tab.page.keyboard.press("Enter")
        tab.wait("(id) => location.hash === '#intake/' + id", reached, f"ah ({scheme}): Enter on intake {reached}")
        for i in intakes:
            tab.load("#intake/" + i["id"])
            info = tab.page.evaluate(INTAKE_SCREEN_JS)
            need(i["id"] in info["h1"], f"ah: #intake/{i['id']}'s title is {info['h1']!r}")
            need([r["n"] for r in info["rows"]] == [t["n"] for t in i.get("proposal") or []],
                 f"ah: #intake/{i['id']} draws proposed tickets {[r['n'] for r in info['rows']]}")
            for r, t in zip(info["rows"], i.get("proposal") or []):
                need(t["title"] in r["text"] and (not t.get("check") or t["check"] in r["text"]),
                     f"ah: #intake/{i['id']} ticket {t['n']} lacks its title or its check line")
                want = ["#ticket/" + t["ticket"]] if t.get("ticket") else []
                need(r["links"] == want, f"ah: #intake/{i['id']} ticket {t['n']} links {r['links']}, want {want}")
            qs = i.get("questions") or []
            open_ = i["state"] == "intake-questions" and qs and not qs[-1].get("answer")
            need(info["open"] == bool(open_), f"ah: #intake/{i['id']} open question shown={info['open']}, in the logbook={bool(open_)}")
            need(not info["answer"], f"ah: #intake/{i['id']} has an answer box in a snapshot")
            need(not info["unlabelled"], f"ah: #intake/{i['id']} has controls without a label: {info['unlabelled']}")
            bad = contrast_problems(tab.page.evaluate(MEASURE_JS, "main"), f"ah ({scheme}), #intake/{i['id']}")
            need(not bad, bad[0] if bad else "", *bad[:10])
        tab.load("#request")
        wait_for(tab, "#need textarea#need-text", f"ah ({scheme}): #request")
        need(tab.page.evaluate("() => document.querySelector('#need-text').labels.length === 1"), "ah: the need's textarea has no label")
        need(tab.page.evaluate("() => document.querySelector('#start-intake').disabled"), "ah: #start-intake is enabled in a snapshot")
        bad = contrast_problems(tab.page.evaluate(MEASURE_JS, "#need"), f"ah ({scheme}), #need")
        need(not bad, bad[0] if bad else "", *bad[:10])
        tab.audit(f"ah ({scheme})")
        ctx.close()
    # The decisions, on a LIVE console SIMULATED over a proposed intake.
    book = json.loads(json.dumps(golden))
    target = next((i for i in book["intakes"] if i["state"] != "confirmed"), book["intakes"][0])
    target.update(state="proposed", stranded=None, proposal=[
        {"n": 1, "title": "One", "problem": "p1", "criteria": ["Given a When b Then c is shown"], "feature": None, "priority": None,
         "perimeter": ["app/a.py"], "check": "GO: spec", "decision": None, "ticket": None},
        {"n": 2, "title": "Two", "problem": "p2", "criteria": ["Given d When e Then f is shown"], "feature": None, "priority": None,
         "perimeter": [], "check": "NO-GO: spec — ## Perimeter declares no path", "decision": None, "ticket": None},
        {"n": 3, "title": "Three", "problem": "p3", "criteria": ["Given g When h Then i is shown"], "feature": None, "priority": None,
         "perimeter": ["app/c.py"], "check": "GO: spec", "decision": None, "ticket": None}])
    ctx = browser.new_context(viewport=DESKTOP)
    tab = Tab(ctx, bases["golden"])
    real = json.loads(urllib.request.urlopen(bases["golden"] + "/v1/console.json", timeout=5).read())
    tab.page.route("**/v1/console.json", lambda route: route.fulfill(status=200, content_type="application/json",
        body=json.dumps({**real, "mode": "live", "auth": "loopback", "snapshot": None})))
    served = {"book": golden}
    tab.page.route("**/v1/logbook.json", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(served["book"])))
    asking = next((i for i in golden["intakes"] if i["state"] == "intake-questions"), None)
    need(asking, "ah: the golden holds no intake with an open question")
    tab.load("#intake/" + asking["id"])
    info = tab.page.evaluate(INTAKE_SCREEN_JS)
    need(info["open"] and info["answer"], f"ah: live, #intake/{asking['id']} draws no labelled answer box for its open question")
    served["book"] = book
    tab.page.goto("about:blank")
    sent = []
    tab.page.route("**/v1/intake-confirm", lambda route: (sent.append(json.loads(route.request.post_data or "null")),
        route.fulfill(status=200, content_type="application/json", body=json.dumps({"line": "GO: intake-confirm — 0099", "exit": 0}))))
    tab.load("#intake/" + target["id"])
    info = tab.page.evaluate(INTAKE_SCREEN_JS)
    need(info["radios"] == [["confirm", "edit", "drop"]] * 3, f"ah: the decisions drawn are {info['radios']}, want one confirm/edit/drop group per ticket")
    tab.page.check(f'input[name="intake-{target["id"]}-2-action"][value="edit"]')
    wait_for(tab, f'#intake-{target["id"]}-2-perimeter', "ah: edit opens the ticket's fields")
    tab.page.fill(f'#intake-{target["id"]}-2-perimeter', "app/b.py")
    tab.page.check(f'input[name="intake-{target["id"]}-3-action"][value="drop"]')
    need(not tab.page.evaluate(INTAKE_SCREEN_JS)["unlabelled"], "ah: the edit fields have no label")
    tab.page.click("#confirm-intake")
    tab.wait("() => document.body.textContent.includes('GO: intake-confirm')", None, "ah: the confirmation's line")
    need(len(sent) == 1, f"ah: #confirm-intake sent {len(sent)} POSTs to /v1/intake-confirm, want 1")
    d = sent[0]["decisions"]
    need(sent[0]["intake"] == target["id"] and d[0] == "confirm" and d[2] == "drop" and isinstance(d[1], dict)
         and d[1]["edit"]["perimeter"] == ["app/b.py"] and d[1]["edit"]["title"] == "Two",
         f"ah: the decisions sent are {sent[0]}")
    tab.audit("ah (live)", allow=("/v1/intake-confirm",))
    ctx.close()
    ctx = browser.new_context(viewport=PHONE)
    tab = Tab(ctx, bases["golden"])
    tab.load("#intake/" + intakes[0]["id"])
    wide = tab.page.evaluate("() => document.documentElement.scrollWidth > document.documentElement.clientWidth + 1")
    need(not wide, "ah: #intake scrolls sideways at 390 px")
    ctx.close()


# --- ai. the screen and the uncertain paths (docs/adr/0091 §9) -------------------------------------
# Written from ADR 0091 §9: a ticket or an intake whose text the screen
# flagged or a person cleared carries a mark on its card; the intake's page
# says the screen's line; a proposal asked file by file names the architect's
# questions and lists each ticket's uncertain paths for the person.

SCREEN_MARKS_JS = """() => ({
  cards: [...document.querySelectorAll('.card[data-id]')].filter((c) => c.querySelector('[data-kind=screen]'))
    .map((c) => [c.dataset.id, c.querySelector('[data-kind=screen]').textContent.trim()]),
  intakes: [...document.querySelectorAll('section#intakes a.intake-card')].filter((c) => c.querySelector('[data-kind=screen]'))
    .map((c) => [c.dataset.intake, c.querySelector('[data-kind=screen]').textContent.trim()]),
})"""


def ai_screen(browser, bases, golden):
    marked = sorted(t["id"] for t in drawn(golden) if (t.get("screen") or {}).get("verdict") in ("flag", "cleared"))
    marked_i = sorted(i["id"] for i in golden.get("intakes") or [] if (i.get("screen") or {}).get("verdict") in ("flag", "cleared"))
    need(marked and marked_i, "ai: the golden holds no flagged ticket or intake to draw")
    for scheme in ("light", "dark"):
        ctx = browser.new_context(color_scheme=scheme, viewport=DESKTOP)
        tab = Tab(ctx, bases["golden"])
        tab.load("#kanban")
        wait_for(tab, ".card[data-id]", f"ai ({scheme})")
        got = tab.page.evaluate(SCREEN_MARKS_JS)
        need(sorted(c[0] for c in got["cards"]) == marked, f"ai ({scheme}): the cards marked are {got['cards']}, the logbook's flagged or cleared tickets {marked}")
        need(sorted(c[0] for c in got["intakes"]) == marked_i, f"ai ({scheme}): the intake cards marked are {got['intakes']}, want {marked_i}")
        need(all(c[1] in ("screen: flagged", "screen: cleared") for c in got["cards"] + got["intakes"]), f"ai: a mark reads {got}")
        for tid in marked:
            bad = contrast_problems(tab.page.evaluate(MEASURE_JS, f'.card[data-id="{tid}"]'), f"ai ({scheme}), card {tid}")
            need(not bad, bad[0] if bad else "", *bad[:10])
        for i in golden["intakes"]:
            tab.load("#intake/" + i["id"])
            line = tab.page.evaluate("() => { const p = document.querySelector('main [data-kind=screen]'); return p ? p.textContent : null; }")
            sc = i.get("screen")
            if sc:
                need(line and sc["verdict"] in line and (sc.get("p_yes") is None or f"{sc['p_yes']:.2f}" in line),
                     f"ai: #intake/{i['id']} says {line!r} for its screen {sc}")
            else:
                need(line is None, f"ai: #intake/{i['id']} shows a screen line {line!r} it never had")
        tab.audit(f"ai ({scheme})")
        ctx.close()
    # A proposal asked file by file, served to the page as a logbook.
    book = json.loads(json.dumps(golden))
    target = book["intakes"][0]
    target["architect"] = dict(target.get("architect") or {}, consulted=True, by="decide", questions=150, harness="replay", replayed=True)
    target["proposal"][0]["uncertain"] = ["app/frontend/src/api.ts", "app/backend/meetups/auth.py"]
    ctx = browser.new_context(viewport=DESKTOP)
    tab = Tab(ctx, bases["golden"])
    tab.page.route("**/v1/logbook.json", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(book)))
    tab.load("#intake/" + target["id"])
    wait_for(tab, "#proposal div.proposed", "ai: the proposal")
    text = tab.page.evaluate("() => document.querySelector('#proposal').textContent.replace(/\\s+/g, ' ')")
    need("150 questions" in text and "one yes/no question per file" in text, f"ai: the architect's line does not say it asked file by file: {text[:300]!r}")
    unc = tab.page.evaluate("() => [...document.querySelectorAll('#proposal [data-kind=uncertain]')].map((n) => n.textContent)")
    need(unc == ["app/frontend/src/api.ts, app/backend/meetups/auth.py"], f"ai: the uncertain paths drawn are {unc}")
    bad = contrast_problems(tab.page.evaluate(MEASURE_JS, "#proposal"), "ai, #proposal")
    need(not bad, bad[0] if bad else "", *bad[:10])
    ctx.close()


# --- aj-ap. a band paused, a ticket closed, a column's rules (docs/adr/0149 §8, §9) ---------------
# Written from docs/adr/0149 and the DOM contract of M106, not from console/index.html. Every
# expectation is worked out from the logbook's own fields (`pauses`, `tickets[].paused`,
# `tickets[].closed`, `roles[]`, `thresholds`) and the page's #tower-machine, itself checked.

# The role each step runs (the contract of #tower-machine.role); spec, ci, merge and mainline have none.
ROLE_OF_STEP = {"interview": "product", "intake-answer": "product", "clarify": "product", "answer": "product", "perimeter": "architect",
                "assign": "dev-worker", "rework": "dev-worker", "review": "test-reviewer", "release": "release"}
# What an actor's name must say, from the phrases of ADR 0063 §2 (the gates, the merge step, main's check...).
ACTOR_WORDS = {"product": ("product",), "architect": ("architect",), "spec": ("spec",), "dev": ("dev",), "gates": ("gate",),
               "reviewer": ("review",), "tower": ("tower", "merge", "main"), "canary": ("canary",)}
OUTCOMES = ["dropped", "superseded", "pivoted"]  # §5
WRITES = '[id$="-pause-btn"], [id*="-unpause-"], #close-ticket'

BANDS_JS = """() => {
  const norm = (n) => n.textContent.replace(/\\s+/g, ' ').trim();
  const shown = (e) => e.getClientRects().length > 0 && getComputedStyle(e).visibility === 'visible';
  return [...document.querySelectorAll('.band[data-band]')].map((b) => ({band: b.dataset.band, paused: b.getAttribute('data-paused'),
    lines: [...b.querySelectorAll('.band-paused')].map((e) => ({text: norm(e), shown: shown(e)}))}));
}"""
JUMP_JS = "() => [...document.querySelectorAll('.band-jump button[data-band]')].map((b) => [b.dataset.band, b.textContent.replace(/\\s+/g, ' ').trim()])"
HELD_CARD_JS = """(id) => {
  const c = document.querySelector(".card[data-id='" + id + "']");
  if (!c) return null;
  return {turn: c.dataset.turn || null,
    nows: [...c.querySelectorAll('.now')].map((n) => ({turn: n.dataset.turn || null, text: n.textContent.replace(/\\s+/g, ' ').trim()}))};
}"""
SHELF_JS = """() => {
  const counts = [...document.querySelectorAll('#closed-count')], c = counts[0] || null;
  const r = c ? c.getBoundingClientRect() : null;
  const floor = Math.max(0, ...[...document.querySelectorAll('.col[data-state]')].map((x) => x.getBoundingClientRect().bottom));
  return {cols: [...document.querySelectorAll('.col[data-state]')].map((x) => x.dataset.state),
    cards: [...document.querySelectorAll('.card[data-id]')].map((x) => x.dataset.id),
    counts: counts.length, text: c ? c.textContent.replace(/\\s+/g, ' ').trim() : null,
    links: c ? [...c.querySelectorAll('a[href]')].map((a) => a.getAttribute('href')) : [],
    shown: !!r && r.width > 0 && r.height > 0, under: !!r && r.top >= floor - 1};
}"""
ROWS_JS = """() => [...document.querySelectorAll('main [data-id][data-closed]')].map((r) => (
  {id: r.dataset.id, closed: r.dataset.closed, text: r.textContent.replace(/\\s+/g, ' ').trim()}))"""
SECTION_JS = """() => {
  const all = document.querySelectorAll('section#closed'), s = all[0] || null;
  return {n: all.length, outcome: s ? s.dataset.outcome || null : null, text: s ? s.textContent.replace(/\\s+/g, ' ').trim() : null,
    button: document.querySelectorAll('button#close-ticket').length};
}"""
MACHINE_JS = "() => { const e = document.getElementById('tower-machine'); return e ? JSON.parse(e.textContent) : null; }"
# The page's own names of the actors, when its script exposes them.
ACTOR_NAME_JS = "() => (typeof ACTOR_NAME === 'object' ? ACTOR_NAME : null)"
RULES_JS = """() => {
  const words = (el) => { const c = el.cloneNode(true); c.querySelectorAll('svg, [aria-hidden="true"]').forEach((x) => x.remove());
    return c.textContent.replace(/\\s+/g, ' ').trim(); };
  const icon = (el) => [el, ...el.querySelectorAll('*')].some((n) => ['svg', 'img'].includes(n.tagName.toLowerCase())
    || n.getAttribute('aria-hidden') === 'true' || !['none', 'normal'].includes(getComputedStyle(n, '::before').content));
  return [...document.querySelectorAll('.col[data-state]')].map((col) => {
    const boxes = [...col.querySelectorAll('.col-rules')];
    const card = col.querySelector('.card[data-id]');
    const r = col.getBoundingClientRect();
    return {state: col.dataset.state, collapsed: col.classList.contains('collapsed'), empty: col.classList.contains('empty'),
      boxes: boxes.length, all: col.querySelectorAll('[data-rule]').length,
      rules: boxes.flatMap((b) => [...b.querySelectorAll('[data-rule]')].map((e) => (
        {rule: e.dataset.rule, actor: e.dataset.actor || null, text: words(e), icon: icon(e)}))),
      header: !card || !boxes.length || !!(boxes[0].compareDocumentPosition(card) & Node.DOCUMENT_POSITION_FOLLOWING),
      spill: boxes.reduce((m, b) => Math.max(m, b.getBoundingClientRect().right - r.right, b.scrollWidth - b.clientWidth), 0)};
  });
}"""
OPS_OPEN_JS = "() => { const d = document.querySelector('#ops-dialog'); return !!d && d.open; }"
OPS_CLOSED_JS = "() => { const d = document.querySelector('#ops-dialog'); return !d || !d.open; }"
OPS_JS = """() => {
  const d = document.querySelector('#ops-dialog');
  const options = (id) => { const s = d && d.querySelector('select#' + id); return s ? [...s.options].map((o) => o.value).filter((v) => v !== '') : null; };
  const ok = d && d.querySelector('#ops-dialog-confirm');
  return {open: !!d && d.open, bands: options('ops-band-select'), outcomes: options('ops-outcome-select'),
    reason: !!(d && d.querySelector('#ops-reason-input')), superseded: !!(d && d.querySelector('input#ops-superseded-input')),
    confirm: !!ok, disabled: ok ? ok.disabled : null};
}"""
WRITES_JS = """(sel) => [...document.querySelectorAll(sel)].map((e) => ({id: e.id,
  on: !(e.disabled || e.getAttribute('aria-disabled') === 'true'), shown: e.getClientRects().length > 0}))"""
ENABLED_JS = "(s) => { const b = document.querySelector(s); return !!b && !b.disabled && b.getAttribute('aria-disabled') !== 'true'; }"
# A drop made of events, for a target a person's gesture may be kept from: the same DataTransfer all through.
DROP_JS = """([from, to]) => {
  const src = document.querySelector(from), dst = document.querySelector(to);
  if (!src || !dst) return false;
  const dt = new DataTransfer();
  const fire = (el, type) => el.dispatchEvent(new DragEvent(type, {bubbles: true, cancelable: true, dataTransfer: dt}));
  fire(src, 'dragstart'); fire(dst, 'dragenter'); fire(dst, 'dragover'); fire(dst, 'drop'); fire(src, 'dragend');
  return true;
}"""
GATE_JS = """() => {
  const off = (s) => { const e = document.querySelector(s); return e ? !!(e.disabled || e.getAttribute('aria-disabled') === 'true') : null; };
  const p = document.querySelector('#launch-paused'), drop = document.querySelector('#drop-promote');
  return {go: off('#launch-go'), nogo: off('#launch-nogo'), promote: drop ? drop.getAttribute('aria-disabled') : null, rollback: off('#drop-rollback'),
    line: p && p.getClientRects().length > 0 ? p.textContent.replace(/\\s+/g, ' ').trim() : null};
}"""
OLD_JS = """() => ({paused: document.querySelectorAll('[data-paused], .band-paused').length,
  count: document.querySelectorAll('#closed-count').length, skills: document.querySelectorAll('[data-rule=skills]').length,
  actor: document.querySelectorAll('.col-rules [data-rule=actor]').length})"""


def band_problems(info, paused):
    """Why the bands the board draws (BANDS_JS) do not say the pauses PAUSED (paused_bands), or []."""
    bad = [f"no .band[data-band={b}] on the board, and the logbook pauses it" for b in sorted(set(paused) - {x["band"] for x in info})]
    for x in info:
        entry, name = paused.get(x["band"]), f".band[data-band={x['band']}]"
        if entry is None:
            if x["paused"] is not None:
                bad.append(f"{name} has data-paused={x['paused']!r}, and the logbook does not pause it")
            if x["lines"]:
                bad.append(f"{name} says {x['lines'][0]['text']!r}, and the logbook does not pause it")
            continue
        if x["paused"] != "true":
            bad.append(f"{name} has data-paused={x['paused']!r}, want 'true'")
        said = [line["text"] for line in x["lines"]]
        if said != [pause_line(entry)]:
            bad.append(f"{name}'s .band-paused is {said}, want exactly {pause_line(entry)!r}")
        elif not x["lines"][0]["shown"]:
            bad.append(f"{name}'s .band-paused is not visible: the header says the pause in text")
    return bad


def jump_problems(got, paused, with_cards):
    """Why the phone's band bar GOT [(band, text)] does not say which bands are paused, or []."""
    bad = [f"no .band-jump button for the paused band {b}" for b in sorted(set(paused) & set(with_cards)) if b not in dict(got)]
    for band, text in got:
        if band in paused:
            if text != f"{BAND_NAMES[band]}, paused":
                bad.append(f"the {band} button says {text!r}, want {BAND_NAMES[band] + ', paused'!r}")
        elif "paused" in text.lower():
            bad.append(f"the {band} button says {text!r}, and the logbook does not pause it")
    return bad


def held_phrase(t, book):
    band = t["paused"]["band"]
    return f"the {BAND_NAMES[band]} band is paused by {paused_bands(book)[band]['by']}"


def held_card_problems(info, phrase):
    """Why the card INFO (HELD_CARD_JS) is not one a pause holds, saying PHRASE, or []."""
    if info is None:
        return ["it has no card"]
    bad = []
    if info["turn"] != "stopped":
        bad.append(f"the card's data-turn is {info['turn']!r}, want 'stopped'")
    if len(info["nows"]) != 1:
        return bad + [f"{len(info['nows'])} .now lines, want one"]
    now = info["nows"][0]
    if now["turn"] != "stopped":
        bad.append(f"the now line's data-turn is {now['turn']!r}, want 'stopped'")
    if phrase not in now["text"]:
        bad.append(f"the now line says {now['text'][:160]!r}, want it to say {phrase!r}")
    if "Your turn" in now["text"]:
        bad.append(f"the now line says 'Your turn' for a ticket a pause holds: {now['text'][:160]!r}")
    return bad


def shelf_problems(info, book):
    """Why the board (SHELF_JS) still draws a closed ticket, or does not count them under it."""
    gone = sorted(t["id"] for t in book["tickets"] if t.get("closed"))
    bad = []
    if "closed" in info["cols"]:
        bad.append("the board draws a .col[data-state=closed]")
    if set(gone) & set(info["cards"]):
        bad.append(f"the closed tickets {sorted(set(gone) & set(info['cards']))} still have a card")
    if info["counts"] != 1 or info["text"] != f"{len(gone)} closed: listed on Tickets":
        bad.append(f"{info['counts']} #closed-count saying {info['text']!r}, want one saying '{len(gone)} closed: listed on Tickets'")
    if "#tickets" not in info["links"]:
        bad.append(f"#closed-count links {info['links']}, want '#tickets'")
    if not info["shown"] or not info["under"]:
        bad.append(f"#closed-count is visible={info['shown']}, under the board's columns={info['under']}: want both")
    return bad


def rows_problems(rows, book):
    """Why the Tickets screen's closed rows (ROWS_JS) are not the closed tickets with their outcome and reason."""
    want = {t["id"]: t["closed"] for t in book["tickets"] if t.get("closed")}
    got = sorted((r["id"], r["closed"]) for r in rows)
    if got != sorted((i, c["outcome"]) for i, c in want.items()):
        return [f"the rows with data-closed are {got}, want {sorted((i, c['outcome']) for i, c in want.items())}"]
    bad = []
    for r in rows:
        c = want[r["id"]]
        miss = [w for w in (c["outcome"], norm(c["reason"])) if w not in r["text"]]
        if miss:
            bad.append(f"the row of {r['id']} lacks {miss}: {r['text'][:160]!r}")
    return bad


def section_problems(info, record):
    """Why the screen of a closed ticket (SECTION_JS) does not show its close RECORD."""
    if info["n"] != 1:
        return [f"{info['n']} section#closed, want one"]
    bad = []
    if info["outcome"] != record["outcome"]:
        bad.append(f"section#closed has data-outcome={info['outcome']!r}, want {record['outcome']!r}")
    at = record["at"]  # ISO: its date and its time of day, however the page separates them
    miss = [w for w in (record["outcome"], norm(record["reason"]), record["by"], record["via"], at[:10], at[11:16]) if w not in info["text"]]
    if miss:
        bad.append(f"section#closed lacks {miss}: {info['text'][:200]!r}")
    if info["button"]:
        bad.append("a closed ticket still has button#close-ticket")
    return bad


def rules_expect(state, machine, book):
    """{rule: value} of the column STATE (docs/adr/0149 §8): the actor of NEXT[state], "at most N attempts" on
    ci-failed, the skills of the role of that step. Skills the logbook could not read are None: not pinned."""
    step = tower.NEXT.get(state)
    want = {}
    if step:
        want["actor"] = machine["actor"][step]
    if state == "ci-failed":
        want["attempts"] = f"at most {max_attempts_of(book)} attempts"
    role = machine["role"].get(step) if step else None
    row = next((r for r in book.get("roles") or [] if r.get("role") == role), None) if role else None
    skills = ((row or {}).get("configured") or {}).get("skills")
    if skills == "off":
        want["skills"] = "skills off"
    elif isinstance(skills, list):
        want["skills"] = f"skills: {len(skills)} files"
    elif isinstance(skills, dict):
        want["skills"] = None
    return want


def rules_problems(cols, machine, book, names=None):
    """Why the columns (RULES_JS) do not show their rules, or []. NAMES is the page's ACTOR_NAME, when it has one."""
    bad, said = [], {}
    for col in cols:
        state = col["state"]
        if col["collapsed"]:
            if col["boxes"] or col["all"]:
                bad.append(f"the collapsed column {state} shows .col-rules")
            continue
        if col["boxes"] != 1:
            bad.append(f"the column {state} holds {col['boxes']} .col-rules, want one")
            continue
        want = rules_expect(state, machine, book)
        unread = "skills" in want and want["skills"] is None
        rules = [r for r in col["rules"] if not (unread and r["rule"] == "skills")]
        if unread:
            want.pop("skills")
        if col["all"] != len(col["rules"]):
            bad.append(f"{state}: a [data-rule] outside .col-rules")
        if sorted(r["rule"] for r in rules) != sorted(want):
            bad.append(f"{state}: the rules are {sorted(r['rule'] for r in rules)}, want {sorted(want)}")
            continue
        for r in rules:
            if r["rule"] != "actor":
                if r["text"] != want[r["rule"]]:
                    bad.append(f"{state}: the {r['rule']} rule says {r['text']!r}, want {want[r['rule']]!r}")
                continue
            actor = want["actor"]
            if r["actor"] != actor:
                bad.append(f"{state}: the actor rule has data-actor={r['actor']!r}, want {actor!r}")
            if not any(w in r["text"].lower() for w in ACTOR_WORDS[actor]):
                bad.append(f"{state}: the actor rule says {r['text']!r}, which does not name the actor {actor!r}")
            if names and r["text"] != names.get(actor):
                bad.append(f"{state}: the actor rule says {r['text']!r}, the page's ACTOR_NAME of {actor} is {names.get(actor)!r}")
            if not r["icon"]:
                bad.append(f"{state}: the actor rule has no icon")
            said.setdefault(actor, set()).add(r["text"])
        if not col["header"]:
            bad.append(f"{state}: .col-rules follows a card, want it in the column's header")
        if not col["empty"] and col["spill"] > 1:
            bad.append(f"{state}: the rules do not wrap: they pass their column by {col['spill']:.0f} px")
    bad += [f"the actor {a} is named {sorted(t)}: want one name" for a, t in said.items() if len(t) > 1]
    every = [x for t in said.values() for x in t]
    if len(every) != len(set(every)):
        bad.append(f"two actors share one name: {said}")
    return bad


def rules_book(golden):
    """A logbook DERIVED from the golden (whose ROLE_SKILLS is off): REWORK_MAX_ATTEMPTS 7, two skills files for
    the dev-worker, three for the test-reviewer, and no `skills` at all for the product role."""
    book = json.loads(json.dumps(golden))
    cap = next(x for x in book["thresholds"] if x["key"] == "REWORK_MAX_ATTEMPTS")
    cap["value"] = type(cap["value"])(7)
    rows = {r["role"]: r for r in book["roles"]}
    for role, n in (("dev-worker", 2), ("test-reviewer", 3)):
        rows[role]["configured"] = {**(rows[role]["configured"] or {}), "skills": [f"roles/{role}/skills/{i}/SKILL.md" for i in range(n)]}
    rows["product"]["configured"] = {k: v for k, v in (rows["product"]["configured"] or {}).items() if k != "skills"}
    return book


def closable(t):
    """docs/adr/0149 §5, from the logbook's own fields: not closed, not on main or held, and at rest (a person's
    state, a failed last step, or a wait). A ticket named in an open ticket's depends_on is the tower's to refuse."""
    if t.get("closed") or t["state"] in ("merged", "main-green", "held", "rolled-back"):
        return False
    history = t.get("history") or []
    failed = bool(history and history[-1].get("error"))
    return t["state"] in ("questions", "needs-human") or failed or bool(t.get("wait") or t.get("paused"))


def post_problems(sent, path, body):
    """Why the writes SENT [(path, body, content type)] are not the one POST of BODY to PATH, or []."""
    if len(sent) != 1:
        return [f"{len(sent)} POSTs were sent, want exactly one: {[s[:2] for s in sent]}"]
    got_path, got, ctype = sent[0]
    bad = []
    if got_path != path:
        bad.append(f"the POST went to {got_path}, want {path}")
    if got != body or any(type(got[k]) is not type(v) for k, v in body.items()):
        bad.append(f"the POST body is {got}, want {body}")
    if not str(ctype or "").startswith("application/json"):
        bad.append(f"the POST's Content-Type is {ctype!r}, want application/json")
    return bad


def gate_problems(info, entry, where):
    """Why the human gate (GATE_JS) on WHERE ("launch" or "kanban") is not what a Release pause ENTRY, or None for
    no pause, makes it (docs/adr/0149 §4): GO refused with the pause's line, NO-GO and rollback open."""
    bad = []
    if where == "launch":
        if info["go"] is not (entry is not None):
            bad.append(f"#launch-go disabled is {info['go']}, want {entry is not None}")
        if info["nogo"] is not False:
            bad.append(f"#launch-nogo disabled is {info['nogo']}: NO-GO is never refused by a pause")
        if entry is None and info["line"] is not None:
            bad.append(f"#launch-paused says {info['line']!r} with Release not paused")
        if entry is not None and pause_line(entry) not in (info["line"] or ""):
            bad.append(f"#launch-paused is {info['line']!r}, want the pause's line {pause_line(entry)!r}")
    else:
        if (info["promote"] == "true") is not (entry is not None):
            bad.append(f"#drop-promote aria-disabled is {info['promote']!r}, want {'true' if entry else 'not true'}")
        if info["rollback"] is not False:
            bad.append(f"#drop-rollback disabled is {info['rollback']}: rollback is never refused by a pause")
    return bad


def old_problems(info):
    """Why a 1.8 logbook's board (OLD_JS) shows what only 1.9 records, or lost the rules it can still draw."""
    bad = []
    if info["paused"]:
        bad.append(f"{info['paused']} pause mark(s) over a logbook with no `pauses`")
    if info["count"]:
        bad.append("#closed-count over a logbook with no closed ticket")
    if info["skills"]:
        bad.append(f"{info['skills']} skills rule(s) over a logbook with no `skills`: never defaulted")
    if not info["actor"]:
        bad.append("no actor rule at all: the absence of the skills rule proves nothing")
    return bad


def self_checks_0149(golden):
    """aj-ap: the golden holds what they need, and each comparison is shown to fail on a wrong input."""
    bands = (golden.get("pauses") or {}).get("bands") or []
    need([b.get("band") for b in bands] == list(BAND_NAMES), f"aj: the golden's pauses.bands are {bands}, want the four bands in order")
    paused = paused_bands(golden)
    need("build" in paused and "release" not in paused, f"aj: the golden pauses {sorted(paused)}: want build paused and release not")
    holds = [t for t in golden["tickets"] if t.get("paused")]
    need(holds and all(t["paused"]["band"] in paused and t["state"] != "closed" for t in holds), f"ak: the golden holds no ticket a pause holds: {holds[:1]}")
    gone = [t for t in golden["tickets"] if t.get("closed")]
    need(gone and all(t["state"] == "closed" for t in gone) and any(t["closed"]["outcome"] == "superseded" and t["closed"].get("superseded_by") for t in gone),
         "al: the golden holds no closed ticket with the outcome superseded and its superseded_by")
    need("closed" in [c["state"] for c in golden["kanban"]], "al: the golden's kanban has no closed column: not drawing it proves nothing")
    need(any(closable(t) for t in golden["tickets"]) and any(not closable(t) and not t.get("closed") for t in golden["tickets"]),
         "an: the golden needs a ticket that can be closed and one that cannot")
    need("roots.flatMap" in MEASURE_ALL_JS and "const root = " not in MEASURE_ALL_JS, "q: MEASURE_ALL_JS still measures the first match only")

    # The now line of a held ticket is stopped, whatever its state and wait say.
    hold = holds[0]
    turn = turns_of(golden)[hold["id"]]
    need(turn["turn"] == "stopped" and turn["contains"] == [held_phrase(hold, golden)], f"ak: the rule for a held ticket gave {turn}")

    # aj
    entry = paused["build"]
    good = [{"band": b, "paused": "true" if b in paused else None,
             "lines": [{"text": pause_line(paused[b]), "shown": True}] if b in paused else []} for b in list(BAND_NAMES) + ["other"]]
    need(band_problems(good, paused) == [], f"aj: right bands are refused: {band_problems(good, paused)}")
    build, spec = good[1], good[0]
    for what, bad in (("no data-paused", [spec, {**build, "paused": None}]), ("no line", [spec, {**build, "lines": []}]),
                      ("another reason", [spec, {**build, "lines": [{"text": pause_line({**entry, "reason": "x"}), "shown": True}]}]),
                      ("a hidden line", [spec, {**build, "lines": [{**build["lines"][0], "shown": False}]}]),
                      ("an unpaused band marked", [{**spec, "paused": "false"}, build]), ("a line on an unpaused band", [{**spec, "lines": build["lines"]}, build]),
                      ("no build band", [spec])):
        need(band_problems(bad, paused), f"aj: {what} is accepted")
    bar = [("spec", "Spec"), ("build", "Build, paused")]
    need(jump_problems(bar, paused, {"spec", "build"}) == [], "aj: a right band bar is refused")
    for what, bad in (("no mark", [("build", "Build")]), ("another name", [("build", "build, paused")]),
                      ("a mark on another band", bar[1:] + [("spec", "Spec, paused")]), ("no build button", bar[:1])):
        need(jump_problems(bad, paused, {"spec", "build"}), f"aj: a band bar with {what} is accepted")

    # ak
    phrase = held_phrase(hold, golden)
    card = {"turn": "stopped", "nows": [{"turn": "stopped", "text": "Waiting: " + phrase}]}
    need(held_card_problems(card, phrase) == [], "ak: a right held card is refused")
    for what, bad in (("another turn on the card", {**card, "turn": "tower"}), ("another turn on the line", {**card, "nows": [{**card["nows"][0], "turn": "you"}]}),
                      ("no band named", {**card, "nows": [{"turn": "stopped", "text": "Waiting"}]}), ("no now line", {**card, "nows": []}), ("no card", None)):
        need(held_card_problems(bad, phrase), f"ak: a held card with {what} is accepted")

    # al
    n = len(gone)
    shelf = {"cols": drawn_states(golden), "cards": [t["id"] for t in drawn(golden)], "counts": 1, "text": f"{n} closed: listed on Tickets",
             "links": ["#tickets"], "shown": True, "under": True}
    need(shelf_problems(shelf, golden) == [], f"al: a right board is refused: {shelf_problems(shelf, golden)}")
    for what, change in (("a closed column", {"cols": shelf["cols"] + ["closed"]}), ("a closed card", {"cards": shelf["cards"] + [gone[0]["id"]]}),
                         ("no count", {"counts": 0, "text": None}), ("another count", {"text": f"{n + 1} closed: listed on Tickets"}),
                         ("no link", {"links": []}), ("a hidden count", {"shown": False}), ("a count over the board", {"under": False})):
        need(shelf_problems({**shelf, **change}, golden), f"al: a board with {what} is accepted")
    rows = [{"id": t["id"], "closed": t["closed"]["outcome"], "text": f"{t['id']} {t['closed']['outcome']} {norm(t['closed']['reason'])}"} for t in gone]
    need(rows_problems(rows, golden) == [], f"al: right rows are refused: {rows_problems(rows, golden)}")
    for what, bad in (("no row", []), ("another outcome", [{**rows[0], "closed": "x"}] + rows[1:]), ("no reason", [{**rows[0], "text": rows[0]["closed"]}] + rows[1:]),
                      ("an open ticket marked closed", rows + [{"id": hold["id"], "closed": "dropped", "text": "dropped"}])):
        need(rows_problems(bad, golden), f"al: a Tickets screen with {what} is accepted")
    rec = gone[0]["closed"]
    screen = {"n": 1, "outcome": rec["outcome"], "button": 0, "text": " ".join([rec["outcome"], norm(rec["reason"]), rec["by"], rec["via"], rec["at"]])}
    need(section_problems(screen, rec) == [], f"al: a right section is refused: {section_problems(screen, rec)}")
    for what, change in (("no section", {"n": 0}), ("another outcome", {"outcome": "x"}), ("no reason", {"text": rec["outcome"]}),
                         ("no time", {"text": " ".join([rec["outcome"], norm(rec["reason"]), rec["by"], rec["via"], rec["at"][:10]])}),
                         ("a close button", {"button": 1})):
        need(section_problems({**screen, **change}, rec), f"al: a closed ticket's screen with {what} is accepted")

    # am
    machine = {"next": tower.NEXT, "actor": ACTOR_OF_STEP, "role": ROLE_OF_STEP}
    names = {"product": "product role", "architect": "architect", "spec": "spec gate", "dev": "dev-worker", "gates": "gates",
             "reviewer": "reviewer", "tower": "merge step", "canary": "canary"}
    cols = []
    for state in drawn_states(golden):
        want = rules_expect(state, machine, golden)
        rules = [{"rule": k, "actor": v if k == "actor" else None, "text": names[v] if k == "actor" else v, "icon": True} for k, v in want.items()]
        cols.append({"state": state, "collapsed": False, "empty": False, "boxes": 1, "all": len(rules), "rules": rules, "header": True, "spill": 0})
    need(rules_problems(cols, machine, golden, names) == [], f"am: right columns are refused: {rules_problems(cols, machine, golden, names)}")
    by = {c["state"]: c for c in cols}
    need([r["rule"] for r in by["ci-failed"]["rules"]] == ["actor", "attempts", "skills"], f"am: ci-failed's expected rules are {by['ci-failed']['rules']}")
    need([r["rule"] for r in by["pr-opened"]["rules"]] == ["actor"], f"am: pr-opened's expected rules are {by['pr-opened']['rules']}")

    def with_col(state, **change):
        return [{**c, **change} if c["state"] == state else c for c in cols]

    def with_rule(state, rule, **change):
        return with_col(state, rules=[{**r, **change} if r["rule"] == rule else r for r in by[state]["rules"]])

    extra = {"rule": "attempts", "actor": None, "text": f"at most {max_attempts_of(golden)} attempts", "icon": False}
    for what, bad in (("no .col-rules", with_col("ci-failed", boxes=0, all=0, rules=[])),
                      ("attempts on another column", with_col("opened", rules=by["opened"]["rules"] + [extra], all=len(by["opened"]["rules"]) + 1)),
                      ("no skills rule", with_col("ci-failed", rules=by["ci-failed"]["rules"][:2], all=2)),
                      ("a rule outside .col-rules", with_col("ci-failed", all=4)),
                      ("another actor", with_rule("ci-failed", "actor", actor="gates")), ("another name", with_rule("ci-failed", "actor", text="gates")),
                      ("no icon", with_rule("ci-failed", "actor", icon=False)), ("another cap", with_rule("ci-failed", "attempts", text="at most 9 attempts")),
                      ("other skills words", with_rule("ci-failed", "skills", text="skills: 0 files")),
                      ("rules under the cards", with_col("ci-failed", header=False)), ("rules that do not wrap", with_col("ci-failed", spill=40)),
                      ("rules on a collapsed column", with_col("ci-failed", collapsed=True))):
        need(rules_problems(bad, machine, golden, names), f"am: {what} is accepted")
    need(rules_problems(with_rule("ci-failed", "actor", text="The dev"), machine, golden, names), "am: a name that is not ACTOR_NAME's is accepted")
    derived = rules_book(golden)
    need(rules_expect("ci-failed", machine, derived) == {"actor": "dev", "attempts": "at most 7 attempts", "skills": "skills: 2 files"}
         and rules_expect("review", machine, derived) == {"actor": "reviewer", "skills": "skills: 3 files"}
         and rules_expect("requested", machine, derived) == {"actor": "product"}, "am: the derived logbook's rules are not worked out")
    need(rules_problems(cols, machine, derived, names), "am: the golden's rules are accepted over the derived logbook")

    # an
    for t, want in (({"state": "questions", "history": []}, True), ({"state": "needs-human", "history": []}, True),
                    ({"state": "assigned", "history": [{"error": "x"}]}, True), ({"state": "opened", "history": [], "paused": {"band": "build"}}, True),
                    ({"state": "opened", "history": [], "wait": {"holders": []}}, True), ({"state": "ci-failed", "history": [{}]}, False),
                    ({"state": "held", "history": [{"error": "x"}]}, False), ({"state": "merged", "history": [{"error": "x"}]}, False),
                    ({"state": "closed", "history": [], "closed": {"outcome": "dropped"}}, False)):
        need(closable(t) is want, f"an: closable({t}) is not {want}")
    body = {"ticket": "1", "outcome": "dropped", "reason": "r", "superseded_by": None}
    sent = [("/v1/close", dict(body), "application/json")]
    need(post_problems(sent, "/v1/close", body) == [], "an: a right POST is refused")
    pause = {"band": "test", "paused": True, "reason": "r"}
    for what, bad, path, want in (("no POST", [], "/v1/close", body), ("two POSTs", sent * 2, "/v1/close", body), ("another route", sent, "/v1/pause", body),
                                  ("an empty superseded_by", [("/v1/close", {**body, "superseded_by": ""}, "application/json")], "/v1/close", body),
                                  ("a missing key", [("/v1/close", {"ticket": "1"}, "application/json")], "/v1/close", body),
                                  ("paused as a number", [("/v1/pause", {**pause, "paused": 1}, "application/json")], "/v1/pause", pause),
                                  ("a form's content type", [("/v1/close", dict(body), "text/plain")], "/v1/close", body)):
        need(post_problems(bad, path, want), f"an: {what} is accepted")

    # ao, ap
    release = {"by": "b", "via": "cli", "since": "2026-11-08T09:00:00Z", "reason": "r"}
    launch = {"go": True, "nogo": False, "promote": None, "rollback": None, "line": pause_line(release)}
    kanban = {"go": None, "nogo": None, "promote": "true", "rollback": False, "line": None}
    need(gate_problems(launch, release, "launch") == [] and gate_problems(kanban, release, "kanban") == []
         and gate_problems({**launch, "go": False, "line": None}, None, "launch") == []
         and gate_problems({**kanban, "promote": None}, None, "kanban") == [], "ao: a right gate is refused")
    for what, info, where in (("GO enabled", {**launch, "go": False}, "launch"), ("NO-GO disabled", {**launch, "nogo": True}, "launch"),
                              ("no pause line", {**launch, "line": None}, "launch"), ("Promote enabled", {**kanban, "promote": None}, "kanban"),
                              ("Rollback disabled", {**kanban, "rollback": True}, "kanban")):
        need(gate_problems(info, release, where), f"ao: {what} is accepted")
    old = {"paused": 0, "count": 0, "skills": 0, "actor": 3}
    need(old_problems(old) == [], "ap: a right 1.8 board is refused")
    for what, change in (("a pause mark", {"paused": 1}), ("a closed count", {"count": 1}), ("a defaulted skills rule", {"skills": 1}), ("no rules at all", {"actor": 0})):
        need(old_problems({**old, **change}), f"ap: a 1.8 board with {what} is accepted")


def aj_paused_band(browser, bases, golden):
    paused = paused_bands(golden)
    with_cards = {BAND_OF.get(t["state"], "other") for t in drawn(golden)}
    for scheme in ("light", "dark"):
        ctx = browser.new_context(color_scheme=scheme, viewport=DESKTOP)
        tab = Tab(ctx, bases["golden"])
        draw_kanban(tab, f"aj ({scheme})")
        tab.page.wait_for_timeout(300)
        bad = band_problems(tab.page.evaluate(BANDS_JS), paused)
        need(not bad, f"aj ({scheme}): {bad[0] if bad else ''}", *bad)
        tab.audit(f"aj ({scheme})")
        ctx.close()
        ctx = browser.new_context(color_scheme=scheme, viewport=PHONE)
        tab = Tab(ctx, bases["golden"])
        draw_kanban(tab, f"aj ({scheme}, 390x844)")
        tab.page.wait_for_timeout(300)
        bad = jump_problems(tab.page.evaluate(JUMP_JS), paused, with_cards)
        need(not bad, f"aj ({scheme}, 390x844): {bad[0] if bad else ''}", *bad)
        tab.audit(f"aj ({scheme}, 390x844)")
        ctx.close()


def ak_held_card(browser, bases, golden):
    holds = [t for t in golden["tickets"] if t.get("paused")]
    for scheme in ("light", "dark"):
        ctx = browser.new_context(color_scheme=scheme, viewport=DESKTOP)
        tab = Tab(ctx, bases["golden"])
        draw_kanban(tab, f"ak ({scheme})")
        tab.page.wait_for_timeout(300)
        for t in holds:
            bad = held_card_problems(tab.page.evaluate(HELD_CARD_JS, t["id"]), held_phrase(t, golden))
            need(not bad, f"ak ({scheme}), card {t['id']}: {bad[0] if bad else ''}", *bad)
        said = tab.page.evaluate("() => [...document.querySelectorAll('.card[data-id]')].filter((c) => /band is paused by/.test(c.textContent))"
                                 ".map((c) => c.dataset.id)")
        need(sorted(said) == sorted(t["id"] for t in holds), f"ak ({scheme}): the cards that say a band is paused are {said}, "
             f"the tickets a pause holds are {[t['id'] for t in holds]}")
        tab.audit(f"ak ({scheme})")
        ctx.close()


def al_closed(browser, bases, golden):
    gone = [t for t in golden["tickets"] if t.get("closed")]
    hold = next(t for t in golden["tickets"] if t.get("paused"))
    for scheme in ("light", "dark"):
        ctx = browser.new_context(color_scheme=scheme, viewport=DESKTOP)
        tab = Tab(ctx, bases["golden"])
        for hash_ in ("#kanban?group=priority&empty=hide", "#kanban"):
            tab.page.goto("about:blank")
            tab.load(hash_)
            wait_for(tab, ".card[data-id]", f"al ({scheme})")
            tab.page.wait_for_timeout(300)
            bad = shelf_problems(tab.page.evaluate(SHELF_JS), golden)
            need(not bad, f"al ({scheme}), {hash_}: {bad[0] if bad else ''}", *bad)
        tab.page.click("#closed-count a[href='#tickets']")
        tab.wait("() => location.hash === '#tickets' && !!document.querySelector('main [data-closed]')", None,
                 f"al ({scheme}): #closed-count's link did not reach a Tickets screen with a closed row")
        tab.page.wait_for_timeout(200)
        bad = rows_problems(tab.page.evaluate(ROWS_JS), golden)
        need(not bad, f"al ({scheme}), #tickets: {bad[0] if bad else ''}", *bad)
        for t in gone:
            tab.page.goto("about:blank")
            tab.load(f"#ticket/{t['id']}")
            wait_for(tab, "section#closed", f"al ({scheme}), {t['id']}")
            tab.page.wait_for_timeout(200)
            bad = section_problems(tab.page.evaluate(SECTION_JS), t["closed"])
            need(not bad, f"al ({scheme}), #ticket/{t['id']}: {bad[0] if bad else ''}", *bad)
        tab.page.goto("about:blank")
        tab.load(f"#ticket/{hold['id']}")
        wait_for(tab, "#ticket-now", f"al ({scheme}), {hold['id']}")
        need(tab.page.locator("section#closed").count() == 0, f"al ({scheme}): #ticket/{hold['id']}, which is open, has a section#closed")
        tab.audit(f"al ({scheme})")
        ctx.close()


def rules_of(tab, machine, book, names, what, collapsed=()):
    """The board's columns, their rules checked, exactly the states COLLAPSED folded."""
    cols = tab.page.evaluate(RULES_JS)
    need([c["state"] for c in cols] == drawn_states(book), f"{what}: the columns are {[c['state'] for c in cols]}, want {drawn_states(book)}")
    need(sorted(c["state"] for c in cols if c["collapsed"]) == sorted(collapsed),
         f"{what}: the collapsed columns are {[c['state'] for c in cols if c['collapsed']]}, want {sorted(collapsed)}")
    bad = rules_problems(cols, machine, book, names)
    need(not bad, f"{what}: {bad[0] if bad else ''}", *bad)


def read_machine(tab, what):
    """The page's #tower-machine, its next, actor and role proved to be the tables this suite holds."""
    machine = tab.page.evaluate(MACHINE_JS)
    need(isinstance(machine, dict), f"{what}: the page has no script#tower-machine")
    for key, want in (("next", tower.NEXT), ("actor", ACTOR_OF_STEP), ("role", ROLE_OF_STEP)):
        need(machine.get(key) == want, f"{what}: #tower-machine.{key} is {machine.get(key)}, want {want}")
    return machine


def am_rules(browser, bases, golden, tmp):
    for scheme in ("light", "dark"):
        ctx = browser.new_context(color_scheme=scheme, viewport=DESKTOP)
        tab = Tab(ctx, bases["golden"])
        draw_kanban(tab, f"am ({scheme})")
        tab.page.wait_for_timeout(300)
        machine, names = read_machine(tab, f"am ({scheme})"), tab.page.evaluate(ACTOR_NAME_JS)
        rules_of(tab, machine, golden, names, f"am ({scheme})")
        # A column folded by its own toggle shows no rule, and gets them back.
        for state in ("ci-failed", "opened"):
            toggle = f".col[data-state='{state}'] button.col-toggle"
            js = "([s, want]) => document.querySelector(\".col[data-state='\" + s + \"']\").classList.contains('collapsed') === want"
            tab.page.locator(toggle).first.click()
            tab.wait(js, [state, True], f"am ({scheme}): {state} never collapsed")
            rules_of(tab, machine, golden, names, f"am ({scheme}), {state} collapsed", collapsed=[state])
            tab.page.locator(toggle).first.click()
            tab.wait(js, [state, False], f"am ({scheme}): {state} never expanded")
            rules_of(tab, machine, golden, names, f"am ({scheme}), {state} expanded again")
        # And by the hash.
        tab.page.goto("about:blank")
        tab.load("#kanban?collapsed=opened,ci-failed")
        wait_for(tab, ".col.collapsed", f"am ({scheme}), the hash")
        tab.page.wait_for_timeout(300)
        rules_of(tab, machine, golden, names, f"am ({scheme}), two collapsed by the hash", collapsed=["opened", "ci-failed"])
        tab.audit(f"am ({scheme})")
        ctx.close()
    # Another cap and skills that are on: the numbers are the logbook's.
    book = rules_book(golden)
    path = tmp / "am-rules.json"
    path.write_text(json.dumps(book), encoding="utf-8")
    with Console(path) as c:
        for scheme in ("light", "dark"):
            ctx = browser.new_context(color_scheme=scheme, viewport=DESKTOP)
            tab = Tab(ctx, c.base)
            draw_kanban(tab, f"am ({scheme}, derived)")
            tab.page.wait_for_timeout(300)
            rules_of(tab, read_machine(tab, f"am ({scheme}, derived)"), book, tab.page.evaluate(ACTOR_NAME_JS), f"am ({scheme}, derived)")
            tab.audit(f"am ({scheme}, derived)")
            ctx.close()


def operator_tab(browser, bases, book, sent, scheme):
    """A LIVE console SIMULATED in the browser, as launch_tab does, with a session that may operate (loopback, role
    operator, can_launch true): /v1/console.json is the real answer turned live, /v1/logbook.json is BOOK, and
    /v1/pause and /v1/close record (path, body, content type) in SENT and answer 200 with a line."""
    real = json.loads(urllib.request.urlopen(bases["golden"] + "/v1/console.json", timeout=5).read())
    live = {**real, "mode": "live", "auth": "loopback", "identity": "loopback", "role": "operator", "can_launch": True,
            "reason": None, "snapshot": None, "read_at": READ_AT}
    ctx = browser.new_context(viewport=DESKTOP, color_scheme=scheme)
    tab = Tab(ctx, bases["golden"])

    def console_route(route):
        route.fulfill(status=200, content_type="application/json", headers={"Cache-Control": "no-store"}, body=json.dumps(live))

    def logbook_route(route):
        if route.request.headers.get("if-none-match") == '"ops"':
            route.fulfill(status=304, headers={"ETag": '"ops"'})
        else:
            route.fulfill(status=200, content_type="application/json", headers={"Cache-Control": "no-store", "ETag": '"ops"'}, body=json.dumps(book))

    def write_route(route):
        path = urllib.parse.urlparse(route.request.url).path
        body = json.loads(route.request.post_data or "null")
        sent.append((path, body, route.request.headers.get("content-type")))
        verb = path.rsplit("/", 1)[1]
        answer = {k: (body or {}).get(k) for k in (("band", "paused") if verb == "pause" else ("ticket",))}
        route.fulfill(status=200, content_type="application/json", body=json.dumps({**answer, "line": f"GO: {verb} — intercepted", "exit": 0}))

    tab.page.route("**/v1/console.json", console_route)
    tab.page.route("**/v1/logbook.json", logbook_route)
    tab.page.route("**/v1/pause", write_route)
    tab.page.route("**/v1/close", write_route)
    return ctx, tab


def ops_open(tab, button, what):
    """Press BUTTON once it is there and enabled; #ops-dialog opens and nothing is sent."""
    tab.wait(ENABLED_JS, button, f"{what}: {button} never appeared enabled")
    tab.page.click(button)
    tab.wait(OPS_OPEN_JS, None, f"{what}: {button} did not open #ops-dialog")
    tab.page.wait_for_timeout(200)
    need(not tab.posts, f"{what}: opening the dialog sent {tab.posts}")
    return tab.page.evaluate(OPS_JS)


def ops_reason_gate(tab, reason, what):
    """docs/adr/0149 §8: the confirm stays disabled until a reason is given, and typing sends nothing."""
    info = tab.page.evaluate(OPS_JS)
    need(info["reason"] and info["confirm"], f"{what}: #ops-dialog has no #ops-reason-input or no #ops-dialog-confirm: {info}")
    for typed_, off in ((None, True), ("   ", True), (reason, False), ("", True), (reason, False)):
        if typed_ is not None:
            tab.page.fill("#ops-reason-input", typed_)
            tab.page.wait_for_timeout(100)
        got = tab.page.evaluate(OPS_JS)["disabled"]
        need(got is off, f"{what}: #ops-dialog-confirm disabled is {got} with the reason {'untouched' if typed_ is None else repr(typed_)}, want {off}")
    need(not tab.posts, f"{what}: typing a reason sent {tab.posts}")


def ops_confirm(tab, sent, path, body, what):
    """Press the confirm: exactly one POST of BODY to PATH."""
    tab.page.click("#ops-dialog-confirm")
    tab.page.wait_for_timeout(1500)
    bad = post_problems(sent, path, body)
    need(not bad, f"{what}: {bad[0] if bad else ''}", *bad)
    need(tab.posts == [path], f"{what}: the page's POSTs are {tab.posts}, want the one to {path}")
    tab.audit(what, allow=(path,))


def an_writes(browser, bases, golden):
    paused = paused_bands(golden)
    unpaused = [b for b in BAND_NAMES if b not in paused]
    hold = next(t for t in golden["tickets"] if t.get("paused"))["id"]
    replaces = next(t["closed"]["superseded_by"] for t in golden["tickets"] if (t.get("closed") or {}).get("superseded_by"))
    target = unpaused[1]  # not the select's first: a page that sends the first option is caught
    for scheme in ("light", "dark"):
        # Pause, from the Overview's ops bar.
        what, sent = f"an ({scheme}), pause", []
        ctx, tab = operator_tab(browser, bases, golden, sent, scheme)
        tab.load("#overview")
        tab.wait(ENABLED_JS, "#overview-pause-btn", f"{what}: #overview-pause-btn never appeared enabled")
        ids = tab.page.evaluate("() => [...document.querySelectorAll('[id^=\"overview-unpause-\"]')].map((e) => e.id)")
        need(sorted(ids) == sorted(f"overview-unpause-{b}-btn" for b in paused),
             f"{what}: the unpause buttons are {ids}, want one for each paused band {sorted(paused)}")
        info = ops_open(tab, "#overview-pause-btn", what)
        need(info["bands"] is not None and sorted(info["bands"]) == sorted(unpaused),
             f"{what}: select#ops-band-select lists {info['bands']}, want the bands not paused {unpaused}")
        tab.page.select_option("select#ops-band-select", target)
        ops_reason_gate(tab, "a release drill", what)
        ops_confirm(tab, sent, "/v1/pause", {"band": target, "paused": True, "reason": "a release drill"}, what)
        ctx.close()
        # A dialog closed with a reason typed sends nothing.
        what, sent = f"an ({scheme}), a pause given up", []
        ctx, tab = operator_tab(browser, bases, golden, sent, scheme)
        tab.load("#overview")
        ops_open(tab, "#overview-pause-btn", what)
        tab.page.fill("#ops-reason-input", "a reason never confirmed")
        tab.page.keyboard.press("Escape")
        tab.wait(OPS_CLOSED_JS, None, f"{what}: Escape did not close #ops-dialog")
        tab.page.wait_for_timeout(800)
        need(not sent and not tab.posts, f"{what}: closing the dialog sent {sent or tab.posts}")
        tab.audit(what)
        ctx.close()
        # Unpause each paused band.
        for band in paused:
            what, sent = f"an ({scheme}), unpause {band}", []
            ctx, tab = operator_tab(browser, bases, golden, sent, scheme)
            tab.load("#overview")
            ops_open(tab, f"#overview-unpause-{band}-btn", what)
            ops_reason_gate(tab, "the freeze is over", what)
            ops_confirm(tab, sent, "/v1/pause", {"band": band, "paused": False, "reason": "the freeze is over"}, what)
            ctx.close()
        # The Launch screen's ops bar holds the same controls.
        what, sent = f"an ({scheme}), launch", []
        ctx, tab = operator_tab(browser, bases, golden, sent, scheme)
        tab.load("#launch")
        tab.wait(ENABLED_JS, "#launch-pause-btn", f"{what}: #launch-pause-btn never appeared enabled")
        for band in paused:
            need(tab.page.evaluate(ENABLED_JS, f"#launch-unpause-{band}-btn"), f"{what}: no enabled #launch-unpause-{band}-btn")
        tab.audit(what)
        ctx.close()
        # Close, on the held ticket's screen.
        for outcome, other in (("pivoted", None), ("superseded", replaces)):
            what, sent = f"an ({scheme}), close {hold} as {outcome}", []
            ctx, tab = operator_tab(browser, bases, golden, sent, scheme)
            tab.load(f"#ticket/{hold}")
            info = ops_open(tab, "button#close-ticket", what)
            need(info["outcomes"] is not None and sorted(info["outcomes"]) == sorted(OUTCOMES),
                 f"{what}: select#ops-outcome-select lists {info['outcomes']}, want {OUTCOMES}")
            need(info["superseded"], f"{what}: #ops-dialog has no input#ops-superseded-input")
            tab.page.select_option("select#ops-outcome-select", outcome)
            if other:
                tab.page.fill("input#ops-superseded-input", other)
            ops_reason_gate(tab, "another ticket does this work", what)
            ops_confirm(tab, sent, "/v1/close", {"ticket": hold, "outcome": outcome, "reason": "another ticket does this work", "superseded_by": other}, what)
            ctx.close()
        # Which tickets have the button: every ticket's screen, the same session, the same wait, so a
        # ticket that must have it proves the wait long enough for one that must not.
        what, sent = f"an ({scheme}), who can be closed", []
        ctx, tab = operator_tab(browser, bases, golden, sent, scheme)
        for t in golden["tickets"]:
            tab.page.goto("about:blank")
            tab.load(f"#ticket/{t['id']}")
            wait_for(tab, "tr[data-phase]", f"{what}: #ticket/{t['id']}")
            tab.page.wait_for_timeout(600)
            n, want = tab.page.locator("button#close-ticket").count(), 1 if closable(t) else 0
            need(n == want, f"{what}: #ticket/{t['id']} ({t['state']}) has {n} button#close-ticket, want {want}")
        need(not sent, f"{what}: looking at tickets sent {sent}")
        tab.audit(what)
        ctx.close()
        # The writes stay off the kanban, the card's back included.
        what, sent = f"an ({scheme}), the kanban", []
        ctx, tab = operator_tab(browser, bases, golden, sent, scheme)
        draw_kanban(tab, what)
        tab.page.wait_for_timeout(600)
        found = [w for w in tab.page.evaluate(WRITES_JS, WRITES) if w["shown"]]
        need(not found, f"{what}: the live board shows {[w['id'] for w in found]}: pause and close are not the kanban's")
        tab.page.click(".band-paused")
        tab.page.click(".col[data-state='ci-failed'] .col-rules")
        open_back(tab, hold)
        need(tab.page.locator("dialog#card-back #close-ticket").count() == 0, f"{what}: the card's back has #close-ticket")
        close_back(tab, hold, "Escape")
        need(not sent and not tab.posts, f"{what}: the kanban sent {sent or tab.posts}")
        tab.audit(what)
        ctx.close()
    # A snapshot enables none of them.
    for scheme in ("light", "dark"):
        ctx = browser.new_context(color_scheme=scheme, viewport=DESKTOP)
        tab = Tab(ctx, bases["golden"])
        for hash_ in ("#overview", "#launch", f"#ticket/{hold}", "#kanban"):
            tab.page.goto("about:blank")
            tab.load(hash_)
            tab.page.wait_for_timeout(600)
            on = [w["id"] for w in tab.page.evaluate(WRITES_JS, WRITES) if w["on"] and w["shown"]]
            need(not on, f"an ({scheme}), a snapshot, {hash_}: {on} enabled with no plane behind the page")
            need(tab.page.evaluate(OPS_CLOSED_JS), f"an ({scheme}), a snapshot, {hash_}: #ops-dialog is open")
        tab.audit(f"an ({scheme}), a snapshot")
        ctx.close()


def release_paused_book(held):
    """A logbook DERIVED from golden 1.9 here, not a stub's: launch_book (0002 is the card of the held record's
    release) with `pauses.bands` release set paused, Build left as the golden has it."""
    book = launch_book(held)
    entry = next(b for b in book["pauses"]["bands"] if b["band"] == "release")
    entry.update(paused=True, since="2026-11-08T09:00:00Z", by="bob@example.com", via="cli", reason="release window closed for the audit")
    return book


def ao_release_paused(browser, bases, golden, books):
    free = launch_book(books["held"])
    book = release_paused_book(books["held"])
    entry, rec = paused_bands(book)["release"], book["launch"]["record"]
    card, drag = f".card[data-id='{HELD_ID}']", [f".card[data-id='{HELD_ID}']", "#drop-promote"]
    for scheme in ("light", "dark"):
        # The control: with Release not paused GO is open, and a drop made of events reaches the page's handler.
        what, sent = f"ao ({scheme}), Release not paused", []
        ctx, tab = launch_tab(browser, bases, free, sent, scheme=scheme)
        draw_kanban(tab, what)
        wait_for(tab, ".card[draggable='true']", what)
        tab.page.wait_for_timeout(300)
        bad = gate_problems(tab.page.evaluate(GATE_JS), None, "kanban")
        need(not bad, f"{what}: {bad[0] if bad else ''}", *bad)
        need(tab.page.evaluate(DROP_JS, drag), f"{what}: no card {HELD_ID} or no #drop-promote")
        lc_open(tab, f"{what}: a drop on #drop-promote")
        tab.page.keyboard.press("Escape")
        lc_closed(tab, what)
        tab.load("#launch")
        wait_for(tab, "#launch-go", what)
        tab.page.wait_for_timeout(300)
        bad = gate_problems(tab.page.evaluate(GATE_JS), None, "launch")
        need(not bad, f"{what}: {bad[0] if bad else ''}", *bad)
        need(not sent and not tab.posts, f"{what}: sent {sent or tab.posts}")
        tab.audit(what)
        ctx.close()
        # Paused: GO is refused on the board, by drop, drag and keyboard.
        what, sent = f"ao ({scheme}), Release paused", []
        ctx, tab = launch_tab(browser, bases, book, sent, scheme=scheme)
        draw_kanban(tab, what)
        wait_for(tab, ".card[draggable='true']", f"{what}: the card must still drag to Rollback")
        tab.page.wait_for_timeout(300)
        bad = band_problems(tab.page.evaluate(BANDS_JS), paused_bands(book))
        need(not bad, f"{what}: {bad[0] if bad else ''}", *bad)
        bad = gate_problems(tab.page.evaluate(GATE_JS), entry, "kanban")
        need(not bad, f"{what}: {bad[0] if bad else ''}", *bad)
        for how in ("a drop made of events", "a drag"):
            if how == "a drag":
                drag_card(tab, card, "#drop-promote", force=True)
            else:
                tab.page.evaluate(DROP_JS, drag)
            tab.page.wait_for_timeout(500)
            need(tab.page.evaluate(LC_CLOSED_JS), f"{what}: {how} on #drop-promote opened dialog#launch-confirm")
            need(not sent and not tab.posts, f"{what}: {how} on #drop-promote sent {sent or tab.posts}")
        tab.page.focus("#drop-promote")
        tab.page.keyboard.press("Enter")
        tab.page.wait_for_timeout(500)
        state = tab.page.evaluate(LC_JS)
        need(not state["open"] or state["confirm_disabled"] is True, f"{what}: Enter on #drop-promote opened a GO that can be confirmed")
        need(not sent and not tab.posts, f"{what}: Enter on #drop-promote sent {sent or tab.posts}")
        tab.audit(what)
        ctx.close()
        # Rollback is as ADR 0079 has it, from the card and from the launch screen.
        for way in ("the drag onto Rollback", "#launch-nogo"):
            what, sent = f"ao ({scheme}), Release paused, {way}", []
            ctx, tab = launch_tab(browser, bases, book, sent, scheme=scheme)
            if way == "#launch-nogo":
                tab.load("#launch")
                wait_for(tab, "#launch-go", what)
                tab.page.wait_for_timeout(300)
                bad = gate_problems(tab.page.evaluate(GATE_JS), entry, "launch")
                need(not bad, f"{what}: {bad[0] if bad else ''}", *bad)
                tab.page.evaluate("document.querySelector('#launch-go').click()")
                tab.page.wait_for_timeout(500)
                state = tab.page.evaluate(LC_JS)
                need(not state["open"] and not sent and not tab.posts, f"{what}: the disabled #launch-go opened a panel or sent {sent or tab.posts}")
                tab.page.click("#launch-nogo")
            else:
                draw_kanban(tab, what)
                wait_for(tab, ".card[draggable='true']", what)
                tab.page.wait_for_timeout(300)
                drag_card(tab, card, "#drop-rollback")
            info = lc_open(tab, what)
            bad = lc_problems(info, book)
            need(not bad, f"{what}: {bad[0] if bad else ''}", *bad)
            need(info["confirm_disabled"] is True, f"{what}: #lc-confirm is enabled with no reason for a rollback")
            reason = "the audit found a fault"
            tab.page.fill("textarea#lc-reason", reason)
            tab.page.wait_for_timeout(150)
            need(tab.page.is_enabled("button#lc-confirm"), f"{what}: #lc-confirm is disabled with a reason typed: NO-GO is never refused")
            need(not sent and not tab.posts, f"{what}: sent {sent or tab.posts} before the confirmation")
            tab.page.click("button#lc-confirm")
            tab.page.wait_for_timeout(500)
            want = {"answer": "NO-GO", "version": rec["version"], "held_at": rec["held_at"], "brief_sha256": book["launch"]["brief"]["sha256"], "reason": reason}
            need(len(sent) == 1 and {k: sent[0].get(k) for k in want} == want, f"{what}: the POSTs are {sent}, want one {want}")
            tab.audit(what, allow=("/v1/go-for-launch",))
            ctx.close()


def ap_old_18(browser):
    book = json.loads(GOLDEN_18.read_text(encoding="utf-8"))
    need(book.get("schema") == "lights-out/logbook/1.8" and "pauses" not in book, "ap: golden-1.8.json is not a 1.8 logbook with no pauses")
    with Console(GOLDEN_18) as old:
        for scheme in ("light", "dark"):
            ctx = browser.new_context(color_scheme=scheme, viewport=DESKTOP)
            tab = Tab(ctx, old.base)
            draw_kanban(tab, f"ap ({scheme})")
            tab.page.wait_for_timeout(300)
            bad = old_problems(tab.page.evaluate(OLD_JS))
            need(not bad, f"ap ({scheme}): {bad[0] if bad else ''}", *bad)
            tab.page.goto("about:blank")
            tab.load("#tickets")
            tab.page.wait_for_timeout(300)
            need(tab.page.locator("main [data-closed]").count() == 0, f"ap ({scheme}): the Tickets screen marks a row closed over 1.8")
            tab.page.goto("about:blank")
            tab.load("#overview")
            wait_for(tab, "#your-turn", f"ap ({scheme})")
            tab.page.wait_for_timeout(300)
            need(tab.page.locator('[id*="-unpause-"]').count() == 0, f"ap ({scheme}): the Overview offers an unpause over 1.8")
            tab.audit(f"ap ({scheme})")
            ctx.close()
            ctx = browser.new_context(color_scheme=scheme, viewport=PHONE)
            tab = Tab(ctx, old.base)
            draw_kanban(tab, f"ap ({scheme}, 390x844)")
            tab.page.wait_for_timeout(300)
            said = tab.page.evaluate(JUMP_JS)
            bad = jump_problems(said, {}, set())
            need(said and not bad, f"ap ({scheme}, 390x844): {bad[0] if bad else 'no band bar'}", *bad)
            tab.audit(f"ap ({scheme}, 390x844)")
            ctx.close()


def main():
    real = sys.stdout
    sys.stdout = sys.stderr  # a library that prints must not break the one-line contract
    try:
        need(GOLDEN.is_file(), f"{GOLDEN.relative_to(ROOT)} not found")
        need((ROOT / "console" / "serve.py").is_file(), "console/serve.py not found")
        golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
        need(golden.get("schema") == "lights-out/logbook/1.9", f"the golden's schema is {golden.get('schema')!r}, want lights-out/logbook/1.9")
        need(GOLDEN_18.is_file(), f"{GOLDEN_18.relative_to(ROOT)} not found: the 1.8 degradation (ap) reads it")
        need(GOLDEN_15.is_file(), f"{GOLDEN_15.relative_to(ROOT)} not found: the 1.5 degradation (ae) reads it")
        need(GOLDEN_14.is_file(), f"{GOLDEN_14.relative_to(ROOT)} not found: the 1.4 degradation (ad) reads it")
        need(any(t.get("adrs") for t in golden["tickets"]), "the golden has no ticket with adrs: it is not a 1.2 or later logbook")
        need(GOLDEN_12.is_file(), f"{GOLDEN_12.relative_to(ROOT)} not found: the 1.2 degradation (z) reads it")
        book12 = json.loads(GOLDEN_12.read_text(encoding="utf-8"))
        self_checks()
        self_checks_panels(golden)
        self_checks_flow(golden)
        self_checks_roles(golden)
        self_checks_burn(golden)
        self_checks_0149(golden)
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch()
            try:
                with Console(GOLDEN) as c:
                    say(f"console-ui: the console over {GOLDEN.name} on {c.base}")
                    a_posts(browser, c.base)
                    a_board(browser, c.base, golden)
                    b_hash(browser, c.base, golden)
                    c_themes(browser, c.base, golden)
                    d_editor(browser, c.base, golden)
                e_board(browser)
                f_adrs(browser)
                with tempfile.TemporaryDirectory() as tmp:
                    books, paths = derive(golden, pathlib.Path(tmp))
                    nbooks, npaths = derive_net(golden, pathlib.Path(tmp))
                    with Console(GOLDEN) as plain, Console(paths["held"]) as held, Console(paths["holders"]) as waiting:
                        bases = {"golden": plain.base, "held": held.base, "holders": waiting.base}
                        with Console(paths["faces"]) as faces, Console(paths["long"]) as long:
                            bases.update({"faces": faces.base, "long": long.base})
                            l_face(browser, bases, golden, books)
                            m_back(browser, bases, golden)
                            n_only_mine(browser, bases, golden)
                            o_flight(browser, bases, golden)
                            p_long(browser, bases)
                            q_contrast(browser, bases)
                            r_bands(browser, bases, golden)
                            s_nodrag(browser, bases, books["held"])
                            net_nodrag(browser, bases)
                            q_network(browser, bases)
                            t_route(browser, bases, golden)
                            u_contract(browser, bases, golden)
                            v_derived(browser, nbooks, npaths)
                            w_cli(browser, bases, golden)
                            x_replay(browser, bases, golden)
                            y_live(browser, bases, golden, nbooks)
                            z_old(browser, book12)
                            t_agents(browser, bases, golden)
                            aa_why(browser, bases, golden)
                            ab_launch(browser, bases, golden, books)
                            ac_canary(browser, bases, golden)
                            ae_flow(browser, bases, golden)
                            af_roles(browser, bases, golden)
                            ag_burn(browser, bases, golden, pathlib.Path(tmp))
                            ah_intakes(browser, bases, golden)
                            ai_screen(browser, bases, golden)
                            aj_paused_band(browser, bases, golden)
                            ak_held_card(browser, bases, golden)
                            al_closed(browser, bases, golden)
                            am_rules(browser, bases, golden, pathlib.Path(tmp))
                            an_writes(browser, bases, golden)
                            ao_release_paused(browser, bases, golden, books)
                            ap_old_18(browser)
                        g_fit(browser, bases, golden)
                        h_now(browser, bases, golden, books)
                        i_overview(browser, bases, golden, books)
                        j_timeline(browser, bases, golden)
                        k_editor(browser, bases)
                    ad_panels(browser, golden, pathlib.Path(tmp))
            finally:
                browser.close()
        line, code = f"GO: {NAME}", 0
    except Fail as fail:
        line, code = f"NO-GO: {NAME} — {' '.join(str(fail).split())}", 1
    except Exception as exc:  # noqa: BLE001 - whatever else breaks is a NO-GO with its name, never a traceback on stdout
        import traceback
        traceback.print_exc()
        line, code = f"NO-GO: {NAME} — {type(exc).__name__}: {' '.join(str(exc).split())[:300]}", 1
    print(line, file=real, flush=True)
    return code


if __name__ == "__main__":
    sys.exit(main())
