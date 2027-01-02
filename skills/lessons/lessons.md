# Lessons (public-safe)

How to read and write this log: [`SKILL.md`](SKILL.md). One rule per entry, with `Why`, `Seen` and `Guard`.
Personal lessons live in `private/ops/lessons.md`. When a guard blocks the whole class of a mistake, the entry moves
to [`guards.md`](guards.md) in the same PR. `just lessons-check` (in `just ci` and CI) fails a lesson seen on two
dates whose guard is still text only, unless `tools/lessons/known-gaps.yaml` lists it.

## Working with agents

### Quote the user's request verbatim in every lane brief
- Why: a workflow lane refused its task because the harness relayed the user's latest message (about something
  else) and the brief did not show which request the task came from → the brief described the work but not the ask.
- How: start each brief with "USER REQUEST FOR THIS TASK (verbatim): …" and, when newer messages exist, say that the
  orchestrator handles them.
- Seen: workspace session 1 (brand lane), 2026-11
- Guard: text the lane brief template, skills/core/references/issue-and-brief.md

### Check which Notion workspace a session reaches before the first Notion call
- Why: at session start the inbox page returned 404 and no routines were listed → the client was signed into another
  claude.ai account, and a claude.ai connector (and the routine list) follows that account; one Notion connection
  reaches one workspace.
- How: use the project MCP server `notion-ecosys`; call `notion-get-self` first and stop all Notion calls unless it
  names the `workspace` in `private/ops/notion.yaml`. Before touching a routine, check that `RemoteTrigger list`
  shows the routines in `ops/automations.md`.
- Seen: ecosys#35, 2026-11-16
- Guard: test .claude/hooks/tests/test_settings.py (keeps only the `notion-ecosys` server); the workspace check itself
  is session Start step 0 (text)

### A rule that sorts items by a field names where the field lives
- Why: the two-budget rule split items by owner, but no board field or issue section held an owner → an agent could
  not apply it.
- How: name the source (board field, issue-body section or file) and the default when it is missing.
- Seen: ecosys#42, 2026-11-17
- Guard: not automatable — where a field lives is a document-design judgement; reviewer-correctness reads it

## Verify and Done

### Take every flagged item into the repair list, or write why not
- Why: the voice line check named one line as "too long" (4.6 s, expected 1.2 s). The hand-made repair list left it
  out without a note, and the quality gate refused the video after a 6 min render.
- How: build the list from the report by script. Every line with a certain fault goes in; a line left out needs a reason.
- Seen: nghiep-motion-studio, 2026-12-27 (S46)
- Guard: `render-day --phase render` refuses while a line is over the gate's length limit (nghiep-motion-studio#172)

### Compute a hand-checked number with code before it goes into a test
- Why: a test comment number typed from mental arithmetic was wrong → a hand check is only as good as its arithmetic.
- How: compute the value with a one-line script and paste the printed digits.
- Seen: process-sim-lab#5, 2026-11-17
- Guard: not automatable — arithmetic typed into a test comment is invisible to tools; reviewer-correctness recomputes
  test values

### Look for a routine's output before saying it ran
- Why: a plan said a routine ran on 14/11, but the repo had no branch or PR from it → a schedule was read as a run.
- How: find the PR, branch or log line the run should have left; otherwise write "unverified".
- Seen: ops#45, 2026-11-17
- Guard: text the live-status hard rule in CLAUDE.md and the "last verified run" column of ops automations.md

### After a decision lands early, update every later slot that waits for it
- Why: ADR 0005 merged on 17/11 while the master plan still had a W48 draft slot, a 29/11 decision and an open risk
  for it → only the item itself was updated.
- How: grep the plan and schedule for the decision's name and fix each row in the same PR.
- Seen: ops#43, 2026-11-17
- Guard: not automatable — which later plan rows wait on a decision is judgement; the weekly review checks for drift

## Shipping and CI

### A `ci-result` job names its core jobs and allows only intended skips
- Why: an aggregate that fails on any skipped job breaks repos with dispatch-only or disabled jobs, and one that
  passes on skipped jobs hides a broken core job.
- How: require `needs.<core>.result == 'success'` for each core job; accept `skipped` only for named optional jobs.
- Seen: claude-for-everyone-vi#14, 2026-11-17
- Guard: ci claude-for-everyone-vi .github/workflows/ci.yml job ci-result

### A validator that starts requiring a field plans the existing data in the same change
- Why: requiring `work:` from W48 made every W48+ calendar item invalid, so the PR had to park them all to pass its
  own CI → the rule was added without its data migration.
- How: in the same PR, fix or park the data past the start date, and say which follow-up PR fills it again.
- Seen: lab-to-prod#34, 2026-11-17
- Guard: ci lab-to-prod .github/workflows/validate.yml (runs tools/validate.py on the real calendar)

### A PR that enforces a convention updates every doc that states the old one
- Why: a pr-title check was added while CONTRIBUTING, CLAUDE.md and the PR template still taught the old title form.
- How: grep for the old form and change it in the same PR.
- Seen: physic-ai-for-everyone#17, 2026-11-17
- Guard: not automatable — whether a doc teaches the old convention is semantic; reviewer-correctness greps for it

## Publishing

### Keep bot-written state off a protected branch
- Why: the publish and metrics workflows pushed `published.json` and `metrics.csv` straight to `main`, but the main
  ruleset only accepts pull requests; a live run would have posted, failed to record it, and posted again on the
  next run → the state store was the one branch bots may not write.
- How: keep bot state on its own unprotected branch (`publish-state`), merge it into the checkout before a run, push
  it back after. Readers that need the full record read that branch.
- Seen: lab-to-prod, 2026-11-13 (caught before going live)
- Guard: tool lab-to-prod tools/state_sync.py (test tests/test_state_sync.py), lab-to-prod#21

### Send your own User-Agent from token and API scripts
- Why: dev.to answered 403 with an empty body to a valid key, because it blocks the default `Python-urllib` agent
  → the error looked like a bad key.
- How: set a named User-Agent in every stdlib HTTP helper; test a public endpoint with and without it before
  blaming the credential.
- Seen: lab-to-prod token scripts, 2026-11-13
- Guard: test lab-to-prod tests/test_tokens.py (scripts/tokens/_common.py USER_AGENT), lab-to-prod#25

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
- Guard: ci lab-to-prod .github/workflows/publish.yml and blog.yml (early crons), lab-to-prod#33; test lab-to-prod
  tests/test_wait_until.py

## Public-safe and privacy

### A parse check in a repo with personal data prints the location, not the parser message
- Why: a YAML parser's error text includes the offending source line, so a CI parse check would copy private content
  into the log.
- How: print file, line and a fixed problem text; never `str(exception)`.
- Seen: vault#1, 2026-11-17
- Guard: tool vault tools/check-yaml

### Every value in a guard's block message goes through the mask
- Why: with no manifest, the public-safe guard printed a repo name taken from the command unmasked, so a listed term
  could leak through the block message itself.
- How: route names, paths and terms through `mask()` before printing.
- Seen: ecosys#8, 2026-11-17
- Guard: test .claude/hooks/tests/test_public_safe_guard.py (every value in a block message is masked)

### Prove a concurrency test fails without the fix
- Why: race tests often pass by luck; the mock-lock test in claude-for-everyone-vi#21 was trusted only after it
  failed 3 of 3 runs with the lock removed (forced with `sys.setswitchinterval(1e-6)`).
- How: revert the guard temporarily, run the test, restore it, and note the result in the lane summary.
- Seen: claude-for-everyone-vi#21, 2026-11-18
- Guard: text lane habit; the lane brief asks for it when the change is about threads

### A fact-check file in a public repo paraphrases private repo text
- Why: the weekly fact-check quoted CI conditions, hook comments, issue sentences and file paths of a private course
  repo word for word; the privacy review caught it before merge → the fact-check skill asks for evidence, and the
  lane pasted the evidence it read.
- How: in a public fact-check, cite private work by commit sha and paraphrase it; list paths and numbers only when they
  are already public. Run reviewer-privacy on the weekly PR before merge.
- Seen: lab-to-prod week 2026-W48 PR, 2026-11-20
- Guard: not automatable — a paraphrase of private text needs a reader; reviewer-privacy runs on the weekly PR

## Data and tools

### Page through every mail result in the morning scan, and rescan before the job block
- Why: the scan read only the first page (about 30 of 112 threads), two job and community mails arrived after it,
  and the Gmail connector silently filters security alerts → the report looked complete but was not.
- How: exclude bot senders in the query, follow `pageToken` until none is left, and rerun the scan at the start of
  the job-search block. Say that security alerts cannot be read through the connector instead of reporting none.
- Seen: S13, 2026-11-23
- Guard: not automatable — the mail connector runs in the Desktop session, outside the repos;
  skills/daily-start/SKILL.md §1 step 2 says how

### Run a src-layout package's tests with PYTHONPATH=src in a fresh worktree
- Why: `unittest discover` in a new worktree failed on import → CI installs the package first, a worktree does not.
- How: run `PYTHONPATH=src python3 -m unittest discover -s tests`, or install it editable in a venv under
  `.tmp-session/`; name the local test command in the lane brief.
- Seen: process-sim-lab#3, 2026-11-17
- Guard: text the lane brief `Test:` line, skills/core/references/issue-and-brief.md

### Read a scratch file before deleting it
- Why: `.tmp-session/lessons-pending.md` was deleted after one entry was moved, without reading it first; any entry
  an earlier session left there would be lost → the delete assumed the file held only what this session wrote.
- How: `cat` the file, move every entry, then delete. The same holds for `checklist.md` and `drafts.md`.
- Seen: 2026-11-13
- Guard: hook .claude/hooks/shell-guard.py (warns on `rm` of a session scratch file and blocks `rm -r` of the session
  folders; test .claude/hooks/tests/test_shell_guard.py FilesTest test_rm_of_scratch_list_warns), ecosys#146; the
  read-before-delete step is still a habit

### Render a local Copier template with an explicit `--vcs-ref`
- Why: without a ref, Copier renders the latest tag, not the working tree, so template tests would check old code
  once v0.1.0 is tagged.
- How: pass `--vcs-ref HEAD` in tests; pass a tag for releases.
- Seen: tmpl-project v0.1, 2026-11-17
- Guard: test tmpl-project tests/_kit.py (`--vcs-ref HEAD`)

### Check a download against a checksum file by fields, not by an exact line
- Why: `sha256sum` binary mode writes `<sha> *<file>` and text mode `<sha>  <file>`; an exact two-space grep accepts only one of them. (Corrected 2026-12-15: no CI run ever failed on this; the per-archive file the script fetched used two spaces.)
- How: compare the hash and file name fields and strip a leading `*`.
- Seen: tmpl-project v0.1, 2026-11-17
- Guard: test tmpl-project tests/test_install_tools.py

## Session S15 (2026-11-25)

### Read free disk space from the Windows drive in WSL
- Why: `df -h /` shows the WSL virtual disk's maximum size (about 1 TB), not the space left on the Windows drive that
  holds it (about 30 GB).
- How: report `df -h /mnt/c /mnt/d` next to `du -sh ~`; plan models and renders against the Windows drive.
- Seen: S15, 2026-11-25
- Guard: tool nghiep-motion-studio justfile recipe `disk` (prints both drives)

### Check a new folder against .gitignore before committing it
- Why: the pattern `site/` (no leading slash) ignores every folder named site, so a new docs/site folder vanished
  from git status.
- How: `git check-ignore -v <new path>` before the first commit of a folder; anchor patterns with a leading slash.
- Seen: S15 lane cfe-5, 2026-11-25
- Guard: not automatable — whether a folder should be ignored is a judgement; `git check-ignore -v` shows the rule

### Measure Vietnamese subtitle drift with a large speech model
- Why: faster-whisper base matched 103 of 214 Vietnamese cues and failed the drift gate; large-v3-turbo matched 132
  and passed on the same file.
- How: pick the drift model per language; print the worst cues before loosening any limit.
- Seen: S15 pilot render, 2026-11-25
- Guard: test nghiep-motion-studio tests/test_drift_windows.py (Vietnamese uses large-v3-turbo),
  nghiep-motion-studio#30

### Give a web composer focus before typing into it
- Why: text typed while a social site's composer had no focus was read as keyboard shortcuts; the page jumped to the
  shortcut list and the explore page. Nothing was liked or reposted only because the timeline was still loading.
- How: open the composer, take a screenshot that shows the caret in the text box, then type.
- Seen: S16 manual post, 2026-11-26
- Guard: not automatable — focus in an external web composer is outside the repos

### Send work to the other session yourself
- Why: the main session asked the owner to paste prompts into the lane terminal, though both are local Claude Code
  sessions that can message each other; the owner did copy work the agent could do.
- How: since 2026-12-21 the CC Team session runs lanes itself. When a step needs the Pro session (Chrome, Gmail),
  write it in the PRO block of `.tmp-session/VIEC-HOM-NAY.md`, and message that session when both run on the same
  side; ask the owner only to open the Pro session when none is running.
- Seen: S15 and S16, 2026-11-25 and 2026-11-26
- Guard: not automatable — who passes a prompt to another session is a behaviour no tool sees

### Check each open checklist line before you report what is left
- Why: at the end of a long day the agent listed five "open" items that the owner had finished hours earlier; it read
  them from checklist lines nobody had ticked → the checklist was treated as live status without checking it.
- How: before listing open work, check each open line against its source (the tracker file, `gh`, the chat), and tick
  a line the moment the owner says it is done.
- Seen: S16, 2026-11-27
- Guard: not automatable — whether a line is done needs the owner's chat and the live trackers

## Session S17 (2026-11-28)

### Check cloud service limits against the current docs before writing study material
- Why: a first study page used limits from memory (Lambda 15 minutes, S3 objects 5 TB, gp3 16,000 IOPS, a retired
  ledger database); the provider had changed all of them in the last year → numbers in teaching material go stale fast.
- How: every limit in study notes cites the provider page opened while writing; content lanes must leave a figure out
  when no page confirms it; note old values where practice tests still use them.
- Seen: S17, 2026-11-28 (six stale figures found by the content lanes and the orchestrator)
- Guard: text the content lane brief (leave a figure out when no page confirms it); the "notes generator" named here
  before never existed (corrected 2026-12-18)

