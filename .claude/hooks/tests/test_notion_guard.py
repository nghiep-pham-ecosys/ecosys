"""notion-guard: private data never goes into a Notion write.

Synthetic data only (Example Co, Acme, Jane Doe). The denylist is a temp file named by
PUBLIC_SAFE_GUARD_DENYLIST; the real local denylist is never read.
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
DENYLIST = "# synthetic test denylist\n\nAcme Widgets\nJane Doe\n# Example Co\n"
LEAKS = ("acme widgets", "jane doe", "40", "claude.ai/chat")


def load_hook():
    spec = importlib.util.spec_from_file_location("notion_guard", os.path.join(HOOKS_DIR, HOOK))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class NotionGuardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="ng-")
        cls.denylist = os.path.join(cls.tmp, "denylist.txt")
        with open(cls.denylist, "w", encoding="utf-8") as fh:
            fh.write(DENYLIST)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_guard(self, tool, tool_input, denylist=None):
        payload = {"session_id": "test", "hook_event_name": "PreToolUse", "cwd": self.tmp,
                   "tool_name": tool, "tool_input": tool_input}
        env = {"PUBLIC_SAFE_GUARD_DENYLIST": denylist or self.denylist}
        self.assertTrue(env["PUBLIC_SAFE_GUARD_DENYLIST"].startswith(self.tmp), "tests use a synthetic denylist only")
        return run_raw(HOOK, json.dumps(payload), env_extra=env)

    def blocked(self, tool, tool_input, category, **kw):
        code, err = self.run_guard(tool, tool_input, **kw)
        self.assertEqual(code, 2, f"expected block; stderr={err!r}")
        self.assertIn("notion-guard", err)
        self.assertIn(category, err)
        for leak in LEAKS:
            self.assertNotIn(leak, err.lower(), "a block must never print the matched text")
        for token in ("[công ty]", "#<id>", "[người liên hệ]", "[mức lương]", "[day job]"):
            self.assertIn(token, err)
        return err

    def allowed(self, tool, tool_input, **kw):
        code, err = self.run_guard(tool, tool_input, **kw)
        self.assertEqual(code, 0, f"expected pass; stderr={err!r}")
        return err

    # ------------------------------------------------------------ each category blocks

    def test_denylist_term_blocks(self):
        err = self.blocked(P + "update-page", {"page_id": "abc", "command": "insert_content_after",
                                               "new_str": "CC S1: interview at ACME widgets"}, "local denylist")
        self.assertIn("new_str", err)

    def test_person_term_blocks_in_comment(self):
        self.blocked(P + "create-comment", {"page_id": "abc", "rich_text": [{"text": {"content": "call jane doe"}}]},
                     "local denylist")

    def test_pay_figures_block(self):
        for text in ("offer 40 triệu", "range 40–70 triệu gross", "40-70tr/tháng", "1.000–2.000 USD",
                     "$3,000/month", "$3k", "25.000.000đ", "25.000.000 VND", "USD 2,000"):
            with self.subTest(text=text):
                self.blocked(P + "create-pages", {"pages": [{"content": f"note: {text}"}]}, "a pay figure")

    def test_claude_link_blocks(self):
        self.blocked(P + "create-comment", {"page_id": "abc", "rich_text": "see https://claude.ai/chat/0000-1111"},
                     "a claude.ai link")

    def test_several_categories_named_once_each(self):
        err = self.blocked(P + "create-pages", {"pages": [{"content": "Acme Widgets 40 triệu"},
                                                          {"content": "Jane Doe claude.ai/chat/x"}]},
                           "local denylist")
        self.assertEqual(err.count("local denylist"), 1)
        self.assertIn("a pay figure", err)
        self.assertIn("a claude.ai link", err)
        self.assertIn("pages[0].content", err)

    # ------------------------------------------------------------ nested payloads

    def test_nested_pages_and_properties(self):
        err = self.blocked(P + "create-pages", {"parent": {"page_id": "abc"}, "pages": [
            {"properties": {"title": "S1 note", "Company": "Example Co"}},
            {"properties": {"title": "S2 note", "Company": "Acme Widgets"}, "content": "ok"}]}, "local denylist")
        self.assertIn("pages[1].properties.Company", err)

    def test_term_in_property_name_is_masked(self):
        err = self.blocked(P + "update-data-source", {"data_source_id": "abc",
                                                       "properties": {"Acme Widgets pay": {"type": "number"}}},
                           "local denylist")
        self.assertIn("<a property name>", err)

    def test_content_updates_new_str(self):
        self.blocked(P + "update-page", {"page_id": "abc", "command": "update_content", "content_updates": [
            {"old_str": "S1 line", "new_str": "S1 line, pay 40 triệu"}]}, "a pay figure")

    def test_old_str_only_allows(self):
        # Removing private text quotes it in old_str; the new text is clean.
        self.allowed(P + "update-page", {"page_id": "abc", "command": "update_content", "content_updates": [
            {"old_str": "interview at Acme Widgets, 40 triệu, https://claude.ai/chat/x",
             "new_str": "interview at [công ty] #12, [mức lương]"}]})
        self.allowed(P + "update-page", {"page_id": "abc", "command": "replace_content_range",
                                         "selection_with_ellipsis": "Jane Doe...end", "new_str": "[người liên hệ]"})

    # ------------------------------------------------------------ allow paths

    def test_clean_text_allows(self):
        self.allowed(P + "create-pages", {"pages": [{"content": (
            "CC S39 start: ecosys#163, 3 h, 2,000 min/month, Python 3.12, `echo $PATH`, "
            "`awk '{print $1}'`, the claude.ai connector, Example Co, [công ty] #12, [mức lương], 3 trên 5")}]})

    def test_missing_denylist_allows_with_note_and_still_checks_pay(self):
        absent = os.path.join(self.tmp, "absent.txt")
        err = self.allowed(P + "create-pages", {"pages": [{"content": "Acme Widgets"}]}, denylist=absent)
        self.assertIn("no local denylist", err)
        self.assertEqual(len(err.strip().splitlines()), 1)
        self.blocked(P + "create-pages", {"pages": [{"content": "40 triệu"}]}, "a pay figure", denylist=absent)

    def test_read_and_other_tools_pass(self):
        for tool in (P + "fetch", P + "search", P + "query-data-sources", P + "get-comments",
                     "mcp__plugin_github_github__issue_write", "Write"):
            with self.subTest(tool=tool):
                self.allowed(tool, {"query": "Acme Widgets 40 triệu https://claude.ai/chat/x"})

    def test_bad_payload_blocks(self):
        code, err = run_raw(HOOK, "not json", env_extra={"PUBLIC_SAFE_GUARD_DENYLIST": self.denylist})
        self.assertEqual(code, 2)

    # ------------------------------------------------------------ module level

    def test_pay_regex_cases(self):
        mod = load_hook()
        for text in ("40 Tr.", "$40-70k", "40 to 70 triệu", "30M VND", "VND 30.000.000", "3000$", "2,500 usd"):
            self.assertTrue(mod.PAY_RE.search(text), text)
        for text in ("S39", "ecosys#163", "điểm 2.8", "tr 5", "3 trận", "USD là tiền tệ", "$1", "v2.0"):
            self.assertFalse(mod.PAY_RE.search(text), text)

    def test_walk_skips_old_text_only(self):
        mod = load_hook()
        texts = [t for _p, t in mod.walk({"a": ["x", {"old_str": "gone", "new_str": "kept"}], "n": 4})]
        self.assertIn("kept", texts)
        self.assertNotIn("gone", texts)
        self.assertIn("new_str", texts)


if __name__ == "__main__":
    unittest.main()
