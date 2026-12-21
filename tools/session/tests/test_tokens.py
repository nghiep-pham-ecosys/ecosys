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
          inp=10, out=20, cw=30, cr=40, rid="req-1", sidechain=False, entrypoint=None):
    usage = {"input_tokens": inp, "output_tokens": out, "cache_creation_input_tokens": cw,
             "cache_read_input_tokens": cr}
    rec = {"type": "assistant", "sessionId": session, "timestamp": ts, "cwd": cwd, "isSidechain": sidechain,
            "requestId": rid, "message": {"id": mid, "model": model, "role": "assistant", "usage": usage,
                                          "content": [{"type": "text", "text": "SECRET-CONTENT Acme"}]}}
    if entrypoint:
        rec["entrypoint"] = entrypoint
    return rec


def model_call(rid, *, session="sess-aaaa1111", ts="2026-03-02T03:00:00Z", cwd=ROOT, out=7):
    """The two attachment lines of a Workflow inline model call in a calls.jsonl.record file."""
    base = {"type": "attachment", "sessionId": session, "timestamp": ts, "cwd": cwd, "isSidechain": True,
            "entrypoint": "cli"}
    sent = dict(base, attachment={"type": "model_call", "source": "compact",
                                  "sent": {"model": "claude-test-1", "turns": [{"text": "SECRET-CONTENT"}]}})
    came = dict(base, attachment={"type": "model_call", "source": "compact",
                                  "came": {"requestId": rid, "stop_reason": "end_turn",
                                           "usage": {"input_tokens": 1, "output_tokens": out,
                                                     "cache_creation_input_tokens": 2, "cache_read_input_tokens": 3}}})
    return [sent, came]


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
        self.assertEqual(stat.replies, 2)
        self.assertEqual(stat.tokens, {"input": 20, "output": 40, "cache_write": 60, "cache_read": 80})

    def test_same_message_id_other_request_counts_again(self):
        self.write("slug/sess-aaaa1111.jsonl", [reply("m1", rid="r1"), reply("m1", rid="r2")])
        [stat] = self.collect()
        self.assertEqual(stat.replies, 2)

    def test_synthetic_model_skipped(self):
        self.write("slug/sess-aaaa1111.jsonl", [reply("m1"), reply("m2", model="<synthetic>", out=999)])
        [stat] = self.collect()
        self.assertEqual(stat.replies, 1)
        self.assertEqual(stat.tokens["output"], 20)


class SubagentSplit(Fixture):
    def test_subagent_file_counts_as_sub(self):
        self.write("slug/sess-aaaa1111.jsonl", [reply("m1")])
        self.write("slug/sess-aaaa1111/subagents/agent-x.jsonl",
                   [reply("s1", cwd=ROOT + "/.tmp-session/wt/S1-lane", sidechain=True, out=100)])
        [stat] = self.collect()
        self.assertEqual(stat.replies, 2)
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
        self.assertEqual(stat.replies, 2)
        self.assertEqual(stat.start.astimezone(tl.VN_TZ).strftime("%H:%M"), "00:00")
        self.assertEqual(stat.end.astimezone(tl.VN_TZ).strftime("%H:%M"), "23:59")

    def test_days_widen_the_window(self):
        self.write("slug/sess-aaaa1111.jsonl", [reply("a", ts="2026-02-28T03:00:00Z"), reply("b")])
        [stat] = self.collect(window=tl.day_window(DAY, 3))
        self.assertEqual(stat.replies, 2)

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
        self.assertEqual(stat.replies, 2)


class Seats(Fixture):
    def both_roots(self):
        return {"cli": [self.projects], "desktop": [self.desktop]}

    def test_desktop_copy_in_both_roots_counts_once_under_entrypoint_seat(self):
        records = [reply("m1", entrypoint="claude-desktop"), reply("m2", entrypoint="claude-desktop")]
        self.write("-work-example-ws/sess-aaaa1111.jsonl", records)
        self.write("ssh-0000/sess-aaaa1111.jsonl", records, base=self.desktop)
        [stat] = self.collect(sources=self.both_roots())
        self.assertEqual((stat.seat, stat.replies), ("desktop", 2))

    def test_entrypoint_beats_folder(self):
        self.write("ssh-0000/sess-aaaa1111.jsonl", [reply("m1", entrypoint="sdk-cli")], base=self.desktop)
        self.write("slug/sess-bbbb2222.jsonl", [reply("m2", session="sess-bbbb2222", entrypoint="claude-vscode")])
        self.write("slug/sess-cccc3333.jsonl", [reply("m3", session="sess-cccc3333", entrypoint="claude-desktop")])
        seats = {s.session: s.seat for s in self.collect(sources=self.both_roots())}
        self.assertEqual(seats, {"sess-aaaa1111": "cli", "sess-bbbb2222": "cli", "sess-cccc3333": "desktop"})

    def test_no_entrypoint_takes_folder_seat(self):
        self.write("slug/sess-aaaa1111.jsonl", [reply("m1")])
        self.write("ssh-0000/sess-bbbb2222.jsonl", [reply("m2", session="sess-bbbb2222")], base=self.desktop)
        seats = {s.session: s.seat for s in self.collect(sources=self.both_roots())}
        self.assertEqual(seats, {"sess-aaaa1111": "cli", "sess-bbbb2222": "desktop"})


