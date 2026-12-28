# Session tools (`tools/session`)

Python 3.12, stdlib only. Executables have no extension; their logic lives in a sibling `_<name>lib.py`. Tests:
`tools/session/tests` (synthetic data in temp folders).

| Recipe | Tool | Does |
|---|---|---|
| `just morning` | `morning` | Gather every local fact of the morning report in one run: at most 15 lines, detail in `.tmp-session/morning-<date>.md` |
| `just tokens` | `tokens` | Claude Code token use per session, by seat and workspace; chat only, writes nothing |
| `just day` | `daylist` | Append one line to a block of the day's list under a file lock; the only way to write the list |
| `just slots` | `slots` | Today's fixed time slots per session, so a restarted session sets its reminders again; writes nothing |

## `just morning`: the warning about an old day list

The first line is a warning when `.tmp-session/VIEC-HOM-NAY.md` is missing, has no readable header date or is not dated
today (ecosys#235). In a header with two dates the one right before `· S<n>` counts, as in the hook `session-title`.
With today's list nothing extra is printed.

- It names the session number and date the list still has, today's number and the first step of each seat: the Team
  seat opens the new list, the Pro seat asks the CC Team session to open it and gathers nothing before that.
- Today's number comes from the index table in `private/ops/sessions/README.md`: the row dated today when there is one,
  else the highest `S<n>` of the index or of the old header, plus 1 (a session gets its index row only when it ends).
  Without the index the warning has no number.
- The warning counts as one of the at most 15 lines. A full summary drops its last lines before the file line, and the
  file line says how many (`+N dòng chỉ có trong file`).
- It is checked on every run, also when the stored summary is reused, and is never written to the morning file.

## `just morning`: the Workflow runs of the week

The Team seat prints how many multi-agent Workflow runs the ISO week has had so far, next to `agent.workflows_per_week` of
`private/ops/plan/capacity.yaml` (ops#389). The morning file has the runs per day with their status.

```
Workflow: 1 lượt tuần này / trần 5 (gồm lượt anh yêu cầu và ultracode; wf_*.json)
```

- It takes no line of its own: it joins the `1. Lịch` line, or the shortest line when that one would pass 170
  characters. Only when no line has room does it get its own.
- Source: `~/.claude/projects/<project>/<session>/workflows/wf_*.json`, one file per run. Claude Code writes the file
  when the run ends, so a run still going is not counted yet. Killed and failed runs count.
- Week: Monday 00:00 to Sunday 24:00, Asia/Ho_Chi_Minh, by the start of the run: `startTime` in the file, else its
  `timestamp` (the end of the run), else the mtime of the file.
- The limit leaves out runs Nghiep asked for and runs under ultracode. The files do not show that, so the line gives the
  total and says what it includes. A total above the limit is a reason to look, not proof that the limit was passed.
- Only this workspace counts: the root, its worktrees and its subfolders. For a project folder that could also be a
  sibling (`<root>-x`), the `cwd` of the session decides.
- A missing folder, an unreadable file or a session that cannot be placed gives `n/a (<reason>)`, never a number that is
  too low. A file last modified before the week is not opened. A missing limit prints `trần n/a (<reason>)`.
- Only the start time and the status are kept. Prompts, scripts and results are never printed or stored.

## The seat of `just morning` and `just slots`

`detect_seat` of `_morninglib.py` decides for both tools, first match wins. The header names the source in brackets:

1. `--seat`.
2. `CLAUDE_CODE_ENTRYPOINT=claude-desktop`: the Pro seat. `claude auth status` is not called, because it answers for
   the CLI login of the machine, not for the Desktop session (ecosys#207).
3. Any other entrypoint: `claude auth status`, `subscriptionType` `team` = Team seat, anything else or an error = Pro.

## `just day`: write the day's list

`.tmp-session/VIEC-HOM-NAY.md` is shared by the CC Team session and the Pro session. Once the list exists, every
session writes it only with this command, never with a whole-file edit. A whole-file edit can drop a line the other
session wrote a moment before.

```
just day team "PR #12 opened"            # - 09:05 PR #12 opened        (TEAM block)
just day pro "✅ post shared — <link>"    # - ✅ 09:05 post shared — <link> (PRO block)
just day decisions "approve post 3"      # - 09:05 approve post 3       (Nghiep's decisions)
```

- Blocks: `pro` (between `<!-- PRO:BEGIN -->` and `<!-- PRO:END -->`), `team` (`<!-- TEAM:BEGIN -->` ...
  `<!-- TEAM:END -->`) and `decisions` (`## Nghiep's decisions` up to the next heading). Without markers, `pro` and
  `team` fall back to the `## CC Pro` and `## CC Team` headings.
- The line goes after the last non-blank line of the block. The time is `HH:MM` from the clock in Asia/Ho_Chi_Minh;
  there is no time argument. A leading status mark (✅ 🔄 ⏳ ⛔ 🙋) goes before the time, as in the template.
- Lock: an exclusive `flock` on the sibling `.tmp-session/.VIEC-HOM-NAY.md.lock`. Inside the lock the tool re-reads
  the list, inserts the line and swaps the file in with `os.replace`. No other line changes, the file mode is kept.
- A missing block exits 1 with a message and leaves the file as it was. `--create` adds the block before
  `## Phiên sau bắt đầu từ` (or at the end). A missing list exits 1: create it first (skill `session`).
- The list defaults to the workspace that holds the checkout, so a run from a lane worktree writes the root list.
  `--file PATH` writes another list (tests, another date). A header date that is not today prints a warning.
- To change a line (an item goes from 🔄 to ✅), append a new line; the newest line of an item is its state.

## `just slots`: today's fixed slots after a restart

Scheduled prompts are lost when a session restarts. Run `just slots` once and set a reminder for each slot still
ahead. It reads the plan files, so the session does not.

```
just slots                     # the seat of this session; one line per slot, sorted by time
just slots --seat all          # both sessions
just slots --cron              # `minute hour[,hour] day month *  prompt`, one line per reminder to set
just slots --due               # only the slots from 20 min ago to 10 min ahead, or `không có mốc`
just slots --date 2026-03-04   # another day
```

- Line: `HH:MM  owner  what  (source)`. A slot already past ends with `[đã qua]`. The tool creates no reminder
  and writes no file.
- A post that is already logged ends with `[đã đăng]`, and `--cron` and `--due` leave it out. The log is the path under
  `post_log:` in the private `slots.yaml` (relative to the workspace root), a Markdown table `| Date | Space | Post |
  Link | ... |`. A row counts when it has the date, the post id (`p01 ...`, `w3-b01 ...` or `W3 Board 01 ...`), the
  first word of the channel and a link. A `LinkedIn + Facebook` row needs both log rows. Without `post_log` nothing is
  marked; a declared log that is missing or unreadable prints one `n/a` line and marks nothing.
- `--cron` merges the slots of one owner and minute, so a session sets about 3 reminders instead of 10 (each new
  reminder prints the whole list again, ecosys#184). A line with several hours is one recurring reminder whose prompt
  runs `just slots --due` with the seat and the date; a line with one hour is a one-shot. Day and month are fixed, so
  a recurring line has no later run that year; if the scheduler runs it once more when it expires, the date in the
  prompt gives `không có mốc`. `--due` looks further back than ahead because a recurring reminder can run late.
- Owner: the daily-start step of the slot, through `SKIPS`, `plan()` and `does()` of `_morninglib.py`. A step no seat
  runs today (the Saturday/Sunday skips) gives no slot; one line counts them.
- Sources, each optional (a missing file or a parse error prints one `n/a <source>` line):
  - posting schedules (step 13: CC Team has the pack ready by the first post, Pro posts each row): the repost
    schedule `private/ops/teaching/repost/schedule.md`, every path under `schedules:` in the private
    `private/ops/plan/slots.yaml`, and `--schedule PATH`. Each is a Markdown table `| Ngày | Thứ | Giờ | Kênh | Bài |
    ... |` with `DD/MM` dates; `CHƯA DUYỆT` in an `Approved` column marks the row as held;
  - `private/ops/plan/sessions.yaml`: today's Claude Code window (rows with a `status` are skipped);
  - lab-to-prod (step 8 and 11): `post_time` in `publish/config.yaml` (personal Facebook share, Pro), the
    `## Wed 04 Mar, 08:30` headings of `content/<ISO week>/x-schedule.md` (X, Pro), `short_publish_at` of the posts of
    this and last week (CC Team) and the cron lines of `.github/workflows/youtube-upload.yml` (UTC, shown in VN time);
  - the motion-studio work dir (`--work-dir`, else `$MOTION_STUDIO_WORK_DIR`, else
    `~/.cache/nghiep-motion-studio/work`): `publish_at` of every `*.staged.json` item and every YouTube file of
    `upload.json`, grouped by minute (video live check, CC Team);
  - fixed rules that live only in skill text (`FIXED` in `_slotslib.py`, each naming its skill section): the 08:45
    API-channel check on a day with a lab-to-prod post, and the 12:30 and 21:00 approval batches (CC Team asks, Pro
    has its drafts in the batch file).
