"""Tests for tools/jobs/check. Synthetic data only (Example Co, Acme, ...)."""

from __future__ import annotations

import datetime as dt
import hashlib
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOL_DIR = HERE.parent
CHECK = TOOL_DIR / "check"
sys.path.insert(0, str(TOOL_DIR))
import _jobslib as jl  # noqa: E402

TODAY = dt.date(2026, 3, 12)  # Thursday; ISO week runs 2026-03-09 .. 2026-03-15


def rec(id_, stage="applied", applied="2026-03-10", last=None, **extra):
    r = {
        "id": id_, "company": f"Example Co {id_}", "role": "Data Analyst",
        "stage": stage, "applied_on": applied, "last_contact_on": last if last is not None else applied,
        "channel": "job board", "pay": "as posted", "cv": "cv-general", "next": "wait", "notes": "",
    }
    r.update(extra)
    return r


class ValidateTests(unittest.TestCase):
    def test_valid_records_pass(self):
        errors, warnings = jl.validate([rec(1), rec(2, stage="lead", applied="", last="")], TODAY)
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [])

    def test_duplicate_id(self):
        errors, _ = jl.validate([rec(1), rec(1)], TODAY)
        self.assertTrue(any("duplicate id" in e for e in errors), errors)

    def test_non_integer_id(self):
        errors, _ = jl.validate([rec("7")], TODAY)
        self.assertTrue(any("id must be an integer" in e for e in errors), errors)

    def test_unknown_stage(self):
        errors, _ = jl.validate([rec(1, stage="hired")], TODAY)
        self.assertTrue(any("unknown stage" in e for e in errors), errors)

    def test_missing_required_field(self):
        r = rec(1)
        del r["cv"]
        errors, _ = jl.validate([r], TODAY)
        self.assertIn("#1: missing field 'cv'", errors)

    def test_bad_date(self):
        errors, _ = jl.validate([rec(1, applied="12/03/2026")], TODAY)
        self.assertTrue(any("not an ISO date" in e for e in errors), errors)

    def test_legal_history(self):
        hist = [{"on": "2026-03-01", "stage": "applied"}, {"on": "2026-03-05", "stage": "screen"},
                {"on": "2026-03-09", "stage": "interview"}]
        errors, _ = jl.validate([rec(1, stage="interview", applied="2026-03-01", history=hist)], TODAY)
        self.assertEqual(errors, [])

    def test_illegal_transition(self):
        hist = [{"on": "2026-03-01", "stage": "applied"}, {"on": "2026-03-05", "stage": "offer"}]
        errors, _ = jl.validate([rec(1, stage="offer", applied="2026-03-01", history=hist)], TODAY)
        self.assertTrue(any("illegal transition applied → offer" in e for e in errors), errors)

    def test_ghosted_revival_is_legal(self):
        hist = [{"on": "2026-02-01", "stage": "applied"}, {"on": "2026-02-20", "stage": "ghosted"},
                {"on": "2026-03-02", "stage": "screen"}]
        errors, _ = jl.validate([rec(1, stage="screen", applied="2026-02-01", history=hist)], TODAY)
        self.assertEqual(errors, [])

    def test_history_must_end_at_stage(self):
        hist = [{"on": "2026-03-01", "stage": "applied"}]
        errors, _ = jl.validate([rec(1, stage="screen", applied="2026-03-01", history=hist)], TODAY)
        self.assertTrue(any("does not match stage" in e for e in errors), errors)

    def test_history_dates_must_not_go_back(self):
        hist = [{"on": "2026-03-05", "stage": "applied"}, {"on": "2026-03-01", "stage": "rejected"}]
        errors, _ = jl.validate([rec(1, stage="rejected", applied="2026-03-05", history=hist,
                                     closed_reason="no")], TODAY)
        self.assertTrue(any("before the previous step" in e for e in errors), errors)

    def test_closed_without_reason_warns(self):
        errors, warnings = jl.validate([rec(1, stage="rejected")], TODAY)
        self.assertEqual(errors, [])
        self.assertTrue(any("without closed_reason" in w for w in warnings), warnings)

    def test_unknown_field_warns(self):
        errors, warnings = jl.validate([rec(1, salary_band="x")], TODAY)
        self.assertEqual(errors, [])
        self.assertTrue(any("unknown field 'salary_band'" in w for w in warnings), warnings)

    def test_hold_close_is_known_field(self):
        errors, warnings = jl.validate([rec(1, hold_close="exam pending on my side")], TODAY)
        self.assertEqual((errors, warnings), ([], []))

    def test_hold_14d_is_deprecated_alias(self):
        errors, warnings = jl.validate([rec(1, hold_14d="exam pending on my side")], TODAY)
        self.assertEqual(errors, [])
        self.assertEqual(warnings, ["#1: field 'hold_14d' is deprecated, rename it to 'hold_close'"])

    def test_both_hold_fields_warn(self):
        errors, warnings = jl.validate([rec(1, hold_close="a", hold_14d="b")], TODAY)
        self.assertEqual(errors, [])
        self.assertTrue(any("both 'hold_close' and deprecated 'hold_14d'" in w for w in warnings), warnings)

    def test_skipped_list(self):
        skipped = [{"position": "Acme — Engineer", "reason": "on-site only"},
                   {"position": "Globex — Analyst", "reason": "", "tracker_id": 1}]
        errors, _ = jl.validate([rec(1)], TODAY, skipped)
        self.assertTrue(any("skipped[1]: 'reason'" in e for e in errors), errors)
        self.assertTrue(any("tracker_id 1 is also an application id" in e for e in errors), errors)


