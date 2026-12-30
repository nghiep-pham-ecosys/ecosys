"""Tests of tools/session/slots on a fake workspace (synthetic data only: Example Co, Acme)."""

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
import _morninglib as ml  # noqa: E402
import _slotslib as sl  # noqa: E402

SLOTS = HERE.parent / "slots"
WEDNESDAY = dt.date(2026, 3, 4)   # ISO week 2026-W10
SATURDAY = dt.date(2026, 3, 7)
NOON = dt.datetime(2026, 3, 4, 12, 0, tzinfo=ml.VN_TZ)

REPOST = """\
# Repost schedule (synthetic)

| Ngày | Thứ | Giờ | Kênh | Bài | File |
|---|---|---|---|---|---|
| 03/03 | T3 | 17:15 | LinkedIn + Facebook | r01 Acme widgets | `r01.md` |
| 04/03 | T4 | 18:15 | LinkedIn + Facebook | r02 Example Co gears | `r02.md` |
| 07/03 | T7 | 18:15 | X | r03 Acme late X | `r03.md` |
"""

CLASS = """\
# Class schedule (synthetic)

Notes above the table.

| Ngày | Thứ | Giờ | Kênh | Bài | File | Approved |
|---|---|---|---|---|---|---|
| 04/03 | T4 | 08:15 | Example space | p01 | `/x/p01/post.md` | 2026-03-01 |
| 04/03 | T4 | 15:15 | Example space | p02 | `/x/p02/post.md` | CHƯA DUYỆT |
| 05/03 | T5 | 08:15 | Example space | p03 | `/x/p03/post.md` | 2026-03-01 |
"""

SESSIONS = """\
sessions:
- {week: 2026-W10, day: Wed 2026-03-04, window: "17:00-19:30 (fill 2 h)", actor: claude-code, items: [a, b]}
- {week: 2026-W10, day: Wed 2026-03-04, window: "15:30-17:00", actor: nghiep, items: [c]}
- {week: 2026-W10, day: Wed 2026-03-04, window: "20:00-21:00", actor: claude-code, status: no session, items: [d]}
"""

POST = """\
---
date: {date}
title: "Acme gear sizing"
channels: [linkedin, facebook, x_manual, youtube]
short_publish_at: {short}
status: approved
---
Body.
"""

XSCHED = """\
# X posts to schedule by hand: 2026-W10

## Mon 02 Mar, 08:30

text

## Wed 04 Mar, 08:30

text
"""

WORKFLOW = """\
on:
  schedule:
    - cron: "7 8 * * *"
    - cron: "37 12 * * 1-5"
  workflow_dispatch: {}
"""


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text), encoding="utf-8")
    return path


def staged(publish: list[tuple[str, str]]) -> str:
    items = [{"key": f"k{i}", "kind": kind, "path": f"/w/job/job-{i}.en.mp4", "publish_at": when}
             for i, (kind, when) in enumerate(publish)]
    return json.dumps({"version": 1, "status": "staged", "manifest": {"job": "job", "items": items}})


def make_workspace(base: Path, *, config: bool = True) -> tuple[Path, Path]:
    root, work = base / "ws", base / "work"
    write(root / sl.REPOST_SCHEDULE, REPOST)
    class_file = write(base / "class" / "schedule.md", CLASS)
    if config:
        write(root / sl.SLOTS_CONFIG, f"schedules:\n  - {class_file}\n")
    write(root / sl.SESSIONS_FILE, SESSIONS)
    lab = root / sl.LAB
    write(lab / "publish" / "config.yaml", 'timezone_offset: "+07:00"\npost_time: "08:30"\n')
    write(lab / "content" / "2026-W10" / "2026-03-04-acme" / "post.md",
          POST.format(date="2026-03-04", short="2026-03-05T19:00:00+07:00"))
    write(lab / "content" / "2026-W09" / "2026-02-27-gears" / "post.md",
          POST.format(date="2026-02-27", short="2026-03-04T19:00:00+07:00"))
    write(lab / "content" / "2026-W10" / "x-schedule.md", XSCHED)
    write(lab / sl.UPLOAD_WORKFLOW, WORKFLOW)
    write(work / "job-a" / "job-a.en.staged.json",
          staged([("video", "2026-03-04T18:00:00+07:00"), ("short", "2026-03-04T18:00:00+07:00"),
                  ("short", "2026-03-06T18:00:00+07:00")]))
    write(work / "job-b" / "upload.json", json.dumps({"files": [
        {"path": "/w/b/job-b.en.mp4", "platform": "youtube", "publish_at": "2026-03-04T13:30:00.000Z"},
        {"path": "/w/b/job-b.en.srt", "platform": "other", "publish_at": "2026-03-04T13:30:00.000Z"}]}))
    return root, work


