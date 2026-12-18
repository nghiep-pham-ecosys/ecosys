"""mail-guard (Gmail MCP tools) and session-start-check (worktree warning)."""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _harness import run_clean  # noqa: E402

WS = "/home/example/projects/example-ws"


class MailGuardTest(unittest.TestCase):
    def run_tool(self, tool):
        payload = {"session_id": "t", "hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": {},
                   "cwd": WS}
        return run_clean("mail-guard.py", payload)

    def test_gmail_server_writes_block(self):
        for tool in ("mcp__gmail__send_message", "mcp__gmail__create_draft", "mcp__gmail__trash_thread",
                     "mcp__gmail__modify_labels"):
            with self.subTest(tool=tool):
                code, err, _ = self.run_tool(tool)
                self.assertEqual(code, 2, err)
                self.assertIn("mail-guard:", err)
                self.assertIn("Pro main session", err)

    def test_connector_writes_and_connecting_warn(self):
        # The Pro Desktop session loads these hooks and uses the claude.ai connector: never block it.
        for tool in ("mcp__claude_ai_Gmail__send_email", "mcp__claude_ai_Gmail__create_draft",
                     "mcp__claude_ai_Gmail__modify_labels", "mcp__claude_ai_Gmail__authenticate",
                     "mcp__claude_ai_Gmail__complete_authentication"):
            with self.subTest(tool=tool):
                code, err, out = self.run_tool(tool)
                self.assertEqual(code, 0, err)
                self.assertIn("mail-guard:", err)
                self.assertIn("Pro Desktop session with Nghiep's approval; never from the Team-seat CLI", err)
                data = json.loads(out)
                self.assertIn("Team-seat CLI", data["systemMessage"])
                self.assertNotIn("permissionDecision", data.get("hookSpecificOutput", {}))

    def test_reads_and_other_tools_pass(self):
        for tool in ("mcp__claude_ai_Gmail__search_threads", "mcp__claude_ai_Gmail__get_thread",
                     "mcp__claude_ai_Gmail__list_labels", "mcp__gmail__list_drafts", "mcp__notion-ecosys__notion-search",
                     "mcp__claude_ai_Google_Calendar__create_event"):
            with self.subTest(tool=tool):
                code, err, out = self.run_tool(tool)
                self.assertEqual((code, out.strip()), (0, ""), err)


class SessionStartCheckTest(unittest.TestCase):
    def run_start(self, cwd, raw=None):
        stdin = raw if raw is not None else {"session_id": "t", "hook_event_name": "SessionStart", "source": "startup",
                                             "cwd": cwd}
        if isinstance(stdin, dict):
            return run_clean("session-start-check.py", stdin)
        import subprocess
        from _harness import HOOKS_DIR
        proc = subprocess.run([sys.executable, os.path.join(HOOKS_DIR, "session-start-check.py")], input=stdin,
                              capture_output=True, text=True, timeout=20)
        return proc.returncode, proc.stderr, proc.stdout

    def test_worktree_start_warns(self):
        for cwd in (WS + "/.tmp-session/wt/s1-lane-a", WS + "/.tmp-session/wt/s1-lane-a/tools",
                    WS + "/.claude/worktrees/brave-otter"):
            with self.subTest(cwd=cwd):
                code, err, out = self.run_start(cwd)
                self.assertEqual(code, 0)
                data = json.loads(out)
                self.assertEqual(data["hookSpecificOutput"]["hookEventName"], "SessionStart")
                self.assertIn(WS, data["hookSpecificOutput"]["additionalContext"])
                self.assertIn("ship-guard", data["systemMessage"])

    def test_root_and_children_are_quiet(self):
        for cwd in (WS, WS + "/projects/acme-pub", WS + "/.tmp-session", WS + "/.tmp-session/wt"):
            with self.subTest(cwd=cwd):
                code, err, out = self.run_start(cwd)
                self.assertEqual((code, out.strip()), (0, ""), err)

    def test_bad_input_never_blocks(self):
        code, _err, out = self.run_start(None, raw="not json")
        self.assertEqual((code, out), (0, ""))


if __name__ == "__main__":
    unittest.main()
