# Lessons (public-safe)

How to read and write this log: [`SKILL.md`](SKILL.md). One rule per entry, with `Why`, `Seen` and `Guard`.
Personal lessons live in `private/ops/lessons.md`. When a guard blocks the whole class of a mistake, the entry moves
to `guards.md` in the same PR.

## Working with agents

### Quote the user's request verbatim in every lane brief
- Why: a workflow lane refused its task because the harness relayed the user's latest message (about something
  else) and the brief did not show which request the task came from → the brief described the work but not the ask.
- How: start each brief with "USER REQUEST FOR THIS TASK (verbatim): …" and, when newer messages exist, say that the
  orchestrator handles them.
- Seen: workspace session 1 (brand lane), 2026-11
- Guard: ritual step in the lane brief template (skills/core/references/issue-and-brief.md)

### Copy a lane's test command from the repo README or CI
- Why: a brief composed `unittest discover -s <abs>/tests -t <abs-root>`, which fails in a repo whose `tests/` has
  no `__init__.py` → the command was written from memory, not taken from the repo.
- How: paste the test command exactly as the README or the CI workflow runs it, with `cd <worktree>` in a subshell.
- Seen: process-sim-lab lane, 2026-11-18; S15 2026-11-25 (brief said `just ci` in a repo with no justfile)
- Guard: the lane brief template's `Test:` line now says "copied from the repo's README or CI" (skills/core issue-and-brief, S15)

### Check which Notion workspace a session reaches before the first Notion call
- Why: at session start the inbox page returned 404 and no routines were listed → the client was signed into another
  claude.ai account, and a claude.ai connector (and the routine list) follows that account; one Notion connection
  reaches one workspace.
- How: use the project MCP server `notion-ecosys`; call `notion-get-self` first and stop all Notion calls unless it
  names the `workspace` in `private/ops/notion.yaml`. Before touching a routine, check that `RemoteTrigger list`
  shows the routines in `ops/automations.md`.
- Seen: ecosys#35, 2026-11-16
- Guard: test .claude/hooks/tests/test_settings.py (keeps the `notion-ecosys` server); the workspace check itself is
  session Start step 0 (ecosys#36)

### Leave a lane worktree before shipping from the main session
- Why: after `cd` into a `.tmp-session/wt/` worktree, the main session's shell stayed there, so ship-guard treated
  the next `git push` as a lane push and blocked it → the shell cwd persists between tool calls.
- How: commit inside the worktree, then `cd` back to the workspace root in its own call before pushing or merging.
  Write worktree paths literally; worktree-guard rejects paths built from shell variables.
  `git -C <worktree> push` is blocked the same way: push with `git -C <repo clone> push -u origin <branch>`.
- Seen: workspace session 1, 2026-11; 2026-11-13 (a commit-and-push one-liner that named the worktree path);
  ops#30, 2026-11-16 (`git -C` into the worktree for the push); ops#40, 2026-11-16 evening (a push in the same
  command line as a worktree path, and `gh issue create` from a shell left in a worktree); lab-to-prod#33 and
  process-sim-lab#7, #8, 2026-11-17 (push or merge chained with a worktree command, 4 blocks); S9 2026-11-18 (ops#54 and vault#3: `cd` into the lane worktree in the same command as the push); S10
  2026-11-18 (4 blocks: `cd` into a worktree for `just ci`, then a push; a commit and a push in one line; `gh project
  item-edit` in one line with a worktree commit; `git log` of worktrees in one line with `tools/ship/stack-merge --help`);
  S31 2026-12-12 (the session's working directory moved into an ops worktree after a commit, 2 blocked pushes)
- Guard: hook ship-guard (blocks the push; this lesson explains the fix)

### Check the repo before building what an issue says is missing
- Why: physic-ai-for-everyone#16 said lesson 01 had no exercises, but 4 existed; only the test that runs them was
  missing → the issue's premise was taken as fact.
- How: grep the repo for the thing first; build only the gap and say so in the PR.
- Seen: physic-ai-for-everyone#16, 2026-11-17; process-sim-lab#30, 2026-11-25 (an issue opened from a plan line for
  work merged a week earlier)
- Guard: "Before creating" step 2 in skills/core issue-and-brief now runs `git log` and a grep for the feature (S15)

### A rule that sorts items by a field names where the field lives
- Why: the two-budget rule split items by owner, but no board field or issue section held an owner → an agent could
  not apply it.
- How: name the source (board field, issue-body section or file) and the default when it is missing.
- Seen: ecosys#42, 2026-11-17
- Guard: reviewer-correctness

### Write the interpreter path out in full under ship-guard
- Why: `P=.../.venv/bin/python; $P tools/...` was blocked by ship-guard ("command whose name is computed by the
  shell") in a lane and in the main session → the hook refuses command names built from shell variables.
- How: write `.venv/bin/python` (or the absolute path) literally in each command.
- Seen: workspace session 11, 2026-11-20 (a ledger lane, then the main session)
- Guard: hook ship-guard (blocks it; this lesson explains the fix)

## Verify and Done

### Copy a physical constant or citation from the primary table, never from memory
- Why: a lane nearly wrote Antoine constants and a textbook example from memory → plausible numbers are not sources.
- How: open the primary table (for example the NIST WebBook page), copy each value with its valid range and the
  access date. When no example can be checked, build the test so its answer is known exactly and say so in the test.
- Seen: process-sim-lab#4, #5, 2026-11-17
- Guard: reviewer-correctness recomputes test values and checks citations

### Compute a hand-checked number with code before it goes into a test
- Why: a test comment number typed from mental arithmetic was wrong → a hand check is only as good as its arithmetic.
- How: compute the value with a one-line script and paste the printed digits.
- Seen: process-sim-lab#5, 2026-11-17
- Guard: reviewer-correctness recomputes test values

_No entries yet._

### Look for a routine's output before saying it ran
- Why: a plan said a routine ran on 14/11, but the repo had no branch or PR from it → a schedule was read as a run.
- How: find the PR, branch or log line the run should have left; otherwise write "unverified".
- Seen: ops#45, 2026-11-17
- Guard: hard rule 10 (live status) + automations.md "last verified run" column

### After a decision lands early, update every later slot that waits for it
- Why: ADR 0005 merged on 17/11 while the master plan still had a W48 draft slot, a 29/11 decision and an open risk
  for it → only the item itself was updated.
- How: grep the plan and schedule for the decision's name and fix each row in the same PR.
- Seen: ops#43, 2026-11-17
- Guard: none yet (weekly review drift check)

## Shipping and CI

### A private repo needs its own CI before the merge tool can ship it
- Why: `ops` had no workflow, so every PR had zero checks and `tools/ship/merge` refused it, even with
  `--require ''`; two PRs sat open and older commits had gone straight to `main` → the private-repo rule assumed
  checks existed but no step created them.
- How: before the first PR in a private repo, add a workflow with jobs named `ci-result` and `pr-title` (copy
  `ops/.github/workflows`). A PR opened before that needs its branch updated
  (`gh api -X PUT repos/<o>/<r>/pulls/<n>/update-branch`) so the checks run.
- Seen: ops, 2026-11-13
- Guard: rule in skills/ship §3 (private repos)
### A `ci-result` job names its core jobs and allows only intended skips
- Why: an aggregate that fails on any skipped job breaks repos with dispatch-only or disabled jobs, and one that
  passes on skipped jobs hides a broken core job.
- How: require `needs.<core>.result == 'success'` for each core job; accept `skipped` only for named optional jobs.
- Seen: claude-for-everyone-vi#14, 2026-11-17
- Guard: ci claude-for-everyone-vi `ci.yml` `ci-result` job

### `just ci` in a child-repo worktree may run the root recipe
- Why: `ops` has no `justfile`. Its worktree sat under `.tmp-session/wt/` inside the root repo, so `just` searched
  upward and ran the root `ci` recipe; a PR body then claimed a local check for `ops` that never ran → the evidence
  named a command without checking which repo it belonged to.
- How: before citing `just ci`, check that `<repo>/justfile` exists. Without one, cite the PR's CI checks and any
  script you ran by name.
- Seen: ops#26, 2026-11-15
- Guard: none yet (candidate: an `ops` justfile with a `ci` recipe)

### A FAILED verdict from the merge tool is not proof the PR is unmerged
- Why: with `delete_branch_on_merge` on, `gh pr merge --delete-branch` raced GitHub's own branch delete; the squash
  merge went through but gh exited 1 on the 404 delete, so `tools/ship/merge` printed FAILED → the tool trusted the
  exit code of a two-step command.
- How: after FAILED, run `gh pr view <n> --json state,mergeCommit` before any retry. Fix candidate: the tool
  re-reads the PR state after a non-zero exit and reports MERGED when it is merged.
- Seen: ecosys#20 and ecosys#23, 2026-11-13
- Guard: tools/ship/merge re-reads the PR state after a non-zero gh exit (test_merge_error_after_successful_merge_is_merged)

### In a PR stack, retarget the next PR to main before merging the one below it
- Why: merging a stacked PR with branch deletion closed the PR that was based on that branch (GitHub closes, it does
  not retarget, when the base branch disappears) → the merge step deleted the base before the dependent PR moved.
- How: merge the whole stack with `tools/ship/stack-merge --repo <o>/<r> <bottom> ... <top>`. It retargets the next
  PR to `main` before each merge, merges through `tools/ship/merge`, updates the next branch on GitHub and waits for
  its checks. By hand, the same order applies; with gh 2.45 use `gh api -X PATCH repos/<o>/<r>/pulls/<n> -f base=main`
  (`gh pr edit --base` fails on a Projects-classic field).
- After a squash merge, the next branch still carries the bottom commit and can conflict with its squashed copy on
  `main`; `stack-merge` stops there. Without a force-push that Nghiep named, cherry-pick the top commit onto a new
  branch from `main`, open it as a new PR and close the old one.
- Seen: lab-to-prod stack #1–#8, 2026-11; lab-to-prod#41–#44, 2026-11-17 (four manual steps per PR, two merge
  conflicts and a worktree push block); process-sim-lab#20–#21, 2026-11-18 (conflict after the squash; #22 replaced #21)
