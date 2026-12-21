"""Token use of local Claude Code sessions, read from their transcript files (ecosys#182).

Claude Code writes one JSONL transcript per session under `<projects>/<slug>/<session-id>.jsonl`, and the transcripts
of its subagents under `<projects>/<slug>/<session-id>/subagents/`. Each API reply is an `assistant` line with
`message.usage`. This module reads only these fields of those lines: `message.id`, `requestId`, `message.model`,
`message.usage` (input, output, cache write, cache read), `timestamp`, `sessionId`, `cwd` and `isSidechain`. It never
keeps or prints message content. Streaming writes the same reply on several lines with the same message id and the
same usage, so replies are counted once per (message id, request id).

Other-workspace numbers are shown in the chat only and never written to a file, commit or inbox.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import glob
import json
import os
from pathlib import Path

from _morninglib import VN_TZ, workspace_root  # stdlib-only sibling

SYNTHETIC_MODEL = "<synthetic>"
# Reads over the Windows mount (/mnt/c, 9p) are about 6x faster with a large buffer than with the 8 KiB default.
READ_BUFFER = 8 << 20
PERSONAL = "personal"

SOURCE_LABELS = {"cli": "Team (CLI)", "desktop": "Desktop (Pro)"}
FIELDS = ("input", "output", "cache_write", "cache_read")
USAGE_KEYS = {
    "input": "input_tokens",
    "output": "output_tokens",
    "cache_write": "cache_creation_input_tokens",
    "cache_read": "cache_read_input_tokens",
}


def source_dirs(source: str, home: Path | None = None, windows_glob: str = "/mnt/c/Users/*/.claude/projects") -> list[Path]:
    """The transcript roots of one source: `cli` = ~/.claude/projects, `desktop` = every Windows user's folder."""
    if source == "cli":
        root = (home or Path.home()) / ".claude" / "projects"
        return [root] if root.is_dir() else []
    if source == "desktop":
        return [Path(p) for p in sorted(glob.glob(windows_glob)) if os.path.isdir(p)]
    raise ValueError(f"unknown source: {source}")


def normalize_cwd(cwd: str) -> str:
    r"""A POSIX form of a cwd; a WSL share path seen from Windows (\\wsl.localhost\<distro>\...) maps to /..."""
    text = cwd.replace("\\", "/")
    for prefix in ("//wsl.localhost/", "//wsl$/"):
        if text.lower().startswith(prefix.lower()):
            rest = text[len(prefix):]
            parts = rest.split("/", 1)
            return "/" + (parts[1] if len(parts) > 1 else "")
    return text.rstrip("/") or "/"


def classify(cwd: str, root: Path) -> str:
    """`personal` for the workspace root, its worktrees and anything under it; else `other: <last path part>`."""
    norm = normalize_cwd(cwd or "")
    root_text = str(root).rstrip("/")
    if norm == root_text or norm.startswith(root_text + "/"):
        return PERSONAL
    last = norm.rstrip("/").rsplit("/", 1)[-1] or norm
    return f"other: {last or '?'}"


@dataclasses.dataclass(frozen=True)
class Window:
    """A UTC time window [start, end); None means open."""

    start: dt.datetime | None
    end: dt.datetime | None

    def contains(self, when: dt.datetime | None) -> bool:
        if when is None:
            return self.start is None and self.end is None
        if self.start is not None and when < self.start:
            return False
        return not (self.end is not None and when >= self.end)


def day_window(day: dt.date, days: int = 1) -> Window:
    """The `days` calendar days in Vietnam time that end on `day`, inclusive."""
    start = dt.datetime.combine(day - dt.timedelta(days=days - 1), dt.time(), VN_TZ)
    end = dt.datetime.combine(day + dt.timedelta(days=1), dt.time(), VN_TZ)
    return Window(start.astimezone(dt.timezone.utc), end.astimezone(dt.timezone.utc))


def parse_ts(text: str | None) -> dt.datetime | None:
    if not text:
        return None
    try:
        value = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return value if value.tzinfo else value.replace(tzinfo=dt.timezone.utc)


@dataclasses.dataclass
class Reply:
    """One API reply: only counts and the metadata the report needs."""

    session: str
    when: dt.datetime | None
    cwd: str
    subagent: bool
    tokens: dict[str, int]


