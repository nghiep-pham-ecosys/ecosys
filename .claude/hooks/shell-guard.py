#!/usr/bin/env python3
"""shell-guard: PreToolUse hook for Bash and Write. Repeated shell and session
mistakes from the lesson log (now in skills/lessons/guards.md), turned into checks.

Blocks (exit 2):
- merge verdict: `tools/ship/merge` or `stack-merge` whose VERDICT line is
  lost (stdout to /dev/null, or piped into a command that drops it: `tail -0`,
  `head`, `grep -v VERDICT`, `grep -q`, `wc`, ...), or followed by a command
  that runs even when the merge is refused: after `;` or a newline, after
  `||`, or after `&&` behind a pipe without `set -o pipefail` (the pipe's exit
  status is the last command's). Read-only commands (echo, cat, grep, git
  status, gh pr view, ...) may follow; a `grep` for `MERGED` gates the
  commands joined to it with `&&`. When the merge's stdout goes to a file,
  the command must also end with a `&&` chain that holds `grep -q 'VERDICT:
  MERGED' <that file>` (a trailing `|| false`, `|| exit N` or
  `|| { ...; false; }` may follow it) or the merge itself, keep `$?` right
  after the merge (`echo "exit=$?"`, `rc=$?`), or gate the merge with `&&`
  (directly or through a MERGED grep of its file) into a later merge that
  passes: a final `cat <log>` hides its status. `-h`/`--help` passes.
- lane cd (main session only): a `cd`/`pushd` outside `( ... )` that leaves
  the shell in `.tmp-session/wt/`. The main session's shell keeps its folder
  between calls, and ship-guard then treats it as a lane. Subagents (agent_id
  in the payload) are lanes anyway and are not checked.
- GH_TOKEN: raw `git push/fetch/pull/ls-remote/clone` or `gh ...` against the
  workspace org while GH_TOKEN or GITHUB_TOKEN is set (in the hook's
  environment, or in the Bash tool's shell, which reads ~/.zshenv), without
  `env -u GH_TOKEN`, `unset GH_TOKEN` or `GH_TOKEN=` first. The workspace
  tools (tools/ship/merge, tools/ship/stack-merge, tools/board/export,
  tools/ws/*, `just ws-*`) drop the token variables themselves (ecosys#172),
  so they need no prefix.
- zsh word split (only when the shell is zsh): `for x in $VAR` and
  `set -- $VAR` with an unquoted lone variable (zsh does not split it), and
  `$VAR:<letter>` (zsh reads `:s`, `:h`, ... as a history modifier).
- `pgrep -f` / `pkill -f`: the pattern is in the command line of the shell
  that runs this very call, so it matches itself (`[r]ender` is fine).
- nested `flock` (`flock A flock B cmd`, `flock A sh -c 'flock B ...'`).
- background watchers: a `while`/`until` loop with `sleep` that runs in the
  background (run_in_background, or a trailing `&`) without `timeout`.
- a cut jobs-check report: `just jobs-check` or `tools/jobs/check` piped
  into `head`, `tail` or `grep` (anywhere later in the same pipe); use
  `--section <name>` to print one whole section (`--help`, `--lookup` and
  `--dropped` may be piped).
- a raw youtube-upload dispatch: `gh workflow run youtube-upload[.yml]` (any
  flag order, `-R`/`--repo` before or after) or a `gh api` POST to its
  `actions/workflows/youtube-upload.yml/dispatches`; dispatch through lab-to-prod's
  `publish/youtube_dispatch.py` instead (`gh run list`, `gh workflow view` and
  other workflows and `--help` pass).
- scratch files named after a standard module (`json.py`, `html.py`, ...):
  a new file written in the scratchpad, `/tmp`, `.tmp-session/` (not a lane
  worktree) or the call's own folder, with the Write tool or a Bash write.
- `rm -r` of `.tmp-session` itself, `.tmp-session/wt` itself, a folder above
  them, everything in them (`.tmp-session/*`), or a session scratchpad folder.

Warns (exit 0 with a note), because a false positive would cost more than
the slip:
- `rm` of a session scratch file (`lessons-pending.md`, `VIEC-HOM-NAY*.md`,
  `checklist*.md`, `drafts.md` in `.tmp-session/`): read it first.

Relative words are judged in their own command's folder (the payload cwd
moved by each literal cd before it), the command word and option words are
skipped, and nested shells are walked where it matters. Bad input blocks; an
internal error allows the call with a note on stderr (this hook guards working
rules, not secrets).
"""

from __future__ import annotations

import os
import re
import shlex
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import _guardlib as g  # noqa: E402

NAME = "shell-guard"

# ---------------------------------------------------------------- merge verdict

MERGE_NAMES = {"merge", "stack-merge"}
VERDICT_SAMPLES = [f"VERDICT: {w} example-org/acme#1: detail" for w in
                   ("MERGED", "REFUSED", "FAILED", "ERROR", "UNCONFIRMED", "DRY-RUN")]
GREP_PROGS = {"grep", "egrep", "fgrep", "rg"}
GREP_LOSS_SHORT = set("vcqlLo")
GREP_LOSS_LONG = {"--invert-match", "--count", "--quiet", "--silent", "--files-with-matches",
                  "--files-without-match", "--only-matching"}
READ_ONLY = {"echo", "printf", "true", "false", ":", "date", "cat", "tail", "head", "grep", "egrep", "fgrep", "rg",
             "wc", "sleep", "[", "[[", "test", "exit", "set", "setopt", "sort", "jq", "ls", "pwd", "fi", "done",
             "esac", "then", "else", "elif", "return"}
GIT_READ = {"status", "log", "show", "diff", "rev-parse", "fetch", "ls-remote", "describe", "shortlog"}
GH_READ = {("pr", "view"), ("pr", "checks"), ("pr", "list"), ("pr", "status"), ("pr", "diff"), ("run", "view"),
           ("run", "list"), ("run", "watch"), ("issue", "view"), ("issue", "list"), ("repo", "view")}
