import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import _harness  # noqa: E402  (puts the hooks dir on sys.path)
import _guardlib as g  # noqa: E402


class SplitCommandsTest(unittest.TestCase):
    def words(self, text):
        return [c[0] for c in g.split_commands(text)]

    def test_separators(self):
        self.assertEqual(self.words("a; b && c || d | e & f"), ["a", "b", "c", "d", "e", "f"])

    def test_newlines_and_continuations(self):
        self.assertEqual(self.words("a \\\n --flag\nb"), ["a", "b"])

    def test_quotes_keep_text_together(self):
        self.assertEqual(g.split_commands('git commit -m "a; b && c"'), [["git", "commit", "-m", "a; b && c"]])

    def test_wrappers_stripped(self):
        cmds = g.split_commands("FOO=1 env -u BAR sudo -u root nice -n 5 timeout -s KILL 30 git push")
        self.assertIn(["git", "push"], cmds)

    def test_nested_shells(self):
        cmds = g.split_commands("bash -lc 'cd /x && git push'; eval \"gh pr merge 1\"")
        self.assertIn(["git", "push"], cmds)
        self.assertIn(["gh", "pr", "merge", "1"], cmds)

    def test_command_substitution_in_quotes(self):
        self.assertIn(["git", "push"], g.split_commands('echo "result: $(git push)"'))


class CaseTest(unittest.TestCase):
    """ecosys#216: every command of a `case` branch is seen; its patterns are not commands."""

    GIT = ["git", "commit", "-m", "x"]

    def test_branch_command_before_a_pipe(self):
        g_ = "git commit -m x"
        for line in (f"case a in a) {g_} | x;; esac", f"case a in a|b) {g_} | x;; esac",
                     f"case a in (a) {g_} | x;; esac", f"case a in\n  a) {g_} | x ;;\nesac",
                     f"case a\nin a) {g_} | x;; esac", f"case in in in) {g_} | x;; esac",
                     f"case a in b) y;; a) {g_} | x;; esac", f"case a in b) (y);; a) {g_} | x;; esac",
                     f"case a in a) case b in b) {g_} | x;; esac;; esac", f"case x; {g_} | x; esac"):
            with self.subTest(line=line):
                self.assertIn(self.GIT, g.split_commands(line))

    def test_piped_shell_in_a_branch_is_not_a_pattern(self):
        for head in ("case a\nin a)", "case a\nin\na)", "case a\nin a|b)", "case a\nin (a)", "case a in a)",
                     "case a in b) y;; a)", "case a in b) (y | z);; a) w;"):
            line = f"{head} (echo 'gh pr merge 1' | sh);; esac"
            with self.subTest(line=line):
                self.assertIn(["gh", "pr", "merge", "1"], g.split_commands(line))
                self.assertEqual(_harness.run_hook("ship-guard.py", "main-bash", command=line)[0], 2)

    def test_patterns_are_not_commands(self):
        cmds = g.split_commands("case a in\n (git|gh) x | y;;\n rm|cp) z;; *) true;; esac; w")
        self.assertEqual([c[0] for c in cmds], ["case", "x", "y", "z", "true", "esac", "w"])

    def test_case_inside_a_substitution(self):
        g_ = "git commit -m x"
        for line in (f'echo "$(case a in a) {g_} | x;; esac)"', f'echo "$(case a in (b) y;; a|c) {g_};; esac; z)"',
                     f'echo "$(if true; then case a in b) y;; a) {g_} ;; esac; fi)"',
                     f'echo "$(case $(echo a) in a) {g_};; esac)"', f"cat <(case a in a) {g_};; esac)"):
            with self.subTest(line=line):
                self.assertIn(self.GIT, g.split_commands(line + "; tail"))
                self.assertIn(["tail"], g.split_commands(line + "; tail"))

    def test_the_word_case_in_plain_text(self):
        for line in ('echo "$(echo case in a)" esac; tail', 'echo "$(grep case f)"; echo esac; tail',
                     "x=$(case); echo esac; tail"):
            with self.subTest(line=line):
                self.assertIn(["tail"], g.split_commands(line))

    def test_second_find_exec(self):
        self.assertIn(["git", "push"], g.split_commands("find . -exec true \\; -exec git push \\;"))


