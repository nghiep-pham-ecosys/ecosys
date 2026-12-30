"""Today's fixed time slots per session (ecosys#196).

`tools/session/slots` prints one line per fixed slot of a day, sorted by time: `HH:MM  owner  what  (source)`. A
restarted session runs it once and sets its reminders again for the slots still ahead, without reading the plan files
itself. `--cron` prints the reminder lines for the future slots, those of the same minute merged into one; `--due`
prints the slots around now, for the prompt of a merged line. The tool never creates a reminder or writes a file.

Every time comes from a file, except the few fixed rules that live only in skill text (FIXED, each naming its skill
section). The owner of a slot follows the daily-start step it belongs to, through SKIPS, plan() and does() of
_morninglib: a step that no seat runs today (the Saturday/Sunday skips) gives no slot. Sources, all optional (a
missing file or a parse error gives one `n/a <source>` line, never a crash):

- posting schedules: Markdown tables `| Ngày | Thứ | Giờ | Kênh | Bài | ... |` (DD/MM dates): the repost schedule
  under private/ops, plus the paths listed under `schedules:` in private/ops/plan/slots.yaml and `--schedule`;
- the post log named by `post_log:` in slots.yaml: a scheduled post with a log row of that date is done (no reminder);
- private/ops/plan/sessions.yaml: today's Claude Code window;
- lab-to-prod: publish/config.yaml (`post_time`), the week's post front matter (`channels`, `short_publish_at`),
  content/<ISO week>/x-schedule.md (`## Wed 23 Dec, 08:30`) and the cron lines of youtube-upload.yml;
- the motion-studio work dir: `publish_at` of staged manifests (`*.staged.json`) and of `upload.json`.

Stdlib + PyYAML only. Source labels are file names, never full paths.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import os
import re
from pathlib import Path

import _morninglib as ml

VN_TZ = ml.VN_TZ
UTC = dt.timezone.utc
PAST = "[đã qua]"
DONE = "[đã đăng]"
NO_SLOT = "không có mốc"
# --due looks 10 min ahead and 20 min back: Claude Code may run a recurring reminder late (up to about 15 min) and
# never while a turn is running. Slots that share a minute are at least 60 min apart, so at most one hour matches.
DUE_BEFORE, DUE_AFTER = dt.timedelta(minutes=20), dt.timedelta(minutes=10)

# Paths under the workspace root. Real paths outside it (class schedules) are listed only in the private SLOTS_CONFIG.
REPOST_SCHEDULE = Path("private/ops/teaching/repost/schedule.md")
SLOTS_CONFIG = Path("private/ops/plan/slots.yaml")
SESSIONS_FILE = Path("private/ops/plan/sessions.yaml")
LAB = Path("projects/lab-to-prod")
UPLOAD_WORKFLOW = Path(".github/workflows/youtube-upload.yml")
WORK_DIR_ENV = "MOTION_STUDIO_WORK_DIR"
DEFAULT_WORK_DIR = Path.home() / ".cache" / "nghiep-motion-studio" / "work"

# Fixed slots that live only in skill text, not in a plan file: (time, section, part seat, owners when the section is
# None, what, source, only on a day with a lab-to-prod post).
FIXED = (
    # skills/daily-start/SKILL.md §1 step 8: an API channel still missing at 08:45 is dispatched without asking.
    ("08:45", 8, "team", (), "kiểm kênh API của bài hôm nay (post_status); thiếu thì dispatch publish.yml",
     "daily-start §1.8", True),
    # skills/daily-start/SKILL.md §1 "Approval windows" and the owner table row "Approval batches 12:30 and 21:00".
    ("12:30", None, None, ("team",), "lô duyệt 12:30: hỏi Nghiep một lần (AskUserQuestion)",
     "daily-start §1 Approval windows", False),
    ("12:30", None, None, ("pro",), "lô duyệt 12:30: nháp của phiên Pro đã nằm trong file lô",
     "daily-start §1 Approval windows", False),
    ("21:00", None, None, ("team",), "lô duyệt 21:00: hỏi Nghiep một lần (AskUserQuestion)",
     "daily-start §1 Approval windows", False),
    ("21:00", None, None, ("pro",), "lô duyệt 21:00: nháp của phiên Pro đã nằm trong file lô",
     "daily-start §1 Approval windows", False),
)

HEADERS = {"date": ("ngày", "date"), "time": ("giờ", "time"), "channel": ("kênh", "channel"),
           "post": ("bài", "post"), "approved": ("approved",)}
LOG_HEADERS = {"date": ("ngày", "date"), "channel": ("space", "kênh", "channel"), "post": ("bài", "post"),
               "link": ("link",)}
# A post cell starts with its id (`p01 Title`, `w3-quiz`); the log also writes `W3 Board 01: Title` for w3-b01.
POST_ID_RE = re.compile(r"[a-z]+\d+(?:-[a-z0-9]+)*(?![\w-])")
LONG_ID_RE = re.compile(r"(w\d+) (board|video) (\d+)\b")
TIME_RE = re.compile(r"\b(\d{1,2}):(\d{2})\b")
X_HEAD_RE = re.compile(r"^##\s+\w+\s+(\d{1,2})\s+([A-Za-z]{3})\w*,?\s+(\d{1,2}):(\d{2})")
CRON_RE = re.compile(r"""^\s*-\s*cron:\s*["']([^"']+)["']""")
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")


@dataclasses.dataclass(frozen=True, order=True)
class Slot:
    when: dt.datetime   # aware, VN time
    owner: str          # "team" or "pro"
    what: str
    source: str
    done: bool = False  # a scheduled post that the post log already has


@dataclasses.dataclass
class Context:
    root: Path
    day: dt.date
    now: dt.datetime                          # aware
    work_dir: Path | None = None
    schedules: tuple[Path, ...] = ()          # extra schedules from --schedule
    post_day: bool = False                    # set by the lab-to-prod source


class Gather:
    """Collects slots and n/a lines; owners come from the skip table of _morninglib."""

    def __init__(self, ctx: Context):
        self.ctx = ctx
        self.slots: set[Slot] = set()
        self.na: list[str] = []
        self.dropped = 0

    def at(self, hhmm: str | tuple[int, int]) -> dt.datetime:
        h, m = (int(x) for x in (hhmm.split(":") if isinstance(hhmm, str) else hhmm))
        return dt.datetime(self.ctx.day.year, self.ctx.day.month, self.ctx.day.day, h, m, tzinfo=VN_TZ)

    def owners(self, section: int | None, part: str | None, fixed: tuple = ()) -> list[str]:
        if section is None:
            return list(fixed)
        return [s for s in ml.SEATS if ml.does(ml.plan(s, self.ctx.day), s, section, part)]

    def add(self, when: dt.datetime, section: int | None, part: str | None, what: str, source: str,
            fixed: tuple = (), done: bool = False) -> None:
        owners = self.owners(section, part, fixed)
        if not owners:
            self.dropped += 1
        for owner in owners:
            self.slots.add(Slot(when.astimezone(VN_TZ), owner, what, source, done))


def _safe(g: Gather, source: str, fn) -> None:
    try:
        fn(g)
    except Exception as exc:  # noqa: BLE001 - every source is optional
        g.na.append(f"n/a {source}: đọc lỗi {type(exc).__name__}")


def _yaml(path: Path):
    import yaml
    return yaml.safe_load(path.read_text(encoding="utf-8"))


# --------------------------------------------------------------------------
# Posting schedules (step 13: CC Team builds the pack, Pro posts from it)
# --------------------------------------------------------------------------

def parse_table(text: str, headers: dict = HEADERS, required: tuple = ("date", "time")) -> list[dict]:
    """Rows of every Markdown table whose header has the required columns, keyed as in `headers`. A non-table line
    ends a table."""
    rows, header = [], None
    for line in text.splitlines():
        s = line.strip()
        if not s.startswith("|"):
            header = None
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if header is None:
            names = [c.lower() for c in cells]
            keys = {k: next((i for i, n in enumerate(names) if n in alias), None) for k, alias in headers.items()}
            if all(keys[k] is not None for k in required):
                header = keys
            continue
        if all(re.fullmatch(r":?-+:?", c) for c in cells if c):
            continue
        rows.append({k: (cells[i] if i is not None and i < len(cells) else "") for k, i in header.items()})
    return rows


def cell_date(cell: str, year: int) -> dt.date | None:
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", cell)
    try:
        if m:
            return dt.date(int(m[1]), int(m[2]), int(m[3]))
        m = re.match(r"^(\d{1,2})/(\d{1,2})(?:/(\d{4}))?$", cell)
        if m:
            return dt.date(int(m[3] or year), int(m[2]), int(m[1]))
    except ValueError:
        return None
    return None


def post_id(cell: str) -> str:
    """The id a post cell starts with, lower case, or "" when it starts with none."""
    text = cell.strip("`* ").lower()
    m = LONG_ID_RE.match(text)
    if m:
        return f"{m[1]}-{m[2][0]}{m[3]}"
    m = POST_ID_RE.match(text)
    return m[0] if m else ""


def channel_key(name: str) -> str:
    """The first word: the schedule and the log name one space differently (`Acme Files & Projects`, `Acme`)."""
    return (name.lower().split() or [""])[0]


def logged_posts(text: str, day: dt.date) -> set[tuple[str, str]]:
    """(post id, channel key) of the log rows of `day`. A row without a link is a failed try, not a post."""
    out = set()
    for r in parse_table(text, LOG_HEADERS, ("date", "channel", "post", "link")):
        date = (r["date"].split() or [""])[0]  # the cell also holds the time: `2026-03-04 08:20`
        if cell_date(date, day.year) == day and "://" in r["link"] and post_id(r["post"]):
            out.add((post_id(r["post"]), channel_key(r["channel"])))
    return out


def is_logged(row: dict, logged: set[tuple[str, str]]) -> bool:
    """True when every channel of a schedule row (`LinkedIn + Facebook`) has its own log row."""
    pid = post_id(row["post"])
    return bool(pid) and all((pid, channel_key(c)) in logged for c in row["channel"].split("+"))


def read_log(g: Gather, value) -> set[tuple[str, str]]:
    """The posts logged today; an unreadable log gives an n/a line and marks nothing."""
    if not value:
        return set()
    if not isinstance(value, str):
        g.na.append(f"n/a {SLOTS_CONFIG.name}: post_log phải là một đường dẫn")
        return set()
    path = g.ctx.root / Path(value).expanduser()
    try:
        if not path.is_file():
            g.na.append(f"n/a {path.name}: không thấy file, chưa biết bài nào đã đăng")
            return set()
        return logged_posts(path.read_text(encoding="utf-8"), g.ctx.day)
    except Exception as exc:  # noqa: BLE001
        g.na.append(f"n/a {path.name}: đọc lỗi {type(exc).__name__}, chưa biết bài nào đã đăng")
        return set()


def schedule_paths(g: Gather) -> tuple[list[Path], object]:
    """(schedule files, the `post_log` value of the private config)."""
    root = g.ctx.root
    paths = [root / REPOST_SCHEDULE]
    log = None
    config = root / SLOTS_CONFIG
    if config.is_file():
        try:
            data = _yaml(config) or {}
            log = data.get("post_log")
            listed = data.get("schedules") or []
            if not isinstance(listed, list):
                raise TypeError("schedules is not a list")
            paths += [(root / Path(str(p)).expanduser()) for p in listed]
        except Exception as exc:  # noqa: BLE001
            g.na.append(f"n/a {config.name}: đọc lỗi {type(exc).__name__}")
    else:
        g.na.append(f"n/a {config.name}: không có, lịch đăng lớp chưa khai (`schedules:` hoặc --schedule)")
    paths += [Path(p).expanduser() for p in g.ctx.schedules]
    seen, out = set(), []
    for p in paths:
        key = os.path.normpath(str(p))
        if key not in seen:
            seen.add(key)
            out.append(p)
    return out, log


def src_schedules(g: Gather) -> None:
    day = g.ctx.day
    firsts: list[tuple[dt.datetime, int, str]] = []
    paths, log = schedule_paths(g)
    logged = read_log(g, log)
    all_done = True
    for path in paths:
        if not path.is_file():
            g.na.append(f"n/a {path.name}: không thấy file")
            continue
        try:
            rows = [r for r in parse_table(path.read_text(encoding="utf-8")) if cell_date(r["date"], day.year) == day]
        except Exception as exc:  # noqa: BLE001
            g.na.append(f"n/a {path.name}: đọc lỗi {type(exc).__name__}")
            continue
        times = []
        for r in rows:
            m = TIME_RE.search(r["time"])
            if not m:
                continue
            when = g.at((int(m[1]), int(m[2])))
            times.append(when)
            held = " (CHƯA DUYỆT: giữ lại)" if "CHƯA DUYỆT" in r.get("approved", "").upper() else ""
            done = is_logged(r, logged)
            all_done = all_done and done
            g.add(when, 13, "pro", f"đăng {r['post'] or '?'} ({r['channel'] or '?'}) từ gói{held}", path.name,
                  done=done)
        if times:
            firsts.append((min(times), len(times), path.name))
    if firsts:
        first = min(t for t, _, _ in firsts)
        count = sum(n for _, n, _ in firsts)
        names = ", ".join(sorted({n for _, _, n in firsts}))
        g.add(first, 13, "team", f"gói đăng hôm nay phải sẵn trước giờ này ({count} bài)", names, done=all_done)


# --------------------------------------------------------------------------
# sessions.yaml (step 1)
# --------------------------------------------------------------------------

def src_sessions(g: Gather) -> None:
    path = g.ctx.root / SESSIONS_FILE
    if not path.is_file():
        g.na.append(f"n/a {path.name}: không thấy file")
        return
    data = _yaml(path) or {}
    for r in data.get("sessions") or []:
        if not isinstance(r, dict) or g.ctx.day.isoformat() not in str(r.get("day", "")):
            continue
        if not str(r.get("actor", "")).startswith("claude") or r.get("status"):
            continue
        window = str(r.get("window", ""))
        m = TIME_RE.search(window)
        if m:
            items = len(r.get("items") or [])
            g.add(g.at((int(m[1]), int(m[2]))), 1, None,
                  f"cửa sổ phiên CC {window.split(' (')[0]}: {items} việc", path.name)


# --------------------------------------------------------------------------
# lab-to-prod (step 8 posts, step 11 uploads and Shorts)
# --------------------------------------------------------------------------

def week_folder(day: dt.date) -> str:
    year, week, _ = day.isocalendar()
    return f"{year}-W{week:02d}"


def front_matter(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    import yaml
    data = yaml.safe_load(text[3:end if end > 0 else None]) or {}
    return data if isinstance(data, dict) else {}


def parse_iso(value) -> dt.datetime | None:
    if isinstance(value, dt.datetime):
        return value if value.tzinfo else value.replace(tzinfo=VN_TZ)
    try:
        when = dt.datetime.fromisoformat(str(value).strip())
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=VN_TZ)


def x_slots(text: str, day: dt.date) -> list[tuple[int, int]]:
    out = []
    for line in text.splitlines():
        m = X_HEAD_RE.match(line.strip())
        if m and int(m[1]) == day.day and m[2].lower() == MONTHS[day.month - 1]:
            out.append((int(m[3]), int(m[4])))
    return out


def cron_field(text: str, low: int, high: int) -> set[int]:
    out: set[int] = set()
    for part in text.split(","):
        body, _, step = part.partition("/")
        if body == "*":
            a, b = low, high
        elif "-" in body:
            a, b = (int(x) for x in body.split("-", 1))
        else:
            a = b = int(body)
        out.update(range(a, b + 1, int(step) if step else 1))
    return out


def cron_times(expr: str, day: dt.date) -> list[dt.datetime]:
    """VN times on `day` of a GitHub cron line (UTC). Day of month, month and weekday are all required to match."""
    f = expr.split()
    if len(f) != 5:
        return []
    minutes, hours = cron_field(f[0], 0, 59), cron_field(f[1], 0, 23)
    doms, months = cron_field(f[2], 1, 31), cron_field(f[3], 1, 12)
    dows = {d % 7 for d in cron_field(f[4], 0, 7)}
    out = []
    for offset in (-1, 0, 1):
        utc_day = day + dt.timedelta(days=offset)
        if utc_day.day not in doms or utc_day.month not in months or utc_day.isoweekday() % 7 not in dows:
            continue
        for h in sorted(hours):
            for m in sorted(minutes):
                vn = dt.datetime(utc_day.year, utc_day.month, utc_day.day, h, m, tzinfo=UTC).astimezone(VN_TZ)
                if vn.date() == day:
                    out.append(vn)
    return out


def src_lab(g: Gather) -> None:
    lab, day = g.ctx.root / LAB, g.ctx.day
    if not lab.is_dir():
        g.na.append("n/a lab-to-prod: không thấy repo")
        return
    config = lab / "publish" / "config.yaml"
    post_time = "08:30"
    try:
        post_time = str((_yaml(config) or {}).get("post_time") or post_time)
    except Exception as exc:  # noqa: BLE001
        g.na.append(f"n/a {config.name}: đọc lỗi {type(exc).__name__}, giờ đăng coi như {post_time}")
    weeks = {week_folder(day), week_folder(day - dt.timedelta(days=7))}
    for week in sorted(weeks):
        for post in sorted((lab / "content" / week).glob("*/post.md")):
            meta = front_matter(post)
            name = post.parent.name
            if str(meta.get("date", "")) == day.isoformat():
                g.ctx.post_day = True
                if "facebook" in (meta.get("channels") or []):
                    g.add(g.at(post_time), 8, "pro", f"chia sẻ bài Facebook Page {name} lên trang cá nhân",
                          "config.yaml post_time")
            short = parse_iso(meta.get("short_publish_at")) if meta.get("short_publish_at") else None
            if short and short.astimezone(VN_TZ).date() == day:
                g.add(short, 11, None, f"kiểm Short của bài {name} lên sóng", "post.md short_publish_at")
    xfile = lab / "content" / week_folder(day) / "x-schedule.md"
    if xfile.is_file():
        for hm in x_slots(xfile.read_text(encoding="utf-8"), day):
            g.add(g.at(hm), 8, "pro", "X: xem danh sách hẹn giờ và hồ sơ, chỉ đăng khi chưa có; rồi trả lời bằng link blog khi link trả 200", "x-schedule.md")
    workflow = lab / UPLOAD_WORKFLOW
    if not workflow.is_file():
        g.na.append(f"n/a {workflow.name}: không thấy file")
        return
    for line in workflow.read_text(encoding="utf-8").splitlines():
        m = CRON_RE.match(line)
        if m:
            for when in cron_times(m[1], day):
                utc = when.astimezone(UTC)
                g.add(when, 11, None, f"youtube-upload chạy (cron {utc:%H:%M} UTC): kiểm hàng đợi, trễ thì dispatch",
                      workflow.name)


# --------------------------------------------------------------------------
# motion-studio work dir (step 11: videos go public at publish_at)
# --------------------------------------------------------------------------

def video_items(path: Path) -> list[tuple[str, str]]:
    """(publish_at, file name) of every item in a staged manifest or an upload.json."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if path.name == "upload.json":
        items = [f for f in data.get("files") or [] if f.get("platform", "youtube") == "youtube"]
    else:
        items = (data.get("manifest") or {}).get("items") or []
    return [(str(i.get("publish_at") or ""), Path(str(i.get("path") or i.get("key") or "?")).name)
            for i in items if isinstance(i, dict)]


