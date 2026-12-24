# Workspace commands (spec section 4.3). Run `just` to list them.
set shell := ["bash", "-cu"]
set positional-arguments := true
# Shebang recipes write their script here instead of the system temp dir.
# just does not create this folder, so every shebang recipe depends on the
# private `_tempdir` recipe below (a plain recipe, which needs no temp file).
set tempdir := ".tmp-session/just"

# The tools need PyYAML. mise's python may not have it, so pick the first
# python3 on PATH that can import yaml, then fall back to the system one.
python := `for p in python3 /usr/bin/python3; do if command -v "$p" >/dev/null 2>&1 && "$p" -c 'import yaml' 2>/dev/null; then command -v "$p"; exit 0; fi; done; echo python3`

test_dirs := ".claude/hooks/tests tools/ws/tests tools/ship/tests tools/jobs/tests tools/skills/tests tools/board/tests tools/cv/tests tools/lessons/tests tools/session/tests"

# List the recipes
default:
    @just --list --unsorted

# Clone missing repos, fast-forward clean ones (args: --dry-run, --only NAME)
ws-sync *args:
    @{{python}} tools/ws/sync "$@"

# One line per repo: branch, dirty, ahead/behind, open PRs, hook, stale branches, worktrees (args: --no-gh, --strict)
ws-status *args:
    @{{python}} tools/ws/status "$@"

# Remove clean merged worktrees and merged local branches; dry run unless --yes (args: --yes, --fetch, --no-gh, --only NAME)
ws-clean *args:
    @{{python}} tools/ws/clean "$@"

# Write the gitignored local VS Code workspace: public folders plus the private-manifest repos
ws-workspace *args:
    @{{python}} tools/ws/workspace "$@"

# Fail when a scheduled GitHub workflow of any workspace repo has no row in private/ops/automations.md
automations-check *args:
    @{{python}} tools/ws/automations-check "$@"

# Job pipeline checks on the private ops data, plus skipped.yaml when present (args: --today YYYY-MM-DD, --close-after-days N)
jobs-check *args:
    @skipped=(); if [ -f private/ops/jobs/skipped.yaml ]; then skipped=(--skipped private/ops/jobs/skipped.yaml); fi; {{python}} tools/jobs/check --data private/ops/jobs/applications.yaml "${skipped[@]}" "$@"

# Snapshot the org board into private/ops/plan/board.md (args: --stdout, --out PATH)
board-export *args:
    @{{python}} tools/board/export "$@"

# Morning gather: every local fact of the daily-start report, at most 15 lines; detail in .tmp-session/morning-<date>.md (args: --fresh, --seat team|pro, --today YYYY-MM-DD)
morning *args:
    @{{python}} tools/session/morning "$@"

# Claude Code token use per session, by seat and workspace; chat only, writes nothing (args: --source cli|desktop|both, --date YYYY-MM-DD, --days N, --session ID_PREFIX, --summary-line)
tokens *args:
    @{{python}} tools/session/tokens "$@"

# Today's fixed time slots per session, so a restarted session sets its reminders again; writes nothing (args: --seat team|pro|all, --date YYYY-MM-DD, --cron, --due, --schedule PATH)
slots *args:
    @{{python}} tools/session/slots "$@"

# The only way to write the day's list: append one line to a block, time from the clock, under a file lock (args: [--create] [--file PATH] pro|team|decisions "text")
day +args:
    @{{python}} tools/session/daylist "$@"

# Zip each skill into dist/skills/<name>.zip for upload to Claude (args: skill names, default all)
skills-zip *args:
    {{python}} tools/skills/pack "$@"

# Build a CV PDF from private/vault/profile/profile.yaml into private/vault/out (args: variant, e.g. ai-platform)
cv variant *args:
    @{{python}} tools/cv/cv build "$@"

# Check the profile facts and list every number with its fact id (args: --variant NAME)
cv-check *args:
    @{{python}} tools/cv/cv check && {{python}} tools/cv/cv audit "$@"

# Weekly review draft
review:
    @echo "[P1] not built yet"

# Unit tests of hooks and tools (a missing test folder fails, as in CI)
test: _at-root _tempdir
    #!/usr/bin/env bash
    set -uo pipefail
    failed=()
    for d in {{test_dirs}}; do
      if [ ! -d "$d" ]; then echo "test: $d not found" >&2; failed+=("$d (missing)"); continue; fi
      echo "test: $d"
      "{{python}}" -m unittest discover -s "$d" -p 'test_*.py' || failed+=("$d")
    done
    if [ ${#failed[@]} -gt 0 ]; then echo "test: FAILED in ${failed[*]}" >&2; exit 1; fi
    echo "test: ok"

# Fail if anything under the child-repo or scratch folders is tracked
tracked-children: _tempdir
    #!/usr/bin/env bash
    set -euo pipefail
    out="$(git ls-files -- meta private projects .tmp-session import skill docs/BOOTSTRAP-PROMPT.md)"
    if [ -n "$out" ]; then
      echo "tracked-children: these paths must not be tracked in the root repo:" >&2
      echo "$out" >&2
      exit 1
    fi
    echo "tracked-children: ok"

# Lint GitHub workflows (skipped when there are none)
actionlint: _tempdir
    #!/usr/bin/env bash
    set -euo pipefail
    if [ -d .github/workflows ]; then actionlint; echo "actionlint: ok"; else echo "actionlint: no .github/workflows, skipped"; fi

# Secret scan of the git history
gitleaks:
    gitleaks git --redact --no-banner -v .

# Denylist scan of tracked files (prints file:line only; skipped when the local denylist is absent)
denylist:
    @{{python}} tools/ws/denylist-scan

# Before a commit: gitleaks and the denylist on staged content only
precommit-scan:
    gitleaks git --pre-commit --staged --redact --no-banner .
    @{{python}} tools/ws/denylist-scan --staged

# Lint the lesson logs: a lesson seen twice needs a machine guard (args: --quiet)
lessons-check *args:
    @{{python}} tools/lessons/check "$@"

# Everything CI runs (refuses to run from a child repo: just would find this justfile and check the root instead)
ci: _at-root test tracked-children actionlint gitleaks denylist (lessons-check "--quiet")

# Refuse when the shell is not in this repo (the workspace root or one of its worktrees). A child repo
# without its own justfile would otherwise run the root recipe on the root (plain recipe: needs no temp file)
[private]
_at-root:
    @top="$(git -C "{{invocation_directory()}}" rev-parse --show-toplevel 2>/dev/null || true)"; here="$(cd "{{justfile_directory()}}" && pwd -P)"; if [ -z "$top" ] || [ "$(cd "$top" && pwd -P)" != "$here" ]; then echo "just: run this from the workspace root or one of its worktrees ($here), not from {{invocation_directory()}}. A child repo runs its own checks with its own justfile." >&2; exit 1; fi

# Create the folder named by `set tempdir` (plain recipe: needs no temp file)
[private]
_tempdir:
    @mkdir -p .tmp-session/just
