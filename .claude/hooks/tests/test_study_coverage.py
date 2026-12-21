"""session-start-check: study coverage (ecosys#167).

The hook runs `check_sohoc.py --days 2` and `check_listening.py --through <tomorrow>` from the workspace's
`private/ops/learn` folder. These tests use stub scripts in synthetic temp folders; the real scripts live in a
private repo.
"""

import datetime as dt
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _harness import HOOKS_DIR, run_clean  # noqa: E402

START = {"session_id": "t", "hook_event_name": "SessionStart", "source": "startup"}
LESSON = "Write the next week's study material at the Sunday review"

PASS = "import sys\nsys.exit(0)\n"
ARGS_LOG = "import sys\nopen(sys.argv[0] + '.args', 'w').write(' '.join(sys.argv[1:]))\nsys.exit(0)\n"
MISSING = ("import sys\n"
           "for i in range(7):\n"
           "    print(f'MISSING 2030-01-0{i + 1} 20:00 Acme block {i + 1}')\n"
           "sys.exit(1)\n")
SLEEP = "import time\ntime.sleep(10)\n"


def load_hook():
    spec = importlib.util.spec_from_file_location("session_start_check",
                                                  os.path.join(HOOKS_DIR, "session-start-check.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class StudyCoverageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = os.path.join(self.tmp.name, "example-ws")
        self.learn = os.path.join(self.ws, "private", "ops", "learn")
        os.makedirs(self.learn)

    def tearDown(self):
        self.tmp.cleanup()

    def stub(self, name, body):
        with open(os.path.join(self.learn, name), "w", encoding="utf-8") as fh:
            fh.write(body)

    def start(self, project=None):
        project = project or self.ws
        return run_clean("session-start-check.py", {**START, "cwd": project},
                         env_extra={"CLAUDE_PROJECT_DIR": project})

    def assertQuiet(self, result):
        code, err, out = result
        self.assertEqual((code, out.strip(), err.strip()), (0, "", ""))

    def test_no_ops_scripts_no_note(self):
        self.assertQuiet(self.start())

    def test_passing_scripts_no_note(self):
        self.stub("check_sohoc.py", PASS)
        self.stub("check_listening.py", PASS)
        self.assertQuiet(self.start())

    def test_arguments_and_folder(self):
        self.stub("check_sohoc.py", ARGS_LOG)
        self.stub("check_listening.py", ARGS_LOG)
        self.assertQuiet(self.start())
        with open(os.path.join(self.learn, "check_sohoc.py.args"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "--days 2")
        with open(os.path.join(self.learn, "check_listening.py.args"), encoding="utf-8") as fh:
            args = fh.read().split()
        self.assertEqual(args[0], "--through")
        dt.date.fromisoformat(args[1])  # a YYYY-MM-DD date

    def test_through_is_tomorrow(self):
        hook = load_hook()
        for name in ("check_sohoc.py", "check_listening.py"):
            self.stub(name, PASS)
        commands = hook.study_commands(self.learn, dt.date(2030, 12, 31))
        self.assertEqual(commands, [["check_sohoc.py", "--days", "2"],
                                    ["check_listening.py", "--through", "2031-01-01"]])

    def test_failing_script_one_note_with_first_lines(self):
        self.stub("check_sohoc.py", MISSING)
        self.stub("check_listening.py", PASS)
        code, err, out = self.start()
        self.assertEqual(code, 0, err)
        data = json.loads(out)
        lines = data["systemMessage"].splitlines()
        self.assertEqual(len(lines), 1, lines)
        line = lines[0]
        self.assertTrue(line.startswith("session-start-check: check_sohoc.py --days 2 failed: "), line)
        for i in range(1, 6):
            self.assertIn(f"MISSING 2030-01-0{i} 20:00 Acme block {i}", line)
        self.assertNotIn("block 6", line)
        self.assertIn("Write the missing lessons or listening rows before the block starts", line)
        self.assertIn(f"(lesson: {LESSON})", line)
        self.assertEqual(data["hookSpecificOutput"]["additionalContext"], data["systemMessage"])
        self.assertEqual(data["hookSpecificOutput"]["hookEventName"], "SessionStart")

    def test_both_failing_two_notes(self):
        self.stub("check_sohoc.py", MISSING)
        self.stub("check_listening.py", "import sys\nprint('Acme list ends 2030-01-01')\nsys.exit(1)\n")
        code, err, out = self.start()
        self.assertEqual(code, 0, err)
        lines = json.loads(out)["systemMessage"].splitlines()
        self.assertEqual(len(lines), 2, lines)
        self.assertIn("check_sohoc.py --days 2 failed", lines[0])
        self.assertIn("check_listening.py --through ", lines[1])
        self.assertIn("Acme list ends 2030-01-01", lines[1])

    def test_one_missing_script_runs_the_other(self):
        self.stub("check_listening.py", "import sys\nprint('Acme gap')\nsys.exit(1)\n")
        code, err, out = self.start()
        self.assertEqual(code, 0, err)
        lines = json.loads(out)["systemMessage"].splitlines()
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("check_listening.py", lines[0])
        self.assertNotIn("check_sohoc.py", lines[0])

    def test_failing_script_without_output(self):
        self.stub("check_sohoc.py", "import sys\nsys.exit(3)\n")
        code, err, out = self.start()
        self.assertEqual(code, 0, err)
        message = json.loads(out)["systemMessage"]
        self.assertIn("failed: exit 3, no output.", message)
        self.assertIn("fix its input and run it by hand", message)
        self.assertNotIn("Write the missing lessons", message)

    def test_worktree_session_uses_the_workspace_scripts(self):
        self.stub("check_sohoc.py", MISSING)
        lane = os.path.join(self.ws, ".tmp-session", "wt", "s1-lane-a")
        os.makedirs(lane)
        code, err, out = self.start(project=lane)
        self.assertEqual(code, 0, err)
        message = json.loads(out)["systemMessage"]
        self.assertIn("inside a worktree", message)
        self.assertIn("check_sohoc.py --days 2 failed", message)

    def test_timeout_one_short_note(self):
        self.stub("check_sohoc.py", SLEEP)
        self.stub("check_listening.py", PASS)
        hook = load_hook()
        hook.STUDY_TIMEOUT = 0.5
        stdin = io.StringIO(json.dumps({**START, "cwd": self.ws}))
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"CLAUDE_PROJECT_DIR": self.ws}), \
                mock.patch.object(sys, "stdin", stdin), mock.patch.object(sys, "stdout", out), \
                mock.patch.object(sys, "stderr", err):
            hook.main()  # returns normally: the script wrapper then exits 0
        data = json.loads(out.getvalue())
        self.assertEqual(data["systemMessage"],
                         "session-start-check: check_sohoc.py --days 2 timed out after 0.5 s; run it by hand.")
        self.assertEqual(data["hookSpecificOutput"]["additionalContext"], data["systemMessage"])

    def test_run_error_one_short_note(self):
        self.stub("check_sohoc.py", PASS)
        hook = load_hook()
        hook.sys = type("FakeSys", (), {"executable": os.path.join(self.tmp.name, "no-such-python")})
        notes = hook.study_notes(self.ws, dt.date(2030, 1, 1))
        self.assertEqual(notes, ["session-start-check: check_sohoc.py --days 2 could not run "
                                 "(FileNotFoundError); run it by hand."])


if __name__ == "__main__":
    unittest.main()
