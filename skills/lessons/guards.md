# Guarded lessons

Lessons whose mistake a merged hook, CI check, test or tool now blocks for the whole class (skill `lessons` §5).
Each entry keeps its rule, Why and Seen; its Guard names the file, the test and the PR. Read the entry before
loosening or removing that guard. `tools/lessons/check` fails when a guard path named here for this repo is
gone. Paths in another repo are written `<kind> <repo> <path>`.

## Shell and session

Hooks under `.claude/hooks/` that block agent shell and session slips.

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
- Guard: hook .claude/hooks/ship-guard.py (blocks the push from a shell left in a lane worktree and tells the main
  session to `cd` back; test .claude/hooks/tests/test_ship_guard.py test_shell_left_in_a_worktree); hook
  .claude/hooks/shell-guard.py (blocks a main-session lone `cd` into a lane worktree; test
  .claude/hooks/tests/test_shell_guard.py LaneCdTest), ecosys#146; hook .claude/hooks/session-start-check.py (warns
  when a session starts in a worktree)

### Write the interpreter path out in full under ship-guard
- Why: `P=.../.venv/bin/python; $P tools/...` was blocked by ship-guard ("command whose name is computed by the
  shell") in a lane and in the main session → the hook refuses command names built from shell variables.
- How: write `.venv/bin/python` (or the absolute path) literally in each command.
- Seen: workspace session 11, 2026-11-20 (a ledger lane, then the main session)
- Guard: hook .claude/hooks/ship-guard.py (refuses command names computed by the shell; test
  .claude/hooks/tests/test_hardening_r3.py test_block_main_computed_tool_names); this entry explains the refusal

### The orchestrator pushes a lane branch from the main clone
- Why: `ship-guard` treats every command run inside `.tmp-session/wt/` as a lane and blocks `git push`, even when
  the orchestrator runs it.
- How: commit in the worktree, then `git -C <main clone> push -u origin <branch>`.
- Seen: ops#68, 2026-11-22
- Guard: hook .claude/hooks/ship-guard.py (blocks the push from a shell left in a lane worktree and tells the main
  session to `cd` back; test .claude/hooks/tests/test_ship_guard.py test_shell_left_in_a_worktree); hook
  .claude/hooks/shell-guard.py (blocks a main-session lone `cd` into a lane worktree; test
  .claude/hooks/tests/test_shell_guard.py LaneCdTest), ecosys#146; hook .claude/hooks/session-start-check.py (warns
  when a session starts in a worktree)

### Write text that names the denylist path with the Write tool, not in a Bash command
- Why: secret-path-guard scans command text for the path, so a heredoc that edited docs mentioning it was blocked.
- How: edit such docs with Write/Edit or a script file.
- Seen: ecosys#8, 2026-11-17
- Guard: hook .claude/hooks/secret-path-guard.py (scans Bash text for the path by design; test
  .claude/hooks/tests/test_secret_path_guard.py test_block_denylist_in_bash, test_pass_text_mentions); this entry
  explains the refusal

### zsh does not split a variable into words
- Why: `set -- $spec` in a polling loop left `$2` empty under zsh, so the loop spun for 10 minutes on a usage
  error → the agent shell is zsh, and zsh does not word-split unquoted parameters.
- How: use `${=spec}`, `cut`, or `name:number` pairs split with `${s%%:*}` and `${s##*:}`. `mise exec -C <dir>`
  also changes the working directory, so pass absolute file paths to it.
- Also: `git show $C:path` lets zsh apply the `:s` history modifier to `$C`; write `${C}:path`.
- Seen: S10, 2026-11-18; S26, 2026-12-07 (`set -- $x` again, and `$C:src`)
- Guard: hook .claude/hooks/shell-guard.py (blocks unquoted zsh word splits and `$VAR:x` modifiers; test
  .claude/hooks/tests/test_shell_guard.py ZshSplitTest), ecosys#146

### Kill a test process by its PID, never by a command-line pattern
- Why: `pkill -f <pattern>` matched the lane's own shell and killed it (exit 144).
- How: `pgrep -P <parent>` or the PID a launcher printed; or start servers under `timeout N`.
- Seen: S15 lanes psl-26 and ms-13, 2026-11-25; S27, 2026-12-08 (twice: a `pgrep -f` wait loop matched its own shell and never ended)
- Guard: hook .claude/hooks/shell-guard.py (blocks `pgrep -f` and `pkill -f`; test
  .claude/hooks/tests/test_shell_guard.py ProcessTest test_pgrep_full_blocks), ecosys#146

### Leave a lane worktree before pushing from the main clone
- Why: after editing in a lane worktree the session's working directory stayed there, so `git -C <main clone> push`
  was refused by the ship guard as a lane push.
- How: `cd` back to the workspace root in its own command first, then push from the main clone.
- Seen: S17, 2026-11-28
- Guard: hook .claude/hooks/ship-guard.py (blocks the push from a shell left in a lane worktree and tells the main
  session to `cd` back; test .claude/hooks/tests/test_ship_guard.py test_shell_left_in_a_worktree); hook
  .claude/hooks/shell-guard.py (blocks a main-session lone `cd` into a lane worktree; test
  .claude/hooks/tests/test_shell_guard.py LaneCdTest), ecosys#146; hook .claude/hooks/session-start-check.py (warns
  when a session starts in a worktree)

### Write interpreter and tool paths in full in guarded commands
- Why: the ship guard refuses a command whose name comes from a shell variable (`$c --version` in a loop), since it
  could be git or gh.
- How: write each command out; loop over arguments, not over command names.
- Seen: S18, 2026-11-29
- Guard: hook .claude/hooks/ship-guard.py (refuses command names computed by the shell; test
  .claude/hooks/tests/test_hardening_r3.py test_block_main_computed_tool_names); this entry explains the refusal

### Keep the main session out of lane worktrees
- Why: a `cd` into a lane worktree moved the main session's working directory there, and ship-guard then treated
  the main session as a lane and blocked `gh issue create` and `git push`, even in commands that `cd` back first.
- How: edit worktrees with absolute paths or `git -C`; if the session's directory moved, run a lone `cd <root>`.
- Seen: S22, 2026-12-03 (twice); S39, 2026-12-20 (the main session's `cd` into a lane worktree was blocked)
- Guard: hook .claude/hooks/ship-guard.py (blocks the push from a shell left in a lane worktree and tells the main
  session to `cd` back; test .claude/hooks/tests/test_ship_guard.py test_shell_left_in_a_worktree); hook
  .claude/hooks/shell-guard.py (blocks a main-session lone `cd` into a lane worktree; test
  .claude/hooks/tests/test_shell_guard.py LaneCdTest), ecosys#146; hook .claude/hooks/session-start-check.py (warns
  when a session starts in a worktree)

### Split loop pairs explicitly in zsh
- Why: `for p in "a 1" "b 2"; do set -- $p` does not split words in zsh, so `$2` was empty and a background CI
  watcher waited forever on a PR that did not exist.
- How: use `repo:n` strings with `${r%%:*}` and `${r#*:}`, or run the loop under `bash -c`.
- Seen: S22, 2026-12-03
- Guard: hook .claude/hooks/shell-guard.py (blocks `set -- $x` and other unquoted zsh splits; test
  .claude/hooks/tests/test_shell_guard.py ZshSplitTest), ecosys#146

### Name scratch scripts after their job, never after a standard module
- Why: a scratch script named `html.py` shadowed the standard `html` module, so `markdown_it` failed with a circular import.
- How: use names like `render_md.py`; run scratch scripts with `python -I`.
- Seen: S27, 2026-12-08
- Guard: hook .claude/hooks/shell-guard.py (blocks a scratch file named after a standard module; test
  .claude/hooks/tests/test_shell_guard.py FilesTest test_stdlib_names_block), ecosys#146

### Wait on a detached render with a marker file, never pgrep -f
- Why: a render started under setsid sent no background notice, and a wait loop on `pgrep -f` matched its own shell line, so a lane sat idle for hours.
- How: start renders as `setsid nohup sh -c "<cmd>; echo EXIT $?" > log` and poll `grep -q "^EXIT" log` in calls under about 170 s.
- Seen: S28, 2026-12-09 (twice)
- Guard: hook .claude/hooks/shell-guard.py (blocks `pgrep -f` waits; test .claude/hooks/tests/test_shell_guard.py
  ProcessTest test_pgrep_full_blocks), ecosys#146

