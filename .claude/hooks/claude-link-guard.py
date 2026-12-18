#!/usr/bin/env python3
"""claude-link-guard: PreToolUse hook for Bash and the GitHub MCP write tools.

Public repos never hold claude.ai links (data rules, spec §10.2). Lessons
"Strip claude.ai session links from routine PRs", "Leave claude.ai links out
of commits to public repos" and "Public-repo commits carry only
Co-Authored-By": the client adds a `Claude-Session:` trailer and a PR footer
with a session URL by default.

Blocks a claude.ai link (`claude.ai/...`) going into a public repo through:
- `git commit`, `commit-tree`, `tag`, `notes` or `merge` run in a public repo
  (the cwd, `git -C` and a literal `cd` are followed), with the link in the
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
because the hook-tests CI job has none. A lane worktree counts as the repo it
was made from.

Bad input blocks; an internal error allows the call with a note on stderr.
"""

from __future__ import annotations

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import _guardlib as g  # noqa: E402

NAME = "claude-link-guard"
LINK_RE = re.compile(r"(?i)(?<![\w-])(?:https?://)?(?:[\w-]+\.)*claude\.ai/[^\s\"'<>)\]]*")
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


def check_bash(payload, project):
    command = (payload.get("tool_input") or {}).get("command") or ""
    if not command.strip():
        return None
    text_link = link_in(command)
    home = g.home_dir()
    cwd = g.payload_cwd(payload)
    infos = g.command_infos(command)
    owns = g.own_cwds(infos, cwd, project, home)
    for info, own in zip(infos, owns):
        core = info["core"]
        parts = g.git_parts(core)
        if parts and str(parts[0]) in GIT_TEXT_SUBS:
            link = text_link
            for f in option_values(parts[1], {"-F"}, {"--file"}):
                link = link or file_link(f, own, project)
            if not link:
                continue
            dirs = [g.expand_path(str(d), own, project, home) for d in parts[2]] or [own]
            for d in dirs:
                vis, name = g.visibility_of_folder(d, project)
                if vis == "public":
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
                if vis == "public":
                    return f"gh api puts a claude.ai link ({shown(text_link)}) into public repo {name}; {HOW}"
            continue
        if sub is None or str(sub) not in GH_TEXT_SUBS.get(group, set()):
            continue
        link = text_link
        for f in option_values(args, {"-F"}, {"--body-file", "--notes-file"}):
            link = link or file_link(f, own, project)
        if not link:
            continue
        repo_arg = _gh_repo_arg(core)
        if repo_arg:
            vis, name = g.visibility_of_name(repo_arg, project)
        else:
            vis, name = g.visibility_of_folder(own, project)
            if vis is None:
                vis, name = "public", "(no git repo here, so treated as public)"
        if vis == "public":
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
            if vis == "public":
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
