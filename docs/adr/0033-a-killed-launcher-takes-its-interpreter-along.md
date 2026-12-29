# 0033. A killed launcher takes its interpreter along on Windows

- **Status:** Accepted (2026-12-29)
- **Decided by:** the repository owner

## Context

[ADR 0006](0006-the-solver-child-ends-with-its-stdin.md) says how a solver child
ends when its parent ends: the end of its stdin tells it. That rule stays. This
decision is about the other case: the parent lives and kills the child, after a
Stop, a Skip, a time limit or a broken line (`run_in_child` in
`sat_core/solver_process.py`).

On Windows, the `python.exe` of a virtual environment is a launcher. It starts the
real interpreter suspended, and then lets it run. A kill between these two steps
leaves the interpreter suspended for good. It holds the pipes of the run, and it
never runs, so it does not see its stdin close. The parent then waited for the end
of stdout without a limit (#918).

The moment is easy to hit. The parent looks at the cancel token for the first time
after 50 ms. On the owner's PC (Windows 11, Python 3.13 from the Microsoft Store),
the interpreter was suspended about 46 to 51 ms after the start.

## Decision

On Windows, a parent that ends a run without a result waits until the killed child
has ended. Then it lists the processes that name the child as their parent, and ends
them. It does the same for each process that it ended, down to the last level: that
one can be a launcher too, and ending it can leave its interpreter suspended. The
parent does all this before it closes stdin, because a writer that still sends a
large request would block the close.

Windows reuses pids, so the name of the parent alone is not enough. The parent ends
only a process that was created between the start and the end of its killed parent.

When a process that holds a pipe cannot be ended, the parent logs a warning, waits
`PIPE_SECONDS` (5 s) for each pipe, and returns without closing it.

## Alternatives considered

- **A Windows job object that holds the child, ended as a whole.** Measured on the
  owner's PC: the interpreter from the Microsoft Store that the launcher starts is
  not in the job, also when the launcher was in it before it ran. So ending the job
  leaves the suspended interpreter. ADR 0006 set a job object aside too, for the
  other case.
- **Close stdin first, wait about a second, then kill.** It needs no code for
  Windows. But an interpreter that never runs still stays, and a Stop can take
  longer.
- **`taskkill /T` on the launcher.** It finds the children only while the launcher
  runs, so the launcher can start the interpreter between the search and the kill.
  It also starts one more process for each Stop.

## Consequences

- A Stop right after the start of a run returns, and leaves no process.
- A run that ends without a result costs one list of the processes for each level,
  about 8 ms each on the owner's PC. A run with a result pays nothing.
- The search follows processes that it ended itself. When a process between the child
  and the interpreter ended on its own, the search stops there, and the stdin rule of
  ADR 0006 has to end the interpreter.
- The code calls the Windows API through `ctypes`, with no new dependency
  ([ADR 0024](0024-the-process-handling-is-our-own.md)).
