"""shell-guard: repeated shell and session mistakes from the lesson log.

Every path is synthetic: a temporary HOME with a workspace made by make_workspace().
"""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _harness import make_workspace, run_clean  # noqa: E402

HOOK = "shell-guard.py"
HEREDOC_PR = ("gh pr create --title \"feat: x\" --body \"$(cat <<'EOF'\nBody text; with && and | inside\n\n"
              "Refs ecosys#1\nEOF\n)\"")


class ShellGuardBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="shg-")
        cls.w = make_workspace(cls.tmp)
        cls.ws = cls.w["ws"]
        cls.scratch = os.path.join(cls.tmp, "claude-scratch")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_guard(self, tool_input, tool="Bash", cwd=None, env=None, agent=False):
        payload = {"session_id": "test", "hook_event_name": "PreToolUse", "tool_name": tool,
                   "tool_input": tool_input, "cwd": cwd or self.ws}
        if agent:
            payload["agent_id"] = "lane-1"
        extra = {"HOME": self.w["home"], "CLAUDE_PROJECT_DIR": self.ws}
        extra.update(env or {})
        return run_clean(HOOK, payload, extra)

    def bash(self, command, **kw):
        return self.run_guard({"command": command, "description": "test"}, **kw)

    def assertBlocked(self, result, contains):
        code, err, _out = result
        self.assertEqual(code, 2, f"expected a block; stderr={err!r}")
        self.assertIn("shell-guard:", err)
        self.assertIn(contains, err)
        return err

    def assertAllowed(self, result):
        code, err, out = result
        self.assertEqual(code, 0, f"expected pass; stderr={err!r}")
        self.assertEqual(out.strip(), "", f"expected no note; stdout={out!r}")

    def assertWarned(self, result, contains):
        code, err, out = result
        self.assertEqual(code, 0, f"a warning must allow the call; stderr={err!r}")
        self.assertIn(contains, err)
        self.assertIn('"systemMessage"', out)
        self.assertIn('"additionalContext"', out)


