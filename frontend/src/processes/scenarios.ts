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
];
