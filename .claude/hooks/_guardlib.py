"""Shared helpers for the PreToolUse guard hooks (spec §9.7).

The hooks read one JSON payload from stdin. They block a tool call by
printing a reason to stderr and exiting 2. They allow it by exiting 0.

These hooks are guardrails against agent mistakes, not a sandbox. See
README.md "Limits" for what a text guard cannot see.

Design rules:
- Fail closed. If the payload cannot be parsed, or a hook crashes, the
  call is blocked with a clear message.
- A pre-pass normalises the shell text before shlex sees it:
  * comments (`#` at the start of a word, outside quotes) are dropped up
    to the end of the line, so an apostrophe in a comment cannot open a
    quote that hides the next lines;
  * here-document bodies are cut out, so text in a commit message or a
    file written with `cat > f <<'E'` is not read as commands. A body
    read by a shell (`bash <<X`, `cat <<X | sh`) is still parsed as
    commands; a body read by an interpreter (`python3 <<X`) is returned
    by code_bodies() for path scanning;
  * command substitution `$(...)`, backticks, arithmetic `$((...))` /
    `((...))` and process substitution `<(...)` stay one word, so
    `<<` inside arithmetic is never a here-document and a substitution
    in the middle of a word does not split it;
  * characters that only quoting makes literal (`$`, backtick, glob and
    brace characters) are marked, so each Word knows whether the shell
    would expand it (Word.expands, Word.globs);
  * ANSI-C strings `$'\\x67it'` are decoded.
- Assignments made earlier on the same line (`G=git; $G push`), `$IFS`,
  `${X:-default}` and empty positional parameters are resolved, and the
  resolved text is checked as well as the original.
- The text is split into simple commands on ; && || | & ( ) and
  newlines. The redirects of each command are moved to its end
  (`>f git 2>g commit` is read as `git commit >f 2>g`, ecosys#224). Wrappers (env, sudo, timeout, nice, ionice, stdbuf, time,
  flock, xargs, ...) are stripped, and nested shell text is walked as
  commands: bash -c, eval, env -S, script -c, su -c, watch, fish -c,
  find -exec, git submodule foreach / rebase -x / bisect run, `!` git
  aliases, git options that take a command (grep -O, difftool -x,
  filter-branch filters, --upload-pack, ...), environment variables that
  hold a command (GIT_PAGER, GIT_EDITOR, EDITOR, PAGER, GIT_SSH_COMMAND,
  LESSOPEN, ...), here-strings fed to a shell or to `source /dev/stdin`,
  literal text piped into a shell, `sh -c SCRIPT arg0 arg1` with $0..$9
  filled in, aliases defined on the same line and command substitution.
- Work is limited: text nested deeper than MAX_DEPTH, or more than MAX_TEXTS
  texts or MAX_WORK characters, raises WalkLimit. Every guard, also one that
  fails open on a bug, blocks on it (TOO_COMPLEX, ecosys#216).
- Paths: expand_path() normalises `//`, /proc/<pid>/root and
  /proc/<pid>/cwd, and `~+`. write_paths() resolves a write target whose
  folder starts with an expansion, or returns no path when that folder is
  unknown (ecosys#195). track_cwds() gives each command the folders
  it may run in (literal cd/pushd earlier on the line); line_symlinks()
  and path_aliases() follow `ln -s` links made earlier on the line.
"""

from __future__ import annotations

import fnmatch
import json
import os
import posixpath
import re
import shlex
import subprocess
import sys
from urllib.parse import unquote

WT_REL = os.path.join(".tmp-session", "wt")

SEPARATORS = {";", "&&", "||", "|", "&", "|&", ";;", "(", ")", "$", "`"}
REDIRECT_RE = re.compile(r"^[0-9]*[<>&]+[|]?$")
GLOB_CHARS = set("*?[")
ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
VAR_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")

# Words that only introduce the real command.
SHELL_KEYWORDS = {"{", "}", "!", "then", "do", "else", "elif", "if", "while", "until", "coproc"}
SHELLS = {"bash", "sh", "zsh", "dash", "ksh", "mksh", "ash", "yash", "posh", "fish", "csh", "tcsh"}
# Tools whose command word or subcommand must be literal in a lane.
TOOLS = {"git", "gh", "sops", "age", "rage"}
# Programs that run a here-document body as code (not shell).
INTERPRETER_RE = re.compile(r"^(python[0-9.]*|pypy[0-9.]*|node|nodejs|deno|bun|perl|ruby|php|lua|Rscript|osascript)$")

# Limits of one walk. The largest of 41,641 real Bash commands (measured 2026-12-25)
# nested 4 deep and walked 25 texts and 94,000 characters.
MAX_DEPTH = 12
MAX_TEXTS = 2_000
MAX_WORK = 5_000_000


class WalkLimit(Exception):
    """The command is too deeply nested or grows too much for the guards to read."""


# Errors that mean "this command cannot be read", not "the hook has a bug": always block.
TOO_COMPLEX = (WalkLimit, RecursionError, MemoryError)
TOO_COMPLEX_HOW = ("the command nests or repeats shell text too much for the guard to read, so it is blocked; "
                   "split it into smaller commands")
_spent = {"texts": 0, "work": 0}


def _start_work() -> None:
    """A new top-level text is read: its limits start at zero."""
    _spent.update(texts=0, work=0)


def _spend(work: int, texts: int = 0) -> None:
    _spent["work"] += work
    _spent["texts"] += texts
    if _spent["work"] > MAX_WORK or _spent["texts"] > MAX_TEXTS:
        raise WalkLimit("too much nested shell text")


# Wrappers: name -> (short options with a value, long options with a value,
# short options whose value is shell text, long options whose value is shell
# text, positional words before the command, mode). Mode "core": the command
# follows; "none": no command follows (only the option text runs); "join":
# the rest is joined with spaces and run by sh -c (watch).
WRAPPERS = {
    "command": ("", set(), "", set(), 0, "core"),
    "builtin": ("", set(), "", set(), 0, "core"),
    "nohup": ("", set(), "", set(), 0, "core"),
    "setsid": ("", set(), "", set(), 0, "core"),
    "unbuffer": ("", set(), "", set(), 0, "core"),
    "chronic": ("", set(), "", set(), 0, "core"),
    "busybox": ("", set(), "", set(), 0, "core"),
    "exec": ("a", set(), "", set(), 0, "core"),
    "stdbuf": ("ioe", {"--input", "--output", "--error"}, "", set(), 0, "core"),
    "nice": ("n", {"--adjustment"}, "", set(), 0, "core"),
    "ionice": ("cnpPu", {"--class", "--classdata", "--pid", "--pgid", "--uid"}, "", set(), 0, "core"),
    "time": ("fo", {"--format", "--output"}, "", set(), 0, "core"),
    "timeout": ("ks", {"--kill-after", "--signal"}, "", set(), 1, "core"),
    "sudo": ("ugpChDrtUT", {"--user", "--group", "--host", "--prompt", "--close-from", "--chdir", "--role",
                             "--type", "--other-user", "--command-timeout"}, "", set(), 0, "core"),
    "doas": ("uC", set(), "", set(), 0, "core"),
    "xargs": ("nILPdsEa", {"--max-args", "--max-procs", "--delimiter", "--arg-file", "--max-lines", "--max-chars",
                           "--process-slot-var"}, "", set(), 0, "core"),
    "flock": ("wE", {"--wait", "--timeout", "--conflict-exit-code"}, "c", {"--command"}, 1, "core"),
    "chroot": ("", {"--userspec", "--groups"}, "", set(), 1, "core"),
    "script": ("EIOBTm", {"--echo", "--log-in", "--log-out", "--log-io", "--log-timing", "--logging-format"},
               "c", {"--command"}, 0, "none"),
    "su": ("gGsw", {"--group", "--supp-group", "--shell", "--whitelist-environment"}, "c", {"--command"}, 0, "none"),
    "runuser": ("gGsuw", {"--group", "--supp-group", "--shell", "--user", "--whitelist-environment"}, "c",
                {"--command"}, 0, "none"),
    "watch": ("nq", {"--interval", "--equexit"}, "", set(), 0, "join"),
    "taskset": ("", set(), "", set(), 1, "core"),
    "env": ("uC", {"--unset", "--chdir"}, "S", {"--split-string"}, 0, "core"),
}

# ---------------------------------------------------------------- payload


def read_payload(stream=None) -> dict:
    """Return the hook payload. Exit 2 if stdin is not a JSON object."""
    stream = stream if stream is not None else sys.stdin
    raw = stream.read()
    try:
        data = json.loads(raw)
    except ValueError:
        block("guard: hook payload is not valid JSON; blocking to be safe")
    if not isinstance(data, dict):
        block("guard: hook payload is not a JSON object; blocking to be safe")
    return data


def block(reason: str) -> None:
    """Print the reason to stderr and exit 2 (Claude Code blocks the call)."""
    sys.stderr.write(reason.rstrip() + "\n")
    sys.exit(2)


def run_guard(name: str, check) -> None:
    """Run check(payload) -> reason|None. Block on a reason or on a crash."""
    try:
        payload = read_payload()
        reason = check(payload)
    except SystemExit:
        raise
    except TOO_COMPLEX:
        block(f"{name}: {TOO_COMPLEX_HOW}")
    except Exception as exc:  # fail closed on bugs
        block(f"{name}: guard error ({type(exc).__name__}: {exc}); blocking to be safe")
    if reason:
        block(f"{name}: {reason}")
    sys.exit(0)


def home_dir() -> str:
    return os.path.normpath(os.environ.get("HOME") or os.path.expanduser("~"))


def project_dir(payload: dict) -> str:
    """CLAUDE_PROJECT_DIR, else the payload cwd with any wt/<lane> tail cut off."""
    env = os.environ.get("CLAUDE_PROJECT_DIR")
    if env:
        return os.path.normpath(env)
    cwd = os.path.normpath(payload.get("cwd") or os.getcwd())
    marker = os.sep + WT_REL
    idx = cwd.find(marker + os.sep)
    if idx < 0 and cwd.endswith(marker):
        idx = len(cwd) - len(marker)
    return cwd[:idx] if idx > 0 else cwd


def payload_cwd(payload: dict) -> str:
    return os.path.normpath(payload.get("cwd") or os.getcwd())


def wt_root(project: str) -> str:
    return os.path.normpath(os.path.join(project, WT_REL))


def is_under(path: str, root: str) -> bool:
    """True when path equals root or lies below it (lexical, after normpath)."""
    path = os.path.normpath(path)
    root = os.path.normpath(root)
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)


def is_subagent(payload: dict) -> bool:
    """Subagent payloads carry agent_id; main-session payloads do not."""
    return bool(payload.get("agent_id"))


# ---------------------------------------------------------------- paths


def expand_vars(text: str, env: dict) -> str:
    def repl(m):
        name = m.group(1) or m.group(2)
        return env[name] if name in env else m.group(0)

    return VAR_RE.sub(repl, text)


_PROC_ROOT_RE = re.compile(r"^/proc/(?:self|thread-self|[0-9]+)/root(?=/|$)")
_PROC_CWD_RE = re.compile(r"^/proc/(?:self|thread-self|[0-9]+)/cwd(?=/|$)")


def normalize_abs(path: str, cwd: str) -> str:
    """normpath, then the aliases the kernel resolves for the same file:
    a leading `//` is `/`, `/proc/<pid>/root/x` is `/x` and
    `/proc/<pid>/cwd/x` is `<cwd>/x`."""
    path = os.path.normpath(path)
    for _ in range(8):
        before = path
        if path.startswith("//"):
            path = "/" + path.lstrip("/")
        path = _PROC_ROOT_RE.sub("", path) or "/"
        m = _PROC_CWD_RE.match(path)
        if m:
            path = cwd + path[m.end():]
        path = os.path.normpath(path)
        if path == before:
            break
    return path


def expand_path(token: str, cwd: str, project: str, home: str | None = None) -> str:
    """Expand ~, ~+, ~-, $HOME, $CLAUDE_PROJECT_DIR and $PWD; make absolute;
    normpath and normalize_abs."""
    home = home or home_dir()
    env = {"HOME": home, "CLAUDE_PROJECT_DIR": project, "PWD": cwd}
    text = expand_vars(token, env)
    if text == "~" or text.startswith("~/"):
        text = home + text[1:]
    elif text[:2] in ("~+", "~-") and (len(text) == 2 or text[2] == "/"):
        # ~+ is $PWD; ~- is $OLDPWD, which the caller's cwd list stands for.
        text = cwd + text[2:]
    elif text.startswith("~"):
        text = os.path.expanduser(text)
    if not os.path.isabs(text):
        text = os.path.join(cwd, text)
    return normalize_abs(text, cwd)


# Leading expansions of a write target that the guard can resolve.
_KNOWN_LEAD_RE = re.compile(
    r"^\$(?:\{(?:HOME|CLAUDE_PROJECT_DIR|PWD)\}|(?:HOME|CLAUDE_PROJECT_DIR|PWD)(?![A-Za-z0-9_]))")
_PWD_SUBST_RE = re.compile(r"^(?:\$\(\s*pwd(?:\s+-[LP])?\s*\)|`\s*pwd(?:\s+-[LP])?\s*`)")
_TOPLEVEL_SUBST_RE = re.compile(
    r"^(?:\$\(\s*git\s+rev-parse\s+--show-toplevel\s*\)|`\s*git\s+rev-parse\s+--show-toplevel\s*`)")
