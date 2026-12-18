"""Logic for tools/jobs/check: validate the job pipeline and list what is due.

Deterministic, stdlib + PyYAML only, no LLM. The tool reads the data file and
never writes it. Spec: docs/spec.md section 5.2.

Guards added in ecosys#142:
- a booked interview (an open record with interview_on today or later) needs
  `level` and a prep file (`prep`, or interview-<id>-*.md next to the data);
- an e-mail application from DELIVERY_FROM on needs `delivery`; open records
  still `unconfirmed` or `bounced` are listed in DELIVERY TO CONFIRM;
- every section header carries its row count and the report ends with an END
  line, so a cut copy (head, tail, grep) shows that rows are missing;
- dropped() and lookup() answer "did we already apply, withdraw or skip this?".
"""

from __future__ import annotations

import datetime as dt
import re
from collections import Counter
from pathlib import Path
from typing import Any

import yaml

STAGES = (
    "lead", "applied", "screen", "interview", "offer", "accepted",
    "declined", "rejected", "withdrawn", "ghosted", "skipped",
)
# Stages that end the pipeline. ghosted can be revived, but is closed until then.
TERMINAL = frozenset({"accepted", "declined", "rejected", "withdrawn", "ghosted", "skipped"})
# Stages a history may start with.
START_STAGES = frozenset({"lead", "applied"})
TRANSITIONS = {
    "lead": {"applied", "skipped"},
    "applied": {"screen", "interview", "rejected", "withdrawn", "ghosted"},
    "screen": {"interview", "rejected", "withdrawn", "ghosted"},
    "interview": {"offer", "rejected", "withdrawn", "ghosted"},
    "offer": {"accepted", "declined"},
    "ghosted": {"screen", "interview"},
}
REQUIRED = (
    "id", "company", "role", "stage", "applied_on", "last_contact_on",
    "channel", "pay", "cv", "next", "notes",
)
OPTIONAL = (
    "history", "source", "link", "follow_up_on", "interview_on",
    "closed_reason", "hold_close", "hold_14d", "level", "prep", "delivery",
)
DATE_FIELDS = ("applied_on", "last_contact_on", "follow_up_on")
TEXT_FIELDS = ("company", "role", "channel", "pay", "cv", "next", "notes",
               "source", "link", "closed_reason", "hold_close", "hold_14d",
               "level", "prep", "delivery")
# The level of the role as read in the job post, checked before an interview
# is accepted (private jobs/strategy.md §3). senior gets a warning.
LEVELS = ("mid", "senior-confirmed-mid", "senior")
# Whether an e-mailed application reached the inbox (check for a bounce
# 5-10 min after sending).
DELIVERY = ("unconfirmed", "delivered", "bounced")
OPEN_DELIVERY = ("unconfirmed", "bounced")
# E-mail applications sent on or after this day must carry `delivery`
# (the rule starts after the data that predates it).
DELIVERY_FROM = dt.date(2026, 12, 19)
EMAIL_RE = re.compile(r"\b(e-?mail|mail)\b", re.IGNORECASE)
# Sections in report order; --section takes these keys.
SECTIONS = ("closures", "followups", "prep", "delivery", "next", "stages")
DROPPED_STAGES = ("withdrawn", "declined", "skipped")
# Days without contact before an applied/screen row is proposed as ghosted.
# Changed from 14 to 30 on 2026-11-12: foreign employers reply slowly.
CLOSURE_DAYS = 30
HOLD_FIELD = "hold_close"
# Deprecated name of HOLD_FIELD, still read (with a warning) until the data is renamed.
DEPRECATED_HOLD_FIELD = "hold_14d"
PREP_DAYS = 2  # 48 h, counted in calendar days from today
_WAIT_RE = re.compile(r"^\s*wait\b", re.IGNORECASE)


class DataError(Exception):
    """The data file cannot be read as a list of records."""


# ---------- loading and parsing ----------

def load_list(path: str | Path, what: str) -> list[Any]:
    p = Path(path)
    try:
        text = p.read_text(encoding="utf-8")
    except OSError as exc:
        raise DataError(f"cannot read {what} file {p}: {exc}") from exc
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise DataError(f"{what} file {p} is not valid YAML: {exc}") from exc
    if data is None:
        return []
    if not isinstance(data, list):
        raise DataError(f"{what} file {p} must be a YAML list at the top level")
    return data


