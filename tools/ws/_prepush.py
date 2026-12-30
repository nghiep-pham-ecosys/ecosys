"""Logic of the shared pre-push scan (tools/ws/hooks/pre-push).

Git runs the hook with the remote name and URL as arguments and one line per
pushed ref on stdin: "<local ref> <local sha> <remote ref> <remote sha>".
For the commits each line would add to the remote, the scan runs:

1. a noreply check: the author and committer e-mail of every pushed commit is a
   GitHub noreply address (or noreply@github.com / noreply@anthropic.com);
2. gitleaks on the pushed range. When gitleaks is not installed, a public repo
   refuses the push and a private repo skips this scan with an install hint;
3. the denylist scan (tools/ws/denylist-scan --rev) on the files each commit
   changed and on its message, for public repos only. The scanner reads the
   denylist itself and prints locations, never the terms. A missing, empty or
   unreadable list refuses the push, whatever CI says.

Any failure refuses the push (exit 1). Stdlib only: the hook may run under any
python3 on PATH.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import _denylist

ZERO_SHA = re.compile(r"^0+$")
# <id>+<login>@users.noreply.github.com (or the older <login>@...); bot logins carry [bot].
NOREPLY_RE = re.compile(r"^(?:\d+\+)?[A-Za-z0-9][A-Za-z0-9\-\[\]]*@users\.noreply\.github\.com$", re.IGNORECASE)
# GitHub's own address (commits made on github.com) and the address of routine and agent commits.
ALLOWED_EMAILS = ("noreply@github.com", "noreply@anthropic.com")
SCANNER = Path(__file__).resolve().parent / "denylist-scan"
GITLEAKS_HINT = (
    "install it with `~/.local/bin/mise install` in the workspace root "
    "(gitleaks is pinned in .mise.toml)"
)


def is_noreply(email: str) -> bool:
    email = email.strip()
    return email.lower() in ALLOWED_EMAILS or bool(NOREPLY_RE.match(email))


@dataclass(frozen=True)
class Update:
    local_ref: str
    local_sha: str
    remote_ref: str
    remote_sha: str


def parse_updates(text: str) -> list[Update]:
    updates = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 4:
            updates.append(Update(*parts))
    return updates


def _git(*args: str, stdin: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], input=stdin, capture_output=True, text=True)


def _commit_exists(sha: str) -> bool:
    return _git("cat-file", "-e", f"{sha}^{{commit}}").returncode == 0


def range_for(update: Update, remote: str) -> list[str] | None:
    """git rev-list arguments for the commits this update adds (not yet on any remote ref); None for a delete."""
    if ZERO_SHA.match(update.local_sha):
        return None
    # Commits already on any remote-tracking ref were checked when they were first pushed (or came from a remote).
    if not ZERO_SHA.match(update.remote_sha) and _commit_exists(update.remote_sha):
        return [update.local_sha, "--not", update.remote_sha, "--remotes"]
    return [update.local_sha, "--not", "--remotes"]


def pushed_commits(updates: list[Update], remote: str) -> tuple[list[str], list[list[str]]]:
    """(unique commits in push order, one rev-list range per update that adds commits)."""
    seen: dict[str, None] = {}
    ranges = []
    for update in updates:
        rng = range_for(update, remote)
        if rng is None:
            continue
        res = _git("rev-list", "--reverse", *rng)
        if res.returncode != 0:
            raise RuntimeError(f"cannot list the commits of {update.local_ref}: {res.stderr.strip()}")
        shas = [s for s in res.stdout.split() if s]
        if shas:
            ranges.append(rng)
        for sha in shas:
            seen.setdefault(sha, None)
    return list(seen), ranges


def check_emails(commits: list[str]) -> list[str]:
    """Problems for commits whose author or committer e-mail is not a noreply address.

    The address itself is not printed: the message names the commit and the role.
    """
    if not commits:
        return []
    res = _git("log", "--no-walk=unsorted", "--stdin", "--format=%h%x00%ae%x00%ce", stdin="\n".join(commits) + "\n")
    if res.returncode != 0:
        return [f"cannot read commit e-mails: {res.stderr.strip()}"]
    problems = []
    for line in res.stdout.splitlines():
        short, _, rest = line.partition("\0")
        author, _, committer = rest.partition("\0")
        roles = [role for role, email in (("author", author), ("committer", committer)) if not is_noreply(email)]
        if roles:
            problems.append(f"commit {short}: {' and '.join(roles)} e-mail is not a GitHub noreply address")
    return problems


def find_gitleaks() -> str | None:
    """A gitleaks that runs (`gitleaks version` succeeds), or None.

    A mise shim without a pinned version on this path fails that probe (a temporary worktree of lab-to-prod, for
    example), so the installed binary behind the shim is the last candidate.
    """
    override = os.environ.get("WS_GITLEAKS")
    if override is not None:
        candidates = [override]
    else:
        mise = Path.home() / ".local" / "share" / "mise"
        candidates = [shutil.which("gitleaks") or "", str(mise / "shims" / "gitleaks"),
                      str(mise / "installs" / "gitleaks" / "latest" / "gitleaks")]
    for cand in candidates:
        if not cand or not Path(cand).is_file() or not os.access(cand, os.X_OK):
            continue
        try:
            probe = subprocess.run([cand, "version"], capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if probe.returncode == 0:
            return cand
    return None


def run_gitleaks(ranges: list[list[str]], out=sys.stderr) -> bool | None:
    """True clean, False findings or error, None when gitleaks is missing."""
    exe = find_gitleaks()
    if exe is None:
        return None
    ok = True
    for rng in ranges:
        proc = subprocess.run(
            [exe, "git", "--redact", "--no-banner", "-v", "--log-opts", " ".join(rng), "."],
            capture_output=True, text=True,
        )
        if proc.returncode != 0:  # 1 = findings; anything else is an error, which also refuses
            ok = False
            text = (proc.stdout + proc.stderr).strip()
            if text:
                print(text, file=out)
    return ok


def run_denylist(commits: list[str], out=sys.stderr) -> int:
    """Exit code of denylist-scan --rev over the commits (0 clean, 1 hits, 2 error).

    The scanner itself exits 0 without a list, so main() checks the list first.
    """
    if not commits:
        return 0
    cmd = [sys.executable, str(SCANNER)]
    cmd += ["--denylist", str(_denylist.local_path())]
    for sha in commits:
        cmd += ["--rev", sha]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    text = (proc.stdout + proc.stderr).strip()
    if text:
        print(text, file=out)
    return proc.returncode


def main(argv: list[str], stdin_text: str, out=sys.stderr) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="pre-push", description="Shared pre-push scan of the workspace repos.")
    parser.add_argument("--visibility", choices=("public", "private"), default="public",
                        help="private skips the denylist scan and only warns without gitleaks "
                             "(default: public)")
    parser.add_argument("remote", nargs="?", default="origin")
    parser.add_argument("url", nargs="?", default="")
    args = parser.parse_args(argv)

    try:
        commits, ranges = pushed_commits(parse_updates(stdin_text), args.remote)
    except RuntimeError as exc:
        print(f"pre-push: {exc}; push refused", file=out)
        return 1
    if not commits:
        return 0

    failures = []
    problems = check_emails(commits)
    for problem in problems:
        print(f"pre-push: {problem}", file=out)
    if problems:
        print("pre-push: set the noreply address (`git config user.email <id>+<login>@users.noreply.github.com`), "
              "then rewrite the commits (`git rebase -i <base> --exec 'git commit --amend --no-edit --reset-author'`)",
              file=out)
        failures.append("e-mail")

    leaks = run_gitleaks(ranges, out=out)
    if leaks is None and args.visibility == "public":
        print(f"pre-push: gitleaks not found, and a public repo is never pushed without the secret scan. "
              f"To push, {GITLEAKS_HINT}.", file=out)
        failures.append("gitleaks missing")
    elif leaks is None:
        print(f"pre-push: gitleaks not found; secret scan skipped. To {GITLEAKS_HINT}.", file=out)
    elif not leaks:
        failures.append("gitleaks")

    if args.visibility == "public":
        problem = _denylist.load().problem
        if problem:
            print(f"pre-push: the local denylist is {problem}, and a public repo is never pushed without "
                  f"the denylist scan. {_denylist.RESTORE}.", file=out)
            failures.append(f"denylist {problem}")
        else:
            code = run_denylist(commits, out=out)
            if code != 0:
                failures.append("denylist" if code == 1 else "denylist scan error")
    if failures:
        print(f"pre-push: push refused ({', '.join(failures)}) for {len(commits)} commit(s)", file=out)
        return 1
    return 0
