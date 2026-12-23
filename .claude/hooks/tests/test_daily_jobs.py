"""session-start-check: standing daily jobs versus the numbered steps of daily-start (ecosys#150).

Synthetic fixtures only: the real automations file lives in a private repo.
"""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _harness import HOOKS_DIR, run_clean  # noqa: E402

if HOOKS_DIR not in sys.path:
    sys.path.insert(0, HOOKS_DIR)

import _dailyjobs  # noqa: E402

SKILL = """# daily-start

## 1. Morning report

1. **Calendar.** Read today's events.
2. **Acme digest.** Build the Acme digest and
   send it to the Example Co inbox.

   Extra paragraph of step 2.
3. **Widget check.** Run `just widget-check`.

## 2. Close of day

Plain text that mentions the Orphan report but is not a step.

```
4. Not a step: inside a code fence (Fence job).
```
"""

AUTOMATIONS_ALL = """# Automations

## Scheduled jobs

| # | name | schedule | status |
|---|---|---|---|
| 1 | Nightly Orphan report | daily 03:00 | on |

## Standing daily jobs

| # | name | daily-start | owner | status |
|---|---|---|---|---|
| D1 | Acme digest | acme digest | pro | on |
| D2 | Widget check |  | team | on |
| D3 | Old Orphan report | Orphan report |  | off since 2026-01-01 |

## History

| name | daily-start |
|---|---|
| Fence job | Fence job |
"""

AUTOMATIONS_MISSING = AUTOMATIONS_ALL.replace("| D2 | Widget check |  | team | on |",
                                              "| D2 | Widget check |  | team | on |\n"
                                              "| D4 | Example Co summary | Example Co summary | team | on |\n"
                                              "| D5 | Fence job |  | pro | on |\n"
                                              "| D6 | Acme pause | Acme pause |  | paused |")

START = {"session_id": "t", "hook_event_name": "SessionStart", "source": "startup"}


class DailyJobsHookTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = os.path.join(self.tmp.name, "example-ws")
        os.makedirs(os.path.join(self.ws, "skills", "daily-start"))
        os.makedirs(os.path.join(self.ws, "private", "ops"))
        with open(os.path.join(self.ws, "skills", "daily-start", "SKILL.md"), "w", encoding="utf-8") as fh:
            fh.write(SKILL)

    def tearDown(self):
        self.tmp.cleanup()

    def write_automations(self, text):
        with open(os.path.join(self.ws, "private", "ops", "automations.md"), "w", encoding="utf-8") as fh:
            fh.write(text)

    def start(self, project=None, cwd=None):
        env = {"CLAUDE_PROJECT_DIR": project or self.ws}
        return run_clean("session-start-check.py", {**START, "cwd": cwd or self.ws}, env_extra=env)

    def test_one_warning_line_per_job_without_a_step(self):
        self.write_automations(AUTOMATIONS_MISSING)
        code, err, out = self.start()
        self.assertEqual(code, 0, err)
        data = json.loads(out)
        lines = data["systemMessage"].splitlines()
        self.assertEqual(len(lines), 2, lines)
        self.assertIn('standing daily job "Example Co summary"', lines[0])
        self.assertIn('standing daily job "Fence job"', lines[1])
        for line in lines:
            self.assertTrue(line.startswith("session-start-check: "))
            self.assertIn("skills/daily-start/SKILL.md", line)
        self.assertEqual(data["hookSpecificOutput"]["additionalContext"], data["systemMessage"])
        self.assertEqual(data["hookSpecificOutput"]["hookEventName"], "SessionStart")
        self.assertNotIn("permissionDecision", data["hookSpecificOutput"])

    def test_quiet_when_every_job_has_a_step(self):
        self.write_automations(AUTOMATIONS_ALL)
        code, err, out = self.start()
        self.assertEqual((code, out.strip(), err.strip()), (0, "", ""))

    def test_quiet_when_the_automations_file_is_absent(self):
        code, err, out = self.start()
        self.assertEqual((code, out.strip(), err.strip()), (0, "", ""))

    def test_one_line_when_the_file_has_no_standing_section(self):
        for text in ("# Automations\n\n| # | name | daily-start |\n|---|---|---|\n| 1 | Orphan | Orphan |\n",
                     "# Automations\n\n## Standing daily jobs\n\nNone yet.\n\n## History\n\n| a | b |\n|---|---|\n"):
            with self.subTest(text=text[:40]):
                self.write_automations(text)
                code, err, out = self.start()
                self.assertEqual(code, 0, err)
                lines = json.loads(out)["systemMessage"].splitlines()
                self.assertEqual(len(lines), 1, lines)
                self.assertIn('no table under a "Standing daily jobs" heading', lines[0])

    def test_quiet_when_every_standing_row_is_off(self):
        self.write_automations("## Standing daily jobs\n\n| name | status |\n|---|---|\n| Acme | off |\n")
        code, err, out = self.start()
        self.assertEqual((code, out.strip(), err.strip()), (0, "", ""))

    def test_a_bad_byte_does_not_skip_the_check(self):
        path = os.path.join(self.ws, "private", "ops", "automations.md")
        with open(path, "wb") as fh:
            fh.write(b"# Automations \xff\xfe\n\n" + AUTOMATIONS_MISSING.encode("utf-8"))
        skill = os.path.join(self.ws, "skills", "daily-start", "SKILL.md")
        with open(skill, "ab") as fh:
            fh.write(b"\nBad byte \xff here.\n")
        code, err, out = self.start()
        self.assertEqual(code, 0, err)
        self.assertEqual(len(json.loads(out)["systemMessage"].splitlines()), 2)

    def test_worktree_session_reads_the_workspace_file_and_its_own_skill(self):
        self.write_automations(AUTOMATIONS_MISSING)
        lane = os.path.join(self.ws, ".tmp-session", "wt", "s1-lane-a")
        os.makedirs(os.path.join(lane, "skills", "daily-start"))
        with open(os.path.join(lane, "skills", "daily-start", "SKILL.md"), "w", encoding="utf-8") as fh:
            fh.write(SKILL + "\n5. **Example Co summary.** Write it.\n6. **Fence job.** Run it.\n")
        code, err, out = self.start(project=lane, cwd=lane)
        self.assertEqual(code, 0, err)
        message = json.loads(out)["systemMessage"]
        self.assertIn("inside a worktree", message)
        self.assertNotIn("standing daily job", message)

    def test_missing_skill_reports_every_job(self):
        self.write_automations(AUTOMATIONS_ALL)
        os.remove(os.path.join(self.ws, "skills", "daily-start", "SKILL.md"))
        code, err, out = self.start()
        self.assertEqual(code, 0, err)
        self.assertEqual(len(json.loads(out)["systemMessage"].splitlines()), 2)


# Steps 1-14 with synthetic titles; the numbers are the daily-start sections that SKIPS gives to the seats.
OWNER_SKILL = "# daily-start\n\n## 1. Morning report\n\n" + "".join(
    f"{n}. **Acme task {n}.** Do it.\n" for n in range(1, 15)) + "\n## 3. Close of day\n\n- Score.\n"


def owner_table(*rows):
    head = "# Automations\n\n## Standing daily jobs\n\n| # | name | daily-start | owner | status |\n|---|---|---|---|---|\n"
    return head + "".join(f"| {i} | {name} | {key} | {owner} | on |\n" for i, (name, key, owner) in enumerate(rows))


