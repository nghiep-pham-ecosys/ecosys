#!/usr/bin/env python3
"""workspace-boundary-guard: PreToolUse hook for the file tools and Bash.

Enforces the machine-notes rule "other folders under ~/projects are not
part of this workspace; workspace tools never touch them".

The workspace root is $CLAUDE_PROJECT_DIR, else the folder that holds
this hook's .claude/. A `.tmp-session/wt/<lane>` tail is cut off, so a
lane worktree has the same root as the main session.

Blocks:
- a file tool (Read, Edit, Write, MultiEdit, NotebookEdit, Grep, Glob)
  whose path, or a Bash word that names a path, lies below ~/projects/
  but outside the workspace root. Paths are expanded (~, $HOME,
  $CLAUDE_PROJECT_DIR, $PWD), made absolute against the payload cwd and
  every literal `cd` earlier on the line, and checked both as written
  and as their real path (an existing symlink inside the workspace that
  points at another project folder counts). `ln -s` links made earlier
  on the line are followed. A glob counts when it can match a folder
  next to the workspace (`~/projects/*/README.md`).
- a wide search: `find`, `fd`, `rg`, `grep -r`, `du` and `tree` started
  at `/`, `/home`, `/home/<user>`, `~` or `~/projects` itself (or a glob
  that can be one of them), the Grep tool with such a path, a `**` glob
  rooted there, and `locate` (it searches the index of the whole disk).
  A search with no start path runs in the cwd and is checked as `.`.

Allowed: everything inside the workspace root (child repos under
projects/, private/, meta/, and .tmp-session/), and every path outside
~/projects (~/.cache, ~/.local, ~/.config, /tmp, /mnt, /usr, /opt ...).
secret-path-guard still covers the secret paths. A path that does not
exist yet is judged by where it would be. `ls ~/projects` (names of the
folders, not their content) is allowed.

Text words are not paths: the arguments of echo/printf, the message of
git commit/tag/... and gh --body/--title, and the pattern or script of
grep, rg, sed and awk (see _guardlib.text_word_indexes). Code given to
an interpreter (`python3 -c "open('...')"`, `python3 <<X`) is scanned
for path-like text that mentions `projects`.

Limits: a path computed by the shell (`cat "$D/x"`, `cd "$(...)"`) or
built by a program at run time is not seen, and a Bash call whose cwd
is already in another project folder is only caught when it names a
path (a relative path resolves there).
"""

from __future__ import annotations

import glob as globmod
import itertools
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import _guardlib as g  # noqa: E402

NAME = "workspace-boundary-guard"
FILE_TOOLS = {"Read", "Edit", "Write", "MultiEdit", "NotebookEdit", "Grep", "Glob"}
WHY = "outside the workspace: another project folder under ~/projects"
ECHO_LIKE = {"echo", "printf"}
PIECE_SPLIT_RE = re.compile(r"[=:,]")
CODE_CHARS = set("'\"()")
PATHLIKE_RE = re.compile(r"[A-Za-z0-9_.~$/{}*?\[\]@%+-]+")
# A name that is never the workspace: a glob that matches it can match a folder next to the workspace.
PROBE = "zz-another-project"
MAX_GLOB_MATCHES = 256

