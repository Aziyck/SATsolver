// Every part of the runtime map, defined once: processes, their threads, the
// database, JobManager.lock and the channels between them. The map page draws
// from this; scenarios (later) may name only these parts. What is true here is
// written down in docs/guide/how-it-works.md ("Every process and its threads",
// "Talking to a running job", "Locks and threads", "Parallel benchmark runs").

export type Kind = "browser" | "server" | "job" | "worker" | "child";

export type Part =
  | { type: "process"; id: string; kind: Kind; label: string; x: number; y: number; w: number; h: number }
  | { type: "thread"; id: string; parent: string; label: string; pool?: boolean; x: number; y: number; w: number; h: number }
  | { type: "lock"; id: string; parent: string; label: string; x: number; y: number; w: number; h: number }
  | { type: "db"; id: string; label: string; sub: string; x: number; y: number; w: number; h: number };

export type ChannelKind = "http" | "websocket" | "spawn" | "flag" | "counter" | "pipe" | "queue" | "watch" | "db";

/** A channel runs from one connection point of a part to one of another part: [part id, handle id]. */
export type Channel = {
  id: string;
  kind: ChannelKind;
  from: [string, string];
  to: [string, string];
  label?: string;
  both?: boolean;
  /** Distance the orthogonal route keeps from its ends when both ends face the same way (a loop). */
  offset?: number;
  /** Where the route turns between the two ends, 0 at the left end and 1 at the right; set apart channels that share a gap. */
  lane?: number;
};

export const HEAD = 34;
export const THREAD_H = 34;
const GAP = 6;
const PAD_LEFT = 30;
const PAD_RIGHT = 14;
const PAD_BOTTOM = 12;
export const LOCK_H = 46;

const THREAD_HANDLES = ["l1", "l2", "l3", "l4", "r1", "r2", "r3", "r4"];

export const PARTS: Part[] = [];
export const CHANNELS: Channel[] = [];

/** A process box with its threads stacked inside; the box is as tall as its content. */
function process(id: string, kind: Kind, label: string, x: number, y: number, w: number, threads: [string, string, boolean?][], withLock = false) {
  let top = HEAD;
  const parts: Part[] = threads.map(([threadId, threadLabel, pool]) => {
    const part: Part = { type: "thread", id: threadId, parent: id, label: threadLabel, pool, x: PAD_LEFT, y: top, w: w - PAD_LEFT - PAD_RIGHT, h: THREAD_H };
    top += THREAD_H + GAP;
    return part;
  });
  if (withLock) {
    parts.push({ type: "lock", id: "lock", parent: id, label: "JobManager.lock", x: PAD_LEFT, y: top + 4, w: w - PAD_LEFT - PAD_RIGHT, h: LOCK_H });
    top += LOCK_H + GAP + 4;
  }
  PARTS.push({ type: "process", id, kind, label, x, y, w, h: top + PAD_BOTTOM }, ...parts);
}

function channel(id: string, kind: ChannelKind, from: [string, string], to: [string, string], extra: Partial<Channel> = {}) {
  CHANNELS.push({ id, kind, from, to, ...extra });
}

// -- the processes ---------------------------------------------------------

process("browser", "browser", "Browser", 0, 0, 230, [
  ["page", "page (React)"],
  ["live", "live.ts (WebSocket)"],
]);

process(
  "server",
  "server",
  "Server process",
  380,
  0,
  240,
  [
    ["event-loop", "event loop (main thread)"],
    ["endpoint-pool", "endpoint thread pool"],
    ["reader", "job-N (reader thread)"],
    ["stop-timer", "Stop timer"],
  ],
  true,
);

PARTS.push({ type: "db", id: "db", label: "Database", sub: "SQLite, output/wizsat.db (Store lock)", x: 380, y: 330, w: 240, h: 70 });

process("job", "job", "Job process", 800, 0, 230, [
  ["job-main", "main thread"],
  ["job-writer", "writer (stdin)"],
  ["job-reader-out", "reader (stdout)"],
  ["job-reader-err", "reader (stderr)"],
  ["job-feeder", "event queue feeder"],
  ["job-watchdog", "parent-watchdog"],
  ["job-mirror", "benchmark-mirror"],
  ["job-pool", "inside ProcessPoolExecutor", true],
]);

