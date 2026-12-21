"""Tests for tools/ws/automations-check and _automations.py (ecosys#180).

Each test builds a synthetic workspace in a temp dir: repos.yaml, a repo folder with workflow files and a
private/ops/automations.md. No git, no network. Synthetic names only (example-org, acme-site).
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

WS_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WS_DIR))

import _automations as am  # noqa: E402

TOOL = WS_DIR / "automations-check"

MANIFEST = """\
org: example-org
repos:
  - { name: ecosys, path: ., visibility: public, area: ecosys, default_branch: main }
  - { name: acme-site, path: projects/acme-site, visibility: public, area: lab, default_branch: main }
  - { name: acme-missing, path: projects/acme-missing, visibility: public, area: lab, default_branch: main }
"""

NIGHTLY = """\
name: nightly-build
on:
  schedule:
    - cron: "0 1 * * *"
  workflow_dispatch:
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: echo ok
"""

CI_ONLY = """\
name: ci
on: [push, pull_request]
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - run: echo ok
"""

HEADER = """\
# Automations

## GitHub Actions

| # | name | runner | schedule |
|---|---|---|---|
"""


class AutomationsCheckTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="automations-")
        self.root = Path(self.tmp.name)
        (self.root / "repos.yaml").write_text(MANIFEST, encoding="utf-8")
        wf = self.root / "projects" / "acme-site" / ".github" / "workflows"
        wf.mkdir(parents=True)
        (wf / "nightly.yml").write_text(NIGHTLY, encoding="utf-8")
        (wf / "ci.yml").write_text(CI_ONLY, encoding="utf-8")
        (self.root / "private" / "ops").mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def write_automations(self, rows: str):
        (self.root / "private" / "ops" / "automations.md").write_text(HEADER + rows, encoding="utf-8")

    def run_tool(self, *extra):
        proc = subprocess.run([sys.executable, str(TOOL), "--root", str(self.root), *extra],
                              capture_output=True, text=True, timeout=60)
        return proc.returncode, proc.stdout, proc.stderr

    def test_scheduled_workflow_without_row_fails(self):
        self.write_automations("| 1 | acme-site deploy | GitHub Actions `deploy.yml` | daily |\n")
        code, out, err = self.run_tool()
        self.assertEqual(code, 1, err)
        lines = out.strip().splitlines()
        self.assertEqual(len(lines), 1, out)
        self.assertIn("acme-site/.github/workflows/nightly.yml", lines[0])
        self.assertNotIn("ci.yml", out, "a push-only workflow needs no row")
        self.assertIn("acme-missing is not cloned", err)

    def test_row_with_file_name_passes(self):
        self.write_automations("| 1 | acme-site nightly | GitHub Actions `nightly.yml` | daily 08:00 |\n")
        code, out, err = self.run_tool()
        self.assertEqual(code, 0, out + err)
        self.assertIn("OK, 1 scheduled workflow", out)

    def test_row_with_workflow_name_passes(self):
        self.write_automations("| 1 | acme-site nightly-build | GitHub Actions | daily 08:00 |\n")
        code, out, _ = self.run_tool()
        self.assertEqual(code, 0, out)

    def test_row_of_another_repo_does_not_cover(self):
        self.write_automations("| 1 | ecosys nightly | GitHub Actions `nightly.yml` | daily |\n")
        code, out, _ = self.run_tool()
        self.assertEqual(code, 1, out)

    def test_retired_row_does_not_cover(self):
        self.write_automations("| 1 | other | x | y |\n\n## Retired\n\n| name | was |\n|---|---|\n"
                               "| acme-site `nightly.yml` | daily |\n")
        code, out, _ = self.run_tool()
        self.assertEqual(code, 1, out)

    def test_missing_automations_file_exits_2(self):
        code, out, err = self.run_tool()
        self.assertEqual(code, 2, out + err)
        self.assertIn("not found", err)

    def test_explicit_automations_path(self):
        other = self.root / "elsewhere.md"
        other.write_text(HEADER + "| 1 | acme-site | `nightly.yml` | daily |\n", encoding="utf-8")
        code, out, _ = self.run_tool("--automations", str(other))
        self.assertEqual(code, 0, out)


class AutomationsLibTest(unittest.TestCase):
    def test_has_schedule_shapes(self):
        self.assertTrue(am.has_schedule({True: {"schedule": [{"cron": "0 1 * * *"}]}}))
        self.assertTrue(am.has_schedule({"on": "schedule"}))
        self.assertTrue(am.has_schedule({"on": ["push", "schedule"]}))
        self.assertFalse(am.has_schedule({True: ["push"]}))
        self.assertFalse(am.has_schedule({"on": {"push": None}}))
        self.assertFalse(am.has_schedule("not a mapping"))

    def test_invalid_yaml_with_schedule_line_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "broken.yml"
            path.write_text("on:\n  schedule:\n    - cron: '0 1 * * *'\n  bad: [unclosed\n", encoding="utf-8")
            scheduled, name = am.read_workflow(path)
            self.assertTrue(scheduled)
            self.assertIsNone(name)

    def test_tokens_are_whole(self):
        wf = am.Workflow("ecosys", "ci.yml", None)
        self.assertFalse(am.row_covers("| example-ecosys | `ci.yml` |", wf))
        self.assertFalse(am.row_covers("| ecosys | `ci.yml.bak` |", wf))
        self.assertTrue(am.row_covers("| ecosys weekly | GitHub Actions `ci.yml` (`schedule`) |", wf))

    def test_workspace_root_of_lane(self):
        lane = Path("/x/example-ws") / ".tmp-session" / "wt" / "s1-lane"
        self.assertEqual(am.workspace_root_of(lane), Path("/x/example-ws"))
        self.assertEqual(am.workspace_root_of(Path("/x/example-ws")), Path("/x/example-ws"))

    def test_table_rows_skip_fences_and_separators(self):
        text = textwrap.dedent("""\
            | a | b |
            |---|---|
            | 1 | 2 |
            ```
            | fenced | row |
            ```
            """)
        self.assertEqual(am.table_rows(text), ["| a | b |", "| 1 | 2 |"])


if __name__ == "__main__":
    unittest.main()