GREP_PROGS = {"grep", "egrep", "fgrep", "zgrep", "rgrep"}
GREP_RECURSIVE_LONG = {"--recursive", "--dereference-recursive", "--directories=recurse", "--recurse"}
INDEX_SEARCH = {"locate", "plocate", "mlocate", "slocate"}
# Long options that take a separate value, per search program (a value is never a start path).
VALUE_LONG = {
    "rg": {"--regexp", "--file", "--glob", "--iglob", "--type", "--type-not", "--type-add", "--type-clear",
           "--max-count", "--max-depth", "--max-filesize", "--context", "--after-context", "--before-context",
           "--replace", "--sort", "--sortr", "--encoding", "--colors", "--color", "--path-separator",
           "--threads", "--ignore-file", "--pre", "--pre-glob", "--engine", "--field-match-separator",
           "--field-context-separator", "--context-separator", "--max-columns", "--dfa-size-limit",
           "--regex-size-limit", "--hostname-bin", "--hyperlink-format"},
    "grep": {"--regexp", "--file", "--include", "--exclude", "--exclude-dir", "--exclude-from", "--context",
             "--after-context", "--before-context", "--max-count", "--label", "--color", "--colour",
             "--binary-files", "--devices", "--directories"},
    "fd": {"--extension", "--type", "--exclude", "--max-depth", "--min-depth", "--exact-depth", "--size",
           "--changed-within", "--changed-before", "--owner", "--color", "--threads", "--max-results",
           "--format", "--path-separator", "--ignore-file", "--batch-size", "--max-buffer-time",
           "--hyperlink"},
    "du": {"--max-depth", "--block-size", "--threshold", "--exclude", "--exclude-from", "--time-style",
           "--files0-from"},
    "tree": {"--charset", "--filelimit", "--sort", "--timefmt", "--gitfile", "--infile", "--fromfile"},
}
VALUE_SHORT = {
    "rg": g.PATTERN_PROGS["rg"],
    "grep": g.PATTERN_PROGS["grep"],
    "fd": "etEdSocjB",
    "du": "dBtX",
    "tree": "LPIoHT",
}
FD_ROOT_OPTS = {"--search-path", "--base-directory"}
FD_EXEC = {"-x", "--exec", "-X", "--exec-batch"}


# ---------------------------------------------------------------- the boundary


def workspace_root() -> str:
    """$CLAUDE_PROJECT_DIR, else the folder above this hook's .claude/, without a wt/<lane> tail."""
    env = os.environ.get("CLAUDE_PROJECT_DIR")
    here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    root = os.path.normpath(env) if env else here
    marker = os.sep + g.WT_REL
    idx = root.find(marker + os.sep)
    if idx < 0 and root.endswith(marker):
        idx = len(root) - len(marker)
    return root[:idx] if idx > 0 else root


def _uniq(items):
    out = []
    for item in items:
        if item not in out:
            out.append(item)
    return out


class Boundary:
    def __init__(self, root: str, home: str):
        self.root = root
        self.roots = _uniq([os.path.normpath(root), os.path.realpath(root)])
        self.projects = _uniq([os.path.join(h, "projects") for h in (home, os.path.realpath(home))])

    def _outside_one(self, path: str) -> bool:
        for proj in self.projects:
            if g.is_under(path, proj) and path != proj and not any(g.is_under(path, r) for r in self.roots):
                return True
        return False

    def outside(self, path: str) -> bool:
        """True when path (absolute) lies in another project folder, as written or as its real path."""
        if g.has_glob(path):
            return self._glob_outside(path)
        if self._outside_one(path):
            return True
        try:
            real = os.path.realpath(path)
        except (OSError, ValueError):
            return False
        return real != path and self._outside_one(real)

    def _glob_outside(self, pattern: str) -> bool:
        for proj in self.projects:
            if g.glob_reaches(pattern, os.path.join(proj, PROBE)):
                return True
        if "**" in pattern and self.wide(_literal_prefix(pattern)):
            return True
        try:
            matches = list(itertools.islice(globmod.iglob(pattern), MAX_GLOB_MATCHES))
        except (OSError, ValueError, re.error):
            return False
        return any(self.outside(m) for m in matches if not g.has_glob(m))

    def wide(self, path: str) -> bool:
        """True when a search started at path reaches other project folders:
        /, /home, /home/<user>, ~ or ~/projects itself (or a glob that can be one)."""
        variants = [path]
        if not g.has_glob(path):
            variants = _uniq([path, os.path.realpath(path)])
        for p in variants:
            if p in ("/", "/home") or os.path.dirname(p.rstrip(os.sep)) == "/home":
                return True
            if any(g.glob_ancestor(p, proj) for proj in self.projects):
                return True
        return False


def _literal_prefix(pattern: str) -> str:
    """The folders of an absolute glob before its first glob component."""
    out = []
    for part in pattern.split(os.sep):
        if g.has_glob(part):
            break
        out.append(part)
    return os.sep.join(out) or os.sep


def _path_message(what: str, path: str, root: str) -> str:
    return f"{what} {path} is {WHY}; keep to {root} or open a separate session in that folder"


