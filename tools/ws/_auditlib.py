"""Repo hygiene checks for ws-status, ws-status --strict and ws-clean.

- Stale local branches: merged into origin/<default> (pushed and contained in
  it, an equal squash patch, or a merged PR at the same tip when gh is used),
  or gone on the remote (the upstream was deleted) without proof of a merge.
  A branch that was never pushed and has no commits of its own is a fresh lane
  branch and is not stale.
- Leftover worktrees under .tmp-session/wt/ and .claude/worktrees/.
- Setup audit (--strict): fetch age, CI jobs, noreply user.email, the shared
  pre-push hook, the repo's Actions permission (gh only).

Read-only except `clean_repo(..., apply=True)`, which removes clean merged
worktrees and deletes merged local branches. Unmerged work is never deleted.
"""

from __future__ import annotations

import fnmatch
import json
import os
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

import _wslib as ws

WORKTREE_DIRS = (".tmp-session/wt", ".claude/worktrees")
# `git worktree remove` deletes ignored files of a clean worktree too (renders, venvs). ws-clean keeps a worktree
# whose ignored files add up to more than this, and says so.
IGNORED_LIMIT_BYTES = 50 * 1024 * 1024
FETCH_WARN_HOURS = 24
DEFAULT_CI_JOBS = ("ci-result", "pr-title")
KEEP_KEY = "ws.keepBranch"  # git config, multi-valued glob: local branches ws-clean never touches


# --------------------------------------------------------------------------
# Branches
# --------------------------------------------------------------------------


@dataclass
class Branch:
    name: str
    sha: str
    state: str  # merged | gone
    reason: str
    checked_out: bool = False


@dataclass
class Worktree:
    path: Path
    head: str = ""
    branch: str | None = None
    locked: bool = False
    prunable: bool = False


def worktrees(path: Path) -> list[Worktree]:
    res = ws.git(path, "worktree", "list", "--porcelain")
    if res.code != 0:
        return []
    out: list[Worktree] = []
    cur: Worktree | None = None
    for line in res.out.splitlines() + [""]:
        if line.startswith("worktree "):
            cur = Worktree(path=Path(line[len("worktree "):]))
        elif cur is None:
            continue
        elif line.startswith("HEAD "):
            cur.head = line[len("HEAD "):]
        elif line.startswith("branch "):
            cur.branch = line[len("branch "):].removeprefix("refs/heads/")
        elif line.startswith("locked"):
            cur.locked = True
        elif line.startswith("prunable"):
            cur.prunable = True
        elif line == "":
            out.append(cur)
            cur = None
    return out


def base_ref(path: Path, default_branch: str) -> str | None:
    ref = f"refs/remotes/origin/{default_branch}"
    return ref if ws.git(path, "rev-parse", "--verify", "-q", ref).code == 0 else None


def _patch_ids(path: Path, text: str) -> list[tuple[str, str]]:
    """(patch id, commit id) pairs. --verbatim: whitespace counts, so a whitespace-only change is a different patch."""
    if not text.strip():
        return []
    proc = subprocess.run(["git", "patch-id", "--verbatim"], cwd=str(path), input=text,
                          capture_output=True, text=True, errors="surrogateescape", env=ws.gh_env())
    if proc.returncode != 0:
        return []
    return [(parts[0], parts[1] if len(parts) > 1 else "") for parts in
            (line.split() for line in proc.stdout.splitlines()) if parts]


def squash_merged(path: Path, tip: str, base: str) -> bool:
    """True when the branch's whole change (merge-base..tip) equals one commit on base since the merge-base.

    Two checks: the verbatim patch id of the branch diff matches a commit C on base, and the files the branch
    changed are byte-identical in C and at the tip (`git diff --quiet C tip -- <files>`).
    A diff may hold bytes that are not UTF-8: surrogateescape carries them through without loss.
    """
    mb = ws.git(path, "merge-base", base, tip)
    if mb.code != 0 or not mb.out:
        return False
    diff = subprocess.run(["git", "diff", "--no-color", "--no-ext-diff", mb.out, tip],
                          cwd=str(path), capture_output=True, text=True, errors="surrogateescape",
                          env=ws.gh_env())
    mine = _patch_ids(path, diff.stdout) if diff.returncode == 0 else []
    if not mine:
        return False
    want = mine[0][0]
    log = subprocess.run(["git", "log", "-p", "--no-color", "--no-ext-diff", "--no-merges", f"{mb.out}..{base}"],
                         cwd=str(path), capture_output=True, text=True, errors="surrogateescape",
                         env=ws.gh_env())
    if log.returncode != 0:
        return False
    files = ws.git(path, "diff", "--name-only", "--no-renames", mb.out, tip)
    if files.code != 0 or not files.out:
        return False
    names = files.out.splitlines()
    for pid, commit in _patch_ids(path, log.stdout):
        if pid != want or not commit:
            continue
        if ws.git(path, "diff", "--quiet", "--no-renames", commit, tip, "--", *names).code == 0:
            return True
    return False


