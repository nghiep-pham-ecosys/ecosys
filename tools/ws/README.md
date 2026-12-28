# Workspace tools (`tools/ws`)

Python 3.12, stdlib + PyYAML. Every tool reads `repos.yaml` plus the private overlay
`private/ops/repos.private.yaml` when it exists. Tests: `tools/ws/tests` (synthetic git repos in temp dirs).

| Recipe | Tool | Does |
|---|---|---|
| `just ws-sync` | `sync` | Clone missing repos, fast-forward clean ones, install the shared pre-push hook |
| `just ws-status` | `status` | One line per repo, then the stale branches and leftover worktrees; `--ci` adds the last run on main; `--strict` audits the setup |
| `just ws-clean` | `clean` | Remove clean merged worktrees and merged local branches (dry run unless `--yes`) |
| `just ws-workspace` | `workspace` | Write the local VS Code workspace with the private-manifest repos |
| `just automations-check` | `automations-check` | Fail when a scheduled workflow (`on.schedule`) of a cloned repo has no row in `private/ops/automations.md` (exit 1; exit 2 when the file is missing). A row must name the repo and the workflow file or its `name:` (`_automations.py`); rows under a "Retired" heading do not count. session-start-check runs it as a warning |
| `just denylist` | `denylist-scan` | Denylist scan of tracked files (locations only, never the terms) |

## Shared pre-push hook

`ws-sync` installs it in every repo it manages. Run `ws-sync` from the root checkout, not from a lane worktree: the
shims point at the tools of the checkout that installs them.

- Where: `<git common dir>/ws-hooks/`, with `core.hooksPath` set to that absolute path. Every worktree of the repo
  uses it. The work tree is not touched.
- Chain: the hooks that were active before keep running. That is `core.hooksPath` if it was set, else a tracked
  `.githooks/` folder, else `.git/hooks`. An existing `pre-push` runs after the shared scan with the same arguments and
  input. Other hooks of the chain get pass-through shims. Run `ws-sync` again after a repo adds a new hook.