MERGE_FIX = ("run the merge alone, or keep its verdict and exit status: `tools/ship/merge N > .tmp-session/merge-N.log; "
             "cat .tmp-session/merge-N.log; grep -q 'VERDICT: MERGED' .tmp-session/merge-N.log && <cleanup>` "
             "(lessons: Gate cleanup on the merge verdict; A pipe hides the exit code of the merge tool)")


def _is_tool_path(word: str) -> bool:
    w = word.rstrip("/")
    return (os.path.basename(w) in MERGE_NAMES and os.path.basename(os.path.dirname(w)) == "ship"
            and os.path.basename(os.path.dirname(os.path.dirname(w))) == "tools")


def is_merge_tool(core) -> bool:
    """`tools/ship/merge ...`, `/abs/tools/ship/stack-merge ...`, `python3 tools/ship/merge ...`."""
    if not core:
        return False
    first = str(core[0])
    if _is_tool_path(first):
        return True
    if g.INTERPRETER_RE.match(os.path.basename(first)):
        rest = [str(w) for w in core[1:] if not str(w).startswith("-")]
        return bool(rest) and _is_tool_path(rest[0])
    return False


DEVNULL_RE = re.compile(r"(?:^|[^0-9>&])(?:1?>>?|&>>?|>&)\s*(?:/dev/null|-)(?![\w/])")
MERGE_TEXT_RE = re.compile(r"tools/ship/(?:stack-)?merge\b")


def _stdout_lost_text(command: str) -> bool:
    """stdout of a merge tool call sent to /dev/null or closed (`> /dev/null`, `&>/dev/null`, `>&-`).
    Read from the text (the tokens lose whether a digit is attached to `>`), from the tool
    word to the next `|`, `;`, `&&` or newline."""
    pre = g._prepass(command)
    for m in MERGE_TEXT_RE.finditer(pre):
        tail = re.split(r"\|\||&&|[|;\n]", pre[m.end():], maxsplit=1)[0]
        if DEVNULL_RE.search(tail):
            return True
    return False


# stdout to a file: `> f`, `>> f`, `>| f` (masked to `> ` first), `1> f`, `&> f`, `&>> f`, `>& f` (not `2> f`, not `>&2`).
STDOUT_FILE_RE = re.compile(r"(?:^|[^0-9>&])(?:1?>>?\|?|&>>?|>&)\s*(\"[^\"]*\"|'[^']*'|[^\s;&|<>()]+)")
NOT_A_FILE = {"/dev/null", "/dev/stdout", "/dev/stderr", "/dev/tty", "-"}


def _stdout_files_text(command: str) -> set:
    """Files that the stdout of a merge tool call is written to, read from the text (as in
    _stdout_lost_text: the tokens lose whether a digit is attached to `>`). Names are normalised."""
    pre = g._prepass(command).replace(">|", "> ")  # `>|` must not end the tail at its `|`
    files = set()
    for m in MERGE_TEXT_RE.finditer(pre):
        tail = re.split(r"\|\||&&|[|;\n]", pre[m.end():], maxsplit=1)[0]
        for r in STDOUT_FILE_RE.finditer(tail):
            word = r.group(1)
            if word[:1] in ("'", '"'):
                word = word[1:-1]
            if word not in NOT_A_FILE and not word.isdigit():
                files.add(os.path.normpath(word))
    return files


def _redirect_files(raw) -> set:
    """Redirect targets (`>`-like) of one simple command, normalised."""
    return {os.path.normpath(str(raw[k + 1])) for k, t in enumerate(raw[:-1])
            if g.is_redirect(t) and ">" in str(t) and not g.is_fd_dup(t, raw[k + 1])}


STATUS_VAR_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=\$\?$")


def _status_kept_next(item) -> bool:
    """`echo $?`, `echo "exit=$?"`, `printf '%s\\n' "$?"` or `rc=$?`: keeps the exit status of the command before it."""
    core, raw = item["core"], item["raw"]
    if not core:
        return len(raw) == 1 and bool(STATUS_VAR_RE.match(str(raw[0])))
    return g.prog_name(core) in ("echo", "printf") and any("$?" in str(a) for a in core[1:])


def _gate_on(item, files) -> bool:
    """A `grep` for MERGED that reads one of `files`."""
    core = item["core"]
    return _is_merged_gate(core) and bool(files & {os.path.normpath(str(a)) for a in _positionals(core)})


def _failing(core) -> bool:
    """`false`, `exit`, `exit N` with N > 0."""
    if not core:
        return False
    prog = str(core[0])
    if prog == "false":
        return True
    if prog != "exit":
        return False
    return len(core) == 1 or (str(core[1]).isdigit() and int(str(core[1])) > 0)


def _fallback_start(items) -> int:
    """Index of a trailing `|| false`, `|| exit N` or `|| { ...; false; }`, else len(items).
    After a MERGED grep such a fallback keeps a failing verdict as the call's failing status."""
    n = len(items)
    for i in range(n - 1, 0, -1):
        if items[i]["op"] != "or":
            continue
        rest = items[i:]
        if len(rest) == 1 and _failing(rest[0]["core"]):
            return i
        if str(rest[0]["raw"][0]) == "{" and [str(w) for w in rest[-1]["raw"]] == ["}"]:
            body = [it for it in rest if it["core"]]
            if body and _failing(body[-1]["core"]):
                return i
        return n
    return n


STATUS_FIX = ("end the command with `grep -q 'VERDICT: MERGED' <log>` (optionally `&& <cleanup>`, or "
              "`|| { cat <log>; false; }`), end it with the merge itself, or keep the status right after the merge: "
              "`tools/ship/merge N > <log>; echo \"exit=$?\"; cat <log>` or `...; rc=$?; cat <log>; exit $rc` "
              "(lesson: Gate on the merge verdict, not on the exit status of a background task)")
COMPOUND_WORDS = ("if", "then", "elif", "else", "while", "until", "do", "!")


