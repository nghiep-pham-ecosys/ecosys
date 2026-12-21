#!/usr/bin/env python3
"""notion-guard: PreToolUse hook for the Notion MCP tools (ecosys#163).

Notion is a mirror: it takes only public-safe text and totals (data rules,
`private/ops/notion.yaml`). Session lines, Chat lines and sync writes kept
putting employer names, people names, pay figures and day-job names there,
and a text rule did not stop it (P7).

The hook sees every tool of the project Notion server (`mcp__notion-ecosys__`)
and of the claude.ai Notion connector (`mcp__claude_ai_Notion__`). Read tools
(READ_RE: fetch, search, get-*, query-*, list-*, download-*, ...) and the
Notion Calendar tools (any name with `calendar-`: they write to the owner's
private calendar, not to the mirror) pass without a scan; every other tool,
an unknown new one too, is checked. It blocks the
call when the text it would write holds:

- a term from the local denylist (the same file and matcher as
  public-safe-guard; `PUBLIC_SAFE_GUARD_DENYLIST` names another file, the tests
  use a synthetic one). A missing, unreadable or empty denylist skips this
  check with a one-line notice; the other checks still run;
- a pay figure: a number with `triệu`, `tr`, `tỷ`, `đô`, `nghìn đô`, `USD`,
  `VND`, `đồng`, `đ` or `$`, also a range (`40–70 triệu`, `1.000–2.000 USD`,
  `$3k`, `25tr5`), or a number with an `M` suffix before gross/net/lương or at
  the end of a range (`35M gross`, `40-50M`);
- a claude.ai link.

The whole tool_input is scanned: every string and object key at any depth
(properties, content, new_str, content_updates[].new_str, pages[].content,
comments), and a tool_input that is a bare string. Only new text counts:
`old_str`, `old_string` and `old_text` are skipped inside an object that also
holds the matching new text (`new_str`, `new_string`, `new_text`), and
`selection_with_ellipsis` at the top level of tool_input; these quote the text
an edit removes or locates. Anywhere else those keys are scanned like any key.
A block names the category and the field, never the matched text, and gives
the replacement tokens. Bad input or a crash blocks (fail closed), as in
public-safe-guard.

Id checks (ecosys#180) use the workspace's `private/ops/notion.yaml` (read with
PyYAML, or with a small line parser when PyYAML is missing, as in the hook-tests
CI job; `NOTION_GUARD_CONFIG` names another file, the tests use a synthetic
one). Known ids: `home`, `inbox`, `inbox_archive`, `docs_index` and every
`databases.<name>.database` / `data_source`. Ids are compared without dashes and
case; a Notion URL or a `collection://` id counts by its last 32 hex digits.

- A create blocks when its target id is not known: `create-pages` and
  `create-database` (`parent.page_id` / `database_id` / `data_source_id`; no
  parent, `memory` or a teamspace blocks too), `move-pages` (`new_parent`; the
  workspace level blocks), and any other `create-*` tool that has a `parent`
  key. `duplicate-page` and `create-comment` are not checked: they create
  nothing under a new parent.
- An `update-page` of the inbox page may add CC lines only in the two shapes of
  `sync.inbox` in notion.yaml: start `YYYY-MM-DD · CC · Bắt đầu S<n> HH:MM ·
  việc: ...` and end `YYYY-MM-DD · CC · S<n> · Xong: ... / Dở: ... / Cần anh:
  ...`. The check is loose and sees CC lines only. New lines are the lines of
  `content` (insert_content), of the top-level `new_str` (replace_content), of
  each `content_updates[].new_str` that its `old_str` does not already hold, and
  string `properties` values. Each line is normalised: a leading list marker
  (`- `, `* `, `1. `, `> `), `**`, `<b>`, `<strong>` and their closing tags go,
  and a `<date start="X" .../>` or `<mention-date start="X" .../>` tag becomes
  X. Only a line that then starts with `YYYY-MM-DD · CC ·` is checked; headings,
  callouts, Chat lines, notes and fragments of a partial edit are ignored. A CC
  line passes as a start line (`Bắt đầu S<n>`, later `· việc:` and text) or an
  end line (`S<n>`, later `Xong:`, `/ Dở:` and `/ Cần anh:` in that order, any
  text between: a title after `S<n>` is fine). Any other CC line (the retired
  midday line `CC · trưa: ...`) blocks. `apply_template` on the inbox blocks.
  The message gives the two formats and never quotes the line.
- An update of any other existing page (a database row, home, the dashboard)
  passes the id checks: the hook cannot see a row's parent.

A missing notion.yaml, or one without ids, skips the id checks with a one-line
notice; the text checks still run. A notion.yaml that is not valid YAML blocks
(fail closed).
"""

