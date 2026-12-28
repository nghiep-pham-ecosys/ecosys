"""Tests for tools/ship/merge. Synthetic data only (repo acme/demo).

Run: python3 -m unittest discover -s tools/ship/tests -p 'test_*.py'
"""

from __future__ import annotations

import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SHIP = os.path.dirname(HERE)
MERGE = os.path.join(SHIP, "merge")
sys.path.insert(0, SHIP)

import _provenance as prov  # noqa: E402
import _shiplib as lib  # noqa: E402
import _denylist  # noqa: E402  (tools/ws, on sys.path through _provenance)

TERM = "acme-hidden-term"  # synthetic
LISTED = _denylist.Denylist(terms=(TERM, "globex widgets"))

REPO = "acme/demo"
SHA = "a" * 40
SHA2 = "b" * 40


def run(name, conclusion="SUCCESS", status="COMPLETED", workflow="ci",
        completed="2026-01-01T10:00:00Z"):
    return {
        "__typename": "CheckRun",
        "name": name,
        "workflowName": workflow,
        "status": status,
        "conclusion": "" if status != "COMPLETED" else conclusion,
        "startedAt": "2026-01-01T09:59:00Z",
        "completedAt": completed if status == "COMPLETED" else "0001-01-01T00:00:00Z",
    }


def ctx(name, state="SUCCESS"):
    return {"__typename": "StatusContext", "context": name, "state": state,
            "startedAt": "2026-01-01T09:00:00Z"}


def green():
    return [run("hook-tests"), run("ci-result"), run("pr-title", workflow="pr-title")]


def pr(**over):
    data = {
        "number": 7,
        "title": "docs: example change",
        "url": "https://github.com/acme/demo/pull/7",
        "isDraft": False,
        "state": "OPEN",
        "mergeable": "MERGEABLE",
        "mergeStateStatus": "CLEAN",
        "headRefOid": SHA,
        "baseRefName": "main",
        "statusCheckRollup": green(),
        "body": "What and why.\n\nProvenance: own work\n\nRefs demo#7",
    }
    data.update(over)
    return data


class FakeGh:
    """Stands in for the gh CLI. Each `pr view --json <PR_FIELDS>` call pops
    the next PR payload (the last one repeats)."""

    def __init__(self, views, merge_rc=0, after_state="MERGED", repo=REPO,
                 view_rc=0, runs=None, squash="PR_BODY"):
        self.views = list(views)
        self.merge_rc = merge_rc
        self.after_state = after_state
        self.repo = repo
        self.view_rc = view_rc
        self.runs = runs or {}  # run id -> {"status": ..., "conclusion": ...}; missing = gh error
        self.squash = squash
        self.calls = []

    def __call__(self, args):
        args = list(args)
        self.calls.append(args)
        if args[:2] == ["repo", "view"]:
            return self._ok({"nameWithOwner": self.repo})
        if args[:2] == ["pr", "view"] and args[-1] == lib.PR_FIELDS:
            if self.view_rc:
                return subprocess.CompletedProcess(args, self.view_rc, "", "HTTP 404: Not Found")
            payload = self.views.pop(0) if len(self.views) > 1 else self.views[0]
            return self._ok(payload)
        if args[:2] == ["pr", "view"]:
            return self._ok({"state": self.after_state,
                             "mergeCommit": {"oid": "c" * 40}})
        if args[:2] == ["pr", "merge"]:
            return subprocess.CompletedProcess(
                args, self.merge_rc, "", "" if self.merge_rc == 0 else "head mismatch")
        if args[:2] == ["run", "view"]:
            if args[2] not in self.runs:
                return subprocess.CompletedProcess(args, 1, "", "HTTP 404: Not Found")
            return self._ok(self.runs[args[2]])
        if args[:1] == ["api"] and args[1] == f"repos/{self.repo}":
            return self._ok({"full_name": self.repo, "squash_merge_commit_message": self.squash})
        raise AssertionError(f"unexpected gh call: {args}")

    @staticmethod
    def _ok(obj):
        return subprocess.CompletedProcess([], 0, json.dumps(obj), "")

    @property
    def merge_calls(self):
        return [c for c in self.calls if c[:2] == ["pr", "merge"]]


