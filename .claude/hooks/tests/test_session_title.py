"""session-title (ecosys#208, ecosys#235): names the session from the header of the day's list and warns at the day-start
prompt when that list is old. Synthetic lists."""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unicodedata
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _harness import HOOKS_DIR  # noqa: E402

HOOK = os.path.join(HOOKS_DIR, "session-title.py")

_spec = importlib.util.spec_from_file_location("session_title", HOOK)
hook = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hook)


def day(offset: int = 0) -> str:
    vn_now = dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=7)  # not hook.VN_TZ: that is under test
    return (vn_now.date() + dt.timedelta(days=offset)).strftime("%d/%m/%Y")


class TitleFromTest(unittest.TestCase):
    TODAY = dt.date(2026, 3, 2)

    def title(self, header, desktop=False):
        return hook.title_from(header, self.TODAY, desktop)

    def test_header_of_today(self):
        self.assertEqual(self.title("# Việc hôm nay · T2 02/03/2026 · S9\n"), "02/03/2026_S9")
        self.assertEqual(self.title("# Việc hôm nay · T2 02/03/2026 · S9\n", desktop=True), "02/03/2026_S9_pro")

    def test_other_day_or_malformed(self):
        for header in ("", "\n", "# Việc hôm nay · CN 01/03/2026 · S8", "# Việc hôm nay · T3 03/03/2026 · S10",
                       "# Việc hôm nay · T2 02/03/2026", "# Việc hôm nay · T2 02/03/2026 · S",
                       "# Việc hôm nay · T2 02/03/2026 · S<n>", "# Việc hôm nay · T2 2/3/2026 · S9",
                       "# Việc hôm nay · S9", "Việc hôm nay · T2 02/03/2026 · S9", "## Việc · 02/03/2026 · S9"):
            self.assertIsNone(self.title(header), header)


class TodayTest(unittest.TestCase):
    def test_the_day_changes_at_midnight_in_vietnam(self):
        def at(hour, minute):
            return hook.today_vn(dt.datetime(2026, 3, 2, hour, minute, tzinfo=dt.timezone.utc))
        self.assertEqual(at(16, 59), dt.date(2026, 3, 2))
        self.assertEqual(at(17, 0), dt.date(2026, 3, 3))


class HookCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.join(tmp.name, "ws")
        os.makedirs(os.path.join(self.root, ".tmp-session"))
        self.list = os.path.join(self.root, ".tmp-session", "VIEC-HOM-NAY.md")

    def write(self, date, number="S9"):
        with open(self.list, "w", encoding="utf-8") as fh:
            fh.write(f"# Việc hôm nay · T2 {date} · {number}\nAgent: Example · Started 06:00\n")

    def run_hook(self, payload=None, project=None, entrypoint="cli", raw=None):
        env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_PROJECT_DIR", "CLAUDE_CODE_ENTRYPOINT")}
        if project != "":
            env["CLAUDE_PROJECT_DIR"] = project or self.root
        if entrypoint:
            env["CLAUDE_CODE_ENTRYPOINT"] = entrypoint
        if raw is None:
            raw = json.dumps({"session_id": "example-session", "cwd": self.root,
                              "hook_event_name": "UserPromptSubmit", "prompt": "next", **(payload or {})})
        proc = subprocess.run([sys.executable, HOOK], input=raw.encode() if isinstance(raw, str) else raw,
                              capture_output=True, env=env, timeout=20)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, b"")
        return proc.stdout.decode().strip()


class SessionTitleTest(HookCase):
    def assertTitle(self, title, **kw):
        self.assertEqual(json.loads(self.run_hook(**kw)), {"hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit", "sessionTitle": title}})

    def test_sets_the_title(self):
        self.write(day())
        self.assertTitle(f"{day()}_S9")
        self.assertTitle(f"{day()}_S9", entrypoint=None)
        self.assertTitle(f"{day()}_S9", payload={"session_title": ""})

    def test_a_bad_byte_after_the_header_does_not_matter(self):
        self.write(day())
        with open(self.list, "ab") as fh:
            fh.write(b"- \xff\xfe broken\n")
        self.assertTitle(f"{day()}_S9")

    def test_desktop_suffix(self):
        self.write(day())
        self.assertTitle(f"{day()}_S9_pro", entrypoint="claude-desktop")

    def test_never_replaces_a_title(self):
        self.write(day())
        for title in ("my own name", f"{day(-1)}_S8", f"{day()}_S9"):
            self.assertEqual(self.run_hook(payload={"session_title": title}), "", title)

    def test_worktrees_use_the_list_of_the_root(self):
        self.write(day())
        for tail in (".tmp-session/wt/S9-lane", ".claude/worktrees/example", ".claude/worktrees/example/tools"):
            folder = os.path.join(self.root, tail)
            self.assertTitle(f"{day()}_S9", project=folder)
            self.assertTitle(f"{day()}_S9", project="", payload={"cwd": folder})

    def test_old_or_malformed_list_is_silent(self):
        self.write(day(-1))
        self.assertEqual(self.run_hook(), "")
        self.write(day(), number="S<n>")
        self.assertEqual(self.run_hook(), "")
        for data in (b"", b"\xff\xfe\x00 not utf-8\n"):
            with open(self.list, "wb") as fh:
                fh.write(data)
            self.assertEqual(self.run_hook(), "", data)

    def test_missing_or_unreadable_list_is_silent(self):
        self.assertEqual(self.run_hook(), "")
        os.mkdir(self.list)
        self.assertEqual(self.run_hook(), "")

    def test_bad_input_is_silent(self):
        self.write(day())
        for raw in ("", "not json", "[]", b"\xff", '{"cwd": 5}', "{}"):
            self.assertEqual(self.run_hook(raw=raw, project=""), "", raw)


