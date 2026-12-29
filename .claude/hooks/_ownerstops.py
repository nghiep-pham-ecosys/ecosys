"""Stop points of the main session (ADR 0003, skills/core rule 12; ecosys#237).

ship-guard blocks lanes. The main session may push, open PRs and merge through the
merge tool, but a few actions need Nghiep's yes every time. This module names them, and
ship-guard then answers `ask`: Claude Code shows the permission prompt, also for a
command that an allow rule would pass and in every form the parser reads
(`env -u GH_TOKEN gh ...`, `bash -c '...'`, `gh repo -R x delete`).

What asks:
- a repo: create, fork, delete, archive, rename, edit (visibility and settings), transfer,
  deploy keys, secrets and variables, workflows switched on or off;
- a write `gh api` or `curl api.github.com` call that is not on the list of routine
  endpoints (issues, PRs, labels, statuses, workflow runs), and a GraphQL mutation that is
  not on the list of routine ones: an unknown write asks;
- a forced push, a push that deletes or mirrors refs, a push with a computed argument;
- deletes: a branch with force while its work is not on the default branch, a ref, an issue,
  a release, a run, a project, untracked files (`git clean -f`), and files outside .tmp-session/, /tmp and ~/.cache;
- something public that is not a PR: a release that is no draft, a gist, a comment reply;
- a new login, key or token scope.
"""

from __future__ import annotations

import itertools
import os
import re
import subprocess

import _guardlib as g

READ_METHODS = {"GET", "HEAD"}

# gh <group> <subcommand> -> what it does. The value is the text of the prompt.
GH_ASK = {
    "repo": {
        "create": "creates a repo", "fork": "creates a repo", "delete": "deletes a repo",
        "archive": "archives a repo", "unarchive": "changes a repo's settings",
        "rename": "renames a repo", "edit": "changes a repo's settings or visibility",
    },
    "release": {"delete": "deletes a release", "delete-asset": "deletes a release file",
                "edit": "changes a release (it can publish a draft)"},
    "secret": {"set": "changes a secret", "delete": "deletes a secret", "remove": "deletes a secret"},
    "variable": {"set": "changes an Actions variable", "delete": "deletes an Actions variable",
                 "remove": "deletes an Actions variable"},
    "ssh-key": {"add": "adds a credential", "delete": "deletes a credential"},
    "gpg-key": {"add": "adds a credential", "delete": "deletes a credential"},
    "auth": {"login": "creates a credential", "refresh": "changes the scopes of a token"},
    "gist": {"create": "publishes a gist", "edit": "changes a gist", "rename": "changes a gist",
             "delete": "deletes a gist"},
    "issue": {"delete": "deletes an issue", "transfer": "moves an issue to another repo"},
    "project": {"delete": "deletes a board", "item-delete": "deletes a board item",
                "field-delete": "deletes a board field"},
    "label": {"delete": "deletes a label"},
    "run": {"delete": "deletes a workflow run"},
    "workflow": {"enable": "changes a repo's settings", "disable": "changes a repo's settings"},
    "alias": {"set": "adds a gh alias, which can hide any of these actions", "import": "adds gh aliases"},
    "codespace": {"create": "starts a service that can cost money", "delete": "deletes a codespace"},
}
# A nested group: `gh repo deploy-key add key.pub`.
GH_NESTED = {("repo", "deploy-key"): {"add", "delete"}, ("repo", "autolink"): {"create", "delete"}}

GH_SAME = {"new": "create"}  # gh's own names for a subcommand
# gh options whose next word is a value: `--description -h` is no call for help.
RELEASE_VALUES = ("--notes", "--notes-file", "--title", "--target", "--discussion-category", "--notes-start-tag", "--repo")