def src_studio(g: Gather) -> None:
    work = g.ctx.work_dir
    if work is None or not work.is_dir():
        g.na.append("n/a work dir motion-studio: không thấy thư mục")
        return
    by_time: dict[dt.datetime, set[str]] = {}
    bad = 0
    for job in sorted(p for p in work.iterdir() if p.is_dir()):
        for path in [*job.glob("*.staged.json"), job / "upload.json"]:
            if not path.is_file():
                continue
            try:
                items = video_items(path)
            except Exception:  # noqa: BLE001
                bad += 1
                continue
            for raw, name in items:
                when = parse_iso(raw) if raw else None
                if when and when.astimezone(VN_TZ).date() == g.ctx.day:
                    by_time.setdefault(when.astimezone(VN_TZ), set()).add(name)
    for when, names in by_time.items():
        g.add(when, 11, None, f"kiểm {len(names)} video lên sóng (publish_at)", "staged.json/upload.json")
    if bad:
        g.na.append(f"n/a {bad} file manifest: đọc lỗi")


def src_fixed(g: Gather) -> None:
    for hhmm, section, part, fixed, what, source, post_only in FIXED:
        if post_only and not g.ctx.post_day:
            continue
        g.add(g.at(hhmm), section, part, what, source, fixed)


SOURCES = (("lịch đăng", src_schedules), ("sessions.yaml", src_sessions), ("lab-to-prod", src_lab),
           ("work dir", src_studio), ("luật cố định", src_fixed))