### Leave a worktree directory before pushing
- Why: with the shell inside a lane worktree, ship-guard treats the main session as a lane and blocks `git push`, even with `git -C`.
- How: `cd` to the workspace root in its own command, then push.
- Seen: S28, 2026-12-09
- Guard: hook .claude/hooks/ship-guard.py (blocks the push from a shell left in a lane worktree and tells the main
  session to `cd` back; test .claude/hooks/tests/test_ship_guard.py test_shell_left_in_a_worktree); hook
  .claude/hooks/shell-guard.py (blocks a main-session lone `cd` into a lane worktree; test
  .claude/hooks/tests/test_shell_guard.py LaneCdTest), ecosys#146; hook .claude/hooks/session-start-check.py (warns
  when a session starts in a worktree)

### Put helper scripts in files, not computed commands in heredocs
- Why: ship-guard rejects command names it cannot read statically, even inside a python heredoc.
- How: write the helper to a file under the session folder and run the file.
- Seen: S29, 2026-12-10
- Guard: hook .claude/hooks/ship-guard.py (refuses computed command names inside a heredoc fed to an interpreter; test
  .claude/hooks/tests/test_ship_guard.py test_block_heredoc_fed_to_shell); this entry explains the refusal

### A session GH_TOKEN can override the gh login
- Why: `git push` and private-repo calls returned 403 because a fine-grained token in the session environment took precedence over the signed-in account.
- How: run raw git and gh with `env -u GH_TOKEN`, and push from the main clone, not a lane worktree. The merge,
  stack-merge, board and ws tools drop the token themselves and need no prefix. Remove a `GH_TOKEN` export from the
  shell startup files.
- Seen: S29, 2026-12-10; S30, 2026-12-11 (every push and private-repo call of the day); lab-to-prod `tools/state_sync.py push`, 2026-12-18 (three failed pushes with no error text);
  S39, 2026-12-20 (blocked; the token was still exported from `~/.zshenv`)
- Guard: hook .claude/hooks/shell-guard.py (blocks git and gh against the org while `GH_TOKEN` is set and shows the
  `env -u GH_TOKEN` form; test .claude/hooks/tests/test_shell_guard.py GhTokenTest
  test_push_and_gh_without_unset_block, test_raw_git_and_gh_still_block_next_to_a_tool), ecosys#146; tools
  tools/ship/merge, tools/ship/stack-merge and tools/ws (every gh and git call runs without GH_TOKEN and GITHUB_TOKEN;
  tests tools/ship/tests/test_merge.py test_cli_gh_runs_without_a_session_token,
  tools/ship/tests/test_stack_merge.py test_gh_and_the_merge_tool_run_without_a_session_token,
  tools/ws/tests/test_ws.py TokenFreeCliTests; shell-guard lets them pass, test GhTokenTest
  test_workspace_tools_pass_without_unset), ecosys#172; tool lab-to-prod tools/state_sync.py (git runs without GH_TOKEN
  and a failed push prints git's error; test tests/test_state_sync.py test_git_runs_without_a_session_gh_token),
  lab-to-prod#113

### Never nest two flock calls
- Why: `flock A flock B cmd` holds lock A while it waits for B and blocks every other job that needs A; killing only the outer flock leaves the inner one holding A.
- How: one lock per command; chain batches instead of nesting; when you stop one, stop the inner flock too.
- Seen: S30, 2026-12-11
- Guard: hook .claude/hooks/shell-guard.py (blocks nested `flock`; test .claude/hooks/tests/test_shell_guard.py
  ProcessTest test_nested_flock_blocks), ecosys#146

### Background watchers need a timeout
- Why: a lane left two `until grep EXIT log; do sleep 5` watchers running after it stopped and restarted the render,
  so the marker never came and the lane showed "waiting on 2 shells" after its report.
- How: wrap every watcher in `timeout 3h ...`; the orchestrator checks a lane's shells before closing the day.
- Seen: S30, 2026-12-11
- Guard: hook .claude/hooks/shell-guard.py (blocks a background watcher loop without `timeout`; test
  .claude/hooks/tests/test_shell_guard.py ProcessTest test_background_watcher_needs_timeout), ecosys#146

### Read the clock before writing a time
- Why: the review file and the live checklist recorded a decision window of 12:3x–13:0x when the clock said 12:0x–12:2x;
  the time had been estimated from how much work seemed done (fixed before merge).
- How: run `date '+%H:%M'` right before writing an hh:mm into a log, checklist, agenda, review or inbox line.
- Seen: S32, 2026-12-13; S33, 2026-12-14 (checklist got 10:5x and 11:0x for work done at about 10:2x); S34, 2026-12-15
  (a lane start written as 12:1x when the lane log said 11:08; corrected the same afternoon); S39, 2026-12-20 (the
  day's list and the weekly review got 18:xx labels when the clock said 17:1x–17:2x; the hook passed them, because
  it then checked only `✅ hh:mm` done-lines with exact minutes in the day's list, not placeholder labels or review files)
- Guard: hook .claude/hooks/clock-guard.py (blocks a done-line time, exact or `hh:mx`, later than the clock in the
  day's list and the weekly review files, and a review's `Finished...:` time dated today; other prose times are not
  checked; test .claude/hooks/tests/test_clock_guard.py test_future_done_line_blocks,
  test_future_placeholder_blocks, test_review_file_future_done_line_blocks, test_review_finished_line), ecosys#146, ecosys#165

### Keep every read and search inside the workspace root
- Why: a tool call reached another project folder under `~/projects` (a search rooted too wide, or a path outside the
  root) → the rule "workspace tools never touch them" was only text in `machine-notes.md`, and nothing blocked it.
- How: search from `.` or a child folder of the workspace; work on another project in a session opened in that folder.
- Seen: ecosys#140, 2026-12-18
- Guard: hook .claude/hooks/workspace-boundary-guard.py (blocks paths in another project folder and wide searches;
  test .claude/hooks/tests/test_workspace_boundary_guard.py), ecosys#141

### Make every standing daily job a numbered step of the morning ritual
- Why: the daily video lanes were not queued on two days in a row because the decision lived only in a memory note
  and a session log, and the morning ritual had no step for it.
- How: when a recurring job is agreed, list it under "Standing daily jobs" in the ops automations file and add it as
  a numbered step in `skills/daily-start` in the same session.
- Seen: S21, 2026-12-02 (videos missed on 2026-12-01 and 2026-12-02)
- Guard: hook .claude/hooks/session-start-check.py (warns at session start, one line per standing daily job with no
  numbered daily-start step; test .claude/hooks/tests/test_daily_jobs.py), ecosys#150; text skills/daily-start
  steps 11 and 12, ecosys#93

### Copy a lane's test command from the repo README or CI
- Why: a brief composed `unittest discover -s <abs>/tests -t <abs-root>`, which fails in a repo whose `tests/` has
  no `__init__.py` → the command was written from memory, not taken from the repo.
- How: paste the test command exactly as the justfile, README or CI workflow runs it, after `env -C <worktree>`
  (`env -C <worktree> ~/.local/bin/mise exec -- just ci` in a repo with a justfile).
- Seen: process-sim-lab lane, 2026-11-18; S15 2026-11-25 (brief said `just ci` in a repo with no justfile); S38,
  2026-12-19 (a brief gave the `--justfile/--working-directory` form that fails `_at-root`)
- Guard: hook .claude/hooks/lane-brief-guard.py (blocks a lane brief whose Test command is not a recipe,
  script or README or CI command of the target repo; logic .claude/hooks/_lanebrief.py; test
  .claude/hooks/tests/test_lane_brief_guard.py test_missing_just_recipe_refused, test_missing_package_script_refused,
  test_justfile_option_form_refused_where_the_root_check_runs;
  a command no README or CI holds only warns),
  ecosys#149

### Check the repo before building what an issue says is missing
- Why: physic-ai-for-everyone#16 said lesson 01 had no exercises, but 4 existed; only the test that runs them was
  missing → the issue's premise was taken as fact.
- How: grep the repo for the thing first; build only the gap and say so in the PR.
- Seen: physic-ai-for-everyone#16, 2026-11-17; process-sim-lab#30, 2026-11-25 (an issue opened from a plan line for
  work merged a week earlier)
