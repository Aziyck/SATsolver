// Every part of the runtime map, defined once: processes (cards), their rows
// (threads and in-process stores), the stores on disk and the channels between
// them. layoutParts() turns these specs into placed parts for a given layout;
// the map page and scenarios (VIS-1) may name only these ids. The facts come
// from docs/guide/how-it-works.md ("Every process and its threads", "Talking to
// a running job", "Locks and threads", "Parallel benchmark runs",
// "Persistence"), docs/guide/architecture.md and the code each comment names.

export type Kind = "browser" | "server" | "job" | "worker" | "child";

/** Where a card sits: the browser, the always-running server side, or the parts that exist only while a job runs. */
export type Zone = "browser" | "server" | "job";

/**
 * main: the thread that does the process's work; the process ends when it does.
 * helper: a thread that only waits on something (a pipe, a timer, a parent).
 * plain: browser code, which is not a thread of its own.
 * store: data kept inside the process (a cache, the job list), not a thread.
 */
export type Role = "main" | "helper" | "plain" | "store";

export type StoreIcon = "cache" | "jobs" | "db" | "folder";

// Every box has `explain`: one plain sentence, shown on hover and in a scenario's "New in this
// step" card, that says what the box is and why it is there. Where the label is plain, the
// sentence names the code name, so a developer can map the picture to the code.
export type ProcessSpec = { id: string; kind: Kind; zone: Zone; label: string; explain: string; lifetime?: string; x: number; y: number; w: number; rows: string[] };
export type RowSpec = { id: string; parent: string; label: string; explain: string; role: Role; tag?: string; sub?: string; icon?: StoreIcon };
/** A store outside every process: a file on disk. */
export type DiskSpec = { id: string; zone: Zone; label: string; explain: string; sub: string; lifetime: string; icon: StoreIcon; x: number; y: number; w: number; h: number };

/** A placed part, as the map draws it; a row's x and y are relative to its card. */
export type Part =
  | ({ type: "process" } & Omit<ProcessSpec, "rows"> & { h: number })
  | ({ type: "row" } & RowSpec & { x: number; y: number; w: number; h: number })
  | ({ type: "disk" } & DiskSpec);

/** pipe and queue cross processes; buffer (a queue or list) stays inside one process; the rest carry no data. */
export type ChannelKind = "http" | "websocket" | "spawn" | "flag" | "pipe" | "queue" | "buffer" | "watch" | "lock" | "db" | "file";

export type Side = "l" | "r";

/** A channel runs from one side of a part to one side of another: [part id, side]. The map places the point on that side. */
export type Channel = {
  id: string;
  kind: ChannelKind;
  from: [string, Side];
  to: [string, Side];
  label?: string;
  both?: boolean;
  /** Distance the route keeps from its ends when both ends face the same way (a loop). */
  offset?: number;
  /** Where the route turns between the two ends, 0 at the left end and 1 at the right; set apart channels that share a gap. */
  lane?: number;
  /** Where on its straight piece the label chip sits, 0 to 1 (default the middle). */
  labelAt?: number;
  /** Channels drawn as one bundle with one chip (the three pipes of a solver child); hover shows them apart. */
  bundle?: string;
  /** With helper threads hidden: the channels this one line stands for. */
  merged?: string[];
  /** Put the label chip near the far end: merged lines all leave one card, but arrive at different ones. */
  labelNearEnd?: boolean;
  /** Pixels the label chip moves down from its line (negative: up); parts two lines whose chips would touch. Not used with labelNearEnd. */
  labelDy?: number;
  /** How far short of its destination a travelling message stops, as a fraction of the route (default 0.2). */
  stopShort?: number;
};

export const HEAD = 38;
const ROW_H: Record<Role, number> = { main: 52, helper: 40, plain: 40, store: 50 };
const GAP = 6;
const PAD_LEFT = 40;
const PAD_RIGHT = 16;
const PAD_BOTTOM = 14;

export const PROCESSES: ProcessSpec[] = [];
export const ROWS: RowSpec[] = [];
export const DISKS: DiskSpec[] = [];
export const CHANNELS: Channel[] = [];