def collect(ctx: Context) -> tuple[list[Slot], list[str], int]:
    """(sorted slots, n/a lines, slots dropped because no seat runs their step today)."""
    g = Gather(ctx)
    for label, fn in SOURCES:  # src_fixed runs after src_lab: it needs post_day
        _safe(g, label, fn)
    return sorted(g.slots), g.na, g.dropped


# --------------------------------------------------------------------------
# Output
# --------------------------------------------------------------------------

def pick(slots: list[Slot], seat: str) -> list[Slot]:
    return [s for s in slots if seat == "all" or s.owner == seat]


def is_ahead(ctx: Context, s: Slot) -> bool:
    return s.when > ctx.now and not s.done


def render(ctx: Context, slots: list[Slot], na: list[str], dropped: int, seat: str, seat_source: str = "") -> list[str]:
    ahead = [s for s in slots if is_ahead(ctx, s)]
    wd = ml.WEEKDAY_VI[ctx.day.weekday()]
    note = f" ({seat_source})" if seat_source else ""
    lines = [f"Mốc giờ {wd} {ctx.day:%d/%m/%Y} · ghế {seat}{note} · lúc {ctx.now.astimezone(VN_TZ):%H:%M} · "
             f"{len(slots)} mốc, còn {len(ahead)}"]
    for s in slots:
        mark = f"  {DONE}" if s.done else f"  {PAST}" if s.when <= ctx.now else ""
        lines.append(f"{slot_line(s)}{mark}")
    if not slots:
        lines.append("không có mốc giờ cố định hôm nay")
    if dropped:
        lines.append(f"bỏ {dropped} mốc: bước không ghế nào chạy hôm nay (T7/CN, daily-start §1)")
    return lines + na