def parse_date(value: Any) -> dt.date | None:
    """Return a date, None for empty, or raise ValueError."""
    if value is None or value == "":
        return None
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    if isinstance(value, str):
        s = value.strip()
        try:
            return dt.date.fromisoformat(s)
        except ValueError:
            return dt.datetime.fromisoformat(s).date()
    raise ValueError(f"not a date: {value!r}")


def step_on(step: dict) -> Any:
    """History date. YAML 1.1 reads an unquoted `on:` key as boolean True."""
    return step.get("on", step.get(True))


def is_wait(next_text: Any) -> bool:
    return not str(next_text or "").strip() or bool(_WAIT_RE.match(str(next_text)))


def label(rec: dict, width: int = 70) -> str:
    text = f"#{rec.get('id')} {rec.get('company', '')} — {rec.get('role', '')}"
    text = " ".join(text.split())
    return text if len(text) <= width else text[: width - 1] + "…"


# ---------- validation ----------

def find_prep(rec: dict, data_dir: Path | None) -> Path | None:
    """The prep file of a record: its `prep` path, else interview-<id>-*.md, in data_dir."""
    if data_dir is None:
        return None
    named = str(rec.get("prep") or "").strip()
    if named:
        path = Path(data_dir) / named
        return path if path.is_file() else None
    matches = sorted(Path(data_dir).glob(f"interview-{rec.get('id')}-*.md"))
    return matches[0] if matches else None


def is_email(rec: dict) -> bool:
    return bool(EMAIL_RE.search(str(rec.get("channel") or "")))


def _check_interview_fields(where: str, rec: dict, today: dt.date,
                            data_dir: Path | None) -> tuple[list[str], list[str]]:
    errs: list[str] = []
    warns: list[str] = []
    stage = rec.get("stage")
    level = rec.get("level")
    if level is not None and level not in LEVELS:
        errs.append(f"{where}: level must be one of {', '.join(LEVELS)}, got {level!r}")
    elif level == "senior":
        warns.append(f"{where}: level senior: confirm the role fits the target level before the "
                     "interview (private jobs/strategy.md §3)")
    delivery = rec.get("delivery")
    if delivery is not None and delivery not in DELIVERY:
        errs.append(f"{where}: delivery must be one of {', '.join(DELIVERY)}, got {delivery!r}")
    prep = rec.get("prep")
    prep_ok = False
    if isinstance(prep, str) and prep.strip():
        pp = Path(prep.strip())
        if pp.is_absolute() or ".." in pp.parts:
            errs.append(f"{where}: prep must be a path inside the data folder, got {prep!r}")
        else:
            prep_ok = True
    if stage in TERMINAL:
        return errs, warns
    if prep_ok and data_dir is not None and not (Path(data_dir) / prep.strip()).is_file():
        errs.append(f"{where}: prep file {prep} does not exist next to the data file")

    try:
        day = parse_date(rec.get("interview_on"))
    except ValueError:
        day = None  # reported by validate()
    if day is not None and day >= today:
        if level is None:
            errs.append(f"{where}: interview booked for {day} but 'level' is missing "
                        f"({', '.join(LEVELS)}): check the level in the job post first")
        if data_dir is not None and find_prep(rec, data_dir) is None and not (
                isinstance(prep, str) and prep.strip()):
            errs.append(f"{where}: interview booked for {day} but no prep file: write "
                        f"interview-{rec.get('id')}-<slug>.md next to the data file (or set 'prep') "
                        "in the same turn the interview is booked")
    elif stage == "interview":
        missing = [k for k in ("interview_on", "level") if rec.get(k) is None]
        if missing:
            warns.append(f"{where}: stage interview without {' and '.join(missing)}: "
                         "add them when the interview is booked")

    try:
        applied = parse_date(rec.get("applied_on"))
    except ValueError:
        applied = None
    if (is_email(rec) and stage not in ("lead", "skipped") and applied is not None
            and applied >= DELIVERY_FROM and delivery is None):
        errs.append(f"{where}: applied by e-mail on {applied} but 'delivery' is missing "
                    f"({', '.join(DELIVERY)}): check for a bounce 5-10 min after sending")
    return errs, warns