type RowArgs = [id: string, label: string, role: Role, explain: string, tag?: string, extra?: Partial<RowSpec>];

function addProcess(spec: Omit<ProcessSpec, "rows">, rows: RowArgs[]) {
  PROCESSES.push({ ...spec, rows: rows.map(([id]) => id) });
  for (const [id, label, role, explain, tag, extra] of rows) ROWS.push({ id, parent: spec.id, label, explain, role, tag, ...extra });
}

/** The threads a process adds to run a solver child; the job process and every pool worker have them. */
const CHILD_PIPES = {
  writer: "Writes the request into the solver child's stdin, so the main thread never waits on a full pipe.",
  readerOut: "Reads the solver child's stdout line by line and hands each line to the main thread.",
  readerErr: "Reads the solver child's stderr and keeps its last lines, for the server's console if the child fails.",
};

function channel(id: string, kind: ChannelKind, from: [string, Side], to: [string, Side], extra: Partial<Channel> = {}) {
  CHANNELS.push({ id, kind, from, to, ...extra });
}

// -- the browser -------------------------------------------------------------

addProcess(
  {
    id: "browser",
    kind: "browser",
    zone: "browser",
    label: "Browser",
    explain: "The WizSAT tab in the user's browser: it sends requests to the server over HTTP and gets live news of jobs over a WebSocket.",
    x: 0,
    y: 0,
    w: 270,
  },
  [
    ["page", "page (React)", "plain", "The screens the user reads and clicks, built with React; they show only what the browser's cache holds."],
    ["live", "live updates (WebSocket)", "plain", "One WebSocket to the server that receives every job event and patches the cache with it, so no page has to ask again (live.ts)."],
    ["cache", "React Query cache", "store", "The browser's copy of server data: pages read it, requests and live updates fill it.", undefined, { icon: "cache", sub: "the browser's copy of server data" }],
  ],
);

// -- the server and its data on disk ------------------------------------------

addProcess(
  {
    id: "server",
    kind: "server",
    zone: "server",
    label: "Server process",
    explain: "The program the user starts (python -m sat_web): it serves the page, keeps the list of jobs and starts a job process for each job.",
    x: 420,
    y: 0,
    w: 300,
  },
  [
    ["event-loop", "event loop", "main", "The server's main thread: it answers every HTTP request and WebSocket, so slow work must never run on it.", "main"],
    ["endpoint-pool", "endpoint thread pool", "helper", "Threads that do the slow part of a request (submits, database reads, file reads, deletes) while the event loop stays free (run_in_threadpool).", "pool"],
    ["reader", "job event reader", "helper", "One thread per running job: it reads the job's events from the event queue and records them in the job list (the thread job-N).", "daemon"],
    ["stop-timer", "Stop timer", "helper", "Started by Stop: it waits a grace period and ends the job process by force if the job has not stopped by itself.", "daemon"],
    // At most one waits at a time; it exists only after a worker process or its reader thread could not start (#424, #709).
    ["start-retry-timer", "Start retry timer", "helper", "Started when a worker process or its job event reader could not start: after START_RETRY_SECONDS it tries the jobs still waiting in the queue again. At most one waits at a time.", "daemon"],
    // The part id stays "lock": scenarios light it when a thread holds JobManager.lock.
    [
      "lock",
      "Job list (one lock)",
      "store",
      "Every job the server knows, and the one lock a server thread takes before it reads or changes them (JobManager and JobManager.lock).",
      undefined,
      { icon: "jobs", sub: "all jobs + the one lock" },
    ],
    // No channel: every other thread of the server can add a line to its queue, and the console is not on the map.
    ["console-writer", "console writer", "helper", "Writes the server's log lines to the console, so a console that takes no output holds up no job and no page (console_writer).", "daemon"],
  ],
);