def slot_line(s: Slot) -> str:
    return f"{s.when:%H:%M}  {s.owner:<4}  {s.what}  ({s.source})"


def cron_lines(ctx: Context, slots: list[Slot], na: list[str]) -> list[str]:
    """`minute hour[,hour...] day month *  prompt` for the slots still ahead; header and n/a lines start with `#`.

    One line per owner and minute of the hour, so a session creates few reminders (each creation prints its whole
    reminder list again, ecosys#184). A group of several slots gets a prompt that looks the slot up with --due; the
    prompt carries the date, because a recurring reminder may fire once more when it expires days later."""
    groups: dict[tuple[str, int], list[Slot]] = {}
    for s in slots:
        if is_ahead(ctx, s):
            groups.setdefault((s.owner, s.when.minute), []).append(s)
    lines = [f"# {ctx.day:%d/%m/%Y}: phút giờ ngày tháng *  lời nhắc. Dòng nhiều giờ (có dấu phẩy) = một nhắc lặp "
             "(recurring), dòng một giờ = nhắc một lần. Ngày và tháng cố định nên nhắc lặp tự dừng sau hôm nay"]
    for (owner, minute), group in groups.items():
        hours = ",".join(str(h) for h in sorted({s.when.hour for s in group}))
        if len(group) == 1:
            prompt = f"[mốc {group[0].when:%H:%M} · {owner}] {group[0].what} ({group[0].source})"
        else:
            prompt = (f"[mốc phút {minute:02d} · {owner}] chạy `just slots --due --seat {owner} --date {ctx.day}` rồi "
                      f"làm mốc :{minute:02d} nó in ra; \"{NO_SLOT}\" thì dừng")
        lines.append(f"{minute} {hours} {ctx.day.day} {ctx.day.month} *  {prompt}")
    return lines + [f"# {x}" for x in na]


def due_lines(ctx: Context, slots: list[Slot], na: list[str]) -> list[str]:
    """The slots around now (DUE_BEFORE, DUE_AFTER) that are not done, or one NO_SLOT line that counts the
    unreadable sources."""
    lines = [slot_line(s) for s in slots
             if not s.done and ctx.now - DUE_BEFORE <= s.when <= ctx.now + DUE_AFTER]
    return lines or [NO_SLOT + (f" ({len(na)} nguồn n/a: xem `just slots`)" if na else "")]
