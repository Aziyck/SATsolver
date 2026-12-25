# Plan: run tagged benchmarks one after another and export them together

- **Written:** 2026-12-21
- **Status:** done (2026-12-25; TAG-1 to TAG-11)
- **Related:** idea #595,
  [ADR 0020](../../adr/0020-a-tag-orders-its-benchmarks.md) (the decision of
  this plan), [repeat-rule](repeat-rule.md) (came first),
  [benchmark-export](benchmark-export.md) and
  [benchmark-import-manifest](benchmark-import-manifest.md) (the export
  and the import this plan reuses),
  [Benchmarking](../../guide/benchmarking.md)
- **Issues:** #607

## Problem statement

The thesis needs several benchmarks run one after another, and one file with
all their data. Today each benchmark is started by hand in the builder, with
its interpreter and its workers set again each time. The queue starts a
waiting job as soon as a slot is free, so two waiting benchmarks run side by
side and disturb each other's times. To export them together, the owner picks
each one by hand on the Results page. The result needed: benchmarks that
share a **tag** start together with the same settings and run one at a time.
Each stays an ordinary job, and the tag opens all of them in the export that
exists today.

## Requirements

**MUST**

*The tag*

1. A benchmark has no tag or one tag: one line of text, trimmed, 1 to 60
   characters. A solve, an encoding or an export has none, and a request that
   gives it one is refused.
2. The builder has an optional **Tag** field. It lists the tags in use and
   accepts a new one. A benchmark started with a tag belongs to that tag
   group.
3. The tag of a finished benchmark can be set, changed or removed on its
   Results page. For a queued, running or cancelling benchmark the server
   answers 409, and the page shows the tag without a way to change it.
4. All benchmarks of a tag group have the same interpreter. A start or a tag
   change that would mix them gets a 422 that names the tag and its
   interpreter, and changes nothing. A tag that no benchmark has any more is
   free again.
5. A tag survives a restart of the server. Benchmarks stored before this plan
   have no tag.

*The order*

6. At most one tagged benchmark is running or cancelling at any time,
   whatever its tag. Waiting tagged benchmarks start in the order of their job
   numbers.
7. Untagged jobs start as they do today, also while a tagged benchmark runs or
   waits.
8. When a tagged benchmark ends, in any status, the next one starts.

*Starting a group*

9. On the Benchmarks page, presets can be ticked. A click on a preset label
   ticks every preset with that label, and a second click unticks them.
10. The benchmarks of an imported manifest can be ticked too, one by one or all
    at once. A blocked one cannot be ticked.
11. **Run selected** opens a dialog with the tag, one interpreter and the
    workers for all the ticked benchmarks. The tag is required. The interpreter
    replaces the one in each request.
12. For presets, the dialog starts at Python and 1 worker. For a manifest, it
    starts at the manifest's interpreter (requirement 21) and at the workers
    "as in the file", which one number for all can replace.
13. After a click on a preset label, the tag field holds that label. When a
    benchmark already has that tag, the field holds the next free name:
    `encodings`, then `encodings 2`, then `encodings 3`. In every other case it
    starts empty.
14. When the tag in the field is in use, the dialog says how many benchmarks
    have it and that the new ones join them.
15. All the ticked benchmarks are created, or none is. When one is refused, the
    dialog names it with its message, and no job is created.

*Following and stopping a group*

16. "Your benchmarks" on the Benchmarks page has one section per tag, with its
    progress ("3 of 8 done"), **Export**, **Stop all** and **Rerun
    unfinished**. The untagged benchmarks have a section of their own. The Jobs
    page and the job cards show the tag as a badge.
17. **Stop all** cancels every waiting benchmark of the tag and stops its
    running one. No waiting benchmark of the tag starts in between.
18. **Rerun** of a finished tagged benchmark moves the tag to the new
    benchmark, and the old one stays without a tag. When the rerun is refused,
    the old one keeps its tag. **Edit as new** fills the builder's **Tag**
    field and changes no tag.
19. **Rerun unfinished** reruns, by the rules of requirements 15 and 18, every
    benchmark of the tag that is failed, cancelled or interrupted, in the
    order of their job numbers.

*Exporting a group*

20. **Export** on a tag opens the Results page of the tag's first done
    benchmark, with its other done benchmarks chosen under "Compare with other
    benchmarks". The page names each benchmark of the tag that it left out,
    with its status. Both downloads under the page's **Export** then cover the
    chosen benchmarks. With no done benchmark, the tag's **Export** is greyed
    out and says why.
