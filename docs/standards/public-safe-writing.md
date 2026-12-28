# Standard: public-safe writing

Applies to every public repo (`ecosys`, `.github`, `lab-to-prod`, public projects): files, commits, branch names, PR titles and bodies, issues, CI logs and release notes. The rule is in `agents/steering/data-rules.md`; this page says how to write so you follow it.

## Never in public

- Employer names from the job search, recruiter names, salaries, offers, application outcomes.
- Names, e-mails, phones or handles of other people (unless they are public authors you cite).
- Internal names of a current or past employer or client: company, product, app, repo, org, domain, server, team.
- Day-job account ids, issue keys, schemas, prompts, code, screenshots or logs.
- claude.ai links. Private repo paths that reveal private content.
- Secrets of any kind. A secret that was pushed is revoked first, then removed.

## Write it this way instead

| Instead of | Write |
|---|---|
| the employer's name | "the day job", "a client" |
| the employer's product name | a generic role: "an internal web app", "a data pipeline" |
| an application with a company name | nothing public; the item lives in `ops` |
| a real number from an employer | a public-safe range, or the fact id in `vault` `[P1]` |
| a real person in an example | `Example Co`, `Acme`, `Alex Doe`, `alex@example.com` |
| a day-job issue key | the public repo ref `<repo>#<n>`, or nothing |

Examples in tests and docs use synthetic data only (`example.com`, `Example Co`, `Acme`).

## Do not list what you hide

A public file must not list the names it is meant to block. Lesson from lab-to-prod PR #1: a banned-terms file in plaintext published every term it was meant to hide.

- Keep the terms in the local denylist `~/.config/nghiep-pham-ecosys/denylist.txt` and in `private/ops/boundaries.md`.
- Public CI does not check for the terms. It runs gitleaks; only `lab-to-prod` also checks its posts against a list of hashes. The denylist checks below run on this machine.
- Tests of the checker use synthetic terms.

## Checks before a push and a merge

1. `gitleaks` on the pushed commits (the shared pre-push hook) and on the whole history (CI).
2. Denylist scan of the pushed commits and their messages (the shared pre-push hook `tools/ws/hooks/pre-push`, installed by `just ws-sync`). The hook `public-safe-guard` already blocks a denylisted term that an agent writes into a file, commit, PR or issue of a public repo, also from a body, notes or message file. It blocks such a file that it cannot read.
   - No usable denylist (missing, empty, unreadable) or no gitleaks → the push to a public repo is refused. Nghiep restores the denylist; an agent never writes or reads it. `~/.local/bin/mise install` brings gitleaks back. `just ws-status` shows a missing denylist.
3. Read the diff once with the question "would this be fine on a stranger's screen?".
4. `tools/ship/merge` reads the live title and body of a public PR twice and refuses a denylisted term. The refusal names the title or the line numbers of the body, never the term. Fix it with `gh pr edit`; GitHub keeps the old text in the edit history of the PR, so tell Nghiep.
5. Text of issues, comments and release notes has no second check after the hook: read it before it is sent.
6. A PR that touches `profile` text, posts or project READMEs gets a reviewer-privacy pass.

## When something slips

1. Stop. Do not push more.
2. If it is a secret: revoke it now.
3. Tell Nghiep. History rewrites and force-pushes need his yes (ADR 0003).
4. Write a lesson with a Guard, so the same slip is blocked next time.

## Private to public

A repo goes public only after a full-history gitleaks scan, a denylist scan of every commit, an ADR note and Nghiep's yes.
