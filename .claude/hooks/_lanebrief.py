"""Lane brief checks for lane-brief-guard.py (ecosys#149).

A lane brief follows the template in docs/spec.md Appendix C. It is recognised by
three unindented lines outside code fences: `Task: <repo>#<n>`, `Worktree:` and an
`Ending:` line that tells the lane not to push. Any other prompt is not a lane brief
and is never checked. Field lines count only at the start of a line, not as a list
item (a `- Test:` bullet under Done when is not the Test line).

Two checks, from two lessons seen twice each (skills/lessons/guards.md):

- Test line. Each command on the `Test:` line (the backtick spans, else the text up
  to the first ` (`, ` — ` or `; `) is checked against the target repo. Wrappers
  that only pick a folder or a tool version (`env -C <dir>`, `cd <dir> &&`,
  `mise exec --`, `timeout`, `VAR=value`) and redirects are stripped first, and
  paths into the worktree are made relative. Fragments that are not commands (they
  start with `-`, or their first word is not a path, a known tool or a program on
  PATH) are skipped.
  Blocks only what is certain: a `just` recipe the justfile does not define, `just`
  in a repo with no justfile, `just --justfile/--working-directory` against a
  justfile that checks its `invocation_directory()` (the root `_at-root` recipe:
  that form runs from the lane's own folder and fails the check), an `npm ...` or
  `<tool> run ...` script that the nearest package.json (from the run folder or
  the -C/--dir/--prefix/--cwd folder up to the repo root) does not define, and a
  brief with no Test line. Bare `pnpm/yarn/bun <name>`, workspace options and a
  missing package.json only warn. Paths into a worktree that does not exist yet
  are checked in the repo it will be made from.
  Any other command that the repo's README, CI workflows, justfile, Makefile or
  package.json do not hold gets a warning.
- Checked line. A build lane brief (branch or commit type `feat` or `fix`) needs a
  `Checked:` line that names the `git log` / grep (or issue search) check showing
  the work is not done yet.

The target repo is the worktree named on the `Worktree:` line; when it does not
exist yet, the repo of the `Task:` line in repos.yaml (plus the private overlay).
"""

from __future__ import annotations

import glob
import json
import os
import re
import shutil

import _guardlib as g

AGENT_TOOLS = {"Agent", "Task"}
READ_ONLY_TYPES = {"explore", "plan", "claude-code-guide", "web-fetch", "statusline-setup"}
READ_ONLY_PREFIXES = ("reviewer-",)
BUILD_TYPES = {"feat", "fix"}

FIELD_TMPL = r"^\**{name}\**[ \t]*:[ \t]*\**[ \t]*(.*)$"
FENCE_RE = re.compile(r"^[ \t]*(```|~~~)")
TASK_VALUE_RE = re.compile(r"^`?([A-Za-z0-9._-]+)#(\d+)\b")
BRANCH_RE = re.compile(r"\bBranch\**\s*:\s*\**\s*`?([A-Za-z]+)/")
COMMIT_TYPE_RE = re.compile(r"\bcommit\s+`([a-z]+)(?:\([^)]*\))?!?:")
NO_PUSH_RE = re.compile(r"\b(?:do\s+not|don'?t|never|no)\s+push", re.I)
CHECKED_WORDS_RE = re.compile(r"\b(?:git\s+log|log|grep|rg|search(?:ed)?|gh\s+(?:issue|pr)|ls-files)\b", re.I)
PLACEHOLDER_RE = re.compile(r"<[^>]+>")
NONE_RE = re.compile(r"^(?:none|n/?a)\b", re.I)

RECIPE_RE = re.compile(r"^@?([A-Za-z_][A-Za-z0-9_-]*)(?:[ \t][^:\n]*)?:(?!=)", re.M)
ALIAS_RE = re.compile(r"^alias\s+([A-Za-z_][\w-]*)\s*:=", re.M)
IMPORT_RE = re.compile(r"^import\??\s+['\"]([^'\"]+)['\"]", re.M)
MOD_RE = re.compile(r"^mod\??\s+([A-Za-z_][\w-]*)", re.M)
JUSTFILE_NAMES = ("justfile", "Justfile", ".justfile", "JUSTFILE")
JUST_VALUE_OPTS = {"-f", "--justfile", "-d", "--working-directory", "--shell", "--shell-arg", "--color",
                   "--dotenv-filename", "--dotenv-path", "-E", "--chooser", "--command-color", "--list-heading",
                   "--list-prefix", "--tempdir", "--timestamp-format"}
