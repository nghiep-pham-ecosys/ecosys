"""lane-brief-guard: Test and Checked lines of a lane brief (ecosys#149). Synthetic repos only (Acme, Example Co)."""

import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _harness import HOOKS_DIR, build_payload, run_clean  # noqa: E402

if HOOKS_DIR not in sys.path:
    sys.path.insert(0, HOOKS_DIR)

import _lanebrief as lb  # noqa: E402

HOOK = "lane-brief-guard.py"
JUSTFILE = """# Acme lab commands
set shell := ["bash", "-cu"]
python := "python3"

# List the recipes
default:
    @just --list

test *args: _at-root
    {{python}} -m unittest discover -s tests -p 'test_*.py'

ci: _at-root test

alias t := test

[private]
_at-root:
    @top="$(git -C "{{invocation_directory()}}" rev-parse --show-toplevel)"; echo "$top: not here"
"""
README = """# Example Co docs

Run the checks:

    python3 tools/check --strict
    npm run build
"""
WORKFLOW = """name: ci
on: [pull_request]
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - run: python3 -m pytest -q tests
"""


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


class LaneBriefGuardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="lbg-")
        ws = os.path.join(cls.tmp, "example-ws")
        cls.ws = ws
        write(os.path.join(ws, "repos.yaml"),
              "org: example-org\nrepos:\n"
              "  - { name: ecosys, path: ., visibility: public, area: ecosys, default_branch: main }\n"
              "  - { name: acme-lab, path: projects/acme-lab, visibility: public, area: lab, default_branch: main }\n"
              "  - { name: example-docs, path: projects/example-docs, visibility: public, area: content, "
              "default_branch: main }\n"
              "  - { name: acme-site, path: projects/acme-site, visibility: public, area: content, "
              "default_branch: main }\n"
              "  - { name: example-studio, path: projects/example-studio, visibility: public, area: lab, "
              "default_branch: main }\n")
        os.makedirs(os.path.join(ws, ".git"))
        # acme-lab: a justfile repo. Its lane worktree is a copy with a .git file.
        acme = os.path.join(ws, "projects", "acme-lab")
        os.makedirs(os.path.join(acme, ".git"))
        write(os.path.join(acme, "justfile"), JUSTFILE)
        write(os.path.join(acme, "README.md"), "# Acme lab\n\nRun `just ci`.\n")
        cls.acme_wt = os.path.join(ws, ".tmp-session", "wt", "s1-acme")
        shutil.copytree(acme, cls.acme_wt, ignore=shutil.ignore_patterns(".git"))
        write(os.path.join(cls.acme_wt, ".git"), "gitdir: " + os.path.join(acme, ".git", "worktrees", "s1-acme"))
        # example-docs: no justfile; README, CI workflow and package.json.
        docs = os.path.join(ws, "projects", "example-docs")
        os.makedirs(os.path.join(docs, ".git"))
        write(os.path.join(docs, "README.md"), README)
        write(os.path.join(docs, ".github", "workflows", "ci.yml"), WORKFLOW)
        write(os.path.join(docs, "package.json"), json.dumps({"scripts": {"build": "astro build", "lint": "x"}}))
        cls.docs = docs
        # acme-site: package.json only in the blog/ subfolder (no root package.json).
        site = os.path.join(ws, "projects", "acme-site")
        os.makedirs(os.path.join(site, ".git"))
        write(os.path.join(site, "README.md"), "# Acme site\n")
        write(os.path.join(site, "blog", "package.json"), json.dumps({"scripts": {"build": "astro build"}}))
        cls.site = site
        # example-studio: a plain justfile with no folder check.
        studio = os.path.join(ws, "projects", "example-studio")
        os.makedirs(os.path.join(studio, ".git"))
        write(os.path.join(studio, "justfile"), "ci:\n    python3 -m unittest\n")
        cls.studio = studio
        cls.new_wt = os.path.join(ws, ".tmp-session", "wt", "s1-not-yet")  # never created

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    # ------------------------------------------------------------ helpers

    def brief(self, test, repo="acme-lab", worktree=None, branch="feat/7-widget", checked=True, extra=""):
        wt = worktree if worktree is not None else self.acme_wt
        lines = [f"Task: {repo}#7: feat: widget. Do ONLY this task.", "Goal: add a widget.",
                 f"Worktree: {wt} · Branch: {branch} from origin/main"]
        if checked:
            lines.append("Checked: `git log --oneline -20` and grep for widget: not there yet")
        if test is not None:
            lines.append(f"Test: {test}")
        lines.append("Ending: commit `feat: widget` with body `Refs acme-lab#7`; do NOT push")
        return "\n".join(lines) + extra

    def run_agent(self, prompt, agent_type="general-purpose", tool="Agent"):
        payload = {"session_id": "t", "hook_event_name": "PreToolUse", "tool_name": tool, "cwd": self.ws,
                   "tool_input": {"description": "lane", "prompt": prompt, "subagent_type": agent_type}}
        return run_clean(HOOK, payload, {"HOME": os.path.join(self.tmp, "home")})

    def assertPass(self, prompt, quiet=True, **kw):
        code, err, out = self.run_agent(prompt, **kw)
        self.assertEqual(code, 0, err)
        if quiet:
            self.assertEqual(out.strip(), "", err)
        return err, out

    def assertRefused(self, prompt, *contains, **kw):
        code, err, _ = self.run_agent(prompt, **kw)
        self.assertEqual(code, 2, err)
        self.assertIn("lane-brief-guard:", err)
        for c in contains:
            self.assertIn(c, err)
        return err

    # ------------------------------------------------------------ pass cases

    def test_just_recipe_with_env_c_passes(self):
        for test in (f"`env -C {self.acme_wt} ~/.local/bin/mise exec -- just ci`",
                     f"`env -C {self.acme_wt} just test`", f"`env -C {self.acme_wt} just t`",
                     f"`cd {self.acme_wt} && just ci 2>&1 | tail -5`",
                     f"`env -C {self.acme_wt} timeout 600 just ci`", f"`env -C {self.acme_wt} just`"):
            with self.subTest(test=test):
                self.assertPass(self.brief(test))

    def test_readme_ci_and_package_commands_pass(self):
        wt = self.docs  # no worktree yet: the repo from repos.yaml is checked
        for test in (f"`env -C {wt} python3 tools/check --strict`", f"`env -C {wt} python3 -m pytest -q tests`",
                     f"`env -C {wt} npm run build`", f"`env -C {wt} pnpm lint`",
                     f"`cd {wt} && python3 {wt}/tools/check --strict`"):
            with self.subTest(test=test):
                self.assertPass(self.brief(test, repo="example-docs", worktree=wt + "-missing-wt"))

    def test_not_a_lane_brief_passes_untouched(self):
        for prompt in ("Review the diff of acme-lab#7.", "Task: tidy the README\nGoal: shorter",
                       "Worktree: /tmp/x\nTest: `just nothing`", "Task: acme-lab#7: x (no worktree line)\n"
                       "Test: `just nothing`", ""):
            with self.subTest(prompt=prompt):
                self.assertPass(prompt)

    def test_task_and_worktree_without_ending_is_not_a_brief(self):
        prompt = f"Task: acme-lab#7: x\nWorktree: {self.acme_wt}\nTest: `just nothing`"
        self.assertPass(prompt)
        self.assertPass(prompt + "\nEnding: return a short summary")  # no "do not push": not the template

    def test_brief_quoted_in_a_code_fence_passes(self):
        bad = self.brief("`just nothing`", checked=False)
        self.assertPass("Here is the template for review:\n```markdown\n" + bad + "\n```\nComment on it.")
        self.assertPass("~~~\n" + bad + "\n~~~")

    def test_bullet_test_line_does_not_count(self):
        good = f"`env -C {self.acme_wt} just ci`"
        done_when = "\nDone when:\n- Test: `just nothing` names a missing recipe\n  Test: `just nothing`\n"
        self.assertPass(self.brief(good, extra=done_when))
        # Only the bullet: the brief has no Test line.
        self.assertRefused(self.brief(None, extra=done_when), "no `Test:` line")
        self.assertRefused(self.brief(None, extra="\n- Checked: git log and grep: nothing"), "no `Test:` line")

    def test_read_only_agent_types_pass(self):
        bad = self.brief("`just nothing`", checked=False)
        for t in ("reviewer-correctness", "reviewer-privacy", "Explore", "Plan", "claude-code-guide", "web-fetch"):
            with self.subTest(agent_type=t):
                self.assertPass(bad, agent_type=t)

    def test_other_tools_pass(self):
        code, err, out = run_clean(HOOK, {"tool_name": "Bash", "tool_input": {"command": "just nothing"},
                                          "cwd": self.ws})
        self.assertEqual((code, out.strip()), (0, ""), err)

    def test_docs_lane_needs_no_checked_line(self):
        for branch in ("docs/7-widget", "chore/7-widget", "test/7-widget"):
            with self.subTest(branch=branch):
                self.assertPass(self.brief(f"`env -C {self.acme_wt} just ci`", branch=branch, checked=False))

    # ------------------------------------------------------------ refuse cases

    def test_missing_just_recipe_refused(self):
        err = self.assertRefused(self.brief(f"`env -C {self.acme_wt} just lint`"), "`lint`", "does not define",
                                 "ci, default, t, test")
        self.assertNotIn("_at-root", err.split("recipes:")[1])

    def test_just_in_a_repo_without_justfile_refused(self):
        self.assertRefused(self.brief(f"`env -C {self.docs} just ci`", repo="example-docs", worktree=self.docs),
                           "has no justfile")

    def test_justfile_option_form_refused_where_the_root_check_runs(self):
        self.assertRefused(self.brief(f"`just --justfile {self.acme_wt}/justfile --working-directory "
                                      f"{self.acme_wt} ci`"), "env -C <worktree>")

    def test_command_not_in_repo_warns(self):
        # The lesson's case: unittest flags written from memory. The hook cannot be sure a command that no README
        # or CI holds is wrong, so it warns and lets the lane start.
        err, out = self.assertPass(self.brief(f"`cd {self.docs} && python3 -m unittest discover -s {self.docs}/tests "
                                              f"-t {self.docs}`", repo="example-docs", worktree=self.docs), quiet=False)
        self.assertIn("is not in", json.loads(out)["systemMessage"])

    def test_missing_package_script_refused(self):
        # npm and `<tool> run` forms are certain.
        for test in (f"`env -C {self.docs} npm run test`", f"`npm --prefix {self.docs} run test`",
                     f"`pnpm -C {self.docs} run test`", f"`env -C {self.docs} yarn run test`"):
            with self.subTest(test=test):
                self.assertRefused(self.brief(test, repo="example-docs", worktree=self.docs), "`test`",
                                   "package.json")

    def test_bare_tool_name_only_warns(self):
        # `pnpm <name>`, `yarn <name>`, `bun <name>` may run a binary; `bun test` is bun's own runner.
        for test in (f"`pnpm -C {self.docs} vitest`", f"`env -C {self.docs} yarn jest`",
                     f"`env -C {self.docs} bun test`"):
            with self.subTest(test=test):
                err, out = self.assertPass(self.brief(test, repo="example-docs", worktree=self.docs), quiet=False)
                self.assertIn("only a warning", out)

    def test_package_manager_option_values_are_skipped(self):
        for test in (f"`pnpm --dir {self.docs} build`", f"`pnpm -C {self.docs} lint`",
                     f"`npm --prefix {self.docs} run build`", f"`yarn --cwd {self.docs} build`",
                     f"`pnpm --dir={self.docs} run lint`"):
            with self.subTest(test=test):
                self.assertPass(self.brief(test, repo="example-docs", worktree=self.docs))

    def test_workspace_options_and_no_package_json_warn(self):
        for test, note in ((f"`pnpm --filter=web --dir={self.docs} run nothing`", "workspace"),
                           (f"`env -C {self.acme_wt} npm run build`", "no package.json")):
            with self.subTest(test=test):
                repo, wt = ("example-docs", self.docs) if "docs" in test else ("acme-lab", self.acme_wt)
                err, out = self.assertPass(self.brief(test, repo=repo, worktree=wt), quiet=False)
                self.assertIn(note, out)

    def test_package_json_found_from_the_run_folder(self):
        # The lab-to-prod and site layouts: package.json in a subfolder, reached by env -C, cd or --prefix.
        site, wt = self.site, self.new_wt
        for test in (f"`env -C {site}/blog npm run build`", f"`env -C {site} npm --prefix blog run build`",
                     f"`cd {site}/blog && pnpm build`", f"`pnpm -C {site}/blog run build`",
                     f"`env -C {wt}/blog npm run build`"):
            with self.subTest(test=test):
                self.assertPass(self.brief(test, repo="acme-site", worktree=wt))
        self.assertRefused(self.brief(f"`env -C {site}/blog npm run lint`", repo="acme-site", worktree=wt),
                           "`lint`", "blog/package.json")

    def test_explicit_justfile_in_a_worktree_not_yet_made(self):
        wt = self.new_wt
        form = f"`just --justfile {wt}/justfile --working-directory {wt} ci`"
        self.assertPass(self.brief(form, repo="example-studio", worktree=wt))
        self.assertRefused(self.brief(form, repo="acme-lab", worktree=wt), "env -C <worktree>")
        self.assertRefused(self.brief(f"`just --justfile {wt}/justfile --working-directory {wt} lint`",
                                      repo="example-studio", worktree=wt), "`lint`")

    def test_timeout_option_values_are_skipped(self):
        self.assertPass(self.brief(f"`env -C {self.acme_wt} timeout -s KILL -k 5 600 just ci`"))
        self.assertRefused(self.brief(f"`env -C {self.acme_wt} timeout --signal KILL 600 just lint`"), "`lint`")

    def test_fragments_that_are_not_commands_are_skipped(self):
        for test in (f"`env -C {self.acme_wt} just ci` with `--strict` on", f"`env -C {self.acme_wt} just ci` and "
                     "`tests/test_widget.py` stays green"):
            with self.subTest(test=test):
                self.assertPass(self.brief(test))
        err, out = self.assertPass(self.brief("run each figure script; count the words"), quiet=False)
        self.assertIn("names no command", out)

    def test_missing_test_line_refused(self):
        self.assertRefused(self.brief(None), "no `Test:` line")

    def test_build_brief_without_checked_refused(self):
        test = f"`env -C {self.acme_wt} just ci`"
        for branch in ("feat/7-widget", "fix/7-widget"):
            with self.subTest(branch=branch):
                self.assertRefused(self.brief(test, branch=branch, checked=False), "`Checked:` line",
                                   "Check the repo before building")
        self.assertRefused(self.brief(test, checked=False, extra="\nChecked: yes"), "got `yes`")

    def test_build_type_from_the_commit_when_no_branch(self):
        prompt = self.brief(f"`env -C {self.acme_wt} just ci`", checked=False).replace(" · Branch: feat/7-widget "
                                                                                        "from origin/main", "")
        self.assertRefused(prompt, "`Checked:` line")

    def test_lane_agent_type_is_checked(self):
        # `lane` (.claude/agents/lane.md, ecosys#184) is a code lane, never a read-only type.
        self.assertFalse(lb.is_read_only("lane"))
        self.assertRefused(self.brief(None), "no `Test:` line", agent_type="lane")
        self.assertRefused(self.brief(f"`env -C {self.acme_wt} just ci`", checked=False), "`Checked:` line",
                           agent_type="lane")

    def test_task_tool_name_is_checked_too(self):
        self.assertRefused(self.brief(f"`env -C {self.acme_wt} just lint`"), "`lint`", tool="Task")

    # ------------------------------------------------------------ warnings

    def test_no_folder_warns(self):
        err, out = self.assertPass(self.brief("just ci (in the target repo)"), quiet=False)
        self.assertIn("names no folder", json.loads(out)["systemMessage"])

    def test_redirect_in_front_of_the_command(self):
        for cmd in (f">/dev/null env -C {self.acme_wt} just lint", f"env -C {self.acme_wt} 2>&1 just lint",
                    f">|log cd {self.acme_wt} && >log just lint", f"cd 2>/dev/null {self.acme_wt} && just >log lint"):
            with self.subTest(cmd=cmd):
                self.assertRefused(self.brief(f"`{cmd}`"), "`lint`")
                self.assertPass(self.brief(f"`{cmd.replace('just lint', 'just ci').replace('>log lint', '>log ci')}`"))

    def test_unknown_repo_and_none_warn(self):
        err, out = self.assertPass(self.brief("`just ci`", repo="stray", worktree="/nowhere/wt"), quiet=False)
        self.assertIn("cannot check", out)
        err, out = self.assertPass(self.brief("none (docs only)"), quiet=False)
        self.assertIn("checked by hand", out)

    def test_internal_error_fails_open(self):
        payload = {"tool_name": "Agent", "cwd": 123,
                   "tool_input": {"prompt": self.brief("`just ci`"), "subagent_type": "general-purpose"}}
        code, err, out = run_clean(HOOK, payload)
        self.assertEqual(code, 0, err)
        self.assertIn("guard error", err)

    def test_captured_payload_envelope(self):
        # The envelope (key set and order) of the captured PreToolUse fixtures, with the Agent tool's input keys
        # (description, prompt, subagent_type). No Agent call was captured yet: see fixtures/README.md.
        for key in ("main-bash", "sub-bash"):
            with self.subTest(key=key):
                payload = build_payload(key, tool_name="Agent", cwd=self.ws, tool_input={
                    "description": "lane", "subagent_type": "general-purpose",
                    "prompt": self.brief(f"`env -C {self.acme_wt} just lint`")})
                code, err, _ = run_clean(HOOK, payload, {"HOME": os.path.join(self.tmp, "home")})
                self.assertEqual(code, 2, err)
                self.assertIn("`lint`", err)
                payload["tool_input"]["prompt"] = "Summarise the README of acme-lab."
                code, err, out = run_clean(HOOK, payload)
                self.assertEqual((code, out.strip()), (0, ""), err)

    def test_bad_input_blocks(self):
        import subprocess
        proc = subprocess.run([sys.executable, os.path.join(HOOKS_DIR, HOOK)], input="not json",
                              capture_output=True, text=True, timeout=20)
        self.assertEqual(proc.returncode, 2)


