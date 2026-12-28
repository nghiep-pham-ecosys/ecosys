"""Tests of tools/session/morning on a fake workspace with stub tools (synthetic data only)."""

import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import _daylistlib as dl  # noqa: E402
import _morninglib as ml  # noqa: E402

MORNING = HERE.parent / "morning"
MONDAY = dt.date(2026, 3, 2)
SATURDAY = dt.date(2026, 3, 7)
NOW = dt.datetime(2026, 3, 2, 8, 30, tzinfo=ml.VN_TZ)

WS_OUT = """\
REPO      PATH              BRANCH  DIRTY  AHEAD/BEHIND  PRS  CI                 NOTE
ecosys    .                 main    0      +0/-0         0    success 2m (ci)    1 worktree
ops       private/ops       main    2      +0/-0         1    failure 1h (ci)
widgets   projects/widgets  dev     0      +0/-0         0    none               not main

Stale branches and leftover worktrees (`just ws-clean` removes the merged, clean ones):
  ecosys: worktree .tmp-session/wt/S1-x [feat/1-x]: not merged, clean
"""

BOARD_OUT = """\
snapshot: 2026-03-02T08:00+07:00

# Board snapshot

5 items: In progress 1, This week 2, Next 1, Done 1.

## In progress (1)

| Title | Area | Due | Week | Estimate | Link |
|---|---|---|---|---|---|
| Ship the Example Co widget | lab | 2026-03-04 |  | 2 h | [acme#1](https://example.com/1) |

## This week (2)

| Title | Area | Due | Week | Estimate | Link |
|---|---|---|---|---|---|
| Acme weekly item | ecosys | 2026-03-08 |  | 1 h | [acme#2](https://example.com/2) |
| Late Acme item | ecosys | 2026-02-27 |  | 1 h | [acme#3](https://example.com/3) |

## Next (1)

| Title | Area | Due | Week | Estimate | Link |
|---|---|---|---|---|---|
| Far item | ecosys | 2026-04-01 |  | 1 h | [acme#4](https://example.com/4) |

## Done (1)

| Title | Area | Due | Week | Estimate | Link |
|---|---|---|---|---|---|
| Old item | ecosys | 2026-03-03 |  | 1 h | [acme#5](https://example.com/5) |
"""

# The exact output format of private/ops/learn/deadlines.py --days N (ops#321), synthetic items.
DEADLINES_OUT = """\
OVERDUE 2026-02-28 acme-voucher: Acme exam voucher
OVERDUE 2026-03-01 21:30 example-quiz-0: Example Co course quiz 0
2026-03-03 20:00 example-quiz-1: Example Co course quiz 1 !48h
2026-03-04 acme-cert [code_expires]: Acme certificate code !48h
2026-03-10 example-exam: Example Co exam
deadlines: 2026-03-02..2026-03-15, 3 coming (2 within 48 h), 2 overdue
"""

JOBS = {
    "closures": ("30-DAY CLOSURES (proposed ghosted, Nghiep confirms) · 1 proposed, 0 held",
                 ["2026-01-20 #7 Example Co — Engineer · applied · 41 days"]),
    "followups": ("FOLLOW-UPS DUE THIS WEEK (2026-03-02 to 2026-03-08, plus overdue) · 0 rows", []),
    "prep": ("INTERVIEW PREP (within 48h: 2026-03-02 to 2026-03-04) · 1 row",
             ["2026-03-03 #9 Acme (AI) — AI Engineer · screen · level mid · prep notes.md"]),
}


