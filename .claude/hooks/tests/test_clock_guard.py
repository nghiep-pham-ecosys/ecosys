"""clock-guard: done-line times in the day's list come from the clock."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _harness import run_clean  # noqa: E402

HOOK = "clock-guard.py"
WS = "/home/example/projects/example-ws"
LIST = WS + "/.tmp-session/VIEC-HOM-NAY.md"
REVIEW = WS + "/private/ops/reviews/2026-W51.md"


def run(tool, tool_input, now="17:39"):
    payload = {"session_id": "t", "hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input,
               "cwd": WS}
    return run_clean(HOOK, payload, {"CLOCK_GUARD_NOW": now, "CLAUDE_PROJECT_DIR": WS})


class ClockGuardTest(unittest.TestCase):
    def assertBlocked(self, result, contains="later than the clock"):
        code, err, _ = result
        self.assertEqual(code, 2, f"expected a block; stderr={err!r}")
        self.assertIn("clock-guard:", err)
        self.assertIn(contains, err)

    def assertAllowed(self, result):
        code, err, _ = result
        self.assertEqual(code, 0, f"expected pass; stderr={err!r}")

    def test_future_done_line_blocks(self):
        # Lesson "Read the clock before writing a time": 10:5x written for work done at 10:2x.
        self.assertBlocked(run("Edit", {"file_path": LIST, "old_string": "- 🔄 lane a",
                                        "new_string": "- ✅ 18:05 lane a"}), "date '+%H:%M'")
        self.assertBlocked(run("Write", {"file_path": LIST, "content": "# list\n- ✅ 08:05 a\n- ✅ 17:45 b\n"}))
        self.assertBlocked(run("MultiEdit", {"file_path": LIST, "edits": [
            {"old_string": "x", "new_string": "- [x] 17:50 y"}]}))
        self.assertBlocked(run("Write", {"file_path": WS + "/.tmp-session/checklist-s3.md",
                                         "content": "- ✅ 19:00 z"}))

    def test_bash_writes_block(self):
        for cmd in ("echo '- ✅ 18:10 merged #5' >> .tmp-session/VIEC-HOM-NAY.md",
                    "cat >> .tmp-session/VIEC-HOM-NAY.md <<'EOF'\n- ✅ 18:00 done\nEOF",
                    "python3 - <<'EOF'\np='.tmp-session/VIEC-HOM-NAY.md'\nopen(p,'a').write('- ✅ 20:00 x')\nEOF"):
            with self.subTest(cmd=cmd):
                self.assertBlocked(run("Bash", {"command": cmd}))

    def test_past_times_placeholders_and_clock_pass(self):
        for text in ("- ✅ 17:39 now", "- ✅ 17:41 within the slack", "- ✅ 08:05 morning", "- ✅ 17:4x placeholder",
                     "- ✅ hh:xx placeholder", "- ⏳ 19:00 planned, not done", "- 🔄 18:30 next step"):
            with self.subTest(text=text):
                self.assertAllowed(run("Write", {"file_path": LIST, "content": text}))
        self.assertAllowed(run("Bash", {"command": "echo \"- ✅ $(date +%H:%M) x\" >> .tmp-session/VIEC-HOM-NAY.md"}))

    def test_future_placeholder_blocks(self):
        # S39: labels an hour ahead of the clock passed because they were placeholders.
        for text in ("- ✅ 18:2x lane a", "- [x] 18:0X lane b", "- ✅ 17:5x lane c", "- ✅ 18:2x–18:3x lane d"):
            with self.subTest(text=text):
                self.assertBlocked(run("Write", {"file_path": LIST, "content": text}), "such as 17:3x")
        self.assertBlocked(run("Write", {"file_path": LIST, "content": "- ✅ 00:3x x"}, now="23:50"))
        self.assertBlocked(run("Bash", {"command": "echo '- ✅ 18:2x a' >> .tmp-session/VIEC-HOM-NAY.md"}))

    def test_placeholder_not_ahead_passes(self):
        for text, now in (("- ✅ 17:3x this ten", "17:39"), ("- ✅ 18:0x within the slack", "17:58"),
                          ("- ✅ 18:xx no tens", "17:39"), ("- ✅ hh:xx", "17:39"), ("- ⏳ 19:0x planned", "17:39"),
                          ("- ✅ 23:5x late", "00:10"), ("- ✅ 19:4x evening before", "07:00")):
            with self.subTest(text=text):
                self.assertAllowed(run("Write", {"file_path": LIST, "content": text}, now=now))

    def test_review_file_future_done_line_blocks(self):
        now = "2026-12-20 17:15"
        for path in (REVIEW, "private/ops/reviews/2026-W51-data.md",
                     WS + "/.tmp-session/wt/S1-ops/reviews/2026-W51.md"):
            for text in ("- ✅ 18:05 a", "- ✅ 18:2x b", "- ✅ 18:20 c, 20/12", "- ✅ 18:20 d, 19/12 and 2026-12-20",
                         "- ✅ 18:20 e, 13/14 done, 3/6 days"):
                with self.subTest(path=path, text=text):
                    self.assertBlocked(run("Write", {"file_path": path, "content": text}, now=now), "put its date")
        self.assertBlocked(run("Edit", {"file_path": REVIEW, "old_string": "x", "new_string": "- ✅ 18:2x x"}, now=now))
        self.assertBlocked(run("MultiEdit", {"file_path": REVIEW, "edits": [
            {"old_string": "x", "new_string": "- [x] 18:05 x"}]}, now=now))

    def test_review_file_planned_and_other_dates_pass(self):
        now = "2026-12-20 17:15"
        for text in ("- ✅ 17:1x a", "- ⏳ 19:30 class", "| Sun 20/12 19:30 | class | planned |", "Block 18:30–19:00",
                     "| 19:30 | ✅ | class |", "- ✅ 19/12 19:40 merge", "| Fri 18/12 | ✅ 19:40 merge |",
                     "- ✅ 19:4x merge (2026-12-19)"):
            with self.subTest(text=text):
                self.assertAllowed(run("Write", {"file_path": REVIEW, "content": text}, now=now))
        # The date exemption is for reviews only: the day's list is about today.
        self.assertBlocked(run("Write", {"file_path": LIST, "content": "- ✅ 18:20 video of 19/12"}, now=now))

    def test_review_only_a_past_date_exempts(self):
        for text, now, blocked in (
                ("- ✅ 18:20 slot booked for 22/12", "2026-12-20 17:15", True),
                ("- ✅ 18:20 slot booked for 2026-12-22", "2026-12-20 17:15", True),
                ("- ✅ 18:20 merge of 8/12", "2026-12-20 17:15", False),
                ("- ✅ 18:20 merge of 8/12", "2026-12-08 17:15", True),
                ("- ✅ 18:20 slot booked for 02/01", "2026-12-30 17:15", True),
                ("- ✅ 18:20 merge of 31/12", "2027-01-02 17:15", False)):
            with self.subTest(text=text, now=now):
                check = self.assertBlocked if blocked else self.assertAllowed
                check(run("Write", {"file_path": REVIEW, "content": text}, now=now))

    def test_review_undated_line_under_a_dated_heading_blocks(self):
        # Documented limit: only a date on the line itself exempts it.
        self.assertBlocked(run("Write", {"file_path": REVIEW, "content": "## 19/12\n- ✅ 19:40 merge\n"},
                               now="2026-12-20 17:15"))

    def test_review_rewrite_keeps_old_evening_lines(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "private", "ops", "reviews", "2026-W51.md")
            os.makedirs(os.path.dirname(path))
            old = "# W51\n- ✅ 19:40 evening merge\n"
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(old)
            now = "2026-12-20 17:15"
            self.assertAllowed(run("Write", {"file_path": path, "content": old + "- ✅ 17:1x a\n"}, now=now))
            self.assertBlocked(run("Write", {"file_path": path, "content": old + "- ✅ 18:05 a\n"}, now=now))

    def test_review_finished_line(self):
        now = "2026-12-20 17:15"
        for text in ("Finished by Example: 2026-12-20 18:1x–18:4x in S1", "Finished by Example: 2026-12-20 17:1x–18:4x",
                     "Drafted in: S1 (log 2026-12-19-S1.md) · Finished by Example: 2026-12-20 ~18:20, ok",
                     "**Finished by Example:** 20/12 18:05", "Finished: 2026-12-20, 17:10 - 17:40"):
            with self.subTest(text=text):
                self.assertBlocked(run("Write", {"file_path": REVIEW, "content": text}, now=now))
        for text in ("Finished by Example: 2026-12-20 17:0x–17:1x, moved from the 18:30 slot",
                     "Finished by Example: 2026-12-20, review slot 18:30", "Finished by Example: 2026-12-19 18:1x–18:4x",
                     "Finished by Example: <date, minutes spent>", "Drafted for the review on 20/12 18:30"):
            with self.subTest(text=text):
                self.assertAllowed(run("Write", {"file_path": REVIEW, "content": text}, now=now))
        # The date is explicit, so a time more than 12 h ahead is not read as yesterday.
        self.assertBlocked(run("Write", {"file_path": REVIEW, "content": "Finished by Example: 2026-12-20 18:1x"},
                               now="2026-12-20 05:00"))

    def test_range_end_is_checked(self):
        for text in ("- ✅ 17:1x–18:4x a", "- ✅ 17:00 - 17:50 b", "- [x] 17:00—18:00 c"):
            with self.subTest(text=text):
                self.assertBlocked(run("Write", {"file_path": LIST, "content": text}))
        for text in ("- ✅ 17:0x–17:3x a", "- ✅ 08:00–09:30 b", "- ✅ 17:00–hh:xx c", "- ✅ 17:00 next at 18:00"):
            with self.subTest(text=text):
                self.assertAllowed(run("Write", {"file_path": LIST, "content": text}))

    def test_after_midnight_yesterday_passes(self):
        self.assertAllowed(run("Write", {"file_path": LIST, "content": "- ✅ 23:50 late"}, now="00:10"))
        self.assertBlocked(run("Write", {"file_path": LIST, "content": "- ✅ 00:30 x"}, now="23:50"))

    def test_existing_lines_in_an_edit_pass(self):
        # A line already in old_string is not new text, even if the clock was set back.
        line = "- ✅ 18:05 a"
        self.assertAllowed(run("Edit", {"file_path": LIST, "old_string": line, "new_string": line + "\n- 🔄 b"}))

    def test_write_checks_only_lines_not_on_disk(self):
        # A morning rewrite of the day's list keeps yesterday's evening done-lines.
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, ".tmp-session", "VIEC-HOM-NAY.md")
            os.makedirs(os.path.dirname(path))
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("# 17/12\n- ✅ 19:40 evening merge\n")
            kept = "# 18/12\n- ✅ 19:40 evening merge\n- 🔄 morning report\n"
            self.assertAllowed(run("Write", {"file_path": path, "content": kept}, now="08:00"))
            self.assertBlocked(run("Write", {"file_path": path, "content": kept + "- ✅ 09:30 lane a\n"}, now="08:00"))

    def test_other_files_pass(self):
        self.assertAllowed(run("Write", {"file_path": WS + "/docs/notes.md", "content": "- ✅ 23:00 x"}))
        self.assertAllowed(run("Bash", {"command": "echo '- ✅ 23:00 x' >> notes.md"}))
        self.assertAllowed(run("Write", {"file_path": WS + "/docs/checklist.md", "content": "- ✅ 23:00 x"}))
        self.assertAllowed(run("Write", {"file_path": WS + "/docs/reviews/a.md", "content": "- ✅ 23:00 x"}))
        # Bash is checked for the day's list only.
        self.assertAllowed(run("Bash", {"command": "echo '- ✅ 23:00 x' >> private/ops/reviews/2026-W51.md"}))


if __name__ == "__main__":
    unittest.main()