JUST_DIR_OPTS = {"-f", "--justfile", "-d", "--working-directory"}
NPM_TOOLS = {"npm", "pnpm", "yarn", "bun"}
NPM_DIR_OPTS = {"-C", "--dir", "--prefix", "--cwd"}
NPM_WORKSPACE_OPTS = {"--filter", "-F", "-w", "--workspace"}
NPM_VALUE_OPTS = NPM_DIR_OPTS | NPM_WORKSPACE_OPTS
NPM_BUILTINS = {"install", "i", "ci", "add", "exec", "dlx", "x", "init", "update", "outdated", "audit", "--version"}
TIMEOUT_VALUE_OPTS = {"-s", "--signal", "-k", "--kill-after"}
KNOWN_TOOLS = {"just", "make", "python", "python3", "uv", "pytest", "bash", "sh", "zsh", "node", "npx", "git",
               "actionlint", "gitleaks", "ruff", "mypy", "shellcheck", "typst", "docker"} | NPM_TOOLS
MISE = {"mise", "~/.local/bin/mise"}
MAX_FILE = 2 << 20


def _unfenced(prompt: str) -> str:
    """The prompt without the lines inside ``` or ~~~ code fences (a quoted brief is not a brief)."""
    out, fence = [], None
    for line in prompt.splitlines():
        m = FENCE_RE.match(line)
        if m:
            if fence is None:
                fence = m.group(1)
                continue
            if m.group(1) == fence:
                fence = None
                continue
        if fence is None:
            out.append(line)
    return "\n".join(out)


def field(text: str, name: str):
    m = re.search(FIELD_TMPL.format(name=re.escape(name)), text, re.M)
    return m.group(1).strip() if m else None


def is_read_only(agent_type) -> bool:
    t = (agent_type or "").strip().lower()
    return t in READ_ONLY_TYPES or t.startswith(READ_ONLY_PREFIXES)


def _worktree_path(value: str) -> str:
    for word in value.split():
        word = word.strip("`'\",;·()")
        if word.startswith(("/", "~")):
            return word
    return ""


def parse_brief(prompt: str):
    """The lane brief fields, or None when the prompt is not a lane brief."""
    if not isinstance(prompt, str):
        return None
    text = _unfenced(prompt)
    task = field(text, "Task")
    worktree = field(text, "Worktree")
    ending = field(text, "Ending")
    if task is None or worktree is None or ending is None or not NO_PUSH_RE.search(ending):
        return None
    m = TASK_VALUE_RE.match(task)
    if not m:
        return None
    bm = BRANCH_RE.search(text)
    if bm:
        btype = bm.group(1).lower()
    else:
        cm = COMMIT_TYPE_RE.search(ending)
        btype = cm.group(1) if cm else None
    return {"repo": m.group(1), "issue": m.group(2), "worktree": _worktree_path(worktree), "type": btype,
            "test": field(text, "Test"), "checked": field(text, "Checked")}


def _read(path: str) -> str:
    try:
        if os.path.getsize(path) > MAX_FILE:
            return ""
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def _expand(path: str, cwd: str) -> str:
    home = g.home_dir()
    if path == "~" or path.startswith("~/"):
        path = home + path[1:]
    path = path.replace("$HOME", home)
    if not os.path.isabs(path):
        path = os.path.join(cwd, path)
    return os.path.normpath(path)


def target_base(brief: dict, payload: dict):
    """(folder to check against, worktree path or None). The worktree when it exists, else the repo."""
    cwd = g.payload_cwd(payload)
    wt = brief["worktree"]
    wt_path = _expand(wt, cwd) if wt and not PLACEHOLDER_RE.search(wt) else None
    if wt_path and os.path.isdir(wt_path):
        return wt_path, wt_path
    _org, repos = g.workspace_repos(g.project_dir(payload))
    for name, real, _vis in repos or []:
        if name == brief["repo"] and os.path.isdir(real):
            return real, wt_path
    return None, wt_path


