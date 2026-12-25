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

    def test_any_public_remote_blocks(self):
        path = self.clone("two", "https://github.com/example-org/ops.git")
        self.assertAllowed(self.commit_in(path))
        self.git("-C", path, "remote", "add", "mirror", "https://github.com/example-org/acme-pub.git")
        self.assertBlocked(self.commit_in(path), "acme-pub")

    def test_instead_of_rewrite_blocks(self):
        path = self.clone("rewrite", "https://github.com/example-org/ops.git")
        self.git("-C", path, "config", "url.https://github.com/example-org/acme-pub.insteadOf",
                 "https://github.com/example-org/ops")
        self.assertBlocked(self.commit_in(path), "acme-pub")

    def test_remote_changed_on_the_same_line_blocks(self):
        ops = os.path.join(self.ws, "private", "ops")
        pub = "https://github.com/example-org/acme-pub.git"
        for change in (f"remote set-url origin {pub}", f"remote add origin {pub}", f"config remote.origin.url {pub}"):
            with self.subTest(change=change):
                self.assertBlocked(self.bash(f"git -C {ops} {change} && git -C {ops} commit -m '{LINK}'"),
                                   "changes git remotes")

    def test_config_file_edited_on_the_same_line_blocks(self):
        ops = os.path.join(self.ws, "private", "ops")
        commit = f"git commit -m 'x {LINK}'"
        for edit in ("sed -i s/ops/ecosys/ .git/config", "echo x >> .git/config", "cp /tmp/new .git/config",
                     "cd .git && echo x > config; cd ..", "python3 fix.py .git/config", "echo x > ~/.gitconfig",
                     "echo x > ~/.config/git/config", "D=.git; echo x > $D/config", "echo x > $UNSET/config",
                     "cd $UNSET; echo x > config; cd -", "(cd .git/worktrees; echo x > a/config)",
                     "env -C .git sh -c 'echo x > config'", "sed -n 'w .git/config' f", "sed -ni p .git/config"):
            with self.subTest(edit=edit):
                self.assertBlocked(self.bash(f"{edit}; {commit}", cwd=ops))
        for read in ("cat .git/config", "grep url .git/config", "git add config.py", "echo x > config.txt",
                     "echo x > config", "cp a app/config", "cd . && echo x > config", "sed -n 1,5p .git/config",
                     "D=app; echo x > $D/config"):
            with self.subTest(read=read):
                self.assertAllowed(self.bash(f"{read}; {commit}", cwd=ops))

    def test_cd_with_a_redirect_around_its_folder(self):
        """ecosys#223: the redirect does not hide the move."""
        ops = os.path.join(self.ws, "private", "ops")
        commit = f"git commit -m 'x {LINK}'"
        forms = ("cd >/dev/null {d}", "cd 2>/dev/null {d}", "cd >/dev/null {d} 2>&1", "cd &>/dev/null {d}",
                 "cd 2>&1 {d}", "cd 2>&- -- {d}", ">/dev/null cd {d}", "2>/dev/null cd {d}", "command >/dev/null cd {d}",
                 "cd {{fd}}>/dev/null {d}", "cd <<<a {d}", "pushd >/dev/null {d}")
        for form in forms:
            with self.subTest(form=form):
                self.assertBlocked(self.bash(f"{form.format(d=self.ws)} && {commit}", cwd=ops), "ecosys")
                self.assertAllowed(self.bash(f"{form.format(d=ops)} && {commit}"))
        for form in ("cd >/dev/null .git", "cd 2>/dev/null .git", ">/dev/null cd .git"):
            with self.subTest(form=form):
                self.assertBlocked(self.bash(f"{form}; echo x > config; cd {ops}; {commit}", cwd=ops),
                                   "changes git remotes")

    def test_folder_with_a_null_byte_blocks(self):
        ops = os.path.join(self.ws, "private", "ops")
        for between in ("", "echo x > app/config; "):
            with self.subTest(between=between):
                self.assertBlocked(self.bash(f"cd $'\\0' >f; {between}git commit -m 'x {LINK}'", cwd=ops))

    def test_config_edited_through_a_link_or_a_short_option_blocks(self):
        ops = os.path.join(self.ws, "private", "ops")
        link = os.path.join(ops, "gitlink")
        os.symlink(".git", link)
        self.addCleanup(os.unlink, link)
        commit = f"git commit -m 'x {LINK}'"
        for edit in ("sed --i s/ops/ecosys/ .git/config", "sed --i=.bak s/a/b/ .git/config", "echo x > gitlink/config",
                     "cd gitlink; echo x > config; cd ..", "sed --i s/a/b/ gitlink/config",
                     "ln -s .git g; echo x > g/config", "ln -s .git g; sed --in-pl=.bak s/a/b/ g/config"):
            with self.subTest(edit=edit):
                self.assertBlocked(self.bash(f"{edit}; {commit}", cwd=ops), "changes git remotes")
        for edit in ("ln -s app g; echo x > g/config", "ln -s ../pre-push .git/hooks/pre-push; echo x > app/config",
                     "sed -n 1,3p .git/config", "sed --quiet 1p .git/config", "sed --i s/a/b/ app/config"):
            with self.subTest(edit=edit):
                self.assertAllowed(self.bash(f"{edit}; {commit}", cwd=ops))

    def test_home_changed_on_the_same_line(self):
        ops = os.path.join(self.ws, "private", "ops")
        commit = f"git commit -m 'x {LINK}'"
        for line in (f"HOME={self.ws}; cd ~; {commit}", f"HOME={self.ws}; cd; {commit}",
                     f"HOME={self.ws}; cd ~/projects/acme-pub && {commit}", f"export HOME={self.ws}; cd && {commit}",
                     f"HOME={self.ws}; git -C ~ {commit[4:]}", f"read HOME < f; cd ~; {commit}",
                     f"HOME={self.ws} bash -c 'cd; git commit -m \"x {LINK}\"'"):
            with self.subTest(line=line):
                self.assertBlocked(self.bash(line, cwd=ops))
        self.assertAllowed(self.bash(f"HOME={ops}; cd ~; {commit}", cwd=ops))
        self.assertAllowed(self.bash(f"cd ~/projects/example-ws/private/ops && {commit}"))

    def test_find_execdir_blocks(self):
        ops = os.path.join(self.ws, "private", "ops")
        for opt in ("-execdir", "-okdir"):
            self.assertBlocked(self.bash(f"find {self.ws} {opt} git commit -m 'x {LINK}' \\;", cwd=ops))
        self.assertAllowed(self.bash(f"find . -exec git commit -m 'x {LINK}' \\;", cwd=ops))
        self.assertAllowed(self.bash(f"find . -execdir touch x \\; ; git commit -m 'x {LINK}'", cwd=ops))

    def test_uncertain_cd_keeps_both_folders(self):
        ops = os.path.join(self.ws, "private", "ops")
        lines = ("({cd} && git add -A); {c}", "S=$({cd} && git status -s); {c}", "echo $({cd} && git log -1); {c}",
                 'bash -c "{cd} && git add -A"; {c}', "{cd} | cat; {c}", "{cd} & {c}", "true || {cd}; {c}",
                 "true || {cd} && {c}", "if false; then {cd}; fi; {c}", "while read x; do {cd}; done </dev/null; {c}",
                 "for x in 1; do {cd}; done; {c}", "f() {{ {cd}; }}; {c}", "f() ({cd}); {c}", "false && {cd}; {c}",
                 "case a in b) {cd};; esac; {c}", "bash <<EOF\n{cd}\nEOF\n{c}", "{cd}; cd -; {c}",
                 "pushd . ; {cd}; popd; {c}", "{cd}/not-there; {c}")
        for line in lines:
            for pre, cd in (("", f"cd {ops}"), (f"W={ops}; ", "cd $W")):
                with self.subTest(line=line, cd=cd):
                    self.assertBlocked(self.bash(pre + line.format(cd=cd, c=f"git commit -m '{LINK}'")))

    def test_shell_folder_words_after_a_chdir_block(self):
        """The shell expands them before `env -C` or `git -C` moves: they name the public cwd."""
        ops = os.path.join(self.ws, "private", "ops")
        c = f"commit -m '{LINK}'"
        for line in (f"git -C {ops} -C $PWD {c}", f'env -C {ops} git -C "$(pwd)" {c}',
                     f'git -C {ops} -C "$(git rev-parse --show-toplevel)" {c}',
                     f"git -C {ops} --git-dir=$PWD/.git {c}",
                     f'env -C {ops} bash -c "cd $PWD && git commit -m {LINK}"',
                     f'bash -c "cd {ops} && git -C $PWD commit -m {LINK}"',
                     f"env -C {ops} env -C $PWD git {c}", f"PWD={ops}; cd {self.ws}; git -C $PWD {c}"):
            with self.subTest(line=line):
                self.assertBlocked(self.bash(line))
        for line in (f"git -C $(pwd) {c}", f"git -C $PWD {c}", f"env -C $PWD git {c}",
                     f'cd "$(git rev-parse --show-toplevel)" && git {c}'):
            with self.subTest(line=line):
                self.assertAllowed(self.bash(line, cwd=ops))
                self.assertBlocked(self.bash(line), "ecosys")

    def test_later_cd_in_a_loop_blocks(self):
        ops = os.path.join(self.ws, "private", "ops")
        for line in (f"for x in 1 2; do git commit -m '{LINK}'; cd {self.ws}; done",
                     f"f() {{ git commit -m '{LINK}'; }}; cd {self.ws}; f"):
            with self.subTest(line=line):
                self.assertBlocked(self.bash(line, cwd=ops), "ecosys")

    def test_certain_cd_passes(self):
        ops = os.path.join(self.ws, "private", "ops")
        c = f"git commit -m 'set W=1' -m '{LINK}'"
        for line in (f"cd {ops} 2>/dev/null && {c}", f"cd {ops} 2>&1 && {c}", f"cd {ops} >/dev/null 2>&1; {c}",
                     f"cd {ops} &>/dev/null && {c}", f"cd {ops} || exit 1; {c}", f"set -e\ncd {ops}\ngit add -A\n{c}",
                     f"git status && cd {ops} && {c}", f"(cd {ops} && git add -A; {c})", f"W={ops}; (cd $W && {c})",
                     f"bash -c \"cd private/ops && git commit -m '{LINK}'\"", f"W={ops}; git -C $W {c[4:]}"):
            with self.subTest(line=line):
                self.assertAllowed(self.bash(line))
        self.assertAllowed(self.bash(f'cd "$(git rev-parse --show-toplevel)" && {c}', cwd=ops))
        self.assertBlocked(self.bash(f"cd {self.ws} 2>/dev/null && {c}", cwd=ops), "ecosys")

    def test_variable_that_may_not_hold_blocks(self):
        ops = os.path.join(self.ws, "private", "ops")
        c = f"git -C $W commit -m '{LINK}'"
        for line in (f"(W={ops}); {c}", f"false && W={ops}; {c}", f"if false; then W={ops}; fi; {c}", f"{c}; W={ops}",
                     f"W={ops} | cat; {c}", f"W={ops} & {c}", f"W={ops}; unset W; {c}",
                     f"W={ops}; read -r W <<< {self.ws}; {c}", f"W={ops}; printf -v W %s {self.ws}; {c}",
                     f"W={ops}; mapfile W < x; {c}", f"W={ops}; W={self.ws}; {c}", f"W={ops}; W+=/x; {c}",
                     f"W={ops}; for W in {self.ws}; do {c}; done", f"W={ops}; source ./x; {c}",
                     f"W={ops}; bash -c 'git -C \"$W\" commit -m {LINK}'"):
            with self.subTest(line=line):
                self.assertBlocked(self.bash(line))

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