- Guard: hook .claude/hooks/lane-brief-guard.py (lane briefs only: blocks a `feat`/`fix` lane brief without a
  `Checked:` line naming the git log and grep check; test .claude/hooks/tests/test_lane_brief_guard.py
  test_build_brief_without_checked_refused), ecosys#149; issue creation (the second Seen case) stays text "Before
  creating" step 2 in skills/core/references/issue-and-brief.md

## Merge and checks

The merge tool, its tests and the PR checks.

### A FAILED verdict from the merge tool is not proof the PR is unmerged
- Why: with `delete_branch_on_merge` on, `gh pr merge --delete-branch` raced GitHub's own branch delete; the squash
  merge went through but gh exited 1 on the 404 delete, so `tools/ship/merge` printed FAILED → the tool trusted the
  exit code of a two-step command.
- How: after FAILED, run `gh pr view <n> --json state,mergeCommit` before any retry. Fix candidate: the tool
  re-reads the PR state after a non-zero exit and reports MERGED when it is merged.
- Seen: ecosys#20 and ecosys#23, 2026-11-13
- Guard: tool tools/ship/merge (re-reads the PR state after a non-zero gh exit; test tools/ship/tests/test_merge.py
  test_merge_error_after_successful_merge_is_merged)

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
- Guard: tool tools/ship/stack-merge (retargets the next PR to main before each merge; test
  tools/ship/tests/test_stack_merge.py test_three_pr_stack_merged_in_order,
  test_without_retarget_github_closes_the_next_pr)

### Rerun a workflow whose check stays pending after the run completed
- Why: a gitleaks job still showed `in_progress` on the PR while its run was `completed` with `success`, so
  `tools/ship/merge` kept waiting → GitHub did not refresh the job status on the check.
- How: if `gh run view <id>` says completed but the check is still pending after 2 min, run `gh run rerun <id>`
  and wait for the new run. Never merge around the tool.
- Seen: ops#33, 2026-11-16; S38, 2026-12-19 (gitleaks on ecosys PR #156, under `--wait`)
- Guard: tool tools/ship/merge (a pending check whose run already completed gets a `gh run rerun <id>` hint; test
  tools/ship/tests/test_merge.py test_stale_pending_check_gets_a_rerun_hint), ecosys#144

### Validate YAML after a scripted edit, and chain merge and cleanup with `&&`
- Why: a comment added inside a `{ … }` flow mapping swallowed the comma, CI `yaml` went red, and a `;`-chained
  cleanup still switched to `main` and deleted the local branch after the merge tool refused.
- How: run `python3 -c "import yaml; yaml.safe_load(open(p))"` before committing a scripted YAML edit; join merge
  and cleanup steps with `&&`.
- Seen: S13, 2026-11-23
- Guard: hook ops pre-commit and CI YAML checks (private repo), ops#289; hook .claude/hooks/shell-guard.py (blocks
  `;`-chained cleanup and a merge tool call whose VERDICT line or exit status is lost: a pipe, `;` or a gate on the
  wrong line; test .claude/hooks/tests/test_shell_guard.py MergeVerdictTest), ecosys#146

### Gate cleanup on the merge verdict, never on a pipeline
- Why: `tools/ship/merge ... | tail -1 && git worktree remove ...` cleaned up and closed the issue although the merge
  was refused: a pipeline's exit status is its last command's.
