# CONTEXT: whole-system map

One page that says what exists and where each fact lives. The contract is `docs/spec.md`.
If this page and a repo disagree, the repo wins (precedence: repo > canonical doc > memory > skill).

## Areas

| Area | What | Source of truth | Phase |
|---|---|---|---|
| `jobs` | search, applications, follow-ups, interview prep | `private/ops/jobs/applications.yaml` | P0 |
| `learn` | courses, exams, study tracks | `private/ops/learn/deadlines.yaml`, `private/ops/learn/tracks/*.md` | P0 deadlines, P1 tracks |
| `content` | posts and blog | `projects/lab-to-prod` | running |
| `lab` | experiments and side projects | each project repo under `projects/` | running |
| `ecosys` | this workspace: rules, tools, CI | root repo `ecosys` | P0 |
| `profile` | facts about Nghiep, CV source | `private/vault/profile/profile.yaml` | P1 |
| `work` | day job | not here: one weekly `work-block` item on the board | — |

Weekly hours and WIP limits per area: `private/ops/plan/capacity.yaml`.

## Repos

Org `nghiep-pham-ecosys`. Every repo uses default branch `main`. The machine-readable list is `repos.yaml`. Private
repos whose names must stay out of public files are listed only in `private/ops/repos.private.yaml`; the `ws` tools
merge it, and `just ws-workspace` writes a gitignored local VS Code workspace that includes them.

| Repo | Visibility | Local path | Area | Purpose |
|---|---|---|---|---|
| `ecosys` | public | `.` | ecosys | root repo: rules, steering, skills, hooks, tools, ADRs |
| `.github` | public | `meta/.github` | ecosys | org profile, issue and PR templates, reusable workflows |
| `tmpl-project` | public | `meta/tmpl-project` | ecosys | Copier template every new project repo is generated from (ADR 0005) |
| `ops` | private | `private/ops` | ecosys | job pipeline, plans, capacity, deadlines, session logs, memory, private lessons |
| `vault` | private | `private/vault` | profile | profile facts, stories, drafts, research notes |
| `lab-to-prod` | public | `projects/lab-to-prod` | content | content lab: calendar, posts, blog, render and publish workflows |
| `claude-for-everyone-vi` | private | `projects/claude-for-everyone-vi` | learn | learning material project |
| `physic-ai-for-everyone` | private | `projects/physic-ai-for-everyone` | lab | Physical AI side project |
| `nghiep-motion-studio` | public | `projects/nghiep-motion-studio` | lab | motion studio side project |
| `process-sim-lab` | public | `projects/process-sim-lab` | lab | chemical process and equipment simulation with an agent interface |
| `d2l-notes` | private | `projects/d2l-notes` | learn | Dive into Deep Learning study notes and executed code, English and Vietnamese |
| `ple-harness` | private | `projects/ple-harness` | lab | agent harness for the Kaggle PLE engineering benchmark |
| `hcmc-aqi-mlops` | public | `projects/hcmc-aqi-mlops` | lab | MLOps learning project: PM2.5 forecast for Ho Chi Minh City with Airflow, MLflow, FastAPI and Grafana |
| `ai-engineering-lab` | public | `projects/ai-engineering-lab` | lab | small, tested LLM systems with climate, materials and chemistry data (ADR 0004, ADR 0005) |
| `commerce-connector` | public | `projects/commerce-connector` | lab | multi-tenant connector: orders and stock from online shops into one common model |

Not part of this workspace: other folders under `~/projects`, forks of third-party repos, and anything owned by an employer or client.

## Runners

| Runner | Runs | Limits |
|---|---|---|
| Claude Code sessions | drive the work: all project code and posts, the deadline and 30-day checks at session start, the Sunday review with Nghiep | Claude plan limits; sessions per week in `private/ops/plan/sessions.yaml` |
| Claude Chat | secretary: daily and weekly reports from the inbox and `ops` files; job search and forms with Nghiep | plan limits; no project code, no posts, never approval (ADR 0006) |
| Claude cloud routines | at most two repo routines, one small PR per run, never merge (ADR 0006 §3) | Nghiep's personal claude.ai account; each task is listed in `private/ops/automations.md` |
| GitHub Actions in `ops` (private) | deterministic jobs: capacity check `[P1]`; a scheduled deadline and 30-day scan is a 2027-Q1 option after a yes | private-repo minutes *(verify)*; at most daily |
| GitHub Actions in public repos | CI, lab-to-prod validate, render, publish | logs are public: no private data |
| `just` + `tools/` locally | `ws-sync` (installs the shared pre-push hook), `ws-status`, `ws-clean`, `ci`, `jobs-check` | no LLM |

There is no daily digest (ADR 0006): session start runs the checks and Claude Chat reports to Nghiep. LLM work runs
inside Claude subscriptions only (no paid API).

## Data homes

| Data class | Lives in | Never in |
|---|---|---|
| `public` | public repos (`ecosys`, `.github`, `lab-to-prod`, public projects) | — |
| `private` (applications, salaries, plans, notes) | `private/ops`, `private/vault` | public repos, public CI logs |
| `pii:contact` (other people's details) | `private/ops`, `private/vault` (sops-encrypted `[P1]`) | public repos |
| `secret` (credentials, ID, financial, health documents) | password manager only | any repo or agent workspace |

Rules: `agents/steering/data-rules.md`. Writing guide: `docs/standards/public-safe-writing.md`.

## Where each fact lives

| Fact | Home |
|---|---|
| Agent rules | `CLAUDE.md` + `agents/steering/*.md` |
| Flows (session, ship, lessons, jobs, review) | `skills/<name>/SKILL.md` |
| Decisions | `docs/adr/` |
| Repo list | `repos.yaml` |
| Toolchain versions | `.mise.toml` |
| Org settings and how they were set | `docs/runbooks/org-setup.md` |
| Applications and their stages | `private/ops/jobs/applications.yaml` |
| Learning deadlines | `private/ops/learn/deadlines.yaml` |
| Weekly budget and WIP limits | `private/ops/plan/capacity.yaml` |
| Plan for the coming weeks, decisions and dates | `private/ops/plan/master-plan.md` |
| Claude Code session schedule (agent sessions per week) | `private/ops/plan/sessions.yaml` |
| Board snapshot for Claude Chat | `private/ops/plan/board.md` (`just board-export`, written at session end) |
| Scheduled tasks | `private/ops/automations.md` |
| Session history and memory | `private/ops/sessions/`, `private/ops/memory.md` |
| Lessons (public-safe) | `skills/lessons/lessons.md`; guarded and retired ones in `skills/lessons/guards.md` |
| Lessons (personal) | `private/ops/lessons.md` |
| Names that must never appear in public | `private/ops/boundaries.md` + local denylist |
| Board items and their status | org GitHub Project "Ecosys board" (private) |
| Post calendar and drafts | `projects/lab-to-prod` |
| YouTube video cycle and channel copy routine | `docs/runbooks/youtube-channel.md` |
| Merged project work that posts may cite (work ledger) | `projects/lab-to-prod/content/work.yaml` |
| Profile facts `[P1]` | `private/vault/profile/profile.yaml` |
| Research and reading notes, content ideas, messages between Claude Code and Claude Chat | Notion workspace (private; ids in `private/ops/notion.yaml`) |
| Dashboard and project overview in Notion | a mirror of the rows above, written at session end (skill `session`); edit the source, not the mirror |
| Nghiep's calendar time blocks | Google Calendar; area mapping in `private/ops/plan/routine.yaml` |
