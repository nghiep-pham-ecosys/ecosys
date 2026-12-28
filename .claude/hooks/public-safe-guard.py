#!/usr/bin/env python3
"""public-safe-guard: PreToolUse hook for the file tools and Bash (spec §9.7, §10.2).

Blocks text that holds a term from the local denylist when the text goes
into a public repo (repos.yaml visibility public):

- Write, Edit, MultiEdit, NotebookEdit: the new text (content, new_string,
  edits[].new_string, new_source) or the file name, when the file lies in a
  public repo and is not gitignored there. A lane worktree counts as the
  repo it was made from.
- Bash, when the command text holds a term and the command
  * writes a file in a public repo (redirects, tee, cp/mv/install/ln/rsync
    targets, sed -i, dd of=), or
  * records git text in a public repo (commit, commit-tree, tag, notes,
    merge), or
  * sends text to a public repo with gh (pr/issue create, edit, comment,
    review, close; release and label create/edit; a write `gh api
    repos/<owner>/<repo>/...` call), or sends a GraphQL mutation.

Text files (ecosys#239). When one of those git or gh commands goes to a
public repo and takes its text from a file (git `-F`/`--file`; gh
`--body-file`, `--notes-file`, `-F`; gh api `--input` and `-F key=@file`),
the hook reads that file and blocks when it holds a term. A file that it
cannot read blocks too, term or not: a missing file, a path it cannot work
out, stdin (`-`) from a program, a file over 5 MB or with null bytes, or a
file that the same line makes with a program whose output the hook cannot
see. Text the line itself holds (a here-document, echo, printf) is part of
the command text, which is checked anyway.

Folders and repos (ecosys#239). The repo of a command comes from the folder
it runs in: after `cd <folder> &&` only that folder counts, after any other
separator the old folders stay candidates too, and one public candidate
blocks. `env -C` and `git -C` replace the folder. Variables of the line and
loop words are filled in, also in the middle of a path. A folder or a repo
name that the hook cannot work out counts as public.

Variable write targets (ecosys#195). A target whose folder starts with an
expansion is resolved when the hook can see its value: a variable assigned
earlier on the same line (`S=/x; cat > $S/a.md`), a loop variable (each
word of its list), $HOME, $CLAUDE_PROJECT_DIR, $PWD, $(pwd) and $(git
rev-parse --show-toplevel). Any other leading expansion ($TMPDIR, a
variable from the environment, $(mktemp)) is not checked: its value can be
any absolute path, and guessing it as relative to the cwd blocked writes to
the session scratchpad. Chosen behaviour: such a target passes; a target
with a literal folder (`docs/$NAME.md`, `'$S/a.md'`) is still checked, and
the pre-push denylist scan stays the backstop for a variable that does
point into a public repo.

The denylist is ~/.config/nghiep-pham-ecosys/denylist.txt, one term per line,
'#' starts a comment, case-insensitive substring match (as
tools/ws/denylist-scan). The env var PUBLIC_SAFE_GUARD_DENYLIST points to
another file (tests use a synthetic one). The hook never prints a term: a
block names the file (terms masked as ***) or the repo, and a generic
reason. A missing or unreadable denylist allows the call with a one-line
notice. A missing or unreadable repos.yaml makes every repo count as public.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import _guardlib as g  # noqa: E402

NAME = "public-safe-guard"
DENYLIST_ENV = g.DENYLIST_ENV
DENYLIST_REL = g.DENYLIST_REL
MANIFEST = "repos.yaml"
FILE_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit"}
HOW = "rewrite it in public-safe words (docs/standards/public-safe-writing.md)"

# Writers that only remove or re-permission a file add no text.
NO_TEXT_WRITERS = {"rm", "unlink", "shred", "chmod", "chown"}
GIT_TEXT_SUBS = {"commit", "commit-tree", "tag", "notes", "merge"}
GH_TEXT_SUBS = {
    "pr": {"create", "new", "edit", "comment", "review", "close", "reopen", "revert"},
    "issue": {"create", "new", "edit", "comment", "close", "reopen"},
    "release": {"create", "new", "edit"},
    "label": {"create", "edit"},
    "discussion": {"create", "edit", "comment"},
}
READ_METHODS = {"GET", "HEAD"}
ENTRY_RE = re.compile(r"^\s*-\s*\{(.*)\}\s*(?:#.*)?$")
REPO_ENDPOINT_RE = re.compile(r"^repos/[^/]+/([^/]+)(?:/|$)")
REPO_PLACEHOLDERS = ("{repo}", ":repo")  # gh api fills in the repo of the folder
# Options that take a value, per command: a value such as `-b "-F x"` is text, not a file option.
# git: (short letters, long names); git also takes a prefix of a long name.
GIT_VALUE_OPTIONS = {
    "commit": ("mCct", ("--author", "--date", "--message", "--reedit-message", "--reuse-message", "--fixup",
                        "--squash", "--trailer", "--template", "--cleanup", "--pathspec-from-file")),
    "commit-tree": ("mp", ()),
    "tag": ("mu", ("--message", "--cleanup", "--local-user", "--contains", "--no-contains", "--merged",
                   "--no-merged", "--sort", "--points-at", "--format")),
    "notes": ("mCc", ("--message", "--reedit-message", "--reuse-message", "--ref")),
    "merge": ("msX", ("--cleanup", "--strategy", "--strategy-option", "--message", "--into-name")),
}
# gh 2.103.3: short letters; the long names are the same for every subcommand, except `--comment` of `pr review`.
GH_VALUE_LETTERS = {
    ("pr", "create"): "aBbHlmprTtR", ("pr", "edit"): "BbmtR", ("pr", "comment"): "bR", ("pr", "review"): "bR",
    ("pr", "close"): "cR", ("pr", "reopen"): "cR", ("pr", "revert"): "btR",
    ("issue", "create"): "ablmpTtR", ("issue", "edit"): "bmtR", ("issue", "comment"): "bR",
    ("issue", "close"): "crR", ("issue", "reopen"): "cR",
    ("release", "create"): "ntR", ("release", "edit"): "ntR",
    ("label", "create"): "cdR", ("label", "edit"): "cdnR",
    ("discussion", "create"): "bcltR", ("discussion", "edit"): "bctR", ("discussion", "comment"): "bR",
}
GH_VALUE_LONGS = (
    "--assignee", "--base", "--body", "--head", "--label", "--milestone", "--project", "--recover", "--reviewer",
    "--template", "--title", "--comment", "--reason", "--add-assignee", "--add-label", "--add-project",
    "--add-reviewer", "--remove-assignee", "--remove-label", "--remove-project", "--remove-reviewer", "--notes",
    "--notes-start-tag", "--discussion-category", "--tag", "--target", "--color", "--description", "--name",
    "--attach", "--blocked-by", "--blocking", "--parent", "--type", "--duplicate-of", "--category",
    "--add-blocked-by", "--add-blocking", "--add-sub-issue", "--remove-blocked-by", "--remove-blocking",
    "--remove-sub-issue")
STDIN_RE = re.compile(r"^(?:-|/dev/stdin|/dev/fd/\d+|/proc/(?:self|thread-self|\d+)/fd/\d+)$")
MAX_TEXT_FILE = 5 * 1024 * 1024
# A line with one of these runs commands conditionally, repeatedly or later.
BLOCK_WORDS = g.SHELL_KEYWORDS | {"for", "select", "case", "function", "repeat", "foreach", "fi", "done", "esac"}
MAX_WORDS = 64  # values one word can take through loop variables
VAR_RE = re.compile(r"\$(?:\{([A-Za-z_]\w*)\}|([A-Za-z_]\w*))")
SEP_RE = re.compile(r"&&|\|\||\|&|[;|&()]")
UNKNOWN = "(repos.yaml unreadable, so every repo counts as public)"
UNKNOWN_FOLDER = "(a folder the hook cannot work out, so treated as public; use git -C <full path> or gh -R)"
UNKNOWN_REPO = "(a repo name the hook cannot work out, so treated as public)"


# ---------------------------------------------------------------- denylist


def denylist_path() -> str:
    return g.denylist_path()


def load_terms():
    """Casefolded terms, or None with a notice when the file is missing or unreadable."""
    return g.load_denylist(NAME)


def has_term(text, terms) -> bool:
    return g.has_denylist_term(text, terms)


def mask(text: str, terms) -> str:
    """The text with every term replaced by ***; never returns a term."""
    for term in terms:
        text = re.sub(re.escape(term), "***", text, flags=re.IGNORECASE)
    return "<a path that holds a denylisted term>" if has_term(text, terms) else text


# ---------------------------------------------------------------- repos


def load_manifest(project: str):
    """[(name, real path, visibility)] from repos.yaml, or None when unreadable.

    repos.yaml uses one flow mapping per line; the hook reads it without
    PyYAML so it runs on a bare python3.
    """
    try:
        with open(os.path.join(project, MANIFEST), encoding="utf-8") as fh:
            text = fh.read()
    except OSError:
        return None
    out = []
    for line in text.splitlines():
        m = ENTRY_RE.match(line)
        if not m:
            continue
        fields = {}
        for part in m.group(1).split(","):
            key, sep, val = part.partition(":")
            if sep:
                fields[key.strip()] = val.strip().strip("'\"")
        if fields.get("path") and fields.get("visibility"):
            real = os.path.realpath(os.path.join(project, fields["path"]))
            out.append((fields.get("name", ""), real, fields["visibility"].lower()))
    return out or None


def repo_root(start: str):
    """The nearest folder at or above `start` that holds .git (folder or file)."""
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


def main_root(root: str):
    """For a linked worktree (.git is a file), the folder of the repo it was made from."""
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
    if os.path.basename(common) != ".git":
        return None  # a submodule or a bare repo: no work tree folder to match
    return os.path.dirname(common)


def repo_of(start: str, manifest):
    """(visibility, root, name) of the repo that holds `start`; visibility None when unknown."""
    root = repo_root(start)
    if root is None:
        return None, None, None
    if manifest is None:
        return "public", root, UNKNOWN
    cands = {root}
    main = main_root(root)
    if main:
        cands.add(main)
    found = [(vis, name) for name, path, vis in manifest if path in cands]
    for vis, name in found:
        if vis == "public":
            return "public", root, name
    if found:
        return found[0][0], root, found[0][1]
    return None, root, None


def is_ignored(root: str, path: str) -> bool:
    try:
        proc = subprocess.run(["git", "-C", root, "check-ignore", "-q", "--", path],
                              capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0


def public_file(path: str, manifest):
    """Repo name when `path` is a file in a public repo that git does not ignore, else None."""
    real = os.path.realpath(path)
    vis, root, name = repo_of(os.path.dirname(real), manifest)
    if vis != "public" or is_ignored(root, real):
        return None
    return name


def public_by_name(repo_arg: str, manifest):
    """Name of a public repo named by gh -R / an API endpoint, else None."""
    name = repo_arg.rstrip("/").rsplit("/", 1)[-1]
    if name.endswith(".git"):
        name = name[:-4]
    if manifest is None:
        return name or UNKNOWN
    for entry_name, _path, vis in manifest:
        if entry_name.lower() == name.lower() and vis == "public":  # GitHub ignores the case
            return entry_name
    return None


# ---------------------------------------------------------------- file tools


def file_texts(tool: str, ti: dict) -> list:
    if tool == "Write":
        vals = [ti.get("content")]
    elif tool == "Edit":
        vals = [ti.get("new_string")]
    elif tool == "MultiEdit":
        vals = [e.get("new_string") for e in ti.get("edits") or [] if isinstance(e, dict)]
    else:
        vals = [ti.get("new_source")]
    return [v for v in vals if isinstance(v, str)]


def check_file_tool(payload, terms, project, cwd):
    ti = payload.get("tool_input") or {}
    raw = ti.get("file_path") or ti.get("notebook_path")
    if not isinstance(raw, str) or not raw:
        return None
    in_text = any(has_term(t, terms) for t in file_texts(payload.get("tool_name"), ti))
    in_name = has_term(raw, terms)
    if not (in_text or in_name):
        return None
    path = g.expand_path(raw, cwd, project)
    name = public_file(path, load_manifest(project))
    if not name:
        return None
    what = "the text written to" if in_text else "the name of"
    return f"{what} {mask(path, terms)} (public repo {mask(name, terms)}) holds a term from the local denylist; {HOW}"


# ---------------------------------------------------------------- Bash


def word_tail(word, text: str):
    """The last part `text` of a word (an option value) as a Word that still knows its live `$`."""
    return g.Word(word.ph[len(word) - len(text):]) if isinstance(word, g.Word) else text


def fill_words(word, env, unsure):
    """The Words that `word` can become with the variables of the line filled in.

    A loop variable gives one Word for each word of its list. [] when a value is not certain:
    a loop variable that the line sets twice (`unsure`). Other variables, and an expansion or a
    glob in a list, stay in the Word, so the caller sees that it is not a literal."""
    todo = [word.ph if isinstance(word, g.Word) else g.Word(str(word)).ph]
    for _ in range(8):
        out = []
        filled = False
        for ph in todo:
            m = next((m for m in VAR_RE.finditer(ph) if (m.group(1) or m.group(2)) in env), None)
            if m is None:
                out.append(ph)
                continue
            filled = True
            name = m.group(1) or m.group(2)
            value, literal, plain = env[name]
            if plain:
                words = [value] if literal else [w.ph for w in g.tokenize(value)]
                if len(words) != 1:
                    return []
            elif name in unsure:
                return []
            else:
                try:
                    words = shlex.split(value)
                except ValueError:
                    return []
            out += [ph[:m.start()] + w + ph[m.end():] for w in words]
        todo = out
        if len(todo) > MAX_WORDS:
            return []
        if not filled:
            return [g.Word(ph) for ph in todo]
    return []


def unsure_loop_names(command, env) -> set:
    """Loop variables that the line sets more than once: the value at a command is not certain."""
    out = set()
    for name, (_value, _literal, plain) in env.items():
        n = re.escape(name)
        setters = (rf"\b(?:for|select)\s+{n}\s+in\b|(?<![\w$-]){n}\+?=|(?<![\w$]){n}(?:\+\+|--)|"
                   rf"(?:\+\+|--){n}\b|\bread\b[^;\n]*\s{n}\b")
        if not plain and len(re.findall(setters, command)) > 1:
            out.add(name)
    return out


def word_paths(word, folder, project, env, unsure) -> list:
    """Every absolute path that `word` can name from `folder`; [] when the hook cannot tell."""
    if getattr(word, "procsub", False):
        return []
    out: list = []
    for w in fill_words(word, env, unsure):
        rest = w.ph
        for lead in (g._KNOWN_LEAD_RE, g._PWD_SUBST_RE, g._TOPLEVEL_SUBST_RE):
            m = lead.match(rest)
            if m:
                rest = rest[m.end():]
                break
        if w.globs or "$" in rest or "`" in rest:
            return []
        out += [p for p in g.write_paths(w, folder, project) if p not in out]
    return out


def place(events, cwd, project, unsure) -> list:
    """One dict for each command of one pass over the line:

    info, `cur` (the folders its shell may stand in), `here` (the same after `env -C`), and
    `chain`, a number that commands joined by `&&` alone share, or None where a command may
    not run in its turn (after `||` or a pipe, in a nested text, a block or the background).
    None in a folder list is a folder the hook cannot work out.

    After `cd <folder> &&` only the new folder counts, because the next command runs only
    when the cd worked. After any other separator every folder seen so far is a candidate."""
    out: list = []
    levels: dict = {}
    blocks = False
    chain = 0
    for ev in events:
        if ev[0] == "bodies" and ev[1] in levels:  # a here-document may belong to any command of its text
            levels[ev[1]]["here"] = list(levels[ev[1]]["seen"])
        if ev[0] != "seg":
            continue
        info = dict(ev[2], raw=ev[1])
        depth, env = info["depth"], info["env"]
        if info["first"] or depth not in levels:
            start = list(levels[depth - 1]["here"]) if depth else [cwd]
            levels[depth] = {"seen": start, "cur": list(start), "sure": True}
        level = levels[depth]
        level["core"] = info["core"]
        ops = "".join(str(o) for o in info["ops"])
        seps = SEP_RE.findall(ops)
        if "".join(seps) != ops or any(sep in (";", "&", "||", ")") for sep in seps):
            level["cur"] = list(level["seen"])
        if seps != ["&&"]:
            chain += 1
            level["sure"] = all(sep == ";" for sep in seps)
        words = [str(w) for w in info["raw"]]
        blocks = blocks or bool(words) and (words[0] in BLOCK_WORDS or "()" in ops)
        following = SEP_RE.findall("".join(str(o) for o in info["next_ops"]))[:1]
        cur = list(level["cur"])
        level["here"] = here = env_folders(info, cur, project, unsure)
        ordered = level["sure"] and depth == 0 and not blocks and following not in (["|"], ["|&"], ["&"])
        out.append({"info": info, "cur": cur, "here": here, "chain": chain if ordered else None,
                    "opens": seps != ["&&"]})
        name, args = g.cd_call(info["core"])
        if not name:
            continue
        targets = cd_folders(name, args, info, cur, project, unsure)
        level["seen"] = join(level["seen"], targets)
        certain = (None not in targets and not info["wrappers"] and "!" not in words[:1] and "||" not in seps
                   and not {"|", "|&"} & set(seps + following))
        level["cur"] = list(targets) if certain else list(level["seen"])
        for outer in range(depth - 1, -1, -1):  # `eval 'cd x'` or an alias moves the outer shell as well
            if own_process(levels[outer]["core"]):
                break
            levels[outer]["seen"] = join(levels[outer]["seen"], targets)
            levels[outer]["cur"] = join(levels[outer]["cur"], targets)
    return out


def own_process(core) -> bool:
    """True when the text nested in a command runs in a shell of its own: `$(...)` or `bash -c`."""
    return (not core or os.path.basename(str(core[0])) in g.SHELLS
            or any(getattr(w, "spans", ()) for w in core))


def join(folders, more) -> list:
    out = list(dict.fromkeys([*folders, *more]))
    return out if len(out) <= g.MAX_CWDS else [*out[:g.MAX_CWDS], None]


def cd_folders(name, args, info, cur, project, unsure) -> list:
    """Where a cd, pushd or popd goes from each folder of `cur` (None = unknown)."""
    args = [w for w in args if str(w) not in ("--", "-L", "-P", "-q")]
    if not args and name in ("cd", "chdir"):
        digit = g.digit_folder(info["core"])  # `cd 12>f` enters `12` in zsh, HOME in bash
        return [g.home_dir(), *([os.path.join(f, digit) for f in cur if f] if digit else [])]
    if len(args) != 1 or name == "popd" or str(args[0])[:1] in ("-", "+"):
        return [None]
    return join([], [p for f in cur for p in (word_paths(args[0], f, project, info["env"], unsure) if f else [])
                     or [None]])


def env_folders(info, folders, project, unsure) -> list:
    """The folders after `env -C dir` or `env --chdir=dir`; `folders` without one."""
    if "env" not in info["wrappers"]:
        return list(folders)
    words = info["raw"][:len(info["raw"]) - len(info["core"])]
    out = list(folders)
    for k, word in enumerate(words):
        tok = str(word)
        value = None
        if tok in ("-C", "--chdir") and k + 1 < len(words):
            value = words[k + 1]
        elif tok.startswith("--chdir="):
            value = word_tail(word, tok[len("--chdir="):])
        elif tok.startswith("-C") and len(tok) > 2:
            value = word_tail(word, tok[2:])
        if value is not None:
            out = join([], [p for f in folders if f
                            for p in word_paths(value, f, project, info["env"], unsure) or [None]] or [None])
    return out


def git_folders(chdirs, here, project, env, unsure) -> list:
    """The folders that `-C`, `--git-dir` and `--work-tree` name; `here` without one."""
    if not chdirs:
        return here
    return join([], [p for d in chdirs for f in here if f for p in word_paths(d, f, project, env, unsure) or [None]]
                or [None])


def folder_repo(folder, manifest):
    """The name of the public repo that holds `folder`, else None; an unknown folder is public."""
    if folder is None:
        return UNKNOWN_FOLDER
    vis, _root, name = repo_of(folder, manifest)
    return name if vis == "public" else None


def _gh_repo_arg(core):
    for k, word in enumerate(core):
        tok = str(word)
        if tok in ("-R", "--repo") and k + 1 < len(core):
            return core[k + 1]
        if tok.startswith("--repo="):
            return word_tail(word, tok[len("--repo="):])
        if tok.startswith("-R") and len(tok) > 2:
            return word_tail(word, tok[2:])
    return None


def first(values):
    return next((v for v in values if v), None)


def public_by_word(word, manifest, env, unsure):
    """public_by_name for a word of the line: any public value counts, and so does an unknown one."""
    names = fill_words(word, env, unsure)
    if not names or any(re.search(r"[$`]", w.ph.rsplit("/", 1)[-1]) or w.globs for w in names):
        return UNKNOWN_REPO
    return first(public_by_name(str(w), manifest) for w in names)


def _gh_api_target(args, folders, manifest, env, unsure):
    req = g.gh_api_request(args)
    method = str(req["method"]) if req["method"] is not None else None
    has_body = bool(req["fields"]) or req["input"] is not None
    if not (method is not None and method not in READ_METHODS or method is None and has_body):
        return None
    found = []
    for word in fill_words(req["endpoint"] or "", env, unsure) or [g.Word("$")]:
        endpoint = g.normalize_endpoint(str(word))
        if endpoint == "graphql":
            values = [str(f).partition("=")[2].lower() for f in req["fields"]]
            if any("mutation" in v for v in values):
                return "GitHub (a GraphQL mutation)"
            # A query in a file may be a mutation: check_text_files reads the file.
            from_file = req["input"] is not None or any(v.startswith("@") for v in values)
            found.append("GitHub (GraphQL text from a file)" if from_file else None)
            continue
        m = REPO_ENDPOINT_RE.match(endpoint)
        if m and m.group(1) in REPO_PLACEHOLDERS:
            found += [folder_repo(f, manifest) for f in folders]
        elif m and not re.search(r"[$`]", m.group(0)):
            found.append(public_by_name(m.group(1), manifest))
        elif re.search(r"[$`]", endpoint) and re.match(r"repos/|[^/]*[$`]", endpoint):
            found.append(UNKNOWN_REPO)
    return first(found)


def _gh_target(core, gh, folders, manifest, env, unsure):
    group, sub, args = str(gh[0]), gh[1], gh[2]
    if group == "api":
        return _gh_api_target(args, folders, manifest, env, unsure)
    if sub is None or str(sub) not in GH_TEXT_SUBS.get(group, set()):
        return None
    repo_arg = _gh_repo_arg(core)
    if repo_arg:
        return public_by_word(repo_arg, manifest, env, unsure)
    return first(folder_repo(f, manifest) for f in folders)


# ---------------------------------------------------------------- text files of git and gh


def file_values(args, letters, takes_value, is_file, short_file=True) -> list:
    """The values of -F (also `-aF x`, `-Fx`) and of the long file options.

    `letters` are the short options with a value and takes_value(name) tells the long ones:
    their value is skipped, so text that starts with a dash is not read as an option."""
    out = []
    k = 0
    while k < len(args):
        word, tok = args[k], str(args[k])
        following = args[k + 1] if k + 1 < len(args) else None
        k += 1
        if tok == "--":
            break
        if tok.startswith("--"):
            name, eq, val = tok.partition("=")
            if is_file(name):
                out.append(word_tail(word, val) if eq else following)
                k += 0 if eq else 1
            elif not eq and takes_value(name):
                k += 1
        elif tok.startswith("-"):
            for i, ch in enumerate(tok[1:], start=2):
                if ch == "F" or ch in letters:
                    rest = tok[i:]
                    if ch == "F" and short_file:
                        # gh takes `-F=x` as `x`; git takes it as `=x`, a name nobody uses
                        out.append(word_tail(word, rest.removeprefix("=")) if rest else following)
                    k += 0 if rest else 1
                    break
                if ch in "Su":  # git: `-S<key>`, `-u<mode>`: the rest is the value
                    break
    return [w for w in out if w is not None]


def git_text_files(sub, args) -> list:
    letters, longs = GIT_VALUE_OPTIONS[sub]
    shortest = 5 if sub == "commit" else 4  # `--fi` is also `--fixup` there
    return file_values(args, letters, lambda name: len(name) > 3 and any(o.startswith(name) for o in longs),
                       lambda name: len(name) >= shortest and g.long_opt(name, "--file"))


def gh_text_files(gh) -> list:
    group, sub, args = str(gh[0]), str(gh[1]), gh[2]

    def takes(name):
        return name in g.GH_API_LONG_VALUE

    if group != "api":
        letters = GH_VALUE_LETTERS.get((group, "create" if sub == "new" else sub), "btR")
        return file_values(args, letters,
                           lambda name: name in GH_VALUE_LONGS and (sub, name) != ("review", "--comment"),
                           lambda name: name in ("--body-file", "--notes-file"))
    out = file_values(args, "XHfqtpF", takes, lambda name: name == "--input", short_file=False)
    # gh reads `@file` only for -F/--field; for -f/--raw-field the text is literal.
    for field in file_values(args, "XHfqtp", takes, lambda name: name == "--field"):
        _key, eq, val = str(field).partition("=")
        if eq and val.startswith("@"):
            out.append(word_tail(field, val[1:]))
    return out


def fed_text(core):
    """True or False: the here-string or here-document of a command stands on the line; None without one."""
    for k, tok in enumerate(core[:-1]):
        if str(tok) == "<<<":
            return not getattr(core[k + 1], "spans", ())
    return True if any(str(t).startswith("<<") for t in core) else None


def shows_text(info) -> bool:
    """True when what the command writes stands on the line: echo, printf, or cat/tee of a
    here-document, a here-string or such a command."""
    core = info["core"]
    base = os.path.basename(str(core[0])) if core else ""
    words = [w for w in g.plain_words(core)[1:] if not str(w).startswith("-")]
    if base in ("echo", "printf"):
        return not any(getattr(w, "spans", ()) for w in words)
    if base not in ("cat", "tee") or base == "cat" and words:
        return False
    fed = fed_text(core)
    if fed is not None:
        return fed
    return info["feed"] is not None and not info["feed"][1] and not any(str(t) == "<" for t in core)


def line_writers(items, project, unsure) -> dict:
    """{real path: [the item of each command of the pass that writes it]}."""
    out: dict = {}
    for item in items:
        info = item["info"]
        core = info["core"]
        if core and os.path.basename(str(core[0])) in NO_TEXT_WRITERS:
            continue
        for target in g.write_targets(info):
            for folder in join(item["cur"], item["here"]):
                for path in word_paths(target, folder, project, info["env"], unsure) if folder else []:
                    out.setdefault(os.path.realpath(path), []).append(item)
    return out


def truncates(info, path, folders, project, unsure) -> bool:
    """True when the command replaces the whole file with its stdout (`> path`)."""
    raw = info["raw"]
    for k, tok in enumerate(raw[:-1]):
        fd = raw[k - 1] if k and g.is_fd_word(raw[k - 1]) else "1"
        if str(tok) in (">", ">|") and g.is_redirect(tok) and str(fd) == "1":
            paths = [os.path.realpath(p) for f in folders if f
                     for p in word_paths(raw[k + 1], f, project, info["env"], unsure)]
            if paths == [path]:
                return True
    return False


def replaced(made, reader, path, project, unsure) -> bool:
    """True when the old content of the file is surely gone before `reader` runs: a command
    before it replaces the file, and it runs whenever the reader does."""
    for item in made:
        if item is reader:
            return False
        alone = item["opens"] and item["chain"] is not None  # its own statement: it always runs
        same = item["chain"] is not None and item["chain"] == reader["chain"]
        if (alone or same) and truncates(item["info"], path, item["cur"], project, unsure):
            return item["at"] < reader["at"]
    return False


def read_text(path):
    """The text of a regular file, or None when the hook cannot read it as text."""
    try:
        if not os.path.isfile(path) or os.path.getsize(path) > MAX_TEXT_FILE:
            return None
        with open(path, "rb") as fh:
            data = fh.read()
    except (OSError, ValueError):
        return None
    return None if b"\0" in data else data.decode("utf-8", errors="replace")


def json_text(text: str) -> str:
    """The text plus, for a JSON request body, its strings without \\u escapes."""
    try:
        return text + "\n" + json.dumps(json.loads(text), ensure_ascii=False)
    except (ValueError, RecursionError):
        return text


def stdin_source(info):
    """The word after `<`, None when the text stands on the line, "" when a program makes it."""
    core = info["core"]
    fed = fed_text(core)
    if fed is not None:
        return None if fed else ""
    for k, tok in enumerate(core[:-1]):
        if str(tok) == "<":
            return core[k + 1]
    feed = info["feed"]
    return None if feed is not None and not feed[1] else ""


def check_text_files(words, item, folders, writers, terms, project, unsure, what):
    """A block reason for the text files of one command that goes to a public repo, else None."""
    info = item["info"]
    how = ("write the text to a file in an earlier command and give its full path, so the hook can check it "
           "before it goes public (a private repo is named with git -C <full path> or gh -R)")
    for word in words:
        if STDIN_RE.match(str(word)):
            word = stdin_source(info)
            if word is None:
                continue
            if not str(word):
                return f"{what} takes its text from a program through stdin, which the hook cannot read; {how}"
        shown = mask(str(word), terms)
        known = [f for f in folders if f] or ([os.sep] if os.path.isabs(str(word)) else [])
        paths = [p for f in known for p in word_paths(word, f, project, info["env"], unsure)]
        loop = len(fill_words(word, info["env"], unsure)) > 1
        seen = False
        for path in dict.fromkeys(paths):
            made = writers.get(os.path.realpath(path), [])
            if not all(shows_text(w["info"]) for w in made):
                return (f"{what} takes its text from {shown}, which this same line writes with a program whose "
                        f"output the hook cannot see; {how}")
            if replaced(made, item, os.path.realpath(path), project, unsure):
                seen = True  # only the new text counts, and it is part of the command text
                continue
            text = read_text(path)
            if text is None and (os.path.lexists(path) or loop and not made):
                return f"{what} takes its text from {shown}, which the hook cannot read as a text file; {how}"
            if text is not None and has_term(json_text(text), terms):
                return f"{what} takes its text from {shown}, which holds a term from the local denylist; {HOW}"
            seen = seen or bool(made) or text is not None
        if not seen:
            return f"{what} takes its text from {shown}, which the hook cannot find or read; {how}"
    return None


def check_bash(payload, terms, project, cwd):
    command = (payload.get("tool_input") or {}).get("command") or ""
    in_command = has_term(command, terms)
    manifest = load_manifest(project)
    passes = g.command_passes(command)
    for number, events in enumerate(passes, start=1):
        unsure = next((unsure_loop_names(command, ev[2]["env"]) for ev in events if ev[0] == "seg"), set())
        items = place(events, cwd, project, unsure)
        for at, item in enumerate(items):
            item["at"] = at
        writers = line_writers(items, project, unsure)
        for item in items:
            # The last pass has the plain variables filled in with the value they have at each command.
            filled_later = number < len(passes) and uses_plain_variable(item["info"])
            reason = check_command(item, in_command, filled_later, writers, manifest, terms, project, unsure)
            if reason:
                return reason
    return None


def uses_plain_variable(info) -> bool:
    env = info["env"]
    return any((m.group(1) or m.group(2)) in env and env[m.group(1) or m.group(2)][2]
               for w in info["raw"] for m in VAR_RE.finditer(getattr(w, "ph", str(w))))


def check_command(item, in_command, filled_later, writers, manifest, terms, project, unsure):
    """A block reason for one command of the line, else None."""
    info = item["info"]
    core, env = info["core"], info["env"]
    base = os.path.basename(str(core[0])) if core else ""
    if in_command and base not in NO_TEXT_WRITERS:
        for target in g.write_targets(info):
            for folder in item["cur"]:
                for path in g.write_paths(target, folder, project, env=env) if folder else []:
                    name = public_file(path, manifest)
                    if name:
                        return (f"this command holds a term from the local denylist and writes "
                                f"{mask(path, terms)} in public repo {mask(name, terms)}; {HOW}")
    if filled_later:
        return None
    parts = g.git_parts(core)
    if parts and str(parts[0]) in GIT_TEXT_SUBS:
        dirs = git_folders(parts[2], item["here"], project, env, unsure)
        name = first(folder_repo(d, manifest) for d in dirs)
        if not name:
            return None
        if in_command:
            return (f"this command holds a term from the local denylist and runs git {parts[0]} "
                    f"in public repo {mask(name, terms)}; {HOW}")
        return check_text_files(git_text_files(str(parts[0]), parts[1]), item, join(dirs, item["here"]), writers,
                                terms, project, unsure, f"git {parts[0]} in public repo {mask(name, terms)}")
    gh = g.gh_parts(core)
    name = _gh_target(core, gh, item["here"], manifest, env, unsure) if gh else None
    if not name:
        return None
    if in_command:
        return (f"this command holds a term from the local denylist and sends text to "
                f"public repo {mask(name, terms)} with gh; {HOW}")
    return check_text_files(gh_text_files(gh), item, item["here"], writers, terms, project, unsure,
                            f"gh to {mask(name, terms)} (public)")


# ---------------------------------------------------------------- entry


def check(payload):
    tool = payload.get("tool_name")
    if tool not in FILE_TOOLS and tool != "Bash":
        return None
    terms = load_terms()
    if terms is None:
        return None
    project = g.project_dir(payload)
    cwd = g.payload_cwd(payload)
    if tool in FILE_TOOLS:
        return check_file_tool(payload, terms, project, cwd)
    return check_bash(payload, terms, project, cwd)


if __name__ == "__main__":
    g.run_guard(NAME, check)
