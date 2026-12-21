"""session-start-check: scheduled workflows without an automations row, and the auto-memory index size (ecosys#180).

Synthetic temp folders only (example-ws, acme-site). The memory index is a temp file named by
SESSION_START_MEMORY_INDEX; the real index is never read. Stub scripts stand in for automations-check; one test
runs the real tool on a synthetic workspace when PyYAML is installed (the hook-tests CI job has none).
"""

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _harness import HOOKS_DIR, run_clean  # noqa: E402

START = {"session_id": "t", "hook_event_name": "SessionStart", "source": "startup"}
REAL_TOOL = os.path.join(HOOKS_DIR, "..", "..", "tools", "ws", "automations-check")

try:
    import yaml  # noqa: F401
    HAVE_YAML = True
except ImportError:
    HAVE_YAML = False


def load_hook():
    spec = importlib.util.spec_from_file_location("session_start_check_g6",
                                                  os.path.join(HOOKS_DIR, "session-start-check.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class MemoryIndexTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = os.path.join(self.tmp.name, "example-ws")
        os.makedirs(self.ws)
        self.index = os.path.join(self.tmp.name, "MEMORY.md")

    def tearDown(self):
        self.tmp.cleanup()

    def start(self):
        return run_clean("session-start-check.py", {**START, "cwd": self.ws},
                         env_extra={"CLAUDE_PROJECT_DIR": self.ws, "SESSION_START_MEMORY_INDEX": self.index})

    def write_index(self, size):
        with open(self.index, "w", encoding="utf-8") as fh:
            fh.write("x" * size)

    def test_over_6_kb_warns_with_size(self):
        self.write_index(6145)
        code, _err, out = self.start()
        self.assertEqual(code, 0)
        msg = json.loads(out)["systemMessage"]
        self.assertIn("auto-memory index", msg)
        self.assertIn("6,145 bytes", msg)
        self.assertIn(self.index, msg)

    def test_at_or_under_6_kb_is_silent(self):
        for size in (6144, 100):
            with self.subTest(size=size):
                self.write_index(size)
                code, err, out = self.start()
                self.assertEqual((code, out.strip()), (0, ""), err)

    def test_missing_index_is_silent(self):
        code, err, out = self.start()
        self.assertEqual((code, out.strip()), (0, ""), err)

    def test_default_path_uses_the_workspace_slug(self):
        hook = load_hook()
        env = {"HOME": "/home/example"}
        with mock.patch.dict(os.environ, env):
            os.environ.pop("SESSION_START_MEMORY_INDEX", None)
            for project in ("/srv/example-ws", "/srv/example-ws/.tmp-session/wt/s1-lane",
                            "/srv/example-ws/.claude/worktrees/brave-otter"):
                with self.subTest(project=project):
                    self.assertEqual(hook.memory_index_path(project),
                                     "/home/example/.claude/projects/-srv-example-ws/memory/MEMORY.md")
            self.assertEqual(hook.memory_index_path("/srv/my_ws.v2"),
                             "/home/example/.claude/projects/-srv-my-ws-v2/memory/MEMORY.md")


class AutomationsNotesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = os.path.join(self.tmp.name, "example-ws")
        os.makedirs(self.ws)
        self.tool = os.path.join(self.tmp.name, "fake-check")
        self.hook = load_hook()

    def tearDown(self):
        self.tmp.cleanup()

    def stub(self, body):
        with open(self.tool, "w", encoding="utf-8") as fh:
            fh.write(body)

    def test_missing_rows_give_one_line_each(self):
        self.stub("import sys\nprint('automations-check: acme-site/.github/workflows/a.yml runs on a schedule')\n"
                  "print('automations-check: acme-site/.github/workflows/b.yml runs on a schedule')\nsys.exit(1)\n")
        notes = self.hook.automations_notes(self.ws, tool=self.tool)
        self.assertEqual(len(notes), 2, notes)
        self.assertTrue(all(n.startswith("session-start-check: automations-check: acme-site/") for n in notes))

    def test_ok_is_silent(self):
        self.stub("import sys\nprint('automations-check: OK')\nsys.exit(0)\n")
        self.assertEqual(self.hook.automations_notes(self.ws, tool=self.tool), [])

    def test_exit_2_gives_one_line(self):
        self.stub("import sys\nprint('automations-check: x.md not found', file=sys.stderr)\nsys.exit(2)\n")
        notes = self.hook.automations_notes(self.ws, tool=self.tool)
        self.assertEqual(len(notes), 1, notes)
        self.assertIn("could not finish", notes[0])
        self.assertIn("not found", notes[0])

    def test_missing_tool_is_silent(self):
        self.assertEqual(self.hook.automations_notes(self.ws), [])

    def test_tool_gets_the_workspace_root(self):
        self.stub("import sys\nopen(sys.argv[0] + '.args', 'w').write(' '.join(sys.argv[1:]))\n")
        lane = os.path.join(self.ws, ".tmp-session", "wt", "s1-lane")
        os.makedirs(lane)
        self.hook.automations_notes(lane, tool=self.tool)
        with open(self.tool + ".args", encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "--root " + self.ws)

    @unittest.skipUnless(HAVE_YAML, "automations-check needs PyYAML")
    def test_real_tool_on_a_synthetic_workspace(self):
        root = Path(self.ws)
        (root / "repos.yaml").write_text(
            "org: example-org\nrepos:\n"
            "  - { name: acme-site, path: projects/acme-site, visibility: public, area: lab, default_branch: main }\n",
            encoding="utf-8")
        wf = root / "projects" / "acme-site" / ".github" / "workflows"
        wf.mkdir(parents=True)
        (wf / "nightly.yml").write_text("on:\n  schedule:\n    - cron: '0 1 * * *'\njobs: {}\n", encoding="utf-8")
        ops = root / "private" / "ops"
        ops.mkdir(parents=True)
        (ops / "automations.md").write_text("| # | name |\n|---|---|\n| 1 | acme-site other |\n", encoding="utf-8")
        notes = self.hook.automations_notes(self.ws, tool=REAL_TOOL)
        self.assertEqual(len(notes), 1, notes)
        self.assertIn("acme-site/.github/workflows/nightly.yml", notes[0])
        (ops / "automations.md").write_text("| # | name |\n|---|---|\n| 1 | acme-site `nightly.yml` |\n",
                                            encoding="utf-8")
        self.assertEqual(self.hook.automations_notes(self.ws, tool=REAL_TOOL), [])


if __name__ == "__main__":
    unittest.main()
