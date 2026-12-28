"""One-call morning gather for the daily-start ritual (ecosys#176).

`tools/session/morning` runs every local fact source of the morning report in parallel, prints at most
MAX_LINES short Vietnamese lines (each names its source) and writes the full detail to
`.tmp-session/morning-<date>.md` at the workspace root. It decides the seat (Team or Pro) and the weekend skips
itself from SKIPS, the one table of what each seat and day leaves out (one owner per section, ecosys#193; on the Pro
seat no local source runs today, they all belong to CC Team sections). It never calls a connector (calendar, day-job
trackers, Gmail) and never writes day-job data: it prints one `kết nối:` line that names what the session still calls.

Every source is optional. A missing tool or file, a timeout or a crash gives one `n/a` line, never a crash of the
gather. The output block in the file sits between BEGIN and END markers; text outside the block (a hand-written
report, the session's connector notes) is kept when the block is rewritten. A second run on the same date and seat within
REUSE_HOURS prints the stored summary unless `--fresh` (reuse assumes `--today` is the real date).

Stdlib + PyYAML only (sessions.yaml); every external command is injectable through Context for the tests.
"""

from __future__ import annotations

import concurrent.futures as cf
import dataclasses
import datetime as dt
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

MAX_LINES = 15
LINE_WIDTH = 170
REUSE_HOURS = 4
VN_TZ = dt.timezone(dt.timedelta(hours=7))  # Asia/Ho_Chi_Minh, no daylight saving time
WEEKDAY_VI = ("T2", "T3", "T4", "T5", "T6", "T7", "CN")
WT_MARKERS = (os.path.join(".tmp-session", "wt"), os.path.join(".claude", "worktrees"))
TOKEN_VARS = ("GH_TOKEN", "GITHUB_TOKEN")
BEGIN = "<!-- morning:begin"
END = "<!-- morning:end -->"
# The client that runs this process (transcript records carry the same value in `entrypoint`; _tokenslib imports this).
ENTRYPOINT_VAR = "CLAUDE_CODE_ENTRYPOINT"
DESKTOP_ENTRYPOINTS = frozenset({"claude-desktop"})
AUTH_SOURCE = "claude auth status"

# The numbered sections of skills/daily-start/SKILL.md §1.
SECTIONS = {
    1: "Lịch hôm nay", 2: "Mail tuyển dụng", 3: "Board", 4: "Jobs", 5: "Day job", 6: "Tin ngành",
    7: "Bài học hôm nay", 8: "Bài đăng", 9: "Bình luận", 10: "Trang theo dõi", 11: "Video hằng ngày",
    12: "Bình luận LinkedIn ra ngoài", 13: "Cộng đồng lớp học", 14: "Bài cộng đồng YouTube",
}

# The skip table (skills/daily-start: "One owner per step" and the Saturday/Sunday rule; ecosys#193). One place,
# read by plan(), the seat and weekend lines and the owner check of session-start-check (.claude/hooks/_dailyjobs.py).
# A seat row: `sections` = the sections it leaves whole to the other seat; `parts` = the split sections, each with
# the label of the part it leaves to the other seat (so the other seat's row labels this seat's part); `label` = the
# other session. Every section is printed on exactly one seat, or split with a part label on both (skip_problems).
SEATS = ("team", "pro")
SKIPS = {
    "team": {"sections": (2, 6, 10, 12),
             "parts": {8: "X + FB cá nhân", 9: "LinkedIn + X", 13: "đăng gói", 14: "đăng bài"},
             "label": "phiên Pro"},
    "pro": {"sections": (1, 3, 4, 5, 7, 11),
            "parts": {8: "kênh API", 9: "YouTube + FB Page", 13: "dựng gói", 14: "soạn bài"},
            "label": "CC Team"},
    "weekend": {"sections": (2, 5, 6, 8, 9, 12), "label": "bỏ T7/CN"},
}

# Sections the session still gathers through a connector: (name, the seat whose part needs it in a split section,
# None = the whole section). Then the Chrome steps (Pro seat only; its parts of the split sections are the Chrome ones).
CONNECTORS = {1: ("lịch", None), 2: ("Gmail", None), 5: ("day-job", None), 6: ("Gmail", None), 9: ("Gmail", "pro")}
CHROME = (6, 8, 9, 12, 13, 14)
# Steps the session runs itself after the gather, in the order it runs them (page rebuild first, then comments,
# then the upload check); section 9 is also a connector and a Chrome step.
SESSION_STEPS = ((10, "trang"), (9, "comments"), (11, "kiểm upload"))


# --------------------------------------------------------------------------
# Context, seat and plan
# --------------------------------------------------------------------------

@dataclasses.dataclass
class Context:
    root: Path                      # workspace root (private/ops lives under it)
    today: dt.date
    now: dt.datetime                # aware, VN time
    seat: str = "pro"               # "team" or "pro"
    seat_source: str = AUTH_SOURCE
    python: str = "python3"
    gh: list[str] | None = None     # gh command prefix; None = not found
    just: list[str] | None = None   # just command prefix; None = not found
    env: dict | None = None
    home: Path | None = None        # holds .claude/projects; None = the user's home

    @property
    def weekend(self) -> bool:
        return self.today.weekday() >= 5

    @property
    def tomorrow(self) -> dt.date:
        return self.today + dt.timedelta(days=1)


