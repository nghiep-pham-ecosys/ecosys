"""Where a subagent may write (ship-guard, ecosys#238).

A subagent works in its worktree. The main checkout, with the child repos under meta/,
private/ and projects/, is the orchestrator's: a lane edit there lands in no branch of the
lane, and the main session finds a dirty repo. So a write of a subagent (payload with
agent_id) into the main checkout is blocked, except

- below `.tmp-session/wt/<worktree>/`;
- below `.tmp-session/S<n>/`, the session's scratch, where lane briefs put temporary files and
  drafts (skills/core/references/issue-and-brief.md, "Scratch");
- below `.tmp-session/review/`, where lanes put the pages and drafts that Nghiep reads.

Other places are not this rule's business: /tmp, the session scratchpad, tool caches in the
home folder. workspace-boundary-guard covers the other folders under ~/projects.

A path is judged by its real path, so a link in a worktree that points into the main checkout
counts as the main checkout. `rm`, `unlink` and the sources of `mv` act on the link itself, so
there only the folder of the link is resolved.

A target is judged in the folder its own command runs in. A target that starts with a value
the line does not hold (`$TMPDIR/x`, `$(mktemp -d)/x`, a `while read f` variable), or that is
relative to such a folder, passes: it is nearly always scratch, and blocking it would stop
everyday lane commands. A target with a literal folder in front (`<main>/docs/$NAME.md`) is
judged by that folder.
"""

from __future__ import annotations

import os
import re
import shlex
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import _guardlib as g  # noqa: E402
from _folders import fill_words, place, unsure_loop_names, uses_plain_variable  # noqa: E402

SCRATCH = ".tmp-session"
OPEN_RE = re.compile(r"S[0-9]+|review")  # the lane places in .tmp-session/ besides wt/
REMOTE_RE = re.compile(r"[\w.-]+(?:@[\w.-]+)?:")  # rsync host:path
FUNCTION_RE = re.compile(r"[\w-]+\s*\(\)\s*\{|\bfunction\s")
POSITION_RE = re.compile(r"\$(?:\{([1-9])\}|([1-9]))")
MODE_FLAG_RE = re.compile(r"-[rwxXst]+")  # chmod -x f
# Options whose value is a separate word: (short letters, long names).
VALUE_OPTIONS = {
    "touch": ("drt", {"--date", "--reference"}),
    "truncate": ("sr", {"--size", "--reference"}),
    "shred": ("ns", {"--iterations", "--size", "--random-source"}),
    "tee": ("", set()),
    "rm": ("", set()),
    "unlink": ("", set()),
    "chmod": ("", {"--reference"}),
    "chown": ("", {"--reference", "--from"}),
    "mkdir": ("m", {"--mode"}),
    "cp": ("tS", {"--target-directory", "--suffix"}),
    "mv": ("tS", {"--target-directory", "--suffix"}),
    "ln": ("tS", {"--target-directory", "--suffix"}),
    "install": ("tSmog", {"--target-directory", "--suffix", "--mode", "--owner", "--group"}),
    "rsync": ("efBMT", {"--rsh", "--filter", "--exclude", "--include", "--exclude-from", "--include-from",
                        "--files-from", "--log-file", "--backup-dir", "--suffix", "--temp-dir", "--partial-dir",
                        "--compare-dest", "--copy-dest", "--link-dest", "--chmod", "--chown", "--rsync-path",
                        "--max-size", "--min-size", "--bwlimit", "--timeout", "--port", "--info", "--out-format"}),
    "perl": ("eE", set()),
}
HOW = ("write in your worktree (.tmp-session/wt/<worktree>/), in the scratch folder of your brief "
       "(.tmp-session/S<n>/<lane>/) or in the session scratchpad, with absolute paths; a change that belongs in the "
       "main checkout goes back to the orchestrator in the result")


# ---------------------------------------------------------------- which words a command writes


