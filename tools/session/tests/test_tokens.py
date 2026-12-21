"""Tests of tools/session/tokens on synthetic transcripts in temp folders (synthetic data only)."""

import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import _tokenslib as tl  # noqa: E402

TOKENS = HERE.parent / "tokens"
DAY = dt.date(2026, 3, 2)
ROOT = "/work/example-ws"


def reply(mid, *, session="sess-aaaa1111", ts="2026-03-02T03:00:00Z", cwd=ROOT, model="claude-test-1",
          inp=10, out=20, cw=30, cr=40, rid="req-1", sidechain=False):
    usage = {"input_tokens": inp, "output_tokens": out, "cache_creation_input_tokens": cw,
             "cache_read_input_tokens": cr}
    return {"type": "assistant", "sessionId": session, "timestamp": ts, "cwd": cwd, "isSidechain": sidechain,
            "requestId": rid, "message": {"id": mid, "model": model, "role": "assistant", "usage": usage,
                                          "content": [{"type": "text", "text": "SECRET-CONTENT Acme"}]}}


def user_line(session="sess-aaaa1111"):
    return {"type": "user", "sessionId": session, "timestamp": "2026-03-02T03:00:00Z", "cwd": ROOT,
            "message": {"role": "user", "content": "hello Example Co"}}


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.projects = self.base / "home" / ".claude" / "projects"
        self.desktop = self.base / "win" / "Users" / "someone" / ".claude" / "projects"

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, rel, records, base=None, mtime=None):
        path = (base or self.projects) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w") as fh:
            for rec in records:
                fh.write(json.dumps(rec) + "\n")
            fh.write("not json but has \"usage\" in it\n")
        if mtime is not None:
            os.utime(path, (mtime, mtime))
        return path

    def run_tool(self, *args):
        cmd = [sys.executable, str(TOKENS), "--root", ROOT, "--home", str(self.base / "home"),
               "--desktop-glob", str(self.base / "win" / "Users" / "*" / ".claude" / "projects"), *args]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        self.assertEqual(res.returncode, 0, res.stderr)
        return res.stdout

    def collect(self, window=None, session=None, sources=None):
        sources = sources or {"cli": [self.projects]}
        return tl.collect(sources, window or tl.day_window(DAY), Path(ROOT), session)


class DedupeAndModel(Fixture):
    def test_repeated_message_id_counts_once(self):
        self.write("slug/sess-aaaa1111.jsonl", [reply("m1"), reply("m1"), reply("m1"), user_line(), reply("m2")])
        [stat] = self.collect()
        self.assertEqual(stat.turns, 2)
        self.assertEqual(stat.tokens, {"input": 20, "output": 40, "cache_write": 60, "cache_read": 80})

    def test_same_message_id_other_request_counts_again(self):
        self.write("slug/sess-aaaa1111.jsonl", [reply("m1", rid="r1"), reply("m1", rid="r2")])
        [stat] = self.collect()
        self.assertEqual(stat.turns, 2)

    def test_synthetic_model_skipped(self):
        self.write("slug/sess-aaaa1111.jsonl", [reply("m1"), reply("m2", model="<synthetic>", out=999)])
        [stat] = self.collect()
        self.assertEqual(stat.turns, 1)
        self.assertEqual(stat.tokens["output"], 20)


class SubagentSplit(Fixture):
    def test_subagent_file_counts_as_sub(self):
        self.write("slug/sess-aaaa1111.jsonl", [reply("m1")])
        self.write("slug/sess-aaaa1111/subagents/agent-x.jsonl",
                   [reply("s1", cwd=ROOT + "/.tmp-session/wt/S1-lane", sidechain=True, out=100)])
        [stat] = self.collect()
        self.assertEqual(stat.turns, 2)
        self.assertEqual(stat.main["output"], 20)
        self.assertEqual(stat.sub["output"], 100)
        self.assertEqual(stat.group, tl.PERSONAL)

    def test_subagent_without_session_id_uses_parent_folder(self):
        rec = reply("s1")
        del rec["sessionId"]
        self.write("slug/sess-bbbb2222/subagents/agent-y.jsonl", [rec])
        [stat] = self.collect()
        self.assertEqual(stat.session, "sess-bbbb2222")
        self.assertEqual(sum(stat.sub.values()), 100)


class Grouping(Fixture):
    def test_classify(self):
        root = Path(ROOT)
        self.assertEqual(tl.classify(ROOT, root), "personal")
        self.assertEqual(tl.classify(ROOT + "/.tmp-session/wt/S1-x", root), "personal")
        self.assertEqual(tl.classify(ROOT + "/.claude/worktrees/foo", root), "personal")
        self.assertEqual(tl.classify(ROOT + "/projects/widgets", root), "personal")
        self.assertEqual(tl.classify("/work/example-ws-other", root), "other: example-ws-other")
        self.assertEqual(tl.classify("/work/acme-app/", root), "other: acme-app")
        self.assertEqual(tl.classify("\\\\wsl.localhost\\Distro\\work\\example-ws", root), "personal")
        self.assertEqual(tl.classify("C:\\Users\\someone\\acme", root), "other: acme")

    def test_workspace_root_of_a_worktree(self):
        self.assertEqual(tl.workspace_root(Path(ROOT + "/.tmp-session/wt/S1-x")), Path(ROOT))

    def test_session_group_from_first_main_reply(self):
        self.write("slug/sess-aaaa1111.jsonl", [
            reply("m1", ts="2026-03-02T03:00:00Z", cwd=ROOT + "/.claude/worktrees/w1"),
            reply("m2", ts="2026-03-02T04:00:00Z", cwd="/tmp"),
        ])
        self.write("other/sess-cccc3333.jsonl", [reply("m3", session="sess-cccc3333", cwd="/work/acme-app")])
        groups = {s.session: s.group for s in self.collect()}
        self.assertEqual(groups, {"sess-aaaa1111": "personal", "sess-cccc3333": "other: acme-app"})


