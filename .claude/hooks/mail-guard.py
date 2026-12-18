#!/usr/bin/env python3
"""mail-guard: PreToolUse hook for the Gmail MCP tools.

Rule (machine notes, Nghiep 2026-12-15): personal mail never goes through the
Team-seat CLI; mail work stays in the Pro main session in Claude Desktop, and
sending a message needs Nghiep (ADR 0003, P8).

A hook cannot tell the two sessions apart reliably: both can run in WSL with
the same project settings, and no environment variable or payload field names
the signed-in account (`CLAUDE_CODE_ENTRYPOINT` is `cli` in a Desktop-started
CLI too). So the hook blocks, in every session:

- every write tool of Google's hosted Gmail MCP server (`mcp__gmail__*`) and
  of the claude.ai Gmail connector (`mcp__claude_ai_Gmail__*`): send, reply,
  forward, drafts, trash, spam, labels, filters, settings, delete, modify;
- `mcp__claude_ai_Gmail__authenticate` and `complete_authentication`, so a
  mail account is never connected from a session. The Pro session connects
  Gmail once in claude.ai Settings → Connectors, where no hook runs.

Reading tools pass. settings.json also denies the known write tool names.
Bad input blocks; an internal error allows the call with a note on stderr.
"""

from __future__ import annotations

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import _guardlib as g  # noqa: E402

NAME = "mail-guard"
PREFIXES = ("mcp__claude_ai_Gmail__", "mcp__gmail__")
AUTH_TOOLS = {"authenticate", "complete_authentication"}
WRITE_RE = re.compile(r"send|reply|forward|draft|trash|delete|spam|label|filter|modify|update|create|insert|import"
                      r"|batch|move|archive|mark|apply|remove|setting|vacation|delegate|watch|stop", re.IGNORECASE)

READ_RE = re.compile(r"^(get|list|search|read|fetch|count)_", re.IGNORECASE)


def check(payload):
    tool = payload.get("tool_name") or ""
    prefix = next((p for p in PREFIXES if tool.startswith(p)), None)
    if prefix is None:
        return None, []
    short = tool[len(prefix):]
    if short in AUTH_TOOLS:
        return (f"{tool} would connect a mail account to this session; mail stays in the Pro main session, and "
                "Gmail is connected there in claude.ai Settings → Connectors (machine notes: no Gmail on the "
                "Team-seat CLI)"), []
    if WRITE_RE.search(short) and not READ_RE.match(short):
        return (f"{tool} changes or sends mail; sending a message needs Nghiep (ADR 0003, P8) and mail work stays "
                "in the Pro main session. Draft the text in the chat instead"), []
    return None, []


if __name__ == "__main__":
    g.run_open_guard(NAME, check)
