#!/usr/bin/env python3
"""handover-guard: PreToolUse hook for Write, Edit, MultiEdit and NotebookEdit.

The day's list `.tmp-session/VIEC-HOM-NAY.md` is the only handover note (skill
`session`, "Session number and handover"; CLAUDE.md: no `handoff.md`). Agents
still wrote `.tmp-session/handover-*.md` files beside it, so the next agent read
two lists that disagreed (ecosys#173).

Blocks a file tool call whose path, inside the workspace, is:

- `handover*.md` directly in a `.tmp-session` folder;
- `handoff*.md` anywhere under a `.tmp-session` folder;
- `handoff.md` anywhere.

Names are compared without case. The day's list, `lessons-pending.md`, checklists
and every other `.tmp-session` file stay allowed, and so does any path outside the
workspace. Bash writes are not read (see the README, Limits).

Bad input blocks; an internal error allows the call with a note on stderr.
"""

from __future__ import annotations

import fnmatch
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import _guardlib as g  # noqa: E402

NAME = "handover-guard"
TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit")
SCRATCH = ".tmp-session"


def handover_reason(path: str, root: str) -> str | None:
    """Why `path` (absolute, normalised) is a handover file, or None."""
    if not g.is_under(path, root):
        return None
    rel = os.path.relpath(path, root)
    parts = rel.split(os.sep)
    name = parts[-1].lower()
    parents = parts[:-1]
    if name == "handoff.md":
        return "a handoff.md file"
    if SCRATCH in parents:
        if fnmatch.fnmatchcase(name, "handoff*.md"):
            return f"a handoff file under {SCRATCH}/"
        if parents and parents[-1] == SCRATCH and fnmatch.fnmatchcase(name, "handover*.md"):
            return f"a handover file in {SCRATCH}/"
    return None


def check(payload):
    tool = payload.get("tool_name")
    if tool not in TOOLS:
        return None, []
    ti = payload.get("tool_input") or {}
    raw = ti.get("notebook_path" if tool == "NotebookEdit" else "file_path")
    if not isinstance(raw, str) or not raw:
        return None, []
    project = g.project_dir(payload)
    path = g.expand_path(raw, g.payload_cwd(payload), project)
    why = handover_reason(path, g.workspace_root(project))
    if not why:
        return None, []
    return (f"{raw} is {why}. The day's list .tmp-session/VIEC-HOM-NAY.md is the only handover note: add the "
            f"state there (open items, next step, the `Agent:` line) and keep the same S<n> "
            f"(skill session, \"Session number and handover\")"), []


if __name__ == "__main__":
    g.run_open_guard(NAME, check)
