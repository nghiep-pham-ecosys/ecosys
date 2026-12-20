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
"""

from __future__ import annotations

import os
import re
import sys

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
    if not hits:
        return None
    what = "; ".join(f"{cat} (in {where})" for cat, where in hits.items())
    return f"{tool} would write private data to Notion: {what}. {HOW}"


if __name__ == "__main__":
    g.run_guard(NAME, check)
