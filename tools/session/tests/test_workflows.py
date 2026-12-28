"""Tests of the Workflow run count of tools/session/morning (synthetic files in a temp folder only)."""

import datetime as dt
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import _morninglib as ml  # noqa: E402
import _workflowlib as wl  # noqa: E402
from test_morning import CliCase, build_workspace  # noqa: E402

MONDAY = dt.date(2026, 3, 2)
WEDNESDAY = dt.date(2026, 3, 4)
SUNDAY = dt.date(2026, 3, 8)
SECRET = "synthetic prompt text"


def vn(day: dt.date, hour: int, minute: int = 0) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, hour, minute, tzinfo=ml.VN_TZ)


class WorkflowCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root, self.home = self.base / "acme", self.base / "home"
        self.projects = self.home / ".claude" / "projects"
        self.root.mkdir()
        self.capacity("agent:\n  workflows_per_week: 5\n")

    def capacity(self, text: str) -> None:
        path = self.root / "private" / "ops" / "plan" / "capacity.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def write(self, name: str, text: str, mtime: dt.datetime, folder: Path | None = None, session: str = "s1") -> Path:
        path = self.projects / wl.slug_of(folder or self.root) / session / "workflows" / f"wf_{name}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        os.utime(path, (mtime.timestamp(), mtime.timestamp()))
        return path

    def run_at(self, name: str, start: dt.datetime, status: str = "completed", **kw) -> Path:
        end = start + dt.timedelta(minutes=20)
        record = {"runId": name, "startTime": int(start.timestamp() * 1000), "timestamp": end.isoformat(),
                  "status": status, "script": SECRET, "result": SECRET}
        return self.write(name, json.dumps(record), end, **kw)

    def section(self, day: dt.date = WEDNESDAY) -> ml.Section:
        return ml.src_workflows(ml.Context(root=self.root, today=day, now=vn(day, 8), seat="team", home=self.home))

    def total(self, day: dt.date = WEDNESDAY) -> int:
        runs = wl.week_runs(self.root, day, self.home)
        self.assertEqual(runs.problems, [])
        return runs.total


class CountTest(WorkflowCase):
    def test_line_and_days(self):
        self.run_at("a", vn(MONDAY, 9))
        self.run_at("b", vn(MONDAY, 10), status="killed")
        self.run_at("c", vn(WEDNESDAY, 7))
        sec = self.section()
        self.assertEqual(sec.line, "Workflow: 3 lượt tuần này / trần 5 (gồm lượt anh yêu cầu và ultracode; wf_*.json)")
        self.assertIn("- T2 02/03: 2 (completed 1, killed 1)\n- T3 03/03: 0\n- T4 04/03: 1 (completed 1)", sec.detail)
        self.assertNotIn("T5", sec.detail)
        self.assertNotIn(SECRET, sec.line + sec.detail)

    def test_older_today_lists_every_counted_day(self):
        self.run_at("a", vn(SUNDAY, 9))
        sec = self.section(MONDAY)
        self.assertIn("Workflow: 1 lượt", sec.line)
        self.assertIn("- CN 08/03: 1 (completed 1)", sec.detail)

    def test_week_borders_are_local(self):
        # Sunday 23:30 and Monday 00:30 in Vietnam are both Sunday in UTC.
        self.run_at("late", vn(SUNDAY, 23, 30))
        self.run_at("early", vn(SUNDAY + dt.timedelta(days=1), 0, 30))
        this, after = (wl.week_runs(self.root, d, self.home) for d in (SUNDAY, SUNDAY + dt.timedelta(days=1)))
        self.assertEqual((this.total, sum(this.per_day[SUNDAY].values())), (1, 1))
        self.assertEqual((after.total, sum(after.per_day[SUNDAY + dt.timedelta(days=1)].values())), (1, 1))

    def test_first_and_last_minute(self):
        self.run_at("first", vn(MONDAY, 0))
        self.run_at("last", vn(SUNDAY, 23, 59))
        self.run_at("before", vn(MONDAY, 0) - dt.timedelta(minutes=1))
        self.run_at("after", vn(SUNDAY + dt.timedelta(days=1), 0))
        self.assertEqual(self.total(), 2)

    def test_week_across_new_year(self):
        self.run_at("dec", vn(dt.date(2026, 12, 28), 9))
        self.run_at("jan", vn(dt.date(2027, 1, 3), 9))
        self.assertEqual(self.total(dt.date(2027, 1, 1)), 2)

    def test_time_fallbacks(self):
        self.write("stamp", json.dumps({"timestamp": "2026-03-01T17:30:00Z"}), vn(SUNDAY, 9))  # Monday 00:30 local
        self.write("mtime", json.dumps({"startTime": "soon", "timestamp": 5}), vn(WEDNESDAY, 9))
        self.write("huge", json.dumps({"startTime": 1e30}), vn(WEDNESDAY, 9))
        runs = wl.week_runs(self.root, WEDNESDAY, self.home)
        self.assertEqual((runs.per_day[MONDAY]["?"], runs.per_day[WEDNESDAY]["?"]), (1, 2))

    def test_same_run_in_two_sessions_counts_once(self):
        self.run_at("a", vn(MONDAY, 9))
        self.run_at("a", vn(MONDAY, 9), session="s2")
        self.assertEqual(self.total(), 1)

    def test_no_run_is_a_real_zero(self):
        (self.projects / wl.slug_of(self.root) / "s1").mkdir(parents=True)
        self.assertTrue(self.section().line.startswith("Workflow: 0 lượt tuần này / trần 5"))