def merged_pr_heads(org: str, name: str, base: str = "main", *, timeout: int = 30) -> set[str] | None:
    """Head commits of PRs merged into `base` via gh, or None when gh is missing or fails."""
    cmd = ["gh", "pr", "list", "--repo", f"{org}/{name}", "--state", "merged", "--base", base,
           "--json", "headRefOid", "--limit", "300"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=ws.gh_env())
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    try:
        data = json.loads(proc.stdout or "[]")
    except json.JSONDecodeError:
        return None
    return {d.get("headRefOid") for d in data if isinstance(d, dict) and d.get("headRefOid")}


def keep_patterns(path: Path) -> list[str]:
    res = ws.git(path, "config", "--get-all", KEEP_KEY)
    return [line.strip() for line in res.out.splitlines() if line.strip()] if res.code == 0 else []


def stale_branches(path: Path, default_branch: str, *, gh_heads=None) -> list[Branch]:
    """Local branches that are merged or gone. `gh_heads` is a set of merged PR tips,
    or a zero-argument callable returning one (called only when needed)."""
    res = ws.git(path, "for-each-ref", "--format=%(refname:short)|%(objectname)|%(upstream)|%(upstream:track)",
                 "refs/heads")
    if res.code != 0:
        return []
    base = base_ref(path, default_branch)
    keep = keep_patterns(path)
    checked = {wt.branch for wt in worktrees(path) if wt.branch}
    heads_cache: list[set[str] | None] = []

    def heads() -> set[str]:
        if not heads_cache:
            heads_cache.append(gh_heads() if callable(gh_heads) else gh_heads)
        return heads_cache[0] or set()

    out = []
    for line in res.out.splitlines():
        name, sha, upstream, track = (line.split("|") + ["", "", ""])[:4]
        if not name or name == default_branch or any(fnmatch.fnmatchcase(name, p) for p in keep):
            continue
        gone = bool(upstream) and track.strip() == "[gone]"
        reason = ""
        in_base = bool(base) and ws.git(path, "merge-base", "--is-ancestor", sha, base).code == 0
        if in_base:
            # A tip already in origin/<default> is merged only if the branch was pushed (it tracks a remote
            # branch of its own). A branch made from origin/<default> (`git worktree add -b x origin/main` tracks
            # origin/main) that has no commits of its own is a fresh lane branch: leave it alone.
            if upstream and upstream != f"refs/remotes/origin/{default_branch}":
                reason = f"pushed and in origin/{default_branch}"
            else:
                continue
        elif base and squash_merged(path, sha, base):
            reason = f"squash-merged into origin/{default_branch}"
        elif gh_heads is not None and sha in heads():
            reason = "its PR is merged"
        if reason:
            out.append(Branch(name, sha, "merged", reason, checked_out=name in checked))
        elif gone:
            out.append(Branch(name, sha, "gone", "upstream gone, merge not proven", checked_out=name in checked))
    return out


# --------------------------------------------------------------------------
# Worktrees
# --------------------------------------------------------------------------


@dataclass
class LeftoverWorktree:
    repo: str
    path: Path
    branch: str | None
    dirty: int
    merged: bool
    locked: bool = False
    prunable: bool = False

    @property
    def removable(self) -> bool:
        return self.merged and self.dirty == 0 and not self.locked and not self.prunable


def _under(path: Path, dirs: list[Path]) -> bool:
    try:
        rp = path.resolve()
    except OSError:
        rp = path
    return any(rp == d or d in rp.parents for d in dirs)


def managed_dirs(root: Path) -> list[Path]:
    return [(root / d).resolve() for d in WORKTREE_DIRS]


def leftover_worktrees(root: Path, repo: ws.Repo, path: Path, merged_names: set[str]) -> list[LeftoverWorktree]:
    dirs = managed_dirs(root)
    base = base_ref(path, repo.default_branch)
    out = []
    for wt in worktrees(path):
        if not _under(wt.path, dirs):
            continue
        if wt.prunable or not wt.path.is_dir():
            out.append(LeftoverWorktree(repo.name, wt.path, wt.branch, 0, False, wt.locked, prunable=True))
            continue
        if wt.branch:
            merged = wt.branch in merged_names
        else:
            merged = bool(base and wt.head and ws.git(path, "merge-base", "--is-ancestor", wt.head, base).code == 0)
        out.append(LeftoverWorktree(repo.name, wt.path, wt.branch, ws.dirty_count(wt.path), merged, wt.locked))
    return out