def run_cli(*args: str, root: Path, work: Path, now: str = "2026-03-04T12:30:00+07:00",
            entrypoint: str = "cli") -> str:
    res = subprocess.run([sys.executable, str(SLOTS), "--root", str(root), "--work-dir", str(work), "--now", now,
                          *args], capture_output=True, text=True, timeout=60,
                         env={**os.environ, ml.ENTRYPOINT_VAR: entrypoint})
    if res.returncode != 0:
        raise AssertionError(res.stderr)
    return res.stdout


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.root, self.work = make_workspace(self.base)

    def tearDown(self):
        self.tmp.cleanup()

    def collect(self, day=WEDNESDAY, now=NOON, **kw):
        ctx = sl.Context(root=self.root, day=day, now=now, work_dir=self.work, **kw)
        return sl.collect(ctx)

    def table(self, slots):
        return [(f"{s.when:%H:%M}", s.owner, s.what.split(" ")[0], s.source) for s in slots]


class Weekday(Base):
    def test_every_source_gives_its_slots_with_one_owner_each(self):
        slots, na, dropped = self.collect()
        got = {(f"{s.when:%H:%M}", s.owner, s.what) for s in slots}
        expect = {
            ("08:15", "pro", "đăng p01 (Example space) từ gói"),
            ("08:15", "team", "gói đăng hôm nay phải sẵn trước giờ này (3 bài)"),
            ("08:30", "pro", "X: xem danh sách hẹn giờ và hồ sơ, chỉ đăng khi chưa có; rồi trả lời bằng link blog khi link trả 200"),
            ("08:30", "pro", "chia sẻ bài Facebook Page 2026-03-04-acme lên trang cá nhân"),
            ("08:45", "team", "kiểm kênh API của bài hôm nay (post_status); thiếu thì dispatch publish.yml"),
            ("12:30", "team", "lô duyệt 12:30: hỏi Nghiep một lần (AskUserQuestion)"),
            ("12:30", "pro", "lô duyệt 12:30: nháp của phiên Pro đã nằm trong file lô"),
            ("15:07", "team", "youtube-upload chạy (cron 08:07 UTC): kiểm hàng đợi, trễ thì dispatch"),
            ("15:15", "pro", "đăng p02 (Example space) từ gói (CHƯA DUYỆT: giữ lại)"),
            ("17:00", "team", "cửa sổ phiên CC 17:00-19:30: 2 việc"),
            ("18:00", "team", "kiểm 2 video lên sóng (publish_at)"),
            ("18:15", "pro", "đăng r02 Example Co gears (LinkedIn + Facebook) từ gói"),
            ("19:00", "team", "kiểm Short của bài 2026-02-27-gears lên sóng"),
            ("19:37", "team", "youtube-upload chạy (cron 12:37 UTC): kiểm hàng đợi, trễ thì dispatch"),
            ("20:30", "team", "kiểm 1 video lên sóng (publish_at)"),
            ("21:00", "team", "lô duyệt 21:00: hỏi Nghiep một lần (AskUserQuestion)"),
            ("21:00", "pro", "lô duyệt 21:00: nháp của phiên Pro đã nằm trong file lô"),
        }
        self.assertEqual(got, expect)
        self.assertEqual(na, [])
        self.assertEqual(dropped, 0)
        self.assertEqual(slots, sorted(slots))

    def test_owners_follow_the_skip_table(self):
        slots, _, _ = self.collect()
        for s in slots:
            if s.what.startswith(("đăng ", "X:", "chia sẻ")):
                self.assertEqual(s.owner, "pro", s)
            if s.what.startswith(("kiểm", "youtube-upload", "gói", "cửa sổ")):
                self.assertEqual(s.owner, "team", s)

    def test_no_post_today_means_no_api_check(self):
        slots, _, _ = self.collect(day=dt.date(2026, 3, 3),
                                   now=dt.datetime(2026, 3, 3, 7, 0, tzinfo=ml.VN_TZ))
        self.assertFalse([s for s in slots if s.what.startswith("kiểm kênh API")])
        self.assertIn(("17:15", "pro", "đăng", "schedule.md"), self.table(slots))


