"""Logic for tools/ship/merge (spec §9.1, §9.7).

The merge tool is the only allowed way to merge a PR. It reads the PR twice,
some seconds apart, and merges only when both reads agree that the PR is open,
ready, free of conflicts and fully green. The merge pins the head commit with
--match-head-commit, so a push between the check and the merge fails the merge.

A PR into a public repo must also carry one `Provenance:` line in its body
(_provenance.py, ecosys#138) and no claude.ai link in its title or body, nor in
a commit message when the repo builds the squash message from the commits;
private repos skip those checks (ecosys#142). Its title and body, as GitHub holds
them at each read, must hold no term of the local denylist (ecosys#239): the body
becomes the squash commit on main, and no other scan sees a body that came from a
file or from the web page. A missing, empty or unreadable denylist refuses too. The
reasons name the title or the body's line numbers, never the term or the text.

The required checks come from --require, else from `required_checks` in
repos.yaml, else DEFAULT_REQUIRED. With wait=True the tool polls while the only
blockers are pending or missing checks, instead of refusing at once. A pending
check whose workflow run has already completed gets a `gh run rerun` hint; with
wait=True it stops the wait once it stays so for STALE_GRACE_SECONDS. Every
output line is flushed at once, so a wait sent to a file shows its progress.

Stdlib only here (_provenance.py reads repos.yaml with PyYAML). The gh runner,
the sleep function and the visibility lookup are parameters so tests can
replace them.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from typing import Callable, Sequence, TextIO

import _provenance
from _provenance import ws as _wslib  # tools/ws/_wslib.py; _provenance puts tools/ws on sys.path

import _denylist  # noqa: E402  (tools/ws/_denylist.py)

PR_FIELDS = (
    "number,title,url,isDraft,state,mergeable,mergeStateStatus,"
    "headRefOid,baseRefName,statusCheckRollup,body,commits"
)
DEFAULT_REQUIRED = ("ci-result", "pr-title")
DEFAULT_WAIT_SECONDS = 20.0
DEFAULT_WAIT_TIMEOUT = 1800.0  # --wait gives up after 30 min
DEFAULT_POLL_SECONDS = 30.0
# With --wait, a check that stays pending this long after its workflow run
# completed stops the wait with the rerun command (ecosys#160).
STALE_GRACE_SECONDS = 120.0
# A claude.ai link (a session URL) never reaches a public repo (spec §10.2).
# A path after the domain, or a bare URL with a scheme (any subdomain); the
# word alone in plain text ("claude.ai here") is allowed.
CLAUDE_LINK_RE = re.compile(
    r"claude\.ai/|https?://(?:[a-z0-9-]+\.)*claude\.ai\b", re.IGNORECASE
)
RUN_ID_RE = re.compile(r"/actions/runs/(\d+)")
# Squash-message settings that do not copy the commit messages into main.
SQUASH_SAFE = {"PR_BODY", "BLANK"}
MERGEABLE_RETRY_SECONDS = 5.0
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")

# Exit codes.
EXIT_OK = 0
EXIT_REFUSED = 1
EXIT_ERROR = 2
EXIT_MERGE_FAILED = 3


class VerdictArgumentParser(argparse.ArgumentParser):
    """An ArgumentParser whose usage errors also print a `VERDICT: ERROR` line on
    stdout, flushed, before argparse prints the usage to stderr and exits with 2.

    A caller that keeps only stdout (`merge N > log; grep -q 'VERDICT: MERGED' log`)
    then still sees why nothing was merged (ecosys#159). `--help` is not an error.
    """

    def error(self, message: str):  # type: ignore[override]
        print(f"VERDICT: ERROR ?#?: usage error: {message}", file=sys.stdout, flush=True)
        super().error(message)


PASS = "pass"
FAIL = "fail"
PENDING = "pending"

# CheckRun (GitHub Actions jobs and other apps).
RUN_DONE = "COMPLETED"
RUN_OK = {"SUCCESS", "NEUTRAL", "SKIPPED"}
# Everything else that is COMPLETED counts as failing, for example FAILURE,
# CANCELLED, TIMED_OUT, ACTION_REQUIRED, STARTUP_FAILURE and STALE.

# StatusContext (commit statuses).
STATUS_OK = {"SUCCESS"}
STATUS_PENDING = {"PENDING", "EXPECTED"}
# FAILURE, ERROR and anything unknown count as failing.

Runner = Callable[[Sequence[str]], subprocess.CompletedProcess]
Sleeper = Callable[[float], None]
Clock = Callable[[], float]
VisibilityLookup = Callable[[str], _provenance.Visibility]
RequiredLookup = Callable[[str], _provenance.RequiredChecks]
DenylistLookup = Callable[[], _denylist.Denylist]


class GhError(Exception):
    """A gh read command failed or returned something we cannot parse."""


def run_gh(args: Sequence[str]) -> subprocess.CompletedProcess:
    """Run the real gh CLI and capture its output, without GH_TOKEN and GITHUB_TOKEN.

    gh then uses its own login, so a session token cannot turn a merge into a 403
    and the caller needs no `env -u GH_TOKEN` prefix (ecosys#172).
    """
    return subprocess.run(
        ["gh", *args], capture_output=True, text=True, check=False, env=_wslib.gh_env()
    )


@dataclass(frozen=True)
class Check:
    kind: str  # "run" or "status"
    workflow: str
    name: str
    state: str  # PASS, FAIL or PENDING
    raw: str  # the GitHub status or conclusion, upper case
    stamp: str  # ISO time used to pick the newest of duplicate runs
    url: str = ""  # detailsUrl; for a GitHub Actions job it names the run

    @property
    def label(self) -> str:
        return f"{self.workflow} / {self.name}" if self.workflow else self.name

    @property
    def run_id(self) -> str:
        m = RUN_ID_RE.search(self.url) if self.kind == "run" else None
        return m.group(1) if m else ""


@dataclass
class Assessment:
    sha: str
    checks: list[Check] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    # The reasons that waiting can clear (pending or missing checks, GitHub
    # still computing mergeability). --wait polls only while every reason is here.
    waitable: list[str] = field(default_factory=list)

    def can_wait(self) -> bool:
        return bool(self.reasons) and all(r in self.waitable for r in self.reasons)

    def pending(self) -> list[Check]:
        return [c for c in self.checks if c.state == PENDING]

    def fingerprint(self) -> tuple:
        return tuple(
            sorted((c.kind, c.workflow, c.name, c.state, c.raw) for c in self.checks)
        )


def classify(entry: dict) -> Check:
    """Turn one statusCheckRollup entry into a Check."""
    typename = entry.get("__typename") or ""
    if typename == "StatusContext" or (
        "context" in entry and "conclusion" not in entry
    ):
        raw = str(entry.get("state") or "").upper() or "NONE"
        if raw in STATUS_OK:
            state = PASS
        elif raw in STATUS_PENDING:
            state = PENDING
        else:
            state = FAIL
        return Check(
            kind="status",
            workflow="",
            name=str(entry.get("context") or "?"),
            state=state,
            raw=raw,
            stamp=str(entry.get("startedAt") or ""),
        )

    status = str(entry.get("status") or "").upper()
    conclusion = str(entry.get("conclusion") or "").upper()
    if status != RUN_DONE:
        state, raw = PENDING, status or "UNKNOWN"
    elif conclusion in RUN_OK:
        state, raw = PASS, conclusion
    else:
        state, raw = FAIL, conclusion or "NO_CONCLUSION"
    return Check(
        kind="run",
        workflow=str(entry.get("workflowName") or ""),
        name=str(entry.get("name") or "?"),
        state=state,
        raw=raw,
        stamp=str(entry.get("completedAt") or entry.get("startedAt") or ""),
        url=str(entry.get("detailsUrl") or ""),
    )


def latest_checks(entries: Sequence[dict]) -> list[Check]:
    """Keep one check per (kind, workflow, name).

    The rollup can hold several runs of the same job on one commit, for example
    a pr-title run that failed and a newer one after the title was fixed. A
    pending run always wins, so a rerun in flight blocks the merge. Otherwise
    the run that finished last wins.
    """
    groups: dict[tuple[str, str, str], list[Check]] = {}
    for entry in entries or []:
        check = classify(entry)
        groups.setdefault((check.kind, check.workflow, check.name), []).append(check)
    result = []
    for group in groups.values():
        pending = [c for c in group if c.state == PENDING]
        result.append(pending[0] if pending else max(group, key=lambda c: c.stamp))
    return sorted(result, key=lambda c: (c.name, c.workflow, c.kind))


def assess(pr: dict, required: Sequence[str], provenance: bool = False,
           terms: Sequence[str] = ()) -> Assessment:
    """Return every reason that blocks a merge of this PR (empty means ready).

    With provenance=True (a public repo) the PR body must pass the provenance
    rule in _provenance.check_body, and its title and body must hold none of
    the denylist `terms`.
    """
    sha = str(pr.get("headRefOid") or "")
    checks = latest_checks(pr.get("statusCheckRollup") or [])
    out = Assessment(sha=sha, checks=checks)
    reasons = out.reasons

    def waitable(reason: str) -> None:
        reasons.append(reason)
        out.waitable.append(reason)

    state = str(pr.get("state") or "").upper()
    if state != "OPEN":
        reasons.append(f"PR is {state or 'in an unknown state'}, not OPEN")
    if pr.get("isDraft"):
        reasons.append("PR is a draft")
    mergeable = str(pr.get("mergeable") or "").upper()
    if mergeable == "CONFLICTING":
        reasons.append("PR has merge conflicts")
    elif mergeable != "MERGEABLE":
        waitable(f"GitHub has not computed mergeability (mergeable={mergeable or 'UNKNOWN'})")
    merge_state = str(pr.get("mergeStateStatus") or "").upper()
    if merge_state == "DIRTY" and mergeable != "CONFLICTING":
        reasons.append("merge state is DIRTY (conflicts)")
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        reasons.append("head commit SHA is missing")

    if not checks:
        waitable("PR has no checks at all")
    failing = [c for c in checks if c.state == FAIL]
    pending = [c for c in checks if c.state == PENDING]
    if failing:
        reasons.append(
            "failing checks: " + ", ".join(f"{c.label} ({c.raw})" for c in failing)
        )
    if pending:
        waitable("pending checks: " + ", ".join(f"{c.label} ({c.raw})" for c in pending))
    by_name: dict[str, list[Check]] = {}
    for c in checks:
        by_name.setdefault(c.name, []).append(c)
    for name in required:
        found = by_name.get(name)
        if not found:
            waitable(f"required check '{name}' is missing")
        elif any(c.state == PASS and c.raw != "SUCCESS" for c in found):
            # A skipped or neutral required check proves nothing.
            raws = ", ".join(c.raw for c in found)
            reasons.append(f"required check '{name}' did not succeed ({raws})")
    if provenance:
        body = str(pr.get("body") or "")
        hits = denylist_reasons(pr, terms)
        # A provenance reason may quote its line, so it waits until the body is clean.
        if not _denylist.hit_lines(body, terms):
            reasons.extend(_provenance.check_body(body))
        reasons.extend(link_reasons(pr))
        reasons.extend(hits)
    return out


def denylist_reasons(pr: dict, terms: Sequence[str]) -> list[str]:
    """A denylisted term in the PR title or body: the place only, never the text."""
    out = []
    for where in ("title", "body"):
        lines = _denylist.hit_lines(str(pr.get(where) or ""), terms)
        if lines:
            place = where if where == "title" else f"body (line {', '.join(map(str, lines))})"
            out.append(
                f"PR {place} holds a term from the local denylist; rewrite it in public-safe words "
                f"(docs/standards/public-safe-writing.md) with gh pr edit <n> --{where} ..."
            )
    return out


def link_reasons(pr: dict) -> list[str]:
    """A claude.ai link in the PR title or body (public repos only)."""
    out = []
    for where in ("title", "body"):
        if CLAUDE_LINK_RE.search(str(pr.get(where) or "")):
            out.append(
                f"PR {where} holds a claude.ai link; a public repo never carries one "
                f"(spec §10.2): remove it with gh pr edit <n> --{where} ..."
            )
    return out


def commits_with_links(pr: dict) -> list[str]:
    """Short ids of the PR's commits whose message holds a claude.ai link."""
    hits = []
    for commit in pr.get("commits") or []:
        if not isinstance(commit, dict):
            continue
        text = f"{commit.get('messageHeadline') or ''}\n{commit.get('messageBody') or ''}"
        if CLAUDE_LINK_RE.search(text):
            hits.append(str(commit.get("oid") or "?")[:7])
    return hits


def squash_message_setting(runner: Runner, repo: str) -> str:
    """The repo's squash_merge_commit_message (PR_BODY, COMMIT_MESSAGES or BLANK)."""
    data = _gh_json(runner, ["api", f"repos/{repo}"])
    return str(data.get("squash_merge_commit_message") or "COMMIT_MESSAGES").upper()


@dataclass(frozen=True)
class StaleRun:
    """A pending check whose workflow run has already completed."""

    check: Check
    run_id: str
    conclusion: str

    def hint(self, repo: str) -> str:
        return (
            f"check {self.check.label} still shows {self.check.raw} but its run {self.run_id} "
            f"completed ({self.conclusion}); GitHub did not refresh the check. If it stays so "
            f"for {STALE_GRACE_SECONDS / 60:g} min, run: {rerun_command(self.run_id, repo)} and merge again"
        )


def rerun_command(run_id: str, repo: str) -> str:
    return f"gh run rerun {run_id} --repo {repo}"


def stale_runs(runner: Runner, repo: str, checks: Sequence[Check]) -> list[StaleRun]:
    """The pending checks whose workflow run already completed, one per run.

    GitHub sometimes leaves a check run in_progress after its run finished
    (lessons "Rerun a workflow whose check stays pending" and "A check run can
    stay in_progress"); only a rerun refreshes it. A failed lookup counts as
    not stale.
    """
    found = []
    seen: set[str] = set()
    for check in checks:
        run_id = check.run_id
        if check.state != PENDING or not run_id or run_id in seen:
            continue
        seen.add(run_id)
        try:
            data = _gh_json(
                runner, ["run", "view", run_id, "--repo", repo, "--json", "status,conclusion"]
            )
        except GhError:
            continue
        if str(data.get("status") or "").lower() != "completed":
            continue
        found.append(StaleRun(check, run_id, str(data.get("conclusion") or "?").lower()))
    return found


def stale_hints(runner: Runner, repo: str, checks: Sequence[Check]) -> list[str]:
    """For each pending check whose workflow run already completed, a rerun hint."""
    return [s.hint(repo) for s in stale_runs(runner, repo, checks)]


def _gh_json(runner: Runner, args: Sequence[str]) -> dict:
    proc = runner(list(args))
    if proc.returncode != 0:
        msg = (proc.stderr or proc.stdout or "").strip()
        raise GhError(f"gh {' '.join(args[:2])} failed: {msg or 'exit ' + str(proc.returncode)}")
    try:
        data = json.loads(proc.stdout or "")
    except json.JSONDecodeError as exc:
        raise GhError(f"gh {' '.join(args[:2])} returned invalid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise GhError(f"gh {' '.join(args[:2])} returned {type(data).__name__}, not an object")
    return data


def resolve_repo(runner: Runner) -> str:
    data = _gh_json(runner, ["repo", "view", "--json", "nameWithOwner"])
    repo = str(data.get("nameWithOwner") or "")
    if not REPO_RE.match(repo):
        raise GhError(f"could not resolve the current repo (got {repo!r})")
    return repo


def view_pr(runner: Runner, number: int, repo: str) -> dict:
    return _gh_json(
        runner, ["pr", "view", str(number), "--repo", repo, "--json", PR_FIELDS]
    )


def read_pr(runner: Runner, sleep: Sleeper, number: int, repo: str,
            retry_seconds: float = MERGEABLE_RETRY_SECONDS) -> dict:
    """View the PR; if GitHub still computes mergeability, look once more."""
    pr = view_pr(runner, number, repo)
    if str(pr.get("mergeable") or "").upper() == "UNKNOWN":
        sleep(retry_seconds)
        pr = view_pr(runner, number, repo)
    return pr


def diff_checks(a: Assessment, b: Assessment) -> str:
    first = {(c.kind, c.workflow, c.name): c for c in a.checks}
    second = {(c.kind, c.workflow, c.name): c for c in b.checks}
    parts = []
    for key in sorted(set(first) | set(second)):
        x, y = first.get(key), second.get(key)
        label = (x or y).label
        if x is None:
            parts.append(f"{label} appeared ({y.raw})")
        elif y is None:
            parts.append(f"{label} disappeared")
        elif (x.state, x.raw) != (y.state, y.raw):
            parts.append(f"{label} {x.raw} -> {y.raw}")
    return ", ".join(parts) or "check list changed"


def resolve_required(repo: str, required: Sequence[str] | None,
                     lookup: RequiredLookup) -> tuple[list[str], str]:
    """--require wins, then required_checks in repos.yaml, then DEFAULT_REQUIRED."""
    if required is not None:
        return list(required), "--require"
    found = lookup(repo)
    if found.names is not None:
        return list(found.names), found.source
    return list(DEFAULT_REQUIRED), f"default ({found.source})"


def merge(
    number: int,
    repo: str | None = None,
    wait_seconds: float = DEFAULT_WAIT_SECONDS,
    required: Sequence[str] | None = None,
    dry_run: bool = False,
    runner: Runner = run_gh,
    sleep: Sleeper = time.sleep,
    out: TextIO | None = None,
    retry_seconds: float = MERGEABLE_RETRY_SECONDS,
    visibility: VisibilityLookup = _provenance.repo_visibility,
    required_lookup: RequiredLookup = _provenance.repo_required_checks,
    wait: bool = False,
    timeout: float = DEFAULT_WAIT_TIMEOUT,
    poll_seconds: float = DEFAULT_POLL_SECONDS,
    clock: Clock = time.monotonic,
    denylist: DenylistLookup = _denylist.load,
) -> int:
    """Check the PR twice and squash-merge it. Return an exit code.

    required=None reads the repo's required checks from repos.yaml. wait=True
    polls every poll_seconds, up to timeout seconds, while the only blockers
    are ones that waiting can clear (pending or missing checks). A pending check
    whose run completed STALE_GRACE_SECONDS ago or more stops the wait.
    """
    stream = out or sys.stdout

    # flush=True: stdout to a file or pipe is block-buffered, and a --wait run
    # would show nothing until it ends (ecosys#160).
    def say(line: str) -> None:
        print(f"merge: {line}", file=stream, flush=True)

    def verdict(word: str, target: str, detail: str) -> None:
        print(f"VERDICT: {word} {target}: {detail}", file=stream, flush=True)

    target = f"{repo or '?'}#{number}"
    squash_setting: list[str] = []  # looked up once, only when a commit has a link

    def refuse(prefix: str, a: Assessment) -> int:
        detail = prefix + "; ".join(a.reasons)
        hints = stale_hints(runner, repo, a.pending()) if a.pending() else []
        for hint in hints:
            say("hint: " + hint)
        if hints:
            detail += " (a check looks stale: see the rerun hint above)"
        verdict("REFUSED", target, detail)
        return EXIT_REFUSED

    def commit_link_reason(pr: dict) -> str:
        hits = commits_with_links(pr)
        if not hits:
            return ""
        if not squash_setting:
            squash_setting.append(squash_message_setting(runner, repo))
        where = f"commit(s) {', '.join(hits)} hold a claude.ai link"
        if squash_setting[0] in SQUASH_SAFE:
            say(f"note: {where}; the squash message is the {squash_setting[0]} "
                "(repo setting), so main stays clean, but the PR's commit list shows the link")
            return ""
        return (
            f"{where} and this repo builds the squash message from the commit messages "
            f"({squash_setting[0]}): reword those commits and push the branch again "
            "(a force-push needs Nghiep to name the branch, skills/ship/SKILL.md §6)"
        )

    try:
        if repo is None:
            repo = resolve_repo(runner)
        elif not REPO_RE.match(repo):
            verdict("ERROR", target, f"--repo must look like owner/name, got {repo!r}")
            return EXIT_ERROR
        target = f"{repo}#{number}"

        vis = visibility(repo)
        provenance = vis.is_public
        terms: Sequence[str] = ()
        if provenance:
            say(f"{repo}: {vis.source}; the PR body needs one 'Provenance:' line, "
                "no claude.ai link and no denylisted term")
            listed = denylist()
            if listed.problem:
                verdict("REFUSED", target, f"the local denylist is {listed.problem}, so the PR title and "
                        f"body cannot be checked for a public repo; {_denylist.RESTORE}")
                return EXIT_REFUSED
            terms = listed.terms
        else:
            say(f"{repo}: {vis.source}; provenance check skipped")
        required, source = resolve_required(repo, required, required_lookup)
        say(f"required checks: {', '.join(required) or '(none)'} (from {source})")

        deadline = clock() + timeout
        last_wait = ""

        def keep_waiting(a: Assessment, why: str) -> bool:
            nonlocal last_wait
            if not wait or clock() >= deadline:
                return False
            if why != last_wait:
                left = max(0.0, deadline - clock())
                say(f"waiting: {why} (look again every {poll_seconds:g} s, "
                    f"give up in {left:.0f} s)")
                last_wait = why
            sleep(poll_seconds)
            return True

        stale_since: dict[str, float] = {}  # run id -> when it was first seen stale

        def stale_stop(a: Assessment) -> int | None:
            """With --wait: refuse when a stale check outlived the grace time."""
            if not wait:
                return None
            pending = a.pending()
            found = stale_runs(runner, repo, pending) if pending else []
            now = clock()
            ids = {s.run_id for s in found}
            for run_id in list(stale_since):
                if run_id not in ids:
                    del stale_since[run_id]
            for s in found:
                if s.run_id not in stale_since:
                    stale_since[s.run_id] = now
                    say("hint: " + s.hint(repo))
            old = [s for s in found if now - stale_since[s.run_id] >= STALE_GRACE_SECONDS]
            if not old:
                return None
            detail = "; ".join(
                f"check {s.check.label} still shows {s.check.raw}, stale for {now - stale_since[s.run_id]:.0f} s "
                f"of this wait, though its run {s.run_id} completed ({s.conclusion}); run: "
                f"{rerun_command(s.run_id, repo)} and merge again"
                for s in old
            )
            verdict("REFUSED", target, "stale check, stopped waiting: " + detail)
            return EXIT_REFUSED

        def timed_out(a: Assessment) -> str:
            if wait and a.can_wait() and clock() >= deadline:
                return f"gave up after {timeout:g} s of waiting: "
            return ""

        wait_sha = ""  # the head seen on the first look; a push while waiting refuses
        while True:
            first_pr = read_pr(runner, sleep, number, repo, retry_seconds)
            first = assess(first_pr, required, provenance, terms)
            if wait and first.sha:
                if not wait_sha:
                    wait_sha = first.sha
                elif first.sha != wait_sha:
                    verdict(
                        "REFUSED", target,
                        f"head moved while waiting ({wait_sha[:7]} -> {first.sha[:7]}); "
                        "run the merge tool again for the new head",
                    )
                    return EXIT_REFUSED
            if provenance:
                link = commit_link_reason(first_pr)
                if link:
                    first.reasons.append(link)
            if first.reasons:
                if first.can_wait():
                    stop = stale_stop(first)
                    if stop is not None:
                        return stop
                    if keep_waiting(first, "; ".join(first.reasons)):
                        continue
                return refuse(timed_out(first), first)
            say(
                f"read 1: {target} head {first.sha[:7]}, {len(first.checks)} checks green; "
                f"reading again in {wait_seconds:g} s"
            )

            sleep(wait_seconds)
            second_pr = read_pr(runner, sleep, number, repo, retry_seconds)
            second = assess(second_pr, required, provenance, terms)
            if second.sha != first.sha:
                verdict(
                    "REFUSED", target,
                    f"head moved between reads ({first.sha[:7]} -> {second.sha[:7]})",
                )
                return EXIT_REFUSED
            if second.reasons:
                if second.can_wait():
                    stop = stale_stop(second)
                    if stop is not None:
                        return stop
                    if keep_waiting(second, "read 2: " + "; ".join(second.reasons)):
                        continue
                return refuse("read 2: " + timed_out(second), second)
            if second.fingerprint() != first.fingerprint():
                change = "checks changed between reads: " + diff_checks(first, second)
                if keep_waiting(second, change):
                    continue
                verdict("REFUSED", target, change)
                return EXIT_REFUSED
            break
        say(f"read 2: head {second.sha[:7]} unchanged, {len(second.checks)} checks still green")
    except GhError as exc:
        verdict("ERROR", target, str(exc))
        return EXIT_ERROR

    # --repo makes gh skip local branch deletion, which fails when the branch
    # is checked out in a lane worktree. The remote branch is still deleted.
    cmd = [
        "pr", "merge", str(number), "--repo", repo, "--squash",
        "--match-head-commit", first.sha, "--delete-branch",
    ]
    if dry_run:
        verdict("DRY-RUN", target, "would run: gh " + " ".join(cmd))
        return EXIT_OK

    proc = runner(cmd)
    failure = ""
    if proc.returncode != 0:
        msg = (proc.stderr or proc.stdout or "").strip()
        failure = f"gh pr merge exited {proc.returncode}: {msg}"

    # Always re-read the PR: gh can exit non-zero after a successful merge, for
    # example when the repo already deleted the branch (delete_branch_on_merge)
    # and gh's own --delete-branch call then gets a 404.
    try:
        after = _gh_json(
            runner,
            ["pr", "view", str(number), "--repo", repo, "--json", "state,mergeCommit"],
        )
    except GhError as exc:
        if failure:
            verdict("FAILED", target, f"{failure}; the follow-up read failed too: {exc}")
        else:
            verdict("UNCONFIRMED", target, f"merge ran but the follow-up read failed: {exc}")
        return EXIT_MERGE_FAILED
    if str(after.get("state") or "").upper() != "MERGED":
        if failure:
            verdict("FAILED", target, failure)
        else:
            verdict("UNCONFIRMED", target, f"merge ran but PR state is {after.get('state')!r}")
        return EXIT_MERGE_FAILED
    commit = (after.get("mergeCommit") or {}).get("oid") or "?"
    detail = f"squashed head {first.sha[:7]} as {commit[:7]}"
    if failure:
        detail += f" (gh reported an error after the merge, ignored: {failure})"
    verdict("MERGED", target, detail)
    return EXIT_OK