def _status_kept(items, m, files, to_file) -> bool:
    """True when the exit status of the merge at items[m] (stdout to `files`) reaches the caller.
    `to_file`: every file a merge of the line writes its stdout to."""
    n = len(items)
    if m + 1 < n and items[m + 1]["op"] in ("seq", "or") and _status_kept_next(items[m + 1]):
        return True
    # The last list: the commands after the last `;`, newline, `||` or `&` (a trailing failing
    # fallback after a gate does not count); the call's status is theirs.
    end = _fallback_start(items)
    start = 0
    for i, it in enumerate(items[:end]):
        if it["op"] not in ("and", "pipe"):
            start = i
    if start <= m < end:
        return True
    if any(_gate_on(it, files) for it in items[start:end]):
        return True
    # Gated by `&&` (directly, or through a MERGED grep of its own file) into a later merge whose status is kept.
    j = m + 1
    if j < n and items[j]["op"] in ("seq", "and") and _gate_on(items[j], files):
        j += 1
    elif j >= n or items[j]["op"] != "and":
        return False
    while j < n and items[j]["op"] == "and":
        if is_merge_tool(items[j]["core"]):
            return _status_kept(items, j, _redirect_files(items[j]["raw"]) & to_file, to_file)
        j += 1
    return False


def merge_status_reason(items, m, files, to_file):
    """The merge at items[m] writes its stdout to `files`. Block when the call's exit status
    ends on a later command (`cat log`, `tail log`, ...) instead of the merge's verdict."""
    first = str(items[m]["raw"][0]) if items[m]["raw"] else ""
    if first in COMPOUND_WORDS:
        return None  # a compound command: its status is judged by the rest of the merge verdict rule
    if any(str(w) in ("-h", "--help") for w in items[m]["core"][1:]):
        return None
    if _status_kept(items, m, files, to_file):
        return None
    last = next((it for it in reversed(items) if it["core"]), items[-1])
    shown = " ".join(str(w) for w in (last["core"] or last["raw"]))[:80]
    target = sorted(files)[0]
    return (f"the merge tool's output goes to `{target}` and the command ends on `{shown}`, so the call's exit "
            f"status is that command's, not the merge tool's (a usage error or a REFUSED verdict looks like "
            f"success); {STATUS_FIX}")


def _stdout_lost(raw) -> bool:
    """stdout of a command sent to /dev/null or closed (`grep x > /dev/null`, `>/dev/null grep x`)."""
    return any(str(t) in ("/dev/null", "-") for t in g.stdout_targets(raw))


def _tail_kept(args) -> bool:
    k = 0
    while k < len(args):
        a = args[k]
        val = None
        if a in ("-n", "--lines", "-c", "--bytes"):
            val = args[k + 1] if k + 1 < len(args) else ""
            k += 1
        elif a.startswith(("--lines=", "--bytes=")):
            val = a.split("=", 1)[1]
        elif re.match(r"^-[nc].+", a):
            val = a[2:]
        elif re.fullmatch(r"-[0-9]+", a):
            val = a[1:]
        if val is not None:
            if val.startswith("+"):
                return True
            m = re.fullmatch(r"-?([0-9]+)[a-zA-Z]*", val)
            return not m or int(m.group(1)) >= 1
        k += 1
    return True


def _grep_pattern(args):
    """(pattern, fixed, ignore case, loses lines) of a grep-like command."""
    pattern, fixed, icase, loss = None, False, False, False
    k = 0
    while k < len(args):
        a = args[k]
        if a == "--":
            if pattern is None and k + 1 < len(args):
                pattern = args[k + 1]
            break
        if a.startswith("--"):
            name, eq, val = a.partition("=")
            if name in GREP_LOSS_LONG:
                loss = True
            elif name in ("--regexp",):
                pattern = val if eq else (args[k + 1] if k + 1 < len(args) else "")
                k += 0 if eq else 1
            elif name in ("--fixed-strings",):
                fixed = True
            elif name in ("--ignore-case",):
                icase = True
            k += 1
            continue
        if a.startswith("-") and len(a) > 1:
            letters = a[1:]
            for j, ch in enumerate(letters):
                if ch in GREP_LOSS_SHORT:
                    loss = True
                if ch == "F":
                    fixed = True
                if ch == "i":
                    icase = True
                if ch in "eABCmdf":
                    rest = letters[j + 1:]
                    if ch == "e":
                        pattern = rest or (args[k + 1] if k + 1 < len(args) else "")
                    if not rest:
                        k += 1
                    break
            k += 1
            continue
        if pattern is None:
            pattern = a
        k += 1
    return pattern, fixed, icase, loss


def _grep_keeps_all(args) -> bool:
    pattern, fixed, icase, loss = _grep_pattern(args)
    if loss or pattern is None:
        return False
    flags = re.IGNORECASE if icase else 0
    if fixed:
        hay = [s.lower() for s in VERDICT_SAMPLES] if icase else VERDICT_SAMPLES
        needle = pattern.lower() if icase else pattern
        return all(needle in s for s in hay)
    text = pattern.replace(r"\|", "|").replace(r"\(", "(").replace(r"\)", ")")
    try:
        rx = re.compile(text, flags)
    except re.error:
        return "VERDICT" in pattern
    return all(rx.search(s) for s in VERDICT_SAMPLES)


def _is_merged_gate(core) -> bool:
    """A grep that tests for a MERGED verdict (`grep -q 'VERDICT: MERGED' log`)."""
    if g.prog_name(core) not in GREP_PROGS:
        return False
    pattern, _fixed, _icase, _loss = _grep_pattern([str(a) for a in g._plain_args(core)])
    args = [str(a) for a in core[1:]]
    inverted = any(a == "--invert-match" or (a.startswith("-") and not a.startswith("--") and "v" in a)
                   for a in args)
    return bool(pattern) and "MERGED" in pattern.upper() and not inverted