_LEAD_VAR_RE = re.compile(r"^\$(?:\{([A-Za-z_][A-Za-z0-9_]*)\}|([A-Za-z_][A-Za-z0-9_]*))")


def _leads_with_expansion(word) -> bool:
    """True when the shell expands the first character of the word
    (a quoted `$` is literal; plain text is taken as unquoted)."""
    if isinstance(word, Word):
        return word.ph[:1] in ("$", "`")
    return str(word)[:1] in ("$", "`")


def write_paths(word, cwd: str, project: str, home: str | None = None, env: dict | None = None,
                _depth: int = 0) -> list[str]:
    """Absolute paths a Bash write target can name; [] when its folder is unknown.

    expand_path() resolves ~, $HOME, $CLAUDE_PROJECT_DIR and $PWD. Here a
    leading $(pwd) is the cwd, a leading $(git rev-parse --show-toplevel)
    the cwd's repo root, and a leading variable found in `env` (the
    command_infos() info["env"]: same-line assignments and loop variables)
    its value, each loop word in turn. Any other leading expansion ($TMPDIR,
    a variable set outside the line, $(mktemp)) can be any absolute path, so
    the folder is unknown and the target is not guessed as relative to the
    cwd (ecosys#195). A target with a literal folder (docs/$NAME.md) keeps
    that folder and is resolved as usual.
    """
    home = home or home_dir()
    text = str(word)
    if not _leads_with_expansion(word) or _KNOWN_LEAD_RE.match(text):
        return [expand_path(text, cwd, project, home)]
    m = _PWD_SUBST_RE.match(text)
    if m:
        return [expand_path(cwd + text[m.end():], cwd, project, home)]
    m = _TOPLEVEL_SUBST_RE.match(text)
    if m:
        return [expand_path((git_repo_root(cwd) or cwd) + text[m.end():], cwd, project, home)]
    m = _LEAD_VAR_RE.match(text)
    known = (env or {}).get(m.group(1) or m.group(2)) if m else None
    if known is None or _depth >= 4:
        return []
    value, _literal, substitutable = known
    if substitutable:
        values = [value]
    else:  # a loop variable: each word of the list
        try:
            values = shlex.split(value)
        except ValueError:
            values = value.split()
    out: list[str] = []
    for val in values[:16]:
        for path in write_paths(val + text[m.end():], cwd, project, home, env, _depth + 1):
            if path not in out:
                out.append(path)
    return out


def glob_reaches(pattern: str, root: str) -> bool:
    """True when the absolute glob `pattern` can match root or a path below it.

    Compares component by component, so `*` never crosses a `/`.
    """
    pat = pattern.rstrip(os.sep).split(os.sep)
    parts = root.rstrip(os.sep).split(os.sep)
    if len(pat) < len(parts):
        return False
    return all(fnmatch.fnmatchcase(r, p) for r, p in zip(parts, pat))


def glob_ancestor(pattern: str, root: str) -> bool:
    """True when `pattern` (absolute, maybe a glob) can be root or a folder above it."""
    if not has_glob(pattern):
        return is_under(root, pattern)
    pat = pattern.rstrip(os.sep).split(os.sep) or [""]
    parts = root.rstrip(os.sep).split(os.sep)
    if len(pat) > len(parts):
        return False
    return all(fnmatch.fnmatchcase(r, p) for r, p in zip(parts, pat))


# ---------------------------------------------------------------- cd and ln on the same line


def _plain_args(cmd):
    """Arguments of a stripped command without its redirects."""
    return plain_words(cmd)[1:]


def _literal_path_word(word) -> bool:
    """A word the guard can turn into a path: no expansion other than
    $HOME, $CLAUDE_PROJECT_DIR and $PWD (globs are kept as patterns)."""
    if not isinstance(word, Word) or not word.expands:
        return True
    if word.spans:
        return False
    rest = re.sub(r"\$\{?(HOME|CLAUDE_PROJECT_DIR|PWD)\}?", "", str(word))
    return "$" not in rest and "`" not in rest


def cd_call(cmd):
    """(name, args) of a cd, chdir, pushd or popd without its redirects, else ("", [])."""
    words = plain_words(cmd)
    name = os.path.basename(str(words[0])) if words else ""
    return (name, words[1:]) if name in ("cd", "chdir", "pushd", "popd") else ("", [])


def digit_folder(cmd):
    """The number of `cd 12>f`, else None. bash reads it as a file descriptor (so `cd` goes to
    `$HOME`); zsh knows only one-digit descriptors and enters the folder `12`."""
    name, args = cd_call(cmd)
    if not name or args:
        return None
    return next((str(w) for w in cmd if is_fd_word(w) and re.fullmatch(r"[0-9]{2,}", str(w))), None)


def cd_target(cmd, home: str | None = None):
    """The literal folder a `cd`/`pushd` moves to (`cd` alone is HOME), else None."""
    name, args = cd_call(cmd)
    if name in ("", "popd"):
        return None
    while args and str(args[0]).startswith("-") and str(args[0]) != "-":
        if str(args.pop(0)) == "--":
            break
    if not args:
        return (home or home_dir()) if name != "pushd" else None
    word = args[0]
    if str(word) == "-" or str(word).startswith("+") or not _literal_path_word(word):
        return None
    return str(word)


MAX_CWDS = 16


def track_cwds(infos, cwd: str, project: str, home: str | None = None) -> list:
    """For each command (in walk order), the folders it may run in: the
    payload cwd and every literal cd/pushd target seen earlier on the line.
    Keeping the payload cwd covers subshells such as `(cd x); cat y`."""
    home = home or home_dir()
    seen = [cwd]
    out = []
    for item in infos:
        out.append(list(seen))
        cmd = item["core"] if isinstance(item, dict) else item
        targets = [t for t in (cd_target(cmd, home), digit_folder(cmd)) if t is not None]
        for base in list(seen):
            for target in targets:
                path = expand_path(target, base, project, home)
                if path not in seen and len(seen) < MAX_CWDS:
                    seen.append(path)
    return out


def _ln_links(cmd, cwd, project, home):
    """(link, target) pairs for `ln -s` (absolute, normalised)."""
    if not cmd or os.path.basename(str(cmd[0])) not in ("ln", "cp"):
        return []
    args = _plain_args(cmd)
    symbolic = False
    target_dir = None
    pos = []
    i = 0
    while i < len(args):
        t = str(args[i])
        if t == "--":
            pos.extend(str(a) for a in args[i + 1 :])
            break
        if t in ("-t", "--target-directory") and i + 1 < len(args):
            target_dir = str(args[i + 1])
            i += 2
            continue
        if t.startswith("--target-directory="):
            target_dir = t.split("=", 1)[1]
        elif t in ("-S", "--suffix"):
            i += 2
            continue
        elif t == "--symbolic" or (t.startswith("-") and not t.startswith("--") and "s" in t[1:]):
            symbolic = True
        elif not t.startswith("-"):
            pos.append(t)
        i += 1
    if not symbolic or not pos:
        return []
    pairs = []
    if target_dir is not None:
        dest = expand_path(target_dir, cwd, project, home)
        links = [(t, os.path.join(dest, os.path.basename(t.rstrip("/")))) for t in pos]
    elif len(pos) == 1:
        links = [(pos[0], os.path.join(cwd, os.path.basename(pos[0].rstrip("/"))))]
    else:
        dest = expand_path(pos[-1], cwd, project, home)
        links = [(t, os.path.join(dest, os.path.basename(t.rstrip("/")))) for t in pos[:-1]]
        if len(pos) == 2:
            links.append((pos[0], dest))
    for target, link in links:
        link = normalize_abs(link, cwd)
        dest = expand_path(target, os.path.dirname(link), project, home)
        pairs.append((link, dest))
    return pairs


def line_symlinks(infos, cwds, project: str, home: str | None = None) -> list:
    """(link, target) for every `ln -s` (or `cp -s`) on the line, for each
    folder it may run in."""
    home = home or home_dir()
    out = []
    for item, folders in zip(infos, cwds):
        cmd = item["core"] if isinstance(item, dict) else item
        for folder in folders:
            for pair in _ln_links(cmd, folder, project, home):
                if pair not in out:
                    out.append(pair)
    return out


def path_aliases(path: str, links) -> list:
    """path, plus what it names when a link made on the same line sits on it."""
    out = [path]
    for _ in range(3):
        added = False
        for p in list(out):
            for link, target in links:
                if is_under(p, link) and p != target:
                    alias = os.path.normpath(target + p[len(link.rstrip(os.sep)):])
                    if alias not in out and len(out) < 32:
                        out.append(alias)
                        added = True
        if not added:
            break
    return out


def has_glob(text: str) -> bool:
    return any(c in GLOB_CHARS for c in text)


BRACE_RE = re.compile(r"(?<!\$)\{([^{}]*,[^{}]*)\}")
MAX_BRACE = 64


def brace_expand(text: str) -> list[str]:
    """Expand simple {a,b} groups like the shell does (not ${VAR})."""
    out = [text]
    for _ in range(8):
        nxt = []
        changed = False
        for item in out:
            m = BRACE_RE.search(item)
            if not m:
                nxt.append(item)
                continue
            changed = True
            for alt in m.group(1).split(","):
                nxt.append(item[: m.start()] + alt + item[m.end() :])
        out = nxt[:MAX_BRACE]
        if not changed:
            break
    return out


# ---------------------------------------------------------------- words

# Characters that are special only when unquoted. Inside quotes the
# pre-pass swaps them for private-use characters, so a Word can tell a real
# expansion from a quoted one. Restoring is one character for one, so
# offsets stay valid.
_PH = {"$": "\ue000", "`": "\ue001", "*": "\ue002", "?": "\ue003", "[": "\ue004",
       "{": "\ue005", "}": "\ue006", ",": "\ue007", "<": "\ue00a", ">": "\ue00b"}
_PROCSUB_IN = "\ue008"   # marks <(...) ; restored to "<"
_PROCSUB_OUT = "\ue009"  # marks >(...) ; restored to ">"
# The file descriptor glued to a redirect (`2>f`, `{fd}>f`), so it is told from an argument (`2 >f`).
_FD_PH = {"{": "\ue00c", "}": "\ue00d", **{str(d): chr(0xE010 + d) for d in range(10)}}
_PH_BACK = {v: k for k, v in (*_PH.items(), *_FD_PH.items())}
_PH_BACK[_PROCSUB_IN] = "<"
_PH_BACK[_PROCSUB_OUT] = ">"
_PH_RE = re.compile("[\ue000-\ue019]")
_FD_PH_RE = re.compile("[\ue00c-\ue019]")
DQ_LITERAL = "*?[{},<>"  # literal inside double quotes ($ and ` still expand there)

EXPAND_RE = re.compile(r"\$(?:[({]|[A-Za-z_0-9@*#?$!-])|`")
UNQUOTED_GLOB_RE = re.compile(r"[*?]|\[[^\]]+\]|(?<!\$)\{[^{}]*(?:,|\.\.)[^{}]*\}")


def _restore(text: str) -> str:
    return _PH_RE.sub(lambda m: _PH_BACK[m.group(0)], text)


class Word(str):
    """A shell word after quote removal.

    expands: it holds a parameter, command or arithmetic expansion.
    globs: it holds an unquoted glob or brace expansion.
    spans: (start, end, inner) of each command substitution.
    procsub: it is a process substitution <(...) or >(...).
    fd: it is the file descriptor of the redirect that follows (`2` in `2>f`).
    """

    expands: bool
    globs: bool
    spans: tuple
    procsub: bool
    fd: bool
    ph: str

    def __new__(cls, ph_text: str):
        obj = str.__new__(cls, _restore(ph_text))
        spans = tuple((a, b, _restore(inner)) for a, b, inner in _subst_spans(ph_text))
        outer = ph_text
        for a, b, _inner in reversed(spans):
            outer = outer[:a] + outer[b:]
        obj.ph = ph_text
        obj.spans = spans
        obj.expands = bool(spans) or bool(EXPAND_RE.search(outer))
        obj.globs = bool(UNQUOTED_GLOB_RE.search(outer))
        obj.procsub = ph_text[:1] in (_PROCSUB_IN, _PROCSUB_OUT)
        obj.fd = bool(_FD_PH_RE.match(ph_text))
        return obj

    @property
    def substs(self):
        return [inner for _a, _b, inner in self.spans if inner.strip()]


def is_dynamic(word) -> bool:
    """True when the shell computes this word (expansion, glob or brace)."""
    return isinstance(word, Word) and (word.expands or word.globs)


def sub_word(word, text: str):
    """A slice of a Word (an option value) keeps the parent's dynamic flags."""
    if not isinstance(word, Word):
        return text
    out = Word(text.replace("$", _PH["$"]).replace("`", _PH["`"]))
    out.expands = word.expands and ("$" in text or "`" in text)
    out.globs = word.globs and bool(UNQUOTED_GLOB_RE.search(text))
    return out