class MergeVerdictTest(ShellGuardBase):
    def test_pipe_then_cleanup_blocks(self):
        # The real failure (lessons L53, L97, L147): cleanup ran after a REFUSED verdict.
        err = self.assertBlocked(self.bash("tools/ship/merge 3 | tail -1 && git worktree remove x"), "pipefail")
        self.assertIn("VERDICT: MERGED", err)
        self.assertBlocked(self.bash("tools/ship/merge 3 | tail -3 && git branch -D feat/3-x"), "exit status")

    def test_semicolon_cleanup_blocks(self):
        # Lesson L42: a `;`-chained cleanup ran after the merge tool refused.
        self.assertBlocked(self.bash("tools/ship/merge 3; git checkout main"), "refuses")
        self.assertBlocked(self.bash("tools/ship/merge 3\ngit worktree remove x"), "refuses")
        self.assertBlocked(self.bash("tools/ship/merge 3 || true; git branch -D x"), "refuses")

    def test_tee_then_wrong_gate_still_blocks(self):
        # After a tee the verdict is in the file, but only a MERGED grep at the end gates the cleanup.
        self.assertBlocked(self.bash("tools/ship/merge 3 | tee m.log | grep -q REFUSED && git worktree remove x"),
                           "exit status")
        self.assertBlocked(self.bash("tools/ship/merge 3 | tee m.log | tail -0 && git worktree remove x"),
                           "exit status")

    def test_verdict_dropped_blocks(self):
        for cmd in ("tools/ship/merge 3 | tail -0", "tools/ship/merge 3 | tail -n 0", "tools/ship/merge 3 | grep -v VERDICT",
                    "tools/ship/merge 3 | grep -q 'VERDICT: MERGED' && git worktree remove x",
                    "tools/ship/merge 3 | head -5", "tools/ship/merge 3 | wc -l", "tools/ship/merge 3 >/dev/null",
                    "tools/ship/merge 3 > /dev/null 2>&1", "tools/ship/merge 3 &>/dev/null",
                    "tools/ship/stack-merge 3 4 | grep merge:", "python3 tools/ship/merge 3 | tail -0",
                    "/abs/ws/tools/ship/merge 3 | grep REFUSED"):
            with self.subTest(cmd=cmd):
                self.assertBlocked(self.bash(cmd), "VERDICT")

    def test_verdict_kept_passes(self):
        for cmd in ("tools/ship/merge 3", "tools/ship/merge 3 | tail -3", "tools/ship/merge 3 | tail -n 1",
                    "tools/ship/merge 3 2>&1 | tee .tmp-session/m.log", "tools/ship/merge 3 | grep VERDICT",
                    "tools/ship/merge 3 | grep -E 'VERDICT|merge:'", "tools/ship/merge 3 2>/dev/null",
                    "tools/ship/merge 3 && git worktree remove x && git branch -D feat/3-x",
                    "set -o pipefail; tools/ship/merge 3 | tee m.log && git worktree remove x",
                    "tools/ship/merge 3 > m.log; cat m.log; grep -q 'VERDICT: MERGED' m.log && git worktree remove x",
                    "tools/ship/merge 3; echo \"exit $?\"", "tools/ship/merge 3 || echo refused",
                    "tools/ship/merge 3 && tools/ship/merge 4", "tools/ship/merge 3; tools/ship/merge 4",
                    "if tools/ship/merge 3; then git worktree remove x; fi",
                    "tools/ship/merge 3; gh pr view 3 --json state",
                    "cat tools/ship/merge | tail -1 && echo ok",
                    "tools/ship/merge 3 | tee m.log | grep -q 'VERDICT: MERGED' && git worktree remove x",
                    "tools/ship/merge 3 --dry-run | grep -E 'VERDICT: [A-Z-]+'"):
            with self.subTest(cmd=cmd):
                self.assertAllowed(self.bash(cmd))

    def test_status_ends_on_cat_blocks(self):
        # ecosys#159 (lesson S38): `merge org/repo 12 > log; cat log` exited 0 from `cat` after a usage error.
        err = self.assertBlocked(self.bash("tools/ship/merge 3 > m.log; cat m.log"), "exit status")
        self.assertIn("`m.log`", err)
        self.assertIn("`cat m.log`", err)
        self.assertIn("grep -q 'VERDICT: MERGED'", err)
        self.assertIn('echo "exit=$?"', err)
        for cmd in ("tools/ship/merge 3 >m.log 2>&1; cat m.log", "tools/ship/merge 3 >> m.log; tail -5 m.log",
                    "tools/ship/merge 3 1> m.log; cat m.log", "tools/ship/merge 3 &> m.log; cat m.log",
                    "tools/ship/merge 3 >& m.log; cat m.log", "tools/ship/merge 3 > 'm x.log'; cat 'm x.log'",
                    "tools/ship/merge 3 > m.log\ncat m.log", "tools/ship/merge 3 > m.log || cat m.log",
                    "tools/ship/merge 3 > m.log; cat m.log; echo \"exit=$?\"",
                    "python3 tools/ship/merge 3 > m.log; cat m.log",
                    "env -u GH_TOKEN tools/ship/merge --repo example-org/acme 3 > .tmp-session/m.log; cat .tmp-session/m.log",
                    "tools/ship/stack-merge 3 4 > m.log; cat m.log",
                    "tools/ship/merge 3 > m.log; cat m.log; grep -q 'VERDICT: MERGED' other.log",
                    "tools/ship/merge 3 > m.log; cat m.log; grep -q 'VERDICT: REFUSED' m.log",
                    "tools/ship/merge 3 > a.log; tools/ship/merge 4 > b.log; grep -q 'VERDICT: MERGED' b.log",
                    "tools/ship/merge 3 >| m.log; cat m.log", "tools/ship/merge 3 > ./m.log; cat m.log",
                    "tools/ship/merge 3 > m.log; cat m.log || true",
                    "tools/ship/merge 3 > m.log; cat m.log || exit 0",
                    "tools/ship/merge 3 > m.log; cat m.log || { echo no; false; }",
                    "tools/ship/merge 3 > m.log; rc=$(date); cat m.log",
                    "tools/ship/merge 3 > a.log; grep -q 'VERDICT: MERGED' a.log; tools/ship/merge 4 > b.log; "
                    "grep -q 'VERDICT: MERGED' b.log"):
            with self.subTest(cmd=cmd):
                self.assertBlocked(self.bash(cmd), "exit status")

    def test_status_block_names_the_last_word(self):
        err = self.assertBlocked(self.bash("tools/ship/merge 3 > m.log; cat m.log || { echo no; false; }"),
                                 "exit status")
        self.assertIn("ends on `false`", err)
        self.assertNotIn("the last command", err)
        err = self.assertBlocked(self.bash("tools/ship/merge 3 > m.log; cat m.log; exit $rc"), "exit status")
        self.assertIn("ends on `exit $rc`", err)

    def test_status_kept_with_file_passes(self):
        for cmd in ("tools/ship/merge 3 > m.log",
                    "tools/ship/merge 3 > m.log; cat m.log; grep -q 'VERDICT: MERGED' m.log",
                    "tools/ship/merge 3 > m.log 2>&1; cat m.log; grep -q 'VERDICT: MERGED' m.log && git worktree remove x",
                    "tools/ship/merge 3 > 'm x.log'; grep -q 'VERDICT: MERGED' 'm x.log'",
                    "tools/ship/merge 3 > m.log; echo $?; cat m.log", "tools/ship/merge 3 > m.log; echo \"exit=$?\"; cat m.log",
                    "tools/ship/merge 3 > m.log || echo \"exit=$?\"; cat m.log",
                    "tools/ship/merge 3 > m.log && cat m.log", "cat m.log; tools/ship/merge 3 > m.log",
                    "tools/ship/merge 3 2> err.log; cat err.log", "tools/ship/merge 2> err.log; cat err.log",
                    "tools/ship/merge 3 2>&1; cat m.log", "tools/ship/merge 3 >&2; cat m.log",
                    "tools/ship/merge 3 > /dev/stderr; cat m.log",
                    "if tools/ship/merge 3 > m.log; then git worktree remove x; fi",
                    "cat tools/ship/merge > copy.txt; cat copy.txt",
                    # Correctness review of ecosys#159: kept status forms that must not cost a retry.
                    "tools/ship/merge 3 > a.log && tools/ship/merge 4 > b.log; grep -q 'VERDICT: MERGED' b.log",
                    "tools/ship/merge 3 > a.log; tools/ship/merge 4 > b.log; "
                    "grep -q 'VERDICT: MERGED' a.log && grep -q 'VERDICT: MERGED' b.log",
                    "tools/ship/merge 3 > a.log; grep -q 'VERDICT: MERGED' a.log && tools/ship/merge 4 > b.log; "
                    "grep -q 'VERDICT: MERGED' b.log",
                    "tools/ship/merge 3 > m.log; rc=$?; cat m.log; exit $rc",
                    "tools/ship/merge 3 > m.log; status=\"$?\"; cat m.log; exit \"$status\"",
                    "tools/ship/merge 3 > m.log 2>&1; grep -q 'VERDICT: MERGED' m.log || { cat m.log; false; }",
                    "tools/ship/merge 3 > m.log; grep -q 'VERDICT: MERGED' m.log || false",
                    "tools/ship/merge 3 > m.log; grep -q 'VERDICT: MERGED' m.log || exit 1",
                    "tools/ship/merge 3 > ./m.log; cat m.log; grep -q 'VERDICT: MERGED' m.log",
                    "tools/ship/merge 3 >| m.log; grep -q 'VERDICT: MERGED' m.log",
                    "tools/ship/merge --help > m.log; cat m.log", "tools/ship/merge -h > m.log; cat m.log"):
            with self.subTest(cmd=cmd):
                self.assertAllowed(self.bash(cmd))