def test_commands(value: str) -> list:
    spans = re.findall(r"`([^`]+)`", value)
    if not spans:
        spans = [re.split(r"\s+\(|\s+[—–]\s+|;\s", value, maxsplit=1)[0]]
    return [s.strip() for s in spans if s.strip() and not s.strip().startswith("-")]


def _tokens(text: str) -> list:
    """The words of one statement, without redirects (read as the other guards read them)."""
    return [str(t) for t in g.plain_words(g.tokenize(text))]


def _statements(command: str) -> list:
    """Split on unquoted `;`, `&&`, `||`, `|`, `(`, `)` and a lone `&`; keep only the first command of a pipe."""
    out, buf, quote, i, piped = [], [], None, 0, False

    def flush():
        part = "".join(buf).strip()
        if part and not piped:
            out.append(part)
        buf.clear()

    while i < len(command):
        ch = command[i]
        nxt = command[i + 1] if i + 1 < len(command) else ""
        if quote:
            if ch == quote:
                quote = None
            elif ch == "\\" and quote == '"' and nxt:
                buf.append(ch)
                i += 1
                ch = command[i]
            buf.append(ch)
        elif ch in "'\"":
            quote = ch
            buf.append(ch)
        elif ch == "\\" and nxt:
            buf.append(ch + nxt)
            i += 1
        elif ch in "()":
            flush()
        elif ch == ";" or (ch in "&|" and nxt == ch):
            flush()
            piped = False
            i += 1 if ch != ";" else 0
        elif ch == "|" and buf and buf[-1] == ">":
            buf.append(ch)  # `>|f`
        elif ch == "|":
            flush()
            piped = True
        elif ch == "&" and (not buf or buf[-1] not in "<>") and nxt != ">":
            flush()
            piped = False
        else:
            buf.append(ch)
        i += 1
    flush()
    return out


def _strip_wrappers(tokens: list):
    """(core tokens, folder the command runs in or None)."""
    run_dir = None
    toks = list(tokens)
    changed = True
    while toks and changed:
        changed = False
        head = toks[0]
        if head == "env":
            i = 1
            while i < len(toks):
                t = toks[i]
                if t in ("-C", "--chdir") and i + 1 < len(toks):
                    run_dir = toks[i + 1]
                    i += 2
                elif t.startswith("--chdir="):
                    run_dir = t.split("=", 1)[1]
                    i += 1
                elif t in ("-u", "--unset") and i + 1 < len(toks):
                    i += 2
                elif t.startswith("-") or re.match(r"^[A-Za-z_]\w*=", t):
                    i += 1
                else:
                    break
            toks = toks[i:]
            changed = True
        elif re.match(r"^[A-Za-z_]\w*=", head):
            toks = toks[1:]
            changed = True
        elif head in MISE or head.endswith("/mise"):
            i = 1
            if i < len(toks) and toks[i] in ("exec", "x"):
                i += 1
                while i < len(toks) and toks[i] != "--":
                    if toks[i] in ("-C", "--cd") and i + 1 < len(toks):
                        run_dir = toks[i + 1]
                        i += 2
                    else:
                        i += 1
                i += 1  # the `--`
                toks = toks[i:]
                changed = True
        elif head == "timeout":
            i = 1
            while i < len(toks) and toks[i].startswith("-"):
                i += 2 if toks[i] in TIMEOUT_VALUE_OPTS else 1
            toks = toks[i + 1:]  # the duration
            changed = True
    core = []
    skip = False
    for t in toks:
        if skip:
            skip = False
            continue
        if re.match(r"^\d*(?:>>?|<|&>)$", t):
            skip = True
            continue
        if re.match(r"^\d*(?:>>?|<|&>)(?:&\d+|\S+)$", t):
            continue
        core.append(t)
    return core, run_dir


