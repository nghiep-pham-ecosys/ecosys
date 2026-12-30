---
name: daily-start
description: The daily ritual of the main session (the CC Team session on the Team seat; Chrome and Gmail steps go to the Pro session) in the nghiep-pham-ecosys workspace. On "bắt đầu ngày làm việc" (or "start the day", "báo cáo sáng") it builds the morning report (calendar, job e-mails, board, jobs check, day-job progress, industry news), makes sure today's lessons are in the study book, and proposes the day's checklist. On "chốt ngày" it writes the daily score. Use it every working morning in the main session, when Nghiep asks for today's lesson, or at the end of the day. It does not cover the session start and end rituals (session), the Sunday review (weekly-review), or the job pipeline rules (jobs).
---

# daily-start

The main session runs the morning ritual; Claude Chat is the fallback (`docs/runbooks/main-session.md`).
Answer in Vietnamese.
`just morning` finds the seat itself (a Claude Desktop session = Pro, else `claude auth status`; runbook, "Account
check"): on the Team seat the personal Gmail is out of reach.
**One owner per step** (ecosys#193; Nghiep, 2026-12-15: personal mail and personal web accounts never go through
the Team seat). Each step has one owner, or one owner per part of a split step:

| Step | CC Team | Pro |
|---|---|---|
| 1 Lịch, 3 Board, 4 Jobs, 5 Day job, 7 Bài học, 11 Video | the whole step | – |
| 2 Mail tuyển dụng | writes `applications.yaml` from Pro's report | the whole step |
| 6 Tin ngành, 12 Bình luận LinkedIn ra ngoài | – | the whole step |
| 8 Bài đăng (split) | API channels: `post_status` check, 08:45 dispatch | X post, reply and record; personal Facebook share |
| 9 Bình luận (split) | YouTube and the Facebook Page (`comments.yml`) | LinkedIn and X |
| 10 Trang theo dõi | commits `stamps.yaml`; writes the interview prep source | rebuilds and publishes the pages |
| 13 Cộng đồng lớp học (split) | builds the posting pack | posts from the pack, appends community-log rows |
| 14 Bài cộng đồng YouTube (split) | drafts the posts in the weekly video batch | posts the approved ones |
| Approval batches 12:30 and 21:00 | asks Nghiep once, in the CC Team chat | writes its drafts into the batch file |
| §3 Close of day | writes the score, runs the end ritual | asks the study check |
| Reminder reset after a restart (not a step) | resets the CC Team reminders (ecosys#196) | resets its own session's reminders |

`just morning` prints only the owner's sections on each seat, from its skip table `SKIPS`. The rest gets one line
(`Ghế Team: … = phiên Pro`, `Ghế Pro: … = CC Team`) and a line in the handover, with no call and no retry. The
standing daily jobs table in `private/ops/automations.md` has an `owner` column (`team` or `pro`, one row per part of
a split step, `-` in the `daily-start` cell for a job that is not a morning step); session-start-check warns when a
row has no single owner or disagrees with `SKIPS`. A header that says "coi như Pro" in the CC Team session means the
seat check failed: run `just morning --seat team`.
Every line of the report comes from a live call in this turn, or is labelled *unverified*.

## 0. Open the session number first

"Bắt đầu ngày làm việc" also starts the day's session: one working day = one `S<n>` (Nghiep, 2026-11-25). Before
the report, take the next number from `private/ops/sessions/README.md` (`session`, "Session number and handover"),
and put it in the header of the day's list and the inbox start line. The hook `session-title` then names each
untitled session `DD/MM/YYYY_S<n>` (`_pro` on the Pro seat) at its next prompt: never ask Nghiep to name it. A later "bắt đầu session mới" on the same day continues that number; it never opens a second one.

**The CC Team session opens the day; the Pro session waits for it** (ecosys#235). When Nghiep says "bắt đầu ngày làm
việc" in the Pro session and the header of the day's list is not today's (the hook `session-title` and the first line
of `just morning` say so), the Pro session works in this order:

1. Message the CC Team session to open the day. If none is running or it cannot be reached, ask Nghiep to open it.
2. Wait until the header of `.tmp-session/VIEC-HOM-NAY.md` has today's date and `S<n>`. Never open the list itself.
3. Set its own title (next paragraph).
4. Only then gather: `just morning`, the connector calls and the Chrome steps.

**The Pro session names itself** (Nghiep, 2026-12-25). On 25/12 its session kept the title Claude Desktop had made, and
the hook leaves a titled session alone. As soon as the day's list has today's `S<n>`, the Pro session loads the tool with
ToolSearch `select:mcp__ccd_session_mgmt__set_session_title` and calls it once with `session_id` `self` and the title
`DD/MM/YYYY_S<n>_pro`. Skip the call when the title is already right or when Nghiep chose it himself (the app then asks
him first).

## 1. Morning report ("bắt đầu ngày làm việc")

**Shape (review 2026-W48).** Nghiep reads three lines: **cần duyệt** (the batched list, or "không có") · **hạn gần**
(within 48 h) · **bài học hôm nay** (the study-book sections). Everything else is gathered and handled, written to
`.tmp-session/morning-YYYY-MM-DD.md`, and shown only when it needs him. On Saturday and Sunday sections 2, 5, 6,
8, 9 and 12 below are skipped (job mail, day job, news, posts, comments, outbound comments); `just morning` applies
the skip and prints it. **Hạn gần** comes from its `Hạn gần` line (`private/ops/learn/deadlines.py --days 14`).

**Approval windows.** Questions for Nghiep go out as one batched AskUserQuestion call (2–4 options each, the
recommended option first; Nghiep, 2026-12-15) at **12:30** and one at **21:00**, asked once, in the CC Team chat.
The Pro session only writes its drafts into the batch file. Never ask
during a study block on the calendar. Work that already has a rule (posts on the approved schedule, YouTube retries,
merging green routine PRs, study-book lessons) runs and only reports its result.

**Token budget** (Nghiep, 2026-12-15). One gather pass: `just morning` for every local fact (at most 15 lines; a
rerun on the same day and seat within 4 h reuses its file, `--fresh` gathers again; its `phiên:` line names the
section steps the session still runs itself), the connector calls in parallel with it. Read large files with `grep` or `head`, never whole. Do not re-read a file, message or page already
read this turn. A research answer is written once (machine notes or memory) and reused, not researched again. A
step that already has a rule, hook or approved plan runs and reports; it is not asked again.
Browser, mail and posting steps follow [`references/chrome-recipes.md`](references/chrome-recipes.md): read it once, before
the first Chrome step of the day, and add a recipe there when a step took more than two tries.

**Start with `just morning`** (ecosys#176), in parallel with the connector calls its `kết nối:` line names (and, on
the Pro seat, the Chrome steps its `Chrome:` line names). It writes the local detail to
`.tmp-session/morning-YYYY-MM-DD.md` and keeps any text below its block, so add the connector results there, except
section 5 (day job), which stays in the session chat only and is never written to any file. A
line that says `n/a` names the missing tool or file: run that source by hand or report it as *unverified*. Then write
one short block per section, in this order:

1. **Lịch hôm nay.** [CC Team] `notion-calendar-list-events` (`notion-ecosys`, today 00:00–24:00, Asia/Ho_Chi_Minh), or the
   Google Calendar connector. Fixed blocks with times; the next free window for Claude Code work (the planned window
   is the `1. Lịch` line of `just morning`, from `sessions.yaml`). The Pro session makes no calendar call.
2. **Mail tuyển dụng.** [Pro; CC Team writes `applications.yaml` from its report] One combined Gmail query, `newer_than:1d` (Monday: `newer_than:3d`), covers
   job mail, comment notifications (step 9) and newsletters (step 6): the Gmail recipe in chrome-recipes. Minimal view;
   open only a thread that needs an answer. Exclude bot senders from the job mail, follow `pageToken` until no page is
   left, and rescan only the job mail at the start of the job-search block.
   Security alerts are filtered by the connector: say so instead of reporting none.
   For each reply: which application (by `#id` from `private/ops/jobs/applications.yaml`), what it asks, the proposed
   stage change. A stage change needs Nghiep's yes (`jobs`). Gmail not connected on this account → say so and skip.
3. **Board.** [CC Team] The `3.` lines of `just morning`: repos (`ws-status --ci`), PRs merged since yesterday, board items
   `In progress` and due within 7 days.
4. **Jobs.** [CC Team] The `4.` line of `just morning`: 30-day closure proposals, follow-ups, interview prep within 48 h.
5. **Day job (read-only).** [CC Team] The work block from the calendar, then the trackers through the Linear and Jira
   connectors: items assigned to Nghiep or updated in the last day, grouped as done / in progress / in review /
   blocked, one line each. Report in the session chat only: never write it to a file, commit, issue, Notion or the inbox
   (root `CLAUDE.md`). Hook `mail-guard` blocks writes. No connector on this account → say so and skip.
6. **Tin ngành.** [Pro] Two or three items from the newsletters and alerts of the step 2 query (open at most those), plus
   the useful posts of the Messenger channel "AI Updates" since the last working morning (Nghiep, 2026-12-26; the
   "Messages" recipe). One line each with the link; "không có tin mới" when there is none. No mail access → read the
   channel only. Check a claim at its source before a post uses it.
7. **Bài học hôm nay.** [CC Team] The `7.` line of `just morning` (`check_sohoc.py --days 2`, `check_listening.py`). Missing →
   write it now (§2), and record the slip as a lesson (the lessons were due at the evening close and the Sunday
   review, ecosys#167).
8. **Bài đăng.** [split: CC Team the API channels; Pro X and the personal Facebook share] The `8.` line of `just morning` (lab-to-prod `tools/post_status.py --days <N> --fetch`,
   lab-to-prod#113; N = the days of the week so far, Monday 1 to Sunday 7, at least 3, so a missed day earlier in the
   week still shows) names each approved post with no record on a channel; its file section gives the record or
   dispatch step. GitHub cron runs late or not at all (lab-to-prod#32), so an API channel still missing
   at 08:45 is dispatched without asking (Nghiep, 2026-12-15: the merged weekly content PR is the approval) and the
   run and post link are reported: `gh workflow run publish.yml -R <org>/lab-to-prod -f event=daily`. A dispatch
   skips every channel already in `published.json`, so it never posts twice.
   X (`x_manual`) is posted by the Pro session through Claude in Chrome, not by Claude Chat (Nghiep, 2026-11-24).
   The text, image and alt text come from the merged `x-schedule.md`, which Nghiep approved in the weekly content PR.
   The blog note that the X reply links to is built on the day the weekly content PR merges, so its link works when
   the posts are scheduled (Nghiep, 2026-12-21).
   Steps, from the lab-to-prod root: `python tools/state_sync.py pull`, `python -m publish.record_manual check --key <date> --channel x`, the list of
   scheduled posts on X and a search of the live profile (scheduled or live: do not post again, only reply); post
   with the image and alt text; reply with the blog link once the note URL returns 200; then `record` the post and
   the reply (key `<date>:reply`) and `python tools/state_sync.py push published.json`.
   Personal Facebook: every day the Pro session shares the day's Facebook Page post to Nghiep's personal profile
   through Claude in Chrome (Nghiep, 2026-11-25). Open the Page post URL from the `facebook` entry of
   `published.json`, check the share dialog shows his own name, Feed and Public, and press "Share now" with no added
   text. Check the profile timeline first so a day is never shared twice. No API and no record in `published.json`.
   Telegram stays skipped until its token is set: report it as "not configured", not as a missed post.
9. **Bình luận.** [split: CC Team YouTube and the Facebook Page; Pro LinkedIn and X] Find new comments on the posts of the last 7 days, draft replies, and post them after one
   approval for the whole batch (Nghiep, 2026-11-27). Each reply speaks for Nghiep, so it needs his yes (ADR 0003).
   - Find (Pro): the comment notifications (LinkedIn, X, Facebook, YouTube) of the step 2 query. Mail only says which
     post has something new; read the thread at the source.
   - YouTube and the Facebook Page (CC Team): run the lab-to-prod `comments.yml` workflow with `mode=list`. After the yes,
     run it with `mode=reply` and the approved replies (lab-to-prod#61). A Facebook reply needs the
     `pages_manage_engagement` scope on the Page token. Until lab-to-prod#127 ships, the Pro session reads the comment text
     in YouTube Studio and on the Page for CC Team.
   - LinkedIn and X (Pro): open only the posts that have new comments in Claude in Chrome, read the whole thread (sort
     LinkedIn by "Most recent"), and reply under the right comment.
   - Draft in English and in Nghiep's voice. Use only facts from the post, the blog note and his earlier replies.
     Never promise a date or a feature he has not stated. A YouTube or Facebook reply never names or quotes the
     commenter (its text is public in the lab-to-prod run log). Skip spam and sales pitches, and list them as skipped.
   - Report each comment in one line: who, the post, the gist, and the draft reply. Ask one question: post all?
10. **Trang theo dõi.** [Pro; CC Team commits `stamps.yaml`] Run `python3 private/ops/pages/stale.py` (README there). Rebuild and republish only a page it
   marks RESYNC (Nghiep, 2026-12-21); an OK page is left alone. Update the hand-written text of a repo in the project
   map when it shipped something since the last rebuild. Give the link of each republished page in the report. The
   Pro session runs the page's `gen.py` and publishes with `publish_files`; never read the study book, the TA
   documents or the generated JSON, and never rewrite the HTML (`private/ops/pages/README.md`, token rule).
   An edited interview prep sheet is sent to Nghiep as HTML with `SendUserFile` in the same turn as the edit
   (Nghiep, 2026-12-21).

11. **Video hằng ngày.** [CC Team] Every working day has three long videos (English lesson, project explainer, specialty
   explainer), each with Shorts. Nghiep approves them once for the whole week (2026-12-17): the batch, its dates and the
   rules that make each video different are in `docs/runbooks/youtube-channel.md`, "The weekly batch". Never ask day by
   day; only a video whose facts or opinion changed after his yes goes into the next batch. The `11.` line of
   `just morning` lists jobs waiting for a finish-upload or a cleanup (`just pending-cleanup`). Check that today's videos are
   uploaded and tomorrow's are rendered or running (`.tmp-session/VIEC-HOM-NAY.md`, block CC Team). Also check
   the last `youtube-upload` run and that no earlier day is missing a video. Report one line: today's lane state,
   the upload queue, and any missed day. Then check the descriptions of every video and Short uploaded since the last
   report (the `upload.json` of each job, and the staged manifest when it still exists): a long video needs the
   template parts (hook, "In this video", "Tiếng Việt", Links or Sources, Credits; `docs/runbooks/youtube-channel.md`
   §4), a Short a real title (not "Intro"/"Recap") and a "Full video" line. A thin one goes into a youtube-metadata
   batch the same day (Nghiep, 2026-12-15, after the 13/12 set went up with title and chapters only).
12. **Bình luận LinkedIn ra ngoài.** [Pro] Find up to 20 posts from the last 48 h by well-known accounts in the same topics
   (agents and evals, cloud, simulation, physical AI) and draft one comment each, using only facts from Nghiep's
   own posts and projects. Look at his own Comments page before drafting. Each comment speaks for him (ADR 0003): the
   drafts join the 12:30 batch, and after his yes the Pro session posts them (LinkedIn recipes). Never post a comment
   that claims something he has not said.
13. **Cộng đồng lớp học.** [split: CC Team builds the pack; Pro posts from it] The class community spaces and their posting schedule are listed in
   `private/ops/teaching/community-log.md`. The CC Team session builds the day's posting pack
   (`teaching/postpack.py`) and Nghiep approves the pack once there (Nghiep, 2026-12-15). The Pro session reads only
   `packs/<date>.md`, posts each block as it is (paste console first, typing as fallback), reports the links, and does
   not print posts back into the chat. Read the spaces for new replies only when a mail says there is one, plus one
   sweep of every space on Sunday (Nghiep, 2026-12-21). Draft one answer each and put the drafts in the 12:30 or 21:00
   batch; after his yes, post them in Claude in Chrome. Log each post, link, reply count and answer in that file with
   one appended row per post, without reading the file. Posting, reading the spaces and the log rows are the Pro
   part (they need Chrome); CC Team owns the pack, the approval and the report line: posts done / planned today, new
   replies, answers waiting.
   **Reposts outside the class** (Nghiep, 2026-12-17). The same pack may hold a `LinkedIn + Facebook` entry: one of his
   class posts rewritten for outsiders, in English for LinkedIn and Vietnamese for his personal Facebook, each with a
   first comment. Format, rhythm and limits: `private/ops/teaching/repost/README.md`. Post only an entry the pack shows
   as approved; "CHƯA DUYỆT" means stop and put it in the next batch. Steps: the "Reposts" recipe in
   [`references/chrome-recipes.md`](references/chrome-recipes.md). Append one log row per place.
14. **Bài cộng đồng YouTube.** [split: CC Team drafts; Pro posts] The week's community post drafts go into the weekly video batch and Nghiep approves
   them once with it (Nghiep, 2026-12-21; `docs/runbooks/youtube-channel.md`, "The weekly batch" and "Channel copy").
   One draft per working day: English first plus one Vietnamese line, at most 500 characters, about that day's video
   or the next scheduled one. It speaks for Nghiep (ADR 0003). CC Team writes the drafts into the batch. After the
   batch yes, the Pro session posts each one on its day in Claude in Chrome and reports the link. Never ask day by day.

Then propose the day's checklist (3–6 items, each with "xong khi") from the master plan, `sessions.yaml`, the board
and the inbox. Nghiep's answer goes under "Nghiep's decisions" in `.tmp-session/VIEC-HOM-NAY.md` (`session`, "The day's list").

**The Pro session compacts right after its report** (ecosys#184). A session cannot run `/compact` itself, so once its
results are in the morning file and its reminders are set, the last line of the report asks Nghiep to type it:
"Anh gõ `/compact` giúp em."

## 2. Lessons in the study book

- File: `private/ops/learn/so-hoc.md`, newest section on top, right under the speaking-method section.
- Heading: `## DD/MM (Thứ) — <block> HH:MM: <topic>`. The blocks and their day topics come from
  `private/ops/plan/routine.yaml` (`blocks`) and the calendar event descriptions.
- Follow the shape of the newest section of the same block (for example English morning: timetable, Anki words,
  script, model answer to learn by heart; course blocks: the week's module, worked example, edge cases, a short quiz).
- Material comes from real work where the block says so (the day's lab-to-prod post, a merged PR). Never post graded
  course code anywhere public.
- Write the next working day's lessons at the evening close, so the morning only checks them.
- After the lessons are written, rebuild the study-book page (`private/ops/pages/sohoc`) so each day has its tab.
- Commit `ops` changes through the normal flow (`ship`).

## 3. Close of day ("chốt ngày")

- Study check first (review 2026-W48): one question with buttons per study block of today (`blocks` in
  `private/ops/plan/routine.yaml`, no calendar call): xong / một nửa / bỏ. Turn the answers into hours (block
  length × 1, 0.5 or 0) and write them in the score line, so the Sunday review compares real study hours with the learn budget.
- Score: items done / items planned, by group (posts, job search, projects, study), with a percent.
- Append one line to `private/ops/learn/daily-score.md`; what was missed goes in that line too. Do not retell the day in
  `lesson-log.md`: only the lesson writer adds its "Soạn" line there.
- **Split** (Nghiep, 2026-12-16): the Pro session asks the study check and sends the answers with its Chrome and Gmail
  facts in one short message; CC Team writes the score and runs the session end ritual (`session`, End).

## 4. Limits

- Approval rules do not change: no e-mail, post, application or merge without Nghiep's own message (ADR 0003,
  ADR 0006 §1).
- On Saturday and Sunday agents may code (lanes, merges, renders); Nghiep's time is study and review only (Nghiep,
  2026-12-21).
- Nothing from this ritual goes into a public repo except public-safe text (`core` §2 rule 8).
