import importlib.util
import json
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _harness import HOOKS_DIR  # noqa: E402

SETTINGS = os.path.join(os.path.dirname(HOOKS_DIR), "settings.json")


class SettingsTest(unittest.TestCase):
    """settings.json wires the hooks as spec §9.7 says, with the documented deviations."""

    @classmethod
    def setUpClass(cls):
        with open(SETTINGS, encoding="utf-8") as fh:
            cls.settings = json.load(fh)

    def hook_matchers(self, script):
        out = []
        for entry in self.settings["hooks"]["PreToolUse"]:
            if any(script in h["command"] for h in entry["hooks"]):
                out.append(entry["matcher"])
        return out

    def test_secret_path_guard_matcher_covers_all_file_tools(self):
        (matcher,) = self.hook_matchers("secret-path-guard.py")
        self.assertEqual(set(matcher.split("|")),
                         {"Read", "Edit", "Write", "MultiEdit", "NotebookEdit", "Grep", "Glob", "Bash"})

    def test_bash_guards(self):
        # ship-guard also sees the file-writing tools (protected git/gh config).
        self.assertEqual(self.hook_matchers("ship-guard.py"), ["Bash", "Write|Edit|MultiEdit|NotebookEdit"])
        self.assertEqual(self.hook_matchers("worktree-guard.py"), ["Bash"])

    def test_public_safe_guard_sees_writes_and_bash(self):
        self.assertEqual(self.hook_matchers("public-safe-guard.py"), ["Write|Edit|MultiEdit|NotebookEdit|Bash"])

    def test_workspace_boundary_guard_sees_file_tools_and_bash(self):
        (matcher,) = self.hook_matchers("workspace-boundary-guard.py")
        self.assertEqual(set(matcher.split("|")),
                         {"Read", "Grep", "Glob", "Edit", "Write", "MultiEdit", "NotebookEdit", "Bash"})
        # It runs after the older guards, which keep their order; the working-rule hooks follow it.
        scripts = [h["command"].rsplit("/", 1)[-1] for e in self.settings["hooks"]["PreToolUse"] for h in e["hooks"]]
        self.assertEqual(scripts, ["ship-guard.py", "worktree-guard.py", "ship-guard.py", "secret-path-guard.py",
                                   "public-safe-guard.py", "workspace-boundary-guard.py", "shell-guard.py",
                                   "clock-guard.py", "handover-guard.py", "claude-link-guard.py",
                                   "mail-guard.py", "notion-guard.py", "lane-brief-guard.py"])

    def test_working_rule_hooks(self):
        self.assertEqual(self.hook_matchers("shell-guard.py"), ["Bash|Write"])
        self.assertEqual(self.hook_matchers("clock-guard.py"), ["Write|Edit|MultiEdit|Bash"])
        self.assertEqual(self.hook_matchers("handover-guard.py"), ["Write|Edit|MultiEdit|NotebookEdit"])
        self.assertEqual(self.hook_matchers("claude-link-guard.py"), ["Bash|mcp__plugin_github_github__.*"])
        # mail-guard sees every tool of the Gmail and the tracker servers: the matcher names servers, never
        # tools, so a tool that does not exist yet reaches the hook, which blocks what it does not know.
        (matcher,) = self.hook_matchers("mail-guard.py")
        prefixes = ("mcp__claude_ai_Gmail__", "mcp__gmail__", "mcp__claude_ai_Linear__", "mcp__claude_ai_Atlassian__",
                    "mcp__linear__", "mcp__atlassian__", "mcp__plugin_acme_linear__", "mcp__plugin_acme_atlassian__")
        for prefix in prefixes:
            for short in ("send_email", "ListIssues", "getJiraIssue", "SomeNewTool", "authenticate"):
                self.assertTrue(re.fullmatch(matcher, prefix + short), prefix + short)
        self.assertEqual(len(matcher.split("|")), len(prefixes))
        for tool in ("mcp__notion-ecosys__notion-search", "mcp__plugin_github_github__issue_write", "Bash"):
            self.assertFalse(re.search(matcher, tool), tool)
        # notion-guard sees every tool of both Notion prefixes; the hook skips read tools and checks the rest,
        # so a new write tool is covered without a settings change.
        self.assertEqual(self.hook_matchers("notion-guard.py"), ["mcp__notion-ecosys__.*|mcp__claude_ai_Notion__.*"])
        (matcher,) = self.hook_matchers("notion-guard.py")
        spec = importlib.util.spec_from_file_location("notion_guard", os.path.join(HOOKS_DIR, "notion-guard.py"))
        notion = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(notion)
        for prefix in notion.PREFIXES:
            for short in ("notion-fetch", "notion-create-pages", "notion-some-new-tool"):
                self.assertTrue(re.fullmatch(matcher, prefix + short), prefix + short)
            self.assertTrue(notion.is_read(prefix + "notion-fetch"))
            self.assertTrue(notion.is_read(prefix + "notion-get-comments"))
            self.assertFalse(notion.is_read(prefix + "notion-create-pages"))
            self.assertFalse(notion.is_read(prefix + "notion-some-new-tool"), "an unknown tool is checked")
        self.assertFalse(re.fullmatch(matcher, "mcp__plugin_github_github__issue_write"))
        # The lane brief guard sees the Agent tool (and its older name, Task), nothing else.
        self.assertEqual(self.hook_matchers("lane-brief-guard.py"), ["Agent|Task"])

    def test_guards_that_fail_closed_also_block_when_they_cannot_start(self):
        # Without onFailure a missing file, a crash of the interpreter or a timeout lets the call through
        # (Claude Code 2.1.295 or later reads the field; ecosys#237).
        closed = {"ship-guard.py", "worktree-guard.py", "secret-path-guard.py", "public-safe-guard.py"}
        for entry in self.settings["hooks"]["PreToolUse"]:
            for hook in entry["hooks"]:
                script = hook["command"].rsplit("/", 1)[-1]
                with self.subTest(script=script, matcher=entry["matcher"]):
                    self.assertEqual(hook.get("onFailure"), "block" if script in closed else None)

    def test_permission_rules_are_the_ones_the_readme_lists(self):
        # .claude/hooks/README.md points here for the full list of the ask rules and the Bash rules of deny.
        self.assertEqual(self.settings["permissions"]["ask"],
                         ["Bash(gh workflow run*)", "Bash(gh api -X POST*)", "Bash(gh repo create*)", "Workflow"])
        self.assertEqual([d for d in self.settings["permissions"]["deny"] if d.startswith("Bash(")],
                         ["Bash(gh pr merge*)", "Bash(sops -d*)", "Bash(age -d*)", "Bash(gh repo delete*)"])

    def test_session_start_warns_in_a_worktree(self):
        (entry,) = self.settings["hooks"]["SessionStart"]
        self.assertEqual(entry["matcher"], "startup|resume")
        self.assertTrue(entry["hooks"][0]["command"].endswith("/.claude/hooks/session-start-check.py\"\"") or
                        entry["hooks"][0]["command"].endswith("session-start-check.py"))

    def test_prompt_hooks_run_on_every_prompt(self):
        entries = self.settings["hooks"]["UserPromptSubmit"]
        for entry in entries:
            self.assertNotIn("matcher", entry)
        scripts = [h["command"].rsplit("/", 1)[-1] for e in entries for h in e["hooks"]]
        self.assertEqual(scripts, ["context-watch.py", "session-title.py"])

    def test_workflow_asks_and_gmail_server_writes_are_denied(self):
        self.assertIn("Workflow", self.settings["permissions"]["ask"])
        deny = self.settings["permissions"]["deny"]
        self.assertIn("mcp__gmail__send_message", deny)
        # The Pro Desktop session loads these settings and uses the claude.ai Gmail connector:
        # mail-guard only warns on it, and nothing denies it here.
        self.assertFalse([d for d in deny if d.startswith("mcp__claude_ai_Gmail")])

    def test_mcp_merge_is_denied(self):
        deny = self.settings["permissions"]["deny"]
        self.assertIn("mcp__plugin_github_github__merge_pull_request", deny)
        self.assertIn("Bash(gh pr merge*)", deny)

    def test_only_the_merge_tool_is_pre_allowed_to_merge(self):
        # The merge tool checks twice and refuses red PRs, so it is allowed without a prompt;
        # raw merges stay denied and lanes are still blocked by ship-guard.
        allow = self.settings["permissions"]["allow"]
        self.assertIn("Bash(tools/ship/merge *)", allow)
        self.assertIn("Bash(/usr/bin/python3 tools/ship/merge *)", allow)
        self.assertFalse([a for a in allow if "gh pr merge" in a or "gh api" in a])

    def test_project_mcp_servers_are_enabled_urls_without_secrets(self):
        # .mcp.json is public: each server is a plain https URL (OAuth tokens stay on the machine),
        # and settings enable exactly the servers it defines, so no approval prompt and no stray server.
        path = os.path.join(os.path.dirname(os.path.dirname(HOOKS_DIR)), ".mcp.json")
        with open(path, encoding="utf-8") as fh:
            servers = json.load(fh)["mcpServers"]
        self.assertEqual(set(servers), {"notion-ecosys"})
        for name, cfg in servers.items():
            self.assertEqual(set(cfg), {"type", "url"}, name)
            self.assertEqual(cfg["type"], "http", name)
            self.assertTrue(cfg["url"].startswith("https://"), name)
        self.assertEqual(set(self.settings.get("enabledMcpjsonServers", [])), set(servers))

    def test_hook_scripts_exist(self):
        for script in ("ship-guard.py", "worktree-guard.py", "secret-path-guard.py", "public-safe-guard.py",
                       "workspace-boundary-guard.py", "shell-guard.py", "clock-guard.py", "handover-guard.py",
                       "claude-link-guard.py", "mail-guard.py", "notion-guard.py", "lane-brief-guard.py", "session-start-check.py",
                       "context-watch.py", "session-title.py"):
            path = os.path.join(HOOKS_DIR, script)
            self.assertTrue(os.path.isfile(path), script)
            self.assertTrue(os.access(path, os.X_OK), f"{script} is not executable")


if __name__ == "__main__":
    unittest.main()
