"""Token use of local Claude Code sessions, read from their transcript files (ecosys#182).

Claude Code writes one JSONL transcript per session under `<projects>/<slug>/<session-id>.jsonl`, and the transcripts
of its subagents under `<projects>/<slug>/<session-id>/subagents/` (older layout: `<projects>/<slug>/agent-*.jsonl`).
Workflow inline model calls go to `<session-id>/subagents/model-calls/*.jsonl.record`. Each API reply is an
`assistant` line with `message.usage`, or in a `.record` file an `attachment` line of type `model_call` with
`came.usage`. This module reads only these fields: the message id, `requestId`, the model, the usage counts (input,
output, cache write, cache read), `timestamp`, `sessionId`, `cwd`, `isSidechain` and `entrypoint`. It never keeps or
prints message content. Streaming writes the same reply on several lines with the same message id and the same usage,
and Claude Desktop keeps a copy of its transcripts in both the WSL and the Windows folder, so each reply is counted
once per (message id, request id) across all folders. The seat comes from `entrypoint`, not from the folder.

Other-workspace numbers are shown in the chat only and never written to a file, commit or inbox.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import glob
import json
import os
from pathlib import Path

from _morninglib import DESKTOP_ENTRYPOINTS, VN_TZ, workspace_root  # stdlib-only sibling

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


# Seat of a reply: the record's `entrypoint` says which client wrote it. Claude Desktop also writes its transcripts
# into the WSL folder, so the folder alone cannot tell the seat. Any other entrypoint (cli, sdk-cli, claude-vscode)
# runs on the WSL login, the Team seat. A record without an entrypoint takes the seat of the folder it was found in.
# DESKTOP_ENTRYPOINTS lives in _morninglib, which decides the seat of the running session from the same value.


def seat_of(entrypoint: object, folder_seat: str) -> str:
    if not entrypoint:
        return folder_seat
    return "desktop" if entrypoint in DESKTOP_ENTRYPOINTS else "cli"


@dataclasses.dataclass
class Reply:
    """One API reply: only counts and the metadata the report needs."""

    seat: str
    session: str
    when: dt.datetime | None
    cwd: str
    subagent: bool
    tokens: dict[str, int]


def _is_transcript(name: str) -> bool:
    return name.endswith(".jsonl") or name.endswith(".jsonl.record")


def transcript_files(root: Path, window: Window, session_prefix: str | None = None) -> list[Path]:
    """Every *.jsonl and *.jsonl.record under root; files modified before the window start are not opened.

    With a session prefix only that session's files are listed, plus old-layout `<slug>/agent-*.jsonl` subagent
    files, whose records carry the parent session id (the caller filters replies on it).
    """
    out: list[Path] = []
    floor = window.start.timestamp() if window.start is not None else None
    for dirpath, dirnames, filenames in os.walk(root):
        rel = os.path.relpath(dirpath, root).split(os.sep)
        if session_prefix and len(rel) >= 2 and rel[0] != "." and not rel[1].startswith(session_prefix):
            # depth 0 = projects, 1 = <slug>, 2+ = <slug>/<session-id>/...
            dirnames[:] = []
            continue
        slug_level = len(rel) == 1 and rel[0] != "."
        for name in filenames:
            if not _is_transcript(name):
                continue
            if session_prefix and slug_level and not (name.startswith(session_prefix) or name.startswith("agent-")):
                continue
            path = Path(dirpath) / name
            if floor is not None:
                try:
                    if path.stat().st_mtime < floor:
                        continue
                except OSError:
                    continue
            out.append(path)
    return sorted(out)


def _fallback_session(path: Path) -> str:
    parts = path.parts
    if "subagents" in parts:
        idx = len(parts) - 1 - parts[::-1].index("subagents")
        if idx > 0:
            return parts[idx - 1]
    return path.name.split(".", 1)[0]


def read_replies(path: Path, window: Window, seen: set[tuple[str, str]], folder_seat: str = "cli") -> list[Reply]:
    """The deduplicated, non-synthetic replies of one transcript inside the window.

    Two line shapes carry usage: an `assistant` line (`message.usage`) and, in `*.jsonl.record` files of Workflow
    inline model calls, an `attachment` line of type `model_call` whose `came` part holds `requestId` and `usage`.
    """
    in_subagents = "subagents" in path.parts or path.name.startswith("agent-")
    fallback_session = _fallback_session(path)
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
            if not isinstance(rec, dict):
                continue
            kind = rec.get("type")
            if kind == "assistant":
                msg = rec.get("message")
                if not isinstance(msg, dict):
                    continue
                usage, model = msg.get("usage"), msg.get("model")
                key = (str(msg.get("id") or ""), str(rec.get("requestId") or ""))
            elif kind == "attachment":
                att = rec.get("attachment")
                came = att.get("came") if isinstance(att, dict) and att.get("type") == "model_call" else None
                if not isinstance(came, dict):
                    continue
                usage, model = came.get("usage"), None
                key = ("model_call", str(came.get("requestId") or ""))
            else:
                continue
            when = parse_ts(rec.get("timestamp"))
            session = rec.get("sessionId") or fallback_session
            cwd = rec.get("cwd") or ""
            sidechain = bool(rec.get("isSidechain"))
            seat = seat_of(rec.get("entrypoint"), folder_seat)
            del rec  # nothing but the fields above is kept
            if not isinstance(usage, dict) or model == SYNTHETIC_MODEL:
                continue
            if not window.contains(when):
                continue
            if key[0] or key[1]:
                if key in seen:
                    continue
                seen.add(key)
            tokens = {f: _int(usage.get(k)) for f, k in USAGE_KEYS.items()}
            replies.append(Reply(seat, str(session), when, str(cwd), in_subagents or sidechain, tokens))
    return replies


def _int(value: object) -> int:
    return value if isinstance(value, int) and value > 0 else 0


@dataclasses.dataclass
class SessionStat:
    seat: str
    session: str
    group: str = ""
    start: dt.datetime | None = None
    end: dt.datetime | None = None
    main_replies: int = 0
    sub_replies: int = 0
    main: dict[str, int] = dataclasses.field(default_factory=lambda: dict.fromkeys(FIELDS, 0))
    sub: dict[str, int] = dataclasses.field(default_factory=lambda: dict.fromkeys(FIELDS, 0))
    first_cwd: tuple[tuple[bool, dt.datetime], str] | None = None

    @property
    def replies(self) -> int:
        return self.main_replies + self.sub_replies

    @property
    def tokens(self) -> dict[str, int]:
        return {f: self.main[f] + self.sub[f] for f in FIELDS}

    @property
    def total(self) -> int:
        return sum(self.tokens.values())

    def add(self, reply: Reply) -> None:
        if reply.subagent:
            self.sub_replies += 1
            bucket = self.sub
        else:
            self.main_replies += 1
            bucket = self.main
        for f in FIELDS:
            bucket[f] += reply.tokens[f]
        if reply.when is not None:
            self.start = reply.when if self.start is None else min(self.start, reply.when)
            self.end = reply.when if self.end is None else max(self.end, reply.when)
        # the session belongs where it was started: the cwd of its earliest main-thread reply wins
        rank = (reply.subagent, reply.when or dt.datetime.max.replace(tzinfo=dt.timezone.utc))
        if reply.cwd and (self.first_cwd is None or rank < self.first_cwd[0]):
            self.first_cwd = (rank, reply.cwd)


def collect(roots: dict[str, list[Path]], window: Window, root: Path, session_prefix: str | None = None) -> list[SessionStat]:
    """Session stats per seat. `roots` maps a folder seat to its folders; one dedupe set spans all of them, because
    Claude Desktop keeps the same transcript in the WSL folder and in its Windows folder."""
    stats: dict[tuple[str, str], SessionStat] = {}
    seen: set[tuple[str, str]] = set()
    for folder_seat, dirs in roots.items():
        for base in dirs:
            for path in transcript_files(base, window, session_prefix):
                for reply in read_replies(path, window, seen, folder_seat):
                    if session_prefix and not reply.session.startswith(session_prefix):
                        continue
                    stat = stats.setdefault((reply.seat, reply.session), SessionStat(reply.seat, reply.session))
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


def _replies(main: int, sub: int) -> str:
    return f"replies {main + sub:>4} ({main} main, {sub} sub)"


def report(stats: list[SessionStat], seats: list[str], multi_day: bool = False, missing: frozenset[str] = frozenset()) -> list[str]:
    """Per seat and group: one line per session sorted by total, then a total line per group."""
    lines: list[str] = []
    for seat in seats:
        mine = [s for s in stats if s.seat == seat]
        if not mine and seat in missing:
            lines.append(f"== {SOURCE_LABELS[seat]}: n/a (no transcript folder)")
            continue
        lines.append(f"== {SOURCE_LABELS[seat]}: {len(mine)} session(s), total {human(sum(s.total for s in mine))}")
        groups = sorted({s.group for s in mine}, key=lambda g: (g != PERSONAL, g))
        for group in groups:
            rows = sorted((s for s in mine if s.group == group), key=lambda s: s.total, reverse=True)
            lines.append(f"-- {group}")
            for s in rows:
                span = f"{_clock(s.start, multi_day)}-{_clock(s.end, multi_day)}"
                lines.append(
                    f"  {s.session[:8]}  {span:>{23 if multi_day else 11}}  {_replies(s.main_replies, s.sub_replies)}"
                    f"  {_cells(s.tokens)}  total {human(s.total):>6}"
                    f"  (main {human(sum(s.main.values()))}, sub {human(sum(s.sub.values()))})"
                )
            main, sub = _sum(rows, "main"), _sum(rows, "sub")
            tot = {f: main[f] + sub[f] for f in FIELDS}
            lines.append(
                f"  TOTAL {group}: {len(rows)} session(s), "
                f"{_replies(sum(s.main_replies for s in rows), sum(s.sub_replies for s in rows))}  {_cells(tot)}"
                f"  total {human(sum(tot.values()))}  (main {human(sum(main.values()))}, sub {human(sum(sub.values()))})"
            )
        if not mine:
            lines.append("  (no replies in the window)")
    lines.append("legend: in = input, out = output, cw = cache write, cr = cache read; times in Asia/Ho_Chi_Minh")
    return lines


def summary_line(stats: list[SessionStat], seats: list[str], label: str, missing: frozenset[str] = frozenset()) -> str:
    """One line with the personal totals only, per seat; no other group appears."""
    parts = []
    for seat in seats:
        if seat in missing and not any(s.seat == seat for s in stats):
            parts.append(f"{SOURCE_LABELS[seat]} n/a")
            continue
        rows = [s for s in stats if s.seat == seat and s.group == PERSONAL]
        main, sub = _sum(rows, "main"), _sum(rows, "sub")
        tot = {f: main[f] + sub[f] for f in FIELDS}
        n_main, n_sub = sum(s.main_replies for s in rows), sum(s.sub_replies for s in rows)
        parts.append(
            f"{SOURCE_LABELS[seat]} {len(rows)} session(s), {n_main + n_sub} replies ({n_main} main, {n_sub} sub), "
            f"in {human(tot['input'])} out {human(tot['output'])} cw {human(tot['cache_write'])} "
            f"cr {human(tot['cache_read'])}, total {human(sum(tot.values()))} (sub {human(sum(sub.values()))})"
        )
    return f"tokens {label} personal: " + "; ".join(parts)
