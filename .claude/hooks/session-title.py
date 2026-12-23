#!/usr/bin/env python3
"""session-title: UserPromptSubmit hook (ecosys#208).

Names the session `DD/MM/YYYY_S<n>` from the header of the day's list (`.tmp-session/VIEC-HOM-NAY.md` at the workspace
root, for example `# Việc hôm nay · T5 24/12/2026 · S43`), so nobody types /rename. A Claude Desktop session
(`CLAUDE_CODE_ENTRYPOINT` = `claude-desktop`) gets the suffix `_pro`.

It sets a title only when the header date is today in Asia/Ho_Chi_Minh and the input has no `session_title`. That field
is there only for a title set by --name, /rename or a hook, so a title someone chose is never replaced and a session
resumed on a later day keeps its old one. The first prompt of the day may come before the new list exists: the hook is
silent then, and the next prompt sets the title.

It never blocks and always exits 0: a missing, old or malformed list or bad input is silent (an internal error leaves
one line on stderr). Stdlib only (the hook-tests CI job has no PyYAML).
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys

NAME = "session-title"
LIST_REL = os.path.join(".tmp-session", "VIEC-HOM-NAY.md")
MARKERS = (os.path.join(".tmp-session", "wt"), os.path.join(".claude", "worktrees"))
HEADER_RE = re.compile(r"^#\s.*?\b([0-9]{2}/[0-9]{2}/[0-9]{4})\s*·\s*(S[0-9]+)\b")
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


def main() -> None:
    try:
        payload = json.loads(sys.stdin.read())
    except ValueError:
        return
    if not isinstance(payload, dict) or payload.get("session_title"):
        return
    folder = os.environ.get("CLAUDE_PROJECT_DIR") or payload.get("cwd")
    if not isinstance(folder, str) or not folder:
        return
    try:
        with open(os.path.join(workspace_root(folder), LIST_REL), "rb") as fh:
            header = fh.readline(500).decode("utf-8-sig", "replace")  # bytes: a bad byte on a later line is harmless
    except (OSError, ValueError):
        return
    desktop = os.environ.get("CLAUDE_CODE_ENTRYPOINT") == "claude-desktop"
    title = title_from(header, today_vn(), desktop)
    if title:
        sys.stdout.write(json.dumps({"hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit", "sessionTitle": title}}) + "\n")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001 - a prompt must never be stopped by this hook
        sys.stderr.write(f"{NAME}: hook error ({type(exc).__name__}: {exc}); skipped\n")
    sys.exit(0)