class LaneCdTest(ShellGuardBase):
    def test_main_session_lone_cd_blocks(self):
        lane = self.w["lane"]
        err = self.assertBlocked(self.bash(f"cd {lane}"), "lane worktree")
        self.assertIn("( cd", err)
        self.assertBlocked(self.bash("cd .tmp-session/wt/s1-lane-a && just ci"), "ship-guard")
        self.assertBlocked(self.bash(f"pushd {lane}"), "lane worktree")
        self.assertBlocked(self.bash(f"cd {lane} && cd - && cd -"), "lane worktree")
        self.assertBlocked(self.bash(f"pushd {lane} && pushd /tmp && popd"), "lane worktree")
        err = self.assertBlocked(self.bash(f"cd {lane} && git status"), "lane worktree")
        self.assertIn(f"; cd {self.ws}`", err)

    def test_subshell_and_return_pass(self):
        lane = self.w["lane"]
        for cmd in (f"( cd {lane} && just ci )", f"cd {lane} && just ci; cd {self.ws}", f"git -C {lane} status",
                    f"cd {lane} && git status && cd -", f"pushd {lane} && just ci && popd",
                    f"pushd {lane}; git status; popd",
                    "cd projects/acme-pub && git status", f"ls {lane}"):
            with self.subTest(cmd=cmd):
                self.assertAllowed(self.bash(cmd))

    def test_redirect_around_the_folder(self):
        lane = self.w["lane"]
        for cmd in (f"cd >/dev/null {lane}", f"cd 2>/dev/null {lane} && just ci", f">/dev/null cd {lane}",
                    f"cd {lane} && cd 2>/dev/null - && cd >/dev/null -"):
            with self.subTest(cmd=cmd):
                self.assertBlocked(self.bash(cmd), "lane worktree")
        for cmd in ("cd /tmp >/dev/null && git status", "sed -n 1,3p file", f"cd {lane}; cd 2>/dev/null {self.ws}",
                    f"pushd 2>/dev/null {lane}; git status; 2>/dev/null popd", f"(cd >/dev/null {lane} && just ci)"):
            with self.subTest(cmd=cmd):
                self.assertAllowed(self.bash(cmd))

    def test_lanes_are_not_checked(self):
        self.assertAllowed(self.bash(f"cd {self.w['lane']}", agent=True))

    def test_leaving_from_inside_a_worktree_passes(self):
        self.assertAllowed(self.bash(f"cd {self.ws}", cwd=self.w["lane"]))


