"""handover-guard: the day's list is the only handover note (ecosys#173)."""

import os
import sys
import tempfile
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
                     SCRATCH + "/handoff-S40.md", SCRATCH + "/HANDOFF.md", SCRATCH + "/briefs/handoff.md",
                     SCRATCH + "/briefs/handover-x.md", SCRATCH + "/S39/handoff-notes.md"):
            for tool in ("Write", "Edit", "MultiEdit"):
                with self.subTest(path=path, tool=tool):
                    self.assertBlocked(run(tool, path))
        self.assertBlocked(run("NotebookEdit", SCRATCH + "/handoff-x.md", key="notebook_path"))

    def test_handover_at_the_workspace_root_blocks(self):
        for path in (WS + "/handoff.md", WS + "/HANDOVER.md", "handoff.md"):
            with self.subTest(path=path):
                self.assertBlocked(run("Write", path))

    def test_relative_and_lane_session_paths(self):
        self.assertBlocked(run("Write", ".tmp-session/handover-x.md"))
        lane = SCRATCH + "/wt/S40-lane"
        # From a lane, the workspace's own scratch still blocks; the lane's files are repo files and pass.
        self.assertBlocked(run("Write", SCRATCH + "/handover-x.md", cwd=lane, project=lane))
        self.assertAllowed(run("Write", ".tmp-session/handover-x.md", cwd=lane, project=lane))
        self.assertAllowed(run("Write", "handoff.md", cwd=lane, project=lane))

    def test_lane_review_archive_and_child_repo_paths_pass(self):
        for path in (SCRATCH + "/wt/S40-lane/docs/handoff-notes.md", SCRATCH + "/wt/S40-lane/handoff.md",
                     SCRATCH + "/review/HANDOFF.md", SCRATCH + "/archive/handover/x.md",
                     SCRATCH + "/archive/handover-S25.md", WS + "/projects/acme/HANDOFF.md",
                     WS + "/projects/acme/docs/handover.md", WS + "/docs/handoff.md", WS + "/docs/handover-notes.md"):
            with self.subTest(path=path):
                self.assertAllowed(run("Write", path))
                self.assertAllowed(run("Edit", path))

    def test_repo_of_the_manifest_is_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = os.path.join(tmp, "example-ws")
            os.makedirs(os.path.join(ws, "private", "ops"))
            with open(os.path.join(ws, "repos.yaml"), "w", encoding="utf-8") as fh:
                fh.write("org: example-org\nrepos:\n"
                         "  - { name: ecosys, path: ., visibility: public, area: ecosys, default_branch: main }\n")
            with open(os.path.join(ws, "private", "ops", "repos.private.yaml"), "w", encoding="utf-8") as fh:
                fh.write("org: example-org\nrepos:\n  - { name: odd, path: .tmp-session/odd, visibility: private, "
                         "area: lab, default_branch: main }\n")
            self.assertAllowed(run("Write", ws + "/.tmp-session/odd/HANDOFF.md", cwd=ws, project=ws))
            self.assertBlocked(run("Write", ws + "/.tmp-session/handover-x.md", cwd=ws, project=ws))
            self.assertBlocked(run("Write", ws + "/handoff.md", cwd=ws, project=ws))

    def test_day_list_and_other_scratch_files_pass(self):
        for path in (SCRATCH + "/VIEC-HOM-NAY.md", SCRATCH + "/VIEC-HOM-NAY-S39-done.md",
                     SCRATCH + "/lessons-pending.md", SCRATCH + "/checklist-S40.md", SCRATCH + "/handover-x.txt",
                     WS + "/skills/session/SKILL.md", WS + "/README.md"):
            with self.subTest(path=path):
                self.assertAllowed(run("Write", path))
                self.assertAllowed(run("Edit", path))

    def test_paths_outside_the_workspace_and_other_tools_pass(self):
        self.assertAllowed(run("Write", "/home/example/other/.tmp-session/handover-x.md"))
        self.assertAllowed(run("Write", "/home/example/handoff.md"))
        self.assertAllowed(run("Read", SCRATCH + "/handover-x.md"))

    def test_odd_tool_input_passes_cleanly(self):
        for ti in ([SCRATCH + "/handover-x.md"], "x", None, {"file_path": 3}):
            with self.subTest(ti=ti):
                payload = {"session_id": "t", "hook_event_name": "PreToolUse", "tool_name": "Write",
                           "tool_input": ti, "cwd": WS}
                code, err, _ = run_clean(HOOK, payload, {"CLAUDE_PROJECT_DIR": WS})
                self.assertEqual((code, err), (0, ""))

    def test_bad_input_blocks(self):
        code, err, _ = run_clean(HOOK, "not a payload")  # type: ignore[arg-type]
        self.assertEqual(code, 2, err)


if __name__ == "__main__":
    unittest.main()