def _consumer_loss(item):
    """Why a command reading the merge output drops the VERDICT line, else None."""
    core = item["core"]
    if _stdout_lost(item["raw"]):
        return "sends it to /dev/null"
    prog = g.prog_name(core)
    args = [str(a) for a in g._plain_args(core)]
    if prog in ("tee", "cat"):
        return None
    if prog == "tail":
        return None if _tail_kept(args) else "pipes it into `tail` with no line kept"
    if prog in GREP_PROGS:
        return None if _grep_keeps_all(args) else f"pipes it into `{' '.join([prog] + args)}`, which drops the VERDICT line"
    return f"pipes it into `{prog}`, which does not pass the VERDICT line through"


def _read_only(core) -> bool:
    if not core:
        return True  # assignments only (`rc=$?`) or a keyword
    if is_merge_tool(core):
        return True
    prog = g.prog_name(core)
    if prog in READ_ONLY:
        return True
    parts = g.git_parts(core)
    if parts and str(parts[0]) in GIT_READ:
        return True
    gh = g.gh_parts(core)
    return bool(gh) and (str(gh[0]), str(gh[1])) in GH_READ


def _pipefail_before(items, idx) -> bool:
    for it in items[:idx]:
        core = it["core"]
        if core and str(core[0]) in ("set", "setopt") and any("pipefail" in str(a).lower().replace("_", "")
                                                               for a in core[1:]):
            return True
    return False


def merge_verdict_reason(items, command):
    lost = _stdout_lost_text(command)
    to_file = _stdout_files_text(command)
    for item in items:  # a redirect in front of the tool too (`>log tools/ship/merge 5`)
        if is_merge_tool(item["core"]):
            to_file |= {os.path.normpath(str(t)) for t in g.stdout_targets(item["raw"]) if str(t) not in NOT_A_FILE}
    for m, item in enumerate(items):
        if not is_merge_tool(item["core"]):
            continue
        if lost or _stdout_lost(item["raw"]):
            return f"the merge tool's output goes to /dev/null, so its VERDICT line is lost; {MERGE_FIX}"
        k = m + 1
        piped = False
        saved = False  # a `tee <file>` earlier in the pipe keeps the verdict in the file
        last_gate = False
        while k < len(items) and items[k]["op"] == "pipe":
            core = items[k]["core"]
            last_gate = saved and _is_merged_gate(core)
            if not saved:
                loss = _consumer_loss(items[k])
                if loss:
                    return f"this command {loss} (the merge tool's output); {MERGE_FIX}"
            if g.prog_name(core) == "tee" and _positionals(core):
                saved = True
            piped = True
            k += 1
        # The pipe's status is its last command's: a final `grep -q 'VERDICT: MERGED'` after a tee is the gate.
        gated = not piped or last_gate or _pipefail_before(items, m)
        for it in items[k:]:
            op = it["op"]
            first = str(it["raw"][0]) if it["raw"] else ""
            if first == "then" or op in ("and", "pipe"):
                this_gated = gated
            else:
                this_gated = False
            if not this_gated and not _read_only(it["core"]):
                shown = " ".join(str(w) for w in it["core"])[:80]
                if op == "and" and piped:
                    why = (f"`{shown}` runs after `&&` behind a pipe, so it follows the exit status of the last "
                           "command of the pipe, not the merge tool's (no `set -o pipefail`)")
                else:
                    why = f"`{shown}` runs even when the merge tool refuses the PR"
                return f"{why}; {MERGE_FIX}"
            gated = True if _is_merged_gate(it["core"]) else this_gated
        files = _redirect_files(item["raw"]) & to_file
        if files:
            reason = merge_status_reason(items, m, files, to_file)
            if reason:
                return reason
    return None


# ---------------------------------------------------------------- main session cd into a lane worktree


def lane_cd_reason(payload, items, project, home):
    if g.is_subagent(payload):
        return None
    root = g.workspace_root(project)
    wt = g.wt_root(root)
    current = g.payload_cwd(payload)
    previous = current  # $OLDPWD for `cd -`
    dirs: list = []  # the pushd/popd stack
    stack: list = []  # subshell depth
    moved = None
    for it in items:
        while it["depth"] > len(stack):
            stack.append((current, previous, list(dirs)))
        while it["depth"] < len(stack):
            current, previous, dirs = stack.pop()
        core = it["core"]
        prog, args = g.cd_call(core)
        if prog == "cd" and [str(a) for a in args[:1]] == ["-"]:
            current, previous = previous, current
            continue
        if prog == "popd":
            if dirs:
                current, previous = dirs.pop(), current
            continue
        target = g.cd_target(core, home)
        if target is None:
            continue
        if prog == "pushd":
            dirs.append(current)
        current, previous = g.expand_path(target, current, project, home), current
        if not stack and g.is_under(current, wt):
            moved = (target, current)
    if stack:
        current = stack[0][0]
    if moved and g.is_under(current, wt):
        target, path = moved
        return (f"`cd {target}` leaves the main session's shell in a lane worktree ({path}); the shell keeps that "
                "folder for every later Bash call, and ship-guard then treats the main session as a lane and blocks "
                f"pushes and merges. Work there with absolute paths or `git -C {path}`, in a subshell "
                f"`( cd {path} && <command> )`, or end the line back at the root: `cd {path} && <command>; cd {root}` "
                "(lesson: Keep the main session out of lane worktrees)")
    return None


# ---------------------------------------------------------------- GH_TOKEN

TOKEN_VARS = ("GH_TOKEN", "GITHUB_TOKEN")
GIT_NET = {"push", "fetch", "pull", "ls-remote", "clone"}
GH_EXEMPT = {"", "auth", "help", "version", "completion", "config", "alias", "extension", "--version", "--help", "-h"}
GH_NO_OWNER = {"search", "status", "gist", "browse", "codespace", "org"}
OWNER_ENDPOINT_RE = re.compile(r"^(?:repos|orgs|users)/([^/]+)")