class GhTokenTest(ShellGuardBase):
    TOKEN = {"GH_TOKEN": "synthetic-not-a-token"}

    def test_push_and_gh_without_unset_block(self):
        for cmd in ("git push -u origin feat/1-x", "git fetch origin", "git -C projects/acme-pub pull",
                    "gh pr view 3", "gh issue list -R example-org/ops", "gh api repos/example-org/ops/pulls",
                    "gh api graphql -f query='query { viewer { login } }'",
                    HEREDOC_PR, "bash -c 'git push'", "tools/ship/merge 3 && git push"):
            with self.subTest(cmd=cmd):
                err = self.assertBlocked(self.bash(cmd, env=self.TOKEN), "env -u GH_TOKEN")
                self.assertIn("GH_TOKEN", err)
                self.assertNotIn("synthetic-not-a-token", err)

    def test_message_shows_the_fixed_command(self):
        err = self.assertBlocked(self.bash("git push -u origin feat/1-x", env=self.TOKEN), "403")
        self.assertIn("`env -u GH_TOKEN git push -u origin feat/1-x`", err)
        err = self.assertBlocked(self.bash("git push", env={"GH_TOKEN": "a", "GITHUB_TOKEN": "b"}), "GITHUB_TOKEN")
        self.assertIn("env -u GH_TOKEN -u GITHUB_TOKEN git push", err)

    def test_unset_forms_pass(self):
        for cmd in ("env -u GH_TOKEN git push -u origin feat/1-x", "env --unset=GH_TOKEN gh pr view 3",
                    "GH_TOKEN= gh pr checks 3", "unset GH_TOKEN; git push && gh pr create --fill",
                    "env -u GH_TOKEN tools/ship/merge 3", "env -u GH_TOKEN bash -c 'git push'",
                    "env -u GH_TOKEN " + HEREDOC_PR):
            with self.subTest(cmd=cmd):
                self.assertAllowed(self.bash(cmd, env=self.TOKEN))

    def test_other_targets_pass(self):
        for cmd in ("git status", "git commit -m x", "gh auth status", "gh --version", "gh api user",
                    "gh api rate_limit", "gh search repos topic:example", "gh status",
                    "gh repo view other-org/thing", "gh api repos/other-org/thing/pulls",
                    "git push https://github.com/other-org/thing.git main"):
            with self.subTest(cmd=cmd):
                self.assertAllowed(self.bash(cmd, env=self.TOKEN))
        outside = os.path.join(self.tmp, "elsewhere")
        os.makedirs(outside, exist_ok=True)
        self.assertAllowed(self.bash("git push", cwd=outside, env=self.TOKEN))

    def test_workspace_tools_pass_without_unset(self):
        # ecosys#172: the merge, stack-merge, board and ws tools drop GH_TOKEN and GITHUB_TOKEN
        # themselves (tests: tools/ship/tests CliTest token tests, tools/ws/tests TokenFreeCliTests),
        # so a call without `env -u GH_TOKEN` no longer costs a block and a retry.
        both = {"GH_TOKEN": "a", "GITHUB_TOKEN": "b"}
        for cmd in ("tools/ship/merge 7 2>&1 | tail -1", "tools/ship/merge --repo example-org/acme 7",
                    "python3 tools/ship/merge 7 --wait; echo \"exit=$?\"",
                    "tools/ship/stack-merge --repo example-org/acme 3 4 2>&1 | tail -1",
                    "tools/board/export --stdout", "just board-export", "tools/ws/status --strict",
                    "tools/ws/sync", "tools/ws/clean --fetch --yes", "just ws-status", "just ws-sync",
                    "just ws-clean --fetch",
                    # Any path that ends in tools/ship/merge passes too: the rule no longer looks at the
                    # merge tools at all, so a copy elsewhere is not checked for the token either.
                    "/tmp/x/tools/ship/merge 7"):
            for env in (self.TOKEN, both):
                with self.subTest(cmd=cmd, env=sorted(env)):
                    self.assertAllowed(self.bash(cmd, env=env))

    def test_raw_git_and_gh_still_block_next_to_a_tool(self):
        for cmd in ("tools/board/export --stdout; git push", "just ws-sync && gh pr create --fill",
                    "git push -u origin feat/1-x", "gh pr create --fill"):
            with self.subTest(cmd=cmd):
                self.assertBlocked(self.bash(cmd, env=self.TOKEN), "env -u GH_TOKEN")

    def test_token_from_the_shell_profile_is_found(self):
        # The real source: ~/.zshenv exports GH_TOKEN for every shell the Bash tool starts, while the
        # hook's own environment may not hold it. bash reads $BASH_ENV the same way.
        profile = os.path.join(self.tmp, "bash_env")
        with open(profile, "w", encoding="utf-8") as fh:
            fh.write("export GH_TOKEN=synthetic-not-a-token\n")
        env = {"SHELL": "/bin/bash", "BASH_ENV": profile}
        err = self.assertBlocked(self.bash("git push", env=env), "env -u GH_TOKEN git push")
        self.assertNotIn("synthetic-not-a-token", err)
        self.assertAllowed(self.bash("env -u GH_TOKEN git push", env=env))

    def test_no_token_passes(self):
        self.assertAllowed(self.bash("git push -u origin feat/1-x"))
        self.assertAllowed(self.bash(HEREDOC_PR))


