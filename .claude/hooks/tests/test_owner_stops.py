import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _harness import HOME, HOOKS_DIR, LANE, PROJECT, build_payload  # noqa: E402

import _ownerstops  # noqa: E402

R = "example-org/acme"
# A made-up main checkout: the tests may run in a worktree, which is itself inside .tmp-session/.
MAIN = HOME + "/projects/example-ws"


def why(command, cwd=MAIN):
    return _ownerstops.reason(command, cwd, MAIN)


def run(key, command, **kw):
    env = {**os.environ, "HOME": HOME, "CLAUDE_PROJECT_DIR": PROJECT}
    proc = subprocess.run([sys.executable, os.path.join(HOOKS_DIR, "ship-guard.py")],
                          input=json.dumps(build_payload(key, command=command, **kw)),
                          capture_output=True, text=True, env=env, timeout=20)
    return proc.returncode, proc.stdout, proc.stderr


class OwnerStopsTest(unittest.TestCase):
    """The stop points of ADR 0003 ask in the main session; daily work does not (ecosys#237)."""

    def setUp(self):
        old = os.environ.get("HOME")
        os.environ["HOME"] = HOME
        self.addCleanup(lambda: os.environ.__setitem__("HOME", old) if old else os.environ.pop("HOME"))

    def asks(self, *commands, contains=None, cwd=MAIN):
        for cmd in commands:
            with self.subTest(cmd=cmd):
                text = why(cmd, cwd)
                self.assertTrue(text, "expected ask")
                self.assertIn("ADR 0003", text)
                if contains:
                    self.assertIn(contains, text)

    def passes(self, *commands, cwd=MAIN):
        for cmd in commands:
            with self.subTest(cmd=cmd):
                self.assertIsNone(why(cmd, cwd))

    # --- the hook's answer
    def test_hook_answers_ask_as_json(self):
        code, out, err = run("main-bash", f"env -u GH_TOKEN gh repo edit {R} --visibility public")
        self.assertEqual((code, err), (0, ""))
        answer = json.loads(out)["hookSpecificOutput"]
        self.assertEqual((answer["hookEventName"], answer["permissionDecision"]), ("PreToolUse", "ask"))
        self.assertIn("visibility", answer["permissionDecisionReason"])

    def test_hook_is_silent_on_daily_work(self):
        self.assertEqual(run("main-bash", "git push -u origin feat/3-x"), (0, "", ""))

    def test_a_block_wins_and_prints_no_ask(self):
        code, out, _ = run("main-bash", f"gh repo delete {R} --yes; gh pr merge 3")
        self.assertEqual((code, out), (2, ""))

    def test_subagents_are_blocked_not_asked(self):
        code, out, _ = run("sub-bash", f"gh repo delete {R} --yes")
        self.assertEqual((code, out), (2, ""))

    def test_main_session_call_into_a_worktree_still_asks(self):
        code, out, _ = run("main-bash", f"git -C {LANE} branch -D feat/3-x")
        self.assertEqual(code, 0)
        self.assertIn('"ask"', out)

    # --- every command form the parser reads
    def test_command_forms(self):
        self.asks(f"gh repo delete {R}", f"env -u GH_TOKEN gh repo delete {R}",
                  f"env -u GH_TOKEN -u GITHUB_TOKEN gh repo delete {R}", f"GH_PAGER= gh repo delete {R}",
                  f"/usr/bin/gh repo delete {R}", f"gh repo -R {R} delete", f"cd /tmp && gh repo delete {R}",
                  f"bash -c 'gh repo delete {R}'", f"timeout 30 gh repo delete {R}", f"echo ok; gh repo delete {R}",
                  f"x=$(gh repo delete {R})", f"if true; then gh repo delete {R}; fi",
                  f"echo {R} | xargs gh repo delete", f"command gh repo delete {R}",
                  f"~/.local/bin/mise exec -- gh repo view {R} && gh repo delete {R}")

    def test_repo_actions(self):
        self.asks(f"gh repo create {R} --private", f"gh repo archive {R}", f"gh repo unarchive {R}",
                  f"gh repo rename -R {R} new", f"gh repo edit {R} --enable-wiki=false", f"gh repo fork {R}",
                  "gh repo deploy-key add key.pub", "gh repo deploy-key delete 3", "gh repo sync --force",
                  f"gh secret set TOKEN -R {R}", f"gh secret delete TOKEN -R {R}", f"gh variable set A -b 1 -R {R}",
                  "gh workflow disable ci.yml", "gh auth refresh -s admin:org", "gh auth login",
                  "gh ssh-key add key.pub")
        self.passes(f"gh repo view {R}", "gh repo list example-org", f"gh repo clone {R}", "gh repo deploy-key list",
                    "gh repo sync", "gh repo set-default", "gh secret list", "gh auth status", "gh repo edit --help",
                    "gh auth switch --user example")

    def test_api_writes(self):
        self.asks(f"gh api -X PATCH repos/{R} -f visibility=public", f"gh api -XDELETE repos/{R}",
                  f"gh api --method=POST repos/{R}/transfer -f new_owner=x", f"gh api repos/{R}/transfer -f new_owner=x",
                  f"gh api -X PUT repos/{R}/actions/permissions -F enabled=true",
                  f"gh api -X PUT repos/{R}/branches/main/protection --input p.json",
                  f"gh api -X POST repos/{R}/rulesets --input r.json", f"gh api -X DELETE repos/{R}/rulesets/1",
                  f"gh api -X PUT repos/{R}/collaborators/x", f"gh api -X POST repos/{R}/hooks --input h.json",
                  f"gh api -X POST repos/{R}/keys -f key=x", f"gh api -X PUT repos/{R}/environments/pypi",
                  "gh api -X PUT orgs/example-org/actions/permissions -f enabled_repositories=all",
                  "gh api orgs/example-org/repos -f name=x", "gh api user/repos -f name=x",
                  f"gh api repos/{R}/generate -f name=x", f"gh api -X DELETE repos/{R}/git/refs/heads/x",
                  f"gh api -X PATCH repos/{R}/git/refs/heads/main -f sha=x -F force=true",
                  f"gh api -X PUT repos/{R}/contents/a.md -f message=x", f"gh api repos/{R}/releases -f tag_name=v1",
                  f"gh api -X PATCH \"https://api.github.com/repos/{R}\" -F archived=true",
                  "gh api -X PATCH \"$URL\" -f x=y", f"gh api -X PATCH /repos/{R}/ -F has_wiki=false",
                  f"gh api -X DELETE repos/{R}/issues/comments/9", f"gh api -X PATCH repos/{R}/../acme")
        self.passes(f"gh api repos/{R}", f"gh api repos/{R}/actions/permissions",
                    f"gh api -X POST repos/{R}/issues -f title=x", f"gh api repos/{R}/issues/3/comments -f body=x",
                    f"gh api -X PATCH repos/{R}/issues/3 -f state=closed", f"gh api repos/{R}/issues/3/sub_issues -F sub_issue_id=1",
                    f"gh api -X PATCH repos/{R}/issues/comments/9 -f body=x",
                    f"gh api -X DELETE repos/{R}/issues/3/labels/bug", f"gh api -X PATCH repos/{R}/pulls/3 -f base=main",
                    f"gh api -X PUT repos/{R}/pulls/3/update-branch", f"gh api repos/{R}/pulls -f title=x -f head=a -f base=main",
                    f"gh api repos/{R}/labels -f name=x", f"gh api -X POST repos/{R}/actions/runs/3/rerun",
                    f"gh api -X POST repos/{R}/actions/workflows/ci.yml/dispatches -f ref=main",
                    'gh api -X POST "repos/$R/issues" -f title=x', "gh api -X GET search/issues -f q=x")

    def test_graphql(self):
        self.asks("gh api graphql -f query='mutation { deleteRepository(input:{repositoryId:\"R\"}) { clientMutationId } }'",
                  "gh api graphql -f query='mutation($i:ID!){ a: updateRepository(input:{repositoryId:$i, visibility:PUBLIC}){clientMutationId} }' -f i=R",
                  "gh api graphql -f query='mutation { addComment(input:{}) {clientMutationId} deleteIssue(input:{issueId:\"I\"}) {clientMutationId} }'",
                  "gh api graphql -f query='mutation { somethingNew }'")
        self.passes("gh api graphql -f query='query { viewer { login } }'",
                    "gh api graphql -f query='mutation($p:ID!){ updateProjectV2ItemFieldValue(input:{projectId:$p}) { clientMutationId } }' -f p=P",
                    "gh api graphql -f query='mutation { addProjectV2ItemById(input: {projectId:\"P\"}) { item { id } } }'")

    def test_curl_to_the_github_api(self):
        self.asks(f"curl -X PATCH https://api.github.com/repos/{R} -d '{{}}'", f"curl -XDELETE https://api.github.com/repos/{R}",
                  f"curl --request DELETE https://api.github.com/repos/{R}", f"curl -d x=1 https://api.github.com/repos/{R}/transfer",
                  f"curl -d@b.json https://api.github.com/repos/{R}/transfer",
                  f"wget --method=DELETE https://api.github.com/repos/{R}")
        self.passes(f"curl -s https://api.github.com/repos/{R}", "curl -X POST https://example.com/x -d a=1",
                    f"curl -X GET https://api.github.com/repos/{R}")

    # --- git
    def test_forced_and_deleting_pushes(self):
        self.asks("git push --force origin main", "git push -f", "git push -fu origin x", "git push --force-with-lease",
                  "git push --force-with-lease=main:abc origin main", "git push --forc origin x",
                  "git push origin +main", "git push origin +a:b", "git -C projects/acme push origin +HEAD:main",
                  "git push --delete origin x", "git push -d origin x", "git push origin :x", "git push --mirror",
                  "git push --prune origin", "env -u GH_TOKEN git push -f", "git push origin \"$REF\"",
                  "git -c remote.origin.push=+refs/heads/main push", "git-push -f origin x", "git send-pack --force x y",
                  "F=--force; git push $F origin x")
        self.passes("git push", "git push -u origin feat/3-x", "git push origin HEAD:refs/heads/feat/3-x",
                    "git push --follow-tags origin main", "git push --tags", "git push -o ci.skip origin x",
                    "git push origin x > \"$LOG\" 2>&1", "git push --dry-run origin x", "B=feat/3-x; git push origin $B",
                    "git log --grep '--force'", "echo git push --force", "git commit -m 'never git push --force'")

    def test_branch_and_file_deletes_in_git(self):
        self.asks("git branch -D x", "git branch -d -f x", "git branch --delete --force x", "git branch -df x",
                  "git update-ref -d refs/heads/x", "git clean -fd", "git -C projects/acme clean -xfd",
                  "git clean --force")
        self.passes("git branch -d x", "git branch --delete x", "git branch -a", "git branch -f x origin/x",
                    "git branch -u origin/dev", "git clean -nd", "git clean -nfd", "git update-ref refs/heads/x abc",
                    f"git -C .tmp-session/wt/s1-lane-a clean -fd")

    def test_forced_branch_delete_asks_only_for_unmerged_work(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as repo:
            def git(*args):
                subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                               check=True, capture_output=True)

            def commit(name, text):
                with open(os.path.join(repo, name), "w", encoding="utf-8") as fh:
                    fh.write(text)
                git("add", name)
                git("commit", "-qm", name)

            git("init", "-qb", "main")
            commit("a.txt", "one\n")
            for branch in ("squashed", "open", "conflict"):
                git("switch", "-qc", branch, "main")
                commit("a.txt" if branch == "conflict" else branch + ".txt", branch + "\n")
            git("switch", "-q", "main")
            git("merge", "--squash", "squashed")
            git("commit", "-qm", "squash")
            commit("a.txt", "two\n")
            git("update-ref", "refs/remotes/origin/main", "main")
            self.passes("git branch -D squashed", "B=squashed; git branch -D $B", "git branch -D gone", cwd=repo)
            self.passes(f"git -C {repo} branch -D squashed")
            self.asks("git branch -D open", "git branch -D squashed open", "git branch -D conflict",
                      "git branch -D \"$B\"", "B=open; git branch -D $B", "for b in $(ls); do git branch -D $b; done",
                      contains="not on the default branch", cwd=repo)
            self.passes("tools/ship/merge 3 && git branch -D open",
                        "tools/ship/merge 3 > m.log; grep -q 'VERDICT: MERGED' m.log && git branch -D open", cwd=repo)
            self.asks("git branch -D open && tools/ship/merge 3", cwd=repo)

    # --- other deletes and public writes
    def test_deletes_and_publishing_with_gh(self):
        self.asks("gh issue delete 3", "gh issue transfer 3 example-org/other", "gh release delete v1", "gh release create v1",
                  "gh release edit v1 --draft=false", "gh release upload v1 a.zip --clobber", "gh run delete 3",
                  "gh project delete 3", "gh project item-delete 3 --id x", "gh project edit 3 --visibility PUBLIC",
                  "gh gist create a.md", "gh pr close 3 --delete-branch", "gh pr close 3 -d",
                  "gh workflow run comments.yml -f mode=reply -f replies='[]'", "gh codespace create")
        self.passes("gh release create v1 a.json --draft", "gh release view v1", "gh pr create --fill", "gh pr close 3",
                    "gh issue close 3", "gh issue create -t x -b y", "gh workflow run comments.yml -f mode=list",
                    "gh workflow run publish.yml -f event=daily", "gh run rerun 3", "gh project item-add 3 --url x",
                    "gh project edit 3 --title x")

    def test_file_deletes(self):
        self.asks("rm -rf private/ops", "rm README.md", f"rm -f {HOME}/notes.md", "rm -rf ~/projects/other",
                  "rm -rf .tmp-session", "rm -rf /tmp", "rm -rf ~/.cache", "rm -rf /mnt/d/Example", "rm -rf \"$DIR\"",
                  "rm -rf .tmp-session/../private", "rm -rf /tmp/$X/../../home", "cd private && rm -rf ops",
                  "rm -rf {private,.tmp-session/x}", "rm -- -x.md", "unlink README.md", "shred -u README.md",
                  "find . -name '*.md' -delete", "find private -type f -exec rm {} +", "find -name x -delete",
                  "ls | xargs rm", "rm -rf ~/.cache/../notes", "sudo rm README.md")
        self.passes("rm -rf .tmp-session/S1/x", "rm -f /tmp/a.log", "rm -rf /tmp/claude-1000/x/*", "rm -rf ~/.cache/tool",
                    "cd .tmp-session/S1 && rm -f a.log", "S=/tmp/x; rm -rf $S/cl", "rm -f /tmp/run-$N.log",
                    "find .tmp-session/S1 -name '*.log' -delete", "find /tmp/x -type f -exec rm {} +",
                    "rm -rf tools/ws/__pycache__", "rm -rf projects/acme/node_modules", "find . -name '*.md'",
                    "git rm README.md", "echo rm -rf private", "rm --help", "grep -r 'rm -rf' docs")

    def test_a_link_out_of_the_scratch_folder_asks(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as base:
            os.symlink(HOME, os.path.join(base, "link"))
            self.asks(f"rm -rf {base}/link/docs")
            self.passes(f"rm {base}/link")


if __name__ == "__main__":
    unittest.main()
