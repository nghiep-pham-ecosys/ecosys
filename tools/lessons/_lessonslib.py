"""Parse the lesson logs and check that each lesson names a real guard.

A lesson is a `### <rule>` heading followed by bullets. Two bullets matter here:

- `- Seen: ...` (continuation lines indented): each distinct date (YYYY-MM-DD or YYYY-MM) is one occasion.
- `- Guard: ...`: what stops the mistake next time. The text is split into clauses on `;` (outside parentheses and
  backticks). A clause starts with its kind:

  | Kind | Meaning |
  |---|---|
  | `hook`, `ci`, `test`, `tool` | a machine check; `<kind> <repo> <path>` names another repo, else the path is here |
  | `pending <repo>#<n>` | a planned guard with an open issue or PR |
  | `not automatable — <reason>` | nothing mechanical can catch it; the reason has 3+ words |
  | `none: judgement/external/one-off <reason>` | the older spelling of the line above |
  | `text <where>` or anything else | a skill, ritual, runbook, template, memory or checklist: text only |

Rules (`check_log`):

- In the lesson log, a text-only guard with 2+ dates in Seen FAILS, unless `known-gaps.yaml` lists the lesson; with
  one date it WARNS. A `pending` guard WARNS when Seen has 2+ dates.
- In `guards.md`, every lesson outside the "Retired" section needs a machine guard; a retired lesson needs a
  `- Retired:` line instead.
- A path named in a machine clause for this repo must exist. Paths in other repos are not checked (not cloned in CI).
- `not automatable` without a reason, a missing Guard or a missing Seen line FAILS.
- A known gap whose lesson no longer fails (guarded, renamed or gone) FAILS, so the allowlist stays honest.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

MACHINE_KINDS = ("hook", "ci", "test", "tool")
DATE_RE = re.compile(r"(?<![\d-])(20\d\d-\d\d(?:-\d\d)?)(?![\d-])")
HEADING_RE = re.compile(r"^###\s+(.+?)\s*$")
SECTION_RE = re.compile(r"^##\s+(.+?)\s*$")
BULLET_RE = re.compile(r"^- \*{0,2}([A-Za-z][A-Za-z -]*?)\*{0,2}:\s?(.*)$")
NOT_AUTO_RE = re.compile(r"^not[ -]automatable\b\s*(?:(?:—|–|--|-|:)\s*(.*))?$", re.IGNORECASE)
NONE_KIND_RE = re.compile(r"^none:\s*(judgement|external|one-off)\b\s*(.*)$", re.IGNORECASE)
PENDING_RE = re.compile(r"^pending\s+([\w.-]+#\d+)", re.IGNORECASE)
PATH_RE = re.compile(r"^\.?[\w.-]+(?:/[\w.-]+)+/?$|^\.?[\w-][\w.-]*\.(?:py|md|yml|yaml|sh|json|toml|txt|cfg)$")

FAIL, WARN, OK = "FAIL", "WARN", "OK"


@dataclass
class Lesson:
    heading: str
    line: int
    section: str
    seen: str | None = None
    guard: str | None = None
    retired: str | None = None


@dataclass
class Finding:
    level: str  # FAIL or WARN
    source: str
    line: int
    heading: str
    message: str

    def render(self) -> str:
        return f"{self.level}: {self.source}:{self.line}: {self.heading}: {self.message}"


@dataclass
class Result:
    findings: list[Finding] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)

    def add(self, level: str, lesson: Lesson, source: str, message: str) -> None:
        self.findings.append(Finding(level, source, lesson.line, lesson.heading, message))

    def bump(self, key: str) -> None:
        self.counts[key] = self.counts.get(key, 0) + 1

    @property
    def failed(self) -> bool:
        return any(f.level == FAIL for f in self.findings)


def parse_lessons(text: str) -> list[Lesson]:
    """Return every `###` lesson with its section and the Seen, Guard and Retired bullets (continuations joined)."""
    lessons: list[Lesson] = []
    section = ""
    current: Lesson | None = None
    open_key: str | None = None
    in_fence = False
    for number, raw in enumerate(text.splitlines(), start=1):
        if raw.lstrip().startswith("```"):
            in_fence = not in_fence
            open_key = None
            continue
        if in_fence:
            continue
        m = SECTION_RE.match(raw)
        if m and not raw.startswith("###"):
            section, current, open_key = m.group(1), None, None
            continue
        m = HEADING_RE.match(raw)
        if m:
            current = Lesson(heading=m.group(1), line=number, section=section)
            lessons.append(current)
            open_key = None
            continue
        if current is None:
            continue
        m = BULLET_RE.match(raw)
        if m:
            key = m.group(1).strip().lower()
            open_key = key if key in ("seen", "guard", "retired") else None
            if open_key:
                value = m.group(2).strip()
                old = getattr(current, open_key)
                setattr(current, open_key, value if old is None else f"{old}; {value}")
            continue
        if open_key and raw.startswith((" ", "\t")) and raw.strip():
            setattr(current, open_key, f"{getattr(current, open_key)} {raw.strip()}".strip())
            continue
        open_key = None
    return lessons


def seen_dates(seen: str | None) -> set[str]:
    """Distinct dates in a Seen line. A month (2026-11) counts as its own occasion."""
    return set(DATE_RE.findall(seen or ""))


def split_clauses(guard: str) -> list[str]:
    """Split on `;` outside parentheses and backticks."""
    clauses, depth, tick, buf = [], 0, False, []
    for ch in guard:
        if ch == "`":
            tick = not tick
        elif not tick and ch == "(":
            depth += 1
        elif not tick and ch == ")" and depth:
            depth -= 1
        if ch == ";" and depth == 0 and not tick:
            clauses.append("".join(buf).strip())
            buf = []
            continue
        buf.append(ch)
    clauses.append("".join(buf).strip())
    return [c for c in clauses if c]


def _first_word(clause: str) -> str:
    word = clause.split(None, 1)[0] if clause.split() else ""
    return word.strip("`*:").lower()


@dataclass
class GuardInfo:
    kind: str  # machine, pending, not-automatable, text, empty
    problems: list[str] = field(default_factory=list)
    paths: list[str] = field(default_factory=list)  # paths in this repo named by machine clauses


def path_tokens(clause: str) -> list[str]:
    out = []
    for word in re.split(r"[\s,()]+", clause):
        word = word.strip("`'\";:").rstrip(".")
        word = word.split("::", 1)[0]
        if word and "#" not in word and "://" not in word and PATH_RE.match(word):
            out.append(word)
    return out


def classify_guard(guard: str | None, repos: set[str]) -> GuardInfo:
    if guard is None or not guard.strip():
        return GuardInfo("empty")
    text = guard.strip()
    m = NOT_AUTO_RE.match(text)
    if m:
        reason = (m.group(1) or "").strip()
        info = GuardInfo("not-automatable")
        if len(reason.split()) < 3:
            info.problems.append("`not automatable` needs a reason of 3+ words after the dash")
        return info
    m = NONE_KIND_RE.match(text)
    if m:
        info = GuardInfo("not-automatable")
        if len(m.group(2).split()) < 3:
            info.problems.append(f"`none: {m.group(1)}` needs a reason of 3+ words")
        return info
    clauses = split_clauses(text)
    machine, pending = False, False
    paths: list[str] = []
    for clause in clauses:
        word = _first_word(clause)
        if word in MACHINE_KINDS:
            machine = True
            rest = clause.split(None, 1)[1] if len(clause.split(None, 1)) > 1 else ""
            target = rest.split(None, 1)[0].strip("`,") if rest.split() else ""
            if target in repos and target != "ecosys":
                continue  # a path in another repo: not cloned in CI, not checked
            paths.extend(path_tokens(rest))
        elif PENDING_RE.match(clause):
            pending = True
    if machine:
        return GuardInfo("machine", paths=paths)
    if pending:
        return GuardInfo("pending")
    return GuardInfo("text")


def load_repo_names(root: Path) -> set[str]:
    names: set[str] = set()
    for rel in ("repos.yaml", "private/ops/repos.private.yaml"):
        p = root / rel
        if not p.is_file():
            continue
        try:
            data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError:
            continue
        for item in data.get("repos", []) if isinstance(data, dict) else []:
            if isinstance(item, dict) and item.get("name"):
                names.add(str(item["name"]))
    return names


def load_known_gaps(path: Path) -> dict[str, dict]:
    """`gaps:` list of {lesson, followup, issue?}. A missing file means no gaps."""
    if not path.is_file():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    gaps = data.get("gaps", []) if isinstance(data, dict) else None
    if not isinstance(gaps, list):
        raise ValueError(f"{path}: `gaps` must be a list")
    out: dict[str, dict] = {}
    for item in gaps:
        if not isinstance(item, dict) or not item.get("lesson") or not item.get("followup"):
            raise ValueError(f"{path}: every gap needs `lesson` and `followup`")
        out[str(item["lesson"])] = item
    return out


def check_log(lessons: list[Lesson], source: str, root: Path, repos: set[str], *, guards_file: bool,
              known_gaps: dict[str, dict], result: Result, used_gaps: set[str]) -> None:
    for lesson in lessons:
        result.bump("lessons")
        retired_section = lesson.section.lower().startswith("retired")
        if guards_file and retired_section:
            result.bump("retired")
            if not lesson.retired or len(lesson.retired.split()) < 3:
                result.add(FAIL, lesson, source, "a retired lesson needs a `- Retired: <date> <reason>` line")
            continue
        if lesson.seen is None or not lesson.seen.strip():
            result.add(FAIL, lesson, source, "no `- Seen:` line")
        dates = seen_dates(lesson.seen)
        info = classify_guard(lesson.guard, repos)
        for problem in info.problems:
            result.add(FAIL, lesson, source, problem)
        for rel in info.paths:
            if not (root / rel.rstrip("/")).exists():
                result.add(FAIL, lesson, source, f"the guard names `{rel}`, which does not exist in this repo")
        if info.kind == "empty":
            result.add(FAIL, lesson, source, "no `- Guard:` line")
            result.bump("text-only")
            continue
        if guards_file:
            if info.kind != "machine":
                result.add(FAIL, lesson, source,
                           "guards.md holds only lessons with a merged hook, ci, test or tool guard")
            result.bump("guarded")
            continue
        if info.kind == "machine":
            result.bump("guarded")
        elif info.kind == "not-automatable":
            result.bump("not-automatable")
        elif info.kind == "pending":
            result.bump("pending")
            if len(dates) >= 2:
                result.add(WARN, lesson, source, f"seen {len(dates)} times and the guard is still pending")
        else:
            result.bump("text-only")
            if len(dates) >= 2:
                if lesson.heading in known_gaps:
                    used_gaps.add(lesson.heading)
                    result.bump("known-gaps")
                    gap = known_gaps[lesson.heading]
                    result.add(WARN, lesson, source,
                               f"KNOWN GAP (seen {len(dates)} times, text-only guard): {gap.get('followup')}"
                               + (f" [{gap['issue']}]" if gap.get("issue") else ""))
                else:
                    result.add(FAIL, lesson, source,
                               f"seen {len(dates)} times with a text-only guard: build a hook, ci, test or tool "
                               "check, write `pending <repo>#<n>`, `not automatable — <reason>`, or list it in "
                               "tools/lessons/known-gaps.yaml")
            else:
                result.add(WARN, lesson, source, "text-only guard (seen once): a second Seen line makes this fail")


def run(root: Path, log: Path, guards: Path | None, gaps_path: Path) -> Result:
    result = Result()
    repos = load_repo_names(root)
    known_gaps = load_known_gaps(gaps_path)
    used: set[str] = set()
    sources = [(log, False)] + ([(guards, True)] if guards is not None and guards.is_file() else [])
    for path, is_guards in sources:
        lessons = parse_lessons(path.read_text(encoding="utf-8"))
        check_log(lessons, _rel(path, root), root, repos, guards_file=is_guards, known_gaps=known_gaps,
                  result=result, used_gaps=used)
    for heading in sorted(set(known_gaps) - used):
        dummy = Lesson(heading=heading, line=0, section="")
        result.add(FAIL, dummy, _rel(gaps_path, root),
                   "known gap no longer matches a failing lesson (guarded, renamed or gone): remove it")
    return result


def _rel(path: Path, root: Path) -> str:
    try:
        return str(path.resolve().relative_to(root.resolve()))
    except ValueError:
        return str(path)
