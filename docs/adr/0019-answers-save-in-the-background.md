# 0019. Answers save in the background; short saints are signed off in lists

Accepted 2027-01-01. Lives in `audit_queue.js`, `audit_pages.js`, `audit.py`.

**Context.** One person checks everything, thousands of questions. A save rebuilds and checks the whole data set, which takes
seconds, and each question waited for it. About 1,800 confirmed saints have no life, nothing disputed and at most 6 facts.

**Decision.**

- An answer goes into a waiting list in the page and the next question appears at once. One save runs at a time and takes
  everything waiting. A refused save is split in halves until the bad answer is alone; that one comes back with the reason.
  While the site can't be reached answers wait, and closing the page asks first.
- A save replies with what each key said before, and undo saves that back. Where that isn't known (the reply was lost) the
  answer stands, and the page says so.
- Undo never claims what isn't so. It sends along what its answer wrote, and the site refuses if the file says something else
  by now. It also refuses to take back a pair that the database has joined, or any pair answer while saints are being written,
  as a run reads the decisions when it starts. An icon becomes approved again only if it passes what an approval does.
- Short saints are signed off 20 to a page, every fact and its source shown. It is the same `checked:` decision for each saint,
  so one that changed meanwhile is refused alone. What is unticked stays unchecked.

**Rejected.** Rebuilding only what a decision changes: much code that must agree with the full build in every case, for a wait
nobody sees once saving is in the background. A separate fast screen: a second copy of the question pages. Folding facts away
in the lists: a sign-off covers what was seen.

**Consequences.** The page can be ahead of the data, so it keeps count of what is answered but not read back. Undoing a saved
answer still waits for a rebuild. Undo forgets on reload and stops at a join, a separation or the end of a run. Icons are saved
one at a time, another way, and undone that way too. Two questions must share all their decision keys or none. Only the
waiting list has tests; the pages are checked by clicking through.