class ZshSplitTest(ShellGuardBase):
    ZSH = {"SHELL": "/bin/zsh"}

    def test_unquoted_lone_variable_blocks_in_zsh(self):
        self.assertBlocked(self.bash("for p in $PAIRS; do echo $p; done", env=self.ZSH), "${=PAIRS}")
        self.assertBlocked(self.bash('for p in "a 1" "b 2"; do set -- $p; echo $2; done', env=self.ZSH), "set --")
        self.assertBlocked(self.bash("git show $C:src/app.py", env=self.ZSH), "${C}:src/app.py")
        self.assertBlocked(self.bash('echo "$C:h"', env=self.ZSH), "history modifier")

    def test_safe_forms_pass(self):
        for cmd in ('for p in "$PAIRS"; do echo $p; done', "for p in ${=PAIRS}; do echo $p; done",
                    "A=(x y); for p in $A; do echo $p; done", "for f in *.md; do echo $f; done",
                    "for r in a:1 b:2; do echo ${r%%:*}; done", "git show ${C}:src/app.py",
                    "PATH=$PATH:/opt/bin ls", "echo $HOST:8080", "bash -c 'for p in $X; do echo $p; done'",
                    "for p in $(ls); do echo $p; done"):
            with self.subTest(cmd=cmd):
                self.assertAllowed(self.bash(cmd, env=self.ZSH))

    def test_bash_shell_is_not_checked(self):
        self.assertAllowed(self.bash("for p in $PAIRS; do echo $p; done", env={"SHELL": "/bin/bash"}))