def transcript_files(root: Path, window: Window, session_prefix: str | None = None) -> list[Path]:
    """Every *.jsonl under root; files modified before the window start are skipped without being opened."""
    out: list[Path] = []
    floor = window.start.timestamp() if window.start is not None else None
    for dirpath, dirnames, filenames in os.walk(root):
        if session_prefix:
            rel = os.path.relpath(dirpath, root).split(os.sep)
            # depth 0 = projects, 1 = <slug>, 2+ = <slug>/<session-id>/...
            if len(rel) >= 2 and rel[0] != "." and not rel[1].startswith(session_prefix):
                dirnames[:] = []
                continue
        for name in filenames:
            if not name.endswith(".jsonl"):
                continue
            path = Path(dirpath) / name
            if session_prefix and path.parent.parent == root and not name.startswith(session_prefix):
                continue
            if floor is not None:
                try:
                    if path.stat().st_mtime < floor:
                        continue
                except OSError:
                    continue
            out.append(path)
    return sorted(out)


def read_replies(path: Path, window: Window, seen: set[tuple[str, str]]) -> list[Reply]:
    """The deduplicated, non-synthetic replies of one transcript inside the window."""
    in_subagents = "subagents" in path.parts
    fallback_session = path.parent.parent.name if in_subagents else path.stem
    replies: list[Reply] = []
    try:
        fh = open(path, "rb", buffering=READ_BUFFER)
    except OSError:
        return replies
    with fh:
        for raw in fh:
            if b'"usage"' not in raw:
                continue
            try:
                rec = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(rec, dict) or rec.get("type") != "assistant":
                continue
            msg = rec.get("message")
            if not isinstance(msg, dict):
                continue
            usage = msg.get("usage")
            model = msg.get("model")
            mid = msg.get("id")
            rid = rec.get("requestId") or ""
            when = parse_ts(rec.get("timestamp"))
            session = rec.get("sessionId") or fallback_session
            cwd = rec.get("cwd") or ""
            sidechain = bool(rec.get("isSidechain"))
            del rec, msg  # nothing but the fields above is kept
            if not isinstance(usage, dict) or model == SYNTHETIC_MODEL:
                continue
            if not window.contains(when):
                continue
            if mid:
                key = (str(mid), str(rid))
                if key in seen:
                    continue
                seen.add(key)
            tokens = {f: _int(usage.get(k)) for f, k in USAGE_KEYS.items()}
            replies.append(Reply(str(session), when, str(cwd), in_subagents or sidechain, tokens))
    return replies


def _int(value: object) -> int:
    return value if isinstance(value, int) and value > 0 else 0


@dataclasses.dataclass
class SessionStat:
    source: str
    session: str
    group: str = ""
    start: dt.datetime | None = None
    end: dt.datetime | None = None
    turns: int = 0
    main: dict[str, int] = dataclasses.field(default_factory=lambda: dict.fromkeys(FIELDS, 0))
    sub: dict[str, int] = dataclasses.field(default_factory=lambda: dict.fromkeys(FIELDS, 0))
    first_cwd: tuple[tuple[bool, dt.datetime], str] | None = None

    @property
    def tokens(self) -> dict[str, int]:
        return {f: self.main[f] + self.sub[f] for f in FIELDS}

    @property
    def total(self) -> int:
        return sum(self.tokens.values())

    def add(self, reply: Reply) -> None:
        self.turns += 1
        bucket = self.sub if reply.subagent else self.main
        for f in FIELDS:
            bucket[f] += reply.tokens[f]
        if reply.when is not None:
            self.start = reply.when if self.start is None else min(self.start, reply.when)
            self.end = reply.when if self.end is None else max(self.end, reply.when)
        # the session belongs where it was started: the cwd of its earliest main-thread reply wins
        rank = (reply.subagent, reply.when or dt.datetime.max.replace(tzinfo=dt.timezone.utc))
        if reply.cwd and (self.first_cwd is None or rank < self.first_cwd[0]):
            self.first_cwd = (rank, reply.cwd)