# owner/name; one word only when it is a variable, which can hold both.
_REPO = r"^repos/(?:[^/]+/[^/]+|[^/]*[$`{][^/]*)/"
# Write endpoints that belong to the daily work. Everything else asks.
API_ROUTINE = [
    (None, re.compile(_REPO + r"issues(/\d+|/[^/]+)?(/(comments|labels|assignees|lock|reactions|sub_issues|"
                              r"dependencies)(/.*)?)?$")),
    (None, re.compile(_REPO + r"issues/comments/[^/]+(/reactions)?$")),
    (None, re.compile(_REPO + r"pulls/comments/[^/]+(/(reactions|replies))?$")),
    (None, re.compile(_REPO + r"pulls(/[^/]+(/(comments|reviews|requested_reviewers|update-branch)(/.*)?)?)?$")),
    (None, re.compile(_REPO + r"(labels|milestones|statuses|check-runs|check-suites)(/.*)?$")),
    ({"POST"}, re.compile(_REPO + r"actions/(workflows/[^/]+/dispatches|runs/[^/]+/(rerun|cancel|rerun-failed-jobs|"
                                  r"force-cancel)|jobs/[^/]+/rerun)$")),
    ({"POST"}, re.compile(_REPO + r"(git/(blobs|trees|commits|tags|refs)|commits/[^/]+/comments|"
                                  r"releases/generate-notes)$")),
    ({"POST"}, re.compile(r"^markdown(/raw)?$")),
]
# DELETE is routine only where it takes a mark off an issue or a PR.
API_ROUTINE_DELETE = re.compile(_REPO + r"(issues/[^/]+/(labels|assignees|lock)(/.*)?|issues/[^/]+/sub_issue|"
                                        r"pulls/[^/]+/requested_reviewers|.*/reactions/[^/]+)$")
GRAPHQL_ROUTINE = {
    "addprojectv2itembyid", "addprojectv2draftissue", "updateprojectv2itemfieldvalue", "clearprojectv2itemfieldvalue",
    "updateprojectv2itemposition", "updateprojectv2draftissue", "archiveprojectv2item", "unarchiveprojectv2item",
    "convertprojectv2draftissueitemtoissue", "createprojectv2field", "updateprojectv2field",
    "createissue", "updateissue", "closeissue", "reopenissue", "addsubissue", "removesubissue", "reprioritizesubissue",
    "addcomment", "updateissuecomment", "minimizecomment", "addlabelstolabelable", "removelabelsfromlabelable",
    "addassigneestoassignable", "removeassigneesfromassignable", "addreaction", "removereaction",
    "createpullrequest", "updatepullrequest", "closepullrequest", "reopenpullrequest", "updatepullrequestbranch",
    "convertpullrequesttodraft", "markpullrequestreadyforreview", "requestreviews", "addpullrequestreview",
    "addpullrequestreviewthread", "addpullrequestreviewthreadreply", "submitpullrequestreview", "resolvereviewthread",
    "unresolvereviewthread",
}
GRAPHQL_STRING_RE = re.compile(r'"""(?:[^"]|"(?!""))*"""|"(?:\\.|[^"\\])*"', re.DOTALL)
MODE_RE = re.compile(r"(?:^|=|^-[fF])(?:inputs\[)?mode\]?=(.*)$", re.DOTALL)

NOT_MERGED = "deletes a branch whose work is not on the default branch "
PUSH_FORCE = ("--force", "--force-with-lease", "--force-if-includes")
PUSH_REMOVE = ("--delete", "--mirror", "--prune")
PUSH_CONFIG_RE = re.compile(r"^remote\.[^=]*\.(push|mirror)(=|$)", re.IGNORECASE)

MERGE_TOOLS = ("tools/ship/merge", "tools/ship/stack-merge")
DELETE_PROGS = {"rm", "unlink", "shred", "srm", "trash", "trash-put", "rimraf"}
FIND_EXEC = {"-exec", "-execdir", "-ok", "-okdir"}
# Folders that a tool builds again. A name on this list may be deleted anywhere.
REBUILT = {"__pycache__", "node_modules", ".pytest_cache", ".ruff_cache", ".mypy_cache"}

CURL_METHOD_RE = re.compile(r"^(-[sSfkLivgN#]*X|--request|--method)(=?)(.*)$")
CURL_BODY = ("-d", "--data", "--data-raw", "--data-binary", "--data-urlencode", "--json", "-F", "--form", "-T",
             "--upload-file", "--post-data", "--post-file", "--body-data", "--body-file")


def _has(args, *names) -> bool:
    """One of the long options, also as --name=value (not --name=false)."""
    for a in args:
        text = str(a)
        if text == "--":
            return False
        name, eq, value = text.partition("=")
        if name in names and not (eq and value.lower() in ("false", "0")):
            return True
    return False


