"""Shared logic for the workspace tools (tools/ws/sync, tools/ws/status).

Spec section 4.5: repos.yaml lists every public-safe repo of the org with its
local path. Repos whose names must not appear in public files (for example a
job-related coding exercise) live in a private overlay with the same schema,
private/ops/repos.private.yaml; when that file exists it is merged in, and its
rows are marked "private-manifest" in the output.
`sync` clones missing repos and fast-forwards clean ones on their default
branch; it also installs the shared pre-push hook (_hooklib.py) in every repo.
`status` prints one line per repo. Neither tool ever merges, rebases, resets or
stashes. `clean` (_auditlib.py) removes merged worktrees and branches only.

Stdlib + PyYAML only.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Mapping

DEFAULT_URL_TEMPLATE = "https://github.com/{org}/{name}.git"
NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
REQUIRED_KEYS = ("name", "path", "visibility", "area", "default_branch")
# Optional per-repo keys. required_checks: the check names tools/ship/merge
# requires for this repo (a YAML list; default ci-result and pr-title). Write it
# last in the flow mapping: the public-safe-guard hook splits the line on commas.
OPTIONAL_KEYS = ("required_checks",)
CHECK_NAME_RE = re.compile(r"^[^,:{}\n\r]+$")
VISIBILITIES = ("public", "private")
# Private overlay manifest, relative to the workspace root. It is read only when
# it exists (it lives in the private ops repo, which may not be cloned yet).
PRIVATE_MANIFEST = "private/ops/repos.private.yaml"
PRIVATE_MARK = "private-manifest"
# Token variables that override the `gh auth login` session for gh and for git's gh credential
# helper. A session token often lacks a scope (for example `project`) or the org's repos, and then
# pushes and private-repo reads fail with 403 or return nothing (ecosys#161, ecosys#172).
GH_TOKEN_VARS = ("GH_TOKEN", "GITHUB_TOKEN")


class ManifestError(ValueError):
    """repos.yaml is missing, malformed or unsafe."""


@dataclass(frozen=True)
class Repo:
    name: str
    path: str
    visibility: str
    area: str
    default_branch: str
    # True for a repo that comes from the private overlay manifest.
    private_manifest: bool = field(default=False, compare=False)
    # Check names tools/ship/merge requires; None = the merge tool's default.
    required_checks: tuple[str, ...] | None = field(default=None, compare=False)


@dataclass
class Manifest:
    org: str
    repos: list[Repo] = field(default_factory=list)


# --------------------------------------------------------------------------
# Manifest
# --------------------------------------------------------------------------


def load_manifest(manifest_path: Path) -> Manifest:
    """Read and validate repos.yaml. Raise ManifestError on any problem."""
    return parse_manifest(_read_yaml(manifest_path))


def load_workspace_manifest(
    manifest_path: Path,
    private_path: Path | None = None,
) -> tuple[Manifest, Path | None]:
    """Load the public manifest and merge the private overlay when it exists.

    Returns (manifest, overlay path actually loaded, or None). Pass
    private_path=None to skip the overlay.
    """
    manifest = load_manifest(manifest_path)
    if private_path is None or not Path(private_path).is_file():
        return manifest, None
    try:
        overlay = parse_manifest(_read_yaml(private_path), private_manifest=True)
    except ManifestError as exc:
        raise ManifestError(f"{private_path}: {exc}") from exc
    return merge_manifests(manifest, overlay), Path(private_path)


def merge_manifests(public: Manifest, overlay: Manifest) -> Manifest:
    """Append the overlay repos to the public ones. Names and paths must not collide."""
    if overlay.org != public.org:
        raise ManifestError(f"private manifest org '{overlay.org}' differs from '{public.org}'")
    names = {r.name for r in public.repos}
    paths = {str(PurePosixPath(r.path)) for r in public.repos}
    for repo in overlay.repos:
        where = f"private manifest repo '{repo.name}'"
        if repo.name in names:
            raise ManifestError(f"{where}: name collides with repos.yaml")
        if str(PurePosixPath(repo.path)) in paths:
            raise ManifestError(f"{where}: path '{repo.path}' collides with repos.yaml")
    return Manifest(org=public.org, repos=[*public.repos, *overlay.repos])


def _read_yaml(manifest_path: Path) -> object:
    try:
        import yaml  # PyYAML; imported here so --help works without it
    except ImportError as exc:  # pragma: no cover - environment issue
        raise ManifestError(
            "PyYAML is not installed for this python3. "
            "Use the system python3 or install pyyaml."
        ) from exc

    try:
        text = Path(manifest_path).read_text(encoding="utf-8")
    except OSError as exc:
        raise ManifestError(f"cannot read {manifest_path}: {exc.strerror}") from exc
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ManifestError(f"{manifest_path}: invalid YAML: {exc}") from exc
    return data


def parse_manifest(data: object, *, private_manifest: bool = False) -> Manifest:
    """Validate a manifest mapping. With private_manifest=True every repo must be
    private, and the repos are marked as coming from the private overlay."""
    if not isinstance(data, dict):
        raise ManifestError("manifest must be a mapping with 'org' and 'repos'")
    org = data.get("org")
    if not isinstance(org, str) or not NAME_RE.match(org):
        raise ManifestError("'org' must be a GitHub org name")
    raw_repos = data.get("repos")
    if not isinstance(raw_repos, list) or not raw_repos:
        raise ManifestError("'repos' must be a non-empty list")

    repos: list[Repo] = []
    names: set[str] = set()
    paths: set[str] = set()
    for i, raw in enumerate(raw_repos):
        where = f"repos[{i}]"
        if not isinstance(raw, dict):
            raise ManifestError(f"{where}: must be a mapping")
        extra = set(raw) - set(REQUIRED_KEYS) - set(OPTIONAL_KEYS)
        if extra:
            # A per-repo 'org' or 'url' would let the tools touch repos
            # outside the workspace org. Refuse unknown keys outright.
            raise ManifestError(f"{where}: unknown keys {sorted(extra)}")
        for key in REQUIRED_KEYS:
            if not isinstance(raw.get(key), str) or not raw[key].strip():
                raise ManifestError(f"{where}: '{key}' must be a non-empty string")
        where = f"repo '{raw['name'].strip()}'"
        checks = _required_checks(raw, where)
        repo = Repo(**{k: raw[k].strip() for k in REQUIRED_KEYS},
                    private_manifest=private_manifest, required_checks=checks)
        if not NAME_RE.match(repo.name):
            raise ManifestError(f"{where}: invalid name")
        if not NAME_RE.match(repo.default_branch.replace("/", "")):
            raise ManifestError(f"{where}: invalid default_branch")
        if repo.visibility not in VISIBILITIES:
            raise ManifestError(f"{where}: visibility must be public or private")
        if private_manifest and repo.visibility != "private":
            raise ManifestError(f"{where}: a private manifest lists only private repos")
        check_path(repo.path, where)
        norm = str(PurePosixPath(repo.path))
        if repo.name in names:
            raise ManifestError(f"{where}: duplicate name")
        if norm in paths:
            raise ManifestError(f"{where}: duplicate path '{repo.path}'")
        names.add(repo.name)
        paths.add(norm)
        repos.append(repo)
    return Manifest(org=org, repos=repos)


def _required_checks(raw: dict, where: str) -> tuple[str, ...] | None:
    """The optional required_checks list: unique non-empty names without , : { }."""
    if "required_checks" not in raw:
        return None
    value = raw["required_checks"]
    if not isinstance(value, list):
        raise ManifestError(f"{where}: 'required_checks' must be a list of check names")
    names: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip() or not CHECK_NAME_RE.match(item.strip()):
            raise ManifestError(f"{where}: 'required_checks' holds an empty or invalid check name")
        if item.strip() in names:
            raise ManifestError(f"{where}: 'required_checks' lists '{item.strip()}' twice")
        names.append(item.strip())
    return tuple(names)


def check_path(path: str, where: str) -> None:
    """A repo path must be relative and stay inside the workspace root."""
    p = PurePosixPath(path)
    if p.is_absolute() or path.startswith("~") or "\\" in path:
        raise ManifestError(f"{where}: path must be relative to the workspace root")
    if any(part == ".." for part in p.parts):
        raise ManifestError(f"{where}: path must not contain '..'")


def add_manifest_args(parser) -> None:
    """--root, --manifest, --private-manifest and --no-private-manifest, shared by the ws tools."""
    parser.add_argument("--root", type=Path, default=None, help="workspace root (default: the folder that holds tools/)")
    parser.add_argument("--manifest", type=Path, default=None, help="manifest file (default: <root>/repos.yaml)")
    parser.add_argument("--private-manifest", type=Path, default=None, metavar="PATH",
                        help=f"private overlay manifest, merged when it exists (default: <root>/{PRIVATE_MANIFEST})")
    parser.add_argument("--no-private-manifest", action="store_true", help="ignore the private overlay manifest")


def manifest_paths(args) -> tuple[Path, Path, Path | None]:
    """(root, public manifest path, private overlay path or None) from parsed args."""
    root = (args.root or default_root()).resolve()
    manifest_path = args.manifest or root / "repos.yaml"
    if args.no_private_manifest:
        return root, manifest_path, None
    return root, manifest_path, args.private_manifest or root / PRIVATE_MANIFEST


def clone_url(template: str, org: str, repo: Repo) -> str:
    return template.format(org=org, name=repo.name)


# --------------------------------------------------------------------------
# Git helpers
# --------------------------------------------------------------------------


@dataclass
class GitResult:
    code: int
    out: str
    err: str


def gh_env(environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """A copy of ``environ`` (default: os.environ) without GH_TOKEN_VARS, so gh and git use the gh login.

    The ws and ship tools pass it to every gh and git subprocess, so a caller needs no
    `env -u GH_TOKEN` prefix (shell-guard no longer asks for one on these tools).
    """
    source = os.environ if environ is None else environ
    return {key: value for key, value in source.items() if key not in GH_TOKEN_VARS}


def git(cwd: Path, *args: str, timeout: int = 120) -> GitResult:
    env = gh_env()
    env.setdefault("GIT_TERMINAL_PROMPT", "0")  # never hang on a credential prompt
    env.setdefault("LC_ALL", "C")
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(cwd),
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return GitResult(124, "", f"git {args[0]} timed out after {timeout}s")
    return GitResult(proc.returncode, proc.stdout.strip(), proc.stderr.strip())


def first_line(text: str) -> str:
    for line in text.splitlines():
        line = line.strip()
        if line:
            return line
    return ""


def repo_dir(root: Path, repo: Repo) -> Path:
    return (root / repo.path).resolve() if repo.path != "." else root.resolve()


def is_git_worktree(path: Path) -> bool:
    """True if `path` is the top level of its own git work tree."""
    if not path.is_dir():
        return False
    res = git(path, "rev-parse", "--show-toplevel")
    if res.code != 0:
        return False
    return Path(res.out).resolve() == path.resolve()


def current_branch(path: Path) -> str | None:
    """Branch name, or None on a detached HEAD. Works on an unborn branch."""
    res = git(path, "symbolic-ref", "--short", "-q", "HEAD")
    return res.out if res.code == 0 and res.out else None


def dirty_count(path: Path) -> int:
    """Number of changed, staged or untracked entries (ignored files excluded)."""
    res = git(path, "status", "--porcelain=v1")
    if res.code != 0:
        return -1
    return len([line for line in res.out.splitlines() if line.strip()])


def has_commits(path: Path) -> bool:
    return git(path, "rev-parse", "--verify", "-q", "HEAD").code == 0


def upstream_ref(path: Path) -> str | None:
    res = git(path, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}")
    return res.out if res.code == 0 and res.out else None


def ahead_behind(path: Path) -> tuple[int, int] | None:
    """(ahead, behind) of HEAD vs its upstream, or None if unknown."""
    if upstream_ref(path) is None:
        return None
    res = git(path, "rev-list", "--left-right", "--count", "HEAD...@{upstream}")
    if res.code != 0:
        return None
    try:
        ahead, behind = (int(x) for x in res.out.split())
    except ValueError:
        return None
    return ahead, behind


def upstream_gone(path: Path) -> bool:
    """True when the current branch tracks an upstream whose ref no longer exists."""
    branch = current_branch(path)
    if branch is None:
        return False
    res = git(path, "for-each-ref", "--format=%(upstream)|%(upstream:track)", f"refs/heads/{branch}")
    if res.code != 0 or not res.out:
        return False  # unborn branch or git error: nothing to compare
    upstream, _, track = res.out.partition("|")
    return bool(upstream) and track.strip() == "[gone]"


def origin_url(path: Path) -> str | None:
    res = git(path, "remote", "get-url", "origin")
    return res.out if res.code == 0 and res.out else None


def normalize_remote(url: str) -> str:
    """Reduce a remote URL to host/owner/name so https and ssh forms compare equal."""
    u = url.strip()
    u = re.sub(r"^[a-z+]+://", "", u, flags=re.IGNORECASE)  # https://, ssh://, file://
    u = re.sub(r"^[^@/]+@", "", u)  # git@ or user@
    u = re.sub(r"^([^/:]+):(?!//)", r"\1/", u)  # scp-like host:owner/name
    u = u.rstrip("/")
    if u.lower().endswith(".git"):
        u = u[:-4]
    return u.rstrip("/").lower()


HOOKS_DIR = ".githooks"


def hooks_path(path: Path) -> str | None:
    """Effective core.hooksPath (any config scope), or None when unset."""
    res = git(path, "config", "--get", "core.hooksPath")
    return res.out if res.code == 0 and res.out else None


def ensure_hooks(path: Path, visibility: str = "public", *, dry_run: bool = False) -> tuple[str, bool]:
    """Install or refresh the shared pre-push hook (see _hooklib). Returns (note, failed)."""
    import _hooklib  # local import: _hooklib imports this module

    return _hooklib.install_prepush(path, visibility, dry_run=dry_run)


# --------------------------------------------------------------------------
# Sync
# --------------------------------------------------------------------------


@dataclass
class SyncResult:
    repo: Repo
    action: str  # cloned | fast-forwarded | up-to-date | skipped | error | dry-run
    message: str

    @property
    def is_error(self) -> bool:
        return self.action == "error"


def sync_repo(
    root: Path,
    org: str,
    repo: Repo,
    *,
    dry_run: bool = False,
    url_template: str = DEFAULT_URL_TEMPLATE,
) -> SyncResult:
    path = repo_dir(root, repo)
    url = clone_url(url_template, org, repo)

    # Missing clone ---------------------------------------------------------
    if not is_git_worktree(path):
        if repo.path == ".":
            return SyncResult(repo, "error", "workspace root is not a git repo (never cloned by sync)")
        if path.exists() and (not path.is_dir() or any(path.iterdir())):
            return SyncResult(repo, "error", "path exists but is not a git repo; not touched")
        if dry_run:
            return SyncResult(repo, "dry-run", f"would clone {url}")
        path.parent.mkdir(parents=True, exist_ok=True)
        res = git(path.parent, "clone", "--quiet", url, str(path), timeout=600)
        if res.code != 0:
            return SyncResult(repo, "error", f"clone failed: {first_line(res.err)}")
        return _with_hooks(SyncResult(repo, "cloned", f"cloned {url}"), path, repo, dry_run=False)

    # Existing clone ----------------------------------------------------------
    actual = origin_url(path)
    if actual is None:
        return SyncResult(repo, "skipped", "skipped: no origin remote")
    if normalize_remote(actual) != normalize_remote(url):
        return SyncResult(repo, "skipped", f"skipped: origin is {actual}, expected {url}")

    # Hooks are checked after the fetch and fast-forward, which may bring .githooks/ in.
    return _with_hooks(_sync_existing(path, repo, dry_run=dry_run), path, repo, dry_run=dry_run)


def _with_hooks(result: SyncResult, path: Path, repo: Repo, *, dry_run: bool) -> SyncResult:
    """Install the shared pre-push hook and append its note; a failed write is an error."""
    note, failed = ensure_hooks(path, repo.visibility, dry_run=dry_run)
    if not note:
        return result
    action = "error" if failed else result.action
    return SyncResult(result.repo, action, f"{result.message}; {note}")


def _sync_existing(path: Path, repo: Repo, *, dry_run: bool) -> SyncResult:
    """Fetch (no prune: stale remote-tracking refs stay until removed by hand),
    then fast-forward only a clean default branch."""
    if dry_run:
        prefix = "would fetch"
    else:
        res = git(path, "fetch", "--quiet", "origin", timeout=600)
        if res.code != 0:
            return SyncResult(repo, "error", f"fetch failed: {first_line(res.err)}")
        prefix = "fetched"

    dirty = dirty_count(path)
    branch = current_branch(path)
    reasons = []
    if dirty != 0:
        reasons.append("dirty" if dirty < 0 else f"dirty ({dirty} change{'s' if dirty != 1 else ''})")
    if branch is None:
        reasons.append("detached HEAD")
    elif branch != repo.default_branch:
        reasons.append(f"on branch {branch}")
    if reasons:
        return SyncResult(repo, "skipped", f"{prefix}; skipped: " + ", ".join(reasons))

    if not has_commits(path):
        return SyncResult(repo, "skipped", f"{prefix}; skipped: no commits on {branch} yet")
    if upstream_gone(path):
        return SyncResult(repo, "skipped", f"{prefix}; skipped: upstream of {branch} is gone")
    if upstream_ref(path) is None:
        return SyncResult(repo, "skipped", f"{prefix}; skipped: no upstream for {branch}")
    counts = ahead_behind(path)
    if counts is None:
        # Unborn local branch with an upstream, or a broken ref: do not guess.
        return SyncResult(repo, "skipped", f"{prefix}; skipped: cannot compare with upstream")
    ahead, behind = counts
    note = " (as of last fetch)" if dry_run else ""
    if behind == 0:
        extra = f", ahead {ahead}" if ahead else ""
        return SyncResult(repo, "dry-run" if dry_run else "up-to-date", f"{prefix}; up to date{extra}{note}")
    if ahead > 0:
        return SyncResult(
            repo, "skipped", f"{prefix}; skipped: diverged (ahead {ahead}, behind {behind}){note}"
        )
    if dry_run:
        return SyncResult(repo, "dry-run", f"{prefix}; would fast-forward {behind} commit(s){note}")
    res = git(path, "merge", "--ff-only", "--quiet", "@{upstream}")
    if res.code != 0:
        return SyncResult(repo, "error", f"fast-forward failed: {first_line(res.err)}")
    return SyncResult(repo, "fast-forwarded", f"{prefix}; fast-forwarded {behind} commit(s)")


# --------------------------------------------------------------------------
# Status
# --------------------------------------------------------------------------

PR_UNKNOWN = "?"
PR_SKIPPED = "-"


@dataclass
class RepoStatus:
    repo: Repo
    present: bool
    branch: str | None = None
    dirty: int = 0
    ahead_behind: tuple[int, int] | None = None
    prs: str = PR_SKIPPED
    has_commits: bool = True
    has_origin: bool = True
    upstream_gone: bool = False
    hook: str = "-"  # shared pre-push: ok | missing | stale
    stale: list = field(default_factory=list)  # _auditlib.Branch
    worktrees: list = field(default_factory=list)  # _auditlib.LeftoverWorktree

    @property
    def off_default(self) -> bool:
        return self.present and self.branch != self.repo.default_branch

    @property
    def is_dirty(self) -> bool:
        return self.present and self.dirty != 0

    @property
    def problems(self) -> list[str]:
        if not self.present:
            return ["missing"]
        out = []
        if self.is_dirty:
            out.append("dirty")
        if self.off_default:
            out.append("off default branch")
        if not self.has_commits:
            out.append("no commits")
        if not self.has_origin:
            out.append("no origin")
        if self.upstream_gone:
            out.append("upstream gone")
        return out


def repo_status(root: Path, repo: Repo, *, gh_heads=None) -> RepoStatus:
    """Status of one repo. `gh_heads`: merged PR tips (set or callable) for the stale-branch check."""
    import _auditlib  # local imports: both modules import this one
    import _hooklib

    path = repo_dir(root, repo)
    if not is_git_worktree(path):
        return RepoStatus(repo, present=False)
    stale = _auditlib.stale_branches(path, repo.default_branch, gh_heads=gh_heads)
    merged = {b.name for b in stale if b.state == "merged"}
    return RepoStatus(
        repo,
        present=True,
        branch=current_branch(path),
        dirty=dirty_count(path),
        ahead_behind=ahead_behind(path),
        has_commits=has_commits(path),
        has_origin=origin_url(path) is not None,
        upstream_gone=upstream_gone(path),
        hook=_hooklib.hook_state(path, repo.visibility),
        stale=stale,
        worktrees=_auditlib.leftover_worktrees(root, repo, path, merged),
    )


def open_pr_count(org: str, name: str, *, timeout: int = 30) -> str:
    """Open PR count via gh, or '?' if gh is missing or fails."""
    cmd = [
        "gh", "pr", "list", "--repo", f"{org}/{name}",
        "--state", "open", "--json", "number", "--limit", "500",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=gh_env())
    except (OSError, subprocess.TimeoutExpired):
        return PR_UNKNOWN
    if proc.returncode != 0:
        return PR_UNKNOWN
    try:
        data = json.loads(proc.stdout or "[]")
    except json.JSONDecodeError:
        return PR_UNKNOWN
    return str(len(data)) if isinstance(data, list) else PR_UNKNOWN


def collect_status(root: Path, manifest: Manifest, *, use_gh: bool = True) -> list[RepoStatus]:
    import _auditlib

    def heads_for(repo: Repo):
        return (lambda: _auditlib.merged_pr_heads(manifest.org, repo.name, repo.default_branch)) if use_gh else None

    statuses = [repo_status(root, r, gh_heads=heads_for(r)) for r in manifest.repos]
    if use_gh:
        with ThreadPoolExecutor(max_workers=8) as pool:
            counts = list(pool.map(lambda r: open_pr_count(manifest.org, r.name), manifest.repos))
        for st, count in zip(statuses, counts):
            st.prs = count
    return statuses


def format_ahead_behind(ab: tuple[int, int] | None) -> str:
    if ab is None:
        return "-"
    return f"+{ab[0]}/-{ab[1]}"


def hygiene_notes(st: RepoStatus) -> list[str]:
    """NOTE flags for the shared hook, stale branches and leftover worktrees."""
    out = []
    if st.hook == "missing":
        out.append("no pre-push hook")
    elif st.hook == "stale":
        out.append("pre-push hook stale")
    merged = sum(1 for b in st.stale if b.state == "merged")
    gone = sum(1 for b in st.stale if b.state == "gone")
    if merged:
        out.append(f"{merged} merged branch{'es' if merged != 1 else ''}")
    if gone:
        out.append(f"{gone} gone branch{'es' if gone != 1 else ''}")
    if st.worktrees:
        out.append(f"{len(st.worktrees)} worktree{'s' if len(st.worktrees) != 1 else ''}")
    return out


def format_hygiene_details(statuses: list[RepoStatus], unregistered: list[Path] | None = None,
                           root: Path | None = None) -> str:
    """One line per stale branch and leftover worktree; "" when there is none."""
    lines = []

    def show(p: Path) -> str:
        if root is not None:
            try:
                return str(p.resolve().relative_to(root.resolve()))
            except ValueError:
                pass
        return str(p)

    for st in statuses:
        for b in st.stale:
            lines.append(f"  {st.repo.name}: branch {b.name}: {b.state} ({b.reason})")
        for wt in st.worktrees:
            if wt.prunable:
                state = "folder gone (prune)"
            else:
                state = ", ".join([
                    "merged" if wt.merged else "not merged",
                    "clean" if wt.dirty == 0 else f"dirty ({wt.dirty})",
                ] + (["locked"] if wt.locked else []))
            lines.append(f"  {st.repo.name}: worktree {show(wt.path)} [{wt.branch or 'detached'}]: {state}")
    for p in unregistered or []:
        lines.append(f"  worktree folder {show(p)}: not registered in any repo")
    if not lines:
        return ""
    return "Stale branches and leftover worktrees (`just ws-clean` removes the merged, clean ones):\n" + "\n".join(lines)


def format_status_table(statuses: list[RepoStatus], ci: list[str] | None = None) -> str:
    header = ("REPO", "PATH", "BRANCH", "DIRTY", "AHEAD/BEHIND", "PRS", "NOTE")
    rows = [header]
    for st in statuses:
        if not st.present:
            note = ", ".join([PRIVATE_MARK, "missing"] if st.repo.private_manifest else ["missing"])
            rows.append((st.repo.name, st.repo.path, "-", "-", "-", st.prs, note))
            continue
        note = [PRIVATE_MARK] if st.repo.private_manifest else []
        if st.branch is None:
            note.append("detached")
        elif st.off_default:
            note.append(f"not {st.repo.default_branch}")
        if not st.has_commits:
            note.append("no commits")
        if not st.has_origin:
            note.append("no origin")
        if st.upstream_gone:
            note.append("upstream gone")
        note += hygiene_notes(st)
        rows.append(
            (
                st.repo.name,
                st.repo.path,
                st.branch or "(detached)",
                "?" if st.dirty < 0 else str(st.dirty),
                format_ahead_behind(st.ahead_behind),
                st.prs,
                ", ".join(note),
            )
        )
    if ci is not None:  # --ci: one more column after PRS
        rows = [row[:6] + (cell,) + row[6:] for row, cell in zip(rows, ["CI", *ci], strict=True)]
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    lines = ["  ".join(cell.ljust(w) for cell, w in zip(row, widths)).rstrip() for row in rows]
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Last workflow run on the default branch (ws-status --ci)
# --------------------------------------------------------------------------

CI_UNKNOWN = "?"
CI_NONE = "none"
CI_TOKEN_VARS = ("GH_TOKEN", "GITHUB_TOKEN")  # a session token can override the gh login


def _ci_env() -> dict:
    return {k: v for k, v in os.environ.items() if k not in CI_TOKEN_VARS}


def format_age(seconds: float) -> str:
    """Compact age: 45m, 3h, 2d (under a minute: 0m; a clock skew into the future: 0m)."""
    minutes = max(0, int(seconds // 60))
    if minutes < 60:
        return f"{minutes}m"
    if minutes < 48 * 60:
        return f"{minutes // 60}h"
    return f"{minutes // (24 * 60)}d"


def describe_run(run: dict, now) -> str:
    """'<conclusion> <age> (<workflow>)', or 'running <age> (<workflow>)' while the run is not completed."""
    import datetime as dt

    created = dt.datetime.fromisoformat(str(run["createdAt"]).replace("Z", "+00:00"))
    if created.tzinfo is None:
        created = created.replace(tzinfo=dt.timezone.utc)
    age = format_age((now - created).total_seconds())
    state = run.get("conclusion") if run.get("status") == "completed" else "running"
    if not state:
        raise ValueError("completed run without a conclusion")
    name = run.get("workflowName")
    return f"{state} {age}" + (f" ({name})" if name else "")


def last_main_run(org: str, name: str, branch: str, *, timeout: int = 30, now=None) -> str:
    """The last workflow run on `branch` via gh, as describe_run shows it; 'none' without runs, '?' on any error.

    gh runs without GH_TOKEN and GITHUB_TOKEN, so the gh login answers (a session token may not see the org)."""
    import datetime as dt

    cmd = ["gh", "run", "list", "--repo", f"{org}/{name}", "--branch", branch, "-L", "1",
           "--json", "conclusion,status,createdAt,workflowName"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=_ci_env())
        if proc.returncode != 0:
            return CI_UNKNOWN
        data = json.loads(proc.stdout or "[]")
        if not isinstance(data, list):
            return CI_UNKNOWN
        if not data:
            return CI_NONE
        return describe_run(data[0], now or dt.datetime.now(dt.timezone.utc))
    except Exception:  # noqa: BLE001 - gh missing, timeout, bad JSON or an odd run: the column says '?'
        return CI_UNKNOWN


def collect_ci(manifest: Manifest, *, now=None) -> list[str]:
    """last_main_run for every repo of the manifest, in manifest order (8 gh calls at a time)."""
    with ThreadPoolExecutor(max_workers=8) as pool:
        return list(pool.map(lambda r: last_main_run(manifest.org, r.name, r.default_branch, now=now),
                             manifest.repos))


# --------------------------------------------------------------------------
# Local VS Code workspace
# --------------------------------------------------------------------------

PUBLIC_WORKSPACE = "nghiep-pham-ecosys.code-workspace"
LOCAL_WORKSPACE = "nghiep-pham-ecosys.local.code-workspace"
LOCAL_WORKSPACE_HEADER = (
    "// Generated by tools/ws/workspace (just ws-workspace): the public workspace plus\n"
    "// the repos of the private manifest. Gitignored (*.local.code-workspace); do not edit.\n"
)


def strip_jsonc_comments(text: str) -> str:
    """Drop whole-line // comments (the only kind the workspace files use)."""
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("//"))


