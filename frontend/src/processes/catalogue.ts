// Every part of the runtime map, defined once: processes, their threads, the
// database, JobManager.lock and the channels between them. The map page draws
// from this; scenarios (VIS-1) may name only these parts. The facts come from
// docs/guide/how-it-works.md ("Every process and its threads", "Talking to a
// running job", "Locks and threads", "Parallel benchmark runs") and the code
// each comment names.

export type Kind = "browser" | "server" | "job" | "worker" | "child";

/**
 * main: the thread that does the process's work; the process ends when it does.
 * helper: a thread that only waits on something (a pipe, a timer, a parent).
 * plain: browser code, which is not a thread of its own.
 */
export type Role = "main" | "helper" | "plain";

export type Part =
  | { type: "process"; id: string; kind: Kind; label: string; x: number; y: number; w: number; h: number }
  | { type: "thread"; id: string; parent: string; label: string; role: Role; tag?: string; x: number; y: number; w: number; h: number }
  | { type: "lock"; id: string; parent: string; label: string; x: number; y: number; w: number; h: number }
  | { type: "db"; id: string; label: string; sub: string; x: number; y: number; w: number; h: number };

/** pipe and queue cross processes; buffer (a queue or list) stays inside one process; the rest carry no data. */
export type ChannelKind = "http" | "websocket" | "spawn" | "flag" | "counter" | "pipe" | "queue" | "buffer" | "watch" | "db";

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
  /** Where on its straight piece the label chip sits, 0 to 1 (default the middle); sets apart chips of channels that leave one row together. */
  labelAt?: number;
};

export const HEAD = 36;
const MAIN_H = 48;
const HELPER_H = 36;
const GAP = 5;
const PAD_LEFT = 26;
const PAD_RIGHT = 14;
const PAD_BOTTOM = 12;
const LOCK_H = 44;

export const PARTS: Part[] = [];
export const CHANNELS: Channel[] = [];

type ThreadSpec = [id: string, label: string, role: Role, tag?: string];

/** A process card with its threads stacked inside; the card is as tall as its content. */
function addProcess(id: string, kind: Kind, label: string, x: number, y: number, w: number, threads: ThreadSpec[], withLock = false) {
  let top = HEAD;
  const parts: Part[] = threads.map(([threadId, threadLabel, role, tag]) => {
    const h = role === "main" ? MAIN_H : HELPER_H;
    const part: Part = { type: "thread", id: threadId, parent: id, label: threadLabel, role, tag, x: PAD_LEFT, y: top, w: w - PAD_LEFT - PAD_RIGHT, h };
    top += h + GAP;
    return part;
  });
  if (withLock) {
    parts.push({ type: "lock", id: "lock", parent: id, label: "JobManager.lock", x: PAD_LEFT, y: top + 4, w: w - PAD_LEFT - PAD_RIGHT, h: LOCK_H });
    top += LOCK_H + GAP + 4;
  }
  PARTS.push({ type: "process", id, kind, label, x, y, w, h: top + PAD_BOTTOM }, ...parts);
}

function channel(id: string, kind: ChannelKind, from: [string, Side], to: [string, Side], extra: Partial<Channel> = {}) {
  CHANNELS.push({ id, kind, from, to, ...extra });
}

// -- the processes ---------------------------------------------------------

addProcess("browser", "browser", "Browser", 0, 0, 230, [
  ["page", "page (React)", "plain"],
  ["live", "live.ts (WebSocket)", "plain"],
]);

addProcess(
  "server",
  "server",
  "Server process",
  380,
  0,
  250,
  [
    ["event-loop", "event loop", "main", "main"],
    ["endpoint-pool", "endpoint thread pool", "helper", "pool"],
    ["reader", "job-N (reader thread)", "helper", "daemon"],
    ["stop-timer", "Stop timer", "helper", "daemon"],
  ],
  true,
);