MKTEMP_RE = re.compile(r"\$\(mktemp(?: -[dqu]+| /tmp/[\w.-]+)*\)")
BRANCH_NOW = ("$(git branch --show-current)", "$(git rev-parse --abbrev-ref HEAD)")


class _Line:
    """What the words of one pass of the line can stand for."""

    def __init__(self, segs, infos, more):
        self.more = more  # another pass follows, with the variables of the line filled in
        self.loops, self.spoiled = {}, set()
        self.git_env = False
        seen = {}
        for seg, info in zip(segs, infos):
            words = [str(t) for t in seg]
            core = info["core"]
            for w in words:
                m = re.match(r"(\w+)\+?=", w)
                if m:
                    seen[m.group(1)] = seen.get(m.group(1), 0) + 1
                    self.git_env |= m.group(1) in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR")
            name = str(core[0]) if core else ""
            if name in ("read", "mapfile", "readarray", "getopts", "printf", "unset", "vared"):
                self.spoiled |= set(words)
            if len(core) > 3 and name in ("for", "select") and str(core[2]) == "in":
                key = str(core[1])
                if key in self.loops or any(g.is_dynamic(w) for w in core[3:]):
                    self.spoiled.add(key)
                else:
                    self.loops[key] = [str(w) for w in core[3:]]
        self.spoiled |= {k for k in self.loops if k in seen}

    def later(self, word, env) -> bool:
        """True when each variable of the word has a plain value from this line: the next pass
        has the values filled in, and that one is judged."""
        text = str(word)
        if not self.more or "$" not in text or "$(" in text or "`" in text:
            return False
        names = [a or b for a, b in re.findall(r"\$(?:\{(\w+)\}|(\w+))", text)]
        return len(names) == text.count("$") and all(
            n in env and n not in self.spoiled and (all(env[n][1:]) or MKTEMP_RE.fullmatch(env[n][0]))
            for n in names)

    def forms(self, word) -> list[str]:
        """The texts the word can be: one per value of a `for` loop; a new mktemp path is in /tmp."""
        text = MKTEMP_RE.sub("/tmp/mktemp-path", str(word))
        names = [n for n in self.loops if n not in self.spoiled and re.search(r"\$(\{%s\}|%s\b)" % (n, n), text)]
        out = []
        for values in itertools.islice(itertools.product(*(self.loops[n] for n in names)), 200):
            form = text
            for name, value in zip(names, values):
                form = re.sub(r"\$(\{%s\}|%s\b)" % (name, name), lambda _m, v=value: v, form)
            out.append(form)
        return out


class _Place:
    """The folders a command may run in. known: "yes", "no" (computed) or "later" (next pass)."""

    def __init__(self, folders, known="yes"):
        self.folders, self.known = folders, known

    def moved(self, word, line, env, project, home):
        if line.later(word, env):
            return _Place(self.folders, "later")
        forms = line.forms(word)
        if any(re.search(r"[$`*?\[]", _plain_vars(f)) for f in forms) or not forms:
            return _Place(self.folders, "no")
        known = self.known if any(_relative(f) for f in forms) else "yes"
        return _Place([g.expand_path(f, d, project, home) for f in forms for d in self.folders], known)


def _plain_vars(text) -> str:
    """The text without the leading variables that expand_path fills in."""
    return re.sub(r"^\$(\{(HOME|PWD|CLAUDE_PROJECT_DIR)\}|(HOME|PWD|CLAUDE_PROJECT_DIR)\b)", "", text)


def _relative(text) -> bool:
    if text.startswith("~"):
        return text[1:2] in ("+", "-")
    return not (text.startswith("/") or re.match(r"\$(\{(HOME|CLAUDE_PROJECT_DIR)\}|(HOME|CLAUDE_PROJECT_DIR)\b)", text))


