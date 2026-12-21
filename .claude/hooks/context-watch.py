#!/usr/bin/env python3
"""context-watch: UserPromptSubmit hook (ecosys#184).

Warns when the main thread's context grows large, so the session can be compacted or restarted before every model
call re-reads a huge prompt. It reads `transcript_path` from the hook input and scans the tail of that JSONL (at most
2 MiB from the end) for the last main-thread assistant record with `message.usage`. Context = `input_tokens` +
`cache_creation_input_tokens` + `cache_read_input_tokens` of that reply. Sidechain records (`isSidechain: true`,
subagents in the older layout) are skipped.

At or above the threshold (150,000 tokens; env `CONTEXT_WATCH_TOKENS` overrides) it prints JSON on stdout: a
`systemMessage` for the user (Vietnamese) and `hookSpecificOutput.additionalContext` for the model (English). It warns
once per 50,000-token step per session: 150k, then 200k, 250k, ... A context that shrinks (after `/compact`) lowers
the stored step without a warning, so the next step up warns again. The step is kept in a small state file: `CONTEXT_WATCH_STATE_DIR`, else the hook input's
`scratchpad_dir`, else `<tmp>/context-watch-<uid>`, one file per session id.

It never blocks and always exits 0: a missing or unreadable transcript, bad input or an internal error is silent
(an internal error leaves one line on stderr). Stdlib only (the hook-tests CI job has no PyYAML).
"""

from __future__ import annotations

import json
import os
import re
import sys

NAME = "context-watch"
DEFAULT_THRESHOLD = 150_000
STEP = 50_000
TAIL_BYTES = 2 * 1024 * 1024
USAGE_KEYS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")


def threshold() -> int:
    try:
        value = int(os.environ.get("CONTEXT_WATCH_TOKENS", ""))
        return value if value > 0 else DEFAULT_THRESHOLD
    except ValueError:
        return DEFAULT_THRESHOLD


def _int(value) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def last_context(path: str, tail: int = TAIL_BYTES):
    """Context tokens of the last main-thread assistant reply in the transcript tail, or None."""
    with open(path, "rb") as fh:
        fh.seek(0, os.SEEK_END)
        size = fh.tell()
        start = max(0, size - tail)
        cut = False
        if start > 0:
            fh.seek(start - 1)
            cut = fh.read(1) != b"\n"  # the tail starts inside a line
        fh.seek(start)
        data = fh.read()
    lines = data.split(b"\n")
    if cut:
        lines = lines[1:]
    for raw in reversed(lines):
        if b'"usage"' not in raw or b'"assistant"' not in raw:
            continue
        try:
            rec = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(rec, dict) or rec.get("type") != "assistant" or rec.get("isSidechain"):
            continue
        msg = rec.get("message")
        usage = msg.get("usage") if isinstance(msg, dict) else None
        if not isinstance(usage, dict):
            continue
        total = sum(_int(usage.get(k)) for k in USAGE_KEYS)
        if total > 0:
            return total
    return None


def state_file(payload: dict) -> str:
    base = os.environ.get("CONTEXT_WATCH_STATE_DIR") or payload.get("scratchpad_dir")
    if not isinstance(base, str) or not base:
        import tempfile  # only here: it is slow to import

        base = os.path.join(tempfile.gettempdir(), f"{NAME}-{os.getuid()}")
        try:
            os.makedirs(base, mode=0o700, exist_ok=True)  # the shared temp dir: private to this user
        except OSError:
            pass
    session = str(payload.get("session_id") or "unknown")
    session = re.sub(r"[^A-Za-z0-9._-]", "_", session)[:120] or "unknown"
    return os.path.join(base, f"{NAME}-{session}.json")


def read_level(path: str) -> int:
    try:
        with open(path, encoding="utf-8") as fh:
            value = json.load(fh).get("level")
        return value if isinstance(value, int) else -1
    except (OSError, ValueError, AttributeError):
        return -1


def write_level(path: str, level: int) -> None:
    try:
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"level": level}, fh)
    except OSError:
        pass


def messages(context: int, limit: int):
    k = round(context / 1000)
    lim = round(limit / 1000)
    user = (f"Ngữ cảnh phiên đang ~{k}k token (> {lim}k): gõ /compact, hoặc mở phiên mới sau giờ trưa — "
            f"danh sách việc nằm ở .tmp-session/VIEC-HOM-NAY.md.")
    model = (f"{NAME}: the main-thread context is ~{k}k tokens (threshold {lim}k); every call re-reads it. Keep "
             f"replies short, send file-heavy reads to `lane` or Explore subagents, and suggest /compact or a new "
             f"session at the next natural break.")
    return user, model


def main() -> None:
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        return
    if not isinstance(payload, dict):
        return
    path = payload.get("transcript_path")
    if not isinstance(path, str) or not path:
        return
    try:
        context = last_context(path)
    except OSError:
        return
    if context is None:
        return
    limit = threshold()
    state = state_file(payload)
    level = (context - limit) // STEP if context >= limit else -1
    last = read_level(state)
    if level < 0:
        if last >= 0:
            write_level(state, -1)
        return
    if level < last:
        write_level(state, level)  # the context shrank but stays high: the next step up warns again
        return
    if level == last:
        return
    write_level(state, level)
    user, model = messages(context, limit)
    sys.stdout.write(json.dumps({"systemMessage": user, "hookSpecificOutput": {
        "hookEventName": "UserPromptSubmit", "additionalContext": model}}) + "\n")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001 - a prompt must never be stopped by this hook
        sys.stderr.write(f"{NAME}: hook error ({type(exc).__name__}: {exc}); skipped\n")
    sys.exit(0)
