"""Standing daily jobs versus the numbered steps of the daily-start skill (ecosys#150).

A standing daily job is something the main session must start every working day (a lesson: a job agreed only in a
memory note or a session log was missed two days in a row). Each one needs a numbered step in
`skills/daily-start/SKILL.md`. `missing_steps` names the jobs that have none; session-start-check warns about them.

Format of the automations file (`private/ops/automations.md`):

- The jobs sit in a Markdown table under a heading whose text contains "standing daily jobs" (any case, any level).
  The section ends at the next heading of the same or a higher level. Other tables in the file are ignored.
- The header row names the columns (any case):
  - `name`: the job, used in the warning. Without it, the first column that is not `#` is the name.
  - `daily-start` (a header that starts with it): the text a numbered step must contain. Empty or no such column:
    the name is that text.
  - `status` (optional): a row whose status starts with `off`, `paused` or `retired` is skipped.
  - `owner` (a header that starts with it; ecosys#193): `team` (the CC Team session) or `pro` (the Pro session),
    exactly one of the two (any case). A job done by both seats is split into one row per seat (for example `D8a` team "API
    channels" and `D8b` pro "X post and reply"), each with the daily-start text of the same step.
  - A daily-start cell of exactly `-` marks a job that is not a morning step (for example the day close or a reset
    after a restart): it needs no step, and only its owner is checked.
- A step is a numbered list item (`1. ...`, `12a) ...`) in the skill, outside code fences, with its indented
  continuation lines (blank lines inside a step are kept) and lazy continuation lines (unindented text right after a
  line of the step). The text must occur as whole words; case, `*`, backticks, link syntax `[text](url)` and extra
  spaces are ignored.

`owner_problems` checks the owners against SKIPS, the skip table of `just morning` (tools/session/_morninglib.py, the
one home of which seat prints which step): each active row needs one owner, `team` or `pro`, and the step its
daily-start text names (the first numbered step that contains it) must be printed on that seat, whole or as that
seat's part of a split step. The skip table itself must give each step to exactly one seat or split it on both
(`skip_problems`). A table without an owner column gets one line. Rows without a matching step are left to
`missing_steps`.

Expected shape (synthetic example):

    ## Standing daily jobs

    | # | name | daily-start | owner | status |
    |---|---|---|---|---|
    | D1 | Calendar | Lịch hôm nay | team | on |
    | D8a | API channels | Bài đăng | team | on |
    | D8b | X post and reply | Bài đăng | pro | on |
    | Close a | Study check | - | pro | on |

A missing automations file gives no jobs. A file without the section, or a section without a table, is reported
once, so a renamed heading cannot switch the check off unseen. A missing skill file has no steps, so every
job is reported. Stdlib only: the hook-tests CI job has no PyYAML (the `just morning` library imports PyYAML only
inside its sessions.yaml reader).
"""

from __future__ import annotations

import os
import re
import sys

SECTION_WORDS = "standing daily jobs"
SKIP_STATUS = ("off", "paused", "retired")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
STEP_RE = re.compile(r"^ {0,3}(\d+)[a-z]?[.)]\s+(.*)$")
NOT_A_STEP = "-"
SEATS = ("team", "pro")
MORNING_LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                           "tools", "session")
SEPARATOR_RE = re.compile(r"^\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")


LINK_RE = re.compile(r"\[([^\]]*)\]\([^)]*\)")
LIST_ITEM_RE = re.compile(r"^\s*(?:[-*+]|\d+[a-z]?[.)])\s")


def normalize(text: str) -> str:
    """Lower case, links `[text](url)` reduced to their text, no `*` or backticks, single spaces."""
    text = LINK_RE.sub(r"\1", text)
    return re.sub(r"\s+", " ", text.replace("*", "").replace("`", "")).strip().lower()


def contains(step: str, key: str) -> bool:
    """True when the normalized key occurs in the normalized step as whole words."""
    key = normalize(key)
    return bool(key) and re.search(r"(?<!\w)" + re.escape(key) + r"(?!\w)", step) is not None


def _cells(line: str) -> list[str]:
    body = line.strip()
    if body.startswith("|"):
        body = body[1:]
    if body.endswith("|") and not body.endswith("\\|"):
        body = body[:-1]
    return [c.strip() for c in re.split(r"(?<!\\)\|", body)]


def _section_lines(text: str) -> list[str]:
    """Lines under the first 'standing daily jobs' heading, up to the next heading of the same or higher level."""
    out: list[str] = []
    level = 0
    in_fence = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        m = None if in_fence else HEADING_RE.match(line)
        if level:
            if m and len(m.group(1)) <= level:
                break
            out.append(line)
        elif m and SECTION_WORDS in m.group(2).lower():
            level = len(m.group(1))
    return out


def parse_jobs(text: str) -> list[tuple[str, str]] | None:
    """(name, step text) for each active row of the first table in the standing daily jobs section.
    None when the file has no such section or the section has no table."""
    rows = parse_rows(text)
    return None if rows is None else [(name, key) for name, key, _owner in rows]