def literal_tail(word) -> str | None:
    """The literal file name of a dynamic command word such as
    `$(git rev-parse --show-toplevel)/tools/x` (here `x`), else None.

    The last `/` must lie outside every substitution and the text after it
    must hold no expansion, glob or brace.
    """
    if not isinstance(word, Word):
        return None
    text = word.ph
    k = text.rfind("/")
    if k < 0 or any(a <= k < b for a, b, _ in word.spans):
        return None
    tail = text[k + 1 :]
    if not tail or re.search(r"[$`*?\[{}()]", tail):
        return None
    return _restore(tail)


# ---------------------------------------------------------------- scanning helpers


_BEFORE_COMMAND_RE = re.compile(r"(?:^|[\s;&|()])(?:then|do|else|elif|if|while|until|time|!|\{)$")


def _command_position(text: str, i: int, j: int) -> bool:
    """True when a word at j can be a command or keyword (i is an opening parenthesis)."""
    k = j - 1
    while k > i and text[k] in " \t":
        k -= 1
    return text[k] in "(;&|\n)" or bool(_BEFORE_COMMAND_RE.search(text[max(i, k - 6) : k + 1]))


def _word_at(text: str, j: int, word: str) -> bool:
    """True when `word` stands at j as a whole word."""
    end = j + len(word)
    return text.startswith(word, j) and text[j - 1] in " \t\n;&|()" and text[end : end + 1] in tuple(" \t\n;&|()") + ("",)


def _match_close(text: str, i: int) -> int:
    """text[i] is '('. Return the index of the matching ')', or -1.

    Understands quotes, backslashes, nested $(...), backticks, comments,
    `case` patterns and here-document bodies (so an apostrophe in a commit
    message inside "$(cat <<'EOF' ... EOF)" does not open a quote). When
    reading `case` finds no end, every parenthesis counts, as in plain text.
    """
    if text.find("esac", i) >= 0:
        k = _scan_close(text, i, True)
        if k >= 0:
            return k
    return _scan_close(text, i, False)


def _scan_close(text: str, i: int, with_case: bool) -> int:
    j = i
    try:
        k = _scan_close_at(text, i, with_case)
        j = k if k >= 0 else len(text)
        return k
    finally:
        _spend(max(j - i, 0))


def _scan_close_at(text: str, i: int, with_case: bool) -> int:
    """The work of _match_close. `cases` holds [depth, state, end of the word `case`] of each
    open `case`; the states are "word" (up to `in`), "pattern" (its `)` closes nothing) and
    "commands"."""
    n = len(text)
    cases: list[list] = []
    depth = 0
    quote = None
    pending: list[tuple[str, bool]] = []
    j = i
    while j < n:
        c = text[j]
        if quote == "'":
            if c == "'":
                quote = None
        elif c == "\\":
            j += 2
            continue
        elif quote == '"':
            if c == '"':
                quote = None
            elif c == "$" and text.startswith("$(", j):
                k = _scan_close(text, j + 1, with_case)
                if k < 0:
                    return -1
                j = k + 1
                continue
            elif c == "`":
                k = _backtick_end(text, j + 1)
                if k < 0:
                    return -1
                j = k + 1
                continue
        elif c in ("'", '"'):
            quote = c
        elif c == "`":
            k = _backtick_end(text, j + 1)
            if k < 0:
                return -1
            j = k + 1
            continue
        elif c == "#" and (j == i + 1 or text[j - 1] in " \t\n;&|("):
            k = text.find("\n", j)
            if k < 0:
                return -1
            j = k
            continue
        elif c == "<" and text.startswith("<<", j) and not text.startswith("<<<", j) and text[j - 1] != "<":
            k = j + 2
            strip_tabs = k < n and text[k] == "-"
            parsed = _heredoc_word(text, k + 1 if strip_tabs else k)
            if parsed:
                pending.append((parsed[0], strip_tabs))
                j = parsed[1]
                continue
        elif c == "\n" and pending:
            found = _heredoc_bodies(text, j + 1, pending)
            pending = []
            if found is not None:
                j = found[1]
                continue
        elif with_case and c == "c" and _word_at(text, j, "case") and _command_position(text, i, j):
            cases.append([depth, "word", j + 4])
            j += 4
            continue
        elif cases and cases[-1][0] == depth and (step := _case_step(text, i, j, cases)):
            j += step
            continue
        elif c == "(":
            depth += 1
        elif c == ")":
            if cases and cases[-1][0] == depth:
                return -1  # `case` without `esac`: not a real case
            depth -= 1
            if depth == 0:
                return j
        j += 1
    return -1


def _case_step(text: str, i: int, j: int, cases: list) -> int:
    """Move the innermost open `case` over the text at j; the characters read, or 0."""
    _depth, state, word_end = top = cases[-1]
    c = text[j]
    if state == "word":
        if c == "i" and _word_at(text, j, "in") and text[word_end:j].strip():
            top[1] = "pattern"
            return 2
        return 0
    if c == "e" and _word_at(text, j, "esac") and (state == "pattern" or _command_position(text, i, j)):
        cases.pop()
        return 4
    if state == "pattern":
        if c == ")":
            top[1] = "commands"
            return 1
        return 1 if c == "(" and text[j - 1] not in "?*+@!" else 0  # `(a)`, not the glob `@(a)`
    if c == ";" and text[j + 1 : j + 2] in (";", "&"):
        top[1] = "pattern"
        return 2
    return 0


def _backtick_end(text: str, j: int) -> int:
    """Index of the backtick closing one opened before j, or -1."""
    n = len(text)
    while j < n:
        if text[j] == "\\":
            j += 2
            continue
        if text[j] == "`":
            return j
        j += 1
    return -1


def _subst_spans(text: str):
    """(start, end, inner) for each real $(...) or backtick in a word.

    An unclosed one runs to the end of the word (its text is still walked).
    """
    spans = []
    i = 0
    n = len(text)
    while i < n:
        if text.startswith("$(", i):
            k = _match_close(text, i + 1)
            if k < 0:
                spans.append((i, n, text[i + 2 :]))
                break
            if text.startswith("$((", i) and _match_close(text, i + 2) == k - 1:
                # Arithmetic: not a command, but it may hold substitutions.
                inner = [s[2] for s in _subst_spans(text[i + 3 : k - 1])]
                spans.append((i, k + 1, "\n".join(inner)))
            else:
                spans.append((i, k + 1, text[i + 2 : k]))
            i = k + 1
        elif text[i] == "`":
            k = _backtick_end(text, i + 1)
            if k < 0:
                spans.append((i, n, text[i + 1 :]))
                break
            spans.append((i, k + 1, text[i + 1 : k]))
            i = k + 1
        else:
            i += 1
    return spans


_ANSI_SIMPLE = {"a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b", "f": "\f", "n": "\n", "r": "\r",
                "t": "\t", "v": "\v", "\\": "\\", "'": "'", '"': '"', "?": "?"}
_ANSI_RE = re.compile(r"\\(?:([abeEfnrtv\\'\"?])|([0-7]{1,3})|x([0-9A-Fa-f]{1,2})|u([0-9A-Fa-f]{1,4})"
                      r"|U([0-9A-Fa-f]{1,8})|c(.))", re.S)


def _ansi_c_decode(body: str) -> str:
    def repl(m):
        if m.group(1):
            return _ANSI_SIMPLE[m.group(1)]
        if m.group(2):
            return chr(int(m.group(2), 8) & 0xFF)
        for g in (3, 4, 5):
            if m.group(g):
                try:
                    return chr(int(m.group(g), 16))
                except (ValueError, OverflowError):
                    return ""
        return chr(ord(m.group(6)) & 0x1F)

    return _ANSI_RE.sub(repl, body)


def _ansi_c_end(text: str, j: int) -> int:
    n = len(text)
    while j < n:
        if text[j] == "\\":
            j += 2
            continue
        if text[j] == "'":
            return j
        j += 1
    return -1


def _sq_ph(text: str) -> str:
    """Single-quote text for the pre-pass output, marking special characters."""
    marked = "".join(_PH.get(ch, ch) for ch in text)
    return "'" + marked.replace("'", "'\"'\"'") + "'"


def _dq_wrap(raw: str, quote) -> str:
    """Raw substitution text as part of a double-quoted shlex word."""
    esc = raw.replace("\\", "\\\\").replace('"', '\\"')
    return esc if quote == '"' else '"' + esc + '"'


# ---------------------------------------------------------------- here-documents


def _heredoc_word(command: str, j: int):
    """Parse a here-document delimiter that starts at j (after `<<` or `<<-`).

    Handles WORD, 'WORD', "WORD" and \\WORD. Returns (word, end) or None.
    """
    n = len(command)
    while j < n and command[j] in " \t":
        j += 1
    word = []
    while j < n:
        c = command[j]
        if c in ("'", '"'):
            k = command.find(c, j + 1)
            if k < 0:
                return None
            word.append(command[j + 1 : k])
            j = k + 1
        elif c == "\\" and j + 1 < n and command[j + 1] != "\n":
            word.append(command[j + 1])
            j += 2
        elif c.isspace() or c in ";&|()<>`":
            break
        else:
            word.append(c)
            j += 1
    text = "".join(word)
    return (text, j) if text else None


def _heredoc_bodies(command: str, pos: int, pending: list):
    """Read the bodies of the pending here-documents, starting at pos.

    Returns (bodies, position after the last terminator line), or None when a
    terminator is missing (the caller then keeps the text as commands).
    """
    n = len(command)
    bodies = []
    for word, strip_tabs in pending:
        lines = []
        while True:
            if pos >= n:
                return None
            k = command.find("\n", pos)
            line, pos = (command[pos:], n) if k < 0 else (command[pos:k], k + 1)
            if (line.lstrip("\t") if strip_tabs else line) == word:
                break
            lines.append(line)
        bodies.append("\n".join(lines))
    return bodies, pos


