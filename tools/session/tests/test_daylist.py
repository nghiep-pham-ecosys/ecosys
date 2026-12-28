"""Tests of tools/session/daylist on synthetic day lists in temp folders (synthetic data only)."""

import datetime as dt
import multiprocessing as mp
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import _daylistlib as dl  # noqa: E402

DAYLIST = HERE.parent / "daylist"
NOW = dt.datetime(2026, 3, 2, 9, 5, tzinfo=dl.VN_TZ)

SAMPLE = """\
# Việc hôm nay · T2 02/03/2026 · S9
Agent: Example agent (root) · Started 08:00 · Ended —

## 🙋 Cần anh
- check the Acme draft

## Nghiep's decisions
- 08:10 go with plan B

## Việc trong ngày
- item one

<!-- PRO:BEGIN -->
## CC Pro · cập nhật 08:20
- ✅ 08:20 shared the Example Co post — link

<!-- PRO:END -->

<!-- TEAM:BEGIN -->
## CC Team
- 🔄 08:30 lane A running

<!-- TEAM:END -->

## Phiên sau bắt đầu từ
1. first thing
"""


def _worker(args):
    path, block, text, hold, use_lock, barrier = args
    barrier.wait()
    dl.append_line(Path(path), block, text, NOW, use_lock=use_lock, hold=hold)


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "VIEC-HOM-NAY.md"
        self.path.write_text(SAMPLE, encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def lines(self):
        return self.path.read_text(encoding="utf-8").splitlines()

    def run_cli(self, *args):
        return subprocess.run([sys.executable, str(DAYLIST), "--file", str(self.path), *args],
                              capture_output=True, text=True, timeout=30)

    def assert_only_added(self, before, after, added):
        """after == before with exactly the `added` lines inserted, every other line unchanged and in order."""
        rest = list(after)
        for ln in added:
            self.assertIn(ln, rest)
            rest.remove(ln)
        self.assertEqual(rest, before)


class TestInsert(Fixture):
    def test_team_line_goes_to_the_end_of_the_team_block(self):
        before = self.lines()
        line, _ = dl.append_line(self.path, "team", "PR #12 opened", NOW)
        self.assertEqual(line, "- 09:05 PR #12 opened")
        after = self.lines()
        self.assert_only_added(before, after, [line])
        i = after.index(line)
        self.assertEqual(after[i - 1], "- 🔄 08:30 lane A running")
        self.assertEqual(after[i + 1], "")
        self.assertEqual(after[i + 2], "<!-- TEAM:END -->")

    def test_pro_line_stays_inside_the_pro_markers(self):
        before = self.lines()
        line, _ = dl.append_line(self.path, "pro", "✅ mail facts sent", NOW)
        self.assertEqual(line, "- ✅ 09:05 mail facts sent")
        after = self.lines()
        self.assert_only_added(before, after, [line])
        i = after.index(line)
        self.assertLess(after.index("<!-- PRO:BEGIN -->"), i)
        self.assertLess(i, after.index("<!-- PRO:END -->"))
        self.assertEqual(after[i - 1], "- ✅ 08:20 shared the Example Co post — link")

    def test_decisions_line_goes_before_the_next_heading(self):
        before = self.lines()
        line, _ = dl.append_line(self.path, "decisions", "approve post 3", NOW)
        after = self.lines()
        self.assert_only_added(before, after, [line])
        i = after.index(line)
        self.assertEqual(after[i - 1], "- 08:10 go with plan B")
        self.assertEqual(after[i + 2], "## Việc trong ngày")

    def test_status_marks_go_before_the_time(self):
        for mark in dl.STATUS_MARKS:
            self.assertEqual(dl.format_line(f"{mark}  item  x", NOW), f"- {mark} 09:05 item x")
        self.assertEqual(dl.format_line("plain   words", NOW), "- 09:05 plain words")

    def test_time_comes_from_the_clock_in_vietnam_time(self):
        utc = dt.datetime(2026, 3, 2, 23, 59, tzinfo=dt.timezone.utc)
        self.assertEqual(dl.format_line("x", utc), "- 06:59 x")

    def test_empty_text_is_an_error(self):
        with self.assertRaises(dl.DayListError):
            dl.format_line("   ", NOW)

    def test_heading_without_markers_is_found(self):
        self.path.write_text("# Việc hôm nay\n## CC Team\n- a\n\n## Phiên sau bắt đầu từ\n1. x\n", encoding="utf-8")
        dl.append_line(self.path, "team", "b", NOW)
        self.assertEqual(self.lines()[:5], ["# Việc hôm nay", "## CC Team", "- a", "- 09:05 b", ""])

    def test_empty_block_gets_the_line_after_its_heading(self):
        self.path.write_text("<!-- PRO:BEGIN -->\n## CC Pro\n\n<!-- PRO:END -->\n", encoding="utf-8")
        dl.append_line(self.path, "pro", "first", NOW)
        self.assertEqual(self.lines(), ["<!-- PRO:BEGIN -->", "## CC Pro", "- 09:05 first", "", "<!-- PRO:END -->"])

    def test_crlf_and_missing_final_newline_are_kept(self):
        self.path.write_bytes(b"## Nghiep's decisions\r\n- 08:00 a\r\n## Other\r\n- z")
        dl.append_line(self.path, "decisions", "b", NOW)
        self.assertEqual(self.path.read_bytes(), b"## Nghiep's decisions\r\n- 08:00 a\r\n- 09:05 b\r\n## Other\r\n- z")
        self.path.write_bytes(b"## Nghiep's decisions\n- 08:00 a")
        dl.append_line(self.path, "decisions", "b", NOW)
        self.assertEqual(self.path.read_bytes(), b"## Nghiep's decisions\n- 08:00 a\n- 09:05 b\n")

    def test_file_mode_is_kept_and_lock_file_is_a_sibling(self):
        os.chmod(self.path, 0o640)
        dl.append_line(self.path, "team", "x", NOW)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o640)
        self.assertTrue((self.path.parent / ".VIEC-HOM-NAY.md.lock").exists())
        self.assertEqual(sorted(p.name for p in self.path.parent.iterdir()), [".VIEC-HOM-NAY.md.lock", "VIEC-HOM-NAY.md"])

    def test_workspace_root_of_a_lane_worktree(self):
        self.assertEqual(dl.default_list(Path("/w/ws/.tmp-session/wt/S1-x")), Path("/w/ws/.tmp-session/VIEC-HOM-NAY.md"))
        self.assertEqual(dl.default_list(Path("/w/ws")), Path("/w/ws/.tmp-session/VIEC-HOM-NAY.md"))

    def test_header_date(self):
        self.assertEqual(dl.header_date(SAMPLE.splitlines()), dt.date(2026, 3, 2))
        self.assertIsNone(dl.header_date(["# no date"]))
        self.assertIsNone(dl.header_date(["# List · 99/99/2026 · S9"]))
        two = "# List · after 01/03/2026 · T2 02/03/2026 · S9"
        self.assertEqual(dl.header_date([two]), dt.date(2026, 3, 2))