def _places(infos, line, cwd, project, home):
    """One _Place per command: moved by the `cd`s before it, back after a subshell or `bash -c`."""
    now, parens, evals, last = {0: _Place([cwd])}, {0: []}, {}, 0
    for info in infos:
        depth = info["depth"]
        for d in range(last + 1, depth + 1):
            now[d], parens[d] = now[d - 1], []
        for d in range(last, depth, -1):
            if evals.get(d - 1):  # eval runs in the same shell
                now[d - 1] = now[d]
        last = depth
        for ch in "".join(str(o) for o in info["ops"]):
            if ch == "(":
                parens[depth].append(now[depth])
            elif ch == ")" and parens[depth]:
                now[depth] = parens[depth].pop()
        yield now[depth]
        cmd = info["core"]
        evals[depth] = bool(cmd) and str(cmd[0]) == "eval"
        name, args = g.cd_call(cmd)
        if not name:
            continue
        words = [a for a in args if str(a) in ("-", "") or not str(a).startswith("-")]
        if name == "popd" or (name == "pushd" and not words) or (words and re.match(r"-$|\+\d", str(words[0]))):
            now[depth] = _Place(now[depth].folders, "no")
        elif words:
            now[depth] = now[depth].moved(words[0], line, info["env"], project, home)
        else:
            digit = g.digit_folder(cmd)
            now[depth] = _Place([home] + ([os.path.join(f, digit) for f in now[depth].folders] if digit else []))


def _options(args, value_opts, value_letters=""):
    """The options of args, without the words that are the value of another option."""
    out, skip = [], False
    for a in args:
        text = str(a)
        if skip:
            skip = False
            continue
        if text == "--":
            break
        if not text.startswith("-") or text == "-":
            continue
        out.append(text)
        if text.startswith("--"):
            skip = text in value_opts
        else:
            at = next((k for k, ch in enumerate(text[1:], 1) if ch in value_letters), None)
            skip = at == len(text) - 1
    return out


# ---------------------------------------------------------------- gh


def _mutation_fields(text) -> list[str]:
    """The names of the top-level fields of each mutation; "?" for what is no plain field."""
    text = re.sub(r"#[^\n]*", " ", GRAPHQL_STRING_RE.sub('""', text))
    out = []
    for start in re.finditer(r"\bmutation\b", text):
        braces = parens = 0
        field = directive = False
        for tok in re.findall(r"[A-Za-z_]\w*|\.\.\.|\S", text[start.end():]):
            if tok in "()":
                parens += 1 if tok == "(" else -1
            elif parens:
                continue
            elif tok == "{":
                braces += 1
            elif tok == "}":
                braces -= 1
                if braces <= 0:
                    break
            elif braces != 1:
                continue
            elif tok == ":" and out:
                out.pop()  # it was an alias
            elif tok == "@":
                directive = True
            elif directive:
                directive = False
            elif re.match(r"[A-Za-z_]", tok):
                field = True
                out.append(tok)
            elif tok != ",":
                out.append("?")
        if not field or braces or parens:
            out.append("?")
    return out


def _api(args):
    req = g.gh_api_request(args)
    method = str(req["method"]) if req["method"] is not None else None
    if method is None:
        method = "POST" if req["fields"] or req["input"] is not None else "GET"
    endpoint = g.normalize_endpoint(req["endpoint"] or "")
    if endpoint.rsplit("/", 1)[-1].lower() == "graphql":
        docs = [str(f).split("=", 1)[1] for f in req["fields"] if str(f).startswith("query=")]
        names = [n for d in docs for n in _mutation_fields(d)]
        other = [n for n in names if n.lower() not in GRAPHQL_ROUTINE]
        return f"sends the GraphQL mutation {', '.join(other[:3])}" if other else None
    if method in READ_METHODS:
        return None
    if method == "DELETE":
        return None if API_ROUTINE_DELETE.match(endpoint) else f"deletes {endpoint or 'something'} through the API"
    for methods, rx in API_ROUTINE:
        if (methods is None or method in methods) and rx.match(endpoint):
            return _workflow_inputs(req["fields"], req["input"] is not None) if endpoint.endswith("/dispatches") else None
    return f"changes {endpoint or 'an endpoint the guard cannot read'} through the API ({method})"


def _workflow_inputs(words, hidden):
    if hidden:
        return "starts a workflow with inputs the guard cannot read (they can post comment replies)"
    for w in words:
        m = MODE_RE.search(str(w))
        if m and (m.group(1).strip("\"'") == "reply" or re.search(r"[$`]", m.group(1))):
            return "posts comment replies in Nghiep's name"
    return None


