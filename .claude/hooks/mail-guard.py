#!/usr/bin/env python3
"""mail-guard: PreToolUse hook for the Gmail and the day-job tracker MCP tools.

Gmail rule (machine notes, Nghiep 2026-12-15): personal mail never goes through the
Team-seat CLI; mail work stays in the Pro session in Claude Desktop, and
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

Tracker rule (CLAUDE.md "Overrides", ecosys#238): the day-job trackers, the
Linear and Atlassian servers under every prefix of TRACKER_RE, are read-only
in this workspace, for the main session and lanes. A tool passes only when its
exact name is in the read list of its product. Every other name is blocked: a
write tool, a tool that does not exist yet, a name in other letter case. The
lists hold names and no verb pattern, so a new tool stays blocked until someone
reads what it does and adds it. `authenticate` and `complete_authentication`
pass with a note, as for Gmail. This part fails closed: an internal error, or a
payload without a readable tool name, blocks. A block never shows tool input.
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

# <server>__<tool> of a tracker: the claude.ai connector, a server of that name, or a plugin's server.
TRACKER_RE = re.compile(r"mcp__(?:claude_ai_|plugin_.+?_)?(linear|atlassian)__(.*)", re.IGNORECASE | re.DOTALL)
READ_TOOLS = {
    "linear": frozenset({
        "AggregateProjects", "CheckTriageResponsibility", "DescribeEntityTypes", "ExtractImages", "GetCurrentUser",
        "GetProjectUpdateDraft", "GetPullRequestCheckLogs", "GetPullRequestDiff", "GetPullRequestFile",
        "GetRiskAssessment", "ListAutomationRepositories", "ListAutomations", "ListCodingSessions", "ListCycles",
        "ListDocumentTemplates", "ListDocuments", "ListEligibleTeamsForSkillSharing", "ListInboxNotifications",
        "ListInitiativeLabels", "ListIssueLabels", "ListIssueTemplates", "ListIssueViews", "ListIssues",
        "ListProjectLabels", "ListProjectTemplates", "ListProjectUpdates", "ListProjectViews", "ListProjects",
        "ListPullRequests", "ListReviewCriteria", "ListTeamMembers", "ListTeamResources", "ListTeams",
        "ListUserSkills", "ListUsers", "ListWorkspaceResources", "QueryIssueActivity", "QueryProjectActivity",
        "ReadCodingSessionTrace", "ReadFile", "ReadSkillGuide", "RetrieveEntities", "SearchDocumentation",
        "SearchEntities", "ViewImage"}),
    "atlassian": frozenset({
        "atlassianUserInfo", "discover", "executeRead", "getAccessibleAtlassianResources", "getCollaborators",
        "getConfluenceContent", "getGraphContext", "getGraphObject", "getJiraIssue", "getLoomObjectsContent",
        "getPeopleInfo", "getWorkActivity", "getWorkPortfolio", "listJiraIssueComments", "search",
        "searchConfluence", "searchJiraIssuesUsingJql"}),
}
TRACKER_HOW = ("the day-job trackers are read-only in this workspace (CLAUDE.md, Overrides): report in the chat only; "
               "a write to a tracker happens in the day-job workspace")


def check_tracker(payload):
    """(block reason or None, notes) for a call that is no Gmail call; any doubt about a tracker call blocks."""
    try:
        tool = payload.get("tool_name")
        if not isinstance(tool, str) or not tool:
            return f"the call has no readable tool name, so it could be a tracker write; {TRACKER_HOW}", []
        match = TRACKER_RE.fullmatch(tool)
        if match is None:
            return None, []
        product, short = match.group(1).lower(), match.group(2)
        if short in AUTH_TOOLS:
            return None, [f"{tool}: connecting a day-job tracker needs Nghiep's approval; {TRACKER_HOW}"]
        if short in READ_TOOLS[product]:
            return None, []
        return f"{tool} is not on the read list of the tracker; {TRACKER_HOW}", []
    except Exception as exc:  # noqa: BLE001 - fail closed; the message of exc could hold tool input
        return f"guard error ({type(exc).__name__}) on a tracker call, blocked to be safe; {TRACKER_HOW}", []


def check(payload):
    tool = payload.get("tool_name") or ""
    if not (isinstance(tool, str) and tool.startswith(PREFIXES)):
        return check_tracker(payload)
    prefix = next(p for p in PREFIXES if tool.startswith(p))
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
                "a message needs Nghiep (ADR 0003, P8) and mail work stays in the Pro session"), []
    return None, []


if __name__ == "__main__":
    g.run_open_guard(NAME, check)