21. The manifest of an extended export has a top-level `interpreter` when all
    its benchmarks ran on the same one, and no such key otherwise. Each
    benchmark's own request stays as it is. The import gives one interpreter
    for the file: the top-level key; else the one its benchmarks share; else
    Python. When it is PyPy and the server found none, the import gives Python
    and says so.

*Words*

22. The badges of a preset are called **preset labels** in the code (`labels`
    in `sat_core/presets.py` and in the catalogue), the docs and the UI.
    "Tag" means only the tag of a benchmark. `GLOSSARY.md`, "import", also
    says that a manifest's benchmarks can start as a group.

**SHOULD**

1. The dialog and `docs/guide/benchmarking.md` say that another job running
   beside a tagged benchmark disturbs its times.
2. The search of the Jobs page also matches the tag.

**MUST NOT**

1. Change the rows, the answers, the CSV columns or the seeds of a benchmark
   because it has a tag.
2. Mark an extended export as outdated because a tag changed.
3. Raise `format_version` of the manifest: a manifest made before this plan
   still imports, and an older WizSAT ignores the new key.

## Non-goals

- **Saving a benchmark without starting it.** It needs a stored job that is not
  in the queue, a new status. The builder's manifest download keeps a
  benchmark for later. The owner accepted this on 2026-12-21.
- **Running a tagged benchmark completely alone.** Untagged jobs would wait for
  hours behind it. The owner starts nothing else during a run whose times
  count.
- **Going on by itself after a restart.** Waiting and running benchmarks become
  interrupted, as today, and **Rerun unfinished** starts them again.
- **Several tags on one benchmark, tags on other jobs, renaming a whole tag.**
  Nothing in #595 needs them.
- **The tag in the CSV or the manifest.** The `benchmark` column already tells
  the benchmarks apart.