class MergeTest(unittest.TestCase):
    def go(self, views, **kw):
        gh = kw.pop("gh", None) or FakeGh(views)
        sleeps = []
        out = io.StringIO()
        kw.setdefault("repo", REPO)
        kw.setdefault("visibility", lambda repo: prov.Visibility(prov.PUBLIC, "public in a test"))
        kw.setdefault("denylist", lambda: LISTED)
        code = lib.merge(7, runner=gh, sleep=sleeps.append, out=out, **kw)
        return code, gh, sleeps, out.getvalue()

    def assertRefused(self, views, fragment, **kw):
        code, gh, _, text = self.go(views, **kw)
        self.assertEqual(code, lib.EXIT_REFUSED, text)
        self.assertIn("VERDICT: REFUSED acme/demo#7", text)
        self.assertIn(fragment, text)
        self.assertEqual(gh.merge_calls, [], "must not merge")
        return text

    # --- happy path -------------------------------------------------------

    def test_happy_path_merges_with_pinned_head(self):
        code, gh, sleeps, text = self.go([pr()])
        self.assertEqual(code, lib.EXIT_OK, text)
        self.assertEqual(sleeps, [20.0])
        self.assertEqual(gh.merge_calls, [[
            "pr", "merge", "7", "--repo", REPO, "--squash",
            "--match-head-commit", SHA, "--delete-branch",
        ]])
        self.assertIn("VERDICT: MERGED acme/demo#7", text)

    def test_reads_checks_twice(self):
        _, gh, _, _ = self.go([pr()])
        views = [c for c in gh.calls if c[:2] == ["pr", "view"] and c[-1] == lib.PR_FIELDS]
        self.assertEqual(len(views), 2)

    def test_custom_wait_seconds(self):
        _, _, sleeps, _ = self.go([pr()], wait_seconds=3)
        self.assertEqual(sleeps, [3])

    def test_resolves_repo_when_not_given(self):
        code, gh, _, _ = self.go([pr()], repo=None)
        self.assertEqual(code, lib.EXIT_OK)
        self.assertEqual(gh.calls[0][:2], ["repo", "view"])
        self.assertIn(REPO, gh.merge_calls[0])

    def test_dry_run_does_not_merge(self):
        code, gh, _, text = self.go([pr()], dry_run=True)
        self.assertEqual(code, lib.EXIT_OK)
        self.assertEqual(gh.merge_calls, [])
        self.assertIn("VERDICT: DRY-RUN", text)
        self.assertIn("--match-head-commit " + SHA, text)

    def test_neutral_and_skipped_optional_checks_pass(self):
        checks = green() + [run("docs-preview", "SKIPPED"), run("lint", "NEUTRAL")]
        code, _, _, text = self.go([pr(statusCheckRollup=checks)])
        self.assertEqual(code, lib.EXIT_OK, text)

    def test_newer_success_supersedes_older_failure(self):
        checks = green() + [run("pr-title", "FAILURE", workflow="pr-title",
                                completed="2026-01-01T08:00:00Z")]
        code, _, _, text = self.go([pr(statusCheckRollup=checks)])
        self.assertEqual(code, lib.EXIT_OK, text)

    def test_status_context_success_counts(self):
        checks = green() + [ctx("external/scan")]
        code, _, _, text = self.go([pr(statusCheckRollup=checks)])
        self.assertEqual(code, lib.EXIT_OK, text)

    def test_mergeable_unknown_retried_once(self):
        code, gh, sleeps, text = self.go([pr(mergeable="UNKNOWN"), pr(), pr()])
        self.assertEqual(code, lib.EXIT_OK, text)
        self.assertEqual(sleeps, [lib.MERGEABLE_RETRY_SECONDS, 20.0])

    # --- refusals ---------------------------------------------------------

    def test_refuses_draft(self):
        self.assertRefused([pr(isDraft=True, mergeStateStatus="DRAFT")], "draft")

    def test_refuses_not_open(self):
        for state in ("CLOSED", "MERGED"):
            with self.subTest(state=state):
                self.assertRefused([pr(state=state)], f"PR is {state}, not OPEN")

    def test_refuses_conflicting(self):
        self.assertRefused([pr(mergeable="CONFLICTING", mergeStateStatus="DIRTY")],
                           "merge conflicts")

    def test_refuses_mergeable_unknown_twice(self):
        text = self.assertRefused([pr(mergeable="UNKNOWN")], "mergeability")
        self.assertNotIn("read 1:", text)

    def test_refuses_failing_check_conclusions(self):
        for conclusion in ("FAILURE", "CANCELLED", "TIMED_OUT", "ACTION_REQUIRED",
                           "STARTUP_FAILURE", "STALE"):
            with self.subTest(conclusion=conclusion):
                checks = green() + [run("gitleaks", conclusion)]
                self.assertRefused([pr(statusCheckRollup=checks)],
                                   f"failing checks: ci / gitleaks ({conclusion})")

    def test_refuses_failing_status_context(self):
        for state in ("FAILURE", "ERROR"):
            with self.subTest(state=state):
                checks = green() + [ctx("external/scan", state)]
                self.assertRefused([pr(statusCheckRollup=checks)], "external/scan")

    def test_refuses_pending_checks(self):
        for status in ("QUEUED", "IN_PROGRESS", "WAITING", "PENDING"):
            with self.subTest(status=status):
                checks = green() + [run("tool-tests", status=status)]
                self.assertRefused([pr(statusCheckRollup=checks)],
                                   f"pending checks: ci / tool-tests ({status})")

    def test_refuses_pending_status_context(self):
        checks = green() + [ctx("external/scan", "PENDING")]
        self.assertRefused([pr(statusCheckRollup=checks)], "pending checks")

    def test_refuses_pending_rerun_even_if_older_run_passed(self):
        checks = green() + [run("pr-title", status="IN_PROGRESS", workflow="pr-title")]
        self.assertRefused([pr(statusCheckRollup=checks)], "pending checks: pr-title / pr-title")

    def test_refuses_no_checks(self):
        self.assertRefused([pr(statusCheckRollup=[])], "no checks at all")

    def test_refuses_missing_required_checks(self):
        checks = [run("hook-tests"), run("pr-title", workflow="pr-title")]
        self.assertRefused([pr(statusCheckRollup=checks)],
                           "required check 'ci-result' is missing")
        checks = [run("hook-tests"), run("ci-result")]
        self.assertRefused([pr(statusCheckRollup=checks)],
                           "required check 'pr-title' is missing")

    def test_refuses_skipped_required_check(self):
        checks = [run("ci-result", "SKIPPED"), run("pr-title", workflow="pr-title")]
        self.assertRefused([pr(statusCheckRollup=checks)],
                           "required check 'ci-result' did not succeed (SKIPPED)")

    def test_custom_required_list(self):
        checks = [run("build")]
        code, _, _, text = self.go([pr(statusCheckRollup=checks)], required=["build"])
        self.assertEqual(code, lib.EXIT_OK, text)
        self.assertRefused([pr(statusCheckRollup=checks)],
                           "required check 'tests' is missing", required=["tests"])

    def test_refuses_head_change_between_reads(self):
        self.assertRefused([pr(), pr(headRefOid=SHA2)], "head moved between reads")

    def test_refuses_new_check_between_reads(self):
        later = green() + [run("late-check")]
        self.assertRefused([pr(), pr(statusCheckRollup=later)],
                           "checks changed between reads: ci / late-check appeared")

    def test_refuses_check_turning_red_between_reads(self):
        later = [run("hook-tests", "FAILURE"), run("ci-result"),
                 run("pr-title", workflow="pr-title")]
        self.assertRefused([pr(), pr(statusCheckRollup=later)], "read 2: failing checks")

    def test_refuses_draft_on_second_read(self):
        self.assertRefused([pr(), pr(isDraft=True)], "read 2: PR is a draft")

    # --- provenance (ecosys#138) ------------------------------------------

    def private(self, repo):
        return prov.Visibility(prov.PRIVATE, "private in a test")

    def test_public_repo_without_provenance_is_refused(self):
        text = self.assertRefused([pr(body="What and why.\n\nRefs demo#7")],
                                  "PR body has no 'Provenance:' line")
        self.assertIn("the PR body needs one 'Provenance:' line", text)
        self.assertNotIn("read 1:", text)

    def test_public_repo_with_empty_body_is_refused(self):
        self.assertRefused([pr(body=None)], "no 'Provenance:' line")

    def test_private_repo_skips_provenance(self):
        code, gh, _, text = self.go([pr(body="")], visibility=self.private)
        self.assertEqual(code, lib.EXIT_OK, text)
        self.assertIn("provenance check skipped", text)
        self.assertEqual(len(gh.merge_calls), 1)

    def test_public_repo_valid_derived_line_merges(self):
        body = ("Provenance: derived from a public robotics tutorial; compared question by "
                "question with graded material: none match; privacy review before first push: pass")
        code, _, _, text = self.go([pr(body=body)])
        self.assertEqual(code, lib.EXIT_OK, text)

    def test_public_repo_derived_with_match_is_refused(self):
        body = ("Provenance: derived from course notes; compared question by question with "
                "graded material: 1 match; privacy review before first push: pass")
        self.assertRefused([pr(body=body)], "found a match")

    def test_provenance_removed_before_second_read_is_refused(self):
        self.assertRefused([pr(), pr(body="no line now")], "read 2: PR body has no 'Provenance:' line")

    def test_visibility_lookup_gets_the_resolved_repo(self):
        seen = []

        def lookup(repo):
            seen.append(repo)
            return prov.Visibility(prov.PUBLIC, "public in a test")

        self.go([pr()], repo=None, visibility=lookup)
        self.assertEqual(seen, [REPO])

    def test_pr_fields_include_body(self):
        self.assertIn("body", lib.PR_FIELDS.split(","))

    # --- errors -----------------------------------------------------------

    def test_merge_command_failure(self):
        gh = FakeGh([pr()], merge_rc=1, after_state="OPEN")
        code, _, _, text = self.go([], gh=gh)
        self.assertEqual(code, lib.EXIT_MERGE_FAILED)
        self.assertIn("VERDICT: FAILED", text)
        self.assertIn("head mismatch", text)

    def test_merge_error_after_successful_merge_is_merged(self):
        # gh exits 1 when its branch delete races the repo's auto-delete, but the PR is merged.
        gh = FakeGh([pr()], merge_rc=1, after_state="MERGED")
        code, _, _, text = self.go([], gh=gh)
        self.assertEqual(code, lib.EXIT_OK, text)
        self.assertIn("VERDICT: MERGED acme/demo#7", text)
        self.assertIn("ignored", text)

    def test_merge_not_confirmed(self):
        gh = FakeGh([pr()], after_state="OPEN")
        code, _, _, text = self.go([], gh=gh)
        self.assertEqual(code, lib.EXIT_MERGE_FAILED)
        self.assertIn("VERDICT: UNCONFIRMED", text)

    def test_gh_read_error(self):
        gh = FakeGh([pr()], view_rc=1)
        code, _, _, text = self.go([], gh=gh)
        self.assertEqual(code, lib.EXIT_ERROR)
        self.assertIn("VERDICT: ERROR", text)
        self.assertEqual(gh.merge_calls, [])

    def test_bad_repo_argument(self):
        code, gh, _, text = self.go([pr()], repo="not a repo")
        self.assertEqual(code, lib.EXIT_ERROR)
        self.assertEqual(gh.calls, [])