class WorkspaceTest(WorkflowCase):
    def transcript(self, folder: Path, cwd: Path) -> None:
        path = self.projects / wl.slug_of(folder) / "s1.jsonl"
        path.write_text('{"type":"mode"}\nnot json "cwd"\n' + json.dumps({"cwd": str(cwd)}) + "\n", encoding="utf-8")

    def test_worktrees_and_subfolders_count(self):
        self.run_at("root", vn(MONDAY, 9))
        self.run_at("lane", vn(MONDAY, 9), folder=self.root / ".tmp-session" / "wt" / "S1-x")
        sub = self.root / "projects" / "widgets"
        self.run_at("sub", vn(MONDAY, 9), folder=sub)
        self.transcript(sub, sub)
        self.assertEqual(self.total(), 3)

    def test_other_workspaces_do_not_count(self):
        self.run_at("root", vn(MONDAY, 9))
        self.run_at("other", vn(MONDAY, 9), folder=self.base / "example-co")
        sibling = self.base / "acme-client"
        self.run_at("sibling", vn(MONDAY, 9), folder=sibling)
        self.write("broken", "{", vn(MONDAY, 9), folder=sibling)
        self.transcript(sibling, sibling)
        self.assertEqual(self.total(), 1)

    def test_unknown_owner_is_na(self):
        self.run_at("x", vn(MONDAY, 9), folder=self.base / "acme-client")
        self.assertIn("n/a (1 lượt không rõ workspace)", self.section().line)