def split_args(base, args):
    """(plain words, {option: [values]}) of a writer: an option value is not a file."""
    letters, longs = VALUE_OPTIONS.get(base, ("", set()))
    plain, options = [], {}
    k = 0
    while k < len(args):
        word, text = args[k], str(args[k])
        k += 1
        if text == "--":
            plain.extend(args[k:])
            break
        if text.startswith("--"):
            name, eq, value = text.partition("=")
            takes = name in longs
            if eq:
                options.setdefault(name, []).append(g.sub_word(word, value))
            elif takes and k < len(args):
                options.setdefault(name, []).append(args[k])
                k += 1
            else:
                options.setdefault(name, [])
            continue
        if not text.startswith("-") or text == "-":
            plain.append(word)
            continue
        for at, letter in enumerate(text[1:], start=1):
            if letter not in letters:
                options.setdefault("-" + letter, [])
                continue
            if text[at + 1:]:
                options.setdefault("-" + letter, []).append(g.sub_word(word, text[at + 1:]))
            elif k < len(args):
                options.setdefault("-" + letter, []).append(args[k])
                k += 1
            break
    return plain, options


def redirect_files(raw) -> list:
    """The files that the redirects of a command write (`[[ a > b ]]` compares, it writes nothing)."""
    pairs = [redirect[-2:] for redirect in g._part_redirects(raw)[1] if len(redirect) > 1]
    return [word for op, word in pairs if ">" in str(op) and not g.is_fd_dup(op, word)]


def program_writes(core) -> list:
    """(word, the link itself is changed) for each file the program of a command writes.

    The programs are those of _guardlib.write_targets. That reader also returns words that are
    no files (the mode of chmod, the script of sed): harmless for the guards that look for a
    protected name, but here every relative word in the main checkout would count."""
    if not core:
        return []
    base = os.path.basename(str(core[0]))
    words = g.plain_words(core)
    args = words[1:]
    if base == "dd":
        return [(g.sub_word(a, str(a)[3:]), False) for a in args if str(a).startswith("of=")]
    if g.edits_in_place(core):
        if base == "sed":
            text = g.text_word_indexes(words)
            args = [w for k, w in enumerate(words) if k and k not in text]
        plain, options = split_args(base, args)
        if base == "perl" and not ({"-e", "-E"} & set(options)):
            plain = plain[1:]  # perl -pi script.pl file
        return [(w, False) for w in plain]
    if base not in g.WRITE_ALL_ARGS and base not in g.COPY_LIKE:
        return []
    plain, options = split_args(base, args)
    if base in ("chmod", "chown"):
        mode_given = "--reference" in options or (
            base == "chmod" and any(MODE_FLAG_RE.fullmatch(str(a)) for a in args))
        plain = plain if mode_given else plain[1:]
    if base in g.WRITE_ALL_ARGS:
        return [(w, base in ("rm", "unlink")) for w in plain]
    into = options.get("-t", []) + options.get("--target-directory", []) if base != "rsync" else []
    replaces = base == "ln" and bool({"-n", "--no-dereference", "-T", "--no-target-directory"} & set(options))
    out = [(w, False) for w in into]
    if base == "install" and {"-d", "--directory"} & set(options):
        return out + [(w, False) for w in plain]
    if base == "ln" and len(plain) == 1 and not into:
        return [(g.Word(os.path.basename(str(plain[0]).rstrip("/")) or "."), True)]
    if plain and not into:
        out.append((plain[-1], replaces))
        plain = plain[:-1]
    if base == "mv":
        out += [(w, True) for w in plain]  # the source leaves its folder
    if base == "rsync":
        out = [(w, link) for w, link in out if not REMOTE_RE.match(str(w))]
    return out


# ---------------------------------------------------------------- which paths a word names


def loop_lists(env) -> dict:
    """The line's variables with each loop list quoted again, so `$(ls a)` in it stays one word."""
    out = {}
    for name, (value, literal, plain) in env.items():
        if not plain:
            value = shlex.join(w.ph for w in g.tokenize(value))
        out[name] = (value, literal, plain)
    return out


def target_paths(word, folder, project, env, unsure) -> list:
    """Absolute paths a write target can name; [] when its folder is not on the line."""
    if not str(word) or getattr(word, "procsub", False) or "{}" in str(word):
        return []  # `find -exec rm {}`: the names are not on the line
    out = []
    for filled in fill_words(word, env, unsure):
        for text in g.brace_expand(filled.ph) if filled.globs else [filled.ph]:
            part = g.Word(text)
            if folder is None and not re.match(r"[/~]|\$\{?(?:HOME|CLAUDE_PROJECT_DIR)\b", str(part)):
                continue  # relative to a folder that is not on the line
            for path in g.write_paths(part, folder or "/", project):
                if path not in out:
                    out.append(path)
    return out


def real_path(path: str, link_itself: bool) -> str:
    if link_itself:
        return os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))
    return os.path.realpath(path)