class WorkLimitTest(unittest.TestCase):
    """ecosys#216: text that is too deep or grows too much is refused, never skipped."""

    @staticmethod
    def nest(depth, form='echo "$({})"'):
        line = "git push"
        for _ in range(depth):
            line = form.format(line)
        return line

    def test_nesting_within_the_limit_is_read(self):
        for form in ("echo $({})", 'echo "$({})"', "cat <({})"):
            self.assertIn(["git", "push"], g.split_commands(self.nest(g.MAX_DEPTH, form)))

    def test_too_deep_or_too_large_raises(self):
        lines = [self.nest(g.MAX_DEPTH + 1), self.nest(200), self.nest(8, "X=$({}); echo $X"),
                 "A=xx; " + "A=$A$A; " * 40 + "echo $A", "$( " * 20000, "((" * 10000, "$( case a in " * 3000 + "esac"]
        for line in lines:
            with self.subTest(line=line[:60]):
                start = time.process_time()
                self.assertRaises(g.WalkLimit, g.command_infos, line)
                self.assertLess(time.process_time() - start, 5)

    def test_large_plain_commands_are_read(self):
        """Far above real use (at most 25 texts and 94,000 characters in 41,641 commands)."""
        self.assertEqual(len(g.split_commands("git status; " * 5000)), 5000)
        self.assertEqual(len(g.split_commands("cat > f <<'E'\n" + "x $(y) `z`\n" * 50000 + "E")), 1)
        self.assertEqual(len(g.split_commands("; ".join(['echo "$(a "$(b "$(c)")")"'] * 100))), 400)

    def test_the_limits_restart_for_each_command(self):
        for _ in range(3):
            g.split_commands("git status; " * 20000)

    def test_every_guard_blocks(self):
        for hook in ("ship-guard.py", "worktree-guard.py", "secret-path-guard.py",
                     "workspace-boundary-guard.py", "shell-guard.py", "claude-link-guard.py"):
            for depth in (g.MAX_DEPTH + 1, 2000):  # the work limit, and Python's own recursion limit
                command = self.nest(depth, "echo $({})" if depth < 100 else 'echo "$({})"')
                command = f"git commit -m x; {command}"
                with self.subTest(hook=hook, depth=depth):
                    code, err = _harness.run_hook(hook, "main-bash", command=command)
                    self.assertEqual(code, 2, err)
                    self.assertIn("split it into smaller commands", err)


class HeredocTest(unittest.TestCase):
    def words(self, text):
        return [c[0] for c in g.split_commands(text)]

    def test_body_is_dropped_for_data_readers(self):
        for opener in ("<<EOF", "<<'EOF'", '<<"EOF"', "<< EOF", "<<\\EOF"):
            with self.subTest(opener=opener):
                text = f"cat > f.md {opener}\ngit push\nrm -rf /\nEOF\nls"
                self.assertEqual(self.words(text), ["cat", "ls"])

    def test_dash_form_strips_tabs(self):
        self.assertEqual(self.words("cat <<-EOF\n\tgit push\n\tEOF\nls"), ["cat", "ls"])

    def test_two_heredocs_on_one_line(self):
        self.assertEqual(self.words("diff <<A <<B\nx\nA\ny\nB\nls"), ["diff", "ls"])

    def test_redirect_target_kept(self):
        self.assertIn(["cat", ">", "docs/x.md", "<<", "E"], g.split_commands("cat > docs/x.md <<'E'\nbody\nE"))

    def test_shell_body_is_commands(self):
        self.assertIn(["git", "push"], g.split_commands("bash <<'X'\ngit push\nX"))
        self.assertIn(["git", "push"], g.split_commands("cat <<X | sh\ngit push\nX"))

    def test_herestring_to_shell_is_commands(self):
        self.assertIn(["git", "push"], g.split_commands("bash <<< 'git push'"))
        self.assertNotIn(["git", "push"], g.split_commands("cat <<< 'git push'"))

    def test_code_bodies(self):
        self.assertEqual(g.code_bodies("python3 - <<'PY'\nprint(1)\nPY"), ["print(1)"])
        self.assertEqual(g.code_bodies("cat <<'E'\nprint(1)\nE"), [])

    def test_unterminated_heredoc_stays_commands(self):
        self.assertIn(["git", "push"], g.split_commands("cat <<E\ngit push"))

    def test_heredoc_inside_command_substitution(self):
        cmds = g.split_commands('git commit -m "$(cat <<\'EOF\'\nfix: x\n\ngit push later\nEOF\n)"')
        self.assertNotIn(["git", "push", "later"], cmds)


