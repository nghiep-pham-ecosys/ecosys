#!/usr/bin/env python3
"""handover-guard: PreToolUse hook for Write, Edit, MultiEdit and NotebookEdit.

The day's list `.tmp-session/VIEC-HOM-NAY.md` is the only handover note (skill
`session`, "Session number and handover"; CLAUDE.md: no `handoff.md`). Agents
still wrote `.tmp-session/handover-*.md` files beside it, so the next agent read
two lists that disagreed (ecosys#173).

Blocks a file tool call whose path is:

- `handover*.md` or `handoff*.md` in the workspace's own `.tmp-session/` or one of
  its subfolders, except `wt/` (lane worktrees: repo files), `review/` (copies of
  repo files for review) and `archive/`;
- `handover.md` or `handoff.md` at the workspace root itself.

Names are compared without case. Everything else passes: the day's list,
`lessons-pending.md`, checklists, other scratch files, any file of a child repo
(they live under `meta/`, `private/` and `projects/`, never in those two places,
and a repo of repos.yaml or the private overlay is skipped as well; a child repo
may track its own HANDOFF.md) and any path outside the workspace.
Bash writes are not read (see the README, Limits).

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
SCRATCH_SKIP = ("wt", "review", "archive")  # first folder under .tmp-session/ that is never checked
SCRATCH_NAMES = ("handover*.md", "handoff*.md")
ROOT_NAMES = ("handover.md", "handoff.md")


def handover_reason(path: str, root: str) -> str | None:
    """Why `path` (absolute, normalised) is a handover file, or None. `root` is the workspace root."""
    if not g.is_under(path, root) or path == root:
        return None
    parts = os.path.relpath(path, root).split(os.sep)
    name = parts[-1].lower()
    if len(parts) == 1:
        return "a handover file at the workspace root" if name in ROOT_NAMES else None
    if parts[0] != SCRATCH or (len(parts) > 2 and parts[1] in SCRATCH_SKIP):
        return None
    if any(fnmatch.fnmatchcase(name, pat) for pat in SCRATCH_NAMES):
        return f"a handover file in {SCRATCH}/"
    return None


def in_child_repo(path: str, project: str, root: str) -> bool:
    """True when path lies in a repo of repos.yaml or the private overlay other than the root repo."""
    _, repos = g.workspace_repos(project)
    real, real_root = os.path.realpath(path), os.path.realpath(root)
    return any(repo != real_root and g.is_under(real, repo) for _, repo, _ in repos or [])


def check(payload):
    tool = payload.get("tool_name")
    if tool not in TOOLS:
        return None, []
    ti = payload.get("tool_input")
    if not isinstance(ti, dict):
        return None, []
    raw = ti.get("notebook_path" if tool == "NotebookEdit" else "file_path")
    if not isinstance(raw, str) or not raw:
        return None, []
    project = g.project_dir(payload)
    path = g.expand_path(raw, g.payload_cwd(payload), project)
    root = g.workspace_root(project)
    why = handover_reason(path, root)
    if not why or in_child_repo(path, project, root):
        return None, []
    return (f"{raw} is {why}. The day's list .tmp-session/VIEC-HOM-NAY.md is the only handover note: add the "
            f"state there (open items, next step, the `Agent:` line) and keep the same S<n> "
            f"(skill session, \"Session number and handover\")"), []


if __name__ == "__main__":
    g.run_open_guard(NAME, check)
