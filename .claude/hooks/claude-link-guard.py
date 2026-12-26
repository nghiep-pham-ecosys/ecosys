#!/usr/bin/env python3
"""claude-link-guard: PreToolUse hook for Bash and the GitHub MCP write tools.

Public repos never hold claude.ai links (data rules, spec §10.2). Lessons
"Strip claude.ai session links from routine PRs", "Leave claude.ai links out
of commits to public repos" and "Public-repo commits carry only
Co-Authored-By": the client adds a `Claude-Session:` trailer and a PR footer
with a session URL by default.

Blocks a claude.ai link (`claude.ai/...`) going into a public repo through:
- `git commit`, `commit-tree`, `tag`, `notes` or `merge` run in a public repo
  (see below for the folder), with the link in the
  command text or in the `-F`/`--file` message file;
- `gh pr create/edit/comment/review`, `gh issue create/edit/comment`, `gh
  release create/edit` (`-R` or the folder names the repo), with the link in
  the command text or the `--body-file`/`-F` file; a write `gh api
  repos/<owner>/<repo>/...` call;
- a GitHub MCP write tool (create or update a PR, issue, comment, review or
  file) whose `owner`/`repo` is public.

Visibility follows tools/ship/_provenance.repo_visibility: repos.yaml plus the
private overlay; another org, an unknown repo or an unreadable manifest counts
as public. The manifest is read without PyYAML (_guardlib.workspace_repos),
because the hook-tests CI job has none.

The repo of a folder comes from its git remote (_guardlib.visibility_by_remote),
so a lane worktree or a second clone counts as its own repo; without a remote
the path decides. The folder follows `env -C`, `git -C`, `--git-dir`, `cd` and
variables. One rule keeps this safe: a `cd` replaces the folder only when it
surely ran in this shell; otherwise the old and the new folder both stay
candidates, and one public or unknown candidate blocks (see Folders). A folder
the guard cannot work out, and any git error, counts as public.

Bad input blocks, and so does a command too complex to read; any other internal error allows the call with a note on stderr.
"""

from __future__ import annotations

import functools
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import _guardlib as g  # noqa: E402

NAME = "claude-link-guard"
LINK_RE = g.CLAUDE_LINK_RE
GIT_TEXT_SUBS = {"commit", "commit-tree", "tag", "notes", "merge"}
GH_TEXT_SUBS = {
    "pr": {"create", "edit", "comment", "review", "close"},
    "issue": {"create", "edit", "comment", "close"},
    "release": {"create", "edit"},
}
READ_METHODS = {"GET", "HEAD"}
REPO_ENDPOINT_RE = re.compile(r"^repos/([^/]+/[^/]+)(?:/|$)")
MCP_PREFIX = "mcp__plugin_github_github__"
MCP_READ_RE = re.compile(r"^(get_|list_|search_)|_read$")
MAX_FILE = 1 << 20
HOW = ("public repos take no claude.ai links. In commits keep only the `Co-Authored-By:` trailer (drop "
       "`Claude-Session:`); in PR and issue text drop the session line (lessons: Leave claude.ai links out of "
       "commits to public repos; Strip claude.ai session links from routine PRs)")


def shown(link: str) -> str:
    """The link cut after its first path part, so a session id is not repeated in full."""
    m = re.match(r"(?i)((?:https?://)?(?:[\w-]+\.)*claude\.ai/[^/\s]*)", link)
    return (m.group(1) if m else link) + "/..."


def link_in(text: str):
    m = LINK_RE.search(text or "")
    return m.group(0) if m else None


def file_link(word, folder: str, project: str):
    """The first claude.ai link in a message or body file, else None."""
    if g.is_dynamic(word) or str(word) in ("-", ""):
        return None
    path = g.expand_path(str(word), folder, project)
    try:
        if os.path.getsize(path) > MAX_FILE:
            return None
        with open(path, encoding="utf-8", errors="replace") as fh:
            return link_in(fh.read())
    except OSError:
        return None


def option_values(args, shorts, longs):
    out = []
    for k, w in enumerate(args):
        t = str(w)
        if t in shorts or t in longs:
            if k + 1 < len(args):
                out.append(args[k + 1])
        else:
            for name in longs:
                if t.startswith(name + "="):
                    out.append(g.sub_word(w, t.split("=", 1)[1]))
    return out


