# Chrome and connector recipes (token diet)

Steps that worked on 2026-12-16, so the main session does not rediscover them. Use them before any trial and error.
Each recipe says how to prove the step worked.

## General

- One `browser_batch` per page: act, wait, then one check. Screenshot at `scale` 0.4–0.6, and only when the layout matters.
- Read with a small script, not with `get_page_text` on a whole page. Ask the page for the two or three values you need.
- A tab that reports 0x0 or "asleep" is lost. Open the address in a new tab. A half-filled form in it is usually gone.
- Open a form only when you will submit it in the same pass.
- `file://` pages do not open. Serve the folder instead, on this machine only:
  `python3 -I -m http.server 8765 --bind 127.0.0.1`, in the background.
- `file_upload` reads only the workspace. Copy a file from another drive into `.tmp-session/review/<topic>/` first.
- After a click that sends or publishes, reload and read the result before you click again.

## LinkedIn

- Posts to comment on: open the company or author page (`/company/<name>/posts/?feedView=all`), not the keyword search,
  which returns small accounts. Read each page with this script (about 1,300 characters instead of 4,500):

  ```js
  (()=>{const t=document.querySelector('main').innerText;return t.split(/\nFeed post\n/).slice(1,4).map(p=>p.replace(/\s+/g,' ').slice(0,420)).join('\n---\n')})()
  ```

- Sixteen good drafts beat twenty weak ones. Skip sales posts, event sign-ups and posts older than 48 h.
- New comments on own posts: `/notifications/?filter=all`, then open only the posts it names.
- CV for an Easy Apply form: upload it at `/jobs/application-settings/`, which has a file input. The form then offers it first.
- The number fields take digits only. Untick "Follow" unless Nghiep asked for it.
- Comment on a post: accept only a container with exactly one "Feed post", check a key phrase, then send.
  Find the post by its first sentence, open the editor with the button labelled "Comment" inside that post, read the
  comments already there so the draft adds something new, and compare the typed text with the approved draft before
  sending. Never click by screen position.
- An invitation with a note: start from the person's profile (More, Connect, Add a note). Connect on a company's People
  page sends at once.
- Numbers of own posts: `/analytics/post-performance/` lists every post with impressions, reactions, comments and reposts
  in one table. Press "Load more", then read the table. No export is needed. Custom dates: `/analytics/creator/content/`.

## X

- Compose on `/home`, in the text area that shows the prompt. `/compose/post` opens a second editor, and the text and the
  image can land in different ones. Check text, image and alt text in one screenshot, then post.
- Reply with the blog link through `/intent/post?in_reply_to=<id>`. The link card moves the button: find it again before the click.
- Ids: read them from `/search?q=from:<handle>&f=live`. The page script blocks long digit runs, so print them in groups of four.

## Messages

- Before you propose a nudge or a reply, read the live thread. A record can be days behind it.
- Type one line per `type` action and use `shift+Enter` between lines. A plain newline sends the message.
- The attach input changes place once there is text. Open the plus menu, then find the file input.

## Community posting packs

- Serve the pack folder, open the paste page, press Copy for a block, then `ctrl+v` in the editor. Do not print the post in the chat.
- Wait 2 s between Copy and `ctrl+v`. A shorter wait once pasted the block before it.
- Many posts of one shape: add three fixed buttons to the paste page (title, joined body, answers), so every click has a
  known coordinate. Then one batch per post does it all: paste, upload, check, publish, first comment.
- Put a script check before each submit: compare the title start, the lengths and the file names, and throw on a mismatch.
  A thrown error stops the batch, so a wrong draft is never published. 11 posts took 10 minutes on 2026-12-16.
- After Publish, wait for the address to change (up to 20 s). Never press it twice.
- The editor of a published post keeps its image and files: change only the sentence that is wrong, save, and read it back.
- Proof: the length of the editor text equals the length computed from the pack file.
- Code goes into the first comment.

## Reposts (LinkedIn + personal Facebook)

Not run yet: correct this recipe after the first post.

- Check both profiles for the first line of the post. Found → already posted, so stop and log it.
- LinkedIn first: image and `Alt (EN)`, then the text from the paste page, then publish. Open the new post, and paste
  `LinkedIn comment` as the first comment.
- Facebook next, on the personal profile (his own name, audience Public), not the Page: same image, `Facebook (VI)`, then
  `Facebook comment`.
- Blank lines matter in both editors: compare the text length with the pack before each submit.
- The daily share of the Page post stays a separate step.

## Gmail and GitHub

- Mail: one query per question, with senders excluded and `THREAD_VIEW_MINIMAL`. Open a thread only when you need its body.
  The connector leaves out spam: when a promised mail is missing, open `#spam` in Gmail in Chrome.
- Before sending a mail from Chrome, read the signature that Gmail adds and remove it when it is out of date.
- Before typing a body, check that the focused element is labelled "Message Body" (the writing-assistant box sits
  below it), then compare a hash of the typed body with the approved text.
- After sending, read the same thread again 5 to 10 minutes later for a bounce. Until then report "sent, delivery not
  confirmed".
- Run raw `gh` and `git push` with `env -u GH_TOKEN`; `tools/ship/merge` and `just ws-*` drop it themselves.
- Push from the repo's own clone, in a command that names no worktree path (the ship guard reads such a command as a lane).
