#!/usr/bin/env python3
"""notion-guard: PreToolUse hook for the Notion MCP write tools (ecosys#163).

Notion is a mirror: it takes only public-safe text and totals (data rules,
`private/ops/notion.yaml`). Session lines, Chat lines and sync writes kept
putting employer names, people names, pay figures and day-job names there,
and a text rule did not stop it (P7).

The hook blocks a write tool of the project Notion server
(`mcp__notion-ecosys__notion-*`, the tools in WRITE_TOOLS) when the text it
would write holds:

- a term from the local denylist (the same file and matcher as
  public-safe-guard; `PUBLIC_SAFE_GUARD_DENYLIST` names another file, the tests
  use a synthetic one). A missing, unreadable or empty denylist skips this
  check with a one-line notice; the other checks still run;
- a pay figure: a number with `triệu`, `tr`, `USD`, `VND`, `đ` or `$`, also a
  range (`40–70 triệu`, `1.000–2.000 USD`, `$3k`);
- a claude.ai link.

The whole tool_input is walked (strings and object keys at any depth:
properties, content, new_str, content_updates[].new_str, pages[].content,
comments). Only new text counts: values under `old_str` and the other keys in
OLD_TEXT_KEYS are skipped, because they may quote the private text an edit
removes. A block names the category and the field, never the matched text,
and gives the replacement tokens. Bad input or a crash blocks (fail closed),
as in public-safe-guard.
"""

from __future__ import annotations

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import _guardlib as g  # noqa: E402

NAME = "notion-guard"
PREFIX = "mcp__notion-ecosys__notion-"
# Every tool of the project Notion server that writes text. settings.json uses the same list
# (tests/test_settings.py checks that the two agree).
WRITE_TOOLS = (
    "create-pages", "update-page", "create-comment", "update-comment", "create-database",
    "update-data-source", "duplicate-page", "move-pages", "create-meeting-note", "create-view",
    "update-view", "create-suggested-edit", "create-folder", "update-folder", "upload-skill",
)
# Text that an edit removes or locates, not text it writes.
OLD_TEXT_KEYS = {"old_str", "old_string", "old_text", "selection_with_ellipsis"}

_SP = r"[ \t\u00a0]*"
_NUM = r"\d[\d.,]*"
_MULT = r"(?:[ \t\u00a0]?(?:k|m|mil|million)(?!\w))?"
_AMOUNT = _NUM + _MULT
_RANGE = rf"(?:{_SP}(?:-|–|—|~|to|đến|tới){_SP}\$?{_AMOUNT})?"
_UNIT_AFTER = r"(?:triệu|tr\.?|usd|vnd|vnđ|đồng|đ|\$)(?!\w)"
_UNIT_BEFORE = r"(?:us\$|\$|usd|vnd|vnđ)"
# `$` before a single digit is a shell or awk field ($1), not money: two digits or a multiplier.
_AMOUNT_BEFORE = r"(?:\d[\d.,]*\d|\d)" + _MULT
PAY_RE = re.compile(
    rf"(?<![\w.,]){_AMOUNT}{_RANGE}{_SP}{_UNIT_AFTER}"
    rf"|(?<![\w$]){_UNIT_BEFORE}{_SP}(?:\d[\d.,]*\d|\d[ \t\u00a0]?(?:k|m)(?!\w)){_MULT}{_RANGE}",
    re.IGNORECASE,
)

HOW = ("Notion takes only public-safe text and totals; the details stay in private/ops. Write `[công ty]` or "
       "`#<id>` for an employer, `[người liên hệ]` for a person, `[mức lương]` for pay, `[day job]` for a "
       "day-job name, and drop claude.ai links (name the page instead)")


def walk(value, path=()):
    """Yield (path, text) for every string and object key in value, skipping old text."""
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, dict):
        for key, item in value.items():
            key = str(key)
            if key in OLD_TEXT_KEYS:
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
    if not tool.startswith(PREFIX) or tool[len(PREFIX):] not in WRITE_TOOLS:
        return None
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, (dict, list)):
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