class Window(Fixture):
    def test_vn_day_boundaries(self):
        # 2026-03-02 in VN time = 2026-03-01T17:00Z .. 2026-03-02T17:00Z
        self.write("slug/sess-aaaa1111.jsonl", [
            reply("early", ts="2026-03-01T16:59:59Z"),
            reply("first", ts="2026-03-01T17:00:00Z"),
            reply("last", ts="2026-03-02T16:59:59Z"),
            reply("late", ts="2026-03-02T17:00:00Z"),
        ])
        [stat] = self.collect()
        self.assertEqual(stat.turns, 2)
        self.assertEqual(stat.start.astimezone(tl.VN_TZ).strftime("%H:%M"), "00:00")
        self.assertEqual(stat.end.astimezone(tl.VN_TZ).strftime("%H:%M"), "23:59")

    def test_days_widen_the_window(self):
        self.write("slug/sess-aaaa1111.jsonl", [reply("a", ts="2026-02-28T03:00:00Z"), reply("b")])
        [stat] = self.collect(window=tl.day_window(DAY, 3))
        self.assertEqual(stat.turns, 2)

    def test_old_mtime_file_not_opened(self):
        old = dt.datetime(2026, 2, 1, tzinfo=dt.timezone.utc).timestamp()
        path = self.write("slug/sess-aaaa1111.jsonl", [reply("m1")], mtime=old)
        window = tl.day_window(DAY)
        self.assertNotIn(path, tl.transcript_files(self.projects, window))
        self.assertEqual(self.collect(), [])
        new = dt.datetime(2026, 3, 2, 5, tzinfo=dt.timezone.utc).timestamp()
        os.utime(path, (new, new))
        self.assertIn(path, tl.transcript_files(self.projects, window))

    def test_session_prefix_filters_files(self):
        self.write("slug/sess-aaaa1111.jsonl", [reply("m1")])
        self.write("slug/sess-bbbb2222.jsonl", [reply("m2", session="sess-bbbb2222")])
        self.write("slug/sess-bbbb2222/subagents/agent-z.jsonl", [reply("m3", session="sess-bbbb2222")])
        files = tl.transcript_files(self.projects, tl.Window(None, None), "sess-bbbb")
        self.assertEqual(sorted(p.name for p in files), ["agent-z.jsonl", "sess-bbbb2222.jsonl"])
        [stat] = self.collect(window=tl.Window(None, None), session="sess-bbbb")
        self.assertEqual(stat.turns, 2)


class Output(Fixture):
    def setUp(self):
        super().setUp()
        now = time.time()
        self.write("slug/sess-aaaa1111.jsonl", [reply("m1", out=2_500_000)], mtime=now)
        self.write("slug/sess-aaaa1111/subagents/agent-a.jsonl", [reply("s1", cr=1_200)], mtime=now)
        self.write("acme/sess-cccc3333.jsonl", [reply("m2", session="sess-cccc3333", cwd="/work/acme-app")],
                   mtime=now)
        self.write("ssh-0000/sess-dddd4444.jsonl", [reply("m3", session="sess-dddd4444", out=5)],
                   base=self.desktop, mtime=now)

    def test_human_units(self):
        self.assertEqual(tl.human(950), "950")
        self.assertEqual(tl.human(12_345), "12.3k")
        self.assertEqual(tl.human(4_560_000), "4.56M")
        self.assertEqual(tl.human(2_000_000_000), "2.00B")

    def test_full_report(self):
        out = self.run_tool("--date", "2026-03-02")
        self.assertIn("== Team (CLI): 2 session(s)", out)
        self.assertIn("== Desktop (Pro): 1 session(s)", out)
        self.assertIn("-- personal", out)
        self.assertIn("-- other: acme-app", out)
        self.assertIn("TOTAL personal: 1 session(s), turns 2", out)
        self.assertIn("out  2.50M", out)
        self.assertIn("sub 1.26k", out)  # 10 + 20 + 30 + 1,200
        self.assertNotIn("SECRET-CONTENT", out)
        self.assertNotIn("Example Co", out)

    def test_summary_line_has_no_other_group(self):
        out = self.run_tool("--date", "2026-03-02", "--summary-line")
        self.assertEqual(len(out.strip().splitlines()), 1)
        self.assertTrue(out.startswith("tokens 2026-03-02 personal: Team (CLI) 1 session(s), 2 turns"), out)
        self.assertIn("Desktop (Pro) 1 session(s), 1 turns", out)
        self.assertNotIn("other", out)
        self.assertNotIn("acme", out)

    def test_source_filter(self):
        out = self.run_tool("--date", "2026-03-02", "--source", "desktop")
        self.assertNotIn("Team (CLI)", out)
        self.assertIn("Desktop (Pro): 1 session(s)", out)

    def test_session_without_date_ignores_window(self):
        out = self.run_tool("--session", "sess-aaaa", "--summary-line")
        self.assertIn("tokens session sess-aaaa personal: Team (CLI) 1 session(s), 2 turns", out)

    def test_bad_date_exits_2(self):
        res = subprocess.run([sys.executable, str(TOKENS), "--date", "02/03/2026"], capture_output=True, text=True)
        self.assertEqual(res.returncode, 2)

    def test_tool_writes_no_files(self):
        before = sorted(p for p in self.base.rglob("*"))
        self.run_tool("--date", "2026-03-02")
        self.assertEqual(before, sorted(p for p in self.base.rglob("*")))


if __name__ == "__main__":
    unittest.main()
