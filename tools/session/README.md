# Session tools (`tools/session`)

Python 3.12, stdlib only. Executables have no extension; their logic lives in a sibling `_<name>lib.py`. Tests:
`tools/session/tests` (synthetic data in temp folders).

| Recipe | Tool | Does |
|---|---|---|
| `just morning` | `morning` | Gather every local fact of the morning report in one run: at most 15 lines, detail in `.tmp-session/morning-<date>.md` |
| `just tokens` | `tokens` | Claude Code token use per session, by seat and workspace; chat only, writes nothing |
| `just day` | `daylist` | Append one line to a block of the day's list under a file lock; the only way to write the list |

## `just day`: write the day's list

`.tmp-session/VIEC-HOM-NAY.md` is shared by the CC Team session and the Pro session. Once the list exists, every
session writes it only with this command, never with a whole-file edit. A whole-file edit can drop a line the other
session wrote a moment before.

```
just day team "PR #12 opened"            # - 09:05 PR #12 opened        (TEAM block)
just day pro "✅ post shared — <link>"    # - ✅ 09:05 post shared — <link> (PRO block)
just day decisions "approve post 3"      # - 09:05 approve post 3       (Nghiep's decisions)
```

- Blocks: `pro` (between `<!-- PRO:BEGIN -->` and `<!-- PRO:END -->`), `team` (`<!-- TEAM:BEGIN -->` ...
  `<!-- TEAM:END -->`) and `decisions` (`## Nghiep's decisions` up to the next heading). Without markers, `pro` and
  `team` fall back to the `## CC Pro` and `## CC Team` headings.
- The line goes after the last non-blank line of the block. The time is `HH:MM` from the clock in Asia/Ho_Chi_Minh;
  there is no time argument. A leading status mark (✅ 🔄 ⏳ ⛔ 🙋) goes before the time, as in the template.
- Lock: an exclusive `flock` on the sibling `.tmp-session/.VIEC-HOM-NAY.md.lock`. Inside the lock the tool re-reads
  the list, inserts the line and swaps the file in with `os.replace`. No other line changes, the file mode is kept.
- A missing block exits 1 with a message and leaves the file as it was. `--create` adds the block before
  `## Phiên sau bắt đầu từ` (or at the end). A missing list exits 1: create it first (skill `session`).
- The list defaults to the workspace that holds the checkout, so a run from a lane worktree writes the root list.
  `--file PATH` writes another list (tests, another date). A header date that is not today prints a warning.
- To change a line (an item goes from 🔄 to ✅), append a new line; the newest line of an item is its state.