def _gh_repo_arg(core):
    for k, word in enumerate(core):
        tok = str(word)
        if tok in ("-R", "--repo") and k + 1 < len(core):
            return str(core[k + 1])
        if tok.startswith("--repo="):
            return tok[len("--repo="):]
        if tok.startswith("-R") and len(tok) > 2:
            return tok[2:]
    return None


UNKNOWN = "(the guard cannot work out the folder, so treated as public; use `git -C <full path> commit`)"
GIT_DIR_VARS = ("GIT_DIR", "GIT_COMMON_DIR", "GIT_WORK_TREE")
MAX_FOLDERS = 16
CD_OPTIONS = ("--", "-L", "-P", "-q")
CONFIG_FILES = {"config.worktree", ".gitconfig"}  # a file named `config` counts only in a git folder
# Programs that may name `.git/config` without changing it (a redirect into it still counts).
CONFIG_READERS = {"cat", "head", "tail", "less", "grep", "rg", "ls", "stat", "test", "[", "wc", "diff", "echo", "printf",
                  "gh", "sed"}
SEP_RE = re.compile(r"&&|\|\||\|&|[;|&()]")
# A line with one of these runs commands conditionally, repeatedly or later.
BLOCK_WORDS = g.SHELL_KEYWORDS | {"for", "select", "case", "function", "repeat", "foreach", "fi", "done", "esac"}
# A line with one of these can change a variable out of the guard's sight.
SETTERS = {"read", "unset", "mapfile", "readarray", "getopts", "let", "source", ".", "eval", "vared", "declare",
           "typeset", "local", "readonly", "alias"}


def resolve(word, base, project, values):
    """The folder a word names, seen from `base`; None when the guard cannot tell.

    `values` holds the known variables. A PWD key means `base` is the shell's own folder;
    without it `$PWD`, `$(pwd)` and `$(git rev-parse --show-toplevel)` are unknown."""
    if base is None:
        return None
    text = str(word)
    if g.is_dynamic(word) and word.spans:
        if "PWD" not in values:
            return None
        if text == "$(pwd)":
            return base
        return g.git_repo_root(base) if text == "$(git rev-parse --show-toplevel)" else None
    # "${W}" in double quotes is not flagged as dynamic; its unquoted `$` still shows in `ph`.
    if g.is_dynamic(word) or "$" in getattr(word, "ph", ""):
        if word.globs:
            return None
        text = g.expand_vars(text, {**values, "PWD": base} if "PWD" in values else values)
    if "$" in text or "`" in text or text.startswith(("~+", "~-")):
        return None
    if text == "~" or text.startswith("~/"):
        return g.expand_path(text, base, project, values["HOME"]) if values.get("HOME") else None
    return g.expand_path(text, base, project)


def without_pwd(values):
    """The shell expands `$PWD` before `env -C` or `git -C` moves, so after one of them it is unknown."""
    return {k: v for k, v in values.items() if k != "PWD"}


def assigned_words(info):
    return [w for w in info["raw"] if g.ENV_ASSIGN_RE.match(str(w))]


def touched_names(infos) -> set:
    """Every variable the line may set: assignments, and the words of `read HOME`, `unset HOME`, `for HOME in`."""
    out = set()
    for info in infos:
        out.update(str(w).partition("=")[0].rstrip("+") for w in assigned_words(info))
        words = [str(w) for w in info["raw"]]
        if g.prog_name(info["core"]) in SETTERS | {"printf", "for", "select"}:
            out.update(w[2:] if w.startswith("-v") else w for w in words)
    return out


def settable(infos) -> set:
    """The variables that one plain assignment on the line sets and nothing else touches."""
    count: dict = {}
    for info in infos:
        core = info["core"]
        name = g.prog_name(core) if core else ""
        words = [str(w) for w in info["raw"]]
        if name in SETTERS or name == "printf" and any(w.startswith("-v") for w in words):
            return set()
        for w in words:
            m = re.match(r"([A-Za-z_]\w*)(?:\[.*\])?\+?=", w, re.S)
            if m:
                count[m.group(1)] = count.get(m.group(1), 0) + 1
            elif re.fullmatch(r"[A-Za-z_]\w*", w) and name not in ("git", "gh"):
                count[w] = count.get(w, 0) + 2  # `for W in`, `export W`
            for m in re.finditer(r"\$\{([A-Za-z_]\w*)::?=|\$\{([A-Za-z_]\w*)=", w):
                count[m.group(1) or m.group(2)] = 2
    return {name for name, n in count.items() if n == 1}


