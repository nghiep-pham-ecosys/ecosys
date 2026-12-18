"""clock-guard: done-line times in the day's list come from the clock."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _harness import run_clean  # noqa: E402

HOOK = "clock-guard.py"
WS = "/home/example/projects/example-ws"
LIST = WS + "/.tmp-session/VIEC-HOM-NAY.md"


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


if __name__ == "__main__":
    unittest.main()