class ParseTest(unittest.TestCase):
    def test_fields(self):
        b = lb.parse_brief("**Task:** `acme-lab#12`: x\nWorktree: `/w/s1-a` · Branch: fix/12-y from origin/main\n"
                           "Test: `just ci` and `npm test`\nEnding: commit `fix: y`; do NOT push")
        self.assertEqual((b["repo"], b["issue"], b["worktree"], b["type"]), ("acme-lab", "12", "/w/s1-a", "fix"))
        self.assertEqual(lb.test_commands(b["test"]), ["just ci", "npm test"])
        self.assertEqual(lb.test_commands("just ci (in the target repo)"), ["just ci"])

    def test_statements_split_outside_quotes(self):
        self.assertEqual(lb._statements("python3 -c 'import a; a.b()' && just ci 2>&1 | tail -3; echo 'x|y' || true"),
                         ["python3 -c 'import a; a.b()'", "just ci 2>&1", "echo 'x|y'", "true"])
        self.assertEqual(lb._statements("(cd /w && just ci) &> log.txt"), ["cd /w", "just ci", "&> log.txt"])

    def test_npm_script(self):
        self.assertEqual(lb.npm_script(["pnpm", "--filter", "web", "-C", "/w", "build"]), "build")
        self.assertEqual(lb.npm_script(["npm", "--prefix=/w", "run", "lint"]), "lint")
        self.assertIsNone(lb.npm_script(["npm", "ci"]))

    def test_wrappers(self):
        core, d = lb._strip_wrappers(["env", "-u", "GH_TOKEN", "-C", "/w", "FOO=1", "/home/x/.local/bin/mise", "exec",
                                      "--", "just", "ci", "2>&1", ">", "log.txt"])
        self.assertEqual((core, d), (["just", "ci"], "/w"))


if __name__ == "__main__":
    unittest.main()