def unregistered_dirs(root: Path, registered: set[Path]) -> list[Path]:
    """Folders directly under the worktree dirs that no repo lists as a worktree."""
    out = []
    for d in managed_dirs(root):
        if not d.is_dir():
            continue
        for child in sorted(d.iterdir()):
            if child.is_dir() and child.resolve() not in registered:
                out.append(child)
    return out


# --------------------------------------------------------------------------
# Setup audit (--strict)
# --------------------------------------------------------------------------


def fetch_age_hours(path: Path, default_branch: str, *, now: float | None = None) -> float | None:
    """Hours since the last contact with origin; None if there is no trace of one.

    FETCH_HEAD is written by every fetch. A fresh clone has none, so the origin/<default> ref (loose, its reflog,
    or packed-refs, which clone writes) counts too.
    """
    from _hooklib import common_git_dir

    common = common_git_dir(path)
    if common is None:
        return None
    stamps = []
    candidates = (
        common / "FETCH_HEAD",
        common / "refs" / "remotes" / "origin" / default_branch,
        common / "logs" / "refs" / "remotes" / "origin" / default_branch,
        common / "packed-refs",
    )
    for p in candidates:
        try:
            stamps.append(p.stat().st_mtime)
        except OSError:
            pass
    if not stamps:
        return None
    return ((now or time.time()) - max(stamps)) / 3600


