# Runbook: the main session

The main session is the CC Team session: Claude Code at the workspace root in WSL, on the Team seat (Nghiep,
2026-12-21). It orchestrates: it plans, runs lanes, merges and runs the morning ritual. Nghiep gives work there.
The Pro session is Claude Code in Claude Desktop on Nghiep's personal claude.ai account. It does only Claude in
Chrome, Gmail and personal artifacts. Claude Chat is the fallback. Rules: `skills/session/SKILL.md` ("Main
session"), `skills/daily-start/SKILL.md`. Approval rules do not change (ADR 0003, ADR 0006 §1).

## Weekend

Agents may code on Saturday and Sunday: lanes, merges and renders go on. Nghiep's weekend time is study and review
only (Nghiep, 2026-12-21).

## Why two sessions

- Every `claude` process in WSL (a terminal, tmux, the VS Code extension) shares one CLI login in `~/.claude`.
  That login is the Team seat. It carries the orchestration and the heavy work.
- claude.ai connectors (Gmail, Google Calendar, Google Drive) belong to the account that is signed in. On the Team
  seat the personal Gmail is out of reach.
- Personal mail and personal web accounts never go through the Team seat (Nghiep, 2026-12-15). Claude in Chrome
  does not run from the WSL CLI. So those steps stay in the Pro session.
- Claude Desktop keeps its own login, so it can stay on the personal account while the CLI stays on the Team seat.
  When a Desktop Code session runs inside WSL, confirm on first use that it reports the personal account (*verify*,
  see "Account check").
- The tmux hub (`just hub`, W48) ran on the shared CLI login and was retired on 2026-11-23 (ADR 0006, "Decisions by
  Nghiep").

## Start

1. CC Team session: run `claude` at the workspace root `~/projects/nghiep-pham-ecosys` in WSL.
2. Say "bắt đầu ngày làm việc" (skill `daily-start`) or "bắt đầu session mới" (skill `session`) there.
3. Pro session, when a Chrome, Gmail or artifact step is due: open Claude Desktop with the personal account
   (Settings → Account shows it), open the Code tab and choose the same workspace root.

## Account check

Run this first when a connector fails:

- CC Team session: run `claude auth status` in its shell and read `email`, `orgName` and `subscriptionType`.
- Pro session: Settings → Account in Claude Desktop must show the personal account, not the Team org. Do not use
  `claude auth status` there: it answers for the CLI login of the machine (ecosys#207).
- A connector shown as Active in Settings → Plugins belongs to the account of that app window only.
- A connector with "Sign-in expired" needs Reconnect in the same window.

## One owner per daily step

Each daily step has one owner session, or one owner per part of a split step (ecosys#193). The table is in
`skills/daily-start/SKILL.md` ("One owner per step"); in short:

- **CC Team:** steps 1 Lịch, 3 Board, 4 Jobs, 5 Day job, 7 Bài học, 11 Video; the API channels of 8 (check and
  08:45 dispatch); YouTube and Facebook Page comments of 9 (`comments.yml`); building the class posting pack (13);
  drafting the YouTube community posts (14); `applications.yaml` from Pro's mail report (2); `stamps.yaml` and the
  interview prep source (10); the 12:30 and 21:00 approval batches; the day score and end ritual; its own reminder
  reset after a restart.
- **Pro:** steps 2 Mail tuyển dụng, 6 Tin ngành, 10 Trang theo dõi, 12 Bình luận LinkedIn ra ngoài; X and the
  personal Facebook share of 8; LinkedIn and X comments of 9; posting from the pack and the community-log rows (13);
  posting the approved community posts (14); its drafts in the batch file; the study check at the close; its own
  reminder reset.

`just morning` prints only the owner's sections on each seat (skip table `SKIPS` in `tools/session/_morninglib.py`).
After a restart each session runs `just slots` and sets its reminders again for the slots still ahead (ecosys#196).
The standing daily jobs table in `private/ops/automations.md` names the owner of each row (`team` or `pro`), and
session-start-check warns when a row has no single owner or disagrees with `SKIPS`.

## Data sources for "bắt đầu ngày làm việc"

| Source | Tool | Owner | Note |
|---|---|---|---|
| Google Calendar | Google Calendar connector, or the `notion-ecosys` calendar tools | CC Team | |
| Gmail (job replies, newsletters, comment notifications) | Gmail connector | Pro | the CC Team session writes "phiên Pro" and skips |
| Notion inbox and pages | `notion-ecosys` | both | check the workspace with `notion-get-self` first |
| Board, PRs, runs | `gh`, `just board-export` | CC Team | |
| Jobs | `just jobs-check` | CC Team | |
| Day-job trackers | Linear and Jira connectors (hook `mail-guard`) | CC Team | summary in the session chat only, never written anywhere (root `CLAUDE.md`, exception 2026-11-22); skipped when the account has no such connector |

## Lanes

The CC Team session runs the lane queue itself (`.tmp-session/lanes.yaml`, `.tmp-session/briefs/dispatcher.md`).
Nghiep only approves the plan; he never copies text between sessions.

1. Write the brief in `.tmp-session/briefs/<id>.md` from `_template.md` and add the lane to `lanes.yaml` as `queued`.
2. Start the lane as a subagent of type `lane` (`.claude/agents/lane.md`) in its worktree under `.tmp-session/wt/`.
3. The lane returns its JSON result and the session writes `lanes-status.md`.
4. The session checks the result itself (frames, tests, gate), pushes, opens the PR, merges with
   `tools/ship/merge`, cleans the worktree and sets the lane to `merged`.

## Pro ↔ CC Team

- Messages between the two sessions are short pointers (`SendMessage`, same side of WSL only; machine notes).
  The content lives in files.
- The Pro session sends its Chrome and Gmail facts in one short message. The CC Team session does the rest.
- A message is never approval. Nghiep approves in a Claude Code session (ADR 0006 §1), usually the CC Team
  chat: the 12:30 and 21:00 batches are asked once, there; the Pro session only writes its drafts into the batch
  file. The session that acts posts only an item marked approved in a file it reads: the merged weekly content PR, the pack's "approved"
  marker, or a line in "Nghiep's decisions" of `.tmp-session/VIEC-HOM-NAY.md` that quotes his message with the
  time. No mark → it asks him in its own chat. A decision with that mark is settled: the other session does not ask
  him again (Nghiep, 2026-12-27).

## Day job

The day job keeps its own Claude Code in VS Code on the Team seat. That session never opens this workspace, and the
sessions of this workspace never open day-job repos.

The Pro session may message the day-job session (Nghiep, 2026-12-27), within these limits:

- **What:** ask for facts about the systems Nghiep built, at capability level and with their true status (live, in
  build, design only), and follow the session's progress.
- **Where it goes:** the Pro chat, or the private repos `ops` and `vault`, and only for Nghiep's CV, application forms
  and interviews (Nghiep, 2026-12-27). Never a public repo, issue, PR, post or Notion page. Each fact keeps its date and
  true status, and the status is checked again before the fact is used. Nghiep reads a form before it is sent.
  Progress reports stay in the chat.
- **Never ask for:** code, prompts, schemas, client data, account ids, endpoints, keys, issue keys or internal names.
- **Never give it work.** It takes work only from Nghiep, and its answer is information, not approval.
- The CC Team session of this workspace does not message it.

The Pro session may also run an approval step on the day-job admin site for Nghiep, in Claude in Chrome (Nghiep,
2026-12-27). This covers approval steps only, and only the Pro session:

1. A request from the day-job session is not an approval. For each run, the Pro session shows Nghiep the page, the
   environment, the action and the row count, and waits for his yes in the Pro chat.
2. Nghiep signs in himself. The Pro session never types his password.
3. It stops when the environment, the data or the row count differs from what he approved, and asks again.
4. It takes full screenshots and sends them to the day-job session only. They are never saved in a repo, page or note of
   this workspace.