def gh_reason(parts):
    group, sub, args = str(parts[0]), str(parts[1]) if parts[1] is not None else "", parts[2]
    group, sub = {"cs": "codespace"}.get(group, group), GH_SAME.get(sub, sub)
    texts = [str(a) for a in args]
    if any(t in ("--help", "-h") and (k == 0 or not texts[k - 1].startswith("-")) for k, t in enumerate(texts)):
        return None
    if group == "api":
        return _api(args)
    what = GH_ASK.get(group, {}).get(sub)
    if what:
        return what
    words = [str(a) for a in g.plain_words(args)]
    nested = GH_NESTED.get((group, sub))
    if nested and any(w in nested for w in words[:3]):
        return "changes a repo's settings"
    if (group, sub) == ("repo", "sync") and _has(args, "--force"):
        return "overwrites a branch (repo sync --force)"
    if (group, sub) == ("release", "create"):
        options = _options(args, RELEASE_VALUES, "nFtR")
        if not (_has(options, "--draft") or (_short(options, "d", "nFtR") and "-d=false" not in options)):
            return "publishes a release"
    if (group, sub) == ("release", "upload") and _has(args, "--clobber"):
        return "overwrites a release file"
    if (group, sub) == ("project", "edit") and _has(args, "--visibility"):
        return "changes who can see a board"
    if (group, sub) == ("pr", "close") and (_has(args, "--delete-branch") or _short(args, "d", "cR")):
        return "deletes a branch whose PR is not merged"
    if (group, sub) == ("workflow", "run"):
        return _workflow_inputs(args, _has(args, "--json"))
    return None


# ---------------------------------------------------------------- git


def _short(args, letter, value_letters="") -> bool:
    """A short option, also inside a group (-fu), but not inside another option's value."""
    for a in args:
        text = str(a)
        if text == "--":
            return False
        if text.startswith("-") and not text.startswith("--"):
            for ch in text[1:]:
                if ch == letter:
                    return True
                if ch in value_letters:
                    break
    return False


def _long(args, names) -> str | None:
    for a in args:
        if str(a) == "--":
            return None
        for name in names:
            if g.long_opt(str(a), name):  # git takes any unique prefix
                return name
    return None


def _push(args, configs, env, line, piped):
    if piped:
        return "is a push whose refs come from another program"
    args = g.plain_words(args)
    if _short(args, "f", "o") or _long(args, PUSH_FORCE):
        return "is a forced push"
    if _short(args, "d", "o") or _long(args, PUSH_REMOVE):
        return "deletes or overwrites branches on the remote"
    if any(PUSH_CONFIG_RE.match(str(c)) for c in configs):
        return "is a push whose refs come from a config value"
    for a in args:
        text = str(a)
        if g.is_dynamic(a):
            if text in BRANCH_NOW or line.later(a, env):
                continue
            return f"is a push with an argument the guard cannot read ({text})"
        if text.startswith("-"):
            continue
        if text.startswith("+"):
            return f"is a forced push ({text})"
        if text.startswith(":") and len(text) > 1:
            return f"deletes a branch or tag on the remote ({text})"
    return None


def _git(folder, *args):
    try:
        done = subprocess.run(["git", "-C", folder, *args], capture_output=True, text=True, timeout=5)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def _merged(branch, folder) -> bool:
    """True when merging the branch into the default branch on the remote would change nothing.
    This also holds after a squash merge, where git itself calls the branch unmerged."""
    if branch.startswith("-") or not re.fullmatch(r"[\w./+#=%-]+", branch):
        return False  # `-`, `@{-1}`, a computed name
    main = _git(folder, "rev-parse", "--abbrev-ref", "origin/HEAD") or "origin/main"
    before = _git(folder, "rev-parse", "--verify", main + "^{tree}")
    if before and _git(folder, "for-each-ref", "refs/heads/" + branch) == "":
        return True  # no such branch: git deletes nothing
    after = _git(folder, "merge-tree", "--write-tree", main, "refs/heads/" + branch)
    return bool(before) and before == after