def validate(records: list[Any], today: dt.date,
             skipped: list[Any] | None = None,
             data_dir: Path | None = None) -> tuple[list[str], list[str]]:
    """Return (errors, warnings). Errors make the tool exit 1.

    data_dir (the folder of the data file) enables the prep file checks.
    """
    errors: list[str] = []
    warnings: list[str] = []
    seen: dict[int, int] = {}

    for idx, rec in enumerate(records):
        where = f"record[{idx}]"
        if not isinstance(rec, dict):
            errors.append(f"{where}: not a mapping")
            continue
        rid = rec.get("id")
        if isinstance(rid, bool) or not isinstance(rid, int):
            errors.append(f"{where}: id must be an integer, got {rid!r}")
        else:
            where = f"#{rid}"
            if rid in seen:
                errors.append(f"{where}: duplicate id (also record[{seen[rid]}])")
            else:
                seen[rid] = idx

        for key in REQUIRED:
            if key not in rec:
                errors.append(f"{where}: missing field '{key}'")
        for key in rec:
            if key not in REQUIRED and key not in OPTIONAL:
                warnings.append(f"{where}: unknown field '{key}'")
        if DEPRECATED_HOLD_FIELD in rec:
            if HOLD_FIELD in rec:
                warnings.append(f"{where}: both '{HOLD_FIELD}' and deprecated '{DEPRECATED_HOLD_FIELD}' are set; "
                                f"'{HOLD_FIELD}' is used, remove '{DEPRECATED_HOLD_FIELD}'")
            else:
                warnings.append(f"{where}: field '{DEPRECATED_HOLD_FIELD}' is deprecated, rename it to '{HOLD_FIELD}'")
        for key in TEXT_FIELDS:
            if key in rec and rec[key] is not None and not isinstance(rec[key], str):
                errors.append(f"{where}: '{key}' must be a string")
        if isinstance(rec.get("company"), str) and not rec["company"].strip():
            errors.append(f"{where}: company is empty")

        stage = rec.get("stage")
        if stage not in STAGES:
            errors.append(f"{where}: unknown stage {stage!r}")

        dates: dict[str, dt.date | None] = {}
        for key in DATE_FIELDS:
            if key in rec:
                try:
                    dates[key] = parse_date(rec[key])
                except ValueError:
                    errors.append(f"{where}: '{key}' is not an ISO date: {rec[key]!r}")
        if "interview_on" in rec:
            try:
                parse_date(rec["interview_on"])
            except ValueError:
                errors.append(f"{where}: 'interview_on' is not an ISO date/datetime: {rec['interview_on']!r}")

        applied = dates.get("applied_on")
        last = dates.get("last_contact_on")
        if stage in STAGES and stage not in ("lead", "skipped") and applied is None:
            warnings.append(f"{where}: stage {stage} but applied_on is empty")
        if applied and last and last < applied:
            warnings.append(f"{where}: last_contact_on {last} is before applied_on {applied}")
        for key in ("applied_on", "last_contact_on"):
            value = dates.get(key)
            if value and value > today:
                warnings.append(f"{where}: '{key}' {value} is after today {today}")
        if stage in TERMINAL and stage != "skipped" and not str(rec.get("closed_reason") or "").strip():
            warnings.append(f"{where}: closed stage {stage} without closed_reason")

        if "history" in rec:
            errors.extend(_check_history(where, rec.get("history"), stage))
        if stage in STAGES:
            errs, warns = _check_interview_fields(where, rec, today, data_dir)
            errors.extend(errs)
            warnings.extend(warns)

    if skipped is not None:
        errors.extend(_check_skipped(skipped, seen))
    return errors, warnings


def _check_history(where: str, history: Any, stage: Any) -> list[str]:
    errs: list[str] = []
    if not isinstance(history, list) or not history:
        return [f"{where}: history must be a non-empty list"]
    prev_stage = None
    prev_on = None
    for i, step in enumerate(history):
        w = f"{where}: history[{i}]"
        if not isinstance(step, dict):
            errs.append(f"{w}: not a mapping")
            return errs
        s = step.get("stage")
        if s not in STAGES:
            errs.append(f"{w}: unknown stage {s!r}")
            return errs
        raw_on = step_on(step)
        try:
            on = parse_date(raw_on)
        except ValueError:
            errs.append(f"{w}: 'on' is not an ISO date: {raw_on!r}")
            on = None
        if on is None and raw_on in (None, ""):
            errs.append(f"{w}: 'on' is missing")
        if prev_stage is None:
            if s not in START_STAGES:
                errs.append(f"{w}: history must start at lead or applied, not {s}")
        elif s not in TRANSITIONS.get(prev_stage, set()):
            errs.append(f"{w}: illegal transition {prev_stage} → {s}")
        if prev_on and on and on < prev_on:
            errs.append(f"{w}: date {on} is before the previous step {prev_on}")
        prev_stage, prev_on = s, on or prev_on
    if prev_stage != stage:
        errs.append(f"{where}: last history stage {prev_stage} does not match stage {stage}")
    return errs


