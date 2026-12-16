# Session log and memory block

Read this at the end of a session (`session` End step 4). Both files are in the private `ops` repo, so their
content may be in Vietnamese. Headings stay as below so tools and later sessions can find them.

## Session log

Path: `private/ops/sessions/YYYY-MM-DD-S<n>-nghiep-pham-ecosys.md` (Nghiep, 2026-11-18): the date, the session number and the
fixed workspace name, so sessions on one day, and day-job sessions in another workspace, never share a name. The
`<slug>` (2–4 lowercase words joined by hyphens) stays a short label in the index and the memory
block heading; it is not part of the file name. Add one line to `private/ops/sessions/README.md` (number, date, slug,
agent, title).
The number `S<n>` is the one in the day's list (`session`, "Session number and handover").

The log is the day's list (`session`, "The day's list") copied as it is. Add only what the list lacks:

- a decision Nghiep stated and nobody wrote down;
- `## State at end (checked)`: open PRs, red runs, dirty repos, with the command used. All clean → one line;
- `Limits:` plan-limit hits of the day with the account, if any (the Sunday review counts them);
- the next-session lines.

## Memory block

Prepend to `private/ops/memory.md`, newest first. **Prepend only.** Agents never trim, move or delete older blocks;
Nghiep archives them by hand.

```markdown
## S<n> · <YYYY-MM-DD> <slug> (<agent> — <where>): <short title>
**Decisions** — only what Nghiep said and later sessions need
**State at end** — what is not clean, with the date and time; the log link
**Next session starts with** — ordered list
**Notes** — only new facts that are not yet in a skill or a canonical doc
```

Rules:

- At most 5 lines with the heading. Results live in the log; do not repeat them here.
- Every state line comes from the end-of-session check (`session` End step 2), never from memory.
- A note that repeats in two or more blocks moves into the right skill or doc, then leaves the memory block.
- No secrets, tokens or credentials. Names of people and companies are allowed here (private repo), but never copied
  from here into a public file.
