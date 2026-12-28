"""Append one line to a block of the day's list under a file lock (ecosys#194).

The day's list (`.tmp-session/VIEC-HOM-NAY.md`, skill `session`) is written by two Claude Code sessions at once: the
CC Team session (TEAM block, Nghiep's decisions) and the Pro session (PRO block). A whole-file edit by one session
can drop a line the other wrote a moment before. `append_line` takes an exclusive lock on a sibling lock file,
re-reads the list inside the lock, inserts one new line at the end of the chosen block, and swaps the file in with
os.replace. Every other line stays byte for byte as it was.
"""

from __future__ import annotations

import datetime as dt
import fcntl
import os
import re
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

VN_TZ = dt.timezone(dt.timedelta(hours=7))  # Asia/Ho_Chi_Minh, no daylight saving time
LIST_NAME = "VIEC-HOM-NAY.md"
WT_MARKERS = (os.path.join(".tmp-session", "wt"), os.path.join(".claude", "worktrees"))
STATUS_MARKS = ("✅", "🔄", "⏳", "⛔", "🙋")
HEADER_DATE = re.compile(r"^#\s.*?(\d{2})/(\d{2})/(\d{4})")
# The date right before the session number is the list's own: the title rule of .claude/hooks/session-title.py.
HEADER_DATED = re.compile(r"^#\s.*?\b(\d{2})/(\d{2})/(\d{4})\s*·\s*S\d+\b")
HEADER_NUMBER = re.compile(r"^#\s.*?·\s*S(\d+)\b")
INDEX_REL = Path("private") / "ops" / "sessions" / "README.md"
INDEX_ROW = re.compile(r"^\|\s*S(\d+)\s*\|[ \t]*([\d-]*)", re.M)  # index row: `| S9 | 2026-03-02 | ...`


@dataclass(frozen=True)
class Block:
    name: str
    begin: str | None  # marker line that opens the block, if the block has markers
    end: str | None  # marker line that closes it
    heading: re.Pattern  # heading of the block (used when there are no markers)
    title: str  # heading text for --create


BLOCKS = {
    "pro": Block("pro", "<!-- PRO:BEGIN -->", "<!-- PRO:END -->", re.compile(r"^##\s+CC Pro\b"), "CC Pro"),
    "team": Block("team", "<!-- TEAM:BEGIN -->", "<!-- TEAM:END -->", re.compile(r"^##\s+CC Team\b"), "CC Team"),
    "decisions": Block("decisions", None, None, re.compile(r"^##\s+Nghiep['\u2019]s decisions\b", re.I),
                       "Nghiep's decisions"),
}
# Where --create puts a new block: before this heading when it exists, else at the end of the file.
NEXT_SESSION = re.compile(r"^##\s+Phiên sau\b")
# A heading-only block ends at the next level-1 or level-2 heading or at a block marker.
BLOCK_STOP = re.compile(r"^(#{1,2}\s|<!--\s*[A-Z]+:(BEGIN|END)\s*-->)")


class DayListError(Exception):
    """The list or the block is missing or malformed; the message says what to do."""


def vn_now() -> dt.datetime:
    return dt.datetime.now(VN_TZ)


def workspace_root(path: Path) -> Path:
    """The workspace root: the folder a lane or desktop worktree belongs to, else the folder itself."""
    text = os.path.normpath(str(path)) + os.sep
    for marker in WT_MARKERS:
        idx = text.find(os.sep + marker + os.sep)
        if idx > 0 and text[idx + len(marker) + 2:].strip(os.sep):
            return Path(text[:idx])
    return Path(os.path.normpath(str(path)))


def default_list(checkout: Path) -> Path:
    return workspace_root(checkout) / ".tmp-session" / LIST_NAME


def lock_path(path: Path) -> Path:
    return path.with_name("." + path.name + ".lock")


def format_line(text: str, now: dt.datetime) -> str:
    """`- HH:MM text`; a leading status mark goes first, as in the template (`- ✅ HH:MM item`)."""
    text = " ".join(text.split())
    if not text:
        raise DayListError("the line is empty")
    hhmm = now.astimezone(VN_TZ).strftime("%H:%M")
    for mark in STATUS_MARKS:
        if text.startswith(mark):
            rest = text[len(mark):].strip()
            return f"- {mark} {hhmm} {rest}".rstrip()
    return f"- {hhmm} {text}"


def _eol(lines: list[str]) -> str:
    for ln in lines:
        if ln.endswith("\r\n"):
            return "\r\n"
        if ln.endswith("\n"):
            return "\n"
    return "\n"


def _bare(line: str) -> str:
    return line.rstrip("\r\n")


def _last_content(lines: list[str], start: int, stop: int) -> int:
    """Index of the last non-blank line in lines[start:stop]; start itself when all others are blank."""
    for i in range(stop - 1, start, -1):
        if _bare(lines[i]).strip():
            return i
    return start