class LongOptTest(unittest.TestCase):
    def test_prefixes(self):
        for tok in ("--h", "--har", "--hard", "--hard=x"):
            self.assertTrue(g.long_opt(tok, "--hard"), tok)
        for tok in ("--", "-h", "--hardx", "--soft", "hard"):
            self.assertFalse(g.long_opt(tok, "--hard"), tok)


class GitGhPartsTest(unittest.TestCase):
    def test_git_global_options(self):
        sub, args, chdirs, configs = g.git_parts(["git", "-C", "/w", "-c", "a=b", "--no-pager", "push", "-u"])
        self.assertEqual((sub, args, chdirs, configs), ("push", ["-u"], ["/w"], ["a=b"]))

    def test_git_config_env(self):
        self.assertEqual(g.git_parts(["git", "--config-env=alias.p=X", "p"])[3], ["alias.p=X"])
        self.assertEqual(g.git_parts(["git", "--config-env", "alias.p=X", "p"])[3], ["alias.p=X"])

    def test_not_git(self):
        self.assertIsNone(g.git_parts(["gitk"]))

    def test_gh_parts(self):
        self.assertEqual(g.gh_parts(["gh", "pr", "merge", "3"]), ("pr", "merge", ["3"]))
        self.assertEqual(g.gh_parts(["gh", "api", "x"]), ("api", None, ["x"]))

    def test_gh_api_request(self):
        req = g.gh_api_request(["-XPOST", "repos/a/b/issues", "-ftitle=x", "-H", "Accept: y"])
        self.assertEqual(req["method"], "POST")
        self.assertEqual(req["endpoint"], "repos/a/b/issues")
        self.assertEqual(req["fields"], ["title=x"])


class PathTest(unittest.TestCase):
    def test_expand_path(self):
        self.assertEqual(g.expand_path("~/x", "/c", "/p", "/h"), "/h/x")
        self.assertEqual(g.expand_path("$HOME/x", "/c", "/p", "/h"), "/h/x")
        self.assertEqual(g.expand_path("${CLAUDE_PROJECT_DIR}/x", "/c", "/p", "/h"), "/p/x")
        self.assertEqual(g.expand_path("a/../b", "/c", "/p", "/h"), "/c/b")

    def test_is_under(self):
        self.assertTrue(g.is_under("/p/.tmp-session/wt/a", "/p/.tmp-session/wt"))
        self.assertFalse(g.is_under("/p/.tmp-session/wt-x", "/p/.tmp-session/wt"))

    def test_project_dir_fallback_strips_wt(self):
        old = os.environ.pop("CLAUDE_PROJECT_DIR", None)
        try:
            self.assertEqual(g.project_dir({"cwd": "/p/.tmp-session/wt/s1-a/src"}), "/p")
            self.assertEqual(g.project_dir({"cwd": "/p"}), "/p")
        finally:
            if old is not None:
                os.environ["CLAUDE_PROJECT_DIR"] = old