def workspace_root(path: Path) -> Path:
    """The workspace root: the folder a lane or desktop worktree belongs to, else the folder itself."""
    text = os.path.normpath(str(path)) + os.sep
    for marker in WT_MARKERS:
        idx = text.find(os.sep + marker + os.sep)
        if idx > 0 and text[idx + len(marker) + 2:].strip(os.sep):
            return Path(text[:idx])
    return Path(os.path.normpath(str(path)))


def vn_now() -> dt.datetime:
    return dt.datetime.now(VN_TZ)


def clean_env(source: dict | None = None) -> dict:
    """os.environ without GH_TOKEN and GITHUB_TOKEN, so gh uses its own login."""
    return {k: v for k, v in (source if source is not None else os.environ).items() if k not in TOKEN_VARS}


def find_just() -> list[str] | None:
    found = shutil.which("just")
    if found:
        return [found]
    mise = Path.home() / ".local" / "bin" / "mise"
    return [str(mise), "exec", "--", "just"] if mise.is_file() else None


def detect_seat(cmd: list[str], env: dict | None = None, timeout: float = 15) -> tuple[str, str]:
    """("team" | "pro", source of the seat, shown in the header). A Claude Desktop session (CLAUDE_CODE_ENTRYPOINT) is
    the Pro seat and `cmd` does not run: `claude auth status` answers for the CLI login, not for the Desktop session.
    Any other entrypoint: `claude auth status` JSON, subscriptionType team = Team seat, anything else = Pro. Only
    subscriptionType is read; no other field is printed or stored."""
    entrypoint = (os.environ if env is None else env).get(ENTRYPOINT_VAR)
    if entrypoint in DESKTOP_ENTRYPOINTS:
        return "pro", f"{ENTRYPOINT_VAR}={entrypoint}"
    res = run(cmd, None, timeout, env)
    if res.status != "ok":
        return "pro", f"{' '.join(cmd[-2:])} {res.status}, coi như Pro"
    try:
        kind = str(json.loads(res.out).get("subscriptionType") or "").lower()
    except (ValueError, AttributeError):
        return "pro", f"{AUTH_SOURCE} không đọc được, coi như Pro"
    return ("team" if kind == "team" else "pro"), AUTH_SOURCE


def other_seat(seat: str) -> str:
    return "pro" if seat == "team" else "team"


def seat_state(seat: str, n: int, skips: dict | None = None) -> str:
    """State of section n on a seat, weekend aside: "run" (whole), "part" (this seat's part of a split section) or
    the other seat's name (left to it)."""
    row = (SKIPS if skips is None else skips).get(seat) or {}
    if n in row.get("sections", ()):
        return other_seat(seat)
    if n in (row.get("parts") or {}):
        return "part"
    return "run"


def skip_problems(skips: dict | None = None) -> list[str]:
    """One line per section the seat rows of the skip table do not give to exactly one seat (or split with a part
    label on both seats), and per row entry that names no section of SECTIONS. Empty = the table is sound."""
    skips = SKIPS if skips is None else skips
    problems = []
    for seat in SEATS:
        row = skips.get(seat) or {}
        for n in [*row.get("sections", ()), *(row.get("parts") or {})]:
            if n not in SECTIONS:
                problems.append(f"SKIPS[{seat!r}] names section {n}, which is not a section of daily-start §1")
        both = set(row.get("sections", ())) & set(row.get("parts") or {})
        for n in sorted(both):
            problems.append(f"SKIPS[{seat!r}] both skips and splits section {n}")
    for n, name in SECTIONS.items():
        states = {seat: seat_state(seat, n, skips) for seat in SEATS}
        if all(st == "part" for st in states.values()):
            if all(str((skips.get(seat) or {}).get("parts", {}).get(n) or "").strip() for seat in SEATS):
                continue
            problems.append(f"section {n} ({name}) is split but a seat has no part label")
            continue
        runs = [seat for seat, st in states.items() if st == "run"]
        if len(runs) == 1 and states[other_seat(runs[0])] == runs[0]:
            continue
        shown = ", ".join(f"{seat} {st}" for seat, st in states.items())
        problems.append(f"section {n} ({name}) is not printed on exactly one seat ({shown}); "
                        f"give it to one seat or split it with a part label on both")
    return problems


def plan(seat: str, day: dt.date) -> dict[int, str]:
    """State of every section: "run", "part" (this seat's part of a split section), "pro" or "team" (left to that
    seat) or "weekend" (skipped on Sat/Sun). Weekend skips win over the seat skips."""
    out = {n: seat_state(seat, n) for n in SECTIONS}
    if day.weekday() >= 5:
        for n in SKIPS["weekend"]["sections"]:
            out[n] = "weekend"
    return out


def does(states: dict[int, str], seat: str, n: int, part: str | None = None) -> bool:
    """True when the seat does section n: the whole section, or its part of a split one. `part` names the seat
    whose part a step belongs to (None: either part)."""
    return states[n] == "run" or (states[n] == "part" and part in (None, seat))


def _numbers(nums) -> str:
    return ", ".join(str(n) for n in nums)


def skip_lines(seat: str, day: dt.date) -> list[str]:
    """The seat line (what this seat leaves to the other session) and the weekend line, from SKIPS."""
    states = plan(seat, day)
    row = SKIPS.get(seat) or {}
    lines = []
    whole = [n for n in row.get("sections", ()) if states[n] == other_seat(seat)]
    parts = [f"{what} của mục {n}" for n, what in sorted((row.get("parts") or {}).items()) if states[n] == "part"]
    body = ", ".join(x for x in [(f"mục {_numbers(whole)}" if whole else ""), *parts] if x)
    if body:
        name = "Team" if seat == "team" else "Pro"
        lines.append(f"Ghế {name}: {body} = {row['label']} (daily-start, một chủ mỗi mục)")
    if day.weekday() >= 5:
        lines.append(f"T7/CN: bỏ mục {_numbers(SKIPS['weekend']['sections'])} "
                     f"(daily-start §1)")
    return lines