def _relpath_word(word: str, roots: list) -> str:
    for root in roots:
        if not root:
            continue
        if word == root:
            return "."
        if word.startswith(root + "/"):
            return word[len(root) + 1:]
    return word


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("'", "").replace('"', "")).strip()


def looks_like_command(prog: str, base: str) -> bool:
    """A path to a program, a tool the workspace uses, or a program on PATH. Prose (`run each figure script`)
    and a relative path to a data or test file (`tests/test_x.py`) are not."""
    if not prog or prog.startswith("-"):
        return False
    if "/" in prog:
        if prog.startswith(("./", "/", "~", "$")):
            return True
        return os.access(os.path.join(base, prog), os.X_OK) and os.path.isfile(os.path.join(base, prog))
    return prog in KNOWN_TOOLS or shutil.which(prog) is not None


def repo_root_of(path: str, base: str) -> str:
    root = g.git_repo_root(path)
    return root if root else base


def _corpus(dirs: list, repo_root: str) -> str:
    files = []
    for d in dict.fromkeys(dirs):
        files += sorted(glob.glob(os.path.join(d, "README*")))
    files += sorted(glob.glob(os.path.join(repo_root, ".github", "workflows", "*.y*ml")))
    for name in JUSTFILE_NAMES + ("Makefile", "makefile", "package.json"):
        files.append(os.path.join(repo_root, name))
    return _norm("\n".join(_read(f) for f in dict.fromkeys(files) if os.path.isfile(f)))


def find_justfile(start: str, stop: str):
    d = os.path.normpath(start)
    stop = os.path.normpath(stop)
    while True:
        for name in JUSTFILE_NAMES:
            p = os.path.join(d, name)
            if os.path.isfile(p):
                return p
        if d == stop or not g.is_under(d, stop):
            return None
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def justfile_names(path: str, depth: int = 0):
    """(recipes and aliases, module names, full text including imports)."""
    text = _read(path)
    names = set(RECIPE_RE.findall(text)) | set(ALIAS_RE.findall(text))
    mods = set(MOD_RE.findall(text))
    names -= {"import", "mod", "alias", "set", "export"}
    if depth < 3:
        for rel in IMPORT_RE.findall(text):
            sub = os.path.normpath(os.path.join(os.path.dirname(path), rel))
            if os.path.isfile(sub):
                n2, m2, t2 = justfile_names(sub, depth + 1)
                names |= n2
                mods |= m2
                text += "\n" + t2
    return names, mods, text


def map_into_base(path: str, roots: list, base: str) -> str:
    """A path inside the worktree (or the repo), moved to the same place under base: a worktree that does not
    exist yet is checked against the repo it will be made from."""
    for r in roots:
        if r and g.is_under(path, r):
            return os.path.normpath(os.path.join(base, os.path.relpath(path, r)))
    return path


def check_just(core: list, lookup: str, repo_root: str, shown: str, roots=(), base=None):
    """A block reason for a `just ...` command, else None."""
    i, recipe, explicit, dir_opt = 1, None, None, False
    while i < len(core):
        t = core[i]
        opt = t.split("=", 1)[0]
        if opt in JUST_VALUE_OPTS:
            val = t.split("=", 1)[1] if "=" in t else (core[i + 1] if i + 1 < len(core) else "")
            if opt in JUST_DIR_OPTS:
                dir_opt = True
            if opt in ("-f", "--justfile"):
                explicit = val
            i += 1 if "=" in t else 2
            continue
        if t == "--set":
            i += 3
            continue
        if t in ("-l", "--list", "--summary", "--evaluate", "--dump", "--help", "-h", "--version", "--choose"):
            return None
        if t.startswith("-") or "=" in t:
            i += 1
            continue
        recipe = t
        break
    if explicit:
        jf = _expand(explicit, lookup)
        if base:
            jf = map_into_base(jf, list(roots), base)
        jf = jf if os.path.isfile(jf) else None
    else:
        jf = find_justfile(lookup, repo_root)
    if not jf:
        return (f"the Test command `{shown}` runs just, but {repo_root} has no justfile; copy the command from the "
                "repo's README or CI workflow")
    names, mods, text = justfile_names(jf)
    if dir_opt and "invocation_directory" in text:
        return (f"the Test command `{shown}` points just at the justfile with --justfile/--working-directory, but "
                f"{jf} checks the folder it is called from, so the lane's own folder fails that check; write "
                "`env -C <worktree> ~/.local/bin/mise exec -- just <recipe>`")
    if recipe is None:
        return None if names else f"the Test command `{shown}` runs just, but {jf} defines no recipe"
    head = re.split(r"::|/", recipe, maxsplit=1)[0]
    if recipe in names or head in mods:
        return None
    listed = ", ".join(sorted(n for n in names if not n.startswith("_"))[:12])
    return (f"the Test command `{shown}` names the just recipe `{recipe}`, which {jf} does not define (recipes: "
            f"{listed or 'none'})")


