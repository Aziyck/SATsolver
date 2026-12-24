# 0027. The server alone opens the database while it runs

- **Status:** Accepted (2026-12-24)
- **Decided by:** the owner, in the session that wrote it
- **Issues:** #762, #763

## Context

ADR 0017 allows one server per data folder, but another program, such as a
database viewer, could still lock the database. SQLite then makes each write
of the server wait for 5 seconds. Many of these writes run while
`JobManager.lock` is held, and the event loop needs that lock, so every page
waited too. Six issues in two days came from this one case (#737, #742, #751,
#752, #762, #763), and each fix covered one more action.

## Decision

`Store` opens the database with `PRAGMA locking_mode=EXCLUSIVE`, and holds the
lock until it closes. SQLite refuses every other program meanwhile, also for a
read. When another program already uses the database, the server does not
start, and the console says to close that program. The open waits 0.5 s for a
program that is just closing. That is shorter than the 5 s of SQLite, so the
start fails before the launcher opens the browser.

## Alternatives considered

- **Move each write out of `JobManager.lock`.** It keeps the database open to
  other programs. But it changes the order of the writes and the live events
  in the hardest file of the server, for a case that one line rules out.
- **Only a shorter wait** (the `timeout` of `sqlite3.connect`), with the file
  still shared. A lock of another
  program then fails a running job sooner, instead of never.

## Consequences

- A notebook or a database viewer cannot read the database while the server
  runs. Stop the server first.
- A program that has read the database and still has it open stops the start
  of the server. Before this decision, the server started.
- The writes still run under `JobManager.lock`, so a slow disk still makes every
  page wait. A write can also still fail on a full disk; that handling stays.
- A test that needs a second look at the database uses the store of the
  server, or closes it first.