class OtherFiles(Fixture):
    def test_old_layout_agent_file_kept_with_session_prefix(self):
        self.write("slug/sess-aaaa1111.jsonl", [reply("m1")])
        self.write("slug/agent-1234abcd.jsonl", [reply("a1", sidechain=True, out=50)])
        self.write("slug/agent-5678ef00.jsonl", [reply("a2", session="sess-bbbb2222", sidechain=True)])
        [stat] = self.collect(window=tl.Window(None, None), session="sess-aaaa")
        self.assertEqual((stat.main_replies, stat.sub_replies), (1, 1))
        self.assertEqual(stat.sub["output"], 50)

    def test_model_call_record_counted_as_sub(self):
        self.write("slug/sess-aaaa1111.jsonl", [reply("m1")])
        self.write("slug/sess-aaaa1111/subagents/model-calls/calls.jsonl.record",
                   model_call("req-x") + model_call("req-x") + model_call("req-y", out=3))
        [stat] = self.collect()
        self.assertEqual((stat.main_replies, stat.sub_replies), (1, 2))
        self.assertEqual(stat.sub, {"input": 2, "output": 10, "cache_write": 4, "cache_read": 6})

    def test_record_without_session_id_uses_session_folder(self):
        lines = model_call("req-z")
        for line in lines:
            del line["sessionId"]
        self.write("slug/sess-dddd4444/subagents/model-calls/calls.jsonl.record", lines)
        [stat] = self.collect()
        self.assertEqual(stat.session, "sess-dddd4444")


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
        self.assertIn("TOTAL personal: 1 session(s), replies    2 (1 main, 1 sub)", out)
        self.assertIn("out  2.50M", out)
        self.assertIn("sub 1.26k", out)  # 10 + 20 + 30 + 1,200
        self.assertNotIn("SECRET-CONTENT", out)
        self.assertNotIn("Example Co", out)

    def test_summary_line_has_no_other_group(self):
        out = self.run_tool("--date", "2026-03-02", "--summary-line")
        self.assertEqual(len(out.strip().splitlines()), 1)
        self.assertTrue(out.startswith("tokens 2026-03-02 personal: Team (CLI) 1 session(s), 2 replies (1 main, 1 sub)"), out)
        self.assertIn("Desktop (Pro) 1 session(s), 1 replies (1 main, 0 sub)", out)
        self.assertNotIn("other", out)
        self.assertNotIn("acme", out)

    def test_source_filter(self):
        out = self.run_tool("--date", "2026-03-02", "--source", "desktop")
        self.assertNotIn("Team (CLI)", out)
        self.assertIn("Desktop (Pro): 1 session(s)", out)

    def test_session_without_date_ignores_window(self):
        out = self.run_tool("--session", "sess-aaaa", "--summary-line")
        self.assertIn("tokens session sess-aaaa personal: Team (CLI) 1 session(s), 2 replies", out)

    def test_missing_desktop_folder_prints_na(self):
        cmd = [sys.executable, str(TOKENS), "--root", ROOT, "--home", str(self.base / "home"),
               "--desktop-glob", str(self.base / "nowhere" / "*"), "--date", "2026-03-02"]
        out = subprocess.run([*cmd, "--summary-line"], capture_output=True, text=True, timeout=60).stdout
        self.assertIn("; Desktop (Pro) n/a", out)
        full = subprocess.run(cmd, capture_output=True, text=True, timeout=60).stdout
        self.assertIn("== Desktop (Pro): n/a (no transcript folder)", full)

    def test_bad_date_exits_2(self):
        res = subprocess.run([sys.executable, str(TOKENS), "--date", "02/03/2026"], capture_output=True, text=True)
        self.assertEqual(res.returncode, 2)

    def test_tool_writes_no_files(self):
        before = sorted(p for p in self.base.rglob("*"))
        self.run_tool("--date", "2026-03-02")
        self.assertEqual(before, sorted(p for p in self.base.rglob("*")))


if __name__ == "__main__":
    unittest.main()