def _check_skipped(skipped: list[Any], app_ids: dict[int, int]) -> list[str]:
    errs: list[str] = []
    seen: set[int] = set()
    for i, row in enumerate(skipped):
        w = f"skipped[{i}]"
        if not isinstance(row, dict):
            errs.append(f"{w}: not a mapping")
            continue
        for key in ("position", "reason"):
            if not isinstance(row.get(key), str) or not row[key].strip():
                errs.append(f"{w}: '{key}' must be a non-empty string")
        tid = row.get("tracker_id")
        if tid is not None:
            if isinstance(tid, bool) or not isinstance(tid, int):
                errs.append(f"{w}: tracker_id must be an integer")
            elif tid in app_ids:
                errs.append(f"{w}: tracker_id {tid} is also an application id")
            elif tid in seen:
                errs.append(f"{w}: duplicate tracker_id {tid}")
            else:
                seen.add(tid)
    return errs


# ---------- reports ----------

def _contact_basis(rec: dict) -> dt.date | None:
    dates = [d for d in (parse_date(rec.get("last_contact_on")), parse_date(rec.get("applied_on"))) if d]
    return max(dates) if dates else None


def hold_reason(rec: dict) -> str:
    """The closure hold text: hold_close, else the deprecated hold_14d, else ""."""
    for key in (HOLD_FIELD, DEPRECATED_HOLD_FIELD):
        if key in rec:
            return str(rec.get(key) or "").strip()
    return ""


def closures(records: list[dict], today: dt.date, days_limit: int = CLOSURE_DAYS,
             ) -> tuple[list[tuple[dict, int, dt.date]], list[dict]]:
    """Closure rule: applied/screen rows with no contact for days_limit days or more.

    Returns (proposed, held). held = would qualify but a hold reason is set.
    """
    proposed, held = [], []
    for rec in records:
        if rec.get("stage") not in ("applied", "screen"):
            continue
        basis = _contact_basis(rec)
        if basis is None:
            continue
        days = (today - basis).days
        if days < days_limit:
            continue
        if hold_reason(rec):
            held.append(rec)
        else:
            proposed.append((rec, days, basis))
    proposed.sort(key=lambda t: (-t[1], t[0]["id"]))
    return proposed, held


def closure_title(days_limit: int = CLOSURE_DAYS) -> str:
    return f"{days_limit}-DAY CLOSURES (proposed ghosted, Nghiep confirms)"


def week_bounds(today: dt.date) -> tuple[dt.date, dt.date]:
    monday = today - dt.timedelta(days=today.isoweekday() - 1)
    return monday, monday + dt.timedelta(days=6)


def followups(records: list[dict], today: dt.date) -> list[tuple[dict, dt.date, bool]]:
    """Open rows with follow_up_on in this ISO week (Mon–Sun) or overdue."""
    _, sunday = week_bounds(today)
    out = []
    for rec in records:
        if rec.get("stage") in TERMINAL:
            continue
        due = parse_date(rec.get("follow_up_on"))
        if due is None or due > sunday:
            continue
        out.append((rec, due, due < today))
    out.sort(key=lambda t: (t[1], t[0]["id"]))
    return out


def interview_prep(records: list[dict], today: dt.date) -> list[tuple[dict, str]]:
    """Open rows with interview_on from today through today + 2 days."""
    out = []
    for rec in records:
        if rec.get("stage") in TERMINAL:
            continue
        raw = rec.get("interview_on")
        day = parse_date(raw)
        if day is None:
            continue
        if today <= day <= today + dt.timedelta(days=PREP_DAYS):
            out.append((rec, str(raw)))
    out.sort(key=lambda t: (t[1], t[0]["id"]))
    return out


def stale_interviews(records: list[dict], today: dt.date) -> list[dict]:
    """Open rows whose interview_on is in the past: the stage likely needs an update."""
    return [r for r in records
            if r.get("stage") not in TERMINAL
            and (d := parse_date(r.get("interview_on"))) is not None and d < today]


def next_actions(records: list[dict]) -> list[dict]:
    rows = [r for r in records if r.get("stage") not in TERMINAL and not is_wait(r.get("next"))]
    order = {s: i for i, s in enumerate(STAGES)}
    rows.sort(key=lambda r: (-order.get(r.get("stage"), 0), r["id"]))
    return rows


