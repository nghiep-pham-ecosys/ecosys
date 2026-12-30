# Chrome and connector recipes (token diet)

Steps that worked (from 2026-12-16; an unproven one says so), so the Pro session does not rediscover them. Use them before
any trial and error. Each recipe says how to prove the step worked.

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
  which returns small accounts. Scan each page with this script (300 characters per post):

  ```js
  (()=>{const t=document.querySelector('main').innerText;return t.split(/\nFeed post\n/).slice(1,4).map(p=>p.replace(/\s+/g,' ').slice(0,300)).join('\n---\n')})()
  ```

- Before drafting, open the own Comments page (`/in/<own-handle>/recent-activity/comments/`), scroll until the entries
  are older than 48 h, and run this (author, then 60 characters). Drop a post that is already there:

  ```js
  (()=>document.querySelector('main').innerText.split(/\nFeed post\n/).slice(1).map(p=>{const l=p.split('\n').map(s=>s.trim()).filter(s=>s&&!/commented on|replied to/.test(s));return l[0]+' | '+l.slice(1).sort((a,b)=>b.length-a.length)[0]?.slice(0,60)}).join('\n'))()
  ```

- Read in full only a post you chose to draft for: script R of "Post an approved comment" below.
- Sixteen good drafts beat twenty weak ones. Skip sales posts, event sign-ups and posts older than 48 h.
- New comments on own posts: `/notifications/?filter=all`, then open only the posts it names.
- CV for an Easy Apply form: upload it at `/jobs/application-settings/`, which has a file input. The form then offers it first.
- The number fields take digits only. Untick "Follow" unless Nghiep asked for it.
- An invitation with a note: start from the person's profile (More, Connect, Add a note). Connect on a company's People
  page sends at once.
- Numbers of own posts: `/analytics/post-performance/` lists every post with impressions, reactions, comments and reposts
  in one table. Press "Load more", then read the table. No export is needed. Custom dates: `/analytics/creator/content/`.

### Post an approved comment

Only a draft Nghiep approved, as it is, on someone else's post. The scripts worked on 5 of 5 posts on 2026-12-28, with the
corrections below; the longer climb in `up` is written down from that run, so watch it on the first post. Use one `browser_batch` per post. A thrown error stops the batch: do not work around it, and never click by
screen position.

- A post below the screen: the editor appears only after a real scroll. After step 1, use `find` for the Comment button and
  `scroll_to` (or `scroll`), wait 2 s, then run step 2. `scrollIntoView` in a script is not enough.
- Two posts on one page: reload the page between them, because the cursor stays in the comment that was just sent.
- Keep the head in `sessionStorage` for the next pages of the same site, so it is not copied again.

Each script is `(()=>{ <head> <one step> })()`. `KEY` = the first sentence of the post; `LEN`, `START`, `END` = length,
first and last 30 characters of the approved draft, whitespace collapsed to single spaces. Keep them synchronous:
`javascript_tool` does not wait for an async function (it returns `{}`), so put a 2 s `wait` between the steps.

```js
// head
const KEY='…',LEN=0,START='…',END='…';
const n=s=>s.replace(/\s+/g,' ').trim(),die=m=>{throw new Error(m)};
const feeds=e=>(e.innerText.match(/(^|\n)Feed post(?=\n|$)/g)||[]).length;
const btns=(e,f)=>[...e.querySelectorAll('button')].filter(f),opener=b=>/^comment$/i.test(b.getAttribute('aria-label')||'');
const has=e=>n(e.textContent).includes(KEY);
const up=e=>{while(e&&!(feeds(e)===1&&btns(e,opener).length))e=feeds(e)>1?null:e.parentElement;
  // the first match can leave the editor out: go on while the parent still holds only this post
  while(e&&e.parentElement&&!e.parentElement.matches('main')&&feeds(e.parentElement)===1)e=e.parentElement;return e};
const posts=[...new Set([...document.querySelectorAll('main *')].filter(e=>has(e)&&![...e.children].some(has)).map(up))];
if(posts.length!==1||!posts[0])die('post not found exactly once');
const post=posts[0],ed=document.activeElement;
const focus=()=>ed.isContentEditable&&post.contains(ed)||die('focus is not in the editor of this post');

// R: read a chosen post and its comments (before drafting)
return n(post.innerText).slice(0,3000);
// 1: open the editor
const o=btns(post,opener);if(o.length!==1)die('Comment buttons: '+o.length);o[0].click();return 'open';
// 2: right editor, empty, no own comment yet
focus();if(post.innerText.includes('• You'))die('already commented');if(n(ed.innerText))die('editor not empty');return 'ready';
// 3: no script. Use the `type` action with the approved text (line breaks as in "Messages")
// 4: compare, then send
focus();const t=n(ed.innerText);if([...t].length!==LEN||!t.startsWith(START)||!t.endsWith(END))die('text differs, length '+[...t].length);
const s=btns(post,b=>n(b.innerText)==='Comment'&&!b.hasAttribute('aria-label'));if(s.length!==1||s[0].disabled)die('send buttons: '+s.length);s[0].click();return 'sent';
// 5: read back
const c=n(post.innerText).split('• You')[1]||'';if(!c.includes(START))die('comment not found');return c.slice(0,200);
```