DISKS.push(
  {
    id: "db",
    zone: "server",
    label: "Database",
    explain: "The SQLite file that keeps jobs and benchmark rows when the server stops; only the job list writes to it (Store).",
    sub: "SQLite, output/wizsat.db (Store lock)",
    lifetime: "kept",
    icon: "db",
    x: 420,
    y: 426,
    w: 300,
    h: 72,
  },
  // A job's folder outlives the job: it stays until the job is deleted (JobManager.delete).
  {
    id: "job-folder",
    zone: "server",
    label: "Job folders",
    explain: "One folder per job for its large files, kept outside the database: the formula and the model, or an export's snapshot and zip. The folder is deleted with the job.",
    sub: "output/jobs/N: instance.cnf, model.txt",
    lifetime: "kept until the job is deleted",
    icon: "folder",
    x: 420,
    y: 536,
    w: 300,
    h: 72,
  },
);

// -- what exists only while a job runs -------------------------------------------

addProcess(
  {
    id: "job",
    kind: "job",
    zone: "job",
    label: "Job process",
    explain: "A separate process for each job, so a long run never slows the server and Stop can always end it.",
    lifetime: "one per job",
    x: 920,
    y: 0,
    w: 320,
  },
  [
    ["job-main", "main thread", "main", "The thread that does the job: it makes the formula, runs the solver and adds each event to the event queue (put).", "main"],
    ["job-writer", "writer (stdin)", "helper", CHILD_PIPES.writer, "daemon"],
    ["job-reader-out", "reader (stdout)", "helper", CHILD_PIPES.readerOut, "daemon"],
    ["job-reader-err", "reader (stderr)", "helper", CHILD_PIPES.readerErr, "daemon"],
    ["job-feeder", "event queue feeder", "helper", "Sends the events the main thread puts in the queue through the pipe to the server, so the main thread never waits on the pipe.", "daemon"],
    ["job-watchdog", "parent watchdog", "helper", "Watches the server and ends this process when the server is gone, so no job runs on alone (parent-watchdog).", "daemon"],
    ["job-mirror", "Stop relay", "helper", "Only in a parallel benchmark: it passes Stop from the server's cancel flag on to every pool worker (benchmark-mirror).", "daemon"],
    ["job-pool", "process pool threads", "helper", "Only in a parallel benchmark: the threads of the process pool that send cases to the workers and collect their results (ProcessPoolExecutor).", "executor"],
  ],
);

/**
 * A parent that runs a solver child: its writer and two readers (run_in_child,
 * sat_core/solver_process.py). stdout lines go through the `lines` queue to the
 * parent's main thread; stderr only fills a tail buffer, read after the child ends
 * for the error message.
 */
function solverChild(n: string, parent: string, p: string, childId: string, c: string, x: number, y: number, lanes: number[]) {
  const [trunk, eof, spawn] = lanes;
  const bundle = `std-${n}`;
  addProcess(
    {
      id: childId,
      kind: "child",
      zone: "job",
      label: "Solver child",
      explain: "A separate process for one solver run, used to run the solver on PyPy or to measure the run's memory; it talks to its parent through three pipes.",
      lifetime: "PyPy or memory, per run",
      x,
      y,
      w: 250,
    },
    [
      [`${c}-main`, "main thread", "main", "Reads the request from stdin, runs the solver and writes its progress and its result to stdout.", "main"],
      [`${c}-lifeline`, "lifeline (stdin)", "helper", "Waits for stdin to close and then ends the child, so a child never outlives its parent (stdin-lifeline).", "daemon"],
    ],
  );
  channel(`spawn-${childId}`, "spawn", [parent, "r"], [childId, "l"], { lane: spawn });
  // The three pipes run side by side as one bundle; each keeps its own direction and meaning.
  channel(`pipe-stdin-${n}`, "pipe", [`${p}-writer`, "r"], [`${c}-main`, "l"], { label: "stdin", lane: trunk, labelAt: 0.5, bundle });
  channel(`pipe-stdout-${n}`, "pipe", [`${c}-main`, "l"], [`${p}-reader-out`, "r"], { label: "stdout", lane: trunk + 0.015, labelAt: 0.3, bundle });
  channel(`pipe-stderr-${n}`, "pipe", [`${c}-main`, "l"], [`${p}-reader-err`, "r"], { label: "stderr", lane: trunk + 0.03, labelAt: 0.75, bundle });
  // The parent keeps the child's stdin open for the run; the child ends when it closes (ADR 0006).
  channel(`lifeline-${n}`, "watch", [parent, "r"], [`${c}-lifeline`, "l"], { lane: eof });
  channel(`lines-${n}`, "buffer", [`${p}-reader-out`, "l"], [`${p}-main`, "l"], { label: n === "job" ? "lines" : undefined, offset: 12 });
  channel(`stderr-tail-${n}`, "buffer", [`${p}-reader-err`, "l"], [`${p}-main`, "l"], { label: n === "job" ? "tail" : undefined, offset: 22 });
}