def connector_line(seat: str, day: dt.date) -> str:
    states = plan(seat, day)
    names: list[str] = []
    for n in sorted(CONNECTORS):
        name, part = CONNECTORS[n]
        if does(states, seat, n, part) and name not in names:
            names.append(name)
    return f"kết nối: {', '.join(names)} → gọi song song trong phiên" if names else "kết nối: không cần hôm nay"


def chrome_line(seat: str, day: dt.date) -> str | None:
    """Pro seat only: the Chrome steps left for the session."""
    if seat != "pro":
        return None
    states = plan(seat, day)
    left = [n for n in CHROME if does(states, seat, n, "pro")]
    return f"Chrome: mục {_numbers(left)} → làm trong phiên (chrome-recipes)" if left else None


def session_line(seat: str, day: dt.date) -> str | None:
    """The section steps the session still runs after the gather, for the sections this seat and day run."""
    states = plan(seat, day)
    left = [f"{what} (mục {n})" for n, what in SESSION_STEPS if does(states, seat, n)]
    return f"phiên: {', '.join(left)}" if left else None


def post_days(day: dt.date) -> int:
    """post_status --days: every day of the week so far (Mon=1 ... Sun=7), at least 3."""
    return max(3, day.isoweekday())


# --------------------------------------------------------------------------
# Running commands
# --------------------------------------------------------------------------

@dataclasses.dataclass
class Result:
    status: str          # ok | missing | timeout | error
    rc: int = 0
    out: str = ""
    err: str = ""
    note: str = ""

    @property
    def text(self) -> str:
        return self.out + ("\n" + self.err if self.err.strip() else "")


def run(argv: list[str], cwd: Path | None, timeout: float, env: dict | None = None) -> Result:
    """Run one command; never raises. `ok` covers any exit code: the parsers read rc themselves."""
    try:
        proc = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, errors="replace",
                              stdin=subprocess.DEVNULL, timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return Result("timeout", note=f"quá {timeout:g} s")
    except FileNotFoundError:
        return Result("missing", note=f"không thấy {argv[0]}")
    except Exception as exc:  # noqa: BLE001 - one n/a line, never a crash
        return Result("error", note=type(exc).__name__)
    return Result("ok", proc.returncode, proc.stdout, proc.stderr)


def _rel(ctx: Context, path: Path) -> str:
    try:
        return str(path.relative_to(ctx.root))
    except ValueError:
        return str(path)


@dataclasses.dataclass
class Section:
    key: str
    section: int | None      # daily-start section number; None for "hạn gần"
    line: str                # the summary line (without the number prefix)
    detail: str = ""         # Markdown for the file
    source: str = ""


def na(key: str, section: int | None, label: str, why: str, source: str) -> Section:
    return Section(key, section, f"{label}: n/a ({why}) ({source})", f"n/a: {why}", source)


def fence(text: str) -> str:
    return "~~~~text\n" + (text.rstrip() or "(trống)") + "\n~~~~"


# --------------------------------------------------------------------------
# Sources: each returns a Section; a missing tool or file gives n/a
# --------------------------------------------------------------------------

def src_sessions(ctx: Context) -> Section:
    """Today's rows of private/ops/plan/sessions.yaml: window and items."""
    label, source = "Lịch", "sessions.yaml"
    path = ctx.root / "private" / "ops" / "plan" / "sessions.yaml"
    if not path.is_file():
        return na("sessions", 1, label, f"không thấy {_rel(ctx, path)}", source)
    try:
        import yaml
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception as exc:  # noqa: BLE001
        return na("sessions", 1, label, f"đọc lỗi {type(exc).__name__}", source)
    rows = [r for r in (data.get("sessions") or []) if isinstance(r, dict)
            and ctx.today.isoformat() in str(r.get("day", ""))]
    if not rows:
        return Section("sessions", 1, f"{label}: không có dòng hôm nay ({source})", "Không có dòng hôm nay.", source)
    parts, detail = [], []
    for r in rows:
        window = str(r.get("window", "?")).split(" (")[0]
        items = [str(i) for i in (r.get("items") or [])]
        actor = "CC" if str(r.get("actor", "")).startswith("claude") else str(r.get("actor", "?"))
        status = " · có status" if r.get("status") else ""
        parts.append(f"{actor} {window}, {len(items)} việc{status}")
        detail.append(f"- {r.get('day')} · {r.get('actor')} · {r.get('window')}"
                      + (f" · status: {r.get('status')}" if r.get("status") else ""))
        detail += [f"  - {i}" for i in items]
    return Section("sessions", 1, f"{label}: cửa sổ {'; '.join(parts)} ({source})", "\n".join(detail), source)


