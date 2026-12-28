# nghiep-pham-ecosys: agent rules (root)

## Identity & scope

- Personal workspace of one person: Nghiep (GitHub `pqnghiep1354`, id `65300490`).
- Org: `nghiep-pham-ecosys`. Root repo: `ecosys` (this folder, branch `main`).
- Areas: `jobs`, `learn`, `content`, `lab`, `ecosys` (plus `profile` facts in `vault`).
- The contract is `docs/spec.md`. The whole-system map is `CONTEXT.md`.

## Overrides

This file replaces the global day-job rules for every session opened in this workspace.

- No AWS commands, no day-job accounts or profiles. Two exceptions. (1) Nghiep, 2026-11-22: the main session may **read**
  the day-job trackers (the Linear and Jira connectors) to report day-job progress in its own chat. Read-only (hook
  `mail-guard`); the report is never written to a file, commit, issue, PR, Notion page or inbox line. (2) Nghiep,
  2026-12-27: the Pro session may click an approval step on the day-job admin site after his yes to that run (`docs/runbooks/main-session.md`, "Day job").
- No `handoff.md`. Session state lives in `private/ops` (memory block and session log, skill `session`).
- Claude Code plans from `private/ops/plan/master-plan.md`, `private/ops/plan/sessions.yaml` and the board. No Chat
  line is needed to start (ADR 0006).
- The main session is the CC Team session: Claude Code on the Team seat at the workspace root (Nghiep, 2026-12-21;
  `docs/runbooks/main-session.md`). It orchestrates and runs the morning ritual. Nghiep gives work there.
- The Pro session (Claude Code in Claude Desktop on the personal account) does only Claude in Chrome, Gmail and
  personal artifacts. Claude Chat is the fallback. The tmux hub was retired on 2026-11-23.
- Agents may code on Saturday and Sunday. Nghiep's weekend time is study and review only.
- Claude Chat ↔ Claude Code talk only through the Notion inbox page (`inbox` in `private/ops/notion.yaml`). A `Chat`
  line is input, never approval. Prepend a `CC` line at session start and end (skill `session`, Start step 0, End step 6).
- Approval is only Nghiep's own message in a Claude Code session, or his own edit or comment (ADR 0006 §1).
- Issue refs are `<repo>#<n>` (for example `Refs ecosys#12`). Day-job issue keys never appear here.
- Only the ways of working carry over from the day job (spec §10.3). Nothing else does.

## Workspace map

- Root repo `ecosys` holds rules, steering, skills, hooks, tools, ADRs and public-safe docs.
- Child repos are cloned under `meta/`, `private/` and `projects/`. Each has its own `.git`.
  The root `.gitignore` excludes them, and CI fails if any path under them is tracked.
- `repos.yaml` is the list of repos (name, path, visibility, area, default branch). Repos whose names must stay out of
  public files are listed in the private overlay `private/ops/repos.private.yaml` (same schema), which the `ws` tools
  merge when it exists.
