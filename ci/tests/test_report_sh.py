"""Tests for package/report.sh, written from docs/adr/0152 §2-§4, never from
the implementation.

The footer, the badge and the advisory line are fixed text; the comment is a
marker line per check name, then the summary, cut at 60,000 bytes; the upsert
edits the one comment of the pull request whose first line is the marker,
reading at most 10 pages of 100, and posts one only when there is none, so
two runs leave one comment. The REST API is a fake curl on PATH that keeps
the pull request's comments in a file: no network.
"""

import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
REPORT = os.path.join(ROOT, "package", "report.sh")
REPO = "https://github.com/nicolaguglielmi/lights-out"

FAKE_CURL = r'''#!/usr/bin/env python3
import json, os, sys, urllib.parse
args = sys.argv[1:]
out = method = data = None
url = None
i = 0
while i < len(args):
    a = args[i]
    if a in ("-o", "-w", "-H", "-X", "--data-binary"):
        v = args[i + 1]
        if a == "-o": out = v
        if a == "-X": method = v
        if a == "--data-binary": data = open(v[1:]).read()
        i += 2
        continue
    if not a.startswith("-"):
        url = a
    i += 1
state_path = os.environ["FAKE_STATE"]
state = json.load(open(state_path))
method = method or "GET"
u = urllib.parse.urlparse(url)
q = urllib.parse.parse_qs(u.query)
state["calls"].append([method, u.path, dict((k, v[0]) for k, v in q.items())])
code, body = 500, {}
api = "/repos/o/r"
fail = state.get("fail", {})
if method in fail:
    code, body = fail[method], {"message": "no"}
elif method == "GET" and u.path == api + "/issues/7/comments":
    per, page = int(q["per_page"][0]), int(q["page"][0])
    code, body = 200, state["comments"][(page - 1) * per: page * per]
elif method == "PATCH" and u.path.startswith(api + "/issues/comments/"):
    cid = int(u.path.rsplit("/", 1)[1])
    for c in state["comments"]:
        if c["id"] == cid:
            c["body"] = json.loads(data)["body"]
    code, body = 200, {"id": cid, "html_url": f"https://example.invalid/c/{cid}"}
elif method == "POST" and u.path == api + "/issues/7/comments":
    cid = 1 + max([c["id"] for c in state["comments"]] or [0])
    state["comments"].append({"id": cid, "body": json.loads(data)["body"]})
    code, body = 201, {"id": cid, "html_url": f"https://example.invalid/c/{cid}"}
json.dump(state, open(state_path, "w"))
open(out, "w").write(json.dumps(body))
sys.stdout.write(str(code))
'''


def run(*args, env=None):
    return subprocess.run(["sh", REPORT, *args], capture_output=True, text=True, env=env, check=False)


class TextTest(unittest.TestCase):
    def test_footer_names_the_version_and_links_the_gates_and_the_badge(self):
        got = run("footer", "1.3.0")
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertEqual(got.stdout,
                         f"<sub>Judged by [lights-out]({REPO}) 1.3.0 · "
                         f"[what each gate means]({REPO}/blob/main/docs/reference.md#pr-gates) · "
                         f"[add the badge]({REPO}/blob/main/docs/use-on-your-repo.md#the-badge)</sub>\n")

    def test_the_footer_anchors_are_headings_of_the_docs(self):
        for doc, anchor in (("docs/reference.md", "pr-gates"), ("docs/use-on-your-repo.md", "the-badge")):
            with open(os.path.join(ROOT, doc), encoding="utf-8") as fh:
                slugs = {re.sub(r"[^a-z0-9 -]", "", m.group(1).strip().lower()).replace(" ", "-")
                         for m in re.finditer(r"^#+ (.+)$", fh.read(), re.M)}
            self.assertIn(anchor, slugs, doc)

    def test_badge_is_the_static_shields_badge_linking_lights_out(self):
        got = run("badge")
        self.assertEqual((got.returncode, got.stdout),
                         (0, f"[![gated by lights-out](https://img.shields.io/badge/gated_by-lights--out-1f2328)]({REPO})\n"))

    def test_advisory_says_the_job_does_not_fail_and_the_check_is_neutral(self):
        got = run("advisory")
        self.assertEqual(got.returncode, 0)
        self.assertEqual(got.stdout, "> **Advisory run** (`fail-on: never`): a NO-GO here does not fail the job, "
                                     "and its check is neutral. `fail-on: no-go` enforces it.\n")

    def test_usage_errors_exit_2_with_nothing_on_stdout(self):
        for argv in ((), ("nope",), ("footer",), ("footer", ""), ("badge", "x"), ("comment", "n"),
                     ("comment", "n", "/no/such/file"), ("upsert", "/no/such/file", "7")):
            got = run(*argv)
            self.assertEqual((got.returncode, got.stdout), (2, ""), argv)


class CommentTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)

    def summary(self, text):
        path = os.path.join(self.dir, "summary.md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def test_the_marker_names_the_check_and_the_summary_follows_whole(self):
        text = "### lights-out gates\n\n`GO: gates — risk low, eligible for auto-merge`\n\n<sub>footer</sub>\n"
        got = run("comment", "lights-out gates", self.summary(text))
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertEqual(got.stdout, "<!-- lights-out-comment: lights-out gates -->\n" + text)

    def test_a_double_dash_cannot_close_the_marker(self):
        got = run("comment", "lights-out --- gates -- x", self.summary("s\n"))
        first = got.stdout.splitlines()[0]
        self.assertEqual(first, "<!-- lights-out-comment: lights-out - gates - x -->")

    def test_a_summary_over_60000_bytes_is_cut_and_says_so(self):
        got = run("comment", "n", self.summary("a" * 70000))
        lines = got.stdout.split("\n")
        self.assertEqual(lines[0], "<!-- lights-out-comment: n -->")
        self.assertEqual(lines[1], "a" * 60000)
        self.assertIn("cut at 60,000 bytes", got.stdout)
        self.assertEqual(run("comment", "n", self.summary("a" * 60000)).stdout.count("cut at"), 0)


class UpsertTest(unittest.TestCase):
    MARK = "<!-- lights-out-comment: lights-out gates -->"

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        bin_dir = os.path.join(self.dir, "bin")
        os.mkdir(bin_dir)
        curl = os.path.join(bin_dir, "curl")
        with open(curl, "w") as fh:
            fh.write(FAKE_CURL)
        os.chmod(curl, os.stat(curl).st_mode | stat.S_IXUSR)
        self.state = os.path.join(self.dir, "state.json")
        self.env = dict(os.environ, PATH=bin_dir + os.pathsep + os.environ["PATH"], FAKE_STATE=self.state,
                        GH_TOKEN="t", GITHUB_API_URL="https://api.invalid", GITHUB_REPOSITORY="o/r")
        self.body = os.path.join(self.dir, "body.md")
        with open(self.body, "w") as fh:
            fh.write(self.MARK + "\n`GO: gates`\n")

    def given(self, comments, fail=None):
        with open(self.state, "w") as fh:
            json.dump({"comments": comments, "calls": [], "fail": fail or {}}, fh)

    def seen(self):
        with open(self.state) as fh:
            return json.load(fh)

    def upsert(self, env=None):
        return run("upsert", self.body, "7", env=env or self.env)

    def writes(self):
        return [(m, p) for m, p, _ in self.seen()["calls"] if m != "GET"]

    def test_no_comment_of_ours_posts_one(self):
        self.given([{"id": 1, "body": "a review"}])
        got = self.upsert()
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertEqual(got.stdout, "https://example.invalid/c/2\n")
        self.assertEqual(self.writes(), [("POST", "/repos/o/r/issues/7/comments")])
        self.assertEqual(self.seen()["comments"][1]["body"], self.MARK + "\n`GO: gates`\n")

    def test_two_runs_leave_one_comment_edited(self):
        self.given([])
        self.assertEqual(self.upsert().returncode, 0)
        with open(self.body, "w") as fh:
            fh.write(self.MARK + "\n`NO-GO: gates — test: 1 failed`\n")
        got = self.upsert()
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertEqual(self.writes(), [("POST", "/repos/o/r/issues/7/comments"),
                                         ("PATCH", "/repos/o/r/issues/comments/1")])
        ours = [c for c in self.seen()["comments"] if c["body"].startswith(self.MARK)]
        self.assertEqual(len(ours), 1)
        self.assertIn("NO-GO", ours[0]["body"])

    def test_ours_on_the_second_page_is_edited_not_posted_again(self):
        comments = [{"id": i, "body": f"comment {i}"} for i in range(1, 151)]
        comments[119]["body"] = self.MARK + "\nold\n"
        self.given(comments)
        got = self.upsert()
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertEqual(self.writes(), [("PATCH", "/repos/o/r/issues/comments/120")])
        pages = [q for m, _, q in self.seen()["calls"] if m == "GET"]
        self.assertEqual(pages, [{"per_page": "100", "page": "1"}, {"per_page": "100", "page": "2"}])

    def test_only_a_first_line_marks_a_comment_and_another_check_is_left_alone(self):
        self.given([{"id": 1, "body": "quoting:\n" + self.MARK + "\n"},
                    {"id": 2, "body": "<!-- lights-out-comment: lights-out test-proof -->\nx\n"}])
        self.upsert()
        self.assertEqual(self.writes(), [("POST", "/repos/o/r/issues/7/comments")])
        self.assertEqual(self.seen()["comments"][1]["body"], "<!-- lights-out-comment: lights-out test-proof -->\nx\n")

    def test_it_reads_at_most_ten_pages(self):
        self.given([{"id": i, "body": "x"} for i in range(1, 1201)])
        self.assertEqual(self.upsert().returncode, 0)
        self.assertEqual(len([c for c in self.seen()["calls"] if c[0] == "GET"]), 10)
        self.assertEqual(self.writes(), [("POST", "/repos/o/r/issues/7/comments")])

    def test_a_refused_listing_writes_nothing_and_fails(self):
        self.given([], fail={"GET": 403})
        got = self.upsert()
        self.assertEqual((got.returncode, got.stdout), (1, ""))
        self.assertIn("HTTP 403", got.stderr)
        self.assertEqual(self.writes(), [])

    def test_a_refused_write_fails(self):
        self.given([], fail={"POST": 403})
        got = self.upsert()
        self.assertEqual((got.returncode, got.stdout), (1, ""))
        self.assertIn("HTTP 403", got.stderr)

    def test_without_a_token_nothing_is_called(self):
        self.given([])
        env = dict(self.env)
        del env["GH_TOKEN"]
        got = self.upsert(env)
        self.assertNotEqual(got.returncode, 0)
        self.assertEqual(self.seen()["calls"], [])


if __name__ == "__main__":
    unittest.main()
