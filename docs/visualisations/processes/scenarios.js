// The scenarios of "How WizSAT runs", as data. There is no drawing code here:
// index.html draws the map and plays whatever is listed below.
//
// A scenario: { id, title, start, steps, questions }.
//   id         used in the address: #solve-cpython/12 (steps count from 1)
//   start      parts that are alive before the first step
//   steps      the steps, in order (below)
//   questions  two or three likely examiner questions: [{ q, a }]
//
// A step, with its keys in this order (tests/test_visualisation_refs.py names a
// step by counting its "what" lines, so "what" comes before "where"):
//   what   one or two sentences: what happens; it starts its line or follows "{" directly
//   where  code references, each "<path>:<name>" (a def, class or module-level
//          name; Class.member for a method or attribute); the test checks them
//   why    only on a design decision: { text, link } with link = a repo path,
//          optionally "#anchor", of the ADR or guide section
//   clock  a real duration shown as a label ("5 ms: thread switch")
//   spawn  parts that start (stay alive until faded)
//   fade   parts that end
//   light  parts highlighted in this step only
//   fill   { channel: 0..1 } fill level of a pipe or queue, or a raised flag; stays until changed
//   move   [{ on: channel, item: "label", back?: true, branch?: n }] messages that travel in this step
//   lock   { holder: lane, waiting?: [lane] } who holds JobManager.lock in this step
//   badge  { on: lane or box, text } a pill that stays until replaced; an empty text removes it.
//          SAT, UNSAT, ... take the run-status colours; any other text is neutral.
//
// The part identifiers (boxes, lanes, channels, "lock") are defined once, by the
// map in index.html. A step that names another one shows an error there.