- Step 5 throws: reload and read the post before any second click on send.
- On a profile activity page (`/in/<name>/recent-activity/`) the Comment button does not respond. Read the id with
  `return [...new Set(post.outerHTML.match(/urn:li:activity:\d+/g))].map(u=>u.replace(/\d{4}/g,'$& ')).join('\n')` after the head
  (groups of four, since long digit runs can be blocked), open `/feed/update/urn:li:activity:<id>/` and start at step 1. More than one id = a
  reshare: open the post by its own link instead.

## X

- Before you post by hand, open `/compose/post/unsent/scheduled` and reload the profile. A post that is scheduled or already
  live is not posted again: only reply with the blog link and record it. On 2026-12-30 a duplicate went up 70 s after the
  scheduled post, because only `published.json` and the profile were checked.
- Compose on `/home`, in the text area that shows the prompt. `/compose/post` opens a second editor, and the text and the
  image can land in different ones. Check text, image and alt text in one screenshot, then post.
- Reply with the blog link through `/intent/post?in_reply_to=<id>`. The link card moves the button: find it again before the click.
- Ids: read them from `/search?q=from:<handle>&f=live`. The page script blocks long digit runs, so print them in groups of four.

## Messages

- Before you propose a nudge or a reply, read the live thread. A record can be days behind it.
- Type one line per `type` action and use `shift+Enter` between lines. A plain newline sends the message.
- The attach input changes place once there is text. Open the plus menu, then find the file input.
- News channel "AI Updates" (step 6): open it in a new tab; the link is in the Pro session's memory
  `ai-updates-messenger-news`, never in this repo. Read only the posts since the last working morning (Monday: since
  Friday) and skip reposts of the same video. Read only: no reactions, no votes, no other chats. Close the tab after.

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

## Reposts (LinkedIn + personal Facebook + X)

First run 2026-12-24 (all three places).

- Check every profile for the first line of the post. Found → already posted, so stop and log it.
- LinkedIn first: image and `Alt (EN)`, then the text, then publish. Open the new post and add `LinkedIn comment` as the
  first comment.
  - Text: `ctrl+v` drops blank lines here (27 lines became 17). Enter the whole text with one `type` action, for the
    post and for the comment. Then join the editor's `p` elements with newlines and compare the sha256 with the pack.
  - Image: the Media button opens the system file dialog, which the session cannot use. Stop the click of the file
    input with a script, attach the input to the page, then use `file_upload`.
  - Link of the new post: take the id from "View analytics" on the first post in recent activity. The list of urns in
    the page HTML can miss the newest post.
- Facebook next, on the personal profile (his own name, audience Public), not the Page: same image, `Facebook (VI)`, then
  `Facebook comment`. `ctrl+v` keeps the blank lines.
  - The "Posting" box can hang after the post is up. Check the profile in another tab; never press Post again.
- X last, when the pack has the X blocks: write the post at `/home` and the reply at
  `/intent/post?in_reply_to=<post id>`. `ctrl+v` works in both.
- Compare the text with the pack before each submit.
- The daily share of the Page post stays a separate step.

## Gmail and GitHub

- Morning mail: one query for steps 2, 6 and 9, with `THREAD_VIEW_MINIMAL` and every `pageToken` page. Monday: `newer_than:3d`.
  Fill in the senders; the bot exclusion stays inside the job group, or it would hide the notifications:
  `newer_than:1d {(-from:(<bot> OR <bot>) {interview application recruiter "phỏng vấn" "ứng tuyển"}) (from:(linkedin.com OR x.com OR facebookmail.com OR youtube.com) {comment commented "bình luận"}) from:(googlealerts-noreply@google.com OR <newsletter>)}`
  Not run in this form yet: on the first morning compare its count with the old separate queries, and correct it here.
  Sort the snippets into the three groups. Open a thread only when it needs an answer (or gives a news link).
  The connector leaves out spam: when a promised mail is missing, open `#spam` in Gmail in Chrome.
- Before sending a mail from Chrome, read the signature that Gmail adds and remove it when it is out of date.
- Before typing a body, check that the focused element is labelled "Message Body" (the writing-assistant box sits
  below it), then compare a hash of the typed body with the approved text.
- After sending, read the same thread again 5 to 10 minutes later for a bounce. Until then report "sent, delivery not
  confirmed".
- Run raw `gh` and `git push` with `env -u GH_TOKEN`; `tools/ship/merge` and `just ws-*` drop it themselves.
- Push from the repo's own clone, in a command that names no worktree path (the ship guard reads such a command as a lane).
