import { hashKey, type Query, type QueryClient } from "@tanstack/react-query";
import { create } from "zustand";
import { parseJson } from "../lib/json";
import { heldBackNotice, linesAfter } from "../lib/logLines";
import type { BenchmarkRow, JobDetail, JobSummary, LiveEvent, LogLine, NumberedLine, ServerMessage } from "./types";

const MAX_LIVE_LOG_LINES = 2000;
/**
 * A resync after a connection this long is a new problem, not a tab that keeps falling behind. The
 * server's queue holds 20,000 messages, so a tab that lags by about 70 a second fills it in this time.
 */
const IN_STEP_MS = 5 * 60_000;
/** The longest resync pause is backoff(4), 8 s: the server is up, so the user can start and stop jobs meanwhile. */
const MAX_RESYNC_BACKOFF = 4;
const ACTIVE = new Set<JobSummary["status"]>(["queued", "running", "cancelling"]);

interface LiveState {
  connected: boolean;
  /** True once the server has sent the full job list: a job missing from `jobs` is then a deleted one. */
  loaded: boolean;
  jobs: Record<number, JobSummary>;
  /** Ids this browser saw deleted. A late event or fetch for one must not bring the job back (#363, #365). */
  deleted: Record<number, true>;
  logs: Record<number, NumberedLine[]>;
  setConnected: (connected: boolean) => void;
  setJobs: (jobs: JobSummary[]) => void;
  upsertJob: (job: JobSummary) => void;
  removeJob: (id: number) => void;
  /** Job numbers restart at 1: an old deleted id is a new job's id now, so its record and lines go. */
  forgetDeleted: () => void;
  appendLogs: (id: number, lines: NumberedLine[]) => void;
  /** The lines of a job detail, `first` the number of the first one. */
  seedLogs: (id: number, first: number, lines: LogLine[]) => void;
}

/** Live state fed by the /api/ws event stream: job summaries and streamed log lines. */
export const useLive = create<LiveState>((set) => ({
  connected: false,
  loaded: false,
  jobs: {},
  deleted: {},
  logs: {},
  // The record of deleted jobs ends with the connection: the numbering_reset event that clears it may
  // be among the lost events, and a late event for a deleted job cannot come any more (#418).
  setConnected: (connected) => set(connected ? { connected } : { connected, deleted: {} }),
  // The server's full list starts a connection. No summary of a deleted job follows it (publish_job
  // checks), and the numbering may have restarted while this browser was offline: the record starts again.
  // The streamed lines go too: a restarted server numbers a stored log from 1 again, and the
  // refetched job details seed the lines anew. A job still active is the exception (#420): a
  // restored job never is, so its server did not restart and its line numbers still hold.
  setJobs: (jobs) =>
    set((state) => {
      const logs: Record<number, NumberedLine[]> = {};
      for (const job of jobs) {
        const lines = state.logs[job.id];
        if (lines && state.jobs[job.id]?.created_at === job.created_at && ACTIVE.has(job.status)) logs[job.id] = lines;
      }
      return { loaded: true, deleted: {}, logs, jobs: Object.fromEntries(jobs.map((job) => [job.id, job])) };
    }),
  upsertJob: (job) =>
    set((state) => (!state.deleted[job.id] && isNewer(job, state.jobs[job.id]) ? { jobs: { ...state.jobs, [job.id]: job } } : state)),
  removeJob: (id) =>
    set((state) => {
      const jobs = { ...state.jobs };
      const logs = { ...state.logs };
      delete jobs[id];
      delete logs[id];
      return { jobs, logs, deleted: { ...state.deleted, [id]: true } };
    }),
  // Numbers restart only with an empty job list, so every stored line belongs to a deleted job (#406).
  forgetDeleted: () => set({ deleted: {}, logs: {} }),
  appendLogs: (id, lines) =>
    set((state) => {
      const current = state.logs[id] ?? [];
      // A line can arrive after a job detail that already seeded it.
      const last = current.at(-1)?.n;
      const next = last === undefined ? lines : [...current, ...linesAfter(last, lines)];
      return { logs: { ...state.logs, [id]: next.slice(-MAX_LIVE_LOG_LINES) } };
    }),
  seedLogs: (id, first, lines) =>
    set((state) => {
      if (!lines.length) return state;
      const current = state.logs[id] ?? [];
      const seeded = lines.map((line, index) => ({ n: first + index, line }));
      const last = first + lines.length - 1;
      // The detail's lines win in their range (a held-back notice there is replaced by the lines
      // it stands for); streamed lines outside it, older or newer, stay.
      const older = current.filter((line) => line.n < first);
      const missing = first - 1 - (older.at(-1)?.n ?? first - 1);
      // Lines between the older ones and the detail never reached this tab (held back, or logged
      // while it was offline, #420): a notice in the server's words marks them.
      if (missing > 0) older.push(heldBackNotice(first - 1, missing, lines[0][0]));
      const next = [...older, ...seeded, ...linesAfter(last, current)];
      return { logs: { ...state.logs, [id]: next.slice(-MAX_LIVE_LOG_LINES) } };
    }),
}));

