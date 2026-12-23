# 0024. The process handling is our own code on the standard library

- **Status:** Accepted (2026-12-23)
- **Decided by:** the repository owner

## Context

Each job runs in its own process, and a parallel benchmark starts pool workers
below it. [How it works](../guide/how-it-works.md#jobs) gives the reasons for
processes. The app starts, stops and watches them with its own code on
`multiprocessing`, `concurrent.futures` and `subprocess`.

The audit of 2026-12-23 found two bugs in that code
([#708](https://github.com/Aziyck/SATsolver/issues/708) and
[#709](https://github.com/Aziyck/SATsolver/issues/709)). So the owner asked
whether a library solves these problems already, and whether they come from the
language.

The hard part is a process tree: a job with its pool workers. Neither Windows
nor POSIX ends a child when its parent ends. A child without a parent runs on
as an orphan. This is a rule of the operating system, not of Python.

## Decision

The process handling stays our own code on the standard library. No process
library and no job queue is added.

Each process below the server ends itself when its parent is gone. Job
processes and pool workers use `exit_when_parent_dies`
(`sat_core/parallel.py`). The solver child uses its stdin
([ADR 0006](0006-the-solver-child-ends-with-its-stdin.md)).

## Alternatives considered

The first two were tried on 2026-12-23 on Linux with Python 3.13. The main
program started a job, and the job started two pool workers. Then the job was
stopped, or the main program was killed. The table shows what still ran 12
seconds later.

| Started by | Watchdog | Job stopped | Main program killed |
|---|---|---|---|
| Pebble 5.2.3 | no | both workers | the job and both workers |
| Pebble 5.2.3 | yes | nothing | nothing |
| our own `Process` | no | both workers | the job and both workers |
| our own `Process` | yes | nothing | nothing |

- **Pebble**, a process pool that can stop a running task and gives each task a
  time limit. It is the closest fit, and it stops a task well. But it does not
  end the workers of that task, so the watchdog stays. Live progress, Skip and
  the runs on PyPy stay our own code too.
- **psutil**, which lists all processes below a process. With the job still
  alive, it found and ended the whole tree. But when the server itself is
  killed, no one is left to call it, so the watchdog stays.
- **Celery**, a job queue. It needs a message broker, such as RabbitMQ or
  Redis. That is one more server to install for an app that one person starts
  on their own machine.
- **Another language.** In Go, Rust or Java, threads compute in parallel, so
  one process could run all the solvers and no orphan could exist. But a thread
  cannot be ended safely from outside, and a crash or a lack of memory in one
  solver could end the whole app. The solvers also stay plain Python
  ([ADR 0018](0018-the-solvers-stay-plain-python.md)).

## Consequences

- No new dependency, and one watchdog for job processes and pool workers on
  every platform.
- The error handling around the processes is ours to get right. #708 and #709
  are such errors: a failed save, and a thread that cannot start. A library
  would not have prevented #708, because the save is our own code.
- Every new kind of process needs a way to end when its parent is gone.
- Ask this question again when the app must run jobs on more than one machine:
  then a job queue does work that this code cannot do.