class TestMissing(Fixture):
    def test_missing_block_is_an_error_and_the_file_is_unchanged(self):
        self.path.write_text("# Việc hôm nay\n## CC Team\n- a\n", encoding="utf-8")
        before = self.path.read_bytes()
        with self.assertRaisesRegex(dl.DayListError, "block pro not found.*--create"):
            dl.append_line(self.path, "pro", "x", NOW)
        self.assertEqual(self.path.read_bytes(), before)

    def test_cli_missing_block_exits_1_with_a_message(self):
        self.path.write_text("# Việc hôm nay\n## CC Team\n- a\n", encoding="utf-8")
        before = self.path.read_bytes()
        res = self.run_cli("decisions", "x")
        self.assertEqual(res.returncode, 1)
        self.assertIn("block decisions not found", res.stderr)
        self.assertEqual(res.stdout, "")
        self.assertEqual(self.path.read_bytes(), before)

    def test_create_adds_the_block_before_the_next_session_heading(self):
        self.path.write_text("# Việc hôm nay\n## CC Team\n- a\n\n## Phiên sau bắt đầu từ\n1. x\n", encoding="utf-8")
        res = self.run_cli("--create", "pro", "✅", "done")
        self.assertEqual(res.returncode, 0, res.stderr)
        lines = self.lines()
        i = lines.index("<!-- PRO:BEGIN -->")
        self.assertEqual(lines[i + 1], "## CC Pro")
        self.assertRegex(lines[i + 2], r"^- ✅ \d\d:\d\d done$")
        self.assertEqual(lines[i + 3:], ["<!-- PRO:END -->", "## Phiên sau bắt đầu từ", "1. x"])

    def test_create_appends_at_the_end_without_a_next_session_heading(self):
        self.path.write_text("# Việc hôm nay\n- a", encoding="utf-8")
        dl.append_line(self.path, "decisions", "yes", NOW, create=True)
        self.assertEqual(self.lines(), ["# Việc hôm nay", "- a", "## Nghiep's decisions", "- 09:05 yes"])

    def test_create_never_duplicates_an_existing_block(self):
        before = self.lines()
        dl.append_line(self.path, "team", "x", NOW, create=True)
        self.assertEqual(self.lines().count("<!-- TEAM:BEGIN -->"), 1)
        self.assert_only_added(before, self.lines(), ["- 09:05 x"])

    def test_missing_file_exits_1(self):
        self.path.unlink()
        res = self.run_cli("team", "x")
        self.assertEqual(res.returncode, 1)
        self.assertIn("create the day's list first", res.stderr)
        self.assertFalse(self.path.exists())

    def test_unclosed_and_duplicate_markers_are_errors(self):
        self.path.write_text("<!-- TEAM:BEGIN -->\n## CC Team\n- a\n", encoding="utf-8")
        with self.assertRaisesRegex(dl.DayListError, "no '<!-- TEAM:END -->'"):
            dl.append_line(self.path, "team", "x", NOW)
        self.path.write_text("<!-- TEAM:BEGIN -->\n<!-- TEAM:END -->\n<!-- TEAM:BEGIN -->\n<!-- TEAM:END -->\n",
                             encoding="utf-8")
        with self.assertRaisesRegex(dl.DayListError, "2 '<!-- TEAM:BEGIN -->' markers"):
            dl.append_line(self.path, "team", "x", NOW)