- How: write the merge output to a file, then `grep -q "VERDICT: MERGED"` before any cleanup.
- Seen: S15, 2026-11-25 (lab-to-prod#56)
- Guard: hook .claude/hooks/shell-guard.py (blocks a merge tool call whose VERDICT line or exit status is lost: a
  pipe, `;` or a gate on the wrong line; test .claude/hooks/tests/test_shell_guard.py MergeVerdictTest), ecosys#146

### A repo without the standard checks needs `--require` on the merge tool
- Why: `tools/ship/merge` refused a green lab-to-prod PR because that repo runs `validate`, not `ci-result` and
  `pr-title` → the default required checks do not fit every repo.
- How: pass `--require validate` for lab-to-prod; read a repo's check names on its last PR before the first merge.
- Seen: S16, 2026-11-27
- Guard: tool tools/ship/merge (reads `required_checks` per repo from repos.yaml; test tools/ship/tests/test_merge.py
  test_required_checks_come_from_the_manifest), ecosys#144

### Gate cleanup on the merge verdict, not on a pipe's exit status
- Why: `tools/ship/merge N | tail -1 && cleanup` removed the worktree and deleted the local branch although the merge was REFUSED → the exit status of a pipeline is the last command's (`tail`, 0).
- How: run the merge alone, or use `set -o pipefail`, or grep the `VERDICT: MERGED` line before any cleanup.
- Seen: S26, 2026-12-07 (ops#202; no loss, the branch was pushed)
- Guard: hook .claude/hooks/shell-guard.py (blocks a merge tool call whose VERDICT line or exit status is lost: a
  pipe, `;` or a gate on the wrong line; test .claude/hooks/tests/test_shell_guard.py MergeVerdictTest), ecosys#146

### A check run can stay in_progress after its workflow run finished
- Why: the `yaml` check showed `in_progress` with conclusion `success` while its run was `completed`, so the merge tool refused the PR as pending → a stale check-run status on GitHub's side.
- How: compare `gh run list` (run status) with the commit's check-runs; if the run is done, `gh run rerun <run-id>` refreshes the checks.
- Seen: S26, 2026-12-07 (ops#202)
- Guard: tool tools/ship/merge (a stale pending check gets a `gh run rerun <id>` hint; test
  tools/ship/tests/test_merge.py test_stale_pending_check_gets_a_rerun_hint), ecosys#144

### PR titles have no perf type
- Why: a PR titled `perf: ...` failed the pr-title check.
- How: use `refactor:` for speed-ups (allowed: feat, fix, chore, refactor, docs, test, ci).
- Seen: S30, 2026-12-11
- Guard: ci .github/workflows/pr-title.yml (the allowed types)

### Wait for every required check to exist before merging
- Why: a wait-then-merge helper read "no pending checks" right after a push, before CI had created the new checks, so the merge tool refused (checks missing).
- How: wait until each required check is listed and passing, then call the merge tool.
- Seen: S30, 2026-12-11
- Guard: tool tools/ship/merge (`--wait` waits for every required check to exist and pass; test
  tools/ship/tests/test_merge.py test_wait_covers_checks_not_created_yet), ecosys#144

### Write "merged" only after the merge tool says so
- Why: a record said a PR was merged while `tools/ship/merge` had refused it because a check was still running.
- How: chain the record after the merge with `&&` and a check for `VERDICT: MERGED`; read the verdict line before
  writing state anywhere.
- Seen: S34, 2026-12-15
- Guard: hook .claude/hooks/shell-guard.py (blocks a merge tool call whose VERDICT line or exit status is lost: a
  pipe, `;` or a gate on the wrong line; test .claude/hooks/tests/test_shell_guard.py MergeVerdictTest), ecosys#146

### A pipe hides the exit code of the merge tool
- Why: `tools/ship/merge ... | tail -3 && <cleanup>` went on after a REFUSED verdict, because the exit code was
  that of `tail`. The worktree and the local branch were removed before the merge; the pushed branch saved the work.
- How: start such a command with `set -o pipefail`, or check for `VERDICT: MERGED` before any cleanup. For
  lab-to-prod pass `--require validate`.
- Seen: S35, 2026-12-16 (the missing `--require validate` is a repeat of an earlier lesson); S39, 2026-12-20 (a pipe
  on the merge tool was blocked)
- Guard: hook .claude/hooks/shell-guard.py (blocks a merge tool call whose VERDICT line or exit status is lost: a
  pipe, `;` or a gate on the wrong line; test .claude/hooks/tests/test_shell_guard.py MergeVerdictTest), ecosys#146;
  tool tools/ship/merge (required checks per repo from repos.yaml; test tools/ship/tests/test_merge.py
  test_required_checks_come_from_the_manifest), ecosys#144

### A private repo needs its own CI before the merge tool can ship it
- Why: `ops` had no workflow, so every PR had zero checks and `tools/ship/merge` refused it, even with
  `--require ''`; two PRs sat open and older commits had gone straight to `main` → the private-repo rule assumed
  checks existed but no step created them.
- How: before the first PR in a private repo, add a workflow with one job `ci-result` that also checks the PR title
  (copy `ops/.github/workflows`) and `required_checks: [ci-result]` on its `repos.yaml` line. A PR opened before that needs its branch updated
  (`gh api -X PUT repos/<o>/<r>/pulls/<n>/update-branch`) so the checks run.
- Seen: ops, 2026-11-13
- Guard: tool tools/ship/merge (refuses a PR with no checks; test tools/ship/tests/test_merge.py
  test_refuses_no_checks); tool tools/ws/_auditlib.py (`just ws-status --strict` fails a repo whose CI lacks a
  job for one of its `required_checks`, default `ci-result` and `pr-title`; test tools/ws/tests/test_prepush_audit.py
  StatusHygieneTests test_strict_fails_on_missing_ci_job_hook_and_email and
  test_strict_accepts_a_single_ci_result_job_when_the_manifest_says_so), ecosys#147, ecosys#203

### `just ci` in a child-repo worktree may run the root recipe
- Why: `ops` has no `justfile`. Its worktree sat under `.tmp-session/wt/` inside the root repo, so `just` searched
  upward and ran the root `ci` recipe; a PR body then claimed a local check for `ops` that never ran → the evidence
  named a command without checking which repo it belonged to.
- How: before citing `just ci`, check that `<repo>/justfile` exists. Without one, cite the PR's CI checks and any
  script you ran by name.
- Seen: ops#26, 2026-11-15
- Guard: tool justfile (the private `_at-root` recipe makes `just ci` and `just test` refuse outside the root repo or
  its worktrees; test tools/ws/tests/test_prepush_audit.py JustRootGuardTests test_ci_refuses_in_a_child_repo),
  ecosys#147

### A recreated repository may not start Actions until its Actions permission is set again
- Why: after deleting and recreating a public repo, pull_request events fired but no workflow run was created until
  the repository Actions permission was written once (`PUT repos/<o>/<r>/actions/permissions`) → new repos inherit
  the org policy on paper but did not trigger runs.
- How: after creating or recreating a repo, PUT its Actions permissions (`enabled=true`, `allowed_actions=selected`),
  then close/reopen open PRs and confirm a run appears before waiting on checks.
- Seen: lab-to-prod recreation, 2026-11
- Guard: tool tools/ws/_auditlib.py (`just ws-status --strict` fails a repo whose Actions are disabled; test
  tools/ws/tests/test_prepush_audit.py StatusHygieneTests test_strict_fails_when_actions_are_disabled), ecosys#147;
  docs/runbooks/new-project.md has the steps

### Fetch before reading ahead/behind
- Why: at session start `just ws-status` showed `ops` at +0/-0, but `origin/main` already had one more commit merged
  the evening before → the status read local remote refs without fetching, so it reported an old snapshot.
- How: run `just ws-sync` (or `git fetch`) before `just ws-status`, and say which one ran when reporting state.
- Seen: ops, 2026-11-16
- Guard: tool tools/ws/_auditlib.py (`just ws-status --strict` warns when the last fetch is old; test
  tools/ws/tests/test_prepush_audit.py StatusHygieneTests test_no_workflow_and_old_fetch_are_warnings), ecosys#147; a
  warning, not a block

## Public-safe

What keeps names and links out of public repos.

### Strip claude.ai session links from routine PRs before the merge
- Why: the first cloud-routine PR (process-sim-lab#18) carried a `Claude-Session:` commit trailer with a session URL
  and a footer with the same link, and was opened as a draft → the cloud client adds them by default and
  the routine instructions did not forbid them.
- How: before merging a routine PR in a public repo, read the body and commits for `claude.ai/`; edit the body
  (the squash message is the PR body in these repos, so `main` stays clean); mark a draft ready. The branch commit
  stays visible in the PR's commit list.
- Seen: process-sim-lab#18, 2026-11-18
- Guard: hook .claude/hooks/claude-link-guard.py (blocks a claude.ai link in a commit, tag, PR, issue or release text
  and in GitHub MCP writes for a public repo; test .claude/hooks/tests/test_claude_link_guard.py), ecosys#146; tool
  tools/ship/merge (refuses a public PR whose title, body or squash commit messages hold one; test
  tools/ship/tests/test_merge.py test_public_pr_body_with_link_is_refused,
  test_commit_link_refused_when_squash_uses_commit_messages), ecosys#144

### Compare derived work with the graded material before the first push to a public repo
- Why: work derived from teaching material reached a public repo twice in one day before anyone compared it with the
  graded material it came from; one piece answered a graded question outright → the provenance of the work was never
  asked, so nobody ran the comparison or the privacy review until after the push.
- How: before the first push, decide own work vs derived. If derived, compare it question by question with every
  graded item it could answer (any match → it stays out of the public repo), run reviewer-privacy on the local commit,
  and write the `Provenance:` line in the PR body (`skills/ship` §1).
- Seen: 2026-12-18 (twice: a public PR and a public blog page, both derived from teaching material)
- Guard: tool tools/ship/merge (refuses a merge into a public repo without one valid `Provenance:` line; test
  tools/ship/tests/test_provenance.py, tools/ship/tests/test_merge.py test_public_repo_without_provenance_is_refused),
  ecosys#139; the question-by-question comparison is still a judgement the line declares

### A redirect in a command can trip `public-safe-guard`
- Why: the guard read `2>&1` as a write to a file named `1` in the public repo of the current folder, and the same
  command carried a PR body for a private repo with a denylisted word, so it was blocked.
- How: run `gh pr create` for a private repo without redirects, as its own command.
- Seen: ops#68, 2026-11-22
- Guard: hook .claude/hooks/public-safe-guard.py (fd redirects such as `2>&1` are not writes; test
  .claude/hooks/tests/test_public_safe_guard.py test_pass_fd_redirects_to_private_repo,
  test_pass_fd_redirect_in_public_cwd_without_write)

### Leave claude.ai links out of commits to public repos
- Why: a lane commit carried a session trailer that links to claude.ai; public repos forbid claude.ai links.
- How: lane briefs for public repos allow only the Co-Authored-By trailer; the squash merge drops the rest.
- Seen: S15 lane psl-32, 2026-11-25
- Guard: hook .claude/hooks/claude-link-guard.py (blocks a claude.ai link in a commit, tag, PR, issue or release text
  and in GitHub MCP writes for a public repo; test .claude/hooks/tests/test_claude_link_guard.py), ecosys#146; tool
  tools/ship/merge (refuses a public PR whose title, body or squash commit messages hold one; test
  tools/ship/tests/test_merge.py test_public_pr_body_with_link_is_refused,
  test_commit_link_refused_when_squash_uses_commit_messages), ecosys#144

### Public-repo commits carry only the Co-Authored-By trailer
- Why: a session link trailer breaks the public-safe rule and the commit is refused.
- How: say this in every lane brief for a public repo.
- Seen: S28, 2026-12-09
- Guard: hook .claude/hooks/claude-link-guard.py (blocks a claude.ai link in a commit, tag, PR, issue or release text
  and in GitHub MCP writes for a public repo; test .claude/hooks/tests/test_claude_link_guard.py), ecosys#146; tool
  tools/ship/merge (refuses a public PR whose title, body or squash commit messages hold one; test
  tools/ship/tests/test_merge.py test_public_pr_body_with_link_is_refused,
  test_commit_link_refused_when_squash_uses_commit_messages), ecosys#144

### A public file must not list the names it is meant to hide
- Why: a banned-terms list and its tests held the protected names in plain text in a public repo, so the guard
  published the exact list it was meant to protect → the check was designed around a readable list instead of a
  secret one.
- How: store only salted or unsalted hashes of the names in public files, or keep the list local and out of git.
  Test fixtures use synthetic names (Example Co, Acme).
- Seen: lab-to-prod PR #1, 2026-11
- Guard: hook .claude/hooks/public-safe-guard.py (blocks an agent writing a denylist term into a public repo; test
  .claude/hooks/tests/test_public_safe_guard.py test_block_write_term_into_public_repo); hook tools/ws/hooks/pre-push
  (tools/ws/_prepush.py scans every pushed commit of a public repo with the local denylist; test
  tools/ws/tests/test_prepush_audit.py PrePushTests test_refuses_a_denylist_hit_without_printing_the_term),
  ecosys#147; test lab-to-prod tests/test_validate.py test_real_public_list_holds_only_hashes

### A gate that skips when its input is missing is an open gate
- Why: the pre-push scan passed a public push when the denylist or gitleaks was missing, no tool read a PR body that
  came from a file, and four documents promised a CI check that did not exist → each skip was written so that CI works
  in a clone without the list, and the gate reused it.
- How: let the check that runs everywhere skip, and let the gate before a public step refuse. In documents, name the
  file that does the check.
- Seen: ecosys#239, 2026-12-28
- Guard: hook tools/ws/hooks/pre-push (refuses a public push without a usable denylist or gitleaks; test
  tools/ws/tests/test_prepush_audit.py PrePushTests test_public_push_stops_without_a_usable_denylist,
  test_public_push_stops_without_gitleaks); tool tools/ship/merge (refuses a public PR whose live title or body holds
  a term, or without a usable denylist; test tools/ship/tests/test_merge.py test_public_pr_body_with_a_term_is_refused,
  test_public_pr_is_refused_without_a_usable_denylist); hook .claude/hooks/public-safe-guard.py (reads body, notes and
  message files; test .claude/hooks/tests/test_public_safe_guard.py test_block_text_file_with_a_term), ecosys#239

### Commit with the GitHub noreply address in every workspace repo
- Why: a privacy review found the personal e-mail as author on a PR commit → identity came from the global git
  config; squash merges hide it on `main`, but PR commits stay readable on GitHub.
- How: once per machine, `includeIf "gitdir:~/projects/nghiep-pham-ecosys/"` in `~/.gitconfig` points to a file
  that sets `user.email` to the GitHub noreply address (`agents/steering/machine-notes.md`). Check with
  `git config user.email` in any workspace repo before the first commit on a new machine.
- Seen: ecosys PR #36, 2026-11-16 (earlier PRs too)
- Guard: hook tools/ws/hooks/pre-push (tools/ws/_prepush.py refuses a non-noreply author or committer; test
  tools/ws/tests/test_prepush_audit.py PrePushTests test_refuses_a_non_noreply_author_without_printing_it); tool
  tools/ws/_auditlib.py (`just ws-status --strict` fails a non-noreply `user.email`; test
  tools/ws/tests/test_prepush_audit.py StatusHygieneTests test_strict_fails_on_missing_ci_job_hook_and_email),
  ecosys#147

### Never name a hash field "key"
- Why: a manifest field `"key"` holding a 16-hex hash failed the secret scan (generic-api-key) in CI, and the
  full-history scan kept failing after the rename because the old branch still held the commit.
- How: name such fields `params_hash` or `id`; run `gitleaks git --log-opts=origin/main..HEAD` on a lane branch
  before pushing; an old false positive goes into `.gitleaksignore` by fingerprint.
- Seen: S16 lane ms-34, 2026-11-26
- Guard: hook tools/ws/hooks/pre-push (runs gitleaks on the pushed range in every repo before the push; test
  tools/ws/tests/test_prepush_audit.py PrePushTests test_gitleaks_finding_refuses), ecosys#147; ci gitleaks job in
  each repo

### Look behind the mise shim before you report that gitleaks is missing
- Why: a push from a temporary worktree was refused with "gitleaks not found" on a machine that has it → the mise shim
  came first on PATH and has no pinned version in that folder.
- Seen: S49, 2026-12-30
- Guard: hook tools/ws/hooks/pre-push (`find_gitleaks` in tools/ws/_prepush.py falls back to the installed binary; test
  tools/ws/tests/test_prepush_audit.py PrePushTests
  test_installed_gitleaks_is_used_when_the_shim_has_no_version), ecosys#259

## Publishing

lab-to-prod publish tools.

### Check the live profile and the publish record before any manual post
- Why: two posts were made by hand in the browser, but the scheduling tool and the study log still said "waiting
  for approval", so the next session almost posted one of them again → the only record of "posted" was a tool that
  never saw the manual post.
- How: before posting by hand, open the live profile and run `python -m publish.record_manual check` in
  lab-to-prod; right after, run `record` with the live URL. Reports read `published.json` before saying "waiting".
- Seen: 2026-11-13
- Guard: tool lab-to-prod tools/post_status.py (morning check that every approved post has a record per channel; test
  tests/test_post_status.py test_a_missing_manual_record_is_a_gap_with_the_record_steps); tool lab-to-prod
  publish/record_manual.py, lab-to-prod#113; daily-start step 8 runs the check

### Record a manual X post with the time from its status id
- Why: a manual record took `at` = the time of recording, so the 2026-11-17 post reads as posted a day late → the
  tool defaults `--at` to now, and the post time was not known when the link arrived.
- How: an X status id holds its time: `(id >> 22) + 1288834974657` ms since the epoch. Pass that as `--at`.
- Seen: 2026-11-18 (S9 record of 2026-11-17; S10 recorded 2026-11-18 correctly)
- Guard: tool lab-to-prod publish/record_manual.py (takes the post time from the X or LinkedIn id and refuses an
  `--at` more than 10 min off; test tests/test_record_manual.py test_x_post_time_comes_from_the_status_id,
  test_at_far_from_the_id_time_is_refused), lab-to-prod#113

### On use-case based developer apps, add each permission to the use case
- Why: the Meta app was created with the "Manage everything on your Page" use case, but only `pages_show_list` was
  enabled, so sign-in failed with "Invalid Scopes" → the newer app model grants nothing a script asks for unless the
  use case lists it.
- How: after creating an app, open the use case's permissions and add every scope the script requests; check the
  settings page notes (localhost redirects need no entry in development mode).
- Seen: Meta app for the Facebook Page, 2026-11-13
- Guard: tool lab-to-prod scripts/tokens (the token scripts refuse a token missing a requested scope; test
  tests/test_tokens.py test_facebook_stops_before_storing_when_a_scope_was_not_granted), lab-to-prod#113

### Check every post channel in the morning report, earlier days included
- Why: on 2026-11-24 none of the four publish crons had run by 09:40, and the X posts of 23/11 and 24/11 were
  missing; the report had no posts section, so Nghiep found the gap himself.
- How: compare the week's posts with `published.json` on the state branch and today's publish runs; dispatch the
  publish workflow on a missed channel (it skips what is recorded) and post manual channels with a record.
- Seen: S14, 2026-11-24 (cron lateness: lab-to-prod#32, 2026-11-17)
- Guard: tool lab-to-prod tools/post_status.py (compares approved posts with `published.json` per channel and exits 1
  on a gap; test tests/test_post_status.py test_a_missing_api_record_points_to_the_publish_workflow), lab-to-prod#113;
  daily-start step 8 runs it

### Run lab-to-prod validate.py in a venv built from its requirements
- Why: the system python3 has no Pillow, so a full `tools/validate.py` run crashes with ModuleNotFoundError: PIL,
  while a `--week` run with no post folders passes → a lane could report a false "0 errors".
- How: build a venv from `tools/requirements.txt` under `.tmp-session/<session>/` (or the worktree, gitignored) and
  name it in the lane brief's Test line.
- Seen: workspace session 11, 2026-11-20 (ledger lane)
- Guard: tool lab-to-prod tools/validate.py (stops at once when Pillow is missing; test tests/test_validate.py
  test_missing_pillow_stops_the_run_at_once), lab-to-prod#113

### Dispatch one run at a time in a concurrency group
- Why: GitHub Actions keeps only one pending run per concurrency group, so four upload runs dispatched back to back
  cancelled the two in the middle.
- How: dispatch `youtube-upload` runs one at a time and wait for each with `gh run watch`.
- Seen: S22, 2026-12-03
- Guard: tool lab-to-prod publish/youtube_dispatch.py (refuses while an upload run in the same concurrency group is
  queued or running; test tests/test_youtube_dispatch.py test_refuses_while_another_run_is_queued_or_running),
  lab-to-prod#113; hook .claude/hooks/shell-guard.py (blocks a raw `gh workflow run youtube-upload` in any spelling
  and a REST dispatch of it, and points to the helper; test .claude/hooks/tests/test_shell_guard.py
  YoutubeDispatchTest), ecosys#152

### Re-run an upload once after a playlist 409
- Why: YouTube answers the playlist insert for a batch's main video with HTTP 409 "The operation was aborted";
  the video is up but the run ends "Complete: no".
- How: re-run the same tag once; finished items are kept, so nothing is uploaded twice.
- Seen: S21 2026-12-02, S22 2026-12-03 (twice)
- Guard: tool lab-to-prod publish/youtube_release.py (retries the playlist insert after a 409; test
  tests/test_youtube_release.py test_insert_409_then_not_listed_waits_and_inserts_once_more)

### Dispatch youtube-upload runs one at a time
- Why: the workflow's concurrency group keeps one pending run, so a third dispatch cancelled the queued second one.
- How: dispatch the next `youtube-upload` run only after the previous one finishes.
- Seen: S28, 2026-12-09
- Guard: tool lab-to-prod publish/youtube_dispatch.py (refuses while an upload run in the same concurrency group is
  queued or running; test tests/test_youtube_dispatch.py test_refuses_while_another_run_is_queued_or_running),
  lab-to-prod#113; hook .claude/hooks/shell-guard.py (blocks a raw `gh workflow run youtube-upload` in any spelling
  and a REST dispatch of it, and points to the helper; test .claude/hooks/tests/test_shell_guard.py
  YoutubeDispatchTest), ecosys#152

## Video and render

nghiep-motion-studio pipeline and gate checks.

### Run at most one heavy lane at a time on the laptop
- Why: four lanes plus an editor filled RAM and swap; two lanes were loading TTS models and rendering with ffmpeg,
  and WSL restarted, killing every agent process.
- How: one model or render lane at a time, at most two light lanes beside it; check `free -m` and the free Windows
  memory before a start, and put the heavy steps of all lanes behind one shared lock.
- Seen: S15, 2026-11-25; S49, 2026-12-30 (4 to 6 lanes; a floor of 1,500 MB in WSL left Windows with 964 MB, and the
  editor dropped out between 18:16 and 18:42)
- Guard: tool nghiep-motion-studio src/motion_studio/guard.py (machine-wide GPU and CPU lock files, one per command, a
  4,000 MB MemAvailable floor and a swap check; test tests/test_guard.py Locks, Memory), nghiep-motion-studio#124;
  covers motion-studio commands, other heavy jobs still follow this rule by hand

### Hide the GPU when a brief asks for CPU
- Why: the PyPI build of torch uses a local GPU silently, so a "CPU" run was not a CPU run.
- How: set `CUDA_VISIBLE_DEVICES=""` for the whole run; do not set `MPLBACKEND=Agg` when executing notebooks, it stops
  nbclient from capturing figures.
- Seen: S18, 2026-11-29
- Guard: tool nghiep-motion-studio src/motion_studio/guard.py (CPU is the default device, the GPU needs
  MOTION_STUDIO_ALLOW_GPU=1, a probe and a watchdog stop a CPU run that opens the GPU device; tests
  tests/test_guard.py Device, SelfCheck and tests/test_pipeline_guard.py Devices, CpuProbe), nghiep-motion-studio#118,
  nghiep-motion-studio#124; covers motion-studio jobs, elsewhere set `CUDA_VISIBLE_DEVICES=""` by hand

### Keep each line of a narrated lesson under about 80 characters
- Why: long essay and speaking lines made the subtitle drift gate fail on the 90th percentile, although the cues
  followed the audio, and the lesson had to be rendered again.
- How: write one sentence per cue and keep it under about 80 characters before the first render.
- Seen: S21, 2026-12-02
- Guard: tool nghiep-motion-studio src/motion_studio/lesson.py (refuses spoken lines over the limit from 2026-12-26,
  warns before; test tests/test_render_guards.py LessonLint test_long_lines), nghiep-motion-studio#124

### Run a video with an unchecked fact check in three steps
- Why: a full `just lesson` or `just explainer` run stops at the scenes step while the fact-check draft is unchecked, so the first run of a lane fails.
- How: `--until subtitles`, then `just gate`, then `--from shorts`; the fact check stays for Nghiep to read.
- Seen: S22, 2026-12-03; S26, 2026-12-07
- Guard: tool nghiep-motion-studio src/motion_studio/pipeline.py (`--draft-factcheck` runs every step and passes the
  flag to the gate; test tests/test_pipeline_guard.py DraftFactCheck), nghiep-motion-studio#124

### Rerun the gate and the Shorts step after a new render
- Why: after a fix and a new render, `gate.json` and the Shorts still came from the older mp4, so the checks passed on a file that was no longer the video.
- How: after any re-render, run `just gate` and `--from shorts` again, and compare the mp4 time with the gate and Shorts outputs.
- Seen: lane ms-videos-0812, 2026-12-08
- Guard: tool nghiep-motion-studio src/motion_studio/gate.py (a gate report older than the video fails; stage-upload
  refuses Shorts older than the mp4; test tests/test_gate.py test_report_older_than_the_video_fails)

### Check every fact-check claim against its source, even after approval
- Why: the owner approved three fact checks in one batch; a claim-by-claim check against the sources then found two narration errors (a loss count that merged two causes, an assumption that contradicted its own arithmetic).
- How: before ticking a reviewed fact check, a read-only agent compares each claim and the narration with the cited source; fix and re-render what is wrong, then tick.
- Seen: S28, 2026-12-09; S34, 2026-12-15 (independent re-checks of four fact checks found five narration errors, all re-rendered before ticking)
- Guard: tool nghiep-motion-studio src/motion_studio/gate.py (a reviewed fact check needs a `Re-checked:` stamp,
  refused from 2026-12-26 and warned before; test tests/test_render_guards.py FactCheck
  test_the_re_check_stamp_is_required), nghiep-motion-studio#124

### Keep each fact-check claim on one line
- Why: the gate's claim pattern reads one line, so a "source:" on a wrapped continuation line counted as missing and the gate failed with "claims without a source".
- How: write or unwrap every `- [x] ... - source: ...` claim onto a single line.
- Seen: S28, 2026-12-09
- Guard: tool nghiep-motion-studio src/motion_studio/gate.py (joins wrapped claim lines; test
  tests/test_render_guards.py FactCheck test_a_wrapped_source_line_still_counts), nghiep-motion-studio#124

### Pass the topic file when staging a video gated with a non-default window
- Why: `stage-upload` refuses a gate run whose duration limits differ from the defaults unless the topic file names that window.
- How: stage explainers with `--topic <job>/explainer/topic.json` and lessons with `--topic <job>/lesson/topic.json --playlist "<lesson playlist>"`; run the python module directly when the playlist title has spaces (the just recipe splits it).
- Seen: S28, 2026-12-09
- Guard: tool nghiep-motion-studio src/motion_studio/publish.py (stage-upload refuses a non-default gate window
  without the topic file; test tests/test_publish.py test_gate_accepts_the_topic_files_duration_window_only)

### Keep a lesson script near 190 words for the 30-minute gate
- Why: a script of about 260 words, played three times, rendered at about 1920 s, over the 1800 s limit.
- How: aim for 190–200 words.
- Seen: S28, 2026-12-09
- Guard: tool nghiep-motion-studio src/motion_studio/lesson.py (planned length from the word count at build time; test
  tests/test_render_guards.py LessonLint test_estimate, test_planned_length_against_the_window),
  nghiep-motion-studio#124

### Chart values and flow labels in explainer cards
- Why: values in the millions render in e-notation and a full bar clips its label; a comma inside a `[flow]` node splits the node.
- How: show large numbers on a points card; no commas in flow node labels.
- Seen: S28, 2026-12-09
- Guard: tool nghiep-motion-studio src/motion_studio/visuals/card.py (chart values never use e-notation, a comma
  splits a flow box; test tests/test_render_guards.py Cards test_chart_values_fit_and_never_use_e_notation,
  test_a_comma_inside_a_number_splits_a_flow_box), nghiep-motion-studio#124

### Rebuild auto claims after a narration edit moves lines
- Why: explainer auto claims cite line numbers; an edit that shifted lines left them pointing at old lines.
- How: rebuild the auto claims from a fresh `--build-only` draft, then merge them under the hand-checked claims.
- Seen: S28, 2026-12-09
- Guard: tool nghiep-motion-studio src/motion_studio/explainer.py (auto claims that point at moved lines are refused;
  test tests/test_render_guards.py StaleClaims test_claims_that_point_at_moved_lines), nghiep-motion-studio#124

### Narrated explainer descriptions miss the post and work links
- Why: `description_intro` returns early for clone-voice narration, so the description lost the post link and the merged-work links.
- How: pass a `--description-file` with the links at staging until the builder is fixed.
- Seen: S28, 2026-12-09
- Guard: tool nghiep-motion-studio src/motion_studio/explainer.py (narrated descriptions keep the links; test
  tests/test_render_guards.py NarratedDescription test_links_stay_in_a_narrated_description), nghiep-motion-studio#124

### One heavy job at a time also covers other sessions
- Why: a test run from another session held about 4 GB while a render waited; memory pressure later restarted the editor and agent sessions (kernel OOM count stayed 0).
- How: check `free -m` for at least 4 GB before a render, keep at most three agent sessions open, and pause other heavy jobs while rendering.
- Seen: S28, 2026-12-09
- Guard: tool nghiep-motion-studio src/motion_studio/guard.py (machine-wide GPU and CPU lock files, one per command, a
  4,000 MB MemAvailable floor and a swap check; test tests/test_guard.py Locks, Memory), nghiep-motion-studio#124; the
  lock files are machine-wide, so they cover other sessions that run motion-studio commands, other heavy jobs still
  follow this rule by hand

### Fix a hot clone-voice line by rewording it
- Why: clone-voice output is deterministic per text, so re-running the voice step gives the same waveform and the same true peak above -1 dBTP after the AAC encode.
- How: find the peak in the final audio, map it through timeline.json, and reword that line.
- Seen: S28, 2026-12-09
- Guard: tool nghiep-motion-studio src/motion_studio/gate.py (the true-peak check names the timeline line of the peak;
  test tests/test_render_guards.py PeakLine test_a_hot_peak_names_its_line), nghiep-motion-studio#124

### Video card limits
- Why: in a [points] card an item that starts with "Source" becomes the source caption, and a code card of about 12 lines with long URLs overflows the panel.
- How: start no bullet with "Source"; keep code cards to about 10 wrapped lines.
- Seen: S28, 2026-12-09
- Guard: tool nghiep-motion-studio src/motion_studio/visuals/card.py (the source note is the last part only, code
  cards that wrap past the panel are refused; test tests/test_render_guards.py Cards
  test_the_source_note_is_the_last_part_only, test_code_cards_that_wrap_past_the_panel), nghiep-motion-studio#124

### Retry a clone CUDA "unknown error" from the voice step
- Why: the error is transient and each attempt keeps the finished lines.
- How: retry with `--from voice` up to 3 times before treating it as a real failure.
- Seen: S28, 2026-12-09
- Guard: tool nghiep-motion-studio src/motion_studio/pipeline.py (retries a CUDA error up to three times when the GPU
  is allowed; test tests/test_pipeline_guard.py VoiceRetry), nghiep-motion-studio#124

### Read video status from the last session's record, not from a PR body
- Why: a morning report said a video fact check still waited for approval because the PR body said so; the PR body was written when the PR opened, and the previous session's checklist already recorded the check and the upload.
- How: take video status from the previous session's finished checklist and the count of unticked `- [ ]` lines left in `factcheck.md`.
- Seen: S29, 2026-12-10
- Guard: tool nghiep-motion-studio src/motion_studio/status.py (`motion-studio status <job>` reads the job files; test
  tests/test_render_guards.py Status test_status_reads_the_job_files), nghiep-motion-studio#124

### Copy the reviewed fact check into the job before the gate
- Why: the gate reads the job folder; a reviewed `factcheck.md` left only in the sample folder fails the gate.
- How: copy it into the job folder first; to regenerate a draft, move the reviewed file aside and merge the By-hand lines back.
- Seen: S29, 2026-12-10
- Guard: tool nghiep-motion-studio src/motion_studio/gate.py (the failure names the reviewed file, the job records
  where it lives; test tests/test_render_guards.py FactCheck test_the_failure_names_the_reviewed_file,
  tests/test_pipeline_guard.py test_the_job_records_where_the_reviewed_fact_check_lives), nghiep-motion-studio#124

### Estimate lesson length from word count before rendering
- Why: a lesson ran outside the gate window after a full render.
- How: about 0.775 s per spoken word; check with `--build-only` before the render.
- Seen: S29, 2026-12-10; S30, 2026-12-11 (a lesson planned 2,015 s against an 1,800 s limit; ~20 min of render lost)
- Guard: tool nghiep-motion-studio src/motion_studio/pipeline.py (planned-length check after the voice step) and
  src/motion_studio/lesson.py (estimate at build time; test tests/test_render_guards.py LessonLint
  test_planned_length_against_the_window), nghiep-motion-studio#124

### Keep GPU clients in WSL to one at a time
- Why: a Windows bugcheck 0x10E (VIDEO_MEMORY_MANAGEMENT_INTERNAL) rebooted the laptop while an NVENC render ran beside a headless browser with a GPU process, after GL/EGL probes had left dxg ioctl errors.
- How: browsers in WSL run with `--disable-gpu`, no GL/EGL in WSL, and every GPU user (TTS, whisper on CUDA, NVENC) runs under the GPU lock.
- Seen: S30, 2026-12-11
- Guard: tool nghiep-motion-studio src/motion_studio/guard.py (one machine-wide GPU lock file for every GPU user, one
  per command, a 4,000 MB MemAvailable floor and a swap check; test tests/test_guard.py Locks, Memory),
  nghiep-motion-studio#124; covers motion-studio commands, other heavy jobs still follow this rule by hand

### A queue upload run stores every batch in one artifact
- Why: finish-upload looked for a run and artifact named after one tag, but a queue run keeps `youtube-upload-queue/<tag>/result.json`.
- How: read the queue artifact, or pass `--result` with that file.
- Seen: S30, 2026-12-11
- Guard: tool nghiep-motion-studio src/motion_studio/publish.py (finish-upload reads the queue artifact; test
  tests/test_publish.py test_finish_queue_run_only)

### just recipes split arguments that contain spaces
- Why: `just stage-upload ... --playlist "English for engineers — learn with me"` failed because the recipe passes its arguments unquoted.
- How: call `python3 -m motion_studio ...` directly when a value has spaces, or quote the arguments in the justfile.
- Seen: S30, 2026-12-11
- Guard: tool nghiep-motion-studio justfile (recipes take positional arguments quoted; test
  tests/test_render_guards.py Justfile test_recipes_with_arguments_quote_them), nghiep-motion-studio#124

### Check "CPU only" at the device, not at the flag
- Why: a voice run asked for the CPU still opened the GPU device under WSL (`/dev/dxg`). The pipeline did not pass
  `--device` to the voice step, so the engine chose auto; every engine's close() asked torch for a GPU; and a library
  under the text-to-phoneme step asks at import time. `CUDA_VISIBLE_DEVICES=""` alone does not stop any of these.
- How: watch the job's processes for an open `/dev/dxg` in the first seconds; for torch, set
  `PYTORCH_NVML_BASED_CUDA_CHECK=1` with the empty `CUDA_VISIBLE_DEVICES` before the first import; for a hard
  guarantee, run the job in `unshare -U -r -m` with `/dev/null` bound over `/dev/dxg`.
- Seen: S36, 2026-12-17 (two runs stopped by the device check)
- Guard: tool nghiep-motion-studio src/motion_studio/guard.py (CPU is the default device, the GPU needs
  MOTION_STUDIO_ALLOW_GPU=1, a probe and a watchdog stop a CPU run that opens the GPU device; tests
  tests/test_guard.py Device, SelfCheck and tests/test_pipeline_guard.py Devices, CpuProbe), nghiep-motion-studio#118,
  nghiep-motion-studio#124

### Keep long-job inputs out of /tmp on WSL
- Why: a WSL out-of-memory restart wiped `/tmp` in the middle of a multi-hour render, with its venv and inputs.
- How: keep venvs, inputs and render scripts for long jobs in `~/.cache/<job>/` and write outputs straight to their
  final folder; run one heavy job at a time.
- Seen: S20, 2026-12-01
- Guard: tool nghiep-motion-studio src/motion_studio/guard.py (check_not_tmp refuses long-job inputs, venv
  interpreters and work dirs under /tmp, /var/tmp or a TMPDIR under /tmp, checked as written and resolved; test
  tests/test_guard.py NotUnderTmp), nghiep-motion-studio#126; text memory note "one heavy job at a time"

### Count the day's video uploads before staging more
- Why: the channel refused uploads after about ten videos in one day, so two videos missed their evening slot.
- How: count the videos and Shorts already uploaded today; stage the rest with tomorrow's publish times.
- Seen: S16 2026-11-27, S21 2026-12-02
- Guard: tool lab-to-prod publish/youtube_dispatch.py (refuses a batch that would pass 10 uploads in the Pacific day;
  test tests/test_youtube_dispatch.py test_refuses_when_the_batch_would_pass_the_daily_limit), lab-to-prod#113;
  tool nghiep-motion-studio src/motion_studio/publish.py (stage-upload counts the Pacific day's uploads and staged
  batches and refuses past 10; test tests/test_publish.py test_nine_and_ten_stage_eleven_is_refused_with_the_reset_time),
  nghiep-motion-studio#126

### Cut Shorts only from chapters with a short title
- Why: two daily explainers went up, or nearly did, with Shorts cut from chapters without a `Short:` line → the pick
  scored windows only by time, and the missing title showed up only at stage-upload.
- How: give each chapter meant for a Short its `Short:` line (short title and its Vietnamese line); pass
  `--allow-untitled` only on purpose.
- Seen: S39, 2026-12-20
- Guard: tool nghiep-motion-studio src/motion_studio/shorts.py (windows with a short title rank first; a job that
  needs Short lines stops the shorts step at an untitled window and names its chapter; test tests/test_shorts.py
  test_untitled_windows_are_refused_unless_allowed, test_titles_are_required_by_the_job_not_only_by_the_scenes),
  nghiep-motion-studio#136; pending nghiep-motion-studio#137 (count each short title once per set)

## Benchmark harness

ple-harness run kit checks.

### Read the agent log before calling a fast failure a harness bug
- Why: six tasks that "exited with an error" after 7-19 s were the model proxy returning 403 "spend cap breached",
  not a bug in the harness.
- How: grep the proxy log and the task's agent log for 403 or quota errors before debugging the code.
- Seen: S23, 2026-12-04
- Guard: tool ple-harness scripts/runguard.py (scans the proxy log and run folder for refusals and quota errors;
  serve.py writes one MODEL-REFUSED line; test tests/test_runguard.py test_finds_refused_calls,
  test_a_403_is_named_in_stderr_and_the_task_log), ple-harness#44

### Install docker-buildx on an Ubuntu benchmark VM
- Why: with Ubuntu's `docker.io` alone, BuildKit is on but the buildx component is missing, so no task image
  built; a full benchmark run marked every task unmeasured and the VM shut down after an hour.
- How: install `docker-buildx` next to `docker.io` and `docker-compose-v2`, and check `docker buildx version` in
  the set-up script before starting a run.
- Seen: S23, 2026-12-04
- Guard: tool ple-harness scripts/vm-second-model.sh (setup and preflight check `docker buildx version`; test
  tests/test_runguard.py test_missing_buildx_stops_with_an_install_hint), ple-harness#44

### Dry-run every pre-run check of a new cloud run kit before a long run
- Why: a run kit written and unit-tested without a cloud call stopped twice at launch: an env var for the task subset
  was not passed to the VM unit, then an image check expected an image the benchmark kit never builds.
- How: run the kit's `plan`, then read the first two minutes of the real run log (task list, image check line)
  before leaving it; prefer a 1-task pilot of the exact mode.
- Seen: ple-harness#36, #37, 2026-12
- Guard: tool ple-harness scripts/runguard.py (a full run refuses without a fresh pilot of the same mode; test
  tests/test_runguard.py test_full_run_without_a_pilot_is_refused, test_a_stale_pilot_is_refused), ple-harness#44

## Data and tools

Data checks in project and private repos.

### Copy a physical constant or citation from the primary table, never from memory
- Why: a lane nearly wrote Antoine constants and a textbook example from memory → plausible numbers are not sources.
- How: open the primary table (for example the NIST WebBook page), copy each value with its valid range and the
  access date. When no example can be checked, build the test so its answer is known exactly and say so in the test.
- Seen: process-sim-lab#4, #5, 2026-11-17
- Guard: test process-sim-lab tests/test_constants.py (every float constant and data record names its source URL and
  access date; test_every_float_constant_names_its_source_and_access_date), process-sim-lab#43

### BBC 6 Minute English pages are dated by the Thursday release
- Why: a listening link used a date that was not a Thursday and pointed at no episode.
- How: take the `ep-YYMMDD` date and title from the official RSS feed, not from a list.
- Seen: S29, 2026-12-10
- Guard: tool ops learn listening check (private repo: a BBC episode date must be a Thursday), ops#289

### Name the file that is really attached
- Why: the attachment line of 11 posts named an HTML file while the attached file was a ZIP that holds it, so a
  reader had to guess the unzip step. All 11 were edited the same evening.
- How: when a pack builder changes the attached file type, change the sentence that describes it in the same step.
- Seen: S35, 2026-12-16
- Guard: tool ops pack builder (private repo: compares the attachment sentence with the attached file name),
  ops#289

### Read a check's whole section before reporting it
- Why: the morning report piped `just jobs-check` through `grep | head -15`, so the 30-day list showed one row and
  nine more closure proposals were left out of the report the owner approved.
- How: when a report quotes a check, print the whole section (for example `sed -n '/30-DAY/,/FOLLOW-UPS/p'`) and count
  its rows; truncate only text you have already read in full.
- Seen: S31, 2026-12-12; S32, 2026-12-13 (the morning check piped the output through `tail -30`; the hidden block held
  one record already on hold, so no harm); S38, 2026-12-19 (the morning gather piped it into `tail` and `grep` before
  ecosys#151 merged)
- Guard: hook .claude/hooks/shell-guard.py (blocks `just jobs-check` or `tools/jobs/check` piped into `head`, `tail`
  or `grep` and points to `--section`; test .claude/hooks/tests/test_shell_guard.py JobsCheckCutTest),
  ecosys#151; tool tools/jobs/check (section headers carry counts, the report ends with an END line and
  `--section` prints one section; test tools/jobs/tests/test_check.py test_cut_output_has_no_end_line,
  test_section_prints_one_whole_section), ecosys#144

## Retired

Lessons that no longer apply. Kept so a reader knows why the rule went away.

### Read issues with `gh issue view --json`
- Why: plain `gh issue view` exits 1 on these repos: its query asks for Projects (classic) cards, which are retired.
- How: `gh issue view <n> -R <repo> --json title,body,comments`.
- Seen: lab-to-prod lanes, 2026-11-17
- Retired: 2026-12-18: plain `gh issue view` works again on gh 2.103.3 (checked 2026-12-18); the Projects (classic)
  error is gone, and the shell-guard warning for it was removed (ecosys#148)

### Branch from the session worktree itself, never after `cd` into the workspace root
- Why: `cd <workspace root> && git checkout -b <branch>` from a Claude Code session worktree moved the main ecosys
  checkout onto the new branch while the commit landed in the session worktree, so the first push sent an empty
  branch → the root checkout and the session worktree are two working trees of the same repo.
- How: in a session worktree, run `git checkout -b` in the session cwd with no `cd`; use `git -C <repo>` for any
  other repo.
- Seen: ecosys#53, 2026-11-18
- Retired: 2026-12-18: the main session runs at the workspace root, not in a Claude Code session worktree, so the root
  checkout and a session worktree no longer meet

### A child-repo lane worktree is not the session worktree
- Why: the harness Write tool refused files under `.tmp-session/wt/<lane>` of a child repo because it took them for
  the base checkout of the root repo; the lane had to write with Bash heredocs.
- How: before writing another way, check that the path is the lane worktree named in the brief; write with Bash
  there, never in the root checkout.
- Seen: claude-for-everyone-vi#22 and vault#3, 2026-11-18
- Retired: 2026-12-18: the main session runs at the root, so the harness no longer takes a lane worktree for a session
  worktree

### A Remote Control server is invisible when the CLI token is stale
- Why: the hub said "Connected", but the phone and claude.ai/code did not list it: the cached CLI login still held
  a Team-seat token, while the phone used the Pro account of the same e-mail. `claude auth status` showed the old
  plan, not an error.
- How: when a Remote Control environment does not show, compare `claude auth status` (`subscriptionType`, org)
  with the app's account. On a mismatch run `claude auth logout`, `claude auth login`, then start the hub again.
  Project MCP servers such as `notion-ecosys` need `/mcp` → Authenticate again afterwards.
- Seen: S12 hub setup, 2026-11-22
- Retired: 2026-12-18: the Remote Control hub was retired on 2026-11-23

### In a desktop-app worktree session, edit base-checkout files with the shell
- Why: the app blocks Write/Edit outside the session's own worktree, while `worktree-guard` puts lanes under the
  root `.tmp-session/wt/`, so a child-repo worktree is always outside.
- How: change those files with short shell scripts and check them with the repo's own validator.
- Seen: S12, 2026-11-22
- Retired: 2026-12-18: the main session no longer runs in a desktop-app worktree (it runs at the root)