def _git_place(cmd, place, line, env, project, home):
    """The folder after each `-C`; not known with --git-dir, --work-tree or GIT_DIR."""
    words, k = list(cmd[1:]), 0
    fixed = line.git_env
    while k < len(words) and str(words[k]).startswith("-"):
        text = str(words[k])
        if text == "-C" and k + 1 < len(words):
            place = place.moved(words[k + 1], line, env, project, home)
        fixed |= text.startswith(("--git-dir", "--work-tree"))
        k += 2 if text in g.GIT_OPTS_WITH_VALUE else 1
    return _Place(place.folders, "no") if fixed else place


def git_reason(parts, info, place, line, project, home):
    sub, args, configs, env = str(parts[0]), parts[1], parts[3], info["env"]
    piped = "xargs" in info["wrappers"]
    if any(str(c).lower().startswith("alias.") for c in configs):
        return "runs a git alias made on the same line"
    if sub == "push":
        return _push(args, configs, env, line, piped)
    if sub in ("send-pack", "http-push"):
        return "is a push that skips the normal checks"
    place = _git_place(info["core"], place, line, env, project, home)
    if sub == "branch":
        delete = _short(args, "d", "u") or _long(args, ("--delete",))
        if _short(args, "D", "u") or (delete and (_short(args, "f", "u") or _long(args, ("--force",)))):
            names = [a for a in g.plain_words(args) if str(a) == "-" or not str(a).startswith("-")]
            if piped:
                return NOT_MERGED + "(names from another program)"
            left = []
            for name in names:
                if place.known == "later" or line.later(name, env):
                    continue
                for form in line.forms(name):
                    if place.known == "no" or not all(_merged(form, f) for f in place.folders):
                        left.append(form)
            if left:
                return NOT_MERGED + f"({', '.join(left[:3])})"
    if sub == "update-ref" and (_short(args, "d") or _long(args, ("--stdin",))):
        return "deletes a ref"
    if sub == "clean":
        options = _options(args, ("--exclude",), "e")
        if (_short(options, "f") or _long(options, ("--force",))) and not (
                _short(options, "n") or _long(options, ("--dry-run",))):
            if place.known == "no" or (place.known == "yes" and not all(
                    _scratch(f + "/x", project, home) for f in place.folders)):
                return "deletes untracked files"
    return None


# ---------------------------------------------------------------- deletes


def _scratch(path, project, home) -> bool:
    """True when path lies inside (is not itself) a folder made for temporary files."""
    path = os.path.normpath(path)
    real = os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))
    root = g.workspace_root(project)
    roots = [os.path.join(root, ".tmp-session"), "/tmp", "/var/tmp", "/dev/shm", os.path.join(home, ".cache")]
    roots += [os.path.realpath(r) for r in roots]
    return any(real != r and g.is_under(real, r) for r in roots)


def _unsafe_target(word, place, line, env, project, home) -> bool:
    if line.later(word, env):
        return False
    for alt in (a for form in line.forms(word) for a in g.brace_expand(form)):
        if ".." not in alt.split("/") and REBUILT & set(alt.split("/")):
            continue
        if _relative(alt) and place.known != "yes":
            if place.known == "no":
                return True
            continue
        for folder in place.folders:
            path = g.expand_path(alt, folder, project, home)
            known = re.split(r"[$`*?\[]", path, maxsplit=1)[0]
            if known != path:
                if ".." in path[len(known):].split("/"):
                    return True
                path = known + "x"  # judge the folder in front of the computed part
            if not _scratch(path, project, home):
                return True
    return False


def _finds_only_rebuilt(words) -> bool:
    """`find . -name __pycache__ -exec rm ...`: one plain name, no other condition joined by `or` or `not`."""
    names = [words[k + 1] for k, w in enumerate(words[:-1]) if w == "-name"]
    return bool(names) and set(names) <= REBUILT and not {"-o", "-or", "!", "-not", ","} & set(words)