class TestCli(Fixture):
    def test_cli_writes_one_line_with_the_clock_time(self):
        before = self.lines()
        res = self.run_cli("team", "lane", "B", "merged")
        self.assertEqual(res.returncode, 0, res.stderr)
        added = [ln for ln in self.lines() if ln not in before]
        self.assertEqual(len(added), 1)
        self.assertRegex(added[0], r"^- \d\d:\d\d lane B merged$")
        self.assertIn(added[0], res.stdout)

    def test_cli_rejects_multi_line_text_and_unknown_blocks(self):
        before = self.path.read_bytes()
        self.assertEqual(self.run_cli("team", "a\nb").returncode, 2)
        self.assertEqual(self.run_cli("other", "a").returncode, 2)
        self.assertEqual(self.path.read_bytes(), before)

    def test_cli_warns_when_the_header_date_is_not_today(self):
        res = self.run_cli("team", "x")  # the sample header is 02/03/2026
        self.assertEqual(res.returncode, 0)
        today = dl.vn_now().date()
        if today != dt.date(2026, 3, 2):
            self.assertIn("warning: the list header says 02/03/2026", res.stderr)


class TestConcurrency(Fixture):
    """Many writers on two blocks at once. Every line must land in its block; no line may be lost."""

    WRITERS = 6
    HOLD = 0.3  # seconds between read and write: every writer reads before any writes when there is no lock

    def _run(self, use_lock):
        ctx = mp.get_context("fork")
        barrier = ctx.Barrier(2 * self.WRITERS)
        jobs = [(str(self.path), block, f"{block} writer {i}", self.HOLD, use_lock, barrier)
                for i in range(self.WRITERS) for block in ("pro", "team")]
        procs = [ctx.Process(target=_worker, args=(job,)) for job in jobs]
        for p in procs:
            p.start()
        for p in procs:
            p.join(60)
            if p.is_alive():
                p.kill()  # by PID, never pkill -f
                p.join()
        return procs

    def test_concurrent_writers_keep_every_line(self):
        before = self.lines()
        procs = self._run(use_lock=True)
        self.assertTrue(all(p.exitcode == 0 for p in procs))
        after = self.lines()
        added = [f"- 09:05 {b} writer {i}" for i in range(self.WRITERS) for b in ("pro", "team")]
        self.assert_only_added(before, after, added)
        pro = after[after.index("<!-- PRO:BEGIN -->"):after.index("<!-- PRO:END -->")]
        team = after[after.index("<!-- TEAM:BEGIN -->"):after.index("<!-- TEAM:END -->")]
        self.assertEqual(sum("pro writer" in ln for ln in pro), self.WRITERS)
        self.assertEqual(sum("team writer" in ln for ln in team), self.WRITERS)

    def test_without_the_lock_lines_are_lost(self):
        """Proves the test above can fail: with the lock off, the same run drops lines."""
        self._run(use_lock=False)
        text = self.path.read_text(encoding="utf-8")
        found = len(re.findall(r"writer \d", text))
        self.assertLess(found, 2 * self.WRITERS)

    def test_concurrent_cli_processes_keep_every_line(self):
        before = self.lines()
        procs = [subprocess.Popen([sys.executable, str(DAYLIST), "--file", str(self.path), block, f"cli {block} {i}"],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                 for i in range(5) for block in ("pro", "team", "decisions")]
        for p in procs:
            try:
                p.wait(60)
            except subprocess.TimeoutExpired:
                p.kill()  # by PID
                p.wait()
        self.assertTrue(all(p.returncode == 0 for p in procs))
        after = self.lines()
        added = [ln for ln in after if re.match(r"^- \d\d:\d\d cli ", ln)]
        self.assertEqual(len(added), 15)
        self.assert_only_added(before, after, added)


if __name__ == "__main__":
    unittest.main()