class Folders:
    """The folders each command of one text may run in (None = unknown).

    `cur` holds them for the next command, `base` for the next statement. A `cd` that
    surely ran replaces both: it opens its statement, its folder exists, and no pipe,
    background job, block, loop or function is around. Any other `cd` is certain only
    for the rest of its own `&&` chain (`cur`); `base` keeps the old folders too. A
    `cd` inside `( )` or a nested shell also stays a candidate for the outer line.
    A loop or a function can run a later `cd` first, so from the first block on every
    folder of `reached` (all the cds of the line) is a candidate.
    """

    def __init__(self, start, plain, reached):
        self.reached = reached
        self.base = list(start)
        self.cur = list(start)
        self.plain = plain  # no block, loop, function or background job so far
        self.opening = True  # only sure steps so far in this statement
        self.after_or = False
        self.stack = []

    @staticmethod
    def union(*lists):
        out = list(dict.fromkeys(f for part in lists for f in part))
        return out if len(out) <= MAX_FOLDERS else [*out[:MAX_FOLDERS], None]

    def enter_block(self):
        self.plain = False
        self.add(self.reached)

    def step(self, ops):
        """Move over the separators before a command."""
        if "()" in "".join(str(o) for o in ops):  # a function without braces
            self.enter_block()
        for sep in SEP_RE.findall("".join(str(o) for o in ops)):
            self.after_or = sep == "||"
            if sep == "(":
                self.stack.append((self.base, self.cur, self.plain))
                self.base, self.opening = list(self.cur), True
            elif sep == ")":
                if self.stack:
                    base, cur, plain = self.stack.pop()
                    self.base = self.union(base, self.base, self.cur)
                    self.cur = self.union(cur, self.base)
                    self.plain = self.plain and plain
                self.opening = False
            elif sep in (";", "&"):
                self.cur, self.opening = list(self.base), True
            elif sep == "||":
                self.cur, self.opening = list(self.base), False

    def move(self, targets, piped):
        exists = all(t is None or os.path.isdir(t) for t in targets)
        if self.plain and self.opening and exists and not piped:
            self.base = self.cur = self.union(targets)
            return
        self.opening = False
        self.base = self.union(self.base, self.cur, targets)
        self.cur = self.union(targets) if exists and not piped and not self.after_or else list(self.base)

    def add(self, folders):
        """Folders a nested shell moved to: `eval` and aliases move this shell as well."""
        self.base = self.union(self.base, folders)
        self.cur = self.union(self.cur, folders)


def has_pipe(ops) -> bool:
    return any(sep in ("|", "|&") for sep in SEP_RE.findall("".join(str(o) for o in ops)))


def cd_folders(core, here, project, values):
    """Where a cd, pushd or popd goes from each folder of `here`."""
    name, words = g.cd_call(core)
    args = [w for w in words if str(w) not in CD_OPTIONS]
    if not args and name in ("cd", "chdir"):
        digit = g.digit_folder(core)  # `cd 12>f` in zsh
        return [resolve(word, base, project, values) for word in ("~", digit) if word for base in here]
    if len(args) != 1 or str(args[0])[:1] in ("-", "+") or name == "popd":
        return [None]
    return [resolve(args[0], base, project, values) for base in here]


def placed_commands(events, cwd, project):
    """[(info, folders it may run in, known variables)] for each command of one pass."""
    reached: list = []
    while True:  # each round can only add folders, and their number is capped
        found: list = []
        out = list(place(events, cwd, project, reached, found))
        more = Folders.union(reached, found)
        if len(more) == len(reached) or None in reached:
            return out
        reached = more


