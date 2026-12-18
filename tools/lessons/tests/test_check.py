"""Tests for tools/lessons/check. Synthetic lesson logs only."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOL_DIR = HERE.parent
CHECK = TOOL_DIR / "check"
REPO = TOOL_DIR.parents[1]
sys.path.insert(0, str(TOOL_DIR))
import _lessonslib as ll  # noqa: E402

REPOS_YAML = textwrap.dedent("""\
    repos:
      - { name: ecosys, path: ., visibility: public, area: ecosys, default_branch: main }
      - { name: acme-site, path: projects/acme-site, visibility: public, area: lab, default_branch: main }
""")


def lesson(heading, seen="S1, 2026-03-02", guard="hook tools/x/guard.py", extra=""):
    lines = [f"### {heading}", "- Why: a symptom → a cause."]
    if seen is not None:
        lines.append(f"- Seen: {seen}")
    if guard is not None:
        lines.append(f"- Guard: {guard}")
    if extra:
        lines.append(extra)
    return "\n".join(lines) + "\n"


class Repo:
    """A temporary repo root with repos.yaml, a guard file and the lesson files."""

    def __init__(self, log="", guards=None, gaps=None):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "repos.yaml").write_text(REPOS_YAML, encoding="utf-8")
        (self.root / "tools" / "x").mkdir(parents=True)
        (self.root / "tools" / "x" / "guard.py").write_text("# guard\n", encoding="utf-8")
        self.log = self.root / "lessons.md"
        self.log.write_text("# Lessons\n\n## Area\n\n" + log, encoding="utf-8")
        self.guards = self.root / "guards.md"
        if guards is not None:
            self.guards.write_text("# Guarded\n\n" + guards, encoding="utf-8")
        self.gaps = self.root / "known-gaps.yaml"
        if gaps is not None:
            self.gaps.write_text(gaps, encoding="utf-8")

    def run(self):
        return ll.run(self.root, self.log, self.guards, self.gaps)

    def cli(self, *args):
        cmd = [sys.executable, str(CHECK), "--root", str(self.root), "--log", str(self.log), "--guards",
               str(self.guards), "--gaps", str(self.gaps), *args]
        return subprocess.run(cmd, capture_output=True, text=True)

    def close(self):
        self._tmp.cleanup()


def levels(result):
    return [(f.level, f.heading) for f in result.findings]


class ParseTests(unittest.TestCase):
    def test_bullets_continuations_and_sections(self):
        text = textwrap.dedent("""\
            ## First
            ### Rule one
            - Why: x.
            - Seen: S1, 2026-03-02;
              S2, 2026-03-09
            - Guard: hook a.py (blocks it;
              test b.py)
            ## Second
            ### Rule two
            - Seen: S3, 2026-03-10
            - Guard: text a skill
            """)
        one, two = ll.parse_lessons(text)
        self.assertEqual((one.heading, one.section), ("Rule one", "First"))
        self.assertEqual(one.seen, "S1, 2026-03-02; S2, 2026-03-09")
        self.assertEqual(one.guard, "hook a.py (blocks it; test b.py)")
        self.assertEqual((two.section, two.guard), ("Second", "text a skill"))

    def test_fenced_code_is_skipped(self):
        text = "## A\n```markdown\n### <Rule>\n- Guard: <kind>\n```\n### Real\n- Seen: 2026-03-02\n- Guard: none\n"
        self.assertEqual([x.heading for x in ll.parse_lessons(text)], ["Real"])

    def test_seen_dates_are_distinct_and_months_count(self):
        self.assertEqual(ll.seen_dates("S1, 2026-03-02 (twice); S2, 2026-03-02"), {"2026-03-02"})
        self.assertEqual(len(ll.seen_dates("stack, 2026-03; later, 2026-03-17")), 2)
        self.assertEqual(ll.seen_dates("acme-site#12, no date"), set())

    def test_split_clauses_keeps_parentheses_and_backticks(self):
        self.assertEqual(ll.split_clauses("hook a.py (x; y); test `p;q`; pending acme-site#3"),
                         ["hook a.py (x; y)", "test `p;q`", "pending acme-site#3"])


class ClassifyTests(unittest.TestCase):
    repos = {"ecosys", "acme-site"}

    def kind(self, guard):
        return ll.classify_guard(guard, self.repos)

    def test_machine_kinds_and_paths_here(self):
        info = self.kind("hook .claude/hooks/x-guard.py (test .claude/hooks/tests/test_x.py XTest), ecosys#9")
        self.assertEqual(info.kind, "machine")
        self.assertEqual(info.paths, [".claude/hooks/x-guard.py", ".claude/hooks/tests/test_x.py"])

    def test_paths_in_another_repo_are_not_collected(self):
        info = self.kind("tool acme-site src/app/check.py (test tests/test_check.py), acme-site#4")
        self.assertEqual((info.kind, info.paths), ("machine", []))

    def test_ecosys_named_as_the_repo_is_still_checked(self):
        self.assertEqual(self.kind("tool ecosys tools/x/guard.py").paths, ["tools/x/guard.py"])

    def test_machine_clause_after_a_text_clause_counts(self):
        self.assertEqual(self.kind("text a skill step; ci .github/workflows/ci.yml").kind, "machine")

    def test_pending(self):
        self.assertEqual(self.kind("pending acme-site#12 (planned)").kind, "pending")
        self.assertEqual(self.kind("pending later").kind, "text")

    def test_not_automatable_needs_a_reason(self):
        self.assertEqual(self.kind("not automatable — an external web page").problems, [])
        self.assertEqual(self.kind("not automatable - the chat is outside").kind, "not-automatable")
        self.assertTrue(self.kind("not automatable — judgement").problems)
        self.assertTrue(self.kind("not automatable").problems)

    def test_older_none_spelling(self):
        self.assertEqual(self.kind("none: external GitHub status not refreshed").kind, "not-automatable")
        self.assertTrue(self.kind("none: judgement").problems)

    def test_text_forms(self):
        for guard in ("ritual step", "none yet (candidate: a hook)", "skills/core reference", "memory note",
                      "the lane brief template", "reviewer-correctness", "none (this lesson)"):
            self.assertEqual(self.kind(guard).kind, "text", guard)
        self.assertEqual(self.kind("").kind, "empty")
        self.assertEqual(self.kind(None).kind, "empty")

    def test_words_that_are_not_paths(self):
        self.assertEqual(ll.path_tokens("ci-result job, pd-balanced, acme-site#3, MergeTest, https://x.test/a/b"), [])
        self.assertEqual(ll.path_tokens("`tools/a/b.py::Cls`, x.md."), ["tools/a/b.py", "x.md"])


class LogRuleTests(unittest.TestCase):
    def setUp(self):
        self.repos = []

    def tearDown(self):
        for r in self.repos:
            r.close()

    def repo(self, *args, **kwargs):
        r = Repo(*args, **kwargs)
        self.repos.append(r)
        return r

    def test_text_guard_seen_twice_fails(self):
        r = self.repo(lesson("Twice", seen="S1, 2026-03-02; S2, 2026-03-05", guard="ritual step in the skill"))
        res = r.run()
        self.assertTrue(res.failed)
        self.assertIn(("FAIL", "Twice"), levels(res))

    def test_text_guard_seen_once_warns(self):
        res = self.repo(lesson("Once", guard="text the brief template")).run()
        self.assertFalse(res.failed)
        self.assertEqual(levels(res), [("WARN", "Once")])

    def test_not_automatable_may_collect_seen_lines(self):
        res = self.repo(lesson("Ext", seen="2026-03-02; 2026-03-05; 2026-03-09",
                               guard="not automatable — an external web page in the browser")).run()
        self.assertEqual(levels(res), [])

    def test_machine_guard_path_must_exist_here(self):
        good = self.repo(lesson("Good", seen="2026-03-02; 2026-03-05", guard="hook tools/x/guard.py")).run()
        self.assertEqual(levels(good), [])
        bad = self.repo(lesson("Bad", guard="test tools/x/tests/test_gone.py")).run()
        self.assertTrue(bad.failed)
        self.assertIn("does not exist", bad.findings[0].message)

    def test_other_repo_paths_are_not_checked(self):
        res = self.repo(lesson("Far", guard="tool acme-site src/not/cloned.py, acme-site#4")).run()
        self.assertEqual(levels(res), [])

    def test_missing_guard_or_seen_fails(self):
        res = self.repo(lesson("NoGuard", guard=None) + "\n" + lesson("NoSeen", seen=None)).run()
        self.assertEqual(sorted(levels(res)), [("FAIL", "NoGuard"), ("FAIL", "NoSeen")])

    def test_not_automatable_without_reason_fails(self):
        res = self.repo(lesson("Lazy", guard="not automatable")).run()
        self.assertTrue(res.failed)

    def test_pending_seen_twice_warns(self):
        res = self.repo(lesson("Planned", seen="2026-03-02; 2026-03-05", guard="pending acme-site#7")).run()
        self.assertEqual(levels(res), [("WARN", "Planned")])
        once = self.repo(lesson("Planned once", guard="pending acme-site#7")).run()
        self.assertEqual(levels(once), [])

    def test_known_gap_turns_the_failure_into_a_counted_warning(self):
        gaps = 'gaps:\n  - lesson: "Twice"\n    followup: "ecosys: build the check"\n    issue: ecosys#99\n'
        res = self.repo(lesson("Twice", seen="2026-03-02; 2026-03-05", guard="ritual"), gaps=gaps).run()
        self.assertFalse(res.failed)
        self.assertEqual(res.counts["known-gaps"], 1)
        self.assertIn("KNOWN GAP", res.findings[0].message)
        self.assertIn("ecosys#99", res.findings[0].message)

    def test_stale_known_gap_fails(self):
        gaps = 'gaps:\n  - lesson: "Twice"\n    followup: "ecosys: build the check"\n'
        res = self.repo(lesson("Twice", seen="2026-03-02; 2026-03-05", guard="hook tools/x/guard.py"),
                        gaps=gaps).run()
        self.assertTrue(res.failed)
        self.assertIn("no longer matches", res.findings[-1].message)
        gone = self.repo("", gaps='gaps:\n  - lesson: "Renamed"\n    followup: "x: y"\n').run()
        self.assertTrue(gone.failed)

    def test_bad_gaps_file_is_an_input_error(self):
        r = self.repo(lesson("A"), gaps="gaps:\n  - lesson: A\n")
        with self.assertRaises(ValueError):
            r.run()

    def test_guards_file_needs_machine_guards_and_retired_reasons(self):
        guards = ("## Shell\n\n" + lesson("Blocked", guard="hook tools/x/guard.py") + "\n"
                  + lesson("Only text", guard="text a runbook") + "\n## Retired\n\n"
                  + lesson("Old", guard=None, extra="- Retired: 2026-03-09: the tool is gone") + "\n"
                  + lesson("Old two", guard=None))
        res = self.repo("", guards=guards).run()
        self.assertEqual(sorted(levels(res)), [("FAIL", "Old two"), ("FAIL", "Only text")])
        self.assertEqual(res.counts["retired"], 2)

    def test_guards_file_path_gone_fails(self):
        res = self.repo("", guards="## A\n\n" + lesson("Removed", guard="hook .claude/hooks/gone.py")).run()
        self.assertTrue(res.failed)


class CliTests(unittest.TestCase):
    def test_exit_codes_summary_and_quiet(self):
        r = Repo(lesson("Once", guard="text a skill") + "\n" + lesson("Guarded"))
        try:
            ok = r.cli()
            self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
            self.assertIn("WARN:", ok.stdout)
            self.assertIn("2 lessons: 1 machine-guarded", ok.stdout)
            self.assertIn("0 failures, 1 warnings", ok.stdout)
            self.assertNotIn("WARN:", r.cli("--quiet").stdout)
        finally:
            r.close()
        r = Repo(lesson("Twice", seen="2026-03-02; 2026-03-05", guard="memory note"))
        try:
            bad = r.cli("--quiet")
            self.assertEqual(bad.returncode, 1)
            self.assertIn("FAIL:", bad.stdout)
        finally:
            r.close()

    def test_missing_log_and_bad_yaml(self):
        r = Repo("")
        try:
            r.log.unlink()
            self.assertEqual(r.cli().returncode, 2)
        finally:
            r.close()
        r = Repo(lesson("A"), gaps="gaps: [unclosed\n")
        try:
            out = r.cli()
            self.assertEqual(out.returncode, 2)
            self.assertIn("cannot read input", out.stderr)
        finally:
            r.close()


class RealLogTests(unittest.TestCase):
    def test_the_workspace_lesson_logs_pass(self):
        out = subprocess.run([sys.executable, str(CHECK), "--root", str(REPO), "--quiet"], capture_output=True,
                             text=True)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)


if __name__ == "__main__":
    unittest.main()
