# `/write-plan review <PR#>`

Answer the owner's review comments on a design doc pull request: reply to
questions, edit the doc for changes, push, resolve the threads you handled.
The doc stays a draft; the merge is the owner's.

## 1. Find the threads

When the permission check refuses a `gh api` call for the braces in
`{owner}/{repo}`, write the repository from `git remote get-url origin`
in their place (`repos/<owner>/<repo>/...`).

1. `gh api repos/{owner}/{repo}/pulls/<PR#> --jq '"\(.state) \(.title) | \(.head.ref)"'`
   and its files `gh api repos/{owner}/{repo}/pulls/<PR#>/files --jq '.[].filename'`.
   The pull request is open, its title is `Plan: <name>`, and its files include
   `docs/plans/<name>.md`; otherwise stop and say what it is. Its branch can
   have any name: a cloud session opens it from the branch it was given.
2. A clean working tree, then note the current branch and check out the
   pull request's: `git fetch origin <branch>`, `git checkout <branch>`,
   then `git merge --ff-only origin/<branch>`. When the merge refuses, the
   local branch has commits the pull request lacks: stop and say so. You
   return to the noted branch in section 4.
3. The threads, then the text of their comments:

   ```bash
   gh api repos/{owner}/{repo}/pulls/<PR#>/ccr/review_threads
   gh api --paginate repos/{owner}/{repo}/pulls/<PR#>/comments --jq '.[] | {id, user: .user.login, path, line, in_reply_to_id, body}'
   ```

   Each thread gives `resolved`, `outdated`, `path`, `line` and its
   `comment_ids` in order; the first id names the thread in section 3.
   A thread is yours to handle when it is not resolved and its last comment
   does not start with `**Claude:** `, `**Antigravity:** ` or `**Vibe:** `
   (an answered thread waits for the owner). A comment on an outdated line
   (`outdated`): find the passage by its words in the current doc.
4. The owner's other words: general comments on the pull request
   (`gh api --paginate repos/{owner}/{repo}/issues/<PR#>/comments`) and the
   text of submitted reviews
   (`gh api --paginate repos/{owner}/{repo}/pulls/<PR#>/reviews`).
   One is yours to handle when no later comment starts with `**Claude:** `,
   `**Antigravity:** ` or `**Vibe:** `. You answer it with
   `gh api repos/{owner}/{repo}/issues/<PR#>/comments -f body='**<Agent>:** ...'`,
   signed as in section 3, item 2; it has no thread to resolve.

**Done when** you have a list of the threads to handle, each with its file,
the passage it is about, and the owner's words.

## 2. Decide each thread

Read the passage and its section in the doc, and the code or doc it cites.
Then one of three:

- **Question:** answer it from the doc and the code, with the section or file
  that holds the answer. When the answer shows the doc is unclear or
  incomplete, it is also a change.
- **Change:** edit the doc so it says what the owner asked, in the form of
  [`DESIGN-DOC-FORMAT.md`](DESIGN-DOC-FORMAT.md): the failure path and the
  second solution stay, the header keeps `Issues: none yet` and has no
  `Status` field, and a decision that becomes hard to reverse gets its ADR
  in the same pull request. A change that follows from the comment on other
  lines of the doc is made there too.
- **Choice:** the comment asks for something that reverses a decision the
  owner made in the grilling, or that has two reasonable answers. Reply with
  the options, what each costs, and the recommended one; the thread stays
  open.

## 3. Push, reply, resolve

1. One commit for the edits, `Plan <name>: answer review comments`, and
   `git push`. No edits: no commit.
2. A reply per thread; every reply starts with your agent's comment prefix
   (`**Claude:** ` in `CLAUDE.md`, `**Antigravity:** ` in `GEMINI.md`,
   `**Vibe:** ` in `AGENTS.md`; `gh` is logged in as the owner, so the
   signature is how the owner tells your words from theirs). A change names
   what was edited and the commit's short hash.

   ```bash
   gh api repos/{owner}/{repo}/pulls/<PR#>/comments/<first comment id>/replies -f body='**<Agent>:** ...'
   ```

3. Resolve each thread you answered or changed (not a **Choice** thread):

   ```bash
   gh api -X POST repos/{owner}/{repo}/pulls/<PR#>/ccr/comments/<first comment id>/resolve
   ```

**Done when** every handled thread has a reply and is resolved, and the
edits are on the pull request branch.

## 4. Report

Run the first call of section 1, item 3 again and check what it shows: the handled threads
are resolved, the **Choice** threads are open. Check out the branch you
noted. Report per thread: question, change or choice, and what you did;
then the threads still open, which are the owner's to settle. The next step
is the owner's: more comments and another `/write-plan review <PR#>`, or the
merge. The session that opened the pull request then checks the issues; when
it is gone, `/write-plan issues <name>` does.
