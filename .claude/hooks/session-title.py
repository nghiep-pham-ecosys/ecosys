#!/usr/bin/env python3
"""session-title: UserPromptSubmit hook (ecosys#208, ecosys#235).

Names the session `DD/MM/YYYY_S<n>` from the header of the day's list (`.tmp-session/VIEC-HOM-NAY.md` at the workspace
root, for example `# Việc hôm nay · T5 24/12/2026 · S43`), so nobody types /rename. A Claude Desktop session
(`CLAUDE_CODE_ENTRYPOINT` = `claude-desktop`) gets the suffix `_pro`.

It sets a title only when the header date is today in Asia/Ho_Chi_Minh and the input has no `session_title`. That field
is there only for a title set by --name, /rename or a hook, so a title someone chose is never replaced and a session
resumed on a later day keeps its old one. The first prompt of the day may come before the new list exists: the hook is
silent then, and the next prompt sets the title.

Second job: when the prompt contains "bắt đầu ngày làm việc" (any case, with or without diacritics) and the list is
missing or not dated today, it adds one `additionalContext` line: whose S<n> the list still has, the next S<n> (from
`private/ops/sessions/README.md`) and the first step of this seat. A session that already has a title gets it too.

It never blocks and always exits 0: for any other prompt a missing, old or malformed list is silent, and so is bad input
(an internal error leaves one line on stderr). Stdlib only (the hook-tests CI job has no PyYAML).
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
import unicodedata

NAME = "session-title"
LIST_REL = os.path.join(".tmp-session", "VIEC-HOM-NAY.md")
MARKERS = (os.path.join(".tmp-session", "wt"), os.path.join(".claude", "worktrees"))
HEADER_RE = re.compile(r"^#\s.*?\b([0-9]{2}/[0-9]{2}/[0-9]{4})\s*·\s*(S[0-9]+)\b")
DATE_RE = re.compile(r"^#\s.*?([0-9]{2}/[0-9]{2}/[0-9]{4})")
NUMBER_RE = re.compile(r"^#\s.*?·\s*S([0-9]+)\b")
INDEX_REL = os.path.join("private", "ops", "sessions", "README.md")
INDEX_ROW_RE = re.compile(r"^\|\s*S([0-9]+)\s*\|", re.M)  # a row of the session index: `| S9 | 2026-03-02 | ...`
START_PHRASE = "bat dau ngay lam viec"  # "bắt đầu ngày làm việc" after plain()
FIRST_STEP = {
    "team": "This is the CC Team session: open the new day's list with today's date and session number before anything "
            "else, then run `just morning`.",
    "pro": "This is the Pro session: do not open the list and gather nothing yet. First message the CC Team session to "
           "open the day, wait until the list header has today's date, set your own title, and only then gather.",
}
VN_TZ = dt.timezone(dt.timedelta(hours=7))  # Asia/Ho_Chi_Minh: no daylight saving time, so no tzdata needed


def workspace_root(folder: str) -> str:
    """The workspace root: the folder a worktree path belongs to, else the folder itself."""
    path = os.path.normpath(folder)
    cuts = [i for i in ((path + os.sep).find(os.sep + m + os.sep) for m in MARKERS) if i > 0]
    return path[:min(cuts)] if cuts else path


def today_vn(now: dt.datetime | None = None) -> dt.date:
    """The date in Vietnam at `now` (aware; default: the clock)."""
    return (now or dt.datetime.now(dt.timezone.utc)).astimezone(VN_TZ).date()


def title_from(header: str, today: dt.date, desktop: bool):
    """The session title for a list header dated today, else None."""
    match = HEADER_RE.match(header)
    if not match or match.group(1) != today.strftime("%d/%m/%Y"):
        return None
    return f"{match.group(1)}_{match.group(2)}" + ("_pro" if desktop else "")


def plain(text: str) -> str:
    """Lower case, no diacritics (composed or decomposed input), single spaces."""
    decomposed = unicodedata.normalize("NFD", text.casefold().replace("đ", "d"))
    return " ".join("".join(c for c in decomposed if not unicodedata.combining(c)).split())


def next_number(root: str, list_number: int):
    """The next session number, or None without a readable index row. The index gets its row only when a session
    ends, so the number of an old list that was never closed counts too."""
    try:
        with open(os.path.join(root, INDEX_REL), encoding="utf-8", errors="replace") as fh:
            used = [int(n) for n in INDEX_ROW_RE.findall(fh.read())]
    except OSError:
        return None
    return max([*used, list_number]) + 1 if used else None


def start_warning(root: str, head, today: dt.date, desktop: bool):
    """The context line for the day-start prompt; None when the list is today's. `head`: its first lines, or None."""
    date = next((m.group(1) for ln in head or () if (m := DATE_RE.match(ln))), None)
    if date == today.strftime("%d/%m/%Y"):
        return None
    number = next((int(m.group(1)) for ln in head or () if (m := NUMBER_RE.match(ln))), 0)
    if head is None:
        state = "is missing"
    elif date is None:
        state = "has no readable date in its header"
    else:
        state = f"still belongs to {f'S{number}, ' if number else ''}{date}"
    following = next_number(root, number)
    opening = f" The next session number is S{following}." if following else ""
    return (f"{NAME}: the day's list {LIST_REL} {state}; today is {today:%d/%m/%Y}.{opening} "
            f"{FIRST_STEP['pro' if desktop else 'team']} (skill daily-start, section 0)")


def main() -> None:
    try:
        payload = json.loads(sys.stdin.read())
    except ValueError:
        return
    if not isinstance(payload, dict):
        return
    prompt = payload.get("prompt")
    starts_day = isinstance(prompt, str) and START_PHRASE in plain(prompt)
    titled = bool(payload.get("session_title"))
    if titled and not starts_day:
        return
    folder = os.environ.get("CLAUDE_PROJECT_DIR") or payload.get("cwd")
    if not isinstance(folder, str) or not folder:
        return
    root = workspace_root(folder)
    try:
        with open(os.path.join(root, LIST_REL), "rb") as fh:  # bytes: a bad byte on a later line is harmless
            head = [fh.readline(500).decode("utf-8-sig", "replace") for _ in range(5)]
    except (OSError, ValueError):
        head = None
    desktop = os.environ.get("CLAUDE_CODE_ENTRYPOINT") == "claude-desktop"
    today = today_vn()
    out = {}
    title = title_from(head[0], today, desktop) if head and not titled else None
    if title:
        out["sessionTitle"] = title
    warning = start_warning(root, head, today, desktop) if starts_day else None
    if warning:
        out["additionalContext"] = warning
    if out:
        sys.stdout.write(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", **out}}) + "\n")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001 - a prompt must never be stopped by this hook
        sys.stderr.write(f"{NAME}: hook error ({type(exc).__name__}: {exc}); skipped\n")
    sys.exit(0)
