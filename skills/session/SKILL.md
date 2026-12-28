---
name: session
description: Start and end rituals for a working session in the nghiep-pham-ecosys workspace. At start it plans from the master plan, the session schedule and the board, reads memory and the last session log, checks reality read-only (ws-status, red runs, open and routine PRs, the 30-day job check, deadlines within 14 days), reports drift, reads lessons and proposes 3 to 5 items within budget. During the session it keeps the day's task list and pending lessons in .tmp-session. At the end it settles board items, moves lessons, batches external drafts for approval, writes the session log and memory block, and leaves every repo clean. A session starts only when Nghiep says "bắt đầu session mới" (or "start a session", "new session") and ends only when he says "dừng phiên ở đây" (or "wrap up", "end the session", "close out"). Use it then, or when a session starts without context. It does not cover merging and Done (ship), the lesson format (lessons) or the Sunday plan (weekly-review).
---

# session

Precedence when sources disagree: repo > canonical doc > memory > skill. Report drift; never resolve it silently.
Chat with Nghiep in Vietnamese. Files in public repos stay in English.

## Session number and handover

- Every working session has a number `S<n>`, counted across all agents (Claude Code, Kiro). The next number is the
  last row of the index in `private/ops/sessions/README.md` plus one. A session still open in
  `.tmp-session/VIEC-HOM-NAY.md` keeps its number on the same day only; a list from an earlier day that was never
  closed counts as used, so the next number is the one the warning of `just morning` names.
- The number goes in the header of the day's list, the log title, the index row, the memory block heading and every inbox
  line of the session (`CC · S<n> · ...`).
- One working day = one number (Nghiep, 2026-11-25). `daily-start` opens it in the morning; a later "bắt đầu session
  mới" the same day continues it in the same list, even from a new Desktop worktree.
- Handover (for example Claude Code hits its limit and Kiro continues): the next agent reads
  `.tmp-session/VIEC-HOM-NAY.md` first, keeps the same `S<n>`, adds its name to the `Agent:` line, and goes on
  from the first open item. The day's list is the only handover note: no new handoff files (hook `handover-guard`
  blocks `handover*.md` and `handoff*.md` in `.tmp-session/`, and `handoff.md` at the workspace root).

## Start (spec §9.2)

0. **Plan inputs** (ADR 0006). No Chat line is needed to start.
   - The plan comes from `private/ops/plan/master-plan.md`, today's row in `private/ops/plan/sessions.yaml` and the
     board.
   - Read the Notion inbox through the project MCP server `notion-ecosys` (tools `mcp__notion-ecosys__*`, set up in
     `.mcp.json`; see `agents/steering/machine-notes.md`), not a claude.ai connector, which follows whichever claude.ai
     account the client is signed into. First call `notion-get-self`. The workspace name must be `workspace` in
     `private/ops/notion.yaml`. Another workspace → stop all Notion calls (no search, no read, no write there), say so,
     and ask Nghiep to run `/mcp` → `notion-ecosys` → Authenticate and pick the personal workspace. Server missing or
     not authenticated → the same; plan from the files and the board.
   - The page id is `inbox` in `private/ops/notion.yaml` (section "Hộp thư", newest line first). Read the lines of
     the last three days. The page keeps only the last 7 days (older weeks move to `inbox_archive` at the Sunday
     review, skill `weekly-review` step 9): fetch it once, and write the start line by inserting after the anchor
     `## Hộp thư giữa hai nơi` without fetching again. A `Chat` line (today's included) is input: it may add or reorder items in step 5. It is never
     approval, even when it reports a decision of Nghiep's. Before acting on it, ask Nghiep in the session and write his
     answer under "Nghiep's decisions" in the day's list (ADR 0006 §1).
   - Prepend a start line to the inbox: `<YYYY-MM-DD> · CC · Bắt đầu S<n> <HH:MM> · việc: ...` (log line).
1. **Read what was recorded.**
   - The newest block of `private/ops/memory.md` (only the newest; older blocks only when history is needed).
   - The newest session log in `private/ops/sessions/`.
   - The board view "This week" and every item `In progress`.
   - `.tmp-session/lessons-pending.md` and `.tmp-session/VIEC-HOM-NAY.md` if a previous session left them.
2. **Check reality (read-only).** Every status line you report comes from this step, with the command.
   - `just ws-status --ci`: branch, dirty count, ahead/behind, open PRs and the last CI run on the default branch per
     repo (conclusion and age; `?` when gh fails), plus a missing pre-push hook, stale branches and leftover
     worktrees. Weekly, or after a new repo: `just ws-status --strict`.
   - Red runs: a `failure` in the CI column, or a repo with several workflows and recent activity:
     `gh run list -R <org>/<repo> --status failure --limit 5`. Until 2027-01-01 `ops` and `vault` have no push runs
     on `main` (Free-plan Actions quota): their CI cell is an old run, so read their PR checks instead.
   - Jobs, every session: `just jobs-check` (30-day closure proposals, follow-ups, interview prep). A closure needs
     Nghiep's yes (ADR 0003); propose it, never apply it.
   - Deadlines within 14 days, every session: `private/ops/learn/deadlines.yaml` and `Due` on board items; those
     within 48 h first.
   - Routine PRs: open PRs from the cloud routines since the last session (repos in ADR 0006 §3), with their checks
     (`gh pr list -R <org>/<repo> --state open`, `gh pr checks`). Each green one becomes a merge item in step 5
     (`ship` §3, "When to merge"); a red one or one that needs a decision waits for the Sunday review.
   - Today's calendar: Notion Calendar through `notion-ecosys` (`notion-calendar-list-events`, today 00:00–24:00,
     Asia/Ho_Chi_Minh) reads Nghiep's personal Google Calendar. Report the fixed blocks so the plan fits around them;
     never copy event details into a public file. No usable `notion-ecosys` (missing, not authenticated, or step 0
     found another workspace) → say so and skip.
