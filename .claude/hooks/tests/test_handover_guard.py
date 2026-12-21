"""handover-guard: the day's list is the only handover note (ecosys#173)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _harness import run_clean  # noqa: E402

HOOK = "handover-guard.py"
WS = "/home/example/projects/example-ws"
SCRATCH = WS + "/.tmp-session"


def run(tool, path, cwd=WS, project=WS, key="file_path"):
    tool_input = {key: path}
    if tool == "Write":
        tool_input["content"] = "# state\n"
    elif tool == "Edit":
        tool_input.update(old_string="a", new_string="b")
    elif tool == "MultiEdit":
        tool_input["edits"] = [{"old_string": "a", "new_string": "b"}]
    elif tool == "NotebookEdit":
        tool_input["new_source"] = "x"
    payload = {"session_id": "t", "hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input,
               "cwd": cwd}
    return run_clean(HOOK, payload, {"CLAUDE_PROJECT_DIR": project})


class HandoverGuardTest(unittest.TestCase):
    def assertBlocked(self, result):
        code, err, _ = result
        self.assertEqual(code, 2, f"expected a block; stderr={err!r}")
        self.assertIn("handover-guard:", err)
        self.assertIn(".tmp-session/VIEC-HOM-NAY.md", err)

    def assertAllowed(self, result):
        code, err, _ = result
        self.assertEqual(code, 0, f"expected pass; stderr={err!r}")

    def test_handover_files_in_tmp_session_block(self):
        for path in (SCRATCH + "/handover-x.md", SCRATCH + "/handover.md", SCRATCH + "/Handover-team-to-pro-1612.md",
                     SCRATCH + "/handoff-S40.md", SCRATCH + "/briefs/handoff.md", SCRATCH + "/S39/handoff-notes.md"):
            for tool in ("Write", "Edit", "MultiEdit"):
                with self.subTest(path=path, tool=tool):
                    self.assertBlocked(run(tool, path))

    def test_relative_and_lane_paths_block(self):
        self.assertBlocked(run("Write", ".tmp-session/handover-x.md"))
        lane = SCRATCH + "/wt/S40-lane"
        self.assertBlocked(run("Write", ".tmp-session/handover-x.md", cwd=lane, project=lane))
        self.assertBlocked(run("Write", SCRATCH + "/handover-x.md", cwd=lane, project=lane))

    def test_handoff_md_anywhere_in_the_workspace_blocks(self):
        for path in (WS + "/handoff.md", WS + "/docs/handoff.md", WS + "/projects/acme/HANDOFF.md"):
            with self.subTest(path=path):
                self.assertBlocked(run("Write", path))
        self.assertBlocked(run("NotebookEdit", SCRATCH + "/handoff-x.md", key="notebook_path"))

    def test_day_list_and_other_scratch_files_pass(self):
        for path in (SCRATCH + "/VIEC-HOM-NAY.md", SCRATCH + "/VIEC-HOM-NAY-S39-done.md",
                     SCRATCH + "/lessons-pending.md", SCRATCH + "/checklist-S40.md", SCRATCH + "/briefs/handover-x.md",
                     SCRATCH + "/handover-x.txt", WS + "/docs/handover.md", WS + "/docs/handoff-notes.md",
                     WS + "/skills/session/SKILL.md"):
            with self.subTest(path=path):
                self.assertAllowed(run("Write", path))
                self.assertAllowed(run("Edit", path))

    def test_paths_outside_the_workspace_and_other_tools_pass(self):
        self.assertAllowed(run("Write", "/home/example/other/.tmp-session/handover-x.md"))
        self.assertAllowed(run("Write", "/home/example/handoff.md"))
        self.assertAllowed(run("Read", SCRATCH + "/handover-x.md"))

    def test_bad_input_blocks(self):
        code, err, _ = run_clean(HOOK, "not a payload")  # type: ignore[arg-type]
        self.assertEqual(code, 2, err)


if __name__ == "__main__":
    unittest.main()
