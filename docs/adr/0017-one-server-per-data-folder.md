# 0017. One server per data folder, guarded by a lock in the folder

- **Status:** Accepted (2026-12-11)
- **Decided by:** the repository owner
- **Issue:** #498
- **Replaces:** the port probe of A8 (#105, pull request #440)

## Context

A server that starts marks every job that the database calls "running" as
interrupted. That is right only when no other server uses the same data
folder. A8 guarded this rule in the launcher: before it skipped a busy port,
it asked `/api/health` there, and joined a WizSAT that reported the same
data folder.

That probe checks the ports, not the folder. #442 found three ways past it.
It stopped at the first free port, so a server on a higher port was missed.
It waited 0.5 s, so a slow or starting server read as another program. On
Windows, a bind on `0.0.0.0` can share a port that a server holds on
`127.0.0.1`. A server started without the launcher (Uvicorn directly, a
test) was not checked at all.

Two servers on two data folders are wanted: each git worktree has its own
`output/`, and tests use a temporary folder.

## Decision

- The server takes an exclusive operating system lock on
  `<data_dir>/wizsat.lock` in the lifespan of `create_app`, before it opens
  the database, and holds it until it stops (`sat_web/data_lock.py`).
- The operating system drops the lock when the process ends, also on a
  crash or a kill, so a dead server leaves no stale lock.
- The holder writes its address into the file. The launcher gives the
  address to the app in `WIZSAT_ADDRESS`.
- A server that cannot take the lock stops with `WizSAT already runs at
  <address>`, before it touches the database.
- The launcher reads the lock before it builds the frontend. A held lock
  opens the browser at the address and exits; `--strict-port` and `--dev`
  exit with code 1. A free lock leads to the first free port.
- POSIX uses `fcntl.flock` on the whole file. Windows uses `msvcrt.locking`
  on one byte far past the address text, because Windows cannot read a
  locked range.

## Alternatives considered

- **Keep the port probe and close its gaps (#442).** Scan every port of the
  range, retry the health request, bind with `SO_EXCLUSIVEADDRUSE` on
  Windows. Each fix narrows the gap but keeps a guess, and a server started
  without the launcher stays unchecked.
- **A PID file.** A crash leaves the file behind, so the next start must
  guess whether the process number still belongs to WizSAT.
- **A lock through SQLite** (an exclusive transaction kept open). It ties
  the rule to the database connection that the store also uses for its
  writes, and gives no place for the address.

## Consequences

- The rule holds for every way of starting a server, and a second start no
  longer depends on ports or timeouts.
- `/api/health` no longer reports `data_dir`.
- `fcntl.flock` is not reliable on some network file systems. A data folder
  on a network share is not a supported setup.
- A launcher that probes the lock at the same instant as a server starts can
  make that server stop. The probe holds the lock for microseconds.
