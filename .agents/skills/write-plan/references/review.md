# Review a WizSAT design pull request

Read the pull request, files, general comments, submitted reviews and inline
comments with `gh api`. Work on an open `plan/` branch and check out the
remote head in an isolated worktree if the original checkout has other work.
Use GitHub GraphQL `repository.pullRequest.reviewThreads` with `gh api graphql`
to identify unresolved threads, following pagination. Record the thread node
ID and first comment's `databaseId`. Match comment IDs to the paginated REST
`pulls/N/comments` results for the full text and history. An answered thread
whose last reply is signed `**Codex:**` or `**Claude:**` waits for the owner.
Read the current file and locate outdated comments by their wording.

- **Question.** Answer from the plan and evidence. Edit a passage if the
  question reveals a gap and the answer is settled.
- **Change.** Apply the reviewer's requested edit using the shared design
  doc format. Preserve the failure path, alternatives and `Issues: none yet`
  header. Carry the decision through to other affected passages and record
  an ADR if the decision warrants one.
- **Choice.** Present the alternatives, trade-offs and recommendation. Leave
  the thread open for the owner.

Commit any edits as `Plan <name>: answer review comments` and push them to
the plan branch. When authorized to reply, use the REST
`pulls/N/comments/COMMENT_ID/replies` endpoint with the first comment's
database ID. Sign each reply `**Codex:**` and cite the changed passage and
commit when applicable. General comments have no review thread to resolve.
Use the GraphQL `resolveReviewThread` mutation with the thread node ID for
answered or implemented threads. If the available GitHub permissions cannot
read or resolve threads, complete the authorized edits and report which
thread actions remain. Verify the resulting thread state, report the open
choices and leave the merge to the owner.
