"""Install and check the shared pre-push hook in a workspace repo.

`ws-sync` writes a managed hooks folder into the repo's git dir,
<git common dir>/ws-hooks/, and points core.hooksPath at it (absolute path, so
every worktree of the repo uses it). Nothing in the work tree changes.

The folder holds one POSIX sh shim, copied under each hook name it serves:

- pre-push runs the shared scan (tools/ws/hooks/pre-push in the workspace root),
  then the repo's own pre-push, if any, with the same arguments and input;
- every other name passes straight through to the repo's own hook.

"The repo's own hooks" (the chain) is the folder that was active before:
core.hooksPath if it was set, else a tracked .githooks/ folder, else
<git common dir>/hooks. An existing pre-push is therefore kept and chained,
never overwritten. Pass-through shims are written for the hooks the chain holds
at install time; run `just ws-sync` again after a repo adds a new hook.
"""

from __future__ import annotations

import os
import shlex
from dataclasses import dataclass, field
from pathlib import Path

import _wslib as ws

MANAGED_DIR = "ws-hooks"
VERSION = "1"
MARKER = "# Managed by ecosys tools/ws (shared pre-push scan)."
# Client-side hook names a pass-through shim may serve.
CLIENT_HOOKS = (
    "applypatch-msg", "pre-applypatch", "post-applypatch", "pre-commit", "pre-merge-commit",
    "prepare-commit-msg", "commit-msg", "post-commit", "pre-rebase", "post-checkout", "post-merge",
    "post-rewrite", "pre-auto-gc", "reference-transaction", "push-to-checkout", "sendemail-validate",
    "post-index-change",
)

SHIM_TEMPLATE = """#!/bin/sh
{marker} Written by `just ws-sync`; do not edit.
# ws-hook-version: {version}
WS_ROOT={root}
WS_VISIBILITY={visibility}
WS_CHAIN={chain}
name=${{0##*/}}

# The repo's own hook of the same name. Git runs hooks from the work tree root,
# so a relative chain folder (for example .githooks) resolves against it.
chain_hook() {{
  [ -n "$WS_CHAIN" ] || return 1
  case "$WS_CHAIN" in /*) dir=$WS_CHAIN ;; *) dir=$(pwd)/$WS_CHAIN ;; esac
  [ -f "$dir/$name" ] && [ -x "$dir/$name" ] || return 1
  printf '%s' "$dir/$name"
}}

if [ "$name" != pre-push ]; then
  next=$(chain_hook) || exit 0
  exec "$next" "$@"
fi

scan="$WS_ROOT/tools/ws/hooks/pre-push"
if [ ! -f "$scan" ]; then
  echo "pre-push: shared scan not found at $scan; run 'just ws-sync' in the workspace root. Push refused." >&2
  exit 1
fi
py=python3
command -v python3 >/dev/null 2>&1 || py=/usr/bin/python3
input=$(cat)
# feed: the saved input, or nothing at all when git sent none (never a lone blank line)
feed() {{ if [ -n "$input" ]; then printf '%s\\n' "$input"; fi; }}
feed | "$py" "$scan" --visibility "$WS_VISIBILITY" -- "$@" || exit 1
next=$(chain_hook) || exit 0
feed | "$next" "$@"
"""


def render_shim(root: Path, visibility: str, chain: str) -> str:
    return SHIM_TEMPLATE.format(
        marker=MARKER, version=VERSION, root=shlex.quote(str(root)),
        visibility=shlex.quote(visibility), chain=shlex.quote(chain),
    )


SCAN_REL = Path("tools") / "ws" / "hooks" / "pre-push"


def tools_root() -> Path:
    """The workspace root the shims point at: WS_HOOK_ROOT verbatim when set (tests), else this checkout,
    moved to its main worktree when this checkout is a linked worktree (see resolve_hook_root)."""
    override = os.environ.get("WS_HOOK_ROOT")
    return Path(override).resolve() if override else resolve_hook_root(ws.default_root())


def resolve_hook_root(root: Path) -> Path:
    """The main worktree of `root` when `root` is a linked worktree (a lane under .tmp-session/wt/ disappears
    after its merge, so a shim must never point there); `root` itself otherwise."""
    root = root.resolve()
    git_dir = ws.git(root, "rev-parse", "--absolute-git-dir")
    common = common_git_dir(root)
    if git_dir.code != 0 or common is None or Path(git_dir.out).resolve() == common:
        return root
    res = ws.git(root, "worktree", "list", "--porcelain")
    for line in res.out.splitlines():
        if line.startswith("worktree "):
            return Path(line[len("worktree "):]).resolve()  # the first entry is the main worktree
    return root


def common_git_dir(path: Path) -> Path | None:
    res = ws.git(path, "rev-parse", "--git-common-dir")
    if res.code != 0 or not res.out:
        return None
    p = Path(res.out)
    return (p if p.is_absolute() else path / p).resolve()


def _read_chain(shim: Path) -> str | None:
    """WS_CHAIN of an existing managed shim, or None when it is not ours."""
    try:
        text = shim.read_text(encoding="utf-8")
    except OSError:
        return None
    if MARKER not in text:
        return None
    for line in text.splitlines():
        if line.startswith("WS_CHAIN="):
            parts = shlex.split(line[len("WS_CHAIN="):]) or [""]
            return parts[0]
    return None