class ProcessTest(ShellGuardBase):
    def test_pgrep_full_blocks(self):
        for cmd in ("while pgrep -f render-job; do sleep 5; done", "pkill -f pytest", "pgrep -af 'python3 x'",
                    "bash -c 'until ! pgrep -f render; do sleep 5; done'"):
            with self.subTest(cmd=cmd):
                self.assertBlocked(self.bash(cmd), "own command line")

    def test_pgrep_safe_forms_pass(self):
        for cmd in ("pgrep -f '[r]ender-job'", "pgrep -f '[r]ender-job' >/dev/null 2>&1", "pgrep python3", "kill 12345", "pkill -TERM -x python3"):
            with self.subTest(cmd=cmd):
                self.assertAllowed(self.bash(cmd))

    def test_nested_flock_blocks(self):
        for cmd in ("flock /tmp/heavy.lock flock /tmp/cpu.lock make", "flock -w 5 a.lock bash -c 'flock b.lock make'",
                    "flock a.lock flock a.lock make"):
            with self.subTest(cmd=cmd):
                self.assertBlocked(self.bash(cmd), "nested flock")
        self.assertAllowed(self.bash("flock /tmp/heavy.lock make && flock /tmp/cpu.lock make"))

    def test_background_watcher_needs_timeout(self):
        loop = "until grep -q ^EXIT log; do sleep 5; done"
        self.assertBlocked(self.run_guard({"command": loop, "run_in_background": True}), "timeout 3h")
        self.assertBlocked(self.bash(f"({loop}) &"), "timeout")
        self.assertAllowed(self.run_guard({"command": f"timeout 3h bash -c '{loop}'", "run_in_background": True}))
        self.assertAllowed(self.bash(loop))  # foreground: the tool's own timeout ends it
        self.assertAllowed(self.run_guard({"command": "just ci", "run_in_background": True}))


class JobsCheckCutTest(ShellGuardBase):
    """Lesson: Read a check's whole section before reporting it (`grep | head -15`, then `tail -30`)."""

    def test_cut_report_blocks(self):
        for cmd in ("just jobs-check | head", "just jobs-check | head -15", "just jobs-check | tail -n 5",
                    "just jobs-check | tail -30", "just jobs-check | grep x", "just jobs-check 2>&1 | grep -i acme",
                    "just jobs-check | grep 30-DAY | head -15", "just jobs-check | sort | head -3",
                    "just jobs-check |& tail -5", "just jobs-check --today 2026-01-05 | egrep 'Example Co'",
                    "just jobs-check --section closures | head -5",
                    "tools/jobs/check | head", "tools/jobs/check --data x.yaml | tail -n 5",
                    "./tools/jobs/check | grep x", "/abs/ws/tools/jobs/check | rg x",
                    "python3 tools/jobs/check --data x.yaml | grep x", ".venv/bin/python tools/jobs/check | head",
                    "~/.local/bin/mise exec -- just jobs-check | tail -n 5",
                    "git status; just jobs-check | head -15", "bash -c 'just jobs-check | head -15'",
                    "just -f justfile jobs-check | head", "just --justfile justfile jobs-check | head",
                    "just --set python x jobs-check | tail -5", "python3 -X utf8 tools/jobs/check | head",
                    "python3 -u tools/jobs/check --section next | grep x"):
            with self.subTest(cmd=cmd):
                err = self.assertBlocked(self.bash(cmd), "--section")
                self.assertIn("Read a check's whole section", err)

    def test_message_quotes_the_unwrapped_command(self):
        err = self.assertBlocked(self.bash("~/.local/bin/mise exec -- tools/jobs/check | head"), "--section")
        self.assertIn("`tools/jobs/check | head`", err)
        err = self.assertBlocked(self.bash("mise exec -- just jobs-check | tail -5"), "--section")
        self.assertIn("`just jobs-check | tail`", err)

    def test_whole_report_and_section_pass(self):
        for cmd in ("just jobs-check", "just jobs-check --section closures", "just jobs-check --section followups",
                    "just jobs-check --validate-only", "tools/jobs/check --data x.yaml --section next",
                    "python3 tools/jobs/check --data x.yaml", "just jobs-check > .tmp-session/jobs.txt",
                    "just jobs-check | tee .tmp-session/jobs.txt", "just jobs-check | less",
                    "just jobs-check | sed -n '/30-DAY/,/FOLLOW-UPS/p'", "just jobs-check --help | grep section",
                    "tools/jobs/check -h | head", "just jobs-check; tail -5 notes.md", "just ci | tail -20",
                    "cat tools/jobs/check | head -20", "grep -n section tools/jobs/check | head",
                    "just jobs-check && git log --oneline -3 | head -3",
                    "just jobs-check --lookup acme | head", "just jobs-check --lookup=acme | grep -i acme",
                    "tools/jobs/check --data x.yaml --dropped | tail -20", "python3 -c 'print(1)' | head",
                    "just -f justfile ci | tail -20"):
            with self.subTest(cmd=cmd):
                self.assertAllowed(self.bash(cmd))