def npm_call(core: list):
    """(script or None, `run` form?, folder option value or None, workspace option?) of an npm/pnpm/yarn/bun call.
    The script is None for a built-in command (`npm ci`, `pnpm install`, ...)."""
    rest, i, folder, workspace = [], 1, None, False
    while i < len(core):
        t = core[i]
        opt = t.split("=", 1)[0]
        if opt in NPM_VALUE_OPTS:
            val = t.split("=", 1)[1] if "=" in t else (core[i + 1] if i + 1 < len(core) else "")
            if opt in NPM_DIR_OPTS:
                folder = val
            else:
                workspace = True
            i += 1 if "=" in t else 2
            continue
        if not t.startswith("-"):
            rest.append(t)
        i += 1
    if not rest or rest[0] in NPM_BUILTINS:
        return None, False, folder, workspace
    if rest[0] in ("run", "run-script"):
        return (rest[1] if len(rest) > 1 else None), True, folder, workspace
    return rest[0], False, folder, workspace


def npm_script(core: list):
    """The script an npm/pnpm/yarn/bun call runs, or None for a built-in command."""
    return npm_call(core)[0]


def find_package_json(start: str, stop: str):
    d, stop = os.path.normpath(start), os.path.normpath(stop)
    while True:
        p = os.path.join(d, "package.json")
        if os.path.isfile(p):
            return p
        if d == stop or not g.is_under(d, stop):
            return None
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def check_npm(core: list, lookup: str, repo_root: str, shown: str, roots=(), base=None):
    """(block reason or None, [notes]) for an npm/pnpm/yarn/bun call.

    package.json is found from the run folder (or the -C/--dir/--prefix/--cwd folder) up to the repo root. A missing
    script blocks only for `npm ...` and `<tool> run ...`: bare `pnpm <name>`, `yarn <name>` and `bun <name>` may run
    a binary (`bun test` is bun's own runner), so they only warn. Workspace options and a missing package.json warn."""
    tool = os.path.basename(core[0])
    script, run_form, folder, workspace = npm_call(core)
    if script is None:
        return None, []
    start = lookup
    if folder:
        start = _expand(folder, lookup)
        if base:
            start = map_into_base(start, list(roots), base)
    if workspace:
        return None, [f"the Test command `{shown}` picks a workspace package (--filter/--workspace); the hook does "
                      "not check workspace scripts"]
    pj = find_package_json(start, repo_root) if os.path.isdir(start) else None
    if not pj:
        return None, [f"the Test command `{shown}` runs `{script}`, but no package.json was found from {start} up to "
                      f"{repo_root}"]
    try:
        scripts = json.loads(_read(pj) or "{}").get("scripts") or {}
    except (ValueError, AttributeError):
        scripts = {}
    if script in scripts:
        return None, []
    text = (f"the Test command `{shown}` runs the script `{script}`, which {pj} does not define "
            f"(scripts: {', '.join(sorted(scripts)[:12]) or 'none'})")
    if tool == "npm" or run_form:
        return text, []
    return None, [text + f"; `{tool} {script}` may run a binary, so this is only a warning"]


