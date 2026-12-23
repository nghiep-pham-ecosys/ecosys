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
automations file is skipped quietly; a file without the section gets one line. It also checks the owner column of
that table against SKIPS of `just morning` (ecosys#193, `_dailyjobs.owner_problems`): one line per row without
exactly one owner (`team` or `pro`) or whose step the skip table leaves to the other seat.

It also checks the study coverage (ecosys#167). In the workspace's `private/ops/learn` folder it runs
`check_sohoc.py --days 2` and `check_listening.py --through <tomorrow>` (the date in Asia/Ho_Chi_Minh), 20 s each,
and adds one line per command that fails, so missing study-book lessons or listening rows are seen before the study
block starts. A missing script is skipped quietly; a timeout or a run error gives one short line.

It also runs `tools/ws/automations-check` of the session's checkout on the workspace root (ecosys#180), 20 s at
most, and adds one line per scheduled GitHub workflow that has no row in `private/ops/automations.md`. A missing
tool is skipped quietly; a missing automations file, a bad manifest, a timeout or a run error gives one short line.

It also warns when the auto-memory index is over 6 KB (6,144 bytes) and names its size (ecosys#180): a long index
crowds every session's context. The index is `~/.claude/projects/<slug>/memory/MEMORY.md`, where the slug is the
absolute workspace root with every character other than a letter or a digit replaced by `-`, as Claude Code
names it (`/home/u/ws` gives `-home-u-ws`). `SESSION_START_MEMORY_INDEX` names another file (tests).

The notes go to the user (systemMessage) and to the model
(additionalContext). A SessionStart hook cannot block; this one always exits 0,
also on bad input or an internal error.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
import sys

NAME = "session-start-check"
MARKERS = (os.path.join(".tmp-session", "wt"), os.path.join(".claude", "worktrees"))
STUDY_TIMEOUT = 20  # seconds per study-coverage command
STUDY_LESSON = "Write the next week's study material at the Sunday review"
VN_TZ = "Asia/Ho_Chi_Minh"
AUTOMATIONS_TIMEOUT = 20  # seconds for tools/ws/automations-check
AUTOMATIONS_TOOL = os.path.join("tools", "ws", "automations-check")
MEMORY_ENV = "SESSION_START_MEMORY_INDEX"
MEMORY_LIMIT = 6144  # bytes (6 KB)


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
    notes = [f"{NAME}: standing daily job \"{name}\" (private/ops/automations.md) has no numbered step in "
             f"skills/daily-start/SKILL.md that contains \"{key}\". Add the step now (lesson: Make every standing "
             f"daily job a numbered step of the morning ritual)."
             for name, key in missing]
    notes += [f"{NAME}: {problem} (private/ops/automations.md, one owner per daily job, ecosys#193)."
              for problem in _dailyjobs.owner_problems(automations, skill)]
    return notes


def workspace_root(project: str) -> str:
    """The workspace root: the root a worktree belongs to, else the folder itself."""
    found = worktree_root(project)
    return found[0] if found else os.path.normpath(project)


def vn_today() -> dt.date:
    """Today in Asia/Ho_Chi_Minh (UTC+7 all year, used when tzdata is missing)."""
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo(VN_TZ)
    except Exception:  # noqa: BLE001 - no tzdata: Vietnam has no daylight saving time
        tz = dt.timezone(dt.timedelta(hours=7))
    return dt.datetime.now(tz).date()


def study_commands(learn_dir: str, today: dt.date) -> list[list[str]]:
    """The study-coverage commands whose script exists in learn_dir (a missing script is skipped quietly)."""
    tomorrow = (today + dt.timedelta(days=1)).isoformat()
    commands = [["check_sohoc.py", "--days", "2"], ["check_listening.py", "--through", tomorrow]]
    return [args for args in commands if os.path.isfile(os.path.join(learn_dir, args[0]))]


def study_notes(project: str, today: dt.date | None = None) -> list[str]:
    """One line per study-coverage command that fails, times out or cannot run (ecosys#167)."""
    learn_dir = os.path.join(workspace_root(project), "private", "ops", "learn")
    notes: list[str] = []
    for args in study_commands(learn_dir, today or vn_today()):
        shown = " ".join(args)
        try:
            proc = subprocess.run([sys.executable, *args], cwd=learn_dir, capture_output=True, text=True,
                                  errors="replace", stdin=subprocess.DEVNULL, timeout=STUDY_TIMEOUT)
        except subprocess.TimeoutExpired:
            notes.append(f"{NAME}: {shown} timed out after {STUDY_TIMEOUT} s; run it by hand.")
            continue
        except Exception as exc:  # noqa: BLE001 - one short line, never a crash
            notes.append(f"{NAME}: {shown} could not run ({type(exc).__name__}); run it by hand.")
            continue
        if proc.returncode == 0:
            continue
        lines = [ln.rstrip() for ln in (proc.stdout + proc.stderr).splitlines() if ln.strip()][:5]
        output = " | ".join(lines) or f"exit {proc.returncode}, no output"
        if proc.returncode == 1:
            advice = "Write the missing lessons or listening rows before the block starts"
        else:
            advice = "The check itself could not finish: fix its input and run it by hand"
        notes.append(f"{NAME}: {shown} failed: {output}. {advice} (lesson: {STUDY_LESSON}).")
    return notes


def automations_notes(project: str, tool: str | None = None) -> list[str]:
    """One line per scheduled workflow without a row in private/ops/automations.md (ecosys#180)."""
    tool = tool or os.path.join(project, AUTOMATIONS_TOOL)
    if not os.path.isfile(tool):
        return []
    root = workspace_root(project)
    try:
        proc = subprocess.run([sys.executable, tool, "--root", root], cwd=root, capture_output=True, text=True,
                              errors="replace", stdin=subprocess.DEVNULL, timeout=AUTOMATIONS_TIMEOUT)
    except subprocess.TimeoutExpired:
        return [f"{NAME}: automations-check timed out after {AUTOMATIONS_TIMEOUT} s; run `just automations-check`."]
    except Exception as exc:  # noqa: BLE001 - one short line, never a crash
        return [f"{NAME}: automations-check could not run ({type(exc).__name__}); run `just automations-check`."]
    if proc.returncode == 0:
        return []
    if proc.returncode == 1:
        lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
        return [f"{NAME}: {ln} (scheduled jobs live in that table; spec section 8)." for ln in lines] or [
            f"{NAME}: automations-check failed without output; run `just automations-check`."]
    lines = [ln.strip() for ln in (proc.stderr + proc.stdout).splitlines()
             if ln.strip() and "note:" not in ln][:2]
    output = " | ".join(lines) or f"exit {proc.returncode}, no output"
    return [f"{NAME}: automations-check could not finish: {output}"]


def memory_index_path(project: str) -> str:
    """The auto-memory index of the workspace (SESSION_START_MEMORY_INDEX overrides it)."""
    override = os.environ.get(MEMORY_ENV)
    if override:
        return override
    root = os.path.abspath(workspace_root(project))
    slug = re.sub(r"[^A-Za-z0-9]", "-", root)
    home = os.environ.get("HOME") or os.path.expanduser("~")
    return os.path.join(home, ".claude", "projects", slug, "memory", "MEMORY.md")


def memory_notes(project: str) -> list[str]:
    """One line when the auto-memory index is over MEMORY_LIMIT bytes; nothing when it is smaller or missing."""
    path = memory_index_path(project)
    try:
        size = os.path.getsize(path)
    except OSError:
        return []
    if size <= MEMORY_LIMIT:
        return []
    return [f"{NAME}: the auto-memory index {path} is {size:,} bytes, over {MEMORY_LIMIT:,} bytes (6 KB). Every "
            f"session loads it: keep one short line per memory and move the detail into the topic files."]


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
        try:
            notes.extend(study_notes(os.environ.get("CLAUDE_PROJECT_DIR") or cwd))
        except Exception as exc:  # noqa: BLE001 - keep the other notes when the study check fails
            sys.stderr.write(f"{NAME}: study-coverage check error ({type(exc).__name__}: {exc}); skipped\n")
        for check, label in ((automations_notes, "automations"), (memory_notes, "memory-index")):
            try:
                notes.extend(check(os.environ.get("CLAUDE_PROJECT_DIR") or cwd))
            except Exception as exc:  # noqa: BLE001 - keep the other notes when one check fails
                sys.stderr.write(f"{NAME}: {label} check error ({type(exc).__name__}: {exc}); skipped\n")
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