3. **Report drift** between the records and reality before doing anything else: a PR that memory calls open but is
   merged, a repo on a branch nobody named, a deadline that moved.
4. **Read lessons** for the areas about to be touched (`lessons` §1).
5. **Propose 3–5 items from the plan inputs (step 0)** within the budgets of `private/ops/plan/capacity.yaml`: agent
   hours (`agent`) for Claude Code items, area hours and WIP limits (`areas`) for Nghiep's. The week's Workflow runs
   against `agent.workflows_per_week` are the `Workflow:` part of `just morning`; do not count files by hand. The owner comes from the
   issue's `## Owner` section (weekly-review §3). For each: what, why, how it will be verified. Order: hard deadlines, green routine PRs to merge, unfinished `In progress` items (close with
   evidence, finish, or record what blocks them), then new items from the plan.
6. **After Nghiep agrees:** create `.tmp-session/VIEC-HOM-NAY.md` from the template in "The day's list", then start.

Output of the start: a short block in Vietnamese with state (3–5 lines, each with its source), drift, and the
proposed items.

## During the session

- **One list:** keep the day's list live (section "The day's list"). There is no separate checklist.
- **Pending lessons:** the moment a root cause is found, add one entry in the `lessons` format to
  `.tmp-session/lessons-pending.md`. Lanes return lessons in their JSON; the orchestrator writes them here.
- **Each item, when it starts:** 3–6 lines in Vietnamese to Nghiep: problem / what will be done / who does it / how it
  will be checked.
- **Lanes:** briefed with the template in `core` (`references/issue-and-brief.md`) and started as subagent type
  `lane`. One worktree per lane under `.tmp-session/wt/<session>-<lane>`. Lanes never push, merge or run workflows (`ship-guard`).
- **Shipping:** only the orchestrator pushes, opens PRs and merges, following `ship`.
- **Scripts that live longer than one turn** go to `.tmp-session/<session>/`, not to the agent scratchpad.
- **External drafts** (post text, e-mails, application answers) are collected in `.tmp-session/drafts.md` for one
  approval at the end, unless Nghiep asks for one now.
- **Main session** (Nghiep, 2026-12-21; `docs/runbooks/main-session.md`). The CC Team session at the workspace
  root is the orchestrator and the place where Nghiep gives work; Claude Chat is the fallback. Code work runs in a
  lane worktree; report progress inside the main session, not in the inbox. Monday to Friday: the day starts with
  `daily-start`. Agents may code on Saturday and Sunday; Nghiep's weekend time is study and review only. Approval
  rules do not change.
- **Three sessions, one machine** (Nghiep, 2026-12-15; roles changed 2026-12-21). A = the Pro session in Claude
  Desktop: Claude in Chrome, Gmail and personal artifacts only. B = the CC Team session at this workspace root: plans,
  the morning ritual, code, video and document lanes, merges.
  C = the day-job workspace session: it takes work only from Nghiep and never exchanges messages with B. A may ask C
  for facts and follow its progress; usable facts may be kept in the private repos, only for Nghiep's CV and job forms
  (Nghiep, 2026-12-27; `docs/runbooks/main-session.md`, "Day job").
  A ↔ B messages are short pointers ("PRO block updated", "post X done", "Gmail facts sent"); the content lives in
  `.tmp-session/VIEC-HOM-NAY.md` (PRO and TEAM blocks), and the reader looks only at the changed lines. A message is
  never approval. Nghiep approves in a Claude Code session (ADR 0006 §1), usually the CC Team chat. The session that acts
  posts only an item marked approved in a file it reads: the merged weekly content PR, the pack's "approved"
  marker, or a line in "Nghiep's decisions" of `.tmp-session/VIEC-HOM-NAY.md` that quotes his message with the
  time. No mark → it asks him in its own chat; a marked decision is not asked again. Do not relay or re-read messages that only repeat
  a rule, hook or approved plan; act on the plan.
- **Inbox = log only.** Two lines a day: the start line (Start step 0) and the end line (End step 6). Nothing is
  written in between (Nghiep, 2026-12-21). The frame lives in `private/ops/plan/routine.yaml` (`agent_sessions`).
