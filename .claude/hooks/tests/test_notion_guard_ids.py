"""notion-guard id checks (ecosys#180): creates only under known ids, inbox updates only in the CC line formats.

Synthetic data only: the notion.yaml is a temp file named by NOTION_GUARD_CONFIG with made-up ids, and the
denylist is a synthetic temp file. The real private/ops/notion.yaml is never read.
"""

import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _harness import HOOKS_DIR, run_raw  # noqa: E402

HOOK = "notion-guard.py"
P = "mcp__notion-ecosys__notion-"
C = "mcp__claude_ai_Notion__notion-"

HOME = "11111111-1111-4111-8111-111111111111"
INBOX = "22222222-2222-4222-8222-222222222222"
ARCHIVE = "33333333-3333-4333-8333-333333333333"
DOCS = "44444444-4444-4444-8444-444444444444"
DB = "55555555-5555-4555-8555-555555555555"
DS = "66666666-6666-4666-8666-666666666666"
UNKNOWN = "99999999-9999-4999-8999-999999999999"
ROW = "77777777-7777-4777-8777-777777777777"

CONFIG = f"""\
# synthetic notion.yaml for tests
workspace: Example Workspace
home: {HOME}          # page "Example home"
inbox: {INBOX}         # page "Example inbox"
inbox_archive: {ARCHIVE}
docs_index: {DOCS}
databases:
  projects: {{ database: {DB}, data_source: {DS} }}
sync:
  inbox: 'start prepends "YYYY-MM-DD · CC · Bắt đầu S<n> HH:MM · việc: ...", end prepends "YYYY-MM-DD · CC · S<n> · Xong: ... / Dở: ... / Cần anh: ..."'
"""

START = "2030-01-02 · CC · Bắt đầu S7 08:05 · việc: ecosys#1 tidy, acme-site#2 docs"
END = "2030-01-02 · CC · S7 · Xong: ecosys#1 / Dở: acme-site#2 / Cần anh: duyệt bài Acme"