class Weekend(Base):
    def test_step_8_is_skipped_and_counted(self):
        write(self.root / sl.LAB / "content" / "2026-W10" / "2026-03-07-acme" / "post.md",
              POST.format(date="2026-03-07", short="2026-03-09T19:00:00+07:00"))
        slots, _, dropped = self.collect(day=SATURDAY, now=dt.datetime(2026, 3, 7, 7, 0, tzinfo=ml.VN_TZ))
        whats = [s.what for s in slots]
        self.assertFalse([w for w in whats if w.startswith(("X:", "chia sẻ", "kiểm kênh API"))])
        self.assertEqual(dropped, 2)  # the Facebook share and the 08:45 check
        self.assertIn("đăng r03 Acme late X (X) từ gói", whats)  # a repost is step 13, which runs on weekends
        self.assertIn("youtube-upload chạy (cron 08:07 UTC): kiểm hàng đợi, trễ thì dispatch", whats)
        self.assertNotIn("youtube-upload chạy (cron 12:37 UTC): kiểm hàng đợi, trễ thì dispatch", whats)
        lines = sl.render(sl.Context(root=self.root, day=SATURDAY, now=NOON), slots, [], dropped, "all")
        self.assertTrue(any(line.startswith("bỏ 2 mốc") for line in lines))


class Optional(Base):
    def test_missing_sources_give_na_lines_not_a_crash(self):
        empty = self.base / "empty"
        empty.mkdir()
        ctx = sl.Context(root=empty, day=WEDNESDAY, now=NOON, work_dir=self.base / "nowhere")
        slots, na, _ = sl.collect(ctx)
        self.assertEqual({s.source for s in slots}, {"daily-start §1 Approval windows"})
        joined = "\n".join(na)
        for name in ("slots.yaml", "schedule.md", "sessions.yaml", "lab-to-prod", "work dir"):
            self.assertIn(name, joined)
        self.assertTrue(all(line.startswith("n/a ") for line in na))

    def test_broken_files_give_na_lines(self):
        write(self.root / sl.SLOTS_CONFIG, "schedules: [unclosed\n")
        write(self.root / sl.SESSIONS_FILE, "sessions: [unclosed\n")
        write(self.work / "job-c" / "upload.json", "{not json")
        write(self.root / sl.LAB / "publish" / "config.yaml", "post_time: [\n")
        slots, na, _ = self.collect()
        joined = "\n".join(na)
        self.assertIn("n/a slots.yaml: đọc lỗi", joined)
        self.assertIn("n/a sessions.yaml: đọc lỗi", joined)
        self.assertIn("n/a 1 file manifest: đọc lỗi", joined)
        self.assertIn("n/a config.yaml: đọc lỗi", joined)
        self.assertTrue(any(s.what.startswith("chia sẻ") and f"{s.when:%H:%M}" == "08:30" for s in slots))

    def test_extra_schedule_and_no_config(self):
        (self.root / sl.SLOTS_CONFIG).unlink()
        extra = write(self.base / "extra.md", CLASS)
        _, na, _ = self.collect()
        self.assertTrue(any(line.startswith("n/a slots.yaml: không có") for line in na))
        slots, _, _ = self.collect(schedules=(extra,))
        self.assertIn(("08:15", "pro", "đăng", "extra.md"), self.table(slots))


POST_LOG = """\
# Post log (synthetic)

| Space | URL |
|---|---|
| Example | https://example.com/space |

| Date | Space | Post | Link | Replies |
|---|---|---|---|---|
| 2026-03-03 15:15 | Example | p02 Acme gears, an older day | https://example.com/p02-old | 0 |
| 2026-03-04 08:1x | Example | p01 Acme widgets (+ image) | https://example.com/p01 | 0 |
| 2026-03-04 11:58 | LinkedIn | r02 Example Co gears | https://example.com/r02 | 0 |
"""


