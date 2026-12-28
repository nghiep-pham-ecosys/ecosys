"""Which folder and which paths a word of a Bash line means, for the guard hooks.

public-safe-guard and ship-guard (`_lanewrites.py`) read the events of
`_guardlib.command_passes` with these helpers: `place` follows `cd`, subshells and `env -C`
and gives each command the folders it may run in; `word_paths` fills in the variables and
loop words of the line. An answer the text does not hold is None (a folder) or [] (a path):
each hook decides what an unknown means for its rule.
"""

from __future__ import annotations

import os
import re
import shlex
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import _guardlib as g  # noqa: E402

# A line with one of these runs commands conditionally, repeatedly or later.
BLOCK_WORDS = g.SHELL_KEYWORDS | {"for", "select", "case", "function", "repeat", "foreach", "fi", "done", "esac"}
BLOCK_OPENS = {"if", "for", "while", "until", "case", "select", "repeat", "foreach", "{"}
BLOCK_CLOSES = {"fi", "done", "esac", "end", "}"}
MAX_WORDS = 64  # values one word can take through loop variables
VAR_RE = re.compile(r"\$(?:\{([A-Za-z_]\w*)\}|([A-Za-z_]\w*))")
SEP_RE = re.compile(r"&&|\|\||\|&|[;|&()]")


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


def place(events, cwd, project, unsure, lands=None) -> list:
    """One dict for each command of one pass over the line:

    info, `cur` (the folders its shell may stand in), `here` (the same after `env -C`), and
    `chain`, a number that commands joined by `&&` alone share, or None where a command may
    not run in its turn (after `||` or a pipe, in a nested text, a block or the background).
    None in a folder list is a folder the hook cannot work out.

    After `cd <folder> &&` only the new folder counts, because the next command runs only
    when the cd worked. After any other separator every folder seen so far is a candidate.

    `lands(folder)` is for a caller that wants the likely folder, not every possible one. When it is
    true for every target of a `cd` that runs in its turn (no pipe, background, open block or
    `||`), only the new folder counts after `;` and a new line too, up to the end of its `( )`."""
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
        depth = info["depth"]
        if info["first"] or depth not in levels:
            start = list(levels[depth - 1]["here"]) if depth else [cwd]
            levels[depth] = {"seen": start, "cur": list(start), "sure": True, "firm": None, "outer": [], "open": 0}
        level = levels[depth]
        level["core"] = info["core"]
        ops = "".join(str(o) for o in info["ops"])
        seps = SEP_RE.findall(ops)
        follow_parens(level, seps)
        if "".join(seps) != ops or any(sep in (";", "&", "||", ")") for sep in seps):
            level["cur"] = list(level["firm"] or level["seen"])
        if seps != ["&&"]:
            chain += 1
            level["sure"] = all(sep == ";" for sep in seps)
        words = [str(w) for w in info["raw"]]
        count_blocks(level, words)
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
        in_turn = (not info["wrappers"] and "!" not in words[:1] and "||" not in seps
                   and not {"|", "|&"} & set(seps + following))
        firm = lands and in_turn and not level["open"] and following != ["&"] and all(map(lands, targets))
        level["firm"] = list(targets) if firm else None
        level["cur"] = list(targets) if firm or (in_turn and None not in targets) else list(level["seen"])
        for outer in range(depth - 1, -1, -1):  # `eval 'cd x'` or an alias moves the outer shell as well
            if own_process(levels[outer]["core"]):
                break
            levels[outer]["seen"] = join(levels[outer]["seen"], targets)
            levels[outer]["cur"] = join(levels[outer]["cur"], targets)
            levels[outer]["firm"] = None
    return out


def follow_parens(level, seps) -> None:
    """Keep the sure folder of a shell when a `( )` opens, and take it back when it closes."""
    for sep in seps:
        if sep == "(":
            level["outer"].append(level["firm"])
        elif sep == ")" and level["outer"]:  # else the end of a `case` pattern
            level["firm"] = level["outer"].pop()


def count_blocks(level, words) -> None:
    """Count the open `if`, loop, `case` and `{ }` blocks: a `cd` in one may not run."""
    for word in words:
        if word in BLOCK_OPENS:
            level["open"] += 1
        elif word in BLOCK_CLOSES:
            level["open"] = max(0, level["open"] - 1)
        if word not in g.SHELL_KEYWORDS:
            return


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


def uses_plain_variable(info) -> bool:
    env = info["env"]
    return any((m.group(1) or m.group(2)) in env and env[m.group(1) or m.group(2)][2]
               for w in info["raw"] for m in VAR_RE.finditer(getattr(w, "ph", str(w))))