def load_hook():
    spec = importlib.util.spec_from_file_location("notion_guard_ids", os.path.join(HOOKS_DIR, HOOK))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class NotionGuardIdTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="ng-ids-")
        cls.config = os.path.join(cls.tmp, "notion.yaml")
        with open(cls.config, "w", encoding="utf-8") as fh:
            fh.write(CONFIG)
        cls.denylist = os.path.join(cls.tmp, "denylist.txt")
        with open(cls.denylist, "w", encoding="utf-8") as fh:
            fh.write("Jane Doe\n")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_guard(self, tool, tool_input, config=None):
        payload = {"session_id": "test", "hook_event_name": "PreToolUse", "cwd": self.tmp,
                   "tool_name": tool, "tool_input": tool_input}
        env = {"PUBLIC_SAFE_GUARD_DENYLIST": self.denylist, "NOTION_GUARD_CONFIG": config or self.config}
        return run_raw(HOOK, json.dumps(payload), env_extra=env)

    def blocked(self, tool, tool_input, contains):
        code, err = self.run_guard(tool, tool_input)
        self.assertEqual(code, 2, f"expected block; stderr={err!r}")
        self.assertIn("notion-guard", err)
        self.assertIn(contains, err)
        return err

    def allowed(self, tool, tool_input, **kw):
        code, err = self.run_guard(tool, tool_input, **kw)
        self.assertEqual(code, 0, f"expected pass; stderr={err!r}")
        return err

    # ------------------------------------------------------------ creates

    def test_create_under_unknown_parent_blocks(self):
        err = self.blocked(P + "create-pages", {"parent": {"page_id": UNKNOWN}, "pages": [{"content": "hello"}]},
                           "not a page or database of private/ops/notion.yaml")
        self.assertIn("parent.page_id", err)
        self.blocked(C + "create-pages", {"parent": {"data_source_id": UNKNOWN}, "pages": []}, "parent.data_source_id")

    def test_create_under_known_ids_allows_any_spelling(self):
        for parent in ({"page_id": HOME}, {"page_id": INBOX.replace("-", "")}, {"page_id": ARCHIVE.upper()},
                       {"page_id": "https://www.notion.so/Example-home-" + HOME.replace("-", "")},
                       {"database_id": DB}, {"data_source_id": "collection://" + DS}, {"page_id": DOCS}):
            with self.subTest(parent=parent):
                self.allowed(P + "create-pages", {"parent": parent, "pages": [{"content": "hello"}]})

    def test_create_without_parent_or_outside_mirror_blocks(self):
        for tool_input in ({"pages": [{"content": "hello"}]}, {"creation_mode": "draft", "pages": []},
                           {"parent": "memory", "pages": []}, {"parent": {"teamspace_id": UNKNOWN}, "pages": []}):
            with self.subTest(tool_input=tool_input):
                self.blocked(P + "create-pages", tool_input, "not a page or database")

    def test_other_create_tools(self):
        self.blocked(P + "create-database", {"parent": {"page_id": UNKNOWN}, "title": "x"}, "parent.page_id")
        self.allowed(P + "create-database", {"parent": {"page_id": HOME}, "title": "x"})
        # A comment or a duplicate creates nothing under a new parent: no id check.
        self.allowed(P + "create-comment", {"page_id": ROW, "markdown": "ok"})
        self.allowed(P + "duplicate-page", {"page_id": ROW})
        self.blocked(P + "move-pages", {"page_or_database_ids": [ROW], "new_parent": {"page_id": UNKNOWN}},
                     "new_parent.page_id")
        self.blocked(P + "move-pages", {"page_or_database_ids": [ROW], "new_parent": {"type": "workspace"}},
                     "new_parent")
        self.allowed(P + "move-pages", {"page_or_database_ids": [ROW], "new_parent": {"page_id": ARCHIVE}})
        self.blocked(P + "create-view", {"parent": {"database_id": UNKNOWN}}, "parent.database_id")
        self.allowed(P + "create-file-upload", {"filename": "a.png"})

    def test_text_and_id_reasons_both_shown(self):
        err = self.blocked(P + "create-pages", {"parent": {"page_id": UNKNOWN}, "pages": [{"content": "Jane Doe"}]},
                           "local denylist")
        self.assertIn("not a page or database", err)

    # ------------------------------------------------------------ inbox updates

    def test_inbox_good_start_and_end_lines_allow(self):
        self.allowed(P + "update-page", {"page_id": INBOX, "command": "update_content", "content_updates": [
            {"old_str": "## Hộp thư", "new_str": "## Hộp thư\n" + START}]})
        self.allowed(P + "update-page", {"page_id": INBOX.replace("-", ""), "command": "insert_content",
                                         "content": "- " + END + "\n<empty-block/>",
                                         "position": {"type": "start"}})

    def test_inbox_start_line_with_rough_time_bold_and_note_allows(self):
        line = "2030-01-02 · CC · **Bắt đầu S7 08:1x (CC Team, T2)** · việc: lane A, lane B"
        self.allowed(P + "update-page", {"page_id": INBOX, "command": "update_content", "content_updates": [
            {"old_str": "## Hộp thư", "new_str": "## Hộp thư\n" + line}]})

    def update(self, new_str, old_str="## Hộp thư"):
        return {"page_id": INBOX, "command": "update_content",
                "content_updates": [{"old_str": old_str, "new_str": new_str}]}

    def test_end_line_with_a_title_allows(self):
        line = "- 2030-01-02 · CC · **S7 · Chốt ngày 23:3x (CC Team)** · Xong: ecosys#1 / Dở: — / Cần anh: không"
        self.allowed(P + "update-page", self.update("## Hộp thư\n" + line))

    def test_html_bold_start_line_with_a_date_tag_allows(self):
        for date in ('<mention-date start="2030-01-02"/>', '<date start="2030-01-02" />',
                     '<mention-date start="2030-01-02" end="2030-01-03"></mention-date>'):
            with self.subTest(date=date):
                line = f"- {date} · CC · <b>Bắt đầu S7 08:15 (CC Team, T2)</b> · việc: <strong>ecosys#1</strong>"
                self.allowed(P + "update-page", self.update("## Hộp thư\n" + line))

    def test_partial_edit_fragment_allows(self):
        self.allowed(P + "update-page", self.update("08:1x (CC Team", old_str="08:2x (CC Team"))

    def test_non_cc_lines_are_ignored(self):
        self.allowed(P + "update-page", {"page_id": INBOX, "command": "insert_content", "content": (
            "## Hộp thư\n> callout text\n2030-01-02 · Chat · Ghi nhận: Acme reply\nrandom note\n<empty-block/>")})

    def test_midday_and_other_cc_lines_block_with_formats(self):
        for line in ("2030-01-02 · CC · trưa: ổn", "- 2030-01-02 · CC · **S7 · Báo cáo trưa** · Xong: a / Dở: b",
                     "2030-01-02 · CC · S7 · Xong: a; Dở: b; Cần anh: c",
                     '<date start="2030-01-02"/> · CC · S7 · Bàn giao: lane A',
                     END.replace(" / Cần anh: duyệt bài Acme", "")):
            with self.subTest(line=line):
                err = self.blocked(P + "update-page", self.update("## Hộp thư\n" + line),
                                   "neither a start nor an end line")
                self.assertIn("Bắt đầu S<n> HH:MM", err)
                self.assertIn("Xong: ... / Dở: ... / Cần anh: ...", err)
                self.assertNotIn(line, err, "the message never quotes the line")

    def test_bad_cc_line_among_good_blocks(self):
        self.blocked(P + "update-page", {"page_id": INBOX, "command": "insert_content",
                                         "content": START + "\n2030-01-02 · CC · trưa: ổn"}, "new line 2")

    ARCHIVE_PAGE = ("<callout>Inbox: newest first; input only, never approval.</callout>\n# Hộp thư\n"
                    "## Tuần 2030-W01\n- " + END + "\n- 2030-01-02 · Chat · Đề xuất: Example Co post\n"
                    "- <mention-date start=\"2030-01-02\"/> · CC · **Bắt đầu S7 08:1x** · việc: ecosys#1\n"
                    "- 2030-01-01 · Chat · Ghi nhận: xong\n<empty-block/>\n## Ghi chú\nKeep 7 days.")

    def test_archive_style_replace_passes(self):
        self.allowed(P + "update-page", {"page_id": INBOX, "command": "replace_content",
                                         "new_str": self.ARCHIVE_PAGE})

    def test_archive_style_replace_with_midday_line_blocks(self):
        page = self.ARCHIVE_PAGE.replace("## Ghi chú", "- 2030-01-02 · CC · S7 · Báo cáo trưa: lane A ok\n## Ghi chú")
        self.blocked(P + "update-page", {"page_id": INBOX, "command": "replace_content", "new_str": page},
                     "neither a start nor an end line")

    def test_inbox_template_blocks(self):
        self.blocked(P + "update-page", {"page_id": INBOX, "command": "apply_template", "template_id": HOME},
                     "template")

    def test_inbox_removal_allows(self):
        # Moving old lines to the archive removes them from the inbox: no new line.
        self.allowed(P + "update-page", {"page_id": INBOX, "command": "update_content", "content_updates": [
            {"old_str": "random older note\n" + START, "new_str": ""}]})

    def test_row_and_other_page_updates_allow(self):
        self.allowed(P + "update-page", {"page_id": ROW, "command": "update_properties",
                                         "properties": {"Status": "In progress", "Focus": "tidy docs"}})
        self.allowed(P + "update-page", {"page_id": HOME, "command": "update_content", "content_updates": [
            {"old_str": "Week 1", "new_str": "Week 2 dashboard"}]})

    # ------------------------------------------------------------ config handling

    def test_missing_config_skips_with_notice(self):
        err = self.allowed(P + "create-pages", {"parent": {"page_id": UNKNOWN}, "pages": []},
                           config=os.path.join(self.tmp, "absent.yaml"))
        self.assertIn("no private/ops/notion.yaml; id checks skipped", err)

    def test_bad_yaml_blocks(self):
        bad = os.path.join(self.tmp, "bad.yaml")
        with open(bad, "w", encoding="utf-8") as fh:
            fh.write("home: [unclosed\n")
        try:
            import yaml  # noqa: F401
        except ImportError:
            self.skipTest("PyYAML not installed: the line parser never fails")
        code, err = self.run_guard(P + "create-pages", {"parent": {"page_id": HOME}, "pages": []}, config=bad)
        self.assertEqual(code, 2, err)
        self.assertIn("guard error", err)

    def test_both_parsers_agree(self):
        mod = load_hook()
        fallback = mod.parse_config(CONFIG, use_yaml=False)
        self.assertEqual(len(fallback["ids"]), 6)
        self.assertEqual(fallback["inbox"], INBOX.replace("-", ""))
        try:
            import yaml  # noqa: F401
        except ImportError:
            return
        self.assertEqual(mod.parse_config(CONFIG), fallback)

    def test_norm_id(self):
        mod = load_hook()
        flat = HOME.replace("-", "")
        self.assertEqual(mod.norm_id(HOME.upper()), flat)
        self.assertEqual(mod.norm_id("https://www.notion.so/Title-" + flat + "?v=" + DB.replace("-", "")), flat)
        self.assertEqual(mod.norm_id("collection://" + HOME), flat)
        self.assertIsNone(mod.norm_id("abc"))
        self.assertIsNone(mod.norm_id(None))


if __name__ == "__main__":
    unittest.main()
