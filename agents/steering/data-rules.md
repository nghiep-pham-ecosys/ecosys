# Data rules

## Data classes (spec §10.1)

| Class | Examples | Lives in |
|---|---|---|
| `public` | code, docs, posts, public-safe lessons | any repo |
| `private` | applications, salaries, plans, notes, reviews | `private/ops`, `private/vault` |
| `pii:contact` | other people's names, e-mails, phones | `private/ops`, `private/vault` (sops-encrypted `[P1]`) |
| `secret` | credentials, ID, financial and health documents | password manager only; never a repo or agent workspace |

## Public-safe rule (MUST, spec §10.2)

Public repos (`ecosys`, `.github`, `lab-to-prod`, public projects) never contain:

- employer names from the job search, recruiter names, salaries or application outcomes;
- contact details of anyone;
- internal names of current or past employers or clients;
- account ids, issue keys or code from the day job;
- claude.ai links.

How to write around this: `docs/standards/public-safe-writing.md`.

**Enforcement.** A local denylist at `~/.config/nghiep-pham-ecosys/denylist.txt` (never committed, chmod 600) feeds the pre-push hook, the hook `public-safe-guard` (it also reads the body, notes and message files of gh and git commands) and `tools/ship/merge` (the live title and body of a public PR, on both reads). The pre-push hook is shared: `just ws-sync` installs `tools/ws/hooks/pre-push` in every workspace repo. On each push it runs `tools/ws/denylist-scan` on the files and messages of the pushed commits (public repos only), gitleaks on the pushed range, and a check that every pushed commit has a GitHub noreply author and committer e-mail. A push to a public repo stops when the denylist is missing, empty or unreadable, or gitleaks is missing; the merge tool refuses a public PR without a usable denylist. `just ws-status` flags a repo without the hook and a missing denylist. Public CI does not check for the terms: it runs gitleaks, and only `lab-to-prod` also checks its posts against a hashed list. Agents never read or print the denylist (hook `secret-path-guard`).

Never list the names you want to hide in a public file. A public file that lists them defeats its purpose.

## Day-job boundary (MUST, spec §10.3)

- Copied: ways of working only (rituals, lesson format, ship rules, folder pattern, ADR template).
- Never copied: employer or client code, data, prompts, schemas, account ids, issue keys, internal names, screenshots. The same applies to teaching or other client work.
- The day job shows up only as the weekly `work-block` item and as public-safe achievement text in `vault`.
- Exception (Nghiep, 2026-11-22): the main session reads the day-job trackers read-only (hook `mail-guard`) for a
  progress summary in its chat (`skills/daily-start`). Nothing from that read is written anywhere.
- Exception (Nghiep, 2026-12-21): `just tokens` reads only the token counts of other local Claude Code projects and
  shows them in the session chat; it never reads their messages and nothing from it is written anywhere.
- Exception (Nghiep, 2026-12-27): the Pro session may ask the day-job session for capability-level facts and follow its
  progress. Usable facts may be kept in `private/ops` or `private/vault`, only for Nghiep's CV, forms and interviews; never
  in a public repo. The "Never copied" list above still holds (`docs/runbooks/main-session.md`, "Day job").
- Exception (Nghiep, 2026-12-27): screenshots of an approval step that the Pro session ran for him go back to the day-job
  session only; none is kept in this workspace (same section).

## Where data goes

| You have | Put it in |
|---|---|
| a new application or a stage change | `private/ops/jobs/applications.yaml` |
| a course deadline or voucher expiry | `private/ops/learn/deadlines.yaml` |
| a personal task (application, money, health) | an issue in `ops` |
| a public-safe task | an issue in the repo it belongs to |
| a personal lesson | `private/ops/lessons.md` |
| a public-safe lesson | `skills/lessons/lessons.md` |
| a credential | the password manager, nothing else |

## LLM use

- LLM work runs inside Claude subscriptions. No paid API (P5).
- A free LLM tier MAY be used only on public or synthetic data. Free tiers may train on inputs.
- Test fixtures are synthetic. Never paste real application data into a test.

## Private to public

Before a repo goes from private to public: a full-history gitleaks scan, a denylist scan of every commit, and an ADR note. The visibility change needs Nghiep's yes (ADR 0003).