def src_workflows(ctx: Context) -> Section:
    """Workflow runs of the ISO week next to `workflows_per_week` (ops#389). The files do not show which runs Nghiep
    asked for or that ran under ultracode (the limit leaves those out), so the line gives the total and says so."""
    import _workflowlib as wl  # here, not at the top: _workflowlib and _tokenslib import this module
    label, source = "Workflow", "wf_*.json"
    runs = wl.week_runs(ctx.root, ctx.today, ctx.home)
    limit, why = wl.weekly_limit(ctx.root)
    cap_text = f"trần {limit}" if limit is not None else f"trần n/a ({why})"
    if runs.problems:
        reason = "; ".join(runs.problems) + (f"; đọc được {runs.total} lượt" if runs.total else "")
        line = f"{label}: n/a ({reason}) / {cap_text} ({source})"
    else:
        line = f"{label}: {runs.total} lượt tuần này / {cap_text} (gồm lượt anh yêu cầu và ultracode; {source})"
    sunday = runs.monday + dt.timedelta(days=6)
    detail = [f"Tuần {runs.monday:%d/%m}–{sunday:%d/%m}, giờ Việt Nam, tính theo giờ bắt đầu; {cap_text}."]
    detail += [f"- Không đọc được: {p}" for p in runs.problems]
    for day, statuses in runs.per_day.items():
        if day > ctx.today and not statuses:
            continue  # a day still to come; with an older --today, later days with runs stay in the list
        count = str(sum(statuses.values()))
        if runs.problems:
            count = f"n/a (đọc được {count})"
        states = ", ".join(f"{k} {v}" for k, v in sorted(statuses.items()))
        detail.append(f"- {WEEKDAY_VI[day.weekday()]} {day:%d/%m}: {count}" + (f" ({states})" if states else ""))
    return Section("workflows", 1, line, "\n".join(detail), source)


def parse_ws_table(text: str) -> list[dict]:
    """Rows of the ws-status table as dicts keyed by the header names (fixed-width columns)."""
    lines = text.splitlines()
    start = next((i for i, ln in enumerate(lines) if ln.startswith("REPO ")), None)
    if start is None:
        return []
    header = lines[start]
    names = header.split()
    cols = [header.index(n) for n in names]
    rows = []
    for ln in lines[start + 1:]:
        if not ln.strip():
            break
        cells = []
        for i, c in enumerate(cols):
            end = cols[i + 1] if i + 1 < len(cols) else None
            cells.append(ln[c:end].strip() if len(ln) > c else "")
        rows.append(dict(zip(names, cells)))
    return rows


def src_ws(ctx: Context, timeout: float) -> Section:
    label, source = "Repo", "ws-status --ci"
    tool = ctx.root / "tools" / "ws" / "status"
    if not tool.is_file():
        return na("ws", 3, label, f"không thấy {_rel(ctx, tool)}", source)
    res = run([ctx.python, str(tool), "--ci"], ctx.root, timeout, ctx.env)
    if res.status != "ok":
        return na("ws", 3, label, res.note, source)
    rows = parse_ws_table(res.out)
    if not rows:
        return Section("ws", 3, f"{label}: n/a (exit {res.rc}, không có bảng) ({source})", fence(res.text), source)
    bad = [r["REPO"] for r in rows if r.get("DIRTY") != "0" or any(
        w in r.get("NOTE", "") for w in ("not ", "detached", "missing", "no origin", "upstream gone"))]
    red = [r["REPO"] for r in rows if r.get("CI", "").startswith(("failure", "cancelled", "timed_out"))]
    running = [r["REPO"] for r in rows if r.get("CI", "").startswith("running")]
    wts = len([ln for ln in res.out.splitlines() if ln.startswith("  ") and "worktree " in ln])
    stale = len([ln for ln in res.out.splitlines() if ln.startswith("  ") and "worktree " not in ln])
    parts = [f"{len(rows) - len(bad)}/{len(rows)} sạch trên nhánh chính"]
    if bad:
        parts.append(f"lệch: {', '.join(bad[:4])}")
    parts.append(f"CI đỏ {len(red)}" + (f" ({', '.join(red[:4])})" if red else ""))
    if running:
        parts.append(f"đang chạy {len(running)}")
    parts.append(f"worktree {wts}" + (f", nhánh cũ {stale}" if stale else ""))
    return Section("ws", 3, f"{label}: {', '.join(parts)} ({source})", fence(res.text), source)


def src_merged(ctx: Context, timeout: float) -> Section:
    """PRs merged in the org since yesterday (one gh search call)."""
    label, source = "Merge", "gh search prs"
    since = ctx.today - dt.timedelta(days=1)
    org = read_org(ctx.root)
    if not ctx.gh:
        return na("merged", 3, label, "không thấy gh", source)
    if not org:
        return na("merged", 3, label, "repos.yaml không có org", source)
    res = run([*ctx.gh, "search", "prs", "--owner", org, "--merged-at", f">={since.isoformat()}",
               "--json", "repository,number,title,closedAt", "-L", "100"], ctx.root, timeout, ctx.env)
    if res.status != "ok" or res.rc != 0:
        return na("merged", 3, label, res.note or f"exit {res.rc}", source)
    try:
        prs = json.loads(res.out or "[]")
    except ValueError:
        return na("merged", 3, label, "JSON lỗi", source)
    by_repo: dict[str, int] = {}
    for p in prs:
        name = (p.get("repository") or {}).get("name", "?")
        by_repo[name] = by_repo.get(name, 0) + 1
    top = ", ".join(f"{k} {v}" for k, v in sorted(by_repo.items(), key=lambda kv: (-kv[1], kv[0]))[:4])
    detail = "\n".join(f"- {(p.get('repository') or {}).get('name', '?')}#{p.get('number')} "
                       f"{p.get('closedAt', '')[:16]} {p.get('title', '')}" for p in prs) or "(không có)"
    line = f"{label}: {len(prs)} PR từ {since:%d/%m}" + (f" ({top})" if top else "") + f" ({source})"
    return Section("merged", 3, line, detail, source)