class WriteTargetsTest(unittest.TestCase):
    def targets(self, command):
        return [str(t) for info in g.command_infos(command) for t in g.write_targets(info)]

    def test_fd_duplication_is_not_a_file(self):
        for cmd in ("echo x 2>&1", "echo x >&2", "echo x 1>&2", "echo x 2>&-", "echo x 3>&1-"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.targets(cmd), [])

    def test_file_redirects_are_files(self):
        cases = {
            "echo x > f": ["f"], "echo x >> f": ["f"], "echo x 2> f": ["f"], "echo x 2>> f": ["f"],
            "echo x >f": ["f"], "echo x >| f": ["f"], "echo x &> f": ["f"], "echo x >& f": ["f"],
            "echo x &>/dev/null": ["/dev/null"], "echo x > f 2>&1": ["f"], "echo x 2>&1 >> f": ["f"],
        }
        for cmd, want in cases.items():
            with self.subTest(cmd=cmd):
                self.assertEqual(self.targets(cmd), want)



class CdRedirectTest(unittest.TestCase):
    """ecosys#223: a redirect around the folder of a `cd` does not hide it."""

    PREFIXED = ("cd >/dev/null {d}", "cd 2>/dev/null {d}", "cd {d} 2>/dev/null", "cd >/dev/null {d} 2>&1",
                "cd &>/dev/null {d}", "cd 2>&1 {d}", "cd >&2 {d}", "cd 2>&- {d}", "cd {{fd}}>f {d}", "cd >|f {d}",
                "cd <<<a {d}", "cd <<EOF {d}\nx\nEOF", "cd >f -- {d}", "cd >f 2>f2 {d}", ">/dev/null cd {d}",
                "2>/dev/null cd {d}", "pushd 2>>f {d}", "command 2>f cd {d}")

    def test_every_tracker_follows_the_folder(self):
        for form in self.PREFIXED:
            line = form.format(d="/ws/a")
            with self.subTest(line=line):
                infos = g.command_infos(line + "\ncat b")
                self.assertEqual(g.cd_target(infos[0]["core"], "/h"), "/ws/a")
                self.assertEqual(g.track_cwds(infos, "/c", "/ws", "/h")[-1], ["/c", "/ws/a"])
                self.assertEqual(g.own_cwds(infos, "/c", "/ws", "/h")[-1], "/ws/a")
                self.assertEqual(g.lane_paths(infos, "/c", "/ws"), ["/ws/a"])

    def test_plain_forms_keep_their_folder(self):
        for line, folder in (("cd /tmp >/dev/null && git status", "/tmp"), ("cd 2>/dev/null", "/h"), ("cd 2", "2"),
                             ("cd 2026 >/dev/null", "2026"), ("cd - >/dev/null", None), ("echo cd >f x", None),
                             (">f echo cd x", None), ("popd >/dev/null", None)):
            with self.subTest(line=line):
                self.assertEqual(g.cd_target(g.command_infos(line)[0]["core"], "/h"), folder)

    def test_digit_before_a_redirect(self):
        # bash reads `12>` as a file descriptor, zsh (one digit only) as the folder 12: both count.
        for line, cwds in (("cd 12>f\ncat x", ["/c", "/h", "/c/12"]), ("cd 2>f\ncat x", ["/c", "/h"]),
                           ("cd 12 >f\ncat x", ["/c", "/c/12"]), (">f cd 2\ncat x", ["/c", "/c/2"]),
                           ("N=2; cd $N>f\ncat x", ["/c", "/c/2"]),
                           ("cd 2>f /ws/a\ncat x", ["/c", "/ws/a"]), ("cd >f\ncat x", ["/c", "/h"])):
            with self.subTest(line=line):
                self.assertEqual(g.track_cwds(g.command_infos(line), "/c", "/ws", "/h")[-1], cwds)

    def test_sed_in_place_prefixes_write_their_file(self):
        for opt in ("-i", "--i", "--i=.bak", "--in", "--in-", "--in-pl", "--in-place", "--in-place=.bak"):
            with self.subTest(opt=opt):
                self.assertIn("file", g.write_targets(g.command_infos(f"sed {opt} s/a/b/ file")[0]))
        for line in ("sed -n 1,3p file", "sed --quiet 1p file", "sed -- 1p file", "sed --expression=p file"):
            with self.subTest(line=line):
                self.assertEqual(g.write_targets(g.command_infos(line)[0]), [])


if __name__ == "__main__":
    unittest.main()
