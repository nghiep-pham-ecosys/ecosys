---
name: ship
description: The path from a branch to "Done" in the nghiep-pham-ecosys org. Covers branch and worktree naming, the commit and PR title format with a "Refs repo#number" line, checks before merge, merging only through tools/ship/merge, the difference between public repos (rulesets) and private repos on the Free plan (pre-push hook plus merge tool), verifying after merge, marking a board item Done with evidence, rollback, and dispatching a lab-to-prod YouTube upload through its helper (publish/youtube_dispatch.py). Use it when a PR is ready, a check is red, before any merge, before moving an item to Done, or before dispatching a YouTube upload. It does not cover writing issues or lane briefs (core), session rituals (session), or publishing posts and submitting applications, which always need Nghiep (content, jobs).
---

# ship

"Done" means verified, with evidence (spec §9.5, P3). A merged PR alone is not Done.
Read the lessons for "Shipping and CI" and "Verify and Done" before merging (`lessons`).

## 0. Who does what

- **Orchestrator** (main session): push, open PRs, run `tools/ship/merge` (a stack: `tools/ship/stack-merge`), verify,
  set board status.
- **Lane / subagent**: code, test, commit locally in its worktree. `ship-guard` blocks push, `gh pr create/merge`,
  `gh workflow run`, `git reset --hard`, `git clean -f`, `--no-verify` and write API calls from inside
  `.tmp-session/wt/`. A lane returns the steps it needs as "live steps for the orchestrator".
- **Nghiep**: approves anything that goes out to people (posts, applications, messages), money, deletes, visibility
  changes, transfers, and the one-off force-push of a named branch.

## 1. Branch, commit, PR

- Worktree: `git -C <repo> worktree add /home/nghiep/projects/nghiep-pham-ecosys/.tmp-session/wt/<session>-<lane> -b <type>/<n>-<slug> origin/main`.
  Always an absolute path (`worktree-guard`). Fetch first so `origin/main` is current.
- Branch: `<type>/<n>-<slug>`, for example `docs/12-org-runbook`.
- Commit subject: `type: description` in English, no issue number.
  Types: `feat`, `fix`, `chore`, `refactor`, `docs` (the `pr-title` check is the source of the allowed list; in `ops`
  and `vault` the title step of the `ci-result` job).
- Commit body: a line `Refs <repo>#<n>` (several: `Refs ecosys#12, ops#4`).
- **Never** `Fixes`, `Closes`, `Resolves` or their variants anywhere in a commit or PR body. GitHub closes the issue on
  merge, before anything is verified. Close it by hand in §5.
- PR title = the squash commit subject: `type: description`. PR body: what and why, how it was tested, `Refs` line,
  "Docs impact: …" (or "none") and, in a **public repo**, exactly one `Provenance:` line (below).