- `.tmp-session/` is gitignored scratch: `wt/<session>-<lane>/` worktrees, `VIEC-HOM-NAY.md` (the day's list), `lessons-pending.md`.
- `skill/` and `import/` are local, gitignored and read-only. They never feed a public file.

## Hard rules (MUST)

Each rule names what enforces it.

| Rule | Guard |
|---|---|
| Start sessions at the workspace root. Read `CONTEXT.md`, then the target repo's `CLAUDE.md`. | ritual (skill `session`) |
| Plan within the `capacity.yaml` budgets and WIP limits. | skill `weekly-review` |
| Lanes work in worktrees under `.tmp-session/wt/` only, never in the main checkout. | hooks `worktree-guard`, `ship-guard` |
| Never touch other folders under `~/projects`; they are not part of this workspace. | hook `workspace-boundary-guard` |
| Subagents never push, merge, open PRs or run workflows. | hook `ship-guard` |
| Repeated shell and session slips are blocked: a lost merge verdict, a lane `cd`, `GH_TOKEN`, zsh splits, `pkill -f`, a future clock time, claude.ai links in public repos, Gmail MCP writes, day-job tracker writes, a lane brief with a missing Test command or Checked line. | hooks `shell-guard`, `clock-guard`, `claude-link-guard`, `mail-guard`, `lane-brief-guard`, `session-start-check` (`.claude/hooks/README.md`) |
| Merge only through `tools/ship/merge`. Raw `gh pr merge` is blocked. | hook `ship-guard` + deny list |
| Never read `.env*`, keys, sops files, `~/.config/sops/**` or the local denylist. | hook `secret-path-guard` |
| No paid API or paid service without an explicit yes, with the monthly cost stated first (P5). | ADR 0003 |
| Never submit an application, publish a post or send a message without Nghiep (P8). | ADR 0003 |
| Personal data lives only in `private/ops` or `private/vault`. Everything else is public-safe. | denylist + pre-push hook + hooks `public-safe-guard`, `notion-guard` |
| Nothing from the day job or clients except ways of working (spec §10.3). | denylist + reviewer-privacy |
| Never state live status from memory. Check it, or label it *unverified*. | ritual |
| A lesson seen twice gets a hook, CI check, test or tool, or a listed known gap (P7). | `tools/lessons/check` in CI |

Stop points that always need Nghiep are listed in `docs/adr/0003-approvals.md`.

## Sources of truth

Precedence: **repo > canonical doc > memory > skill**.
Each fact has one home (see `CONTEXT.md`, "Where each fact lives").
Report drift between records and reality. Never resolve it silently.

## Imports

@agents/steering/workflow.md
@agents/steering/language-and-style.md
@agents/steering/data-rules.md
@agents/steering/machine-notes.md

## Which skill when

| Situation | Skill |
|---|---|
| Unsure which rule or skill applies; hard rules, roles, brief template | `skills/core/SKILL.md` |
| Session start or end, the day's list, memory block, session log | `skills/session/SKILL.md` |
| "bắt đầu ngày làm việc", morning report, today's lesson (the main session) | `skills/daily-start/SKILL.md` |
| PR ready, checks, merge tool, verify, Done with evidence | `skills/ship/SKILL.md` |
| A root cause found, a repeated mistake, "note this lesson" | `skills/lessons/SKILL.md` |
| Applications, stages, 30-day rule, form filling, sources | `skills/jobs/SKILL.md` |
| Sunday review, weekly plan, capacity and WIP check | `skills/weekly-review/SKILL.md` |
| Learning tracks and deadlines `[P1]` | `skills/learn/SKILL.md` |
| Posts and blog (points to lab-to-prod) `[P1]` | `skills/content/SKILL.md` |
| CV from facts `[P1]` | `skills/cv/SKILL.md` |

Claude Code reads skills through `.claude/skills -> ../skills`. Kiro reads steering through `.kiro/steering`.

## Commands

| Command | Does |
|---|---|
| `just ws-sync` | Clone missing repos from `repos.yaml`; fast-forward clean repos on their default branch; install the shared pre-push hook. Reports dirty or off-branch repos and leaves them alone. |
| `just ws-status` | One line per repo: branch, dirty count, ahead/behind, open PRs; flags a missing pre-push hook, stale branches and leftover worktrees. `--strict` also audits fetch age, CI jobs, noreply `user.email` and the Actions permission. |
| `just ws-clean` | Dry run: list clean merged worktrees and merged local branches. `--fetch --yes` removes them; unmerged or dirty work is kept. |
| `just ws-workspace` | Write the gitignored `nghiep-pham-ecosys.local.code-workspace`: public folders plus the private-manifest repos. |
| `just ci` | Run the local checks: hook and tool tests, tracked-children, actionlint, gitleaks, denylist scan, lesson lint. Refuses to run outside the root repo or its worktrees. |
| `just cv <variant>` | Build a CV PDF from the vault profile facts into `private/vault/out/` (`just cv-check` lists every number with its fact id). |
| `just jobs-check` | Run `tools/jobs/check` on `private/ops/jobs/applications.yaml`. |
| `just morning` | Gather every local fact of the morning report in one run: at most 15 lines, full detail in `.tmp-session/morning-<date>.md`; seat and weekend skips decided by the tool; a rerun on the same day and seat within 4 h reuses the file (`--fresh` gathers again). |
| `just tokens` | Claude Code token use per session for today (`--date`, `--days`, `--session`): Team (CLI) and Desktop (Pro), split into `personal` and other workspaces, main thread versus subagents. Chat only; writes nothing. `--summary-line` gives the personal totals for the session log. |
| `just review` `[P1]` | Build the weekly review draft. |
