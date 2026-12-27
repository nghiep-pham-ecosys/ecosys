# Runbook: the YouTube channel

How a video goes from a lesson file or a post to a public video on the channel, and how the channel copy stays
current. The video tools live in `projects/nghiep-motion-studio` (`just --list` there); the upload workflow lives in
`projects/lab-to-prod` (`.github/workflows/youtube-upload.yml`). Lanes build and stage videos. The orchestrator (the
CC Team session) dispatches runs, and the Pro session posts in Claude in Chrome. Approval rules do not change
(ADR 0003, ADR 0006 §1).

## The cycle at a glance

| Step | Command or place | Who | Done when |
|---|---|---|---|
| 1. Make | `just lesson`, `just explainer`, `just video` | lane | the job folder has the mp4, subtitles and Shorts |
| 2. Fact check | `<job>/.../factcheck.md` | lane drafts, Nghiep approves once a week | every claim line is ticked |
| 3. Gate | `just gate` | lane | `<name>.<lang>.gate.json` passes |
| 4. Stage | `motion-studio thumbnail`, then `just stage-upload` | lane | a draft release `yt-<job>-<lang>` holds `manifest.json` and the thumbnail |
| 5. Upload | `youtube-upload` workflow | cron, or a dispatch through the helper (§5) | the run summary lists the video ids |
| 6. Finish | `just finish-upload` | lane or orchestrator | `<job>/upload.json` is written, its live check says `passed`, and the job is cleaned |
| 7. Channel copy | community post, playlists, About | Pro session (posts), orchestrator (drafts) | the post is up; playlists and About match the series |

## The weekly batch

Three long videos per working day, approved once for the whole week (Nghiep, 2026-12-17). He is not asked day by day.

| When | What | Who |
|---|---|---|
| Thu to Sat | Scripts, fact checks, titles, descriptions and thumbnails of next week's videos, text only | lanes |
| Sat evening | One batch file in `.tmp-session/review/`: a summary table in Vietnamese, then one block per video, the week's community post drafts (§7), then the grouped questions | orchestrator |
| Sun, before the weekly review | Nghiep reads the batch and answers once | Nghiep |
| After his yes | Voice, render, gate, stage and upload, one day ahead of the publish date | lanes, orchestrator |

- The batch shows for each video: title, thumbnail, hook, what is real in it, the opinion it gives in his name, the claims
  that were hard to verify, and the date.
- His yes covers the texts in the batch. A claim found wrong later, or a changed opinion or title, goes back to him for that
  video only. The other videos continue.
- Monday's videos may render before his yes. They are staged only after it.
- A project video needs merged work. On a day without a lab-to-prod post, take an unused entry of `content/work.yaml`
  and name it in the batch.

### Make each video different

YouTube does not monetise content that looks made from a template, and viewers leave it too. So every video has:

- **the result first:** the first 15 seconds hold the question and the answer, with no greeting and no topic list;
- **one real thing:** code that runs on screen, a test output, a pull request or a run log of his own. An invented case is
  called an example;
- **one opinion** with its limit, taken from his posts or records, or confirmed by him in the batch;
- **a title people search for:** at most 60 characters, the search words first, no series prefix;
- **its own thumbnail:** two short lines that add to the title, readable at 168 px wide;
- **its own order:** start from a bug, a number, a wrong answer, a question or a picture. Two videos in a row do not share
  the same section names.

Check the click rate and the share still watching at 30 seconds at the weekly review, and change titles and thumbnails first.

## 1. Make

- **Lesson** (`just lesson <file>.lesson.md`): an English lesson as a two-person dialogue with an audio file and
  Shorts. Keep each line under about 80 characters and the script near 190–200 words for the 30-minute window.
- **Explainer** (`just explainer <post folder> --talk <file>.talk.md`): one post or study note as an 8–15 min video
  with code and chart cards. A narrated explainer starts its talk file with `Narrator: Nghiep | @host`: the cloned
  voice reads it and the host character's pose set is the inset. Project and specialty explainers are narrated.
- **Series** (`just video <topic>.topic.json`): one episode of a series from its topic file, in each language the
  topic names. The topic file also names the playlist and the gate window.
- A first run while the fact check is still open goes in three steps: `--until subtitles`, then `just gate`, then
  `--from shorts`. After any re-render, run the gate and `--from shorts` again.

## 2. Fact check

- The builder writes `factcheck.md` next to the scenes. One claim per line, with its source on the same line:
  `- [ ] <claim> - source: <link or file>`. A claim wrapped onto two lines counts as a claim without a source.
- After a narration edit that moves lines, rebuild the auto claims from a fresh `--build-only` draft.
- Nghiep approves the fact checks of the week in one batch (see "The weekly batch"). Before a claim is ticked, a read-only agent compares
  it and the narration with the cited source. A wrong line is fixed and re-rendered first.

## 3. Gate

`just gate <mp4> <scenes.json>` checks streams and duration, loudness, black frames, subtitle drift (`just drift`
first), the ticked fact check and variety.

- **Voice review** (wave 2, Nghiep, 2026-12-21): a tool reads the cloned-voice lines back with ASR and retakes each
  flagged line until it matches. Nghiep hears only the lines still wrong.

- **Topic window.** The default duration window is 10–20 min. A topic file may name another window (a lesson uses
  20–30 min). `stage-upload` refuses a gate run with non-default limits unless the topic file names that window.
- **Variety.** The gate fails a long static run, too few camera moves, stills that repeat the last jobs' stills,
  and stills at the same index as a recent job. Fix the scenes or the still choice; do not loosen a limit to pass.

