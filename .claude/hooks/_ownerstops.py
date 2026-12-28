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
- deletes: a branch with force while its work is not on the default branch, a ref, an issue, a release, a run, a project, untracked
  files (`git clean -f`), and files outside .tmp-session/, /tmp and ~/.cache;
- something public that is not a PR: a release that is no draft, a gist, a comment reply;
- a new login, key or token scope.
"""

from __future__ import annotations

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
    "codespace": {"create": "starts a service that can cost money", "delete": "deletes a codespace"},
}
# A nested group: `gh repo deploy-key add key.pub`.
GH_NESTED = {("repo", "deploy-key"): {"add", "delete"}, ("repo", "autolink"): {"create", "delete"}}

_REPO = r"^repos/(?:[^/]+/)?[^/]+/"
# Write endpoints that belong to the daily work. Everything else asks.
API_ROUTINE = [
    (None, re.compile(_REPO + r"issues(/\d+|/[^/]+)?(/(comments|labels|assignees|lock|reactions|sub_issues|"
                              r"dependencies)(/.*)?)?$")),
    (None, re.compile(_REPO + r"issues/comments/[^/]+(/reactions)?$")),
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
MUTATION_FIELD_RE = re.compile(r"\b([A-Za-z_]\w*)\s*\(\s*input\s*:")

PUSH_FORCE = ("--force", "--force-with-lease", "--force-if-includes")
PUSH_REMOVE = ("--delete", "--mirror", "--prune")
PUSH_CONFIG_RE = re.compile(r"^remote\.[^=]*\.(push|mirror)(=|$)", re.IGNORECASE)

MERGE_TOOLS = ("tools/ship/merge", "tools/ship/stack-merge")
DELETE_PROGS = {"rm", "unlink", "shred", "srm", "trash", "trash-put", "rimraf"}
FIND_EXEC = {"-exec", "-execdir", "-ok", "-okdir"}
# Folders that a tool builds again. A name on this list may be deleted anywhere.
REBUILT = {"__pycache__", "node_modules", ".pytest_cache", ".ruff_cache", ".mypy_cache"}

CURL_METHOD_RE = re.compile(r"^(-X|--request|--method)(=?)(.*)$")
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


def _settled(word, env) -> bool:
    """True when each variable of the word has a plain value from the same line. The parser
    then gives the command a second time with the values filled in, and that one is judged."""
    text = str(word)
    if "$" not in text or "$(" in text or "`" in text:
        return False
    names = [a or b for a, b in re.findall(r"\$(?:\{(\w+)\}|(\w+))", text)]
    return len(names) == text.count("$") and all(n in env and all(env[n][1:]) for n in names)


# ---------------------------------------------------------------- gh


def _api(args):
    req = g.gh_api_request(args)
    method = str(req["method"]) if req["method"] is not None else None
    if method is None:
        method = "POST" if req["fields"] or req["input"] is not None else "GET"
    endpoint = g.normalize_endpoint(req["endpoint"] or "")
    if endpoint.rsplit("/", 1)[-1].lower() == "graphql":
        text = " ".join(str(f) for f in req["fields"])
        if not re.search(r"\bmutation\b", text):
            return None
        names = MUTATION_FIELD_RE.findall(text)
        other = [n for n in names if n.lower() not in GRAPHQL_ROUTINE]
        if names and not other:
            return None
        return f"sends the GraphQL mutation {', '.join(other) or 'of this query'}"
    if method in READ_METHODS:
        return None
    if method == "DELETE":
        return None if API_ROUTINE_DELETE.match(endpoint) else f"deletes {endpoint or 'something'} through the API"
    for methods, rx in API_ROUTINE:
        if (methods is None or method in methods) and rx.match(endpoint):
            if endpoint.endswith("/dispatches") and any(str(f).endswith("=reply") for f in req["fields"]):
                return "posts comment replies in Nghiep's name"
            return None
    return f"changes {endpoint or 'an endpoint the guard cannot read'} through the API ({method})"


def _workflow_run(args):
    if any(str(a) == "mode=reply" or str(a).endswith("=mode=reply") for a in args):
        return "posts comment replies in Nghiep's name"
    return None


def gh_reason(parts):
    group, sub, args = str(parts[0]), str(parts[1]) if parts[1] is not None else "", parts[2]
    if any(str(a) in ("--help", "-h") for a in args):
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
    if (group, sub) == ("release", "create") and not (_has(args, "--draft") or "-d" in words):
        return "publishes a release"
    if (group, sub) == ("release", "upload") and _has(args, "--clobber"):
        return "overwrites a release file"
    if (group, sub) == ("project", "edit") and _has(args, "--visibility"):
        return "changes who can see a board"
    if (group, sub) == ("pr", "close") and (_has(args, "--delete-branch") or "-d" in words):
        return "deletes a branch whose PR is not merged"
    if (group, sub) == ("workflow", "run"):
        return _workflow_run(args)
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
            # git takes any unique prefix; two characters of a name are enough to be careful.
            if len(str(a).split("=", 1)[0]) >= 4 and g.long_opt(str(a), name):
                return name
    return None


def _push(args, configs, env):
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
            if _settled(a, env):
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
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def _merged(branch, folder) -> bool:
    """True when merging the branch into the default branch on the remote would change nothing.
    This also holds after a squash merge, where git itself calls the branch unmerged."""
    if branch.startswith("-"):
        return False
    main = _git(folder, "rev-parse", "--abbrev-ref", "origin/HEAD") or "origin/main"
    before = _git(folder, "rev-parse", "--verify", main + "^{tree}")
    if before and _git(folder, "for-each-ref", "refs/heads/" + branch) == "":
        return True  # no such branch: git deletes nothing
    after = _git(folder, "merge-tree", "--write-tree", main, "refs/heads/" + branch)
    return bool(before) and before == after


def git_reason(parts, cwds, project, home, env):
    sub, args, chdirs, configs = str(parts[0]), parts[1], parts[2], parts[3]
    if sub == "push":
        return _push(args, configs, env)
    if sub in ("send-pack", "http-push"):
        return "is a push that skips the normal checks"
    if sub == "branch":
        delete = _short(args, "d", "u") or _long(args, ("--delete",))
        if _short(args, "D", "u") or (delete and (_short(args, "f", "u") or _long(args, ("--force",)))):
            folder = g.expand_path(str(chdirs[0]), cwds[0], project, home) if chdirs else cwds[0]
            names = [a for a in g.plain_words(args) if not str(a).startswith("-") and not _settled(a, env)]
            left = [str(n) for n in names if g.is_dynamic(n) or not _merged(str(n), folder)]
            if left:
                return f"deletes a branch whose work is not on the default branch ({', '.join(left[:3])})"
    if sub == "update-ref" and _short(args, "d"):
        return "deletes a ref"
    if sub == "clean" and (_short(args, "f", "e") or _long(args, ("--force",))) and not (
            _short(args, "n", "e") or _long(args, ("--dry-run",))):
        folders = [g.expand_path(str(c), cwd, project, home) for c in chdirs[:1] for cwd in cwds] or list(cwds)
        if not all(_scratch(f + "/x", project, home) for f in folders):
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


def _unsafe_target(word, cwds, project, home) -> bool:
    for alt in g.brace_expand(str(word)):
        for cwd in cwds:
            path = g.expand_path(alt, cwd, project, home)
            known = re.split(r"[$`*?\[]", path, maxsplit=1)[0]
            if known != path:
                if ".." in path[len(known):].split("/"):
                    return True
                path = known + "x"  # judge the folder in front of the computed part
            if REBUILT & set(path.split("/")):
                continue
            if not _scratch(path, project, home):
                return True
    return False


def delete_reason(info, cwds, project, home):
    cmd = info["core"]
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
        targets = [t for t in targets if str(t) != "{}" and not _settled(t, info["env"])]
        # `{}` of find -exec is judged with the find command itself.
        bad = [str(t) for t in targets if _unsafe_target(t, cwds, project, home)]
        if bad:
            return f"deletes files outside .tmp-session/ ({', '.join(bad[:3])})"
    if base == "find":
        words = [str(a) for a in args]
        runs = [words[k + 1] for k, w in enumerate(words[:-1]) if w in FIND_EXEC]
        if "-delete" in words or any(os.path.basename(r) in DELETE_PROGS for r in runs):
            starts = []
            for a in args:
                if str(a).startswith(("-", "(", "!")):
                    if str(a) in ("-L", "-H", "-P"):
                        continue
                    break
                starts.append(a)
            for start in starts or ["."]:
                if _unsafe_target(str(start).rstrip("/") + "/x", cwds, project, home):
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
    if method or any(w.split("=", 1)[0] in CURL_BODY or re.match(r"^-[dFT].", w) for w in words):
        return "writes to the GitHub API outside gh"
    return None


# ---------------------------------------------------------------- entry


def reason(command, cwd, project):
    """Why this command needs Nghiep's yes, or None."""
    home = g.home_dir()
    for events in g.command_passes(command):
        infos = [e[2] for e in events if e[0] == "seg"]
        merges = False
        # One folder per command, moved by the `cd`s before it: the full list of possible folders
        # would ask for every `cd .tmp-session/x && rm a.log`.
        for info, folder in zip(infos, g.own_cwds(infos, cwd, project, home)):
            merges = merges or any(str(t).endswith(MERGE_TOOLS) for t in info["core"])
            why = _one(info, [folder], project, home)
            if why and merges and "whose work is not on the default branch" in why:
                continue  # the cleanup after a merge; shell-guard lets it run only on VERDICT: MERGED
            if why:
                return f"this command {why}. ADR 0003 asks for Nghiep's yes for it, each time"
    return None


def _one(info, folders, project, home):
    cmd = info["core"]
    if not cmd:
        return None
    gh = g.gh_parts(cmd)
    if gh:
        return gh_reason(gh)
    git = g.git_parts(cmd)
    if git:
        return git_reason(git, folders, project, home, info["env"])
    return delete_reason(info, folders, project, home) or http_reason(cmd)