class Logged(Base):
    P02 = "| 2026-03-04 12:05 | Example | p02 Acme gears | https://example.com/p02 | 0 |\n"
    R02 = "| 2026-03-04 12:06 | Facebook | r02 Example Co gears | https://example.com/r02-fb | 0 |\n"

    def log(self, extra: str = "", *, declare: str = "post_log: log/posts.md\n") -> Path:
        config = self.root / sl.SLOTS_CONFIG
        config.write_text(config.read_text(encoding="utf-8") + declare, encoding="utf-8")
        return write(self.root / "log" / "posts.md", POST_LOG + extra)

    def done(self):
        slots, na, _ = self.collect()
        return {s.what.split(" ")[1] for s in slots if s.done and s.owner == "pro"}, na

    def cli(self, *args, now="2026-03-04T12:30:00+07:00"):
        return run_cli(*args, root=self.root, work=self.work, now=now).splitlines()

    def test_only_a_row_of_that_date_marks_a_post(self):
        self.log()
        self.assertEqual(self.done(), ({"p01"}, []))  # p02: other date; r02: Facebook is not logged yet

    def test_each_channel_needs_its_own_row(self):
        self.log(self.R02)
        self.assertEqual(self.done()[0], {"p01", "r02"})

    def test_a_row_without_a_link_is_not_a_post(self):
        self.log("| 2026-03-04 12:05 | Example | p02 HTTP 403, stopped | – | 0 |\n")
        self.assertEqual(self.done()[0], {"p01"})

    def test_done_posts_give_no_cron_and_no_due_line(self):
        self.assertTrue(self.cli("--seat", "pro", "--cron")[1].startswith("15 15,18 4 3 *"))
        self.log(self.P02)
        out = self.cli("--seat", "pro", "--cron")
        self.assertTrue(out[1].startswith("15 18 4 3 *  [mốc 18:15 · pro] đăng r02"), out)
        self.assertNotIn("p02", "\n".join(out))
        self.assertEqual(self.cli("--seat", "pro", "--due", now="2026-03-04T15:15:00+07:00"), ["không có mốc"])

    def test_list_marks_done_and_counts_only_the_rest(self):
        before = self.cli("--seat", "pro")
        self.log(self.P02)
        after = self.cli("--seat", "pro")
        self.assertTrue(before[0].endswith("còn 3") and after[0].endswith("còn 2"), (before[0], after[0]))
        self.assertEqual([line[:5] for line in after if line.endswith(sl.DONE)], ["08:15", "15:15"])

    def test_pack_slot_is_done_when_every_post_is(self):
        def pack():
            return [s.done for s in self.collect()[0] if s.what.startswith("gói đăng")]
        log = self.log(self.P02)
        self.assertEqual(pack(), [False])
        log.write_text(POST_LOG + self.P02 + self.R02, encoding="utf-8")
        self.assertEqual(pack(), [True])

    def test_no_key_keeps_every_slot(self):
        self.log(self.P02, declare="")
        self.assertEqual(self.done(), (set(), []))

    def test_missing_or_bad_log_warns_and_keeps_the_slots(self):
        plain = self.collect()[0]
        path = self.log()
        path.unlink()
        slots, na, _ = self.collect()
        self.assertEqual(slots, plain)
        self.assertEqual(na, ["n/a posts.md: không thấy file, chưa biết bài nào đã đăng"])
        path.write_bytes(b"\xff\xfe\xff")
        slots, na, _ = self.collect()
        self.assertEqual(slots, plain)
        self.assertEqual(na, ["n/a posts.md: đọc lỗi UnicodeDecodeError, chưa biết bài nào đã đăng"])

    def test_log_key_that_is_not_a_path_warns(self):
        self.log(declare="post_log: [a, b]\n")
        self.assertEqual(self.done(), (set(), ["n/a slots.yaml: post_log phải là một đường dẫn"]))