def place(events, cwd, project, reached, found):
    infos = [dict(ev[2], raw=ev[1]) for ev in events if ev[0] == "seg"]
    names = settable(infos)
    background = {}
    text_no = -1
    for info in infos:  # a background job anywhere in a text makes its cds uncertain
        text_no += info["first"]
        info["text"] = text_no
    # Texts nest, so a command after a nested text belongs to an earlier text again.
    owner: dict = {}
    for info in infos:
        if info["first"]:
            owner[info["depth"]] = info["text"]
        info["text"] = owner.get(info["depth"], 0)
        if "&" in SEP_RE.findall("".join(str(o) for o in info["ops"])):
            background[info["text"]] = True
    levels: dict = {}
    here_at: dict = {-1: [cwd]}
    touched = touched_names(infos)
    shell_vars = {"HOME": g.home_dir(), "CLAUDE_PROJECT_DIR": project, "PWD": cwd}
    shell_vars = {k: v for k, v in shell_vars.items() if k not in touched}
    values: dict = {}
    queue = iter(infos)
    for ev in events:
        if ev[0] == "bodies":  # a here-document may belong to any command of the text
            if ev[1] in levels:
                seen = levels[ev[1]]
                here_at[ev[1]] = seen.union(here_at[ev[1] - 1], seen.base, seen.cur)
            continue
        if ev[0] != "seg":
            continue
        info = next(queue)
        depth = info["depth"]
        if info["first"]:
            levels[depth] = Folders(here_at[depth - 1], info["text"] not in background, reached)
        at = levels[depth]
        at.step(info["ops"])
        raw, core = info["raw"], info["core"]
        if raw and str(raw[0]) in BLOCK_WORDS:
            at.enter_block()
        # A nested shell does not see unexported variables, and its `$PWD` may be the outer one.
        known = {**values, **shell_vars} if depth == 0 else without_pwd(shell_vars)
        chdirs = wrapper_chdirs(info)
        here = list(at.cur) if chdirs is not None else [None]
        for word in chdirs or []:
            here = [resolve(word, base, project, known) for base in here]
            known = without_pwd(known)
        here_at[depth] = here = at.union(here)
        yield info, here, dict(known)
        if any(str(w) in ("-execdir", "-okdir") for w in core):
            here_at[depth] = [None]  # find runs the command in the folder of each file it finds
        piped = has_pipe(info["ops"]) or has_pipe(info["next_ops"])
        if g.cd_call(core)[0]:
            targets = cd_folders(core, here, project, known)
            found.extend(targets)
            at.move(targets, piped)
            for d in range(depth):
                levels[d].add(targets)
            continue
        assigned = assigned_words(info)
        if assigned and (not core or str(core[0]) == "export"):
            for word in assigned:
                name, _eq, _val = str(word).partition("=")
                value = g.Word(word.ph.partition("=")[2])
                text = str(value)
                if g.is_dynamic(value) or "$" in value.ph:
                    text = "$" if value.spans or value.globs else g.expand_vars(
                        text, without_pwd(known))
                if (name in names and depth == 0 and at.plain and at.opening and not at.stack and not piped
                        and "$" not in text and "`" not in text):
                    values[name] = text
            if any(w.spans for w in assigned):  # `W=$(false) && ...` stops the chain
                at.opening = False
            continue
        at.opening = False


def git_folder(folder: str) -> bool:
    """True when the folder is a `.git` folder, lies in one, or is `~/.config/git`; also when the
    shell still has to work out a part of it, or when no such path can exist (a null byte). A symlink
    on disk counts as the folder it names."""
    try:
        real = os.path.realpath(folder)
    except (OSError, ValueError):
        return True
    return any(parts[-1] == "git" or any(p.endswith(".git") or re.search(r"[$`*?\[{]", p) for p in parts)
               for parts in (folder.split(os.sep), real.split(os.sep)))


def enters_git_folder(info, cwd, project) -> bool:
    """True when the command moves into a git folder or links to one, or moves to a folder the guard
    cannot work out."""
    words = wrapper_chdirs(info)
    if words is None:
        return True
    core = info["core"]
    if core and os.path.basename(str(core[0])) == "ln":  # `ln -s .git x`: `x/config` is the git config
        args = [w for w in g._plain_args(core) if not str(w).startswith("-")]
        if any(git_folder(p) for w in args[:-1] or args for p in g.write_paths(w, cwd, project, env=info["env"])):
            return True
    name, args = g.cd_call(core)
    if name == "popd":
        return True
    if name:
        args = [w for w in args if str(w) not in CD_OPTIONS]
        if args and str(args[0])[:1] in ("-", "+"):
            return True
        words = [*words, *args[:1]]
    for word in words:
        paths = g.write_paths(word, cwd, project, env=info["env"])
        if not paths or any(git_folder(p) for p in paths):
            return True
    return False


