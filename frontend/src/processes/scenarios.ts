// The scenarios of "How WizSAT runs", as data. There is no drawing code here:
// ScenarioPage draws the catalogue's parts and plays whatever is listed below.
// The shapes (Scenario, Step) are in player.ts; part and channel ids are typed
// (ids.ts), so a misspelt id does not compile.
//
// A step, with its keys in this order (tests/test_visualisation_refs.py names a
// step by counting its "what" lines, so "what" comes before "where"):
//   what   one or two sentences: what happens; it starts its line or follows "{" directly
//   where  code references, each "<path>:<name>" (a def, class or module-level
//          name; Class.member for a method or attribute); the test checks them
//   why    only on a design decision: { text, link } with link = a repo path,
//          optionally "#anchor", of the ADR or guide section; the test checks it
//   clock  a real duration shown as a label ("1 s: watchdog check")
//   spawn, fade, light, fill, move, lock, badge: what the picture does (player.ts)

import type { Scenario } from "./player";

export const SCENARIOS: Scenario[] = [
  {
    id: "solve-cpython",
    title: "A solve on CPython",
    parts: ["browser", "page", "live", "cache", "server", "event-loop", "endpoint-pool", "reader", "lock", "db", "job-folder", "job", "job-main", "job-feeder", "job-watchdog"],
    layout: { browser: [0, 0], server: [420, 0], db: [420, 330], "job-folder": [420, 440], job: [920, 0] },
    start: ["browser", "page", "live", "cache", "server", "event-loop", "endpoint-pool", "lock", "db", "job-folder", "http", "websocket", "cache-patch", "cache-read", "lock-loop", "lock-pool", "db-save", "download", "folder-pool", "threadpool"],
    steps: [
      {
        what: "The page is open and its WebSocket to /api/ws is already connected: live.ts opened it when the app loaded. The server's event loop holds the socket and has sent a hello that lists every job; live.ts keeps that list and marks cached job details as stale. No job exists yet.",
        where: ["frontend/src/api/live.ts:startLiveConnection", "sat_web/api.py:events"],
        light: ["live", "websocket", "event-loop"],
        move: [{ on: "websocket", item: "hello" }],
      },
      {
        what: "The user clicks Solve. The page builds the request (problem, parameters, solver, timeout) and sends POST /api/jobs.",
        where: ["frontend/src/api/queries.ts:useCreateJob"],
        light: ["page", "http", "event-loop"],
        move: [{ on: "http", item: "POST" }],
      },
      {
        what: "create_job hands the check to a thread of the endpoint pool (run_in_threadpool), so the event loop keeps serving others. A bad value is refused here with a 422 that names the field; this one is fine.",
        where: ["sat_web/api.py:create_job", "sat_web/api.py:validate_job", "sat_core/jobs.py:parse_solve_request"],
        why: {
          text: "Every endpoint runs on the event loop, which also serves the WebSocket. Slow work there would freeze every other request, so the loop hands it to a thread of Starlette's pool and only writes the reply when the result is back; the pool never touches a socket.",
          link: "docs/guide/how-it-works.md#locks-and-threads",
        },
        light: ["event-loop", "endpoint-pool", "threadpool"],
        move: [{ on: "threadpool", item: "validate" }],
      },
      {
        what: "Back on the event loop, JobManager.submit writes the job to SQLite as queued. The Store has a lock of its own, so this write needs no JobManager.lock yet.",
        where: ["sat_web/manager.py:JobManager.submit", "sat_web/store.py:Store.insert_job"],
        light: ["event-loop", "lock", "db-save", "db"],
        move: [{ on: "db-save", item: "insert" }],
        badge: { on: "lock", text: "J1: queued" },
      },
      {
        what: "Under JobManager.lock, submit adds the in-memory Job to the list and publishes its summary; then _schedule, under the lock again, finds a free slot (fewer than max_parallel_jobs running) and calls _start.",
        where: ["sat_web/manager.py:JobManager.submit", "sat_web/manager.py:JobManager._schedule"],
        light: ["lock-loop", "lock"],
        lock: { holder: "event-loop" },
      },
      {
        what: "_start makes the job's folder, its event queue (an operating-system pipe) and its two flags, cancel and skip. The job is now running.",
        where: ["sat_web/manager.py:JobManager._start"],
        why: {
          text: "One queue per job, made here, not one shared by all jobs: a job's events never mix with another's, and each reader thread reads exactly one pipe. The two flags are one bit each and can only say stop, so they need no lock.",
          link: "docs/guide/how-it-works.md#every-process-and-its-threads",
        },
        spawn: ["event-queue", "cancel-flag", "skip-flag", "write-files"],
        light: ["lock", "job-folder"],
        lock: { holder: "event-loop" },
        badge: { on: "lock", text: "J1: running" },
      },
      {
        what: "_start spawns the job process: a fresh interpreter that runs run_job. It is a process and not a thread, even for a tiny solve. The two flags reach it as its start arguments.",
        where: ["sat_web/manager.py:JobManager._start", "sat_core/jobs.py:run_job"],
        why: {
          text: "Processes, not threads: the solvers are pure Python, so the GIL would let only one thread compute; a process can be terminated when a solver ignores Stop; and a worker that crashes becomes a failed job, not a dead server.",
          link: "docs/guide/how-it-works.md#jobs",
        },
        spawn: ["spawn-job", "job", "job-main"],
        light: ["spawn-job", "job", "cancel-flag", "skip-flag"],
        lock: { holder: "event-loop" },
      },
      {
        what: "Then _start starts the reader thread, named job-N. It waits on the event queue, asking every 0.25 s whether the process is still alive.",
        where: ["sat_web/manager.py:JobManager._reader"],
        clock: "0.25 s: reader poll",
        spawn: ["reader", "lock-reader"],
        light: ["reader"],
        lock: { holder: "event-loop" },
      },
      {
        what: "Only now does create_job reply: 201 with the job summary. The page puts ?job=1 in its address and fetches the job once (useJob), which fills the React Query cache; after that it only listens to the WebSocket.",
        where: ["sat_web/api.py:create_job", "frontend/src/api/queries.ts:useJob"],
        light: ["http", "page", "cache", "cache-read"],
        move: [{ on: "http", item: "201 + job", back: true }],
      },
      {
        what: "In the new process, run_job first starts parent-watchdog: a thread that waits on the server's process handle in slices of 1 s and ends this process with os._exit when the server is gone.",
        where: ["sat_core/jobs.py:run_job", "sat_core/parallel.py:exit_when_parent_dies"],
        why: {
          text: "A multiprocessing daemon would die with its parent for free, but a daemon may not start child processes and a benchmark job starts a pool. So job processes are not daemons, and this thread replaces the automatic death.",
          link: "docs/guide/how-it-works.md#daemons-and-the-watchdog",
        },
        clock: "1 s: watchdog check",
        spawn: ["job-watchdog", "watch-job"],
        light: ["job-watchdog", "watch-job"],
      },
      {
        what: "run_job builds the run token from the two flags and calls execute_job with event_queue.put as the way to report. From here on, code never reads a flag itself: it asks stop_requested(token).",
        where: ["sat_core/jobs.py:run_job", "sat_core/runtime.py:RunToken", "sat_core/jobs.py:execute_job"],
        light: ["job-main", "cancel-flag", "skip-flag"],
      },
      {
        what: "execute_job reports the machine and software first. put() only appends to a buffer: the queue's feeder thread, started by the first put(), pickles the event into the pipe, so the job never waits for the server.",
        where: ["sat_core/jobs.py:execute_job", "sat_core/environment.py:run_environment"],
        spawn: ["job-feeder", "put"],
        light: ["job-main", "put", "job-feeder"],
        fill: { "event-queue": 0.25 },
        move: [{ on: "event-queue", item: "environment" }],
      },
      {
        what: "The reader thread takes the event off the pipe and calls _apply, which changes the Job and saves what must be kept (here the environment, to SQLite), all under JobManager.lock.",
        where: ["sat_web/manager.py:JobManager._reader", "sat_web/manager.py:JobManager._apply"],
        why: {
          text: "The event loop, the endpoint pool, every reader thread and the Stop timer all touch the same Job objects. The GIL does not prevent a mix-up: a thread switch can fall between any two steps. The lock makes a change of several steps one step for everyone else.",
          link: "docs/guide/how-it-works.md#locks-and-threads",
        },
        light: ["reader", "lock-reader", "db-save"],
        fill: { "event-queue": 0 },
        move: [{ on: "db-save", item: "update" }],
        lock: { holder: "reader" },
      },
      {
        what: "_apply publishes the event. publish runs on the reader thread, but the WebSocket belongs to the event loop's thread, so it hands the message over with call_soon_threadsafe; the loop sends it, and live.ts patches the cached job.",
        where: ["sat_web/manager.py:JobManager.publish", "sat_web/manager.py:JobManager._fanout", "frontend/src/api/live.ts:applyEvents"],
        why: {
          text: "asyncio objects may only be touched from the loop's own thread, and the reader is another thread. call_soon_threadsafe is the one door between them.",
          link: "docs/guide/how-it-works.md#live-updates",
        },
        light: ["reader", "event-loop", "websocket", "cache-patch"],
        move: [{ on: "websocket", item: "environment" }],
        lock: { holder: "reader" },
      },
      {
        what: "solve_job encodes the problem, writes instance.cnf into the job's folder and sends the instance summary. Every event takes the path of the last three steps: queue, reader thread and lock, WebSocket, cache.",
        where: ["sat_core/jobs.py:solve_job", "sat_core/jobs.py:_build_instance"],
        light: ["job-main", "write-files", "job-folder"],
        fill: { "event-queue": 0.5 },
        move: [
          { on: "write-files", item: "instance.cnf" },
          { on: "event-queue", item: "instance" },
        ],
      },
      {
        what: "run_solver runs the chosen solver as an ordinary function call in this same process: the solver is the main thread. Every few thousand steps it asks the token, so Stop and the deadline can reach it. The other threads still get their turn.",
        where: ["sat_core/solver_registry.py:run_solver", "sat_core/runtime.py:stop_requested"],
        why: {
          text: "In a job process a run is a function call. A solver child process costs about 0.05 s per run to start and to send the formula through, which is invisible for one solve and hours for a benchmark of tiny runs, so a child exists only when the job asks for PyPy.",
          link: "docs/guide/how-it-works.md#every-process-and-its-threads",
        },
        clock: "5 ms: thread switch",
        light: ["job-main", "cancel-flag"],
        fill: { "event-queue": 0 },
      },
      {
        what: "The answer is judged (judge_answer: for SAT, the model against every clause, then decoded and checked as a solution of the problem), model.txt is written into the folder, and the result event goes up the queue.",
        where: ["sat_core/answers.py:judge_answer", "sat_core/jobs.py:solve_job"],
        light: ["job-main", "write-files"],
        fill: { "event-queue": 0.4 },
        move: [
          { on: "write-files", item: "model.txt" },
          { on: "event-queue", item: "result" },
        ],
      },
      {
        what: "execute_job sends done and run_job returns. Before the process exits, the feeder thread flushes what is still in the buffer.",
        where: ["sat_core/jobs.py:execute_job"],
        light: ["job-feeder", "event-queue"],
        fill: { "event-queue": 0.3 },
        move: [{ on: "event-queue", item: "done" }],
      },
      {
        what: "The process is gone with its threads. The reader thread sees it, drains what is left in the pipe and calls _finalize: the final status is saved, the log tail kept and the job published once more. Then _schedule runs again, so a waiting job can take the slot.",
        where: ["sat_web/manager.py:JobManager._reader", "sat_web/manager.py:JobManager._finalize"],
        fade: ["job", "job-main", "job-feeder", "job-watchdog", "spawn-job", "put", "watch-job", "cancel-flag", "skip-flag"],
        light: ["reader", "lock-reader", "db-save", "event-loop", "websocket"],
        fill: { "event-queue": 0 },
        move: [{ on: "websocket", item: "job: done" }],
        lock: { holder: "reader" },
        badge: { on: "lock", text: "J1: done" },
      },
      {
        what: "In the browser, applyEvents patches the cached job for each message and the result panel, which reads only the cache, redraws: the badge turns to done and the answer appears, here SAT and verified. The reader thread has ended with the job.",
        where: ["frontend/src/api/live.ts:applyEvents", "frontend/src/components/SolveResultPanel.tsx:SolveResultPanel"],
        fade: ["reader", "lock-reader", "event-queue"],
        light: ["live", "cache-patch", "cache", "cache-read", "page"],
        badge: { on: "page", text: "SAT" },
      },
      {
        what: "The job's folder stays after the job: the page's download link asks the server, which serves model.txt from it. Only deleting the job removes the folder.",
        where: ["sat_web/api.py:download_file", "sat_web/manager.py:JobManager.delete"],
        light: ["download", "job-folder", "event-loop"],
        move: [{ on: "download", item: "model.txt" }],
      },
    ],
    questions: [
      {
        q: "Why does even a tiny solve run in its own process?",
        a: "Solvers are pure Python that computes, and the GIL lets one thread per process compute at a time. A separate process also can be terminated when a solver ignores Stop, and a crash fails one job instead of the server. The choice is by kind of work, not by measured time.",
      },
      {
        q: "The GIL lets only one thread run at a time. Why does the server still need a lock?",
        a: "A thread switch can come between any two steps (about every 5 ms and whenever a thread waits on I/O). Without JobManager.lock, a Stop and a done event arriving together could interleave and leave a finished job marked cancelled. The lock makes a change of several steps one step.",
      },
      {
        q: "Does the job process write to the database?",
        a: "No. It writes only its own folder (instance.cnf, model.txt) and sends events up its queue; the server's reader thread applies them and the server alone writes SQLite. One owner of the database means no locking across processes.",
      },
    ],
  },
  {
    id: "benchmark-sequential",
    title: "A sequential benchmark",
    parts: ["browser", "page", "live", "cache", "server", "event-loop", "endpoint-pool", "reader", "lock", "db", "job", "job-main", "job-feeder", "job-watchdog"],
    layout: { browser: [0, 0], server: [420, 0], db: [420, 330], job: [920, 0] },
    start: ["browser", "page", "live", "cache", "server", "event-loop", "endpoint-pool", "lock", "db", "http", "websocket", "cache-patch", "cache-read", "lock-loop", "lock-pool", "db-save", "threadpool"],
    steps: [
      {
        what: "The user has set up a benchmark of 3 cases with 2 solvers each (6 runs, one worker) and clicks Run. The page sends POST /api/jobs with kind benchmark and the plan as the request.",
        where: ["frontend/src/api/queries.ts:useCreateJob"],
        light: ["page", "http", "event-loop"],
        move: [{ on: "http", item: "POST" }],
      },
      {
        what: "As for a solve, create_job hands the check to a thread of the endpoint pool. validate_job calls parse_request, which expands the plan into its cases and checks every value; a bad one is refused with a 422 that names the field. The normalized request is what the job will run.",
        where: ["sat_web/api.py:create_job", "sat_web/api.py:validate_job", "sat_core/benchmark.py:parse_request"],
        light: ["event-loop", "endpoint-pool", "threadpool"],
        move: [{ on: "threadpool", item: "validate" }],
      },
      {
        what: "submit saves the job as queued in SQLite, adds it under JobManager.lock and publishes it. _schedule finds a free slot, and _start makes the event queue and the two flags, spawns the job process and starts the reader thread job-N. These are steps 4 to 7 of the solve: the manager treats every kind alike, and the kind only travels to run_job as an argument.",
        where: ["sat_web/manager.py:JobManager.submit", "sat_web/manager.py:JobManager._schedule", "sat_web/manager.py:JobManager._start"],
        spawn: ["event-queue", "cancel-flag", "skip-flag", "spawn-job", "job", "job-main", "reader", "lock-reader"],
        light: ["lock", "lock-loop", "db-save", "db", "spawn-job", "job"],
        move: [{ on: "db-save", item: "insert" }],
        lock: { holder: "event-loop" },
        badge: { on: "lock", text: "J1: running" },
      },
      {
        what: "The page gets the 201 reply and opens the job's results page. It fetches the job and the rows so far (GET /api/jobs/1/rows, on a pool thread that reads the job's row list under the lock): there are none yet. From now on rows reach the page only through the WebSocket.",
        where: ["frontend/src/api/queries.ts:useRows", "sat_web/api.py:get_rows", "sat_web/manager.py:JobManager.rows"],
        light: ["http", "page", "cache", "cache-read", "endpoint-pool", "lock-pool", "lock"],
        move: [{ on: "http", item: "201 + job", back: true }],
        lock: { holder: "endpoint-pool" },
      },
      {
        what: "In the job process, run_job starts parent-watchdog and builds the run token, as for a solve. execute_job puts the environment event first; the queue's feeder thread, started by that first put(), sends it into the pipe.",
        where: ["sat_core/jobs.py:run_job", "sat_core/parallel.py:exit_when_parent_dies", "sat_core/jobs.py:execute_job"],
        clock: "1 s: watchdog check",
        spawn: ["job-watchdog", "watch-job", "job-feeder", "put"],
        light: ["job-watchdog", "watch-job", "job-main", "put", "job-feeder"],
        fill: { "event-queue": 0.2 },
        move: [{ on: "event-queue", item: "environment" }],
      },
      {
        what: "execute_job calls benchmark_job, which parses the stored request again (parse_request is deterministic, so the job gets the plan the server checked) and calls run_benchmark. That puts a plan event first: 3 cases x 2 solvers = 6 runs, none done. The reader applies it under the lock. A plan or progress event only marks the job dirty; every 0.2 s the event loop's flusher publishes the dirty summaries, so the progress bar moves in steps and not on every event.",
        where: ["sat_core/jobs.py:benchmark_job", "sat_core/benchmark.py:run_benchmark", "sat_web/manager.py:JobManager._apply", "sat_web/manager.py:JobManager.flush_summaries"],
        why: {
          text: "A benchmark of tiny runs changes its progress thousands of times a second, and one WebSocket message per change would flood the browser. Progress only marks the job dirty and one flusher publishes dirty summaries every 0.2 s. Rows and results are not throttled: they are data the page needs, so each is published as it arrives.",
          link: "docs/guide/how-it-works.md#live-updates",
        },
        light: ["job-main", "put", "job-feeder", "reader", "lock-reader", "lock"],
        fill: { "event-queue": 0 },
        move: [{ on: "event-queue", item: "plan" }],
        lock: { holder: "reader" },
      },
      {
        what: "Within 0.2 s, flush_summaries on the event loop finds the job dirty and publishes its summary: 0 of 6 runs. The page draws its progress bar from the cached summary.",
        where: ["sat_web/manager.py:JobManager.flush_summaries", "sat_web/manager.py:JobManager.publish_job"],
        clock: "0.2 s: summary flush",
        light: ["event-loop", "websocket", "live", "cache-patch", "cache"],
        move: [{ on: "websocket", item: "job: 0/6" }],
      },
      {
        what: "run_case takes case 1. It encodes the formula once, then runs each solver of the plan on that same formula, one after the other. Each run is a function call (run_solver) in the job's main thread: nothing else computes in this process, and without Measure memory no solver child exists.",
        where: ["sat_core/benchmark.py:run_case", "sat_core/solver_registry.py:run_solver"],
        why: {
          text: "A benchmark with one worker runs its cases one after another inside its own job process. A run is a function call because a solver child costs about 0.05 s per run to start and to send the formula through: invisible for one solve, hours for 200,000 tiny runs. Both solvers see the same CNF, so their rows compare.",
          link: "docs/guide/how-it-works.md#every-process-and-its-threads",
        },
        light: ["job-main"],
      },
      {
        what: "The first run ends. judge_answer checks the answer, run_case builds the row and passes it to add, which puts a row event and a progress event (1/6 runs) on the queue. put() only appends to a buffer; the feeder thread pickles the events into the pipe, so the solver never waits for the server.",
        where: ["sat_core/answers.py:judge_answer", "sat_core/benchmark.py:run_case", "sat_core/benchmark.py:run_benchmark"],
        light: ["job-main", "put", "job-feeder"],
        fill: { "event-queue": 0.5 },
        move: [{ on: "event-queue", item: "row 1" }],
      },
      {
        what: "The reader thread takes the row off the pipe. _apply, under the lock, appends it to the job's row list, writes it to SQLite with Store.add_row at once and publishes it; the progress event marks the job dirty.",
        where: ["sat_web/manager.py:JobManager._reader", "sat_web/manager.py:JobManager._apply", "sat_web/store.py:Store.add_row"],
        why: {
          text: "A row is saved the moment it arrives, not when the job ends: the rows finished before a Stop, a force stop or a crash are in SQLite and stay. The job's log is the exception, saved when the job ends.",
          link: "docs/guide/how-it-works.md#live-updates",
        },
        light: ["reader", "lock-reader", "lock", "db-save", "db"],
        fill: { "event-queue": 0 },
        move: [{ on: "db-save", item: "add_row" }],
        lock: { holder: "reader" },
      },
      {
        what: "publish hands the row to the event loop with call_soon_threadsafe, and the loop sends it over the WebSocket. In the browser applyEvents appends it to the cached rows by row index, and the results table and charts redraw.",
        where: ["sat_web/manager.py:JobManager.publish", "frontend/src/api/live.ts:applyEvents", "frontend/src/api/live.ts:appendRows"],
        why: {
          text: "The fetch of the rows and the stream of row events are two channels with no common order: a row can be in both, or arrive while the fetch is in flight. live.ts keeps rows by index and merges the events that arrive during a fetch, so the table is right in either order.",
          link: "docs/guide/how-it-works.md#consistency-between-rest-and-websocket",
        },
        light: ["reader", "event-loop", "websocket", "live", "cache-patch", "cache", "cache-read", "page"],
        move: [{ on: "websocket", item: "row 1" }],
        lock: { holder: "reader" },
      },
      {
        what: "The loop repeats. The second solver runs on the same formula and sends row 2; then case 2 is encoded and its two runs send rows 3 and 4. A row's index is the case's index times the number of solvers plus the solver's position, so the table sorts in plan order.",
        where: ["sat_core/benchmark.py:run_case"],
        light: ["job-main", "event-queue", "reader", "db-save", "websocket"],
        fill: { "event-queue": 0.4 },
        move: [
          { on: "event-queue", item: "row 4" },
          { on: "websocket", item: "row 4" },
        ],
        badge: { on: "page", text: "4/6 runs" },
      },
      {
        what: "Case 3 follows. Rows 5 and 6 take the path of the last three steps: put, feeder thread, pipe, reader thread, lock, SQLite, WebSocket, cache. The solver only ever waits for its own work, never for the browser.",
        where: ["sat_core/benchmark.py:run_case", "sat_web/manager.py:JobManager._apply"],
        light: ["job-main", "put", "job-feeder", "reader", "lock-reader", "db-save"],
        fill: { "event-queue": 0.5 },
        move: [
          { on: "event-queue", item: "row 6" },
          { on: "websocket", item: "row 6" },
        ],
        badge: { on: "page", text: "6/6 runs" },
      },
      {
        what: "run_benchmark returns all six rows, so benchmark_job returns True, because its row count equals plan.total_runs, and execute_job puts done. run_job returns; before the process exits, the feeder thread flushes what is still in the buffer.",
        where: ["sat_core/jobs.py:benchmark_job", "sat_core/jobs.py:execute_job"],
        light: ["job-main", "job-feeder", "event-queue"],
        fill: { "event-queue": 0.3 },
        move: [{ on: "event-queue", item: "done" }],
      },
      {
        what: "The process is gone with its threads. The reader thread sees it, drains the pipe and calls _finalize: the status becomes done, the progress is set to its total, the log tail is saved and the job is published once more. Then _schedule runs, so a waiting job can take the slot.",
        where: ["sat_web/manager.py:JobManager._reader", "sat_web/manager.py:JobManager._finalize"],
        fade: ["job", "job-main", "job-feeder", "job-watchdog", "spawn-job", "put", "watch-job", "cancel-flag", "skip-flag"],
        light: ["reader", "lock-reader", "lock", "db-save", "db", "event-loop", "websocket"],
        fill: { "event-queue": 0 },
        move: [{ on: "websocket", item: "job: done" }],
        lock: { holder: "reader" },
        badge: { on: "lock", text: "J1: done" },
      },
      {
        what: "In the browser applyEvents patches the cached job. The results page shows done with all six rows and swaps the Stop and Skip case buttons for Rerun. The rows are in SQLite and in the job's list, so a page opened later gets them from GET /rows.",
        where: ["frontend/src/api/live.ts:applyEvents", "frontend/src/pages/BenchmarkResults.tsx:BenchmarkResults"],
        fade: ["reader", "lock-reader", "event-queue"],
        light: ["live", "cache-patch", "cache", "cache-read", "page"],
        badge: { on: "page", text: "done" },
      },
    ],
    questions: [
      {
        q: "Why does a benchmark with one worker run all its cases in one process, not one process per case?",
        a: "A process costs about 0.05 s to start and to send the formula through, which is nothing for one solve but hours for a benchmark of 200,000 tiny runs. So the job process runs its cases one after another as function calls. Parallel runs use a pool, created once and reused, only when workers is above 1 and there is more than one case.",
      },
      {
        q: "The job process never talks to the browser. How do rows appear while it runs?",
        a: "Each row is an event: put on the job's queue, sent into the pipe by the feeder thread, read by the server's reader thread, saved to SQLite and published under JobManager.lock, handed to the event loop with call_soon_threadsafe, sent over the WebSocket and appended to the cache by applyEvents. The job only calls put().",
      },
      {
        q: "What happens to the finished rows if the server crashes in the middle of a benchmark?",
        a: "They are in SQLite, because every row is written when its event is applied. The next start finds the job saved as running and marks it interrupted, and its rows are still there. Nothing replays the run: it has to be rerun.",
      },
    ],
  },
  {
    id: "stop",
    title: "Stop, and the force stop",
    parts: ["browser", "page", "live", "cache", "server", "event-loop", "reader", "stop-timer", "lock", "db", "job", "job-main", "job-feeder", "job-watchdog"],
    layout: { browser: [0, 0], server: [420, 0], db: [420, 330], job: [920, 0] },
    start: ["browser", "page", "live", "cache", "server", "event-loop", "reader", "lock", "db", "job", "job-main", "job-feeder", "job-watchdog", "http", "websocket", "cache-patch", "cache-read", "lock-loop", "lock-reader", "db-save", "spawn-job", "watch-job", "put", "event-queue", "cancel-flag", "skip-flag"],
    steps: [
      {
        what: "Benchmark J1 is running (scenario 2): its main thread is inside a run and rows are arriving. The user presses Stop on the results page. The page sends POST /api/jobs/1/cancel.",
        where: ["frontend/src/api/queries.ts:useJobActions", "sat_web/api.py:cancel_job"],
        light: ["page", "http", "event-loop"],
        move: [{ on: "http", item: "POST" }],
        badge: { on: "lock", text: "J1: running" },
      },
      {
        what: "cancel runs on the event loop. Under the lock, _transition asks next_status what a stop does to a running job: it becomes cancelling at once, before the job has noticed anything. cancel sets the cancel flag, logs the request, publishes the new summary and keeps the process object for the timer.",
        where: ["sat_web/manager.py:JobManager.cancel", "sat_web/manager.py:JobManager._transition", "sat_web/lifecycle.py:next_status"],
        why: {
          text: "Stop is cooperative first: the job gets the chance to end through its own code and report its final event, and the flag is one bit that only says stop, so the server never waits for the job here. The forceful way comes after a grace period, in two steps.",
          link: "docs/guide/how-it-works.md#stop-skip-and-timeouts",
        },
        light: ["event-loop", "lock", "lock-loop", "cancel-flag", "websocket"],
        move: [
          { on: "cancel-flag", item: "set" },
          { on: "websocket", item: "job: cancelling" },
        ],
        lock: { holder: "event-loop" },
        badge: { on: "lock", text: "J1: cancelling" },
      },
      {
        what: "After releasing the lock, cancel starts a timer thread that will run force_stop after CANCEL_GRACE_SECONDS, 3 s, and returns the summary: the HTTP reply goes back at once.",
        where: ["sat_web/manager.py:JobManager.cancel", "sat_web/manager.py:CANCEL_GRACE_SECONDS"],
        why: {
          text: "The flag works only if the job asks it. Encoders never ask the token, and no solver can be made to. So every Stop also starts a timer that ends the process after a grace period. It is one thread per Stop, started by cancel and gone when it has run; nothing waits when nobody pressed Stop. It lives in the server: if the server dies the timer dies with it, and the watchdogs take over.",
          link: "docs/guide/how-it-works.md#daemons-and-the-watchdog",
        },
        clock: "3 s: CANCEL_GRACE_SECONDS",
        spawn: ["stop-timer", "lock-timer"],
        light: ["stop-timer", "http"],
        move: [{ on: "http", item: "200 + job", back: true }],
      },
      {
        what: "The job's main thread asks the run token at its next checkpoint: every 1,024 or 2,048 steps inside a solver (CHECK_EVERY), and before each solver entry in run_case. The token reads the cancel flag, so stop_requested is true. The solver returns CANCELLED (cancellation_status names the reason) and run_case returns False, without a row for the interrupted run.",
        where: ["sat_core/runtime.py:stop_requested", "sat_core/runtime.py:cancellation_status", "sat_core/benchmark.py:run_case", "sat_core/solver_registry.py:run_solver"],
        light: ["job-main", "cancel-flag"],
      },
      {
        what: "run_benchmark sees that a case did not finish and puts a cancelled event. benchmark_job then returns False, because rows are missing, and execute_job puts a second cancelled event. The feeder thread sends both, and the job process ends.",
        where: ["sat_core/benchmark.py:run_benchmark", "sat_core/jobs.py:benchmark_job", "sat_core/jobs.py:execute_job"],
        light: ["job-main", "put", "job-feeder"],
        fill: { "event-queue": 0.4 },
        move: [{ on: "event-queue", item: "cancelled" }],
      },
      {
        what: "The reader thread applies the cancelled events: they only record that a final event arrived, and the status stays cancelling. It sees that the process is gone, drains the pipe and calls _finalize. cancelling plus process exited gives cancelled; the status is saved, the log tail kept, and the job published.",
        where: ["sat_web/manager.py:JobManager._apply", "sat_web/manager.py:JobManager._finalize", "sat_web/lifecycle.py:next_status"],
        why: {
          text: "After a Stop the Stop decides the status, not the events: a cancelling job whose process ends is cancelled even when no final event arrived (a cancelled worker often ends without one), and done only when a done event came first because the work was already finished. The force stop below depends on this rule.",
          link: "docs/guide/how-it-works.md#statuses",
        },
        fade: ["job", "job-main", "job-feeder", "job-watchdog", "spawn-job", "put", "watch-job", "cancel-flag", "skip-flag"],
        light: ["reader", "lock-reader", "lock", "db-save", "db"],
        fill: { "event-queue": 0 },
        move: [{ on: "db-save", item: "update" }],
        lock: { holder: "reader" },
        badge: { on: "lock", text: "J1: cancelled" },
      },
      {
        what: "The summary reaches the browser through the WebSocket, and applyEvents patches the cached job. The results page shows cancelled and swaps Stop for Rerun. The rows finished before the Stop stay in the table, because each was saved when it arrived; the interrupted run has no row.",
        where: ["frontend/src/api/live.ts:applyEvents"],
        fade: ["reader", "lock-reader", "event-queue"],
        light: ["event-loop", "websocket", "live", "cache-patch", "cache", "cache-read", "page"],
        move: [{ on: "websocket", item: "job: cancelled" }],
      },
      {
        what: "Three seconds after the Stop, the timer runs force_stop. It takes the lock, sees that the process is no longer alive and returns: there is nothing to do. This is the usual Stop, over long before the grace period; the timer never mattered.",
        where: ["sat_web/manager.py:JobManager.cancel", "sat_web/manager.py:CANCEL_GRACE_SECONDS"],
        clock: "3 s: grace over",
        light: ["stop-timer", "lock-timer", "lock"],
        lock: { holder: "stop-timer" },
      },
      {
        what: "The same Stop on a job that does not answer. Benchmark J2 is running, and its main thread is inside spec.build in run_case, encoding a very large formula. Nothing in an encoder asks the token, so this job will not notice a Stop.",
        where: ["sat_core/benchmark.py:run_case"],
        fade: ["stop-timer", "lock-timer"],
        spawn: ["job", "job-main", "job-feeder", "job-watchdog", "spawn-job", "put", "watch-job", "cancel-flag", "skip-flag", "event-queue", "reader", "lock-reader"],
        light: ["job-main"],
        badge: { on: "lock", text: "J2: running" },
      },
      {
        what: "The user presses Stop. cancel does what it did in steps 2 and 3: the job becomes cancelling, the cancel flag is set, the summary is published, the timer starts and the reply goes back.",
        where: ["sat_web/api.py:cancel_job", "sat_web/manager.py:JobManager.cancel"],
        clock: "3 s: CANCEL_GRACE_SECONDS",
        spawn: ["stop-timer", "lock-timer"],
        light: ["page", "http", "event-loop", "lock", "lock-loop", "cancel-flag", "stop-timer"],
        move: [
          { on: "http", item: "POST" },
          { on: "cancel-flag", item: "set" },
        ],
        lock: { holder: "event-loop" },
        badge: { on: "lock", text: "J2: cancelling" },
      },
      {
        what: "The flag is set, but the main thread is busy inside spec.build and never reads it. No event comes up the queue, the reader waits, and the page shows cancelling. One second passes, then two.",
        where: ["sat_core/benchmark.py:run_case", "sat_core/runtime.py:stop_requested"],
        light: ["job-main", "cancel-flag"],
      },
      {
        what: "Three seconds after the Stop, force_stop runs on the timer thread. It takes the lock, finds the process still alive, writes the log line The worker did not stop in time; terminating it., and releases the lock.",
        where: ["sat_web/manager.py:JobManager.cancel", "sat_web/manager.py:CANCEL_GRACE_SECONDS"],
        clock: "3 s: CANCEL_GRACE_SECONDS",
        light: ["stop-timer", "lock-timer", "lock"],
        lock: { holder: "stop-timer" },
      },
      {
        what: "With the lock released, force_stop calls process.terminate(), and the operating system ends the job process.",
        where: ["sat_web/manager.py:JobManager.cancel"],
        why: {
          text: "Python cannot safely kill a thread from outside, but it can terminate a process. That is why a job is a process: an encoder or a solver that ignores Stop can still be ended. The log line is written under the lock and the terminate comes after the lock is released.",
          link: "docs/guide/how-it-works.md#jobs",
        },
        clock: "3 s: CANCEL_GRACE_SECONDS",
        spawn: ["terminate"],
        light: ["stop-timer", "terminate"],
        move: [{ on: "terminate", item: "terminate()" }],
      },
      {
        what: "The job process is gone with its threads. What was still in the feeder's buffer may never reach the pipe, so no cancelled event comes. The reader notices the dead process (it asks every 0.25 s), drains the pipe and calls _finalize. No final event was seen, but cancelling plus process exited is cancelled, not failed. The rows applied so far stay.",
        where: ["sat_web/manager.py:JobManager._reader", "sat_web/manager.py:JobManager._finalize", "sat_web/lifecycle.py:next_status"],
        clock: "0.25 s: reader poll",
        fade: ["job", "job-main", "job-feeder", "job-watchdog", "spawn-job", "put", "watch-job", "cancel-flag", "skip-flag"],
        light: ["reader", "lock-reader", "lock", "db-save", "db"],
        fill: { "event-queue": 0 },
        move: [{ on: "db-save", item: "update" }],
        lock: { holder: "reader" },
        badge: { on: "lock", text: "J2: cancelled" },
      },
      {
        what: "The browser receives cancelled over the WebSocket, as before. Had the job owned a pool or a solver child, terminate would have ended only the job process: each pool worker's parent-watchdog ends it when the job is gone, and a solver child ends when its stdin closes.",
        where: ["frontend/src/api/live.ts:applyEvents", "sat_core/parallel.py:exit_when_parent_dies", "sat_core/solver_process.py:exit_when_stdin_closes"],
        fade: ["reader", "lock-reader", "event-queue", "stop-timer", "lock-timer", "terminate"],
        light: ["event-loop", "websocket", "live", "cache-patch", "cache", "cache-read", "page"],
        move: [{ on: "websocket", item: "job: cancelled" }],
      },
    ],
    questions: [
      {
        q: "Why does Stop not simply kill the job?",
        a: "Because Stop is cooperative first: the flag lets the job end through its own code, with its final event and every finished row already saved. Killing is the fallback, after CANCEL_GRACE_SECONDS, for a job that does not answer. Python cannot kill a thread safely, which is the reason a job is a process: a process can always be terminated.",
      },
      {
        q: "What if the solver, or the encoder, never checks the token?",
        a: "Encoders never ask. The Stop sets the flag and starts a timer; three seconds later the timer finds the process alive, logs it and terminates it. The job is then cancelled, not failed, because the status rule says a cancelling job whose process ends is cancelled. Rows already applied stay in SQLite.",
      },
      {
        q: "What happens to a pool worker or a solver child when the job process is terminated?",
        a: "Nothing kills them directly. A pool worker's parent-watchdog sees its parent gone (it checks every second) and ends the worker with os._exit. A solver child reads the end of its stdin, which the operating system closes with the job process, and exits.",
      },
    ],
  },
];