def delete_reason(info, place, line, project, home):
    cmd, env = info["core"], info["env"]
    base = os.path.basename(str(cmd[0]))
    args = g.plain_words(cmd[1:])
    if base in DELETE_PROGS:
        targets, only_names = [], False
        for a in args:
            if str(a) == "--" and not only_names:
                only_names = True
            elif only_names or not str(a).startswith("-"):
                targets.append(a)
        if "xargs" in info["wrappers"]:
            return "deletes files whose names come from another program"
        # `{}` of find -exec is judged with the find command itself.
        bad = [str(t) for t in targets if str(t) != "{}" and _unsafe_target(t, place, line, env, project, home)]
        if bad:
            return f"deletes files outside .tmp-session/ ({', '.join(bad[:3])})"
    if base == "find":
        words = [str(a) for a in args]
        runs = [words[k + 1] for k, w in enumerate(words[:-1]) if w in FIND_EXEC]
        if ("-delete" in words or any(os.path.basename(r) in DELETE_PROGS for r in runs)) and not _finds_only_rebuilt(words):
            starts = []
            for a in args:
                if str(a) in ("-L", "-H", "-P"):
                    continue
                if str(a).startswith(("-", "(", "!")):
                    break
                starts.append(a)
            for start in starts or ["."]:
                # The start itself can go too, but `find .tmp-session -name x` is daily work.
                if line.later(start, env):
                    continue
                if any(_unsafe_target(form.rstrip("/") + "/x", place, line, env, project, home)
                       for form in line.forms(start)):
                    return f"deletes files outside .tmp-session/ (find {start})"
    return None


# ---------------------------------------------------------------- network clients


def http_reason(cmd):
    if os.path.basename(str(cmd[0])) not in ("curl", "wget"):
        return None
    words = [str(a) for a in cmd[1:]]
    if not any("api.github.com" in w or "uploads.github.com" in w for w in words):
        return None
    method = None
    for k, w in enumerate(words):
        m = CURL_METHOD_RE.match(w)
        if m:
            method = (m.group(3) or (words[k + 1] if k + 1 < len(words) else "")).upper()
    if method in READ_METHODS:
        return None
    if not method and any(w in ("-G", "--get") for w in words):
        return None
    if method or any(w.split("=", 1)[0] in CURL_BODY or re.match(r"^-[sSfkLivgN#]*[dFT]", w) for w in words):
        return "writes to the GitHub API outside gh"
    return None


# ---------------------------------------------------------------- entry


def _runs_merge_tool(cmd) -> bool:
    words = [str(t) for t in cmd]
    if words and re.fullmatch(r"python[\d.]*", os.path.basename(words[0])):
        words = words[1:]
    return bool(words) and words[0].endswith(MERGE_TOOLS) and "--dry-run" not in words


def reason(command, cwd, project):
    """Why this command needs Nghiep's yes, or None."""
    home = g.home_dir()
    passes = g.command_passes(command)
    for number, events in enumerate(passes, 1):
        segs = [e[1] for e in events if e[0] == "seg"]
        infos = [e[2] for e in events if e[0] == "seg"]
        line = _Line(segs, infos, number < len(passes))
        merges = False
        for seg, info, place in zip(segs, infos, _places(infos, line, cwd, project, home)):
            if not info["core"]:
                continue
            merges = merges or _runs_merge_tool(info["core"])
            if "env" in info["wrappers"]:
                place = _env_place(seg, info, place, line, project, home)
            why = _one(info, place, line, project, home)
            if why and merges and why.startswith(NOT_MERGED):
                continue  # the cleanup after a merge; shell-guard lets it run only on VERDICT: MERGED
            if why:
                return f"this command {why}. ADR 0003 asks for Nghiep's yes for it, each time"
    return None


def _env_place(seg, info, place, line, project, home):
    """`env -C DIR cmd` runs in DIR."""
    front = list(seg)[:len(seg) - len(info["core"])]
    for k, word in enumerate(front):
        text = str(word)
        if text in ("-C", "--chdir") and k + 1 < len(front):
            return place.moved(front[k + 1], line, info["env"], project, home)
        if text.startswith("--chdir=") or re.match(r"-C.", text):
            return place.moved(text.split("=", 1)[1] if "=" in text else text[2:], line, info["env"], project, home)
    return place


def _one(info, place, line, project, home):
    cmd = info["core"]
    gh = g.gh_parts(cmd)
    if gh:
        return gh_reason(gh)
    git = g.git_parts(cmd)
    if git:
        return git_reason(git, info, place, line, project, home)
    return delete_reason(info, place, line, project, home) or http_reason(cmd)
