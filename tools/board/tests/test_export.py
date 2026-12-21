import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import _boardlib as bl  # noqa: E402

EXPORT = HERE.parent / "export"
NOW = dt.datetime(2026, 11, 13, 10, 30, tzinfo=dt.timezone(dt.timedelta(hours=7)))

ITEMS = [
    {"title": "Ship the Example Co widget", "status": "Next", "area": "lab", "due": "2026-11-20",
     "estimate (h)": 2, "week": {"title": "2026-W47", "startDate": "2026-11-16", "duration": 7},
     "content": {"type": "Issue", "number": 3, "repository": "acme/widgets",
                 "url": "https://github.com/acme/widgets/issues/3"}},
    {"title": "Fix | pipe\nand newline", "status": "In progress", "area": "ecosys",
     "content": {"type": "Issue", "number": 7, "repository": "acme/tools",
                 "url": "https://github.com/acme/tools/issues/7"}},
    {"title": "Draft idea", "status": None, "content": {"type": "DraftIssue", "title": "Draft idea"}},
    {"title": "Earlier due", "status": "Next", "due": "2026-11-15", "estimate (h)": 0.5,
     "content": {"type": "Issue", "number": 1, "repository": "acme/widgets",
                 "url": "https://github.com/acme/widgets/issues/1"}},
]


class RenderTest(unittest.TestCase):
    def setUp(self):
        self.text = bl.render(ITEMS, NOW, project_url="https://github.com/orgs/acme/projects/1")
        self.lines = self.text.splitlines()

    def test_first_line_is_snapshot_with_offset(self):
        self.assertEqual(self.lines[0], "snapshot: 2026-11-13T10:30+07:00")

    def test_groups_in_board_order_with_counts(self):
        headings = [line for line in self.lines if line.startswith("## ")]
        self.assertEqual(headings, ["## In progress (1)", "## Next (2)", "## (no status) (1)"])
        self.assertIn("4 items: In progress 1, Next 2, (no status) 1.", self.text)

    def test_row_fields_and_sort_by_due(self):
        rows = [line for line in self.lines if line.startswith("| ") and "acme/widgets" in line]
        self.assertEqual(rows[0], "| Earlier due |  | 2026-11-15 |  | 0.5 h | "
                                  "[widgets#1](https://github.com/acme/widgets/issues/1) |")
        self.assertEqual(rows[1], "| Ship the Example Co widget | lab | 2026-11-20 | 2026-W47 | 2 h | "
                                  "[widgets#3](https://github.com/acme/widgets/issues/3) |")

    def test_cells_escape_pipes_and_newlines(self):
        self.assertIn("| Fix \\| pipe and newline | ecosys |", self.text)

    def test_draft_has_no_link(self):
        self.assertIn("| Draft idea |  |  |  |  | draft |", self.text)

    def test_naive_time_rejected(self):
        with self.assertRaises(ValueError):
            bl.render([], dt.datetime(2026, 11, 13))

    def test_empty_board(self):
        text = bl.render([], NOW)
        self.assertIn("0 items.", text)
        self.assertNotIn("## ", text)


class GhEnvTest(unittest.TestCase):
    def test_drops_token_vars_and_keeps_the_rest(self):
        env = {"PATH": "/usr/bin", "HOME": "/home/example", "GH_TOKEN": "fake-1", "GITHUB_TOKEN": "fake-2"}
        self.assertEqual(bl.gh_env(env), {"PATH": "/usr/bin", "HOME": "/home/example"})

    def test_does_not_change_the_input(self):
        env = {"GH_TOKEN": "fake-1"}
        bl.gh_env(env)
        self.assertEqual(env, {"GH_TOKEN": "fake-1"})


# A stand-in for gh: records which token variables it saw, then prints the JSON in FAKE_GH_OUT.
FAKE_GH = """#!/usr/bin/env python3
import json, os, sys
seen = [k for k in ("GH_TOKEN", "GITHUB_TOKEN") if k in os.environ]
with open(os.environ["FAKE_GH_LOG"], "w", encoding="utf-8") as fh:
    json.dump({"argv": sys.argv[1:], "tokens": seen}, fh)
with open(os.environ["FAKE_GH_OUT"], encoding="utf-8") as fh:
    sys.stdout.write(fh.read())
"""


class FakeGhTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        bindir = self.tmp / "bin"
        bindir.mkdir()
        gh = bindir / "gh"
        gh.write_text(FAKE_GH, encoding="utf-8")
        gh.chmod(0o755)
        self.log = self.tmp / "gh-log.json"
        self.answer = self.tmp / "gh-out.json"
        self.env = dict(os.environ, PATH=f"{bindir}{os.pathsep}{os.environ.get('PATH', '')}",
                        FAKE_GH_LOG=str(self.log), FAKE_GH_OUT=str(self.answer),
                        GH_TOKEN="fake-session-token", GITHUB_TOKEN="fake-ci-token")

    def run_cli(self, *args):
        return subprocess.run([sys.executable, str(EXPORT), *args], capture_output=True, text=True,
                              check=False, env=self.env)

    def test_gh_runs_without_token_vars(self):
        self.answer.write_text(json.dumps({"items": ITEMS, "totalCount": 4}), encoding="utf-8")
        proc = self.run_cli("--stdout", "--owner", "acme")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("4 items:", proc.stdout)
        log = json.loads(self.log.read_text(encoding="utf-8"))
        self.assertEqual(log["tokens"], [])
        self.assertEqual(log["argv"][:2], ["project", "item-list"])

    def test_zero_items_from_gh_fail_with_auth_hint_and_keep_the_file(self):
        self.answer.write_text(json.dumps({"items": [], "totalCount": 0}), encoding="utf-8")
        out = self.tmp / "board.md"
        out.write_text("snapshot: old\n", encoding="utf-8")
        proc = self.run_cli("--out", str(out), "--owner", "acme")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("0 items", proc.stderr)
        self.assertIn("gh auth status", proc.stderr)
        self.assertIn("project", proc.stderr)
        self.assertEqual(out.read_text(encoding="utf-8"), "snapshot: old\n")

    def test_zero_items_from_gh_fail_with_stdout_too(self):
        self.answer.write_text(json.dumps({"items": []}), encoding="utf-8")
        proc = self.run_cli("--stdout", "--owner", "acme")
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(proc.stdout, "")


class CliTest(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, str(EXPORT), *args], capture_output=True, text=True, check=False)

    def test_writes_file_from_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "items.json"
            src.write_text(json.dumps({"items": ITEMS, "totalCount": 4}), encoding="utf-8")
            out = Path(tmp) / "board.md"
            proc = self.run_cli("--input", str(src), "--out", str(out))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue(out.read_text(encoding="utf-8").startswith("snapshot: "))

    def test_truncated_listing_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "items.json"
            src.write_text(json.dumps({"items": ITEMS, "totalCount": 9}), encoding="utf-8")
            proc = self.run_cli("--input", str(src), "--stdout")
            self.assertEqual(proc.returncode, 1)
            self.assertIn("only 4 of 9", proc.stderr)

    def test_empty_input_file_is_allowed(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "items.json"
            src.write_text(json.dumps({"items": []}), encoding="utf-8")
            proc = self.run_cli("--input", str(src), "--stdout")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("0 items.", proc.stdout)

    def test_missing_out_folder_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "items.json"
            src.write_text(json.dumps({"items": []}), encoding="utf-8")
            proc = self.run_cli("--input", str(src), "--out", str(Path(tmp) / "nope" / "board.md"))
            self.assertEqual(proc.returncode, 1)


if __name__ == "__main__":
    unittest.main()
