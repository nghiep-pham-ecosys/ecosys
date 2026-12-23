"""session-title (ecosys#208): names the session from the header of the day's list. Synthetic lists."""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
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


class SessionTitleTest(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