from __future__ import annotations

import os
import re
import sys
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import _guardlib as g  # noqa: E402

NAME = "notion-guard"
PREFIXES = ("mcp__notion-ecosys__", "mcp__claude_ai_Notion__")
# Read-only tools (name after the prefix, without a leading `notion-`). Everything else is checked.
READ_RE = re.compile(r"^(?:fetch|search|memory-search|view-version"
                     r"|(?:get|query|list|download)-[\w-]+|calendar-list-[\w-]+)$")
OLD_NEW_KEYS = {"old_str": "new_str", "old_string": "new_string", "old_text": "new_text"}
NEW_TEXT_KEYS = set(OLD_NEW_KEYS.values())
TOP_ONLY_SKIP = {"selection_with_ellipsis"}

_SP = r"[ \t\u00a0\u202f]*"
_NUM = r"\d[\d.,]*"
_MULT = r"(?:[ \t\u00a0\u202f]?(?:k|m|mil|million)(?!\w))?"
_AMOUNT = _NUM + _MULT
_SEP = rf"{_SP}(?:-|–|—|~|to|đến|tới){_SP}"
_RANGE = rf"(?:{_SEP}\$?{_AMOUNT})?"
# `tr.` is a page reference, `đồng ý` means "agree": neither is a unit.
_UNIT_AFTER = (r"(?:tr(?=\d)|(?:triệu|tr(?![\w.])|tỷ|(?:nghìn|ngàn)[ \t\u00a0\u202f]*đô|đô|usd|vnd|vnđ"
               r"|đồng(?![ \t\u00a0\u202f]*ý)|đ|\$)(?!\w))")
_UNIT_BEFORE = r"(?:us\$|\$|usd|vnd|vnđ)"
_M = r"[ \t\u00a0\u202f]?m(?!\w)"
PAY_RE = re.compile(
    # 40 triệu, 40-70tr, 1.000–2.000 USD, 25tr5, 3 nghìn đô
    rf"(?<![\w.,]){_AMOUNT}{_RANGE}{_SP}{_UNIT_AFTER}"
    # $3,000, USD 2,000, $3k ($ before one digit is a shell field: $1)
    rf"|(?<![\w$]){_UNIT_BEFORE}{_SP}(?:\d[\d.,]*\d|\d[ \t\u00a0\u202f]?(?:k|m)(?!\w)){_MULT}{_RANGE}"
    # 35M gross, 40-50M net, 40M lương
    rf"|(?<![\w.,]){_NUM}(?:{_M})?(?:{_SEP}{_NUM})?{_M}{_SP}(?:gross|net|lương)(?!\w)"
    # 40-50M, 40M-50M
    rf"|(?<![\w.,]){_NUM}(?:{_M})?{_SEP}{_NUM}{_M}",
    re.IGNORECASE,
)

HOW = ("Notion takes only public-safe text and totals; the details stay in private/ops. Write `[công ty]` or "
       "`#<id>` for an employer, `[người liên hệ]` for a person, `[mức lương]` for pay (`[chi phí]` for a "
       "price), `[day job]` for a day-job name, and drop claude.ai links (name the page instead)")


CONFIG_ENV = "NOTION_GUARD_CONFIG"
CONFIG_REL = os.path.join("private", "ops", "notion.yaml")
PAGE_KEYS = ("home", "inbox", "inbox_archive", "docs_index")
ID_KEYS = ("database", "data_source")
HEX_RUN_RE = re.compile(r"[0-9a-f]+")
_RAW_ID = r"['\"]?([0-9A-Fa-f][0-9A-Fa-f-]{30,40})['\"]?"
FALLBACK_PAGE_RE = re.compile(r"^\s*(" + "|".join(PAGE_KEYS) + r")\s*:\s*" + _RAW_ID, re.MULTILINE)
FALLBACK_DB_RE = re.compile(r"(?<![\w-])(" + "|".join(ID_KEYS) + r")\s*:\s*" + _RAW_ID)
PARENT_KEYS = ("page_id", "database_id", "data_source_id", "teamspace_id")
_DOT = r"[ \t\u00a0]*·[ \t\u00a0]*"
_DATE = r"\d{4}-\d{2}-\d{2}"
CC_LINE_RE = re.compile(rf"^{_DATE}{_DOT}CC{_DOT}")
INBOX_LINE_RES = (
    re.compile(rf"Bắt đầu S\d+.*?{_DOT}việc:[ \t\u00a0]*\S"),
    re.compile(r"S\d+.*?Xong:.*?/[ \t\u00a0]*Dở:.*?/[ \t\u00a0]*Cần anh:"),
)
LIST_MARK_RE = re.compile(r"^(?:[-*+]|\d+[.)]|>)\s+")
BOLD_RE = re.compile(r"\*\*|</?(?:b|strong)>", re.IGNORECASE)
DATE_TAG_RE = re.compile(r"<(?:mention-)?date\b[^>]*?\bstart=\"([^\"]*)\"[^>]*>(?:</(?:mention-)?date>)?",
                         re.IGNORECASE)
