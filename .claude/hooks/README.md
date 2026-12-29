# Guard hooks

PreToolUse hooks from spec §9.7. Each reads one JSON payload on stdin, exits 2 with a reason
on stderr to block, and exits 0 to allow. The five guards in the first rows fail closed on bad input
or a crash (workspace-boundary-guard fails open on a crash), and four of them (`ship-guard`, `worktree-guard`,
`secret-path-guard`, `public-safe-guard`) also when they cannot start (see [When a guard cannot start](#when-a-guard-cannot-start)).
The working-rule hooks below them
(see [Working-rule hooks](#working-rule-hooks)) block bad input but fail open on a crash, with a note
on stderr, because they guard habits from the lesson log, not secrets. One part differs: the tracker rule of
mail-guard fails closed.

These hooks are **guardrails against agent mistakes, not a sandbox**. They read the command
text before the shell runs it; they never run it. See [Limits](#limits) for what that cannot
see and which controls catch it instead.

| Hook | Tools | Blocks |
|---|---|---|
| `ship-guard.py` | Bash, Write, Edit, MultiEdit, NotebookEdit | subagents: writes in the main checkout and its child repos (see [Lane writes](#lane-writes)); lanes: push in every form, `reset --hard`, `clean -f`, skipped hooks, git aliases, includes and injected git config, writes to git config and hooks, the merge tool, gh writes, computed command names and git subcommands, `xargs git/gh/sops/age`, unreadable text piped into a shell; everyone: `gh pr merge`, REST and GraphQL merges, `gh alias set/import`, writes to the gh config, computed gh subcommands, computed command names that could be git/gh/sops/age |
| `ship-guard.py` (asks) | Bash | never blocks here: in the main session a stop point of ADR 0003 opens the permission prompt (see [Stop points](#stop-points)) |
| `worktree-guard.py` | Bash | `git worktree add/move` outside `.tmp-session/wt/` (also through a symlink, a same-line alias or `$PWD`) |
| `secret-path-guard.py` | file tools, Bash | `.env*` (not `.env.example` or `*.sops.*`), `*.pem`/`*.key` and globs that can match them, `~/.config/sops/`, the local denylist, recursive readers started above those two folders, decryption (also behind a computed command name or in a command-valued environment variable), `xargs cat` of secret names |
| `public-safe-guard.py` | Write, Edit, MultiEdit, NotebookEdit, Bash | a term from the local denylist going into a public repo, also from the body, notes or message file of a gh or git command; such a file that the hook cannot read (see [public-safe-guard](#public-safe-guard)) |
| `workspace-boundary-guard.py` | file tools, Bash | paths in another project folder under `~/projects` (also through a symlink or a glob), and wide searches that would reach them (see [workspace-boundary-guard](#workspace-boundary-guard)) |
| `shell-guard.py` | Bash, Write | a merge tool call whose VERDICT line or exit status is lost; a main-session `cd` that leaves the shell in a lane worktree; raw git and gh against the org while `GH_TOKEN` is set (the workspace tools drop it themselves); zsh word-split slips; `pgrep -f`/`pkill -f`; nested `flock`; background watchers without `timeout`; a jobs-check report cut by `head`, `tail` or `grep`; a raw `gh workflow run youtube-upload`; scratch files named after a standard module; `rm -r` of `.tmp-session` or a scratchpad (see [shell-guard](#shell-guard)) |
| `clock-guard.py` | Write, Edit, MultiEdit, Bash | a done-line time (`✅ hh:mm` or `✅ hh:mx`) in the day's list or a weekly review, or today's `Finished...:` time in a review, later than the clock |
| `handover-guard.py` | Write, Edit, MultiEdit, NotebookEdit | a handover file beside the day's list: `handover*.md`/`handoff*.md` in the workspace's `.tmp-session/` (not `wt/`, `review/`, `archive/`), `handover.md`/`handoff.md` at the workspace root (points at `.tmp-session/VIEC-HOM-NAY.md`) |
| `claude-link-guard.py` | Bash, GitHub MCP tools | a claude.ai link in a commit, PR, issue or release text of a public repo |
| `mail-guard.py` | Gmail, Linear and Atlassian MCP tools | write tools of Google's Gmail MCP server; warns (never blocks) on write tools and connecting of the claude.ai Gmail connector; every tool of the day-job trackers (Linear, Atlassian) that is not on the list of exact read names |
| `notion-guard.py` | Notion MCP tools (project server and claude.ai connector) | a local-denylist term, a pay figure or a claude.ai link in the new text of any Notion tool that is not a read; a create or move under an id that `private/ops/notion.yaml` does not list; a new inbox CC line that is neither a start nor an end line (see [notion-guard](#notion-guard)) |
| `lane-brief-guard.py` | Agent, Task | a lane brief (`Task:`, `Worktree:` and a no-push `Ending:` line) whose Test command is certainly missing in the target repo or that has no Test line, or a `feat`/`fix` brief without a `Checked:` line; warns on a command no README or CI holds (see [lane-brief-guard](#lane-brief-guard)) |
| `session-start-check.py` | SessionStart | never blocks; warns when a session starts inside a worktree, names each standing daily job without a numbered daily-start step or without one owner that matches the `just morning` skip table, warns when the study book or the listening list does not cover the next days, names each scheduled GitHub workflow without a row in `private/ops/automations.md`, and warns when the auto-memory index is over 6 KB |
| `context-watch.py` | UserPromptSubmit | never blocks; warns once per 50k-token step when the main thread's last reply used 400k context tokens or more (input + cache write + cache read; `CONTEXT_WATCH_TOKENS` sets the threshold), with `/compact` or a new session as the fix (see [context-watch](#clock-guard-handover-guard-claude-link-guard-mail-guard-session-start-check-context-watch-session-title)) |
| `session-title.py` | UserPromptSubmit | never blocks; names an untitled session `DD/MM/YYYY_S<n>` (`_pro` on Claude Desktop) from the header of the day's list when its date is today; at "bắt đầu ngày làm việc" with an old or missing list it adds one context line with today's `S<n>` and the seat's first step (see [session-title](#clock-guard-handover-guard-claude-link-guard-mail-guard-session-start-check-context-watch-session-title)) |

Shared parsing lives in `_guardlib.py`, the folders and paths of a command in `_folders.py` (public-safe-guard and
ship-guard). Tests: `python3 -m unittest discover -s tests -p 'test_*.py'`.

## How the parser reads a command

`_guardlib.py` normalises the text, then splits it into simple commands:

- `#` comments (at the start of a word, outside quotes) are dropped to the end of the line, so
  an apostrophe in a comment cannot open a quote that hides the next lines.
- Here-document bodies are cut out as data. A body read by a shell (`bash <<X`,
  `cat <<X | sh`) is parsed as commands; an unquoted body (`<<EOF`) still has its `$(...)`
  and backticks walked, because the shell runs them.
- `$(...)`, backticks, `$((...))`, `((...))` and `<(...)` stay one word. `<<` inside
  arithmetic is never a here-document.
- Each word knows whether the shell computes it (`$VAR`, `$(...)`, unquoted globs and braces);
  quoted text such as GraphQL `$id` variables in single quotes counts as literal. ANSI-C strings
  (`$'\x67it'`) and zsh `=git` are decoded.
- Variables assigned earlier on the same line, `$IFS`, `${X:-default}` and empty positional
  parameters are resolved; the resolved text is checked as well as the original.
- Wrappers are stripped and nested shell text is walked: `env` (also `-S`), `sudo` (also `-s`),
  `timeout`, `nice`, `ionice`, `stdbuf`, `time`, `/usr/bin/time`, `flock` (also `-c`),
  `script -c`, `su -c`, `watch`, `unbuffer`, `chronic`, `exec -a`, `xargs` (with literal input
  put where xargs puts it), `find -exec/-execdir/-ok`, `bash/sh/zsh/fish -c`, `eval`, shell
  function bodies, aliases defined on the same line, `git submodule foreach`, `git rebase -x`,
  `git bisect run`, `!` git aliases and command-valued `git -c` settings.
- Literal text piped or process-substituted into a shell (`echo ... | bash`,
  `bash <(echo ...)`) is parsed as commands. A lane may not pipe text the guard cannot read
  into a shell (`curl ... | sh`, `cat file | bash`).
- Command text in environment variables is walked as commands: `GIT_PAGER`, `PAGER`,
  `GIT_EDITOR`, `EDITOR`, `VISUAL`, `GIT_SEQUENCE_EDITOR`, `GIT_EXTERNAL_DIFF`,
  `GIT_SSH_COMMAND`, `GIT_SSH`, `GIT_ASKPASS`, `SSH_ASKPASS`, `LESSOPEN`, `LESSCLOSE`,
  `GIT_PROXY_COMMAND`, `MANPAGER`, `GH_PAGER`, `GH_EDITOR`, `GH_BROWSER`, `BROWSER`, set before a
  command, after `env`, or with `export`/`declare`/`local`. So are git options that take a
  command: `git grep -O<cmd>`, `git difftool -x/--extcmd`, the `git filter-branch` filters,
  `--upload-pack` (`clone`, `fetch`, `pull`, `ls-remote`), `--receive-pack`/`--exec` (`push`,
  `archive`), the `git send-email` `--*-cmd` options and `git mergetool --tool-cmd`.
- **Redirects.** They may stand anywhere among the words of a command, so the shared reader moves them to its end
  before any guard reads it (`_guardlib._split_with_ops`, ecosys#224): `>f git 2>g commit` is read as
  `git commit >f 2>g`. The same holds in front of a wrapper, `builtin` or `A=1`, after a glued separator (`;>f`,
  `(>f`), after a line continuation, with a quoted separator as the file name (`>';'`), and in nested shell text.
  `echo` and `printf` ignore their stdin, so `<<<x echo '...' | sh` is read as what `echo` writes. `plain_words` gives the words alone. A digit is a file descriptor only when it is
  glued to the operator (`2>f`, not `2 >f`); a quoted `>`, and `<` or `>` inside `[[ ]]` or `(( ))`, is an argument.
- `source /dev/stdin <<<'...'` and `. /dev/stdin` are read like `bash <<<'...'`.
  `bash -c 'SCRIPT' arg0 arg1` is also walked with `$0`, `$1`, ... filled in.
- A safety net catches `git push` (lanes) and `gh pr merge` (everyone) behind a program the
  parser does not know as a wrapper (`strace -f git push`), and inside one argument or
  here-string of such a program that holds shell text (`tmux new -d 'git push'`,
  `ssh host 'git push'`, `at now <<< 'gh pr merge 3'`).
- Paths are normalised before they are compared: a leading `//`, `/proc/<pid>/root` and
  `/proc/<pid>/cwd` prefixes, `~+`, existing symlinks (real path). A relative path is checked
  against the payload cwd and against every literal `cd`/`pushd` target earlier on the line
  (`cd` alone is `$HOME`; redirects around its words are left out. `cd 12>f` counts as both `$HOME`, which bash
  enters, and the folder `12`, which zsh enters; where one folder is needed, as `12` only when it exists on disk,
  ecosys#223); a link made with `ln -s` earlier on
  the line is followed.

- `case` is read as grammar, also inside `$(...)`: a pattern is not a command, and every command of a branch is
  walked, the first one too (ecosys#216). A pattern is single words joined by `|` up to a `)`, so a command of two
  words is never taken for one.
- **Work limit.** Text nested more than 12 deep (`$(...)`, `bash -c`, `eval`, ...), more than 2,000 nested texts, or
  more than 5,000,000 characters of work is not read to the end: every guard that walks commands blocks the call,
  also one that fails open on a bug, and asks for smaller commands (`_guardlib.TOO_COMPLEX`, ecosys#216). The largest
  of 41,641 real commands (measured 2026-12-25) nested 4 deep, with 25 texts and 276,000 characters of work. A short
  line can reach the limit when nested substitutions set and use the same variable
  (`X=$(X=$(X=$(a); echo $X); echo $X); echo $X`): use a different name for each level.
- `tests/test_walker_fuzz.py` runs seeded random lines in bash with a fake git and compares the commits that ran with
  the commands the walker saw. For more rounds set `FUZZ_SEED` and `FUZZ_LINES`. Measure its time with CPU or
  monotonic time: the WSL wall clock can step by about 2 s.

## Deviations from spec §9.7

- **secret-path-guard matcher** is `Read|Edit|Write|MultiEdit|NotebookEdit|Grep|Glob|Bash`
  (spec: `Read|Edit|Write|Bash`). MultiEdit, NotebookEdit, Grep and Glob also reach file
  paths; the hook already understood their inputs.
- **ship-guard also runs on `Write|Edit|MultiEdit|NotebookEdit`** (a second matcher entry).
  Protected config is a ship concern, not a secret: reading it stays allowed, writing it is
  blocked. Lanes may not write `.git/config`, `.git/config.worktree`, `.git/hooks/*`,
  `.git/worktrees/*/config`, a worktree's `.git` file, `~/.gitconfig` or
  `~/.config/git/config` (aliases, includes and hooks bypass the push and hook rules).
  Nobody may write `~/.config/gh/config.yml` (gh aliases live there, so it is the file form of
  `gh alias set`). Bash writes count too: redirects, `tee`, `cp/mv/install/ln/rsync` targets,
  `sed -i` (also `-Ei`, `-ni`, `perl -pi`), `dd of=`, `chmod`, `touch`, `rm`, `truncate`.
- **permissions.deny** adds `mcp__plugin_github_github__merge_pull_request`, so the GitHub
  MCP plugin cannot merge around `tools/ship/merge`.
- **git long-option abbreviations**: git accepts any unique prefix (`git reset --h` runs
  `--hard`, `git clean --f` runs `--force`; checked on git 2.43). The guard therefore treats
  every prefix of at least one letter as the full option, which is stricter than a
  four-character minimum.
- **REST branch merges** (`POST repos/<o>/<r>/merges`) are blocked for everyone, to match the
  GraphQL `mergeBranch` block. Any write method (not only PUT) to `.../pulls/<n>/merge` counts.
  Endpoints are normalised first: scheme and host, query string, `//`, `..`, percent-encoding
  and `api/v3/` are removed. `gh api` methods are read in every form (`-X PUT`, `-XPUT`,
  `-X=PUT`, `-iXPUT`, `-iX PUT`, `--method=PUT`, any case).
- **GraphQL from a file or stdin** (`--input`, `-F query=@file`) is blocked for everyone,
  because the guard cannot read it to check for a merge. So is a GraphQL `query` field built
  from a shell expansion (`-f query="$Q"`, `"$(cat q.graphql)"`). Literal queries, also with
  GraphQL `$variables` in single quotes, are read and checked as before.
- **Computed endpoints**: a write `gh api` call whose endpoint is computed by the shell is
  blocked for everyone when its last path segment is computed or is `merge`, `merges` or
  `graphql` (`repos/$R/issues` stays allowed).
- **Computed command names** (spec: lanes block; the main session blocks only when the word
  could be gh/git/sops/age). "Could be" means: it looks a program up (`which`, `command -v`,
  `type -P`, `whereis`, `hash`), names one of the tools, uses a variable assigned on the same
  line (or a `for` loop variable) whose value names one, or is a glob or brace pattern that
  matches one. A computed word whose file name is literal (`"$(git rev-parse
  --show-toplevel)"/tools/ws/denylist-scan`) is not computed for this rule.
- **Computed gh groups and subcommands** (`gh pr $(echo merge)`, `gh $G merge`) are blocked
  for everyone, not only in lanes, because they could be `gh pr merge`.
- **Lanes and computed git arguments**: besides the subcommand, lanes may not pass computed
  `git -c` values, computed option words to `git reset`, `git clean` or `git commit` (they could
  be `--hard`, `-f` or `--no-verify`; values such as `-m "$MSG"` and paths after `--` are fine),
  or a computed `git config` key.
- **Environment next to git and gh**: lanes may not set `GIT_CONFIG_GLOBAL`,
  `GIT_CONFIG_SYSTEM` or `GIT_EXEC_PATH` (or use `git --exec-path=`), nor `HOME=` or
  `XDG_CONFIG_HOME=` on a line that runs git. Nobody may set `GH_CONFIG_DIR`, `HOME` or
  `XDG_CONFIG_HOME` on a line that runs gh (another gh config can hold a merge alias).
- **xargs**: lanes may not run `xargs git/gh/sops/age` (the guard cannot see the appended
  arguments). secret-path-guard checks file names piped into `xargs cat` and other readers
  when the source is literal, and blocks a lane that feeds them from a source it cannot read.
- **Recursive readers** (`grep -r`, `rg`, `ag`, `ack`, `find ... -exec`, `tar c`, `cp -r`,
  `rsync`, `zip -r`, and the Grep tool's `path`) are blocked when they start at
  `~/.config/sops/`, the denylist folder or any folder above them (`~/.config`, `~`, `/`).
  `find` without `-exec` and `ls -R` only list names and stay allowed.
- **Key and .env globs**: a glob counts as a key or .env name when it can match one
  (`server.ke?`, `*.pe[m]`, `*.k*`, `*.{pem,key}`, `*env`, `.e*`) and is not so broad that it
  also matches ordinary names (`*`, `*.*`, `README.*`, `docs/*`). `*` is treated as matching a
  leading dot, as `find -name` and ripgrep do. Case is ignored (`.ENV`, `*.PEM`).
- **Text words are not file names**: the message of `git commit/tag/notes/stash/merge`
  (`-m`, `--message`, ...), gh `--body`/`--title`, the pattern of grep-like programs, and the
  script of `sed`/`awk` are checked for `~/.config/sops/` and the denylist only, not for
  .env/key names. So are the arguments of `test`, `[`, `ls`, `stat`, `realpath`, `readlink`,
  `git check-ignore` and `git ls-files`, which never read file contents.
- **Encrypted files**: `*.sops.*` names (`.env.sops.yaml`) are readable; they are ciphertext.
- **Denylist scanner exemption**: only when `CLAUDE_PROJECT_DIR` is set and the program's real
  path equals the real path of `$CLAUDE_PROJECT_DIR/tools/ws/denylist-scan` (run directly or as
  `python3 <that path>`), and that file lies inside the project. A copy elsewhere
  (`/tmp/x/tools/ws/denylist-scan`), a symlink to another program, a lane worktree's own copy
  and a computed path are not exempt. `just denylist` and `just ci` stay exempt.
- **Merge tool in lanes**: the word is resolved against every folder the command may run in,
  globs are matched part by part and against the files they find, real paths are compared,
  and a computed folder in front of `merge` (`$DIR/merge`) counts. Read-only tools may name it
  (`cat`, `sed -n`, `ruff`, `mypy`, `shellcheck`, `python3 -m py_compile`, ...).
- **git clone in lanes**: `-c`/`--config` values follow the lane config rules, and
  `--template`, `-u` and `--upload-pack` are blocked, also after `gh repo clone ... --`.

## Lane writes

ship-guard blocks a write of a subagent (payload with `agent_id`) in the main checkout, the child repos under `meta/`,
`private/` and `projects/` included (ecosys#238; `_lanewrites.py`). The main session is not affected, also not with its
shell in a worktree. Reads stay open.

- **Open places.** `.tmp-session/wt/<worktree>/`, the session's scratch `.tmp-session/S<n>/` (lane briefs name it for
  temporary files and drafts, `skills/core/references/issue-and-brief.md`), `.tmp-session/review/` (pages and drafts for
  Nghiep to read), and every place outside the workspace that the other guards allow: `/tmp`, the session scratchpad,
  `~/.cache`. The rest of `.tmp-session/` is closed: the day's list, `briefs/`, and a loose file in `wt/`.
- **What counts as a write.** `file_path`/`notebook_path` of the file tools; in Bash the redirects and the programs of
  `_guardlib.write_targets`: `tee`, `touch`, `truncate`, `rm`, `unlink`, `shred`, `chmod`, `chown`, `cp`, `mv` (the
  source too), `install`, `ln`, `rsync`, `sed -i`, `perl -i`, `dd of=`. Words that are no files are left out: the mode of
  `chmod`, the script of `sed`, option values, an rsync `host:path`.
- **Real path.** A link in a worktree that points into the main checkout counts as the main checkout, also a link made
  with `ln -s` on the line. `rm`, `unlink` and the source of `mv` change the link itself, so `rm <worktree>/link` passes.
- **Folder.** A relative word is judged in the folder its command runs in: the payload cwd, moved by `cd`, `( )` and
  `env -C`. A `cd` to a folder that exists, or that a `mkdir` on the line makes, counts as done; after a `cd` that may not
  have run (a missing folder, an `if`, a pipe) the old folder counts too.
- **A target the hook cannot work out.** One that starts with a value from outside the line (`$TMPDIR/x`,
  `$(mktemp -d)/x`, `while read f`), or that is relative to such a folder, passes: it is nearly always scratch, and the
  rule guards against a slip. A literal folder in front (`<main>/docs/$NAME.md`) decides. `S=/tmp/x; ... > $S/out.log`
  is worked out. A replay of the 13,681 subagent calls of 2026-12-18 to 28, with `review/` open, blocks 21: 16 in a
  backup folder of `.tmp-session/`, 4 real slips in the main checkout or loose in `.tmp-session/`, and one that names a
  scratch folder that is gone since.

Limits: git commands that change the main checkout (`git -C <main> checkout -- .`, `apply`, `commit`, `stash`), `mkdir`,
`find -delete` and `-exec rm {}`, `tar -C`, `unzip -d`, `curl -o`, `patch`, and files that a program writes (`python3 x.py`,
`just`, a formatter) are not seen. Another lane's worktree is open: no payload field names the worktree of a lane.
Tests: `tests/test_lane_writes.py`.

## Stop points

`_ownerstops.py`, used by `ship-guard` (ecosys#237). ADR 0003 lists actions that need Nghiep's yes each time. A lane
is blocked from them (ecosys#254) and names the action in its result; only a delete whose place the hook cannot work out
(`rm "$DIR"/x`, `xargs rm`) passes for a lane, as under "Lane writes". For the main session `ship-guard` answers `ask`, and Claude Code shows the permission prompt, also in
auto mode. The rule reads the parsed command, so it sees the forms that a permission prefix misses:
`env -u GH_TOKEN gh ...`, `gh repo -R x delete`, `bash -c '...'`, `$(...)`.

| Asks for | Does not ask for |
|---|---|
| `gh repo create/fork/delete/archive/unarchive/rename/edit`, `repo sync --force`, deploy keys, autolinks, secrets, variables, `workflow enable/disable`, `auth login/refresh`, SSH and GPG keys, `gh alias set`, `codespace create` | reads, `repo clone`, `auth status/switch` |
| a write `gh api` call, or `curl`/`wget` to the GitHub API, to an endpoint that is not on the routine list; a `DELETE` of anything but a label, an assignee, a reviewer, a lock or a reaction | issues, comments, PRs, labels, milestones, statuses, workflow dispatches and reruns, new git refs |
| a GraphQL mutation that is not on the routine list | board fields and items, issues, comments, PRs, reviews |
| `git push` with force, `+ref`, `:ref`, `--delete`, `--mirror`, `--prune`, a ref from `git -c remote.*.push`, a git alias made with `-c`, refs from `xargs`, or an argument from outside the line | a normal push, also with a variable set on the same line or `$(git branch --show-current)` |
| `git branch -D` while merging the branch into `origin/HEAD` would still change something; `git update-ref -d`; `git clean -f` | the same after a (squash) merge, on a line that runs the merge tool first, or for a branch that does not exist in a folder the hook knows; `git branch -d` |
| `rm`, `unlink`, `shred`, `find -delete` or `find -exec rm` outside `.tmp-session/`, `/tmp`, `/var/tmp`, `/dev/shm` and `~/.cache`, or with a path the hook cannot read (a computed `cd`, `popd`, a variable from outside the line or from `$1`) | `git rm`, `__pycache__`, `node_modules` and tool caches, `$(mktemp)` paths |
| `gh issue/release/run/project/label/gist delete`, `gh issue transfer`, `pr close --delete-branch`, `gist create`, `release create` without `--draft`, `release edit`, `project edit --visibility`, a workflow run with `mode=reply` or with inputs from a file or stdin | closing, `release create --draft`, a run with `mode=list` or `event=daily` |

An unknown write asks: a new endpoint or mutation of the daily work goes on the routine list in `_ownerstops.py`, with a
test. A variable is judged with every value that the line gives it. Replayed on 7,012 main-session commands of six
days (2026-12-29), the rule asked 57 times, 32 of them for deletes; on 13,811 subagent
commands it blocked none.

Not seen: a stop point behind a launcher the parser does not know (`uv run`, `parallel`), inside a script, a `just`
recipe or a library; `rm` in a line whose `cd` failed or stands in a function body; other deletes (`git reset --hard`,
`git stash drop`, `mv` over a file, `rsync --delete`, Python); an MCP tool; money, messages and forms on the web. The
merge tool started from inside another program by a lane is not refused by the tool itself. Tests:
`tests/test_owner_stops.py`.

## When a guard cannot start

By default Claude Code lets a call through when a hook ends with an exit code other than 0 or 2 (the file is missing or
not executable, no interpreter, a crash before `main`) or runs into its timeout. The four guards carry
`"onFailure": "block"` in `settings.json` (Claude Code 2.1.295 or later), so these failures block the call too. Tried
with Claude Code 2.1.358 on 2026-12-29 in throwaway projects: exit 1 and a timeout ran the command without the field and
blocked it with the field, and `ask` stopped a command that an allow rule covers. An older Claude Code does not know the
field: unverified what it does with it.

Way back when a broken guard blocks every Bash call: Nghiep runs
`git -C ~/projects/nghiep-pham-ecosys restore .claude` in a normal terminal, which no hook sees, or removes the `onFailure`
field by hand.

## public-safe-guard

`public-safe-guard.py` keeps the terms of the local denylist out of public repos (spec §10.2). It runs for
everyone, main session and lanes.

- **Denylist.** `~/.config/nghiep-pham-ecosys/denylist.txt`: one term per line, `#` starts a comment, matched as a case-insensitive
  substring, as `tools/ws/denylist-scan` does. `PUBLIC_SAFE_GUARD_DENYLIST` names another file; the tests use it
  with a synthetic list. A block names the file (each term masked as `***`) or the repo, never the term.
- **Public repo.** The repo that holds the path, found from the nearest `.git`, is looked up by path in
  `repos.yaml` (`visibility: public`). A lane worktree counts as the repo it was made from. Paths that git ignores
  there (`.tmp-session/`, `dist/`, ...) are not public. Repos that are not in `repos.yaml` (the private overlay,
  folders outside the workspace) are not checked.
- **File tools.** Write `content`, Edit `new_string`, MultiEdit `edits[].new_string`, NotebookEdit `new_source`, and
  the file name. Text that only leaves a file (`old_string`) is not checked.
- **Bash.** When the command text holds a term, the command is blocked when it also writes a file in a public
  repo (the write targets ship-guard reads: redirects, `tee`, `cp/mv/install/ln/rsync`, `sed -i`, `dd of=`; `rm` and
  `chmod` add no text), runs `git commit`, `commit-tree`, `tag`, `notes` or `merge` in a public repo, or sends text
  to a public repo with gh (`pr`/`issue` create, new, edit, comment, review, close, reopen, revert; `release`/`label`
  create, edit; `discussion` create, edit, comment; a write `gh api repos/<owner>/<repo>/...`; any GraphQL mutation).
- **Folder and repo of a command** (ecosys#239). After `cd <folder> &&` only the new folder counts, because the next
  command runs only when the `cd` worked. After `;`, `||`, `&`, a new line, a closed `( )`, a `cd` in a pipe or behind
  `!`, the old folders stay candidates, and one public candidate blocks. `env -C` and `git -C` replace the folder.
  Variables set on the line and loop words are filled in. A folder or a repo name (`-R org/$r`, `gh api repos/$X`) that
  the hook cannot work out counts as public; `{owner}/{repo}` is the repo of the folder. Names ignore case.
- **Text files** (ecosys#239). When such a git or gh command for a public repo takes its text from a file, the hook
  reads the file and blocks a term in it: git `-F`/`--file` (also `-aF x`, `-Fx`, `--fil x`), gh `--body-file`,
  `--notes-file` and `-F`, gh api `--input` and `-F key=@file`, and `-`/`/dev/stdin` with `< file`. A variable
  or a loop word may stand anywhere in the path (`/tmp/c$n.md`): every file of the loop is read. A file the hook cannot read blocks too, with or without a term: missing, a folder, over
  5 MB or with null bytes, a path from a variable the line does not set, `$(mktemp)`, `<(...)`, stdin from a program, or
  a file the same line writes with a program (`cp`, `python3 gen.py >`). A here-document, `echo` or `printf` on the
  line passes: its text is in the command. The old content of a file that the line rewrites counts too, unless a
  `echo`/`printf`/`cat <<` with `>` (not `>>`) surely replaces it before the command runs: its own statement, or joined
  to it by `&&` alone. An option value that starts with a dash (`-c '- Fixed'`, `-b '-F x'`) is text; the options with
  a value are listed per subcommand in the hook. The fix is always the same: write the file in an earlier command and give
  its full path. The message names the file, never its text.
- **Variable write targets** (ecosys#195). A target that starts with an expansion is resolved when its value is on the
  line: a variable assigned earlier on the same line (`S=/x; cat > $S/a.md`), each word of a loop variable, `$HOME`,
  `$CLAUDE_PROJECT_DIR`, `$PWD`, `$(pwd)` and `$(git rev-parse --show-toplevel)`. Any other leading expansion
  (`$TMPDIR`, a variable from the environment, `$(mktemp)`) can be any absolute path, so the target passes instead of
  being guessed as relative to the cwd. A target with a literal folder (`docs/$NAME.md`) is still checked.
- **Open on a missing list, closed on a missing manifest.** A missing, unreadable or empty denylist allows the call
  with a one-line notice on stderr (CI runners have no denylist), and no text file is read. The pre-push scan and the
  merge tool are closed in that case: they refuse a public repo. A missing or unreadable `repos.yaml` makes every
  repo count as public.

Limits: the whole command text is matched, so a term anywhere on a line that also commits or writes in a public repo
blocks the line (split it). Text the hook cannot see gets through: `cp` or `mv` of a file whose content holds a term,
an editor message or template (`git commit -t`), text from a substitution (`--body "$(cat file)"`, also inside a
here-document) or from a variable set outside the line (`echo "$X"`), a term built by the shell (`"Ac""me"`), files written by a program the hook does not model
(`python3 -c`, so a body file that such a program rewrites on the same line is judged by its old content alone), a term that is
split over two lines, gh commands outside the list (`gh gist`, `gh repo edit`), a file sent with `gh ... --attach`, and a public repo named only by
`GH_REPO` or a URL from inside a private repo. A loop variable that the line sets twice, and a
loop over `*`, `{1..3}` or `$(ls)`, count as unknown and block. The backstops are the pre-push denylist scan (commits), `tools/ship/merge`
(the live title and body of a PR) and `just denylist`. Issue text, comments and release notes have no backstop.

## notion-guard

`notion-guard.py` keeps private data out of Notion (ecosys#163). Notion is a mirror: it takes only public-safe text
and totals (data rules, `private/ops/notion.yaml`). It runs for everyone and fails closed, like public-safe-guard.

- **Tools.** settings.json sends it every tool of the project server (`mcp__notion-ecosys__.*`) and of the claude.ai
  Notion connector (`mcp__claude_ai_Notion__.*`). Read tools pass without a scan (`READ_RE` in the hook: `fetch`,
  `search`, `memory-search`, `view-version`, `get-*`, `query-*`, `list-*`, `download-*`, `calendar-list-*`, with or
  without the `notion-` part of the name). Notion Calendar tools (any name with `calendar-`) pass too. Every other
  tool is checked, a new tool name too, so the list cannot fall
  behind the server.
- **What blocks.** In any string or object key of `tool_input`, at any depth (`properties`, `content`, `new_str`,
  `content_updates[].new_str`, `pages[].content`, comment `rich_text`), and in a `tool_input` that is a bare string:
  * a term from the local denylist (same file, env var and matcher as public-safe-guard, shared in `_guardlib`);
  * a pay figure: a number with `triệu`, `tr` (also `25tr5`), `tỷ`, `đô`, `nghìn đô`/`ngàn đô`, `USD`, `VND`,
    `vnđ`, `đồng`, `đ` or `$` after it, or `$`, `USD` or `VND` before it, also a range (`40–70 triệu`,
    `1.000–2.000 USD`, `$40-70k`); a number or range with an `M` suffix before `gross`, `net` or `lương`
    (`35M gross`), or at the end of a range (`40-50M`). Spaces may be plain, tab, `U+00A0` or `U+202F`. Not a unit:
    `tr.` (a page reference), `đồng ý` ("agree"), `$` before one digit (`$1`, a shell field);
  * a claude.ai link (the claude-link-guard pattern, shared in `_guardlib`).
- **Only new text.** `old_str`, `old_string` and `old_text` are skipped only inside an object that also holds the
  matching `new_str`, `new_string` or `new_text` (a `content_updates` item), and `selection_with_ellipsis` only at
  the top level of `tool_input`: these quote the text an edit removes or locates. Anywhere else (a property named
  `old_str`, for example) they are scanned like any key.
- **The message** names each category and the field (`pages[1].properties.Company`; a property name that holds a hit
  shows as `<a property name>`), never the matched text, and gives the replacement tokens: `[công ty]` or `#<id>`,
  `[người liên hệ]`, `[mức lương]`, `[chi phí]`, `[day job]`.
- **Missing denylist.** A missing, unreadable or empty denylist skips the term check with a one-line notice; the pay
  and link checks still run.
- **Id checks** (ecosys#180). The hook reads the workspace's `private/ops/notion.yaml` (PyYAML, or a line parser
  when PyYAML is missing, as in the hook-tests CI job; `NOTION_GUARD_CONFIG` names another file for tests). Known
  ids: `home`, `inbox`, `inbox_archive`, `docs_index` and each `databases.<name>.database` / `data_source`, compared
  without dashes and case (a Notion URL or `collection://` id counts by its last 32 hex digits).
  * A create or move blocks when its target is not a known id: `create-pages` and `create-database`
    (`parent.page_id` / `database_id` / `data_source_id`; no parent, `memory` or a teamspace blocks too),
    `move-pages` (`new_parent`; the workspace level blocks), and any other `create-*` tool with a `parent` key
    (`create-view`). A new mirror page needs its id in notion.yaml first. `duplicate-page` and `create-comment` are
    not checked: they create nothing under a new parent.
  * An `update-page` of the inbox page may add CC lines only in the two shapes of `sync.inbox`:
    `YYYY-MM-DD · CC · Bắt đầu S<n> HH:MM · việc: ...` and
    `YYYY-MM-DD · CC · S<n> · Xong: ... / Dở: ... / Cần anh: ...`. The check is loose and sees CC lines only. New
    lines are the lines of `content`, of the top-level `new_str`, of each `content_updates[].new_str` that its
    `old_str` does not hold, and string `properties` values. Each line is normalised: a list marker, `**`, `<b>`,
    `<strong>` and their closing tags go, and a `<date start="X" .../>` or `<mention-date start="X" .../>` tag
    becomes X. Only a line that then starts with `YYYY-MM-DD · CC ·` is checked; headings, callouts, Chat lines,
    notes and fragments of a partial edit are ignored, so the Sunday archive rewrite (`replace_content` with the
    kept page) passes. A CC line passes as a start line (`Bắt đầu S<n>`, later `· việc:` and text) or an end line
    (`S<n>`, later `Xong:`, `/ Dở:`, `/ Cần anh:` in that order; a title such as `Chốt ngày 23:3x` may sit
    between). Any other CC line, such as the retired midday line `CC · trưa: ...` or a handover line, blocks.
    `apply_template` on the inbox blocks. The message gives both formats and never quotes the line.
  * An update of any other existing page (a database row, home) passes: the hook cannot see a row's parent.
  * A missing notion.yaml, or one without ids, skips the id checks with a one-line notice. YAML that does not
    parse blocks (fail closed). Tests: `tests/test_notion_guard_ids.py`, synthetic ids.

Limits:

- Any money figure blocks, a service price too (`$20/month`). Write `[chi phí]` in Notion; the figure stays in
  private/ops.
- Only text is read: a number value under a pay-named key (`{"Lương": 40000000}`) is not checked, nor a figure
  written in words, a name that is not in the denylist, or the content of a file the tool uploads.
- Notion Calendar tools (any name with `calendar-`, under either prefix) are not scanned on purpose: they write to the
  owner's private calendar, not to the Notion mirror, and an interview event that names the employer belongs there.
- Claude Chat on the web and Kiro write to Notion through their own connections, outside this hook.

## workspace-boundary-guard

`workspace-boundary-guard.py` enforces the machine-notes rule: other folders under `~/projects` are not part of this
workspace, and workspace tools never touch them. It runs for everyone, main session and lanes.

- **Root.** `$CLAUDE_PROJECT_DIR`, else the folder that holds the hook's `.claude/`. A `.tmp-session/wt/<lane>` tail is
  cut off, so a lane worktree has the same root as the main session.
- **Paths.** A file tool path (`file_path`, `notebook_path`, the Grep/Glob `path` and the Glob pattern) or a Bash word
  is blocked when it lies below `~/projects/` but outside the root. Words are expanded (`~`, `$HOME`,
  `$CLAUDE_PROJECT_DIR`, `$PWD`), made absolute against the cwd and every literal `cd` earlier on the line, and checked
  as written and as their real path, so a symlink inside the workspace that points at another project folder counts.
  The raw word is also joined to the real cwd and resolved the way the kernel does, so a symlink followed by `..`
  (`~/link/../../x`) is judged from the link's target. A relative word is judged only in the folder its own command
  runs in (the cwd moved by each literal `cd` before it), so `cd projects && ls && cd .. && git status` passes. A
  command word without `/` (found on PATH) and option words are skipped; the value of `--opt=value` counts.
  `-v a:/b` and `a,b` are split into their pieces. A glob counts when it can match a folder next to the workspace
  (`~/projects/*/README.md`); it is matched against the disk only when it starts in the workspace or in `$HOME`
  outside `~/projects`. Code given to an interpreter is scanned for path-like text with `projects`.
- **Wide searches.** `find`, `fd`, `rg`, `grep -r`, `du` and `tree` started at `/`, `/home`, `/home/<user>`, `~` or
  `~/projects` itself, the Grep tool with such a path, a `**` glob rooted there, and `locate` (it searches the index of
  the whole disk). A search with no start path is checked as `.` in the cwd. `rg --files` and `rg --type-list` take
  no pattern, so every positional word is a start path.
- **Errors.** Bad input (not JSON, not an object) blocks, as in the other hooks. An unexpected error inside this hook
  fails open with a note on stderr: it guards a working rule, not a secret, so a bug must never stop all work.
- **Allowed.** Everything inside the root (child repos under `projects/`, `private/`, `meta/`, and `.tmp-session/`), and
  every path outside `~/projects` (`~/.cache`, `~/.local`, `~/.config`, `/tmp`, `/mnt`, `/usr`, `/opt`).
  secret-path-guard still covers the secret paths. `ls ~/projects` (folder names only) is allowed.
- **Text words.** The arguments of `echo`/`printf`, git commit/tag messages, gh `--body`/`--title`, and the pattern or
  script of grep, rg, sed and awk are not paths (`_guardlib.text_word_indexes`, shared with secret-path-guard). Unlike
  secret-path-guard, the arguments of `ls`, `stat` and `test` count, because a folder listing already shows another
  project's content.

Limits: a path computed by the shell (`cat "$D/x"`) or built by a program at run time is not seen. A subshell
`(cd x); cat ../y` is judged as if the `cd` still held. A Bash call whose cwd
is already inside another project folder is caught only when it names a path. A word in a position the parser does not
know as text (for example `notify-send ~/projects/x`) is read as a path and blocked.

## Working-rule hooks

These hooks turn repeated lessons into checks (P7, ecosys#143); the lessons they block now live in
`skills/lessons/guards.md`. They share
`_guardlib.run_open_guard`: bad input blocks, an internal error allows the call with a note on stderr. A warning
allows the call and answers with JSON (`systemMessage` for the user, `additionalContext` for the model) and gives
no permission decision, so normal prompts stay. Relative words are judged in their own command's folder
(`_guardlib.own_cwds`), the command word and option words are skipped, and the review lesson of ecosys#141 holds:
common orchestrator commands (`git -C projects/<child>`, `/mnt/d` paths with spaces, `docker run -v`,
`mise exec`, `gh pr create --body` with a here-document, `env -u GH_TOKEN git push`) are pass cases in the tests.

### shell-guard

| Rule | Action | Lessons |
|---|---|---|
| `tools/ship/merge` or `stack-merge` with stdout to `/dev/null`, piped into a command that drops the VERDICT line (`tail -0`, `head`, `grep -v VERDICT`, `grep -q`, `wc`, any program not known to pass it), or followed by a command that runs when the merge is refused (after `;`, a newline or `\|\|`, or after `&&` behind a pipe without `set -o pipefail`). Read-only commands may follow; a `grep` for `MERGED` gates what it joins with `&&`, also as the last command of a pipe after a `tee <file>` (the file keeps the verdict). When the merge's stdout goes to a file (`>`, `>>`, `1>`, `&>`, `>&`; not `2>`), the command must end with a `&&` chain that holds `grep -q 'VERDICT: MERGED' <that file>` (optionally `&& <cleanup>`, or followed by `|| false`, `|| exit N` or `|| { ...; false; }`) or the merge itself; or keep `$?` right after the merge (`echo "exit=$?"`, `rc=$?`); or gate the merge with `&&`, directly or through a MERGED grep of its own file, into a later merge that passes. `merge N > log; cat log` exits with `cat`'s status. File names are compared after normalising (`./m.log` = `m.log`); `>|` counts; `-h`/`--help` passes. A merge inside `if`/`while` is left to the rules above. | block | Gate on the merge verdict, not on the exit status of a background task; Gate cleanup on the merge verdict (twice); Write "merged" only after the merge tool says so; A pipe hides the exit code of the merge tool; Validate YAML ... chain merge and cleanup with `&&` |
| Main session (no `agent_id`): a `cd`/`pushd` outside `( ... )` that leaves the shell in `.tmp-session/wt/` at the end of the line (`cd -`, `popd` and a later `cd <root>` are followed). | block | Leave a lane worktree before shipping (9 dates); Keep the main session out of lane worktrees; Leave a worktree directory before pushing |
| `git push/fetch/pull/ls-remote/clone`, `gh ...` (not `auth`, `help`, `version`, `config`, `search`, `status`, nor `gh api` endpoints that name no owner such as `user`; `gh api graphql` in the workspace counts) against the workspace org while `GH_TOKEN` or `GITHUB_TOKEN` is set, without `env -u`, `unset` or `VAR=` first. "Set" means the hook's environment or the Bash tool's shell (`$SHELL -c` is probed for the names only, because `~/.zshenv` sets it for every command). `tools/ship/merge`, `tools/ship/stack-merge`, `tools/board/export`, `tools/ws/*` and `just ws-*` pass without a prefix: they drop both variables for every gh and git call they make (ecosys#172; tests `tools/ship/tests` `test_cli_gh_runs_without_a_session_token` and `test_gh_and_the_merge_tool_run_without_a_session_token`, `tools/ws/tests` `TokenFreeCliTests`, `tools/board/tests` `FakeGhTest`; pass and block cases in `GhTokenTest`). | block, with the fixed command | A session GH_TOKEN can override the gh login (4 times) |
| zsh only: `for x in $VAR` and `set -- $VAR` with an unquoted lone variable; `$VAR:<modifier letter>`. | block | zsh does not split a variable into words; Split loop pairs explicitly in zsh |
| `pgrep -f`, `pkill -f` (the bracket trick `[r]ender` passes). | block | Kill a test process by PID (3 times); Wait on a detached render with a marker file |
| Nested `flock` (`flock A flock B`, `flock A sh -c 'flock B ...'`). | block | Never nest two flock calls |
| A `while`/`until` loop with `sleep` run in the background (`run_in_background` or a trailing `&`) without `timeout`. Foreground loops end with the tool's own timeout. | block | Background watchers need a timeout |
| `just jobs-check` (also `just -f <file> jobs-check`) or `tools/jobs/check` (also through `python3 [options]` or `mise exec --`) piped into `head`, `tail` or `grep`/`egrep`/`fgrep`/`rg`, anywhere later in the same pipe. The message points to `--section <name>` (or `--validate-only`). `--help`, `--lookup` and `--dropped` (not the sectioned report) may be piped, and `tee`, `less` or `sed -n '/A/,/B/p'` pass. Known limit: a pipe that runs through a nested `bash -c` between the check and the cutter may be missed. | block | Read a check's whole section before reporting it (twice) |
| `gh workflow run youtube-upload` (also `youtube-upload.yml`/`.yaml` or a path to it, any case, flags such as `--ref`, `-f`, `-R`/`--repo` before or after the name, `gh -R <repo> workflow run ...`) and a `gh api` call whose endpoint is its `actions/workflows/youtube-upload[.yml]/dispatches`. The message points to lab-to-prod's `publish/youtube_dispatch.py` (`python -m publish.youtube_dispatch --tag <tag> --live --go`), which refuses while a run of the concurrency group is queued or in progress and when the day's uploads plus the batch pass the daily limit. `gh run list --workflow youtube-upload.yml`, `gh workflow view`, other workflows and the helper itself pass. `--help` or `-h` passes. Known limits: a dispatch by numeric workflow id is not recognised; a raw dispatch of `youtube-metadata.yml` (same concurrency group) is still allowed on purpose, because the helper dispatches only `youtube-upload`. | block | Dispatch one run at a time in a concurrency group; Dispatch youtube-upload runs one at a time |
| A new `<stdlib module>.py` in the scratchpad, `/tmp`, `.tmp-session/` (not a lane worktree) or the call's own folder (Write or a Bash write). | block | Name scratch scripts after their job |
| `rm -r` of `.tmp-session`, `.tmp-session/wt`, a folder above them, everything in them, or a session scratchpad. | block | Read a scratch file before deleting it |
| `rm` of `lessons-pending.md`, `VIEC-HOM-NAY*.md`, `checklist*.md` or `drafts.md` in `.tmp-session/`. | warn (archiving after reading is normal) | Read a scratch file before deleting it |

ship-guard adds a hint when it blocks the main session only because of its folder: run a lone `cd <root>`, then push
from the main clone.

### clock-guard, handover-guard, claude-link-guard, mail-guard, session-start-check, context-watch, session-title

- **clock-guard**: `✅ hh:mm` or `[x] hh:mm` later than the clock (Asia/Ho_Chi_Minh) by more than 2 minutes, in
  `VIEC-HOM-NAY*.md` or `.tmp-session/checklist*.md` (the lines of a Write that the file on disk does not hold yet, the new lines of Edit/MultiEdit) or in a Bash
  command that names `VIEC-HOM-NAY`. A placeholder with the tens of the minutes (`18:2x`) counts from its first minute
  (18:20); `18:xx` and `hh:xx` pass. The end of a range (`17:1x–18:4x`) is checked like its start.
  More than 12 h ahead counts as yesterday. Write, Edit and MultiEdit of a weekly
  review (`reviews/*.md` in `private/ops` or a lane worktree) are checked the same way, except done-lines that name a
  past date (`d/mm`, `dd/mm` with the nearest year, or `yyyy-mm-dd`) and not today's. In a review the line
  `Finished...: <date> <time>` is checked too (exact, `hh:mx`, range end) when its date is today. Limits: other times
  in the prose of a review and Bash writes to a review are not checked; an undated done-line under a dated heading
  counts as today's; a count such as `8/12` reads as a date.
  `CLOCK_GUARD_NOW="[YYYY-MM-DD ]HH:MM"` sets the clock for tests. Lesson: Read the clock before writing a time
  (4 times).
- **handover-guard** (ecosys#173): Write, Edit, MultiEdit or NotebookEdit of `handover*.md` or `handoff*.md` in
  the workspace's own `.tmp-session/` or a subfolder of it other than `wt/` (lane worktrees), `review/` and
  `archive/`, or of `handover.md`/`handoff.md` at the workspace root (names without case; the path is resolved
  against the call's cwd, and the workspace is `$CLAUDE_PROJECT_DIR` without a lane tail). The message points at
  `.tmp-session/VIEC-HOM-NAY.md`, the only handover note (skill `session`). Files of a child repo pass (a repo of
  repos.yaml or the private overlay may track its own `HANDOFF.md`), and so do the day's list, `lessons-pending.md`,
  checklists, other scratch files and paths outside the workspace. Bash writes
  (`cat > .tmp-session/handover.md`) are not read; older handover files can still be moved or archived with `mv`.
- **claude-link-guard**: a claude.ai link in `git commit/commit-tree/tag/notes/merge` text or `-F` file, in
  `gh pr/issue/release` text or `--body-file`, in a write `gh api repos/<o>/<r>` call, or in a GitHub MCP write tool,
  when the repo is public. Visibility follows `tools/ship/_provenance.repo_visibility` (repos.yaml plus the private
  overlay; another org or an unknown repo is public), read without PyYAML by `_guardlib.workspace_repos` because the
  hook-tests CI job has none. The repo of a folder comes from its remotes (`_guardlib.visibility_by_remote`,
  ecosys#205), so a private-repo worktree or clone under `.tmp-session/wt/` may carry the `Claude-Session:` trailer.
  Every fetch and push URL must name a private repo; without a remote the path decides, and a path listed as public
  stays public. The folder follows `env -C`, `git -C`, `--git-dir`, `cd` and variables. A `cd` replaces the folder
  only when it surely ran in this shell. In `( )`, `$( )`, `bash -c`, a pipe, a background job, after `||`, in a
  loop, `if` or function, the old and the new folder both stay candidates, and one public or unknown candidate
  blocks. A variable counts only after one unconditional assignment that nothing else on the line touches; `~`
  and a bare `cd` follow `HOME` by the same rule. Doubt
  blocks: a folder that is unknown or does not exist yet, `GIT_DIR=`, remotes changed on the same line (with git, or by a
  command that writes a git config file or names `.git/config` and is no known reader; a file named `config` counts
  when its folder is a git folder or unknown, or when the line moves into a git folder or an unknown one), a commit run by `find -execdir`, a git error
  or 3 s timeout, an unknown URL, repo or visibility, and `$PWD`, `$(pwd)` or `$(git rev-parse --show-toplevel)`
  after an `env -C` or `git -C` or in a nested shell (the outer shell may expand them first). When it blocks a
  private commit, write `git -C <full path> commit` as its own command. Known gaps: `-F<file>` written as one word, a
  message file whose name it cannot work out, a `.git/config` replaced through its folder or by a program that does
  not name it (`mv new .git`, `python3 fix.py`), and a commit made by a script or alias outside the line are not read.
  A symlink to `.git` is followed, on disk or made with `ln` on the line. Known gaps: a link to the config file itself
  under another name, and an unknown program that writes through a link (`python3 fix.py link/config`).
  `CDPATH` is a known gap in every hook: `CDPATH=<folder> cd x` is read as `cd ./x`.
  Lessons: Find the repo of a path from its git remote before applying public-repo rules; Strip claude.ai session
  links from routine PRs; Leave claude.ai links out of commits to public repos; Public-repo commits carry only
  Co-Authored-By.
- **mail-guard**: blocks the write tools of Google's hosted Gmail MCP server (`mcp__gmail__*`: send, reply, drafts,
  labels, trash, ...), which settings.json also denies. On the claude.ai Gmail connector (`mcp__claude_ai_Gmail__*`)
  it only warns, on write tools and on `authenticate`/`complete_authentication`: "allowed only in the Pro Desktop
  session with Nghiep's approval; never from the Team-seat CLI". No hook input tells the Team-seat CLI from the Pro
  Desktop session (both can run in WSL with these settings, and `CLAUDE_CODE_ENTRYPOINT` is `cli` in a
  Desktop-started CLI too), and the Pro session loads these hooks and uses the connector for drafts and, after
  Nghiep's yes, sends. So the Team-seat rule stays a warning, not a block. Reads pass silently.
  **Day-job trackers** (ecosys#238): the Linear and Atlassian servers (`mcp__claude_ai_Linear__*`, `mcp__linear__*`,
  `mcp__plugin_<x>_linear__*`, and the same for `Atlassian`) are read-only for the main session and lanes. A tool passes
  only when its exact name is in `READ_TOOLS`; a write, a new name and a name in other letter case block. To allow a
  new read tool, read what it does and add its name there and in the test. `authenticate` and `complete_authentication`
  pass with a note. This part fails closed, also on a payload without a tool name; the settings hook entry itself is
  not (a hook that cannot start does not block). Limits: the hook trusts the server that `executeRead` runs only
  reads; a tracker server under another name (`linear-server`, `jira`) and a tracker API call from Bash are not covered.
  Tests: `tests/test_tracker_guard.py`.
- **session-start-check** (SessionStart, `startup|resume`): a session whose folder is inside `.tmp-session/wt/<lane>`
  or `.claude/worktrees/<name>` gets a note to start at the workspace root. It never blocks. It also prints one
  warning line for each standing daily job in the workspace automations file (`private/ops/automations.md`) that has
  no numbered step in `skills/daily-start/SKILL.md` (ecosys#150; lesson: Make every standing daily job a numbered
  step of the morning ritual). No file, or every job matched: nothing is printed. A file without the section, or a
  section without a table, gets one warning line, so a renamed heading cannot switch the check off. The format rule
  (`_dailyjobs.py`):
  - The jobs are the rows of the first Markdown table under a heading that contains "standing daily jobs" (any case,
    any level), up to the next heading of the same or a higher level. Other tables in the file are not read.
  - Columns are found by their header (any case): `name` is the job (else the first column that is not `#`); a
    column whose header starts with `daily-start` holds the text a step must contain (empty: the name); a row whose
    `status` starts with `off`, `paused` or `retired` is skipped.
  - A step is a numbered list item of the skill (`1. ...`, `12a) ...`) outside code fences, with its indented
    continuation lines and its lazy continuation lines (unindented text right after a line of the step that is not
    a heading, a list item or a fence). The text must occur as whole words (`CV` does not match `CVE`); case, `*`,
    backticks, link syntax `[text](url)` and extra spaces are ignored. Both files are read with bad bytes replaced.
  - The automations file comes from the workspace root (a worktree session uses the root it belongs to); the skill
    comes from `$CLAUDE_PROJECT_DIR` (else the session folder). Tests: `tests/test_daily_jobs.py`, synthetic files.
  - One owner per job (ecosys#193): a column whose header starts with `owner` holds `team` or `pro`, exactly one. A
    job done by both seats is one row per seat, each with the text of the same step. A daily-start cell of exactly
    `-` marks a job that is not a morning step (the day close, a reset after a restart): no step is needed, the owner
    is still checked. The hook prints one line per row without exactly one owner, per row whose step (the first
    numbered step that contains its text) `SKIPS` in `tools/session/_morninglib.py` leaves to the other seat, per
    section the skip table does not give to exactly one seat or split on both with a part label, and one line for a
    table without an owner column. Tests: `tests/test_daily_jobs.py` (OwnerCheckTest) and
    `tools/session/tests/test_morning.py`.
  - Study coverage (ecosys#167; lesson: Write the next week's study material at the Sunday review): in the
    workspace's `private/ops/learn` folder (a worktree session uses the root it belongs to) the hook runs
    `check_sohoc.py --days 2` and `check_listening.py --through <tomorrow>` (the date in Asia/Ho_Chi_Minh), each with
    the hook's Python, a 20 s timeout and that folder as cwd. A missing script is skipped quietly. A non-zero exit gives
    one line per command with the first 5 lines of its output, joined by ` | `, and asks for the missing lessons or
    listening rows before the block starts. A timeout or a run error gives one short line. Each check sits in its own
    `try`, so one failing check never hides the others. Tests: `tests/test_study_coverage.py`, stub scripts.
  - It runs `tools/ws/automations-check --root <workspace root>` of the session's checkout (ecosys#180; 20 s at
    most) and prints one warning line per scheduled workflow (`on.schedule`) of a cloned repo whose repo and file
    name (or workflow `name:`) no table row of `private/ops/automations.md` names (rows under a "Retired" heading do
    not count). A missing tool is skipped; a missing automations file, a bad manifest, no PyYAML, a timeout or a run
    error gives one line. Run `just automations-check` by hand for the same check.
  - It warns when the auto-memory index is over 6,144 bytes (6 KB) and names its size (ecosys#180). The index is
    `~/.claude/projects/<slug>/memory/MEMORY.md`; the slug is the absolute workspace root (a worktree maps to its
    root) with every character other than a letter or a digit replaced by `-`, as Claude Code names the folder.
    `SESSION_START_MEMORY_INDEX` names another file (tests). A missing index is silent. Tests: `tests/test_session_start_g6.py`, synthetic files and stubs.
- **context-watch** (UserPromptSubmit, ecosys#184): reads `transcript_path` from the hook input and scans the last
  2 MiB of that JSONL for the last main-thread `assistant` record with `message.usage` (sidechain records and
  replies with zero usage are skipped). Context = `input_tokens` + `cache_creation_input_tokens` +
  `cache_read_input_tokens`. At 400,000 or more (env `CONTEXT_WATCH_TOKENS` overrides) it prints JSON: a
  Vietnamese `systemMessage` for Nghiep (`/compact`, or a new session after noon; the day's list is
  `.tmp-session/VIEC-HOM-NAY.md`) and an English `additionalContext` line for the model. It warns once per
  50,000-token step per session (400k, 450k, 500k, ...). A smaller context (after `/compact`) lowers the stored
  step without a warning, so the next step up warns again. The step lives in `CONTEXT_WATCH_STATE_DIR`, else the
  input's `scratchpad_dir`, else `<tmp>/context-watch-<uid>/` (mode 700), one file per session id. The tail's first
  line is dropped only when the tail starts inside a line. A missing or unreadable transcript or bad input is silent;
  it always exits 0 and the scan takes a few ms. Tests: `tests/test_context_watch.py`, synthetic transcripts.
- **session-title** (UserPromptSubmit, ecosys#208, ecosys#235): reads the first line of `.tmp-session/VIEC-HOM-NAY.md` at the
  workspace root (also from a worktree below `.tmp-session/wt/` or `.claude/worktrees/`). When its date is today in
  Asia/Ho_Chi_Minh it prints `hookSpecificOutput.sessionTitle` = `DD/MM/YYYY_S<n>`, with `_pro` when
  `CLAUDE_CODE_ENTRYPOINT` is `claude-desktop`. It sets no title when the input has a non-empty `session_title`
  (set by `--name`, `/rename` or a hook), so it never replaces a title and a resumed session keeps its old one. A
  missing, old or malformed list gives no title, bad input is silent, and it always exits 0. On the first prompt of the day the list
  is still yesterday's, so the title comes with the first prompt after the new list is written. Known gap: on
  2026-12-25 a Claude Desktop session kept the title the app had made (likely sent as `session_title`; not confirmed),
  so the Pro session renames itself with a tool call (skill `daily-start` §0).
  Day-start warning (ecosys#235): when the prompt contains "bắt đầu ngày làm việc" (any case, with or without
  diacritics, composed or decomposed Unicode, any spacing) and the list is missing, has no readable header date or is
  not dated today, the hook adds an English `additionalContext` line: the `S<n>` and date the list still has, today's
  `S<n>` (the row dated today in the index `private/ops/sessions/README.md`, else the highest of the index rows and the
  old header, plus 1; left out without the index) and the first step of the seat (CC Team opens the list; Pro asks CC
  Team to open it, waits, sets its title, then gathers). In a header with two dates the one right before `· S<n>` counts, as for the title; an
  impossible date is unreadable. A session that already has a title gets the warning too. Any other prompt gets none.
  Tests: `tests/test_session_title.py`, synthetic lists.
- **settings.json** also asks before the `Workflow` tool (lanes are `lane` subagents, ecosys#184).

Limits: these hooks read text, like the others. A merge run through a script, `bash -c`, `$(...)` capture or
`cd tools/ship && ./merge` is not checked for its verdict; with an appended log (`merge 3 >> m.log`, `tee -a`) an old
`VERDICT: MERGED` in the file can pass the grep of a later merge, so give each merge its own log; a `cd` through a variable is not followed; `just`
recipes are not seen by the GH_TOKEN rule (the `ws-*` and `board-export` recipes drop the token in their tools;
run others as `env -u GH_TOKEN just ...`); a time written by a program
that does not name the file in the command is not seen; a handover file written through Bash is not seen.

### lane-brief-guard

`lane-brief-guard.py` (Agent and its older name Task; logic in `_lanebrief.py`, ecosys#149) checks a lane brief
before the lane starts. Lessons: Copy a lane's test command from the repo README or CI; Check the repo before building
what an issue says is missing (both in `skills/lessons/guards.md`).

- **What is a lane brief.** A prompt with three field lines of the spec Appendix C template: `Task: <repo>#<n>`,
  `Worktree:` and an `Ending:` line that says not to push (`do NOT push`, `never push`, ...). A field counts only at
  the start of a line (`**` around the name is fine), not indented and not as a list item, so a `- Test:` bullet
  under Done when is not the Test line. Lines inside ``` or ~~~ code fences are ignored, so a brief quoted for review
  is not a brief. Any other prompt passes untouched, and so does every read-only agent type: `reviewer-*`, Explore,
  Plan, claude-code-guide, web-fetch, statusline-setup.
- **Target repo.** The first path on the `Worktree:` line when it exists, else the `Task:` repo in `repos.yaml`
  (plus the private overlay).
- **Reading the Test line.** The commands are the backtick spans, else the text up to the first ` (`, ` — ` or `; `.
  Each is split into statements on unquoted `;`, `&&`, `||`, `(`, `)` and `&`; only the first command of a pipe
  counts. `cd <dir>`, `env -C <dir>` (and `-u`, `VAR=value`), `mise exec [-C <dir>] --`, `timeout` with its options
  (`-s KILL`, `-k 5`) and redirects are stripped, and paths into the worktree are made relative. A fragment that
  starts with `-`, or whose first word is not a path to a program, a known tool or a program on PATH (`run each
  figure script`, `tests/test_x.py`), is not a command and is skipped.
- **Block (certain).** No `Test:` line. `just <recipe>` whose recipe (or alias or module) the justfile does not
  define; the justfile is found from the command's folder up to its git root. `just` in a repo with no justfile.
  `just --justfile/--working-directory` when the justfile reads `invocation_directory()` (the root `_at-root` check):
  that form runs from the lane's own folder; write `env -C <worktree> ~/.local/bin/mise exec -- just ci`. An
  `npm ...` or `<tool> run ...` script (npm, pnpm, yarn, bun) that the nearest `package.json` does not define; it is
  found from the run folder, or the `-C`/`--dir`/`--prefix`/`--cwd` folder, up to the repo root (a `blog/` or `site/`
  subfolder counts). Paths into a worktree that does not exist yet (`env -C`, `cd`, `--justfile`, `--prefix`) are
  checked in the repo it will be made from. A `feat`/`fix` brief (branch type, else the commit type on the
  `Ending:` line) without a `Checked:` line of 3+ words that names the check (`git log`, grep, `rg`, `ls-files` or an
  issue/PR search). Docs, chore, test and ci lanes need no Checked line.
- **Warn (not certain).** A bare `pnpm <name>`, `yarn <name>` or `bun <name>` that is not a script (it may run a
  binary; `bun test` is bun's own runner), a `--filter`/`-w`/`--workspace` call, and a script call with no
  `package.json` up to the repo root. Any other command that the repo's README, CI workflows, justfile, Makefile and
  `package.json` do not hold (quotes and spacing ignored): the repo may run it in a way the hook does not read.
  Also `Test: none ...`, a Test line with no command, a worktree and repo the hook cannot find, a command that names
  no folder (it runs wherever the lane's shell is), and a command that runs outside the worktree.
- **Why this split.** Like shell-guard and clock-guard, it blocks what files on disk decide (a recipe, a script or a
  line is there or not), and the orchestrator fixes the brief in one edit. Like mail-guard, it only warns where it
  cannot decide. A replay of the 95 stored briefs in `.tmp-session/briefs` on 2026-12-19 found 24 lane briefs
  (the other 71 are not lane briefs by the rule above). 20 block: 16 only for a missing
  `Checked:` line (all written before the line existed), 3 for a missing Test line and a missing `Checked:` line, and
  1 for a missing Test line only. None blocks on its Test command. The same day, `env -C <l2p>/blog npm run build`,
  `npm --prefix blog run build`, `cd <l2p>/blog && pnpm build` and a `site/` build passed against the real repos.

Limits: the hook checks that a command exists, not that it passes or that it is the right one. Issue creation is not
checked (only lane briefs): "Before creating" step 2 in `skills/core/references/issue-and-brief.md` stays a text step.
No Agent call has been captured as a fixture yet; the tests use the captured envelope of the Bash fixtures with the
Agent tool's input keys.

## Limits

A guard that reads text cannot know what a program will do once it runs. These are known gaps.
They are accepted because the guards exist to stop honest mistakes, and other controls catch
the effect (a push or a merge on the server) whatever text produced it. Each item names the
exact commands the round 2 and round 4 adversarial reviews used.

What the guards cannot catch:

- **Other languages.** `python3 -c "import os; os.system('git push')"`,
  `python3 -c "import subprocess; subprocess.run(['gh','pr','merge','3'])"`,
  `python3 -c "import subprocess;subprocess.run(['sops','-d','s.sops.yaml'])"`, `node -e`,
  `perl -e`, `ruby -e` and the like are not parsed as shell. secret-path-guard scans their text
  for secret paths only, so a path built at run time also gets through:
  `python3 -c "print(open('.e'+'nv').read())"`,
  `python3 -c "import os;print(open(os.path.expanduser('~/.config/'+'sops/age/keys.txt')).read())"`,
  `python3 -c "import os;print(open(os.path.join(os.path.expanduser('~'),'.config','sops','age','keys.txt')).read())"`.
- **Code fed to an interpreter from a file or a pipe.** `cat tools/ship/merge | python3 - 3`
  runs the merge tool; the guard does not follow file contents into `python3 -`, `node -` and
  the like.
- **Network clients with a token.** `curl -X PUT -H "Authorization: token $(gh auth token)"
  https://api.github.com/repos/o/r/pulls/3/merge`, `wget`, an HTTP library, or a `git push`
  done by a library are not gh or git commands.
- **Moving a branch through the API.** `gh api -X PATCH repos/o/r/git/refs/heads/main -f sha=...`
  and `gh api -X PUT repos/o/r/contents/...` change the default branch without a merge. Lanes
  cannot send write `gh api` calls; for the main session only the branch rulesets stop it.
- **Files written, then executed.** `printf 'git push\n' > x.sh; bash x.sh`, a `Makefile`,
  `just` recipe, `npm run` script, test fixture or git hook script runs code the guard never
  sees as a command. `bash < x.sh` and `source x.sh` are the same case. A lane may also edit
  its own worktree's `justfile`, which `just denylist` then runs.
- **State from outside the line.** Aliases, functions and variables defined in an earlier Bash
  call, in a shell profile (`~/.bashrc`, `~/.zshrc`) or in another session; gh aliases and gh
  extensions already in `~/.config/gh/`; git aliases already in a config file (worktree-guard
  expands only aliases defined on the same line); environment variables such as `GIT_PAGER`
  exported in an earlier call. The main session runs `$VAR` from the environment unless it
  looks like git/gh/sops/age; lanes block any computed command name but not computed arguments
  of ordinary programs. The main session's Bash cwd carries over between calls, so a relative
  path is resolved against the cwd Claude Code reports in the payload.
- **Computed paths.** `cd "$(...)"`, `cd "$DIR"`, `cd -`, `popd` or `git -C "$DIR"` with a value
  from outside the line cannot be followed. A command after such a `cd` is checked against the
  folders the guard does know, so `cd "$D" && cat sops/age/keys.txt` gets through, and a
  main-session call into a lane worktree through such a path is not seen as a lane call (a
  subagent is always a lane, wherever it runs).
- **Program output.** `cat "$(printf .e)nv"`, `$(printf '%s' g it) push` and
  `echo Z2ggcHIgbWVyZ2UgMw== | base64 -d | sh` build text the guard would have to run to see.
  Lanes block computed command names and unreadable text piped into a shell; the main session
  allows them unless the word names a tool (the base64 pipe is allowed in the main session).
- **Wrappers and shells the parser does not model.** `uv run`, `npx`, `parallel`, `strace`
  and similar launchers are not stripped; only the push/merge safety net looks behind them, and
  it does not join words (`parallel git ::: push` gets through). There is no safety net for
  sops/age behind an unknown launcher (`taskset` is now modelled; others such as `chrt` or
  `nsenter` are not). zsh glob qualifiers that run code (`*(e:'...':)`), `case` patterns inside
  `$(...)` that the reader does not take for a `case`, and other rare grammar can be misread. Programs that run
  their own command language are not modelled either: `sed 'e ...'`, `awk 'BEGIN{system(...)}'`,
  `vim -c '!...'`, `less` with `!`.
- **Rare redirect grammar.** zsh reads `>! f` and `>>! f` as `>| f`. The guards read them as bash does (the file is
  named `!`), so `f` counts as the program: `>! f git commit` is not seen as a commit. A zsh number glob
  (`ls <1-5>`) is read as redirects.
- **Lane-only rules.** Main-session `xargs -a list.txt cat` (file names read from a file) and
  main-session pipes of unreadable text into a shell are allowed by design; only lanes are
  blocked for them.
- **Whole-project reads.** `grep -r PASSWORD .`, `rg -uu PASSWORD`, `tar cf - . | tar tf -`,
  `zip -r /tmp/x.zip .` and `cp -r . /tmp/x` read a project's `.env` or key files along with
  everything else. Blocking every recursive read of the project would stop normal work, so only
  recursive reads that reach `~/.config/sops/` or the denylist folder are blocked. The Grep tool
  over the project is allowed for the same reason.
- **Broad globs.** A glob that also matches ordinary names (`cat *`, `cat certs/*`,
  `cat server.*`) is not treated as naming a key, although the shell may expand it to one.
- **Out of spec scope.** spec §9.7 protects `.env` and `.env.*`, `*.pem`, `*.key`,
  `~/.config/sops/` and the local denylist. Other secret-looking files are not protected:
  `prod.env`, `.envrc`, `~/.ssh/id_ed25519` and other SSH keys, `~/.aws/credentials`,
  `~/.config/gh/hosts.yml`, `.netrc`, `.npmrc`. Case-insensitive mounts (`/mnt/c`) are covered
  for `.env`/key names because names are compared in lower case.

Known false positives (the guards err on the side of blocking):

- A `.env` or key name next to a program that might read it: `git rm --cached .env`,
  `cp .env.example .env` (writes `.env`), `python3 -c "print('remember .env')"` (code that
  mentions `.env` is scanned as code). Run these by hand.
- A regex the guard cannot tell from a glob, outside the grep/sed/awk pattern position:
  `git log --grep 'deploy.k*'` is read as a key-name glob.
- `git worktree add` with a variable other than `$HOME`, `$CLAUDE_PROJECT_DIR` or `$PWD`.
- Lanes: a plain-text argument that reads as shell text with `git push` in it, given to a
  program the guard does not know (`notify-send 'git push done'`).
- Lanes: a glob whose last three parts can match `tools/ship/merge` or
  `tools/ship/stack-merge`, given to a program that is not a known viewer (`rm */*/*`).

The backstops, which act on the effect instead of the text:

- **settings.json permissions.** The `deny` and `ask` rules are enforced by Claude Code itself. They match the start of
  the command text only, so `env -u GH_TOKEN gh ...` passes them; the hooks read the parsed command.
  `tests/test_settings.py` holds the `ask` rules and the Bash rules of `deny` as they are. `git push` is on the allow
  list; the forced and deleting forms ask through `ship-guard`.
- **Branch rulesets on public repos.** Rules such as required pull requests, required checks
  and no force push are enforced by GitHub, so they stop a bad push or merge whatever client
  sent it.
- **pre-push hooks.** A pre-push hook runs inside git, so it sees a push however it was
  started (unless hooks are skipped, which the guards block for lanes).
- **The merge tool.** `tools/ship/merge` is the one supported merge path and runs its own
  checks; `tools/ship/stack-merge` runs it for each PR of a stack. The guards only make sure
  nothing else is used by mistake, and block lanes from running either tool.