PARTS.push({ type: "db", id: "db", label: "Database", sub: "SQLite, output/wizsat.db (Store lock)", x: 380, y: 340, w: 250, h: 70 });

addProcess("job", "job", "Job process", 820, 0, 280, [
  ["job-main", "main thread", "main", "main"],
  ["job-writer", "writer (stdin)", "helper", "daemon"],
  ["job-reader-out", "reader (stdout)", "helper", "daemon"],
  ["job-reader-err", "reader (stderr)", "helper", "daemon"],
  ["job-feeder", "event queue feeder", "helper", "daemon"],
  ["job-watchdog", "parent-watchdog", "helper", "daemon"],
  ["job-mirror", "benchmark-mirror", "helper", "daemon"],
  ["job-pool", "inside ProcessPoolExecutor", "helper", "executor"],
]);

/**
 * A parent that runs a solver child: its writer and two readers (run_in_child,
 * sat_core/solver_process.py). stdout lines go through the `lines` queue to the
 * parent's main thread; stderr only fills a tail buffer, read after the child ends
 * for the error message.
 */
function solverChild(n: string, parent: string, p: string, childId: string, c: string, x: number, y: number, lanes: number[]) {
  const [stdin, eof, stdout, stderr, spawn] = lanes;
  const first = n === "job";
  addProcess(childId, "child", "Solver child", x, y, 210, [
    [`${c}-main`, "main thread", "main", "main"],
    [`${c}-lifeline`, "stdin-lifeline", "helper", "daemon"],
  ]);
  channel(`spawn-${childId}`, "spawn", [parent, "r"], [childId, "l"], { lane: spawn });
  channel(`pipe-stdin-${n}`, "pipe", [`${p}-writer`, "r"], [`${c}-main`, "l"], { label: first ? "stdin" : undefined, lane: stdin, labelAt: 0.2 });
  // The parent keeps the child's stdin open for the run; the child ends when it closes (ADR 0006).
  channel(`lifeline-${n}`, "watch", [parent, "r"], [`${c}-lifeline`, "l"], { lane: eof });
  channel(`pipe-stdout-${n}`, "pipe", [`${c}-main`, "l"], [`${p}-reader-out`, "r"], { label: first ? "stdout" : undefined, lane: stdout, labelAt: 0.45 });
  channel(`pipe-stderr-${n}`, "pipe", [`${c}-main`, "l"], [`${p}-reader-err`, "r"], { label: first ? "stderr" : undefined, lane: stderr, labelAt: 0.85 });
  channel(`lines-${n}`, "buffer", [`${p}-reader-out`, "l"], [`${p}-main`, "l"], { label: first ? "lines" : undefined, offset: 10 });
  channel(`stderr-tail-${n}`, "buffer", [`${p}-reader-err`, "l"], [`${p}-main`, "l"], { label: first ? "tail" : undefined, offset: 18 });
}

function worker(n: string, y: number) {
  const id = `worker-${n}`;
  const first = n === "1";
  // The second worker's channels run beside the first one's, not on top of them.
  const k = n === "1" ? 0 : 0.03;
  addProcess(id, "worker", `Pool worker ${n}`, 1330, y, 240, [
    [`w${n}-main`, "main thread", "main", "main"],
    [`w${n}-watchdog`, "parent-watchdog", "helper", "daemon"],
    [`w${n}-writer`, "writer (stdin)", "helper", "daemon"],
    [`w${n}-reader-out`, "reader (stdout)", "helper", "daemon"],
    [`w${n}-reader-err`, "reader (stderr)", "helper", "daemon"],
  ]);
  channel(`spawn-${id}`, "spawn", ["job", "r"], [id, "l"], { lane: 0.42 + k });
  channel(`tasks-${n}`, "queue", ["job-pool", "r"], [`w${n}-main`, "l"], { label: first ? "tasks" : undefined, lane: 0.52 + k, labelAt: 0.4 });
  channel(`results-${n}`, "queue", [`w${n}-main`, "l"], ["job-pool", "r"], { label: first ? "results" : undefined, lane: 0.62 + k, labelAt: 0.25 });
  // benchmark-mirror passes Stop and Skip on (sat_core/parallel.py, run_parallel).
  channel(`cancel-event-${n}`, "flag", ["job-mirror", "r"], [`w${n}-main`, "l"], { label: first ? "cancel event" : undefined, lane: 0.72 + k, labelAt: 0.3 });
  channel(`skip-counter-${n}`, "counter", ["job-mirror", "r"], [`w${n}-main`, "l"], { label: first ? "skip counter" : undefined, lane: 0.8 + k, labelAt: 0.78 });
  channel(`watch-${id}`, "watch", [`w${n}-watchdog`, "l"], ["job", "r"], { lane: 0.9 + k });
  solverChild(n, id, `w${n}`, `child-${n}`, `c${n}`, 1760, y, [0.3, 0.4, 0.5, 0.6, 0.2]);
}