class DayStartWarningTest(HookCase):
    PROMPT = "Bắt đầu ngày làm việc"

    def write_index(self, *numbers, today_row=None):
        folder = os.path.join(self.root, "private", "ops", "sessions")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "README.md"), "w", encoding="utf-8") as fh:
            fh.write("S98 in the text is no row.\n\n| # | Date | Title |\n|---|---|---|\n")
            fh.writelines(f"| S{n} | 2026-03-01 | Example, after S99 |\n" for n in numbers)
            if today_row:
                date = dt.datetime.strptime(day(), "%d/%m/%Y").date().isoformat()
                fh.write(f"| S{today_row} | {date} | Example |\n")

    def warning(self, prompt=PROMPT, title=None, **kw):
        """The additionalContext of the output, which must hold nothing else; None when the hook is silent."""
        payload = {"prompt": prompt, **({"session_title": title} if title else {})}
        out = self.run_hook(payload=payload, **kw)
        if not out:
            return None
        specific = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(set(specific), {"hookEventName", "additionalContext"})
        self.assertEqual(specific["hookEventName"], "UserPromptSubmit")
        return specific["additionalContext"]

    def test_old_list_on_the_team_seat(self):
        self.write_index(8, 9)
        self.write(day(-1))
        text = self.warning()
        self.assertIn(f"still belongs to S9, {day(-1)}; today is {day()}. Today's session number is S10.", text)
        self.assertIn("This is the CC Team session: open the new day's list", text)
        self.assertNotIn("Pro session", text)

    def test_old_list_on_the_pro_seat(self):
        self.write_index(8)  # S9 was never closed: no index row
        self.write(day(-1))
        text = self.warning(entrypoint="claude-desktop")
        self.assertIn("Today's session number is S10.", text)
        self.assertIn("First message the CC Team session to open the day", text)
        self.assertNotIn("This is the CC Team session", text)

    def test_a_day_that_has_a_number_keeps_it(self):
        self.write_index(8, 9, today_row=10)
        self.assertIn("Today's session number is S10.", self.warning())
        self.write(day(-1))
        self.assertIn("Today's session number is S10.", self.warning())

    def test_header_with_two_dates_follows_the_title(self):
        def header(first, second):
            with open(self.list, "w", encoding="utf-8") as fh:
                fh.write(f"# Việc hôm nay · sau {first} · T2 {second} · S9\n")
        header(day(-1), day())
        self.assertIn("sessionTitle", self.run_hook(payload={"prompt": self.PROMPT}))
        self.assertIsNone(self.warning(title="my own name"))
        header(day(), day(-1))
        self.assertIn(f"still belongs to S9, {day(-1)};", self.warning())

    def test_impossible_date_is_unreadable(self):
        for date in ("99/99/2026", "30/02/2026", "01/01/0000"):
            self.write(date)
            self.assertIn("has no readable date in its header", self.warning(), date)

    def test_a_titled_session_still_gets_the_warning(self):
        self.write(day(-1))
        for entrypoint in ("cli", "claude-desktop"):
            self.assertIn("still belongs to S9", self.warning(title="my own name", entrypoint=entrypoint))

    def test_spellings_of_the_phrase(self):
        self.write(day(-1))
        for prompt in (self.PROMPT.upper(), "bat dau ngay lam viec", "Bat Dau Ngay Lam Viec nhé",
                       unicodedata.normalize("NFD", self.PROMPT), unicodedata.normalize("NFC", self.PROMPT),
                       "chào em,\nbắt  đầu ngày\nlàm việc."):
            self.assertIsNotNone(self.warning(prompt), prompt)

    def test_other_prompts_are_silent(self):
        self.write(day(-1))
        for prompt in ("next", "", "bắt đầu session mới", "ngày làm việc bắt đầu", None, 5, ["bắt đầu ngày làm việc"]):
            self.assertIsNone(self.warning(prompt), prompt)
            self.assertIsNone(self.warning(prompt, title="my own name"), prompt)

    def test_todays_list_gives_the_title_only(self):
        self.write(day())
        self.assertEqual(json.loads(self.run_hook(payload={"prompt": self.PROMPT})), {"hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit", "sessionTitle": f"{day()}_S9"}})
        self.assertIsNone(self.warning(title="my own name"))
        self.write(day(), number="S<n>")
        self.assertIsNone(self.warning())

    def test_missing_list(self):
        self.write_index(9)
        text = self.warning()
        self.assertIn("is missing; today is", text)
        self.assertIn("Today's session number is S10.", text)

    def test_malformed_header(self):
        for data in (b"", b"\xff\xfe\x00 not utf-8\n", "# Việc hôm nay\n".encode()):
            with open(self.list, "wb") as fh:
                fh.write(data)
            self.assertIn("has no readable date in its header", self.warning(), data)

    def test_no_index_gives_no_number(self):
        self.write(day(-1))
        self.assertNotIn("session number is", self.warning())
        self.write_index()
        self.assertNotIn("session number is", self.warning())

    def test_a_worktree_uses_the_list_and_index_of_the_root(self):
        self.write_index(9)
        self.write(day(-1))
        text = self.warning(project=os.path.join(self.root, ".tmp-session/wt/S9-lane"))
        self.assertIn("Today's session number is S10.", text)


if __name__ == "__main__":
    unittest.main()