def collect(sources: dict[str, list[Path]], window: Window, root: Path, session_prefix: str | None = None) -> list[SessionStat]:
    """Session stats per source; replies are deduplicated within each source."""
    stats: dict[tuple[str, str], SessionStat] = {}
    for source, dirs in sources.items():
        seen: set[tuple[str, str]] = set()
        for base in dirs:
            for path in transcript_files(base, window, session_prefix):
                for reply in read_replies(path, window, seen):
                    if session_prefix and not reply.session.startswith(session_prefix):
                        continue
                    stat = stats.setdefault((source, reply.session), SessionStat(source, reply.session))
                    stat.add(reply)
    for stat in stats.values():
        stat.group = classify(stat.first_cwd[1] if stat.first_cwd else "", root)
    return list(stats.values())


def human(n: int) -> str:
    """Human units: 950, 12.3k, 4.56M, 1.20B."""
    for size, unit in ((1_000_000_000, "B"), (1_000_000, "M"), (1_000, "k")):
        if n >= size:
            value = n / size
            return f"{value:.2f}{unit}" if value < 10 else f"{value:.1f}{unit}"
    return str(n)


def _clock(when: dt.datetime | None, multi_day: bool) -> str:
    if when is None:
        return "?"
    local = when.astimezone(VN_TZ)
    return local.strftime("%m-%d %H:%M" if multi_day else "%H:%M")


def _sum(stats: list[SessionStat], part: str) -> dict[str, int]:
    out = dict.fromkeys(FIELDS, 0)
    for s in stats:
        src = getattr(s, part)
        for f in FIELDS:
            out[f] += src[f]
    return out


def _cells(tokens: dict[str, int]) -> str:
    return "  ".join(f"{label} {human(tokens[f]):>6}" for f, label in zip(FIELDS, ("in", "out", "cw", "cr")))


def report(stats: list[SessionStat], sources: list[str], multi_day: bool = False) -> list[str]:
    """Per source and group: one line per session sorted by total, then a total line per group."""
    lines: list[str] = []
    for source in sources:
        mine = [s for s in stats if s.source == source]
        lines.append(f"== {SOURCE_LABELS[source]}: {len(mine)} session(s), total {human(sum(s.total for s in mine))}")
        groups = sorted({s.group for s in mine}, key=lambda g: (g != PERSONAL, g))
        for group in groups:
            rows = sorted((s for s in mine if s.group == group), key=lambda s: s.total, reverse=True)
            lines.append(f"-- {group}")
            for s in rows:
                span = f"{_clock(s.start, multi_day)}-{_clock(s.end, multi_day)}"
                lines.append(
                    f"  {s.session[:8]}  {span:>{23 if multi_day else 11}}  turns {s.turns:>4}  {_cells(s.tokens)}"
                    f"  total {human(s.total):>6}  (main {human(sum(s.main.values()))}, sub {human(sum(s.sub.values()))})"
                )
            main, sub = _sum(rows, "main"), _sum(rows, "sub")
            tot = {f: main[f] + sub[f] for f in FIELDS}
            lines.append(
                f"  TOTAL {group}: {len(rows)} session(s), turns {sum(s.turns for s in rows)}  {_cells(tot)}"
                f"  total {human(sum(tot.values()))}  (main {human(sum(main.values()))}, sub {human(sum(sub.values()))})"
            )
        if not mine:
            lines.append("  (no replies in the window)")
    lines.append("legend: in = input, out = output, cw = cache write, cr = cache read; times in Asia/Ho_Chi_Minh")
    return lines


def summary_line(stats: list[SessionStat], sources: list[str], label: str) -> str:
    """One line with the personal totals only, per source; no other group appears."""
    parts = []
    for source in sources:
        rows = [s for s in stats if s.source == source and s.group == PERSONAL]
        main, sub = _sum(rows, "main"), _sum(rows, "sub")
        tot = {f: main[f] + sub[f] for f in FIELDS}
        parts.append(
            f"{SOURCE_LABELS[source]} {len(rows)} session(s), {sum(s.turns for s in rows)} turns, "
            f"in {human(tot['input'])} out {human(tot['output'])} cw {human(tot['cache_write'])} "
            f"cr {human(tot['cache_read'])}, total {human(sum(tot.values()))} (sub {human(sum(sub.values()))})"
        )
    return f"tokens {label} personal: " + "; ".join(parts)
