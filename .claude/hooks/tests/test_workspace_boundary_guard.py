"""workspace-boundary-guard: other folders under ~/projects are off limits.

Every path is synthetic and lives under a temporary HOME, so the tests do not
depend on the folders of the machine that runs them.
"""

import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _harness import run_raw  # noqa: E402

HOOK = "workspace-boundary-guard.py"


class WorkspaceBoundaryGuardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="wbg-")
        cls.home = os.path.join(cls.tmp, "home")
        cls.projects = os.path.join(cls.home, "projects")
        cls.ws = os.path.join(cls.projects, "example-ws")
        cls.other = os.path.join(cls.projects, "acme-app")
        cls.lane = os.path.join(cls.ws, ".tmp-session", "wt", "s1-lane-a")
        for d in (os.path.join(cls.ws, "projects", "child"), os.path.join(cls.ws, "private", "ops"),
                  os.path.join(cls.ws, "meta"), cls.lane, os.path.join(cls.other, "src"),
                  os.path.join(cls.home, ".cache"), os.path.join(cls.home, ".local", "bin")):
            os.makedirs(d, exist_ok=True)
        with open(os.path.join(cls.other, "src", "main.py"), "w", encoding="utf-8") as fh:
            fh.write("print('acme')\n")
        # A link inside the workspace that leads to the sibling project.
        os.symlink(cls.other, os.path.join(cls.ws, "link-out"))
        # A link outside ~/projects that leads back into the workspace is fine.
        os.symlink(os.path.join(cls.ws, "projects", "child"), os.path.join(cls.home, "child-ws"))
        # A link in $HOME to a child repo three levels deep: `..` after it climbs from the target.
        os.makedirs(os.path.join(cls.ws, "projects", "robot"), exist_ok=True)
        os.symlink(os.path.join(cls.ws, "projects", "robot"), os.path.join(cls.home, "robot-link"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    # ------------------------------------------------------------ helpers

    def run_guard(self, tool, tool_input, cwd=None, project=None):
        payload = {"session_id": "test", "hook_event_name": "PreToolUse", "tool_name": tool,
                   "tool_input": tool_input, "cwd": cwd or self.ws}
        env = {"HOME": self.home, "CLAUDE_PROJECT_DIR": project or self.ws}
        return run_raw(HOOK, json.dumps(payload), env_extra=env)

    def bash(self, command, **kw):
        return self.run_guard("Bash", {"command": command, "description": "test"}, **kw)

    def assertBlocked(self, result, contains="outside the workspace"):
        code, err = result
        self.assertEqual(code, 2, f"expected a block; stderr={err!r}")
        self.assertIn("workspace-boundary-guard:", err)
        self.assertIn(contains, err)
        return err

    def assertAllowed(self, result):
        code, err = result
        self.assertEqual(code, 0, f"expected pass; stderr={err!r}")

    # ------------------------------------------------------------ file tools

    def test_file_tools_inside_workspace_pass(self):
        for path in (os.path.join(self.ws, "README.md"),
                     os.path.join(self.ws, "projects", "child", "x.py"),
                     os.path.join(self.ws, "private", "ops", "notes.md"),
                     os.path.join(self.ws, "meta", "new-file-not-yet.md"),
                     os.path.join(self.lane, "tools", "x")):
            for tool in ("Read", "Edit", "Write"):
                with self.subTest(tool=tool, path=path):
                    self.assertAllowed(self.run_guard(tool, {"file_path": path}))

    def test_file_tools_on_sibling_project_block(self):
        target = os.path.join(self.other, "src", "main.py")
        for tool in ("Read", "Edit", "Write", "MultiEdit"):
            with self.subTest(tool=tool):
                err = self.assertBlocked(self.run_guard(tool, {"file_path": target}))
                self.assertIn("another project folder under ~/projects", err)
        self.assertBlocked(self.run_guard("NotebookEdit", {"notebook_path": os.path.join(self.other, "n.ipynb")}))

    def test_symlink_from_workspace_to_sibling_blocks(self):
        self.assertBlocked(self.run_guard("Read", {"file_path": os.path.join(self.ws, "link-out", "src", "main.py")}))
        self.assertBlocked(self.bash("cat link-out/src/main.py"))

    def test_allowed_roots_outside_projects(self):
        for path in ("/tmp/wbg-scratch/x.txt", "/mnt/d/course/week3/notes.pdf", "/usr/share/doc/x",
                     "/opt/tool/readme", os.path.join(self.home, ".cache", "x"),
                     os.path.join(self.home, ".local", "bin", "mise"),
                     os.path.join(self.home, ".config", "tool", "config.toml"),
                     os.path.join(self.home, "child-ws", "file.py")):
            with self.subTest(path=path):
                self.assertAllowed(self.run_guard("Read", {"file_path": path}))

    def test_grep_and_glob_tools(self):
        self.assertAllowed(self.run_guard("Grep", {"pattern": "x", "path": os.path.join(self.ws, "projects")}))
        self.assertAllowed(self.run_guard("Grep", {"pattern": "x"}))
        self.assertBlocked(self.run_guard("Grep", {"pattern": "x", "path": self.other}))
        self.assertBlocked(self.run_guard("Grep", {"pattern": "x", "path": self.home}), "would search")
        self.assertBlocked(self.run_guard("Grep", {"pattern": "x", "path": self.projects}), "would search")
        self.assertAllowed(self.run_guard("Glob", {"pattern": "**/*.py"}))
        self.assertBlocked(self.run_guard("Glob", {"pattern": "**/*.py", "path": self.home}), "would search")
        self.assertBlocked(self.run_guard("Glob", {"pattern": "*/src/*.py", "path": self.projects}))
        self.assertBlocked(self.run_guard("Glob", {"pattern": os.path.join(self.projects, "*", "README.md")}))
        self.assertAllowed(self.run_guard("Glob", {"pattern": "*.md", "path": self.home}))

    # ------------------------------------------------------------ bash paths

    def test_bash_sibling_paths_block(self):
        for cmd in (f"cat {self.other}/src/main.py",
                    "cat ~/projects/acme-app/src/main.py",
                    "cat $HOME/projects/acme-app/src/main.py",
                    "cat ../acme-app/src/main.py",
                    "cd ~/projects/acme-app && git status",
                    "ls ~/projects/*",
                    "echo hi > ~/projects/acme-app/x",
                    "docker run -v ~/projects/acme-app:/src img",
                    "python3 -c \"print(open('" + self.other + "/src/main.py').read())\"",
                    f"git -C {self.other} log"):
            with self.subTest(cmd=cmd):
                self.assertBlocked(self.bash(cmd))

    def test_cd_into_projects_then_sibling_names_it(self):
        err = self.assertBlocked(self.bash("cd ~/projects && cat acme-app/src/main.py"))
        self.assertIn(os.path.join(self.other, "src", "main.py"), err)

    def test_cd_behind_a_redirect_is_followed(self):
        for cd in ("cd 2>/dev/null ~/projects", ">/dev/null cd ~/projects", "cd >/dev/null ~/projects 2>&1"):
            with self.subTest(cd=cd):
                self.assertBlocked(self.bash(f"{cd} && cat acme-app/src/main.py"))
        self.assertAllowed(self.bash("cd 2>/dev/null projects/child && cat ../robot/x.py"))
        folder = os.path.join(self.ws, "12")
        os.mkdir(folder)
        self.addCleanup(os.rmdir, folder)
        self.assertBlocked(self.bash("cd 12 >/dev/null && cat ../../acme-app/src/main.py"))

    def test_symlink_then_dotdot_escape_blocks(self):
        # robot-link -> <ws>/projects/robot; three `..` from there reach ~/projects.
        target = "~/robot-link/../../../acme-app/src/main.py"
        self.assertBlocked(self.run_guard("Read", {"file_path": target}))
        self.assertBlocked(self.run_guard("Read", {"file_path": os.path.join(self.home, target[2:])}))
        self.assertBlocked(self.bash("cd ~/robot-link && cat ../../../acme-app/src/main.py"))
        self.assertBlocked(self.bash("cat ~/robot-link/../../../acme-app/src/main.py"))
        # One `..` stays in the workspace.
        self.assertAllowed(self.run_guard("Read", {"file_path": "~/robot-link/../child/x.py"}))
        self.assertAllowed(self.bash("cd ~/robot-link && cat ../child/x.py"))

    def test_cd_chains_pass(self):
        for cmd in ("cd projects && ls && cd .. && git status",
                    "cd projects/child && git pull --ff-only && cd .. && ls",
                    "cd projects/child && git pull --ff-only && cd ../.. && git status",
                    "cd ~/projects && true",
                    "cd ~/projects && ls",
                    "cd /tmp && ls && cd - && git status",
                    "cd projects/child && cat ../robot/x.py",
                    "cd projects/child && cat ../../README.md"):
            with self.subTest(cmd=cmd):
                self.assertAllowed(self.bash(cmd))

    def test_options_are_not_paths_but_their_values_are(self):
        self.assertAllowed(self.bash("git log --stat -n 3"))
        self.assertBlocked(self.bash("tool --input=~/projects/acme-app/x"))

    def test_rg_files_has_no_pattern(self):
        self.assertBlocked(self.bash("rg --files ~"), "would search")
        self.assertBlocked(self.bash("rg --files ~/projects/acme-app"))
        self.assertBlocked(self.bash("rg --files -g '*.py' ~/projects"), "would search")
        self.assertAllowed(self.bash("rg --files projects/child"))
        self.assertAllowed(self.bash("rg --files"))

    def test_glob_walk_skips_slow_roots(self):
        # A deep glob under /usr is judged by its pattern alone, so it passes quickly.
        self.assertAllowed(self.bash("ls /usr/*/*/*/*/*.zz"))
        self.assertAllowed(self.run_guard("Glob", {"pattern": "/proc/*/status"}))

    def test_bad_input_blocks_and_hook_bug_fails_open(self):
        env = {"HOME": self.home, "CLAUDE_PROJECT_DIR": self.ws}
        code, err = run_raw(HOOK, "not json", env_extra=env)
        self.assertEqual(code, 2)
        self.assertIn("not valid JSON", err)
        code, err = run_raw(HOOK, "[1, 2]", env_extra=env)
        self.assertEqual(code, 2)
        # tool_input of the wrong type makes check() raise: the hook allows the call and says so.
        payload = {"tool_name": "Bash", "tool_input": ["cat", "x"], "cwd": self.ws}
        code, err = run_raw(HOOK, json.dumps(payload), env_extra=env)
        self.assertEqual(code, 0, err)
        self.assertIn("guard error", err)
        self.assertIn("allowing the call", err)

    def test_bash_normal_orchestrator_commands_pass(self):
        for cmd in ("git status",
                    "git -C projects/child log --oneline -3",
                    f"git -C {self.ws}/projects/child status",
                    "ls ~/projects",
                    "cat /mnt/d/course/week3/notes.txt",
                    "docker run --rm -v /mnt/d/course:/data -v \"$PWD\":/ws img ls /data",
                    "~/.local/bin/mise exec -- just ci",
                    "ls ~/.cache && cat /tmp/x.log",
                    "cat " + os.path.join(self.home, "child-ws", "file.py"),
                    'git commit -m "docs: never read another project folder under ~/projects/acme-app"',
                    "echo ~/projects/acme-app",
                    "grep -n acme-app CLAUDE.md",
                    "rg 'projects/acme-app' docs"):
            with self.subTest(cmd=cmd):
                self.assertAllowed(self.bash(cmd))

    # ------------------------------------------------------------ bash wide searches

    def test_wide_searches_block(self):
        for cmd in ("find / -name x", "find ~ -name x", "find $HOME -name x", "find /home -name x",
                    "find /home/someone -name x", "find ~/projects -maxdepth 2", "find -L ~ -type f",
                    "rg pattern ~/projects", "rg -i pattern ~", "grep -r foo ~", "grep -Rn foo /",
                    "du -sh ~", "tree ~/projects", "fd x ~", "fd x --search-path ~", "locate x",
                    "cd ~ && find . -name x"):
            with self.subTest(cmd=cmd):
                self.assertBlocked(self.bash(cmd), "would search")

    def test_narrow_searches_pass(self):
        for cmd in ("find . -name x", "find -name x", "find projects/child -type f",
                    "find /usr/share -name x", "find /mnt/d/course -name '*.pdf'",
                    "rg pattern", "rg pattern projects/child", "grep -r foo .", "grep foo README.md",
                    "du -sh .tmp-session", "tree -L 2", "fd x", "find ~/.cache -name x"):
            with self.subTest(cmd=cmd):
                self.assertAllowed(self.bash(cmd))

    # ------------------------------------------------------------ lane worktree

    def test_lane_worktree_has_the_same_root(self):
        # CLAUDE_PROJECT_DIR pointing into a lane worktree still means the workspace root.
        for project in (self.ws, self.lane):
            with self.subTest(project=project):
                self.assertAllowed(self.bash("git status && cat ../../../README.md", cwd=self.lane, project=project))
                self.assertAllowed(self.bash(f"cat {self.ws}/private/ops/notes.md", cwd=self.lane, project=project))
                self.assertAllowed(self.bash("find . -name x", cwd=self.lane, project=project))
                self.assertBlocked(self.bash("cat ../../../../acme-app/src/main.py", cwd=self.lane, project=project))
                self.assertBlocked(self.run_guard("Read", {"file_path": os.path.join(self.other, "x")},
                                                  cwd=self.lane, project=project))

    def test_other_tools_pass(self):
        self.assertAllowed(self.run_guard("WebFetch", {"url": "https://example.com"}))


if __name__ == "__main__":
    unittest.main()