# Synthetic session link, built in parts so a plain text scan of this file does
# not see a full URL.
LINK = "https://claude" + ".ai/code/session_0123abc"


def commit(oid, headline, body=""):
    return {"oid": oid, "messageHeadline": headline, "messageBody": body}


class FakeClock:
    """A monotonic clock that only moves when the code under test sleeps."""

    def __init__(self):
        self.now = 1000.0
        self.sleeps = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


class FlushProbe(io.StringIO):
    """A stream that notes what was written between flushes."""

    def __init__(self):
        super().__init__()
        self.pending = ""  # written since the last flush
        self.chunks = []  # the text each flush pushed out
        self.late = []  # complete lines still unflushed when more text came

    def write(self, text):
        if "\n" in self.pending:
            self.late.append(self.pending)
        self.pending += text
        return super().write(text)

    def flush(self):
        if self.pending:
            self.chunks.append(self.pending)
            self.pending = ""
        super().flush()


def pending_run(name, run_id="123", workflow="ci"):
    entry = run(name, status="IN_PROGRESS", workflow=workflow)
    entry["detailsUrl"] = f"https://github.com/acme/demo/actions/runs/{run_id}/job/9"
    return entry


class GuardTest(unittest.TestCase):
    """ecosys#142: required checks per repo, --wait, stale-check hints, claude.ai links."""

    def go(self, views, gh=None, clock=None, **kw):
        gh = gh or FakeGh(views)
        clock = clock or FakeClock()
        out = io.StringIO()
        kw.setdefault("repo", REPO)
        kw.setdefault("visibility", lambda repo: prov.Visibility(prov.PUBLIC, "public in a test"))
        kw.setdefault("denylist", lambda: LISTED)
        kw.setdefault("required_lookup", lambda repo: prov.RequiredChecks(None, "no required_checks in a test"))
        code = lib.merge(7, runner=gh, sleep=clock.sleep, clock=clock, out=out, **kw)
        return code, gh, clock, out.getvalue()

    def private(self, repo):
        return prov.Visibility(prov.PRIVATE, "private in a test")

    # --- required checks per repo (L64, L147) ------------------------------

    def test_required_checks_come_from_the_manifest(self):
        lookup = lambda repo: prov.RequiredChecks(("validate",), "required_checks in repos.yaml")
        code, gh, _, text = self.go([pr(statusCheckRollup=[run("validate")])], required_lookup=lookup)
        self.assertEqual(code, lib.EXIT_OK, text)
        self.assertIn("required checks: validate (from required_checks in repos.yaml)", text)

    def test_manifest_checks_are_enforced(self):
        lookup = lambda repo: prov.RequiredChecks(("ci-result", "validate"), "required_checks in repos.yaml")
        code, gh, _, text = self.go([pr()], required_lookup=lookup)
        self.assertEqual(code, lib.EXIT_REFUSED, text)
        self.assertIn("required check 'validate' is missing", text)
        self.assertEqual(gh.merge_calls, [])

    def test_require_flag_wins_over_the_manifest(self):
        lookup = lambda repo: prov.RequiredChecks(("validate",), "required_checks in repos.yaml")
        code, _, _, text = self.go([pr()], required=["ci-result"], required_lookup=lookup)
        self.assertEqual(code, lib.EXIT_OK, text)
        self.assertIn("required checks: ci-result (from --require)", text)

    def test_default_when_the_manifest_is_silent(self):
        code, _, _, text = self.go([pr(statusCheckRollup=[run("ci-result")])])
        self.assertEqual(code, lib.EXIT_REFUSED, text)
        self.assertIn("required checks: ci-result, pr-title (from default", text)
        self.assertIn("required check 'pr-title' is missing", text)

    def test_empty_require_means_none(self):
        code, _, _, text = self.go([pr(statusCheckRollup=[run("build")])], required=[])
        self.assertEqual(code, lib.EXIT_OK, text)
        self.assertIn("required checks: (none) (from --require)", text)

    def test_lookup_gets_the_resolved_repo(self):
        seen = []

        def lookup(repo):
            seen.append(repo)
            return prov.RequiredChecks(None, "none")

        self.go([pr()], repo=None, required_lookup=lookup)
        self.assertEqual(seen, [REPO])

    # --- stale check hint (L18, L98) -------------------------------------

    def test_stale_pending_check_gets_a_rerun_hint(self):
        checks = green() + [pending_run("gitleaks")]
        gh = FakeGh([pr(statusCheckRollup=checks)],
                    runs={"123": {"status": "completed", "conclusion": "success"}})
        code, gh, _, text = self.go([], gh=gh)
        self.assertEqual(code, lib.EXIT_REFUSED, text)
        self.assertIn("gh run rerun 123 --repo acme/demo", text)
        self.assertIn("its run 123 completed (success)", text)
        self.assertIn("see the rerun hint above", text)
        self.assertEqual(gh.merge_calls, [])

    def test_running_check_gets_no_hint(self):
        checks = green() + [pending_run("gitleaks")]
        gh = FakeGh([pr(statusCheckRollup=checks)],
                    runs={"123": {"status": "in_progress", "conclusion": ""}})
        code, _, _, text = self.go([], gh=gh)
        self.assertEqual(code, lib.EXIT_REFUSED, text)
        self.assertNotIn("gh run rerun", text)

    def test_failed_run_lookup_still_refuses_without_hint(self):
        checks = green() + [pending_run("gitleaks", run_id="999")]
        code, _, _, text = self.go([pr(statusCheckRollup=checks)])
        self.assertEqual(code, lib.EXIT_REFUSED, text)
        self.assertIn("pending checks: ci / gitleaks", text)
        self.assertNotIn("gh run rerun", text)

    def test_one_lookup_per_run(self):
        checks = green() + [pending_run("lint"), pending_run("test")]
        gh = FakeGh([pr(statusCheckRollup=checks)],
                    runs={"123": {"status": "completed", "conclusion": "success"}})
        _, gh, _, text = self.go([], gh=gh)
        self.assertEqual(len([c for c in gh.calls if c[:2] == ["run", "view"]]), 1)

    def test_run_id_from_details_url(self):
        check = lib.classify(pending_run("x", run_id="4567"))
        self.assertEqual(check.run_id, "4567")
        self.assertEqual(lib.classify(run("y")).run_id, "")

    # --- --wait (L132) ---------------------------------------------------

    def test_wait_polls_until_checks_are_green(self):
        busy = green()[:2] + [run("pr-title", status="IN_PROGRESS", workflow="pr-title")]
        views = [pr(statusCheckRollup=busy), pr(statusCheckRollup=busy), pr(), pr()]
        code, gh, clock, text = self.go(views, wait=True, poll_seconds=30)
        self.assertEqual(code, lib.EXIT_OK, text)
        self.assertEqual(clock.sleeps, [30, 30, 20.0])
        self.assertEqual(text.count("waiting: "), 1, "same reasons are printed once")
        self.assertEqual(len(gh.merge_calls), 1)

    def test_wait_covers_checks_not_created_yet(self):
        views = [pr(statusCheckRollup=[]), pr(statusCheckRollup=[run("ci-result")]), pr(), pr()]
        code, _, clock, text = self.go(views, wait=True, poll_seconds=10)
        self.assertEqual(code, lib.EXIT_OK, text)
        self.assertIn("waiting: PR has no checks at all", text)
        self.assertIn("required check 'pr-title' is missing", text)
        self.assertEqual(clock.sleeps, [10, 10, 20.0])

    def test_wait_gives_up_at_the_timeout(self):
        busy = green() + [run("slow", status="QUEUED")]
        code, gh, clock, text = self.go([pr(statusCheckRollup=busy)], wait=True,
                                        timeout=100, poll_seconds=30)
        self.assertEqual(code, lib.EXIT_REFUSED, text)
        self.assertIn("gave up after 100 s of waiting: pending checks: ci / slow (QUEUED)", text)
        self.assertEqual(clock.sleeps, [30, 30, 30, 30])
        self.assertEqual(gh.merge_calls, [])

    def test_wait_does_not_wait_on_a_red_check(self):
        checks = green() + [run("gitleaks", "FAILURE"), run("slow", status="QUEUED")]
        code, _, clock, text = self.go([pr(statusCheckRollup=checks)], wait=True)
        self.assertEqual(code, lib.EXIT_REFUSED, text)
        self.assertEqual(clock.sleeps, [])
        self.assertNotIn("gave up", text)

    def test_wait_does_not_wait_on_a_draft(self):
        checks = green() + [run("slow", status="QUEUED")]
        code, _, clock, _ = self.go([pr(statusCheckRollup=checks, isDraft=True)], wait=True)
        self.assertEqual(code, lib.EXIT_REFUSED)
        self.assertEqual(clock.sleeps, [])

    def test_wait_reads_again_when_a_check_appears_between_reads(self):
        later = green() + [run("late-check", status="QUEUED")]
        views = [pr(), pr(statusCheckRollup=later), pr(statusCheckRollup=green() + [run("late-check")]),
                 pr(statusCheckRollup=green() + [run("late-check")])]
        code, gh, clock, text = self.go(views, wait=True, poll_seconds=15)
        self.assertEqual(code, lib.EXIT_OK, text)
        self.assertEqual(clock.sleeps, [20.0, 15, 20.0])
        self.assertEqual(len(gh.merge_calls), 1)

    def test_wait_still_refuses_a_head_change(self):
        code, _, _, text = self.go([pr(), pr(headRefOid=SHA2)], wait=True)
        self.assertEqual(code, lib.EXIT_REFUSED)
        self.assertIn("head moved between reads", text)

    def test_wait_head_move_with_pending_checks_says_head_moved(self):
        busy = [run("ci-result", status="QUEUED")]
        code, gh, clock, text = self.go([pr(), pr(headRefOid=SHA2, statusCheckRollup=busy)], wait=True)
        self.assertEqual(code, lib.EXIT_REFUSED, text)
        self.assertIn(f"head moved between reads ({SHA[:7]} -> {SHA2[:7]})", text)
        self.assertNotIn("gave up", text)
        self.assertEqual(clock.sleeps, [20.0])
        self.assertEqual(gh.merge_calls, [])

    def test_head_move_while_waiting_is_refused(self):
        busy = green() + [run("slow", status="QUEUED")]
        views = [pr(statusCheckRollup=busy), pr(headRefOid=SHA2), pr(headRefOid=SHA2)]
        code, gh, clock, text = self.go(views, wait=True, poll_seconds=30)
        self.assertEqual(code, lib.EXIT_REFUSED, text)
        self.assertIn(f"head moved while waiting ({SHA[:7]} -> {SHA2[:7]})", text)
        self.assertEqual(clock.sleeps, [30])
        self.assertEqual(gh.merge_calls, [])

    def test_read_2_refusal_before_the_deadline_has_no_timeout_prefix(self):
        later = [run("hook-tests", "FAILURE"), run("ci-result"), run("pr-title", workflow="pr-title")]
        code, _, _, text = self.go([pr(), pr(statusCheckRollup=later)], wait=True)
        self.assertEqual(code, lib.EXIT_REFUSED)
        self.assertIn("read 2: failing checks", text)
        self.assertNotIn("gave up", text)

    def test_without_wait_pending_refuses_at_once(self):
        busy = green() + [run("slow", status="QUEUED")]
        code, _, clock, text = self.go([pr(statusCheckRollup=busy)])
        self.assertEqual(code, lib.EXIT_REFUSED)
        self.assertEqual(clock.sleeps, [])
        self.assertNotIn("gave up", text)

    def test_wait_timeout_shows_the_stale_hint(self):
        checks = green() + [pending_run("yaml", run_id="77")]
        gh = FakeGh([pr(statusCheckRollup=checks)],
                    runs={"77": {"status": "completed", "conclusion": "success"}})
        code, _, _, text = self.go([], gh=gh, wait=True, timeout=60, poll_seconds=30)
        self.assertEqual(code, lib.EXIT_REFUSED)
        self.assertIn("gave up after 60 s", text)
        self.assertIn("gh run rerun 77 --repo acme/demo", text)

    # --- stale check stops --wait (ecosys#160) ----------------------------

    def stale_gh(self, views=None, runs=None):
        views = views or [pr(statusCheckRollup=green() + [pending_run("yaml", run_id="77")])]
        return FakeGh(views, runs=runs or {"77": {"status": "completed", "conclusion": "success"}})

    def test_wait_stops_on_a_stale_check_after_the_grace(self):
        code, gh, clock, text = self.go([], gh=self.stale_gh(), wait=True, poll_seconds=30)
        self.assertEqual(code, lib.EXIT_REFUSED, text)
        self.assertEqual(clock.sleeps, [30, 30, 30, 30], "stops after 120 s, not the 1800 s timeout")
        self.assertIn("VERDICT: REFUSED acme/demo#7: stale check, stopped waiting: "
                      "check ci / yaml still shows IN_PROGRESS, stale for 120 s of this wait, though its run 77 completed "
                      "(success); run: gh run rerun 77 --repo acme/demo and merge again", text)
        self.assertNotIn("gave up", text)
        self.assertEqual(text.count("merge: hint: "), 1, "the hint is printed once, when first seen")
        self.assertEqual(gh.merge_calls, [])

    def test_stale_grace_is_a_module_constant(self):
        with mock.patch.object(lib, "STALE_GRACE_SECONDS", 60.0):
            code, _, clock, text = self.go([], gh=self.stale_gh(), wait=True, poll_seconds=30)
        self.assertEqual(code, lib.EXIT_REFUSED, text)
        self.assertEqual(clock.sleeps, [30, 30])
        self.assertIn("If it stays so for 1 min", text)
        self.assertIn("gh run rerun 77 --repo acme/demo", text)

    def test_stale_check_that_refreshes_in_time_is_merged(self):
        stale = pr(statusCheckRollup=green() + [pending_run("yaml", run_id="77")])
        done = pr(statusCheckRollup=green() + [run("yaml")])
        gh = self.stale_gh(views=[stale, stale, done, done])
        code, gh, clock, text = self.go([], gh=gh, wait=True, poll_seconds=30)
        self.assertEqual(code, lib.EXIT_OK, text)
        self.assertEqual(clock.sleeps, [30, 30, 20.0])
        self.assertEqual(len(gh.merge_calls), 1)

    def test_stale_time_restarts_when_the_check_is_not_stale(self):
        stale = pr(statusCheckRollup=green() + [pending_run("yaml", run_id="77")])
        rerun = pr(statusCheckRollup=green() + [pending_run("yaml", run_id="88")])
        gh = self.stale_gh(views=[stale, stale, stale, rerun, stale],
                           runs={"77": {"status": "completed", "conclusion": "success"},
                                 "88": {"status": "in_progress", "conclusion": ""}})
        code, _, clock, text = self.go([], gh=gh, wait=True, poll_seconds=30)
        self.assertEqual(code, lib.EXIT_REFUSED, text)
        # stale at 0, 30, 60 s; running at 90 s; stale again from 120 s, stop at 240 s
        self.assertEqual(clock.sleeps, [30] * 8)
        self.assertIn("still shows IN_PROGRESS, stale for 120 s of this wait, though its run 77 completed", text)

    def test_running_check_does_not_stop_the_wait(self):
        gh = self.stale_gh(runs={"77": {"status": "in_progress", "conclusion": ""}})
        code, _, clock, text = self.go([], gh=gh, wait=True, timeout=300, poll_seconds=30)
        self.assertEqual(code, lib.EXIT_REFUSED, text)
        self.assertIn("gave up after 300 s", text)
        self.assertNotIn("stale check", text)

    # --- output is flushed line by line (ecosys#160) -----------------------

    def test_every_output_line_is_flushed_when_printed(self):
        probe = FlushProbe()
        busy = green() + [pending_run("yaml", run_id="77")]
        views = [pr(statusCheckRollup=busy), pr(), pr()]
        gh = FakeGh(views, runs={"77": {"status": "completed", "conclusion": "success"}})
        clock = FakeClock()
        code = lib.merge(7, repo=REPO, runner=gh, sleep=clock.sleep, clock=clock, out=probe,
                         wait=True, poll_seconds=30,
                         denylist=lambda: LISTED,
                         visibility=lambda repo: prov.Visibility(prov.PUBLIC, "public in a test"),
                         required_lookup=lambda repo: prov.RequiredChecks(None, "none in a test"))
        text = probe.getvalue()
        self.assertEqual(code, lib.EXIT_OK, text)
        self.assertEqual(probe.late, [], "a full line sat in the buffer before the next write")
        self.assertEqual(probe.pending, "", "the last line was not flushed")
        lines = text.splitlines(keepends=True)
        self.assertGreaterEqual(len(lines), 6)
        self.assertEqual(probe.chunks, lines, "one flush per printed line")
        self.assertTrue(any(c.startswith("merge: waiting: ") for c in probe.chunks))
        self.assertTrue(probe.chunks[-1].startswith("VERDICT: MERGED"))

    # --- claude.ai links (L30, L57, L109) --------------------------------

    def test_public_pr_body_with_link_is_refused(self):
        body = f"What and why.\n\nProvenance: own work\n\nSession: {LINK}"
        code, gh, _, text = self.go([pr(body=body)])
        self.assertEqual(code, lib.EXIT_REFUSED, text)
        self.assertIn("PR body holds a claude.ai link", text)
        self.assertEqual(gh.merge_calls, [])

    def test_public_pr_title_with_link_is_refused(self):
        code, _, _, text = self.go([pr(title=f"docs: notes from {LINK.upper()}")])
        self.assertEqual(code, lib.EXIT_REFUSED, text)
        self.assertIn("PR title holds a claude.ai link", text)

    def test_link_is_not_waited_on(self):
        busy = green() + [run("slow", status="QUEUED")]
        code, _, clock, _ = self.go([pr(statusCheckRollup=busy, body=f"Provenance: own work\n{LINK}")],
                                    wait=True)
        self.assertEqual(code, lib.EXIT_REFUSED)
        self.assertEqual(clock.sleeps, [])

    def test_bare_link_without_path_is_refused(self):
        for bare in ("https://claude" + ".ai", "http://www.claude" + ".ai.", "see HTTPS://Claude" + ".AI today"):
            with self.subTest(bare=bare):
                code, _, _, text = self.go([pr(body=f"Provenance: own work\n{bare}")])
                self.assertEqual(code, lib.EXIT_REFUSED, text)
                self.assertIn("PR body holds a claude.ai link", text)

    # --- denylisted terms (ecosys#239) ------------------------------------

    def refused_for_a_term(self, views, place, secret_text="", **kw):
        code, gh, clock, text = self.go(views, **kw)
        self.assertEqual(code, lib.EXIT_REFUSED, text)
        self.assertIn(f"PR {place} holds a term from the local denylist", text)
        self.assertNotIn(TERM, text.lower())
        if secret_text:
            self.assertNotIn(secret_text, text)
        self.assertEqual(gh.merge_calls, [])
        return clock

    def test_public_pr_title_with_a_term_is_refused(self):
        self.refused_for_a_term([pr(title=f"docs: about {TERM.upper()} plans")], "title", "plans")

    def test_public_pr_body_with_a_term_is_refused(self):
        body = f"What and why.\r\n\r\nProvenance: own work\r\n\r\nWe met {TERM} again.\r\n{TERM}"
        self.refused_for_a_term([pr(body=body)], "body (line 5, 6)", "We met")

    def test_term_in_the_provenance_line_is_not_quoted(self):
        # check_body quotes a bad provenance value, which would print the term.
        self.refused_for_a_term([pr(body=f"Provenance: notes of {TERM} staff")], "body (line 1)", "staff")

    def test_term_added_before_the_second_read_is_refused(self):
        self.refused_for_a_term([pr(), pr(title=f"docs: {TERM}")], "title")
        self.refused_for_a_term([pr(), pr(body=f"Provenance: own work\n{TERM}")], "body (line 2)")

    def test_term_is_not_waited_on(self):
        busy = green() + [run("slow", status="QUEUED")]
        clock = self.refused_for_a_term([pr(statusCheckRollup=busy, title=TERM)], "title", wait=True)
        self.assertEqual(clock.sleeps, [])

    def test_normal_text_near_a_term_merges(self):
        body = "Provenance: own work\nacme hidden terms, a globex widget, Example Co and the denylist."
        code, _, _, text = self.go([pr(title="fix: acme-hidden list", body=body)])
        self.assertEqual(code, lib.EXIT_OK, text)

    def test_private_repo_needs_no_denylist_and_allows_a_term(self):
        def unread():
            raise AssertionError("a private repo must not read the denylist")

        code, _, _, text = self.go([pr(body=TERM)], visibility=self.private, denylist=unread)
        self.assertEqual(code, lib.EXIT_OK, text)

    def test_public_pr_is_refused_without_a_usable_denylist(self):
        for problem in ("missing", "empty", "unreadable"):
            with self.subTest(problem=problem):
                code, gh, _, text = self.go([pr()], denylist=lambda: _denylist.Denylist(problem=problem))
                self.assertEqual(code, lib.EXIT_REFUSED, text)
                self.assertIn(f"VERDICT: REFUSED acme/demo#7: the local denylist is {problem}", text)
                self.assertEqual(gh.merge_calls, [])

    def test_private_repo_allows_a_link(self):
        code, _, _, text = self.go([pr(body=f"Notes {LINK}")], visibility=self.private)
        self.assertEqual(code, lib.EXIT_OK, text)

    def test_plain_domain_mention_is_allowed(self):
        code, _, _, text = self.go([pr(body="Provenance: own work\nNo links to claude.ai here.")])
        self.assertEqual(code, lib.EXIT_OK, text)

    def test_commit_link_refused_when_squash_uses_commit_messages(self):
        commits = [commit("d" * 40, "docs: example"), commit("e" * 40, "fix: typo", f"Session: {LINK}")]
        gh = FakeGh([pr(commits=commits)], squash="COMMIT_MESSAGES")
        code, gh, _, text = self.go([], gh=gh)
        self.assertEqual(code, lib.EXIT_REFUSED, text)
        self.assertIn("commit(s) eeeeeee hold a claude.ai link", text)
        self.assertIn("COMMIT_MESSAGES", text)
        self.assertEqual(gh.merge_calls, [])

    def test_commit_link_noted_when_squash_uses_the_pr_body(self):
        commits = [commit("e" * 40, "fix: typo", f"Session: {LINK}")]
        gh = FakeGh([pr(commits=commits)], squash="PR_BODY")
        code, gh, _, text = self.go([], gh=gh)
        self.assertEqual(code, lib.EXIT_OK, text)
        self.assertIn("note: commit(s) eeeeeee hold a claude.ai link", text)
        self.assertEqual(len([c for c in gh.calls if c[:1] == ["api"]]), 1, "setting read once")

    def test_private_repo_skips_the_commit_check(self):
        commits = [commit("e" * 40, "fix: typo", f"Session: {LINK}")]
        gh = FakeGh([pr(commits=commits, body="")], squash="COMMIT_MESSAGES")
        code, gh, _, text = self.go([], gh=gh, visibility=self.private)
        self.assertEqual(code, lib.EXIT_OK, text)
        self.assertEqual([c for c in gh.calls if c[:1] == ["api"]], [])

    def test_clean_commits_need_no_setting_lookup(self):
        gh = FakeGh([pr(commits=[commit("d" * 40, "docs: example")])])
        code, gh, _, text = self.go([], gh=gh)
        self.assertEqual(code, lib.EXIT_OK, text)
        self.assertEqual([c for c in gh.calls if c[:1] == ["api"]], [])

    def test_pr_fields_include_commits(self):
        self.assertIn("commits", lib.PR_FIELDS.split(","))