def find_insert(lines: list[str], block: Block) -> int | None:
    """The index the new line goes to, or None when the block is missing."""
    bare = [_bare(ln).strip() for ln in lines]
    if block.begin:
        starts = [i for i, ln in enumerate(bare) if ln == block.begin]
        if len(starts) > 1:
            raise DayListError(f"block {block.name}: {len(starts)} '{block.begin}' markers; keep one")
        if starts:
            b = starts[0]
            ends = [i for i in range(b + 1, len(bare)) if bare[i] == block.end]
            if not ends:
                raise DayListError(f"block {block.name}: '{block.begin}' has no '{block.end}' after it")
            return _last_content(lines, b, ends[0]) + 1
    heads = [i for i, ln in enumerate(lines) if block.heading.match(_bare(ln))]
    if len(heads) > 1:
        raise DayListError(f"block {block.name}: {len(heads)} headings match; keep one")
    if not heads:
        return None
    h = heads[0]
    stop = next((i for i in range(h + 1, len(lines)) if BLOCK_STOP.match(_bare(lines[i]))), len(lines))
    return _last_content(lines, h, stop) + 1


def new_block(block: Block, line: str) -> list[str]:
    body = [f"## {block.title}", line]
    return [block.begin, *body, block.end] if block.begin else body


def insert(lines: list[str], block: Block, line: str, create: bool) -> list[str]:
    """The new list of lines: one line added to the block (or a new block when create is set)."""
    eol = _eol(lines)
    idx = find_insert(lines, block)
    if idx is not None:
        out = list(lines)
        if idx > 0 and not out[idx - 1].endswith(("\n", "\r")):
            out[idx - 1] += eol  # the block ends on the last line of a file without a final newline
        out.insert(idx, line + eol)
        return out
    if not create:
        where = f"no '{block.begin}' marker and no '## {block.title}' heading" if block.begin \
            else f"no '## {block.title}' heading"
        raise DayListError(f"block {block.name} not found ({where}); fix the list, or pass --create to add the block")
    added = [ln + eol for ln in new_block(block, line)]
    pos = next((i for i, ln in enumerate(lines) if NEXT_SESSION.match(_bare(ln))), len(lines))
    out = list(lines)
    if pos > 0 and not out[pos - 1].endswith(("\n", "\r")):
        out[pos - 1] += eol
    return out[:pos] + added + out[pos:]


def header_date(lines: list[str]) -> dt.date | None:
    """The date of the list header: the one right before `· S<n>`, else the first; None when it is no real date."""
    for ln in lines[:5]:
        m = HEADER_DATED.match(_bare(ln)) or HEADER_DATE.match(_bare(ln))
        if m:
            try:
                return dt.date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
            except ValueError:
                return None
    return None


def header_number(lines: list[str]) -> int | None:
    """The session number of the list header (`# ... · S9`), or None."""
    return next((int(m.group(1)) for ln in lines[:5] if (m := HEADER_NUMBER.match(_bare(ln)))), None)


def day_number(root: Path, list_number: int | None, today: dt.date) -> int | None:
    """The session number of `today`, or None without a readable index row. One day has one number: a row dated today
    names it. Else it is the next one; the index gets its row only when a session ends, so the number of an old list
    that was never closed counts as used."""
    try:
        text = (root / INDEX_REL).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    rows = [(int(n), day) for n, day in INDEX_ROW.findall(text)]
    if not rows:
        return None
    of_today = [n for n, day in rows if day == today.isoformat()]
    return max(of_today) if of_today else max(list_number or 0, *(n for n, _ in rows)) + 1


def stale_warning(root: Path, today: dt.date) -> str | None:
    """One Vietnamese line when the day's list of this workspace is missing or its header date is not `today`, with
    today's session number and what each seat does; None when the list is today's. Reads only."""
    try:
        text = (root / ".tmp-session" / LIST_NAME).read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        state, number = "chưa có danh sách ngày", None
    else:
        lines = text.splitlines()
        date, number = header_date(lines), header_number(lines)
        if date == today:
            return None
        if date is None:
            state = "không đọc được ngày của danh sách ngày"
        else:
            state = f"danh sách ngày còn của {f'S{number} ' if number else ''}{date:%d/%m/%Y}"
    current = day_number(root, number, today)
    opening = f"; hôm nay là S{current}" if current else ""
    return (f"CẢNH BÁO: {state}{opening}. Ghế Team: mở danh sách mới trước. "
            f"Ghế Pro: nhờ phiên CC Team mở, chờ rồi mới gom.")


def _write_atomic(path: Path, data: str) -> None:
    mode = path.stat().st_mode & 0o7777
    fd, tmp = tempfile.mkstemp(prefix="." + path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def append_line(path: Path, block_name: str, text: str, now: dt.datetime | None = None, *,
                create: bool = False, use_lock: bool = True, hold: float = 0.0) -> tuple[str, list[str]]:
    """Append one line to a block; return (the line, the file's lines before the write).

    `use_lock` and `hold` exist for the concurrency tests only: `hold` sleeps between the read and the write to
    widen the race window, and `use_lock=False` proves the test fails without the lock.
    """
    block = BLOCKS[block_name]
    line = format_line(text, now or vn_now())
    if not path.is_file():
        raise DayListError(f"{path} not found; create the day's list first (skill session, 'The day's list')")
    lock = lock_path(path)
    with open(lock, "a", encoding="utf-8") as lk:
        if use_lock:
            fcntl.flock(lk.fileno(), fcntl.LOCK_EX)
        try:
            with open(path, encoding="utf-8", newline="") as fh:
                before = fh.read().splitlines(keepends=True)
            after = insert(before, block, line, create)
            if hold:
                time.sleep(hold)
            _write_atomic(path, "".join(after))
        finally:
            if use_lock:
                fcntl.flock(lk.fileno(), fcntl.LOCK_UN)
    return line, before