class YoutubeDispatchTest(ShellGuardBase):
    """Lessons: Dispatch one run at a time in a concurrency group; Dispatch youtube-upload runs one at a time."""

    def test_raw_dispatch_blocks(self):
        for cmd in ("gh workflow run youtube-upload.yml", "gh workflow run youtube-upload",
                    "gh workflow run youtube-upload.yaml -f tag=yt-demo-en -f live=true",
                    "gh workflow run .github/workflows/youtube-upload.yml",
                    "gh workflow run YouTube-Upload.yml",
                    "gh workflow run youtube-upload.yml -R example-org/acme",
                    "gh workflow run youtube-upload.yml --repo example-org/acme -f live=false",
                    "gh workflow run youtube-upload.yml --repo=example-org/acme",
                    "gh -R example-org/acme workflow run youtube-upload.yml",
                    "gh --repo example-org/acme workflow run youtube-upload",
                    "gh workflow --repo example-org/acme run youtube-upload.yml",
                    "gh workflow run --repo example-org/acme youtube-upload.yml",
                    "gh workflow run --ref main youtube-upload", "gh workflow run -r main youtube-upload.yml",
                    "gh workflow run --ref=main youtube-upload.yml",
                    "gh workflow run -f tag=yt-demo-en -F live=true youtube-upload.yml",
                    "gh workflow run --json youtube-upload.yml",
                    "env -u GH_TOKEN gh workflow run youtube-upload.yml -f live=true",
                    "git status; gh workflow run youtube-upload.yml",
                    "bash -c 'gh workflow run youtube-upload.yml'", "WF=youtube-upload.yml; gh workflow run $WF",
                    "/usr/bin/gh workflow run youtube-upload.yml",
                    "gh api -X POST repos/example-org/acme/actions/workflows/youtube-upload.yml/dispatches "
                    "-f ref=main",
                    "gh api --method POST /repos/example-org/acme/actions/workflows/youtube-upload/dispatches"):
            with self.subTest(cmd=cmd):
                err = self.assertBlocked(self.bash(cmd), "publish.youtube_dispatch")
                self.assertIn("Dispatch youtube-upload runs one at a time", err)

    def test_helper_reads_and_other_workflows_pass(self):
        for cmd in ("python publish/youtube_dispatch.py --tag yt-demo-en",
                    "python -m publish.youtube_dispatch --tag yt-demo-en --live --go",
                    "uv run --with-requirements tools/requirements.txt python -m publish.youtube_dispatch "
                    "--tag yt-demo-en --live --go",
                    "gh run list --workflow youtube-upload.yml", "gh run list -w youtube-upload.yml --limit 5",
                    "gh workflow view youtube-upload.yml", "gh workflow view youtube-upload.yml --yaml",
                    "gh run watch 123 --exit-status", "gh workflow run publish.yml",
                    "gh workflow run youtube-metadata.yml -R example-org/acme",
                    "gh workflow run ci.yml --ref youtube-upload", "gh workflow run -f tag=youtube-upload ci.yml",
                    "gh workflow enable youtube-upload.yml", "gh workflow list",
                    "gh api repos/example-org/acme/actions/workflows/youtube-upload.yml/runs",
                    "echo 'gh workflow run youtube-upload.yml'", "grep -n 'gh workflow run youtube-upload' README.md",
                    "git commit -m 'docs: never gh workflow run youtube-upload.yml by hand'",
                    "gh workflow run youtube-upload.yml --help", "gh workflow run -h youtube-upload",
                    "gh api --help repos/example-org/acme/actions/workflows/youtube-upload.yml/dispatches",
                    "gh api graphql -f query='query { x(path: \"actions/workflows/youtube-upload.yml/dispatches\") }'",
                    "gh api repos/example-org/acme/issues -f body='see actions/workflows/youtube-upload.yml/dispatches'",
                    "gh api repos/example-org/acme/actions/workflows/youtube-upload.yml/runs "
                    "--jq '.url + \"/actions/workflows/youtube-upload.yml/dispatches\"'"):
            with self.subTest(cmd=cmd):
                self.assertAllowed(self.bash(cmd))