def build_local_workspace(manifest: Manifest, base: dict | None) -> dict:
    """The public workspace (folders, settings, extensions) plus a folder for each
    repo of the manifest that it does not list yet, private-manifest repos included.

    Without a base workspace the folders come from the manifest alone.
    """
    data = dict(base) if base else {}
    folders = [dict(f) for f in data.get("folders", []) if isinstance(f, dict)]
    listed = {str(PurePosixPath(f.get("path", ""))) for f in folders}
    for repo in manifest.repos:
        norm = str(PurePosixPath(repo.path))
        if norm in listed:
            continue
        name = f"{repo.name} (root)" if norm == "." else repo.name
        folders.append({"name": name, "path": repo.path})
        listed.add(norm)
    data["folders"] = folders
    return data


def render_workspace(data: dict) -> str:
    """JSON with one folder per line, like the public workspace file."""
    rest = {k: v for k, v in data.items() if k != "folders"}
    folder_lines = ",\n".join(
        "    { " + ", ".join(f"{json.dumps(k, ensure_ascii=False)}: {json.dumps(v, ensure_ascii=False)}"
                           for k, v in f.items()) + " }"
        for f in data.get("folders", [])
    )
    body = json.dumps(rest, indent=2, ensure_ascii=False)
    out = '{\n  "folders": [\n' + folder_lines + "\n  ]"
    if rest:
        out += ",\n" + body[2:]  # body starts with "{\n"
    else:
        out += "\n}"
    return LOCAL_WORKSPACE_HEADER + out + "\n"


def default_root() -> Path:
    """The workspace root is two levels above tools/ws, wherever the tool is run from."""
    return Path(__file__).resolve().parents[2]