class OwnerCheckTest(unittest.TestCase):
    """One owner per standing daily job, checked against SKIPS of `just morning` (ecosys#193)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = os.path.join(self.tmp.name, "example-ws")
        os.makedirs(os.path.join(self.ws, "skills", "daily-start"))
        os.makedirs(os.path.join(self.ws, "private", "ops"))
        self.skill = os.path.join(self.ws, "skills", "daily-start", "SKILL.md")
        self.automations = os.path.join(self.ws, "private", "ops", "automations.md")
        with open(self.skill, "w", encoding="utf-8") as fh:
            fh.write(OWNER_SKILL)

    def tearDown(self):
        self.tmp.cleanup()

    def problems(self, text, lib=None):
        with open(self.automations, "w", encoding="utf-8") as fh:
            fh.write(text)
        return _dailyjobs.owner_problems(self.automations, self.skill, lib)

    def test_rows_that_match_the_skip_table_pass(self):
        text = owner_table(("Calendar", "Acme task 1", "team"), ("Job mail", "Acme task 2", "pro"),
                           ("API channels", "Acme task 8", "team"), ("X post and reply", "Acme task 8", "pro"),
                           ("Page and video replies", "Acme task 9", "team"), ("Outside replies", "Acme task 9", "Pro"),
                           ("Pack build", "Acme task 13", "team"), ("Pack posting", "Acme task 13", "pro"),
                           ("Community drafts", "Acme task 14", "team"), ("Community posts", "Acme task 14", "pro"),
                           ("Study check", "-", "pro"), ("Day score", "-", "team"))
        self.assertEqual(self.problems(text), [])

    def test_a_row_needs_exactly_one_owner(self):
        text = owner_table(("Calendar", "Acme task 1", ""), ("Board", "Acme task 3", "team, pro"),
                           ("Reminder reset", "-", "both"), ("Jobs", "Acme task 4", "team"))
        problems = self.problems(text)
        self.assertEqual(len(problems), 3, problems)
        self.assertIn('"Calendar" has no owner; write exactly one of team, pro', problems[0])
        self.assertIn('"Board" has owner "team, pro"', problems[1])
        self.assertIn('"Reminder reset" has owner "both"', problems[2])

    def test_an_owner_that_disagrees_with_skips_is_named(self):
        text = owner_table(("Calendar", "Acme task 1", "pro"), ("Job mail", "Acme task 2", "team"),
                           ("Video", "Acme task 11", "team"))
        problems = self.problems(text)
        self.assertEqual(len(problems), 2, problems)
        self.assertIn('"Calendar" is owned by pro, but `just morning` leaves daily-start step 1 (Lịch hôm nay) to '
                      'team', problems[0])
        self.assertIn('"Job mail" is owned by team', problems[1])
        self.assertIn("step 2 (Mail tuyển dụng) to pro", problems[1])

    def test_a_table_without_an_owner_column_gets_one_line(self):
        problems = self.problems("## Standing daily jobs\n\n| name | daily-start |\n|---|---|\n"
                                 "| Calendar | Acme task 1 |\n| Job mail | Acme task 2 |\n")
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("no owner column", problems[0])

    def test_unmatched_rows_and_absent_files_are_left_to_the_step_check(self):
        self.assertEqual(self.problems(owner_table(("Orphan", "Orphan report", "pro"))), [])
        self.assertEqual(self.problems("# Automations\n\nNo section.\n"), [])
        os.remove(self.automations)
        self.assertEqual(_dailyjobs.owner_problems(self.automations, self.skill), [])

    def test_a_bad_skip_table_is_reported(self):
        real = _dailyjobs.load_skips()

        class Lib:
            SECTIONS = real.SECTIONS
            seat_state = staticmethod(real.seat_state)

            @staticmethod
            def skip_problems():
                return ["section 3 (Board) is not printed on exactly one seat"]

        problems = self.problems(owner_table(("Board", "Acme task 3", "team")), lib=Lib)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("SKIPS in tools/session/_morninglib.py: section 3 (Board)", problems[0])

    def test_the_real_skip_table_is_sound(self):
        self.assertEqual(_dailyjobs.load_skips().skip_problems(), [])

    def test_dash_rows_need_no_step(self):
        text = owner_table(("Study check", "-", "pro"))
        with open(self.automations, "w", encoding="utf-8") as fh:
            fh.write(text)
        self.assertEqual(_dailyjobs.missing_steps(self.automations, self.skill), [])

    def test_hook_prints_one_line_per_owner_problem(self):
        with open(self.automations, "w", encoding="utf-8") as fh:
            fh.write(owner_table(("Calendar", "Acme task 1", "pro"), ("Job mail", "Acme task 2", "pro")))
        code, err, out = run_clean("session-start-check.py", {**START, "cwd": self.ws},
                                   env_extra={"CLAUDE_PROJECT_DIR": self.ws})
        self.assertEqual(code, 0, err)
        lines = json.loads(out)["systemMessage"].splitlines()
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith('session-start-check: standing daily job "Calendar" is owned by pro'))
        self.assertIn("ecosys#193", lines[0])


class DailyJobsParseTest(unittest.TestCase):
    def test_jobs_come_only_from_the_standing_section(self):
        self.assertEqual(_dailyjobs.parse_jobs(AUTOMATIONS_ALL),
                         [("Acme digest", "acme digest"), ("Widget check", "Widget check")])

    def test_name_falls_back_to_the_first_column_that_is_not_number(self):
        text = "### Standing daily jobs (main session)\n\n| # | job | daily-start step |\n|--|--|--|\n| 1 | Acme | Acme run |\n"
        self.assertEqual(_dailyjobs.parse_jobs(text), [("Acme", "Acme run")])

    def test_key_matches_whole_words_only(self):
        steps = _dailyjobs.parse_steps("1. **CVE scan.** Check the Acme feed.\n2. **Run the CV build.**\n")
        self.assertFalse(_dailyjobs.contains(steps[0], "CV"))
        self.assertTrue(_dailyjobs.contains(steps[1], "cv"))
        self.assertTrue(_dailyjobs.contains(steps[1], "CV build"))
        self.assertFalse(_dailyjobs.contains(steps[1], "CV bui"))

    def test_link_syntax_is_reduced_to_its_text(self):
        steps = _dailyjobs.parse_steps("1. **Post to the [Acme forum](https://example.com/acme).** Daily.\n")
        self.assertTrue(_dailyjobs.contains(steps[0], "Acme forum"))
        self.assertTrue(_dailyjobs.contains(steps[0], "[Acme forum](https://example.com/other)"))
        self.assertFalse(_dailyjobs.contains(steps[0], "example.com"))

    def test_lazy_continuation_belongs_to_the_step(self):
        text = ("1. **Acme digest.** Build it and\nsend the Example Co summary too.\n"
                "Still the same paragraph.\n\nA new paragraph, not the step.\n"
                "2. **Second.** Text\n## Heading after step\n- a list item\n")
        steps = _dailyjobs.parse_steps(text)
        self.assertEqual(len(steps), 2)
        self.assertIn("example co summary", steps[0])
        self.assertIn("still the same paragraph", steps[0])
        self.assertNotIn("new paragraph", steps[0])
        self.assertNotIn("heading after step", steps[1])
        self.assertNotIn("a list item", steps[1])

    def test_numbered_steps_keep_their_numbers(self):
        steps = _dailyjobs.parse_numbered_steps("1. **One.** A\n12a) **Twelve.** B\n- c\n")
        self.assertEqual(steps, [(1, "one. a"), (12, "twelve. b")])

    def test_owner_cell_is_read(self):
        self.assertEqual(_dailyjobs.parse_rows(AUTOMATIONS_ALL),
                         [("Acme digest", "acme digest", "pro"), ("Widget check", "Widget check", "team")])
        self.assertEqual(_dailyjobs.parse_rows("## Standing daily jobs\n\n| name |\n|---|\n| Acme |\n"),
                         [("Acme", "Acme", None)])

    def test_steps_keep_continuations_and_skip_fences(self):
        steps = _dailyjobs.parse_steps(SKILL)
        self.assertEqual(len(steps), 3)
        self.assertIn("send it to the example co inbox", steps[1])
        self.assertIn("extra paragraph of step 2", steps[1])
        self.assertIn("just widget-check", steps[2])
        self.assertFalse(any("fence job" in s for s in steps))
        self.assertFalse(any("orphan" in s for s in steps))


if __name__ == "__main__":
    unittest.main()