def _line_kind(line: str) -> str:
    """What reads a here-document on this line: 'shell', 'code' or 'data'.

    Any shell word on the line (bash <<X, cat <<X | sh, sudo bash -s <<X,
    cat <<X | $(which bash)) makes the body shell commands. An interpreter
    (python, node, ...) makes it code. Anything else (cat > file,
    git commit -F -, tee) is data.
    """
    line = _restore(line)
    try:
        lex = shlex.shlex(line, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        lex.commenters = ""
        words = list(lex)
    except ValueError:
        words = re.findall(r"[^\s;&|()<>'\"]+", line)
    if re.search(r"\|\s*[\"']?(\$|`)", line):
        return "shell"  # cat <<X | $SHELL
    kind = "data"
    for word in words:
        for piece in re.split(r"[\s()$\"'`]+", word):
            base = os.path.basename(piece)
            if base in SHELLS:
                return "shell"
            if INTERPRETER_RE.match(base):
                kind = "code"
    return kind


# ---------------------------------------------------------------- pre-pass


def _word_start(out: list) -> bool:
    if not out:
        return True
    return out[-1][-1] in " \t;&|()"


_FD_RE = re.compile(r"(?:[0-9]+|\{[A-Za-z_][A-Za-z0-9_]*\})$")


def _open_redirect(out: list, op: str) -> None:
    """Before the unquoted `<` or `>` (op) that comes next: mark the file descriptor glued to it, and part it
    from a separator in front of it (shlex reads `;>` and `(>` as one token)."""
    before = "".join(item[-2:] for item in out[-64:])  # from `out`: it has no line continuations
    if before[-1:] in tuple(";()|") or (before[-1:] == "&" and (op == "<" or before[-2:-1] in ("&", "|"))):
        out.append(" ")
        return
    m = _FD_RE.search(before)
    if not m:
        return
    n = len(m.group(0))
    # One plain character per item: no quote, escape or expansion took part in the word.
    if len(out) < n or out[-n:] != list(m.group(0)):
        return
    prev = out[-n - 1] if len(out) > n else " "
    if prev[-1] in " \t;|()" and prev[0] != "\\" or (prev == "&" and out[-n - 2 : -n - 1] not in (["<"], [">"])):
        out[-n:] = [_FD_PH.get(ch, ch) for ch in m.group(0)]


def _prepass_full(command: str):
    """Normalise shell text for shlex and pull out here-document bodies.

    See the module docstring. Returns (text, bodies) where bodies is a list
    of (kind, body, quoted): kind comes from _line_kind, and quoted is True
    when the delimiter was quoted (the shell then expands nothing in it).
    """
    out: list[str] = []
    bodies: list[tuple[str, str]] = []
    pending: list[tuple[str, bool]] = []
    quoted: list[bool] = []
    line_start = 0
    quote = None
    i = 0
    n = len(command)
    while i < n:
        c = command[i]
        if quote == "'":
            if c == "'":
                quote = None
                out.append(c)
            else:
                out.append(_PH.get(c, c))
            i += 1
            continue
        if c == "\\" and i + 1 < n:
            nxt = command[i + 1]
            if nxt == "\n":
                i += 2
                continue
            if nxt in _PH and (quote is None or nxt in "$`"):
                out.append(_PH[nxt])
            elif quote == '"' and nxt in _PH:
                out.append("\\" + _PH[nxt])
            else:
                out.append(command[i : i + 2])
            i += 2
            continue
        if c == "$" and quote is None and command.startswith("$'", i):
            k = _ansi_c_end(command, i + 2)
            if k >= 0:
                out.append(_sq_ph(_ansi_c_decode(command[i + 2 : k])))
                i = k + 1
                continue
        if c == "$" and quote is None and command.startswith('$"', i):
            i += 1
            continue
        if c == "$" and command.startswith("$(", i):
            k = _match_close(command, i + 1)
            if k >= 0:
                out.append(_dq_wrap(command[i : k + 1], quote))
                i = k + 1
                continue
        if c == "`":
            k = _backtick_end(command, i + 1)
            if k >= 0:
                inner = re.sub(r"\\([$`\\])", r"\1", command[i + 1 : k])
                out.append(_dq_wrap("$(" + inner + ")", quote))
                i = k + 1
                continue
            out.append(" ; " if quote is None else c)
            i += 1
            continue
        if quote == '"':
            if c == '"':
                quote = None
                out.append(c)
            else:
                out.append(_PH[c] if c in DQ_LITERAL else c)
            i += 1
            continue
        # ---- unquoted from here
        if c in "<>" and out[-1:] not in (["<"], [">"]) and not command.startswith("(", i + 1):
            _open_redirect(out, c)
        elif c == "&" and command.startswith(">", i + 1) and command[i - 1 : i] in tuple(";()"):
            out.append(" ")  # `(&>f cmd)`
        if c in ("'", '"'):
            quote = c
            out.append(c)
        elif c == "#" and _word_start(out):
            k = command.find("\n", i)
            i = n if k < 0 else k
            continue
        elif c == "(" and command.startswith("((", i) and _word_start(out):
            k = _match_close(command, i)
            if k > 0 and command[k - 1] == ")" and _match_close(command, i + 1) == k - 1:
                # Arithmetic command: never a here-document, never a command.
                out.append(" : " + _dq_wrap("$" + command[i : k + 1], None) + " ")
                i = k + 1
                continue
            out.append(c)
        elif c in "<>" and command.startswith("(", i + 1) and not (i > 0 and command[i - 1] in "<>"):
            k = _match_close(command, i + 1)
            if k >= 0:
                mark = _PROCSUB_IN if c == "<" else _PROCSUB_OUT
                out.append(mark + _dq_wrap("$" + command[i + 1 : k + 1], None))
                i = k + 1
                continue
            out.append(c)
        elif (
            c == "<"
            and command.startswith("<<", i)
            and not command.startswith("<<<", i)
            and not (i > 0 and command[i - 1] == "<")
        ):
            j = i + 2
            strip_tabs = j < n and command[j] == "-"
            parsed = _heredoc_word(command, j + 1 if strip_tabs else j)
            if parsed is None:
                out.append("<<")
                i += 2
                continue
            word, end = parsed
            pending.append((word, strip_tabs))
            quoted.append(bool(re.search(r"['\"\\]", command[j:end])))
            out.append(command[i:end])
            i = end
            continue
        elif c == "\n":
            if pending:
                found = _heredoc_bodies(command, i + 1, pending)
                pending = []
                flags, quoted = quoted, []
                if found is not None:
                    kind = _line_kind("".join(out[line_start:]))
                    bodies.extend((kind, body, q) for body, q in zip(found[0], flags))
                    out.append(" ; ")
                    line_start = len(out)
                    i = found[1]
                    continue
            out.append(" ; ")
            line_start = len(out)
        else:
            out.append(c)
        i += 1
    return "".join(out), bodies


def _prepass(command: str) -> str:
    """Text of _prepass_full without the here-document bodies and descriptor marks (for text rules)."""
    return _FD_PH_RE.sub(lambda m: _PH_BACK[m.group(0)], _prepass_full(command)[0])


# ---------------------------------------------------------------- same-line variables

_PARAM_RE = re.compile(
    r"\$\{(?P<b>[A-Za-z_][A-Za-z0-9_]*)(?P<rest>[^{}]*)\}"
    r"|\$(?P<n>[A-Za-z_][A-Za-z0-9_]*)"
    r"|\$(?P<pos>[1-9@*])"
)
_DEFAULT_OP_RE = re.compile(r"^(:?[-=+])(.*)$", re.S)
_ASSIGN_AT_RE = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)=")
_FOR_RE = re.compile(r"(?:for|select)\s+([A-Za-z_][A-Za-z0-9_]*)\s+in\s+([^;\n]*)")


def _render(value: str, literal: bool, quote) -> str:
    """Text that stands for an expanded value at this point of the line."""
    if not literal:
        return value
    if quote == '"':
        return re.sub(r'([\\"$`])', r"\\\1", value)
    parts = re.split(r"(\s+)", value)
    return "".join(" " if p.isspace() else shlex.quote(p) for p in parts if p)


def _value_end(text: str, j: int) -> int:
    """End of an assignment value word that starts at j."""
    n = len(text)
    quote = None
    while j < n:
        c = text[j]
        if quote == "'":
            if c == "'":
                quote = None
        elif c == "\\":
            j += 2
            continue
        elif c == "$" and text.startswith("$(", j):
            k = _match_close(text, j + 1)
            if k < 0:
                return n
            j = k + 1
            continue
        elif c == "`":
            k = _backtick_end(text, j + 1)
            if k < 0:
                return n
            j = k + 1
            continue
        elif quote == '"':
            if c == '"':
                quote = None
        elif c in ("'", '"'):
            quote = c
        elif c.isspace() or c in ";&|()<>":
            return j
        j += 1
    return n


def _resolve(text: str, top: bool, env: dict | None = None, record: bool = True):
    """Substitute variables assigned earlier on the same line.

    Returns (resolved_text, env) where env maps NAME -> (value, literal,
    substitutable). $IFS becomes a space, ${X:-word} its default when X is
    unknown, and at the top level $1..$9, $@ and $* are empty. Loop
    variables (for X in ...) are recorded but not substituted.
    """
    env = {} if env is None else env
    out: list[str] = []
    quote = None
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        if quote == "'":
            out.append(c)
            if c == "'":
                quote = None
            i += 1
            continue
        if c == "\\" and i + 1 < n:
            out.append(text[i : i + 2])
            i += 2
            continue
        if c == "$":
            m = _PARAM_RE.match(text, i)
            rep = _param_value(m, env, top) if m else None
            if rep is not None:
                _spend(20 * len(rep[0]))  # the text is copied, quoted and split again
                out.append(_render(rep[0], rep[1], quote))
                i = m.end()
                if quote is None and rep[0][-1:].isdigit() and text[i : i + 1] in ("<", ">"):
                    out.append("''")  # `$N>f`: the value is an argument, never a file descriptor
                continue
        if quote == '"':
            out.append(c)
            if c == '"':
                quote = None
            i += 1
            continue
        if c in ("'", '"'):
            quote = c
            out.append(c)
            i += 1
            continue
        at_start = i == 0 or text[i - 1] in " \t\n;&|()"
        if record and at_start:
            m = _ASSIGN_AT_RE.match(text, i)
            if m:
                k = _value_end(text, m.end())
                raw_val = text[m.end() : k]
                val = _resolve(raw_val, top, env, record=False)[0]
                literal = not re.search(r"[$`]", val)
                if literal:
                    try:
                        val = " ".join(shlex.split(val))
                    except ValueError:
                        literal = False
                env[m.group(1)] = (val, literal, True)
                out.append(text[i : m.end()] + _resolve(raw_val, top, env, record=False)[0])
                i = k
                continue
            m = _FOR_RE.match(text, i)
            if m:
                env[m.group(1)] = (m.group(2), True, False)
        out.append(c)
        i += 1
    return "".join(out), env


def _param_value(m, env, top):
    """(value, literal) for a parameter expansion we can resolve, else None."""
    if m.group("pos"):
        return ("", True) if top else None
    name = m.group("b") or m.group("n")
    rest = m.group("rest") or ""
    if name == "IFS":
        return (" ", False)
    known = env.get(name)
    if known is not None and not known[2]:
        return None
    if m.group("n") or not rest:
        return (known[0], known[1]) if known else None
    op = _DEFAULT_OP_RE.match(rest)
    if not op:
        return None
    kind, word = op.group(1), op.group(2)
    if kind in ("-", ":-", "=", ":="):
        if known and (known[0] or not kind.startswith(":")):
            return (known[0], known[1])
        return (word, not re.search(r"[$`]", word))
    if kind in ("+", ":+"):
        return (word, not re.search(r"[$`]", word)) if known else ("", True)
    return None


def line_assignments(command: str) -> dict:
    """NAME -> value for variables assigned on this line (top level)."""
    _start_work()
    return {k: v[0] for k, v in _resolve(command, True)[1].items()}


# ---------------------------------------------------------------- tokenising


def tokenize(command: str) -> list[str]:
    """shlex tokens with shell punctuation split out. Falls back on bad quoting."""
    _start_work()
    return _tokenize_text(_prepass_full(command)[0])