/** True when `incoming` is at least as new as `current` (HTTP replies can arrive after newer events). */
export function isNewer(incoming: Pick<JobSummary, "rev">, current: Pick<JobSummary, "rev"> | undefined): boolean {
  return !current || (incoming.rev ?? 0) >= (current.rev ?? 0);
}

// Events that arrive while a job or its rows are being fetched may be newer than the snapshot the
// server is about to return. They are kept here, by the query that is fetching, and merged into the
// snapshot when it lands (watchQueryCache). A removed query takes its entry with it (ADR 0026).
interface Stash {
  environment?: JobDetail["environment"];
  instance?: JobDetail["instance"];
  result?: JobDetail["result"];
  rows: BenchmarkRow[];
  /** The WebSocket connected during the request: what happened before that came as no event (#625). */
  connected?: boolean;
}
const stashes = new WeakMap<Query, Stash>();

/** The stash of the query `key`, or undefined when no request for it is in flight. */
function stash(queryClient: QueryClient, key: ["job" | "rows", number]): Stash | undefined {
  const query = queryClient.getQueryCache().get(hashKey(key));
  if (query?.state.fetchStatus !== "fetching") return undefined;
  const entry = stashes.get(query) ?? { rows: [] };
  stashes.set(query, entry);
  return entry;
}

/**
 * Merge the stashed events into each reply for a job or its rows, whatever query function fetched
 * it. Returns a function that stops the watch. Only the cache holds the merged data: `fetchQuery`
 * itself returns the raw reply.
 */
export function watchQueryCache(queryClient: QueryClient): () => void {
  return queryClient.getQueryCache().subscribe((event) => {
    if (event.type !== "updated") return;
    const { query, action } = event;
    const [kind, id] = query.queryKey;
    if (kind !== "job" && kind !== "rows") return;
    const entry = stashes.get(query);
    if (action.type === "fetch" || action.type === "failed") {
      // A new request follows, also after a failed attempt that React Query retries. It leaves after
      // the events stashed so far, so its reply has them.
      stashes.delete(query);
    } else if (action.type === "success" && !action.manual) {
      // Taken before the writes below, which arrive here again as manual ones.
      stashes.delete(query);
      const incomplete = entry?.connected && mayMissEvents(kind, id, query.state.data, entry);
      if (kind === "job") {
        const job = query.state.data as JobDetail;
        queryClient.setQueryData<JobDetail>(["job", id], (old) => old && mergeJob(old, entry));
        useLive.getState().seedLogs(job.id, job.log_first, job.logs);
      } else if (entry) {
        patchRows(queryClient, id, entry.rows);
      }
      if (incomplete) void queryClient.invalidateQueries({ queryKey: [kind, id], exact: true });
    }
  });
}

/** Whether a reply that was in flight when the WebSocket connected can lack something no event brought. */
function mayMissEvents(kind: "job" | "rows", id: number, reply: unknown, entry: Stash): boolean {
  const summary = useLive.getState().jobs[id];
  if (!summary) return true;
  if (kind === "job") {
    // Until the job has its end time, `rev` cannot tell: log lines, an environment and an instance come without a new one.
    const job = reply as JobDetail;
    return !job.finished_at || !isNewer(job, summary);
  }
  // The count is final once the job has finished. Before that, a row stored later can stand in the
  // reply for a missing one.
  const { rows } = reply as { rows: BenchmarkRow[] };
  return ACTIVE.has(summary.status) || appendRows(rows, entry.rows).length < summary.row_count;
}