def read_org(root: Path) -> str | None:
    path = root / "repos.yaml"
    try:
        for ln in path.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^org:\s*([\w.-]+)", ln)
            if m:
                return m.group(1)
    except OSError:
        return None
    return None


def parse_board(text: str) -> dict[str, list[dict]]:
    """Board snapshot sections: status -> rows (dicts keyed by the table header)."""
    out: dict[str, list[dict]] = {}
    status, header = None, None
    for ln in text.splitlines():
        m = re.match(r"^## (.+?) \(\d+\)\s*$", ln)
        if m:
            status, header = m.group(1), None
            out[status] = []
            continue
        if status is None or not ln.startswith("|"):
            continue
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if header is None:
            header = [c.lower() for c in cells]
            continue
        if set(ln.replace("|", "").strip()) <= set("-: "):
            continue
        out[status].append(dict(zip(header, cells)))
    return out


def src_board(ctx: Context, timeout: float) -> Section:
    label, source = "Board", "board-export --stdout"
    tool = ctx.root / "tools" / "board" / "export"
    if not tool.is_file():
        return na("board", 3, label, f"không thấy {_rel(ctx, tool)}", source)
    res = run([ctx.python, str(tool), "--stdout"], ctx.root, timeout, ctx.env)
    if res.status != "ok":
        return na("board", 3, label, res.note, source)
    if res.rc != 0:
        return na("board", 3, label, f"exit {res.rc}: {first_line(res.text)}", source)
    board = parse_board(res.out)
    in_progress = board.get("In progress", [])
    due, overdue = [], []
    limit = ctx.today + dt.timedelta(days=7)
    for status, rows in board.items():
        if status in ("Done", "Dropped"):
            continue
        for r in rows:
            try:
                day = dt.date.fromisoformat(r.get("due", ""))
            except ValueError:
                continue
            if day < ctx.today:
                overdue.append((status, r))
            elif day <= limit:
                due.append((status, r))
    week = len(board.get("This week", []))
    parts = [f"{len(in_progress)} In progress", f"{len(due)} hạn ≤ 7 ngày"]
    if overdue:
        parts.append(f"{len(overdue)} quá hạn")
    parts.append(f"This week {week}")
    detail = [f"- In progress: {r.get('title')} {r.get('link', '')}" for r in in_progress]
    detail += [f"- Hạn {r.get('due')} [{s}]: {r.get('title')} {r.get('link', '')}" for s, r in due]
    detail += [f"- QUÁ HẠN {r.get('due')} [{s}]: {r.get('title')} {r.get('link', '')}" for s, r in overdue]
    summary = next((ln for ln in res.out.splitlines() if re.match(r"^\d+ items:", ln)), "")
    return Section("board", 3, f"{label}: {', '.join(parts)} ({source})",
                   (summary + "\n\n" if summary else "") + ("\n".join(detail) or "(không có mục nào)"), source)


JOB_SECTIONS = ("closures", "followups", "prep")


def parse_jobs_section(text: str, key: str) -> tuple[int | None, list[str], bool]:
    """(row count from the END line, row lines, has END line). The section is read to its END line."""
    rows, in_section, count, ended = [], False, None, False
    for ln in text.splitlines():
        if ln.startswith("END jobs check"):
            ended = True
            m = re.search(rf"\b{key} (\d+)", ln)
            count = int(m.group(1)) if m else None
            break
        if ln and not ln.startswith(" "):
            in_section = ln != "VALIDATION" and not ln.startswith("jobs check")
            continue
        if in_section and ln.strip() and ln.strip() != "(none)":
            rows.append(ln.strip())
    return count, rows, ended


def short_job(row: str) -> str:
    """`#id dd/mm stage` from a jobs-check row, no names (the line goes to chat)."""
    ident = re.search(r"#\d+", row)
    day = re.search(r"\d{4}-(\d{2})-(\d{2})", row)
    stage = re.search(r"· (applied|screen|interview|offer|lead|ghosted|[a-z-]+) ·", row)
    parts = [ident.group(0) if ident else "?"]
    if day:
        parts.append(f"{day.group(2)}/{day.group(1)}")
    if stage:
        parts.append(stage.group(1))
    return " ".join(parts)


def src_jobs(ctx: Context, timeout: float) -> Section:
    label, source = "Jobs", "jobs-check"
    tool = ctx.root / "tools" / "jobs" / "check"
    data = ctx.root / "private" / "ops" / "jobs" / "applications.yaml"
    for need in (tool, data):
        if not need.is_file():
            return na("jobs", 4, label, f"không thấy {_rel(ctx, need)}", source)
    argv = [ctx.python, str(tool), "--data", str(data), "--today", ctx.today.isoformat(), "--section"]
    with cf.ThreadPoolExecutor(len(JOB_SECTIONS)) as pool:
        results = dict(zip(JOB_SECTIONS, pool.map(lambda k: run(argv + [k], ctx.root, timeout, ctx.env),
                                                   JOB_SECTIONS)))
    parsed, detail, problems = {}, [], []
    for key, res in results.items():
        if res.status != "ok":
            problems.append(f"{key} {res.note}")
            continue
        count, rows, ended = parse_jobs_section(res.out, key)
        if res.rc == 1:
            problems.append("lỗi dữ liệu")
        elif res.rc != 0:
            problems.append(f"{key} exit {res.rc}")
        if not ended:
            problems.append(f"{key} bị cắt")
        parsed[key] = (count if count is not None else len(rows), rows)
        detail.append(f"### {key}\n\n" + fence(res.text))
    if not parsed:
        return na("jobs", 4, label, "; ".join(problems) or "không chạy được", source)
    parts = []
    if "closures" in parsed:
        parts.append(f"{parsed['closures'][0]} đề xuất đóng")
    if "followups" in parsed:
        n, rows = parsed["followups"]
        parts.append(f"{n} follow-up" + (f" ({', '.join(short_job(r) for r in rows[:3])})" if rows else ""))
    if "prep" in parsed:
        n, rows = parsed["prep"]
        parts.append(f"prep 48 h: {', '.join(short_job(r) for r in rows[:3])}" if rows else "prep 48 h: 0")
    if problems:
        parts.append("; ".join(sorted(set(problems))))
    return Section("jobs", 4, f"{label}: {', '.join(parts)} ({source})", "\n\n".join(detail), source)


