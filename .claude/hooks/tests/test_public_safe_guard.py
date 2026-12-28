"""public-safe-guard: denylisted terms never go into a public repo.

Every test runs against a synthetic workspace in a temp folder (its own
repos.yaml and git repos) and a synthetic denylist named by
PUBLIC_SAFE_GUARD_DENYLIST. The real local denylist is never read: the
helper refuses to run the hook without the variable.
"""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _harness import HOOKS_DIR, build_payload, run_raw  # noqa: E402

HOOK = "public-safe-guard.py"
TERM = "Acme Widgets"  # synthetic term
NEAR_MISS = "Acme widget"  # one letter short: not a substring of the term
DENYLIST = "# synthetic test denylist\n\nAcme Widgets\n# Example Co\nglobex-internal\n"

MANIFEST = """# synthetic manifest
org: example-org
repos:
  - { name: ecosys,      path: .,                    visibility: public,  area: ecosys, default_branch: main }
  - { name: ops,         path: private/ops,          visibility: private, area: ecosys, default_branch: main }
  - { name: demo-public, path: projects/demo-public, visibility: public,  area: lab,    default_branch: main }
"""

GIT_ID = ["-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false"]


def git(*args):
    subprocess.run(["git", *GIT_ID, *args], check=True, capture_output=True)


class PublicSafeGuardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="psg-")
        root = cls.root = os.path.realpath(os.path.join(cls.tmp, "ws"))
        os.makedirs(root)
        with open(os.path.join(root, "repos.yaml"), "w", encoding="utf-8") as fh:
            fh.write(MANIFEST)
        with open(os.path.join(root, ".gitignore"), "w", encoding="utf-8") as fh:
            fh.write("private/\nprojects/\n.tmp-session/\n")
        git("init", "-q", "-b", "main", root)
        git("-C", root, "commit", "-q", "--allow-empty", "-m", "init")
        for rel in ("private/ops", "projects/demo-public"):
            path = os.path.join(root, rel)
            os.makedirs(path)
            git("init", "-q", "-b", "main", path)
            git("-C", path, "commit", "-q", "--allow-empty", "-m", "init")
        cls.lane = os.path.join(root, ".tmp-session/wt/s1-lane-a")
        cls.ops_lane = os.path.join(root, ".tmp-session/wt/s1-ops")
        git("-C", root, "worktree", "add", "-q", cls.lane, "-b", "feat/1-x")
        git("-C", os.path.join(root, "private/ops"), "worktree", "add", "-q", cls.ops_lane, "-b", "feat/2-y")
        cls.denylist = os.path.join(cls.tmp, "denylist.txt")
        with open(cls.denylist, "w", encoding="utf-8") as fh:
            fh.write(DENYLIST)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    # ------------------------------------------------------------ helpers

    def run_guard(self, key, denylist=None, project=None, **kw):
        kw.setdefault("cwd", self.root)
        payload = build_payload(key, **kw)
        env = {"PUBLIC_SAFE_GUARD_DENYLIST": denylist or self.denylist,
               "CLAUDE_PROJECT_DIR": project or self.root}
        self.assertTrue(env["PUBLIC_SAFE_GUARD_DENYLIST"].startswith(self.tmp), "tests use a synthetic denylist only")
        return run_raw(HOOK, json.dumps(payload), env_extra=env)

    def blocked(self, key, **kw):
        code, err = self.run_guard(key, **kw)
        self.assertEqual(code, 2, f"expected block; stderr={err!r}")
        self.assertIn("public-safe-guard", err)
        self.assertNotIn("acme widgets", err.lower(), "a block must never print the term")
        return err

    def allowed(self, key, **kw):
        code, err = self.run_guard(key, **kw)
        self.assertEqual(code, 0, f"expected pass; stderr={err!r}")
        return err

    def write(self, path, content, key="sub-write", **kw):
        return {"key": key, "tool_name": "Write",
                "tool_input": {"file_path": path, "content": content}, **kw}

    def p(self, rel):
        return os.path.join(self.root, rel)

    # ------------------------------------------------------------ required pair (file tools)

    def test_block_write_term_into_public_repo(self):
        err = self.blocked(**self.write(self.p("docs/notes.md"), f"# Notes\n\nWe met {TERM} today.\n"))
        self.assertIn("docs/notes.md", err)
        self.assertIn("public repo ecosys", err)

    def test_pass_near_miss(self):
        self.allowed(**self.write(self.p("docs/notes.md"), f"# Notes\n\n{NEAR_MISS} and AcmeWidgets.\n"))

    # ------------------------------------------------------------ file tools: edge cases

    def test_block_is_case_insensitive(self):
        self.blocked(**self.write(self.p("docs/notes.md"), "ACME WIDGETS"))

    def test_block_public_child_repo(self):
        err = self.blocked(**self.write(self.p("projects/demo-public/README.md"), TERM))
        self.assertIn("demo-public", err)

    def test_pass_private_repo(self):
        self.allowed(**self.write(self.p("private/ops/notes.md"), TERM))

    def test_pass_gitignored_path_in_public_repo(self):
        self.allowed(**self.write(self.p(".tmp-session/checklist.md"), TERM))

    def test_block_lane_worktree_of_public_repo(self):
        self.blocked(**self.write(os.path.join(self.lane, "docs/notes.md"), TERM))

    def test_pass_lane_worktree_of_private_repo(self):
        self.allowed(**self.write(os.path.join(self.ops_lane, "notes.md"), TERM))

    def test_block_relative_path_against_cwd(self):
        self.blocked(**self.write("docs/notes.md", TERM, key="main-read"))

    def test_block_term_in_file_name_masked(self):
        err = self.blocked(**self.write(self.p(f"docs/{TERM.lower()} notes.md"), "clean text"))
        self.assertIn("***", err)

    def test_block_edit_new_string(self):
        self.blocked("sub-write", tool_name="Edit",
                     tool_input={"file_path": self.p("README.md"), "old_string": "x", "new_string": f"see {TERM}"})

    def test_pass_edit_term_only_in_old_string(self):
        self.allowed("sub-write", tool_name="Edit",
                     tool_input={"file_path": self.p("README.md"), "old_string": TERM, "new_string": "a client"})

    def test_block_multiedit(self):
        self.blocked("sub-write", tool_name="MultiEdit",
                     tool_input={"file_path": self.p("README.md"),
                                 "edits": [{"old_string": "a", "new_string": "b"},
                                           {"old_string": "c", "new_string": TERM.lower()}]})

    def test_block_notebook_edit(self):
        self.blocked("sub-write", tool_name="NotebookEdit",
                     tool_input={"notebook_path": self.p("lab/demo.ipynb"), "new_source": f"print('{TERM}')"})

    def test_comment_lines_are_not_terms(self):
        self.allowed(**self.write(self.p("docs/notes.md"), "Example Co is a synthetic name."))

    def test_second_term(self):
        self.blocked(**self.write(self.p("docs/notes.md"), "host GLOBEX-INTERNAL.example.com"))

    def test_missing_denylist_allows_with_notice(self):
        err = self.allowed(denylist=os.path.join(self.tmp, "absent.txt"),
                           **self.write(self.p("docs/notes.md"), TERM))
        self.assertIn("no local denylist", err)
        self.assertEqual(len(err.strip().splitlines()), 1)

    def test_missing_manifest_counts_every_repo_as_public(self):
        bare = os.path.join(self.tmp, "no-manifest")
        os.makedirs(bare, exist_ok=True)
        git("init", "-q", bare)
        self.blocked(project=bare, cwd=bare, **self.write(os.path.join(bare, "x.md"), TERM))

    def test_missing_manifest_masks_term_in_gh_repo_name(self):
        bare = os.path.join(self.tmp, "no-manifest")
        os.makedirs(bare, exist_ok=True)
        for command in ("gh issue create -R example-org/globex-internal --title x --body y",
                        "gh issue create --repo=example-org/Globex-Internal --title x --body y",
                        "gh api -X POST repos/example-org/globex-internal/issues -f title=x"):
            with self.subTest(command=command):
                err = self.blocked("main-bash", project=bare, cwd=bare, command=command)
                self.assertNotIn("globex-internal", err.lower(), "a block must never print the term")
                self.assertIn("***", err)

    def test_other_tools_pass(self):
        self.allowed("main-read", tool_input={"file_path": self.p("docs/notes.md")})

    # ------------------------------------------------------------ Bash

    def test_block_bash_heredoc_into_public_repo(self):
        self.blocked("main-bash", command=f"cat > docs/x.md <<'EOF'\n{TERM}\nEOF")

    def test_pass_bash_near_miss(self):
        self.allowed("main-bash", command=f"echo '{NEAR_MISS}' > docs/x.md")

    def test_pass_bash_heredoc_into_private_repo(self):
        self.allowed("main-bash", command=f"cat > private/ops/x.md <<'EOF'\n{TERM}\nEOF")

    def test_block_bash_tee_after_cd(self):
        self.blocked("main-bash", command=f"cd projects/demo-public && echo '{TERM}' | tee README.md")

    def test_pass_bash_read_only_mention(self):
        self.allowed("main-bash", command=f"grep -rn '{TERM}' docs")

    def test_pass_bash_rm_of_named_file(self):
        self.allowed("main-bash", command=f"rm 'docs/{TERM.lower()}.md'")

    def test_block_git_commit_message_in_public_repo(self):
        err = self.blocked("main-bash", command=f'git commit -m "docs: add {TERM} page"')
        self.assertIn("git commit", err)

    def test_block_git_commit_in_lane_worktree(self):
        self.blocked("sub-bash", command=f'git -C {self.lane} commit -m "add {TERM}"')

    def test_pass_git_commit_in_private_repo(self):
        self.allowed("main-bash", command=f'git -C private/ops commit -m "notes on {TERM}"')

    def test_block_gh_issue_create_public_repo(self):
        self.blocked("main-bash", command=f'gh issue create -R example-org/demo-public --title "{TERM}" --body x')

    def test_pass_gh_issue_create_private_repo(self):
        self.allowed("main-bash", command=f'gh issue create -R example-org/ops --title "{TERM}" --body x')

    def test_block_gh_pr_create_from_cwd(self):
        self.blocked("main-bash", command=f'gh pr create --title "feat: x" --body "about {TERM}"')

    def test_pass_gh_read_with_term(self):
        self.allowed("main-bash", command=f'gh issue list -R example-org/demo-public --search "{TERM}"')

    def test_block_gh_api_write_to_public_repo(self):
        self.blocked("main-bash", command=f"gh api repos/example-org/demo-public/issues -f title='{TERM}'")

    def test_pass_gh_api_read(self):
        self.allowed("main-bash", command=f"gh api 'repos/example-org/demo-public/issues?q={TERM}'")

    def test_block_graphql_mutation(self):
        self.blocked("main-bash",
                     command=f"gh api graphql -f query='mutation {{ addComment(input: {{body: \"{TERM}\"}}) {{ id }} }}'")

    def test_pass_fd_redirects_to_private_repo(self):
        for redir in ("2>&1", ">&2", "1>&2", "&>/dev/null", "2>/dev/null"):
            with self.subTest(redir=redir):
                self.allowed("main-bash",
                             command=f'gh pr create -R example-org/ops --title "feat: x" --body "about {TERM}" {redir}')

    def test_pass_fd_redirect_in_public_cwd_without_write(self):
        self.allowed("main-bash", command=f"grep -rn '{TERM}' docs 2>&1")

    def test_block_file_redirects_into_public_repo(self):
        for redir in ("> docs/x.md", ">> docs/x.md", "2> docs/x.md", "&> docs/x.md", "2>&1 > docs/x.md"):
            with self.subTest(redir=redir):
                self.blocked("main-bash", command=f"echo '{TERM}' {redir}")

    # ------------------------------------------------------------ Bash: variable paths (ecosys#195)

    def scratch(self):
        path = os.path.join(self.tmp, "scratchpad")  # outside the workspace, not a git repo
        os.makedirs(path, exist_ok=True)
        return path

    def test_pass_variable_scratchpad_path_set_on_the_line(self):
        s = self.scratch()
        for command in (
            f"S={s}; cat > $S/x.md <<EOF\n{TERM}\nEOF\nprintf '%s\\n' '{TERM}' > \"$S/out.txt\"",
            f"S={s}\ncat > \"${{S}}/x.md\" <<'EOF'\n{TERM}\nEOF",
            f"export S={s} && echo '{TERM}' | tee $S/a.md \"$S/b.md\"",
            f"S={s}; cp notes.md \"$S/copy.md\" && echo '{TERM}' >> $S/copy.md",
        ):
            with self.subTest(command=command):
                self.allowed("main-bash", command=command)

    def test_pass_unresolvable_leading_variable_is_not_cwd_relative(self):
        # The folder of these targets is unknown (any absolute path), so the guard
        # does not guess them as relative to the public cwd.
        for target in ('"$TMPDIR/x.md"', "${TMPDIR}/x.md", '"$OUT"', "$(mktemp)", "`mktemp -d`/x.md"):
            with self.subTest(target=target):
                self.allowed("main-bash", command=f"echo '{TERM}' > {target}")
        self.allowed("main-bash", command=f"f=$(mktemp); echo '{TERM}' > \"$f\"")

    def test_block_variable_set_on_the_line_into_public_repo(self):
        for command in (
            f"D=docs; echo '{TERM}' > $D/x.md",
            f"D={self.p('projects/demo-public')}; echo '{TERM}' > \"$D/README.md\"",
            f"D=docs; S={self.scratch()}; echo '{TERM}' | tee \"$S/a.md\" $D/b.md",
            f"D=$(pwd)/docs; echo '{TERM}' > \"$D/x.md\"",
        ):
            with self.subTest(command=command):
                self.blocked("main-bash", command=command)

    def test_block_loop_variable_into_public_repo(self):
        self.blocked("main-bash", command=f"for f in docs/a.md docs/b.md; do echo '{TERM}' > $f; done")

    def test_block_known_leading_expansions_into_public_repo(self):
        for target in ("$PWD/docs/x.md", "${PWD}/docs/x.md", "$CLAUDE_PROJECT_DIR/docs/x.md",
                       "$(pwd)/docs/x.md", "`pwd`/docs/x.md", '"$(git rev-parse --show-toplevel)/docs/x.md"'):
            with self.subTest(target=target):
                self.blocked("main-bash", command=f"echo '{TERM}' > {target}")

    def test_block_literal_folder_with_variable_name(self):
        for target in ("docs/$NAME.md", '"docs/${NAME}.md"', "'$S/x.md'"):
            with self.subTest(target=target):
                self.blocked("main-bash", command=f"echo '{TERM}' > {target}")

    # ------------------------------------------------------------ text files of git and gh (ecosys#239)

    def text_file(self, name, text, folder=None):
        path = os.path.join(folder or self.tmp, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        self.addCleanup(lambda: os.path.exists(path) and os.unlink(path))
        return path

    def text_commands(self, path):
        gh = "-R example-org/ecosys"
        return [
            f"gh pr create {gh} --title x --body-file {path}",
            f"gh pr create {gh} --title x --body-file={path}",
            f"gh pr create {gh} --title x -F {path}",
            f"gh pr create {gh} --title x -dF {path}",
            f"gh pr edit 3 {gh} -F{path}",
            f"gh pr comment 3 {gh} --body-file '{path}'",
            f"gh pr review 3 {gh} -cF {path}",
            f"gh issue create {gh} --title x --body-file {path}",
            f"gh issue comment 3 {gh} -F {path}",
            f"gh release create v1 {gh} --notes-file {path}",
            f"gh release edit v1 {gh} -F {path}",
            f"gh api repos/example-org/ecosys/issues/3/comments -F body=@{path}",
            f"gh api repos/example-org/ecosys/issues/3/comments --field=body=@{path}",
            f"gh api -X POST repos/example-org/ecosys/issues --input {path}",
            f"gh api graphql -F query=@{path}",
            f"gh pr create {gh} --title x --body-file - < {path}",
            f"gh pr create {gh} --title x --body-file /dev/stdin < {path}",
            f"env -u GH_TOKEN gh pr create {gh} --title x --body-file {path}",
            f"B={path}; gh pr create {gh} --title x --body-file \"$B\"",
            f"git commit -F {path}",
            f"git commit -aF {path}",
            f"git commit --file={path}",
            f"git commit --fil {path}",
            f"git -C {self.lane} commit -q -F {path}",
            f"git tag -a v1 -F {path}",
        ]

    def test_block_text_file_with_a_term(self):
        path = self.text_file("body.md", f"# Notes\n\nWe met {TERM.upper()} today.\n")
        for command in self.text_commands(path):
            with self.subTest(command=command):
                err = self.blocked("main-bash", command=command)
                self.assertIn("holds a term from the local denylist", err)
                self.assertNotIn("We met", err)

    def test_pass_text_file_without_a_term(self):
        path = self.text_file("body.md", f"# Notes\n\n{NEAR_MISS}, Example Co and AcmeWidgets.\n\nRefs demo#7\n")
        for command in self.text_commands(path):
            with self.subTest(command=command):
                self.allowed("main-bash", command=command)

    def test_pass_text_file_with_a_term_to_a_private_repo(self):
        path = self.text_file("body.md", TERM)
        for command in (f"gh pr create -R example-org/ops --title x --body-file {path}",
                        f"git -C private/ops commit -F {path}",
                        f"git -C {self.ops_lane} commit -F {path}",
                        "git -C private/ops commit -F /nowhere/msg.txt"):
            with self.subTest(command=command):
                self.allowed("main-bash", command=command)

    def test_block_text_file_the_hook_cannot_read(self):
        binary = os.path.join(self.tmp, "body.bin")
        with open(binary, "wb") as fh:
            fh.write(b"a\0b")
        self.addCleanup(os.unlink, binary)
        clean = self.text_file("clean.md", "fine\n")
        gh = "gh pr create -R example-org/ecosys --title x --body-file"
        for command in (f"{gh} {self.tmp}/absent.md", f"{gh} {self.tmp}", f"{gh} {binary}",
                        f'{gh} "$SOMEWHERE/body.md"', f"{gh} $(mktemp)", f"{gh} <(cat {clean})",
                        f"cat {clean} | {gh} -", f"{gh} -", f"python3 gen.py > {clean}; {gh} {clean}",
                        f"cp other.md {clean} && {gh} {clean}", "git commit -F absent.txt"):
            with self.subTest(command=command):
                err = self.blocked("main-bash", command=command)
                self.assertIn("earlier command", err)

    def test_block_dangling_link_as_text_file(self):
        link = os.path.join(self.tmp, "link.md")
        os.symlink(os.path.join(self.tmp, "nowhere"), link)
        self.addCleanup(os.unlink, link)
        self.blocked("main-bash", command=f"git commit -F {link}")

    def test_masks_a_term_in_the_name_of_the_text_file(self):
        # `m` holds half of the name, so the command text itself has no term and only the text
        # file check can see the name.
        path = self.text_file("globex-internal.md", f"about {TERM}\n")
        command = f"for m in internal; do git commit -F {self.tmp}/globex-$m.md; done"
        self.assertNotIn("globex-internal", command)
        self.assertIn("holds a term", self.blocked("main-bash", command=command))
        # Quotes inside the word hide the name from the check of the command text as well.
        err = self.blocked("main-bash", command=f'git commit -F {self.tmp}/globex-"inter"nal.md')
        self.assertIn("***.md", err)
        self.assertNotIn("globex", err)
        link = os.path.join(self.tmp, "plain.md")
        os.symlink(path, link)
        self.addCleanup(os.unlink, link)
        err = self.blocked("main-bash", command=f"git commit -F {link}")
        self.assertNotIn("globex", err)

    # ------------------------------------------------------------ the folder of a command

    def folder_lines(self, priv, path):
        """Lines that commit or post `path` in the private repo only."""
        return [
            f"R={priv}; git -C $R commit -F {path}",
            f'R={priv}; git -C "$R" commit -F {path}',
            f'P="{os.path.dirname(priv)}"; git -C "$P/ops" commit -F {path}',
            f"cd {priv} && git commit -F {path}",
            f"cd {priv} && git add -A && git commit -F {path} 2>&1 | tail -2",
            f"cd private/ops && gh issue create --title x --body-file {path}",
            f"R={priv}; cd $R && gh issue create --title x --body-file {path}",
            f"cd {priv} && D=$(cd {self.root} && pwd) && git commit -F {path}",
            f"(cd {priv} && git commit -F {path})",
            f"bash -c 'cd {priv} && git commit -F {path}'",
            f"env -C {priv} git commit -F {path}",
            f"env -C {priv} gh issue create --title x -F {path}",
            f"for d in {priv} {self.ops_lane}; do git -C $d commit -F {path}; done",
        ]

    def test_pass_text_file_after_a_move_to_a_private_repo(self):
        path = self.text_file("body.md", TERM)
        for command in self.folder_lines(self.p("private/ops"), path):
            with self.subTest(command=command):
                self.allowed("main-bash", command=command)

    def test_pass_inline_term_after_a_move_to_a_private_repo(self):
        priv = self.p("private/ops")
        for command in (f"R={priv}; git -C $R commit -m '{TERM}'", f"cd {priv} && git commit -m '{TERM}'",
                        f"cd {priv} && gh issue create --title '{TERM}' --body x",
                        f"cd {priv} && echo '{TERM}' > notes.md", f"env -C {priv} git commit -m '{TERM}'"):
            with self.subTest(command=command):
                self.allowed("main-bash", command=command)

    def test_block_when_the_move_to_a_private_repo_may_not_count(self):
        path = self.text_file("body.md", TERM)
        priv = self.p("private/ops")
        moves = (f"cd {priv}; ", f"cd {priv} || true; ", f"(cd {priv}) && ", f"(cd {priv} && ls); ",
                 f"true || cd {priv} && ", f"! cd {priv} && ", f"cd {priv} | cat && ", f"cd {priv} & ",
                 f"cd {priv}\n", f"cat x | cd {priv} && ", f"bash -c 'cd {priv}' && ", f"cd {priv} && ls || ",
                 f"sudo cd {priv} && ", f"cd {priv} && cd - && ")
        for move in moves:
            for tail in (f"git commit -F {path}", f"git commit -m '{TERM}'", f"gh issue create -t x -F {path}"):
                with self.subTest(move=move, tail=tail):
                    self.blocked("main-bash", command=move + tail)

    def test_block_a_folder_the_hook_cannot_work_out(self):
        path = self.text_file("body.md", TERM)
        priv = self.p("private/ops")
        for command in (f'git -C "$SOMEWHERE" commit -F {path}', f'cd "$SOMEWHERE" && git commit -F {path}',
                        f'git -C "{priv}/$SUB" commit -F {path}', f'env -C "$SOMEWHERE" git commit -F {path}',
                        f"R=$(cat where); git -C $R commit -F {path}", f"popd && git commit -F {path}",
                        f"for d in $(ls); do git -C $d commit -F {path}; done",
                        f"for d in {priv}; do git -C $d commit -F {path}; done; for d in x; do ls $d; done"):
            with self.subTest(command=command):
                err = self.blocked("main-bash", cwd=priv, command=command)
                self.assertIn("cannot work out", err)

    def test_unknown_folder_keeps_the_old_one_for_a_written_file(self):
        self.blocked("main-bash", command=f'cd "$SOMEWHERE" && echo \'{TERM}\' > docs/x.md')

    def test_block_a_move_from_a_private_to_a_public_repo(self):
        path = self.text_file("body.md", TERM)
        priv = self.p("private/ops")
        for command in (f"env -C {self.root} git commit -F {path}", f"env --chdir={self.root} git commit -F {path}",
                        f"env -C{self.root} gh issue create -t x -F {path}", f"cd {self.root} && git commit -F {path}",
                        f"cd {self.root}; git commit -F {path}", f"git -C {self.lane} commit -F {path}",
                        f"R={self.root}; git -C $R commit -F {path}", f"eval 'cd {self.root}' && git commit -F {path}",
                        f"for d in {priv} {self.root}; do git -C $d commit -F {path}; done",
                        f"git commit -m x && cd {self.lane} && git commit -F {path}",
                        f"bash <<'E'\ncd {self.root} && git commit -F {path}\nE\n"):
            with self.subTest(command=command):
                self.blocked("main-bash", cwd=priv, command=command)
        self.allowed("main-bash", cwd=priv, command=f"git commit -F {path}")

    def test_here_document_shell_keeps_every_folder(self):
        path = self.text_file("body.md", TERM)
        self.blocked("main-bash", command=f"bash <<'E' && cd private/ops && ls\ngit commit -F {path}\nE")

    # ------------------------------------------------------------ repo names

    def test_block_repo_name_from_a_variable_or_in_capitals(self):
        path = self.text_file("body.md", TERM)
        priv = self.p("private/ops")
        for command in (
                f"for r in ops ecosys; do gh issue create -R example-org/$r -t x -F {path}; done",
                f"for r in $(cat list); do gh issue create -R example-org/$r -t x -F {path}; done",
                f'gh issue create -R "$REPO" -t x -F {path}', f'gh issue create --repo="$REPO" -t x -F {path}',
                f"R=example-org/ecosys; gh issue create -R$R -t x -F {path}",
                f"gh issue create -R example-org/Ecosys -t x -F {path}",
                f"gh api repos/example-org/ECOSYS/issues -F body=@{path}",
                f"for r in ops ecosys; do gh api repos/example-org/$r/issues -F body=@{path}; done",
                f"gh api repos/example-org/$NAME/issues -F body=@{path}",
                f'gh api "$URL" -F body=@{path}', f'gh api "repos/$REPO/issues" -F body=@{path}'):
            with self.subTest(command=command):
                self.blocked("main-bash", cwd=priv, command=command)
        for name in ("{owner}/{repo}", ":owner/:repo"):
            with self.subTest(name=name):
                command = f"gh api repos/{name}/issues -F body=@{path}"
                self.blocked("main-bash", command=command)
                self.allowed("main-bash", cwd=priv, command=command)

    def test_pass_private_repo_name_from_a_variable(self):
        path = self.text_file("body.md", TERM)
        for command in (f"for r in ops; do gh issue create -R example-org/$r -t x -F {path}; done",
                        f"R=example-org/ops; gh issue create -R $R -t x -F {path}",
                        f"gh issue create -R example-org/OPS -t x -F {path}",
                        f"R=ops; gh api repos/example-org/$R/issues -F body=@{path}",
                        f'gh api "orgs/$ORG/teams" -F name=@{path}'):
            with self.subTest(command=command):
                self.allowed("main-bash", command=command)

    # ------------------------------------------------------------ the option tables

    # (command, its options whose value is text): gh 2.103.3 (its `--help`) and git.
    GH_OPTIONS = {
        "pr create": "-a -B -b -H -l -m -p -r -T -t --assignee --base --body --head --label --milestone --project "
                     "--recover --reviewer --template --title --attach",
        "pr new": "-b -t --body --title",
        "pr edit 3": "-B -b -m -t --add-assignee --add-label --add-project --add-reviewer --base --body --milestone "
                     "--remove-assignee --remove-label --remove-project --remove-reviewer --title --attach",
        "pr comment 3": "-b --body --attach", "pr review 3 -c": "-b --body", "pr close 3": "-c --comment",
        "pr reopen 3": "-c --comment", "pr revert 3": "-b -t --body --title",
        "issue create": "-a -b -l -m -p -T -t --assignee --body --label --milestone --project --recover --template "
                        "--title --attach --blocked-by --blocking --parent --type",
        "issue new": "-b -t --body --title",
        "issue edit 3": "-b -m -t --add-assignee --add-label --add-project --body --milestone --remove-assignee "
                        "--remove-label --remove-project --title --attach --parent --type --add-blocked-by "
                        "--add-blocking --add-sub-issue --remove-blocked-by --remove-blocking --remove-sub-issue",
        "issue comment 3": "-b --body --attach",
        "issue close 3": "-c -r --comment --reason --duplicate-of", "issue reopen 3": "-c --comment",
        "release create v1": "-n -t --discussion-category --notes --notes-start-tag --target --title",
        "release new v1": "-n -t --notes --title",
        "release edit v1": "-n -t --discussion-category --notes --tag --target --title",
        "label create x": "-c -d --color --description", "label edit x": "-c -d -n --color --description --name",
        "discussion create": "-b -c -l -t --body --category --label --title",
        "discussion edit 3": "-b -c -t --body --category --title --add-label --remove-label",
        "discussion comment 3": "-b --body",
    }
    GIT_OPTIONS = {
        "commit": "-m -C -c -t --author --date --message --reedit-message --reuse-message --fixup --squash --trailer "
                  "--template --cleanup --pathspec-from-file --auth --mess",
        "commit-tree HEAD:": "-m -p",
        "tag v1": "-m -u --message --cleanup --local-user --contains --no-contains --merged --no-merged --sort "
                  "--points-at --format",
        "notes add": "-m -C -c --message --reedit-message --reuse-message", "notes": "--ref",
        "merge x": "-m -s -X --cleanup --strategy --strategy-option --message --into-name",
    }

    def test_pass_text_that_starts_with_a_dash_in_every_option(self):
        commands = [(f"gh {sub} -R example-org/ecosys", opt) for sub, opts in self.GH_OPTIONS.items()
                    for opt in opts.split()]
        commands += [(f"git {sub}", opt) for sub, opts in self.GIT_OPTIONS.items() for opt in opts.split()]
        self.assert_in_process(
            [f"{base} {opt} '{text}'" for base, opt in commands
             for text in ("- Fixed in #4", "-F x", "--file x", "--body-file", "--field")], blocked=False)

    def test_block_text_file_in_every_subcommand(self):
        path = self.text_file("body.md", TERM)
        subs = [s for s in self.GH_OPTIONS if not s.startswith("label") and "close" not in s and "reopen" not in s]
        self.assert_in_process(
            [f"gh {sub} -R example-org/ecosys {opt} {path}" for sub in subs for opt in ("-F", "--body-file")]
            + [f"gh pr review 3 -R example-org/ecosys --comment -F {path}"]
            + [f"git {sub} {opt}{path}" for sub in ("commit", "commit-tree HEAD:", "tag v1", "notes add", "merge x")
               for opt in ("-F ", "-F", "--file=", "--fil ")]
            + [f"git tag v1 --fi {path}"], blocked=True)

    def test_block_inline_term_in_every_subcommand(self):
        self.assert_in_process([f"gh {sub} -R example-org/ecosys -x '{TERM}'" for sub in self.GH_OPTIONS], blocked=True)

    def assert_in_process(self, commands, blocked):
        """Many commands against check_bash itself, without a new process for each."""
        spec = importlib.util.spec_from_file_location("public_safe_guard", os.path.join(HOOKS_DIR, HOOK))
        guard = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(guard)
        terms = [TERM.casefold()]
        for command in commands:
            with self.subTest(command=command):
                payload = build_payload("main-bash", command=command, cwd=self.root)
                reason = guard.check_bash(payload, terms, self.root, self.root)
                (self.assertIsNotNone if blocked else self.assertIsNone)(reason)

    # ------------------------------------------------------------ what the line shows

    def test_block_here_string_from_a_substitution(self):
        gh = "gh issue comment 3 -R example-org/ecosys -F"
        new = os.path.join(self.tmp, "new.md")
        for command in (f'B=$(cat bad.md); {gh} - <<< "$B"', f'{gh} - <<< "$(cat bad.md)"',
                        f'cat <<< "$(cat bad.md)" > {new}; {gh} {new}'):
            with self.subTest(command=command):
                self.assertIn("cannot", self.blocked("main-bash", command=command))
        for command in (f'B="fine text"; {gh} - <<< "$B"', f"{gh} - <<< 'fine'"):
            with self.subTest(command=command):
                self.allowed("main-bash", command=command)

    def test_block_text_the_line_does_not_show(self):
        clean = self.text_file("clean.md", "fine\n")
        gh = "gh issue comment 3 -R example-org/ecosys -F"
        for writer in ("cat other.md >", 'echo "$(cat other.md)" >', 'printf %s "$(cat other.md)" >',
                       "cat other.md | tee", "tee < other.md", "echo a | cat other.md - >",
                       "echo a | tee < other.md"):
            with self.subTest(writer=writer):
                err = self.blocked("main-bash", command=f"{writer} {clean}; {gh} {clean}")
                self.assertIn("output the hook cannot see", err)

    def test_block_text_file_over_the_size_limit(self):
        big = self.text_file("big.md", "")
        with open(big, "wb") as fh:
            fh.write(b"x" * (5 * 1024 * 1024))
        self.allowed("main-bash", command=f"git commit -F {big}")
        with open(big, "ab") as fh:
            fh.write(b"x")
        self.assertIn("cannot read as a text file", self.blocked("main-bash", command=f"git commit -F {big}"))

    def test_loop_variable_in_the_middle_of_a_path(self):
        gh = "gh issue comment 3 -R example-org/ecosys -F"
        self.text_file("c1.md", "fine\n")
        two = self.text_file("c2.md", "fine\n")
        loop = f"for n in 1 2; do {gh} {self.tmp}/c$n.md; done"
        self.allowed("main-bash", command=loop)
        self.allowed("main-bash", command=f"n=1; {gh} {self.tmp}/c${{n}}.md")
        for glued in (f"--body-file={self.tmp}/c$n.md", f'-F"{self.tmp}/c$n.md"'):
            self.allowed("main-bash", command=f"for n in 1 2; do {gh[:-3]} {glued}; done")
        api = f"gh api repos/example-org/ecosys/issues --input={self.tmp}/c$n.md"
        self.allowed("main-bash", command=f"for n in 1 2; do {api}; done")
        self.assertIn("cannot read", self.blocked("main-bash", command=loop.replace("1 2", "1 9")))
        self.blocked("main-bash", command=loop.replace("1 2", "$(ls)"))
        self.blocked("main-bash", command=f"{loop}; for n in 1; do ls c$n; done")  # which list is not certain
        with open(two, "w", encoding="utf-8") as fh:
            fh.write(TERM)
        self.assertIn("holds a term", self.blocked("main-bash", command=loop))
        self.assertIn("holds a term", self.blocked("main-bash", command=f"for n in 1 2; do {api}; done"))
        self.assertIn("holds a term", self.blocked("main-bash", command=f"n=2; {gh} {self.tmp}/c$n.md"))

    def test_a_variable_counts_with_its_value_at_the_command(self):
        ok = self.text_file("ok.md", "fine\n")
        bad = self.text_file("bad.md", TERM)
        gh = 'gh issue comment 3 -R example-org/ecosys -F "$F"'
        self.allowed("main-bash", command=f"F={ok}; {gh}; F={bad}; wc $F")
        self.blocked("main-bash", command=f"F={bad}; {gh}; F={ok}; {gh}")

    def test_old_text_counts_unless_the_line_surely_replaces_it(self):
        old = self.text_file("old.md", TERM)
        gh = "gh issue comment 3 -R example-org/ecosys -F"
        for command in (f"cat > {old} <<'EOF'\nfine\nEOF\n{gh} {old}", f"echo fine > {old} && {gh} {old}",
                        f"mkdir -p x && echo fine > {old} && {gh} {old}", f"echo fine >| {old}; {gh} {old}",
                        f"echo a > {old}; echo b >> {old}; {gh} {old}"):
            with self.subTest(command=command):
                self.allowed("main-bash", command=command)
        for command in (f"echo fine >> {old}; {gh} {old}", f"{gh} {old}; echo fine > {old}",
                        f"false && echo fine > {old}; {gh} {old}", f"true || echo fine > {old} && {gh} {old}",
                        f"if false; then echo fine > {old}; fi; {gh} {old}", f"echo fine > {old} & {gh} {old}",
                        f"echo fine 2> {old}; {gh} {old}", f"tee -a {old} > {self.tmp}/z.md <<< fine; {gh} {old}", f"echo fine > {old}.new; {gh} {old}",
                        f"(false && echo fine > {old}); {gh} {old}", f"echo fine | tee -a {old}; {gh} {old}"):
            with self.subTest(command=command):
                self.assertIn("holds a term", self.blocked("main-bash", command=command))

    def test_pass_text_that_stands_on_the_line(self):
        new = os.path.join(self.tmp, "new.md")
        gh = "gh pr create -R example-org/ecosys --title x --body-file"
        for command in (f"cat > {new} <<'EOF'\nfine\nEOF\n{gh} {new}", f"echo fine > {new} && {gh} {new}",
                        f"printf 'a\\nb' | tee {new}; {gh} {new}", f"{gh} - <<'EOF'\nfine\nEOF",
                        f"echo fine | {gh} -", f"{gh} - <<< fine", "git commit -F - <<'EOF'\nfix: x\nEOF"):
            with self.subTest(command=command):
                self.allowed("main-bash", command=command)
        self.blocked("main-bash", command=f"cat > {new} <<'EOF'\n{TERM}\nEOF\n{gh} {new}")

    def test_pass_option_values_that_look_like_a_file_option(self):
        for command in ('git commit -m "-F is an option"', 'git commit -am "-F x"', "git commit -SABCDEF12 -m x",
                        'git commit --message "--file x"', 'git commit -m x -- -F', "git commit --fixup HEAD",
                        'gh pr create -R example-org/ecosys --title "-F x" --body "--body-file y"',
                        "gh pr create -R example-org/ecosys -a someone -l F -t x -b y",
                        "gh api repos/example-org/ecosys/issues -f body=@someone -F number=3",
                        "gh pr list -R example-org/ecosys", "git log -F --grep x", "grep -F x README.md"):
            with self.subTest(command=command):
                self.allowed("main-bash", command=command)

    def test_escaped_term_in_a_json_body_file(self):
        body = json.dumps({"body": TERM}).replace("A", "\\u0041")
        path = self.text_file("body.json", body)
        self.blocked("main-bash", command=f"gh api repos/example-org/ecosys/issues --input {path}")

    def test_missing_denylist_reads_no_text_file(self):
        self.allowed("main-bash", denylist=os.path.join(self.tmp, "absent.txt"),
                     command="git commit -F /nowhere/msg.txt")


if __name__ == "__main__":
    unittest.main()