class TokenState:
    def __init__(self):
        self._set = None

    def names(self):
        """Token variables set for this call: the hook's environment, else the Bash tool's shell."""
        if self._set is None:
            names = [v for v in TOKEN_VARS if os.environ.get(v)]
            self._set = names or _probe_shell()
        return self._set


def _probe_shell():
    """Names of token variables the Bash tool's shell would export (zsh reads ~/.zshenv
    for every command). Only names are printed, never values."""
    shell = os.environ.get("CLAUDE_CODE_SHELL") or os.environ.get("SHELL") or ""
    if os.path.basename(shell) not in ("zsh", "bash"):
        return []
    script = "; ".join(f'[ -n "${{{v}:-}}" ] && echo {v}' for v in TOKEN_VARS) + "; true"
    try:
        proc = subprocess.run([shell, "-c", script], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return []
    return [line.strip() for line in proc.stdout.splitlines() if line.strip() in TOKEN_VARS]


def _unset_in_prefix(raw, core):
    """Token variables a command's own prefix drops: `env -u X`, `env -i`, `X=`."""
    out = set()
    prefix = [str(t) for t in raw[: len(raw) - len(core)]] if core else [str(t) for t in raw]
    for k, t in enumerate(prefix):
        for v in TOKEN_VARS:
            if t in (f"-u{v}", f"--unset={v}", f"{v}=") or (t in ("-u", "--unset") and k + 1 < len(prefix)
                                                            and prefix[k + 1] == v):
                out.add(v)
        if t in ("-i", "--ignore-environment", "-") and "env" in prefix[:k]:
            out.update(TOKEN_VARS)
    return out


def _unset_statement(core):
    """`unset GH_TOKEN`, `export -n GH_TOKEN`, `export GH_TOKEN=`, `GH_TOKEN=` alone."""
    if not core:
        return set()
    words = [str(w) for w in core]
    if words[0] == "unset":
        return {w for w in words[1:] if w in TOKEN_VARS}
    if words[0] == "export":
        if "-n" in words:
            return {w for w in words[1:] if w in TOKEN_VARS}
        return {w[:-1] for w in words[1:] if w.endswith("=") and w[:-1] in TOKEN_VARS}
    return set()


def _gh_owner(core, args):
    for k, w in enumerate(core):
        t = str(w)
        if t in ("-R", "--repo") and k + 1 < len(core):
            return str(core[k + 1]).split("/")[0]
        if t.startswith("--repo="):
            return t.split("=", 1)[1].split("/")[0]
        if t.startswith("-R") and len(t) > 2:
            return t[2:].split("/")[0]
    return None


def _targets_org(core, own, root, org, project, home):
    """'git' or 'gh' when a raw git or gh command talks to the workspace org on GitHub, else None.

    The workspace tools (merge, stack-merge, board export, ws) drop GH_TOKEN and GITHUB_TOKEN
    for their own gh and git calls (ecosys#172), so they are not checked here.
    """
    in_ws = g.is_under(own, root)
    parts = g.git_parts(core)
    if parts:
        if str(parts[0]) not in GIT_NET:
            return None
        urls = [str(a) for a in parts[1] if "://" in str(a) or str(a).startswith("git@")]
        if urls:
            return "git" if any(f"/{org}/" in u or f":{org}/" in u for u in urls) else None
        dirs = [g.expand_path(str(d), own, project, home) for d in parts[2]] or [own]
        return "git" if any(g.is_under(d, root) for d in dirs) else None
    gh = g.gh_parts(core)
    if gh:
        group = str(gh[0])
        if group in GH_EXEMPT:
            return None
        if group in GH_NO_OWNER:
            return None  # `gh search ...`, `gh status`: no repo or owner of the org
        owner = _gh_owner(core, gh[2])
        if owner is None and group == "api":
            endpoint = g.normalize_endpoint(str(g.gh_api_request(list(gh[2]))["endpoint"] or ""))
            m = OWNER_ENDPOINT_RE.match(endpoint)
            if not m and endpoint != "graphql":
                return None  # `gh api user`, `gh api rate_limit`: no owner named
            owner = m.group(1) if m else None
        if owner is None and group == "repo":
            pos = [str(a) for a in gh[2] if re.fullmatch(r"[\w.-]+/[\w.-]+", str(a))]
            owner = pos[0].split("/")[0] if pos else None
        if owner is not None:
            return "gh" if owner.lower() == org.lower() else None
        if any(str(a).startswith(f"{org}/") or str(a) == org for a in core[1:]):
            return "gh"
        return "gh" if in_ws else None
    return None


def _fixed(core, names):
    words = " ".join(shlex.quote(str(w)) if not g.is_dynamic(w) else str(w) for w in core)
    if len(words) > 120:
        words = words[:117] + "..."
    return " ".join(["env"] + [f"-u {v}" for v in names] + [words])


def gh_token_reason(command, cwd, project, home, tokens, unset=frozenset(), depth=0):
    if depth > 4:
        return None
    root = g.workspace_root(project)
    org, _repos = g.workspace_repos(project)
    items = g.top_items(command)
    owns = g.own_cwds(items, cwd, project, home)
    dropped = set(unset)
    for it, own in zip(items, owns):
        core = it["core"]
        dropped |= _unset_statement(core) if it["depth"] == 0 else set()
        local = dropped | _unset_in_prefix(it["raw"], core)
        kind = _targets_org(core, own, root, org, project, home) if core else None
        if kind:
            names = [v for v in tokens.names() if v not in local]
            if names:
                what = {"git": "git's gh credential helper", "gh": "gh"}[kind]
                return (f"{' and '.join(names)} is set in this session's environment and wins over the gh login "
                        f"for {what}: pushes and private-repo calls in the {org} org then fail with 403 "
                        f"(lesson: A session GH_TOKEN can override the gh login). Run it as `{_fixed(core, names)}`")
        for text in it["nested"]:
            reason = gh_token_reason(text, own, project, home, tokens, local, depth + 1)
            if reason:
                return reason
    return None


# ---------------------------------------------------------------- zsh word splitting

DQ_RE = re.compile(r'"(?:[^"\\]|\\.)*"')
FOR_RE = re.compile(r"(?:^|[;&|(\s])for\s+[A-Za-z_]\w*\s+in\s+([^;\n]*)")
SET_RE = re.compile(r"(?:^|[;&|(\s])set\s+--\s+([^;&|\n]*)")
LONE_VAR_RE = re.compile(r"^\$\{?([A-Za-z_]\w*)\}?$")
MODIFIER_RE = re.compile(r"\$([A-Za-z_]\w*):([aAcehlpPqQrsStux&g][\w./-]*)")


def _shell_is_zsh() -> bool:
    shell = os.environ.get("CLAUDE_CODE_SHELL") or os.environ.get("SHELL") or ""
    return os.path.basename(shell) == "zsh"


def zsh_split_reason(command):
    if not _shell_is_zsh():
        return None
    pre = g._prepass(command)
    if re.search(r"(?i)sh_?word_?split", pre):
        return None
    m = MODIFIER_RE.search(pre)
    if m:
        return (f"zsh reads `${m.group(1)}:{m.group(2)}` as `${m.group(1)}` with the history modifier "
                f"`:{m.group(2)[0]}`; write `${{{m.group(1)}}}:{m.group(2)}` (lesson: zsh does not split a variable "
                "into words)")
    bare = DQ_RE.sub('""', pre)
    for rx, what in ((FOR_RE, "for ... in"), (SET_RE, "set --")):
        for m in rx.finditer(bare):
            for word in m.group(1).split():
                v = LONE_VAR_RE.match(word)
                if v and not re.search(rf"\b{re.escape(v.group(1))}=\(", pre):
                    return (f"zsh does not split an unquoted variable into words, so `{what} {word}` sees one word; "
                            f"use `${{={v.group(1)}}}`, `name:value` pairs split with `${{s%%:*}}` and "
                            "`${s#*:}`, or run the loop under `bash -c` (lessons: zsh does not split a variable "
                            "into words; Split loop pairs explicitly in zsh)")
    return None


# ---------------------------------------------------------------- pgrep -f, flock, watchers


def _has_full_flag(core) -> bool:
    for w in core[1:]:
        t = str(w)
        if t == "--full":
            return True
        if re.fullmatch(r"-[A-Za-z]+", t) and "f" in t[1:] and not t[1:].isupper():
            return True
    return False


def pgrep_reason(infos):
    for info in infos:
        core = info["core"]
        prog = g.prog_name(core)
        if prog in ("pgrep", "pkill") and _has_full_flag(core):
            pats = [str(w) for w in g._plain_args(core) if not str(w).startswith("-")]
            if pats and all(re.search(r"\[[^\]]+\]", p) for p in pats):
                continue  # `pgrep -f '[r]ender'` does not match its own command line
            return (f"`{prog} -f` matches its own command line: this call runs in a shell whose command line holds "
                    f"the pattern, so the {prog} sees itself (a wait loop never ends; pkill kills the call's own "
                    "shell). Use the PID (`$!`, a pid file), a marker file (`grep -q '^EXIT' log`), or the bracket "
                    "trick `pgrep -f '[r]ender'` (lessons: Kill a test process by PID; Wait on a detached render "
                    "with a marker file, never pgrep -f)")
    return None


FLOCK_WORD_RE = re.compile(r"(?<![\w./-])flock(?![\w.-])")


def flock_reason(infos):
    for info in infos:
        wrappers = info["wrappers"]
        if "flock" not in wrappers:
            continue
        nested = wrappers.count("flock") >= 2
        if not nested:
            start = [str(t) for t in info["raw"]].index("flock") if "flock" in [str(t) for t in info["raw"]] else 0
            nested = any(FLOCK_WORD_RE.search(str(t)) for t in info["raw"][start + 1:])
        if nested:
            return ("nested flock: the outer lock stays held while the inner flock waits, which blocks every other "
                    "job that needs it, and stopping only the outer flock leaves the inner one holding the lock. "
                    "Take one lock per command and chain batches instead (lesson: Never nest two flock calls)")
    return None


def watcher_reason(payload, command, infos):
    background = bool((payload.get("tool_input") or {}).get("run_in_background")) or g.ends_in_background(command)
    if not background:
        return None
    loop = any(info["raw"] and str(info["raw"][0]) in ("while", "until") for info in infos)
    sleeps = any(g.prog_name(info["core"]) == "sleep" for info in infos)
    if not (loop and sleeps):
        return None
    if any("timeout" in info["wrappers"] or g.prog_name(info["core"]) == "timeout" for info in infos):
        return None
    return ("a background watcher loop without `timeout` keeps running after its job is gone (the marker never "
            "comes). Wrap it: `timeout 3h bash -c 'until grep -q ^EXIT log; do sleep 5; done'` (lesson: Background "
            "watchers need a timeout)")


# ---------------------------------------------------------------- jobs-check output cut by a pipe

JOBS_CUTTERS = {"head", "tail"} | GREP_PROGS
JOBS_EXEMPT = {"-h", "--help", "--lookup", "--dropped"}  # help, search and list modes, not the sectioned report
JUST_VALUE_OPTS = {"-f", "--justfile", "-d", "--working-directory", "--dotenv-filename", "--dotenv-path", "-E",
                   "--shell", "--shell-arg", "--color", "--command-color", "--chooser", "--list-heading",
                   "--list-prefix", "--timestamp-format"}
PY_VALUE_OPTS = {"-X", "-W", "--check-hash-based-pycs"}


def _is_jobs_check_path(word: str) -> bool:
    w = word.rstrip("/")
    return (os.path.basename(w) == "check" and os.path.basename(os.path.dirname(w)) == "jobs"
            and os.path.basename(os.path.dirname(os.path.dirname(w))) == "tools")


def _first_operand(words, value_opts, two_value=frozenset(), stop=frozenset()):
    """Index of the first word that is not an option or an option's value, else None.
    An option in `stop` (`python3 -c`, `-m`) means no script follows."""
    k = 0
    while k < len(words):
        w = words[k]
        if w == "--":
            return k + 1 if k + 1 < len(words) else None
        if not w.startswith("-") or w == "-":
            return k
        if w in stop:
            return None
        if w in two_value:
            k += 3
        elif w in value_opts:
            k += 2
        else:
            k += 1
    return None


def _jobs_check_run(core):
    """(label, arguments) of a jobs-check run (`just jobs-check ...`, `tools/jobs/check ...`,
    `python3 tools/jobs/check ...`, behind `mise exec --`), else None."""
    words = [str(w) for w in core]
    if not words:
        return None
    first = os.path.basename(words[0])
    if first == "mise" and len(words) > 1 and words[1] in ("exec", "x") and "--" in words:
        return _jobs_check_run(words[words.index("--") + 1:])
    if first == "just":
        i = _first_operand(words[1:], JUST_VALUE_OPTS, two_value={"--set"})
        if i is not None and words[1 + i] == "jobs-check":
            return "just jobs-check", words[2 + i:]
        return None
    if _is_jobs_check_path(words[0]):
        return words[0], words[1:]
    if g.INTERPRETER_RE.match(first):
        i = _first_operand(words[1:], PY_VALUE_OPTS, stop={"-c", "-m"})
        if i is not None and _is_jobs_check_path(words[1 + i]):
            return words[1 + i], words[2 + i:]
    return None


def _exempt_mode(args) -> bool:
    return any(a.split("=", 1)[0] in JOBS_EXEMPT for a in args)


def jobs_cut_reason(infos):
    """`just jobs-check | head`, `tools/jobs/check | tail -n 5`, `... | sort | grep x`: the
    report is cut before it is read, so rows of a section go missing (lesson: Read a check's
    whole section before reporting it)."""
    producer = None
    for info in infos:
        core = info["core"]
        if producer is not None and info["piped"]:
            prog = g.prog_name(core)
            if prog in JOBS_CUTTERS:
                return (f"`{producer} | {prog}` cuts the jobs-check report, so rows of a section go missing from "
                        "what you read and report. Print one whole section instead: `just jobs-check --section "
                        "<closures|followups|prep|delivery|next|stages>` (or `--validate-only`), and read it to "
                        "its end (lesson: Read a check's whole section before reporting it)")
            continue
        producer = None
        run = _jobs_check_run(core) if core else None
        if run is not None and not _exempt_mode(run[1]):
            producer = run[0]
    return None


# ---------------------------------------------------------------- raw youtube-upload dispatch

YT_WORKFLOW = "youtube-upload"
WORKFLOW_RUN_VALUE_OPTS = {"-r", "--ref", "-f", "--raw-field", "-F", "--field", "-R", "--repo", "--hostname"}
YT_DISPATCH_API_RE = re.compile(r"actions/workflows/youtube-upload(?:\.ya?ml)?/dispatches(?:[/?]|$)", re.I)
YT_HELPER = ("from projects/lab-to-prod run `uv run --with-requirements tools/requirements.txt python -m "
             "publish.youtube_dispatch --tag <tag> --live --go` (without `--go` it only runs the checks and prints "
             "the command)")


def _is_yt_workflow(word) -> bool:
    name = os.path.basename(str(word).rstrip("/")).lower()
    for ext in (".yml", ".yaml"):
        if name.endswith(ext):
            name = name[: -len(ext)]
    return name == YT_WORKFLOW


def _workflow_operand(args):
    """The workflow named by `gh workflow run [flags] <workflow> [flags]`, else None."""
    k = 0
    while k < len(args):
        w = str(args[k])
        if w == "--":
            return args[k + 1] if k + 1 < len(args) else None
        if w.startswith("-") and w != "-":
            k += 2 if w in WORKFLOW_RUN_VALUE_OPTS else 1
            continue
        return args[k]
    return None


def yt_dispatch_reason(infos):
    """`gh workflow run youtube-upload[.yml]` (any flag order, `-R` before or after) or a REST dispatch of it: the
    raw dispatch skips the checks of lab-to-prod's helper, so a second pending run cancels the first in the
    concurrency group (lessons: Dispatch one run at a time in a concurrency group; Dispatch youtube-upload runs one
    at a time)."""
    for info in infos:
        core = info["core"]
        parts = g.gh_parts(core) if core else None
        if not parts:
            continue
        group, sub, args = parts
        if any(str(a) in ("-h", "--help") for a in args):
            continue
        if group == "workflow" and sub == "run":
            wf = _workflow_operand(args)
            hit = wf is not None and _is_yt_workflow(wf)
        elif group == "api":
            endpoint = g.gh_api_request(args)["endpoint"]
            hit = endpoint is not None and bool(YT_DISPATCH_API_RE.search(str(endpoint)))
        else:
            hit = False
        if hit:
            return ("a raw dispatch of the youtube-upload workflow skips the safety checks: the workflow's concurrency "
                    "group keeps one pending run, so a second dispatch cancels the queued one, and the channel's "
                    "daily upload limit is not counted. Dispatch only through lab-to-prod's helper "
                    f"publish/youtube_dispatch.py: {YT_HELPER}; it refuses while a run is queued or in progress and "
                    "when the day's uploads plus the batch pass the limit, then watches the run to its end (lessons: "
                    "Dispatch one run at a time in a concurrency group; Dispatch youtube-upload runs one at a time)")
    return None


# ---------------------------------------------------------------- scratch names and rm

STDLIB = set(getattr(sys, "stdlib_module_names", ())) | {
    "json", "html", "types", "string", "random", "email", "numbers", "code", "test", "select", "token", "site",
    "typing", "abc", "copy", "csv", "re", "io", "os", "sys", "time", "math", "enum", "inspect", "logging",
}
SCRATCH_RE = re.compile(r"^/tmp/claude-[^/]+/(?:.*/)?scratchpad(?:/.*)?$")
SCRATCHPAD_ROOT_RE = re.compile(r"^/tmp/claude-[^/]+(?:/[^/]+)*?/scratchpad$")
PENDING_RE = re.compile(r"^(?:lessons-pending\.md|VIEC-HOM-NAY.*\.md|checklist.*\.md|drafts\.md)$")


def _stdlib_shadow(path, own, project):
    name = os.path.basename(path)
    stem, ext = os.path.splitext(name)
    if ext != ".py" or stem.startswith("_") or stem not in STDLIB:
        return None
    if os.path.exists(path):
        return None
    folder = os.path.dirname(path)
    root = g.workspace_root(project)
    tmp_session = os.path.join(root, ".tmp-session")
    if os.path.normpath(folder) == os.path.normpath(own):
        hit = True
    elif g.is_under(folder, root):
        hit = g.is_under(folder, tmp_session) and not g.is_under(folder, g.wt_root(root))
    else:
        hit = bool(SCRATCH_RE.match(path)) or os.path.normpath(folder) == "/tmp"
    if hit:
        return (f"{path} is named after the standard module `{stem}`; Python then imports it instead of the real "
                f"module (a circular import or a wrong function). Name it after its job, for example "
                f"`render_{stem}.py`, and run scratch scripts with `python3 -I` (lesson: Name scratch scripts after "
                "their job, never after a standard module)")
    return None


def _positionals(core):
    out = []
    after = False
    for w in g._plain_args(core):
        t = str(w)
        if not after and t == "--":
            after = True
            continue
        if not after and t.startswith("-") and t != "-":
            continue
        out.append(w)
    return out


def _recursive_rm(core) -> bool:
    for w in core[1:]:
        t = str(w)
        if t == "--":
            break
        if t in ("--recursive",) or (re.fullmatch(r"-[A-Za-z]+", t) and ("r" in t or "R" in t)):
            return True
    return False


def _rm_reason(path, recursive, tmp_session, wt):
    norm = os.path.normpath(path)
    if g.has_glob(norm):
        parent = os.path.dirname(norm)
        if recursive and g.has_glob(os.path.basename(norm)) and not g.has_glob(parent) and (
                parent in (tmp_session, wt) or SCRATCHPAD_ROOT_RE.match(parent)):
            return f"`rm -r {path}` removes everything in {parent}"
        if recursive and g.glob_ancestor(norm, tmp_session):
            return f"`rm -r {path}` can match {tmp_session} or a folder above it"
        return None
    if recursive and (g.is_under(tmp_session, norm) or norm == wt):
        return f"`rm -r {path}` removes {norm}, which holds the day's list, pending lessons and lane worktrees"
    if recursive and (SCRATCHPAD_ROOT_RE.match(norm) or re.fullmatch(r"/tmp/claude-[^/]+", norm)):
        return f"`rm -r {path}` removes the session scratchpad {norm}, which the session still uses"
    return None


def file_reasons(payload, infos, project, home):
    """(block reason, notes) for Bash writes and removes."""
    cwd = g.payload_cwd(payload)
    owns = g.own_cwds(infos, cwd, project, home)
    root = g.workspace_root(project)
    tmp_session = os.path.join(root, ".tmp-session")
    wt = g.wt_root(root)
    notes = []
    for info, own in zip(infos, owns):
        core = info["core"]
        for target in g.write_targets(info):
            if g.is_dynamic(target):
                continue
            path = g.expand_path(str(target), own, project, home)
            reason = _stdlib_shadow(path, own, project)
            if reason:
                return reason, notes
        if g.prog_name(core) not in ("rm", "rmdir"):
            continue
        recursive = g.prog_name(core) == "rm" and _recursive_rm(core)
        for word in _positionals(core):
            if g.is_dynamic(word) and not g.has_glob(str(word)):
                continue
            path = g.expand_path(str(word), own, project, home)
            reason = _rm_reason(path, recursive, tmp_session, wt)
            if reason:
                return (f"{reason}. Remove single files, or a lane worktree with `git worktree remove`; archive "
                        "session files with `mv` (lesson: Read a scratch file before deleting it)"), notes
            if os.path.dirname(path) == tmp_session and PENDING_RE.match(os.path.basename(path)):
                notes.append(f"`rm {word}` deletes a session scratch file: `cat` it first and move every entry, "
                             "an earlier session may have left lines there (lesson: Read a scratch file before "
                             "deleting it)")
    return None, notes


# ---------------------------------------------------------------- entry


def check_write(payload, project):
    ti = payload.get("tool_input") or {}
    path = ti.get("file_path")
    if not isinstance(path, str) or not path:
        return None, []
    cwd = g.payload_cwd(payload)
    return _stdlib_shadow(g.expand_path(path, cwd, project), cwd, project), []


def check_bash(payload, project, home):
    command = (payload.get("tool_input") or {}).get("command") or ""
    if not command.strip():
        return None, []
    cwd = g.payload_cwd(payload)
    items = g.top_items(command)
    infos = g.command_infos(command)
    for reason in (merge_verdict_reason(items, command), lane_cd_reason(payload, items, project, home),
                   gh_token_reason(command, cwd, project, home, TokenState()), zsh_split_reason(command),
                   pgrep_reason(infos), flock_reason(infos), watcher_reason(payload, command, infos),
                   jobs_cut_reason(infos), yt_dispatch_reason(infos)):
        if reason:
            return reason, []
    reason, notes = file_reasons(payload, infos, project, home)
    if reason:
        return reason, notes
    return None, notes


def check(payload):
    tool = payload.get("tool_name")
    project = g.project_dir(payload)
    if tool == "Write":
        return check_write(payload, project)
    if tool == "Bash":
        return check_bash(payload, project, g.home_dir())
    return None, []


if __name__ == "__main__":
    g.run_open_guard(NAME, check)