- **The charts of the Results page** (#411).

## Architecture and contracts

- **Storage.** `jobs` in `sat_web/store.py` gets a nullable `tag` column,
  through `ADDED_COLUMNS` as `environment` did. The tag is not in the request,
  so the snapshot of an export and its fingerprint do not hold it (MUST NOT 2).
- **Queue.** `JobManager._schedule` passes over a queued tagged job while
  another tagged job is running or cancelling, and goes on to the jobs behind
  it. No new thread, process or status.
- **One lock.** The interpreter check of requirement 4 and the change it allows
  happen under one hold of `JobManager.lock`. Otherwise two browser tabs could
  each start a new tag, one on Python and one on PyPy.
- **A group is created before it is scheduled.** The server validates every
  request first, then creates all the jobs, and calls `_schedule` once at the
  end.
- **Rerun** writes the new job's tag and removes the old one's in one database
  transaction.
- **Interpreter of a stored benchmark:** `recorded_interpreter` in
  `sat_core/jobs.py`, so a job from before the `interpreter` field counts with
  the one it ran on.

| Call | Body | Answer |
|---|---|---|
| `POST /api/jobs` | new optional `tag`, benchmarks only | as today |
| `PATCH /api/jobs/{id}` | `{"tag": "encodings"}` or `{"tag": null}` | 200 summary; 409 active; 422 |
| `POST /api/benchmarks/group` | below | 201 with the summaries; 422 |
| `POST /api/benchmarks/group/stop` | `{"tag": "encodings"}` | 200 with the summaries |
| `POST /api/benchmarks/group/rerun` | `{"tag": "encodings"}` | 201 with the new summaries; 422 |

```json
{
  "tag": "encodings",
  "interpreter": "pypy",
  "workers": 1,
  "benchmarks": [{"title": "Encodings, N-Queens: CDCL and DPLL", "request": {}}]
}
```

- `workers` `null` means "as in each request". An error key names the
  benchmark by its place in the list: `benchmarks.2.solvers`.
- The tag is in the body, not in the path, because it is free text.
- The job summary gets `tag` (text or `null`). The answer of
  `POST /api/benchmarks/manifest` gets `interpreter`.
- The Results page reads `?tag=<tag>` once, when it opens, to choose the
  compared benchmarks. After that the choice is the user's.

## Main flow and failures

1. The owner clicks the label "encodings" on the Benchmarks page. Eight presets
   are ticked.
2. **Run selected** opens the dialog with the tag `encodings`. The owner chooses
   PyPy and presses Start.
3. The server validates the eight requests, creates eight queued jobs with the
   tag and schedules once. The first one starts.
4. Each time one ends, the next one starts. The section shows "3 of 8 done".
5. **Export** opens the Results page with the eight benchmarks, and the owner
   starts the extended export there.
6. **Success point:** one zip holds the runs of all eight. The start time of
   each benchmark is not before the end time of the one before it.

Failure paths:

- **One benchmark of the start is refused** (a setting that is not valid, PyPy
  gone): the 422 names it, no job exists, and the dialog stays open with the
  ticks.
- **Creating the jobs fails halfway** (the disk is full): the server deletes
  the jobs of this call that it had created. None had started, because
  scheduling comes last. The dialog shows the error.
- **A benchmark fails or its process dies at night:** it becomes failed, as
  today, and the next one starts. The section shows it, **Export** leaves it
  out by name, and **Rerun unfinished** starts it again.
- **The server stops:** the waiting and running benchmarks become interrupted
  and keep their tag. **Rerun unfinished** starts them again from their
  beginning.
- **The server dies during Stop all:** the benchmarks it had not reached are
  found at the next start and become interrupted. None goes on.
- **A benchmark is deleted:** it leaves its group, and the counts follow. An
  export made before is marked outdated, as today. **Export** does not name it,
  because nothing of it is left.
- **A done benchmark ran before the CNF features existed:** the page opens with
  it, and "Extended export" is greyed out with its name, as today. The owner
  removes it from the compared ones.

## Solutions and decision

**Solution A, chosen: a tag on ordinary jobs, and one rule in the queue.** Each
benchmark is a job as today, with its own page, Stop, log and rows. The queue
starts at most one tagged job. A group is only "the jobs with this tag", read
from the job list. Cost: a label now also decides when a job starts. So the tag
is fixed while a job is active, and the change touches the queue and the
database, both hard triggers.

**Solution B: a group job.** A new job kind holds the list of requests and runs
them in turn in its own process. The queue does not change, and the order holds
by construction. Cost: the rows of several benchmarks belong to one job, or the
group job must create jobs from inside a worker, which has no access to the
database. The Results page, Stop, Skip, Rerun and the export would each need to
learn a job made of benchmarks. Adding a benchmark to a group later would change
a running job.

**Deciding reason:** the owner wants each benchmark to stay a job that opens on
its own, and wants to add older ones to a group. Solution A gives both with the
pages that exist. **Downside of A:** nothing stops an untagged job from running
beside a tagged one and disturbing its times.

The tag is a column and not a field of the request, because it changes after
the run. A changed request would give the export another fingerprint and change
the record of how the data was made. The decision is recorded in
[ADR 0020](../../adr/0020-a-tag-orders-its-benchmarks.md).

## Considered and rejected

- **Only benchmarks with the same tag wait for each other.** Two tags would run
  side by side and disturb each other's times.
- **`WIZSAT_MAX_JOBS=1`, with no rule in the queue.** It works today, but it
  holds up every job, needs a restart, and is easily forgotten.
- **Starting benchmarks one at a time only.** Eight presets need the same
  settings eight times, and one forgotten switch spoils the comparison.
- **"As in the file" for the interpreter of a group.** The owner wants one
  interpreter per group; it stays for the workers.
- **Removing the interpreter from each benchmark in the manifest.** A mixed
  export made by hand would no longer say what each benchmark ran on.
- **Keeping the tag on both benchmarks after a Rerun.** The export would hold
  the same runs twice.
- **Exporting stopped and failed benchmarks too.** The server accepts them
  today with the rows they have. Partial data would enter the file unnoticed.
  They can still be added by hand.

## Risks and open questions

| Risk or question | Effect | Response | Blocks the decision |
|---|---|---|---|
| An untagged job runs beside a tagged benchmark | Its times are too long, and nothing in the data says so | SHOULD 1 warns; the owner starts nothing else during such a run | No |
| The Results page loads the rows of every benchmark of a large group | The page may be slow or run out of memory before the export starts | The task of requirement 20 opens the eight encoding presets, finished, and reports the time; a slow page becomes its own issue | No |
| A tag changes between two starts in two tabs | A mixed group | The check and the change happen under one lock; a test starts both at once | No |
| Tags differ by capital letters ("Encodings", "encodings") | Two groups where one was meant | They are two tags; the field lists the ones in use. Drafted, for the owner's review | No |
| 60 characters for a tag | A long name is refused | Drafted, for the owner's review | No |
| The failure paths "halfway", "during Stop all" and "before the CNF features" | Not discussed with the owner | Drafted from the code, for the owner's review | No |