window.WIZSAT_SCENARIOS = [
  {
    id: "solve-cpython",
    title: "A solve on CPython",
    start: ["browser", "page", "live", "http", "websocket", "server", "event-loop", "endpoint-pool", "lock"],
    steps: [
      {
        what: "The page is open and its WebSocket to /api/ws is already connected: it was opened when the app loaded. The server's event loop holds it and has sent a hello that lists every job. No job exists yet.",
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
        what: "create_job validates the request on a thread of the endpoint pool (run_in_threadpool). A bad value is refused here with a 422 that names the field; this one is fine.",
        where: ["sat_web/api.py:create_job", "sat_web/api.py:validate_job", "sat_core/jobs.py:parse_solve_request"],
        light: ["event-loop", "endpoint-pool"],
      },
      {
        what: "JobManager.submit, on the event loop, inserts the job into SQLite as queued (the store has its own lock), then, under JobManager.lock, adds the in-memory Job to the list, publishes its summary and calls _schedule.",
        where: ["sat_web/manager.py:JobManager.submit", "sat_web/manager.py:JobManager._schedule"],
        light: ["event-loop", "lock"],
        lock: { holder: "event-loop" },
        badge: { on: "server", text: "job: queued" },
      },
      {
        what: "A slot is free (fewer than max_parallel_jobs jobs running), so _start makes this job's event queue, an operating-system pipe, and its two flags, cancel and skip. The job is now running.",
        where: ["sat_web/manager.py:JobManager._start"],
        why: {
          text: "One queue per job, made here, not one shared by all jobs: a job's events never mix with another's, and each reader thread reads exactly one pipe. The two flags are one bit each and can only say stop, so they need no lock.",
          link: "docs/guide/how-it-works.md#every-process-and-its-threads",
        },
        spawn: ["event-queue", "cancel-flag", "skip-flag"],
        light: ["event-queue", "cancel-flag", "skip-flag"],
        lock: { holder: "event-loop" },
        badge: { on: "server", text: "job: running" },
      },
      {
        what: "_start spawns the job process: a fresh interpreter that runs run_job. It is a process and not a thread, even for a tiny solve.",
        where: ["sat_web/manager.py:JobManager._start", "sat_core/jobs.py:run_job"],
        why: {
          text: "Processes, not threads: the solvers are pure Python, so the GIL would let only one thread compute; a process can be terminated when a solver ignores Stop; and a worker that crashes becomes a failed job, not a dead server.",
          link: "docs/guide/how-it-works.md#jobs",
        },
        spawn: ["spawn-job", "job", "job-main"],
        light: ["spawn-job", "job"],
        lock: { holder: "event-loop" },
      },
      {
        what: "Then _start starts the reader thread, named job-N. It waits on the event queue, asking every 0.25 s whether the process is still alive.",
        where: ["sat_web/manager.py:JobManager._reader"],
        clock: "0.25 s: reader poll",
        spawn: ["reader"],
        light: ["reader", "event-queue"],
        lock: { holder: "event-loop" },
      },
      {
        what: "Only now does create_job return: the HTTP reply carries the job summary. The page puts ?job=7 in its address and fetches the job once; after that it only listens to the WebSocket.",
        where: ["sat_web/api.py:create_job", "frontend/src/api/queries.ts:useJob"],
        light: ["http", "event-loop", "page"],
        move: [{ on: "http", item: "201 + job", back: true }],
      },
      {
        what: "In the new process, run_job first starts parent-watchdog: a thread that waits on the parent's process handle in slices of 1 s and ends this process with os._exit when the server is gone.",
        where: ["sat_core/jobs.py:run_job", "sat_core/parallel.py:exit_when_parent_dies"],
        why: {
          text: "A multiprocessing daemon would die with its parent for free, but a daemon may not start child processes and a benchmark job starts a pool. So job processes are not daemons, and this thread replaces the automatic death.",
          link: "docs/guide/how-it-works.md#daemons-and-the-watchdog",
        },
        clock: "1 s: watchdog check",
        spawn: ["job-watchdog"],
        light: ["job", "job-watchdog"],
      },
      {
        what: "run_job builds the run token from the two flags and calls execute_job with event_queue.put as the way to report. From here on, code never reads a flag itself: it asks stop_requested(token).",
        where: ["sat_core/jobs.py:run_job", "sat_core/runtime.py:RunToken", "sat_core/jobs.py:execute_job"],
        light: ["job-main", "cancel-flag", "skip-flag"],
      },
      {
        what: "execute_job reports the machine and software first. put() only appends to a buffer: the queue's feeder thread, started by the first put(), pickles the event into the pipe, so the job never waits for the server.",
        where: ["sat_core/jobs.py:execute_job", "sat_core/environment.py:run_environment"],
        spawn: ["job-feeder"],
        light: ["job-main", "job-feeder", "event-queue"],
        fill: { "event-queue": 0.25 },
        move: [{ on: "event-queue", item: "environment" }],
      },
      {
        what: "The reader thread takes the event off the pipe and calls _apply, which changes the Job and saves what must be kept, all under JobManager.lock.",
        where: ["sat_web/manager.py:JobManager._reader", "sat_web/manager.py:JobManager._apply"],
        why: {
          text: "The event loop, the endpoint pool, every reader thread and the Stop timer all touch the same Job objects. The GIL does not prevent a mix-up: a thread switch can fall between any two steps. The lock makes a change of several steps one step for everyone else.",
          link: "docs/guide/how-it-works.md#locks-and-threads",
        },
        light: ["reader", "lock"],
        fill: { "event-queue": 0 },
        lock: { holder: "reader" },
      },
      {
        what: "_apply publishes the event. publish runs on the reader thread, but the WebSocket belongs to the event loop's thread, so it hands the message over with call_soon_threadsafe. The event loop queues it for each open socket and events() sends it to the browser.",
        where: ["sat_web/manager.py:JobManager.publish", "sat_web/manager.py:JobManager._fanout", "sat_web/api.py:events"],
        why: {
          text: "asyncio objects may only be touched from the loop's own thread, and the reader is another thread. call_soon_threadsafe is the one door between them.",
          link: "docs/guide/how-it-works.md#live-updates",
        },
        light: ["reader", "event-loop", "websocket"],
        lock: { holder: "reader" },
        move: [{ on: "websocket", item: "environment" }],
      },
      {
        what: "solve_job encodes the problem (progress events), writes instance.cnf and sends the instance summary. Every event takes the path of the last three steps: queue, reader thread, lock, WebSocket.",
        where: ["sat_core/jobs.py:solve_job", "sat_core/jobs.py:_build_instance"],
        light: ["job-main", "job-feeder", "event-queue"],
        fill: { "event-queue": 0.5 },
        move: [{ on: "event-queue", item: "instance" }],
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
        what: "The answer is judged (judge_answer: for SAT, the model against every clause, then decoded and checked as a solution of the problem), model.txt is written, and the result event goes up the queue, then through the reader thread to the browser the same way.",
        where: ["sat_core/answers.py:judge_answer", "sat_core/jobs.py:solve_job"],
        light: ["job-main", "job-feeder", "event-queue"],
        fill: { "event-queue": 0.4 },
        move: [{ on: "event-queue", item: "result" }],
      },
      {
        what: "execute_job sends done, run_job returns and the process exits; the feeder thread first flushes what is still buffered. The job process and its threads are gone; the two flags belong to the server's Job and stay.",
        where: ["sat_core/jobs.py:execute_job"],
        light: ["event-queue"],
        fade: ["job", "job-main", "job-feeder", "job-watchdog", "spawn-job"],
        fill: { "event-queue": 0.3 },
        move: [{ on: "event-queue", item: "done" }],
      },
      {
        what: "The reader thread sees the process gone, drains what is left in the pipe and calls _finalize: the final status is recorded, the log tail saved and the job published once more. Then _schedule runs again, so a waiting job can take the free slot.",
        where: ["sat_web/manager.py:JobManager._reader", "sat_web/manager.py:JobManager._finalize"],
        light: ["reader", "event-loop", "websocket"],
        fade: ["event-queue"],
        fill: { "event-queue": 0 },
        lock: { holder: "reader" },
        badge: { on: "server", text: "job: done" },
        move: [{ on: "websocket", item: "job: done" }],
      },
      {
        what: "In the browser, applyEvents patches the cached job for each message, and the result panel redraws: the badge turns to done and the answer appears, here SAT and verified. The reader thread has ended with the job.",
        where: ["frontend/src/api/live.ts:applyEvents", "frontend/src/components/SolveResultPanel.tsx:SolveResultPanel"],
        fade: ["reader", "cancel-flag", "skip-flag"],
        light: ["live", "page"],
        badge: { on: "page", text: "SAT" },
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
        q: "How does a result reach the browser, and why not directly?",
        a: "The job puts it on its event queue; the job's reader thread in the server applies it under the lock and hands it to the event loop with call_soon_threadsafe; the loop sends it over the WebSocket. The browser only ever talks to the server, which keeps one place that owns every job's state.",
      },
    ],
  },
];