/** The three pipe threads of a parent that runs a solver child, and what they carry to and from it. */
function solverChild(n: string, parent: string, parentPrefix: string, childId: string, childPrefix: string, x: number, y: number, lanes: number[]) {
  const [stdin, eof, stdout, stderr] = lanes;
  process(childId, "child", "Solver child", x, y, 200, [
    [`${childPrefix}-main`, "main thread"],
    [`${childPrefix}-lifeline`, "stdin-lifeline"],
  ]);
  channel(`spawn-${childId}`, "spawn", [parent, "pr"], [childId, "pl"], {});
  channel(`pipe-stdin-${n}`, "pipe", [`${parentPrefix}-writer`, "r1"], [`${childPrefix}-main`, "l1"], { label: n === "job" ? "stdin" : undefined, lane: stdin });
  channel(`pipe-stdout-${n}`, "pipe", [`${childPrefix}-main`, "l2"], [`${parentPrefix}-reader-out`, "r1"], { label: n === "job" ? "stdout" : undefined, lane: stdout });
  channel(`pipe-stderr-${n}`, "pipe", [`${childPrefix}-main`, "l3"], [`${parentPrefix}-reader-err`, "r1"], { label: n === "job" ? "stderr" : undefined, lane: stderr });
  channel(`lines-out-${n}`, "queue", [`${parentPrefix}-reader-out`, "l1"], [`${parentPrefix}-main`, parent === "job" ? "l3" : "l4"], { label: "lines", offset: 12 });
  channel(`lines-err-${n}`, "queue", [`${parentPrefix}-reader-err`, "l1"], [`${parentPrefix}-main`, parent === "job" ? "l3" : "l4"], { offset: 22 });
  channel(`lifeline-${n}`, "watch", [`${parentPrefix}-writer`, "r2"], [`${childPrefix}-lifeline`, "l1"], { lane: eof });
}

function worker(n: string, y: number) {
  const id = `worker-${n}`;
  process(id, "worker", `Pool worker ${n}`, 1280, y, 230, [
    [`w${n}-main`, "main thread"],
    [`w${n}-watchdog`, "parent-watchdog"],
    [`w${n}-writer`, "writer (stdin)"],
    [`w${n}-reader-out`, "reader (stdout)"],
    [`w${n}-reader-err`, "reader (stderr)"],
  ]);
  channel(`spawn-${id}`, "spawn", ["job", "pr"], [id, "pl"], { lane: n === "1" ? 0.44 : 0.48 });
  channel(`tasks-${n}`, "queue", ["job-pool", "r1"], [`w${n}-main`, "l1"], { label: n === "1" ? "tasks" : undefined, lane: n === "1" ? 0.56 : 0.6 });
  channel(`results-${n}`, "queue", [`w${n}-main`, "l2"], ["job-pool", "r4"], { label: n === "1" ? "results" : undefined, lane: n === "1" ? 0.68 : 0.72 });
  channel(`skip-counter-${n}`, "counter", ["job-mirror", n === "1" ? "r1" : "r2"], [`w${n}-main`, "l3"], { label: n === "1" ? "skip counter" : undefined, lane: n === "1" ? 0.8 : 0.84 });
  channel(`watch-${id}`, "watch", [`w${n}-watchdog`, "l1"], ["job", "pr"], { label: n === "1" ? "watches parent" : undefined, lane: n === "1" ? 0.92 : 0.96 });
  solverChild(n, id, `w${n}`, `child-${n}`, `c${n}`, 1690, y, [0.2, 0.35, 0.5, 0.65]);
}

solverChild("job", "job", "job", "child-job", "cj", 1280, 0, [0.08, 0.16, 0.24, 0.32]);
worker("1", 240);
worker("2", 560);

// -- the channels between the other parts ------------------------------------

channel("http", "http", ["page", "r1"], ["event-loop", "l1"], { label: "HTTP", both: true });
channel("websocket", "websocket", ["event-loop", "l2"], ["live", "r1"], { label: "WebSocket" });
channel("spawn-job", "spawn", ["server", "pr"], ["job", "pl"], {});
channel("cancel-flag", "flag", ["event-loop", "r1"], ["job-main", "l1"], {});
channel("skip-flag", "flag", ["event-loop", "r2"], ["job-main", "l2"], {});
channel("terminate", "flag", ["stop-timer", "r1"], ["job", "pl"], { label: "terminate", lane: 0.2 });
channel("event-queue", "queue", ["job-feeder", "l1"], ["reader", "r1"], { label: "event queue", lane: 0.5 });
channel("put", "queue", ["job-main", "r4"], ["job-feeder", "r4"], { offset: 10 });
channel("watch-job", "watch", ["job-watchdog", "l1"], ["server", "pr"], { lane: 0.8 });

channel("db-submit", "db", ["event-loop", "l3"], ["db", "l1"], { label: "submit", offset: 14 });
channel("db-pool", "db", ["endpoint-pool", "l1"], ["db", "l2"], { label: "rows, delete", offset: 26 });
channel("db-reader", "db", ["reader", "l1"], ["db", "l3"], { label: "_apply", offset: 38 });

// -- lookups ---------------------------------------------------------------------

export function handlesOf(part: Part): string[] {
  if (part.type === "process") return ["pl", "pr"];
  if (part.type === "thread") return THREAD_HANDLES;
  if (part.type === "db") return ["l1", "l2", "l3"];
  return [];
}

/** The process a part belongs to (a process is its own); "db" for the database. */
export function processOf(id: string): string | undefined {
  const part = PARTS.find((p) => p.id === id);
  if (!part) return undefined;
  return part.type === "thread" || part.type === "lock" ? part.parent : part.id;
}