INBOX_FORMATS = ("`YYYY-MM-DD · CC · Bắt đầu S<n> HH:MM · việc: ...` at session start and "
                 "`YYYY-MM-DD · CC · S<n> · Xong: ... / Dở: ... / Cần anh: ...` at session end")


def norm_id(value):
    """A Notion id without dashes, lower case: the last run of 32+ hex digits (its last 32), else None."""
    if not isinstance(value, str):
        return None
    text = value.strip().lower().split("?")[0].split("#")[0].replace("-", "")
    runs = [r for r in HEX_RUN_RE.findall(text) if len(r) >= 32]
    return runs[-1][-32:] if runs else None


def config_path(payload) -> str:
    return os.environ.get(CONFIG_ENV) or os.path.join(g.workspace_root(g.project_dir(payload)), CONFIG_REL)


def parse_config(text: str, use_yaml: bool = True):
    """{"ids": set of known ids, "inbox": inbox id or None}. Raises on YAML that does not parse."""
    ids: set = set()
    inbox = None
    data = None
    if use_yaml:
        try:
            import yaml
        except ImportError:
            yaml = None
        if yaml is not None:
            data = yaml.safe_load(text)
            if not isinstance(data, dict):
                raise ValueError("notion.yaml is not a mapping")
    if data is not None:
        for key in PAGE_KEYS:
            nid = norm_id(data.get(key))
            if nid:
                ids.add(nid)
                if key == "inbox":
                    inbox = nid
        dbs = data.get("databases")
        for entry in (dbs.values() if isinstance(dbs, dict) else ()):
            if isinstance(entry, dict):
                ids.update(n for n in (norm_id(entry.get(k)) for k in ID_KEYS) if n)
    else:
        for key, raw in FALLBACK_PAGE_RE.findall(text):
            nid = norm_id(raw)
            if nid:
                ids.add(nid)
                if key == "inbox":
                    inbox = nid
        ids.update(n for n in (norm_id(raw) for _k, raw in FALLBACK_DB_RE.findall(text)) if n)
    return {"ids": ids, "inbox": inbox}


def load_config(payload):
    """The parsed notion.yaml, or None with a one-line notice when it is missing or holds no ids."""
    path = config_path(payload)
    if not os.path.isfile(path):
        sys.stderr.write(f"{NAME}: no private/ops/notion.yaml; id checks skipped\n")
        return None
    with open(path, encoding="utf-8", errors="replace") as fh:
        config = parse_config(fh.read())
    if not config["ids"]:
        sys.stderr.write(f"{NAME}: private/ops/notion.yaml holds no ids; id checks skipped\n")
        return None
    return config


def short_name(tool: str) -> str:
    for prefix in PREFIXES:
        if tool.startswith(prefix):
            short = tool[len(prefix):]
            return short[len("notion-"):] if short.startswith("notion-") else short
    return tool


def _parent_targets(field: str, parent) -> list:
    """(field, raw id or None) for a parent value: a mapping with an id key, a bare string or nothing."""
    if isinstance(parent, dict):
        found = [(f"{field}.{k}", parent.get(k)) for k in PARENT_KEYS if k in parent]
        return found or [(field, None)]
    return [(field, parent if isinstance(parent, str) else None)]


def create_targets(short: str, tool_input: dict) -> list:
    """(field, raw id or None) for each id a create or move would write under; [] when the tool is not one."""
    if short in ("create-pages", "create-database"):
        return _parent_targets("parent", tool_input.get("parent"))
    if short == "move-pages":
        return _parent_targets("new_parent", tool_input.get("new_parent"))
    if short.startswith("create-") and "parent" in tool_input:
        return _parent_targets("parent", tool_input.get("parent"))
    return []


def _lines(text) -> list:
    return text.splitlines() if isinstance(text, str) else []


def inbox_new_lines(tool_input: dict) -> list:
    """The lines an update of the inbox page adds."""
    new = _lines(tool_input.get("content")) + _lines(tool_input.get("new_str"))
    for item in tool_input.get("content_updates") or ():
        if isinstance(item, dict):
            old = {ln.strip() for ln in _lines(item.get("old_str"))}
            new += [ln for ln in _lines(item.get("new_str")) if ln.strip() not in old]
    props = tool_input.get("properties")
    if isinstance(props, dict):
        for value in props.values():
            new += _lines(value)
    return new