- Guard: tool `tools/ship/stack-merge` (test tools/ship/tests/test_stack_merge.py); skills/ship §3 names it

### A recreated repository may not start Actions until its Actions permission is set again
- Why: after deleting and recreating a public repo, pull_request events fired but no workflow run was created until
  the repository Actions permission was written once (`PUT repos/<o>/<r>/actions/permissions`) → new repos inherit
  the org policy on paper but did not trigger runs.
- How: after creating or recreating a repo, PUT its Actions permissions (`enabled=true`, `allowed_actions=selected`),
  then close/reopen open PRs and confirm a run appears before waiting on checks.
- Seen: lab-to-prod recreation, 2026-11
- Guard: ritual step in docs/runbooks/new-project.md

### Rerun a workflow whose check stays pending after the run completed
- Why: a gitleaks job still showed `in_progress` on the PR while its run was `completed` with `success`, so
  `tools/ship/merge` kept waiting → GitHub did not refresh the job status on the check.
- How: if `gh run view <id>` says completed but the check is still pending after 2 min, run `gh run rerun <id>`
  and wait for the new run. Never merge around the tool.
- Seen: ops#33, 2026-11-16
- Guard: none: external GitHub check status not refreshed

### A validator that starts requiring a field plans the existing data in the same change
- Why: requiring `work:` from W48 made every W48+ calendar item invalid, so the PR had to park them all to pass its
  own CI → the rule was added without its data migration.
- How: in the same PR, fix or park the data past the start date, and say which follow-up PR fills it again.
- Seen: lab-to-prod#34, 2026-11-17
- Guard: the validator's own test on the real calendar

### A PR that enforces a convention updates every doc that states the old one
- Why: a pr-title check was added while CONTRIBUTING, CLAUDE.md and the PR template still taught the old title form.
- How: grep for the old form and change it in the same PR.
- Seen: physic-ai-for-everyone#17, 2026-11-17
- Guard: reviewer-correctness

### Read issues with `gh issue view --json`
- Why: plain `gh issue view` exits 1 on these repos: its query asks for Projects (classic) cards, which are retired.
- How: `gh issue view <n> -R <repo> --json title,body,comments`.
- Seen: lab-to-prod lanes, 2026-11-17
- Guard: none (tool behaviour)

### The orchestrator pushes a lane branch from the main clone
- Why: `ship-guard` treats every command run inside `.tmp-session/wt/` as a lane and blocks `git push`, even when
  the orchestrator runs it.
- How: commit in the worktree, then `git -C <main clone> push -u origin <branch>`.
- Seen: ops#68, 2026-11-22
- Guard: none (this lesson)

## Publishing

### Check the live profile and the publish record before any manual post
- Why: two posts were made by hand in the browser, but the scheduling tool and the study log still said "waiting
  for approval", so the next session almost posted one of them again → the only record of "posted" was a tool that
  never saw the manual post.
- How: before posting by hand, open the live profile and run `python -m publish.record_manual check` in
  lab-to-prod; right after, run `record` with the live URL. Reports read `published.json` before saying "waiting".