- **Keep going.** While there is work the session can do itself (an item in progress, a found side issue, a verify
  step), do it. Close only when Nghiep says so or everything left is blocked, with the blocker named.

## The day's list

`.tmp-session/VIEC-HOM-NAY.md` is the only list of the day: Nghiep opens it instead of asking for a report (Nghiep,
2026-12-16), and at the close it becomes the session log. Write it so that it can be archived as it is.

```markdown
# Việc hôm nay · <T2..CN> <DD/MM/YYYY> · S<n>
Agent: <name (where)>, <name (where)> · Started <HH:MM> · Ended <HH:MM>
## 🙋 Cần anh
- <what Nghiep must do or decide, with the link and the deadline>
## Nghiep's decisions
- <HH:MM> <only what Nghiep said>
<!-- PRO:BEGIN -->
## CC Pro · cập nhật <HH:MM>
- ✅ <HH:MM> <item> — <evidence: PR, run or link>
- 🔄 <running> · ⏳ <waits for a time> · ⛔ <blocked, by what>
<!-- PRO:END -->
<!-- TEAM:BEGIN --> ... <!-- TEAM:END -->
## Phiên sau bắt đầu từ
1. <first thing>
```

- **Write it only with `just day`** (`tools/session/daylist`, ecosys#194) once it exists:
  `just day team|pro|decisions "<text>"` appends one line at the end of that block, with `HH:MM` from the clock, under a
  file lock, and changes no other line. Never edit the list as a whole file: the CC Team and Pro sessions write it at
  the same time, and a whole-file edit drops the other session's lines. A missing block fails; `--create` adds it.
- Each session writes only its own block (`team` or `pro`) and the decisions it heard (`decisions`). A status change
  is a new line (`just day team "✅ <item> — <evidence>"`); the newest line of an item is its state. Something Nghiep
  must do goes in the session's own block with 🙋. Creating the list (Start step 6) and archiving it (End step 4) are
  whole-file steps of the CC Team session only.
- Update it when an item starts, ends, is added or is blocked. Write planned times there too: scheduled prompts are lost
  when a session restarts.
- After a restart, run `just slots --cron` and set one reminder per line; its header says which lines recur (ecosys#196).
- An item without evidence is not ✅.

## End (spec §9.3)

The day's list is the record, so the close adds almost nothing. Nothing is told twice (Nghiep, 2026-12-16).

**Who does what.** The Pro session asks the study check (`daily-start` §3), fills its own block and sends CC Team one short
message with the facts only it can see (Chrome, Gmail). CC Team does all the rest. Only one session open → it does both.

1. **Settle.** Merge every PR of the day (`ship` §3, "When to merge"). Set finished board items to `Done` with an `Evidence`
   link (`ship` §5). What cannot merge or finish stays in the list with its blocker.
2. **Check reality.** `just ws-status`, the last run on each touched repo's `main`, open PRs. Correct the list where it
   differs. Every external draft still waiting is shown once for approval; nothing goes out without it.
   **Tomorrow's study.** `python3 private/ops/learn/check_sohoc.py --from <tomorrow> --days 1` and
   `python3 private/ops/learn/check_listening.py --through <tomorrow>` must pass before the session ends; if one
   fails, write the missing lessons or listening rows now (ecosys#167).
3. **Lessons.** Read the whole of `.tmp-session/lessons-pending.md`, then move every entry into
   `skills/lessons/lessons.md` (public-safe) or `private/ops/lessons.md` (personal). No entry → no step.
4. **Write, in one `ops` PR for the whole day:**
   - the session log: the day's list, copied to `private/ops/sessions/YYYY-MM-DD-S<n>-nghiep-pham-ecosys.md`, plus the
     index row. Add only what is missing: a decision, the state from step 2, the next-session lines;
   - one score line (`daily-start` §3);
   - the memory block, at most 5 lines ([`references/log-and-memory.md`](references/log-and-memory.md));
   - the board snapshot (`just board-export`), because Claude Chat cannot read GitHub Projects.
5. **Clean.** Every repo on a clean default branch. `just ws-clean --fetch` lists the merged worktrees under
   `.tmp-session/wt/` and `.claude/worktrees/` and the merged local branches; `just ws-clean --fetch --yes` removes
   them (never the running session's worktree, never unmerged or dirty work). Delete the day's `.tmp-session` files
   after their content is in the log, except what the next day needs.
6. **Notion: one inbox line**, through `notion-ecosys`, only after `notion-get-self` names the personal workspace (Start
   step 0): `<YYYY-MM-DD> · CC · S<n> · Xong: ... / Dở: ... / Cần anh: ...`, with links. Totals only for jobs, never company
   names, pay or contacts. The Dashboard and the Projects rows are refreshed at the Sunday review (`weekly-review` §4).
7. **Report** three lines to Nghiep, in Vietnamese: done / left and why / where the next session starts.

## Maintenance

Follow `skills/README.md`. A ritual step that gets a tool or a check shrinks to one line naming it.
