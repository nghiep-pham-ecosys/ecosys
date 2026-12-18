#!/usr/bin/env python3
"""session-start-check: SessionStart hook.

Warns when a session starts inside a lane worktree (`.tmp-session/wt/<lane>`)
or a desktop-app worktree (`.claude/worktrees/<name>`). Sessions start at the
workspace root (hard rule 1). A session opened in a worktree is treated as a
lane by ship-guard, so its pushes and merges are blocked, and worktree-guard
and the desktop-app worktree hook block each other.

The note goes to the user (systemMessage) and to the model
(additionalContext). A SessionStart hook cannot block; this one always exits 0,
also on bad input or an internal error.
"""

from __future__ import annotations

import json
import os
import sys

NAME = "session-start-check"
MARKERS = (os.path.join(".tmp-session", "wt"), os.path.join(".claude", "worktrees"))


def worktree_root(cwd: str):
    """(workspace root, marker) when cwd lies inside a worktree folder, else None."""
    path = os.path.normpath(cwd) + os.sep
    for marker in MARKERS:
        idx = path.find(os.sep + marker + os.sep)
        if idx > 0:
            rest = path[idx + len(marker) + 2:]
            if rest.strip(os.sep):
                return path[:idx], marker
    return None


def main():
    try:
        payload = json.loads(sys.stdin.read() or "{}")
        cwd = payload.get("cwd") or os.getcwd() if isinstance(payload, dict) else os.getcwd()
        found = worktree_root(cwd)
        if not found:
            return
        root, marker = found
        text = (f"{NAME}: this session started inside a worktree ({cwd}, under {marker}/). Sessions start at the "
                f"workspace root {root}: ship-guard treats a session in a worktree as a lane and blocks its pushes "
                f"and merges. Start a new session at {root}; work on the worktree with absolute paths or `git -C`.")
        sys.stderr.write(text + "\n")
        sys.stdout.write(json.dumps({"systemMessage": text, "hookSpecificOutput": {
            "hookEventName": "SessionStart", "additionalContext": text}}) + "\n")
    except Exception as exc:  # noqa: BLE001 - a SessionStart note must never stop a session
        sys.stderr.write(f"{NAME}: hook error ({type(exc).__name__}: {exc}); skipped\n")


if __name__ == "__main__":
    main()
    sys.exit(0)
