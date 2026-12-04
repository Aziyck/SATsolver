# Plan: How WizSAT runs (process visualiser)

- **Status:** done (2026-12-04). Every task is closed; VIS-6, the Measure
  memory toggle, was the last. No change to the design.
- **Written:** 2026-12-01
- **Revised:** 2026-12-02 (after the first build, VIS-1, was rejected: see
  "Solutions and decision"); 2026-12-02 again, after the owner's review of
  the map (#195): cards with thread rows, main and helper threads told
  apart, threads that talk inside a process, label chips, hover; and once
  more for map v2 (#196): zones, stores, the pipe bundle, a saved layout and
  the helper threads switch
- **Related:** [How it works](../../guide/how-it-works.md#jobs) (the facts the
  page animates: "Every process and its threads", "Why every pipe has its own
  thread", "Daemons and the watchdog", "Locks and threads"),
  [Architecture](../../guide/architecture.md),
  [ADR 0006](../../adr/0006-the-solver-child-ends-with-its-stdin.md) (the
  lifeline), [ADR 0012](../../adr/0012-the-process-visualiser-is-a-react-flow-page.md)
  (React Flow), the existing visualisers in `docs/visualisations/`,
  [memory-measurement.md](../memory-measurement.md) (Measure memory, #144)
- **Issues:** #184

## Problem statement

How a request travels through WizSAT (browser, server, database, job
processes, pool workers, solver children) and which threads, queues, pipes,
flags and locks carry it is written down in `how-it-works.md`, but it is a
system that moves in time, and text and static diagrams show it poorly. The
owner has to answer any architecture question at the thesis defence ("why
processes and not threads?", "what happens when the server crashes
mid-benchmark?"), and future contributors and agents need the same picture
before they touch `sat_web/manager.py` or `sat_core/solver_process.py`. The
result needed is one big map of the real runtime layout, and, scenario by
scenario, a step-by-step animation of the parts that scenario uses. Each step
names the function and file, the design decisions are explained, and a check
fails when the code a step names is renamed or removed.

## Requirements

### MUST

1. **Where it is.** A page of its own, not part of the app shell (no router,
   no app layout), built as a second entry of the `frontend/` project:
   - `frontend/processes/index.html` is the entry, the code is in
     `frontend/src/processes/`, the scenarios in
     `frontend/src/processes/scenarios.ts`;
   - `npm run build` writes `frontend/dist/processes/index.html`; the Python
     server serves it at `/processes/` (its catch-all serves a folder of
     `frontend/dist` by its `index.html`, #194); `npm run dev` serves it at
     `:5173/processes/`;
   - it works offline: the dependency is bundled, no file is loaded from
     another site;
   - the only new dependency is `@xyflow/react` (React Flow);
   - GitHub Pages does not serve the page (it serves `docs/`, not the build);
     the owner accepted this on 2026-12-02.
2. **The map** (`#/map`). One big canvas, pan and zoom, with the whole system
   in fixed positions, drawn like a database diagram or a visual-coding
   canvas:
   - three **zones** behind the cards, as in `architecture.md`: the
     browser; the server, always running (the server process, the database
     and the job folders); and, dashed, what exists only while a job runs
     (job processes, pool workers, solver children), each card there with
     its lifetime ("one per job", "only with workers > 1", "PyPy only, one
     per run");
   - cards for the browser, the server, job processes, pool workers and
     solver children; a process is a card with a header in its kind's colour
     and one row per thread or store, each row with its own connection
     points;
   - the main thread of each process (the one that does its work; the
     process ends with it) is a tall, bold row tagged `main`; every other
     thread is a slim helper row that only waits on something, tagged with
     what it is (`daemon`, `pool`, `executor`);
   - in the server the event loop, the endpoint thread pool, one reader
     thread per job (`job-N`) and the Stop timer; in a job process the main
     thread, `parent-watchdog`, the event queue's feeder thread and, with a
     pool, `benchmark-mirror` and a node marked "inside
     ProcessPoolExecutor"; in a pool worker the main thread and
     `parent-watchdog`; in the parent of a solver child the writer and the
     two reader threads; in the child the main thread and `stdin-lifeline`;
   - the stores: the **React Query cache** in the browser (pages read it,
     `live.ts` patches it); **JobManager**, all jobs and the one lock, in the
     server, taken by every server thread that reads or changes jobs; the
     **database** (SQLite, `output/wizsat.db`, with `Store`'s own lock),
     reached only through JobManager, so no job process, pool worker or
     solver child has a line to it (`sat_web/AGENTS.md`); the **job
     folders** (`instance.cnf`, `model.txt`), written by the job process and
     served by the server for download, kept until the job is deleted;
   - the channels, each an edge from one thread's connection point to
     another's: HTTP and WebSocket to the browser, each job's event queue
     (a pipe, from the feeder thread to the reader thread), the cancel and
     skip flags, the pool's cancel event and skip counter (sent on by
     `benchmark-mirror`), the pool's task and result queues, and the child's
     stdin, stdout and stderr pipes, drawn as one bundle with one chip
     (hover shows the three apart);
   - the channels between threads of one process: `put()` from the main
     thread into the event queue's buffer, the run token the main thread and
     `benchmark-mirror` both read, and in a parent of a solver child the
     `lines` queue (stdout reader to main thread) and the stderr tail buffer
     (stderr reader, read by the main thread after the child ends), as
     `run_in_child` has them;
   - `JobManager.lock`, on the JobManager row, which one thread holds while
     the others wait in line.

   Every part is defined once, in a catalogue (`frontend/src/processes/`),
   and drawn from it. A channel names the side of each part it ends on; the
   map places the connection point there, so no coordinates of a pipe are
   written by hand. A label is a chip on its own line, never under another
   line or a card. A legend explains the row kinds and the line kinds.

   **Hover.** Pointing at a part or a line brings it forward with what it
   touches (a line: the two parts it joins; a thread: its lines and their
   other ends; a process: the same for all its threads) and fades the rest;
   a click keeps it until the next click. The page links to each scenario.

   **The viewer's layout.** Cards and disks can be dragged, and rows dragged
   up or down within their card, where they snap into order. A line's
   vertical piece can be dragged sideways (#201), kept between its two cards;
   the three pipes of a std bundle move together. The layout is
   kept in this browser; "Reset layout" restores the catalogue's. A saved
   layout that no longer fits the catalogue is cleaned, never trusted. The
   scenarios keep their own layouts.

   **Helper threads switch.** Off, each card shows only its main thread and
   its stores; a line that ended on a hidden thread ends on its card, and
   such lines joining the same two cards become one line that names them
   all. The choice is kept in this browser.
3. **The scenarios**, each its own page at `#/<scenario>/<step>`, in this
   order:
   1. a solve on CPython (request in, job process, result out over the
      WebSocket, with the database writes);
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

   A scenario page draws only the parts it uses, laid out for that scenario;
   it does not show the rest of the map, dimmed or otherwise. Parts of the
   scenario spawn, light up, fade and move as the steps say. A queue or pipe
   shows its fill level while a message is in it, and messages are seen
   moving along it.
4. **What-ifs.** Scenarios 8 and 9 show the one process node they concern
   twice on their page, "as built" and "without", step for step. The broken
   copy ends with a red badge that names the failure ("both waiting for
   good", "done shown as cancelled") and a short explanation.
5. **Narration.** A panel of cards beside the picture. Every step shows a
   short *what* (what happens) and *where* (function and file, as links to
   the file in the repository). A step marked as a design decision also has a
   *why* (the reason or the rejected alternative, with a link to the ADR or
   the guide section), opened in place from a marker on the step. Easy steps
   have no *why*. Each scenario ends with two or three likely examiner
   questions and short answers.
6. **Controls.** Play, pause, step forward, step back, restart and a speed
   setting, as in the other visualisers. The arrow keys step and the space
   bar plays or pauses. A scenario clock shows the real durations as labels
   (0.05 s child start, 1 s watchdog check, 3 s grace, 5 ms thread switch)
   while the animation keeps its own pace.
7. **Links to a moment.** The address `#/map` opens the map and
   `#/<scenario>/<step>` (for example `#/full-picture/12`) opens that
   scenario at that step; the address follows the step as the viewer moves.
   An unknown scenario opens the map and a step past the end opens the first
   step of the scenario; both say so in one line.
8. **Scenarios are data.** `scenarios.ts` holds the scenarios as data: the
   parts the scenario draws, the position of each process node, and per step
   the parts to spawn, light, fade or move, and the narration. Adding a
   scenario adds data, not drawing code. A step that names a part not in the
   catalogue is a type error, and at run time shows a visible error naming
   the scenario and step, never a blank or half-drawn page.
9. **References are checked.** Every code reference in `scenarios.ts` is
   written as `"<path>:<name>"` (for example
   `"sat_core/solver_process.py:run_in_child"`). A Python test finds them all
   and fails when the file does not exist or does not define the name (a
   `def`, a `class`, or a module-level assignment). Renaming
   `run_in_child` makes the test fail and name the step.
10. **Smoke test.** A Playwright test opens the page, checks that the map
    shows the database and a thread node, plays every scenario to its last
    step, opens one `#/<scenario>/<step>` address and checks the step shown,
    with no browser error (the e2e fixture fails on any).
11. **Learn page.** The Learn page lists "How WizSAT runs" with a short
    description and an "Open full screen" button that opens
    `/processes/` in a new tab; it is not framed.
12. **Docs.** `how-it-works.md` (at "Every process and its threads") and
    `architecture.md` link to the page; their static diagrams stay
    (the owner later had the top of `architecture.md` rewritten as system and
    container views, keeping its flow diagram, #207).
    `AGENTS.md` "Which docs go with which code" gains a row: a change to the
    processes, threads, queues, pipes, flags, `Store` callers or
    `JobManager.lock` also updates `frontend/src/processes/`.
13. **Theme.** Light and dark, following the system setting. Each process
    kind has its own colour; the run status colours of the app (SAT, UNSAT,
    TIMEOUT, ...) appear only for statuses.
14. **Reduced motion.** When the system asks for reduced motion, steps
    change without animation; the narration never exists only inside the
    picture.

### SHOULD

1. A Measure memory toggle on scenarios 2 and 6 that shows a solver child
   per run on CPython, once #144 (MEM-4) is merged. Built in VIS-6 (#190)
   as two more scenarios, `benchmark-sequential-memory` and
   `full-picture-memory`, each with its own address and listed under its
   base; a checkbox on the base switches to it at the same step. The full
   picture's variant is a CPython job: on PyPy every run already has a
   child, so the option there only decides whether the rows keep the
   numbers.
2. Below 1366x768 the page shows one line, "best viewed full screen (F11)",
   and keeps its layout rather than reflowing.

### MUST NOT

1. No change to Python or server code for the page: it is documentation.
   The only Python added is the reference test, and one exception the
   owner allowed (2026-12-02, #194): the server serves the page's build
   entry at `/processes/`, and `python -m sat_web` rebuilds the frontend
   when `frontend/processes/` changes.
2. No live data: the page never reads jobs or events from the server.
3. No library besides React Flow (and what `frontend/` already has).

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
- **Automatic layout.** Positions of the process nodes are written in each
  scenario; a layout library would be a second dependency for a handful of
  nodes.
- **Small screens and the framed view.** The page is viewed full screen;
  reflowing it would cost detail.
- **Romanian narration.** English like the code and docs; a translation can
  be added later as a second narration file if the defence needs one.

## Architecture and contracts

```text
frontend/processes/index.html              entry of the page
frontend/src/processes/
  catalogue.ts   every part once: processes, threads (main or helper),
                 channels (edges, each end named by part and side),
                 the database, the lock
  graph.ts       React Flow nodes and edges from the catalogue: ports,
                 label places, the hover focus (pure, tested)
  ids.ts         the part and channel ids as types (a typo does not compile)
  player.ts      Scenario and Step, the state after N steps, the step's
                 style sheet, the address (pure, tested)
  App.tsx        the header and the view the address names
  MapPage.tsx    the map (#/map)
  ScenarioPage.tsx  one scenario: picture, narration cards, controls
  scenarios.ts   the scenarios as data (below); no drawing code
tests/test_visualisation_refs.py           the reference check (MUST 9)
frontend/e2e/visualisation.spec.ts         the smoke test (MUST 10)
frontend/src/pages/LearnPage.tsx           the Learn entry (MUST 11)
```

The shape of one scenario in `scenarios.ts`, fixed in VIS-1 (`Scenario` and
`Step` in `player.ts`):

```ts
{
  id: "full-picture",            // used in the address: #/full-picture/12
  title: "Parallel benchmark on PyPy",
  parts: ["server", "event-loop", "job", "job-main", "worker-1", "w1-main", "db"],  // cards, rows, disks it draws
  layout: { server: [0, 0], job: [420, 0], "worker-1": [800, 0] },  // cards and disks
  start: ["server", "event-loop", "job", "spawn-job"],  // parts and channels alive before step 1
  steps: [
    {
      what: "Worker 1 starts a solver child for the first run.",
      where: ["sat_core/solver_process.py:run_in_child"],
      why: { text: "...", link: "docs/adr/0006-the-solver-child-ends-with-its-stdin.md" },  // decision steps only
      clock: "0.05 s",           // optional real-time label
      spawn: ["child-1"], light: ["pipe-stdin-1"], fade: [],
      fill: { "pipe-stdin-1": 0.5 },         // pipes, queues and buffers; stays until changed
      move: [{ on: "pipe-stdin-1", item: "request", back: false }],
      lock: { holder: "reader", waiting: ["event-loop"] },  // this step only
      badge: { on: "job", text: "SAT" },     // stays until replaced; run statuses take their colours
    }
  ],
  questions: [{ q: "Why a child per run?", a: "..." }]
}
```

Part identifiers (`worker-1`, `pipe-stdin-1`, `lock`, `db`) are defined once
by the catalogue and typed in `ids.ts`; a scenario may use only those. A
channel is drawn when both its ends are among the scenario's `parts`, and a
step may name only what the scenario draws; anything else is an error that
names the scenario and the step.

## Main flow and failures

Main flow: the viewer opens `/processes/` (from the Learn page's
button or a link in the docs) and sees the map, or the address names a
scenario and step. The viewer pans and zooms the map, opens a scenario, plays
or steps; each step updates the picture, the clock and the narration, and
writes its address. **Success point:** the viewer can stop at any step and
read what happens there, where in the code, and, for a decision, why.

Failure paths:

- **The code changes under the page.** A function named in a step is
  renamed: the reference test fails in CI and names the scenario and step.
  A behaviour change that keeps the names (a new thread, a different order, a
  new caller of `Store`) is not caught by a test; the `AGENTS.md` row and the
  reviewer of the change are what catches it (risk 1).
- **The data is wrong.** A step names a part the catalogue does not have:
  the type check fails; at run time the page shows an error naming the
  scenario and step and stays on the last good step; the smoke test, which
  plays every step, fails.
- **A bad address.** `#/unknown/99` opens the map and says the address was
  not found.

## Solutions and decision

1. **React Flow page in the frontend project (chosen).** Nested nodes give
   process boxes with thread nodes; connection points make every pipe end on
   its thread and the database by construction; pan and zoom come with it; a
   custom edge carries a moving message. One new dependency, bundled, so it
   works offline. Cost: a dependency to keep up to date, and the animated
   message and fill level are our code on top of an edge. See
   [ADR 0012](../../adr/0012-the-process-visualiser-is-a-react-flow-page.md).
2. **Hand-drawn SVG map, plain JavaScript, no library (tried and
   rejected).** Built as VIS-1 on 2026-12-01. Every pipe was a hand-typed
   list of coordinates with fixed offsets and missed its thread, threads were
   rectangles nothing could attach to, the database was left out, and the
   whole map was drawn dimmed behind each scenario. Fixing the pipes means
   computing connection points, which is what the library does.
3. **Replay of real job events.** The server records the events of a real
   job and the page plays them back. Always true to what happened, but it
   needs new tracing in the job manager and the solver runner, both hard
   areas, and the events still say nothing of threads, lock waits or full
   pipes; the what-if scenarios cannot be recorded at all.
4. **A diagram or animation library** (animated mermaid sequence diagrams, or
   D3 from a CDN). A sequence diagram has no nested boxes with lanes and fill
   levels, and a CDN breaks the offline use of a local app.

Deciding reason: only a scripted map can show threads, the lock, pipe
buffers, the database and the what-ifs, and React Flow removes the part that
failed in option 2. Downside of the choice: accuracy rests on review plus a
test that checks names, not behaviour.

## Delivery order

Each slice is one item; all are medium (a page users see, narration to
check against the code), none touches a hard trigger.

0. Map page: the second entry, `@xyflow/react`, the catalogue of every part,
   the map with threads, the database, the lock and all channels attached to
   connection points, ADR 0012. This is also the spike: it must show nested
   thread nodes, edges that end on their threads and a message moving along
   an edge. If it cannot, stop and report (risk 6).
1. Scenario player: scenario page, narration cards, controls, theme,
   addresses, error display, scenario 1, the reference test, the smoke test,
   the Learn entry, the docs links and the `AGENTS.md` row.
2. Scenarios 2 and 3.
3. Scenarios 4, 5 and 6.
4. Scenario 7.
5. Scenarios 8 and 9 (the what-if page).
6. The Measure memory toggle (SHOULD 1), blocked by #144.

## Risks and open questions

| Risk or question | Effect | Response | Blocks the decision |
|---|---|---|---|
| 1. Behaviour drifts while names stay | The page shows a flow the code no longer has; the owner repeats it to the examiners | `AGENTS.md` row; the reviewer of a medium or hard item in a process area is asked to check the page; each scenario links the guide section that owns the facts | no |
| 2. The narration states something wrong from the start | Same as above, from day one | each scenario item is medium, so the `reviewer` agent checks its narration against the code before it closes | no |
| 3. The full picture is crowded (four levels, several children) | Unreadable at 1366x768 | the full picture shows two pool workers and one child each, and says "and so on"; its page lays out only the parts it uses | no |
| 4. Measure memory changes what a benchmark spawns | Scenarios 2 and 6 need a variant | SHOULD 1, its own item after #144 | no |
| 5. The page is not on GitHub Pages | The online docs have no link that works | accepted by the owner (2026-12-02); the Learn page and the app serve it | no |
| 6. React Flow cannot do nested thread nodes with a moving message well | The plan's central choice fails | item 0 is the spike; on failure stop, report, and reopen the decision (option 2 with a connection-point helper is the fallback) | no |
| 7. The build output is not committed | `python -m sat_web` serves the page only after the frontend is built | it already builds the frontend when stale; the e2e job builds first | no |
