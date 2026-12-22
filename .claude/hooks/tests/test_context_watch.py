"""context-watch (ecosys#184): warns on a large main-thread context, once per 50k step. Synthetic transcripts."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _harness import HOOKS_DIR  # noqa: E402

HOOK = os.path.join(HOOKS_DIR, "context-watch.py")


def reply(cache_read: int, sidechain: bool = False, inp: int = 3, write: int = 0) -> dict:
    return {"type": "assistant", "isSidechain": sidechain, "sessionId": "example-session",
            "message": {"id": "msg_x", "model": "example-model", "role": "assistant",
                        "content": [{"type": "text", "text": "ok"}],
                        "usage": {"input_tokens": inp, "cache_creation_input_tokens": write,
                                  "cache_read_input_tokens": cache_read, "output_tokens": 50}}}


def user(text: str = "hello") -> dict:
    return {"type": "user", "isSidechain": False, "message": {"role": "user", "content": text}}


class ContextWatchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = os.path.join(self.tmp.name, "state")
        self.transcript = os.path.join(self.tmp.name, "example-session.jsonl")

    def write(self, records, mode="w", junk: bytes = b""):
        with open(self.transcript, mode + "b") as fh:
            fh.write(junk)
            for rec in records:
                fh.write(json.dumps(rec).encode() + b"\n")

    def run_hook(self, payload=None, env_extra=None, raw=None):
        env = {k: v for k, v in os.environ.items() if not k.startswith("CONTEXT_WATCH_")}
        env["CONTEXT_WATCH_STATE_DIR"] = self.state
        # The step tests below were written for a 150k threshold; pin it so they test the steps, not the default.
        env["CONTEXT_WATCH_TOKENS"] = "150000"
        env.update(env_extra or {})
        if env.get("CONTEXT_WATCH_TOKENS") == "":
            del env["CONTEXT_WATCH_TOKENS"]
        if raw is None:
            base = {"session_id": "example-session", "transcript_path": self.transcript,
                    "cwd": self.tmp.name, "hook_event_name": "UserPromptSubmit", "prompt": "next"}
            base.update(payload or {})
            raw = json.dumps(base)
        proc = subprocess.run([sys.executable, HOOK], input=raw, capture_output=True, text=True, env=env,
                              timeout=20)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout.strip(), proc.stderr

    def assertWarns(self, k: int, **kw):
        out, _ = self.run_hook(**kw)
        self.assertTrue(out, "expected a warning")
        data = json.loads(out)
        self.assertEqual(set(data), {"systemMessage", "hookSpecificOutput"})
        hso = data["hookSpecificOutput"]
        self.assertEqual(hso["hookEventName"], "UserPromptSubmit")
        self.assertIn(f"~{k}k", data["systemMessage"])
        self.assertIn("/compact", data["systemMessage"])
        self.assertIn(".tmp-session/VIEC-HOM-NAY.md", data["systemMessage"])
        self.assertIn(f"~{k}k", hso["additionalContext"])
        self.assertNotIn("\n", data["systemMessage"])
        self.assertNotIn("\n", hso["additionalContext"])
        self.assertNotIn("decision", data)
        return data

    def assertSilent(self, **kw):
        out, _ = self.run_hook(**kw)
        self.assertEqual(out, "")

    def test_silent_under_threshold(self):
        self.write([user(), reply(149_990)])
        self.assertSilent()

    def test_default_threshold_is_400k(self):
        self.write([user(), reply(399_990)])
        self.assertSilent(env_extra={"CONTEXT_WATCH_TOKENS": ""})
        self.write([user(), reply(400_000)])
        data = self.assertWarns(400, env_extra={"CONTEXT_WATCH_TOKENS": ""})
        self.assertIn("(> 400k)", data["systemMessage"])

    def test_warns_at_threshold_and_sums_all_input_parts(self):
        self.write([user(), reply(100_000, inp=10_000, write=40_000)])
        self.assertWarns(150)

    def test_vietnamese_user_line(self):
        self.write([user(), reply(212_000)])
        data = self.assertWarns(212)
        self.assertIn("Ngữ cảnh phiên đang ~212k token (> 150k)", data["systemMessage"])

    def test_warns_again_only_after_the_next_step(self):
        self.write([user(), reply(160_000)])
        self.assertWarns(160)
        self.write([user(), reply(190_000)], mode="a")
        self.assertSilent()
        self.write([user(), reply(205_000)], mode="a")
        self.assertWarns(205)
        self.write([user(), reply(240_000)], mode="a")
        self.assertSilent()
        self.write([user(), reply(251_000)], mode="a")
        self.assertWarns(251)

    def test_a_jump_over_steps_warns_once(self):
        self.write([user(), reply(320_000)])
        self.assertWarns(320)
        self.write([user(), reply(330_000)], mode="a")
        self.assertSilent()

    def test_compact_resets_the_step(self):
        self.write([user(), reply(170_000)])
        self.assertWarns(170)
        self.write([user(), reply(40_000)], mode="a")
        self.assertSilent()
        self.write([user(), reply(160_000)], mode="a")
        self.assertWarns(160)

    def test_a_drop_that_stays_high_lowers_the_step(self):
        self.write([user(), reply(260_000)])
        self.assertWarns(260)
        self.write([user(), reply(170_000)], mode="a")
        self.assertSilent()
        self.write([user(), reply(210_000)], mode="a")
        self.assertWarns(210)
        self.write([user(), reply(215_000)], mode="a")
        self.assertSilent()

    def test_a_tail_that_starts_on_a_line_boundary_keeps_its_first_line(self):
        last = json.dumps(reply(180_000)).encode() + b"\n"
        tail = len(last)
        self.write([user("z" * 500), reply(180_000)])
        sys.path.insert(0, HOOKS_DIR)
        import importlib.util
        spec = importlib.util.spec_from_file_location("context_watch", HOOK)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertEqual(mod.last_context(self.transcript, tail=tail), 180_003)
        self.assertIsNone(mod.last_context(self.transcript, tail=tail - 1))

    def test_fallback_state_dir_is_private(self):
        self.write([user(), reply(170_000)])
        self.assertWarns(170, env_extra={"CONTEXT_WATCH_STATE_DIR": "", "TMPDIR": self.tmp.name})
        folder = os.path.join(self.tmp.name, f"context-watch-{os.getuid()}")
        self.assertEqual(os.stat(folder).st_mode & 0o777, 0o700)

    def test_state_is_per_session(self):
        self.write([user(), reply(170_000)])
        self.assertWarns(170)
        self.assertWarns(170, payload={"session_id": "other-session"})

    def test_scratchpad_dir_holds_the_state_without_the_env(self):
        self.write([user(), reply(170_000)])
        pad = os.path.join(self.tmp.name, "pad")
        env = {"CONTEXT_WATCH_STATE_DIR": ""}
        self.assertWarns(170, payload={"scratchpad_dir": pad}, env_extra=env)
        self.assertTrue(os.listdir(pad))
        self.assertSilent(payload={"scratchpad_dir": pad}, env_extra=env)

    def test_temp_dir_fallback_keyed_by_session(self):
        self.write([user(), reply(170_000)])
        env = {"CONTEXT_WATCH_STATE_DIR": "", "TMPDIR": self.tmp.name}
        self.assertWarns(170, env_extra=env)
        self.assertSilent(env_extra=env)
        folder = os.path.join(self.tmp.name, f"context-watch-{os.getuid()}")
        self.assertEqual(os.listdir(folder), ["context-watch-example-session.json"])

    def test_ignores_sidechain_records(self):
        self.write([user(), reply(20_000), reply(400_000, sidechain=True)])
        self.assertSilent()

    def test_ignores_zero_usage_and_other_records(self):
        self.write([user(), reply(180_000), reply(0, inp=0),
                    {"type": "attachment", "attachment": {"type": "model_call",
                                                          "came": {"usage": {"cache_read_input_tokens": 9}}}},
                    user("next")])
        self.assertWarns(180)

    def test_env_threshold(self):
        self.write([user(), reply(60_000)])
        self.assertWarns(60, env_extra={"CONTEXT_WATCH_TOKENS": "50000"})
        self.write([user(), reply(60_000)])
        self.assertSilent(payload={"session_id": "s2"}, env_extra={"CONTEXT_WATCH_TOKENS": "bad"})

    def test_missing_transcript_is_silent(self):
        self.assertSilent(payload={"transcript_path": os.path.join(self.tmp.name, "nope.jsonl")})

    def test_unreadable_transcript_is_silent(self):
        self.assertSilent(payload={"transcript_path": self.tmp.name})  # a folder cannot be read as a file

    def test_bad_input_is_silent(self):
        for raw in ("", "not json", "[]", json.dumps({"transcript_path": 5})):
            out, _ = self.run_hook(raw=raw)
            self.assertEqual(out, "", raw)

    def test_bad_lines_are_skipped(self):
        self.write([user(), reply(175_000)])
        with open(self.transcript, "ab") as fh:
            fh.write(b'{"type": "assistant", "usage": broken\n')
        self.assertWarns(175)

    def test_reads_only_the_tail_of_a_large_transcript(self):
        # 3 MiB of filler before the last reply: the 2 MiB tail still holds it, and the run stays fast.
        filler = (json.dumps(user("x" * 1000)).encode() + b"\n") * 3200
        self.write([user(), reply(210_000)], junk=filler)
        start = time.monotonic()
        self.assertWarns(210)
        self.assertLess(time.monotonic() - start, 2.0)

    def test_reply_older_than_the_tail_is_not_found(self):
        self.write([reply(300_000)])
        with open(self.transcript, "ab") as fh:
            fh.write((json.dumps(user("y" * 1000)).encode() + b"\n") * 2200)
        self.assertSilent()


if __name__ == "__main__":
    unittest.main()