### Use absolute paths when a command touches folders outside the workspace
- Why: the public-safe guard resolves relative paths against the workspace, so `cd /mnt/d/...` followed by a
  relative write looked like a write into the public repo and was blocked.
- How: give every path outside the workspace in full, including in `cp`, `mv` and redirects.
- Seen: S17, 2026-11-28 (twice); S18, 2026-11-29 (three times, also `cd X && heredoc > relative`)
- Guard: hook .claude/hooks/public-safe-guard.py (blocks the write; this entry explains the fix); hook
  .claude/hooks/workspace-boundary-guard.py

## Session S18 (2026-11-29)

### Brief a deliverable from the official assignment, not from our own summary of it
- Why: a lane built a model submission from the TA script's summary of an exam brief; the official brief asked for a
  slide file format, file names, page-level book citations and nine viva answers that the summary had dropped.
- How: find the original assignment (shared drive, mail) before writing the brief; save its text next to the work and
  name it as the source of truth in the brief; the lane ends with a row-by-row check against it.
- Seen: S18, 2026-11-29 (eight gaps, a second lane redid the work)
- Guard: text the lane brief template asks for the original assignment path

### Check every claim against the executed output, not the prose around it
- Why: a first draft quoted numbers from the wrong prompt version and a scripted transport as a real API call; the
  surrounding notebook text described a run that did not match the executed cells.
- How: take each number from the executed cell output and name the cell; label scripted or mock runs as simulated.
- Seen: S18, 2026-11-29 (three errors caught by the second pass)
- Guard: not automatable — matching prose claims to executed cells needs a reader; a second pass checks them

### Update the calendar in the same session as a decided time change
- Why: a review moved to 18:30 in the plan files, but the recurring calendar event stayed at 19:30, so the morning
  report read a clash with a class that did not exist.
- How: when Nghiep decides a block's time, change the calendar series in the same session and check two occurrences.
- Seen: S18, 2026-11-29
- Guard: not automatable — the calendar lives outside the repos

### Type community posts without Markdown list markers
- Why: a web composer turned `1.` and `- ` into lists and kept the typed marker, giving "2. 2." and "• -"; a fix with
  Backspace merged two list items.
- How: type references as `[1]`, `[2]` and points as plain paragraphs; read the editor's accessibility tree before
  publishing, and discard and retype rather than patch.
- Seen: S18, 2026-11-29
- Guard: tool ops pack check warns on list markers (private repo, warn only), ops#289

## Session S20 (2026-12-01)

### Unescape text nodes only when rebuilding an HTML page with inline scripts
- Why: `html.unescape` over a whole HTML file turned the escape table inside an inline `esc()` function into raw
  characters and broke the script.
- How: unescape text nodes only, then open the page headless and check the console for errors.
- Seen: S20, 2026-12-01
- Guard: not automatable — the slide builder lives outside the repos; open the page headless and read the console

## Session S21 (2026-12-02)

### Drive a page through its own DOM when the browser window is hidden
- Why: with the browser window behind other windows, screenshots came back grey, element refs went stale between
  calls and coordinate clicks did nothing, so comment boxes and menus never opened.
- How: open the target page directly by URL, insert text with `execCommand('insertText')`, fire the full pointer and
  mouse event sequence on the button, and read the result back from the page text; press a real key only for the
  final send.
- Seen: S21, 2026-12-02
- Guard: not automatable — an external web page driven through the browser

## Session S22 (2026-12-03)

### When two official rule sources disagree, quote both
- Why: a competition's own rules page and the organiser's repository docs said different things about which model
  may produce the dev artifacts; advice built on one source had to be corrected twice.
- How: quote both, treat the competition host's rules page as binding, and re-check the other before changing advice.
- Seen: S22, 2026-12-03
- Guard: not automatable — which source binds is a judgement

### Check Vietnamese subtitle drift against speech onsets
- Why: whisper matched Vietnamese words into the previous sentence, so the drift gate failed (p90 about 1.1 s) while
  every cue started within 200 ms of a speech onset.
- How: cross-check a failing cue against ffmpeg silencedetect onsets before treating it as drift.
- Seen: S22 d2l unit 1 and unit 2, 2026-12-03
- Guard: tool nghiep-motion-studio src/motion_studio/subtitles.py (onset snap), nghiep-motion-studio#30

### Open the lane dispatcher with plain `claude`
- Why: a dispatcher opened with `claude --continue` resumed the main session's transcript, took its name and acted
  as a second main session.
- How: start it with `claude` at the root, never `--continue` or `--resume`; check the new peer's name in ListAgents
  before sending it work.
- Seen: S22, 2026-12-03
- Guard: text ritual in the dispatcher brief

### Cap a task's total tokens before a paid agent run
- Why: in a benchmark dev run three tasks sent 60-68 M input tokens each, scored 0, and used most of the model
  budget, so the spend cap paused the model for the tasks after them.
- How: give the harness a total input-token budget per task (stop and write the summary when it is used up) and
  pick its size per kind of task; 8 M was too tight for multi-step calculation tasks.
- Seen: S23, 2026-12-04
- Guard: test ple-harness tests/test_budget.py (`TOKEN_BUDGET` in serve.py)

### A cloud spend cap is a monthly total
- Why: a spend cap counts the month's gross cost so far; raising it to the amount you want to add spends far
  more than planned, and an enforced cap must be lifted by a person before its amount can change.
- How: set the new cap to (spent so far + what may still be spent), keep a margin under the free credits left, and
  ask the account owner to lift and edit it.
- Seen: S23, 2026-12-04
- Guard: not automatable — the cloud console needs a person to change the cap

### Open a LinkedIn comment box with a real click
- Why: a script `.click()` on a post's Comment button does not open the editor, so the comment never posts.
- How: scroll the button into view, click its coordinates with a real click, then fill the editor and submit.
- Seen: S23, 2026-12-04
- Guard: not automatable — an external web page driven through the browser

## Session S24 (2026-12-05)

### Restack stacked PRs on main after each squash
- Why: `tools/ship/stack-merge` squashed the bottom PR, then `update-branch` of the next one failed with HTTP 422:
  the stack held the original commit and main held its squash, and both touch the same lines.
- How: after each squash, `rebase --onto origin/main <squashed commit>` the remaining branches, retarget them to
  main, wait for checks, merge the bottom PR; or ship a lane's commits as one PR.
- Seen: ple-harness#16-#21, 2026-12
- Guard: tool tools/ship/stack-merge (stops at the conflict; test tools/ship/tests/test_stack_merge.py
  test_stops_on_update_branch_conflict); the restack itself is by hand

### Put benchmark Docker images on SSD and size build timeouts from the last run
- Why: task images of 3-8 GB built for 8 h on a pd-standard disk and 5 of 29 tasks hit a 60-min build timeout,
  though all of them built on an earlier VM.
- How: pd-balanced or pd-ssd within quota, a build timeout from the slowest build seen, and save built images
  (`docker save | zstd` to object storage) so a new VM loads instead of rebuilding.
- Seen: PLE final run 1, 2026-12
- Guard: tool ple-harness scripts/vm-second-model.sh (pd-balanced and a 3-hour build limit by default), ple-harness#32

### Benchmark outputs can carry sandbox secrets: allowlist them by fingerprint, not by path
- Why: an agent copied task-container database dumps (signing keys, API keys generated per run) into its
  deliverables; the pre-push gitleaks hook blocked the entry branch, and once pushed, CI on every later PR scanned
  that ref too and failed.
- How: confirm the values are generated per run (compare two runs), push the entry once with a one-off config kept
  outside the repo, then add the exact fingerprints to `.gitleaksignore` on `main` so CI and the pre-public
  full-history scan stay green without widening any rule.
- Seen: ple-harness entry commit, 2026-12
- Guard: ci ple-harness gitleaks with `.gitleaksignore` fingerprints

### Check a claim about a third party before it goes into prep material
- Why: a remark that a company "already has a chatbot" went straight into interview prep; its site only had a
  phone link and a chat link to a personal number.
- How: open the source (site, profile, document) before writing the claim; if it cannot be checked, label it
  "(said, not checked)".
- Seen: 2026-12-06
- Guard: not automatable — a claim about a third party needs its source opened

## Session S27 (2026-12-08)

### When workflow agents fail on an account switch, do the work inline
- Why: every agent of a workflow failed with "This session belongs to another account", after the main session had already waited for them → the client's account changed between launch and run.
- How: read the failure list first; if it names the account, do the work in the main session (or relaunch after a new user message) instead of resuming the same run. Partial scratch files from the failed agents can still be reused.
- Seen: S26, 2026-12-07; S27, 2026-12-08 (twice)
- Guard: not automatable — the client account is outside the repos

## Session S28 (2026-12-09)

### Browser tabs freeze when the host is short of memory
- Why: social-site tabs stopped responding (screenshots and scripts timed out) while the host had about 1 GB free.
- How: open a fresh tab, and retry later when memory is back, instead of repeating actions on the frozen tab.
- Seen: S28, 2026-12-09 (twice)
- Guard: not automatable — the browser runs on the Windows side, outside the tools

### Ask an agent session for a status before resending
- Why: the dispatcher terminal changed names after a restart (a8 → f7 → f0), so a message to the old name failed.
- How: run ListAgents first and send to the current dispatcher name.
- Seen: S28, 2026-12-09
- Guard: not automatable — the agents list is a harness tool

### Benchmark one clip before moving a step to the GPU
- Why: NVENC in short-lived per-clip ffmpeg processes was slower (0.7–2.4 s session open under WSL2 against a sub-second libx264 encode) and made files twice as large.
- How: time one real clip on both paths before changing a step or a brief.
- Seen: S30, 2026-12-11
- Guard: not automatable — whether a GPU path pays off is a measurement judgement

### Run a device once before documenting it
- Why: whisper `--device cuda` failed (libcublas.so.12 not on the loader path) after it had been written into the runbook.
- How: run the command on the device once, then write it down.
- Seen: S30, 2026-12-11
- Guard: tool nghiep-motion-studio src/motion_studio/cudalibs.py (CPU fallback, CUDA libraries preloaded; test
  tests/test_cudalibs.py)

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
- Guard: not automatable — a one-off on the Windows host, outside the tools

### A session that runs inside WSL cannot supervise steps that need WSL stopped
- Why: compaction and `wsl --export` need every WSL client closed. Each message Nghiep sent through VS Code (WSL
  remote) restarted WSL, so diskpart said the file was in use and two exports failed with `RPC_S_CALL_FAILED` at about
  1.5 GB.
- How: when a step needs `wsl --shutdown`, give the full sequence in one message, say that this session will stop and
  must not be messaged until the step is done (follow on a phone instead), and list what restarts WSL (VS Code, Kiro,
  Docker Desktop, Windows Terminal tabs).
- Seen: S33, 2026-12-14
- Guard: not automatable — the session itself stops with WSL

## Session S34 (2026-12-15)

### Turn off AAC noise substitution for narration
- Why: a re-rendered lesson failed the gate at +0.9 dBTP although its mix was mono and clean; ffmpeg's native AAC
  encoder has perceptual noise substitution on by default and filled high bands with separate random noise per
  channel, which made a 0.5 ms burst in one channel (side peak -17.9 dB, -46.6 dB with it off).
- How: pass `-aac_pns 0` on every AAC encode; before fixing a peak, compare L/R and spectra of the source mix, the
  loudness-normalised mix and the decoded AAC to find the stage that made it.
- Seen: S34, 2026-12-15 (one full re-render was spent on the wrong stage and came out at -16.5 LUFS)
- Guard: test nghiep-motion-studio tests/test_render.py (`aac_args` in the render mux and the Shorts encode),
  nghiep-motion-studio#107

### Measure the encoded file, not the loudness filter's report
- Why: in dynamic mode `loudnorm` reported -2.0 dBTP for a mix that measured -0.98 dBTP as WAV, and the encode added
  more; a peak fix that ignores integrated loudness then cost about 2 LU.
- How: after the mux, measure the finished file the way the gate does; any correction re-checks both true peak and
  integrated loudness. Check the peak-to-loudness ratio before asking for linear mode (TTS lessons run about 21 dB).
- Seen: S34, 2026-12-15
- Guard: tool nghiep-motion-studio src/motion_studio/gate.py (measures the finished file), nghiep-motion-studio#107

### A commit message is not evidence that something failed
- Why: a lesson and a video told a "CI failed in every job" story taken from a commit message; the checksum file the
  script fetched used the format it expected, and no CI run had ever failed.
- How: cite the code, the tests or a recorded run for a claim about what broke; drop the story when none exists.
- Seen: S34, 2026-12-15
- Guard: not automatable — what counts as evidence is a judgement

### Look for an earlier video of the same source before briefing a specialty video
- Why: a specialty brief used a lecture that already had a video three days earlier; the new one repeated its
  pattern names and was published as part 2.
- How: grep `samples/` for the lecture or article before writing the brief; pick a new source or say "part 2".
- Seen: S34, 2026-12-15
- Guard: tool nghiep-motion-studio src/motion_studio/gate.py (warns when a source shares links with an earlier job;
  test tests/test_render_guards.py EarlierSource test_a_source_with_the_same_links, warn only),
  nghiep-motion-studio#124

## Session S35 (2026-12-16)

### Match the comment editor to the post before sending
- Why: a helper climbed the page to the nearest Comment button; the target post showed no comment count yet, so the
  helper opened the editor of another post and one comment landed under the wrong author.
- How: accept only a container that holds exactly one post, check a key phrase of that post, then send. Read the
  result after each send.
- Seen: S35, 2026-12-16
- Guard: not automatable — an external web page; the recipe is in skills/daily-start/references/chrome-recipes.md

### Use the profile page for an invitation that needs a note
- Why: the Connect button on a company's People page sent the invitation at once, without asking for the approved note.
- How: open the person's profile, then More, Connect, Add a note.
- Seen: S35, 2026-12-16
- Guard: not automatable — an external web page; the recipe is in skills/daily-start/references/chrome-recipes.md

### Scheduled prompts die with the session
- Why: session-only scheduled prompts were lost when the machine crashed, so two posts went out hours late.
- How: write each planned time in the live task list, and compare that list with the scheduler after any restart.
- Seen: S35, 2026-12-16
- Guard: not automatable — the harness scheduler is outside the repos; skills/session/SKILL.md keeps the live task
  list

## Session S36 (2026-12-17)