def config_write(info, cwd, project, inside) -> bool:
    """True when the command writes a git config file. `inside`: the line may stand in a git folder."""
    for word in g.write_targets(info):
        name = os.path.basename(str(word))
        if name in CONFIG_FILES:
            return True
        if name == "config":
            paths = g.write_paths(word, cwd, project, env=info["env"])
            if inside or not paths or any(git_folder(os.path.dirname(p)) for p in paths):
                return True
    core = info["core"]
    if not core or g.git_parts(core):
        return False
    prog = g.prog_name(core)
    named = range(1, len(core))
    if prog == "sed" and not g.edits_in_place(core):
        named = g.text_word_indexes(core)  # only its script can write a file (`sed -n 'w .git/config'`)
    return (prog == "sed" or prog not in CONFIG_READERS) and any(".git/config" in str(core[k]) for k in named)


def remotes_change(infos, cwd, project) -> bool:
    """True when the line itself edits git remotes or URL rewrites, with git or in a config file."""
    inside = git_folder(cwd) or any(enters_git_folder(info, cwd, project) for info in infos)
    for info in infos:
        if config_write(info, cwd, project, inside):
            return True
        parts = g.git_parts(info["core"])
        if not parts:
            continue
        args = [str(w) for w in parts[1]]
        if str(parts[0]) == "remote" and any(a in ("add", "set-url", "rename") for a in args):
            return True
        if str(parts[0]) == "config" and any(re.match(r"(?i)(remote|url|include|includeif)\.", a) for a in args):
            return True
    return False


def wrapper_chdirs(info):
    """The `env -C`/`--chdir` words in front of the command; None when a wrapper hides the folder."""
    raw = info["raw"]
    words = raw[:len(raw) - len(info["core"])]
    if "chroot" in info["wrappers"]:
        return None
    if "sudo" in info["wrappers"] and any(re.match(r"--chdir|-[A-Za-z]*D", str(w)) for w in words):
        return None
    out = []
    in_env = False
    k = 0
    while k < len(words):
        text = str(words[k])
        k += 1
        if os.path.basename(text) in g.WRAPPERS:
            in_env = os.path.basename(text) == "env"
        elif not in_env:
            continue
        elif text == "--chdir" and k < len(words):
            out.append(words[k])
            k += 1
        elif text.startswith("--chdir="):
            out.append(g.sub_word(words[k - 1], text[len("--chdir="):]))
        elif text == "--unset":
            k += 1
        elif re.match(r"-[A-Za-z0]", text):
            m = re.match(r"-([A-Za-z0]*?)([uC])(.*)$", text, re.S)
            if not m:
                continue
            value = g.sub_word(words[k - 1], m.group(3)) if m.group(3) else (words[k] if k < len(words) else "")
            k += 0 if m.group(3) else 1
            if m.group(2) == "C":
                out.append(value)
    return out


def git_folders(info, own, project, values):
    """The folders that name the repo of a git command (None = unknown)."""
    if any(name in info["env"] or any(str(w).startswith(name + "=") for w in info["raw"]) for name in GIT_DIR_VARS):
        return [None]
    here = own
    named = []
    words = g.git_global_words(info["core"])
    k = 0
    while k < len(words):
        word = words[k]
        name, eq, val = str(word).partition("=")
        k += 1
        if not eq and name in g.GIT_OPTS_WITH_VALUE and k < len(words):
            value = words[k]
            k += 1
        else:
            value = g.sub_word(word, val) if eq else None
        if value is None:
            continue
        if name == "-C":
            here = resolve(value, here, project, values)
            values = without_pwd(values)
        elif name in ("--git-dir", "--work-tree"):
            named.append(value)
    return [resolve(v, here, project, values) for v in named] or [here]