- On each push, for the commits the push adds to the remote (`tools/ws/hooks/pre-push`, logic in `_prepush.py`):
  1. every author and committer e-mail is a GitHub noreply address (or `noreply@github.com`). The address is not
     printed;
  2. gitleaks on the pushed range. When gitleaks is not installed or does not run, a public repo refuses the push; a
     private repo skips the scan with an install hint (`~/.local/bin/mise install` in the root) and the other checks
     still run;
  3. public repos only: `denylist-scan --rev <sha>` on the files each commit changed, read at that commit, and on its
     message. A term added and removed inside the push is still caught. The scanner reads the denylist itself and
     prints `sha:path:line` only. A missing, empty or unreadable denylist refuses the push, also with `CI=true`
     (ecosys#239). `denylist-scan` run by hand or by `just ci` still skips without the list, so a clone without it can
     run the checks. `WS_DENYLIST` names another file (tests).
- Any failure refuses the push. A missing shared scan (the root moved) refuses too: run `just ws-sync`.
- Commits already on any remote-tracking ref are not checked again (they were checked when first pushed).
- Allowed e-mails: `<id>+<login>@users.noreply.github.com`, `noreply@github.com` (commits made on github.com) and
  `noreply@anthropic.com` (routine and agent commits).
- Root: the shims point at the main worktree of the checkout that runs `ws-sync`, never at a lane worktree. The install
  refuses when that root has no `tools/ws/hooks/pre-push` yet. A chain that was `.git/hooks` moves to a tracked
  `.githooks/` once the repo adds one (`ws-status` shows the hook as stale until `ws-sync` runs).
- Undo in one repo: `git -C <repo> config core.hooksPath .githooks` if the repo has a tracked `.githooks/`, otherwise
  `git -C <repo> config --unset core.hooksPath`; then delete `<git common dir>/ws-hooks/`. `ws-sync` installs it again.
- `ws-status` prints a `denylist:` line under the table when the local denylist is missing, empty or unreadable and the
  manifest has a public repo.
- `ws-status` notes `no pre-push hook` or `pre-push hook stale` (the visibility, the root or the chain changed).

## Stale branches and worktrees

`ws-status` lists, per repo:

- **merged** local branches: pushed and already in `origin/<default>`, squash-merged (the verbatim patch id of the
  branch's whole diff equals a commit C on `origin/<default>`, and the changed files are identical in C and at the
  tip, so a later whitespace-only commit is not "merged"), or the tip of a PR merged into the default branch (gh);
- **gone** local branches: the upstream was deleted but no merge is proven. They are reported, never deleted;
- worktrees under `.tmp-session/wt/` and `.claude/worktrees/` (merged or not, clean or dirty), and folders there that
  no repo lists as a worktree.

A branch made from `origin/<default>` with no commits of its own (a fresh lane) is not stale. Branches that match
`git config --get-all ws.keepBranch` (glob, set per repo, for example `publish-*`) are skipped.

`ws-clean`:

```
just ws-clean --fetch          # dry run: what would go, and what is kept and why
just ws-clean --fetch --yes    # remove it
```

It removes a worktree only when it is clean, not locked, not the one the shell runs in, and its branch is merged.
`git worktree remove` also deletes the ignored files of a clean worktree (renders, venvs, caches). So ws-clean keeps
a worktree whose ignored files add up to more than 50 MB and says so; move or delete them, then run it again. It
deletes a branch only when it is merged, is not checked out in a worktree that stays, and its tip has not moved since
the check. It prunes worktrees whose folder is gone. `--fetch` runs `git fetch --prune origin` first, so deleted
remote branches show as gone. `--no-gh` skips the merged-PR lookup.

## `ws-status --ci`

`just ws-status --ci` adds a `CI` column after `PRS`: the last workflow run on each repo's default branch, so session
start reads every repo's CI from one command. One `gh run list --repo <org>/<repo> --branch <default> -L 1 --json
conclusion,status,createdAt,workflowName` per repo, 8 at a time, each with a 30 s timeout and without `GH_TOKEN` and
`GITHUB_TOKEN` in its environment (the gh login answers).

| Cell | Means |
|---|---|
| `success 3h (ci)` | the run's conclusion (`success`, `failure`, `cancelled`, ...), its age (`m`, `h` up to 47 h, then `d`) and workflow |
| `running 5m (ci)` | the run is queued or in progress |
| `none` | the branch has no runs |
| `?` | gh is missing, failed, timed out or returned something else |
| `-` | `--no-gh` |

Without `--ci` the table is unchanged. The column shows the last run of any workflow; a red run of one workflow can
hide behind a later green run of another, so check `gh run list --status failure` when a repo had several workflows.

Until 2027-01-01 `ops` and `vault` run CI on pull requests only (the Free-plan Actions quota), so their cell shows an
old run. Check their `main` with the local step in skill `ship` §4.

## `ws-status --strict`

Failures (exit 1): a repo missing, dirty, off its default branch, without commits or origin, upstream gone; CI
workflows without a job for each of the repo's `required_checks` (default `ci-result` and `pr-title`; `ops` and `vault`
list only `ci-result`, whose job also checks the PR title); `user.email` not a GitHub noreply
address; the shared pre-push hook missing or stale; no usable local denylist (see above); GitHub Actions disabled for the repo (`gh api
repos/<org>/<repo>/actions/permissions`).

Warnings (exit 0): last fetch more than 24 h ago, no CI workflow at all, the Actions check skipped (`--no-gh` or no
gh) or unknown, leftover worktrees or stale branches.

## `just ci` at the root only

`just ci` and `just test` refuse to run unless the shell is inside the root repo or one of its worktrees. In a child
repo without its own justfile, `just` would otherwise find the root justfile and check the root instead.