### Check which field has focus before typing a mail body
- Why: a script focused the last text box of the window, so the body went into the mail client's writing-assistant
  box and the assistant wrote its own version into the draft. Nothing was sent; the draft was cleared and typed again.
- How: click in the body, check that the focused element is labelled "Message Body", type, then compare a hash of the
  body with the approved text. If Send does nothing, check the Sent folder, then press Ctrl+Enter in the body once.
- Seen: S36, 2026-12-17
- Guard: not automatable — an external web page; the recipe is in skills/daily-start/references/chrome-recipes.md

### Check that the builder can do what the brief asks before briefing lanes
- Why: the lesson builder wrote a fixed title and a fixed welcome, so two hard rules of a weekly video brief needed a
  code change in the middle of the lane.
- How: before a brief, run the builder once on one item and compare its output with each hard rule of the brief.
- Seen: S36, 2026-12-17
- Guard: not automatable — whether a builder fits a brief is a judgement; run it once first

### Use synthetic values in public commit messages
- Why: the first commit message of a fix quoted two numbers from private data; it was amended before the push. The
  denylist does not know such numbers.
- How: write examples in public commits, PRs and issues with made-up values, even when the bug came from private data.
- Seen: S36, 2026-12-17
- Guard: not automatable — private numbers are not on the denylist; read the message before every push to a public
  repo

### Measure a timing fix again after a month
- Why: a late-cron fix was called done after one good morning; a count a month later showed 15 of 26 mornings on time.
- How: when a timing fix ships, give it a date for a second count and put that date on the issue.
- Seen: S36, 2026-12-17
- Guard: pending lab-to-prod#96

### Find a LinkedIn post by its opening sentence, not by a product name
- Why: clicks by screen position broke when the window changed size; a search by a product name nearly picked another
  post about the same product; one draft was dropped because an earlier comment already made the same point.
- How: find the post by its first sentence, open the editor with the "Comment" button inside that post, read the
  comments already there, type, compare the text with the approved draft, then send.
- Seen: S36, 2026-12-17
- Guard: not automatable — an external web page; the recipe is in skills/daily-start/references/chrome-recipes.md

## Session S37 (2026-12-18)

### Count a number in a PR body from the diff
- Why: a PR body said 9 new tests while the diff added 11 → the count came from memory of the work, not from the diff.
- How: count with `git diff --stat` or a grep of the diff (`def test_`) right before quoting a number.
- Seen: S37, 2026-12-18
- Guard: not automatable — a number in prose needs a reader; reviewer-correctness compares it with the diff

## Session S38 (2026-12-19)

### Gate on the merge verdict, not on the exit status of a background task
- Why: `tools/ship/merge <org/repo> <n> > log; cat log` ran in the background; argparse refused the positional repo,
  but the task exited 0 from `cat`, so it looked successful → a `;` chain reports its last command's status.
- How: call `tools/ship/merge --repo <org/repo> <n>`; end the command with `grep -q 'VERDICT: MERGED' <log>`.
- Seen: S38, 2026-12-19; again at the S38 day close (a worktree was removed after a REFUSED verdict,
  because the cleanup ran after `;`)
- Guard: test .claude/hooks/tests/test_shell_guard.py (MergeVerdictTest: a merge with stdout to a file that ends on
  `cat <log>` is blocked), test tools/ship/tests/test_merge.py (a usage error prints `VERDICT: ERROR` on stdout), ecosys#159

### Run a long merge wait unbuffered and rerun a stale check early
- Why: `tools/ship/merge --wait` sent to a file printed nothing for 21 min while a stale `gitleaks` check stayed
  IN_PROGRESS after its run passed → Python block-buffers stdout to a file; `--wait` hints the rerun only at the end.
- How: until the tool is fixed, run it as `python3 -u tools/ship/merge --wait ...` with a timeout; when the run is
  done but its check is still pending after 2 min, run `gh run rerun <id>`.
- Seen: S38, 2026-12-19
- Guard: test tools/ship/tests/test_merge.py (lines flushed as printed; --wait stops on a stale check after STALE_GRACE_SECONDS with the rerun command), ecosys#160

### Pick a speech audio bitrate that keeps the file under the send limit
- Why: SendUserFile refused a 62-min speech m4a at 96 kbps (35.5 MiB, limit 30 MiB) → the bitrate was fixed, not
  picked from the duration.
- How: encode long speech as mono AAC at 56 kbps (62 min came out at about 21 MB); keep chapters with
  `-map_chapters 0`.
- Seen: S38, 2026-12-19
- Guard: pending nghiep-motion-studio#127

### Treat an empty board export as an auth failure
- Why: `just board-export --stdout` printed "0 items" while `GH_TOKEN` was set and 118 items with `env -u GH_TOKEN` →
  the session token overrode the gh login, and the tool rendered an empty answer as an empty board.
