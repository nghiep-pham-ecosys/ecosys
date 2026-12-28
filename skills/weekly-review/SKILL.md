---
name: weekly-review
description: The Sunday weekly review of the nghiep-pham-ecosys workspace. Gathers hours planned versus done per area, agent hours versus Nghiep's hours, items done with evidence, items moved out, the jobs funnel, deadlines in the next 14 days, content published versus planned, red automations and plan-limit hits; checks next week's plan against the budgets and WIP limits in private/ops/plan/capacity.yaml; writes private/ops/reviews/YYYY-Www.md and sets next week's board items. Use it on Sundays, when Nghiep asks to plan the week, when there are "too many threads", when a new project or item wants to start, or when a WIP or budget question comes up. It does not cover the daily session rituals (session), single application decisions (jobs), or merging work (ship).
---

# weekly-review

Capacity first (P1): the plan shows what will **not** be done this week. Nghiep finishes the review in 30 minutes or
less. The draft does the counting so he only decides.

## 1. When and who

- Sunday 19:30, for the ISO week that starts on Monday, in a Claude Code session with Nghiep (ADR 0006). Claude Code
  drafts with this skill; Claude Chat does not run the review.
- Nghiep finishes it: confirms moves, closures and the plan. The agent never sets a plan Nghiep has not seen.
- The review also takes the routine PRs that are red or wait on a decision (`ship` §3, "When to merge").

## 2. Inputs

