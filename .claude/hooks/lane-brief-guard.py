#!/usr/bin/env python3
"""lane-brief-guard: PreToolUse hook for the Agent tool (ecosys#149).

Lessons (seen twice each, now in skills/lessons/guards.md):
- "Copy a lane's test command from the repo README or CI": a brief's Test line
  was written from memory (`unittest discover` flags that fail, `just ci` in a
  repo with no justfile).
- "Check the repo before building what an issue says is missing": a build lane
  started on work that already existed.

Only a lane brief is checked: a prompt with unindented `Task: <repo>#<n>`,
`Worktree:` and no-push `Ending:` lines outside code fences (spec Appendix C).
Any other prompt, and every read-only agent type (`reviewer-*`, Explore, Plan,
claude-code-guide, web-fetch, statusline-setup), passes untouched.

Blocks only certain cases: no Test line, a just recipe or package.json script
the repo does not define, `just` in a repo with no justfile, a
`--justfile/--working-directory` form that fails the root `_at-root` check,
and a build brief (`feat`/`fix`) without a `Checked:` line. Warns on a command
that no README, CI workflow, justfile, Makefile or package.json holds, and when
it cannot check. Logic: `_lanebrief.py`. Bad input blocks; an internal error allows the call
with a note on stderr.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import _guardlib as g  # noqa: E402
import _lanebrief as lb  # noqa: E402

NAME = "lane-brief-guard"

if __name__ == "__main__":
    g.run_open_guard(NAME, lb.check)