solverChild("job", "job", "job", "child-job", "cj", 1330, 0, [0.1, 0.17, 0.24, 0.31, 0.03]);
worker("1", 250);
worker("2", 600);

// -- the channels between the other parts ------------------------------------

channel("http", "http", ["page", "r"], ["event-loop", "l"], { label: "HTTP", both: true });
channel("websocket", "websocket", ["event-loop", "l"], ["live", "r"], { label: "WebSocket" });
channel("spawn-job", "spawn", ["server", "r"], ["job", "l"], { lane: 0.5 });
// The cancel and skip handlers run on the event loop and set the job's two flags (JobManager.cancel, .skip).
channel("cancel-flag", "flag", ["event-loop", "r"], ["job-main", "l"], { label: "cancel flag", lane: 0.35, labelAt: 0.4 });
channel("skip-flag", "flag", ["event-loop", "r"], ["job-main", "l"], { label: "skip flag", lane: 0.4, labelAt: 0.6 });
channel("terminate", "flag", ["stop-timer", "r"], ["job", "l"], { label: "terminate", lane: 0.2 });
channel("event-queue", "queue", ["job-feeder", "l"], ["reader", "r"], { label: "event queue", lane: 0.6 });
channel("watch-job", "watch", ["job-watchdog", "l"], ["server", "r"], { lane: 0.8 });
// In the job process: put() only appends to the queue's buffer; the feeder thread sends it.
channel("put", "buffer", ["job-main", "r"], ["job-feeder", "r"], { label: "put()", offset: 8 });
// The mirror reads the same run token the main thread asks (stop_requested).
channel("token", "flag", ["job-main", "r"], ["job-mirror", "r"], { label: "token", offset: 4 });

// The server threads that call Store (sat_web/manager.py): submit on the event
// loop, rows and delete on the endpoint pool, _apply on the reader thread.
channel("db-submit", "db", ["event-loop", "l"], ["db", "l"], { label: "submit", offset: 14 });
channel("db-pool", "db", ["endpoint-pool", "l"], ["db", "l"], { label: "rows, delete", offset: 26 });
channel("db-reader", "db", ["reader", "l"], ["db", "l"], { label: "_apply", offset: 38 });

// -- lookups ---------------------------------------------------------------------

/** The process a part belongs to (a process is its own); "db" for the database. */
export function processOf(id: string): string | undefined {
  const part = PARTS.find((p) => p.id === id);
  if (!part) return undefined;
  return part.type === "thread" || part.type === "lock" ? part.parent : part.id;
}

/** The centre of a part on the canvas (threads are placed relative to their process). */
export function centreOf(id: string): { x: number; y: number } {
  const part = PARTS.find((p) => p.id === id)!;
  if (part.type === "thread" || part.type === "lock") {
    const parent = PARTS.find((p) => p.id === part.parent)!;
    return { x: parent.x + part.x + part.w / 2, y: parent.y + part.y + part.h / 2 };
  }
  return { x: part.x + part.w / 2, y: part.y + part.h / 2 };
}