class InterviewGuardTests(unittest.TestCase):
    """ecosys#142: a booked interview needs level and a prep file."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def booked(self, **extra):
        return rec(7, stage="interview", interview_on="2026-03-13", **extra)

    def test_booked_interview_without_level_or_prep_is_an_error(self):
        errors, _ = jl.validate([self.booked()], TODAY, data_dir=self.dir)
        self.assertTrue(any("interview booked for 2026-03-13 but 'level' is missing" in e for e in errors), errors)
        self.assertTrue(any("but no prep file" in e and "interview-7-<slug>.md" in e for e in errors), errors)

    def test_prep_file_found_by_id(self):
        (self.dir / "interview-7-example-co-2026-03-13.md").write_text("prep", encoding="utf-8")
        errors, warnings = jl.validate([self.booked(level="mid")], TODAY, data_dir=self.dir)
        self.assertEqual((errors, warnings), ([], []))

    def test_prep_file_of_another_id_does_not_count(self):
        (self.dir / "interview-70-acme.md").write_text("prep", encoding="utf-8")
        errors, _ = jl.validate([self.booked(level="mid")], TODAY, data_dir=self.dir)
        self.assertTrue(any("no prep file" in e for e in errors), errors)

    def test_named_prep_field(self):
        (self.dir / "notes").mkdir()
        (self.dir / "notes" / "acme-prep.md").write_text("prep", encoding="utf-8")
        errors, _ = jl.validate([self.booked(level="mid", prep="notes/acme-prep.md")], TODAY, data_dir=self.dir)
        self.assertEqual(errors, [])
        errors, _ = jl.validate([self.booked(level="mid", prep="notes/missing.md")], TODAY, data_dir=self.dir)
        self.assertTrue(any("prep file notes/missing.md does not exist" in e for e in errors), errors)

    def test_missing_prep_file_on_a_closed_record_is_ignored(self):
        rows = [rec(5, stage="rejected", closed_reason="no", prep="old-prep.md"),
                rec(6, stage="ghosted", closed_reason="no reply", prep="gone.md")]
        errors, _ = jl.validate(rows, TODAY, data_dir=self.dir)
        self.assertEqual(errors, [])
        errors, _ = jl.validate([rec(7, prep="gone.md")], TODAY, data_dir=self.dir)
        self.assertTrue(any("prep file gone.md does not exist" in e for e in errors), errors)

    def test_prep_path_must_stay_in_the_data_folder(self):
        for bad in ("../elsewhere.md", "/tmp/x.md"):
            errors, _ = jl.validate([rec(1, prep=bad)], TODAY, data_dir=self.dir)
            self.assertTrue(any("prep must be a path inside the data folder" in e for e in errors), errors)

    def test_screen_with_booked_call_counts_too(self):
        errors, _ = jl.validate([rec(8, stage="screen", interview_on="2026-03-12T15:00")], TODAY,
                                data_dir=self.dir)
        self.assertTrue(any("#8: interview booked for 2026-03-12" in e for e in errors), errors)

    def test_past_or_closed_interview_needs_no_prep(self):
        rows = [rec(1, stage="interview", interview_on="2026-03-01", level="mid"),
                rec(2, stage="rejected", interview_on="2026-03-13", closed_reason="no")]
        errors, _ = jl.validate(rows, TODAY, data_dir=self.dir)
        self.assertEqual(errors, [])

    def test_without_data_dir_only_level_is_checked(self):
        errors, _ = jl.validate([self.booked(level="mid")], TODAY)
        self.assertEqual(errors, [])

    def test_bad_level_is_an_error_and_senior_warns(self):
        errors, _ = jl.validate([rec(1, level="lead")], TODAY)
        self.assertTrue(any("level must be one of mid, senior-confirmed-mid, senior" in e for e in errors), errors)
        errors, warnings = jl.validate([rec(1, level="senior")], TODAY)
        self.assertEqual(errors, [])
        self.assertTrue(any("level senior" in w for w in warnings), warnings)

    def test_interview_stage_without_date_or_level_warns(self):
        errors, warnings = jl.validate([rec(1, stage="interview")], TODAY)
        self.assertEqual(errors, [])
        self.assertIn("#1: stage interview without interview_on and level: add them when the interview "
                      "is booked", warnings)

    def test_new_fields_are_known(self):
        _, warnings = jl.validate([rec(1, level="mid", prep="", delivery="delivered")], TODAY)
        self.assertFalse(any("unknown field" in w for w in warnings), warnings)


class DeliveryTests(unittest.TestCase):
    def mail(self, applied, **extra):
        return rec(9, applied=applied, channel="e-mail to the hiring team", **extra)

    def test_email_application_after_the_start_needs_delivery(self):
        day = jl.DELIVERY_FROM.isoformat()
        errors, _ = jl.validate([self.mail(day)], jl.DELIVERY_FROM)
        self.assertTrue(any(f"applied by e-mail on {day} but 'delivery' is missing" in e for e in errors), errors)
        errors, _ = jl.validate([self.mail(day, delivery="unconfirmed")], jl.DELIVERY_FROM)
        self.assertEqual(errors, [])

    def test_older_or_non_email_applications_are_left_alone(self):
        before = (jl.DELIVERY_FROM - dt.timedelta(days=1)).isoformat()
        day = jl.DELIVERY_FROM.isoformat()
        rows = [self.mail(before), rec(10, applied=day, channel="job board → company ATS"),
                rec(11, stage="lead", applied="", last="", channel="email")]
        errors, _ = jl.validate(rows, jl.DELIVERY_FROM)
        self.assertEqual(errors, [])

    def test_email_word_match(self):
        for channel, want in (("email", True), ("E-mail", True), ("mail to recruiter", True),
                              ("Gmail draft", False), ("mailbox form", False), ("job board", False)):
            self.assertEqual(jl.is_email({"channel": channel}), want, channel)

    def test_bad_delivery_value(self):
        errors, _ = jl.validate([rec(1, delivery="sent")], TODAY)
        self.assertTrue(any("delivery must be one of" in e for e in errors), errors)

    def test_to_confirm_lists_open_unconfirmed_and_bounced(self):
        rows = [rec(1, delivery="unconfirmed"), rec(2, delivery="bounced"), rec(3, delivery="delivered"),
                rec(4, stage="withdrawn", delivery="bounced", closed_reason="r")]
        self.assertEqual([r["id"] for r in jl.to_confirm(rows)], [2, 1])


class ReportTests(unittest.TestCase):
    def test_default_closure_is_30_days(self):
        self.assertEqual(jl.CLOSURE_DAYS, 30)

    def test_closure_boundary_29_vs_30_days(self):
        rows = [rec(1, applied="2026-02-10"), rec(2, applied="2026-02-11")]  # 30 and 29 days
        proposed, held = jl.closures(rows, TODAY)
        self.assertEqual([r["id"] for r, _, _ in proposed], [1])
        self.assertEqual(proposed[0][1], 30)
        self.assertEqual(held, [])

    def test_closure_custom_days(self):
        rows = [rec(1, applied="2026-02-26"), rec(2, applied="2026-02-27")]  # 14 and 13 days
        proposed, _ = jl.closures(rows, TODAY, 14)
        self.assertEqual([r["id"] for r, _, _ in proposed], [1])

    def test_closure_uses_latest_contact(self):
        rows = [rec(1, applied="2026-02-01", last="2026-03-01")]
        self.assertEqual(jl.closures(rows, TODAY)[0], [])

    def test_closure_only_applied_and_screen(self):
        rows = [rec(1, stage="screen", applied="2026-01-01"),
                rec(2, stage="interview", applied="2026-01-01"),
                rec(3, stage="lead", applied="", last="")]
        self.assertEqual([r["id"] for r, _, _ in jl.closures(rows, TODAY)[0]], [1])

    def test_closure_hold(self):
        rows = [rec(1, applied="2026-01-01", hold_close="exam pending on my side")]
        proposed, held = jl.closures(rows, TODAY)
        self.assertEqual(proposed, [])
        self.assertEqual([r["id"] for r in held], [1])

    def test_closure_hold_deprecated_alias(self):
        rows = [rec(1, applied="2026-01-01", hold_14d="exam pending on my side"),
                rec(2, applied="2026-01-01", hold_close="", hold_14d="ignored: hold_close wins")]
        proposed, held = jl.closures(rows, TODAY)
        self.assertEqual([r["id"] for r, _, _ in proposed], [2])
        self.assertEqual([r["id"] for r in held], [1])
        self.assertEqual(jl.hold_reason(rows[0]), "exam pending on my side")

    def test_followups_this_week_and_overdue(self):
        rows = [rec(1, follow_up_on="2026-03-15"),            # Sunday this week
                rec(2, follow_up_on="2026-03-16"),            # next Monday: out
                rec(3, follow_up_on="2026-03-02"),            # overdue
                rec(4, stage="rejected", follow_up_on="2026-03-12", closed_reason="no")]
        got = [(r["id"], overdue) for r, _, overdue in jl.followups(rows, TODAY)]
        self.assertEqual(got, [(3, True), (1, False)])

    def test_interview_prep_48h(self):
        rows = [rec(1, stage="interview", interview_on="2026-03-14T09:00+07:00"),
                rec(2, stage="interview", interview_on="2026-03-15"),
                rec(3, stage="interview", interview_on="2026-03-12")]
        self.assertEqual([r["id"] for r, _ in jl.interview_prep(rows, TODAY)], [3, 1])

    def test_next_actions_skip_wait_and_closed(self):
        rows = [rec(1, next="wait"), rec(2, next="Wait — reply expected"),
                rec(3, next="Send the take-home"), rec(4, stage="withdrawn", next="x", closed_reason="r"),
                rec(5, next=""), rec(6, stage="interview", next="Prepare system design")]
        self.assertEqual([r["id"] for r in jl.next_actions(rows)], [6, 3])

    def test_week_bounds(self):
        self.assertEqual(jl.week_bounds(TODAY), (dt.date(2026, 3, 9), dt.date(2026, 3, 15)))
        self.assertEqual(jl.week_bounds(dt.date(2026, 3, 15)), (dt.date(2026, 3, 9), dt.date(2026, 3, 15)))


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, text):
        p = self.dir / name
        p.write_text(textwrap.dedent(text), encoding="utf-8")
        return p

    def run_check(self, *args):
        return subprocess.run([sys.executable, str(CHECK), *args], capture_output=True, text=True, check=False)

    GOOD = """\
        - id: 1
          company: Example Co
          role: Data Analyst (contract)
          stage: applied
          applied_on: 2026-02-20
          last_contact_on: 2026-02-20
          channel: job board
          pay: as posted
          cv: cv-general
          next: wait
          notes: ""
        - id: 2
          company: Acme
          role: Backend Engineer
          stage: screen
          applied_on: 2026-03-02
          last_contact_on: 2026-03-05
          channel: referral
          pay: ""
          cv: cv-general
          next: Finish the take-home
          notes: ""
          follow_up_on: 2026-03-13
          history:
            - {on: 2026-03-02, stage: applied}
            - {on: 2026-03-05, stage: screen, note: recruiter call}
        """

    def test_report_and_file_untouched(self):
        data = self.write("applications.yaml", self.GOOD)
        before = hashlib.sha256(data.read_bytes()).hexdigest()
        res = self.run_check("--data", str(data), "--today", "2026-03-12")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        for section in ("VALIDATION", "30-DAY CLOSURES (proposed ghosted, Nghiep confirms)",
                        "FOLLOW-UPS DUE THIS WEEK", "INTERVIEW PREP", "NEXT ACTIONS", "STAGES"):
            self.assertIn(section, res.stdout)
        # #1 applied 2026-02-20: 20 days, under the 30-day default
        self.assertNotIn("#1 Example Co", res.stdout.split("30-DAY CLOSURES")[1].split("FOLLOW-UPS")[0])
        self.assertIn("Finish the take-home", res.stdout)
        self.assertEqual(hashlib.sha256(data.read_bytes()).hexdigest(), before)

    def test_close_after_days_flag(self):
        data = self.write("applications.yaml", self.GOOD)
        res = self.run_check("--data", str(data), "--today", "2026-03-12", "--close-after-days", "14")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertNotIn("30-DAY CLOSURES", res.stdout)
        section = res.stdout.split("14-DAY CLOSURES (proposed ghosted, Nghiep confirms)")[1].split("FOLLOW-UPS")[0]
        self.assertIn("#1 Example Co", section)
        self.assertIn("20 days", section)

    def test_close_after_days_must_be_positive(self):
        data = self.write("applications.yaml", self.GOOD)
        for bad in ("0", "-3", "x"):
            res = self.run_check("--data", str(data), "--close-after-days", bad)
            self.assertEqual(res.returncode, 2, bad)

    def test_held_row_shows_hold_close(self):
        data = self.write("applications.yaml", self.GOOD.replace(
            '          notes: ""\n        - id: 2', '          notes: ""\n          hold_14d: waiting for my exam\n        - id: 2'))
        res = self.run_check("--data", str(data), "--today", "2026-04-30")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("field 'hold_14d' is deprecated", res.stdout)
        self.assertIn("held  #1 Example Co", res.stdout)
        self.assertIn("hold_close: waiting for my exam", res.stdout)

    def test_validate_only(self):
        data = self.write("applications.yaml", self.GOOD)
        res = self.run_check("--data", str(data), "--today", "2026-03-12", "--validate-only")
        self.assertEqual(res.returncode, 0)
        self.assertIn("VALIDATION", res.stdout)
        self.assertNotIn("NEXT ACTIONS", res.stdout)

    def test_errors_exit_1(self):
        data = self.write("applications.yaml", self.GOOD.replace("stage: screen", "stage: hired"))
        res = self.run_check("--data", str(data), "--today", "2026-03-12")
        self.assertEqual(res.returncode, 1)
        self.assertIn("ERROR", res.stdout)
        self.assertNotIn("NEXT ACTIONS", res.stdout)

    def test_skipped_file(self):
        data = self.write("applications.yaml", self.GOOD)
        skipped = self.write("skipped.yaml", '- {position: "Globex — Analyst", reason: "US only"}\n')
        res = self.run_check("--data", str(data), "--skipped", str(skipped), "--today", "2026-03-12")
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertIn("skipped list 1", res.stdout)

    def test_missing_file_exit_2(self):
        res = self.run_check("--data", str(self.dir / "nope.yaml"))
        self.assertEqual(res.returncode, 2)

    def test_top_level_must_be_list(self):
        data = self.write("applications.yaml", "applications: []\n")
        self.assertEqual(self.run_check("--data", str(data)).returncode, 2)

    def test_headers_carry_counts_and_report_ends_with_end_line(self):
        data = self.write("applications.yaml", self.GOOD)
        res = self.run_check("--data", str(data), "--today", "2026-03-12")
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertIn("30-DAY CLOSURES (proposed ghosted, Nghiep confirms) · 0 proposed, 0 held", res.stdout)
        self.assertIn("FOLLOW-UPS DUE THIS WEEK (2026-03-09 to 2026-03-15, plus overdue) · 1 row", res.stdout)
        self.assertIn("NEXT ACTIONS · 1 row", res.stdout)
        self.assertIn("DELIVERY TO CONFIRM", res.stdout)
        last = res.stdout.rstrip("\n").splitlines()[-1]
        self.assertEqual(last, "END jobs check · closures 0 · followups 1 · prep 0 · delivery 0 · next 1 · stages 2")

    def test_cut_output_has_no_end_line(self):
        data = self.write("applications.yaml", self.GOOD)
        res = self.run_check("--data", str(data), "--today", "2026-03-12")
        head = "\n".join(res.stdout.splitlines()[:15])
        self.assertNotIn("END jobs check", head)

    def test_section_prints_one_whole_section(self):
        data = self.write("applications.yaml", self.GOOD)
        res = self.run_check("--data", str(data), "--today", "2026-04-30", "--section", "closures")
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertIn("VALIDATION", res.stdout)
        self.assertIn("30-DAY CLOSURES (proposed ghosted, Nghiep confirms) · 2 proposed, 0 held", res.stdout)
        self.assertIn("#1 Example Co", res.stdout)
        self.assertIn("#2 Acme", res.stdout)
        self.assertNotIn("NEXT ACTIONS", res.stdout)
        self.assertTrue(res.stdout.rstrip().endswith("END jobs check · closures 2"), res.stdout)

    def test_section_choices_and_exclusive_modes(self):
        data = self.write("applications.yaml", self.GOOD)
        self.assertEqual(self.run_check("--data", str(data), "--section", "salaries").returncode, 2)
        self.assertEqual(self.run_check("--data", str(data), "--section", "next", "--dropped").returncode, 2)
        self.assertEqual(self.run_check("--data", str(data), "--lookup", "x").returncode, 2)

    def test_validation_error_report_ends_with_end_line(self):
        data = self.write("applications.yaml", self.GOOD.replace("stage: screen", "stage: hired"))
        res = self.run_check("--data", str(data), "--today", "2026-03-12")
        self.assertIn("END jobs check · stopped at 2 validation errors", res.stdout)

    def test_booked_interview_without_prep_fails_the_cli(self):
        text = self.GOOD.replace("          follow_up_on: 2026-03-13\n",
                                 "          follow_up_on: 2026-03-13\n          interview_on: 2026-03-13\n")
        data = self.write("applications.yaml", text)
        res = self.run_check("--data", str(data), "--today", "2026-03-12")
        self.assertEqual(res.returncode, 1, res.stdout)
        self.assertIn("#2: interview booked for 2026-03-13 but 'level' is missing", res.stdout)
        self.assertIn("#2: interview booked for 2026-03-13 but no prep file", res.stdout)
        data = self.write("applications.yaml", text.replace("          interview_on:", "          level: mid\n          interview_on:"))
        (self.dir / "interview-2-acme.md").write_text("prep", encoding="utf-8")
        res = self.run_check("--data", str(data), "--today", "2026-03-12")
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertIn("2026-03-13 #2 Acme — Backend Engineer · screen · level mid · prep interview-2-acme.md",
                      res.stdout)

    DROPPED = """\
        - id: 3
          company: Globex
          role: ML Engineer
          stage: withdrawn
          applied_on: 2026-02-01
          last_contact_on: 2026-02-05
          channel: job board
          pay: ""
          cv: cv-general
          next: ""
          notes: ""
          closed_reason: platform uses AI interviews
        - id: 4
          company: Initech
          role: Data Engineer
          stage: skipped
          applied_on: ""
          last_contact_on: ""
          channel: job board
          pay: ""
          cv: cv-general
          next: ""
          notes: on-site five days
        """

    def test_dropped_lists_withdrawn_skipped_and_skipped_yaml(self):
        data = self.write("applications.yaml", self.GOOD.rstrip(" ") + self.DROPPED)
        self.write("skipped.yaml", '- {position: "Umbrella — Analyst", reason: "US only"}\n')
        res = self.run_check("--data", str(data), "--dropped")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("#3 Globex — ML Engineer · withdrawn · platform uses AI interviews", res.stdout)
        self.assertIn("#4 Initech — Data Engineer · skipped · on-site five days", res.stdout)
        self.assertIn("Umbrella — Analyst · US only", res.stdout)
        self.assertNotIn("#1 Example Co", res.stdout)
        self.assertTrue(res.stdout.rstrip().endswith("END jobs check · dropped 2 · skipped 1"), res.stdout)

    def test_lookup_searches_applications_skipped_and_rules(self):
        data = self.write("applications.yaml", self.GOOD.rstrip(" ") + self.DROPPED)
        self.write("skipped.yaml", '- {position: "Globex — Analyst", reason: "US only"}\n')
        self.write("rules.md", "# Rules\n\n- Skip globex job posts that need relocation.\n")
        res = self.run_check("--data", str(data), "--lookup", "GLOBEX")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("LOOKUP 'GLOBEX' · 3 matches", res.stdout)
        self.assertIn("#3 Globex — ML Engineer · withdrawn · matched company", res.stdout)
        self.assertIn("skipped[0] Globex — Analyst · US only", res.stdout)
        self.assertIn("rules.md:3 - Skip globex job posts that need relocation.", res.stdout)
        self.assertTrue(res.stdout.rstrip().endswith("END jobs check · applications 1 · skipped 1 · rules 1"))

    def test_lookup_without_side_files_and_no_match(self):
        data = self.write("applications.yaml", self.GOOD)
        res = self.run_check("--data", str(data), "--lookup", "Hooli")
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertIn("LOOKUP 'Hooli' · 0 matches", res.stdout)
        self.assertIn("skipped.yaml · not searched (file not found)", res.stdout)
        self.assertIn("END jobs check · applications 0 · skipped n/a · rules n/a", res.stdout)

    def test_lookup_ignores_validation_errors(self):
        data = self.write("applications.yaml", self.GOOD.replace("stage: screen", "stage: hired"))
        res = self.run_check("--data", str(data), "--lookup", "acme")
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertIn("#2 Acme", res.stdout)

    def test_bad_today_arg(self):
        data = self.write("applications.yaml", self.GOOD)
        self.assertEqual(self.run_check("--data", str(data), "--today", "12/03/2026").returncode, 2)


if __name__ == "__main__":
    unittest.main()
