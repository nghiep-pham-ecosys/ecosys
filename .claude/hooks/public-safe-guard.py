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
    "pr": {"create", "edit", "comment", "review", "close"},
    "issue": {"create", "edit", "comment", "close"},
    "release": {"create", "edit"},
    "label": {"create", "edit"},
}
READ_METHODS = {"GET", "HEAD"}
ENTRY_RE = re.compile(r"^\s*-\s*\{(.*)\}\s*(?:#.*)?$")
REPO_ENDPOINT_RE = re.compile(r"^repos/[^/]+/([^/]+)(?:/|$)")
# Options with a value, per command: a value such as `-b "-F x"` is text, not a file option.
GIT_VALUE_LETTERS = {"commit": "mCct", "commit-tree": "mp", "tag": "mu", "notes": "mCc", "merge": "msX"}
GH_VALUE_LETTERS = {
    ("pr", "create"): "aBbHlmprtTR", ("pr", "edit"): "BbtmR", ("pr", "comment"): "bR", ("pr", "review"): "bR",
    ("issue", "create"): "ablmptTR", ("issue", "edit"): "btmR", ("issue", "comment"): "bR",
    ("release", "create"): "ntR", ("release", "edit"): "ntR",
}
TEXT_LONGS = {"--message", "--body", "--title", "--notes", "--comment", "--subject"}
STDIN_RE = re.compile(r"^(?:-|/dev/stdin|/dev/fd/\d+|/proc/(?:self|thread-self|\d+)/fd/\d+)$")
MAX_TEXT_FILE = 5 * 1024 * 1024
UNKNOWN = "(repos.yaml unreadable, so every repo counts as public)"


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
        if entry_name == name and vis == "public":
            return name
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


def _gh_api_target(args, manifest):
    req = g.gh_api_request(args)
    method = str(req["method"]) if req["method"] is not None else None
    has_body = bool(req["fields"]) or req["input"] is not None
    if not (method is not None and method not in READ_METHODS or method is None and has_body):
        return None
    endpoint = g.normalize_endpoint(str(req["endpoint"] or ""))
    if endpoint == "graphql":
        values = [str(f).partition("=")[2].lower() for f in req["fields"]]
        if any("mutation" in v for v in values):
            return "GitHub (a GraphQL mutation)"
        # A query in a file may be a mutation: check_text_files reads the file.
        from_file = req["input"] is not None or any(v.startswith("@") for v in values)
        return "GitHub (GraphQL text from a file)" if from_file else None
    m = REPO_ENDPOINT_RE.match(endpoint)
    return public_by_name(m.group(1), manifest) if m else None


def _gh_target(core, gh, folders, manifest):
    group, sub, args = str(gh[0]), gh[1], gh[2]
    if group == "api":
        return _gh_api_target(args, manifest)
    if sub is None or str(sub) not in GH_TEXT_SUBS.get(group, set()):
        return None
    repo_arg = _gh_repo_arg(core)
    if repo_arg:
        return public_by_name(repo_arg, manifest)
    for folder in folders:
        vis, _root, name = repo_of(folder, manifest)
        if vis == "public":
            return name
    return None


# ---------------------------------------------------------------- text files of git and gh


def file_values(args, value_letters, is_file_long) -> list:
    """The values of -F (also `-aF x`, `-Fx`) and of the long file options."""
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
            if is_file_long(name):
                out.append(g.sub_word(word, val) if eq else following)
                k += 0 if eq else 1
            elif name in TEXT_LONGS and not eq:
                k += 1
        elif tok.startswith("-"):
            for i, ch in enumerate(tok[1:], start=2):
                if ch == "F" or ch in value_letters:
                    rest = tok[i:]
                    if ch == "F":
                        # gh takes `-F=x` as `x`; git takes it as `=x`, a name nobody uses
                        out.append(g.sub_word(word, rest.removeprefix("=")) if rest else following)
                    k += 0 if rest else 1
                    break
                if ch in "Su":  # git: `-S<key>`, `-u<mode>`: the rest is the value
                    break
    return [w for w in out if w is not None]


def git_text_files(sub, args) -> list:
    return file_values(args, GIT_VALUE_LETTERS[sub], lambda name: len(name) > 4 and g.long_opt(name, "--file"))


def gh_text_files(gh) -> list:
    group, sub, args = str(gh[0]), gh[1], gh[2]
    if group != "api":
        return file_values(args, GH_VALUE_LETTERS.get((group, str(sub)), "bR"),
                           lambda name: name in ("--body-file", "--notes-file"))
    req = g.gh_api_request(args)
    out = [req["input"]] if req["input"] is not None else []
    # gh reads `@file` only for -F/--field; for -f/--raw-field the text is literal.
    for field in file_values(args, "XHfqtp", lambda name: name == "--field"):
        _key, eq, val = str(field).partition("=")
        if eq and val.startswith("@"):
            out.append(g.sub_word(field, val[1:]))
    return out