def check_command(command: str, base: str, wt_path, cwd: str):
    """(block reason or None, [notes], checked) for one command of the Test line.

    checked is False when no part of the text looks like a command."""
    notes = []
    roots = [r for r in (wt_path, base) if r]
    run_dir = None
    named_dir = False
    checked = False
    for stmt in _statements(command):
        toks = _tokens(stmt)
        if not toks:
            continue
        if toks[0] in ("cd", "pushd"):
            run_dir = toks[1] if len(toks) > 1 else "~"
            named_dir = True
            continue
        core, rd = _strip_wrappers(toks)
        if rd:
            run_dir, named_dir = rd, True
        if not core or not looks_like_command(core[0], base):
            continue
        checked = True
        if any(r and r in w for w in core for r in roots):
            named_dir = True
        lookup = base
        if run_dir:
            rd_path = _expand(run_dir, cwd)
            under = any(g.is_under(rd_path, r) for r in roots)
            mapped = map_into_base(rd_path, roots, base) if under else None
            if mapped and os.path.isdir(mapped):
                lookup = mapped
            elif os.path.isdir(rd_path):
                lookup = rd_path
                notes.append(f"the Test command `{command}` runs in {rd_path}, outside the lane worktree {base}")
        repo_root = repo_root_of(lookup, base)
        prog = os.path.basename(core[0])
        if prog == "just":
            reason = check_just(core, lookup, repo_root, command, roots, base)
        elif prog in NPM_TOOLS:
            reason, more = check_npm(core, lookup, repo_root, command, roots, base)
            notes += more
        else:
            reason = None
            words = [prog] + [_relpath_word(_expand(w, cwd) if w.startswith(("/", "~")) else w, roots)
                              for w in core[1:]]
            wanted = _norm(" ".join(words))
            if wanted not in _corpus([repo_root, lookup], repo_root):
                notes.append(f"the Test command `{command}` (`{wanted}`) is not in {repo_root}'s README, CI "
                             "workflows, justfile, Makefile or package.json; check that it is how the repo runs its "
                             "tests")
        if reason:
            return reason, notes, checked
    if checked and not named_dir:
        notes.append(f"the Test command `{command}` names no folder, so it runs wherever the lane's shell is; write "
                     "`env -C <worktree> <command>`")
    return None, notes, checked


def check_brief(brief: dict, payload: dict):
    """(block reason or None, [notes]) for a parsed lane brief."""
    reasons, notes = [], []
    test = brief["test"]
    if test is None:
        reasons.append("the lane brief has no `Test:` line; copy the test command from the repo's justfile, README "
                       "or CI workflow (spec Appendix C)")
    elif NONE_RE.match(test):
        notes.append(f"the lane brief's Test line is `{test}`; a lane without a test command is checked by hand")
    else:
        base, wt_path = target_base(brief, payload)
        if base is None:
            notes.append(f"cannot check the Test line: neither the worktree {brief['worktree'] or '(none)'} nor the "
                         f"repo {brief['repo']} was found")
        else:
            any_checked = False
            for cmd in test_commands(test):
                reason, more, checked = check_command(cmd, base, wt_path, g.payload_cwd(payload))
                notes += more
                any_checked = any_checked or checked
                if reason:
                    reasons.append(reason)
                    break
            if not any_checked and not reasons:
                notes.append(f"the Test line `{test}` names no command the hook can check")
    if brief["type"] in BUILD_TYPES:
        checked = brief["checked"]
        if not checked or len(checked.split()) < 3 or not CHECKED_WORDS_RE.search(checked):
            reasons.append(f"a build lane brief ({brief['type']}) needs a `Checked:` line with the `git log "
                           "--oneline -20` and grep (or issue search) that shows the work is not done yet; got "
                           + (f"`{checked}`" if checked else "none"))
    suffix = (" (lessons: Copy a lane's test command from the repo README or CI; Check the repo before building "
              "what an issue says is missing)")
    return ("; ".join(reasons) + suffix if reasons else None), notes


def check(payload: dict):
    if payload.get("tool_name") not in AGENT_TOOLS:
        return None, []
    ti = payload.get("tool_input") or {}
    if not isinstance(ti, dict) or is_read_only(ti.get("subagent_type")):
        return None, []
    brief = parse_brief(ti.get("prompt"))
    if brief is None:
        return None, []
    return check_brief(brief, payload)