## 4. Stage the upload

Draw the thumbnail from the script's `Thumbnail:` comment and look at it at 168 px wide too:
`motion-studio thumbnail --from <script.md> --out <job>/<name>.<lang>.thumb.png`. The three videos of a day use
different `--style` values.

`just stage-upload <mp4> --scenes <scenes.json> --publish-at <ISO time with offset> --shorts --topic <topic.json>
--thumbnail <png>` puts the mp4, its SRT and `manifest.json` on a draft release of lab-to-prod. Videos are uploaded private and go
public at `publish_at`. A long video without `--thumbnail` is refused (nghiep-motion-studio#167); `--no-thumbnail` is only
for a video that needs none.

- **Description.** Take it from the channel template, filled from the channel copy drafts: English first, then a
  short Vietnamese paragraph, then the post link and the merged-work links. Pass it with `--description-file`.
- **No AI label** (Nghiep, 2026-12-23): no "Made with AI" text in the title, description or tags, no AI chip or
  spoken AI line in the video, and YouTube's "AI use" setting off (`synthetic_media: false`, nghiep-motion-studio#145,
  lab-to-prod#128). YouTube Help "Disclosing use of GenAI content" (answer 14328491, read 2026-12-23) lists cloning
  one's own voice for voice overs and non-realistic animation under content creators don't have to disclose. AI-generated
  music must still be disclosed: a video with it sets `synthetic_media: true`.
- **Playlist.** `--playlist "<exact title>"` or the topic file's preset. Run the python module directly when the
  title has spaces (the just recipe splits it).
- **Daily limit.** The channel refuses uploads after about ten in one day. Count today's videos and Shorts first and
  give the rest tomorrow's publish times.

## 5. Upload (youtube-upload)

- The workflow runs daily at 08:07 and 12:37 UTC (15:07 and 19:37 VN; crons in `youtube-upload.yml`) and drains the queue of staged drafts, oldest first. When a daily limit is
  used up it stops, lists what is left, and ends green; the next day continues.
- GitHub may start the cron late or not at all (lab-to-prod#32). If today's batch is still staged in the morning,
  dispatch it through lab-to-prod's helper (skill `ship` §7), from `projects/lab-to-prod`:
  `uv run --with-requirements tools/requirements.txt python -m publish.youtube_dispatch --tag <tag> --live --go`.
  It refuses while another run of the concurrency group is queued or in progress (a second pending run cancels
  the first) and when today's uploads plus the batch pass the daily limit, then watches the run to its end.
  Hook `shell-guard` blocks a raw `gh workflow run youtube-upload`.
- **Playlist 409.** The first playlist insert after a new playlist is created can answer HTTP 409 ("The operation was
  aborted"); the video is up but the run says "Complete: no". Re-run the same tag once: finished items are kept, so
  nothing is uploaded twice (fix in lab-to-prod#81).
- **Live check.** At the end of a live run the workflow reads every item of the batch back from YouTube and compares it
  with the manifest. The outcome is `live_check` in `result.json` and in the run summary. A failed check turns the run red
  although the videos are up, so read the result before a new dispatch.
- **A whole day at once.** `just upload-day <YYYY-MM-DD>` in nghiep-motion-studio dispatches each staged job of the date
  that is not up yet, one after the other, and runs steps 5 and 6. `--dry-run` prints the plan.

## 6. Finish the upload

`just finish-upload <job>.<lang>.staged.json` reads the run's result (a tag run's `result.json`, or the batch's entry in
a queue run's artifact), writes `<job>/upload.json` and cleans the job once every video is up. Pass `--run <id>` when
the newest live run is not the one that uploaded the batch. Run it right after an upload is confirmed; never clean a
job whose upload is not confirmed.

It also prints the live check of the batch and copies it to `live_check.<tag>` in `upload.json`:

- `passed`: done.
- `waiting`, `not_checked` or missing: run `finish-upload` again after the next live run.
- `failed` (exit 3): the upload is recorded, but an item on YouTube is wrong. Correct it on YouTube (`youtube-metadata`, or
  Studio), then run `finish-upload` again after the next live run. Never stage the batch again: its videos would go up twice.

A batch is done only when its live check says `passed`.

## 7. Channel copy

- **Community posts** (skill `daily-start` §14): one draft per working day, English first plus one Vietnamese line,
  at most 500 characters, about that day's video or the next scheduled one. The week's drafts go into the weekly
  batch, and Nghiep approves them once with the videos (Nghiep, 2026-12-21). After that yes the Pro session posts
  each one on its day in Claude in Chrome.
- **Weekly** (skill `weekly-review`): when a series starts or ends, check the playlist descriptions and the channel
  About against the series list, and draft the changes for Nghiep's yes.
- **Never rename a playlist in Studio.** The uploader finds a playlist by its exact title and creates a new one when
  none matches. To retitle one, change the topic file and the playlist in the same step, with Nghiep's yes.
- The drafts come from the channel copy drafts in the private ops repo; public files never copy them.

## GPU and memory rules

- One GPU job at a time on the laptop: a render, TTS, a whisper run or an image run. The lane queue allows one heavy
  lane and two light lanes. Check `free -m` for at least 4 GB before a render, and pause other heavy jobs.
- NVENC is paused until it is re-tested after the December host crash: render with libx264 (`--jobs 3`), not
  `--encoder nvenc`. No GPU browser or OpenGL app in WSL while a GPU job runs.
- Long image runs (the SDXL image library, the pose sets) go in short rounds, with the laptop plugged in.
- Wait on a detached render with a marker line in its log (`echo EXIT $?`), never with `pgrep -f`.