# ---------------------------------------------------------------- the rule


def in_main_checkout(real: str, root: str, made=()) -> bool:
    """True when `real` (a real path) lies in the main checkout and is no lane place."""
    root = os.path.realpath(root)
    if not g.is_under(real, root):
        return False
    parts = os.path.relpath(real, root).split(os.sep)
    if parts[0] != SCRATCH or len(parts) < 3:
        return True
    if OPEN_RE.fullmatch(parts[1]):
        return False
    # A file beside the worktrees is in none of them; `cp x <worktree>` names the folder itself.
    return parts[1] != "wt" or len(parts) == 3 and not (os.path.isdir(real) or real in made)


def path_reason(path: str, root: str, link_itself=False, links=(), made=()):
    """Why a subagent may not write `path`, else None. `links` are the `ln -s` pairs of the line."""
    head, name = os.path.split(path) if link_itself else (path, "")
    for alias in g.path_aliases(head, links):
        real = real_path(os.path.join(alias, name) if name else alias, link_itself)
        if in_main_checkout(real, root, made):
            shown = path if real == path else f"{path} (real path {real})"
            return f"lanes may not write in the main checkout ({shown}); {HOW}"
    return None


def file_tool_reason(path: str, project: str):
    return path_reason(path, g.workspace_root(project))


def made_folders(items, project, unsure) -> set:
    """Folders that a `mkdir` of the line makes."""
    out = set()
    for item in items:
        core = item["info"]["core"]
        if core and os.path.basename(str(core[0])) == "mkdir":
            for word in split_args("mkdir", g.plain_words(core)[1:])[0]:
                for folder in item["here"]:
                    out.update(os.path.realpath(p) for p in target_paths(word, folder, project, item["env"], unsure))
    return out


def readable(command: str) -> str:
    """The line as this rule reads it.

    The text of a here-document that no shell reads goes: `W=argv[1]` in a `python3 - <<'E'`
    must not count as a new value of the line's own `W`. When the line defines a function, its
    `$1` is a value the hook does not know (the shared reader takes it as empty)."""
    pos = 0
    for kind, body, quoted in g._prepass_full(command)[1]:
        # Search after the `<<` of this body: the same text can stand before it as a real command.
        at = command.find("\n" + body + "\n", max(command.find("<<", pos), pos))
        if at < 0:
            continue
        if kind != "shell" and body.strip() and (quoted or not re.search(r"\$\(|`", body)):
            command = command[:at] + command[at + len(body) + 1:]
            pos = at
        else:
            pos = at + len(body)
    return POSITION_RE.sub(r"${ARG_\1\2}", command) if FUNCTION_RE.search(command) else command


def bash_reason(command: str, cwd: str, project: str):
    """Why a subagent may not run this line, else None."""
    root = g.workspace_root(project)
    command = readable(command)
    passes = g.command_passes(command)
    for number, events in enumerate(passes, start=1):
        unsure = next((unsure_loop_names(command, ev[2]["env"]) for ev in events if ev[0] == "seg"), set())
        made: set = set()

        def lands(folder, made=made):
            return folder is None or os.path.isdir(folder) or os.path.realpath(folder) in made

        # Folders first: a `cd` into a folder that the line makes lands there.
        for _ in range(2):
            items = place(events, cwd, project, unsure, lands)
            for item in items:
                item["env"] = loop_lists(item["info"]["env"])
            made.update(made_folders(items, project, unsure))
        links = [pair for item in items for folder in item["here"] if folder
                 for pair in g.line_symlinks([item["info"]], [[folder]], project)]
        for item in items:
            info = item["info"]
            if number < len(passes) and uses_plain_variable(info):
                continue  # the last pass has the value the variable holds at this command
            # The shell opens a redirect in its own folder; `env -C` moves only the program.
            redirects = [(w, False) for w in redirect_files(info["raw"])]
            for folders, writes in ((item["cur"], redirects), (item["here"], program_writes(info["core"]))):
                # `ln -s <main>/x <worktree>/x` writes the link, not what it will point to.
                known = () if info["core"] and os.path.basename(str(info["core"][0])) == "ln" else links
                for word, link_itself in writes:
                    for folder in folders:
                        for path in target_paths(word, folder, project, item["env"], unsure):
                            reason = path_reason(path, root, link_itself, known, made)
                            if reason:
                                return reason
    return None
