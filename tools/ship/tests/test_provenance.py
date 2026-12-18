"""Tests for tools/ship/_provenance.py (ecosys#138). Synthetic data only
(org example-org, repos acme-*).

Run: python3 -m unittest discover -s tools/ship/tests -p 'test_*.py'
"""

from __future__ import annotations

import os
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
SHIP = os.path.dirname(HERE)
sys.path.insert(0, SHIP)

import _provenance as prov  # noqa: E402

DERIVED_OK = (
    "Provenance: derived from a public robotics tutorial; compared question by question "
    "with graded material: none match; privacy review before first push: pass"
)


def body(*lines):
    return "\n".join(["## What", "A change.", "", *lines, "", "Refs acme-site#3"])


class CheckBodyTest(unittest.TestCase):
    def assertPass(self, text):
        self.assertEqual(prov.check_body(text), [], text)

    def assertFails(self, text, fragment):
        reasons = prov.check_body(text)
        self.assertTrue(reasons, f"expected a refusal for: {text!r}")
        self.assertIn(fragment, "; ".join(reasons))
        return reasons

    # --- passes -----------------------------------------------------------

    def test_own_work(self):
        self.assertPass(body("Provenance: own work"))

    def test_own_work_with_note(self):
        self.assertPass(body("Provenance: own work, written from the Example Co public docs"))

    def test_own_work_trailing_period_and_case(self):
        self.assertPass(body("provenance: Own work."))

    def test_own_work_with_harmless_note(self):
        for note in ("refactor", "tests for the Acme parser", "add a dataclass"):
            with self.subTest(note=note):
                self.assertPass(body(f"Provenance: own work, {note}"))

    def test_valid_derived_line(self):
        self.assertPass(body(DERIVED_OK))

    def test_derived_clauses_in_any_order(self):
        self.assertPass(body(
            "Provenance: derived from lecture slides; privacy review before first push: pass; "
            "compared question by question with graded material: none match"
        ))

    def test_crlf_body(self):
        self.assertPass("What\r\nProvenance: own work\r\nRefs acme-site#3\r\n")

    # --- refusals ---------------------------------------------------------

    def test_missing_line(self):
        self.assertFails(body("No provenance here."), "PR body has no 'Provenance:' line")

    def test_empty_body(self):
        self.assertFails("", "PR body has no 'Provenance:' line")
        self.assertFails(None, "PR body has no 'Provenance:' line")

    def test_two_lines(self):
        self.assertFails(
            body("Provenance: own work", DERIVED_OK),
            "PR body has 2 'Provenance:' lines; keep exactly one",
        )

    def test_unknown_form(self):
        self.assertFails(body("Provenance: mostly mine"),
                         "provenance line is neither 'own work' nor 'derived from ...'")

    def test_own_work_prefix_without_comma_is_not_own_work(self):
        self.assertFails(body("Provenance: own workshop notes"), "neither 'own work'")

    def test_own_work_note_that_describes_derived_work(self):
        notes = ("derived from course lab 3", "Adapted from a tutorial", "based on the lecture",
                 "ported from Example Co code", "copied from a gist", "for the class",
                 "assignment helper", "client demo", "COURSE notes")
        for note in notes:
            with self.subTest(note=note):
                reasons = self.assertFails(body(f"Provenance: own work, {note}"),
                                           "provenance says own work but its note says")
                self.assertIn("use the derived form", reasons[0])

    def test_repeated_comparison_clause(self):
        reasons = self.assertFails(
            body("Provenance: derived from course labs; compared question by question with "
                 "graded material: none match; privacy review before first push: pass; "
                 "compared question by question with graded material: 2 match"),
            "repeats the clause 'compared question by question with graded material' 2 times",
        )
        self.assertEqual(len(reasons), 1)

    def test_repeated_privacy_clause(self):
        self.assertFails(
            body("Provenance: derived from course labs; compared question by question with "
                 "graded material: none match; privacy review before first push: pass; "
                 "privacy review before first push: fail"),
            "repeats the clause 'privacy review before first push' 2 times",
        )

    def test_only_none_match_is_accepted(self):
        for result in ("no match", "none matched", "no matches"):
            with self.subTest(result=result):
                self.assertFails(
                    body("Provenance: derived from course labs; compared question by question "
                         f"with graded material: {result}; privacy review before first push: pass"),
                    "found a match",
                )

    def test_derived_without_any_clause(self):
        reasons = self.assertFails(body("Provenance: derived from course labs"),
                                   "lacks 'compared question by question")
        self.assertIn("lacks 'privacy review before first push: pass'", "; ".join(reasons))
        self.assertEqual(len(reasons), 2)

    def test_derived_without_comparison(self):
        reasons = self.assertFails(
            body("Provenance: derived from course labs; privacy review before first push: pass"),
            "lacks 'compared question by question with graded material: none match'",
        )
        self.assertEqual(len(reasons), 1)

    def test_derived_without_privacy_review(self):
        reasons = self.assertFails(
            body("Provenance: derived from course labs; compared question by question with "
                 "graded material: none match"),
            "lacks 'privacy review before first push: pass'",
        )
        self.assertEqual(len(reasons), 1)

    def test_derived_with_a_match(self):
        for result in ("1 match", "question 9 matches", "match", ""):
            with self.subTest(result=result):
                self.assertFails(
                    body("Provenance: derived from course labs; compared question by question "
                         f"with graded material: {result}; privacy review before first push: pass"),
                    "found a match",
                )

    def test_derived_with_failed_privacy_review(self):
        self.assertFails(
            body("Provenance: derived from course labs; compared question by question with "
                 "graded material: none match; privacy review before first push: fail"),
            "privacy review did not pass (got 'fail')",
        )

    def test_derived_without_source(self):
        self.assertFails(
            body("Provenance: derived from; compared question by question with graded "
                 "material: none match; privacy review before first push: pass"),
            "names no source",
        )


class VisibilityTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "ws"
        self.root.mkdir()
        (self.root / "repos.yaml").write_text(textwrap.dedent("""\
            org: example-org
            repos:
              - { name: acme-site, path: projects/acme-site, visibility: public,  area: lab, default_branch: main }
              - { name: acme-ops,  path: private/acme-ops,   visibility: private, area: ecosys, default_branch: main }
        """), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def overlay(self, root):
        path = root / "private" / "ops" / "repos.private.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent("""\
            org: example-org
            repos:
              - { name: acme-secret, path: projects/acme-secret, visibility: private, area: jobs, default_branch: main }
        """), encoding="utf-8")

    def test_public_repo(self):
        vis = prov.repo_visibility("example-org/acme-site", self.root)
        self.assertTrue(vis.is_public)
        self.assertEqual(vis.source, "public in repos.yaml")

    def test_private_repo(self):
        vis = prov.repo_visibility("example-org/acme-ops", self.root)
        self.assertFalse(vis.is_public)
        self.assertEqual(vis.source, "private in repos.yaml")

    def test_private_overlay_repo(self):
        self.overlay(self.root)
        vis = prov.repo_visibility("example-org/acme-secret", self.root)
        self.assertFalse(vis.is_public)
        self.assertEqual(vis.source, "private in the private overlay")

    def test_overlay_found_from_a_lane_worktree(self):
        self.overlay(self.root)
        lane = self.root / ".tmp-session" / "wt" / "S1-lane"
        lane.mkdir(parents=True)
        (lane / "repos.yaml").write_text((self.root / "repos.yaml").read_text(), encoding="utf-8")
        vis = prov.repo_visibility("example-org/acme-secret", lane)
        self.assertFalse(vis.is_public)

    def test_unlisted_repo_is_public(self):
        vis = prov.repo_visibility("example-org/acme-new", self.root)
        self.assertTrue(vis.is_public)
        self.assertIn("treated as public", vis.source)

    def test_other_org_is_public(self):
        vis = prov.repo_visibility("acme/acme-ops", self.root)
        self.assertTrue(vis.is_public)
        self.assertIn("not in the workspace org", vis.source)

    def test_unreadable_manifest_is_public_without_parser_text(self):
        (self.root / "repos.yaml").write_text("org: [unclosed\n", encoding="utf-8")
        vis = prov.repo_visibility("example-org/acme-ops", self.root)
        self.assertTrue(vis.is_public)
        self.assertIn("could not be read", vis.source)
        self.assertNotIn("unclosed", vis.source)

    def test_bad_overlay_is_public_without_parser_text(self):
        path = self.root / "private" / "ops" / "repos.private.yaml"
        path.parent.mkdir(parents=True)
        path.write_text("org: example-org\nrepos: [acme-hidden-name\n", encoding="utf-8")
        vis = prov.repo_visibility("example-org/acme-ops", self.root)
        self.assertTrue(vis.is_public)
        self.assertNotIn("acme-hidden-name", vis.source)


if __name__ == "__main__":
    unittest.main()