DEADLINE_SUMMARY = re.compile(r"^deadlines: \S+\.\.\S+, (\d+) coming \((\d+) within 48 h\), (\d+) overdue")
DEADLINE_ITEM = re.compile(r"^(OVERDUE )?(\d{4})-(\d{2})-(\d{2})(?: (\d{2}:\d{2}))? (\S+?)(?: \[[^\]]+\])?: ")


def deadline_tag(line: str) -> str | None:
    """`id dd/mm[ HH:MM]` of one deadlines.py item line (no `what` text: the line goes to chat)."""
    m = DEADLINE_ITEM.match(line)
    if not m:
        return None
    when = f"{m.group(4)}/{m.group(3)}" + (f" {m.group(5)}" if m.group(5) else "")
    return f"{m.group(6)} {when}"


def src_deadlines(ctx: Context, timeout: float) -> Section:
    """private/ops/learn/deadlines.py --days 14 (ops#321): `OVERDUE ...` lines first, then
    `<YYYY-MM-DD[ HH:MM]> <id>: <what>` with ` !48h` at the end, then the summary line
    `deadlines: <from>..<to>, N coming (M within 48 h), K overdue`. Exit 0 for a listing, 2 for a bad file."""
    label, source = "Hạn gần", "deadlines.py --days 14"
    tool = ctx.root / "private" / "ops" / "learn" / "deadlines.py"
    if not tool.is_file():
        return na("deadlines", None, label, f"không thấy {_rel(ctx, tool)}", source)
    res = run([ctx.python, str(tool), "--days", "14"], tool.parent, timeout, ctx.env)
    if res.status != "ok":
        return na("deadlines", None, label, res.note, source)
    if res.rc != 0:
        return Section("deadlines", None, f"{label}: n/a (exit {res.rc}: {first_line(res.text)}) ({source})",
                       fence(res.text), source)
    lines = [ln.strip() for ln in res.out.splitlines() if ln.strip()]
    summary = next((DEADLINE_SUMMARY.match(ln) for ln in lines if DEADLINE_SUMMARY.match(ln)), None)
    if summary is None:
        return Section("deadlines", None, f"{label}: n/a (không có dòng tổng) ({source})", fence(res.text), source)
    coming, soon_n, overdue_n = (int(x) for x in summary.groups())
    overdue = [t for t in (deadline_tag(ln) for ln in lines if ln.startswith("OVERDUE ")) if t]
    soon = [t for t in (deadline_tag(ln) for ln in lines
                        if ln.endswith("!48h") and not ln.startswith("OVERDUE ")) if t]
    parts = [f"{coming} mục/14 ngày"]
    parts.append(f"{overdue_n} quá hạn" + (f" ({', '.join(overdue[:3])})" if overdue else ""))
    parts.append(f"{soon_n} trong 48 h" + (f" ({', '.join(soon[:3])})" if soon else ""))
    return Section("deadlines", None, f"{label}: {', '.join(parts)} ({source})", fence(res.text), source)


def src_study(ctx: Context, timeout: float) -> Section:
    label, source = "Sổ học", "check_sohoc --days 2, check_listening"
    learn = ctx.root / "private" / "ops" / "learn"
    cmds = {"sohoc": ["check_sohoc.py", "--days", "2"],
            "listening": ["check_listening.py", "--through", ctx.tomorrow.isoformat()]}
    parts, detail = [], []
    for key, args in cmds.items():
        name = "sổ học" if key == "sohoc" else "nghe"
        if not (learn / args[0]).is_file():
            parts.append(f"{name} n/a (không thấy {args[0]})")
            continue
        res = run([ctx.python, *args], learn, timeout, ctx.env)
        if res.status != "ok":
            parts.append(f"{name} n/a ({res.note})")
            continue
        detail.append(f"### {' '.join(args)} (exit {res.rc})\n\n" + fence(res.text))
        nums = re.findall(r"(\d+) (missing|problem)", res.out)
        if res.rc == 0:
            parts.append(f"{name} đủ" + (f" ({first_line(res.out)})" if not nums else ""))
        elif res.rc == 1:
            gap = nums[-1][0] if nums else "?"
            parts.append(f"{name} THIẾU {gap}")
        else:
            parts.append(f"{name} n/a (exit {res.rc})")
    line = f"{label}: {'; '.join(parts)} tới {ctx.tomorrow:%d/%m} ({source})"
    return Section("study", 7, line, "\n\n".join(detail) or "n/a", source)