def parse_rows(text: str) -> list[tuple[str, str, str | None]] | None:
    """(name, step text, owner cell) for each active row of the first table in the standing daily jobs section;
    the owner is None when the table has no owner column. None when there is no such section or table."""
    lines = _section_lines(text)
    jobs: list[tuple[str, str, str | None]] = []
    header: list[str] | None = None
    for i, line in enumerate(lines):
        if not line.strip().startswith("|"):
            if header is not None:
                break  # the first table has ended
            continue
        if header is None:
            if i + 1 < len(lines) and SEPARATOR_RE.match(lines[i + 1].strip()):
                header = [normalize(c) for c in _cells(line)]
            continue
        if SEPARATOR_RE.match(line.strip()):
            continue
        cells = _cells(line)
        row = dict(zip(header, cells))
        name_col = "name" if "name" in header else next((h for h in header if h not in ("#", "")), None)
        name = (row.get(name_col) or "").strip() if name_col else ""
        if not name:
            continue
        status = next((v for h, v in row.items() if h == "status"), "")
        if normalize(status).startswith(SKIP_STATUS):
            continue
        key = next((v for h, v in row.items() if h.startswith("daily-start")), "").strip()
        owner_col = next((h for h in header if h.startswith("owner")), None)
        owner = (row.get(owner_col) or "").strip() if owner_col else None
        jobs.append((name, key or name, owner))
    return jobs if header is not None else None


def parse_steps(text: str) -> list[str]:
    """The normalized text of every numbered step, with its indented continuation lines and its lazy continuation
    lines (unindented text right after a line of the step that is not blank, a heading, a list item or a fence)."""
    return [step for _n, step in parse_numbered_steps(text)]


def parse_numbered_steps(text: str) -> list[tuple[int, str]]:
    """(number, normalized text) of every numbered step; `12a.` gives 12."""
    steps: list[list[str]] = []
    numbers: list[int] = []
    current: list[str] | None = None
    in_fence = False
    prev_blank = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            if current is not None and not line.startswith((" ", "\t")):
                current = None
            prev_blank = False
            continue
        if in_fence:
            if current is not None:
                current.append(line)
            continue
        m = STEP_RE.match(line)
        if m:
            current = [m.group(2)]
            steps.append(current)
            numbers.append(int(m.group(1)))
        elif current is not None and (not line.strip() or line.startswith((" ", "\t"))):
            current.append(line)
        elif current is not None and not prev_blank and not HEADING_RE.match(line) and not LIST_ITEM_RE.match(line):
            current.append(line)  # lazy continuation of the step's paragraph
        else:
            current = None
        prev_blank = not line.strip()
    return [(n, normalize(" ".join(s))) for n, s in zip(numbers, steps)]


def _read(path: str) -> str | None:
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return None


def missing_steps(automations_path: str, skill_path: str) -> list[tuple[str, str]] | None:
    """(name, step text) of each standing daily job with no numbered step that contains its text as whole words.
    An absent automations file gives an empty list. None when the file exists but has no standing daily jobs
    section or no table in it, so a renamed heading cannot switch the check off unseen."""
    text = _read(automations_path)
    if text is None:
        return []
    jobs = parse_jobs(text)
    if jobs is None:
        return None
    if not jobs:
        return []
    steps = parse_steps(_read(skill_path) or "")
    return [(name, key) for name, key in jobs
            if key != NOT_A_STEP and not any(contains(step, key) for step in steps)]


def load_skips():
    """The `just morning` library (SKIPS, SECTIONS, seat_state, skip_problems) of this checkout."""
    if MORNING_LIB not in sys.path:
        sys.path.insert(0, MORNING_LIB)
    import _morninglib

    return _morninglib


def owner_problems(automations_path: str, skill_path: str, lib=None) -> list[str]:
    """One line per owner problem of the standing daily jobs (ecosys#193): a skip table that does not give each
    step to one seat, a table without an owner column, a row without exactly one owner (`team` or `pro`), or a row
    whose step SKIPS leaves to the other seat. An absent file, section or table gives no lines (missing_steps
    reports the last two); so does a row whose text matches no step."""
    text = _read(automations_path)
    rows = parse_rows(text) if text is not None else None
    if not rows:
        return []
    try:
        ml = lib or load_skips()
    except Exception as exc:  # noqa: BLE001 - one line, never a crash of the hook
        return [f"the owner check could not load tools/session/_morninglib.py ({type(exc).__name__})"]
    problems = [f"the skip table SKIPS in tools/session/_morninglib.py: {p}" for p in ml.skip_problems()]
    if all(owner is None for _name, _key, owner in rows):
        return problems + ["the \"Standing daily jobs\" table has no owner column; add one with team or pro in "
                           "every row"]
    steps = parse_numbered_steps(_read(skill_path) or "")
    for name, key, owner in rows:
        seat = normalize(owner or "")
        if seat not in SEATS:
            shown = f"owner \"{owner}\"" if (owner or "").strip() else "no owner"
            problems.append(f"standing daily job \"{name}\" has {shown}; write exactly one of team, pro")
            continue
        if key == NOT_A_STEP:
            continue
        n = next((num for num, step in steps if contains(step, key)), None)
        if n is None or n not in ml.SECTIONS:
            continue
        state = ml.seat_state(seat, n)
        if state not in ("run", "part"):
            problems.append(f"standing daily job \"{name}\" is owned by {seat}, but `just morning` leaves "
                            f"daily-start step {n} ({ml.SECTIONS[n]}) to {state} (SKIPS in "
                            f"tools/session/_morninglib.py); fix the owner or the skip table")
    return problems


def paths_for(workspace_root: str, project_dir: str) -> tuple[str, str]:
    """The automations file of the workspace and the daily-start skill of the session's checkout."""
    return (os.path.join(workspace_root, "private", "ops", "automations.md"),
            os.path.join(project_dir, "skills", "daily-start", "SKILL.md"))