function worker(n: string, y: number) {
  const id = `worker-${n}`;
  const first = n === "1";
  // The second worker's channels run beside the first one's, not on top of them.
  const k = first ? 0 : 0.03;
  addProcess(
    {
      id,
      kind: "worker",
      zone: "job",
      label: `Pool worker ${n}`,
      explain: "One process of the pool that runs benchmark cases side by side; it exists only when the benchmark asks for more than one worker.",
      lifetime: "only with workers > 1",
      x: 1500,
      y,
      w: 290,
    },
    [
      [`w${n}-main`, "main thread", "main", "Runs the cases the pool sends, one at a time, and sends each result back to the job process.", "main"],
      [`w${n}-watchdog`, "parent watchdog", "helper", "Watches the job process and ends this worker when the job process is gone (parent-watchdog).", "daemon"],
      [`w${n}-writer`, "writer (stdin)", "helper", CHILD_PIPES.writer, "daemon"],
      [`w${n}-reader-out`, "reader (stdout)", "helper", CHILD_PIPES.readerOut, "daemon"],
      [`w${n}-reader-err`, "reader (stderr)", "helper", CHILD_PIPES.readerErr, "daemon"],
    ],
  );
  channel(`spawn-${id}`, "spawn", ["job", "r"], [id, "l"], { lane: 0.42 + k });
  channel(`tasks-${n}`, "queue", ["job-pool", "r"], [`w${n}-main`, "l"], { label: first ? "tasks" : undefined, lane: 0.52 + k, labelAt: 0.4 });
  channel(`results-${n}`, "queue", [`w${n}-main`, "l"], ["job-pool", "r"], { label: first ? "results" : undefined, lane: 0.62 + k, labelAt: 0.25 });
  // benchmark-mirror passes Stop on (sat_core/parallel.py, run_cases_in_pool).
  channel(`cancel-event-${n}`, "flag", ["job-mirror", "r"], [`w${n}-main`, "l"], { label: first ? "cancel event" : undefined, lane: 0.72 + k, labelAt: 0.3, labelDy: -5 });
  // The same shared number as the job's skip time: the server writes it, and the job hands it to its workers at their start.
  channel(`skip-time-${n}`, "flag", ["job-main", "r"], [`w${n}-main`, "l"], { label: first ? "skip time" : undefined, lane: 0.8 + k, labelAt: 0.78, labelDy: 5 });
  channel(`watch-${id}`, "watch", [`w${n}-watchdog`, "l"], ["job", "r"], { lane: 0.9 + k, stopShort: 0.1 });
  solverChild(n, id, `w${n}`, `child-${n}`, `c${n}`, 1990, y, [0.4, 0.6, 0.2]);
}

solverChild("job", "job", "job", "child-job", "cj", 1500, 0, [0.1, 0.2, 0.03]);
worker("1", 230);
worker("2", 600);

// -- the channels between the other parts ------------------------------------

// Chips (labels and messages) stay clear of each other and of a box's text ("no chip covers" in
// frontend/e2e/visualisation.spec.ts). A chip may lie over a box's border on purpose: put(), token,
// patch, lines, results, "cnf view, inputs, snapshot, delete" and the label of the cancel flag sit on the edge
// of a row or a disk, because the lines they name start or end there and the gap has no room.

