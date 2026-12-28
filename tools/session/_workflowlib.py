"""Workflow runs of this workspace in one ISO week, for `just morning` (ops#389).

Claude Code writes one file per multi-agent Workflow run, when the run ends:
`<home>/.claude/projects/<slug>/<session-id>/workflows/wf_*.json`. Only `startTime`, `timestamp` and `status` are kept
from a file; scripts, prompts, results and logs are never kept or printed.

The day of a run is its start in Vietnam time: `startTime` (epoch ms), else `timestamp` (ISO, the end of the run),
else the mtime of the file. Whatever cannot be read is reported as a problem, so the caller never shows a false 0.
"""

from __future__ import annotations

import collections
import dataclasses
import datetime as dt
import json
import os
import re
from pathlib import Path

from _morninglib import VN_TZ
from _tokenslib import PERSONAL, Window, classify, day_window, parse_ts, source_dirs


@dataclasses.dataclass
class WeekRuns:
    monday: dt.date
    per_day: dict[dt.date, collections.Counter]          # day -> Counter of statuses, all seven days
    problems: list[str] = dataclasses.field(default_factory=list)

    @property
    def total(self) -> int:
        return sum(sum(c.values()) for c in self.per_day.values())


def week_window(day: dt.date) -> tuple[dt.date, Window]:
    """(Monday, window) of the ISO week of `day`: Monday 00:00 to the next Monday 00:00 in Vietnam time."""
    monday = day - dt.timedelta(days=day.weekday())
    return monday, day_window(monday + dt.timedelta(days=6), days=7)


def slug_of(path: Path) -> str:
    """The folder name Claude Code gives a project: every character that is not a letter or digit becomes `-`."""
    return re.sub(r"[^A-Za-z0-9]", "-", str(path))


def session_cwd(transcript: Path) -> str | None:
    """The first `cwd` of a session transcript; nothing else of it is kept."""
    try:
        with open(transcript, "rb") as fh:
            for raw in fh:
                if b'"cwd"' not in raw:
                    continue
                try:
                    cwd = json.loads(raw).get("cwd")
                except (ValueError, AttributeError):
                    continue
                if isinstance(cwd, str) and cwd:
                    return cwd
    except OSError:
        return None
    return None


def owned(session_dir: Path, root: Path) -> bool | None:
    """True when the session belongs to this workspace, False when not, None when that cannot be told.

    The root and its hidden folders (`.tmp-session/wt/...`, `.claude/worktrees/...`, slug `<root>--...`) are clear from
    the slug. `<root>-x` is either the subfolder `x` or the sibling folder `<root>-x`: the cwd of the session decides."""
    slug, base = session_dir.parent.name, slug_of(root)
    if slug == base or slug.startswith(base + "--"):
        return True
    cwd = session_cwd(session_dir.with_name(session_dir.name + ".jsonl"))
    return None if cwd is None else classify(cwd, root) == PERSONAL


def start_of(record: dict, mtime: float) -> dt.datetime:
    value = record.get("startTime")
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
        try:
            return dt.datetime.fromtimestamp(value / 1000, dt.timezone.utc)
        except (ValueError, OverflowError, OSError):
            pass
    stamp = record.get("timestamp")
    return (parse_ts(stamp) if isinstance(stamp, str) else None) or dt.datetime.fromtimestamp(mtime, dt.timezone.utc)


def week_runs(root: Path, day: dt.date, home: Path | None = None) -> WeekRuns:
    """Every Workflow run of this workspace that started in the ISO week of `day`, whatever its status."""
    monday, window = week_window(day)
    out = WeekRuns(monday, {monday + dt.timedelta(days=i): collections.Counter() for i in range(7)})
    bases = source_dirs("cli", home)
    if not bases:
        out.problems.append("không thấy ~/.claude/projects")
        return out
    prefix, seen, bad, unknown, found = slug_of(root), set(), collections.Counter(), 0, False

    def entries(folder: Path) -> list[Path]:
        try:
            return sorted(folder.iterdir())
        except (FileNotFoundError, NotADirectoryError):
            return []
        except OSError as exc:
            bad[type(exc).__name__] += 1
            return []

    for base in bases:
        for project in entries(base):
            if project.name != prefix and not project.name.startswith(prefix + "-"):
                continue
            found = True
            for session in entries(project):
                if session.suffix == ".jsonl":
                    continue
                mine: bool | None = True
                checked = False
                for path in entries(session / "workflows"):
                    if not (path.name.startswith("wf_") and path.suffix == ".json") or path.name in seen:
                        continue
                    try:
                        mtime = path.stat().st_mtime
                        # Written at the end of the run: an older file cannot hold a run of this week.
                        if mtime < window.start.timestamp():
                            continue
                        if not checked:
                            mine, checked = owned(session, root), True
                        if mine is False:
                            break
                        record = json.loads(path.read_bytes())
                        if not isinstance(record, dict):
                            raise ValueError("not an object")
                    except (OSError, ValueError, RecursionError) as exc:
                        bad[type(exc).__name__] += 1
                        continue
                    when, status = start_of(record, mtime), str(record.get("status") or "?")
                    del record  # nothing but the time and the status is kept
                    if not window.contains(when):
                        continue
                    if mine is None:
                        unknown += 1
                        continue
                    seen.add(path.name)
                    out.per_day[when.astimezone(VN_TZ).date()][status] += 1
    if not found:
        out.problems.append("không thấy thư mục phiên của workspace")
    if bad:
        out.problems.append(f"{sum(bad.values())} tệp/thư mục đọc lỗi {', '.join(sorted(bad))}")
    if unknown:
        out.problems.append(f"{unknown} lượt không rõ workspace")
    return out


def weekly_limit(root: Path) -> tuple[int | None, str]:
    """(`agent.workflows_per_week` of private/ops/plan/capacity.yaml, "") or (None, reason)."""
    path = root / "private" / "ops" / "plan" / "capacity.yaml"
    if not path.is_file():
        return None, "không thấy capacity.yaml"
    try:
        import yaml
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001 - a reason in the line, never a crash
        return None, f"capacity.yaml đọc lỗi {type(exc).__name__}"
    agent = data.get("agent") if isinstance(data, dict) else None
    value = agent.get("workflows_per_week") if isinstance(agent, dict) else None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None, "capacity.yaml thiếu workflows_per_week"
    return value, ""