| Input | Source |
|---|---|
| Budgets, WIP limits, buffer | `private/ops/plan/capacity.yaml`: `areas.<area>.hours`, `wip` and `buffer_pct` (Nghiep's hours); `agent.hours` and `agent.buffer_pct` (Claude Code session hours) |
| Session schedule and the plan for the coming weeks | `private/ops/plan/sessions.yaml`, `private/ops/plan/master-plan.md` |
| Planned, done, in progress, moved | the board: items with `Week` = this week, `Status`, `Estimate (h)`, `Evidence` |
| Jobs funnel, 30-day closures | `just jobs-check` on `private/ops/jobs/applications.yaml` |
| Deadlines in the next 14 days | `private/ops/learn/deadlines.yaml` + `Due` on board items |
| Content published vs planned | the lab-to-prod calendar and its published posts |
| Automations | `private/ops/automations.md`; red runs: `gh run list --status failure` on repos with scheduled workflows |
| Plan-limit hits (with the account), agent hours actually spent | the week's session logs `private/ops/sessions/*.md` (start and end times) |
| Workflow runs of the week, against `agent.workflows_per_week` | the `Workflow:` part and the per-day list of Sunday's `.tmp-session/morning-<date>.md` (`just morning --fresh` counts again); the total includes runs Nghiep asked for and ultracode runs, the session logs tell them apart |
| Hours the calendar already commits per area | next week's events via Notion Calendar (Claude Code: server `notion-ecosys`; Claude Chat: its Notion connector; either way only after `notion-get-self` names the `workspace` in `private/ops/notion.yaml`), mapped to areas in `private/ops/plan/routine.yaml` (refresh the file when blocks changed) |
| Last week's decisions | the previous `private/ops/reviews/YYYY-Www.md` |

Every number in the draft names its source. A number that could not be checked is marked *unverified*.

## 3. Capacity and WIP rules (spec §2)

- **Two budgets.** An item's `Estimate (h)` counts against the owner's budget. The owner is the `## Owner` section
  of the issue body (`core` references/issue-and-brief.md); an issue without one counts as `nghiep` until it gets one.
  - owner `claude-code`: agent hours. The sum for the week must not exceed `agent.hours`, less `agent.buffer_pct`.
  - owner `nghiep`: that area's hours. The sum of an area's items set to `This week` must not exceed
    `areas.<area>.hours`.
- **Buffer:** `buffer_pct` of Nghiep's total budget stays unplanned (interviews, surprises). Do not assign items to it.
- **Sessions fit around Nghiep's calendar blocks** (ADR 0006 §2). The number of sessions per week comes from
  `sessions.yaml`.
- **WIP limit** (MUST): an area has at most `wip` items in `In progress`. A new item waits in `Next` until one
  finishes or is dropped. The review lists every area over its limit.
- **Every item has an estimate.** An item with no `Estimate (h)` cannot be planned; estimate it or leave it in `Next`.
- **Deadlines first:** items with a hard deadline (course, exam, application follow-up) are planned before the rest.
- **One new project at a time:** a new side project enters `lab` only when another is set to `Paused` with a reason.
- **Day job:** one `work-block` item per week with the hours, so the week adds up. No day-job tasks on the board.
- **Over budget → the plan is refused.** The draft lists what moves out (back to `Next`, or `Dropped` with a reason)
  until every area fits. Nghiep chooses among the proposals.

Guard: the capacity check in the review (by hand until `tools/board` has a plan check; then this section shrinks to
the tool's name). Recurring work (daily posts, daily study) is one weekly item with its total hours.

## 4. Steps

1. **Gather** the inputs of §2. Run `just jobs-check` and `just ws-status`. Sum next week's calendar hours per area
   and put them next to the `capacity.yaml` budgets: an area whose calendar hours exceed its budget is a decision for
   Nghiep (raise the budget or cut blocks), never silently accepted.
2. **Close the week.** For each item planned this week: done with evidence, still in progress (what is left), moved
   out (why). Hours planned vs done twice: Nghiep's per area (estimates, calendar), and agent hours (session logs
   against `agent.hours` and the sessions in `sessions.yaml`). Name the larger gap and its cause.
3. **Funnel and deadlines.** Applications sent, replies, interviews, closures proposed by the 30-day rule (Nghiep
   confirms each). Deadlines in the next 14 days, those within 48 h at the top.
4. **Automations.** Red or missed runs. A scheduled task not listed in `automations.md` is proposed for disabling;
   Nghiep disables it.
   **YouTube channel.** When a series started or finished this week, check that the playlist descriptions and the
   channel About still match the series, and draft the changes for Nghiep's yes. Never rename a playlist in Studio:
   the uploader finds playlists by exact title (`docs/runbooks/youtube-channel.md`, "Channel copy").
5. **Plan-limit hits.** Days when Claude plan limits were hit, which account hit them, and what moved because of it
   (spec §7, ADR 0006).
6. **Draft next week** within the rules of §3: deadlines first, then unfinished `In progress` items, then `Next` by
   priority. Show the sum per area against Nghiep's budget, the agent-hour sum against `agent.hours`, and the list of
   what does not fit.
7. **Nghiep decides.** Apply his choices only: set items to `This week` and their `Week`, move the rest.
8. **Study material for next week.** Write the study-book lessons and the listening rows for the whole next week,
   then run from the workspace root `python3 private/ops/learn/check_sohoc.py --from <next Monday> --days 7` and
   `python3 private/ops/learn/check_listening.py --through <next Sunday>`. Both must pass before the review is closed
   (ecosys#167; lesson: Write the next week's study material at the Sunday review).
9. **Write** `private/ops/reviews/YYYY-Www.md` with the template in
   [`references/template.md`](references/template.md). Commit it to `ops` through the normal flow (`ship`). Then, if
   server `notion-ecosys` is reachable and `notion-get-self` names the `workspace` in `private/ops/notion.yaml`, add
   one row to the Weekly reviews database (ids in `private/ops/notion.yaml`):
   Week, Week start, Planned h, Done h (Nghiep's hours), Over budget, Decisions (one-line summary), Source = the ops file path.
   **Dashboard and Projects** (Nghiep, 2026-12-16: once a week here, not at every day close): replace the Dashboard callout
   on the home page and update the Projects rows (Status, Focus, Open PRs, Last synced) from the facts of step 1. Ids and
   fields: `sync` in `private/ops/notion.yaml`. Totals only for jobs, never company names, pay or contacts.
   **Inbox archive** (Nghiep, 2026-12-15): the inbox page keeps only the last 7 days. Move every inbox line older than
   7 days into a new child page "Hộp thư YYYY-Www" of the page `inbox_archive` (`private/ops/notion.yaml`), with the
   lines copied as they are, then rewrite the inbox section with the remaining lines. Keep the callout, the note line
   with the archive link, and the sections below the inbox. Fetch the inbox once; check the archive page holds every
   moved line before the inbox is rewritten.
10. **Monthly:** the first review of each month also reviews the skill set (`skills/README.md` Maintenance) and the
   real numbers in `capacity.yaml`, the agent hours included.

## 5. First review

The first review sets the real numbers in `capacity.yaml` (the defaults come from spec §2.1) and settles open
decisions that the spec defers to it, for example whether LinkedIn guest endpoints stay in the job sources
(`jobs/references/sources.md`).

## Maintenance

Follow `skills/README.md`. When the `tools/board` plan check exists, replace the manual capacity steps here with its
name.