class Units(unittest.TestCase):
    def test_post_id(self):
        for cell, want in {"p01": "p01", "`p01`": "p01", "P01 Acme": "p01", "w3-quiz Acme": "w3-quiz",
                           "W3 Board 01: Acme": "w3-b01", "W3 Video 02: Acme": "w3-v02", "p011 Acme": "p011",
                           "Acme gears": "", "": ""}.items():
            with self.subTest(cell=cell):
                self.assertEqual(sl.post_id(cell), want)

    def test_parse_table_and_dates(self):
        rows = sl.parse_table(CLASS + "\nAfter.\n| a | b |\n| 1 | 2 |\n")
        self.assertEqual([r["post"] for r in rows], ["p01", "p02", "p03"])
        self.assertEqual(rows[1]["approved"], "CHƯA DUYỆT")
        self.assertEqual(sl.cell_date("04/03", 2026), WEDNESDAY)
        self.assertEqual(sl.cell_date("4/3/2026", 2000), WEDNESDAY)
        self.assertEqual(sl.cell_date("2026-03-04", 2000), WEDNESDAY)
        self.assertIsNone(sl.cell_date("31/02", 2026))
        self.assertIsNone(sl.cell_date("Ngày", 2026))

    def test_cron_times_cross_the_utc_day(self):
        monday = dt.date(2026, 3, 2)
        # 17:30 UTC Sunday (weekday 0) = 00:30 Monday in VN time
        self.assertEqual([f"{t:%H:%M}" for t in sl.cron_times("30 17 * * 0-5", monday)], ["00:30"])
        # 17:30 UTC Saturday (weekday 6) is not in 0-5, so Sunday VN has no 00:30
        self.assertEqual(sl.cron_times("30 17 * * 0-5", dt.date(2026, 3, 8)), [])
        self.assertEqual([f"{t:%H:%M}" for t in sl.cron_times("0 1,2 * * *", monday)], ["08:00", "09:00"])
        self.assertEqual(len(sl.cron_times("*/30 3 * * *", monday)), 2)
        self.assertEqual(sl.cron_times("bad", monday), [])

    def test_x_heading(self):
        self.assertEqual(sl.x_slots(XSCHED, WEDNESDAY), [(8, 30)])
        self.assertEqual(sl.x_slots(XSCHED, dt.date(2026, 4, 4)), [])

    def test_week_folder(self):
        self.assertEqual(sl.week_folder(WEDNESDAY), "2026-W10")
        self.assertEqual(sl.week_folder(dt.date(2027, 1, 1)), "2026-W53")