def stub(path: Path, body: str) -> None:
    """A Python stub that logs its argv to <root>/calls.log, then runs `body`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!" + sys.executable + "\nimport sys, os, json, time\n"
                    "open(os.environ['MORNING_TEST_LOG'], 'a').write(' '.join([os.path.basename(sys.argv[0])]"
                    " + sys.argv[1:]) + '\\n')\n" + textwrap.dedent(body), encoding="utf-8")
    path.chmod(0o755)


def build_workspace(root: Path, seat: str = "team") -> dict:
    """Fake workspace with every source; returns the stub command paths."""
    (root / "repos.yaml").write_text("org: acme\nrepos: []\n", encoding="utf-8")
    stub(root / "tools" / "ws" / "status", f"print({WS_OUT!r}, end='')\n")
    stub(root / "tools" / "board" / "export", f"print({BOARD_OUT!r}, end='')\n")
    jobs = {k: (h, rows) for k, (h, rows) in JOBS.items()}
    stub(root / "tools" / "jobs" / "check", f"""
        jobs = {jobs!r}
        key = sys.argv[sys.argv.index('--section') + 1]
        head, rows = jobs[key]
        print('jobs check · data=x · today=2026-03-02 (Mon, week 2026-W10)')
        print()
        print('VALIDATION')
        print('  3 records: 0 errors, 0 warnings')
        print()
        print(head)
        for r in rows or ['(none)']:
            print('  ' + r)
        print()
        print(f'END jobs check · {{key}} {{len(rows)}}')
        """)
    data = root / "private" / "ops" / "jobs" / "applications.yaml"
    data.parent.mkdir(parents=True)
    data.write_text("[]\n", encoding="utf-8")
    learn = root / "private" / "ops" / "learn"
    stub(learn / "check_sohoc.py", "print('sohoc: 2026-03-02..2026-03-03, 4 study block(s), 1 missing')\n"
                                   "sys.exit(1)\n")
    stub(learn / "check_listening.py", "print('listening: 7 day(s), 0 problem(s)')\n")
    stub(learn / "deadlines.py", f"print({DEADLINES_OUT!r}, end='')\n")
    plan_dir = root / "private" / "ops" / "plan"
    plan_dir.mkdir(parents=True)
    (plan_dir / "sessions.yaml").write_text(
        "sessions:\n- week: 2026-W10\n  day: Mon 2026-03-02\n  window: 17:00-19:30 (fill 2 h)\n"
        "  actor: claude-code\n  items:\n  - 'feat: an Acme widget'\n  - 'docs: an Example Co note'\n",
        encoding="utf-8")
    stub(root / "projects" / "lab-to-prod" / "tools" / "post_status.py", """
        print('record: origin/publish-state')
        print('2026-03-02 2026-03-02-acme: linkedin ok, x MISSING')
        print('GAP: 2026-03-02 2026-03-02-acme x: open the live profile')
        print('1 post(s) due in the last 3 day(s), 1 missing channel(s)')
        sys.exit(1)
        """)
    studio = root / "projects" / "nghiep-motion-studio"
    studio.mkdir(parents=True)
    (studio / "justfile").write_text("pending-cleanup:\n    true\n", encoding="utf-8")
    bin_dir = root / "bin"
    stub(bin_dir / "just", "print('STAGED job-a: tag has no upload record')\nprint('CLEAN job-b: 2 video(s)')\n"
                           "print('OK   2 job(s) waiting')\n")
    stub(bin_dir / "claude", f"print(json.dumps({{'subscriptionType': {seat!r}, 'email': 'x@example.com'}}))\n")
    stub(bin_dir / "gh", "print(json.dumps([{'repository': {'name': 'widgets'}, 'number': 4, 'title': 'feat: x',"
                         " 'closedAt': '2026-03-01T10:00:00Z'}]))\n")
    return {"just": str(bin_dir / "just"), "claude": str(bin_dir / "claude"), "gh": str(bin_dir / "gh")}


class CliCase(unittest.TestCase):
    auto_list = True  # every run finds a day's list of its own date, so no warning line

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.log = self.root / "calls.log"

    def tearDown(self):
        self.tmp.cleanup()

    def run_morning(self, *args, cmds=None, today=MONDAY, now=NOW, entrypoint="cli"):
        cmds = cmds or {}
        if self.auto_list:
            self.write_list(f"# Việc hôm nay · T2 {today:%d/%m/%Y} · S9")
        argv = [sys.executable, str(MORNING), "--root", str(self.root), "--today", today.isoformat(),
                "--now", now.isoformat()]
        for key in ("just", "claude", "gh"):
            if key in cmds:
                argv += [f"--{key}", cmds[key]]
        env = {**os.environ, "MORNING_TEST_LOG": str(self.log), ml.ENTRYPOINT_VAR: entrypoint,
               "HOME": str(self.root / "home")}  # never the real ~/.claude
        proc = subprocess.run([*argv, *args], capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout.splitlines()

    def write_list(self, header: str) -> None:
        path = self.root / ".tmp-session" / dl.LIST_NAME
        path.parent.mkdir(exist_ok=True)
        path.write_text(header + "\nAgent: Example · Started 06:00\n", encoding="utf-8")

    def calls(self) -> str:
        return self.log.read_text(encoding="utf-8") if self.log.exists() else ""

    def out_file(self, day=MONDAY) -> Path:
        return self.root / ".tmp-session" / f"morning-{day.isoformat()}.md"


class FullRunTest(CliCase):
    def setUp(self):
        super().setUp()
        self.cmds = build_workspace(self.root, seat="team")
        self.lines = self.run_morning(cmds=self.cmds)
        self.text = "\n".join(self.lines)

    def line(self, prefix):
        found = [ln for ln in self.lines if ln.startswith(prefix)]
        self.assertEqual(len(found), 1, f"{prefix!r} in {self.lines}")
        return found[0]

    def test_cap_and_file_line(self):
        self.assertLessEqual(len(self.lines), ml.MAX_LINES)
        self.assertEqual(self.lines[-1], "Chi tiết: .tmp-session/morning-2026-03-02.md")

    def test_header_and_seat(self):
        self.assertEqual(self.lines[0], "Gom sáng T2 02/03/2026 08:30 · ghế Team (claude auth status)")
        self.assertIn("mục 2, 6, 10, 12, X + FB cá nhân của mục 8, LinkedIn + X của mục 9, đăng gói của mục 13, "
                      "đăng bài của mục 14 = phiên Pro", self.line("Ghế Team:"))
        self.assertNotIn("x@example.com", self.text + self.out_file().read_text(encoding="utf-8"))

    def test_sessions(self):
        self.assertTrue(self.line("1. Lịch:").startswith(
            "1. Lịch: cửa sổ CC 17:00-19:30, 2 việc (sessions.yaml) · Workflow: "))

    def test_ws(self):
        line = self.line("3. Repo:")
        self.assertIn("1/3 sạch", line)
        self.assertIn("lệch: ops, widgets", line)
        self.assertIn("CI đỏ 1 (ops)", line)
        self.assertIn("worktree 1", line)

    def test_merged(self):
        self.assertIn("1 PR từ 01/03 (widgets 1)", self.line("3. Merge:"))
        self.assertIn("search prs --owner acme --merged-at >=2026-03-01", self.calls())

    def test_board(self):
        self.assertEqual(self.line("3. Board:"),
                         "3. Board: 1 In progress, 2 hạn ≤ 7 ngày, 1 quá hạn, This week 2 (board-export --stdout)")

    def test_jobs_reads_each_section(self):
        self.assertEqual(self.line("4. Jobs:"),
                         "4. Jobs: 1 đề xuất đóng, 0 follow-up, prep 48 h: #9 03/03 screen (jobs-check)")
        for key in ml.JOB_SECTIONS:
            self.assertIn(f"--section {key}", self.calls())
        self.assertNotIn("Acme (AI)", self.text)  # names stay in the file, not in chat

    def test_deadlines(self):
        self.assertEqual(self.line("Hạn gần:"),
                         "Hạn gần: 3 mục/14 ngày, 2 quá hạn (acme-voucher 28/02, example-quiz-0 01/03 21:30), "
                         "2 trong 48 h (example-quiz-1 03/03 20:00, acme-cert 04/03) (deadlines.py --days 14)")
        self.assertNotIn("Example Co course quiz", self.text)  # the `what` text stays in the file
        self.assertIn("Example Co course quiz 1", self.out_file().read_text(encoding="utf-8"))
        self.assertIn("deadlines.py --days 14", self.calls())

    def test_deadlines_bad_file_is_na(self):
        stub(self.root / "private" / "ops" / "learn" / "deadlines.py",
             "print('ERROR deadlines.yaml: item 3: no due')\nprint('deadlines: 4 item(s), 1 problem(s)')\n"
             "sys.exit(2)\n")
        lines = self.run_morning("--fresh", cmds=self.cmds)
        line = next(ln for ln in lines if ln.startswith("Hạn gần:"))
        self.assertEqual(line, "Hạn gần: n/a (exit 2: ERROR deadlines.yaml: item 3: no due) (deadlines.py --days 14)")

    def test_deadlines_empty_window(self):
        stub(self.root / "private" / "ops" / "learn" / "deadlines.py",
             "print('deadlines: 2026-03-02..2026-03-15, 0 coming (0 within 48 h), 0 overdue')\n")
        lines = self.run_morning("--fresh", cmds=self.cmds)
        self.assertIn("Hạn gần: 0 mục/14 ngày, 0 quá hạn, 0 trong 48 h (deadlines.py --days 14)", lines)

    def test_study(self):
        line = self.line("7. Sổ học:")
        self.assertIn("sổ học THIẾU 1", line)
        self.assertIn("nghe đủ", line)
        self.assertIn("check_listening.py --through 2026-03-03", self.calls())

    def test_posts(self):
        line = self.line("8. Bài đăng:")
        self.assertIn("1 bài 3 ngày, thiếu 1 kênh: 02/03 x", line)  # Monday: at least 3 days
        self.assertIn("X + FB cá nhân = phiên Pro", line)
        self.assertIn("post_status.py --days 3 --fetch", self.calls())
        self.assertNotIn("--dispatch", self.calls())

    def test_video(self):
        self.assertEqual(self.line("11. Video:"), "11. Video: 1 chờ finish-upload, 1 chờ dọn (just pending-cleanup)")

    def test_connector_line(self):
        self.assertEqual(self.line("kết nối:"), "kết nối: lịch, day-job → gọi song song trong phiên")
        self.assertFalse([ln for ln in self.lines if ln.startswith("Chrome:")])

    def test_file_has_every_section(self):
        text = self.out_file().read_text(encoding="utf-8")
        for heading in ("## Tóm tắt", "## 1. Lịch", "## 3. Repo", "## 3. Merge", "## 3. Board", "## 4. Jobs",
                        "## Hạn gần", "## 7. Sổ học", "## 8. Bài đăng", "## 11. Video", "## Mục không gom"):
            self.assertIn(heading, text)
        self.assertIn("Acme (AI)", text)
        self.assertTrue(text.rstrip().endswith(ml.END))


class SeatAndWeekendTest(CliCase):
    def test_desktop_entrypoint_is_pro_without_auth_status(self):
        cmds = build_workspace(self.root, seat="team")  # the CLI login is the Team seat
        lines = self.run_morning(cmds=cmds, entrypoint="claude-desktop")
        self.assertTrue(lines[0].endswith("ghế Pro (CLAUDE_CODE_ENTRYPOINT=claude-desktop)"), lines[0])
        self.assertEqual(self.calls(), "")

    def test_seat_flag_wins_over_the_desktop_entrypoint(self):
        cmds = build_workspace(self.root, seat="pro")
        lines = self.run_morning("--seat", "team", cmds=cmds, entrypoint="claude-desktop")
        self.assertTrue(lines[0].endswith("ghế Team (--seat)"), lines[0])
        self.assertNotIn("claude auth status", self.calls())

    def test_other_entrypoints_ask_auth_status(self):
        cmds = build_workspace(self.root, seat="team")
        for entrypoint in ("cli", "sdk-cli", ""):
            with self.subTest(entrypoint=entrypoint):
                lines = self.run_morning("--fresh", cmds=cmds, entrypoint=entrypoint)
                self.assertTrue(lines[0].endswith("ghế Team (claude auth status)"), lines[0])

    def test_pro_weekday(self):
        cmds = build_workspace(self.root, seat="pro")
        lines = self.run_morning(cmds=cmds)
        self.assertIn("ghế Pro", lines[0])
        self.assertFalse([ln for ln in lines if ln.startswith("Ghế Team")])
        self.assertIn("Ghế Pro: mục 1, 3, 4, 5, 7, 11, kênh API của mục 8, YouTube + FB Page của mục 9, dựng gói của "
                      "mục 13, soạn bài của mục 14 = CC Team (daily-start, một chủ mỗi mục)", lines)
        self.assertIn("kết nối: Gmail → gọi song song trong phiên", lines)
        self.assertIn("Chrome: mục 6, 8, 9, 12, 13, 14 → làm trong phiên (chrome-recipes)", lines)
        self.assertIn("phiên: trang (mục 10), comments (mục 9)", lines)
        self.assertLessEqual(len(lines), ml.MAX_LINES)
        # Every local source belongs to a CC Team section: the Pro seat prints none of them and runs none.
        self.assertFalse([ln for ln in lines if ln[:1].isdigit() or ln.startswith("Hạn gần")], lines)
        self.assertEqual(self.calls(), "claude auth status\n")
        text = self.out_file().read_text(encoding="utf-8")
        self.assertIn("- 1. Lịch hôm nay: CC Team", text)
        self.assertIn("- 8. Bài đăng: kênh API = CC Team; ghế này: X + FB cá nhân", text)

    def test_pro_weekend(self):
        cmds = build_workspace(self.root, seat="pro")
        sat_now = dt.datetime(2026, 3, 7, 9, 0, tzinfo=ml.VN_TZ)
        lines = self.run_morning(cmds=cmds, today=SATURDAY, now=sat_now)
        self.assertIn("T7/CN: bỏ mục 2, 5, 6, 8, 9, 12 (daily-start §1)", lines)
        pro = next(ln for ln in lines if ln.startswith("Ghế Pro:"))
        self.assertIn("mục 1, 3, 4, 7, 11, dựng gói của mục 13, soạn bài của mục 14 = CC Team", pro)
        self.assertIn("kết nối: không cần hôm nay", lines)
        self.assertIn("Chrome: mục 13, 14 → làm trong phiên (chrome-recipes)", lines)
        self.assertIn("phiên: trang (mục 10)", lines)

    def test_team_weekend_skips(self):
        cmds = build_workspace(self.root, seat="team")
        sat_now = dt.datetime(2026, 3, 7, 9, 0, tzinfo=ml.VN_TZ)
        lines = self.run_morning(cmds=cmds, today=SATURDAY, now=sat_now)
        self.assertLessEqual(len(lines), ml.MAX_LINES)
        self.assertTrue(lines[0].startswith("Gom sáng T7 07/03/2026"))
        self.assertIn("T7/CN: bỏ mục 2, 5, 6, 8, 9, 12 (daily-start §1)", lines)
        team = next(ln for ln in lines if ln.startswith("Ghế Team:"))
        self.assertIn("mục 10, đăng gói của mục 13, đăng bài của mục 14 = phiên Pro", team)
        self.assertNotIn("mục 8", team)
        self.assertFalse([ln for ln in lines if ln.startswith("8. ")])
        self.assertNotIn("post_status.py", self.calls())
        self.assertIn("kết nối: lịch → gọi song song trong phiên", lines)
        self.assertIn("phiên: kiểm upload (mục 11)", lines)

    def test_team_weekday_session_line(self):
        cmds = build_workspace(self.root, seat="team")
        lines = self.run_morning(cmds=cmds)
        self.assertIn("phiên: comments (mục 9), kiểm upload (mục 11)", lines)
        self.assertIn("kết nối: lịch, day-job → gọi song song trong phiên", lines)  # Gmail is the Pro part of 9

    def test_thursday_checks_the_whole_week(self):
        cmds = build_workspace(self.root, seat="team")
        thu = dt.date(2026, 3, 5)
        lines = self.run_morning(cmds=cmds, today=thu, now=dt.datetime(2026, 3, 5, 8, 30, tzinfo=ml.VN_TZ))
        self.assertIn("post_status.py --days 4 --fetch", self.calls())
        post = next(ln for ln in lines if ln.startswith("8. "))
        self.assertIn("1 bài 4 ngày", post)
        self.assertIn("(post_status --days 4 --fetch)", post)

    def test_seat_flag_skips_claude(self):
        cmds = build_workspace(self.root, seat="team")
        lines = self.run_morning("--seat", "pro", cmds=cmds)
        self.assertIn("ghế Pro (--seat)", lines[0])
        self.assertNotIn("claude auth", self.calls())

    def test_seat_command_fails(self):
        cmds = build_workspace(self.root)
        cmds["claude"] = str(self.root / "bin" / "no-such-claude")
        lines = self.run_morning(cmds=cmds)
        self.assertIn("ghế Pro", lines[0])
        self.assertIn("coi như Pro", lines[0])


class NaPathTest(CliCase):
    def test_empty_workspace_prints_na_lines(self):
        (self.root / "bin").mkdir()
        lines = self.run_morning("--seat", "team", cmds={"gh": str(self.root / "bin" / "none"),
                                                         "just": str(self.root / "bin" / "none")})
        self.assertLessEqual(len(lines), ml.MAX_LINES)
        for prefix in ("1. Lịch: n/a", "3. Repo: n/a", "3. Merge: n/a", "3. Board: n/a", "4. Jobs: n/a",
                       "Hạn gần: n/a", "8. Bài đăng: n/a", "11. Video: n/a"):
            self.assertTrue([ln for ln in lines if ln.startswith(prefix)], f"{prefix} in {lines}")
        study = next(ln for ln in lines if ln.startswith("7. "))
        self.assertIn("sổ học n/a", study)
        self.assertTrue(self.out_file().is_file())

    def test_timeout_and_crash_give_na(self):
        build_workspace(self.root)
        stub(self.root / "tools" / "ws" / "status", "time.sleep(5)\n")
        stub(self.root / "tools" / "board" / "export", "raise SystemExit(3)\n")
        os.environ["MORNING_TEST_LOG"] = str(self.log)
        try:
            ctx = ml.Context(root=self.root, today=MONDAY, now=NOW, seat="team", python=sys.executable,
                             home=self.root / "home")
            sections = {s.key: s for s in ml.gather(ctx, timeouts={"ws": 0.5})}
        finally:
            del os.environ["MORNING_TEST_LOG"]
        self.assertEqual(sections["ws"].line, "Repo: n/a (quá 0.5 s) (ws-status --ci)")
        self.assertTrue(sections["board"].line.startswith("Board: n/a (exit 3"))
        self.assertTrue(sections["merged"].line.startswith("Merge: n/a"))  # gh=None
        self.assertTrue(sections["video"].line.startswith("Video: n/a"))  # just=None


class ReuseTest(CliCase):
    def setUp(self):
        super().setUp()
        self.cmds = build_workspace(self.root)
        self.first = self.run_morning(cmds=self.cmds)
        self.log.unlink()

    def test_second_run_within_4h_reuses(self):
        lines = self.run_morning(cmds=self.cmds, now=NOW + dt.timedelta(hours=3, minutes=59))
        self.assertEqual(lines[:-1], self.first[:-1])
        self.assertIn("bản 08:30, dùng lại", lines[-1])
        self.assertLessEqual(len(lines), ml.MAX_LINES)
        self.assertEqual(self.calls(), "claude auth status\n")  # only the seat check runs

    def test_other_seat_within_4h_gathers_again(self):
        stub(self.root / "bin" / "claude", "print(json.dumps({'subscriptionType': 'pro'}))\n")
        lines = self.run_morning(cmds=self.cmds, now=NOW + dt.timedelta(hours=1))
        self.assertNotIn("status --ci", self.calls())  # the Pro seat runs no local source
        self.assertIn("ghế Pro", lines[0])
        self.assertIn("Chrome: mục 6, 8, 9, 12, 13, 14 → làm trong phiên (chrome-recipes)", lines)
        self.assertNotIn("dùng lại", lines[-1])
        self.assertIn("seat=pro", self.out_file().read_text(encoding="utf-8"))

    def test_seat_flag_counts_for_reuse(self):
        lines = self.run_morning("--seat", "pro", cmds=self.cmds, now=NOW + dt.timedelta(hours=1))
        self.assertNotIn("dùng lại", lines[-1])
        self.assertIn("seat=pro", self.out_file().read_text(encoding="utf-8"))

    def test_new_date_never_reuses_yesterday(self):
        tuesday = MONDAY + dt.timedelta(days=1)
        late = dt.datetime(2026, 3, 3, 0, 30, tzinfo=ml.VN_TZ)
        # Even a copy of Monday's block under Tuesday's name (generated 16 h earlier, and on another date) is not reused.
        self.out_file(tuesday).write_text(self.out_file().read_text(encoding="utf-8"), encoding="utf-8")
        lines = self.run_morning(cmds=self.cmds, today=tuesday, now=late)
        self.assertIn("status --ci", self.calls())
        self.assertTrue(lines[0].startswith("Gom sáng T3 03/03/2026 00:30"))
        self.assertNotIn("dùng lại", lines[-1])

    def test_block_from_another_date_within_4h_is_not_reused(self):
        path = self.out_file()
        when = NOW + dt.timedelta(hours=1)
        lines = ml.reusable(path, when, "team", MONDAY)
        self.assertIsNotNone(lines)
        self.assertIsNone(ml.reusable(path, when, "team", MONDAY + dt.timedelta(days=1)))
        self.assertIsNone(ml.reusable(path, when, "pro", MONDAY))

    def test_after_4h_gathers_again(self):
        self.run_morning(cmds=self.cmds, now=NOW + dt.timedelta(hours=4))
        self.assertIn("status --ci", self.calls())

    def test_fresh_gathers_again(self):
        lines = self.run_morning("--fresh", cmds=self.cmds, now=NOW + dt.timedelta(minutes=5))
        self.assertIn("status --ci", self.calls())
        self.assertNotIn("dùng lại", lines[-1])
        self.assertIn("08:35", lines[0])

    def test_rewrite_keeps_text_outside_the_block(self):
        path = self.out_file()
        path.write_text("Hand notes above\n" + path.read_text(encoding="utf-8") + "\nSession notes below\n",
                        encoding="utf-8")
        self.run_morning("--fresh", cmds=self.cmds)
        text = path.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("Hand notes above\n" + ml.BEGIN))
        self.assertTrue(text.rstrip().endswith("Session notes below"))
        self.assertEqual(text.count(ml.BEGIN), 1)


class DayListWarningTest(CliCase):
    auto_list = False
    TODAY = "# Việc hôm nay · T2 02/03/2026 · S9"
    OLD = "# Việc hôm nay · CN 01/03/2026 · S8"
    STEPS = " Ghế Team: mở danh sách mới trước. Ghế Pro: nhờ phiên CC Team mở, chờ rồi mới gom."

    def setUp(self):
        super().setUp()
        self.cmds = build_workspace(self.root)

    def write_index(self, *numbers, today_row=None):
        path = self.root / dl.INDEX_REL
        path.parent.mkdir(parents=True, exist_ok=True)
        rows = "".join(f"| S{n} | 2026-03-01 | example | Agent | Example, after S99 |\n" for n in numbers)
        if today_row:
            rows += f"| S{today_row} | {MONDAY.isoformat()} | example | Agent | Example |\n"
        path.write_text("# Session logs\n\nS98 in the text is no row.\n\n| # | Date | Slug | Agent | Title |\n"
                        "|---|---|---|---|---|\n" + rows, encoding="utf-8")

    def assertWarns(self, lines, start):
        self.assertEqual(lines[0], start + self.STEPS)
        self.assertLessEqual(len(lines[0]), ml.LINE_WIDTH)
        self.assertEqual(sum("CẢNH BÁO" in ln for ln in lines), 1)
        self.assertTrue(lines[1].startswith("Gom sáng"), lines[1])
        self.assertLessEqual(len(lines), ml.MAX_LINES)
        self.assertTrue(lines[-1].startswith("Chi tiết:"), lines[-1])
        self.assertNotIn("CẢNH BÁO", self.out_file().read_text(encoding="utf-8"))

    def test_todays_list_is_silent(self):
        self.write_index(7, 8)
        self.write_list(self.TODAY)
        self.assertTrue(self.run_morning(cmds=self.cmds)[0].startswith("Gom sáng"))

    def test_old_list_on_both_seats(self):
        self.write_index(7, 8)
        self.write_list(self.OLD)
        for seat in ml.SEATS:
            with self.subTest(seat=seat):
                self.assertWarns(self.run_morning("--seat", seat, cmds=self.cmds),
                                 "CẢNH BÁO: danh sách ngày còn của S8 01/03/2026; hôm nay là S9.")

    def test_old_list_that_was_never_closed(self):
        self.write_index(6, 7)  # S8 has no index row yet
        self.write_list(self.OLD)
        self.assertIn("; hôm nay là S9.", self.run_morning(cmds=self.cmds)[0])

    def test_a_day_that_has_a_number_keeps_it(self):
        self.write_index(7, 8, today_row=9)
        self.assertWarns(self.run_morning(cmds=self.cmds), "CẢNH BÁO: chưa có danh sách ngày; hôm nay là S9.")
        self.write_list(self.OLD)
        self.assertIn("; hôm nay là S9.", self.run_morning(cmds=self.cmds)[0])

    def test_header_with_two_dates_uses_the_one_before_the_number(self):
        self.write_index(8)
        self.write_list("# Việc hôm nay · sau 01/03/2026 · T2 02/03/2026 · S9")
        self.assertTrue(self.run_morning(cmds=self.cmds)[0].startswith("Gom sáng"))
        self.write_list("# Việc hôm nay · trước 02/03/2026 · CN 01/03/2026 · S8")
        self.assertIn("còn của S8 01/03/2026; hôm nay là S9.", self.run_morning(cmds=self.cmds)[0])

    def test_missing_list(self):
        self.write_index(9, 10)
        self.assertWarns(self.run_morning(cmds=self.cmds), "CẢNH BÁO: chưa có danh sách ngày; hôm nay là S11.")

    def test_malformed_header(self):
        self.write_index(8)
        for header in ("", "# Việc hôm nay", "# Việc hôm nay · T2 99/99/2026", "# Việc hôm nay · T2 30/02/2026 · S8",
                       "Việc 02/03/2026 · S9"):
            with self.subTest(header=header):
                self.write_list(header)
                self.assertWarns(self.run_morning("--fresh", cmds=self.cmds),
                                 "CẢNH BÁO: không đọc được ngày của danh sách ngày; hôm nay là S9.")

    def test_no_index_or_no_row_gives_no_number(self):
        self.write_list(self.OLD)
        start = "CẢNH BÁO: danh sách ngày còn của S8 01/03/2026."
        self.assertWarns(self.run_morning(cmds=self.cmds), start)
        self.write_index()
        self.assertWarns(self.run_morning("--fresh", cmds=self.cmds), start)

    def test_reused_file_checks_the_list_again(self):
        self.write_index(8)
        self.write_list(self.OLD)
        later = NOW + dt.timedelta(hours=1)
        self.assertIn("CẢNH BÁO", self.run_morning(cmds=self.cmds)[0])
        lines = self.run_morning(cmds=self.cmds, now=later)
        self.assertIn("dùng lại", lines[-1])
        self.assertWarns(lines, "CẢNH BÁO: danh sách ngày còn của S8 01/03/2026; hôm nay là S9.")
        self.write_list(self.TODAY)  # the list is opened: the warning is not replayed
        lines = self.run_morning(cmds=self.cmds, now=later)
        self.assertIn("dùng lại", lines[-1])
        self.assertTrue(lines[0].startswith("Gom sáng"), lines[0])
        (self.root / ".tmp-session" / dl.LIST_NAME).unlink()  # a new warning is not missed
        lines = self.run_morning(cmds=self.cmds, now=later)
        self.assertIn("dùng lại", lines[-1])
        self.assertWarns(lines, "CẢNH BÁO: chưa có danh sách ngày; hôm nay là S9.")


class LibTest(unittest.TestCase):
    def test_post_days(self):
        self.assertEqual([ml.post_days(MONDAY + dt.timedelta(days=i)) for i in range(7)], [3, 3, 3, 4, 5, 6, 7])

    def test_skip_table_drives_plan(self):
        team_mon = ml.plan("team", MONDAY)
        self.assertEqual(sorted(n for n, s in team_mon.items() if s == "pro"), [2, 6, 10, 12])
        self.assertEqual(sorted(n for n, s in team_mon.items() if s == "part"), [8, 9, 13, 14])
        pro_mon = ml.plan("pro", MONDAY)
        self.assertEqual(sorted(n for n, s in pro_mon.items() if s == "team"), [1, 3, 4, 5, 7, 11])
        self.assertEqual(sorted(n for n, s in pro_mon.items() if s == "part"), [8, 9, 13, 14])
        pro_sat = ml.plan("pro", SATURDAY)
        self.assertEqual(sorted(n for n, s in pro_sat.items() if s == "weekend"), [2, 5, 6, 8, 9, 12])
        self.assertEqual(sorted(n for n, s in pro_sat.items() if s == "team"), [1, 3, 4, 7, 11])

    def test_every_section_has_one_owner_or_a_split(self):
        self.assertEqual(ml.skip_problems(), [])
        for n in ml.SECTIONS:
            states = {seat: ml.seat_state(seat, n) for seat in ml.SEATS}
            with self.subTest(section=n):
                self.assertIn(sorted(states.values()), (["part", "part"], ["pro", "run"], ["run", "team"]))

    def test_skip_problems_names_each_bad_section(self):
        bad = {"team": {"sections": (2, 99), "parts": {8: "API"}, "label": "phiên Pro"},
               "pro": {"sections": (1, 2), "parts": {8: ""}, "label": "CC Team"}}
        problems = "\n".join(ml.skip_problems(bad))
        self.assertIn("names section 99", problems)
        self.assertIn("section 2 (Mail tuyển dụng) is not printed on exactly one seat (team pro, pro team)", problems)
        self.assertIn("section 8 (Bài đăng) is split but a seat has no part label", problems)
        self.assertNotIn("section 1 ", problems)
        self.assertIn("section 3 (Board) is not printed on exactly one seat (team run, pro run)", problems)
        both = {"team": {"sections": (), "parts": {}}, "pro": {"sections": (), "parts": {}}}
        self.assertEqual(len(ml.skip_problems(both)), len(ml.SECTIONS))
        overlap = {"team": {"sections": (8,), "parts": {8: "x"}}, "pro": {"sections": (), "parts": {8: "y"}}}
        self.assertIn("SKIPS['team'] both skips and splits section 8", ml.skip_problems(overlap))

    def test_does_follows_the_part_owner(self):
        team, pro = ml.plan("team", MONDAY), ml.plan("pro", MONDAY)
        self.assertTrue(ml.does(team, "team", 8, "team"))
        self.assertFalse(ml.does(pro, "pro", 8, "team"))
        self.assertTrue(ml.does(pro, "pro", 9))
        self.assertFalse(ml.does(pro, "pro", 1))

    def test_sunday_is_weekend(self):
        self.assertEqual(ml.plan("pro", dt.date(2026, 3, 8))[5], "weekend")

    def test_cap_keeps_file_line_last(self):
        lines = ml.cap([f"line {i}" for i in range(30)], "Chi tiết: f.md")
        self.assertEqual(len(lines), ml.MAX_LINES)
        self.assertEqual(lines[-1], "Chi tiết: f.md (+16 dòng chỉ có trong file)")
        self.assertEqual(lines[0], "line 0")

    def test_warning_counts_in_the_cap(self):
        full = ml.cap([f"line {i}" for i in range(14)], "Chi tiết: f.md")
        self.assertEqual(ml.with_warning(None, full), full)
        lines = ml.with_warning("W", full)
        self.assertEqual(len(lines), ml.MAX_LINES)
        self.assertEqual((lines[0], lines[1], lines[-1]),
                         ("W", "line 0", "Chi tiết: f.md (+1 dòng chỉ có trong file)"))
        # A summary that was cut before gives one total: 16 lines did not fit, one more makes 17.
        cut = ml.cap([f"line {i}" for i in range(30)], "Chi tiết: f.md")
        self.assertEqual(ml.with_warning("W", cut)[-1], "Chi tiết: f.md (+17 dòng chỉ có trong file)")

    def test_cap_cuts_long_lines(self):
        lines = ml.cap(["x" * 500], "Chi tiết: f.md")
        self.assertEqual(len(lines[0]), ml.LINE_WIDTH)

    def test_workspace_root_from_worktree(self):
        self.assertEqual(ml.workspace_root(Path("/w/root/.tmp-session/wt/S1-lane")), Path("/w/root"))
        self.assertEqual(ml.workspace_root(Path("/w/root")), Path("/w/root"))

    def test_merge_block_prepends_to_hand_file(self):
        self.assertEqual(ml.merge_block("hand\n", "B\n"), "B\n\nhand\n")
        self.assertEqual(ml.merge_block(None, "B\n"), "B\n")

    def test_clean_env_drops_tokens(self):
        self.assertEqual(ml.clean_env({"GH_TOKEN": "x", "GITHUB_TOKEN": "y", "PATH": "/bin"}), {"PATH": "/bin"})

    def test_short_job_has_no_name(self):
        self.assertEqual(ml.short_job("2026-03-03 #9 Acme (AI) — Engineer · screen · level mid"), "#9 03/03 screen")


if __name__ == "__main__":
    unittest.main()