def _tokenize_text(text: str) -> list[Word]:
    try:
        lex = shlex.shlex(text, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        lex.commenters = ""
        raw = list(lex)
    except ValueError:
        # Unbalanced quotes: strip quotes and split on whitespace and punctuation.
        text = text.replace('"', " ").replace("'", " ").replace(_PH["<"], "<").replace(_PH[">"], ">")
        raw = re.findall(r"[;&|()<>]+|[^\s;&|()<>]+", text)
    return [Word(t) for t in raw]


def _is_sep(tok) -> bool:
    return tok in SEPARATORS or bool(tok and set(tok) <= set(";&|()"))


def is_redirect(tok: str) -> bool:
    """A redirect operator. A quoted one (`grep '>' f`) is an argument; only a Word can tell."""
    return bool(REDIRECT_RE.match(tok.ph if isinstance(tok, Word) else tok))


def is_fd_word(tok) -> bool:
    """The file descriptor of the redirect after it (`2` in `2>f`, `{fd}` in `{fd}>f`)."""
    return isinstance(tok, Word) and tok.fd


def _part_redirects(seg):
    """(words, redirects) of one simple command; each redirect is [fd,] operator, target.

    This is the one place that takes redirects out of a command. `[[ a > b ]]` compares, so
    the words up to `]]` stay as they are."""
    k = 0
    while k < len(seg) and seg[k] in SHELL_KEYWORDS:
        k += 1
    start = 0
    if k < len(seg) and seg[k] == "[[":
        start = next((j + 1 for j in range(k, len(seg)) if seg[j] == "]]"), len(seg))
    words, redirects = list(seg[:start]), []
    i = start
    while i < len(seg):
        op = i + 1 if is_fd_word(seg[i]) and i + 1 < len(seg) else i
        if is_redirect(seg[op]):
            redirects.append(list(seg[i : op + 2]))
            i = op + 2
        else:
            words.append(seg[i])
            i += 1
    return words, redirects


def plain_words(seg) -> list:
    """The words of one simple command without its redirects."""
    return _part_redirects(seg)[0]


def _redirects_last(seg) -> list:
    """`>f git 2>g commit` as `git commit >f 2>g`, which the shell runs the same way. Every
    reader then finds the program, its subcommand and its options in their usual place, and
    still finds each redirect."""
    words, redirects = _part_redirects(seg)
    return words + [tok for redirect in redirects for tok in redirect]


def stdout_targets(seg) -> list:
    """Where a simple command sends its stdout: file words, and `-` when it is closed (`>&-`)."""
    out = []
    for redirect in _part_redirects(seg)[1]:
        fd = str(redirect[0]) if is_fd_word(redirect[0]) else "1"
        op, target = redirect[-2:] if len(redirect) > 1 else ("", "")
        if fd == "1" and ">" in str(op) and (str(target) == "-" or not is_fd_dup(op, target)):
            out.append(target)
    return out


def _split_with_ops(tokens):
    """[(segment, separators before it)], the redirects of each segment moved to its end."""
    out = []
    cur: list = []
    ops: list[str] = []
    for tok in tokens:
        # After `>` or `<` only a quoted separator can stand (`>';'`): it is the file name.
        target = bool(cur) and is_redirect(cur[-1]) and bool(set("<>") & set(cur[-1]))
        if _is_sep(tok) and not target:
            if cur:
                out.append((_redirects_last(cur), ops))
                cur, ops = [], []
            ops.append(str(tok))
        else:
            cur.append(tok)
    if cur:
        out.append((_redirects_last(cur), ops))
    return out


def _split_tokens(tokens):
    return [seg for seg, _ops in _split_with_ops(tokens)]


def _requote(tokens) -> str:
    """Join tokens back into shell text, keeping expansions expandable and redirects redirects."""
    parts = []
    for tok in tokens:
        if is_fd_word(tok) or is_redirect(tok):
            parts.append(str(tok))
        elif is_dynamic(tok):
            parts.append('"' + re.sub(r'(["\\])', r"\\\1", str(tok)) + '"')
        else:
            parts.append(shlex.quote(str(tok)))
    return _glue(tokens, parts)


def _glue(tokens, texts) -> str:
    """Texts joined by spaces, a file descriptor glued to its redirect."""
    return "".join(text if is_fd_word(tok) else text + " " for tok, text in zip(tokens, texts)).rstrip(" ")


def join_words(tokens) -> str:
    """The words joined as `eval` joins them."""
    return _glue(tokens, [str(t) for t in tokens])


# ---------------------------------------------------------------- wrappers


def _skip_options(seg, i, spec, nested):
    """Skip a wrapper's options from i. Collect shell-text option values."""
    value_short, value_long, nested_short, nested_long = spec[:4]
    n = len(seg)
    while i < n:
        t = str(seg[i])
        if t == "--":
            return i + 1
        if not t.startswith("-") or t == "-":
            return i
        if t.startswith("--"):
            name, eq, val = t.partition("=")
            if name in nested_long:
                nested.append(val if eq else (str(seg[i + 1]) if i + 1 < n else ""))
                i += 1 if eq else 2
            elif name in value_long and not eq:
                i += 2
            else:
                i += 1
            continue
        letters = t[1:]
        if letters.isdigit():  # nice -10
            i += 1
            continue
        step = 1
        for k, ch in enumerate(letters):
            if ch in value_short or ch in nested_short:
                val = letters[k + 1 :]
                if not val:
                    val = str(seg[i + 1]) if i + 1 < n else ""
                    step = 2
                if ch in nested_short:
                    nested.append(val)
                break
        i += step
    return i


def _sudo_shell_mode(seg, i, spec) -> bool:
    """sudo -s / -i with a command runs it through a shell."""
    n = len(seg)
    while i < n:
        t = str(seg[i])
        if t == "--" or not t.startswith("-"):
            return False
        if t in ("--shell", "--login"):
            return True
        if t.startswith("--"):
            i += 2 if t in spec[1] else 1
            continue
        for ch in t[1:]:
            if ch in "si":
                return True
            if ch in spec[0]:
                break
        i += 2 if t[-1] in spec[0] else 1
    return False


def _unwrap(seg):
    """Strip keywords, assignments and wrappers in front of the real command.

    Returns (core, nested_texts, wrappers): nested_texts is shell text the
    wrappers run (env -S, script -c, su -c, flock -c, watch, sudo -s), and
    wrappers names the wrappers that were stripped.
    """
    i = 0
    n = len(seg)
    nested: list[str] = []
    wrappers: list[str] = []
    while i < n:
        tok = seg[i]
        base = os.path.basename(str(tok))
        if tok in SHELL_KEYWORDS or ENV_ASSIGN_RE.match(tok):
            i += 1
            continue
        if tok == "function":
            i += 2
            continue
        spec = WRAPPERS.get(base) if not is_dynamic(tok) else None
        if spec is None:
            break
        wrappers.append(base)
        i += 1
        before = len(nested)
        if base in ("sudo", "doas") and _sudo_shell_mode(seg, i, spec):
            i = _skip_options(seg, i, spec, nested)
            if i < n:
                nested.append(join_words(seg[i:]))
            return [], nested, wrappers
        i = _skip_options(seg, i, spec, nested)
        if base == "env":
            if len(nested) > before:
                # env -S 'cmd args' extra...: the split string is the command.
                nested[-1] = (nested[-1] + " " + _requote(seg[i:])).strip()
                return [], nested, wrappers
            while i < n and (str(seg[i]) == "-" or ENV_ASSIGN_RE.match(seg[i])):
                i += 1
            continue
        mode = spec[5]
        if mode == "none":
            # script/su: options may follow the positional words (su root -c x).
            while i < n:
                i = _skip_options(seg, i + 1, spec, nested)
            return [], nested, wrappers
        i += spec[4]
        if spec[4]:
            i = _skip_options(seg, i, spec, nested)  # flock FILE -c CMD
        if len(nested) > before:
            return [], nested, wrappers
        if mode == "join":
            nested.append(join_words(seg[i:]))
            return [], nested, wrappers
    core = seg[i:]
    if core and (is_fd_word(core[0]) or is_redirect(core[0])):
        return [], nested, wrappers  # only redirects (`>f`, `A=1 >f`, `exec 2>f`, `} >f`): no program runs
    if core and re.match(r"^=[A-Za-z0-9_.+-]+$", str(core[0])):
        # zsh `=git` expands to the path of git.
        core = [Word(str(core[0])[1:])] + list(core[1:])
    return core, nested, wrappers


def strip_wrappers(seg: list) -> list:
    """Drop keywords, env assignments and wrapper commands in front of the real one."""
    return _unwrap(seg)[0]


# ---------------------------------------------------------------- nested shell text

GIT_EXEC_CONFIG_RE = re.compile(
    r"^(core\.(editor|pager|sshcommand|fsmonitor|askpass)|sequence\.editor|diff\.external|gpg\.program"
    r"|credential\.helper|pager\..*|alias\..*|.*\.(textconv|command|cmd|process|clean|smudge))$",
    re.IGNORECASE,
)


def _shell_c_value(core):
    """The script of `bash -c SCRIPT` / `fish --command=SCRIPT`, else None."""
    for j, tok in enumerate(core[1:], start=1):
        t = str(tok)
        if t in ("--command",) and j + 1 < len(core):
            return str(core[j + 1])
        if t.startswith("--command="):
            return t.split("=", 1)[1]
        if t.startswith("-") and not t.startswith("--") and "c" in t[1:]:
            return str(core[j + 1]) if j + 1 < len(core) else ""
    return None


# Environment variables whose value a program runs as a command.
CMD_ENV_VARS = {"GIT_PAGER", "PAGER", "GIT_EDITOR", "EDITOR", "VISUAL", "GIT_SEQUENCE_EDITOR",
                "GIT_EXTERNAL_DIFF", "GIT_SSH_COMMAND", "GIT_SSH", "GIT_ASKPASS", "SSH_ASKPASS",
                "LESSOPEN", "LESSCLOSE", "GIT_PROXY_COMMAND", "MANPAGER", "SYSTEMD_PAGER", "GH_PAGER",
                "GH_EDITOR", "GH_BROWSER", "BROWSER"}
EXPORT_WORDS = {"export", "declare", "typeset", "readonly", "local"}

# git subcommand -> (short options, long options) whose value is a command.
GIT_CMD_OPTIONS = {
    "grep": ("O", {"--open-files-in-pager"}),
    "difftool": ("x", {"--extcmd"}),
    "filter-branch": ("", {"--env-filter", "--tree-filter", "--index-filter", "--parent-filter",
                           "--msg-filter", "--commit-filter", "--tag-name-filter"}),
    "clone": ("u", {"--upload-pack"}),
    "fetch": ("", {"--upload-pack"}),
    "pull": ("", {"--upload-pack"}),
    "ls-remote": ("u", {"--upload-pack"}),
    "push": ("", {"--receive-pack", "--exec"}),
    "archive": ("", {"--exec"}),
    "send-email": ("", {"--to-cmd", "--cc-cmd", "--header-cmd", "--sendmail-cmd", "--smtp-server"}),
    "mergetool": ("", {"--tool-cmd"}),
}
# Options of those subcommands whose (optional) value must be attached.
GIT_ATTACHED_ONLY = {"O", "--open-files-in-pager"}


def _option_values(args, short, longs):
    """Values of the given options (-Xval, -X val, --long=val, --long val)."""
    out = []
    j = 0
    while j < len(args):
        t = str(args[j])
        if t == "--":
            break
        if t.startswith("--"):
            name, eq, val = t.partition("=")
            if name in longs:
                if eq:
                    out.append(val)
                elif name not in GIT_ATTACHED_ONLY and j + 1 < len(args):
                    out.append(str(args[j + 1]))
                    j += 1
        elif t.startswith("-") and len(t) > 1:
            for k, ch in enumerate(t[1:], start=1):
                if ch in short:
                    val = t[k + 1 :]
                    if val:
                        out.append(val)
                    elif ch not in GIT_ATTACHED_ONLY and j + 1 < len(args):
                        out.append(str(args[j + 1]))
                        j += 1
                    break
        j += 1
    return out


def env_command_values(seg, core) -> list:
    """Values of command-valued environment variables (GIT_PAGER=..., export
    EDITOR=...) set by this simple command. LESSOPEN's `|` is dropped."""
    out = []
    words = list(seg[: max(len(seg) - len(core), 0)]) if core else list(seg)
    if core and os.path.basename(str(core[0])) in EXPORT_WORDS:
        words += list(core[1:])
    for tok in words:
        name, eq, val = str(tok).partition("=")
        if eq and name in CMD_ENV_VARS and val.strip():
            val = val.lstrip("|-").lstrip("|")
            out.append(val)
    return out


def _git_nested(core):
    """Shell text git itself runs: submodule foreach, rebase -x, bisect run,
    `!` aliases, command-valued -c settings and options that take a command
    (grep -O, difftool -x, filter-branch filters, --upload-pack, ...)."""
    parts = git_parts(core)
    if not parts:
        return []
    sub, args, _chdirs, configs = parts
    out = []
    spec = GIT_CMD_OPTIONS.get(str(sub))
    if spec:
        out.extend(v for v in _option_values(args, spec[0], spec[1]) if v.strip())
    for cfg in configs:
        key, _, val = str(cfg).partition("=")
        if GIT_EXEC_CONFIG_RE.match(key) and val:
            out.append(val[1:] if val.startswith("!") else val)
    if sub == "submodule" and "foreach" in args:
        rest = args[args.index("foreach") + 1 :]
        while rest and str(rest[0]).startswith("-"):
            rest = rest[1:]
        out.append(join_words(rest))
    elif sub == "rebase":
        for j, tok in enumerate(args):
            t = str(tok)
            if t in ("-x", "--exec") and j + 1 < len(args):
                out.append(str(args[j + 1]))
            elif t.startswith("--exec="):
                out.append(t.split("=", 1)[1])
            elif t.startswith("-") and not t.startswith("--") and "x" in t[1:]:
                rest = t[t.index("x") + 1 :]
                out.append(rest or (str(args[j + 1]) if j + 1 < len(args) else ""))
    elif sub == "bisect" and args and str(args[0]) == "run":
        out.append(_requote(args[1:]))
    elif sub == "config":
        vals = [a for a in args if not str(a).startswith("-")]
        if len(vals) >= 2 and GIT_EXEC_CONFIG_RE.match(str(vals[0])):
            val = str(vals[1])
            out.append(val[1:] if val.startswith("!") else val)
    return out


FIND_EXEC = ("-exec", "-execdir", "-ok", "-okdir")


def _find_exec(core):
    """Commands run by find -exec/-execdir/-ok/-okdir."""
    out = []
    j = 0
    while j < len(core):
        if str(core[j]) in FIND_EXEC:
            k = j + 1
            while k < len(core) and str(core[k]) not in (";", "+"):
                k += 1
            out.append(_requote(core[j + 1 : k]))
            j = k
        j += 1
    return out


_POSARG_RE = re.compile(r"\$\{([0-9])\}|\$([0-9])")


def _shell_c_args(core):
    """Words after the script of `bash -c SCRIPT arg0 arg1 ...` ($0, $1, ...)."""
    for j, tok in enumerate(core[1:], start=1):
        t = str(tok)
        if t == "--command" or (t.startswith("-") and not t.startswith("--") and "c" in t[1:]):
            return [str(a) for a in plain_words(core[j + 2 :])]
        if t.startswith("--command="):
            return [str(a) for a in plain_words(core[j + 1 :])]
    return []


def _with_positional(script, args):
    """The script with $0, $1, ... replaced by the words passed after it."""
    def repl(m):
        k = int(m.group(1) or m.group(2))
        if k >= len(args):
            return ""
        val = args[k]
        return val if re.match(r"^[A-Za-z0-9_./:=@%+,-]+$", val) else shlex.quote(val)

    return _POSARG_RE.sub(repl, script)


def _nested_sources(seg, core):
    """Shell text nested in a simple command."""
    nested = list(env_command_values(seg, core))
    if core:
        base = os.path.basename(str(core[0]))
        if base in SHELLS or _maybe_shell(core[0]):
            script = _shell_c_value(core)
            if script is not None:
                nested.append(script)
                args = _shell_c_args(core)
                if args and _POSARG_RE.search(script):
                    nested.append(_with_positional(script, args))
            for j, tok in enumerate(core[1:-1], start=1):
                if tok == "<<<":  # here-string fed to a shell runs as commands
                    nested.append(str(core[j + 1]))
        elif base in ("source", "."):
            toks = [str(t) for t in core]
            if len(toks) > 1 and toks[1] in ("/dev/stdin", "-", "/proc/self/fd/0", "/dev/fd/0") and "<<<" in toks[:-1]:
                nested.append(toks[toks.index("<<<") + 1])
        elif base == "eval":
            nested.append(join_words(core[1:]))
        elif base == "find" or base in FIND_EXEC:  # after `\\;` a second -exec opens its own segment
            nested.extend(_find_exec(core))
        elif base == "git" or base.startswith("git-"):
            nested.extend(_git_nested(core))
    for tok in seg:
        if isinstance(tok, Word):
            nested.extend(tok.substs)
    return nested


# ---------------------------------------------------------------- text fed to a shell


def _literal_feed(src):
    """(text, dynamic) that a pipeline source writes, or None when unknown.

    echo/printf arguments, a here-string, or a here-document (whose body the
    here-document logic already walks; the text is then empty).
    """
    core = _unwrap(src)[0] or (src if "<<<" in src else [])  # zsh: `<<<text | sh` feeds the text
    if not core:
        return None
    base = os.path.basename(str(core[0]))
    toks = [str(t) for t in core]
    writes_args = base in ("echo", "printf")  # they never read their stdin
    if not writes_args and "<<<" in toks[:-1]:
        word = core[toks.index("<<<") + 1]
        return str(word), is_dynamic(word)
    if not writes_args and any(t.startswith("<<") for t in toks):
        return "", False
    if base == "echo":
        args = plain_words(core)[1:]
        while args and re.match(r"^-[neE]+$", str(args[0])):
            args = args[1:]
        text = " ".join(str(a) for a in args)
    elif base == "printf":
        args = plain_words(core)[1:]
        if args and str(args[0]) == "--":
            args = args[1:]
        if args and str(args[0]) == "-v":
            return "", False
        if not args:
            return "", False
        fmt, rest = str(args[0]), [str(a) for a in args[1:]]
        text = re.sub(r"%[-#0 +]*[0-9]*(?:\.[0-9]+)?[sbdq]", lambda _m: rest.pop(0) if rest else "", fmt)
        if rest:
            text += "\n" + " ".join(rest)
    else:
        return None
    text = text.replace("\\n", "\n").replace("\\t", "\t")
    return text, any(is_dynamic(a) for a in plain_words(core)[1:])


def _maybe_shell(word) -> bool:
    """A computed command word ($SHELL, "$(which bash)") could be a shell."""
    return is_dynamic(word) and literal_tail(word) is None


def _stdin_shell(core, wrappers, piped):
    """What feeds this command code: 'stdin', 'procsub' or None."""
    if not core:
        return None
    base = os.path.basename(str(core[0]))
    args = core[1:]
    if base in ("source", "."):
        if args and (args[0].procsub if isinstance(args[0], Word) else False):
            return "procsub"
        if args and str(args[0]) in ("/dev/stdin", "-", "/proc/self/fd/0"):
            return "stdin" if piped else None
        return None
    if base not in SHELLS and not _maybe_shell(core[0]):
        return None
    if "xargs" in wrappers and piped:
        return "stdin"
    if _shell_c_value(core) is not None:
        return None
    j = 0
    while j < len(args):
        t = str(args[j])
        if is_fd_word(args[j]) and t != "0":
            j += 3  # `2>f`: not the script and not stdin
            continue
        if is_fd_word(args[j]):
            j += 1
            continue
        if isinstance(args[j], Word) and args[j].procsub:
            return "procsub"
        if t == "<" and j + 1 < len(args):
            if isinstance(args[j + 1], Word) and args[j + 1].procsub:
                return "procsub"
            return None  # bash < script.sh: a file (see README Limits)
        if t in ("-o", "+o", "-O", "+O", "--rcfile", "--init-file"):
            j += 2
            continue
        if t.startswith("-") or t.startswith("+"):
            j += 1
            continue
        if is_redirect(args[j]):
            j += 2
            continue
        if t in ("/dev/stdin", "/proc/self/fd/0"):
            break
        return None  # bash script.sh
    return "stdin" if piped else None


def _procsub_feed(core):
    for tok in core[1:]:
        if isinstance(tok, Word) and tok.procsub and tok.substs:
            segs = _split_tokens(_tokenize_text(_prepass_full(tok.substs[0])[0]))
            if len(segs) == 1:
                return _literal_feed(segs[0])
            return None
    return None


# ---------------------------------------------------------------- walking


def _walk(command: str, depth: int):
    """Yield events for every simple command in the text:

    ("seg", raw_tokens, info): info has core (wrappers stripped), env
        (same-line variables), wrappers, piped (stdin comes from a pipe) and
        feed ((text, dynamic) the pipe source writes, or None).
    ("body", kind, text): a here-document body that is not shell.
        depth, first, ops and next_ops place it: the nesting level, the first
        command of its text, the separators before and after it.
    ("bodies", depth, None): the here-documents of the text follow.
    ("opaque", kind, raw_tokens): a shell reads code the guard cannot see
        (`curl ... | sh`, `bash <(cat x)`, `echo "$X" | bash`).

    Assignments on the line are resolved and the resolved text is walked
    as well. Text nested deeper than MAX_DEPTH, or too much of it, raises
    WalkLimit.
    """
    if depth == 0:
        _start_work()
    if depth > MAX_DEPTH:
        if not command.strip():
            return
        raise WalkLimit("shell text is nested too deeply")
    resolved, env = _resolve(command, depth == 0)
    texts = [command] if resolved == command else [command, resolved]
    for text in texts:
        yield from _walk_text(text, depth, env)


MAX_PATTERNS = 200


def _case_pattern(items, idx) -> bool:
    """True when the segment is one alternative of a `case` pattern: single words joined
    by `|` up to a `)`. A command of two words is never taken for a pattern."""
    for k in range(idx, min(idx + MAX_PATTERNS, len(items) - 1)):
        ops = items[k + 1][1]
        if len(items[k][0]) != 1:
            return False
        if ops[0].startswith(")"):
            return True
        if ops != ["|"]:
            return False
    return False


def _walk_text(text: str, depth: int, env: dict):
    _spend(len(text), 1)
    pre, bodies = _prepass_full(text)
    aliases: dict[str, str] = {}
    prev = None
    items = _split_with_ops(_tokenize_text(pre))
    case_depth = 0
    expect_pattern = False
    expect_in = False  # `case WORD` ended its line before `in`
    for idx, (seg, ops) in enumerate(items):
        core, wrapper_texts, wrappers = _unwrap(seg)
        # case WORD in PATTERN) ...;; PATTERN|PATTERN) ...;; esac
        next_ops = items[idx + 1][1] if idx + 1 < len(items) else []
        if case_depth and any(";;" in o or ";&" in o for o in ops):
            expect_pattern = True
        if core and str(core[0]) == "case" and not is_dynamic(core[0]):
            case_depth += 1
            # The first pattern stands in this segment (`case a in a`) unless `in` is its last word.
            words = [str(w) for w in core]
            expect_in = "in" not in words[2:]
            in_last = not expect_in and "in" not in words[2:-1]
            expect_pattern = in_last or (not expect_in and next_ops[:1] == ["|"])
        elif expect_in:  # `in`, `in a` or, after a word that is no `case`, any command
            expect_in = False
            expect_pattern = bool(core) and str(core[0]) == "in" and (len(core) == 1 or next_ops[:1] == ["|"])
        elif core and str(core[0]) == "esac" and case_depth:
            case_depth -= 1
            expect_pattern = False
        elif case_depth and expect_pattern and _case_pattern(items, idx):
            if next_ops[0].startswith(")"):
                expect_pattern = False
            core, wrapper_texts, wrappers = [], [], []
        else:  # not a pattern, so a command: only the next `;;` brings patterns again
            expect_pattern = False
        piped = any(o in ("|", "|&") for o in ops)
        feed = _literal_feed(prev) if piped and prev is not None else None
        info = {"core": core, "env": env, "wrappers": wrappers, "piped": piped, "feed": feed,
                "depth": depth, "first": idx == 0, "ops": ops, "next_ops": next_ops}
        yield ("seg", seg, info)
        prev = seg
        texts = list(wrapper_texts)
        if core and os.path.basename(str(core[0])) == "alias":
            for arg in core[1:]:
                name, eq, val = str(arg).partition("=")
                if eq:
                    aliases[name] = val
                    texts.append(val)
        elif core and str(core[0]) in aliases:
            texts.append(aliases[str(core[0])] + " " + _requote(core[1:]))
        texts.extend(_nested_sources(seg, core))
        for inner in texts:
            yield from _walk(inner, depth + 1)
        if "xargs" in wrappers and core and feed is not None and feed[0].strip():
            yield from _walk_xargs(seg, core, feed[0], depth)
        fed = _stdin_shell(core, wrappers, piped)
        if fed:
            src = _procsub_feed(core) if fed == "procsub" else feed
            if src is not None:
                yield from _walk(src[0], depth + 1)
            if src is None or src[1]:
                yield ("opaque", fed, seg)
    if bodies:
        yield ("bodies", depth, None)
    for kind, body, quoted in bodies:
        if kind == "shell":
            yield from _walk(body, depth + 1)
            continue
        if not quoted:
            # <<EOF (unquoted) runs $(...) and backticks in the body.
            masked = re.sub(r"\\[\\$`]", "\0\0", body)
            for a, b, _inner in _subst_spans(masked):
                inner = body[a:b]
                inner = inner[2:-1] if inner.startswith("$(") else inner[1:-1]
                if inner.strip():
                    yield from _walk(inner, depth + 1)
        yield ("body", kind, body)


def _xargs_replace(seg):
    """The -I / -i / --replace string of an xargs wrapper, else None."""
    for j, tok in enumerate(seg):
        t = str(tok)
        if t == "-I" and j + 1 < len(seg):
            return str(seg[j + 1])
        if t.startswith("-I") and len(t) > 2:
            return t[2:]
        if t == "-i" or t == "--replace":
            return "{}"
        if t.startswith("-i") and len(t) > 2 and "xargs" in [os.path.basename(str(x)) for x in seg[:j]]:
            return t[2:]
        if t.startswith("--replace="):
            return t.split("=", 1)[1] or "{}"
    return None


def _walk_xargs(seg, core, feed_text, depth):
    """`echo merge 1 | xargs gh pr`: walk the command with the literal input
    put where xargs puts it (appended, or in place of the -I string)."""
    repl = _xargs_replace(seg)
    lines = [ln for ln in feed_text.splitlines() if ln.strip()][:16]
    for line in lines:
        if repl:
            toks = [sub_word(t, str(t).replace(repl, line)) if repl in str(t) else t for t in core]
            text = _requote(toks)
        else:
            text = _requote(core) + " " + line
        yield from _walk(text, depth + 1)


def split_commands(command: str) -> list[list[str]]:
    """Every simple command in the text, wrappers stripped, nested shells included.

    Each item is the token list of one command, starting at the command word.
    """
    return [event[2]["core"] for event in _walk(command, 0) if event[0] == "seg" and event[2]["core"]]


def command_infos(command: str) -> list[dict]:
    """Like split_commands, with the raw segment and its info (see _walk)."""
    out = []
    for event in _walk(command, 0):
        if event[0] == "seg":
            info = dict(event[2])
            info["raw"] = event[1]
            out.append(info)
    return out


def command_passes(command: str) -> list[list[tuple]]:
    """The _walk events of the line as typed and, when it differs, of the line with its
    own variables filled in: one list per pass, so a caller that follows `cd` starts
    each pass from the payload cwd."""
    _start_work()
    resolved, env = _resolve(command, True)
    texts = [command] if resolved == command else [command, resolved]
    return [list(_walk_text(text, 0, env)) for text in texts]


def raw_segments(command: str) -> list[list[str]]:
    """Segments with wrappers kept (for path scanning). Nested shells included."""
    return [event[1] for event in _walk(command, 0) if event[0] == "seg"]


def code_bodies(command: str) -> list[str]:
    """Bodies of here-documents read by an interpreter (python <<X, node <<X)."""
    return [event[2] for event in _walk(command, 0) if event[0] == "body" and event[1] == "code"]


def opaque_feeds(command: str) -> list[tuple[str, list]]:
    """(kind, raw segment) for each shell that reads code the guard cannot see."""
    return [(event[1], event[2]) for event in _walk(command, 0) if event[0] == "opaque"]


FD_WORD_RE = re.compile(r"^(?:[0-9]+-?|-)$")


def is_fd_dup(op, word) -> bool:
    """True when `op word` duplicates or closes a file descriptor (`2>&1`,
    `>&2`, `1>&-`, `>&3-`) instead of naming a file. The tokenizer splits
    `2>&1` into `2`, `>&`, `1`; only `>&` (not `&>`) takes an fd number.
    `>& file` and `&> file` still write the file."""
    return str(op).rstrip("|").endswith(">&") and bool(FD_WORD_RE.match(str(word)))


# Programs whose last plain argument (or -t value) is written, and programs
# that write every plain argument. Used by ship-guard and public-safe-guard.
COPY_LIKE = {"cp", "mv", "install", "ln", "rsync"}
WRITE_ALL_ARGS = {"tee", "truncate", "chmod", "chown", "touch", "rm", "unlink", "shred"}


# Flags without a value may stand before the `i` (`sed -Ei`, `sed -ni`, `perl -0pi`). GNU sed: `--i` is `--in-place`.
IN_PLACE_RE = {"sed": re.compile(r"-[nErsuz]*i|--i"), "perl": re.compile(r"-[acfglnpsStTuUwWX0-9]*i")}


def edits_in_place(cmd) -> bool:
    """`sed -i`, `perl -pi` and their other spellings: the file arguments are written."""
    rx = IN_PLACE_RE.get(os.path.basename(str(cmd[0]))) if cmd else None
    return bool(rx) and any(rx.match(str(a)) for a in _plain_args(cmd))


def write_targets(info: dict) -> list:
    """Paths a Bash command writes: redirect targets and writer arguments.

    `info` is one item of command_infos(). The words are returned as they
    stand (Word objects or text); callers expand them with expand_path().
    """
    raw = info["raw"]
    targets = [raw[k + 1] for k, t in enumerate(raw[:-1])
               if is_redirect(t) and ">" in str(t) and not is_fd_dup(t, raw[k + 1])]
    cmd = info["core"]
    if not cmd:
        return targets
    base = os.path.basename(str(cmd[0]))
    args = _plain_args(cmd)
    plain = [a for a in args if not str(a).startswith("-")]
    if base in WRITE_ALL_ARGS:
        targets.extend(plain)
    elif base in COPY_LIKE:
        for k, a in enumerate(args):
            if str(a) in ("-t", "--target-directory") and k + 1 < len(args):
                targets.append(args[k + 1])
            elif str(a).startswith("--target-directory="):
                targets.append(str(a).split("=", 1)[1])
        if plain:
            targets.append(plain[-1])
    elif edits_in_place(cmd):
        targets.extend(plain)
    elif base == "dd":
        targets.extend(str(a)[3:] for a in args if str(a).startswith("of="))
    return targets


# ---------------------------------------------------------------- dynamic command words

SUSPECT_RE = re.compile(r"\bwhich\b|\bcommand\s+-[vV]\b|\btype\s+-[aPpt]|\bwhereis\b|\bhash\b|\bcompgen\b")
TOOL_WORD_RE = re.compile(r"(?<![\w.-])(git|gh|sops|r?age)(?![\w-])")


def could_be_tool(word, env: dict) -> bool:
    """True when a computed word could turn into git, gh, sops or age:
    it looks a program up (which, command -v, ...), names one of them, uses
    a variable assigned to one of them on this line, or is a glob/brace
    pattern that matches one of them."""
    text = str(word)
    if SUSPECT_RE.search(text) or TOOL_WORD_RE.search(text):
        return True
    for m in re.finditer(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)", text):
        val = env.get(m.group(1))
        if val is None:
            continue
        val = val[0] if isinstance(val, tuple) else val
        if SUSPECT_RE.search(val) or TOOL_WORD_RE.search(val):
            return True
        if has_glob(val) and any(fnmatch.fnmatchcase(t, os.path.basename(v)) for v in val.split() for t in TOOLS):
            return True
    if isinstance(word, Word) and word.globs and not word.expands:
        for alt in brace_expand(text):
            if any(fnmatch.fnmatchcase(t, os.path.basename(alt)) for t in TOOLS):
                return True
    return False


def command_word(cmd):
    """(name, dynamic) for the command word of a stripped command.

    name is the basename the shell will run when it is known (also for
    `$(...)/tools/x`, whose file name is literal); dynamic is True when the
    word is computed and its name cannot be known.
    """
    if not cmd:
        return "", False
    word = cmd[0]
    if not is_dynamic(word):
        return os.path.basename(str(word)), False
    tail = literal_tail(word)
    if tail is not None:
        return tail, False
    return None, True


# ---------------------------------------------------------------- lanes


def lane_paths(cmds_or_infos, cwd, project):
    """Paths a command moves into: cd/pushd targets, git -C/--git-dir/
    --work-tree values and GIT_DIR=/GIT_WORK_TREE= assignments."""
    paths = []
    for item in cmds_or_infos:
        cmd = item["core"] if isinstance(item, dict) else item
        raw = item.get("raw", cmd) if isinstance(item, dict) else cmd
        for tok in raw:
            m = re.match(r"^(GIT_DIR|GIT_WORK_TREE)=(.+)$", str(tok))
            if m:
                paths.append(expand_path(m.group(2), cwd, project))
        if not cmd:
            continue
        args = [a for a in cd_call(cmd)[1] if not str(a).startswith("-")]
        if args:
            paths.append(expand_path(str(args[0]), cwd, project))
        parts = git_parts(cmd)
        if parts:
            for c in parts[2]:
                paths.append(expand_path(str(c), cwd, project))
    return paths


def is_lane(payload, infos, cwd, project) -> bool:
    """A lane call: a subagent, a cwd inside .tmp-session/wt/, or a command
    that moves into it."""
    if is_subagent(payload):
        return True
    wt = wt_root(project)
    if is_under(cwd, wt):
        return True
    return any(is_under(p, wt) for p in lane_paths(infos, cwd, project))


# ---------------------------------------------------------------- git / gh


GIT_OPTS_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix", "--config-env"}


def git_parts(cmd: list):
    """For a git command return (subcommand, args, chdirs, configs); else None.

    chdirs are the -C, --git-dir and --work-tree values; configs are the -c
    and --config-env values (key=value). `git-push` style binaries (also
    /usr/lib/git-core/git-push) count as `git push`.
    """
    if not cmd:
        return None
    base = os.path.basename(str(cmd[0]))
    if base.startswith("git-") and len(base) > 4:
        return (base[4:], list(cmd[1:]), [], [])
    if base != "git":
        return None
    i = 1
    chdirs: list = []
    configs: list = []
    while i < len(cmd) and str(cmd[i]).startswith("-"):
        tok = str(cmd[i])
        if tok in GIT_OPTS_WITH_VALUE and i + 1 < len(cmd):
            if tok in ("-C", "--git-dir", "--work-tree"):
                chdirs.append(cmd[i + 1])
            elif tok in ("-c", "--config-env"):
                configs.append(cmd[i + 1])
            i += 2
            continue
        if tok.startswith("--git-dir=") or tok.startswith("--work-tree="):
            chdirs.append(sub_word(cmd[i], tok.split("=", 1)[1]))
        elif tok.startswith("--config-env="):
            configs.append(sub_word(cmd[i], tok.split("=", 1)[1]))
        elif tok.startswith("-c") and len(tok) > 2:
            configs.append(sub_word(cmd[i], tok[2:]))
        i += 1
    if i >= len(cmd):
        return ("", [], chdirs, configs)
    return (cmd[i], list(cmd[i + 1 :]), chdirs, configs)


def git_global_words(cmd: list) -> list:
    """The global-option words of a git command (before the subcommand)."""
    out = []
    i = 1
    while i < len(cmd) and str(cmd[i]).startswith("-"):
        out.append(cmd[i])
        if str(cmd[i]) in GIT_OPTS_WITH_VALUE and i + 1 < len(cmd):
            out.append(cmd[i + 1])
            i += 1
        i += 1
    return out


def long_opt(tok: str, full: str) -> bool:
    """True when tok is the long option `full` or an abbreviation git accepts.

    git takes any unique prefix of a long option (`git reset --h` is
    `--hard`, `git clean --f` is `--force`), so every prefix of at least
    one letter counts. An `=value` tail is ignored.
    """
    tok = str(tok)
    if not tok.startswith("--"):
        return False
    name = tok.split("=", 1)[0]
    return len(name) >= 3 and full.startswith(name)


GH_GLOBAL_WITH_VALUE = {"-R", "--repo", "--hostname"}


def gh_parts(cmd: list):
    """For a gh command return (group, sub, args); else None.

    `gh pr merge 3` -> ("pr", "merge", ["3"]); `gh api x` -> ("api", None, ["x"]).
    """
    if not cmd or os.path.basename(str(cmd[0])) != "gh":
        return None
    i = 1
    while i < len(cmd) and str(cmd[i]).startswith("-"):
        i += 2 if str(cmd[i]) in GH_GLOBAL_WITH_VALUE else 1
    if i >= len(cmd):
        return ("", None, [])
    group = cmd[i]
    rest = list(cmd[i + 1 :])
    if group in ("api", "search", "help", "version", "status", "browse", "completion"):
        return (group, None, rest)
    j = 0
    while j < len(rest) and str(rest[j]).startswith("-"):
        j += 2 if str(rest[j]) in GH_GLOBAL_WITH_VALUE else 1
    if j >= len(rest):
        return (group, None, rest)
    return (group, rest[j], rest[:j] + rest[j + 1 :])


# gh api flags: short letters that take a value, and those that do not.
GH_API_SHORT_VALUE = set("XHfFqtp")
GH_API_LONG_VALUE = {"--header", "--jq", "--template", "--hostname", "--preview", "--cache", "--method",
                     "--field", "--raw-field", "--input"}


def gh_api_request(args: list) -> dict:
    """Parse `gh api` arguments into {endpoint, method, fields, input}.

    Understands -X PUT, -XPUT, -X=PUT, combined short flags (-iXPUT,
    -iX PUT), --method PUT and --method=PUT. Values keep their Word flags,
    so callers can tell a literal from a shell expansion.
    """
    out = {"endpoint": None, "method": None, "fields": [], "input": None}

    def take(flag, value):
        if flag in ("X", "--method"):
            out["method"] = value
        elif flag in ("f", "F", "--field", "--raw-field"):
            out["fields"].append(value)
        elif flag == "--input":
            out["input"] = value

    i = 0
    n = len(args)
    while i < n:
        tok = args[i]
        t = str(tok)
        nxt = args[i + 1] if i + 1 < n else ""
        if t == "--":
            if out["endpoint"] is None and i + 1 < n:
                out["endpoint"] = args[i + 1]
            break
        if t.startswith("--"):
            name, eq, val = t.partition("=")
            if name in GH_API_LONG_VALUE:
                take(name, sub_word(tok, val) if eq else nxt)
                i += 1 if eq else 2
                continue
            i += 1
            continue
        if t.startswith("-") and len(t) > 1:
            letters = t[1:]
            step = 1
            for k, ch in enumerate(letters):
                if ch in GH_API_SHORT_VALUE:
                    val = letters[k + 1 :]
                    if val.startswith("=") and ch == "X":
                        val = val[1:]
                    if val:
                        take(ch, sub_word(tok, val))
                    else:
                        take(ch, nxt)
                        step = 2
                    break
            i += step
            continue
        if out["endpoint"] is None:
            out["endpoint"] = tok
        i += 1
    if out["method"] is not None:
        method = out["method"]
        upper = sub_word(method, str(method).upper()) if isinstance(method, Word) else str(method).upper()
        out["method"] = upper
    return out


def normalize_endpoint(endpoint: str) -> str:
    """Endpoint path as GitHub routes it: no scheme/host, query, fragment,
    percent-encoding, doubled slashes or dot segments."""
    ep = str(endpoint or "")
    ep = re.sub(r"^[A-Za-z][A-Za-z0-9+.-]*://[^/]*", "", ep)
    ep = ep.split("?", 1)[0].split("#", 1)[0]
    ep = unquote(ep)
    ep = re.sub(r"/{2,}", "/", ep)
    if ep:
        ep = posixpath.normpath("/" + ep)
    ep = ep.strip("/")
    return re.sub(r"^api/v3/", "", ep)


# ---------------------------------------------------------------- text words (not file names)

MESSAGE_OPTS = {"-m", "--message", "-b", "--body", "-t", "--title", "--subject", "--notes"}
# Commands whose MESSAGE_OPTS values are text, never a file name.
MESSAGE_GIT_SUBS = {"commit", "tag", "notes", "stash", "merge", "revert", "cherry-pick"}
# grep-like programs: short options that take a value (the pattern is not a file name).
PATTERN_PROGS = {
    "grep": "ABCDdefm", "egrep": "ABCDdefm", "fgrep": "ABCDdefm", "rgrep": "ABCDdefm", "zgrep": "ABCDdefm",
    "rg": "ABCEefgjMmrTt", "ag": "ABCGgm", "ack": "ABCgm", "git-grep": "ABCefm",
    "sed": "efl", "awk": "fvF", "gawk": "fvF", "mawk": "fvF",
}
PATTERN_FILE_OPTS = {"-f", "--file", "--regexp-file"}
# Programs that only look at names or metadata, never at file contents:
# a .env or key name next to them is not a read (folders still count).
NAME_ONLY = {"test", "[", "[[", "ls", "stat", "realpath", "readlink", "basename", "dirname"}
NAME_ONLY_GIT = {"check-ignore", "ls-files"}


def prog_name(cmd) -> str:
    """Program name of a stripped command; `git grep` counts as git-grep."""
    if not cmd:
        return ""
    base = os.path.basename(str(cmd[0]))
    if base == "git":
        parts = git_parts(cmd)
        if parts and str(parts[0]) == "grep":
            return "git-grep"
    return base


def text_word_indexes(cmd, name_only: bool = True) -> set:
    """Indexes (in cmd) of words that are text, not file names: message
    values of git commit/tag/... and gh, and the pattern or script of
    grep-like programs, sed and awk. With name_only, every argument of a
    program that only looks at names (ls, stat, test, ...) counts as text
    too; pass False when listing a folder's names already matters."""
    out = set()
    if not cmd:
        return out
    base = os.path.basename(str(cmd[0]))
    parts = git_parts(cmd) if base == "git" else None
    if name_only and (base in NAME_ONLY or (parts and str(parts[0]) in NAME_ONLY_GIT)):
        return set(range(1, len(cmd)))
    if base == "gh" or (parts and str(parts[0]) in MESSAGE_GIT_SUBS):
        for k in range(1, len(cmd)):
            if str(cmd[k - 1]) in MESSAGE_OPTS:
                out.add(k)
    prog = prog_name(cmd)
    value_short = PATTERN_PROGS.get(prog)
    if value_short is None:
        return out
    start = 1
    if prog == "git-grep":
        start = next((k for k in range(1, len(cmd)) if str(cmd[k]) == "grep"), len(cmd) - 1) + 1
    explicit = False
    first_pos = None
    k = start
    while k < len(cmd):
        t = str(cmd[k])
        if t == "--":
            if first_pos is None and k + 1 < len(cmd):
                first_pos = k + 1
            break
        if t.startswith("--"):
            name = t.split("=", 1)[0]
            if name in ("--regexp", "--expression"):
                explicit = True
                if "=" not in t and k + 1 < len(cmd):
                    out.add(k + 1)
                    k += 1
                else:
                    out.add(k)
            elif name in PATTERN_FILE_OPTS:
                explicit = True
                k += 0 if "=" in t else 1
            k += 1
            continue
        if is_fd_word(cmd[k]):
            k += 1
            continue
        if t.startswith("-") and len(t) > 1:
            for j, ch in enumerate(t[1:], start=1):
                if ch in value_short:
                    attached = t[j + 1 :]
                    if ch == "e" or (prog in ("awk", "gawk", "mawk") and ch == "v"):
                        explicit = explicit or ch == "e"
                        if attached:
                            out.add(k)
                        elif k + 1 < len(cmd):
                            out.add(k + 1)
                    elif ch == "f":
                        explicit = True
                    if not attached:
                        k += 1
                    break
            k += 1
            continue
        if is_redirect(cmd[k]):
            k += 2
            continue
        if first_pos is None:
            first_pos = k
        k += 1
    if not explicit and first_pos is not None:
        out.add(first_pos)
    return out


# ---------------------------------------------------------------- helpers for the working-rule hooks
#
# The guards above protect secrets and the ship path and fail closed. The hooks
# below them (shell-guard, clock-guard, claude-link-guard, mail-guard) guard
# working rules taken from the lesson log. They fail open on a bug (a note on
# stderr), so a mistake in one of them never stops all work.


def own_cwds(infos, cwd: str, project: str, home: str | None = None) -> list:
    """For each command, the one folder it runs in when the line is a plain chain:
    the payload cwd, moved by each literal cd/pushd before it. `cd 12>f` is the folder `12` when
    it exists on disk, else HOME."""
    home = home or home_dir()
    current = cwd
    out = []
    for info in infos:
        out.append(current)
        cmd = info["core"] if isinstance(info, dict) else info
        target = cd_target(cmd, home)
        digit = digit_folder(cmd)
        if digit and os.path.isdir(os.path.join(current, digit)):
            target = digit
        if target is not None:
            current = expand_path(target, current, project, home)
    return out


def _op_kind(ops) -> str:
    """How a command is joined to the one before it: and, or, pipe, seq, bg or ''."""
    text = "".join(str(o) for o in ops).replace("(", "").replace(")", "")
    if "&&" in text:
        return "and"
    if "||" in text:
        return "or"
    if "|" in text:
        return "pipe"
    if ";" in text:
        return "seq"
    if "&" in text:
        return "bg"
    return ""


def top_items(command: str) -> list:
    """The simple commands of the text itself, in order, without walking nested shells.

    Each item: raw (tokens), core (wrappers stripped), wrappers, nested (shell text the
    wrappers or `bash -c` run), op (how it joins the command before it: and, or, pipe,
    seq, bg or ''), depth (subshell depth from parentheses). Newlines count as `;`.
    """
    out = []
    depth = 0
    _start_work()
    for seg, ops in _split_with_ops(_tokenize_text(_prepass_full(command)[0])):
        joined = "".join(str(o) for o in ops)
        depth = max(0, depth + joined.count("(") - joined.count(")"))
        core, nested, wrappers = _unwrap(seg)
        if core and os.path.basename(str(core[0])) in SHELLS:
            script = _shell_c_value(core)
            if script:
                nested = list(nested) + [script]
        out.append({"raw": seg, "core": core, "wrappers": wrappers, "nested": nested,
                    "op": _op_kind(ops), "depth": depth})
    return out


def ends_in_background(command: str) -> bool:
    """True when the text ends with a lone `&` (the last command runs in the background)."""
    _start_work()
    text = _prepass(command).rstrip()
    return text.endswith("&") and not text.endswith("&&")


def warn(name: str, message: str, event: str = "PreToolUse") -> None:
    """Allow the call with a note: stderr for the log, and a JSON answer so Claude Code
    shows the note to the user (systemMessage) and passes it to the model
    (hookSpecificOutput.additionalContext, a documented PreToolUse and SessionStart
    field; checked against code.claude.com/docs/en/hooks on 2026-12-18). No permission
    decision is given, so the normal permission flow stays."""
    text = f"{name}: {message}".rstrip()
    sys.stderr.write(text + "\n")
    sys.stdout.write(json.dumps({"systemMessage": text,
                                 "hookSpecificOutput": {"hookEventName": event, "additionalContext": text}}))
    sys.stdout.write("\n")
    sys.exit(0)


def run_open_guard(name: str, check) -> None:
    """Run check(payload) -> (block reason or None, [warnings]).

    Bad input blocks, as in the other hooks, and so does a command that is too complex
    to read (TOO_COMPLEX). An unexpected error allows the call
    with a note on stderr: these hooks guard working rules, not secrets."""
    payload = read_payload()
    try:
        reason, notes = check(payload)
    except TOO_COMPLEX:
        block(f"{name}: {TOO_COMPLEX_HOW}")
    except Exception as exc:  # noqa: BLE001 - fail open on a hook bug
        sys.stderr.write(f"{name}: guard error ({type(exc).__name__}: {exc}); allowing the call, fix the hook\n")
        sys.exit(0)
    if reason:
        block(f"{name}: {reason}")
    if notes:
        warn(name, " | ".join(notes))
    sys.exit(0)


# ---------------------------------------------------------------- workspace repos (no PyYAML)

MANIFEST_ENTRY_RE = re.compile(r"^\s*-\s*\{(.*)\}\s*(?:#.*)?$")
MANIFEST_ORG_RE = re.compile(r"^org:\s*['\"]?([A-Za-z0-9._-]+)['\"]?\s*(?:#.*)?$")
PRIVATE_OVERLAY = os.path.join("private", "ops", "repos.private.yaml")
DEFAULT_ORG = "nghiep-pham-ecosys"


def workspace_root(project: str) -> str:
    """The workspace root: `project` without a `.tmp-session/wt/<lane>` tail."""
    root = os.path.normpath(project)
    marker = os.sep + WT_REL
    idx = root.find(marker + os.sep)
    if idx < 0 and root.endswith(marker):
        idx = len(root) - len(marker)
    return root[:idx] if idx > 0 else root


def _manifest_lines(path: str):
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read().splitlines()
    except OSError:
        return None


def workspace_repos(project: str):
    """(org, [(name, real path, visibility)]) from repos.yaml plus the private overlay.

    The same rule as tools/ship/_provenance.repo_visibility, read without PyYAML
    (the hook-tests CI job has none): one flow mapping per line. Returns
    (DEFAULT_ORG, None) when repos.yaml cannot be read, so callers treat every
    repo as public.
    """
    root = workspace_root(project)
    lines = _manifest_lines(os.path.join(root, "repos.yaml"))
    if lines is None:
        return DEFAULT_ORG, None
    org = DEFAULT_ORG
    out = []
    overlay = _manifest_lines(os.path.join(root, PRIVATE_OVERLAY)) or []
    for line in lines + overlay:
        m = MANIFEST_ORG_RE.match(line)
        if m:
            org = org if out else m.group(1)
            continue
        m = MANIFEST_ENTRY_RE.match(line)
        if not m:
            continue
        fields = {}
        for part in m.group(1).split(","):
            key, sep, val = part.partition(":")
            if sep:
                fields[key.strip()] = val.strip().strip("'\"")
        if fields.get("name") and fields.get("path") and fields.get("visibility"):
            real = os.path.realpath(os.path.join(root, fields["path"]))
            out.append((fields["name"], real, fields["visibility"].lower()))
    return org, out


def git_repo_root(start: str):
    """The nearest folder at or above `start` that holds .git (folder or file), else None."""
    d = os.path.realpath(start)
    while not os.path.isdir(d):
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent
    while True:
        if os.path.exists(os.path.join(d, ".git")):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def git_main_root(root: str):
    """For a linked worktree (.git is a file), the work tree of the repo it was made from."""
    dotgit = os.path.join(root, ".git")
    if not os.path.isfile(dotgit):
        return None
    try:
        with open(dotgit, encoding="utf-8") as fh:
            first = fh.readline().strip()
    except OSError:
        return None
    if not first.startswith("gitdir:"):
        return None
    gitdir = first[len("gitdir:"):].strip()
    if not os.path.isabs(gitdir):
        gitdir = os.path.join(root, gitdir)
    common = gitdir
    try:
        with open(os.path.join(gitdir, "commondir"), encoding="utf-8") as fh:
            rel = fh.read().strip()
        common = rel if os.path.isabs(rel) else os.path.join(gitdir, rel)
    except OSError:
        pass
    common = os.path.realpath(common)
    return os.path.dirname(common) if os.path.basename(common) == ".git" else None


def visibility_of_folder(folder: str, project: str):
    """(visibility, repo name or a note) of the git repo that holds `folder`.

    A lane worktree counts as the repo it was made from. A repo that is not in
    repos.yaml or the overlay, or an unreadable manifest, counts as public.
    Returns (None, None) when the folder is in no git repo.
    """
    root = git_repo_root(folder)
    if root is None:
        return None, None
    _org, repos = workspace_repos(project)
    if repos is None:
        return "public", "(repos.yaml unreadable, so treated as public)"
    cands = {root}
    main = git_main_root(root)
    if main:
        cands.add(main)
    found = [(vis, name) for name, path, vis in repos if path in cands]
    for vis, name in found:
        if vis == "public":
            return "public", name
    if found:
        return found[0]
    return "public", f"{os.path.basename(root)} (not in repos.yaml, so treated as public)"


def visibility_of_name(repo: str, project: str):
    """(visibility, name) of `owner/name` or `name`; another org or an unknown repo is public."""
    org, repos = workspace_repos(project)
    owner, slash, name = repo.strip().rstrip("/").rpartition("/")
    if not slash:
        owner, name = org, repo.strip()
    if name.endswith(".git"):
        name = name[:-4]
    owner = owner.rsplit("/", 1)[-1].rsplit(":", 1)[-1]
    if repos is None:
        return "public", name
    if owner.lower() != org.lower():
        return "public", f"{owner}/{name}"
    for entry, _path, vis in repos:
        if entry.lower() == name.lower():
            return vis, entry
    return "public", name


GITHUB_URL_RE = re.compile(
    r"(?i)(?:https?://(?:[^/@\s]+@)?github\.com/|ssh://git@github\.com/|(?:git@)?github\.com:)"
    r"([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?")
REMOTE_TIMEOUT = 3  # seconds


def remote_urls(root: str):
    """Every fetch and push URL of every remote, as git uses them (`insteadOf` applied).

    [] when the repo has no remote; None when git fails or times out."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        proc = subprocess.run(["git", "-C", root, "remote", "-v"], capture_output=True, text=True,
                              errors="replace", env=env, timeout=REMOTE_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return [re.sub(r" \((?:fetch|push)\).*$", "", line.partition("\t")[2]) for line in proc.stdout.splitlines()]


def visibility_by_remote(folder: str, project: str):
    """(visibility, repo name or a note) of the repo that holds `folder`, from its git remote.

    "private" only when every remote URL is exactly a private repo of repos.yaml or the
    overlay. A path listed as public stays public, whatever the remote says. A repo
    without a remote follows visibility_of_folder. Any doubt (missing folder, git error,
    unknown URL, repo or visibility) is public. (None, None) when there is no git repo.
    """
    if not os.path.exists(folder):
        return "public", "(the folder does not exist yet, so treated as public)"
    root = git_repo_root(folder)
    if root is None:
        return None, None
    vis, name = visibility_of_folder(folder, project)
    _org, repos = workspace_repos(project)
    if repos is None or (vis != "private" and any(name == entry for entry, _path, _vis in repos)):
        return "public", name
    urls = remote_urls(root)
    if urls is None:
        return "public", "(git could not read its remote, so treated as public)"
    for url in urls:
        m = GITHUB_URL_RE.fullmatch(url.strip())
        if not m:
            return "public", "(its remote is not a known GitHub URL, so treated as public)"
        vis, name = visibility_of_name(f"{m.group(1)}/{m.group(2)}", project)
        if vis != "private":
            return "public", name
    return vis, name


# ---------------------------------------------------------------- local denylist and claude.ai links
# Shared by public-safe-guard, notion-guard and claude-link-guard. The denylist is read, never printed.

DENYLIST_ENV = "PUBLIC_SAFE_GUARD_DENYLIST"
DENYLIST_REL = os.path.join(".config", "nghiep-pham-ecosys", "denylist.txt")
CLAUDE_LINK_RE = re.compile(r"(?i)(?<![\w-])(?:https?://)?(?:[\w-]+\.)*claude\.ai/[^\s\"'<>)\]]*")


def denylist_path() -> str:
    return os.environ.get(DENYLIST_ENV) or os.path.join(home_dir(), DENYLIST_REL)


def load_denylist(name: str):
    """Casefolded terms, or None with a one-line notice (prefixed by `name`) when the file is
    missing, unreadable or empty."""
    path = denylist_path()
    if not os.path.isfile(path):
        sys.stderr.write(f"{name}: no local denylist file; check skipped\n")
        return None
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            lines = fh.read().splitlines()
    except OSError:
        sys.stderr.write(f"{name}: cannot read the local denylist; check skipped\n")
        return None
    terms = []
    for line in lines:
        term = line.strip()
        if term and not term.startswith("#"):
            terms.append(term.casefold())
    if not terms:
        sys.stderr.write(f"{name}: the local denylist is empty; check skipped\n")
        return None
    return terms


def has_denylist_term(text, terms) -> bool:
    folded = str(text).casefold()
    return any(t in folded for t in terms)