@dataclass
class HookPlan:
    """What the managed hooks folder of a repo should look like, and whether it does."""
    ws_dir: Path
    chain: str
    files: dict[str, str] = field(default_factory=dict)  # hook name -> shim content
    hooks_path: str | None = None  # core.hooksPath now
    state: str = "missing"  # ok | missing | stale

    @property
    def ok(self) -> bool:
        return self.state == "ok"


def _chain_dir(path: Path, chain: str) -> Path | None:
    if not chain:
        return None
    p = Path(chain)
    return p if p.is_absolute() else path / p


def plan_hooks(path: Path, visibility: str, *, root: Path | None = None) -> HookPlan | None:
    """Desired managed hooks for the repo at `path`; None when it is not a git repo."""
    common = common_git_dir(path)
    if common is None:
        return None
    root = root.resolve() if root else tools_root()  # an explicit root is used as given
    ws_dir = common / MANAGED_DIR
    current = ws.hooks_path(path)
    ours = current is not None and _same_dir(path, current, ws_dir)

    chain: str | None = None
    if ours:
        chain = _read_chain(ws_dir / "pre-push")
        default_chain = str(common / "hooks")
        if chain == default_chain and (path / ws.HOOKS_DIR).is_dir():
            chain = ws.HOOKS_DIR  # the repo gained a tracked .githooks/ since the install: chain it instead
    if chain is None:
        if current is not None and not ours:
            chain = current
        elif (path / ws.HOOKS_DIR).is_dir():
            chain = ws.HOOKS_DIR
        else:
            chain = str(common / "hooks")

    shim = render_shim(root, visibility, chain)
    files = {"pre-push": shim}
    chain_dir = _chain_dir(path, chain)
    if chain_dir is not None and chain_dir.is_dir() and chain_dir.resolve() != ws_dir.resolve():
        for name in CLIENT_HOOKS:
            hook = chain_dir / name
            if hook.is_file() and os.access(hook, os.X_OK):
                files[name] = shim

    plan = HookPlan(ws_dir=ws_dir, chain=chain, files=files, hooks_path=current)
    if not ours:
        plan.state = "missing"
    elif _dir_matches(ws_dir, files):
        plan.state = "ok"
    else:
        plan.state = "stale"
    return plan


def _same_dir(path: Path, configured: str, target: Path) -> bool:
    p = Path(os.path.expanduser(configured))
    p = p if p.is_absolute() else path / p
    try:
        return p.resolve() == target.resolve()
    except OSError:
        return False


def _dir_matches(ws_dir: Path, files: dict[str, str]) -> bool:
    if not ws_dir.is_dir():
        return False
    present = {p.name for p in ws_dir.iterdir()}
    if present != set(files):
        return False
    for name, content in files.items():
        p = ws_dir / name
        try:
            if p.read_text(encoding="utf-8") != content or not os.access(p, os.X_OK):
                return False
        except OSError:
            return False
    return True


def hook_state(path: Path, visibility: str, *, root: Path | None = None) -> str:
    """ok | missing | stale | ? (not a git repo)."""
    plan = plan_hooks(path, visibility, root=root)
    return "?" if plan is None else plan.state


def _chain_label(chain: str) -> str:
    """A short name for the chain folder: relative paths as is, the git dir's hooks as <git dir>/hooks."""
    return f"<git dir>/{Path(chain).name}" if Path(chain).is_absolute() else chain


def install_prepush(path: Path, visibility: str, *, root: Path | None = None,
                    dry_run: bool = False) -> tuple[str, bool]:
    """Install or refresh the managed hooks. Returns (note, failed); note is "" when nothing changed."""
    plan = plan_hooks(path, visibility, root=root)
    if plan is None:
        return "hooks: not a git repo", True
    if plan.ok:
        return "", False
    hook_root = root.resolve() if root else tools_root()
    if not (hook_root / SCAN_REL).is_file():
        return (f"hooks: {hook_root} has no {SCAN_REL.as_posix()}; not installed "
                "(merge the hook first, then run just ws-sync from the workspace root)"), True
    verb = "install" if plan.state == "missing" else "refresh"
    label = f"the shared pre-push (chains {_chain_label(plan.chain)})"
    if dry_run:
        return f"hooks: would {verb} {label}", False
    try:
        plan.ws_dir.mkdir(parents=True, exist_ok=True)
        for p in plan.ws_dir.iterdir():
            if p.name not in plan.files and p.is_file():
                p.unlink()
        for name, content in plan.files.items():
            target = plan.ws_dir / name
            target.write_text(content, encoding="utf-8")
            target.chmod(0o755)
    except OSError as exc:
        return f"hooks: could not write {MANAGED_DIR}/: {exc.strerror}", True
    res = ws.git(path, "config", "--local", "core.hooksPath", str(plan.ws_dir))
    if res.code != 0:
        return f"hooks: could not set core.hooksPath: {ws.first_line(res.err)}", True
    return f"hooks: {verb}ed {label}", False