channel("http", "http", ["page", "r"], ["event-loop", "l"], { label: "HTTP", both: true });
// Every endpoint runs on the event loop; it hands slow work to Starlette's thread pool and
// writes the reply itself when the result is back (sat_web/api.py, run_in_threadpool).
channel("threadpool", "buffer", ["event-loop", "r"], ["endpoint-pool", "r"], { label: "hand off", both: true, offset: 40, labelNearEnd: true, stopShort: 0.5 });
channel("websocket", "websocket", ["event-loop", "l"], ["live", "r"], { label: "WebSocket" });
// Pages read only the cache; live.ts patches it with each WebSocket event (frontend/src/api/live.ts).
channel("cache-patch", "buffer", ["live", "l"], ["cache", "l"], { label: "patch", offset: 12 });
channel("cache-read", "buffer", ["cache", "l"], ["page", "l"], { label: "read", offset: 24 });

channel("spawn-job", "spawn", ["server", "r"], ["job", "l"], { lane: 0.5 });
// The cancel and skip handlers run on the event loop: one sets the job's cancel flag, the other writes the time of the press (JobManager.cancel, .skip).
// Not drawn: Stop of a tag group (JobManager.stop_group) calls cancel on the endpoint pool, under one hold of the lock.
channel("cancel-flag", "flag", ["event-loop", "r"], ["job-main", "l"], { label: "cancel flag", lane: 0.35, labelAt: 0.4, labelDy: -5 });
channel("skip-time", "flag", ["event-loop", "r"], ["job-main", "l"], { label: "skip time", lane: 0.4, labelAt: 0.6, labelDy: 5 });
// Drawn for the usual case. The reader also ends a job whose events it cannot record (_reader) and one that hangs after
// its final event (_end_hanging_worker), and _start ends one whose reader could not start. A Stop whose timer cannot start ends the job on the event loop (JobManager.cancel).
channel("terminate", "flag", ["stop-timer", "r"], ["job", "l"], { label: "terminate", lane: 0.2 });
channel("event-queue", "queue", ["job-feeder", "l"], ["reader", "r"], { label: "event queue", lane: 0.6 });
channel("watch-job", "watch", ["job-watchdog", "l"], ["server", "r"], { lane: 0.8 });

// Every server thread that reads or changes jobs takes JobManager.lock first
// (sat_web/manager.py: cancel on the event loop, submit, submit_group, stop_group, delete and set_tag
// on the endpoint pool, _apply on the reader thread, force_stop on the Stop timer, _retry_start on the start retry timer).
channel("lock-loop", "lock", ["event-loop", "l"], ["lock", "l"], { offset: 12 });
channel("lock-pool", "lock", ["endpoint-pool", "l"], ["lock", "l"], { offset: 18 });
channel("lock-reader", "lock", ["reader", "l"], ["lock", "l"], { offset: 24 });
channel("lock-timer", "lock", ["stop-timer", "l"], ["lock", "l"], { offset: 30 });
channel("lock-retry", "lock", ["start-retry-timer", "l"], ["lock", "l"], { offset: 36 });
// The manager calls the Store while it holds its lock; the Store never calls back. Five calls skip
// the lock: full_request loads a job's request on the endpoint pool, its CNF texts from the
// folder (stored_request loads it without them: the row view then reads only its row's file);
// rows, rows_reply, csv_reply and row load a benchmark's rows, also while it runs (#104, #578, #624);
// submit and submit_group save the new jobs before they are listed, and an export's submit loads its sources' rows for the snapshot;
// compact, after Restart numbering, rewrites the file under the Store's own lock only.
// db-save is a call under the lock; db-pool is one of the five calls above, on the endpoint pool.
channel("db-save", "db", ["lock", "l"], ["db", "l"], { label: "save, load", offset: 40, labelAt: 0.7 });
channel("db-pool", "db", ["endpoint-pool", "l"], ["db", "l"], { label: "save, load", offset: 50, labelAt: 0.6 });