class FilesTest(ShellGuardBase):
    def test_stdlib_names_block(self):
        scratch = "/tmp/claude-1000/sess/abc/scratchpad"
        for path in (f"{scratch}/json.py", f"{scratch}/html.py", os.path.join(self.ws, ".tmp-session", "numbers.py"),
                     os.path.join(self.ws, "types.py")):
            with self.subTest(path=path):
                self.assertBlocked(self.run_guard({"file_path": path, "content": "x"}, tool="Write"), "standard module")
        self.assertBlocked(self.bash(f"cat > {scratch}/random.py <<'EOF'\nprint(1)\nEOF"), "render_random.py")

    def test_ordinary_names_pass(self):
        for path in ("/tmp/claude-1000/s/scratchpad/render_md.py", os.path.join(self.ws, "tools", "x", "types.py"),
                     os.path.join(self.w["lane"], "json.py"), os.path.join(self.ws, ".tmp-session", "_json.py")):
            with self.subTest(path=path):
                self.assertAllowed(self.run_guard({"file_path": path, "content": "x"}, tool="Write"))

    def test_rm_of_session_folders_blocks(self):
        scratch = "/tmp/claude-1000/sess/abc/scratchpad"
        for cmd in ("rm -rf .tmp-session", f"rm -rf {self.ws}/.tmp-session/", "rm -rf .tmp-session/wt",
                    "rm -rf .tmp-session/*", f"rm -r {scratch}", "rm -rf /tmp/claude-1000", f"rm -rf {self.ws}",
                    "cd .tmp-session && rm -rf wt"):
            with self.subTest(cmd=cmd):
                self.assertBlocked(self.bash(cmd), "rm -r")

    def test_rm_of_single_items_passes(self):
        scratch = "/tmp/claude-1000/sess/abc/scratchpad"
        for cmd in ("rm -rf .tmp-session/review/old", f"rm -f {scratch}/out.txt", f"rm -rf {scratch}/build",
                    "rm -rf .tmp-session/S30", "rm .tmp-session/morning-2026-12-01.md"):
            with self.subTest(cmd=cmd):
                self.assertAllowed(self.bash(cmd))

    def test_rm_of_scratch_list_warns(self):
        self.assertWarned(self.bash("rm .tmp-session/lessons-pending.md"), "cat")
        self.assertWarned(self.bash("rm -f .tmp-session/VIEC-HOM-NAY.md"), "earlier session")


class NotesTest(ShellGuardBase):
    def test_plain_gh_issue_view_passes_quietly(self):
        # The lesson behind the old warning is retired: gh 2.103.3 reads plain `gh issue view` again.
        self.assertAllowed(self.bash("gh issue view 12 -R example-org/ecosys"))
        self.assertAllowed(self.bash("gh issue view 12 --json title,body,comments"))


class CommonCommandsPassTest(ShellGuardBase):
    """Orchestrator commands that must never trip this hook (review of ecosys#141)."""

    def test_common_commands_pass(self):
        for cmd in ("git -C projects/acme-pub status", "git -C projects/acme-pub log --oneline -3",
                    'ls "/mnt/d/Example Works/1. profile/"', 'cp "/mnt/d/Example Works/a b.pdf" .tmp-session/review/',
                    "docker run --rm -v \"$PWD\":/w -v /mnt/d/data:/data example:cpu python3 /w/run.py",
                    "~/.local/bin/mise exec -- just ci", "mise exec -C projects/acme-pub -- just test",
                    HEREDOC_PR, "env -u GH_TOKEN git push -u origin feat/1-x", "just ci 2>&1 | tail -20",
                    "python3 -m unittest discover -s .claude/hooks/tests -p 'test_*.py' 2>&1 | tail -5",
                    "git commit -m 'feat: x' -m 'Refs ecosys#1'"):
            with self.subTest(cmd=cmd):
                self.assertAllowed(self.bash(cmd))


class ErrorsTest(ShellGuardBase):
    def test_bad_input_blocks(self):
        import subprocess
        from _harness import HOOKS_DIR
        proc = subprocess.run([sys.executable, os.path.join(HOOKS_DIR, HOOK)], input="not json",
                              capture_output=True, text=True, timeout=20)
        self.assertEqual(proc.returncode, 2)

    def test_internal_error_fails_open(self):
        # A non-string command makes the parser fail inside the check: allowed with a note.
        code, err, _out = self.run_guard({"command": ["not", "a", "string"]})
        self.assertEqual(code, 0)
        self.assertIn("guard error", err)


if __name__ == "__main__":
    unittest.main()