def workflow_jobs(path: Path) -> set[str] | None:
    """Job ids and job names of every workflow in .github/workflows; None when there is none."""
    wf = path / ".github" / "workflows"
    files = sorted([*wf.glob("*.yml"), *wf.glob("*.yaml")]) if wf.is_dir() else []
    if not files:
        return None
    import yaml

    names: set[str] = set()
    for f in files:
        try:
            data = yaml.safe_load(f.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            continue
        jobs = data.get("jobs") if isinstance(data, dict) else None
        if not isinstance(jobs, dict):
            continue
        for job_id, job in jobs.items():
            names.add(str(job_id))
            if isinstance(job, dict) and isinstance(job.get("name"), str):
                names.add(job["name"])
    return names


def configured_email(path: Path) -> str:
    res = ws.git(path, "config", "--get", "user.email")
    return res.out if res.code == 0 else ""


def actions_enabled(org: str, name: str, *, timeout: int = 30) -> bool | None:
    """The repo's Actions 'enabled' flag via `gh api`; None when gh is missing or the call fails."""
    try:
        proc = subprocess.run(["gh", "api", f"repos/{org}/{name}/actions/permissions"],
                              capture_output=True, text=True, timeout=timeout, env=ws.gh_env())
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    try:
        data = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError:
        return None
    value = data.get("enabled") if isinstance(data, dict) else None
    return value if isinstance(value, bool) else None


def gh_available() -> bool:
    from shutil import which

    return which("gh") is not None


@dataclass
class Audit:
    failures: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def audit_repo(root: Path, org: str, repo: ws.Repo, *, hook_state: str, use_gh: bool,
               now: float | None = None) -> Audit:
    """Setup audit of one present repo (the basic dirty/branch problems are checked elsewhere)."""
    from _prepush import is_noreply

    path = ws.repo_dir(root, repo)
    audit = Audit()
    age = fetch_age_hours(path, repo.default_branch, now=now)
    if age is None:
        audit.warnings.append("never fetched (run just ws-sync)")
    elif age > FETCH_WARN_HOURS:
        audit.warnings.append(f"last fetch {age:.0f} h ago (> {FETCH_WARN_HOURS} h; run just ws-sync)")

    jobs = workflow_jobs(path)
    required = repo.required_checks or DEFAULT_CI_JOBS
    if jobs is None:
        audit.warnings.append("no CI workflow in .github/workflows")
    else:
        missing = [j for j in required if j not in jobs]
        if missing:
            audit.failures.append(f"CI has no job {', '.join(missing)}")

    email = configured_email(path)
    if not email:
        audit.failures.append("user.email is not set")
    elif not is_noreply(email):
        audit.failures.append("user.email is not a GitHub noreply address")

    if hook_state != "ok":
        audit.failures.append(f"pre-push hook {hook_state} (run just ws-sync)")

    if not use_gh:
        audit.warnings.append("actions permission not checked (--no-gh)")
    elif not gh_available():
        audit.warnings.append("actions permission not checked (gh not found)")
    else:
        enabled = actions_enabled(org, repo.name)
        if enabled is None:
            audit.warnings.append("actions permission unknown (gh api failed)")
        elif not enabled:
            audit.failures.append("GitHub Actions is disabled for the repo")
    return audit


# --------------------------------------------------------------------------
# Clean
# --------------------------------------------------------------------------


@dataclass
class CleanAction:
    kind: str  # remove-worktree | delete-branch | prune | keep
    repo: str
    target: str
    detail: str = ""
    sha: str = ""  # delete-branch: the tip that was checked
    done: bool = False
    error: str = ""


def ignored_bytes(wt: Path, *, stop_after: int | None = None) -> int:
    """Total size of the ignored files in a worktree (stops counting once past `stop_after`)."""
    res = ws.git(wt, "ls-files", "--others", "--ignored", "--exclude-standard", "--directory", "-z")
    if res.code != 0:
        return 0
    total = 0
    for rel in [p for p in res.out.split("\0") if p]:
        p = wt / rel
        if p.is_symlink():
            continue
        if p.is_file():
            total += p.stat().st_size
        elif p.is_dir():
            for dirpath, _dirs, names in os.walk(p):
                for n in names:
                    f = Path(dirpath) / n
                    if not f.is_symlink():
                        try:
                            total += f.stat().st_size
                        except OSError:
                            pass
                if stop_after is not None and total > stop_after:
                    return total
        if stop_after is not None and total > stop_after:
            return total
    return total


def _inside(path: Path, cwd: Path) -> bool:
    try:
        p, c = path.resolve(), cwd.resolve()
    except OSError:
        return False
    return c == p or p in c.parents


def plan_clean(root: Path, repo: ws.Repo, path: Path, *, gh_heads=None,
               cwd: Path | None = None) -> list[CleanAction]:
    cwd = cwd or Path.cwd()
    branches = stale_branches(path, repo.default_branch, gh_heads=gh_heads)
    merged = {b.name: b for b in branches if b.state == "merged"}
    actions: list[CleanAction] = []
    freed: set[str] = set()
    prune = False
    for wt in leftover_worktrees(root, repo, path, set(merged)):
        label = str(wt.path)
        if wt.prunable:
            prune = True
            if wt.branch:
                freed.add(wt.branch)
            continue
        if _inside(wt.path, cwd):
            actions.append(CleanAction("keep", repo.name, label, "the current session runs in it"))
        elif wt.locked:
            actions.append(CleanAction("keep", repo.name, label, "locked"))
        elif wt.dirty:
            actions.append(CleanAction("keep", repo.name, label, f"dirty ({wt.dirty} change(s))"))
        elif not wt.merged:
            actions.append(CleanAction("keep", repo.name, label, f"branch {wt.branch or '(detached)'} not merged"))
        elif (big := ignored_bytes(wt.path, stop_after=IGNORED_LIMIT_BYTES)) > IGNORED_LIMIT_BYTES:
            actions.append(CleanAction("keep", repo.name, label,
                                       f"holds ignored files over {IGNORED_LIMIT_BYTES // (1024 * 1024)} MB "
                                       f"({big // (1024 * 1024)} MB counted); move or delete them, then rerun"))
        else:
            actions.append(CleanAction("remove-worktree", repo.name, label, wt.branch or "(detached)"))
            if wt.branch:
                freed.add(wt.branch)
    if prune:
        actions.insert(0, CleanAction("prune", repo.name, "worktrees whose folder is gone"))
    for b in branches:
        if b.state != "merged":
            actions.append(CleanAction("keep", repo.name, f"branch {b.name}", b.reason))
        elif b.checked_out and b.name not in freed:
            actions.append(CleanAction("keep", repo.name, f"branch {b.name}", "checked out in a worktree"))
        else:
            actions.append(CleanAction("delete-branch", repo.name, b.name, f"{b.reason} @ {b.sha[:7]}", sha=b.sha))
    return actions


def apply_clean(path: Path, actions: list[CleanAction]) -> None:
    """Run the planned actions in order. A branch is deleted only if its tip is still the planned sha."""
    for a in actions:
        if a.kind == "prune":
            res = ws.git(path, "worktree", "prune")
        elif a.kind == "remove-worktree":
            res = ws.git(path, "worktree", "remove", a.target)  # no --force: git refuses a dirty tree
        elif a.kind == "delete-branch":
            now = ws.git(path, "rev-parse", "--verify", "-q", f"refs/heads/{a.target}")
            if now.code != 0 or now.out != a.sha:
                a.error = "branch moved since the check; left as is"
                continue
            res = ws.git(path, "branch", "-D", a.target)
        else:
            continue
        if res.code == 0:
            a.done = True
        else:
            a.error = ws.first_line(res.err) or "failed"
