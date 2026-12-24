#!/usr/bin/env python3
"""clock-guard: PreToolUse hook for Write, Edit, MultiEdit and Bash.

Lesson "Read the clock before writing a time" (seen four times): done-lines in
the day's list got an hh:mm estimated from how much work seemed done, later
than the clock.

Blocks a done-line time (`✅ hh:mm` or `[x] hh:mm`) later than the current
local time (Asia/Ho_Chi_Minh) by more than 2 minutes, written to the day's
list (`VIEC-HOM-NAY*.md`), a checklist in `.tmp-session/` (`checklist*.md`) or
a weekly review (`reviews/*.md` in `private/ops` or in a lane worktree):

- Write: the lines of the new content that the file on disk does not
  already hold (a morning rewrite keeps yesterday's evening lines); Edit and
  MultiEdit: the lines of new_string that old_string does not already hold.
- Bash: any command whose text names `VIEC-HOM-NAY` (heredocs, `>>`, python
  writing the file); every done-line time in the text is checked.

A placeholder with the tens of the minutes (`18:2x`) counts from its first
minute (18:20); `18:xx` and `hh:xx` pass. A time more than 12 h ahead is read
as yesterday (a session that runs past midnight). Planned times on other lines
(`⏳ 14:00`) are not checked. In a review, a line that names another date
(`dd/mm` or `yyyy-mm-dd`) and not today's is not checked either.

`CLOCK_GUARD_NOW="[YYYY-MM-DD ]HH:MM"` sets the clock (tests). Bad input blocks; an internal
error allows the call with a note on stderr.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import _guardlib as g  # noqa: E402

NAME = "clock-guard"
TZ_NAME = "Asia/Ho_Chi_Minh"
SLACK_MIN = 2
AHEAD_MAX_MIN = 12 * 60
DONE_RE = re.compile(r"(?:✅|\[[xX]\])\s*([0-9]{1,2}):([0-9]{2}|[0-5][xX])(?![0-9A-Za-z])")
LIST_RE = re.compile(r"^VIEC-HOM-NAY.*\.md$")
CHECKLIST_RE = re.compile(r"^checklist.*\.md$")
REVIEW_RE = re.compile(r"/(?:private/ops|\.tmp-session/wt/[^/]+)/reviews/[^/]+\.md$")
DATE_RE = re.compile(r"(?<![\d/-])(?:\d{4}-(?P<m1>\d{2})-(?P<d1>\d{2})|(?P<d2>\d{2})/(?P<m2>\d{2}))(?!\d)")
MAX_FILE = 4 << 20


def local_now() -> dt.datetime:
    try:
        from zoneinfo import ZoneInfo
        now = dt.datetime.now(ZoneInfo(TZ_NAME))
    except Exception:  # noqa: BLE001 - no tzdata: Vietnam has no DST, UTC+7 is exact
        now = dt.datetime.now(dt.timezone(dt.timedelta(hours=7)))
    fixed = os.environ.get("CLOCK_GUARD_NOW")
    if fixed:
        day, _, clock = fixed.rpartition(" ")
        h, m = clock.split(":")
        now = now.replace(hour=int(h), minute=int(m))
        if day:
            d = dt.date.fromisoformat(day)
            now = now.replace(year=d.year, month=d.month, day=d.day)
    return now


def is_list_file(path: str) -> bool:
    name = os.path.basename(path)
    if LIST_RE.match(name):
        return True
    return bool(CHECKLIST_RE.match(name)) and f"{os.sep}.tmp-session{os.sep}" in path


def is_review_file(path: str) -> bool:
    return bool(REVIEW_RE.search(path))


def about_another_date(line: str, today: dt.date) -> bool:
    """The line names a date (dd/mm or yyyy-mm-dd) and none of its dates is today."""
    dates = set()
    for m in DATE_RE.finditer(line):
        month, day = int(m["m1"] or m["m2"]), int(m["d1"] or m["d2"])
        if 1 <= month <= 12 and 1 <= day <= 31:
            dates.add((month, day))
    return bool(dates) and (today.month, today.day) not in dates


def drop_other_dates(text: str) -> str:
    today = local_now().date()
    return "\n".join(line for line in text.splitlines() if not about_another_date(line, today))


def future_time(text: str):
    """The first done-line time ahead of the clock, as (that time, the clock), else None."""
    clock = local_now()
    now, shown = clock.hour * 60 + clock.minute, clock.strftime("%H:%M")
    for m in DONE_RE.finditer(text):
        # `18:2x` counts from its first minute, 18:20.
        h, mi = int(m.group(1)), int(m.group(2).lower().replace("x", "0"))
        if h > 23 or mi > 59:
            continue
        ahead = (h * 60 + mi - now) % (24 * 60)
        if SLACK_MIN < ahead <= AHEAD_MAX_MIN:
            return f"{m.group(1)}:{m.group(2)}", shown
    return None


def message(found, review: bool = False) -> str:
    t, now = found
    other_day = "; if the line is about another day, put its date (dd/mm) on the line" if review else ""
    return (f"the done-line time {t} is later than the clock ({now} {TZ_NAME}); an estimated time drifts. Read the "
            f"clock: `date '+%H:%M'` right before writing, or `$(date +%H:%M)` inside the command; a placeholder "
            f"passes only when it is not ahead of the clock, such as {now[:-1]}x{other_day} "
            f"(lesson: Read the clock before writing a time)")


def read_existing(path: str) -> str:
    """The file on disk, so a rewrite that keeps yesterday's evening lines checks only the new ones."""
    try:
        if os.path.getsize(path) > MAX_FILE:
            return ""
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def new_lines(old: str, new: str) -> str:
    seen = set(old.splitlines())
    return "\n".join(line for line in new.splitlines() if line not in seen)


def check(payload):
    tool = payload.get("tool_name")
    ti = payload.get("tool_input") or {}
    if tool == "Bash":
        command = ti.get("command") or ""
        if "VIEC-HOM-NAY" not in command:
            return None, []
        found = future_time(command)
        return (message(found) if found else None), []
    if tool not in ("Write", "Edit", "MultiEdit"):
        return None, []
    path = ti.get("file_path")
    if not isinstance(path, str):
        return None, []
    full = g.expand_path(path, g.payload_cwd(payload), g.project_dir(payload))
    review = is_review_file(full)
    if not review and not is_list_file(path):
        return None, []
    if tool == "Write":
        text = new_lines(read_existing(full), ti.get("content") or "")
    elif tool == "Edit":
        text = new_lines(ti.get("old_string") or "", ti.get("new_string") or "")
    else:
        text = "\n".join(new_lines(e.get("old_string") or "", e.get("new_string") or "")
                         for e in ti.get("edits") or [] if isinstance(e, dict))
    found = future_time(drop_other_dates(text) if review else text)
    return (message(found, review) if found else None), []


if __name__ == "__main__":
    g.run_open_guard(NAME, check)