def src_posts(ctx: Context, timeout: float) -> Section:
    days = post_days(ctx.today)
    label, source = "Bài đăng", f"post_status --days {days} --fetch"
    repo = ctx.root / "projects" / "lab-to-prod"
    tool = repo / "tools" / "post_status.py"
    if not tool.is_file():
        return na("posts", 8, label, f"không thấy {_rel(ctx, tool)}", source)
    res = run([ctx.python, str(tool), "--days", str(days), "--fetch"], repo, timeout, ctx.env)
    if res.status != "ok":
        return na("posts", 8, label, res.note, source)
    if res.rc > 1:
        return na("posts", 8, label, f"exit {res.rc}: {first_line(res.text)}", source)
    gaps = []
    for ln in res.out.splitlines():
        m = re.match(r"^GAP: (\d{4})-(\d{2})-(\d{2}) \S+ (\S+?):", ln)
        if m:
            gaps.append(f"{m.group(3)}/{m.group(2)} {m.group(4)}")
    total = re.search(r"(\d+) post\(s\) due", res.out)
    head = f"{total.group(1)} bài {days} ngày" if total else "?"
    line = f"{label}: {head}, thiếu {len(gaps)} kênh" + (f": {', '.join(gaps[:5])}" if gaps else "")
    if plan(ctx.seat, ctx.today)[8] == "part":
        row = SKIPS[ctx.seat]
        line += f"; {row['parts'][8]} = {row['label']}"
    return Section("posts", 8, f"{line} ({source})", fence(res.text), source)


def src_video(ctx: Context, timeout: float) -> Section:
    label, source = "Video", "just pending-cleanup"
    repo = ctx.root / "projects" / "nghiep-motion-studio"
    if not (repo / "justfile").is_file():
        return na("video", 11, label, f"không thấy {_rel(ctx, repo / 'justfile')}", source)
    if not ctx.just:
        return na("video", 11, label, "không thấy just", source)
    res = run([*ctx.just, "pending-cleanup"], repo, timeout, ctx.env)
    if res.status != "ok":
        return na("video", 11, label, res.note, source)
    if res.rc != 0:
        return na("video", 11, label, f"exit {res.rc}: {first_line(res.text)}", source)
    kinds = {"STAGED": "chờ finish-upload", "CLEAN": "chờ dọn", "WAIT": "chờ upload nốt"}
    counts = {k: sum(1 for ln in res.out.splitlines() if ln.startswith(k + " ")) for k in kinds}
    parts = [f"{counts[k]} {v}" for k, v in kinds.items() if counts[k]] or ["không job nào chờ"]
    return Section("video", 11, f"{label}: {', '.join(parts)} ({source})", fence(res.text), source)


def first_line(text: str) -> str:
    return next((ln.strip() for ln in text.splitlines() if ln.strip()), "không có output")[:80]


# --------------------------------------------------------------------------
# Gather, render, file
# --------------------------------------------------------------------------

TIMEOUTS = {"ws": 60, "merged": 30, "board": 45, "jobs": 30, "deadlines": 30, "study": 20, "posts": 45,
            "video": 30}


def gather(ctx: Context, timeouts: dict | None = None) -> list[Section]:
    """Run every source that today's plan gives this seat, in parallel; the order of the result is the report order.
    Each source belongs to a section (and, in a split section, to one seat's part); "hạn gần" goes with section 7
    (the learn deadlines). The Pro seat owns no local source today, so its gather may be empty."""
    t = {**TIMEOUTS, **(timeouts or {})}
    states = plan(ctx.seat, ctx.today)
    sources = [("sessions", 1, None, lambda: src_sessions(ctx)),
               ("workflows", 1, None, lambda: src_workflows(ctx)),
               ("ws", 3, None, lambda: src_ws(ctx, t["ws"])),
               ("merged", 3, None, lambda: src_merged(ctx, t["merged"])),
               ("board", 3, None, lambda: src_board(ctx, t["board"])),
               ("jobs", 4, None, lambda: src_jobs(ctx, t["jobs"])),
               ("deadlines", 7, None, lambda: src_deadlines(ctx, t["deadlines"])),
               ("study", 7, None, lambda: src_study(ctx, t["study"])),
               ("posts", 8, "team", lambda: src_posts(ctx, t["posts"])),
               ("video", 11, None, lambda: src_video(ctx, t["video"]))]
    jobs = [(key, fn) for key, n, part, fn in sources if does(states, ctx.seat, n, part)]
    if not jobs:
        return []
    with cf.ThreadPoolExecutor(len(jobs)) as pool:
        futures = [(key, pool.submit(fn)) for key, fn in jobs]
        out = []
        for key, fut in futures:
            try:
                out.append(fut.result())
            except Exception as exc:  # noqa: BLE001 - one n/a line, never a crash
                out.append(na(key, None, key, f"lỗi {type(exc).__name__}", key))
    return out


def header_line(ctx: Context) -> str:
    seat = "Team" if ctx.seat == "team" else "Pro"
    return (f"Gom sáng {WEEKDAY_VI[ctx.today.weekday()]} {ctx.today:%d/%m/%Y} {ctx.now:%H:%M} · ghế {seat} "
            f"({ctx.seat_source})")


MORE = re.compile(r" \(\+(\d+) dòng chỉ có trong file\)")


def cap(lines: list[str], tail: str, limit: int = MAX_LINES) -> list[str]:
    """At most `limit` lines, each at most LINE_WIDTH characters; `tail` (the file line) is always last."""
    lines = [ln if len(ln) <= LINE_WIDTH else ln[:LINE_WIDTH - 1] + "…" for ln in lines]
    room = limit - 1
    if len(lines) > room:
        extra = len(lines) - room
        lines = lines[:room]
        before = MORE.search(tail)  # a stored summary that was cut before: one total, not two notes
        if before:
            extra, tail = extra + int(before.group(1)), MORE.sub("", tail)
        tail = f"{tail} (+{extra} dòng chỉ có trong file)"
    return lines + [tail[:LINE_WIDTH]]