// In the job process: put() only appends to the queue's buffer; the feeder thread sends it.
channel("put", "buffer", ["job-main", "r"], ["job-feeder", "r"], { label: "add event", offset: 42 });
// The mirror reads the same run token the main thread asks (stop_requested).
channel("token", "flag", ["job-main", "r"], ["job-mirror", "r"], { label: "token", offset: 4 });
// A job writes instance.cnf and, when it simplified, instance.simplified.cnf (solve and generate) and
// model.txt (solve) into its folder; an
// export job reads snapshot.jsonl, writes export.zip and deletes the snapshot (sat_core/jobs.py).
// The server writes a pasted formula to inputs/, or an export's snapshot, when the job is
// submitted (JobManager.submit and submit_group, on the endpoint pool). It serves the downloads on the
// event loop, and on the endpoint pool reads the formula for the CNF viewer, reads inputs/
// back (full_request) and deletes the folder with the job (sat_web/api.py, manager.py).
channel("write-files", "file", ["job-main", "l"], ["job-folder", "r"], { label: "read, write", lane: 0.75 });
channel("download", "file", ["job-folder", "l"], ["event-loop", "l"], { label: "download", offset: 52, labelAt: 0.75 });
channel("folder-pool", "file", ["job-folder", "l"], ["endpoint-pool", "l"], { label: "cnf view, inputs, snapshot, delete", offset: 62, labelAt: 0.25 });

// -- layout ------------------------------------------------------------------------

/**
 * What the viewer changed: where cards and disks are, the order of rows in each
 * card, and how far each line's route was dragged (by routeKeyOf: a bundle moves
 * as one). A route shift is a change of lane (a fraction of the gap) for a line
 * between two cards, and of offset (pixels) for a loop beside one card.
 */
export type Layout = { positions: Record<string, { x: number; y: number }>; order: Record<string, string[]>; routes: Record<string, number> };

export const DEFAULT_LAYOUT: Layout = { positions: {}, order: {}, routes: {} };

/** The key a line's route change is saved under: its bundle, so the three std pipes move together, or its own id. */
export function routeKeyOf(c: Channel): string {
  return c.bundle ?? c.id;
}

/** Every key a route change may be saved under: channels, bundles, and the merged lines of the helper switch. */
function isRouteKey(key: string): boolean {
  if (CHANNELS.some((c) => c.id === key || c.bundle === key)) return true;
  const pieces = key.split("+");
  return pieces.length > 1 && pieces.every((id) => CHANNELS.some((c) => c.id === id));
}

/** A saved layout made safe: unknown ids dropped, missing rows added back in catalogue order, bad values ignored. */
export function cleanLayout(raw: unknown): Layout {
  const layout: Layout = { positions: {}, order: {}, routes: {} };
  if (!raw || typeof raw !== "object") return layout;
  const { positions, order, routes } = raw as Partial<Layout>;
  const movable = new Set([...PROCESSES.map((p) => p.id), ...DISKS.map((d) => d.id)]);
  if (positions && typeof positions === "object") {
    for (const [id, point] of Object.entries(positions)) {
      if (movable.has(id) && point && Number.isFinite(point.x) && Number.isFinite(point.y)) layout.positions[id] = { x: point.x, y: point.y };
    }
  }
  if (order && typeof order === "object") {
    for (const process of PROCESSES) {
      const saved = (order as Record<string, unknown>)[process.id];
      if (!Array.isArray(saved)) continue;
      const known = saved.filter((id, i): id is string => typeof id === "string" && process.rows.includes(id) && saved.indexOf(id) === i);
      layout.order[process.id] = [...known, ...process.rows.filter((id) => !known.includes(id))];
    }
  }
  if (routes && typeof routes === "object") {
    for (const [key, shift] of Object.entries(routes)) if (isRouteKey(key) && Number.isFinite(shift)) layout.routes[key] = shift;
  }
  return layout;
}

/**
 * The full row order of a card after the viewer dragged its visible rows into
 * `visible`: hidden rows keep their places, the visible ones fill the other
 * places in their new order.
 */
export function reorder(full: string[], visible: string[]): string[] {
  const shown = new Set(visible);
  let next = 0;
  return full.map((id) => (shown.has(id) ? visible[next++] : id));
}

/**
 * The placed parts for a layout; with helpers off, helper threads are left out
 * and the cards shrink. `include` keeps only some parts (a scenario's).
 */