class NaTest(WorkflowCase):
    def test_missing_folders(self):
        self.assertTrue(self.section().line.startswith("Workflow: n/a (không thấy ~/.claude/projects) / trần 5"))
        self.projects.mkdir(parents=True)
        sec = self.section()
        self.assertTrue(sec.line.startswith("Workflow: n/a (không thấy thư mục phiên của workspace) / trần 5"))
        self.assertIn("- T2 02/03: n/a", sec.detail)

    def test_broken_file(self):
        self.run_at("ok", vn(MONDAY, 9))
        self.write("broken", '{"startTime": 17', vn(MONDAY, 9))
        self.write("list", "[]", vn(MONDAY, 9))
        line = self.section().line
        self.assertIn("n/a (2 tệp/thư mục đọc lỗi JSONDecodeError, ValueError; đọc được 1 lượt)", line)
        self.assertNotIn("lượt tuần này", line)

    def test_broken_file_of_an_older_week_is_ignored(self):
        self.run_at("ok", vn(MONDAY, 9))
        self.write("broken", "{", vn(MONDAY, 0) - dt.timedelta(days=1))
        self.assertEqual(self.total(), 1)

    @unittest.skipIf(os.geteuid() == 0, "root reads everything")
    def test_unreadable_folder(self):
        folder = self.run_at("a", vn(MONDAY, 9)).parent
        folder.chmod(0)
        self.addCleanup(folder.chmod, 0o755)
        self.assertIn("n/a (1 tệp/thư mục đọc lỗi PermissionError)", self.section().line)

    def test_missing_capacity(self):
        self.run_at("a", vn(MONDAY, 9))
        for text, why in (("agent:\n  hours: 80\n", "capacity.yaml thiếu workflows_per_week"),
                          ("agent:\n  workflows_per_week: many\n", "capacity.yaml thiếu workflows_per_week"),
                          ("[1", "capacity.yaml đọc lỗi ParserError"), ("", "capacity.yaml thiếu workflows_per_week")):
            with self.subTest(text=text):
                self.capacity(text)
                self.assertIn(f"Workflow: 1 lượt tuần này / trần n/a ({why})", self.section().line)
        (self.root / "private" / "ops" / "plan" / "capacity.yaml").unlink()
        self.assertIn("trần n/a (không thấy capacity.yaml)", self.section().line)


class JoinTest(unittest.TestCase):
    EXTRA = ml.Section("workflows", 1, "Workflow: 1")

    def test_joins_the_plan_line_else_the_shortest(self):
        short = ml.Section("video", 11, "Video: 0")
        plan = ml.Section("sessions", 1, "Lịch: x, 2 việc")
        self.assertEqual(ml.section_lines([plan, self.EXTRA, short]),
                         ["1. Lịch: x, 2 việc · Workflow: 1", "11. Video: 0"])
        long = ml.Section("sessions", 1, "y" * ml.LINE_WIDTH)
        self.assertEqual(ml.section_lines([long, self.EXTRA, short])[1], "11. Video: 0 · Workflow: 1")
        self.assertEqual(ml.section_lines([long, self.EXTRA])[1], "Workflow: 1")


class CliTest(CliCase):
    def test_full_team_weekday_stays_within_the_limit(self):
        cmds = build_workspace(self.root, seat="team")
        (self.root / "private" / "ops" / "plan" / "capacity.yaml").write_text("agent: {workflows_per_week: 5}\n",
                                                                             encoding="utf-8")
        runs = self.root / "home" / ".claude" / "projects" / wl.slug_of(self.root.resolve()) / "s1" / "workflows"
        runs.mkdir(parents=True)
        start = int(vn(MONDAY, 7).timestamp() * 1000)
        (runs / "wf_a.json").write_text(json.dumps({"startTime": start, "status": "completed"}), encoding="utf-8")
        lines = self.run_morning(cmds=cmds)
        self.assertLessEqual(len(lines), ml.MAX_LINES)
        self.assertNotIn("chỉ có trong file", lines[-1])
        found = [ln for ln in lines if "Workflow: 1 lượt tuần này / trần 5" in ln]
        self.assertEqual(len(found), 1, lines)
        self.assertTrue(found[0].startswith("1. Lịch: "))
        self.assertIn("- T2 02/03: 1 (completed 1)", self.out_file().read_text(encoding="utf-8"))

    def test_pro_seat_leaves_it_to_the_team(self):
        lines = self.run_morning("--seat", "pro", cmds=build_workspace(self.root, seat="pro"))
        self.assertFalse([ln for ln in lines if "Workflow:" in ln])


if __name__ == "__main__":
    unittest.main()