class RequiredChecksManifestTest(unittest.TestCase):
    """required_checks in repos.yaml (tools/ws/_wslib.py) and its lookup."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.join(self.tmp.name, "ws")
        os.mkdir(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def manifest(self, extra):
        with open(os.path.join(self.root, "repos.yaml"), "w", encoding="utf-8") as fh:
            fh.write(textwrap.dedent("""\
                org: example-org
                repos:
                  - { name: acme-site, path: projects/acme-site, visibility: public, area: lab, default_branch: main }
            """) + extra)

    def test_lookup_reads_required_checks(self):
        self.manifest("  - { name: acme-blog, path: projects/acme-blog, visibility: public, area: content, "
                      "default_branch: main, required_checks: [ci-result, validate] }\n")
        found = prov.repo_required_checks("example-org/acme-blog", self.root)
        self.assertEqual(found.names, ("ci-result", "validate"))
        self.assertEqual(found.source, "required_checks in repos.yaml")
        self.assertIsNone(prov.repo_required_checks("example-org/acme-site", self.root).names)
        self.assertIsNone(prov.repo_required_checks("example-org/acme-new", self.root).names)

    def test_bad_required_checks_make_the_manifest_unreadable(self):
        for bad in ("ci-result", "[ci-result, '']", "[ci-result, ci-result]", "['a,b']", "[1]", "['a: b']"):
            with self.subTest(bad=bad):
                self.manifest("  - { name: acme-blog, path: projects/acme-blog, visibility: public, "
                              f"area: content, default_branch: main, required_checks: {bad} }}\n")
                found = prov.repo_required_checks("example-org/acme-blog", self.root)
                self.assertIsNone(found.names)
                self.assertIn("could not be read", found.source)
                vis = prov.repo_visibility("example-org/acme-site", self.root)
                self.assertIn("treated as public", vis.source)

    def test_real_manifest_parses(self):
        found = prov.repo_required_checks("nghiep-pham-ecosys/ecosys")
        self.assertNotIn("could not be read", found.source)

    def test_private_repos_require_only_ci_result(self):
        # ops and vault run one CI job, ci-result, which also checks the PR title.
        for name in ("ops", "vault"):
            with self.subTest(repo=name):
                found = prov.repo_required_checks(f"nghiep-pham-ecosys/{name}")
                self.assertEqual(found.names, ("ci-result",))
                self.assertEqual(lib.resolve_required(f"nghiep-pham-ecosys/{name}", None, prov.repo_required_checks)[0], ["ci-result"])

    def test_resolve_required_order(self):
        lookup = lambda repo: prov.RequiredChecks(("validate",), "required_checks in repos.yaml")
        silent = lambda repo: prov.RequiredChecks(None, "no required_checks in repos.yaml")
        self.assertEqual(lib.resolve_required(REPO, ["x"], lookup), (["x"], "--require"))
        self.assertEqual(lib.resolve_required(REPO, None, lookup)[0], ["validate"])
        self.assertEqual(lib.resolve_required(REPO, None, silent)[0], list(lib.DEFAULT_REQUIRED))


STUB = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, sys
    d = os.environ["FAKE_GH_DIR"]
    args = sys.argv[1:]
    with open(os.path.join(d, "calls.log"), "a") as f:
        f.write(json.dumps(args) + "\\n")
    seen = [k for k in ("GH_TOKEN", "GITHUB_TOKEN") if k in os.environ]
    if seen:
        with open(os.path.join(d, "tokens.log"), "a") as f:
            f.write(json.dumps([seen, args]) + "\\n")
    if args[:2] == ["pr", "view"] and "statusCheckRollup" in args[-1]:
        with open(os.path.join(d, "view.json")) as f:
            sys.stdout.write(f.read())
    elif args[:2] == ["pr", "view"]:
        sys.stdout.write(json.dumps({"state": "MERGED", "mergeCommit": {"oid": "c" * 40}}))
    elif args[:2] == ["pr", "merge"]:
        pass
    else:
        sys.stderr.write("unexpected: %r\\n" % args)
        sys.exit(9)
""")


