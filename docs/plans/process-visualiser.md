# Plan: How WizSAT runs (process visualiser)

- **Written:** 2026-12-01
- **Related:** [How it works](../guide/how-it-works.md#jobs) (the facts the
  page animates: "Every process and its threads", "Why every pipe has its own
  thread", "Daemons and the watchdog", "Locks and threads"),
  [Architecture](../guide/architecture.md),
  [ADR 0006](../adr/0006-the-solver-child-ends-with-its-stdin.md) (the
  lifeline), the existing visualisers in `docs/visualisations/`,
  [memory-measurement.md](memory-measurement.md) (Measure memory, #144)
- **Issues:** #184

## Problem statement

How a request travels through WizSAT (browser, server, job process, pool
workers, solver children) and which threads, queues, pipes, flags and locks
carry it is written down in `how-it-works.md`, but it is a system that moves
in time, and text and static diagrams show it poorly. The owner has to answer
any architecture question at the thesis defence ("why processes and not
threads?", "what happens when the server crashes mid-benchmark?"), and future
contributors and agents need the same picture before they touch
`sat_web/manager.py` or `sat_core/solver_process.py`. The result needed is a
full-screen, step-by-step animation of the real runtime layout, scenario by
scenario, that names the function and file of each step, explains the design
decisions, and fails a check when the code it names is renamed or removed.

## Requirements

### MUST

1. **Where it is.** The page is `docs/visualisations/processes/index.html`
   with its scenarios in `docs/visualisations/processes/scenarios.js`, served
   at `/visualisations/processes/` like the other visualisers. It works
   offline: no file is loaded from another site.
2. **One map.** Every scenario draws on the same fixed map, in the same
   positions:
   - boxes for the browser, the server, job processes, pool workers and
     solver children, each nested under the process that starts it;
   - inside each box, one lane per thread: in the server the event loop, the
     endpoint thread pool, one reader thread per job (`job-N`) and the Stop
     timer; in a job process the main thread, `parent-watchdog`, the event
     queue's feeder thread and, with a pool, `benchmark-mirror` and a lane
     marked "inside ProcessPoolExecutor"; in a pool worker the main thread and
     `parent-watchdog`; in the parent of a solver child the writer and the two
     reader threads; in the child the main thread and `stdin-lifeline`;
   - the channels: HTTP and WebSocket to the browser, each job's event queue
     (drawn as a pipe with its feeder thread), the cancel and skip flags, the
     pool's skip counter, the pool's task and result queues, the child's
     stdin, stdout and stderr pipes, and the `lines` queue inside
     `run_in_child`;
   - `JobManager.lock` as a padlock inside the server that one thread holds
     while the others wait in line.

   A scenario lights up, spawns or fades the parts it uses; parts it does not
   use stay dimmed. A queue or pipe shows its fill level while a message is in
   it, and messages are seen moving along it.
3. **The scenarios**, each selectable, in this order:
   1. a solve on CPython (request in, job process, result out over the
      WebSocket);
   2. a sequential benchmark (one job process, row events case by case);
   3. Stop, including the force stop after `CANCEL_GRACE_SECONDS` when the
      solver does not answer;
   4. a solve on PyPy (solver child, its three pipe threads, the
      `lines` queue, the lifeline);
   5. a parallel benchmark with Skip (pool, case numbers sent instead of
      formulas, `benchmark-mirror`, the skip counter);
   6. the full picture: a parallel benchmark on PyPy, all four process
      levels alive at once;
   7. the server dies (the watchdogs end the job, then the pool workers, and
      the stdin lifeline ends each solver child; the next start marks the job
      `interrupted`);
   8. what if: no pipe threads (the deadlock of "Why every pipe has its own
      thread");
   9. what if: no `JobManager.lock` (a Stop and a `done` event interleave and
      leave a wrong status).
4. **What-ifs.** Scenarios 8 and 9 zoom the map into the box they concern
   and play two copies side by side, "as built" and "without", step for
   step. The broken copy ends with a red badge that names the failure ("both
   waiting for good", "done shown as cancelled") and a short explanation;
   then the map zooms back out.
5. **Narration.** Every step shows a short *what* (what happens) and *where*
   (function and file). A step marked as a design decision also has a *why*
   (the reason or the rejected alternative, with a link to the ADR or the
   guide section), opened from a marker on the step. Easy steps have no
   *why*. Each scenario ends with two or three likely examiner questions and
   short answers.
6. **Controls.** Play, pause, step forward, step back, restart and a speed
   setting, as in the other visualisers. The arrow keys step and the space
   bar plays or pauses. A scenario clock shows the real durations as labels
   (0.05 s child start, 1 s watchdog check, 3 s grace, 5 ms thread switch)
   while the animation keeps its own pace.
7. **Links to a moment.** The address `#<scenario>/<step>` (for example
   `#full-picture/12`) opens that scenario at that step, and the address
   follows the step as the viewer moves. An unknown scenario or a step past
   the end opens the first step of the scenario (or the first scenario) and
   says so in one line.
8. **Scenarios are data.** `scenarios.js` holds the scenarios as data: per
   step, the parts to spawn, light, fade or move, and the narration. Adding a
   scenario adds data, not drawing code. A step that names a part not on the
   map shows a visible error naming the scenario and step, never a blank or
   half-drawn page.
9. **References are checked.** Every code reference in `scenarios.js` is
   written as `"<path>:<name>"` (for example
   `"sat_core/solver_process.py:run_in_child"`). A Python test finds them all
   and fails when the file does not exist or does not define the name (a
   `def`, a `class`, or a module-level assignment). Renaming
   `run_in_child` makes the test fail and name the step.
10. **Smoke test.** A Playwright test opens the page, plays every scenario to
    its last step, opens one `#<scenario>/<step>` address and checks the step
    shown, with no browser error (the e2e fixture fails on any).
11. **Learn page.** The Learn page lists "How WizSAT runs" with a short
    description and an "Open full screen" button that opens the page in a
    new tab; it is not framed.
12. **Docs.** `how-it-works.md` (at "Every process and its threads") and
    `architecture.md` link to the page; their static diagrams stay.
    `AGENTS.md` "Which docs go with which code" gains a row: a change to the
    processes, threads, queues, pipes, flags or `JobManager.lock` also
    updates `docs/visualisations/processes/`.
13. **Theme.** Light and dark, following the system setting. Each process
    kind has its own colour; the run status colours of the app (SAT, UNSAT,
    TIMEOUT, ...) appear only for statuses.
14. **Reduced motion.** When the system asks for reduced motion, steps
    change without animation; the narration never exists only inside the
    picture.

### SHOULD

1. A Measure memory toggle on scenarios 2 and 6 that shows a solver child
   per run on CPython, once #144 (MEM-4) is merged.
2. Below 1366x768 the page shows one line, "best viewed full screen (F11)",
   and keeps its layout rather than reflowing.

### MUST NOT

1. No change to Python or server code for the page: it is documentation.
   The only Python added is the reference test.
2. No live data: the page never reads jobs or events from the server.

## Non-goals

- **Replaying real jobs.** Tempting because it could never be wrong, but it
  needs tracing hooks in `sat_web/manager.py` and `sat_core/solver_process.py`
  (hard areas), and events do not show threads, lock waits or pipe buffers,
  which are the point of the page.
- **Replacing the static diagrams** in `architecture.md` and
  `how-it-works.md`. They stay so the docs read without opening another
  page; whether to change them is decided after this plan is built.
- **A code map** (files, modules, imports), as tools like Floorplan draw.
  It answers "where is the code", not "what happens over time".
- **Small screens and the framed view.** The page is viewed full screen;
  reflowing it would cost detail.
- **Romanian narration.** English like the code and docs; a translation can
  be added later as a second narration file if the defence needs one.

## Architecture and contracts

```text
docs/visualisations/processes/
  index.html     the map (SVG), the renderer, the controls, the styles
  scenarios.js   the scenarios as data (below); no drawing code
tests/test_visualisation_refs.py   the reference check (MUST 9)
frontend/e2e/visualisation.spec.ts the smoke test (MUST 10)
frontend/src/pages/LearnPage.tsx   the Learn entry (MUST 11)
```

The shape of one scenario in `scenarios.js` (the interface the two files
share; field names may be refined in the first task, then they are fixed):

```js
{
  id: "full-picture",            // used in the address: #full-picture/12
  title: "Parallel benchmark on PyPy",
  steps: [
    {
      clock: "0.05 s",           // optional real-time label
      what: "Worker 1 starts a solver child for the first run.",   // "what" comes first: the reference test counts steps by it
      where: ["sat_core/solver_process.py:run_in_child"],
      why: { text: "...", link: "docs/adr/0006-the-solver-child-ends-with-its-stdin.md" },   // only on decision steps; a repo path, optionally #anchor
      spawn: ["worker-1", "child-1"], light: ["pipe-stdin-1"], fade: [], move: [{ on: "pipe-stdin-1", item: "request" }]
    }
  ],
  questions: [{ q: "Why a child per run?", a: "..." }]
}
```

Part identifiers (`worker-1`, `pipe-stdin-1`, `lock`) are defined once by the
map in `index.html`; a scenario may use only those.

Fixed in VIS-1 (the header of `scenarios.js` is the full reference): a scenario
also has `start` (parts alive before step 1); a step also has `fill`
(`{ channel: 0..1 }`, a pipe's fill level or a raised flag, kept until
changed), `lock` (`{ holder, waiting }`, for that step only) and `badge`
(`{ on, text }`, kept until replaced; SAT and the other run statuses take the
status colours); `move` takes `back` and `branch`. Steps count from 1 in the
address. `why.link` is a repo path with an optional `#anchor`, which the page
turns into a GitHub link (the local server serves only `docs/visualisations/`)
and the reference test checks. The boxes are drawn side by side, left to
right, each parent joined to its children by a spawn arrow, not literally
inside each other.

## Main flow and failures

Main flow: the viewer opens `/visualisations/processes/` (from the Learn
page's button or a link in the docs); the page loads `scenarios.js`, draws
the map, reads the address and opens that scenario and step, or the first
step of scenario 1. The viewer plays or steps; each step updates the map, the
clock and the narration, and writes its address. **Success point:** the
viewer can stop at any step and read what happens there, where in the code,
and, for a decision, why.

Failure paths:

- **The code changes under the page.** A function named in a step is
  renamed: the reference test fails in CI and names the scenario and step.
  A behaviour change that keeps the names (a new thread, a different order)
  is not caught by a test; the `AGENTS.md` row and the reviewer of the change
  are what catches it (risk 1).
- **The data is wrong.** A step names a part the map does not have: the
  page shows an error naming the scenario and step and stays on the last
  good step; the smoke test, which plays every step, fails.
- **A bad address.** `#unknown/99` opens the first step and says the
  address was not found.
- **`scenarios.js` does not load** (renamed file, syntax error): the page
  shows "scenarios could not be loaded" instead of an empty map; the smoke
  test fails.

## Solutions and decision

1. **Hand-drawn SVG map and scripted scenarios, plain JavaScript, no
   library (chosen).** One map, scenarios as data, checked references. Cost:
   the scenarios are written by hand and can drift from the code in ways the
   reference test cannot see; drawing and moving messages along SVG paths is
   code the project has to own.
2. **Replay of real job events.** The server records the events of a real
   job and the page plays them back on the map. Always true to what
   happened, but it needs new tracing in the job manager and the solver
   runner, both hard areas, and the events still say nothing of threads,
   lock waits or full pipes, which the page exists to show; the what-if
   scenarios cannot be recorded at all.
3. **A diagram or animation library** (for example animated mermaid
   sequence diagrams, or D3 from a CDN). Less drawing code, but a sequence
   diagram has no nested boxes with lanes and fill levels, a CDN breaks the
   offline use of a local app, and the other visualisers carry no library.

Deciding reason: only a scripted map can show threads, the lock, pipe
buffers and the what-ifs, and it touches no hard area. Downside of the
choice: accuracy rests on review plus a test that checks names, not
behaviour.

No ADR: the page is documentation and can be replaced without touching the
system.

## Delivery order

Each slice is one item; all are medium (a page users see, narration to
check against the code), none touches a hard trigger.

1. Shell: map, renderer, controls, theme, addresses, error display, scenario
   1, the reference test, the smoke test, the Learn entry, the docs links and
   the `AGENTS.md` row.
2. Scenarios 2 and 3.
3. Scenarios 4, 5 and 6.
4. Scenario 7.
5. The what-if view (MUST 4) with scenarios 8 and 9.
6. The Measure memory toggle (SHOULD 1), blocked by #144.

## Risks and open questions

| Risk or question | Effect | Response | Blocks the decision |
|---|---|---|---|
| 1. Behaviour drifts while names stay | The page shows a flow the code no longer has; the owner repeats it to the examiners | `AGENTS.md` row; the reviewer of a medium or hard item in a process area is asked to check the page; each scenario links the guide section that owns the facts | no |
| 2. The narration states something wrong from the start | Same as above, from day one | each scenario item is medium, so the `reviewer` agent checks its narration against the code before it closes | no |
| 3. The map gets crowded in the full picture (four levels, several children) | Unreadable at 1366x768 | the full picture shows two pool workers and one child each, and says "and so on"; parts unused by a scenario stay dimmed | no |
| 4. The what-if side-by-side view needs room the map does not have | Zoomed boxes overlap | the zoom hides the rest of the map while the what-if plays | no |
| 5. Measure memory changes what a benchmark spawns | Scenarios 2 and 6 need a variant | SHOULD 1, its own item after #144 | no |