- Seen: 2026-11-13
- Guard: lab-to-prod `publish/record_manual.py` + CLAUDE.md rule (lab-to-prod#13)

### Record a manual X post with the time from its status id
- Why: a manual record took `at` = the time of recording, so the 2026-11-17 post reads as posted a day late → the
  tool defaults `--at` to now, and the post time was not known when the link arrived.
- How: an X status id holds its time: `(id >> 22) + 1288834974657` ms since the epoch. Pass that as `--at`.
- Seen: 2026-11-18 (S9 record of 2026-11-17; S10 recorded 2026-11-18 correctly)
- Guard: none yet; candidate: `record_manual` derives `at` from an x.com status URL (after the 2026-12-13 freeze)

### Keep bot-written state off a protected branch
- Why: the publish and metrics workflows pushed `published.json` and `metrics.csv` straight to `main`, but the main
  ruleset only accepts pull requests; a live run would have posted, failed to record it, and posted again on the
  next run → the state store was the one branch bots may not write.
- How: keep bot state on its own unprotected branch (`publish-state`), merge it into the checkout before a run, push
  it back after. Readers that need the full record read that branch.
- Seen: lab-to-prod, 2026-11-13 (caught before going live)
- Guard: lab-to-prod `tools/state_sync.py` with tests (lab-to-prod#21)

### Send your own User-Agent from token and API scripts
- Why: dev.to answered 403 with an empty body to a valid key, because it blocks the default `Python-urllib` agent
  → the error looked like a bad key.
- How: set a named User-Agent in every stdlib HTTP helper; test a public endpoint with and without it before
  blaming the credential.
- Seen: lab-to-prod token scripts, 2026-11-13
- Guard: `scripts/tokens/_common.py` USER_AGENT + test (lab-to-prod#25)

### On use-case based developer apps, add each permission to the use case
- Why: the Meta app was created with the "Manage everything on your Page" use case, but only `pages_show_list` was
  enabled, so sign-in failed with "Invalid Scopes" → the newer app model grants nothing a script asks for unless the
  use case lists it.
- How: after creating an app, open the use case's permissions and add every scope the script requests; check the
  settings page notes (localhost redirects need no entry in development mode).
- Seen: Meta app for the Facebook Page, 2026-11-13
- Guard: lab-to-prod docs/setup.md step 4 (lab-to-prod#17)

### Never trust a GitHub `schedule` cron for a wall-clock deadline
- Why: in this org every measured scheduled run started 4.5–8.5 h late and none on time: publish (cron 01:15Z) ran
  07:34–09:09Z on 13, 14, 16 and 17 Nov; blog (01:20Z) 07:37–09:14Z; metrics (15:00Z) 19:31–23:33Z;
  claude-for-everyone-vi weekly (01:00Z) 05:39–07:30Z. The 16/11 fix added a backup cron 45 min later; on 17/11
  both crons fired about 8 h late, so a 08:15 post went out at 16:09 → the fix assumed the scheduler skips a run
  now and then, but here it delays every run by hours.
- How: use `schedule` only for jobs with no deadline. For a fixed-time job, start early and wait in the job
  (lab-to-prod `tools/wait_until.py`), trigger `workflow_dispatch` from a scheduler that keeps time, or use the
  channel's own scheduling. Measure with `gh run list --event schedule` before trusting a cron.
- Seen: lab-to-prod#29, 2026-11-16; lab-to-prod#32, 2026-11-17
- Guard: ci lab-to-prod publish.yml and blog.yml early crons plus `tools/wait_until.py` (lab-to-prod#33)

### Check every post channel in the morning report, earlier days included
- Why: on 2026-11-24 none of the four publish crons had run by 09:40, and the X posts of 23/11 and 24/11 were
  missing; the report had no posts section, so Nghiep found the gap himself.
- How: compare the week's posts with `published.json` on the state branch and today's publish runs; dispatch the
  publish workflow on a missed channel (it skips what is recorded) and post manual channels with a record.
- Seen: S14, 2026-11-24 (cron lateness: lab-to-prod#32, 2026-11-17)
- Guard: `skills/daily-start/SKILL.md` §1 step 8 (ecosys#71, ecosys#72)

## Public-safe and privacy

### Strip claude.ai session links from routine PRs before the merge
- Why: the first cloud-routine PR (process-sim-lab#18) carried a `Claude-Session:` commit trailer with a session URL
  and a footer with the same link, and was opened as a draft → the cloud client adds them by default and
  the routine instructions did not forbid them.
- How: before merging a routine PR in a public repo, read the body and commits for `claude.ai/`; edit the body
  (the squash message is the PR body in these repos, so `main` stays clean); mark a draft ready. The branch commit
  stays visible in the PR's commit list.
- Seen: process-sim-lab#18, 2026-11-18
- Guard: process-sim-lab `.claude/routine.md` §4 (process-sim-lab#19); candidate: a CI check that fails on
  `claude.ai/` in a PR body or commit of a public repo

### Compare derived work with the graded material before the first push to a public repo
- Why: work derived from teaching material reached a public repo twice in one day before anyone compared it with the
  graded material it came from; one piece answered a graded question outright → the provenance of the work was never
  asked, so nobody ran the comparison or the privacy review until after the push.
- How: before the first push, decide own work vs derived. If derived, compare it question by question with every
  graded item it could answer (any match → it stays out of the public repo), run reviewer-privacy on the local commit,
  and write the `Provenance:` line in the PR body (`skills/ship` §1).
- Seen: 2026-12-18 (twice: a public PR and a public blog page, both derived from teaching material)
- Guard: `tools/ship/merge` refuses a merge into a public repo without one valid `Provenance:` line (ecosys#138);
  the lane brief template's `Provenance:` field asks the lane for the comparison before the first push

### A public file must not list the names it is meant to hide
- Why: a banned-terms list and its tests held the protected names in plain text in a public repo, so the guard
  published the exact list it was meant to protect → the check was designed around a readable list instead of a
  secret one.
- How: store only salted or unsalted hashes of the names in public files, or keep the list local and out of git.
  Test fixtures use synthetic names (Example Co, Acme).
- Seen: lab-to-prod PR #1, 2026-11
- Guard: hook pre-push denylist scan (local denylist, never committed) + ci hash-only check in public repos (spec §10.2)

### A parse check in a repo with personal data prints the location, not the parser message
- Why: a YAML parser's error text includes the offending source line, so a CI parse check would copy private content
  into the log.
- How: print file, line and a fixed problem text; never `str(exception)`.
- Seen: vault#1, 2026-11-17
- Guard: vault `tools/check-yaml`

### Every value in a guard's block message goes through the mask
- Why: with no manifest, the public-safe guard printed a repo name taken from the command unmasked, so a listed term
  could leak through the block message itself.
- How: route names, paths and terms through `mask()` before printing.
- Seen: ecosys#8, 2026-11-17
- Guard: hook public-safe-guard tests

### Write text that names the denylist path with the Write tool, not in a Bash command
- Why: secret-path-guard scans command text for the path, so a heredoc that edited docs mentioning it was blocked.
- How: edit such docs with Write/Edit or a script file.
- Seen: ecosys#8, 2026-11-17
- Guard: hook secret-path-guard (by design)

### Branch from the session worktree itself, never after `cd` into the workspace root
- Why: `cd <workspace root> && git checkout -b <branch>` from a Claude Code session worktree moved the main ecosys
  checkout onto the new branch while the commit landed in the session worktree, so the first push sent an empty
  branch → the root checkout and the session worktree are two working trees of the same repo.
- How: in a session worktree, run `git checkout -b` in the session cwd with no `cd`; use `git -C <repo>` for any
  other repo.
- Seen: ecosys#53, 2026-11-18
- Guard: none yet (candidate: worktree-guard warns on `checkout -b` in the workspace root from a session worktree)

### Prove a concurrency test fails without the fix
- Why: race tests often pass by luck; the mock-lock test in claude-for-everyone-vi#21 was trusted only after it
  failed 3 of 3 runs with the lock removed (forced with `sys.setswitchinterval(1e-6)`).
- How: revert the guard temporarily, run the test, restore it, and note the result in the lane summary.
- Seen: claude-for-everyone-vi#21, 2026-11-18
- Guard: lane habit; ask for it in the lane brief when the change is about threads

### A child-repo lane worktree is not the session worktree
- Why: the harness Write tool refused files under `.tmp-session/wt/<lane>` of a child repo because it took them for
  the base checkout of the root repo; the lane had to write with Bash heredocs.
- How: before writing another way, check that the path is the lane worktree named in the brief; write with Bash
  there, never in the root checkout.
- Seen: claude-for-everyone-vi#22 and vault#3, 2026-11-18
- Guard: none yet (candidate: teach the hook about `.tmp-session/wt/` lanes)

### A fact-check file in a public repo paraphrases private repo text
- Why: the weekly fact-check quoted CI conditions, hook comments, issue sentences and file paths of a private course
  repo word for word; the privacy review caught it before merge → the fact-check skill asks for evidence, and the
  lane pasted the evidence it read.
- How: in a public fact-check, cite private work by commit sha and paraphrase it; list paths and numbers only when they
  are already public. Run reviewer-privacy on the weekly PR before merge.
- Seen: lab-to-prod week 2026-W48 PR, 2026-11-20
- Guard: reviewer-privacy pass in the lab-to-prod weekly issue Done-when; candidate: the fact-check skill says it

### A redirect in a command can trip `public-safe-guard`
- Why: the guard read `2>&1` as a write to a file named `1` in the public repo of the current folder, and the same
  command carried a PR body for a private repo with a denylisted word, so it was blocked.
- How: run `gh pr create` for a private repo without redirects, as its own command.
- Seen: ops#68, 2026-11-22
- Guard: fix the redirect parsing in `public-safe-guard` (follow-up)

## Data and tools

### Page through every mail result in the morning scan, and rescan before the job block
- Why: the scan read only the first page (about 30 of 112 threads), two job and community mails arrived after it,
  and the Gmail connector silently filters security alerts → the report looked complete but was not.
- How: exclude bot senders in the query, follow `pageToken` until none is left, and rerun the scan at the start of
  the job-search block. Say that security alerts cannot be read through the connector instead of reporting none.
- Seen: S13, 2026-11-23
- Guard: `skills/daily-start/SKILL.md` §1 step 2

### Validate YAML after a scripted edit, and chain merge and cleanup with `&&`
- Why: a comment added inside a `{ … }` flow mapping swallowed the comma, CI `yaml` went red, and a `;`-chained
  cleanup still switched to `main` and deleted the local branch after the merge tool refused.
- How: run `python3 -c "import yaml; yaml.safe_load(open(p))"` before committing a scripted YAML edit; join merge
  and cleanup steps with `&&`.
- Seen: S13, 2026-11-23
- Guard: none yet (candidate: a pre-commit yaml check in ops)

### Run a src-layout package's tests with PYTHONPATH=src in a fresh worktree
- Why: `unittest discover` in a new worktree failed on import → CI installs the package first, a worktree does not.
- How: run `PYTHONPATH=src python3 -m unittest discover -s tests`, or install it editable in a venv under
  `.tmp-session/`; name the local test command in the lane brief.
- Seen: process-sim-lab#3, 2026-11-17
- Guard: lane brief Test line (skills/core issue-and-brief)

### Commit with the GitHub noreply address in every workspace repo
- Why: a privacy review found the personal e-mail as author on a PR commit → identity came from the global git
  config; squash merges hide it on `main`, but PR commits stay readable on GitHub.
- How: once per machine, `includeIf "gitdir:~/projects/nghiep-pham-ecosys/"` in `~/.gitconfig` points to a file
  that sets `user.email` to the GitHub noreply address (`agents/steering/machine-notes.md`). Check with
  `git config user.email` in any workspace repo before the first commit on a new machine.
- Seen: ecosys PR #36, 2026-11-16 (earlier PRs too)
- Guard: none: external machine git config, outside the repos

### zsh does not split a variable into words
- Why: `set -- $spec` in a polling loop left `$2` empty under zsh, so the loop spun for 10 minutes on a usage
  error → the agent shell is zsh, and zsh does not word-split unquoted parameters.
- How: use `${=spec}`, `cut`, or `name:number` pairs split with `${s%%:*}` and `${s##*:}`. `mise exec -C <dir>`
  also changes the working directory, so pass absolute file paths to it.
- Also: `git show $C:path` lets zsh apply the `:s` history modifier to `$C`; write `${C}:path`.
- Seen: S10, 2026-11-18; S26, 2026-12-07 (`set -- $x` again, and `$C:src`)
- Guard: candidate hook, ecosys#104

### Read a scratch file before deleting it
- Why: `.tmp-session/lessons-pending.md` was deleted after one entry was moved, without reading it first; any entry
  an earlier session left there would be lost → the delete assumed the file held only what this session wrote.
- How: `cat` the file, move every entry, then delete. The same holds for `checklist.md` and `drafts.md`.
- Seen: 2026-11-13
- Guard: ritual step (session End step 3)

### Fetch before reading ahead/behind
- Why: at session start `just ws-status` showed `ops` at +0/-0, but `origin/main` already had one more commit merged
  the evening before → the status read local remote refs without fetching, so it reported an old snapshot.
- How: run `just ws-sync` (or `git fetch`) before `just ws-status`, and say which one ran when reporting state.
- Seen: ops, 2026-11-16
- Guard: none: judgement until ws-status fetches itself (candidate change to tools/ws)

### Render a local Copier template with an explicit `--vcs-ref`
- Why: without a ref, Copier renders the latest tag, not the working tree, so template tests would check old code
  once v0.1.0 is tagged.
- How: pass `--vcs-ref HEAD` in tests; pass a tag for releases.
- Seen: tmpl-project v0.1, 2026-11-17
- Guard: tmpl-project tests

### Check a download against a checksum file by fields, not by an exact line
- Why: `sha256sum` binary mode writes `<sha> *<file>` and text mode `<sha>  <file>`; an exact two-space grep accepts only one of them. (Corrected 2026-12-15: no CI run ever failed on this; the per-archive file the script fetched used two spaces.)
- How: compare the hash and file name fields and strip a leading `*`.
- Seen: tmpl-project v0.1, 2026-11-17
- Guard: tmpl-project `scripts/install-tools` tests

### Run lab-to-prod validate.py in a venv built from its requirements
- Why: the system python3 has no Pillow, so a full `tools/validate.py` run crashes with ModuleNotFoundError: PIL,
  while a `--week` run with no post folders passes → a lane could report a false "0 errors".
- How: build a venv from `tools/requirements.txt` under `.tmp-session/<session>/` (or the worktree, gitignored) and
  name it in the lane brief's Test line.
- Seen: workspace session 11, 2026-11-20 (ledger lane)
- Guard: none yet (candidate: validate.py imports PIL at the top so the failure is immediate)

### A Remote Control server is invisible when the CLI token is stale
- Why: the hub said "Connected", but the phone and claude.ai/code did not list it: the cached CLI login still held
  a Team-seat token, while the phone used the Pro account of the same e-mail. `claude auth status` showed the old
  plan, not an error.
- How: when a Remote Control environment does not show, compare `claude auth status` (`subscriptionType`, org)
  with the app's account. On a mismatch run `claude auth logout`, `claude auth login`, then start the hub again.
  Project MCP servers such as `notion-ecosys` need `/mcp` → Authenticate again afterwards.
- Seen: S12 hub setup, 2026-11-22
- Guard: `docs/runbooks/main-session.md` "Account check" (hub retired 2026-11-23)

### In a desktop-app worktree session, edit base-checkout files with the shell
- Why: the app blocks Write/Edit outside the session's own worktree, while `worktree-guard` puts lanes under the
  root `.tmp-session/wt/`, so a child-repo worktree is always outside.
- How: change those files with short shell scripts and check them with the repo's own validator.
- Seen: S12, 2026-11-22
- Guard: none (this lesson)

## Session S15 (2026-11-25)

### Gate cleanup on the merge verdict, never on a pipeline
- Why: `tools/ship/merge ... | tail -1 && git worktree remove ...` cleaned up and closed the issue although the merge
  was refused: a pipeline's exit status is its last command's.
- How: write the merge output to a file, then `grep -q "VERDICT: MERGED"` before any cleanup.
- Seen: S15, 2026-11-25 (lab-to-prod#56)
- Guard: none yet (candidate: a `--then-clean` option on tools/ship/merge)

### Run at most one heavy lane at a time on the laptop
- Why: four lanes plus an editor filled RAM and swap; two lanes were loading TTS models and rendering with ffmpeg,
  and WSL restarted, killing every agent process.
- How: one model or render lane at a time, at most two light lanes beside it; check `free -m` before a start.
- Seen: S15, 2026-11-25
- Guard: the lane queue limits (heavy 1, light 2) and the dispatcher's free-memory check

### Read free disk space from the Windows drive in WSL
- Why: `df -h /` shows the WSL virtual disk's maximum size (about 1 TB), not the space left on the Windows drive that
  holds it (about 30 GB).
- How: report `df -h /mnt/c /mnt/d` next to `du -sh ~`; plan models and renders against the Windows drive.
- Seen: S15, 2026-11-25
- Guard: `just disk` in nghiep-motion-studio prints both

### Kill a test process by its PID, never by a command-line pattern
- Why: `pkill -f <pattern>` matched the lane's own shell and killed it (exit 144).
- How: `pgrep -P <parent>` or the PID a launcher printed; or start servers under `timeout N`.
- Seen: S15 lanes psl-26 and ms-13, 2026-11-25; S27, 2026-12-08 (twice: a `pgrep -f` wait loop matched its own shell and never ended)
- Guard: the lane brief template's Constraints line says "kill by PID only" (S15); a hook is planned in ecosys#106. Wait on a PID (`until ! kill -0 PID`) or on a log line.

### Leave claude.ai links out of commits to public repos
- Why: a lane commit carried a session trailer that links to claude.ai; public repos forbid claude.ai links.
- How: lane briefs for public repos allow only the Co-Authored-By trailer; the squash merge drops the rest.
- Seen: S15 lane psl-32, 2026-11-25
- Guard: none yet (candidate: a commit-msg hook in public repos that rejects claude.ai)

### Check a new folder against .gitignore before committing it
- Why: the pattern `site/` (no leading slash) ignores every folder named site, so a new docs/site folder vanished
  from git status.
- How: `git check-ignore -v <new path>` before the first commit of a folder; anchor patterns with a leading slash.
- Seen: S15 lane cfe-5, 2026-11-25
- Guard: none (this lesson)

### Measure Vietnamese subtitle drift with a large speech model
- Why: faster-whisper base matched 103 of 214 Vietnamese cues and failed the drift gate; large-v3-turbo matched 132
  and passed on the same file.
- How: pick the drift model per language; print the worst cues before loosening any limit.
- Seen: S15 pilot render, 2026-11-25
- Guard: nghiep-motion-studio#30

### Give a web composer focus before typing into it
- Why: text typed while a social site's composer had no focus was read as keyboard shortcuts; the page jumped to the
  shortcut list and the explore page. Nothing was liked or reposted only because the timeline was still loading.
- How: open the composer, take a screenshot that shows the caret in the text box, then type.
- Seen: S16 manual post, 2026-11-26
- Guard: none (this lesson)

### Never name a hash field "key"
- Why: a manifest field `"key"` holding a 16-hex hash failed the secret scan (generic-api-key) in CI, and the
  full-history scan kept failing after the rename because the old branch still held the commit.
- How: name such fields `params_hash` or `id`; run `gitleaks git --log-opts=origin/main..HEAD` on a lane branch
  before pushing; an old false positive goes into `.gitleaksignore` by fingerprint.
- Seen: S16 lane ms-34, 2026-11-26
- Guard: the gitleaks step in the lane brief template

### Send work to the lane terminal yourself
- Why: the main session asked the owner to paste prompts into the lane terminal, though both are local Claude Code
  sessions that can message each other; the owner did copy work the agent could do.
- How: find the lane terminal with the agents list and send it queue starts and scope changes; have it message back
  when a lane is ready. Ask the owner only to open that terminal when none is running.
- Seen: S15 and S16, 2026-11-25 and 2026-11-26
- Guard: none yet (runbook main-session to update)

### Check each open checklist line before you report what is left
- Why: at the end of a long day the agent listed five "open" items that the owner had finished hours earlier; it read
  them from checklist lines nobody had ticked → the checklist was treated as live status without checking it.
- How: before listing open work, check each open line against its source (the tracker file, `gh`, the chat), and tick
  a line the moment the owner says it is done.
- Seen: S16, 2026-11-27
- Guard: none yet (candidate: a step in the session ritual before any "what is left" report)

### A repo without the standard checks needs `--require` on the merge tool
- Why: `tools/ship/merge` refused a green lab-to-prod PR because that repo runs `validate`, not `ci-result` and
  `pr-title` → the default required checks do not fit every repo.
- How: pass `--require validate` for lab-to-prod; read a repo's check names on its last PR before the first merge.
- Seen: S16, 2026-11-27
- Guard: none yet (candidate: per-repo required checks in repos.yaml)

## Session S17 (2026-11-28)

### Check cloud service limits against the current docs before writing study material
- Why: a first study page used limits from memory (Lambda 15 minutes, S3 objects 5 TB, gp3 16,000 IOPS, a retired
  ledger database); the provider had changed all of them in the last year → numbers in teaching material go stale fast.
- How: every limit in study notes cites the provider page opened while writing; content lanes must leave a figure out
  when no page confirms it; note old values where practice tests still use them.
- Seen: S17, 2026-11-28 (six stale figures found by the content lanes and the orchestrator)
- Guard: the notes generator rejects a figure without a source URL

### Leave a lane worktree before pushing from the main clone
- Why: after editing in a lane worktree the session's working directory stayed there, so `git -C <main clone> push`
  was refused by the ship guard as a lane push.
- How: `cd` back to the workspace root in its own command first, then push from the main clone.
- Seen: S17, 2026-11-28
- Guard: the ship guard (works as designed); this note explains the refusal

### Use absolute paths when a command touches folders outside the workspace
- Why: the public-safe guard resolves relative paths against the workspace, so `cd /mnt/d/...` followed by a
  relative write looked like a write into the public repo and was blocked.
- How: give every path outside the workspace in full, including in `cp`, `mv` and redirects.
- Seen: S17, 2026-11-28 (twice); S18, 2026-11-29 (three times, also `cd X && heredoc > relative`)
- Guard: the public-safe guard (blocks the write); this note explains the refusal. Seen in two sessions: candidate
  for a guard fix that resolves paths against the command's own `cd`

## Session S18 (2026-11-29)

### Brief a deliverable from the official assignment, not from our own summary of it
- Why: a lane built a model submission from the TA script's summary of an exam brief; the official brief asked for a
  slide file format, file names, page-level book citations and nine viva answers that the summary had dropped.
- How: find the original assignment (shared drive, mail) before writing the brief; save its text next to the work and
  name it as the source of truth in the brief; the lane ends with a row-by-row check against it.
- Seen: S18, 2026-11-29 (eight gaps, a second lane redid the work)
- Guard: the lane brief template asks for the original assignment path

### Check every claim against the executed output, not the prose around it
- Why: a first draft quoted numbers from the wrong prompt version and a scripted transport as a real API call; the
  surrounding notebook text described a run that did not match the executed cells.
- How: take each number from the executed cell output and name the cell; label scripted or mock runs as simulated.
- Seen: S18, 2026-11-29 (three errors caught by the second pass)
- Guard: none yet (candidate: an evidence README that maps each number to a cell, checked before ship)

### Hide the GPU when a brief asks for CPU
- Why: the PyPI build of torch uses a local GPU silently, so a "CPU" run was not a CPU run.
- How: set `CUDA_VISIBLE_DEVICES=""` for the whole run; do not set `MPLBACKEND=Agg` when executing notebooks, it stops
  nbclient from capturing figures.
- Seen: S18, 2026-11-29
- Guard: none yet

### Write interpreter and tool paths in full in guarded commands
- Why: the ship guard refuses a command whose name comes from a shell variable (`$c --version` in a loop), since it
  could be git or gh.
- How: write each command out; loop over arguments, not over command names.
- Seen: S18, 2026-11-29
- Guard: the ship guard (works as designed); this note explains the refusal

### Update the calendar in the same session as a decided time change
- Why: a review moved to 18:30 in the plan files, but the recurring calendar event stayed at 19:30, so the morning
  report read a clash with a class that did not exist.
- How: when Nghiep decides a block's time, change the calendar series in the same session and check two occurrences.
- Seen: S18, 2026-11-29
- Guard: none yet (candidate: weekly review step 1 compares routine.yaml times with the calendar)

### Type community posts without Markdown list markers
- Why: a web composer turned `1.` and `- ` into lists and kept the typed marker, giving "2. 2." and "• -"; a fix with
  Backspace merged two list items.
- How: type references as `[1]`, `[2]` and points as plain paragraphs; read the editor's accessibility tree before
  publishing, and discard and retype rather than patch.
- Seen: S18, 2026-11-29
- Guard: none yet


## Session S20 (2026-12-01)

### Unescape text nodes only when rebuilding an HTML page with inline scripts
- Why: `html.unescape` over a whole HTML file turned the escape table inside an inline `esc()` function into raw
  characters and broke the script.
- How: unescape text nodes only, then open the page headless and check the console for errors.
- Seen: S20, 2026-12-01
- Guard: none yet (candidate: a headless console check after every slide rebuild)

### Keep long-job inputs out of /tmp on WSL
- Why: a WSL out-of-memory restart wiped `/tmp` in the middle of a multi-hour render, with its venv and inputs.
- How: keep venvs, inputs and render scripts for long jobs in `~/.cache/<job>/` and write outputs straight to their
  final folder; run one heavy job at a time.
- Seen: S20, 2026-12-01
- Guard: memory note on one heavy job at a time (updated)

## Session S21 (2026-12-02)

### Make every standing daily job a numbered step of the morning ritual
- Why: the daily video lanes were not queued on two days in a row because the decision lived only in a memory note
  and a session log, and the morning ritual had no step for it.
- How: when a recurring job is agreed, add it as a numbered step in `skills/daily-start` in the same session.
- Seen: S21, 2026-12-02 (videos missed on 2026-12-01 and 2026-12-02)
- Guard: daily-start steps 11 (videos) and 12 (outbound comments), ecosys#93

### Drive a page through its own DOM when the browser window is hidden
- Why: with the browser window behind other windows, screenshots came back grey, element refs went stale between
  calls and coordinate clicks did nothing, so comment boxes and menus never opened.
- How: open the target page directly by URL, insert text with `execCommand('insertText')`, fire the full pointer and
  mouse event sequence on the button, and read the result back from the page text; press a real key only for the
  final send.
- Seen: S21, 2026-12-02
- Guard: none yet (seen once)

### Keep each line of a narrated lesson under about 80 characters
- Why: long essay and speaking lines made the subtitle drift gate fail on the 90th percentile, although the cues
  followed the audio, and the lesson had to be rendered again.
- How: write one sentence per cue and keep it under about 80 characters before the first render.
- Seen: S21, 2026-12-02
- Guard: none yet (candidate: a length check in the lesson builder)

### Count the day's video uploads before staging more
- Why: the channel refused uploads after about ten videos in one day, so two videos missed their evening slot.
- How: count the videos and Shorts already uploaded today; stage the rest with tomorrow's publish times.
- Seen: S16 2026-11-27, S21 2026-12-02
- Guard: none yet (seen twice: candidate for a check in stage-upload)

## Session S22 (2026-12-03)

### Keep the main session out of lane worktrees
- Why: a `cd` into a lane worktree moved the main session's working directory there, and ship-guard then treated
  the main session as a lane and blocked `gh issue create` and `git push`, even in commands that `cd` back first.
- How: edit worktrees with absolute paths or `git -C`; if the session's directory moved, run a lone `cd <root>`.
- Seen: S22, 2026-12-03 (twice)
- Guard: none yet (candidate: a hint in the ship-guard message)

### When two official rule sources disagree, quote both
- Why: a competition's own rules page and the organiser's repository docs said different things about which model
  may produce the dev artifacts; advice built on one source had to be corrected twice.
- How: quote both, treat the competition host's rules page as binding, and re-check the other before changing advice.
- Seen: S22, 2026-12-03
- Guard: ritual

### Check Vietnamese subtitle drift against speech onsets
- Why: whisper matched Vietnamese words into the previous sentence, so the drift gate failed (p90 about 1.1 s) while
  every cue started within 200 ms of a speech onset.
- How: cross-check a failing cue against ffmpeg silencedetect onsets before treating it as drift.
- Seen: S22 d2l unit 1 and unit 2, 2026-12-03
- Guard: seen twice → P7: nghiep-motion-studio#30

### Open the lane dispatcher with plain `claude`
- Why: a dispatcher opened with `claude --continue` resumed the main session's transcript, took its name and acted
  as a second main session.
- How: start it with `claude` at the root, never `--continue` or `--resume`; check the new peer's name in ListAgents
  before sending it work.
- Seen: S22, 2026-12-03
- Guard: ritual (candidate: a line in the dispatcher brief and the main-session runbook)

### Split loop pairs explicitly in zsh
- Why: `for p in "a 1" "b 2"; do set -- $p` does not split words in zsh, so `$2` was empty and a background CI
  watcher waited forever on a PR that did not exist.
- How: use `repo:n` strings with `${r%%:*}` and `${r#*:}`, or run the loop under `bash -c`.
- Seen: S22, 2026-12-03
- Guard: none yet

### Dispatch one run at a time in a concurrency group
- Why: GitHub Actions keeps only one pending run per concurrency group, so four upload runs dispatched back to back
  cancelled the two in the middle.
- How: dispatch `youtube-upload` runs one at a time and wait for each with `gh run watch`.
- Seen: S22, 2026-12-03
- Guard: none yet

### Re-run an upload once after a playlist 409
- Why: YouTube answers the playlist insert for a batch's main video with HTTP 409 "The operation was aborted";
  the video is up but the run ends "Complete: no".
- How: re-run the same tag once; finished items are kept, so nothing is uploaded twice.
- Seen: S21 2026-12-02, S22 2026-12-03 (twice)
- Guard: seen three times → P7: a retry in lab-to-prod's uploader (task suggested in S22)

### Cap a task's total tokens before a paid agent run
- Why: in a benchmark dev run three tasks sent 60-68 M input tokens each, scored 0, and used most of the model
  budget, so the spend cap paused the model for the tasks after them.
- How: give the harness a total input-token budget per task (stop and write the summary when it is used up) and
  pick its size per kind of task; 8 M was too tight for multi-step calculation tasks.
- Seen: S23, 2026-12-04
- Guard: a `TOKEN_BUDGET` setting in the harness

### Read the agent log before calling a fast failure a harness bug
- Why: six tasks that "exited with an error" after 7-19 s were the model proxy returning 403 "spend cap breached",
  not a bug in the harness.
- How: grep the proxy log and the task's agent log for 403 or quota errors before debugging the code.
- Seen: S23, 2026-12-04
- Guard: none yet

### A cloud spend cap is a monthly total
- Why: a spend cap counts the month's gross cost so far; raising it to the amount you want to add spends far
  more than planned, and an enforced cap must be lifted by a person before its amount can change.
- How: set the new cap to (spent so far + what may still be spent), keep a margin under the free credits left, and
  ask the account owner to lift and edit it.
- Seen: S23, 2026-12-04
- Guard: ritual

### Open a LinkedIn comment box with a real click
- Why: a script `.click()` on a post's Comment button does not open the editor, so the comment never posts.
- How: scroll the button into view, click its coordinates with a real click, then fill the editor and submit.
- Seen: S23, 2026-12-04
- Guard: none yet

### Install docker-buildx on an Ubuntu benchmark VM
- Why: with Ubuntu's `docker.io` alone, BuildKit is on but the buildx component is missing, so no task image
  built; a full benchmark run marked every task unmeasured and the VM shut down after an hour.
- How: install `docker-buildx` next to `docker.io` and `docker-compose-v2`, and check `docker buildx version` in
  the set-up script before starting a run.
- Seen: S23, 2026-12-04
- Guard: the VM set-up script installs and checks it

## Session S24 (2026-12-05)

### Restack stacked PRs on main after each squash
- Why: `tools/ship/stack-merge` squashed the bottom PR, then `update-branch` of the next one failed with HTTP 422:
  the stack held the original commit and main held its squash, and both touch the same lines.
- How: after each squash, `rebase --onto origin/main <squashed commit>` the remaining branches, retarget them to
  main, wait for checks, merge the bottom PR; or ship a lane's commits as one PR.
- Seen: ple-harness#16-#21, 2026-12
- Guard: none yet (stack-merge could restack by itself)

### Dry-run every pre-run check of a new cloud run kit before a long run
- Why: a run kit written and unit-tested without a cloud call stopped twice at launch: an env var for the task subset
  was not passed to the VM unit, then an image check expected an image the benchmark kit never builds.
- How: run the kit's `plan`, then read the first two minutes of the real run log (task list, image check line)
  before leaving it; prefer a 1-task pilot of the exact mode.
- Seen: ple-harness#36, #37, 2026-12
- Guard: none yet (the watcher could grep the image-check line)

### Put benchmark Docker images on SSD and size build timeouts from the last run
- Why: task images of 3-8 GB built for 8 h on a pd-standard disk and 5 of 29 tasks hit a 60-min build timeout,
  though all of them built on an earlier VM.
- How: pd-balanced or pd-ssd within quota, a build timeout from the slowest build seen, and save built images
  (`docker save | zstd` to object storage) so a new VM loads instead of rebuilding.
- Seen: PLE final run 1, 2026-12
- Guard: the run kit defaults to pd-balanced and a 3-hour build limit (ple-harness#32)

### Benchmark outputs can carry sandbox secrets: allowlist them by fingerprint, not by path
- Why: an agent copied task-container database dumps (signing keys, API keys generated per run) into its
  deliverables; the pre-push gitleaks hook blocked the entry branch, and once pushed, CI on every later PR scanned
  that ref too and failed.
- How: confirm the values are generated per run (compare two runs), push the entry once with a one-off config kept
  outside the repo, then add the exact fingerprints to `.gitleaksignore` on `main` so CI and the pre-public
  full-history scan stay green without widening any rule.
- Seen: ple-harness entry commit, 2026-12
- Guard: `.gitleaksignore` with one line per approved finding and a comment naming who approved it

### Check a claim about a third party before it goes into prep material
- Why: a remark that a company "already has a chatbot" went straight into interview prep; its site only had a
  phone link and a chat link to a personal number.
- How: open the source (site, profile, document) before writing the claim; if it cannot be checked, label it
  "(said, not checked)".
- Seen: 2026-12-06
- Guard: none yet (ritual)

## Session S26 (2026-12-07)

### Gate cleanup on the merge verdict, not on a pipe's exit status
- Why: `tools/ship/merge N | tail -1 && cleanup` removed the worktree and deleted the local branch although the merge was REFUSED → the exit status of a pipeline is the last command's (`tail`, 0).
- How: run the merge alone, or use `set -o pipefail`, or grep the `VERDICT: MERGED` line before any cleanup.
- Seen: S26, 2026-12-07 (ops#202; no loss, the branch was pushed)
- Guard: none yet

### A check run can stay in_progress after its workflow run finished
- Why: the `yaml` check showed `in_progress` with conclusion `success` while its run was `completed`, so the merge tool refused the PR as pending → a stale check-run status on GitHub's side.
- How: compare `gh run list` (run status) with the commit's check-runs; if the run is done, `gh run rerun <run-id>` refreshes the checks.
- Seen: S26, 2026-12-07 (ops#202)
- Guard: none yet

### Run a video with an unchecked fact check in three steps
- Why: a full `just lesson` or `just explainer` run stops at the scenes step while the fact-check draft is unchecked, so the first run of a lane fails.
- How: `--until subtitles`, then `just gate`, then `--from shorts`; the fact check stays for Nghiep to read.
- Seen: S22, 2026-12-03; S26, 2026-12-07
- Guard: none yet (candidate: a `--draft-factcheck` flag in nghiep-motion-studio)

## Session S27 (2026-12-08)

### Rerun the gate and the Shorts step after a new render
- Why: after a fix and a new render, `gate.json` and the Shorts still came from the older mp4, so the checks passed on a file that was no longer the video.
- How: after any re-render, run `just gate` and `--from shorts` again, and compare the mp4 time with the gate and Shorts outputs.
- Seen: lane ms-videos-0812, 2026-12-08
- Guard: none yet (candidate: the gate and Shorts steps warn when the input mp4 is newer than their outputs)

### When workflow agents fail on an account switch, do the work inline
- Why: every agent of a workflow failed with "This session belongs to another account", after the main session had already waited for them → the client's account changed between launch and run.
- How: read the failure list first; if it names the account, do the work in the main session (or relaunch after a new user message) instead of resuming the same run. Partial scratch files from the failed agents can still be reused.
- Seen: S26, 2026-12-07; S27, 2026-12-08 (twice)
- Guard: none yet

### Name scratch scripts after their job, never after a standard module
- Why: a scratch script named `html.py` shadowed the standard `html` module, so `markdown_it` failed with a circular import.
- How: use names like `render_md.py`; run scratch scripts with `python -I`.
- Seen: S27, 2026-12-08
- Guard: none

## Session S28 (2026-12-09)

### Check every fact-check claim against its source, even after approval
- Why: the owner approved three fact checks in one batch; a claim-by-claim check against the sources then found two narration errors (a loss count that merged two causes, an assumption that contradicted its own arithmetic).
- How: before ticking a reviewed fact check, a read-only agent compares each claim and the narration with the cited source; fix and re-render what is wrong, then tick.
- Seen: S28, 2026-12-09; S34, 2026-12-15 (independent re-checks of four fact checks found five narration errors, all re-rendered before ticking)
- Guard: none yet (candidate: a verify step in the video lane brief)

### Keep each fact-check claim on one line
- Why: the gate's claim pattern reads one line, so a "source:" on a wrapped continuation line counted as missing and the gate failed with "claims without a source".
- How: write or unwrap every `- [x] ... - source: ...` claim onto a single line.
- Seen: S28, 2026-12-09
- Guard: none yet (candidate: the gate joins indented continuation lines)

### Pass the topic file when staging a video gated with a non-default window
- Why: `stage-upload` refuses a gate run whose duration limits differ from the defaults unless the topic file names that window.
- How: stage explainers with `--topic <job>/explainer/topic.json` and lessons with `--topic <job>/lesson/topic.json --playlist "<lesson playlist>"`; run the python module directly when the playlist title has spaces (the just recipe splits it).
- Seen: S28, 2026-12-09
- Guard: none

### Wait on a detached render with a marker file, never pgrep -f
- Why: a render started under setsid sent no background notice, and a wait loop on `pgrep -f` matched its own shell line, so a lane sat idle for hours.
- How: start renders as `setsid nohup sh -c "<cmd>; echo EXIT $?" > log` and poll `grep -q "^EXIT" log` in calls under about 170 s.
- Seen: S28, 2026-12-09 (twice)
- Guard: none yet (candidate: a line in the video lane brief template)

### Keep a lesson script near 190 words for the 30-minute gate
- Why: a script of about 260 words, played three times, rendered at about 1920 s, over the 1800 s limit.
- How: aim for 190–200 words.
- Seen: S28, 2026-12-09
- Guard: none

### Chart values and flow labels in explainer cards
- Why: values in the millions render in e-notation and a full bar clips its label; a comma inside a `[flow]` node splits the node.
- How: show large numbers on a points card; no commas in flow node labels.
- Seen: S28, 2026-12-09
- Guard: none

### Public-repo commits carry only the Co-Authored-By trailer
- Why: a session link trailer breaks the public-safe rule and the commit is refused.
- How: say this in every lane brief for a public repo.
- Seen: S28, 2026-12-09
- Guard: commit classifier (refuses the commit)

### Rebuild auto claims after a narration edit moves lines
- Why: explainer auto claims cite line numbers; an edit that shifted lines left them pointing at old lines.
- How: rebuild the auto claims from a fresh `--build-only` draft, then merge them under the hand-checked claims.
- Seen: S28, 2026-12-09
- Guard: none

### Narrated explainer descriptions miss the post and work links
- Why: `description_intro` returns early for clone-voice narration, so the description lost the post link and the merged-work links.
- How: pass a `--description-file` with the links at staging until the builder is fixed.
- Seen: S28, 2026-12-09
- Guard: none yet (candidate: issue in nghiep-motion-studio)

### Leave a worktree directory before pushing
- Why: with the shell inside a lane worktree, ship-guard treats the main session as a lane and blocks `git push`, even with `git -C`.
- How: `cd` to the workspace root in its own command, then push.
- Seen: S28, 2026-12-09
- Guard: ship-guard (blocks the push)

### One heavy job at a time also covers other sessions
- Why: a test run from another session held about 4 GB while a render waited; memory pressure later restarted the editor and agent sessions (kernel OOM count stayed 0).
- How: check `free -m` for at least 4 GB before a render, keep at most three agent sessions open, and pause other heavy jobs while rendering.
- Seen: S28, 2026-12-09
- Guard: none

### Browser tabs freeze when the host is short of memory
- Why: social-site tabs stopped responding (screenshots and scripts timed out) while the host had about 1 GB free.
- How: open a fresh tab, and retry later when memory is back, instead of repeating actions on the frozen tab.
- Seen: S28, 2026-12-09 (twice)
- Guard: none

### Ask an agent session for a status before resending
- Why: the dispatcher terminal changed names after a restart (a8 → f7 → f0), so a message to the old name failed.
- How: run ListAgents first and send to the current dispatcher name.
- Seen: S28, 2026-12-09
- Guard: none

### Dispatch youtube-upload runs one at a time
- Why: the workflow's concurrency group keeps one pending run, so a third dispatch cancelled the queued second one.
- How: dispatch the next `youtube-upload` run only after the previous one finishes.
- Seen: S28, 2026-12-09
- Guard: none yet (candidate: a helper that dispatches and waits per tag)

### Fix a hot clone-voice line by rewording it
- Why: clone-voice output is deterministic per text, so re-running the voice step gives the same waveform and the same true peak above -1 dBTP after the AAC encode.
- How: find the peak in the final audio, map it through timeline.json, and reword that line.
- Seen: S28, 2026-12-09
- Guard: the loudness gate

### Video card limits
- Why: in a [points] card an item that starts with "Source" becomes the source caption, and a code card of about 12 lines with long URLs overflows the panel.
- How: start no bullet with "Source"; keep code cards to about 10 wrapped lines.
- Seen: S28, 2026-12-09
- Guard: none yet

### Retry a clone CUDA "unknown error" from the voice step
- Why: the error is transient and each attempt keeps the finished lines.
- How: retry with `--from voice` up to 3 times before treating it as a real failure.
- Seen: S28, 2026-12-09
- Guard: none yet

### Read video status from the last session's record, not from a PR body
- Why: a morning report said a video fact check still waited for approval because the PR body said so; the PR body was written when the PR opened, and the previous session's checklist already recorded the check and the upload.
- How: take video status from the previous session's finished checklist and the count of unticked `- [ ]` lines left in `factcheck.md`.
- Seen: S29, 2026-12-10
- Guard: none yet

### Copy the reviewed fact check into the job before the gate
- Why: the gate reads the job folder; a reviewed `factcheck.md` left only in the sample folder fails the gate.
- How: copy it into the job folder first; to regenerate a draft, move the reviewed file aside and merge the By-hand lines back.
- Seen: S29, 2026-12-10
- Guard: none yet

### Estimate lesson length from word count before rendering
- Why: a lesson ran outside the gate window after a full render.
- How: about 0.775 s per spoken word; check with `--build-only` before the render.
- Seen: S29, 2026-12-10; S30, 2026-12-11 (a lesson planned 2,015 s against an 1,800 s limit; ~20 min of render lost)
- Guard: the duration gate (after the render only); repeat → planned-length check after the voice step (motion-studio issue)

### Put helper scripts in files, not computed commands in heredocs
- Why: ship-guard rejects command names it cannot read statically, even inside a python heredoc.
- How: write the helper to a file under the session folder and run the file.
- Seen: S29, 2026-12-10
- Guard: ship-guard

### A session GH_TOKEN can override the gh login
- Why: `git push` and private-repo calls returned 403 because a fine-grained token in the session environment took precedence over the signed-in account.
- How: run git and gh with `env -u GH_TOKEN`, and push from the main clone, not a lane worktree.
- Seen: S29, 2026-12-10; S30, 2026-12-11 (every push and private-repo call of the day)
- Guard: none yet (find where the token is set); repeat → candidate for a hook warning

### BBC 6 Minute English pages are dated by the Thursday release
- Why: a listening link used a date that was not a Thursday and pointed at no episode.
- How: take the `ep-YYMMDD` date and title from the official RSS feed, not from a list.
- Seen: S29, 2026-12-10
- Guard: none yet

### Keep GPU clients in WSL to one at a time
- Why: a Windows bugcheck 0x10E (VIDEO_MEMORY_MANAGEMENT_INTERNAL) rebooted the laptop while an NVENC render ran beside a headless browser with a GPU process, after GL/EGL probes had left dxg ioctl errors.
- How: browsers in WSL run with `--disable-gpu`, no GL/EGL in WSL, and every GPU user (TTS, whisper on CUDA, NVENC) runs under the GPU lock.
- Seen: S30, 2026-12-11
- Guard: the lock runbook of the session (one GPU lock, one CPU lock); NVENC paused until a driver update

### Never nest two flock calls
- Why: `flock A flock B cmd` holds lock A while it waits for B and blocks every other job that needs A; killing only the outer flock leaves the inner one holding A.
- How: one lock per command; chain batches instead of nesting; when you stop one, stop the inner flock too.
- Seen: S30, 2026-12-11
- Guard: none yet

### Benchmark one clip before moving a step to the GPU
- Why: NVENC in short-lived per-clip ffmpeg processes was slower (0.7–2.4 s session open under WSL2 against a sub-second libx264 encode) and made files twice as large.
- How: time one real clip on both paths before changing a step or a brief.
- Seen: S30, 2026-12-11
- Guard: none yet

### Run a device once before documenting it
- Why: whisper `--device cuda` failed (libcublas.so.12 not on the loader path) after it had been written into the runbook.
- How: run the command on the device once, then write it down.
- Seen: S30, 2026-12-11
- Guard: motion-studio falls back from auto to CPU; CUDA libraries are preloaded

### PR titles have no perf type
- Why: a PR titled `perf: ...` failed the pr-title check.
- How: use `refactor:` for speed-ups (allowed: feat, fix, chore, refactor, docs, test, ci).
- Seen: S30, 2026-12-11
- Guard: the pr-title check

### A queue upload run stores every batch in one artifact
- Why: finish-upload looked for a run and artifact named after one tag, but a queue run keeps `youtube-upload-queue/<tag>/result.json`.
- How: read the queue artifact, or pass `--result` with that file.
- Seen: S30, 2026-12-11
- Guard: motion-studio reads queue artifacts in finish-upload (merged)

### Wait for every required check to exist before merging
- Why: a wait-then-merge helper read "no pending checks" right after a push, before CI had created the new checks, so the merge tool refused (checks missing).
- How: wait until each required check is listed and passing, then call the merge tool.
- Seen: S30, 2026-12-11
- Guard: the local helper now counts the required checks; the merge tool refuses missing checks

### just recipes split arguments that contain spaces
- Why: `just stage-upload ... --playlist "English for engineers — learn with me"` failed because the recipe passes its arguments unquoted.
- How: call `python3 -m motion_studio ...` directly when a value has spaces, or quote the arguments in the justfile.
- Seen: S30, 2026-12-11
- Guard: none yet

## Session S31 (2026-12-12)

### Read a check's whole section before reporting it
- Why: the morning report piped `just jobs-check` through `grep | head -15`, so the 30-day list showed one row and
  nine more closure proposals were left out of the report the owner approved.
- How: when a report quotes a check, print the whole section (for example `sed -n '/30-DAY/,/FOLLOW-UPS/p'`) and count
  its rows; truncate only text you have already read in full.
- Seen: S31, 2026-12-12; S32, 2026-12-13 (the morning check piped the output through `tail -30`; the hidden block held
  one record already on hold, so no harm)
- Guard: approved at the 2026-W50 review: a daily-start step that copies the 30-DAY CLOSURES block verbatim (ecosys
  item of 2026-W51); until then, read the check from the top

### Background watchers need a timeout
- Why: a lane left two `until grep EXIT log; do sleep 5` watchers running after it stopped and restarted the render,
  so the marker never came and the lane showed "waiting on 2 shells" after its report.
- How: wrap every watcher in `timeout 3h ...`; the orchestrator checks a lane's shells before closing the day.
- Seen: S30, 2026-12-11
- Guard: none yet (candidate: the dispatcher brief requires `timeout` on watchers)

## Session S32 (2026-12-13)

### Read the clock before writing a time
- Why: the review file and the live checklist recorded a decision window of 12:3x–13:0x when the clock said 12:0x–12:2x;
  the time had been estimated from how much work seemed done (fixed before merge).
- How: run `date '+%H:%M'` right before writing an hh:mm into a log, checklist, agenda, review or inbox line.
- Seen: S32, 2026-12-13; S33, 2026-12-14 (checklist got 10:5x and 11:0x for work done at about 10:2x); S34, 2026-12-15
  (a lane start written as 12:1x when the lane log said 11:08; corrected the same afternoon)
- Guard: none yet; seen three times, so it is overdue (P7). From S34 on, checklist lines are written with
  `$(date +%H:%M)` in the command; the hook or helper is on the W51 review agenda. Candidate for review W51: write times only through a helper that
  stamps `date '+%H:%M'` itself (for example `echo "- $(date +%H:%M) ..." >> checklist.md`), never a typed hh:mm.

## Session S33 (2026-12-14)

### Resolve where a disk file really lives before giving cleanup steps
- Why: the morning report said the WSL disk file sat on drive C and that compacting it would free C; a later check
  found its folder is a junction to drive D, and the file carries the EFS "Encrypted" attribute because the distro
  was moved with Windows' "save new apps to" setting. diskpart then refused to attach it ("encrypted and the user
  does not have the ability to decrypt it"), `cipher /d` failed, and `wsl --manage --set-sparse` is disabled by WSL
  itself for data-corruption risk. Three rounds of steps went to Nghiep before this was known.
- How: before advising on a large file, read `(Get-Item <folder>).LinkType`/`.Target` and the file's attributes and
  sparse flag (`fsutil sparse queryflag`). If the WSL disk is EFS-encrypted, say up front that compaction will not
  work and offer only safe options.
- Seen: S33, 2026-12-14
- Guard: none yet

### A session that runs inside WSL cannot supervise steps that need WSL stopped
- Why: compaction and `wsl --export` need every WSL client closed. Each message Nghiep sent through VS Code (WSL
  remote) restarted WSL, so diskpart said the file was in use and two exports failed with `RPC_S_CALL_FAILED` at about
  1.5 GB.
- How: when a step needs `wsl --shutdown`, give the full sequence in one message, say that this session will stop and
  must not be messaged until the step is done (follow on a phone instead), and list what restarts WSL (VS Code, Kiro,
  Docker Desktop, Windows Terminal tabs).
- Seen: S33, 2026-12-14
- Guard: none yet

## Session S34 (2026-12-15)

### Turn off AAC noise substitution for narration
- Why: a re-rendered lesson failed the gate at +0.9 dBTP although its mix was mono and clean; ffmpeg's native AAC
  encoder has perceptual noise substitution on by default and filled high bands with separate random noise per
  channel, which made a 0.5 ms burst in one channel (side peak -17.9 dB, -46.6 dB with it off).
- How: pass `-aac_pns 0` on every AAC encode; before fixing a peak, compare L/R and spectra of the source mix, the
  loudness-normalised mix and the decoded AAC to find the stage that made it.
- Seen: S34, 2026-12-15 (one full re-render was spent on the wrong stage and came out at -16.5 LUFS)
- Guard: nghiep-motion-studio tests (`aac_args` in the render mux and the Shorts encode, #107)

### Measure the encoded file, not the loudness filter's report
- Why: in dynamic mode `loudnorm` reported -2.0 dBTP for a mix that measured -0.98 dBTP as WAV, and the encode added
  more; a peak fix that ignores integrated loudness then cost about 2 LU.
- How: after the mux, measure the finished file the way the gate does; any correction re-checks both true peak and
  integrated loudness. Check the peak-to-loudness ratio before asking for linear mode (TTS lessons run about 21 dB).
- Seen: S34, 2026-12-15
- Guard: nghiep-motion-studio render step 6 and its tests (#107)

### A commit message is not evidence that something failed
- Why: a lesson and a video told a "CI failed in every job" story taken from a commit message; the checksum file the
  script fetched used the format it expected, and no CI run had ever failed.
- How: cite the code, the tests or a recorded run for a claim about what broke; drop the story when none exists.
- Seen: S34, 2026-12-15
- Guard: none yet

### Look for an earlier video of the same source before briefing a specialty video
- Why: a specialty brief used a lecture that already had a video three days earlier; the new one repeated its
  pattern names and was published as part 2.
- How: grep `samples/` for the lecture or article before writing the brief; pick a new source or say "part 2".
- Seen: S34, 2026-12-15
- Guard: none yet

### Write "merged" only after the merge tool says so
- Why: a record said a PR was merged while `tools/ship/merge` had refused it because a check was still running.
- How: chain the record after the merge with `&&` and a check for `VERDICT: MERGED`; read the verdict line before
  writing state anywhere.
- Seen: S34, 2026-12-15
- Guard: none yet

## Session S35 (2026-12-16)

### Match the comment editor to the post before sending
- Why: a helper climbed the page to the nearest Comment button; the target post showed no comment count yet, so the
  helper opened the editor of another post and one comment landed under the wrong author.
- How: accept only a container that holds exactly one post, check a key phrase of that post, then send. Read the
  result after each send.
- Seen: S35, 2026-12-16
- Guard: `skills/daily-start/references/chrome-recipes.md`, LinkedIn

### Use the profile page for an invitation that needs a note
- Why: the Connect button on a company's People page sent the invitation at once, without asking for the approved note.
- How: open the person's profile, then More, Connect, Add a note.
- Seen: S35, 2026-12-16
- Guard: `skills/daily-start/references/chrome-recipes.md`, LinkedIn

### Name the file that is really attached
- Why: the attachment line of 11 posts named an HTML file while the attached file was a ZIP that holds it, so a
  reader had to guess the unzip step. All 11 were edited the same evening.
- How: when a pack builder changes the attached file type, change the sentence that describes it in the same step.
- Seen: S35, 2026-12-16
- Guard: none yet; candidate: the pack builder compares the line with the attached file name

### A pipe hides the exit code of the merge tool
- Why: `tools/ship/merge ... | tail -3 && <cleanup>` went on after a REFUSED verdict, because the exit code was
  that of `tail`. The worktree and the local branch were removed before the merge; the pushed branch saved the work.
- How: start such a command with `set -o pipefail`, or check for `VERDICT: MERGED` before any cleanup. For
  lab-to-prod pass `--require validate`.
- Seen: S35, 2026-12-16 (the missing `--require validate` is a repeat of an earlier lesson)
- Guard: none yet; candidate: the merge tool reads the required checks per repo from `repos.yaml`

### Scheduled prompts die with the session
- Why: session-only scheduled prompts were lost when the machine crashed, so two posts went out hours late.
- How: write each planned time in the live task list, and compare that list with the scheduler after any restart.
- Seen: S35, 2026-12-16
- Guard: `skills/session/SKILL.md`, live task list

## Session S36 (2026-12-17)

### Check which field has focus before typing a mail body
- Why: a script focused the last text box of the window, so the body went into the mail client's writing-assistant
  box and the assistant wrote its own version into the draft. Nothing was sent; the draft was cleared and typed again.
- How: click in the body, check that the focused element is labelled "Message Body", type, then compare a hash of the
  body with the approved text. If Send does nothing, check the Sent folder, then press Ctrl+Enter in the body once.
- Seen: S36, 2026-12-17
- Guard: `skills/daily-start/references/chrome-recipes.md`, Gmail

### Check that the builder can do what the brief asks before briefing lanes
- Why: the lesson builder wrote a fixed title and a fixed welcome, so two hard rules of a weekly video brief needed a
  code change in the middle of the lane.
- How: before a brief, run the builder once on one item and compare its output with each hard rule of the brief.
- Seen: S36, 2026-12-17
- Guard: none yet

### Use synthetic values in public commit messages
- Why: the first commit message of a fix quoted two numbers from private data; it was amended before the push. The
  denylist does not know such numbers.
- How: write examples in public commits, PRs and issues with made-up values, even when the bug came from private data.
- Seen: S36, 2026-12-17
- Guard: none yet; read the message once more before every push to a public repo

### Measure a timing fix again after a month
- Why: a late-cron fix was called done after one good morning; a count a month later showed 15 of 26 mornings on time.
- How: when a timing fix ships, give it a date for a second count and put that date on the issue.
- Seen: S36, 2026-12-17
- Guard: lab-to-prod#96

### Find a LinkedIn post by its opening sentence, not by a product name
- Why: clicks by screen position broke when the window changed size; a search by a product name nearly picked another
  post about the same product; one draft was dropped because an earlier comment already made the same point.
- How: find the post by its first sentence, open the editor with the "Comment" button inside that post, read the
  comments already there, type, compare the text with the approved draft, then send.
- Seen: S36, 2026-12-17
- Guard: `skills/daily-start/references/chrome-recipes.md`, LinkedIn

### Check "CPU only" at the device, not at the flag
- Why: a voice run asked for the CPU still opened the GPU device under WSL (`/dev/dxg`). The pipeline did not pass
  `--device` to the voice step, so the engine chose auto; every engine's close() asked torch for a GPU; and a library
  under the text-to-phoneme step asks at import time. `CUDA_VISIBLE_DEVICES=""` alone does not stop any of these.
- How: watch the job's processes for an open `/dev/dxg` in the first seconds; for torch, set
  `PYTORCH_NVML_BASED_CUDA_CHECK=1` with the empty `CUDA_VISIBLE_DEVICES` before the first import; for a hard
  guarantee, run the job in `unshare -U -r -m` with `/dev/null` bound over `/dev/dxg`.
- Seen: S36, 2026-12-17 (two runs stopped by the device check)
- Guard: nghiep-motion-studio#118; the run gate checks `/dev/dxg` by device number

## Session S37 (2026-12-18)

### Keep every read and search inside the workspace root
- Why: a tool call reached another project folder under `~/projects` (a search rooted too wide, or a path outside the
  root) → the rule "workspace tools never touch them" was only text in `machine-notes.md`, and nothing blocked it.
- How: search from `.` or a child folder of the workspace; work on another project in a session opened in that folder.
- Seen: ecosys#140, 2026-12-18
- Guard: hook .claude/hooks/workspace-boundary-guard.py