def _wide_message(what: str, path: str, root: str) -> str:
    return (f"{what} starts at {path} and would search other project folders under ~/projects ({WHY}); "
            f"start it inside {root} (for example `.` or a child folder)")


# ---------------------------------------------------------------- file tools


def _check_file_tool(payload, b, project, home):
    tool = payload.get("tool_name")
    ti = payload.get("tool_input") or {}
    cwd = g.payload_cwd(payload)
    for field in ("file_path", "notebook_path"):
        val = ti.get(field)
        if isinstance(val, str) and val:
            path = g.expand_path(val, cwd, project, home)
            if b.outside(path):
                return _path_message(f"{tool} of", path, b.root)
    if tool not in ("Grep", "Glob"):
        return None
    raw = ti.get("path") if isinstance(ti.get("path"), str) and ti.get("path") else cwd
    base = g.expand_path(raw, cwd, project, home)
    if b.outside(base):
        return _path_message(f"{tool} in", base, b.root)
    if tool == "Grep" and b.wide(base):
        return _wide_message("Grep", base, b.root)
    pattern = ti.get("pattern") if tool == "Glob" else ti.get("glob")
    if isinstance(pattern, str) and pattern:
        for alt in g.brace_expand(pattern.lstrip("!")):
            full = g.expand_path(alt, base, project, home)
            if "**" in full and b.wide(_literal_prefix(full)):
                return _wide_message(f"{tool} pattern {pattern!r}", _literal_prefix(full), b.root)
            if b.outside(full):
                return _path_message(f"{tool} pattern", full, b.root)
    return None


# ---------------------------------------------------------------- Bash: paths


def _candidates(seg, cmd):
    """Path-like strings of one raw segment; text words (messages, patterns, echo) are left out."""
    echo_like = bool(cmd) and os.path.basename(str(cmd[0])) in ECHO_LIKE
    offset = len(seg) - len(cmd) if cmd else len(seg)
    text_idx = {k + offset for k in g.text_word_indexes(cmd, name_only=False)} if cmd else set()
    for idx, tok in enumerate(seg):
        if echo_like and (idx == 0 or not g.is_redirect(seg[idx - 1])):
            continue
        if g.is_redirect(tok) or idx in text_idx:
            continue
        tok = str(tok)
        # `-v a:/b`, `--file=x`, `a,b`: the pieces are the paths, not the whole word.
        pieces = {p for p in PIECE_SPLIT_RE.split(tok) if p} or {tok}
        if "projects" in tok and CODE_CHARS & set(tok):
            pieces.update(_code_pieces(tok))
        for p in pieces:
            p = p.lstrip("@")
            if p:
                yield from g.brace_expand(p)


def _code_pieces(text):
    """Path-like substrings of code that mention `projects`."""
    for piece in PATHLIKE_RE.findall(text):
        if "projects" in piece:
            yield piece


# ---------------------------------------------------------------- Bash: wide searches


def _short_letters(tok):
    t = str(tok)
    if t.startswith("-") and not t.startswith("--") and len(t) > 1:
        return t[1:]
    return ""


def _positionals(cmd, kind, start=1, text_idx=frozenset()):
    """(positional words, extra roots) of a search command, skipping options and their values."""
    short = VALUE_SHORT.get(kind, "")
    long_ = VALUE_LONG.get(kind, set())
    pos, extra = [], []
    k = start
    while k < len(cmd):
        t = str(cmd[k])
        if g.is_redirect(t):
            k += 2
            continue
        if t == "--":
            pos.extend(str(w) for j, w in enumerate(cmd[k + 1:], start=k + 1) if j not in text_idx)
            break
        if kind == "fd" and t in FD_EXEC:
            break
        if t.startswith("--"):
            name, eq, val = t.partition("=")
            if kind == "fd" and name in FD_ROOT_OPTS:
                if eq:
                    extra.append(val)
                elif k + 1 < len(cmd):
                    extra.append(str(cmd[k + 1]))
                    k += 1
            elif name in long_ and not eq:
                k += 1
            k += 1
            continue
        letters = _short_letters(t)
        if letters:
            for j, ch in enumerate(letters):
                if ch in short:
                    if j == len(letters) - 1:
                        k += 1
                    break
            k += 1
            continue
        if k not in text_idx:
            pos.append(t)
        k += 1
    return pos, extra


