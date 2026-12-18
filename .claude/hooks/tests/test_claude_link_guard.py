"""claude-link-guard: no claude.ai links in commits, PRs and issues of public repos.

Links are built by concatenation so this public file holds no claude.ai link itself.
"""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _harness import make_workspace, run_clean  # noqa: E402

HOOK = "claude-link-guard.py"
HOST = "claude" + ".ai"
LINK = f"https://{HOST}/code/session_TEST0000"
TRAILER = f"Co-Authored-By: Example Bot <bot@example.com>\nClaude-Session: {LINK}"


class ClaudeLinkGuardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="clg-")
        cls.w = make_workspace(cls.tmp)
        cls.ws = cls.w["ws"]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_guard(self, tool, tool_input, cwd=None):
        payload = {"session_id": "t", "hook_event_name": "PreToolUse", "tool_name": tool,
                   "tool_input": tool_input, "cwd": cwd or self.ws}
        return run_clean(HOOK, payload, {"HOME": self.w["home"], "CLAUDE_PROJECT_DIR": self.ws})

    def bash(self, command, cwd=None):
        return self.run_guard("Bash", {"command": command, "description": "t"}, cwd)

    def assertBlocked(self, result, contains="public repo"):
        code, err, _ = result
        self.assertEqual(code, 2, f"expected a block; stderr={err!r}")
        self.assertIn("claude-link-guard:", err)
        self.assertIn(contains, err)
        self.assertNotIn("session_TEST0000", err)
        return err

    def assertAllowed(self, result):
        code, err, _ = result
        self.assertEqual(code, 0, f"expected pass; stderr={err!r}")

    def commit(self, body):
        return f"git commit -m \"$(cat <<'EOF'\nfeat: x\n\nRefs ecosys#1\n\n{body}\nEOF\n)\""

    def test_commit_with_session_trailer_in_public_repo_blocks(self):
        err = self.assertBlocked(self.bash(self.commit(TRAILER)), "Claude-Session")
        self.assertIn("ecosys", err)
        self.assertBlocked(self.bash(self.commit(TRAILER), cwd=self.w["lane"]))  # lane worktree of a public repo
        self.assertBlocked(self.bash(f"git -C projects/acme-pub commit -m 'x' -m '{LINK}'"), "acme-pub")
        self.assertBlocked(self.bash(f"cd projects/acme-pub && git commit -m 'see {HOST}/share/abc'"))
        self.assertBlocked(self.bash(f"git -C projects/stray commit -m 'x {LINK}'"), "treated as public")

    def test_commit_message_file_is_read(self):
        msg = os.path.join(self.tmp, "msg.txt")
        with open(msg, "w", encoding="utf-8") as fh:
            fh.write("feat: x\n\n" + TRAILER + "\n")
        self.assertBlocked(self.bash(f"git commit -F {msg}"))

    def test_gh_pr_and_issue_text_blocks(self):
        body = f"Summary\n\n{LINK}"
        self.assertBlocked(self.bash(f"gh pr create --title 'feat: x' --body \"$(cat <<'EOF'\n{body}\nEOF\n)\""))
        self.assertBlocked(self.bash(f"gh issue create -R example-org/acme-pub --title t --body '{LINK}'"), "acme-pub")
        self.assertBlocked(self.bash(f"gh pr edit 3 -R example-org/unknown-repo --body '{LINK}'"))
        self.assertBlocked(self.bash(f"gh pr comment 3 -R other-org/thing --body '{LINK}'"), "other-org/thing")
        self.assertBlocked(self.bash(f"gh api -X PATCH repos/example-org/ecosys/pulls/3 -f body='{LINK}'"))
        body_file = os.path.join(self.tmp, "body.md")
        with open(body_file, "w", encoding="utf-8") as fh:
            fh.write(body)
        self.assertBlocked(self.bash(f"gh pr create --title 'feat: x' --body-file {body_file}"))

    def test_mcp_write_tools_block(self):
        self.assertBlocked(self.run_guard("mcp__plugin_github_github__create_pull_request", {
            "owner": "example-org", "repo": "ecosys", "title": "feat: x", "body": f"text\n\n{LINK}"}))
        self.assertBlocked(self.run_guard("mcp__plugin_github_github__add_issue_comment", {
            "owner": "example-org", "repo": "acme-pub", "issue_number": 1, "body": LINK}))

    def test_private_repos_and_clean_text_pass(self):
        self.assertAllowed(self.bash(f"git -C private/ops commit -m 'x' -m '{LINK}'"))
        self.assertAllowed(self.bash(self.commit(TRAILER), cwd=self.w["ops_lane"]))
        self.assertAllowed(self.bash(f"gh issue create -R example-org/ops --title t --body '{LINK}'"))
        self.assertAllowed(self.run_guard("mcp__plugin_github_github__create_pull_request", {
            "owner": "example-org", "repo": "ops", "title": "x", "body": LINK}))
        self.assertAllowed(self.bash(self.commit("Co-Authored-By: Example Bot <bot@example.com>")))
        self.assertAllowed(self.bash("git commit -m 'docs: no claude.ai links in public repos'"))
        self.assertAllowed(self.bash(f"echo '{LINK}' > .tmp-session/note.txt"))
        self.assertAllowed(self.bash(f"gh pr view 3 --json body | grep {HOST}"))
        self.assertAllowed(self.run_guard("mcp__plugin_github_github__get_file_contents", {
            "owner": "example-org", "repo": "ecosys", "path": LINK}))

    def test_common_commands_pass(self):
        for cmd in ("git -C projects/acme-pub status", 'ls "/mnt/d/Example Works/1. profile/"',
                    "docker run --rm -v /data:/data example:cpu ls", "~/.local/bin/mise exec -- just ci",
                    "gh pr create --title 'feat: x' --body \"$(cat <<'EOF'\nBody\n\nRefs ecosys#1\nEOF\n)\"",
                    "env -u GH_TOKEN git push -u origin feat/1-x"):
            with self.subTest(cmd=cmd):
                self.assertAllowed(self.bash(cmd))


if __name__ == "__main__":
    unittest.main()