class Cli(Base):
    def claude_stub(self, kind: str) -> tuple[Path, Path]:
        """A claude command that logs its arguments and answers with one subscriptionType."""
        log = self.base / "claude.log"
        stub = write(self.base / "bin" / "claude", f"#!/bin/sh\necho \"$*\" >> '{log}'\n"
                                                   f"echo '{{\"subscriptionType\": \"{kind}\"}}'\n")
        os.chmod(stub, 0o755)
        return stub, log

    def test_lines_are_sorted_and_past_slots_marked(self):
        out = run_cli("--seat", "team", root=self.root, work=self.work).splitlines()
        self.assertTrue(out[0].startswith("Mốc giờ T4 04/03/2026 · ghế team (--seat) · lúc 12:30 · "))
        body = [line for line in out[1:] if line[:2].isdigit()]
        self.assertEqual(body, sorted(body))
        self.assertTrue(all(" team " in line for line in body))
        self.assertTrue(body[0].startswith("08:15  team  gói đăng") and body[0].endswith(sl.PAST))
        noon = [line for line in body if line.startswith("12:30")]
        self.assertTrue(noon and noon[0].endswith(sl.PAST))  # a slot at the current minute is past
        self.assertTrue(all(not line.endswith(sl.PAST) for line in body if line[:5] > "12:30"))

    def test_cron_lines_only_for_slots_ahead(self):
        out = run_cli("--seat", "pro", "--cron", root=self.root, work=self.work).splitlines()
        self.assertTrue(out[0].startswith("#"))
        jobs = [line for line in out if not line.startswith("#")]
        self.assertEqual(jobs[0], "15 15,18 4 3 *  [mốc phút 15 · pro] chạy `just slots --due --seat pro --date "
                                  "2026-03-04` rồi làm mốc :15 nó in ra; \"không có mốc\" thì dừng")
        self.assertEqual(jobs[1], "0 21 4 3 *  [mốc 21:00 · pro] lô duyệt 21:00: nháp của phiên Pro đã nằm trong "
                                  "file lô (daily-start §1 Approval windows)")
        self.assertEqual([line.split()[:4] for line in jobs],
                         [["15", "15,18", "4", "3"], ["0", "21", "4", "3"]])

    def test_cron_header_names_the_recurring_lines(self):
        head = run_cli("--seat", "pro", "--cron", root=self.root, work=self.work).splitlines()[0]
        self.assertIn("nhiều giờ (có dấu phẩy) = một nhắc lặp (recurring)", head)
        self.assertIn("tự dừng sau hôm nay", head)

    def test_cron_merges_per_owner_and_same_time_slots(self):
        out = run_cli("--seat", "all", "--cron", root=self.root, work=self.work,
                      now="2026-03-04T07:00:00+07:00").splitlines()
        jobs = [line for line in out if not line.startswith("#")]
        self.assertTrue([j for j in jobs if j.startswith("15 8,15,18 4 3 *  [mốc phút 15 · pro]")], jobs)
        self.assertTrue([j for j in jobs if j.startswith("15 8 4 3 *  [mốc 08:15 · team] gói đăng")], jobs)
        # 08:30 holds two slots (X, the Facebook share) and appears once
        same = [j for j in jobs if j.startswith("30 8,12 4 3 *  [mốc phút 30 · pro]")]
        self.assertEqual(len(same), 1, jobs)
        self.assertIn("just slots --due --seat pro --date 2026-03-04", same[0])

    def due(self, now, *args):
        return run_cli("--seat", "pro", "--due", *args, root=self.root, work=self.work, now=now).splitlines()

    def test_due_prints_only_the_slots_around_now(self):
        expect = ["15:15  pro   đăng p02 (Example space) từ gói (CHƯA DUYỆT: giữ lại)  (schedule.md)"]
        for hhmm in ("15:05", "15:15", "15:35"):
            with self.subTest(hhmm=hhmm):
                self.assertEqual(self.due(f"2026-03-04T{hhmm}:00+07:00"), expect)
        for hhmm in ("15:04", "15:36"):
            with self.subTest(hhmm=hhmm):
                self.assertEqual(self.due(f"2026-03-04T{hhmm}:00+07:00"), ["không có mốc"])
        self.assertEqual(len(self.due("2026-03-04T08:30:00+07:00")), 3)  # 08:15 and both 08:30 slots

    def test_due_of_a_reminder_that_fires_on_a_later_day(self):
        self.assertEqual(self.due("2026-03-11T15:15:00+07:00", "--date", "2026-03-04"), ["không có mốc"])

    def test_due_counts_unreadable_sources(self):
        write(self.root / sl.SESSIONS_FILE, "sessions: [unclosed\n")
        self.assertEqual(self.due("2026-03-04T10:00:00+07:00"), ["không có mốc (1 nguồn n/a: xem `just slots`)"])

    def test_seat_from_claude_auth_status(self):
        stub, log = self.claude_stub("team")
        out = run_cli("--claude", str(stub), root=self.root, work=self.work)
        self.assertIn("ghế team (claude auth status) ·", out.splitlines()[0])
        self.assertNotIn("  pro  ", out)
        self.assertEqual(log.read_text(encoding="utf-8"), "auth status\n")

    def test_desktop_entrypoint_is_pro_without_auth_status(self):
        stub, log = self.claude_stub("team")  # the CLI login is the Team seat
        out = run_cli("--claude", str(stub), root=self.root, work=self.work, entrypoint="claude-desktop")
        self.assertIn("ghế pro (CLAUDE_CODE_ENTRYPOINT=claude-desktop) ·", out.splitlines()[0])
        self.assertNotIn("  team  ", out)
        self.assertFalse(log.exists())

    def test_seat_flag_wins_over_the_desktop_entrypoint(self):
        stub, log = self.claude_stub("pro")
        out = run_cli("--seat", "team", "--claude", str(stub), root=self.root, work=self.work,
                      entrypoint="claude-desktop")
        self.assertIn("ghế team (--seat) ·", out.splitlines()[0])
        self.assertFalse(log.exists())

    def test_bad_date_exits_2(self):
        res = subprocess.run([sys.executable, str(SLOTS), "--date", "04/03"], capture_output=True, text=True,
                             timeout=60)
        self.assertEqual(res.returncode, 2)


if __name__ == "__main__":
    unittest.main()