@functools.lru_cache(maxsize=None)
def folder_visibility(folder, project):
    """visibility_by_remote, with an unknown folder or any error as public. Each folder is
    looked up once per call: every lookup starts git (3 s timeout)."""
    if folder is None:
        return "public", UNKNOWN
    try:
        return g.visibility_by_remote(folder, project)
    except Exception as exc:  # noqa: BLE001 - run_open_guard would allow the call
        return "public", f"(the repo lookup failed with {type(exc).__name__}, so treated as public)"


def check_bash(payload, project):
    command = (payload.get("tool_input") or {}).get("command") or ""
    if not command.strip():
        return None
    text_link = link_in(command)
    cwd = g.payload_cwd(payload)
    for events in g.command_passes(command):
        reason = check_events(events, text_link, cwd, project)
        if reason:
            return reason
    return None


def check_events(events, text_link, cwd, project):
    switched = remotes_change([dict(ev[2], raw=ev[1]) for ev in events if ev[0] == "seg"], cwd, project)
    for info, owns, values in placed_commands(events, cwd, project):
        core = info["core"]
        parts = g.git_parts(core)
        if parts and str(parts[0]) in GIT_TEXT_SUBS:
            link = text_link
            dirs = Folders.union(*(git_folders(info, own, project, values) for own in owns))
            for f in option_values(parts[1], {"-F"}, {"--file"}):
                for base in [*owns, *dirs]:
                    link = link or file_link(f, base or cwd, project)
            if not link:
                continue
            for d in dirs:
                vis, name = folder_visibility(d, project)
                if switched and vis == "private":
                    vis, name = "public", "(the same line changes git remotes, so treated as public)"
                if vis not in ("private", None):
                    return f"git {parts[0]} puts a claude.ai link ({shown(link)}) into public repo {name}; {HOW}"
            continue
        gh = g.gh_parts(core)
        if not gh:
            continue
        group, sub, args = str(gh[0]), gh[1], gh[2]
        if group == "api":
            if not text_link:
                continue
            req = g.gh_api_request(list(args))
            method = str(req["method"]) if req["method"] is not None else None
            has_body = bool(req["fields"]) or req["input"] is not None
            if not (method is not None and method not in READ_METHODS or method is None and has_body):
                continue
            m = REPO_ENDPOINT_RE.match(g.normalize_endpoint(str(req["endpoint"] or "")))
            if m:
                vis, name = g.visibility_of_name(m.group(1), project)
                if vis != "private":
                    return f"gh api puts a claude.ai link ({shown(text_link)}) into public repo {name}; {HOW}"
            continue
        if sub is None or str(sub) not in GH_TEXT_SUBS.get(group, set()):
            continue
        link = text_link
        for f in option_values(args, {"-F"}, {"--body-file", "--notes-file"}):
            for own in owns:
                link = link or file_link(f, own or cwd, project)
        if not link:
            continue
        repo_arg = _gh_repo_arg(core)
        if repo_arg:
            found = [g.visibility_of_name(repo_arg, project)]
        else:
            found = [folder_visibility(own, project) for own in owns]
        vis, name = next((f for f in found if f[0] != "private"), found[0])
        if vis is None:
            name = "(no git repo here, so treated as public)"
        if vis != "private":
            return f"gh {group} {sub} puts a claude.ai link ({shown(link)}) into public repo {name}; {HOW}"
    return None


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from strings(v)


def check_mcp(payload, project):
    tool = payload.get("tool_name") or ""
    short = tool[len(MCP_PREFIX):]
    if MCP_READ_RE.search(short):
        return None
    ti = payload.get("tool_input") or {}
    owner, repo = ti.get("owner"), ti.get("repo")
    if not (isinstance(owner, str) and isinstance(repo, str) and owner and repo):
        return None
    for text in strings({k: v for k, v in ti.items() if k not in ("owner", "repo")}):
        link = link_in(text)
        if link:
            vis, name = g.visibility_of_name(f"{owner}/{repo}", project)
            if vis != "private":
                return f"{short} puts a claude.ai link ({shown(link)}) into public repo {name}; {HOW}"
            return None
    return None


def check(payload):
    tool = payload.get("tool_name") or ""
    project = g.project_dir(payload)
    if tool == "Bash":
        return check_bash(payload, project), []
    if tool.startswith(MCP_PREFIX):
        return check_mcp(payload, project), []
    return None, []


if __name__ == "__main__":
    g.run_open_guard(NAME, check)
