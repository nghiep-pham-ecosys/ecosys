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

- In the session, ask which account it runs on, or run `claude auth status` in its shell and read `email`,
  `orgName` and `subscriptionType`. The Pro session must show the personal account, not the Team org.
- A connector shown as Active in Settings → Plugins belongs to the account of that app window only.
- A connector with "Sign-in expired" needs Reconnect in the same window.

## Data sources for "bắt đầu ngày làm việc"

| Source | Tool | Note |
|---|---|---|
| Google Calendar | Google Calendar connector, or the `notion-ecosys` calendar tools | |
| Gmail (job replies, newsletters) | Gmail connector | Pro session only; the CC Team session writes "phiên Pro" and skips |
| Notion inbox and pages | `notion-ecosys` | check the workspace with `notion-get-self` first |
| Board, PRs, runs | `gh`, `just board-export` | |
| Jobs | `just jobs-check` | |
| Day-job trackers | Linear and Jira connectors, read-only | summary in the session chat only, never written anywhere (root `CLAUDE.md`, exception 2026-11-22); skipped when the account has no such connector |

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
  chat. The session that acts posts only an item marked approved in a file it reads: the merged weekly content PR, the pack's "approved"
  marker, or a line in "Nghiep's decisions" of `.tmp-session/VIEC-HOM-NAY.md` that quotes his message with the
  time. No mark → it asks him in its own chat.

## Day job

The day job keeps its own Claude Code in VS Code on the Team seat. That session never opens this workspace, and the
sessions of this workspace never open day-job repos.