- **Provenance line** (public repos; `tools/ship/merge` refuses the merge without it, ecosys#138). One line of plain
  text that starts the line with `Provenance:`: outside code blocks (a quoted one there still counts as a second line), not bold,
  not a list item. One of two forms:
  - `Provenance: own work` or `Provenance: own work, <short note>`: written here from scratch or from public docs.
    The tool refuses an own-work note that says derived, adapted, based on, ported, copied, course, class, lecture,
    assignment or client (whole words, any case): that is the derived form.
  - `Provenance: derived from <generic source>; compared question by question with graded material: none match; privacy review before first push: pass`
    for anything built from teaching or course material, exercises or another person's work. Name the source
    generically ("course lab material", "a public tutorial"), never a course, school, employer or person. Before the
    first push, compare the work question by question with every graded item it could answer, and run
    reviewer-privacy on the local commit. A match means the work stays out of the public repo; the tool refuses any
    comparison result other than exactly `none match`, and any privacy result other than exactly `pass` (any case; a
    trailing period is fine). Each clause appears once; a repeated clause is refused.
  - The tool also refuses a body with no line, with two `Provenance:` lines, or a `derived` line that lacks either
    clause. Private repos (in `repos.yaml` or the private overlay) skip the check; a repo in neither list counts as
    public.
  - A PR opened before this rule (2026-12-18) has no line: add it to the PR body (`gh pr edit <n> --body-file …`)
    before running the merge tool. A routine PR into a public repo gets the line from the orchestrator after it reads
    the diff.
- Public repo: before pushing, re-read the diff, title and body for names, salaries, contact details and claude.ai
  links (spec §10.2). The pre-push denylist scan (commits) and the merge tool (PR title and body)
  are the guards; reading is the habit.

```
docs: add org setup runbook

Refs ecosys#12
```

A PR body for a public repo:

```
Adds the org setup runbook.

Tested: just ci green in the lane worktree.
Docs impact: docs/runbooks/org-setup.md (new).
Provenance: own work
Refs ecosys#12
```

## 2. Before merge

No local `just ci` run is needed before a merge (Nghiep, 2026-12-21). CI on GitHub runs the same recipe, and the merge
tool refuses red. The lane still runs its brief's Test command.

- [ ] Every check in `gh pr checks <n>` is green. Read all checks, not only the required ones. Pending is not green.
- [ ] Anything pushed to the PR after the last green run (a fix, a rebase, a bot) → wait for the new run.
- [ ] **Risky PR** (hooks, CI or workflows, permissions, secrets handling, deletes, profile or post text, public
      README) → a reviewer agent with the privacy lens and one with the correctness lens read the diff. Fix every
      blocker before merge.
- [ ] The lane's test run and CI disagree → compare tool versions (`mise ls`, `.mise.toml`) before changing code.
- [ ] Not a draft, no conflicts with `main`.
- [ ] Public repo: the PR body has its one `Provenance:` line (§1). Derived work → the comparison and the
      reviewer-privacy pass happened before the first push, not at merge time.

## 3. Merge

Only through `tools/ship/merge` (raw `gh pr merge` is denied in settings and blocked by `ship-guard`). The tool:

- refuses drafts, conflicts, and any red, pending or missing check;
- in a public repo, refuses a PR body without exactly one valid `Provenance:` line (§1), on both reads;
- in a public repo, refuses a claude.ai link in the PR title or body, and in a commit message when the repo builds
  the squash message from the commits (`squash_merge_commit_message` is `COMMIT_MESSAGES`); with `PR_BODY` it only
  prints a note. Fix a title or body with `gh pr edit`; a commit needs a reword and a force-push, which Nghiep names;
- in a public repo, refuses a title or body with a term from the local denylist, read live from GitHub on both reads,
  and refuses every public PR when the denylist is missing, empty or unreadable. It names the title or the body's line
  numbers, never the term;
- reads the checks twice, about 20 s apart, so a run that starts late is not missed;
- merges with `--squash --match-head-commit <sha>`, so a push that lands during the check is never merged unchecked.

Run `tools/ship/merge --help` for its arguments. If it refuses, fix the cause; never work around it.

- **Required checks** come from `--require`, else from the repo's `required_checks` in `repos.yaml`, else
  `ci-result,pr-title`. The tool prints which list it used. A repo with other check names gets a `required_checks`
  list in `repos.yaml` (or the private overlay), not a `--require` flag on each merge.
- **`--wait`** (with `--timeout`, default 1800 s, and `--poll-seconds`, default 30 s): right after a push, run
  `tools/ship/merge <n> --repo <org>/<repo> --wait`. While the only blockers are pending checks, missing checks or
  mergeability not yet computed, it looks again instead of refusing; anything else (red, draft, conflict,
  provenance, a link) refuses at once. A check that appears between the two reads sends it back to waiting.
- **Stale check:** when a check stays pending but its workflow run has completed, the tool prints
  `hint: ... gh run rerun <id> --repo <org>/<repo>`. With `--wait` it stops after the check stays so for 2 min and
  refuses with that command in the `VERDICT:` line; without `--wait`, run it if the check still shows pending 2 min
  later. Then merge again.
- Every `merge:` and `VERDICT:` line is flushed as it is printed, so a `--wait` run sent to a log file shows its
  progress live (no `python3 -u` needed).
- Read the `VERDICT:` line or the exit code; never pipe the tool into `tail` or `head` before a cleanup step.

**A PR stack** (each PR based on the branch of the one before it) is merged with
`tools/ship/stack-merge --repo <org>/<repo> <bottom pr> ... <top pr>`, never PR by PR by hand. A plain merge deletes
the base branch of the next PR, and GitHub then closes that PR. For each PR in order the tool:

- checks that the list is a stack: the first PR is based on `main`, each next one on `main` or the branch before it;
- retargets the next PR to `main` (`gh api -X PATCH .../pulls/<n> -f base=main`);
- runs `tools/ship/merge` on the PR with the same `--require` (default: the repo's `required_checks`, as above) and
  `--wait-seconds`;
- updates the next PR's branch on GitHub (`PUT .../pulls/<n>/update-branch`), so nothing is pushed locally;
- waits for the next PR's new head to get green checks (`--poll-seconds`, `--check-timeout`).

It stops at the first refusal, conflict, red check or timeout, and prints the merged PRs, the PRs left and the command
to rerun for them. A refused merge puts the next PR back on its old base. A conflict in the branch update is fixed by
hand: merge `main` into that branch in a worktree, push from the clone, then rerun the tool for the PRs left. Run it
with `--dry-run` first to see the plan; that changes nothing.

**When to merge (ADR 0006).** A PR opened in a Claude Code session is merged in that same session as soon as it is
green. No PR is left open at the end of a session. Cloud routines open PRs and never merge them. The next local
session merges each green routine PR after reading its diff; a routine PR that changes public text (docs, a README, a
post) gets a reviewer-privacy pass first. A red routine PR, and any PR a session could not merge (red, blocked,
waiting on a decision), waits for the weekly review on Sunday at 19:30. There is no daily PR review block.

**Push from the repo's own clone** (`git -C <repo> push -u origin <branch>`). The ship guard treats any command that
runs inside, or `git -C`s into, `.tmp-session/wt/` as a lane call and blocks the push.

**Public repos** have a ruleset on `main`: PR required, squash only, required checks `ci-result` and `pr-title`, no
force push, no deletion.

**Private repos** (`ops`, `vault`, private projects) cannot have rulesets on the Free plan *(verify)*. They rely on:

- the shared pre-push hook that `just ws-sync` installs in every repo (gitleaks on the pushed range and the noreply
  check; the denylist scan runs in public repos only). It chains the repo's committed `.githooks/pre-push`. Check
  that `just ws-status` shows no "no pre-push hook" flag for the repo before the first push. No hook → no push.
  A cloud routine follows the exception in ADR 0006 §4 instead (CI gitleaks, or hook and gitleaks inside the run).
- a CI workflow with one job `ci-result` that also checks the PR title (copy `ops/.github/workflows`), and
  `required_checks: [ci-result]` on the repo's line in `repos.yaml` (or the private overlay). One job keeps runs
  within the Free-plan Actions quota (2,000 min/month for private repos *(verify)*). The merge tool refuses a PR with
  no checks at all.
- until 2027-01-01, `ops` and `vault` run CI on pull requests only, not on pushes to `main` (§4).
- the same PR flow and `tools/ship/merge` as public repos. Direct pushes to `main` are not used, even though GitHub
  would allow them.

## 4. Verify after merge

- CI on `main` green: `gh run list -R <org>/<repo> --branch main --limit 3`.
  Until 2027-01-01 `ops` and `vault` have no push run on `main` (Free-plan Actions quota), so that list shows a stale
  run. For them, run `just ws-sync`, then the commands their `ci-result` job runs (`.github/workflows/` in the repo)
  in the main clone, and record the output as the evidence.
- Something deployed or published by the merge (blog, Pages site, scheduled workflow): verify the real thing. A URL
  returns 200 with the expected content, or the workflow run is green. Record the link or command output.
- Pull the merged `main` into the local clone (`just ws-sync`) and remove the worktree right after the merge: the lane
  worktree under `.tmp-session/wt/`, or the Desktop worktree under `.claude/worktrees/` once its session is done, with
  its local branch (`git worktree remove <path> && git branch -D <branch>`). Old worktrees fill the disk.
- The merged PR changed `skills/core`, `skills/jobs`, `skills/lessons` or `skills/weekly-review` (the skills Nghiep
  uploads to Claude Chat, which does not sync with the repo): run `just skills-zip` and prepend one line to the Notion
  inbox: `<YYYY-MM-DD> · CC · cần upload: <name>.zip` (files in `dist/skills/`). `session` and `ship` are used only in
  Claude Code and are never uploaded.

## 5. Done with evidence

Move a board item to `Done` only when every "Done when" line has evidence. Put the link in the `Evidence` field and
a short comment on the issue:

```markdown
Verified <YYYY-MM-DD HH:MM>
- <Done-when line 1> — <PR / run / URL / command output>
- <Done-when line 2> — <evidence>
```

Then close the issue by hand (`gh issue close <n> -R <org>/<repo> --reason completed`).

- "Done when" is frozen once the item is `In progress`. New scope found on the way → a new issue.
- Part of the scope verified, part not → the item stays `In progress` with what is left, or the rest moves to a new
  issue that Nghiep agrees to, and the comment says so.
- Evidence missing → not Done. Write what is missing.
- Non-code items (an application, a post, a course module): the artifact exists and is linked: confirmation mail,
  post URL, certificate or progress screenshot stored in `ops` (spec §9.5).

## 6. Rollback

- Revert through the same flow: `git revert <sha>` on a new branch → PR → checks → `tools/ship/merge` → verify.
- Never force-push `main`. A force-push of any other branch needs Nghiep to name that branch.

## 7. Dispatching a YouTube upload

lab-to-prod's `youtube-upload` workflow is dispatched by hand (main session only) **only** through its helper
`publish/youtube_dispatch.py`, one run at a time. Run it from the lab-to-prod clone:

```bash
uv run --with-requirements tools/requirements.txt python -m publish.youtube_dispatch --tag yt-<job>-<lang> --live --go
```

- Without `--go` it runs the checks and only prints the `gh workflow run` command. Without `--live` the run is a dry
  run. `--no-wait` skips watching the run; leave it off, so the next dispatch starts only after this run ends.
- It refuses (exit 1) while any run of the `youtube-upload` concurrency group is queued or in progress (a second
  pending run cancels the first), and when the videos uploaded today plus the batch pass the daily limit (10, Pacific
  day): restage the batch with tomorrow's times instead. A `PAUSE` file stops it. Exit 2 means bad arguments or a gh
  error.
- With `--go` it dispatches and watches the run with `gh run watch`.

Hook `shell-guard` blocks a raw `gh workflow run youtube-upload` (any spelling, `-R` before or after) and a REST
dispatch of it, and points here. Reading runs (`gh run list --workflow youtube-upload.yml`, `gh run view`) is fine.

## Maintenance

Follow `skills/README.md`. When a check starts enforcing a line here (for example the PR body rule), shrink the line
to the check's name.
