"""ship-guard: a subagent writes in its worktree or in scratch, never in the main checkout (ecosys#238)."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _harness import make_workspace, run_clean  # noqa: E402

REASON = "lanes may not write in the main checkout"


class LaneWritesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        base = os.path.realpath(cls.tmp.name)
        ws = make_workspace(base)
        cls.home, cls.root, cls.lane = ws["home"], ws["ws"], ws["lane"]
        cls.wt = os.path.dirname(cls.lane)
        cls.scratch = os.path.join(base, "scratch")
        for folder in ("docs", "private/vault", "meta/notes", "node_modules", ".tmp-session/S1/lane-a",
                       ".tmp-session/review/topic"):
            os.makedirs(os.path.join(cls.root, folder))
        for folder in (cls.scratch, os.path.join(cls.lane, "docs"), os.path.join(cls.home, ".cache", "uv")):
            os.makedirs(folder)
        os.symlink(os.path.join(cls.root, "docs"), os.path.join(cls.lane, "main-docs"))
        os.symlink(cls.scratch, os.path.join(cls.root, "media"))

    def run_guard(self, tool, tool_input, agent=True, cwd=None):
        payload = {"session_id": "t", "hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input,
                   "cwd": cwd or self.root}
        if agent:
            payload["agent_id"] = "a1"
        code, err, _out = run_clean("ship-guard.py", payload, {"CLAUDE_PROJECT_DIR": self.root, "HOME": self.home})
        return code, err

    def fill(self, text):
        return (text.replace("<main>", self.root).replace("<lane>", self.lane).replace("<wt>", self.wt)
                .replace("<tmp>", self.scratch))

    def blocks(self, *commands, cwd=None):
        for command in commands:
            with self.subTest(blocked=command):
                code, err = self.run_guard("Bash", {"command": self.fill(command)}, cwd=cwd)
                self.assertEqual(code, 2, command)
                self.assertIn(REASON, err)

    def passes(self, *commands, cwd=None):
        for command in commands:
            with self.subTest(passed=command):
                code, err = self.run_guard("Bash", {"command": self.fill(command)}, cwd=cwd)
                self.assertEqual(code, 0, f"{command}\n{err}")

    # ------------------------------------------------------------ file tools

    def file_call(self, tool, path, **kw):
        field = "notebook_path" if tool == "NotebookEdit" else "file_path"
        return self.run_guard(tool, {field: self.fill(path), "content": "x"}, **kw)

    def test_file_tools_block_in_the_main_checkout(self):
        for tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
            with self.subTest(tool=tool):
                code, err = self.file_call(tool, "<main>/docs/a.md")
                self.assertEqual(code, 2)
                self.assertIn(REASON, err)
        for path in ("<main>/projects/acme-pub/a.py", "<main>/private/ops/a.yaml", "<main>/meta/notes/a.md",
                     "docs/a.md", "<main>/.tmp-session/VIEC-HOM-NAY.md", "<main>/.tmp-session/backup/a.md", "<main>/.tmp-session/review",
                     "<main>/.tmp-session/wt/loose.md", "<main>/.tmp-session/S1", "<main>/.tmp-session/Sx/a.md",
                     "<main>/.tmp-session/wt/s1-lane-a/../../../docs/a.md", "<lane>/main-docs/a.md",
                     "<main>/.claude/worktrees/x/a.md"):
            with self.subTest(path=path):
                code, err = self.file_call("Write", path)
                self.assertEqual(code, 2, path)
                self.assertIn(REASON, err)

    def test_the_review_folder_is_open(self):
        for path in ("<main>/.tmp-session/review/a.md", "<main>/.tmp-session/review/topic/a.md"):
            with self.subTest(path=path):
                self.assertEqual(self.file_call("Write", path), (0, ""))
                self.assertEqual(self.run_guard("Bash", {"command": self.fill(f"echo x > {path}; rm {path}")}), (0, ""))

    def test_a_link_is_named_with_its_real_path(self):
        _code, err = self.file_call("Write", "<lane>/main-docs/a.md")
        self.assertIn(f"real path {self.root}/docs/a.md", err)

    def test_file_tools_pass_in_the_worktree_and_scratch(self):
        for path in ("<lane>/docs/a.md", "<lane>/new/deep/a.md", "<tmp>/a.py", "<main>/.tmp-session/S1/lane-a/a.md",
                     "<main>/.tmp-session/S1/draft.md", "/tmp/a.md", "<main>/media/a.md"):
            with self.subTest(path=path):
                code, err = self.file_call("Write", path)
                self.assertEqual(code, 0, err)

    def test_the_main_session_and_reads_are_not_affected(self):
        self.assertEqual(self.file_call("Write", "<main>/docs/a.md", agent=False)[0], 0)
        self.assertEqual(self.run_guard("Bash", {"command": "echo x > docs/a.md"}, agent=False)[0], 0)
        # The main session with its shell in a worktree counts as a lane for ship rules, not for this one.
        self.assertEqual(self.run_guard("Bash", {"command": f"echo x > {self.root}/docs/a.md"}, agent=False,
                                        cwd=self.lane)[0], 0)
        self.assertEqual(self.file_call("Read", "<main>/docs/a.md")[0], 0)
        self.passes("cat <main>/docs/a.md | head -5", "grep -rn x <main>/skills", "git -C <main> log --oneline -5",
                    "sed -n 1,5p <main>/CLAUDE.md", "diff <main>/a <lane>/a", "wc -l < <main>/a.txt")

    # ------------------------------------------------------------ Bash writers

    def test_each_writer_blocks(self):
        self.blocks(
            "echo x > <main>/docs/a.md", "echo x >> docs/a.md", "make 2> <main>/err.log", "make &> <main>/all.log",
            "> <main>/a", "cat > <main>/a.md <<'X'\nhi\nX",
            "ls | tee -a <main>/a.log", "touch -d 2026-01-01 <main>/a", "truncate -s 0 <main>/a",
            "rm -rf <main>/docs", "unlink <main>/a", "shred -u <main>/a",
            "chmod +x <main>/a.sh", "chmod -x <main>/a.sh", "chmod --reference=<lane>/a <main>/a",
            "chown me <main>/a", "cp <lane>/a <main>/docs/", "cp -t <main>/docs <lane>/a",
            "cp --target-directory=<main>/docs <lane>/a", "install -m 644 <lane>/a <main>/a", "install -d <main>/new",
            "install -d <main>/new <lane>/new",
            "ln -s <lane>/a <main>/a", "ln -s <lane>/a", "rsync -a <lane>/ <main>/docs/ --exclude dist",
            "mv <lane>/a <main>/a", "mv <main>/a <lane>/a", "mv -t <lane> <main>/a",
            "sed -i 's/a/b/' <main>/a", "sed -i -e 's/a/b/' <main>/a", "sed -Ei.bak 's/a/b/' <main>/a",
            "perl -pi -e 's/a/b/' <main>/a", "perl -pi fix.pl <main>/a", "dd if=/dev/zero of=<main>/a count=1")

    def test_child_repos_and_the_session_folder_block(self):
        self.blocks("echo x > <main>/projects/acme-pub/a", "echo x > <main>/private/ops/a", "echo x > <main>/meta/a",
                    "echo x > <main>/.git/info/exclude", "echo x >> <main>/.tmp-session/VIEC-HOM-NAY.md",
                    "echo x > <main>/private/wt/x/a", "echo x > <main>/docs/S1/a",
                    "rm -rf <main>/.tmp-session/review", "rm <main>/.tmp-session/backup/a", "rm -rf <main>/.tmp-session/wt",
                    "rm -rf <main>/.tmp-session/*", "rm -rf <main>/.tmp-session/wt/*", "rm -rf <main>")

    def test_the_folder_of_a_command_is_followed(self):
        self.blocks("cd <main>/docs && echo x > a", "cd <lane> && cd <main> && echo x > a",
                    "(cd <lane> && make); echo x > a", "(cd <lane>; make) && touch a", "cd <lane> | cat; echo x > a",
                    "cd <lane>/missing; echo x > a", "if test -d y; then cd <lane>; fi; echo x > a",
                    "env -C <main>/docs touch a", "env -C <lane> make > a.log", "bash -c 'cd <main>; echo x > a'",
                    "cd <lane> & echo x > a", "cd <lane>; cd nowhere || cd <main>; echo x > a")
        self.blocks("echo x > ../../../docs/a", cwd=self.lane)
        self.passes("cd <lane> && echo x > a", "cd <lane>; echo x > a", "cd <lane>\nsed -i 's/a/b/' docs/a",
                    "cd <lane> || exit 1; echo x > a", "cd <lane>; (cd docs; ls > a); echo x > b",
                    "cd <lane>; for i in 1 2; do echo $i > n$i; done; echo x > a",
                    "for i in 1 2; do echo $i; done; cd <lane>; echo x > a",
                    "env -C <lane> touch a", "mkdir -p <lane>/new && cd <lane>/new; echo x > a",
                    "cd \"$(mktemp -d)\" && echo x > a", "T=$(mktemp -d); cd $T; mkdir docs; echo x > docs/a.md")
        self.passes("echo x > docs/a", "make > a.log 2>&1", cwd=self.lane)

    def test_links_are_judged_by_their_real_path(self):
        self.blocks("echo x > <lane>/main-docs/a", "rm <lane>/main-docs/a",
                    "ln -s <main>/docs <lane>/d; echo x > <lane>/d/a", "ln -s <main>/docs <lane>/d && rm <lane>/d/a")
        # The link itself lies in the worktree, or leads out of the main checkout.
        self.passes("rm <lane>/main-docs", "ln -s <main>/node_modules <lane>/node_modules",
                    "ln -sfn <main>/node_modules <lane>/main-docs", "echo x > <main>/media/a")

    def test_variables_loops_and_braces(self):
        self.blocks("R=<main>; echo x > $R/docs/a", "R=<main>; echo x > \"${R}/docs/$NAME.md\"",
                    "for f in <main>/a <lane>/b; do rm $f; done", "rm <main>/{a,b}", "rm {<lane>/a,<main>/b}",
                    "echo x > $CLAUDE_PROJECT_DIR/a", "echo x > ~/projects/example-ws/a",
                    "S=<lane>; echo x > $S/a; S=<main>; echo x > $S/a", "cd <main>; for f in *.md; do sed -i s/a/b/ $f; done",
                    "echo x > <main>/docs/$(date +%F).md", "f(){ echo x > <main>/$1; }; f a")
        self.blocks("rm {a,<main>/b}", cwd=self.lane)
        self.blocks("cd \"$(mktemp -d)\" && echo x > <main>/a")
        self.passes("touch {<lane>/a,<lane>/b}", "touch \"$1\"", "f(){ echo x > $1.log; }; f <tmp>/a",
                    "S=<lane>; echo x > $S/a; S=<main>; cat $S/a")
        self.passes("S=<tmp>; make > $S/out.log 2>&1", "S=<tmp> && make > \"$S/out.log\"",
                    "S=<main>; cat $S/a; S=<lane>; echo x > $S/a", "echo x > $TMPDIR/a", "echo x > \"$(mktemp)\"",
                    "D=$(mktemp -d <tmp>/x-XXXX); echo x > $D/a", "while read f; do rm \"$f\"; done < <tmp>/list",
                    "for f in $(git ls-files docs); do sed -i s/a/b/ $f; done",
                    "f(){ sed -i \"$2\" \"$1\"; }; f <lane>/a s/a/b/",
                    "W=<lane>\npython3 - <<'E'\nimport sys\nW=sys.argv[1]\nE\necho x > $W/a")

    def test_a_command_that_is_logged_with_the_same_text(self):
        self.blocks("ls\nrm -rf <main>/docs\ncat >> <tmp>/log <<'E'\nrm -rf <main>/docs\nE")
        self.passes("ls\ncat >> <tmp>/log <<'E'\nrm -rf <main>/docs\nE")

    def test_everyday_lane_commands_pass(self):
        self.passes(
            "env -C <lane> python3 -m pytest -q", "env -C <lane> uv sync --cache-dir ~/.cache/uv",
            "env -C <lane> uv run pytest -q > <tmp>/t.log 2>&1", "npm --prefix <lane> ci", "rm -rf ~/.cache/uv/x",
            "env -C <lane> ~/.local/bin/mise exec -- just ci > <tmp>/ci.log 2>&1; echo rc=$?",
            "git -C <lane> add -A && git -C <lane> commit -q -F - <<'M'\nfeat: x > y\n\nRefs ecosys#1\nM",
            "git -C <lane> status -sb 2>/dev/null", "git -C <lane> diff > <tmp>/a.patch", "git -C <main> fetch -q origin",
            "cat > <tmp>/edit.py <<'E'\nopen('a', 'w')\nx > y\nE\npython3 <tmp>/edit.py", "mktemp -d <tmp>/x-XXXX",
            "python3 <lane>/tools/x.py --out <tmp>/o.json", "python3 -c 'print(1 > 0)'",
            "cp -r <main>/docs <lane>/docs2", "cp -r <main>/docs/. <lane>/", "cp -t <lane>/docs <main>/a <main>/b",
            "cp <main>/a <lane>", "rsync -a <main>/docs/ <lane>/docs/", "rsync -a <main>/docs example-host:docs",
            "chmod +x <lane>/a.sh", "chmod 644 <lane>/a", "sed -i 's/a/b/; s/c/d/' <lane>/a",
            "sed -i -e 's/a/b/' -e 's/c/d/' <lane>/a", "perl -0pi -e 's/a/b/' <lane>/a", "perl -pi fix.pl <lane>/a", "touch -d yesterday <lane>/a",
            "truncate -s 0 <lane>/a", "find <lane> -name __pycache__ -exec rm -r {} +", "tee <lane>/a < <main>/a",
            "mkdir -p <main>/.tmp-session/S1/new && echo x > <main>/.tmp-session/S1/new/a",
            "rm -rf <main>/.tmp-session/S1/lane-a", "dd if=<main>/a of=<lane>/a", "echo x >&2", "[[ a > b ]] && git -C <lane> status", "echo x > /dev/null")

    def test_a_real_commit_in_a_worktree_passes(self):
        # git writes its index and objects under the main .git folder by itself; the hook sees only the command.
        self.assertTrue(os.path.isfile(os.path.join(self.lane, ".git")))
        self.passes("git -C <lane> commit -q --allow-empty -m 'docs: x'")
        self.passes("git add docs/a.md && git commit -m 'docs: x'", cwd=self.lane)

    def test_known_limits(self):
        # Listed in README "Lane writes": change the list there when one of these starts to block.
        self.passes("git -C <main> checkout -- docs", "python3 -c \"open('<main>/a', 'w')\"", "mkdir <main>/new",
                    "echo x > <wt>/s1-ops/a", "X=1 make -C <main>", "echo x > \"$UNKNOWN/a\"",
                    "find <main>/docs -name '*.bak' -exec rm {} +")

    def test_a_crash_blocks(self):
        code, err = self.run_guard("Bash", {"command": "echo x > '<main>/a\0b'"})
        self.assertEqual(code, 2, err)


if __name__ == "__main__":
    unittest.main()