export function layoutParts(layout: Layout = DEFAULT_LAYOUT, helpers = true, include: (id: string) => boolean = () => true): Part[] {
  const parts: Part[] = [];
  for (const spec of PROCESSES) {
    if (!include(spec.id)) continue;
    const { rows, ...card } = spec;
    const order = layout.order[spec.id] ?? rows;
    const at = layout.positions[spec.id] ?? { x: spec.x, y: spec.y };
    let top = HEAD;
    const placed: Part[] = [];
    for (const id of order) {
      const row = ROWS.find((r) => r.id === id)!;
      if ((!helpers && row.role === "helper") || !include(id)) continue;
      const h = ROW_H[row.role];
      placed.push({ type: "row", ...row, x: PAD_LEFT, y: top, w: spec.w - PAD_LEFT - PAD_RIGHT, h });
      top += h + GAP;
    }
    parts.push({ type: "process", ...card, x: at.x, y: at.y, h: top + PAD_BOTTOM }, ...placed);
  }
  for (const disk of DISKS) if (include(disk.id)) parts.push({ type: "disk", ...disk, ...(layout.positions[disk.id] ?? {}) });
  return parts;
}

/** The name a channel goes by in a merged line's chip. */
function nameOf(c: Channel): string {
  if (c.label) return c.label;
  if (c.kind === "spawn" || c.kind === "watch") return c.kind;
  return c.id.replace(/-(job|\d+)$/, "").replace(/-/g, " ");
}

const KIND_RANK: ChannelKind[] = ["pipe", "queue", "buffer", "flag", "file", "db", "lock", "http", "websocket", "watch", "spawn"];

/**
 * The channels between the parts shown. A channel whose end is a hidden row ends
 * on that row's card instead; one that would then run from a card to itself is
 * left out (it was inside the card). Moved channels that now join the same two
 * parts become one line that names them all. Channels whose two ends are both
 * still shown (spawn, the cancel flag and the skip time) keep their own lines.
 */
export function visibleChannels(parts: Part[]): Channel[] {
  const shown = new Set(parts.map((p) => p.id));
  const parentOf = (id: string) => ROWS.find((r) => r.id === id)?.parent;
  const kept: Channel[] = [];
  const groups = new Map<string, Channel[]>();
  for (const c of CHANNELS) {
    const from: [string, Side] = shown.has(c.from[0]) ? c.from : [parentOf(c.from[0])!, c.from[1]];
    const to: [string, Side] = shown.has(c.to[0]) ? c.to : [parentOf(c.to[0])!, c.to[1]];
    if (from === c.from && to === c.to) {
      kept.push(c);
      continue;
    }
    if (processOf(parts, from[0]) === processOf(parts, to[0])) continue;
    const key = [from[0], to[0]].sort().join("|");
    groups.set(key, [...(groups.get(key) ?? []), { ...c, from, to }]);
  }
  for (const group of groups.values()) {
    if (group.length === 1) {
      kept.push(group[0]);
      continue;
    }
    const [first] = group;
    const kind = KIND_RANK.find((k) => group.some((c) => c.kind === k)) ?? first.kind;
    kept.push({
      id: group.map((c) => c.id).join("+"),
      kind,
      from: first.from,
      to: first.to,
      label: [...new Set(group.map(nameOf))].join(" \u00b7 "),
      both: group.some((c) => c.from[0] !== first.from[0]),
      lane: first.lane,
      merged: group.map((c) => c.id),
      labelNearEnd: true,
    });
  }
  return kept;
}

// -- lookups ---------------------------------------------------------------------

/** The card a part belongs to (a card is its own); a disk is its own too. */
export function processOf(parts: Part[], id: string): string | undefined {
  const part = parts.find((p) => p.id === id);
  if (!part) return undefined;
  return part.type === "row" ? part.parent : part.id;
}

/** The centre of a part on the canvas (rows are placed relative to their card). */
export function centreOf(parts: Part[], id: string): { x: number; y: number } {
  const part = parts.find((p) => p.id === id)!;
  if (part.type === "row") {
    const card = parts.find((p) => p.id === part.parent)!;
    return { x: card.x + part.x + part.w / 2, y: card.y + part.y + part.h / 2 };
  }
  return { x: part.x + part.w / 2, y: part.y + part.h / 2 };
}