def normalise_line(line: str) -> str:
    """A line without list marker, bold markup and date tags (a date tag becomes its start date)."""
    text = LIST_MARK_RE.sub("", unicodedata.normalize("NFC", line).strip(), count=1)
    text = DATE_TAG_RE.sub(lambda m: m.group(1), BOLD_RE.sub("", text))
    return text.strip()


def is_inbox_line(line: str) -> bool:
    """False only for a CC line (`YYYY-MM-DD · CC · ...`) that is neither a start nor an end line."""
    text = normalise_line(line)
    head = CC_LINE_RE.match(text)
    if not head:
        return True
    rest = text[head.end():]
    return any(rx.search(rest) for rx in INBOX_LINE_RES)


def id_reason(tool: str, tool_input, config) -> str | None:
    if not config or not isinstance(tool_input, dict):
        return None
    short = short_name(tool)
    bad = []
    for field, raw in create_targets(short, tool_input):
        nid = norm_id(raw)
        if nid not in config["ids"]:
            shown = nid or ("nothing" if raw is None else "a value that is not a Notion id")
            bad.append(f"{field} = {shown}")
    if bad:
        return (f"{tool} would create or move content under {', '.join(bad)}, which is not a page or database of "
                f"private/ops/notion.yaml (home, inbox, inbox_archive, docs_index, databases.*). Write under one of "
                f"those ids; a new mirror page needs its id in notion.yaml first")
    if short == "update-page" and config["inbox"] and norm_id(tool_input.get("page_id")) == config["inbox"]:
        if tool_input.get("command") == "apply_template":
            return f"{tool} would apply a template to the inbox page. The inbox takes only CC lines: {INBOX_FORMATS}"
        for n, line in enumerate(inbox_new_lines(tool_input), 1):
            if not is_inbox_line(line):
                return (f"{tool} would add a CC line to the inbox page that is neither a start nor an end line (new line {n}). "
                        f"The inbox takes only {INBOX_FORMATS} (private/ops/notion.yaml sync.inbox); progress during "
                        f"the day stays in .tmp-session/VIEC-HOM-NAY.md")
    return None


def is_read(tool: str) -> bool:
    """True for a read-only tool of either Notion prefix; False for anything else under them."""
    for prefix in PREFIXES:
        if tool.startswith(prefix):
            short = tool[len(prefix):]
            if short.startswith("notion-"):
                short = short[len("notion-"):]
            return bool(READ_RE.match(short))
    return False


def is_notion(tool: str) -> bool:
    return tool.startswith(PREFIXES)


def is_calendar(tool: str) -> bool:
    """Notion Calendar tools write to the owner's private calendar, not to the Notion mirror: an
    interview event that names the employer is legitimate there."""
    return is_notion(tool) and "calendar-" in tool


def walk(value, path=()):
    """Yield (path, text) for every string and object key in value, skipping old text."""
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, dict):
        keys = {str(k) for k in value}
        for key, item in value.items():
            key = str(key)
            if key in OLD_NEW_KEYS and OLD_NEW_KEYS[key] in keys:
                continue
            if key in TOP_ONLY_SKIP and not path:
                continue
            yield path + (key,), key
            yield from walk(item, path + (key,))
    elif isinstance(value, list):
        for i, item in enumerate(value):
            yield from walk(item, path + (i,))


def categories(text: str, terms) -> list:
    found = []
    if terms and g.has_denylist_term(text, terms):
        found.append("a term from the local denylist (an employer, person or day-job name)")
    if PAY_RE.search(text):
        found.append("a pay figure")
    if g.CLAUDE_LINK_RE.search(text):
        found.append("a claude.ai link")
    return found


def label(path, terms) -> str:
    """The field path, with any part that itself holds a hit replaced, so no matched text is shown."""
    out = ""
    for part in path:
        if isinstance(part, int):
            out += f"[{part}]"
            continue
        shown = "<a property name>" if categories(part, terms) else part
        out += ("." if out else "") + shown
    return out or "the input"


def check(payload):
    tool = payload.get("tool_name") or ""
    if not is_notion(tool) or is_read(tool) or is_calendar(tool):
        return None
    tool_input = payload.get("tool_input")
    if tool_input is None:
        return None
    terms = g.load_denylist(NAME)
    hits = {}
    for path, text in walk(tool_input):
        for cat in categories(text, terms):
            hits.setdefault(cat, label(path, terms))
    reasons = []
    if hits:
        what = "; ".join(f"{cat} (in {where})" for cat, where in hits.items())
        reasons.append(f"{tool} would write private data to Notion: {what}. {HOW}")
    ids = id_reason(tool, tool_input, load_config(payload))
    if ids:
        reasons.append(ids)
    return ". ".join(reasons) or None


if __name__ == "__main__":
    g.run_guard(NAME, check)
