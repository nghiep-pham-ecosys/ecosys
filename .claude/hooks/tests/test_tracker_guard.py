"""mail-guard: the day-job trackers are read-only, by exact tool name (ecosys#238)."""

import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _harness import HOOKS_DIR, run_clean  # noqa: E402

LINEAR = ("mcp__claude_ai_Linear__", "mcp__linear__", "mcp__plugin_acme_linear__", "mcp__plugin_linear_linear__")
ATLASSIAN = ("mcp__claude_ai_Atlassian__", "mcp__atlassian__", "mcp__plugin_acme_atlassian__",
             "mcp__plugin_acme-tools_atlassian__")
LINEAR_READS = """GetCurrentUser GetProjectUpdateDraft GetPullRequestCheckLogs GetPullRequestDiff GetPullRequestFile
GetRiskAssessment AggregateProjects CheckTriageResponsibility DescribeEntityTypes ExtractImages QueryIssueActivity
QueryProjectActivity ReadCodingSessionTrace ReadFile ReadSkillGuide RetrieveEntities SearchDocumentation SearchEntities
ViewImage ListAutomationRepositories ListAutomations ListCodingSessions ListCycles ListDocumentTemplates ListDocuments
ListEligibleTeamsForSkillSharing ListInboxNotifications ListInitiativeLabels ListIssueLabels ListIssueTemplates
ListIssueViews ListIssues ListProjectLabels ListProjectTemplates ListProjectUpdates ListProjectViews ListProjects
ListPullRequests ListReviewCriteria ListTeamMembers ListTeamResources ListTeams ListUserSkills ListUsers
ListWorkspaceResources""".split()
LINEAR_WRITES = """CreateIssue CreateComment UpdateIssue DeleteIssue EditDocument SaveIssue PostComment RunAutomation
SetReminder PrepareFileUpload MergePullRequest""".split()
ATLASSIAN_READS = """atlassianUserInfo discover executeRead getAccessibleAtlassianResources getCollaborators
getConfluenceContent getGraphContext getGraphObject getJiraIssue getLoomObjectsContent getPeopleInfo getWorkActivity
getWorkPortfolio listJiraIssueComments search searchConfluence searchJiraIssuesUsingJql""".split()
ATLASSIAN_WRITES = """addGraphContext addOrEditJiraIssueComment atlassianHome createConfluenceContent createJiraIssue
editJiraIssue executeDestructive executeWrite showConfluenceEditor transitionJiraIssue updateConfluenceContent""".split()
# Names no server has today, other letter case, and names that only look like a read.
STRANGE = ["GetAndDeleteIssue", "ListIssuesAndClose", "getAnything", "listissues", "LISTISSUES", "GETJIRAISSUE",
           "getjiraissue", "Search", "ListIssues ", "ListIssues\n", "x__ListIssues", "x_linear__ListIssues", "",
           "Authenticate"]
SECRET = "synthetic input text"


def load():
    spec = importlib.util.spec_from_file_location("mail_guard", os.path.join(HOOKS_DIR, "mail-guard.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TrackerGuardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.guard = load()

    def decide(self, tool):
        return self.guard.check({"tool_name": tool, "tool_input": {"title": SECRET}})

    def test_the_read_lists_are_exactly_these_names(self):
        self.assertEqual(self.guard.READ_TOOLS, {"linear": set(LINEAR_READS), "atlassian": set(ATLASSIAN_READS)})

    def test_reads_pass_silently_under_every_prefix(self):
        for prefixes, names in ((LINEAR, LINEAR_READS), (ATLASSIAN, ATLASSIAN_READS)):
            for prefix in prefixes:
                for name in names:
                    with self.subTest(tool=prefix + name):
                        self.assertEqual(self.decide(prefix + name), (None, []))

    def test_every_other_name_blocks(self):
        for prefixes, names in ((LINEAR, LINEAR_WRITES + ATLASSIAN_READS), (ATLASSIAN, ATLASSIAN_WRITES + LINEAR_READS)):
            for prefix in prefixes:
                for name in names + STRANGE:
                    with self.subTest(tool=prefix + name):
                        reason, notes = self.decide(prefix + name)
                        self.assertIn("read-only in this workspace", reason or "")
                        self.assertEqual(notes, [])

    def test_a_server_name_in_other_case_is_the_same_server(self):
        self.assertTrue(self.decide("mcp__claude_ai_linear__CreateIssue")[0])
        self.assertTrue(self.decide("mcp__Atlassian__createJiraIssue")[0])

    def test_other_servers_are_not_this_rule(self):
        for tool in ("mcp__notion-ecosys__notion-create-pages", "mcp__plugin_github_github__issue_write",
                     "mcp__claude_ai_Google_Calendar__create_event"):
            self.assertEqual(self.decide(tool), (None, []))

    def test_the_hook_blocks_the_main_session_and_lanes(self):
        for extra in ({}, {"agent_id": "a1"}):
            payload = {"tool_name": "mcp__claude_ai_Linear__CreateIssue", "tool_input": {"title": SECRET}, **extra}
            code, err, _out = run_clean("mail-guard.py", payload)
            self.assertEqual(code, 2)
            for part in ("mail-guard:", "read-only in this workspace", "report in the chat only",
                         "day-job workspace"):
                self.assertIn(part, err)
            self.assertNotIn(SECRET, err)
        code, err, out = run_clean("mail-guard.py", {"tool_name": "mcp__claude_ai_Atlassian__getJiraIssue"})
        self.assertEqual((code, err, out), (0, "", ""))

    def test_signing_in_passes_with_a_note(self):
        for prefix in LINEAR + ATLASSIAN:
            for name in ("authenticate", "complete_authentication"):
                code, err, out = run_clean("mail-guard.py", {"tool_name": prefix + name, "tool_input": {"u": SECRET}})
                self.assertEqual(code, 0, err)
                self.assertIn("Nghiep's approval", json.loads(out)["systemMessage"])
                self.assertNotIn(SECRET, out + err)

    def test_an_unreadable_call_blocks(self):
        for payload in ({}, {"tool_name": None}, {"tool_name": ["mcp__linear__CreateIssue"]}, {"tool_name": ""}):
            code, err, _out = run_clean("mail-guard.py", payload)
            self.assertEqual(code, 2, payload)
            self.assertIn("read-only", err)
        for raw in ("not json", "[]", ""):
            proc = subprocess.run([sys.executable, os.path.join(HOOKS_DIR, "mail-guard.py")], input=raw,
                                  capture_output=True, text=True, timeout=20)
            self.assertEqual(proc.returncode, 2, raw)

    def run_broken(self, tool, name):
        """The exit code and stderr of the hook when a part of it raises."""
        err = io.StringIO()
        stdin = io.StringIO(json.dumps({"tool_name": tool}))
        with mock.patch.object(self.guard, name, None), mock.patch.object(sys, "stdin", stdin), \
                contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as caught:
            self.guard.g.run_open_guard(self.guard.NAME, self.guard.check)
        return caught.exception.code, err.getvalue()

    def test_an_internal_error_blocks_a_tracker_call_only(self):
        for name in ("TRACKER_RE", "READ_TOOLS"):
            code, err = self.run_broken("mcp__claude_ai_Linear__ListIssues", name)
            self.assertEqual(code, 2, err)
            self.assertIn("guard error", err)
        code, err = self.run_broken("mcp__gmail__send_message", "WRITE_RE")  # the Gmail part stays open on a bug
        self.assertEqual(code, 0)
        self.assertIn("allowing the call", err)


if __name__ == "__main__":
    unittest.main()