def env_folders(info, folders, project) -> list:
    """`folders`, then the folder that `env -C dir` or `env --chdir=dir` moves to."""
    words = info["raw"][:len(info["raw"]) - len(info["core"])]
    out = list(folders)
    if "env" not in info["wrappers"]:
        return out
    for k, word in enumerate(words):
        tok = str(word)
        value = None
        if tok in ("-C", "--chdir") and k + 1 < len(words):
            value = words[k + 1]
        elif tok.startswith("--chdir="):
            value = g.sub_word(word, tok[len("--chdir="):])
        elif tok.startswith("-C") and len(tok) > 2:
            value = g.sub_word(word, tok[2:])
        if value is not None:
            for folder in folders:
                out += [p for p in g.write_paths(value, folder, project, env=info["env"]) if p not in out]
    return out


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
    if any(str(t).startswith("<<") for t in core):
        return True
    return info["feed"] is not None and not info["feed"][1] and not any(str(t) == "<" for t in core)


def line_writers(infos, cwds, project) -> dict:
    """{real path: [command that writes it on this line]}."""
    out: dict = {}
    for info, folders in zip(infos, cwds):
        core = info["core"]
        if core and os.path.basename(str(core[0])) in NO_TEXT_WRITERS:
            continue
        for target in g.write_targets(info):
            for folder in env_folders(info, folders, project):
                for path in g.write_paths(target, folder, project, env=info["env"]):
                    out.setdefault(os.path.realpath(path), []).append(info)
    return out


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
    if any(str(t).startswith("<<") for t in core):
        return None
    for k, tok in enumerate(core[:-1]):
        if str(tok) == "<":
            return core[k + 1]
    feed = info["feed"]
    return None if feed is not None and not feed[1] else ""


def check_text_files(words, info, folders, writers, terms, project, what):
    """A block reason for the text files of one command that goes to a public repo, else None."""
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
        if getattr(word, "procsub", False) or getattr(word, "globs", False):
            paths = []
        else:
            paths = [p for f in folders for p in g.write_paths(word, f, project, env=info["env"])]
        seen = False
        for path in dict.fromkeys(paths):
            made = writers.get(os.path.realpath(path), [])
            if not all(shows_text(w) for w in made):
                return (f"{what} takes its text from {shown}, which this same line writes with a program whose "
                        f"output the hook cannot see; {how}")
            text = read_text(path)
            if text is None and os.path.lexists(path):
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
    home = g.home_dir()
    manifest = load_manifest(project)
    infos = g.command_infos(command)
    cwds = g.track_cwds(infos, cwd, project, home)
    writers = None
    for info, folders in zip(infos, cwds):
        core = info["core"]
        base = os.path.basename(str(core[0])) if core else ""
        if in_command and base not in NO_TEXT_WRITERS:
            for target in g.write_targets(info):
                for folder in folders:
                    for path in g.write_paths(target, folder, project, home, info.get("env")):
                        name = public_file(path, manifest)
                        if name:
                            return (f"this command holds a term from the local denylist and writes "
                                    f"{mask(path, terms)} in public repo {mask(name, terms)}; {HOW}")
        parts = g.git_parts(core)
        if parts and str(parts[0]) in GIT_TEXT_SUBS:
            here = env_folders(info, folders, project)
            dirs = [g.expand_path(str(d), f, project, home) for d in parts[2] for f in here] or here
            for d in dirs:
                vis, _root, name = repo_of(d, manifest)
                if vis != "public":
                    continue
                if in_command:
                    return (f"this command holds a term from the local denylist and runs git {parts[0]} "
                            f"in public repo {mask(name, terms)}; {HOW}")
                files = git_text_files(str(parts[0]), parts[1])
                if files:
                    writers = line_writers(infos, cwds, project) if writers is None else writers
                    reason = check_text_files(files, info, list(dict.fromkeys([*here, *dirs])), writers, terms, project,
                                              f"git {parts[0]} in public repo {mask(name, terms)}")
                    if reason:
                        return reason
                break
        gh = g.gh_parts(core)
        if gh:
            here = env_folders(info, folders, project)
            name = _gh_target(core, gh, here, manifest)
            if name and not in_command:
                files = gh_text_files(gh)
                if files:
                    writers = line_writers(infos, cwds, project) if writers is None else writers
                    reason = check_text_files(files, info, here, writers, terms, project,
                                              f"gh to {mask(name, terms)} (public)")
                    if reason:
                        return reason
            elif name:
                return (f"this command holds a term from the local denylist and sends text to "
                        f"public repo {mask(name, terms)} with gh; {HOW}")
    return None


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