def stage_counts(records: list[dict]) -> Counter:
    return Counter(r.get("stage") for r in records if isinstance(r, dict))


def to_confirm(records: list[dict]) -> list[dict]:
    """Open records whose e-mailed application is unconfirmed or bounced."""
    rows = [r for r in records
            if r.get("stage") not in TERMINAL and r.get("delivery") in OPEN_DELIVERY]
    rows.sort(key=lambda r: (r.get("delivery") != "bounced", r["id"]))
    return rows


def _rows(n: int) -> str:
    return f"{n} row" if n == 1 else f"{n} rows"


def build_sections(records: list[dict], today: dt.date, close_after_days: int = CLOSURE_DAYS,
                   data_dir: Path | None = None) -> list[tuple[str, list[str], int]]:
    """[(key, lines with the header first, row count)] in report order."""
    out: list[tuple[str, list[str], int]] = []

    proposed, held = closures(records, today, close_after_days)
    lines = [f"{closure_title(close_after_days)} · {len(proposed)} proposed, {len(held)} held"]
    if not proposed and not held:
        lines.append("  (none)")
    for rec, days, basis in proposed:
        lines.append(f"  {label(rec)} · {rec['stage']} · last contact {basis} · {days} days")
    for rec in held:
        lines.append(f"  held  {label(rec)} · {HOLD_FIELD}: {hold_reason(rec)}")
    out.append(("closures", lines, len(proposed) + len(held)))

    monday, sunday = week_bounds(today)
    fu = followups(records, today)
    lines = [f"FOLLOW-UPS DUE THIS WEEK ({monday} to {sunday}, plus overdue) · {_rows(len(fu))}"]
    if not fu:
        lines.append("  (none)")
    for rec, due, overdue in fu:
        flag = "OVERDUE " if overdue else ""
        lines.append(f"  {flag}{due} {label(rec)} · next: {rec.get('next', '')}")
    out.append(("followups", lines, len(fu)))

    prep = interview_prep(records, today)
    past = stale_interviews(records, today)
    lines = [f"INTERVIEW PREP (within 48h: {today} to {today + dt.timedelta(days=PREP_DAYS)}) · "
             f"{_rows(len(prep) + len(past))}"]
    if not prep and not past:
        lines.append("  (none)")
    for rec, when in prep:
        found = find_prep(rec, data_dir)
        prep_text = found.name if found else ("MISSING" if data_dir is not None else "?")
        lines.append(f"  {when} {label(rec)} · {rec['stage']} · level {rec.get('level') or 'MISSING'}"
                     f" · prep {prep_text}")
    for rec in past:
        lines.append(f"  past  {rec.get('interview_on')} {label(rec)} · stage still {rec['stage']}: update it")
    out.append(("prep", lines, len(prep) + len(past)))

    conf = to_confirm(records)
    lines = [f"DELIVERY TO CONFIRM (e-mailed applications not confirmed delivered) · {_rows(len(conf))}"]
    if not conf:
        lines.append("  (none)")
    for rec in conf:
        lines.append(f"  {rec['delivery']} {label(rec)} · {rec['stage']} · applied {rec.get('applied_on')}")
    out.append(("delivery", lines, len(conf)))

    na = next_actions(records)
    lines = [f"NEXT ACTIONS · {_rows(len(na))}"]
    if not na:
        lines.append("  (none)")
    for rec in na:
        lines.append(f"  {label(rec)} · {rec['stage']}")
        lines.append(f"      → {' '.join(str(rec['next']).split())}")
    out.append(("next", lines, len(na)))

    counts = stage_counts(records)
    lines = ["STAGES", "  " + " · ".join(f"{s} {counts[s]}" for s in STAGES if counts[s])]
    out.append(("stages", lines, sum(counts.values())))
    return out


def end_line(parts: list[str]) -> str:
    """The last line of every report. No END line in a copy means it was cut."""
    return "END jobs check · " + " · ".join(parts)


