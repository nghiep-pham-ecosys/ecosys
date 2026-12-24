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
the path decides. The folder follows `cd`, `env -C`, `git -C`, `--git-dir` and
variables set once on the same line. A folder the guard cannot work out, and any
git error, counts as public.

Bad input blocks; an internal error allows the call with a note on stderr.
"""

from __future__ import annotations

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


UNKNOWN = "(the guard cannot work out the folder, so treated as public; write the path out in full)"
GIT_DIR_VARS = ("GIT_DIR", "GIT_COMMON_DIR", "GIT_WORK_TREE")


def set_once(command: str, infos) -> dict:
    """NAME -> value of each variable the line sets exactly once, by a plain
    assignment or `export` (`W=/a git ...` does not change `$W` on that line)."""
    out = {}
    for info in infos:
        core = info["core"]
        if core and str(core[0]) not in g.EXPORT_WORDS:
            continue
        for word in info["raw"]:
            name, eq, _val = str(word).partition("=")
            known = info["env"].get(name) if eq else None
            if known and known[1] and known[2] and len(re.findall(rf"(?<!\w){re.escape(name)}\+?=", command)) == 1:
                out[name] = known[0]
    return out


def resolve(word, base, project, values):
    """The folder a word names, seen from `base`; None when the guard cannot tell."""
    if base is None:
        return None
    text = str(word)
    # "${W}" in double quotes is not flagged as dynamic; its unquoted `$` still shows in `ph`.
    if g.is_dynamic(word) or "$" in getattr(word, "ph", ""):
        if word.globs or word.spans:
            return None
        text = g.expand_vars(text, {"HOME": g.home_dir(), "CLAUDE_PROJECT_DIR": project, "PWD": base, **values})
        if "$" in text or "`" in text:
            return None
    elif "$" in text:
        return None
    if text.startswith(("~+", "~-")):
        return None
    return g.expand_path(text, base, project)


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


def run_folders(infos, cwd, project, values):
    """The folder each command runs in (None = unknown): the cwd, moved by `cd` and `env -C`."""
    out = []
    current = cwd
    for info in infos:
        chdirs = wrapper_chdirs(info)
        here = current if chdirs is not None else None
        for word in chdirs or []:
            here = resolve(word, here, project, values)
        out.append(here)
        core = info["core"]
        if core and str(core[0]) in ("cd", "pushd", "chdir", "popd"):
            args = [w for w in g._plain_args(core) if str(w) not in ("--", "-L", "-P", "-q")]
            if not args and str(core[0]) in ("cd", "chdir"):
                current = g.home_dir()
            elif len(args) != 1 or str(args[0])[:1] in ("-", "+") or str(core[0]) == "popd":
                current = None
            else:
                current = resolve(args[0], current, project, values)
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
        elif name in ("--git-dir", "--work-tree"):
            named.append(value)
    return [resolve(v, here, project, values) for v in named] or [here]


def folder_visibility(folder, project):
    """visibility_by_remote, with an unknown folder or any error as public."""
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
    for infos in g.command_passes(command):
        reason = check_infos(command, infos, text_link, cwd, project)
        if reason:
            return reason
    return None


def check_infos(command, infos, text_link, cwd, project):
    values = set_once(command, infos)
    for info, own in zip(infos, run_folders(infos, cwd, project, values)):
        core = info["core"]
        parts = g.git_parts(core)
        if parts and str(parts[0]) in GIT_TEXT_SUBS:
            link = text_link
            dirs = git_folders(info, own, project, values)
            for f in option_values(parts[1], {"-F"}, {"--file"}):
                for base in [own, *dirs]:
                    link = link or file_link(f, base or cwd, project)
            if not link:
                continue
            for d in dirs:
                vis, name = folder_visibility(d, project)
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
            link = link or file_link(f, own or cwd, project)
        if not link:
            continue
        repo_arg = _gh_repo_arg(core)
        if repo_arg:
            vis, name = g.visibility_of_name(repo_arg, project)
        else:
            vis, name = folder_visibility(own, project)
            if vis is None:
                vis, name = "public", "(no git repo here, so treated as public)"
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
