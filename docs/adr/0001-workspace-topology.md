# ADR 0001: Workspace topology

- **Status:** Accepted
- **Date:** 2026-11-12

## Context

Personal work is spread over many repos, docs and tools. Several repos already exist, each with its own history and CI (`lab-to-prod` and others). Some data must stay private (job search, plans, profile facts); some repos are public.

Draft v0.2 of the spec proposed one public monorepo. Nghiep already works every day in a multi-repo workspace: one root repo for rules and docs, with child repos cloned under it.

## Decision

Use a multi-repo workspace in one GitHub org, `nghiep-pham-ecosys`.

- The root repo `ecosys` (public) is the workspace folder. It holds rules, steering, skills, hooks, tools, ADRs and `repos.yaml`.
- Child repos are cloned under it, each with its own `.git`:
  - `meta/` for org-level repos (`.github`, later `tmpl-project`);
  - `private/` for `ops` and `vault`;
  - `projects/` for project repos.
- The root `.gitignore` excludes `meta/`, `private/`, `projects/`, `.tmp-session/`, `import/` and `.env*`. CI fails if any path under the child folders is tracked.
- `repos.yaml` lists every repo. `tools/ws/sync` and `tools/ws/status` work from it.
- Existing personal repos move into the org by transfer (history, issues and PRs kept). Nghiep approves each transfer.
- Sessions start at the root, so the root `CLAUDE.md` applies everywhere. Each child repo has a short `CLAUDE.md` that points back to the root.

## Consequences

- Each repo keeps its own history, CI and visibility. Public and private data split cleanly by repo.
- Habits and tools from the day-job workspace carry over without change.
- Cross-repo changes need one PR per repo. Shared code has to be copied for now.
- `ws-sync` and `ws-status` are needed to keep many clones in step.
- Transferred repos change URLs. GitHub redirects them, but remotes and Pages config are updated by hand.

## Revisit when

Two repos need to share code and copying it becomes a chore. Then add a `packages` repo or merge just those two.

## Note 2026-11-25: two course repos go public

- `claude-for-everyone-vi` and `physic-ai-for-everyone` went from private to public on Nghiep's yes (session S15).
- Checks before the switch: gitleaks over the full history, a denylist scan of every blob in the history, and a
  reviewer-privacy pass. They found a personal e-mail in commit metadata and in a few files, private tracker ids, and
  one old blob with a banned term.
- Fix: the files were corrected, then `git filter-repo` rewrote the history (e-mail to the GitHub noreply address,
  ids redacted, the old blob replaced). Both scans were clean on the rewritten history.
- A force-push does not purge old commits, because pull-request refs keep them reachable. So each old repo was renamed
  to `<name>-archive` and stays private, and a new public repo with the original name received the rewritten history.
  Old issues and pull requests stay in the archive. The `main-protection` ruleset and squash-only merges were set on
  the new repos.
- Consequence: a hosting project linked to the old repo (for example the docs site of `physic-ai-for-everyone`) must
  be relinked to the new repo by hand.

## Note 2026-12-06: `ple-harness` goes public

- `ple-harness` went from private to public on Nghiep's yes (session S25), after the Kaggle entry was submitted. The
  competition requires the repo to be public at close.
- Checks before the switch, on a fresh mirror clone of all 33 refs (66 commits, pull-request refs included): gitleaks
  found only the 6 approved fingerprints of benchmark-sandbox dumps in the entry commit (allowlisted one by one in the
  repo's `.gitleaksignore`); the denylist scan found nothing in blobs, paths, messages, the tag, ref names or PR and
  issue text; the privacy read found no account ids, private paths, day-job names or contacts.
- Accepted as is (low): docs and a few PR and issue texts mention GCP free-credit balances, caps and spend in VND,
  without any ids.
- No history rewrite was needed, so the repo keeps its name and history.