- How: run `just board-export` (the tool drops GH_TOKEN itself and fails on 0 items; so do the merge and ws tools, ecosys#172); doubt any zero count from any other gh read before reporting it.
- Seen: S38, 2026-12-19
- Guard: test tools/board/tests/test_export.py (FakeGhTest: gh runs without GH_TOKEN; 0 items exits 1 with an auth hint), ecosys#161

### Check a relayed number at its source before it goes into a brief
- Why: a lane brief quoted a count from a reviewer's probe as if the PR stated it; the lane checked the PR and refused
  it → the orchestrator passed on a number it had not opened at the source.
- How: name the source of each number in a brief; open it first, or mark it "(from the reviewer, not checked)".
- Seen: S38, 2026-12-19 (the lane caught it; the fact-check step held)
- Guard: not automatable — a relayed number needs a reader to open its source; the lane and fact-check skill check it

### Hide /dev/dxg behind /dev/full, never /dev/null
- Why: a CPU voice step run under `unshare` with `/dev/null` bound over `/dev/dxg` was refused → the repo CPU probe
  flags any open fd with `/dev/dxg`'s device number, and the probe's own stdin is `/dev/null`.
- How: inside `unshare -U -r -m`, run `mount --bind /dev/full /dev/dxg`; no process holds `/dev/full` open.
- Seen: S38, 2026-12-19
- Guard: pending nghiep-motion-studio#128

### Find a Windows venv worker by its command line, not by its exe path
- Why: a probe matched the clone venv's `Scripts\python.exe` at 4 MB, so a pause would have left the real worker
  running → a Windows venv's `python.exe` is only a launcher that starts the real interpreter as a child process.
- How: select `Win32_Process` by `CommandLine` (for example `*ms-gpu*`), measure every match, stop each one by its
  `ProcessId`, then check that none is left.
- Seen: S38, 2026-12-19
- Guard: pending nghiep-motion-studio#129

### Check what a log column measures before quoting its number
- Why: a reply said the Windows clone worker used about 70 MB, taken from an earlier run log; the worker peaks at
  3.2 GB → that log column measured the venv launcher, not the worker.
- How: read the code that writes the number and confirm which process or file it reads before quoting it.
- Seen: S38, 2026-12-19
- Guard: not automatable — whether a number means what the prose claims needs a reader; the probe fix itself is
  pending under the Windows worker lesson above

### Move a render script used on a second day into nghiep-motion-studio
- Why: the gate script, `video.sh`, `nogpu.sh` and `asr.py` lived in session scratch and were copied and patched for
  each day's render → each fix lived in a copy with no test or review, and scratch is cleaned at session end.
- How: the second time a scratch script is copied, make it a tool or justfile recipe in the repo, with a test.
- Seen: S38, 2026-12-19
- Guard: pending nghiep-motion-studio#130

### Retake a cached clone-voice line with a new seed, not by deleting its file
- Why: deleting a line's cached audio and running the voice step again gave the same take → the clone engine uses
  one fixed seed (1234) for every line, and its output is fixed per text and seed.
- How: make takes with other seeds, pick one by ear, and keep that seed with the line so the next build reuses it.
- Seen: S38, 2026-12-19
- Guard: pending nghiep-motion-studio#131

### Have the owner hear cloned-voice lines before upload; ASR is only a filter
- Why: faster-whisper large-v3-turbo passed two cloned-voice lines that the owner heard as faulty → ASR checks the
  words it can match, not how a line sounds, so a faulty take can still read as the right text.
- How: use ASR to rank lines for review, send the lines to the owner, and stage the upload only after his reply.
- Seen: S38, 2026-12-19
- Guard: pending nghiep-motion-studio#132

### Rerun a cancelled required check before reading a merge block as a red PR
- Why: branch rules blocked a merge although the pr-title check had passed → a second `gh pr edit` started a second
  pr-title run, GitHub cancelled it, and the cancelled run counted as the required check.
- How: rerun the cancelled run with `gh run rerun <id>`, then merge again through `tools/ship/merge`.
- Seen: S38, 2026-12-19
- Guard: text (guard idea: tools/ship/merge reads a cancelled required check as stale and prints the rerun hint);
  today test tools/ship/tests/test_merge.py only refuses a CANCELLED check as failing

## Session S39 (2026-12-20)

### Check the gate record right after every render, `--from shorts` included
- Why: a render resumed with `--from shorts` skipped the gate, so the job had no `.gate.json`; the gap showed only at
  stage-upload, days later → the gate runs only in a full render, and nothing checked its record before staging.
- How: right after a render, check that the job folder holds a passing `.gate.json`; if not, run `just gate` before
  the job counts as rendered.
- Seen: S39, 2026-12-20
- Guard: pending nghiep-motion-studio#134

### Check every uploaded item live before reporting the upload done
- Why: uploads were reported done from a green run, with no look at the titles and descriptions of the live items →
  a finished run proves the API calls, not what viewers see.
- How: after finish-upload, read each item back (status, publish time, title, every description part, playlist,
  thumbnail) and report done only when all match the staged record.
- Seen: S34, 2026-12-15; S39, 2026-12-20
- Guard: pending nghiep-motion-studio#135

### Write only public-safe text to the Notion mirror
- Why: inbox lines and archive pages in the Notion mirror held employer names from the job search, people's names,
  pay figures and day-job names for several weeks, written by both the coding session and the chat assistant → the
  rule was only text in the Notion config and the data rules; nothing checked a write made through MCP.
- How: write totals and `<repo>#<n>` refs, never names or figures; a detail that needs a name stays in private ops,
  and the line points there.
- Seen: S39, 2026-12-20 (found in a review of the whole workspace; the line that opened the session was one of them)
- Guard: hook .claude/hooks/notion-guard.py (blocks a local-denylist term, a pay figure or a claude.ai link in any
  Notion write from Claude Code, project server and claude.ai connector; test .claude/hooks/tests/test_notion_guard.py
  test_denylist_term_blocks, test_pay_figures_block), ecosys#164; text the chat assistant's instructions in private
  ops (it writes through its own connector, which no hook sees)

### Gate cloned-voice audio on repeated and overlong lines, not only on ASR words
- Why: the cloned voice read 4 short sentences twice over in 2 videos, and the render gate still passed → the gate
  matched the ASR words against the script but did not flag a repeated phrase or a line much longer than its text;
  only a second ASR pass showed it.
- How: before staging, compare each line's duration with its text length and look for repeated phrases in the ASR
  output; retake any line that fails.
- Seen: S39, 2026-12-20
- Guard: text (guard idea: a motion-studio issue for a gate check that flags a repeated or unusually long line)

## Session S40 (2026-12-21)

### Write the next week's study material at the Sunday review
- Why: the day began with no study-book lessons for its three study blocks and a listening list that ended on 20/12
  → the rules "write the next list at the Friday session" and "write the next lessons at the evening close" were text
  only, nothing checked them before the morning, and the W51 review had no step for them.
- How: at the Sunday review, write the study-book lessons and the listening rows for the whole next week and run
  `check_sohoc.py` and `check_listening.py` until both pass; at the evening close, check tomorrow again.
- Seen: S40, 2026-12-21
- Guard: hook .claude/hooks/session-start-check.py (study coverage, ecosys#167; test
  .claude/hooks/tests/test_study_coverage.py); tool ops learn/check_sohoc.py (ops#317); text skills/weekly-review
  step 8 and the session End step 2

### Validate a staged file together with the sibling files its check reads
- Why: a pre-commit hook copied only the staged data file to a temp dir and refused a valid file → the validator also
  reads prep files next to its `--data` path, and the synthetic fixtures had no prep record, so the tests passed.
- How: when a hook validates staged content, materialize the whole staged folder (`git checkout-index --prefix`), and
  add a fixture that exercises every cross-file check of the tool.
- Seen: S40, 2026-12-21
- Guard: test ops ci/test_ci.py (private repo; prep record staged / missing), ops#325

### Replay real history before a new blocking hook ships
- Why: a new notion-guard inbox format check (ecosys#180) passed its synthetic tests but would have blocked 72 of 77
  past inbox writes (end lines with a title, bold tags, date tags, the weekly archive rewrite) → the tests covered the
  shape the author imagined; only a replay of the session transcripts found the real shapes.
- How: before a hook that blocks a recurring write ships, replay the past calls of that tool from the session
  transcripts through it and report pass and block counts; check only what the rule is about (the CC lines), never
  the whole shape.
- Seen: S40, 2026-12-21
- Guard: text (guard idea: the reviewer-correctness agent file asks for a transcript replay when a PR adds a blocking
  hook; the ecosys#180 PR records its replay counts)

### Take the seat from each record's entrypoint, not from the transcript folder
- Why: the first `just tokens` counted Claude Desktop sessions twice, once per seat → Desktop sessions that run in
  WSL write to the WSL transcript folder and keep a copy under the Windows profile on /mnt/c.
- How: dedupe message ids across every transcript root, and take the seat from each record's `entrypoint`
  (`claude-desktop` = Pro).
- Seen: S40, 2026-12-21
- Guard: test tools/session/tests/test_tokens.py (Seats tests of seat_of in tools/session/_tokenslib.py), ecosys#183

### Read big files on /mnt/c with a large buffer
- Why: a 7-day token report took 63 s → Python's default 8 KiB read buffer is slow over the WSL 9p mount.
- How: open the file with `buffering=8 << 20`; the same report then took 7.6 s.
- Seen: S40, 2026-12-21
- Guard: tool tools/session/_tokenslib.py (READ_BUFFER), ecosys#183

### Match a guarded program only where it runs, not as a word in an argument
- Why: ship-guard blocked a read-only `tools/ws/denylist-scan` call because its file list held the path of the merge
  tool → the guard matches the merge tool path as a word anywhere in the command, not only as the program it runs.
- How: until the guard is narrowed, pass such a file list through a file or a glob instead of naming the merge tool
  path in the command.
- Seen: S40, 2026-12-21 (ecosys#159 review)
- Guard: text (guard idea: a ship-guard test that a read-only tool with the merge tool path as an argument passes)

### Give a test a fake clock whenever it fakes sleep
- Why: an in-process `stack_merge` test stubbed `sleep` but kept the real clock, so it busy-looped for the whole
  1800 s check timeout → the fake sleep did not advance time, so the wait loop never reached its deadline.
- How: stub sleep and clock together, so each fake sleep moves the fake clock, and set a small check timeout in tests.
- Seen: S40, 2026-12-21 (ecosys#172)
- Guard: text (guard idea: a test helper that requires a fake clock with every fake sleep and a small check timeout)

### End every case branch of a fake script with its own exit
- Why: a fake `gh` script printed a second answer → one `case` branch had no `exit`, so it fell through into the
  next branch; a token check that failed first had hidden it.
- How: end each branch of a fake command with `exit <code>`, and assert on the whole output, not only its first line.
- Seen: S40, 2026-12-21 (ecosys#172)
- Guard: text (guard idea: a lint in the hook tests that every case branch of a fake script ends with exit)

### Give every cat in a chained command an input
- Why: the agent shell hung until its timeout on a chained heredoc command → a bare `cat >> /dev/null` had no file
  and no pipe in, so it waited on stdin.
- How: give `cat` a file, a heredoc or a pipe; to create or truncate a file, use `: > <file>`.
- Seen: S40, 2026-12-21 (a lane on ops#321)
- Guard: text (guard idea: shell-guard warns on a bare `cat` with no file and no pipe in, inside a chained command)

### Keep a wrapper gate's start threshold at or above the tool's own preflight minimum
- Why: to start a stalled render, the render gate's start threshold (WSL available memory) was lowered to 3584 MB;
  the video tool's narrate step checks for 4000 MB itself, so the step started, failed in 3 s, and the gate stopped
  → the gate threshold was set without reading the minimum of the tool it wraps.
- How: read the tool's own preflight minimum and keep the gate's start threshold at or above it (the gate was
  restarted at 4096 MB).
- Seen: S40, 2026-12-21
- Guard: text (guard idea: the gate script reads the tool's minimum and refuses a lower start threshold)

### Bring every AAC encode of a normalised mix under the same peak fit
- Why: Shorts skipped the safety net of the long render; the AAC encode lifted a clip from -2.0 to -0.79 dBTP and
  the render gate stopped → only one of the two encode paths called the peak fit.
- How: any path that encodes a normalised mix to AAC goes through `render.fit_encoded_peak`.
- Seen: S40, 2026-12-21
- Guard: test nghiep-motion-studio tests/test_shorts.py CutPeakTest (nghiep-motion-studio#140)

### Run a wrapper script that calls gh without GH_TOKEN too
- Why: a staging script ran `gh release create` with the session's GH_TOKEN and got HTTP 403 on all three videos →
  the token rule was applied to direct gh and git calls only.
- How: run any wrapper that calls `gh` (stage-upload, release tools) under `env -u GH_TOKEN`.
- Seen: S40, 2026-12-22
- Guard: text (guard idea: stage-upload clears GH_TOKEN itself; shell-guard checks only direct gh/git calls)

### Pass the topic window to stage-upload when the gate ran with a non-default one
- Why: a copied staging script had no `--topic`, and the dry run refused all three videos → the script was copied
  from a day whose jobs all used the default window.
- How: pass `--topic` for every job whose gate ran with a non-default window (explainer 480–900 s, lesson); run the
  dry run first.
- Seen: S40, 2026-12-22
- Guard: stage-upload's own refusal in the dry run

### Check that CI starts at all before merging a repo that came in from outside
- Why: the org requires SHA-pinned actions, so an unpinned workflow ended in startup_failure and the PR had no
  checks → the imported repo's workflows were never run under the org settings.
- How: open a first PR and confirm its checks appear before planning the merge; pin every `uses:` to a SHA.
- Seen: S40, 2026-12-22 (hcmc-aqi-mlops#2)
- Guard: tools/ship/merge refuses a PR with no checks (guard idea: `ws-status --strict` flags unpinned `uses:` lines)

### Pin the linter version in CI when CI lints with the tool's default rules
- Why: ruff's default rules change between releases, so the same code can pass today and fail tomorrow.
- How: pin the exact linter version in the CI install step.
- Seen: S40, 2026-12-22 (hcmc-aqi-mlops)
- Guard: ruff pinned in hcmc-aqi-mlops CI

### Call motion-studio commands through its justfile
- Why: `python3 -m motion_studio` failed with "No module named motion_studio" after a live dispatch, so a batch
  script stopped between upload and finish-upload → the justfile sets PYTHONPATH=src and PATH; the bare module does not.
- How: use `just finish-upload <staged.json>`, `just pending-cleanup` and the other just recipes.
- Seen: S41, 2026-12-22
- Guard: text (`just morning` already prints the just form in its 11. line)

### Make a batch upload script safe to rerun
- Why: the rerun after a finish-upload failure would have uploaded the first video a second time; it was caught by
  hand → the script dispatched every job again without checking which runs had already succeeded.
- How: skip the dispatch of a job whose upload run already succeeded; then run only the missing finish steps.
- Seen: S41, 2026-12-22
- Guard: text (guard idea: youtube_dispatch refuses a tag whose release already has an upload record)

### Keep one date rule in one plain module when config, scripts and pages all need it
- Why: the blog's live-date rule lived in `lib.ts`, which reads `import.meta.env`, so neither `astro.config.mjs`
  nor the plain node check could import it → copying the timezone logic would let the copies drift apart.
- How: keep the rule in a plain `.mjs` module that `lib.ts`, the config and the check all import.
- Seen: S41, 2026-12-22 (lab-to-prod#126)
- Guard: lab-to-prod blog/scripts/check-dist.mjs fails when pages, RSS or sitemap disagree with `blog/src/live.mjs`

## Session S41 and S42 (2026-12-22 and 2026-12-23)

### Point the TTS steps of the motion-studio kit at the cache that holds every voice
- Why: an offline run that needed a second voice failed → the Kokoro steps used the default HF cache, while the kit
  cache held only one voice, and `HF_HUB_OFFLINE=1` stopped the download.
- How: set the same `HF_HOME` for every Kokoro step, and fill that cache with every lesson voice before an offline run.
- Seen: S41, 2026-12-22
- Guard: text (known gap until the kit caches every lesson voice)

### Make a watcher read only the status lines written after it started
- Why: a build watcher matched an old FAILED line in an append-only status file and returned at once.
- How: start reading at the line after the last start marker (`tail -n +<line>`), never from the top of the file.
- Seen: S41, 2026-12-22
- Guard: text

### Make 15 cloned-voice takes up front for a line of 3 to 7 words
- Why: 4 of 16 short lines had no clean take in 5 seeds; 10 more takes fixed them, and a take costs about 3 s.
- How: generate 15 takes for each short line in the first pass.
- Seen: S41, 2026-12-22
- Guard: text (the generator takes a take count)

### Replace temp paths with a placeholder before comparing two outputs
- Why: a "packs unchanged" test failed only because the two builds ran in different temp folders.
- How: replace the temp folder with `<dir>` in both outputs before the comparison.
- Seen: S42, 2026-12-23
- Guard: test (the pack test replaces the temp folder)

### Test a Vietnamese-text check with a letter only Vietnamese has
- Why: "Xin chào" passed a Vietnamese-letter check that also matched French accents.
- How: use đ or ư in the test input.
- Seen: S42, 2026-12-23
- Guard: test

### Drop "@" from code names in X posts
- Why: "(@st.cache_resource)" in an X draft would have tagged an account → X makes "@word" a mention.
- How: write decorator and code names without "@" in X text.
- Seen: S42, 2026-12-23
- Guard: text (guard idea: the pack builder flags "@" followed by a word in X blocks)

### Take every time in the day's list from `date`
- Why: the day's list showed times 20 to 50 min ahead of the clock on a busy morning → they were guessed.
- How: run `date` before writing a time; `tools/session/daylist` stamps the time itself.
- Seen: S42, 2026-12-23
- Guard: text (guard idea: lint day-list times later than now)

### Pin file metadata by content hash when a generator's source moves into git
- Why: git drops mtimes, so a fresh clone would have reset every date that a page generator showed.
- How: keep a dates file keyed by content hash next to the sources, and test it.
- Seen: S42, 2026-12-23
- Guard: test (the page generator's date test)

### Never resolve a path that starts with an unexpanded variable against the working folder
- Why: a guard blocked `$S/x.md` in the scratchpad because it read the path as relative to the working folder.
- How: treat a path that starts with an unexpanded variable as unknown, not as relative.
- Seen: S42, 2026-12-23
- Guard: test (ecosys#195); the other guards still resolve `git -C $VAR` from the working folder (text)

### Let only "the answer is no" stop an irreversible action quietly
- Why: a remote check that decided an upload treated every error the same way as "not uploaded yet".
- How: raise a distinct exception for "no"; every other error stops the run.
- Seen: S42, 2026-12-23
- Guard: test (motion-studio upload-day test)

### Change a file that two sessions write only through one locking append command
- Why: two sessions append to the day's list at the same time.
- How: append with `tools/session/daylist`, which takes a lock.
- Seen: S42, 2026-12-23
- Guard: test (ecosys#194)

### Check every consumer of a state when a skip table gains a seat
- Why: a new seat in the morning skip table changed what `state == "run"` meant for connectors, the Chrome list and
  the session steps.
- How: grep every reader of the state and add a test case per reader.
- Seen: S42, 2026-12-23
- Guard: test (ecosys#193)

### Make a daily-job row text specific enough to map to one step
- Why: the row "Jobs" mapped to the first numbered step that contained the word, which was the wrong one.
- How: write a row text that only its own step contains.
- Seen: S42, 2026-12-23
- Guard: test (ecosys#193)

### Let only one tool add the time to a line
- Why: the pack logger and the day-list tool both stamped a time, so lines carried two times.
- How: the caller passes text only; the day-list tool stamps the time.
- Seen: S42, 2026-12-23
- Guard: test (the pack logger test)

### Read the merge verdict before stating that a PR merged
- Why: a PR was reported as merged before its merge log said so.
- How: read the VERDICT line of the merge log first.
- Seen: S42, 2026-12-23
- Guard: text

### Edit a shared batch file only by appending or by replacing one unique substring
- Why: a script rebuilt a shared approvals file from a slice and cut a block another session had added 7 min earlier.
- How: append, or replace one exact unique substring; never rebuild the file from slices.
- Seen: S42, 2026-12-23
- Guard: text (guard idea: give the approvals file the same lock-and-append tool as the day's list)

### Find the repo of a path from its git remote before applying public-repo rules
- Why: a hook blocked the session trailer in private-repo worktrees under `.tmp-session/wt/` three times in one day →
  it did not follow `env -C <dir>` or `git -C $W`, so it judged the session's folder, the public root repo; a
  blocked compound command also skipped its `git add`.
- How: work out the folder of the command first, then its repo from every remote URL; treat any doubt as public. A
  `cd` or an assignment that may not have run in this shell is doubt.
- Seen: S42, 2026-12-23
- Guard: hook .claude/hooks/claude-link-guard.py (repo from the git remote, folder from `cd`, `env -C`, `git -C` and
  line variables; test .claude/hooks/tests/test_claude_link_guard.py RepoLookupTest), ecosys#205

### Make each private-repo CI workflow a single job
- Why: a private repo billed 11 min per PR for about 2 min of compute, because each job bills at least one whole minute; the org reached 90 % of its free minutes.
- How: one job per workflow in private repos.
- Seen: S42, 2026-12-23
- Guard: text in skills/ship §3 (ecosys#203, ecosys#204)

### Check the upload queue before planning an upload time
- Why: a batch staged the evening before had already gone up in the evening cron, so a planned dispatch failed with
  "release not found".
- How: read `gh release list` for the draft and the last upload run before setting a time.
- Seen: S42, 2026-12-23
- Guard: text (guard idea: the morning gather prints, for each staged job, whether its draft still exists)

### End a background command on the script's own exit status
- Why: a background upload script exited 1, but the task reported 0 because the command ended on `| tail`.
- How: log to a file and end on the script's exit status or a `grep -q` of its done line.
- Seen: S42, 2026-12-23
- Guard: text (shell-guard covers only the merge tool)

### When adding an actor check, run every command the docs show
- Why: two docs told readers to use an actor name that a new permission check refused; the tests and the demo
  script did not catch it.
- How: grep the docs and scripts for every actor value and run each command after the change.
- Seen: S42, 2026-12-23
- Guard: text (guard idea: a test that parses the `--by` values in the docs)

## Session S43 (2026-12-24)

### Search the code before a brief says a check is missing
- Why: a lane brief asked for a gate check that had been in the publish code for a month.
- How: open the function that would hold the check and name it in the `Checked:` line; a git log and one file-name
  grep are not enough.
- Seen: S43, 2026-12-24
- Guard: text (lane-brief-guard only checks that the line names a git log or grep)

### Check whether an open issue already shipped before offering it as work
- Why: two of three faults offered as work were fixed two days earlier; only the issues were still open.
- How: look for a merged PR that refers to the issue, and for the live result.
- Seen: S43, 2026-12-24
- Guard: text (guard idea: list open issues that a merged PR refers to)

### Read the seat of a session from its entrypoint before the CLI login
- Why: the morning tools chose the Team seat inside Claude Desktop, because `claude auth status` answers for the CLI
  login of the machine.
- How: read `CLAUDE_CODE_ENTRYPOINT` first.
- Seen: S43, 2026-12-24
- Guard: test tools/session/tests (test_desktop_entrypoint_is_pro_without_auth_status, ecosys#207)

### Save the ids of an irreversible step before any later check
- Why: an upload job kept its result file only after the live check, so a dead runner could cause a second upload. `gh
  release upload --clobber` is a delete, then an upload, and can lose the old file.
- How: write the ids to durable storage first; delete the draft when that write fails, so a re-run cannot upload a
  complete batch again.
- Seen: S43, 2026-12-24
- Guard: test lab-to-prod tests/test_youtube_live_check.py

### Do not identify one upload by a tag that can be used again
- Why: a batch staged again under the same tag would have taken the old video ids, and the cleanup would have deleted
  its new files.
- How: compare the upload time with the staging time before trusting a stored result.
- Seen: S43, 2026-12-24
- Guard: test nghiep-motion-studio (test_a_result_from_before_the_staging_is_ignored)

### Treat a failed download as unknown, not as absent
- Why: a network error on a queue run was read as "not uploaded", so a complete batch could be sent again.
- How: only gh's own "no artifact" message may count as absent; every other error stops the step.
- Seen: S43, 2026-12-24
- Guard: test nghiep-motion-studio (test_a_gh_failure_is_never_taken_for_not_uploaded)

### Decide a memory-based test skip when the test starts
- Why: in a 6-minute run the free memory fell below the floor after import, and the guard's exit 3 looked like a code
  failure.
- How: check the memory inside the test, not at import. Exit 3 in an unrelated test: run it again first, with the env
  variables that `just` sets.
- Seen: S43, 2026-12-24
- Guard: text (known gap in nghiep-motion-studio tests/guardskip.py)

### Put the lane name in every log and scratch file name
- Why: two lanes wrote to the same log, and a green run looked like 17 failures.
- How: name the file `<session>-<lane>-<what>.log`.
- Seen: S43, 2026-12-24
- Guard: text (the brief template can give the log path)

### Leave a field empty when there is nothing to post
- Why: a pack builder gave the note "Not needed" a copy button, as if it were the first comment of 8 posts.
- How: an empty value means nothing; a sentence is content.
- Seen: S43, 2026-12-24
- Guard: test (test_a_note_in_the_comment_block_is_not_a_comment, private ops)

### Read the real files before writing a guard for a file type
- Why: a clock guard looked for done marks, but review files write `Finished by ...:`.
- How: list the forms in use with grep, then write the pattern and one test per form.
- Seen: S43, 2026-12-24
- Guard: test .claude/hooks/tests/test_clock_guard.py

### Reproduce a false block with the exact command before fixing the guard
- Why: an issue blamed worktree paths; the hook really lost the folder in `env -C` and in `git -C $W`.
- How: run the hook with the blocked command as input, and keep that command as a test.
- Seen: S43, 2026-12-24
- Guard: test .claude/hooks/tests/test_claude_link_guard.py

### Compare old and new behaviour when a guard learns a new shell form
- Why: the first fix let through lines that the old version blocked; a second reviewer found it, the lane's tests did
  not.
- How: run both versions on the same inputs, and keep the old folder as a candidate unless the move is certain.
- Seen: S43, 2026-12-24
- Guard: test .claude/hooks/tests/test_claude_link_guard.py (test_uncertain_cd_keeps_both_folders)

### Measure card text as it is drawn, in width and in height
- Why: a long label was clipped and a two-line note was drawn under the lesson, because the measure ignored capitals
  and letter spacing.
- How: measure the final string with the final style; raise when it does not fit.
- Seen: S43, 2026-12-24
- Guard: test lab-to-prod tests/test_render.py (width; the height is open in lab-to-prod#134)

### Write a row that a tool reads in the tool's own format
- Why: a posted item was logged with its id at the end, so the slot list still showed it as open.
- How: put the row format next to the place where the writer works: id first, one row per channel.
- Seen: S43, 2026-12-24
- Guard: text (tools/session/README.md)

### Write a filter's own figure as reported, not as measured
- Why: an approved post gave a loudness figure as measured, but it was the filter's own report before the encode.
- How: write "measured" only for a separate measurement of the file, and name the file.
- Seen: S43, 2026-12-24
- Guard: text (guard idea: a line in the fact-check step of lab-to-prod)

### Spell numbers and acronyms out for the cloned voice
- Why: "8192" was read as "eight nine two" and "16384" as "sixteen point three eight four"; some lines were read
  twice.
- How: give the voice step words, not digits, listen again with a larger model, and retake every line that differs.
- Seen: S43, 2026-12-24
- Guard: text (guard idea: the voice step spells numbers of 3 digits and more)

### Quote a YAML value that contains a colon and a space
- Why: a new deadline line broke the whole file, because an unquoted value held `: `.
- How: quote every free-text value, and run the file's checker in the same step.
- Seen: S43, 2026-12-24
- Guard: text (the deadlines checker fails on it)

### Keep sample values out of an extraction prompt
- Why: the prompt said "a percent, for example 8", and the model returned 8 for three documents that print another
  rate.
- How: describe the format without a value; compare each wrong answer with the words of the prompt before blaming the
  model.
- Seen: S43, 2026-12-24
- Guard: not automatable — only a score on labelled samples shows it

### Give a duplicate check a second key
- Why: the first copy had no tax ID, so the key tax ID + number never matched, and the second copy went through.
- How: add a second key (seller name + number), and test the case where the first copy is incomplete.
- Seen: S43, 2026-12-24
- Guard: text (covered by a test in a local demo only)

## Session S44 (2026-12-25)

### Size a flexible box after the elements below it are placed
- Why: the note on a stat card took its height from the free space before the lesson line was subtracted, so the two overlapped.
- How: place the fixed elements first, give the flexible box what is left, and raise when nothing is left.
- Seen: S44, 2026-12-25
- Guard: test `test_stat_note_ends_above_the_lesson` (lab-to-prod#136)

### Filter an owner's API listing by visibility before showing it
- Why: a listing made with the channel owner's token also returns scheduled and private videos, and the run log is public.
- How: ask for the visibility of each item and drop everything that is not public before any line is printed.
- Seen: S44, 2026-12-25
- Guard: test `test_channel_scan_never_shows_a_video_that_is_not_public` (lab-to-prod#137)

### Measure hook and test time with CPU or monotonic time
- Why: the WSL wall clock stepped about 2 s at intervals while CPU time stood still, so a different line looked slow on each run.
- How: use `time.process_time()` for work and `time.monotonic()` for waiting, never `time.time()`.
- Seen: S44, 2026-12-25
- Guard: text (.claude/hooks/tests/test_walker_fuzz.py measures with process_time; ecosys#222)

### Give a recursive text reader a work limit that every caller blocks on
- Why: the shell walker stopped silently at depth 6, and guards that fail open on bugs would have allowed a line that broke it.
- How: raise one named exception at the limit, and test that every guard blocks on it.
- Seen: S44, 2026-12-25
- Guard: test `WorkLimitTest.test_every_guard_blocks` in the hook tests (ecosys#222)

### Compare a changed parser with the old one on real and on generated input
- Why: 41,800 real commands showed no loss, but a generated layout (a line break before `in`) exposed a command the new walker hid.
- How: run old and new side by side, list what only the old one found, and send the diff to an independent review before the merge.
- Seen: S44, 2026-12-25
- Guard: test `CaseTest.test_piped_shell_in_a_branch_is_not_a_pattern` and .claude/hooks/tests/test_walker_fuzz.py (ecosys#222)

### Check each narration line's audio length against its text
- Why: a 26 s line with 22 s of silence passed the gate, the speech-to-text pass (its words were right) and the owner's review; the tail trim missed it because a stray noise followed the silence.
- How: compare the audio length with the length the text needs, and list the lines far over it.
- Seen: S44, 2026-12-25
- Guard: gate check `line-reads` (nghiep-motion-studio#156)

### Give each lane its own scratch subfolder
- Why: one agent overwrote another's script in the shared scratch folder; the rerun printed nothing and exited 0.
- How: put temporary files in a subfolder named after the lane.
- Seen: S44, 2026-12-25
- Guard: text

### Name the target repo's own test command in a lane brief
- Why: a brief said `just ci`, but the private ops repo runs its checks with another command, so the lane had to find it.
- How: read the repo's CLAUDE.md or CI file and copy the command from there.
- Seen: S44, 2026-12-25
- Guard: text (the hook `lane-brief-guard` checks that a Test command is there, not that it fits the repo)

### Read `cd` in a shell line through one helper that knows redirects
- Why: a redirect in front of the folder hid the `cd` from the guards, so they judged the command in the wrong folder.
- How: every guard asks the same helper for the folder of a command.
- Seen: S44, 2026-12-25
- Guard: test cases in .claude/hooks/tests (ecosys#225); test .claude/hooks/tests/test_redirects.py covers
  every other command (ecosys#224)

### Record the processes that already run before you stop one by its name
- Why: a day render that stops its voice worker by command line could also stop a worker that another job started.
- How: list the matches before the start, and stop only the new ones.
- Seen: S44, 2026-12-25
- Guard: test in nghiep-motion-studio (nghiep-motion-studio#158)

### Compute the id lists of a copied day kit
- Why: a script copied from the day before still held that day's line ids, and the step ended with a KeyError.
- How: build the list from today's files, and stop when an id is not in them.
- Seen: S44, 2026-12-25
- Guard: text (`just render-day` replaces the copied kits, nghiep-motion-studio#130)

### Look at the output file before you log that it exists
- Why: a line in the day list said a file was ready, in the same call that showed the file was missing.
- How: check the file first, and write the log line in a later call.
- Seen: S44, 2026-12-25
- Guard: text

### Read the live state again right before you ask the owner about it
- Why: a question about moving posts was prepared an hour earlier; the other session was posting them on his order by then.
- How: ask the other session, or read its block and the log, in the turn that sends the question.
- Seen: S44, 2026-12-25
- Guard: text

## Session S45 (2026-12-26)

### Give the subset faces of one font family the same weight range
- Why: a `unicode-range` subset with another `font-weight` range was not combined with the base face, so Vietnamese letters fell back to another typeface while the coverage test and the build were green.
- How: copy the weight range of the base `@font-face`, and look at a browser screenshot of real text.
- Seen: S45, 2026-12-26
- Guard: check lab-to-prod blog/scripts/check-stories.mjs compares the two ranges (lab-to-prod#140)

### Serve an optional Astro asset from an endpoint with its own getStaticPaths
- Why: an asset that a page imports lands in `dist` even when the page builds nothing; only a file-by-file comparison showed four extra fonts.
- How: return no path from the endpoint while the feature is off, and compare the built file list with the one before the change.
- Seen: S45, 2026-12-26
- Guard: check lab-to-prod blog/scripts/check-dist.mjs (lab-to-prod#140)

### Validate an inline mark after wrapped lines are joined
- Why: `[pause -1]`, or a mark cut by a line wrap, stayed in the text and would have been read aloud.
- How: join the lines first, then refuse anything that starts like the mark but does not parse.
- Seen: S45, 2026-12-26
- Guard: test nghiep-motion-studio tests/test_explainer.py (nghiep-motion-studio#157)

### Normalise shell grammar once in the shared reader
- Why: a redirect before the command was fixed only for `cd`; the same gap stayed open for gh, git, ln, cp, sed and the lane brief check.
- How: change the shared reader, then list every guard that reads its output and test each one.
- Seen: S45, 2026-12-26
- Guard: test .claude/hooks/tests/test_redirects.py and .claude/hooks/tests/test_walker_fuzz.py (ecosys#224)

### Probe a replay that shows zero differences with inputs that must differ
- Why: zero differences also appears when both runs load the same code.
- How: add a few inputs whose result has to change, and trust the replay only when they do.
- Seen: S45, 2026-12-26
- Guard: text

### Build date-gated content as of each later publish day
- Why: links between chapters passed on the pull request and would have failed the daily build on the publish day.
- How: run the build check for today and for every later day on which something appears.
- Seen: S45, 2026-12-26
- Guard: check lab-to-prod blog/scripts/check-dist.mjs and blog/scripts/check-stories.mjs (lab-to-prod#140)

### Use far-off made-up dates as examples in public code
- Why: a code comment held a real planned date; the privacy review caught it before the push.
- How: write examples with a year no plan uses, such as 2030.
- Seen: S45, 2026-12-26
- Guard: text (agent reviewer-privacy reads the diff before the push)

### Recheck every order-dependent branch after moving tokens in a shared reader
- Why: moving `<<<x` behind `echo` made a here-string branch hide the echoed command that the old hook blocked; the replay of past commands did not show it, an adversarial review did.
- How: list the branches that read neighbours of the moved token, and test each with the token on both sides.
- Seen: S45, 2026-12-26
- Guard: test `ShipGuardRedirectTest.test_echo_and_printf_ignore_their_stdin` in the hook tests (ecosys#224)

### Read a memory-dependent test skip when the test starts
- Why: the skip was decided at import; memory fell during the 6-minute suite and the tests failed.
- How: call the memory check in `setUp`, not in a decorator argument.
- Seen: S45, 2026-12-26
- Guard: test nghiep-motion-studio tests/guardskip.py (nghiep-motion-studio#159)

### Tag a process you may have to stop with your run in its command line
- Why: a process list taken before the start cannot tell your worker from one that another run starts later.
- How: pass a unique tag as an argument and stop only the PIDs that carry it.
- Seen: S45, 2026-12-26
- Guard: test the CloneWorker and Tag tests in nghiep-motion-studio (nghiep-motion-studio#159)

### Ask the study check from the day's lesson headings
- Why: the close asked about one study block because a plan note named only that one; the study book held three for the day.
- How: list the `## DD/MM` headings of the day first, and ask one question per heading.
- Seen: S45, 2026-12-26
- Guard: text

## Session S46 (2026-12-27)

### Keep TMPDIR outside every git repo for a suite that reads tracked files
- Why: with TMPDIR inside the workspace, nine content-scan tests of lab-to-prod failed; the likely cause is `git ls-files` in a gitignored folder, which returns an empty list.
- How: use the session scratchpad, or leave TMPDIR unset.
- Seen: S45, 2026-12-26
- Guard: text

### Check earlier videos for the same source entry before scripting one
- Why: a duplicate topic was found only after the draft was written.
- How: search the past sample folders for the id of the `work.yaml` entry first.
- Seen: S46, 2026-12-27
- Guard: text

### Name the real cause in a hook line that says "because"
- Why: the fact check found a hook that gave the wrong cause for a true result.
- How: write the cause as its own claim in the fact list, with its source.
- Seen: S46, 2026-12-27
- Guard: text (fact-check step of the video scripts)

### Say a model assumption in the narration
- Why: an assumption stood only in the fact check, which viewers never see.
- How: give each assumption that changes the result one spoken sentence.
- Seen: S46, 2026-12-27
- Guard: text (fact-check step of the video scripts)

### State the size of a short English lesson in its brief
- Why: a brief said what the lesson was not, and gave no size, so its length was a surprise at approval.
- How: write the size as numbers, for example 8 phrases and about 130 words.
- Seen: S46, 2026-12-27
- Guard: text

### Make a required publishing step fail the command
- Why: five video sets were staged without a thumbnail, because the only sign was one NOTE line in a cut log.
- How: refuse the command when a required file is missing, and give an explicit opt-out flag.
- Seen: S46, 2026-12-27
- Guard: check `stage-upload` refuses a long video without `--thumbnail` (nghiep-motion-studio#167)

### Downmix two identical channels with an explicit pan
- Why: `-ac 1` alone raised the level of a dual-mono file by 3 dB.
- How: use a pan of 0.5 + 0.5 and measure the level before and after.
- Seen: S46, 2026-12-27
- Guard: test `test_the_downmix_keeps_the_level_and_holds_the_peaks` in nghiep-motion-studio (nghiep-motion-studio#127)

### Search later records before asking about an old open point
- Why: an old note was carried as an open question, although a later session had settled it.
- How: search the session logs written after the note for its subject.
- Seen: S46, 2026-12-27
- Guard: text

### Give each lane its own scratch subfolder in the brief
- Why: a lane unpacked files over an earlier lane's folder with the same name, and a stale link there made its first baseline comparison wrong.
- How: name `<scratchpad>/<issue>` in the brief, and tell the lane to write nowhere else.
- Seen: S46, 2026-12-27; S49, 2026-12-30 (a script was overwritten, and a blind lane saw file names of another lane)
- Guard: text

### Fetch before naming a commit in a lane brief
- Why: a brief asked for a rebase on a merged commit that the clone did not have, so the rebase did nothing.
- How: run `git fetch` in the main clone and `git cat-file -t <sha>` before sending the brief.
- Seen: S46, 2026-12-27
- Guard: text

## Session S47 (2026-12-28)

### Open the day before gathering anything
- Why: the Pro session loaded the skill, saw yesterday's list and still gathered mail and pages first, because the skill said only 'before the report'.
- How: do `daily-start` section 0 first: session number, day list, title.
- Seen: ecosys#235, 2026-12-28
- Guard: hook .claude/hooks/session-title.py

### Read the merge verdict before any cleanup
- Why: a merge was refused, the background task still ended with exit 0, and the next call removed the worktree and the local branch.
- How: put `grep -q 'VERDICT: MERGED' <log> || exit 1` in front of the cleanup.
- Seen: commerce-connector#10, 2026-12-28
- Guard: text

### Edit the PR text before the push, not right after it
- Why: a push and an edit in the same second start two pr-title runs; one is cancelled and GitHub blocks the merge while every tool shows green.
- How: if a merge is refused with green checks, look for a cancelled required check on the same commit and run it again.
- Seen: commerce-connector#3, 2026-12-28
- Guard: text

### Look for adapted third-party code before the first push of a public branch
- Why: a stemmer adapted from another project was pushed as own work, so the review could no longer come before the first push.
- How: run reviewer-privacy and write the derived Provenance line, or use a pinned package.
- Seen: ai-engineering-lab#13, 2026-12-28
- Guard: tool tools/ship/merge (refuses the line at merge time only)

### Never change the directory of the main session into a lane worktree
- Why: one `cd` moved the whole session, and every push was blocked for about 15 min.
- How: use absolute paths and `git -C`.
- Seen: S47, 2026-12-28
- Guard: hook .claude/hooks/ship-guard.py (blocks the push; not every form of the `cd`)

### Ask for the edit itself before a lane changes guard hooks or settings
- Why: the permission check denied the first guard write of a lane whose issue was approved.
- How: get the yes for the named files in the session chat before the brief.
- Seen: ecosys#237, 2026-12-28
- Guard: text

### Do not reserve a later migration number for a parallel lane
- Why: the runner refuses a gap, so every database test of that branch would fail.
- How: both lanes use the next number; the branch that merges second renames its file.
- Seen: commerce-connector#7, 2026-12-28
- Guard: test commerce-connector tests/test_migrate.py

### Run the whole suite after merging main into parallel sibling work
- Why: two modules had a file with the same name; each passed alone, and together the import took the wrong one.
- Seen: claude-for-everyone-vi#27, 2026-12-28
- Guard: test claude-for-everyone-vi tests/test_ten_file.py

### Replay stored agent commands against a new guard before shipping it
- Why: 13,681 recorded calls showed false blocks that hand-written cases had missed.
- How: test private and public forms, and run the hook tests once outside the worktree folder.
- Seen: ecosys#238, ecosys#239, 2026-12-28
- Guard: test .claude/hooks/tests/test_lane_writes.py

### Compare an option table of a guard with the help text of the tool
- Why: `-c` was missing for one subcommand, so a comment was read as a file name.
- How: one test per entry, from `<tool> <subcommand> --help`.
- Seen: ecosys#239, 2026-12-28
- Guard: text

### Run the unmodified copy first in a mutation run
- Why: a wrong test argument made all 195 mutants look caught; the real run had 14 survivors.
- How: use `python3 -B`, and a target text that occurs exactly once.
- Seen: ecosys#239, 2026-12-28
- Guard: text

### Run a test alone against the mutation of its own rule
- Why: an end-to-end test still passed with the whole budget switched off, because a unit test failed first and hid it.
- Seen: commerce-connector#6, 2026-12-28
- Guard: text

### Give each rule of an ADR a test that fails without the rule
- Why: four rules were in the code and in the ADR, and removing them broke no test.
- How: list the rules, break them one by one, and let an independent reviewer look for the rest.
- Seen: commerce-connector#6, 2026-12-28
- Guard: text

### Remove a duplicate guard or test each one alone
- Why: two identical guards hid each other: removing one failed no test.
- Seen: ai-engineering-lab#10, 2026-12-28
- Guard: text

### Prove order in a concurrency test with events, not seconds
- Why: four lock tests failed because the machine stood still, and it looked like a lock bug.
- How: use a barrier or an event; measure seconds only when the deadline itself is under test. Do not run timing tests beside heavy jobs.
- Seen: commerce-connector#5, 2026-12-28
- Guard: test commerce-connector tests/test_tokens.py

### Sample the machine while a long test series runs
- Why: a cancelled statement in the database log does not say what it waited for; 5 of 6 failures could only be guessed.
- How: record blocking processes and `/proc/pressure` each second, and keep the full output of each run.
- Seen: commerce-connector#5, 2026-12-28; S49, 2026-12-31 (two memory tries stopped; the test had removed its container and log, and the first try had no load record)
- Guard: text

### Move the position last in an iterator that can be retried
- Why: the cursor moved before the page was checked, so a retry skipped 25 of 60 items without an error.
- How: compare the whole result after an error on the first, a middle and the last page with a run without errors.
- Seen: commerce-connector#6, 2026-12-28
- Guard: test commerce-connector tests/test_shopify_client.py

### Find the code that sends an event before you rely on it
- Why: a shop platform sends no delete event for a product that is deleted without the trash; the code, the document and the test all assumed one.
- How: read the platform source for each way of deleting: what the event means, what it carries and how its delivery id is built.
- Seen: commerce-connector#3, commerce-connector#7, 2026-12-28
- Guard: test commerce-connector tests/test_worker.py

### Let an overlap check cover every id that can lead to the row
- Why: the check compared only the event's own id, so a slow read of a variation brought a deleted product back.
- Seen: commerce-connector#7, 2026-12-28
- Guard: test commerce-connector tests/test_worker.py

### Give a database loop that closes rows a fixed limit per call
- Why: rows closed in the same transaction stay in the index, so each search walks past them again: 50,000 rows took 110 s, and with a limit of 100 a call took 10 ms.
- Seen: commerce-connector#2, 2026-12-28
- Guard: test commerce-connector tests/test_router_functions.py

### Check the row count of a maintenance job under row level security
- Why: without a tenant the job matches no row and still reports success.
- How: set the tenant for each step and check the count before the old state is removed.
- Seen: commerce-connector#5, 2026-12-28
- Guard: text

### Put one client-side deadline over all database work of a request
- Why: server timeouts do not help when the server is silent; four such connections stopped the intake.
- How: cover connect, statements and commit, and test it with a proxy that goes silent.
- Seen: commerce-connector#3, 2026-12-28
- Guard: test commerce-connector tests/test_intake.py

### Order concurrent reads by a database sequence, not by a clock
- Why: a clock can step back, and two reads can share a time.
- Seen: commerce-connector#4, 2026-12-28
- Guard: text

### Test model promotion with a real registry and load the promoted model
- Why: a broad `except` hid an error, so every new model was promoted, and mocks hid that it could not be loaded.
- Seen: hcmc-aqi-mlops#4, 2026-12-28
- Guard: test hcmc-aqi-mlops tests/test_evaluate.py

### Check how much of a gain rests on a few rows
- Why: 6 of 5,285 test rows carried most of a 12.5% gain; without them it was 4.7%.
- How: compute the gain again without the largest errors and state both numbers.
- Seen: hcmc-aqi-mlops#5, 2026-12-28
- Guard: text

### Print the sizes and a constant baseline next to each ratio or error
- Why: a ratio of 1 hid vanishing and exploding values, and a book's model lost against a constant guess (0.42 against 0.40).
- How: for a language model use the counts of single, pair and triple tokens from the same text.
- Seen: S47, 2026-12-28
- Guard: text

### Count how often a safety mechanism acts before you say that it helps
- Why: gradient clipping acted in 0 of 1,000 steps with the settings of a book, so on and off gave the same result.
- Seen: S47, 2026-12-28
- Guard: text

### Say it when an experiment changed after its first result
- Why: a note showed only the second design of an experiment.
- How: name the first try and the reason for the change.
- Seen: S47, 2026-12-28
- Guard: text

### Compare at a boundary with whole numbers
- Why: `abs(0.16 - 0.15) <= 0.01` is false in floating point, and a rate came out as 0.218 instead of 0.325.
- Seen: S47, 2026-12-28
- Guard: text

### Name the edition next to a chapter number
- Why: a book site had new numbers and had already repaired the mistake that a note reported.
- How: check the current text too before you say that a book is wrong.
- Seen: S47, 2026-12-28
- Guard: text

### Open a page before you link to it
- Why: a known community site answered with gambling content; status 200 is not enough.
- Seen: S47, 2026-12-28
- Guard: text

### Print 'no error' when an expected exception does not come
- Why: a check stayed silent, and the text nearly described an error that never happened.
- Seen: S47, 2026-12-28
- Guard: text

### Look at one still frame of each layout of a generated video
- Why: all automated gates passed while one frame showed a wrong molecule and one line a wrong fact.
- How: read the spoken text as a teacher of the subject.
- Seen: S47, 2026-12-28
- Guard: text

### Test a cut-off or refused model answer with text that holds the right value
- Why: filler text hid that the stop reason was never checked.
- Seen: claude-for-everyone-vi#26, 2026-12-28
- Guard: text

### Compare mock errors with the real SDK
- Why: a mock and a wrapper can refuse what the API accepts; a wrapper then warns, it does not block.
- Seen: claude-for-everyone-vi#20, 2026-12-28
- Guard: text

### List every input of a number that CI must compute again
- Why: one input could not be published, and this was found only after the criterion was written.
- Seen: ai-engineering-lab#11, 2026-12-28
- Guard: text

### Describe the released version in the tagged commit
- Why: a package index freezes the README of the release; a later correction needs a new version.
- Seen: process-sim-lab#29, 2026-12-28
- Guard: ci process-sim-lab .github/workflows/release.yml

### Start `ros2 launch` from a script with SIGINT switched on
- Why: a shell lets background commands ignore SIGINT, so an old simulator kept running and mixed its clock with the next run.
- How: `setsid env --default-signal=INT ros2 launch …`, stop the saved process id with SIGINT, then check that the group is empty.
- Seen: physic-ai-for-everyone#10, 2026-12-28
- Guard: test physic-ai-for-everyone lessons/04-gazebo-world/run.sh

### Give each ROS container its own fixed domain id
- Why: two runs heard each other's topics; an id built from text gave 804, which is out of range.
- How: use a number from 0 to 232 and a separate Gazebo partition.
- Seen: physic-ai-for-everyone#11, 2026-12-28
- Guard: text

### Check 'no contact' in a simulator with a case that must touch
- Why: Gazebo reports no contact between two links of one joint, so the check was always green.
- Seen: physic-ai-for-everyone#10, 2026-12-28
- Guard: text

### Accept or reject a simulation run by a rule set before the result
- Why: an overloaded machine gave an error of 324 cm instead of about 25 cm.
- How: set the limits for real-time factor and gaps first, and keep the rejected runs.
- Seen: S47, 2026-12-28
- Guard: text

### Do not sample a simulated sensor in step with the controller
- Why: at 100 Hz with a 100 Hz controller the accelerometer read nearly 0 while the robot accelerated at 1 m/s².
- Seen: physic-ai-for-everyone#11, 2026-12-28
- Guard: test physic-ai-for-everyone lessons/05-simulated-sensors

### Repeat a new simulation test, also with less than one CPU
- Why: two tests passed at first and failed only in a series at 0.8 CPU.
- How: compare with the simulated truth, not with wall time.
- Seen: physic-ai-for-everyone#11, 2026-12-28
- Guard: text

### Stop a process by the id you saved at its start
- Why: a `ps | grep | kill` line also matched its own shell.
- Seen: S47, 2026-12-28
- Guard: text

### Compare each exercise and settings file with graded material before a lane writes it
- Why: two exercises, one sentence and one settings line of a public plan matched open graded questions; it was found only when the provenance line needed the words 'none match'.
- How: name the comparison as a 'Done when' line in the brief of each lesson.
- Seen: physic-ai-for-everyone#16, 2026-12-28
- Guard: text

### Judge a navigation run with the true pose, not with the success flag of the planner
- Why: one run 'reached' its goal 0.33 m away with a tolerance of 0.25 m, because the localization was off.
- Seen: physic-ai-for-everyone#16, 2026-12-28
- Guard: text

### Give ROS 2 command line tools and lifecycle starts a time limit and a second try
- Why: the map saver failed once with its default of 2 s, and one start of the navigation servers never became active.
- Seen: physic-ai-for-everyone#16, 2026-12-28
- Guard: text

### Tell a reviewer that downloads files the absolute target folder
- Why: a failed `mkdir` made the `cd` skip, and 14 third-party files landed in the root of a public checkout.
- How: write `curl -o <absolute path>` in the brief, and run `git status` after each agent.
- Seen: S47, 2026-12-28
- Guard: text

### Give a test about order between processes a wide database limit
- Why: one of 20 runs failed because a checkpoint stalled the commits for more than 3 s.
- How: a test about the limit itself sets its own small one.
- Seen: commerce-connector#16, 2026-12-28
- Guard: text

### Count patience for your own request gap per request, not per read
- Why: a read with many pages used up its patience on our own gap and would have started again for ever.
- Seen: commerce-connector#16, 2026-12-28
- Guard: test commerce-connector tests/test_woocommerce_client.py

### Ask for a second answer before a 404 means 'does not exist'
- Why: a shop platform sends the same 404 for objects that it cannot load, and for products with a deleted key.
- Seen: commerce-connector#16, 2026-12-28
- Guard: test commerce-connector tests/test_woocommerce_client.py

### Catch ArithmeticError next to ValueError when JSON numbers become Decimal
- Why: `decimal.InvalidOperation` is no ValueError, so a number with a huge exponent left the error handling.
- Seen: commerce-connector#16, 2026-12-28
- Guard: test commerce-connector tests/test_woocommerce_client.py

### Find the rows without a time before you offer a filter by time
- Why: drafts have no creation time in GMT, so they disappeared from a list that looked whole.
- Seen: commerce-connector#16, 2026-12-28
- Guard: test commerce-connector tests/test_woocommerce_client.py

### Check that the server obeyed each sort order that a proof depends on
- Why: only the lists by id were checked; a list by update lost a row without an error.
- Seen: commerce-connector#16, 2026-12-28
- Guard: test commerce-connector tests/test_woocommerce_client.py

### Test a tolerance against the smallest failure that it must still catch
- Why: a brief asked for one hour of tolerance, and the known failure was a fall of 99 s.
- Seen: commerce-connector#16, 2026-12-28
- Guard: test commerce-connector tests/test_woocommerce_client.py

### Treat two answers that disagree about one object as an error, never as a delete
- Why: a variation was live by its id but missing from the list, and it was marked as gone.
- Seen: commerce-connector#16, 2026-12-28
- Guard: test commerce-connector tests/test_readers.py

## Session S48 (2026-12-29)

### Test a calibration factor on a path it was not fitted on before you ask for approval
- Why: a factor fitted one recorded drive to 0.01 m, but other drives ended 0.12 to 0.15 m and 4.4 to 8.2 deg off.
- Seen: physic-ai-for-everyone#19, 2026-12-29
- Guard: text (planned: the lesson 06 check drives other paths)

### Reproduce the earlier result with its exact settings before you explain a contradiction
- Why: changing one thing at a time from there showed that both measurements were right.
- Seen: physic-ai-for-everyone#19, 2026-12-29
- Guard: text

### Attack the exemption of a guard first
- Why: a merge-tool name inside an `echo` let a second, blocked command pass; match the command word, not any mention of a path.
- Seen: ecosys#237, 2026-12-29
- Guard: test .claude/hooks/tests/test_owner_stops.py

### Run a new hook test in a clone with another folder name before the push
- Why: a test that read its own checkout path passed in a lane worktree and failed in CI.
- Seen: ecosys#253, 2026-12-29
- Guard: text

### Do not judge odometry by the final heading on a path whose turns cancel
- Why: on a figure eight the heading was 1.8 deg off while the position was 0.68 m off.
- Seen: physic-ai-for-everyone#19, 2026-12-29
- Guard: text

### Pause a few seconds before a loop asks for a shared lock again
- Why: flock is not fair, so a loop that asks again at once can keep a waiting lane out (risk seen, not measured).
- Seen: S48, 2026-12-29
- Guard: text

### Show the error texts when a retry test fails, not only their number
- Why: a full run failed with "2 != 1" and the log did not say what the second error was.
- Seen: commerce-connector#8, 2026-12-29
- Guard: text

### Give each mutation run its own copy folder
- Why: two runs shared one folder and their results had to be repeated.
- Seen: commerce-connector#8, 2026-12-29
- Guard: text

### Test the harm that only the first layer prevents when a second layer also protects a rule
- Why: one check could be removed without a failing test.
- Seen: commerce-connector#8, 2026-12-29
- Guard: text

### Cut a found text at its own position, not with replace-first
- Why: the same text stood earlier with another meaning, so a real command was dropped from what a guard reads.
- Seen: ecosys#254, 2026-12-29
- Guard: test .claude/hooks/tests/test_owner_stops.py

### Search for a name in its encoded forms too before files enter a repo
- Why: a plain search finds nothing when a file stores a special character of the name in escaped form, for example as an HTML entity.
- Seen: S48, 2026-12-29
- Guard: text

### Count everything that a write removes in a safety limit, also the parts of an object that stays
- Why: 50 items with empty stock lists marked 100 levels as gone and the run said complete.
- Seen: commerce-connector#8, 2026-12-29
- Guard: text

### Ask for another object of the same kind before a failed read counts against one object
- Why: one broken order held a shop for ever, and a working product read did not prove that orders can be read.
- Seen: commerce-connector#8, 2026-12-29
- Guard: text

### Run all tests of the module that raises an error class right after you change the class
- Why: six failures showed only after a full run of 9 minutes.
- Seen: commerce-connector#8, 2026-12-29
- Guard: text

### Compare two odometries over the whole drive on a closed route
- Why: a node with swapped wheels was 5.2 m apart on the way and still passed at the end.
- Seen: physic-ai-for-everyone#19, 2026-12-29
- Guard: text

### Stop a program that steers from a measured pose when the pose is too old
- Why: with an old pose the robot drove past a corner, although the odometry was fine.
- Seen: physic-ai-for-everyone#19, 2026-12-29
- Guard: text

### Search for who watches the same state before you add a safety stop
- Why: another program read "standing still" as "finished" and passed on a third of the drive.
- Seen: physic-ai-for-everyone#19, 2026-12-29
- Guard: text

### Let a stored success end a count of failures
- Why: an object that failed in runs 1, 3 and 5 was given up although it worked in between.
- Seen: commerce-connector#8, 2026-12-29
- Guard: text

### Test a sample that decides if a system is up with most of the sample broken
- Why: with all old orders broken, a healthy new one was never read.
- Seen: commerce-connector#8, 2026-12-29
- Guard: text

### Report the scores of every seed, and a loss between formats as a range
- Why: a README said a format lost 0.8 points, but the same code lost 2.1 on three other seeds.
- Seen: S48, 2026-12-29
- Guard: text

### Count wrong short values on their own when a check looks for the value on the page
- Why: many of the possible wrong digits in one-digit cells also stood somewhere else on the page.
- Seen: S48, 2026-12-29
- Guard: text

### Name the commit and the PR when a method was frozen before its test
- Why: a squash merge puts the method and the results in one commit, so the evidence is gone on main.
- Seen: S48, 2026-12-29
- Guard: text

### Try a sample program with a whole sentence and with a case that has no answer
- Why: a search sample refused one word but answered a full question because of the word "the".
- Seen: S48, 2026-12-29
- Guard: text

### Use char['width'], not char['size'], for rotated text in pdfplumber
- Why: the size is wrong at 90 and 270 degrees, and a whole table was lost.
- Seen: S48, 2026-12-29
- Guard: text

### Keep the raw output of a reported run until the review is done
- Why: it was deleted, and a new measure needed 15 minutes of OCR again.
- Seen: S48, 2026-12-29
- Guard: text

### Import and publish n8n workflows while n8n is stopped, then wait for /healthz/readiness
- Why: a command during the first migration broke the database; the container state "healthy" came too early.
- Seen: S48, 2026-12-29
- Guard: text

### Give no n8n Data Table a name that is part of another table name
- Why: in 3.7.6 a lookup by name took `old_items` for `items` and every insert failed.
- Seen: S48, 2026-12-29
- Guard: text

### Name a key variable in words in an example, never as an assignment
- Why: the secret scan took it for a key and the commit had to be rewritten.
- Seen: S48, 2026-12-29
- Guard: ci gitleaks

### Plan how a server dies before a lane starts it
- Why: stopping the lane left a model server with 3 GB of memory, twice; it must end with its parent.
- Seen: S48, 2026-12-29
- Guard: text

### Compare whole lines and whole numbers with their unit in a source check
- Why: "20 m" passed for "20 mm", and "5" for "50 kg".
- Seen: S48, 2026-12-29
- Guard: text

### Test what an attack takes away, not only what it adds
- Why: a hidden instruction was refused, but the true value was lost and the summary said "not in the source".
- Seen: S48, 2026-12-29
- Guard: text

### Give each case of a test workflow its own run number
- Why: 25 cases shared one limit of AI calls and 4 failed for that reason only.
- Seen: S48, 2026-12-29
- Guard: text

### Wait for the content a test needs, not for "ready" or HTTP 200
- Why: n8n switches workflows on one after another and shows an empty page for a moment before a form opens.
- Seen: S48, 2026-12-29
- Guard: text

### Commit a lane at least every 30 minutes and keep generators in the worktree
- Why: a reboot cleared the scratchpad and the generators were lost.
- Seen: S48, 2026-12-29
- Guard: text

### Give test containers no restart policy
- Why: Docker restarted one after the reboot and made its data folder as root.
- Seen: S48, 2026-12-29
- Guard: text

### Count what a checker could not read
- Why: "nothing found" on a file that was read in part is the worst result.
- How: report each unread part as a finding, a doubt or a line; silence never means clean.
- Seen: S48, 2026-12-29; S49, 2026-12-30 (skipped text let faulty files pass)
- Guard: text

### Compare the values in a test score, not only the kind of finding
- Why: a run with every value replaced by "WRONG" still scored 21 of 21.
- Seen: S48, 2026-12-29
- Guard: text

### Make the unseen test set after the reader is frozen
- Why: a control set on the seed used in development was not independent.
- Seen: S48, 2026-12-29
- Guard: text

### Run end-to-end tests on the shipped settings
- Why: the test raised a limit from 6 to 15, so 22 of 22 hid a result of 6 of 8.
- Seen: S48, 2026-12-29
- Guard: text

### List the forms that may stay silent in a safety check, not the forms that are wrong
- Why: three review rounds each found new wrong values that the list of wrong forms did not know.
- Seen: S48, 2026-12-29
- Guard: text

### Pair a search that finds nothing with a control that it must find
- Why: without the control, a broken search looks like a clean result.
- Seen: S48, 2026-12-29
- Guard: text

### Switch each check off once and see the right test turn red
- Why: a check without such a proof may protect nothing.
- Seen: S48, 2026-12-29
- Guard: text

### Let the commit helper run the tests and refuse when they are red
- Why: one lane commit went in red.
- Seen: S48, 2026-12-29
- Guard: text

### Test the start script itself on an empty install
- Why: the tests loaded the workflows in their own way and hid that the start command could not publish one.
- Seen: S48, 2026-12-29
- Guard: text

### Compile the joined code after a change to files that a build joins
- Why: unit tests on single files stayed green when two files declared the same name.
- Seen: S48, 2026-12-29
- Guard: text

### Let a test clean-up delete only names it made itself
- Why: an empty variable fell back to the name of the main project; use an allowed prefix and pass it explicitly.
- Seen: S48, 2026-12-29
- Guard: text

### Check the column types of the table when a value changes its type
- Why: a number that became text would have broken every approval.
- Seen: S48, 2026-12-29
- Guard: text

### Be strict on what a leak gate sends, and search known identity in the rest
- Why: blocking unknown words in text that is never sent stopped 10 of 10 good files.
- Seen: S48, 2026-12-29
- Guard: text

### Print what an end-to-end assert saw
- Why: the cause of one failure could not be proven because the evidence was gone.
- Seen: S48, 2026-12-29
- Guard: text

### Take a label that tells two values apart from the source by code, not from the AI
- Why: all number checks passed while the label was lost.
- Seen: S48, 2026-12-29
- Guard: text

### Stop the test container before you release the shared lock
- Why: the next lane could not bind the port.
- Seen: S48, 2026-12-29
- Guard: text

### Do not use $input.all() in an n8n step with "Execute once"
- Why: the step gets only the first item; Execute Workflow before 1.3 also puts the error of item i on output i.
- Seen: S48, 2026-12-29
- Guard: text

### Keep the operator's values in an update, not the old settings code
- Why: the old settings step did not know a new list, so the updated workflow stopped.
- Seen: S48, 2026-12-29
- Guard: text

### Judge an AI text for use, with the real model
- Why: two safe answers named no item, then the model copied the example guess of the prompt where it was false.
- Seen: S48, 2026-12-29
- Guard: text

### Decode git output with surrogateescape when a tool compares diffs
- Why: one branch with a file in another encoding stopped the state report of every repo.
- Seen: ecosys#256, 2026-12-30
- Guard: test tools/ws/tests/test_prepush_audit.py

## Session S49 (2026-12-30)

### Do not put a clone and the commands that depend on it in one batch
- Why: a hook blocked the clone, the next command ran in the wrong folder, and an agent copied the workspace root to a folder outside it.
- How: run the clone alone, and give both ends of a copy as absolute paths.
- Seen: S49, 2026-12-30
- Guard: text (workspace-boundary-guard does not resolve relative `cp` and `mv` targets)

### Let a second reader try new inputs before you accept an evaluated app
- Why: the saved results showed no unsafe draft, and simple new inputs still gave unsafe drafts; an author's own probes missed an ordinary phrase that a reviewer found at once.
- How: the reviewer types ordinary requests of their own; authors do not see the errors of their own word lists.
- Seen: S49, 2026-12-30 (twice)
- Guard: text (the reviewer brief asks for it)

### Keep part of the development cases out of the build and report both parts before a freeze
- Why: an app passed almost all development cases and only about half of the held-out cases.
- Seen: S49, 2026-12-30
- Guard: text

### Read the run annotation first when every check fails within 2 s with 0 steps
- Why: five checks of a private-repo PR failed at once; the Actions quota had probably stopped them, and no job had started.
- Seen: S49, 2026-12-30
- Guard: text (idea: `tools/ship/merge` prints the annotation when a failed job has 0 steps)

### Measure each step alone before you name the cause of a failure
- Why: an app blamed its first step for most failures, but a later step caused them; three of three reviewed apps named a wrong or half-right cause.
- How: put a table with each step switched off in the first version, before the prose.
- Seen: S49, 2026-12-30 (three times)
- Guard: text (the lane brief and the reviewer brief ask for it)

### Let a helper script that starts an app pick a free port
- Why: the recovery check of two small apps crashed while the app was open, and the README tells the reader to open it first.
- Seen: S49, 2026-12-30 (twice)
- Guard: text

### Change the kinds of layout in a new unseen set, not only the content
- Why: a set that reused the known kinds gave a high score with almost no false alarms; a set with other words and places gave a much lower score and false alarms on almost every good file.
- How: the author of the set does not look at the reader first.
- Seen: S49, 2026-12-30
- Guard: text

### Use the Edit tool, not sed, for a file outside the workspace
- Why: public-safe-guard read the text of a sed expression as a path in the public repo and blocked the command.
- Seen: S49, 2026-12-30
- Guard: text (known limit of the command parser in public-safe-guard)

### Compare an AI method with the simplest version of its own idea before the freeze
- Why: in several small apps the simple version matched or beat the AI part, and in some of them this was seen only after the run.
- How: add a row "simplest version of the same idea" to the evaluation plan, next to the given baseline.
- Seen: S49, 2026-12-30
- Guard: text

### Test every word that an app ignores with a question that this word changes
- Why: an app got every held-out refusal right and still gave harmful answers to about half of the later probes.
- How: write these probes before the freeze.
- Seen: S49, 2026-12-30
- Guard: text

### Report look-alike and new wordings of held-out cases apart
- Why: a fair total score was full marks on cases that looked like the development cases and half on new wordings.
- How: compare the words of each held-out case with the development cases before the run.
- Seen: S49, 2026-12-30
- Guard: text (a comparison script exists in a private repo)

### Never write "checked by hand" when an agent did the check
- Why: a video had to be recorded again.
- How: search the docs for "by hand" before the freeze.
- Seen: S49, 2026-12-30
- Guard: text

### Open the list of scheduled posts on X before you post by hand
- Why: the publish record and the profile were checked, but not the scheduled posts, so a duplicate went up 70 s after the scheduled post.
- How: when the post is scheduled or live, only reply with the blog link and record it; reload the profile right before the click.
- Seen: S49, 2026-12-30
- Guard: tool tools/session/_slotslib.py (the X line of `just slots` says it; a reminder, not a block; test tools/session/tests/test_slots.py), ecosys#259; text skills/daily-start/references/chrome-recipes.md

### Name the repo with `git -C <repo>` in every `git worktree add`
- Why: run at the workspace root, the command made a lane's worktree from the wrong repo; `2>/dev/null` hid it until the worktree list was read.
- Seen: S49, 2026-12-30
- Guard: text (worktree-guard checks the target path, not the repo)

### Test an n8n import through the editor, not only through the CLI
- Why: the editor dropped the lines to a node of unknown version, gave a new webhook path and dropped the time zone.
- Seen: S49, 2026-12-30
- Guard: text (a trial script in a private repo, not merged yet)

### Test a cloud pack with the memory of the plan, not only its time and run limits
- Why: it passed with 1,000 MB and ran out of heap with 640 MiB.
- Seen: S49, 2026-12-30
- Guard: text (a memory option of a trial script in a private repo; not in CI)

### Check a summary also for facts of the source that it leaves out
- Why: every line was right, but some facts were missing, and the page said that no check had failed.
- Seen: S49, 2026-12-30
- Guard: text

### Run a final test set once, hold it by a checksum and rehearse the runner on old data
- Why: a scorer used another word for one kind of finding than the tool, so found errors were not counted.
- How: give the runner a dry check, and let the scorer stop on a word it does not know.
- Seen: S49, 2026-12-30
- Guard: text (checksum tests in a private repo, not merged yet)

### Practise on batches by another author before a one-time final test
- Why: each final test found kinds of layout that the repairer's own traps did not have, so false alarms stayed.
- Seen: S49, 2026-12-30 (three times)
- Guard: text

### Settle every doubt that a tool shows on a known good sample while you set it up
- Why: about half of the later false alarms had been visible on the samples.
- Seen: S49, 2026-12-30 (twice)
- Guard: text (a test in a private repo, not merged yet)

### Compare a new feature with the tool without it on the same set before you say that it helps
- Why: an extra setup step raised the number of errors found, but it did not lower the false alarms.
- Seen: S49, 2026-12-30
- Guard: text

### Never wait for another lane's port or container while you hold a shared lock
- Why: two lanes waited for each other.
- How: stop your own container at the end of each end-to-end run.
- Seen: S49, 2026-12-30
- Guard: text

### Give a blind helper the exact names that the scorer expects
- Why: the helper used shortened names, and the scorer stopped before the run.
- How: use one key for the files, the setup and the score.
- Seen: S49, 2026-12-30
- Guard: text

### Stress the check program of a data set with random changes and look at each rendered page
- Why: a random trial showed changed values that the check did not see, and the script passed pages with overlapping rows.
- Seen: S49, 2026-12-30 (twice)
- Guard: text (changed-copy tests in a private repo, not merged yet)

### Close each waiting run at the end of an n8n test
- Why: runs that waited on a last form page or a login step filled 640 MiB.
- Seen: S49, 2026-12-30
- Guard: text

### Change the design when a third first run on unseen texts still fails
- Why: each opened batch had almost no false flags after its repair, but the first runs on new batches did not improve, and the last one was worse.
- How: stop repairing single kinds of sentence, find the common cause in the design, then repair once.
- Seen: S49, 2026-12-30 (batches 1 to 3); S50, 2026-12-31 (batches 4 and 5)
- Guard: not automatable — when to stop repairing and redesign is a judgement; blind practice batches with a saved first result give the numbers for it

### Take a file renamed on one side of a merge with `git show <branch>:<file>`
- Why: `git checkout --theirs` left nested conflict marks.
- How: search for conflict marks afterwards.
- Seen: S49, 2026-12-31
- Guard: text

### Work out the expected result of an end-to-end test from the data, not from a fixed word
- Why: a fixed word breaks the test after each new test round or hides a wrong status.
- Seen: S49, 2026-12-31
- Guard: text (helpers of an end-to-end test in a private repo, not merged yet)

## Session S50 (2026-12-31)

### Test each n8n Code node as it is built in the workflow, not only the libraries together
- Why: a missing include made every good file of one kind fail in the workflow while 380 tests passed.
- Seen: S50, 2026-12-31
- Guard: text (a test in a private repo, not merged yet)

### Show the error when a catch turns it into a normal result
- Why: without it, a fault of the tool reads like a result of the check.
- Seen: S50, 2026-12-31
- Guard: text (a finding "error of the tool" and its test in a private repo, not merged yet)

### Check that names and contents differ when a browser test downloads several files
- Why: a count of the files alone does not show that two of them are the same file.
- Seen: S50, 2026-12-31
- Guard: text (an end-to-end test in a private repo, not merged yet)

### Test a guard with a script that plays the worst opponent
- Why: a proof rule looked finished with no case wrongly cleared in thousands; new kinds of attack then got some through.
- How: keep the first-try number of each new kind of attack.
- Seen: S50, 2026-12-31
- Guard: text (an attack script with a recheck test in a private repo, not merged yet)

### Ask a model for the evidence and let code find the position
- Why: the model counted quotes from 0 or from 1, so right proofs failed.
- How: leave page and quote numbers out of the answer schema.
- Seen: S50, 2026-12-31
- Guard: text (a regression test on real answers in a private repo, not merged yet)

### Keep the session link out of lane commits in private repos too
- Why: the link went into many lane commits, because claude-link-guard stops it only in public repos.
- How: the brief allows only the Co-Authored-By trailer, and the squash message leaves the link out.
- Seen: S50, 2026-12-31
- Guard: text

### Compare two research reports on each fact they share before you send them
- Why: one report said that a product only reads, the other that it also edits; the release notes settled it.
- Seen: S50, 2026-12-31
- Guard: text

### Judge a rule-based reader only by its first look at a closed group
- Why: a repaired group was read in full, and most of the next closed groups were not.
- How: draw a new closed group after each repair, and keep the first result beside today's result.
- Seen: S50, 2026-12-31
- Guard: text (a test in a private repo, not merged yet)

### Add a trap in the other direction with each new freedom of a reader
- Why: most first looks found traps that the reader called clean, and two traps never had a place in a test file.
- How: commit the trap with the change, and test that each trap really finds a place.
- Seen: S50, 2026-12-31
- Guard: text (a test in a private repo, not merged yet)

### Read the setup page itself when a sample can not be set up, not only the count
- Why: one page showed 0 rows without a warning.
- Seen: S50, 2026-12-31
- Guard: text (a test on the page message in a private repo, not merged yet)

### Never let a test generator skip a trap silently because the tool can not pass it
- Why: a marker in two other languages passed as clean while the report said that 0 traps were clean.
- How: count the trap as a miss or list it as a known gap.
- Seen: S50, 2026-12-31
- Guard: text (a test in a private repo, not merged yet)

### Run the whole never-worse list after each repair, not only the repaired group
- Why: two repairs looked right in their group and broke 22 test files elsewhere.
- Seen: S50, 2026-12-31
- Guard: text (tests cover a part of the groups)

### Match log lines to a run by the run number, not only by time
- Why: the WSL clock jumped back about 2 s, so a line was 0.3 s older than the start of its own check and was not counted.
- How: use the time only as a second filter.
- Seen: S50, 2026-12-31
- Guard: text (a unit test in a private repo, not merged yet)

### Do not expect a test of a reloading page to see every short state
- Why: a check of 7 s fitted between two page loads of 10 s; the first repair was a guess and failed again.
- How: read the recorded states before the repair, and expect only states that last longer than the reload time.
- Seen: S50, 2026-12-31 (twice)
- Guard: text

### Look which files include a shared stylesheet before you change it
- Why: a small change altered a file of the pack that had to stay the same.
- How: check the include lines first, and run `git diff --stat` on the pack after each build.
- Seen: S50, 2026-12-31
- Guard: text

### Decide whether a job is alive from the activity of its own run
- Why: rows of a stopped run came back to life when the next run wrote its rows, and blocked the buttons for up to 6 minutes.
- Seen: S50, 2026-12-31
- Guard: text (unit tests and an end-to-end step in a private repo, not merged yet)

### Check that a local merge happened before you test its result
- Why: `git merge` refused `-F -`, the checks ran on the old commit and passed, but with fewer tests than expected.
- How: use `-m`, join the steps with `&&`, and compare the test count with the expected one.
- Seen: S50, 2026-12-31
- Guard: text

## Session S51 (2027-01-01 and 2027-01-02)

### Leave exact scores and file-type words of a private project out of a public lesson
- Why: the first version named no repo, but its scores and domain words still pointed to private projects; the denylist scan does not look for this.
- Seen: S51, 2027-01-01
- Guard: text (a reviewer-privacy pass on each lessons PR before the push)

### Attack a check that got looser with invented sentences while the second judge says yes to everything
- Why: replays of the known errors showed no loss three times, and new sentences of a reviewer still found wrong values that passed.
- Seen: S51, 2027-01-01 (three times)
- Guard: text (a test in a private repo, not merged yet)

### Do not forecast the result on unseen data from a replay on data that shaped the rules
- Why: one forecast was much too good and the next one much too bad.
- How: state the gain on data that did not shape the rules, and give a range.
- Seen: S51, 2027-01-01 (twice)
- Guard: text

### Let a shared CI script call only recipes that exist on the branch it runs on
- Why: two parts exited 1 on an older branch, which looks like a finding or gets ignored.
- How: check `just --summary` first, or fall back to the old recipe.
- Seen: S51, 2027-01-01
- Guard: text

### Check free memory before a long run that may happen only once, and make the run resumable
- Why: the harness stopped a background run for low memory; it could go on only because the runner saves each answer.
- Seen: S51, 2027-01-01
- Guard: text (a memory gate in the run script of a private repo's session)

### Name a separate scratch folder for each parallel subagent in its brief
- Why: two blind readers wrote helper scripts with the same names into one shared folder, and one script replaced the other.
- Seen: S51, 2027-01-01
- Guard: text (the lane brief)

### Read the output of a command before its result is committed or logged as final
- Why: a scoring tool refused its input, and the same call still committed and logged the score.
- How: run the commit in a later call, or join the steps with `&&`.
- Seen: S51, 2027-01-01
- Guard: text

### Never let a script that passes a result be the only judge of it
- Why: a script matched one part of the answer and passed lines that were wrong in another part; only the independent readers saw it.
- How: let an independent reader see every item that decides the pass, and read any change to the judge itself first.
- Seen: S51, 2027-01-02
- Guard: text (a test in a private repo, not merged yet)

### Run the joined tool with the real model before an exam
- Why: two faults existed only after two repaired parts were joined; each part passed alone with a stand-in.
- Seen: S51, 2027-01-02
- Guard: text

### Measure an idea with a prototype on real model answers before you build it
- Why: word rules took several rounds and did not hold on new documents; a small measured prototype showed the better way first.
- Seen: S51, 2027-01-02
- Guard: text

### Damage the second source too when it may overrule the first
- Why: with good answers the gain looked clean, and with damaged answers the second source added many new errors.
- Seen: S51, 2027-01-02
- Guard: text (a test in a private repo, not merged yet)

### Tie a prompt and its saved answers together with a checksum test
- Why: a replay with saved answers says nothing once the question has changed.
- Seen: S51, 2027-01-02
- Guard: text (a test in a private repo, not merged yet)

### Test that no top-level name stands twice when files are joined into one script
- Why: a second function with the same name silently replaced the first, and a repeated constant stopped the script.
- Seen: S51, 2027-01-02 (twice)
- Guard: text (a test in a private repo, not merged yet)

### Replay the saved input of the very case before you call it repaired
- Why: a rebuilt example passed while the real case still failed.
- Seen: S51, 2027-01-02
- Guard: text

### Practise on new documents, not on new questions about old ones
- Why: a practice set with known documents passed, and the next exam with new documents failed.
- Seen: S51, 2027-01-02
- Guard: text
