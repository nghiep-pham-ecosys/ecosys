#!/usr/bin/env python3
"""session-start-check: SessionStart hook.

Warns when a session starts inside a lane worktree (`.tmp-session/wt/<lane>`)
or a desktop-app worktree (`.claude/worktrees/<name>`). Sessions start at the
workspace root (hard rule 1). A session opened in a worktree is treated as a
lane by ship-guard, so its pushes and merges are blocked, and worktree-guard
and the desktop-app worktree hook block each other.

It also warns, one line per job, when a standing daily job in the workspace's
`private/ops/automations.md` has no numbered step in `skills/daily-start/SKILL.md`
(ecosys#150; the format rule is in `_dailyjobs.py` and the README). A missing
automations file is skipped quietly; a file without the section gets one line.

The notes go to the user (systemMessage) and to the model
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


def daily_job_notes(project: str) -> list[str]:
    """One line per standing daily job without a numbered daily-start step."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import _dailyjobs

    found = worktree_root(project)
    root = found[0] if found else os.path.normpath(project)
    automations, skill = _dailyjobs.paths_for(root, project)
    missing = _dailyjobs.missing_steps(automations, skill)
    if missing is None:
        return [f"{NAME}: private/ops/automations.md has no table under a \"Standing daily jobs\" heading, so the "
                f"daily-start step check found no jobs. Restore the heading and its table (format: "
                f".claude/hooks/README.md, session-start-check)."]
    return [f"{NAME}: standing daily job \"{name}\" (private/ops/automations.md) has no numbered step in "
            f"skills/daily-start/SKILL.md that contains \"{key}\". Add the step now (lesson: Make every standing "
            f"daily job a numbered step of the morning ritual)."
            for name, key in missing]


def main():
    notes: list[str] = []
    try:
        payload = json.loads(sys.stdin.read() or "{}")
        cwd = payload.get("cwd") or os.getcwd() if isinstance(payload, dict) else os.getcwd()
        found = worktree_root(cwd)
        if found:
            root, marker = found
            notes.append(f"{NAME}: this session started inside a worktree ({cwd}, under {marker}/). Sessions start "
                         f"at the workspace root {root}: ship-guard treats a session in a worktree as a lane and "
                         f"blocks its pushes and merges. Start a new session at {root}; work on the worktree with "
                         f"absolute paths or `git -C`.")
        try:
            notes.extend(daily_job_notes(os.environ.get("CLAUDE_PROJECT_DIR") or cwd))
        except Exception as exc:  # noqa: BLE001 - keep the worktree note when the daily-job check fails
            sys.stderr.write(f"{NAME}: daily-job check error ({type(exc).__name__}: {exc}); skipped\n")
        if not notes:
            return
        text = "\n".join(notes)
        sys.stderr.write(text + "\n")
        sys.stdout.write(json.dumps({"systemMessage": text, "hookSpecificOutput": {
            "hookEventName": "SessionStart", "additionalContext": text}}) + "\n")
    except Exception as exc:  # noqa: BLE001 - a SessionStart note must never stop a session
        sys.stderr.write(f"{NAME}: hook error ({type(exc).__name__}: {exc}); skipped\n")


if __name__ == "__main__":
    main()
    sys.exit(0)