def _find_roots(cmd):
    roots = []
    args = [str(a) for a in g._plain_args(cmd)]
    i = 0
    while i < len(args):
        w = args[i]
        if w in ("-H", "-L", "-P") or w.startswith("-O"):
            i += 1
            continue
        if w == "-D":
            i += 2
            continue
        if w.startswith("-") or w in ("(", "!", ","):
            break
        roots.append(w)
        i += 1
    return roots or ["."]


def _search_roots(cmd):
    """(program, start paths) of a search that walks folders, or (program, None)."""
    prog = g.prog_name(cmd)
    if prog == "find":
        return prog, _find_roots(cmd)
    if prog in ("fd", "fdfind"):
        pos, extra = _positionals(cmd, "fd")
        return prog, (pos[1:] + extra) or ["."]
    if prog == "rg":
        text_idx = g.text_word_indexes(cmd, name_only=False)
        pos, _ = _positionals(cmd, "rg", text_idx=text_idx)
        return prog, pos or ["."]
    if prog in GREP_PROGS:
        words = [str(a) for a in g._plain_args(cmd)]
        recursive = prog == "rgrep"
        for k, t in enumerate(words):
            if t == "--":
                break
            if t in GREP_RECURSIVE_LONG or (t in ("-d", "--directories") and k + 1 < len(words)
                                            and words[k + 1] == "recurse"):
                recursive = True
            for ch in _short_letters(t):
                if ch in "rR":
                    recursive = True
                if ch in g.PATTERN_PROGS["grep"]:
                    break
        if not recursive:
            return prog, None
        text_idx = g.text_word_indexes(cmd, name_only=False)
        pos, _ = _positionals(cmd, "grep", text_idx=text_idx)
        return prog, pos or ["."]
    if prog in ("du", "tree"):
        pos, _ = _positionals(cmd, prog)
        return prog, pos or ["."]
    return prog, None


def _search_reason(cmd, folders, b, project, home, links):
    prog = g.prog_name(cmd)
    if prog in INDEX_SEARCH:
        return (f"`{prog}` would search the index of the whole disk, which holds other project folders under "
                f"~/projects ({WHY}); use `find` or `rg` inside {b.root}")
    prog, roots = _search_roots(cmd)
    if roots is None:
        return None
    for root in roots:
        for cand in g.brace_expand(root):
            for c in folders:
                path = g.expand_path(cand, c, project, home)
                for alias in g.path_aliases(path, links):
                    if b.wide(alias):
                        return _wide_message(f"`{prog}`", alias, b.root)
    return None


def _check_bash(payload, b, project, home):
    command = (payload.get("tool_input") or {}).get("command") or ""
    if not command.strip():
        return None
    cwd = g.payload_cwd(payload)
    infos = g.command_infos(command)
    cwds = g.track_cwds(infos, cwd, project, home)
    links = g.line_symlinks(infos, cwds, project, home)
    for info, folders in zip(infos, cwds):
        cmd = info["core"]
        if cmd:
            reason = _search_reason(cmd, folders, b, project, home, links)
            if reason:
                return reason
        for cand in _candidates(info["raw"], cmd):
            for c in folders:
                path = g.expand_path(cand, c, project, home)
                for alias in g.path_aliases(path, links):
                    if b.outside(alias):
                        return _path_message("the path", alias, b.root)
    every = _uniq(f for folders in cwds for f in folders) or [cwd]
    for body in g.code_bodies(command):
        for piece in _code_pieces(body):
            for cand in g.brace_expand(piece):
                for c in every:
                    path = g.expand_path(cand, c, project, home)
                    if b.outside(path):
                        return _path_message("the path", path, b.root)
    return None


def check(payload):
    tool = payload.get("tool_name")
    if tool != "Bash" and tool not in FILE_TOOLS:
        return None
    home = g.home_dir()
    project = g.project_dir(payload)
    b = Boundary(workspace_root(), home)
    if tool == "Bash":
        return _check_bash(payload, b, project, home)
    return _check_file_tool(payload, b, project, home)


if __name__ == "__main__":
    g.run_guard(NAME, check)