/** Copy a newer summary over a job detail. A job never changes kind, so the detail keeps its own: its request matches it. */
function withSummary(job: JobDetail, summary: JobSummary): JobDetail {
  const { kind, ...fields } = summary;
  return { ...job, ...fields };
}

/** Bring a freshly fetched job up to date with events that raced the request. */
function mergeJob(job: JobDetail, extra: Stash | undefined): JobDetail {
  const summary = useLive.getState().jobs[job.id];
  const merged = summary && (summary.rev ?? 0) > (job.rev ?? 0) ? withSummary(job, summary) : job;
  if (!extra) return merged;
  // An event wins over the reply (#761). When the reply is the newer one, the event of its change is
  // still to come, or the connection was lost and the next hello fetches the job again.
  return {
    ...merged,
    environment: extra.environment ?? merged.environment,
    instance: extra.instance ?? merged.instance,
    result: extra.result ?? merged.result,
  };
}

function appendRows(current: BenchmarkRow[], incoming: BenchmarkRow[]): BenchmarkRow[] {
  const known = new Set(current.map((row) => row.index));
  const fresh = incoming.filter((row) => !known.has(row.index));
  return fresh.length ? [...current, ...fresh] : current;
}

/** Add streamed rows to the cached row list of job `id`, if there is one. */
function patchRows(queryClient: QueryClient, id: number, rows: BenchmarkRow[]) {
  queryClient.setQueryData<{ rows: BenchmarkRow[] }>(["rows", id], (old) => {
    if (!old) return old;
    const next = appendRows(old.rows, rows);
    return next === old.rows ? old : { ...old, rows: next };
  });
}

export function sortedJobs(jobs: Record<number, JobSummary>): JobSummary[] {
  return Object.values(jobs).sort((a, b) => b.id - a.id);
}

export function applyEvents(events: LiveEvent[], queryClient: QueryClient) {
  const live = useLive.getState();
  const logBatches = new Map<number, NumberedLine[]>();
  const rowBatches = new Map<number, BenchmarkRow[]>();

  for (const event of events) {
    switch (event.type) {
      case "job": {
        live.upsertJob(event.job);
        queryClient.setQueryData<JobDetail>(["job", event.job.id], (old) =>
          old && isNewer(event.job, old) ? withSummary(old, event.job) : old,
        );
        break;
      }
      case "log": {
        // A deleted job's reader can still send lines; a later job may take its number (#406).
        if (useLive.getState().deleted[event.job_id]) break;
        const batch = logBatches.get(event.job_id) ?? [];
        batch.push({ n: event.n, line: event.line, synthetic: event.synthetic });
        logBatches.set(event.job_id, batch);
        break;
      }
      case "environment": {
        const entry = stash(queryClient, ["job", event.job_id]);
        if (entry) entry.environment = event.environment;
        queryClient.setQueryData<JobDetail>(["job", event.job_id], (old) => (old ? { ...old, environment: event.environment } : old));
        break;
      }
      case "instance": {
        const entry = stash(queryClient, ["job", event.job_id]);
        if (entry) entry.instance = event.instance;
        queryClient.setQueryData<JobDetail>(["job", event.job_id], (old) => (old ? { ...old, instance: event.instance } : old));
        break;
      }
      case "result": {
        const entry = stash(queryClient, ["job", event.job_id]);
        if (entry) entry.result = event.result;
        queryClient.setQueryData<JobDetail>(["job", event.job_id], (old) => (old ? { ...old, result: event.result } : old));
        break;
      }
      case "row": {
        const batch = rowBatches.get(event.job_id) ?? [];
        batch.push(event.row);
        rowBatches.set(event.job_id, batch);
        break;
      }
      case "deleted":
        logBatches.delete(event.job_id);
        live.removeJob(event.job_id);
        queryClient.removeQueries({ queryKey: ["job", event.job_id] });
        queryClient.removeQueries({ queryKey: ["rows", event.job_id] });
        break;
      case "numbering_reset":
        // Job numbers start again at 1: nothing cached under an old number may survive.
        live.forgetDeleted();
        queryClient.removeQueries({ queryKey: ["job"] });
        queryClient.removeQueries({ queryKey: ["rows"] });
        queryClient.removeQueries({ queryKey: ["case"] });
        break;
      case "resync":
        // startLiveConnection connects again, and that hello refetches the job, row and case queries.
        void queryClient.invalidateQueries({ predicate: (query) => !["job", "rows", "case"].includes(query.queryKey[0] as string) });
        break;
    }
  }

  logBatches.forEach((lines, id) => live.appendLogs(id, lines));
  rowBatches.forEach((rows, id) => {
    stash(queryClient, ["rows", id])?.rows.push(...rows);
    patchRows(queryClient, id, rows);
  });
}