def section_lines(sections: list[Section]) -> list[str]:
    """One line per section. The Workflow count takes no line of its own, because a Team weekday already fills
    MAX_LINES: it joins the `1. Lịch` line, else the shortest line, that keeps the result within LINE_WIDTH."""
    shown = [(s, f"{s.section}. {s.line}" if s.section else s.line) for s in sections if s.key != "workflows"]
    lines = [text for _, text in shown]
    for extra in (s for s in sections if s.key == "workflows"):
        order = sorted(range(len(lines)), key=lambda i: (shown[i][0].key != "sessions", len(lines[i])))
        host = next((i for i in order if len(lines[i]) + 3 + len(extra.line) <= LINE_WIDTH), None)
        if host is None:
            lines.append(extra.line)
        else:
            lines[host] += f" · {extra.line}"
    return lines


def summary_lines(ctx: Context, sections: list[Section], file_label: str) -> list[str]:
    lines = [header_line(ctx), *skip_lines(ctx.seat, ctx.today)]
    lines += section_lines(sections)
    lines.append(connector_line(ctx.seat, ctx.today))
    for extra in (chrome_line(ctx.seat, ctx.today), session_line(ctx.seat, ctx.today)):
        if extra:
            lines.append(extra)
    return cap(lines, f"Chi tiết: {file_label}")


def render_block(ctx: Context, sections: list[Section], summary: list[str], elapsed: float) -> str:
    out = [f"{BEGIN} generated={ctx.now.isoformat(timespec='seconds')} seat={ctx.seat} -->",
           f"# Gom sáng {WEEKDAY_VI[ctx.today.weekday()]} {ctx.today:%d/%m/%Y} (just morning, {elapsed:.0f} s)",
           "", "## Tóm tắt", "", "~~~~text", *summary, "~~~~", ""]
    states = plan(ctx.seat, ctx.today)
    row, other = SKIPS.get(ctx.seat) or {}, SKIPS.get(other_seat(ctx.seat)) or {}
    left = []
    for n, st in states.items():
        if st == "weekend":
            left.append(f"{n}. {SECTIONS[n]}: {SKIPS['weekend']['label']}")
        elif st == "part":
            left.append(f"{n}. {SECTIONS[n]}: {row['parts'][n]} = {row['label']}; "
                        f"ghế này: {other.get('parts', {}).get(n, '?')}")
        elif st != "run":
            left.append(f"{n}. {SECTIONS[n]}: {row.get('label', st)}")
    if left:
        out += ["## Mục không gom", "", *[f"- {x}" for x in left], ""]
    for s in sections:
        label = s.line.split(":", 1)[0]
        title = f"{s.section}. {label}" if s.section else label
        out += [f"## {title} ({s.source})", "", s.detail.rstrip(), ""]
    out.append(END)
    return "\n".join(out) + "\n"


def merge_block(existing: str | None, block: str) -> str:
    """Replace the tool's block in the file, or put it on top; text outside the block is kept."""
    if not existing:
        return block
    start = existing.find(BEGIN)
    end = existing.find(END, start if start >= 0 else 0)
    if start >= 0 and end > start:
        rest = existing[end + len(END):]
        return existing[:start] + block + (rest[1:] if rest.startswith("\n") else rest)
    return block + "\n" + existing


def stored_summary(text: str) -> tuple[dt.datetime | None, str | None, list[str]]:
    """(generated time, seat, summary lines) of the tool's block in a morning file."""
    m = re.search(re.escape(BEGIN) + r" generated=(\S+)(?: seat=(\w+))?", text)
    if not m:
        return None, None, []
    try:
        when = dt.datetime.fromisoformat(m.group(1))
    except ValueError:
        return None, None, []
    block = text[m.start():]
    s = re.search(r"## Tóm tắt\n\n~~~~text\n(.*?)\n~~~~", block, re.S)
    return when, m.group(2), (s.group(1).splitlines() if s else [])


def reusable(path: Path, now: dt.datetime, seat: str, today: dt.date,
             hours: float = REUSE_HOURS) -> tuple[dt.datetime, list[str]] | None:
    """(generated time, stored summary) when the file's block is for the same seat and the same day and was
    generated less than `hours` ago, else None (gather again)."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    when, stored_seat, lines = stored_summary(text)
    if when is None or not lines or when.tzinfo is None or stored_seat != seat:
        return None
    if when.astimezone(VN_TZ).date() != today:
        return None
    age = now - when
    if dt.timedelta(0) <= age < dt.timedelta(hours=hours):
        return when, lines
    return None


def with_warning(warning: str | None, lines: list[str]) -> list[str]:
    """The summary with the day-list warning as its first line, still at most MAX_LINES. Applied when printing only:
    the warning is never stored in the morning file, so a rerun cannot replay an old one."""
    return cap([warning, *lines[:-1]], lines[-1]) if warning else lines


def reuse_lines(lines: list[str], when_note: str) -> list[str]:
    """The stored summary with its file line marked as reused (still at most MAX_LINES)."""
    body = lines[:-1] if lines and lines[-1].startswith("Chi tiết:") else lines
    tail = (lines[-1] if lines and lines[-1].startswith("Chi tiết:") else "Chi tiết: ?")
    return cap(body, f"{tail} · {when_note}")