def render(records: list[Any], today: dt.date, errors: list[str], warnings: list[str],
           data_path: str, validate_only: bool = False, skipped_count: int | None = None,
           close_after_days: int = CLOSURE_DAYS, section: str | None = None,
           data_dir: Path | None = None) -> str:
    iso = today.isocalendar()
    out = [f"jobs check · data={data_path} · today={today} ({today:%a}, week {iso.year}-W{iso.week:02d})", ""]

    out.append("VALIDATION")
    extra = f", skipped list {skipped_count}" if skipped_count is not None else ""
    out.append(f"  {len(records)} records{extra}: {len(errors)} errors, {len(warnings)} warnings")
    out += [f"  ERROR   {e}" for e in errors]
    out += [f"  warning {w}" for w in warnings]
    if validate_only:
        out += ["", end_line(["validation only", f"{len(errors)} errors", f"{len(warnings)} warnings"])]
        return "\n".join(out) + "\n"
    if errors:
        out += ["", "Other sections skipped: fix the validation errors first.", "",
                end_line([f"stopped at {len(errors)} validation errors"])]
        return "\n".join(out) + "\n"

    parts = []
    for key, lines, count in build_sections(records, today, close_after_days, data_dir):
        if section is not None and key != section:
            continue
        out += [""] + lines
        parts.append(f"{key} {count}")
    out += ["", end_line(parts)]
    return "\n".join(out) + "\n"


# ---------- dropped and lookup ----------

def _full_label(rec: dict) -> str:
    return " ".join(f"#{rec.get('id')} {rec.get('company', '')} — {rec.get('role', '')}".split())


def render_dropped(records: list[dict], skipped: list[Any] | None) -> str:
    """Every withdrawn, declined or skipped record, and every skipped.yaml row, untruncated."""
    rows = [r for r in records if isinstance(r, dict) and r.get("stage") in DROPPED_STAGES]
    rows.sort(key=lambda r: (str(r.get("company", "")).lower(), r.get("id", 0)))
    skips = [s for s in (skipped or []) if isinstance(s, dict)]
    out = [f"DROPPED (stage {', '.join(DROPPED_STAGES)}) · {_rows(len(rows))}"]
    if not rows:
        out.append("  (none)")
    for rec in rows:
        why = " ".join(str(rec.get("closed_reason") or rec.get("notes") or "no reason recorded").split())
        out.append(f"  {_full_label(rec)} · {rec.get('stage')} · {why}")
    if skipped is not None:
        out += ["", f"SKIPPED POSTINGS (skipped.yaml) · {_rows(len(skips))}"]
        if not skips:
            out.append("  (none)")
        for row in skips:
            out.append(f"  {' '.join(str(row.get('position', '')).split())} · "
                       f"{' '.join(str(row.get('reason', '')).split())}")
    parts = [f"dropped {len(rows)}"] + ([f"skipped {len(skips)}"] if skipped is not None else [])
    out += ["", end_line(parts)]
    return "\n".join(out) + "\n"


def _norm(text: Any) -> str:
    return " ".join(str(text).split()).lower()


def lookup(term: str, records: list[Any], skipped: list[Any] | None,
           rules: list[str] | None) -> tuple[list[str], list[str], list[str]]:
    """Lines that mention term (any case): applications, skipped rows, rules lines."""
    needle = _norm(term)
    apps, skips, rule_hits = [], [], []
    for rec in records:
        if not isinstance(rec, dict):
            continue
        fields = [k for k, v in rec.items() if isinstance(v, str) and needle in _norm(v)]
        if fields:
            apps.append(f"  {_full_label(rec)} · {rec.get('stage')} · matched {', '.join(fields)}")
    for i, row in enumerate(skipped or []):
        if not isinstance(row, dict):
            continue
        if any(isinstance(v, str) and needle in _norm(v) for v in row.values()):
            skips.append(f"  skipped[{i}] {' '.join(str(row.get('position', '')).split())} · "
                         f"{' '.join(str(row.get('reason', '')).split())}")
    for n, line in enumerate(rules or [], start=1):
        if needle in _norm(line):
            rule_hits.append(f"  rules.md:{n} {line.strip()}")
    return apps, skips, rule_hits


def render_lookup(term: str, records: list[Any], skipped: list[Any] | None,
                  rules: list[str] | None) -> str:
    apps, skips, rule_hits = lookup(term, records, skipped, rules)
    out = [f"LOOKUP '{term}' · {len(apps) + len(skips) + len(rule_hits)} matches"]
    for title, lines, searched in (("applications", apps, True),
                                   ("skipped.yaml", skips, skipped is not None),
                                   ("rules.md", rule_hits, rules is not None)):
        out += ["", f"{title} · " + (_rows(len(lines)) if searched else "not searched (file not found)")]
        out += lines or (["  (none)"] if searched else [])
    out += ["", end_line([f"applications {len(apps)}",
                          f"skipped {len(skips) if skipped is not None else 'n/a'}",
                          f"rules {len(rule_hits) if rules is not None else 'n/a'}"])]
    return "\n".join(out) + "\n"