/** The pause before reconnect number `attempt` of a series: 1 s, 2 s, 4 s, ... up to 32 s. */
const backoff = (attempt: number) => 500 * 2 ** Math.min(attempt, 6);

/** Connect to the event stream and keep reconnecting. Returns a cleanup function. */
export function startLiveConnection(queryClient: QueryClient): () => void {
  const unwatch = watchQueryCache(queryClient);
  let socket: WebSocket | null = null;
  let stopped = false;
  let retry = 0;
  /** Resyncs since a connection last stayed in step. */
  let resyncs = 0;
  /** When the current connection opened; Infinity without one. */
  let openedAt = Infinity;
  let timer: ReturnType<typeof setTimeout> | undefined;

  const connectionEnded = () => {
    if (performance.now() - openedAt >= IN_STEP_MS) resyncs = 0;
    openedAt = Infinity;
  };

  const connect = () => {
    if (stopped) return;
    const protocol = window.location.protocol === "https:" ? "wss" : "ws";
    socket = new WebSocket(`${protocol}://${window.location.host}/api/ws`);
    socket.onopen = () => {
      retry = 0;
      openedAt = performance.now();
      useLive.getState().setConnected(true);
    };
    socket.onmessage = (message) => {
      const data = parseJson(message.data as string) as ServerMessage;
      if (data.type === "hello") {
        useLive.getState().setJobs(data.jobs);
        // React Query does not restart a first fetch, so its reply is checked when it lands (watchQueryCache).
        for (const query of queryClient.getQueryCache().getAll()) {
          const [kind, id] = query.queryKey;
          const entry = kind === "job" || kind === "rows" ? stash(queryClient, [kind, id as number]) : undefined;
          if (entry) entry.connected = true;
        }
        // Anything cached may be stale after a reconnect.
        void queryClient.invalidateQueries({ queryKey: ["job"] });
        void queryClient.invalidateQueries({ queryKey: ["rows"] });
        void queryClient.invalidateQueries({ queryKey: ["case"] });
      } else if (data.type === "batch") {
        applyEvents(data.events, queryClient);
        // The server dropped this tab's queued events, a numbering restart or a deletion among them
        // perhaps. A new connection starts with the full job list (hello), which a REST fetch could not
        // give in order with the events. The old socket is silenced first: its late events are older.
        if (data.events.some((event) => event.type === "resync")) reconnectAfterResync();
      }
    };
    socket.onclose = () => {
      connectionEnded();
      useLive.getState().setConnected(false);
      if (stopped) return;
      timer = setTimeout(connect, backoff(++retry));
    };
  };

  const reconnectAfterResync = () => {
    const old = socket;
    if (old) {
      old.onmessage = null;
      old.onclose = null;
      old.close();
    }
    // Each reconnect loads every open job again. A tab that cannot keep up gets a longer pause each
    // time, without a connection, so that it does not fall behind again at once (#418).
    connectionEnded();
    resyncs += 1;
    if (resyncs === 1) return connect();
    useLive.getState().setConnected(false);
    timer = setTimeout(connect, backoff(Math.min(resyncs - 1, MAX_RESYNC_BACKOFF)));
  };

  connect();
  return () => {
    stopped = true;
    unwatch();
    if (timer) clearTimeout(timer);
    socket?.close();
  };
}
