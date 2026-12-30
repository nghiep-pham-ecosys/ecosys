"""Tests for the shared pre-push hook, ws-clean and the ws-status hygiene and --strict audit.

Synthetic git repos in temp dirs only (bare "remotes" plus clones), synthetic
denylist terms, a fake gitleaks and a fake gh. No network.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from test_ws import ORG, WS_DIR, GitSandbox, git, run

import _auditlib as audit  # noqa: E402
import _hooklib  # noqa: E402
import _prepush  # noqa: E402
import _wslib as ws  # noqa: E402

NOREPLY = "12345+example-user@users.noreply.github.com"
TERM = "acme-hidden-term"  # synthetic denylist term


def exe(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n" + body + "\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


class NoreplyTests(unittest.TestCase):
    def test_noreply_forms(self):
        self.assertTrue(_prepush.is_noreply(NOREPLY))
        self.assertTrue(_prepush.is_noreply("example-user@users.noreply.github.com"))
        self.assertTrue(_prepush.is_noreply("49699333+dependabot[bot]@users.noreply.github.com"))
        self.assertTrue(_prepush.is_noreply("noreply@github.com"))
        self.assertTrue(_prepush.is_noreply("noreply@anthropic.com"))
        self.assertFalse(_prepush.is_noreply("someone@example.com"))
        self.assertFalse(_prepush.is_noreply("x@users.noreply.github.com.example.com"))
        self.assertFalse(_prepush.is_noreply(""))

    def test_parse_updates_skips_blank_lines(self):
        ups = _prepush.parse_updates("\nrefs/heads/a 1111 refs/heads/a 0000\n\n")
        self.assertEqual(len(ups), 1)
        self.assertEqual(ups[0].local_ref, "refs/heads/a")


class PrePushTests(GitSandbox):
    """Real `git push` to a bare remote with the managed hook installed."""

    def setUp(self):
        super().setUp()
        os.environ["GIT_AUTHOR_EMAIL"] = NOREPLY
        os.environ["GIT_COMMITTER_EMAIL"] = NOREPLY
        self.make_remote("alpha")
        self.clone = self.clone_into_ws("alpha")
        self.gitleaks_log = self.tmp / "gitleaks.log"
        self.gitleaks = exe(self.tmp / "bin" / "gitleaks",
                            f'[ "$1" = version ] && exit 0; echo "$@" >> "{self.gitleaks_log}"; exit 0')
        os.environ["WS_GITLEAKS"] = str(self.gitleaks)

    def install(self, visibility: str = "public") -> str:
        note, failed = _hooklib.install_prepush(self.clone, visibility)
        self.assertFalse(failed, note)
        return note

    def commit(self, name: str, text: str, msg: str = "add file") -> str:
        (self.clone / name).write_text(text)
        git(self.clone, "add", name)
        git(self.clone, "commit", "-q", "-m", msg)
        return git(self.clone, "rev-parse", "HEAD")

    def push(self, *refs: str) -> subprocess.CompletedProcess:
        return run(["git", "push", "origin", *(refs or ["HEAD:refs/heads/feat/x"])], cwd=self.clone, check=False)

    def test_clean_push_passes_and_runs_gitleaks_on_the_range(self):
        self.install()
        self.commit("a.txt", "hello\n")
        proc = self.push()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        log = self.gitleaks_log.read_text()
        self.assertIn("git --redact --no-banner -v --log-opts", log)
        self.assertIn("--not --remotes", log)

    def test_second_push_scans_only_the_new_range(self):
        self.install()
        self.commit("a.txt", "one\n")
        self.assertEqual(self.push().returncode, 0)
        old = git(self.clone, "rev-parse", "HEAD")
        new = self.commit("b.txt", "two\n")
        self.assertEqual(self.push().returncode, 0)
        self.assertIn(f"{new} --not {old} --remotes", self.gitleaks_log.read_text().splitlines()[-1])

    def test_refuses_a_non_noreply_author_without_printing_it(self):
        self.install()
        os.environ["GIT_AUTHOR_EMAIL"] = "person@example.com"
        self.commit("a.txt", "hello\n")
        proc = self.push()
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("author e-mail is not a GitHub noreply address", proc.stderr)
        self.assertIn("push refused (e-mail)", proc.stderr)
        self.assertNotIn("person@example.com", proc.stderr)

    def test_refuses_a_denylist_hit_without_printing_the_term(self):
        self.install()
        sha = self.commit("notes.md", f"line\nabout {TERM.upper()} here\n")
        proc = self.push()
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn(f"{sha[:7]}", proc.stderr)
        self.assertIn("notes.md:2", proc.stderr)
        self.assertIn("push refused (denylist)", proc.stderr)
        self.assertNotIn(TERM, proc.stderr.lower())

    def test_refuses_a_term_added_then_removed_inside_the_range(self):
        self.install()
        self.commit("a.txt", f"{TERM}\n")
        self.commit("a.txt", "clean now\n")
        proc = self.push()
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("a.txt:1", proc.stderr)

    def test_refuses_a_term_in_a_commit_message(self):
        self.install()
        self.commit("a.txt", "clean\n", msg=f"docs: mention {TERM}")
        proc = self.push()
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("(commit message):1", proc.stderr)
        self.assertNotIn(TERM, proc.stderr.lower())

    def test_private_repo_skips_the_denylist_but_keeps_gitleaks(self):
        self.install("private")
        self.commit("notes.md", f"{TERM}\n")
        proc = self.push()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(self.gitleaks_log.exists())

    def test_public_push_stops_without_a_usable_denylist(self):
        self.install()
        self.commit("a.txt", "hello\n")
        for problem, ci in (("missing", ""), ("missing", "true"), ("empty", ""), ("unreadable", "")):
            with self.subTest(problem=problem, ci=ci):
                if problem == "missing":
                    self.denylist.unlink(missing_ok=True)
                elif problem == "empty":
                    self.denylist.write_text("# only a comment\n\n")
                else:
                    if os.geteuid() == 0:
                        self.skipTest("root reads every file")
                    self.denylist.chmod(0)
                os.environ["CI"] = ci
                proc = self.push()
                self.assertNotEqual(proc.returncode, 0)
                self.assertIn(f"the local denylist is {problem}", proc.stderr)
                self.assertIn(f"push refused (denylist {problem})", proc.stderr)

    def test_private_push_needs_no_denylist(self):
        self.install("private")
        self.denylist.unlink()
        self.commit("a.txt", "hello\n")
        proc = self.push()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn("denylist", proc.stderr)

    def test_public_push_stops_without_gitleaks(self):
        self.install()
        os.environ["WS_GITLEAKS"] = str(self.tmp / "absent")
        self.commit("a.txt", "hello\n")
        proc = self.push()
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("push refused (gitleaks missing)", proc.stderr)
        self.assertIn("mise install", proc.stderr)

    def test_private_push_without_gitleaks_skips_with_a_hint_and_other_checks_run(self):
        self.install("private")
        os.environ["WS_GITLEAKS"] = str(self.tmp / "absent")
        self.commit("a.txt", "hello\n")
        proc = self.push()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("gitleaks not found; secret scan skipped", proc.stderr)
        self.assertIn("mise install", proc.stderr)
        os.environ["GIT_AUTHOR_EMAIL"] = "person@example.com"
        self.commit("b.txt", "more\n")
        self.assertNotEqual(self.push().returncode, 0)

    def test_gitleaks_that_cannot_run_counts_as_missing(self):
        self.install()
        exe(self.gitleaks, "echo 'No version is set for shim' >&2; exit 1")
        self.commit("a.txt", "hello\n")
        proc = self.push()
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("gitleaks not found", proc.stderr)

    def test_installed_gitleaks_is_used_when_the_shim_has_no_version(self):
        home = self.tmp / "mise-home"
        mise = home / ".local" / "share" / "mise"
        shim = exe(mise / "shims" / "gitleaks", "echo 'No version is set for shim' >&2; exit 1")
        env = {"HOME": str(home), "PATH": f"{shim.parent}:/usr/bin:/bin"}
        with mock.patch.dict(os.environ, env):
            os.environ.pop("WS_GITLEAKS", None)
            with mock.patch.object(_prepush.shutil, "which", return_value=str(shim)):
                self.assertIsNone(_prepush.find_gitleaks())
                real = exe(mise / "installs" / "gitleaks" / "latest" / "gitleaks", "exit 0")
                self.assertEqual(_prepush.find_gitleaks(), str(real))

    def test_gitleaks_finding_refuses(self):
        self.install()
        exe(self.gitleaks, '[ "$1" = version ] && exit 0; echo "Finding: REDACTED"; exit 1')
        self.commit("a.txt", "hello\n")
        proc = self.push()
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("push refused (gitleaks)", proc.stderr)

    def test_existing_pre_push_is_kept_and_chained(self):
        log = self.tmp / "chained.log"
        exe(self.clone / ".git" / "hooks" / "pre-push", f'cat >> "{log}"; echo "args:$1" >> "{log}"; exit 0')
        note = self.install()
        self.assertIn("chains <git dir>/hooks", note)
        self.assertTrue((self.clone / ".git" / "hooks" / "pre-push").exists())
        self.commit("a.txt", "hello\n")
        self.assertEqual(self.push().returncode, 0)
        text = log.read_text()
        self.assertIn("refs/heads/feat/x", text)  # got the same stdin
        self.assertIn("args:origin", text)

    def test_failing_chained_pre_push_still_refuses(self):
        exe(self.clone / ".git" / "hooks" / "pre-push", "exit 3")
        self.install()
        self.commit("a.txt", "hello\n")
        self.assertNotEqual(self.push().returncode, 0)

    def test_other_hooks_of_the_chain_pass_through(self):
        log = self.tmp / "pre-commit.log"
        exe(self.clone / ".git" / "hooks" / "pre-commit", f'echo ran >> "{log}"')
        self.install()
        self.assertTrue((self.clone / ".git" / "ws-hooks" / "pre-commit").exists())
        self.commit("a.txt", "hello\n")
        self.assertEqual(log.read_text().strip(), "ran")

    def test_branch_delete_push_is_not_scanned(self):
        self.install()
        self.commit("a.txt", "hello\n")
        self.assertEqual(self.push().returncode, 0)
        self.gitleaks_log.unlink()
        proc = self.push(":refs/heads/feat/x")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse(self.gitleaks_log.exists())

    def test_install_refuses_a_root_without_the_shared_scan(self):
        empty_root = self.tmp / "empty-root"
        empty_root.mkdir()
        note, failed = _hooklib.install_prepush(self.clone, "public", root=empty_root)
        self.assertTrue(failed)
        self.assertIn("not installed", note)
        self.assertEqual(_hooklib.hook_state(self.clone, "public"), "missing")

    def test_missing_shared_scan_refuses(self):
        fake_root = self.tmp / "moved-root"
        exe(fake_root / "tools" / "ws" / "hooks" / "pre-push", "exit 0")
        note, failed = _hooklib.install_prepush(self.clone, "public", root=fake_root)
        self.assertFalse(failed, note)
        shutil.rmtree(fake_root)  # the root moved after the install
        self.commit("a.txt", "hello\n")
        proc = self.push()
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("shared scan not found", proc.stderr)

    def test_routine_address_is_allowed(self):
        self.install()
        os.environ["GIT_AUTHOR_EMAIL"] = "noreply@anthropic.com"
        os.environ["GIT_COMMITTER_EMAIL"] = "noreply@anthropic.com"
        self.commit("a.txt", "hello\n")
        proc = self.push()
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_history_already_on_another_remote_is_not_rechecked(self):
        # make_remote's first commit has a non-noreply author and is on origin already.
        mirror = self.remotes / "mirror.git"
        run(["git", "init", "--bare", "-q", "-b", "main", str(mirror)])
        git(self.clone, "remote", "add", "mirror", str(mirror))
        self.install()
        proc = run(["git", "push", "mirror", "main"], cwd=self.clone, check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_chained_hook_gets_no_blank_line_when_stdin_is_empty(self):
        log = self.tmp / "bytes.log"
        exe(self.clone / ".git" / "hooks" / "pre-push", f'wc -c > "{log}"')
        self.install()
        shim = self.clone / ".git" / "ws-hooks" / "pre-push"
        proc = subprocess.run([str(shim), "origin", "url"], cwd=self.clone, input="", capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(log.read_text().strip(), "0")

    def test_chain_moves_to_a_githooks_folder_added_after_the_install(self):
        self.install()
        self.assertIn("WS_CHAIN=", (self.clone / ".git/ws-hooks/pre-push").read_text())
        exe(self.clone / ".githooks" / "pre-push", "exit 0")
        git(self.clone, "add", ".githooks")
        git(self.clone, "commit", "-q", "-m", "add hooks")
        self.assertEqual(_hooklib.hook_state(self.clone, "public"), "stale")
        note = self.install()
        self.assertIn("refreshed the shared pre-push (chains .githooks)", note)
        self.assertIn("WS_CHAIN=.githooks", (self.clone / ".git/ws-hooks/pre-push").read_text())
        self.assertEqual(_hooklib.hook_state(self.clone, "public"), "ok")

    def test_hook_works_from_a_worktree(self):
        self.install()
        wt = self.tmp / "wt-a"
        git(self.clone, "worktree", "add", "-q", "-b", "feat/wt", str(wt))
        (wt / "w.txt").write_text(f"{TERM}\n")
        git(wt, "add", "w.txt")
        git(wt, "commit", "-q", "-m", "wt commit")
        proc = run(["git", "push", "origin", "feat/wt"], cwd=wt, check=False)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("w.txt:1", proc.stderr)

    def test_hook_state_ok_missing_stale(self):
        self.assertEqual(_hooklib.hook_state(self.clone, "public"), "missing")
        self.install()
        self.assertEqual(_hooklib.hook_state(self.clone, "public"), "ok")
        self.assertEqual(_hooklib.hook_state(self.clone, "private"), "stale")  # visibility changed
        (self.clone / ".git" / "ws-hooks" / "pre-push").write_text("#!/bin/sh\n")
        self.assertEqual(_hooklib.hook_state(self.clone, "public"), "stale")  # edited by hand
        self.install()
        self.assertEqual(_hooklib.hook_state(self.clone, "public"), "ok")


class HookRootTests(GitSandbox):
    def test_linked_worktree_resolves_to_the_main_worktree(self):
        main = self.tmp / "tools-root"
        main.mkdir()
        git(main, "init", "-q", "-b", "main")
        exe(main / "tools" / "ws" / "hooks" / "pre-push", "exit 0")
        git(main, "add", ".")
        git(main, "commit", "-q", "-m", "tools")
        lane = self.tmp / "lane"
        git(main, "worktree", "add", "-q", "-b", "feat/x", str(lane))
        self.assertEqual(_hooklib.resolve_hook_root(lane), main.resolve())
        self.assertEqual(_hooklib.resolve_hook_root(main), main.resolve())

    def test_default_root_never_points_at_a_linked_worktree(self):
        os.environ.pop("WS_HOOK_ROOT", None)
        root = _hooklib.tools_root()
        git_dir = git(root, "rev-parse", "--absolute-git-dir")
        self.assertEqual(Path(git_dir).resolve(), _hooklib.common_git_dir(root))


class HygieneSandbox(GitSandbox):
    def setUp(self):
        super().setUp()
        self.make_remote("alpha")
        self.clone = self.clone_into_ws("alpha")
        self.r = self.repo("alpha")

    def feature(self, name: str, filename: str, *, push: bool = True) -> str:
        git(self.clone, "checkout", "-q", "-b", name, "origin/main")
        (self.clone / filename).write_text(f"{name}\n")
        git(self.clone, "add", filename)
        git(self.clone, "commit", "-q", "-m", f"work on {name}")
        sha = git(self.clone, "rev-parse", "HEAD")
        if push:
            git(self.clone, "push", "-q", "-u", "origin", name)
        git(self.clone, "checkout", "-q", "main")
        return sha

    def squash_merge_on_remote(self, name: str, *, delete: bool = True) -> None:
        side = self.tmp / f"merge-{name.replace('/', '-')}"
        run(["git", "clone", "-q", str(self.remotes / "alpha.git"), str(side)])
        git(side, "merge", "--squash", "-q", f"origin/{name}")
        git(side, "commit", "-q", "-m", f"squash {name}")
        git(side, "push", "-q", "origin", "main")
        if delete:
            git(side, "push", "-q", "origin", f":{name}")
        git(self.clone, "fetch", "-q", "--prune", "origin")

    def stale(self, **kw):
        return {b.name: b for b in audit.stale_branches(self.clone, "main", **kw)}


class StaleBranchTests(HygieneSandbox):
    def test_squash_merged_and_deleted_branch_is_merged(self):
        self.feature("feat/1-a", "a.txt")
        self.squash_merge_on_remote("feat/1-a")
        b = self.stale()["feat/1-a"]
        self.assertEqual(b.state, "merged")
        self.assertIn("squash-merged", b.reason)

    def test_gone_branch_without_merge_is_gone(self):
        self.feature("feat/2-b", "b.txt")
        git(self.clone, "push", "-q", "origin", ":feat/2-b")
        git(self.clone, "fetch", "-q", "--prune")
        b = self.stale()["feat/2-b"]
        self.assertEqual(b.state, "gone")

    def test_active_and_fresh_branches_are_not_stale(self):
        self.feature("feat/3-c", "c.txt")  # pushed, not merged
        git(self.clone, "branch", "feat/4-fresh", "origin/main")  # fresh, tracks origin/main
        self.feature("feat/5-local", "e.txt", push=False)  # local work, never pushed
        self.assertEqual(self.stale(), {})

    def test_pushed_branch_merged_by_fast_forward_is_merged(self):
        self.feature("feat/6-ff", "f.txt")
        git(self.clone, "push", "-q", "origin", "feat/6-ff:main")
        git(self.clone, "fetch", "-q")
        self.assertEqual(self.stale()["feat/6-ff"].state, "merged")

    def test_merged_pr_tip_from_gh_counts_as_merged(self):
        sha = self.feature("feat/7-g", "g.txt")
        self.assertEqual(self.stale(), {})
        self.assertEqual(self.stale(gh_heads={sha})["feat/7-g"].reason, "its PR is merged")
        self.assertEqual(self.stale(gh_heads=lambda: {sha})["feat/7-g"].state, "merged")

    def test_squash_merged_branch_with_a_later_whitespace_commit_is_not_merged(self):
        self.feature("feat/9-ws", "w.txt")
        self.squash_merge_on_remote("feat/9-ws")
        git(self.clone, "checkout", "-q", "feat/9-ws")
        (self.clone / "w.txt").write_text("feat/9-ws  \n")  # whitespace-only change, not pushed
        git(self.clone, "commit", "-q", "-am", "trailing space")
        git(self.clone, "checkout", "-q", "main")
        b = self.stale()["feat/9-ws"]
        self.assertEqual(b.state, "gone")  # reported, never deleted

    def test_branch_with_a_diff_that_is_not_utf8_is_judged(self):
        for name, merge in (("feat/10-latin", True), ("feat/11-latin", False)):
            git(self.clone, "checkout", "-q", "-b", name, "origin/main")
            (self.clone / f"{name[5:]}.txt").write_bytes(b"45\xb0 " + name.encode() + b"\n")
            git(self.clone, "add", ".")
            git(self.clone, "commit", "-q", "-m", f"work on {name}")
            git(self.clone, "push", "-q", "-u", "origin", name)
            git(self.clone, "checkout", "-q", "main")
            if merge:
                self.squash_merge_on_remote(name)
        stale = self.stale()
        self.assertEqual(stale["feat/10-latin"].state, "merged")
        self.assertNotIn("feat/11-latin", stale)

    def test_merged_pr_lookup_is_limited_to_the_default_branch(self):
        log = self.tmp / "gh.log"
        bindir = self.tmp / "ghbin"
        exe(bindir / "gh", f'echo "$@" > "{log}"; echo "[]"')
        os.environ["PATH"] = f"{bindir}{os.pathsep}{os.environ['PATH']}"
        self.assertEqual(audit.merged_pr_heads(ORG, "alpha", "trunk"), set())
        self.assertIn("--state merged --base trunk", log.read_text())

    def test_keep_branch_config_is_respected(self):
        self.feature("publish-state", "p.txt")
        self.squash_merge_on_remote("publish-state")
        git(self.clone, "config", "--add", "ws.keepBranch", "publish-*")
        self.assertEqual(self.stale(), {})


class CleanTests(HygieneSandbox):
    def clean_cli(self, *extra):
        manifest = self.write_manifest([self.r])
        cmd = [sys.executable, str(WS_DIR / "clean"), "--root", str(self.root), "--manifest", str(manifest),
               "--no-gh", *extra]
        return run(cmd, cwd=self.tmp, check=False)

    def lane(self, name: str, slug: str, filename: str) -> Path:
        wt = self.root / ".tmp-session" / "wt" / slug
        git(self.clone, "worktree", "add", "-q", "-b", name, str(wt), "origin/main")
        (wt / filename).write_text("lane\n")
        git(wt, "add", filename)
        git(wt, "commit", "-q", "-m", f"lane {name}")
        git(self.clone, "push", "-q", "-u", "origin", name)
        return wt

    def test_dry_run_changes_nothing_and_yes_removes_merged_clean_work(self):
        wt = self.lane("feat/1-a", "S1-a", "a.txt")
        self.squash_merge_on_remote("feat/1-a")
        self.feature("feat/2-b", "b.txt")
        self.squash_merge_on_remote("feat/2-b")

        proc = self.clean_cli()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("would remove worktree .tmp-session/wt/S1-a", proc.stdout)
        self.assertIn("would delete branch feat/1-a", proc.stdout)
        self.assertIn("would delete branch feat/2-b", proc.stdout)
        self.assertIn("dry run", proc.stdout)
        self.assertTrue(wt.is_dir())

        proc = self.clean_cli("--yes")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertFalse(wt.exists())
        branches = git(self.clone, "branch", "--format=%(refname:short)").split()
        self.assertEqual(branches, ["main"])

    def test_unmerged_dirty_and_gone_work_is_kept(self):
        unmerged = self.lane("feat/3-c", "S1-c", "c.txt")
        dirty = self.lane("feat/4-d", "S1-d", "d.txt")
        self.squash_merge_on_remote("feat/4-d")
        (dirty / "scratch.txt").write_text("wip\n")
        self.feature("feat/5-e", "e.txt")
        git(self.clone, "push", "-q", "origin", ":feat/5-e")
        git(self.clone, "fetch", "-q", "--prune")

        proc = self.clean_cli("--yes")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue(unmerged.is_dir())
        self.assertTrue(dirty.is_dir())
        self.assertIn("keep .tmp-session/wt/S1-c: branch feat/3-c not merged", proc.stdout)
        self.assertIn("keep .tmp-session/wt/S1-d: dirty", proc.stdout)
        self.assertIn("keep branch feat/5-e: upstream gone", proc.stdout)
        self.assertIn("keep branch feat/4-d: checked out in a worktree", proc.stdout)
        branches = set(git(self.clone, "branch", "--format=%(refname:short)").split())
        self.assertEqual(branches, {"main", "feat/3-c", "feat/4-d", "feat/5-e"})

    def test_never_removes_the_worktree_the_shell_runs_in(self):
        wt = self.lane("feat/6-f", "S1-f", "f.txt")
        self.squash_merge_on_remote("feat/6-f")
        actions = audit.plan_clean(self.root, self.r, self.clone, cwd=wt)
        self.assertTrue(any(a.kind == "keep" and "current session" in a.detail for a in actions), actions)
        self.assertNotIn("remove-worktree", {a.kind for a in actions})

    def test_whitespace_commit_after_squash_merge_survives_clean(self):
        wt = self.lane("feat/9-ws", "S1-ws", "w.txt")
        self.squash_merge_on_remote("feat/9-ws")
        (wt / "w.txt").write_text("lane \n")
        git(wt, "commit", "-q", "-am", "whitespace")
        proc = self.clean_cli("--yes")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue(wt.is_dir())
        self.assertIn("feat/9-ws", git(self.clone, "branch"))

    def test_worktree_with_large_ignored_files_is_kept(self):
        wt = self.lane("feat/10-big", "S1-big", "b.txt")
        self.squash_merge_on_remote("feat/10-big")
        (wt / ".git-info-exclude-test").write_text("")
        (wt / "out").mkdir()
        (wt / "out" / "render.bin").write_bytes(b"x" * 4096)
        git(self.clone, "config", "core.excludesFile", str(self.tmp / "excludes"))
        (self.tmp / "excludes").write_text("out/\n.git-info-exclude-test\n")
        old = audit.IGNORED_LIMIT_BYTES
        audit.IGNORED_LIMIT_BYTES = 1024
        try:
            actions = audit.plan_clean(self.root, self.r, self.clone, cwd=self.tmp)
        finally:
            audit.IGNORED_LIMIT_BYTES = old
        keep = [a for a in actions if a.kind == "keep" and "ignored files" in a.detail]
        self.assertEqual(len(keep), 1, actions)
        self.assertNotIn("remove-worktree", {a.kind for a in actions})

    def test_prunes_a_worktree_whose_folder_is_gone(self):
        wt = self.lane("feat/7-g", "S1-g", "g.txt")
        self.squash_merge_on_remote("feat/7-g")
        shutil.rmtree(wt)
        proc = self.clean_cli("--yes")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("pruned", proc.stdout)
        self.assertIn("deleted branch feat/7-g", proc.stdout)

    def test_branch_moved_after_the_check_is_left_alone(self):
        self.feature("feat/8-h", "h.txt")
        self.squash_merge_on_remote("feat/8-h")
        actions = audit.plan_clean(self.root, self.r, self.clone)
        git(self.clone, "branch", "-f", "feat/8-h", "origin/main")
        audit.apply_clean(self.clone, actions)
        a = [a for a in actions if a.kind == "delete-branch"][0]
        self.assertFalse(a.done)
        self.assertIn("moved", a.error)
        self.assertIn("feat/8-h", git(self.clone, "branch"))


class StatusHygieneTests(HygieneSandbox):
    def status_cli(self, *extra, repos=None):
        manifest = self.write_manifest(repos or [self.r])
        cmd = [sys.executable, str(WS_DIR / "status"), "--root", str(self.root), "--manifest", str(manifest), *extra]
        return run(cmd, check=False)

    def ready(self) -> None:
        ws.ensure_hooks(self.clone, "public")
        git(self.clone, "config", "user.email", NOREPLY)

    def workflow(self, jobs: dict) -> None:
        wf = self.clone / ".github" / "workflows"
        wf.mkdir(parents=True, exist_ok=True)
        lines = ["name: ci", "on: [push]", "jobs:"]
        for job_id, name in jobs.items():
            lines.append(f"  {job_id}:")
            if name:
                lines.append(f"    name: {name}")
            lines += ["    runs-on: ubuntu-24.04", "    steps:", "      - run: echo ok"]
        (wf / "ci.yml").write_text("\n".join(lines) + "\n")
        git(self.clone, "add", ".github")
        git(self.clone, "commit", "-q", "-m", "ci")
        git(self.clone, "push", "-q", "origin", "main")

    def test_notes_and_details_list_hook_branches_and_worktrees(self):
        self.feature("feat/1-a", "a.txt")
        self.squash_merge_on_remote("feat/1-a")
        wt = self.root / ".tmp-session" / "wt" / "S1-b"
        git(self.clone, "worktree", "add", "-q", "-b", "feat/2-b", str(wt), "origin/main")
        (self.root / ".tmp-session" / "wt" / "orphan").mkdir()
        proc = self.status_cli("--no-gh")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("no pre-push hook, 1 merged branch, 1 worktree", proc.stdout)
        self.assertIn("alpha: branch feat/1-a: merged (squash-merged into origin/main)", proc.stdout)
        self.assertIn("alpha: worktree .tmp-session/wt/S1-b [feat/2-b]: not merged, clean", proc.stdout)
        self.assertIn("worktree folder .tmp-session/wt/orphan: not registered in any repo", proc.stdout)

    def test_strict_passes_with_ci_jobs_hook_and_noreply(self):
        self.workflow({"ci-result": None, "title": "pr-title"})
        self.ready()
        proc = self.status_cli("--no-gh", "--strict")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("actions permission not checked (--no-gh)", proc.stderr)
        self.assertNotIn("no CI workflow", proc.stderr)

    def test_strict_fails_on_missing_ci_job_hook_and_email(self):
        self.workflow({"ci-result": None})
        proc = self.status_cli("--no-gh", "--strict")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("CI has no job pr-title", proc.stderr)
        self.assertIn("pre-push hook missing", proc.stderr)
        self.assertIn("user.email is not set", proc.stderr)
        git(self.clone, "config", "user.email", "person@example.com")
        proc = self.status_cli("--no-gh", "--strict")
        self.assertIn("user.email is not a GitHub noreply address", proc.stderr)
        self.assertNotIn("person@example.com", proc.stderr)

    def test_reports_a_missing_or_empty_denylist(self):
        self.workflow({"ci-result": None, "title": "pr-title"})
        self.ready()
        self.assertNotIn("denylist", self.status_cli("--no-gh").stdout)
        self.denylist.write_text("# only a comment\n")
        self.assertIn("denylist: the local denylist is empty", self.status_cli("--no-gh").stdout)
        self.denylist.unlink()
        proc = self.status_cli("--no-gh")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("denylist: the local denylist is missing", proc.stdout)
        proc = self.status_cli("--no-gh", "--strict")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("strict: denylist: the local denylist is missing", proc.stderr)

    def test_no_denylist_note_when_every_repo_is_private(self):
        self.denylist.unlink()
        r = ws.Repo("alpha", "projects/alpha", "private", "lab", "main")
        self.assertNotIn("denylist", self.status_cli("--no-gh", repos=[r]).stdout)

    def test_strict_uses_required_checks_from_the_manifest(self):
        self.workflow({"validate": None})
        self.ready()
        r = ws.Repo("alpha", "projects/alpha", "public", "lab", "main", required_checks=("validate",))
        result = audit.audit_repo(self.root, ORG, r, hook_state="ok", use_gh=False)
        self.assertEqual(result.failures, [])

    def test_strict_accepts_a_single_ci_result_job_when_the_manifest_says_so(self):
        # A private repo whose one CI job also checks the PR title: required_checks [ci-result].
        self.workflow({"ci-result": None})
        ws.ensure_hooks(self.clone, "private")
        git(self.clone, "config", "user.email", NOREPLY)
        r = ws.Repo("alpha", "projects/alpha", "private", "lab", "main", required_checks=("ci-result",))
        proc = self.status_cli("--no-gh", "--strict", repos=[r])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn("CI has no job", proc.stderr)

    def test_no_workflow_and_old_fetch_are_warnings(self):
        self.ready()
        old = time.time() - 30 * 3600
        g = self.clone / ".git"
        for p in [g / "FETCH_HEAD", g / "refs/remotes/origin/main", g / "logs/refs/remotes/origin/main", g / "packed-refs"]:
            if p.exists():
                os.utime(p, (old, old))
        proc = self.status_cli("--no-gh", "--strict")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn("never fetched", proc.stderr)
        self.assertIn("strict-warn: alpha: no CI workflow", proc.stderr)
        self.assertIn("strict-warn: alpha: last fetch 30 h ago", proc.stderr)

    def _fake_gh(self, permissions: dict | None) -> None:
        body = 'case "$1" in\n  api) '
        body += f"echo '{json.dumps(permissions)}' ;;" if permissions is not None else "exit 1 ;;"
        body += "\n  *) echo '[]' ;;\nesac"
        bindir = self.tmp / "ghbin"
        exe(bindir / "gh", body)
        os.environ["PATH"] = f"{bindir}{os.pathsep}{os.environ['PATH']}"

    def test_strict_fails_when_actions_are_disabled(self):
        self.workflow({"ci-result": None, "pr-title": None})
        self.ready()
        self._fake_gh({"enabled": False})
        proc = self.status_cli("--strict")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("GitHub Actions is disabled", proc.stderr)
        self._fake_gh({"enabled": True, "allowed_actions": "selected"})
        self.assertEqual(self.status_cli("--strict").returncode, 0)

    def test_strict_warns_when_gh_api_fails(self):
        self.ready()
        self._fake_gh(None)
        proc = self.status_cli("--strict")
        self.assertIn("actions permission unknown", proc.stderr)


def find_just() -> str | None:
    found = shutil.which("just")
    if found:
        return found
    for cand in (Path.home() / ".local/share/mise/shims/just",):
        if cand.is_file():
            return str(cand)
    return None


@unittest.skipIf(find_just() is None, "just is not installed")
class JustRootGuardTests(GitSandbox):
    def setUp(self):
        super().setUp()
        git(self.root, "init", "-q", "-b", "main")
        shutil.copy(WS_DIR.parents[1] / "justfile", self.root / "justfile")
        # mise needs its config to resolve the shim; copy it when present.
        mise = WS_DIR.parents[1] / ".mise.toml"
        if mise.exists():
            shutil.copy(mise, self.root / ".mise.toml")
        self.child = self.root / "projects" / "child"
        self.child.mkdir(parents=True)
        git(self.child, "init", "-q", "-b", "main")

    def just(self, cwd: Path, *args: str) -> subprocess.CompletedProcess:
        env = dict(os.environ, MISE_TRUSTED_CONFIG_PATHS=str(self.root), MISE_YES="1")
        return subprocess.run([find_just(), *args], cwd=cwd, capture_output=True, text=True, env=env)

    def test_ci_refuses_in_a_child_repo(self):
        proc = self.just(self.child, "ci")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("run this from the workspace root", proc.stderr)

    def test_guard_passes_at_the_root_and_in_a_subfolder(self):
        self.assertEqual(self.just(self.root, "_at-root").returncode, 0)
        (self.root / "docs").mkdir()
        self.assertEqual(self.just(self.root / "docs", "_at-root").returncode, 0)


if __name__ == "__main__":
    unittest.main()
