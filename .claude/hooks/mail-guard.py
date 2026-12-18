#!/usr/bin/env python3
"""mail-guard: PreToolUse hook for the Gmail MCP tools.

Rule (machine notes, Nghiep 2026-12-15): personal mail never goes through the
Team-seat CLI; mail work stays in the Pro main session in Claude Desktop, and
sending a message needs Nghiep (ADR 0003, P8).

A hook cannot tell the two sessions apart reliably: both can run in WSL with
the same project settings, and no environment variable or payload field names
the signed-in account (`CLAUDE_CODE_ENTRYPOINT` is `cli` in a Desktop-started
CLI too). The Pro Desktop session loads these hooks and uses the claude.ai
Gmail connector for its work (drafts, and sends after Nghiep's yes), so:

- blocks every write tool of Google's hosted Gmail MCP server
  (`mcp__gmail__*`: send, reply, forward, drafts, trash, spam, labels,
  filters, settings, delete, modify), which settings.json also denies;
- warns (allows the call with a note to the user and the model) on every
  write tool of the claude.ai Gmail connector (`mcp__claude_ai_Gmail__*`) and
  on its `authenticate` / `complete_authentication`: allowed only in the Pro
  Desktop session with Nghiep's approval, never from the Team-seat CLI.

Reading tools pass silently. Bad input blocks; an internal error allows the
call with a note on stderr.
"""

from __future__ import annotations

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import _guardlib as g  # noqa: E402

NAME = "mail-guard"
CONNECTOR = "mcp__claude_ai_Gmail__"
SERVER = "mcp__gmail__"
PREFIXES = (CONNECTOR, SERVER)
AUTH_TOOLS = {"authenticate", "complete_authentication"}
WRITE_RE = re.compile(r"send|reply|forward|draft|trash|delete|spam|label|filter|modify|update|create|insert|import"
                      r"|batch|move|archive|mark|apply|remove|setting|vacation|delegate|watch|stop", re.IGNORECASE)

READ_RE = re.compile(r"^(get|list|search|read|fetch|count)_", re.IGNORECASE)
CONNECTOR_NOTE = ("Gmail write tool: allowed only in the Pro Desktop session with Nghiep's approval; never from the "
                  "Team-seat CLI")


def check(payload):
    tool = payload.get("tool_name") or ""
    prefix = next((p for p in PREFIXES if tool.startswith(p)), None)
    if prefix is None:
        return None, []
    short = tool[len(prefix):]
    if prefix == CONNECTOR:
        if short in AUTH_TOOLS:
            return None, [f"{tool}: connecting Gmail is allowed only in the Pro Desktop session with Nghiep's "
                          "approval; never from the Team-seat CLI"]
        if WRITE_RE.search(short) and not READ_RE.match(short):
            return None, [f"{tool}: {CONNECTOR_NOTE}"]
        return None, []
    if WRITE_RE.search(short) and not READ_RE.match(short):
        return (f"{tool} changes or sends mail through Google's Gmail MCP server, which is not used here; sending "
                "a message needs Nghiep (ADR 0003, P8) and mail work stays in the Pro main session"), []
    return None, []


if __name__ == "__main__":
    g.run_open_guard(NAME, check)