class CliTest(unittest.TestCase):
    """Runs the real executable with a stub gh first on PATH (FAKE_GH_DIR)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        stub = os.path.join(self.dir, "gh")
        with open(stub, "w") as f:
            f.write(STUB)
        os.chmod(stub, os.stat(stub).st_mode | stat.S_IXUSR)
        self.denylist = os.path.join(self.dir, "denylist.txt")
        with open(self.denylist, "w") as f:
            f.write(f"# synthetic\n{TERM}\n")
        patch = mock.patch.dict(os.environ, {"WS_DENYLIST": self.denylist})
        patch.start()
        self.addCleanup(patch.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def cli(self, view, *extra, env_extra=None):
        with open(os.path.join(self.dir, "view.json"), "w") as f:
            json.dump(view, f)
        env = dict(os.environ, FAKE_GH_DIR=self.dir,
                   PATH=self.dir + os.pathsep + os.environ.get("PATH", ""), **(env_extra or {}))
        proc = subprocess.run(
            [sys.executable, MERGE, "7", "--repo", REPO, "--wait-seconds", "0", *extra],
            capture_output=True, text=True, env=env, timeout=60,
        )
        log = os.path.join(self.dir, "calls.log")
        calls = []
        if os.path.exists(log):
            with open(log) as f:
                calls = [json.loads(line) for line in f]
        return proc, calls

    def test_cli_happy_path(self):
        proc, calls = self.cli(pr())
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("VERDICT: MERGED", proc.stdout)
        self.assertIn(["pr", "merge", "7", "--repo", REPO, "--squash",
                       "--match-head-commit", SHA, "--delete-branch"], calls)

    def test_cli_gh_runs_without_a_session_token(self):
        # ecosys#172: the tool drops GH_TOKEN and GITHUB_TOKEN itself, so a caller needs no
        # `env -u GH_TOKEN` prefix and shell-guard no longer asks for one.
        proc, calls = self.cli(pr(), env_extra={"GH_TOKEN": "fake-session-token", "GITHUB_TOKEN": "fake-ci-token"})
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("VERDICT: MERGED", proc.stdout)
        self.assertTrue([c for c in calls if c[:2] == ["pr", "merge"]])
        self.assertFalse(os.path.exists(os.path.join(self.dir, "tokens.log")),
                         "gh ran with a token variable set")

    def test_run_gh_passes_an_environment_without_tokens(self):
        seen = {}

        def fake_run(cmd, **kw):
            seen.update(kw)
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with mock.patch.dict(os.environ, {"GH_TOKEN": "fake-1", "GITHUB_TOKEN": "fake-2", "SHIP_TEST_KEEP": "1"}), \
                mock.patch.object(lib.subprocess, "run", fake_run):
            lib.run_gh(["pr", "view", "7"])
        self.assertNotIn("GH_TOKEN", seen["env"])
        self.assertNotIn("GITHUB_TOKEN", seen["env"])
        self.assertEqual(seen["env"]["SHIP_TEST_KEEP"], "1")

    def test_cli_refuses_draft(self):
        proc, calls = self.cli(pr(isDraft=True))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("VERDICT: REFUSED", proc.stdout)
        self.assertFalse([c for c in calls if c[:2] == ["pr", "merge"]])

    def test_cli_dry_run(self):
        proc, calls = self.cli(pr(), "--dry-run")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("VERDICT: DRY-RUN", proc.stdout)
        self.assertFalse([c for c in calls if c[:2] == ["pr", "merge"]])

    def test_cli_refuses_public_pr_without_provenance(self):
        # acme/demo is not in the workspace manifest, so it counts as public.
        proc, calls = self.cli(pr(body="Refs demo#7"))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("no 'Provenance:' line", proc.stdout)
        self.assertIn("treated as public", proc.stdout)
        self.assertFalse([c for c in calls if c[:2] == ["pr", "merge"]])

    def test_cli_private_repo_from_manifest_skips_provenance(self):
        # ops is private in repos.yaml; the stub gh answers for any repo.
        with open(os.path.join(self.dir, "view.json"), "w") as f:
            json.dump(pr(body=""), f)
        env = dict(os.environ, FAKE_GH_DIR=self.dir,
                   PATH=self.dir + os.pathsep + os.environ.get("PATH", ""))
        proc = subprocess.run(
            [sys.executable, MERGE, "7", "--repo", "nghiep-pham-ecosys/ops", "--wait-seconds", "0"],
            capture_output=True, text=True, env=env, timeout=60,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("private in repos.yaml; provenance check skipped", proc.stdout)
        self.assertIn("required checks: ci-result (from required_checks in repos.yaml)", proc.stdout)

    def test_cli_rejects_bad_wait_values(self):
        for extra in (["--poll-seconds", "0"], ["--timeout", "-1"]):
            with self.subTest(extra=extra):
                proc = subprocess.run([sys.executable, MERGE, "7", "--wait", *extra],
                                      capture_output=True, text=True)
                self.assertEqual(proc.returncode, 2)

    def test_cli_refuses_public_pr_with_link_in_body(self):
        proc, calls = self.cli(pr(body=f"Provenance: own work\n{LINK}"))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("PR body holds a claude.ai link", proc.stdout)
        self.assertFalse([c for c in calls if c[:2] == ["pr", "merge"]])

    def test_cli_refuses_public_pr_with_a_denylisted_term(self):
        proc, calls = self.cli(pr(body=f"Provenance: own work\nabout {TERM}"))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("PR body (line 2) holds a term from the local denylist", proc.stdout)
        self.assertNotIn(TERM, proc.stdout + proc.stderr)
        self.assertFalse([c for c in calls if c[:2] == ["pr", "merge"]])

    def test_cli_refuses_public_pr_without_a_denylist_file(self):
        os.unlink(self.denylist)
        proc, calls = self.cli(pr(), env_extra={"CI": "true"})
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("the local denylist is missing", proc.stdout)
        self.assertEqual(calls, [])

    def test_cli_wait_merges_a_green_pr(self):
        proc, calls = self.cli(pr(), "--wait", "--timeout", "5", "--poll-seconds", "1")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("VERDICT: MERGED", proc.stdout)

    def test_cli_rejects_bad_number(self):
        proc = subprocess.run([sys.executable, MERGE, "0"], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 2)

    def test_cli_usage_error_prints_a_verdict_on_stdout(self):
        # ecosys#159: `merge acme/demo 7 > log; cat log` showed nothing but a usage line on stderr.
        # The VERDICT line goes to stdout, so a log of stdout alone still holds it; the exit code stays 2.
        for argv in (["acme/demo", "7"], ["0"], ["7", "--wait", "--poll-seconds", "0"], ["7", "--no-such-flag"], []):
            with self.subTest(argv=argv):
                proc = subprocess.run([sys.executable, MERGE, *argv], capture_output=True, text=True, timeout=60)
                self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
                lines = proc.stdout.splitlines()
                self.assertEqual(len(lines), 1, proc.stdout)
                self.assertTrue(lines[0].startswith("VERDICT: ERROR ?#?: usage error: "), lines[0])
                self.assertNotIn("VERDICT: MERGED", proc.stdout)
                self.assertIn("usage: tools/ship/merge", proc.stderr)

    def test_cli_help_prints_no_verdict(self):
        proc = subprocess.run([sys.executable, MERGE, "--help"], capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn("VERDICT", proc.stdout)


if __name__ == "__main__":
    unittest.main()
