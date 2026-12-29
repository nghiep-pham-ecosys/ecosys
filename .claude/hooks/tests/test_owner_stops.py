import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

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

    def test_lanes_are_blocked_where_the_main_session_is_asked(self):
        # The forms that no other rule of ship-guard sees for a lane (ecosys#254).
        for cmd in ("rm -rf ~/notes", "rm -rf /mnt/d/Example", "find ~/notes -delete", 'rm -rf "$HOME/notes"', "D=~/notes; rm -rf $D",
                    "git branch -D open", "git update-ref -d refs/heads/x", "bash -c 'rm -rf ~/notes'",
                    f"curl -X DELETE https://api.github.com/repos/{R}"):
            with self.subTest(cmd=cmd), tempfile.TemporaryDirectory(dir="/tmp") as repo:
                subprocess.run(["git", "init", "-qb", "open", repo], check=True, capture_output=True)
                code, out, err = run("sub-bash", cmd, cwd=repo)
                self.assertEqual((code, out), (2, ""))
                self.assertIn("lanes may not do this", err)

    def test_lanes_keep_their_daily_deletes(self):
        for cmd in ("rm -rf build", "rm -f a.log", "find . -name '*.pyc' -delete", "rm -rf /tmp/x/y",
                    "T=$(mktemp -d); rm -rf $T", "rm -rf node_modules", 'rm -rf "$DIR"/x', "ls | xargs rm", "git commit -m 'rm -rf ~/notes'"):
            with self.subTest(cmd=cmd):
                self.assertEqual(run("sub-bash", cmd, cwd=LANE), (0, "", ""))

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

    # --- found by the review of the first version
    def test_gh_aliases_and_option_values(self):
        self.asks(f"gh repo new {R} --public", "gh release new v1", "gh gist new a.md", "gh cs create", "gh cs delete -c x",
                  f"gh repo create {R} --public --description -h", "gh secret set T -b -h", "gh release create v1 -n --help",
                  "gh release create v1 --notes --draft", "gh release create v1 -t -d", "gh release create v1 -d=false",
                  "gh pr close 3 -dc bye", "gh pr close 3 -d=true", "gh alias set x 'repo delete'")
        self.passes("gh release create v1 -dt x", "gh release create v1 -d", "gh pr close 3 -c bye", "gh repo create --help",
                    "gh release create v1 --help")

    def test_workflow_inputs(self):
        api = f"gh api repos/{R}/actions/workflows/c.yml/dispatches"
        self.asks("gh workflow run c.yml -fmode=reply", "gh workflow run c.yml --raw-field=mode=reply",
                  "gh workflow run c.yml -f mode=\"$M\"", "echo '{}' | gh workflow run c.yml --json",
                  f"{api} --input b.json", f"{api} -f ref=main -f 'inputs[mode]=reply'")
        self.passes("gh workflow run c.yml -f mode=list -f note=reply", f"{api} -f ref=main -f 'inputs[mode]=list'")

    def test_graphql_fields_are_read_one_by_one(self):
        def q(text):
            return f"gh api graphql -f query='{text}'"
        self.asks(q("mutation { addComment(input:{}) {x} somethingNew(id:\"I\") {x} }"),
                  q("mutation { addComment(input:{}) {x} deleteIssue( # c\n input:{issueId:\"I\"}) {x} }"),
                  q("mutation { addComment: deleteIssue(input:{}) {x} }"), q("mutation { ...F }"), q("mutation {"),
                  q("query A { x } mutation B { deleteIssue(input:{}) {x} }"))
        self.passes(q("mutation { a: addComment(input:{body:\"} deleteIssue {\"}) @include(if:true) { node { id } } "
                      "b: addComment(input:{}) {x} }"),
                    "gh api graphql -f query='query($b:String!){ x(b:$b) }' -f b='mutation { deleteIssue }'")

    def test_endpoint_edges(self):
        self.asks("gh api -X PATCH repos/example-org/issues -f visibility=public", f"curl -sXDELETE https://api.github.com/repos/{R}",
                  f"curl -sd x=1 https://api.github.com/repos/{R}/transfer")
        self.passes(f"gh api -X PATCH repos/{R}/pulls/comments/9 -f body=x",
                    "curl -sf --data-urlencode q=x -G https://api.github.com/search/issues")

    def test_push_and_ref_edges(self):
        self.asks("git push --m origin", "cat refs | xargs git push origin", "git -c alias.p='push -f' p",
                  "git update-ref --stdin < x", "git branch -D $'a\\0b'")
        self.passes('git push -u origin "$(git branch --show-current)"')

    def test_the_folder_of_a_delete(self):
        self.asks("pushd /tmp/x; popd; rm -rf private/ops", "cd /tmp/x; cd -; rm -rf private/ops", 'cd /tmp/x; cd "$Y"; rm -rf private',
                  "bash -c 'cd /tmp/x'; rm -rf private/ops", "(cd /tmp/x; ls); rm -rf private", "cd /tmp/x; eval 'cd ~/a'; rm -rf b",
                  f"git -C /tmp -C {MAIN} clean -fd", "git --git-dir=/tmp/x/.git --work-tree=. clean -fd",
                  'S=/tmp/x; read S; rm -rf "$S"', "env -C ~/a rm -rf b", "for d in /tmp/a ~/b; do rm -rf $d; done",
                  "S=~/a; cd $S && rm -f a.log", 'T=$(mktemp -d); T=~/a; rm -rf "$T"', "find . -name __pycache__ -o -name docs -delete",
                  "git clean -f -e -n", "rm -rf node_modules/../docs", 'rm -rf "$(mktemp -d -p ~)"')
        self.passes("S=/tmp/x; cd $S && rm -f a.log", "D=/tmp/x; find $D -name a -delete", 'D=/tmp/x; find "$D" -type f -exec rm {} +',
                    "find . -name __pycache__ -exec rm -rf {} +", "rm -rf */node_modules", "(cd /tmp/x; rm -rf a)",
                    "T=$(mktemp -d); cp a $T; rm -rf $T", 'T=$(mktemp); gh pr create -F $T; rm "$T"', "env -C /tmp/a rm -rf b",
                    "for d in /tmp/a /tmp/b; do rm -rf $d; done", 'cd "$Y" && rm -rf /tmp/x/a')

    def test_a_variable_has_every_value_the_line_gives_it(self):
        self.asks("clean() { local d=$1; rm -rf $d; }; clean private/ops", "set -- private/ops; d=$1; rm -rf $d",
                  'clean() { d="$1"; rm -rf "$d"; }; clean ~/notes', "if [ -d a ]; then D=docs; else D=/tmp/x; fi; rm -rf $D",
                  'D=docs; [ -n "$A" ] && D=/tmp/x; rm -rf $D', "S=docs; (S=/tmp/x; ls); rm -rf $S", 'D="/tmp/x docs"; rm -rf $D',
                  "D=/tmp/x; D+=/../../home; rm -rf $D", 'A=/tmp/x; B=$A/../../home; rm -rf "$B"', "for f in $L; do rm $f; done",
                  "R=+main; git push origin $R", 'R="x +main"; git push origin $R', "B=$(cat ref); git push origin $B",
                  "cd /tmp/x &\nrm -rf docs", "cd /tmp/x | cat; rm -rf docs", "X='gh repo delete a/b'; $X")
        self.passes("S=/tmp/x; for f in a b; do rm -f $S/$f; done", "S=/tmp/x; for f in $S/a $S/b; do rm -f $f; done",
                    'for f in /tmp/x/*.log; do rm -f "$f"; done', "for b in feat/a feat/b; do git push -u origin $b; done",
                    'T="$(mktemp -d)"; rm -rf "$T"', "T=$(mktemp -d /tmp/claude-1/s/rev.XXXX); rm -rf $T", "T=$(mktemp -d -p /tmp); rm -rf $T",
                    "F=$(mktemp --suffix=.md); rm -f $F", "bash -c 'S=/tmp/x; rm -rf $S'", 'D=/tmp/x; rm -rf "${D:?}"/a',
                    "M=list; gh workflow run c.yml -f mode=$M", "B=$(git branch --show-current); git push -u origin $B",
                    "for * in a; do ls $x; done", "ls $'a\\0b'")
        go = 'cd "$(git rev-parse --show-toplevel)" && rm -rf '
        with mock.patch.object(_ownerstops, "_git", return_value=MAIN):
            self.passes(go + ".tmp-session/a", cwd=MAIN + "/docs")
            self.asks(go + "docs", cwd="/tmp/x")
        with mock.patch.object(_ownerstops, "_git", return_value=None):
            self.asks(go + "a", cwd="/tmp/x")
        self.asks('cd /tmp/x; rm -rf "$DIR"', 'cd /tmp/x && find "$DIR" -delete', "cd /tmp/x && rm -rf $(cat list)")
        self.passes("W=/tmp/x\npython3 - \"$W\" <<'E'\nimport sys\nW=sys.argv[1]\nE\nrm -rf \"$W/a\"")
        for cmd in ("git push --force origin x", "rm -rf ~/notes"):  # run and then logged with the same text
            log = f"cat >> /tmp/log <<'E'\n{cmd}\nE"
            self.asks(f"ls\n{cmd}\n{log}", f"{log}\n{cmd}", f"{log}\n{cmd}\n{log}", f"cat <<'A' <<'B'\nx\nA\ny\nB\n{cmd}\n{log}")
            self.passes(log, f"ls\n{log}\n{log}")
        self.asks("bash <<'E'\nrm -rf docs\nE", "W=docs\ncat <<'E'\nW=/tmp/x\nE\nrm -rf $W")
        self.passes("cd /tmp/x && rm -rf run-$N", 'cd /tmp/x && rm -rf "$PWD/a"')
        self.asks("cd $'a\\0b'; rm c")

    def test_many_loops_stay_fast(self):
        names = " ".join(f"repo{n}" for n in range(8))
        start = time.monotonic()
        why("; ".join(f"for v{n} in {names}; do cd $v{n}; git pull; cd ..; done" for n in range(5)) + "; rm -rf x")
        self.assertLess(time.monotonic() - start, 3)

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
            self.passes("tools/ship/merge 3 && git branch -D open", "python3 -u tools/ship/merge 3 && git branch -D open",
                        "tools/ship/merge 3 > m.log; grep -q 'VERDICT: MERGED' m.log && git branch -D open", cwd=repo)
            self.asks("git branch -D open && tools/ship/merge 3", "git add tools/ship/merge && git branch -D open",
                      "echo tools/ship/merge; git branch -D open", "tools/ship/merge 3 --dry-run && git branch -D open",
                      "tools/ship/merge --help; git branch -D open", "B=open; [ -n \"$A\" ] && B=gone; git branch -D $B",
                      "git switch -c wip && git commit -am x && git switch main && git branch -D wip",
                      "del() { b=$1; git branch -D $b; }; del open",
                      "git branch | grep x | xargs git branch -D", "git branch -D @{-1}", "git branch -D -", cwd=repo)
            # From another folder: "no such branch" counts only where the folder is certain.
            self.asks(f"git -C /tmp -C {repo} branch -D open", f"cd {repo} && git branch -D open",
                      "cd \"$X\" && git branch -D gone", f"cd $(echo {repo}) && git branch -D open",
                      f"for r in {repo}; do cd $r; git branch -D open; done", f"GIT_DIR={repo}/.git git branch -D open",
                      f"env GIT_DIR={repo}/.git git branch -D open", f"env -C {repo} git branch -D open",
                      f"git --work-tree=/tmp --git-dir={repo}/.git branch -D open", f"D={repo}; git -C $D branch -D open",
                      cwd="/tmp")
            self.passes(f"D={repo}; git -C $D branch -D squashed", f"for r in {repo}; do git -C $r branch -D squashed; done",
                        f"for b in squashed gone; do git -C {repo} branch -D $b; done", cwd="/tmp")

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
