"""claude-link-guard: no claude.ai links in commits, PRs and issues of public repos.

Links are built by concatenation so this public file holds no claude.ai link itself.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _harness import make_workspace, run_clean  # noqa: E402

HOOK = "claude-link-guard.py"
HOST = "claude" + ".ai"
LINK = f"https://{HOST}/code/session_TEST0000"
TRAILER = f"Co-Authored-By: Example Bot <bot@example.com>\nClaude-Session: {LINK}"


class GuardCase(unittest.TestCase):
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


class ClaudeLinkGuardTest(GuardCase):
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


class RepoLookupTest(GuardCase):
    """ecosys#205: the repo comes from the folder's git remote, the folder from the whole command."""

    def git(self, *args):
        subprocess.run(["git", *args], check=True, capture_output=True,
                       env={**os.environ, "HOME": self.w["home"], "GIT_CONFIG_NOSYSTEM": "1"})

    def clone(self, name, url=None, parent=".tmp-session/wt"):
        """A repo with its own .git under the workspace, listed nowhere by path."""
        path = os.path.join(self.ws, parent, name)
        self.git("init", "-q", "-b", "main", path)
        self.addCleanup(shutil.rmtree, path, True)
        if url:
            self.git("-C", path, "remote", "add", "origin", url)
        return path

    def set_remote(self, repo, url):
        self.git("-C", repo, "remote", "add", "origin", url)
        self.addCleanup(self.git, "-C", repo, "remote", "remove", "origin")

    def write(self, path, text):
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def commit_in(self, folder, env=None):
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": self.ws,
                   "tool_input": {"command": f"git -C {folder} {self.commit(TRAILER)[4:]}"}}
        return run_clean(HOOK, payload, {"HOME": self.w["home"], "CLAUDE_PROJECT_DIR": self.ws, **(env or {})})

    def test_worktree_with_a_remote(self):
        self.set_remote(os.path.join(self.ws, "private", "ops"), "https://github.com/example-org/ops.git")
        self.set_remote(self.ws, "https://github.com/example-org/ecosys.git")
        self.assertAllowed(self.commit_in(self.w["ops_lane"]))
        self.assertBlocked(self.commit_in(self.w["lane"]), "ecosys")
        self.assertBlocked(self.commit_in(self.ws), "ecosys")

    def test_every_way_to_name_the_folder(self):
        text = f"commit -m 'x' -m 'Claude-Session: {LINK}'"
        forms = ("git -C {d} add -A && git -C {d} " + text, "env -C {d} git " + text, "env --chdir={d} git " + text,
                 "env -u GH_TOKEN -C {d} git " + text, "W={d}; git -C $W " + text, "W={d}\ngit -C \"${{W}}\" " + text,
                 "export W={d}; cd $W && git " + text, "W={d}; env -C $W git " + text, "cd {d} && git " + text,
                 "git --git-dir={d}/.git --work-tree={d} " + text, "git -C {d}/.. -C {d} " + text)
        ops = os.path.join(self.ws, "private", "ops")
        for form in forms:
            with self.subTest(form=form):
                self.assertAllowed(self.bash(form.format(d=self.w["ops_lane"])))
                self.assertBlocked(self.bash(form.format(d=self.w["lane"]), cwd=ops), "ecosys")

    def test_unknown_folder_blocks(self):
        ops = os.path.join(self.ws, "private", "ops")
        text = f"commit -m 'x {LINK}'"
        for cmd in (f"git -C $UNSET {text}", f"git -C $(cat dir.txt) {text}", f"cd $UNSET && git {text}",
                    f"W={self.ws}; true || W={ops}; git -C $W {text}", f"W={ops} git -C $W {text}",
                    f"for d in {self.ws}; do git -C $d {text}; done", f"GIT_DIR={self.ws}/.git git {text}",
                    f"env GIT_DIR={self.ws}/.git git {text}", f"git -C {ops}/not-there {text}",
                    f"sudo -D {self.ws} git {text}"):
            with self.subTest(cmd=cmd):
                self.assertBlocked(self.bash(cmd, cwd=ops), "treated as public")

    def test_remote_decides_for_an_unlisted_clone(self):
        for n, url in enumerate(("https://github.com/example-org/ops.git", "https://github.com/example-org/ops",
                                 "git@github.com:example-org/ops.git", "ssh://git@github.com/example-org/ops.git")):
            with self.subTest(url=url):
                self.assertAllowed(self.commit_in(self.clone(f"priv{n}", url)))

    def test_doubtful_remote_blocks(self):
        urls = ("https://github.com/example-org/ops-notes.git", "https://github.com/example-org/my-ops.git",
                "https://github.com/other-org/ops.git", "https://github.com/example-org/ops/extra.git",
                "https://github.com/example-org/acme-pub.git?x=example-org/ops.git",
                "https://example.com/example-org/ops.git", "https://github.com.example.com/example-org/ops.git",
                "https://example.com/github.com/example-org/ops.git", "/srv/git/example-org/ops.git",
                "https://github.com/example-org/unknown.git", "https://github.com/example-org/acme-pub.git")
        for n, url in enumerate(urls):
            with self.subTest(url=url):
                self.assertBlocked(self.commit_in(self.clone(f"doubt{n}", url)))
        self.assertBlocked(self.commit_in(self.clone("no-remote")), "treated as public")

    def test_public_wins_when_path_and_remote_disagree(self):
        self.set_remote(os.path.join(self.ws, "projects", "acme-pub"), "https://github.com/example-org/ops.git")
        self.assertBlocked(self.commit_in(os.path.join(self.ws, "projects", "acme-pub")), "acme-pub")
        self.set_remote(os.path.join(self.ws, "private", "ops"), "https://github.com/example-org/acme-pub.git")
        self.assertBlocked(self.commit_in(self.w["ops_lane"]), "acme-pub")

    def test_public_push_url_blocks(self):
        path = self.clone("push", "https://github.com/example-org/ops.git")
        self.git("-C", path, "remote", "set-url", "--push", "origin", "https://github.com/example-org/acme-pub.git")
        self.assertBlocked(self.commit_in(path), "acme-pub")

    def test_git_error_or_timeout_blocks(self):
        for name, body in (("fail", "echo bad >&2; exit 128"), ("slow", "exec sleep 15")):
            with self.subTest(name=name):
                bindir = os.path.join(self.tmp, "bin-" + name)
                os.makedirs(bindir)
                fake = os.path.join(bindir, "git")
                self.write(fake, f"#!/bin/sh\n{body}\n")
                os.chmod(fake, 0o755)
                self.assertBlocked(self.commit_in(self.w["ops_lane"], {"PATH": bindir + ":" + os.environ["PATH"]}),
                                   "could not read its remote")

    def test_manifest_and_overlay(self):
        manifest = os.path.join(self.ws, "repos.yaml")
        with open(manifest, encoding="utf-8") as fh:
            good = fh.read()
        self.addCleanup(self.write, manifest, good)
        path = self.clone("hidden", "https://github.com/example-org/acme-hidden.git")
        self.assertBlocked(self.commit_in(path), "acme-hidden")
        overlay = os.path.join(self.ws, "private", "ops", "repos.private.yaml")
        self.addCleanup(os.remove, overlay)
        self.write(overlay, "org: example-org\nrepos:\n  - { name: acme-hidden, path: projects/acme-hidden, "
                            "visibility: private, area: lab, default_branch: main }\n")
        self.assertAllowed(self.commit_in(path))
        self.write(manifest, good.replace("visibility: private", "visibility: internal"))
        self.assertBlocked(self.commit_in(self.w["ops_lane"]))
        os.remove(manifest)
        self.assertBlocked(self.commit_in(self.w["ops_lane"]), "unreadable")


if __name__ == "__main__":
    unittest.main()
