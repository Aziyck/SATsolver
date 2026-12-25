import { QueryClient, QueryObserver, type QueryCacheNotifyEvent } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { applyEvents, startLiveConnection, useLive, watchQueryCache } from "./live";
import { api } from "./client";
import { jobOptions, rowsOptions } from "./queries";
import type { ServerMessage } from "./types";
import { exportJobDetail } from "./wireSamples";
import type { BenchmarkRow, JobDetail, JobSummary, RunEnvironment, SolveResult } from "./types";

function summary(partial: Partial<JobSummary>): JobSummary {
  return {
    id: 1,
    rev: 1,
    label: "J1",
    kind: "solve",
    title: "",
    status: "queued",
    created_at: "",
    started_at: null,
    finished_at: null,
    progress: { current: null, total: null, message: "" },
    row_count: 0,
    problems: [],
    solver: null,
    interpreter: null,
    tag: null,
    result_status: null,
    verified: null,
    elapsed: null,
    error: null,
    export: null,
    outdated: false,
    ...partial,
  };
}

type SolveJob = Extract<JobDetail, { kind: "solve" | "generate" }>;

function detail(partial: Partial<SolveJob>): SolveJob {
  return { ...summary(partial), kind: "solve", request: { problem: "", params: {} }, instance: null, result: null, errors: null, environment: null, logs: [], log_first: 1, log_count: 0, ...partial };
}

const RESULT = { status: "SAT" } as SolveResult;

const ENVIRONMENT: RunEnvironment = {
  python_implementation: "CPython",
  python_version: "3.12.0",
  os: "Linux 6.8.0 (x86_64)",
  cpu_model: "Test CPU",
  cpu_logical_cores: 8,
  cpu_physical_cores: 4,
  ram_total_gb: 15.5,
  wizsat_version: "2.0.0",
  git_commit: "0000000",
  git_dirty: false,
};

/** A fetch whose reply was produced before the events below were sent. */
function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: Error) => void;
  const promise = new Promise<T>((done, fail) => {
    resolve = done;
    reject = fail;
  });
  return { promise, resolve, reject };
}

type RowsReply = Awaited<ReturnType<typeof api.rows>>;

const row = (index: number) => ({ index }) as BenchmarkRow;
const rowsReply = (...indexes: number[]): RowsReply => ({ job_id: 7, label: "J7", rows: indexes.map(row) });
/** A query client that merges raced events into its replies, as startLiveConnection sets up the app's own. */
function watchedClient() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  watchQueryCache(client);
  return client;
}

const cachedRows = (client: QueryClient) => client.getQueryData<RowsReply>(["rows", 7])?.rows.map((item) => item.index);

describe("live events", () => {
  beforeEach(() => useLive.setState({ jobs: {}, logs: {}, deleted: {} }));

  it("ignores summaries older than the one it has", () => {
    const live = useLive.getState();
    live.upsertJob(summary({ rev: 3, status: "done" }));
    live.upsertJob(summary({ rev: 1, status: "queued" }));
    expect(useLive.getState().jobs[1].status).toBe("done");
  });

  it("keeps each streamed log line's number, and numbers seeded lines from the detail's first", () => {
    applyEvents([{ type: "log", job_id: 1, n: 7, line: ["10:00:00", "a"] }], new QueryClient());
    useLive.getState().seedLogs(2, 41, [["10:00:00", "b"], ["10:00:01", "c"]]);
    expect(useLive.getState().logs[1]).toEqual([{ n: 7, line: ["10:00:00", "a"] }]);
    expect(useLive.getState().logs[2].map((entry) => entry.n)).toEqual([41, 42]);
  });

  it("merges a job detail's lines with the streamed ones by number", () => {
    const live = useLive.getState();
    const line = (n: number) => ({ n, line: ["10:00:00", `line ${n}`] as [string, string] });
    live.appendLogs(1, [line(1), line(5)]);
    // The detail has lines 2 to 4; line 5 streamed before the reply landed.
    useLive.getState().seedLogs(1, 2, [["10:00:00", "line 2"], ["10:00:00", "line 3"], ["10:00:00", "line 4"]]);
    // Line 4 was published before the detail was taken, but arrives after it.
    useLive.getState().appendLogs(1, [line(4), line(6)]);
    expect(useLive.getState().logs[1].map((entry) => entry.n)).toEqual([1, 2, 3, 4, 5, 6]);
  });

  it("drops the streamed lines when the server sends a new job list", () => {
    useLive.getState().appendLogs(1, [{ n: 1, line: ["10:00:00", "a"] }]);
    useLive.getState().setJobs([]);
    expect(useLive.getState().logs).toEqual({});
  });

  it("keeps events that arrive while the job is being fetched", async () => {
    const client = watchedClient();
    const reply = deferred<JobDetail>();
    const fetched = client.fetchQuery({ queryKey: ["job", 1], queryFn: () => reply.promise });

    applyEvents(
      [
        { type: "result", job_id: 1, result: RESULT },
        { type: "job", job: summary({ rev: 4, status: "done", result_status: "SAT" }) },
      ],
      client,
    );
    // The server answered with its state from before the job finished.
    reply.resolve(detail({ rev: 2, status: "running" }));
    await fetched;

    const job = client.getQueryData<JobDetail>(["job", 1])!;
    expect(job.status).toBe("done");
    expect(job.result).toEqual(RESULT);
  });

  it("keeps the event's result, environment and instance when a refetch replies with older ones", async () => {
    const client = watchedClient();
    const older = detail({ result: { status: "UNKNOWN" } as SolveResult, environment: { ...ENVIRONMENT, os: "old" }, instance: { name: "old" } as unknown as SolveJob["instance"] });
    client.setQueryData(["job", 1], older);
    const reply = deferred<JobDetail>();
    const fetched = client.fetchQuery({ queryKey: ["job", 1], queryFn: () => reply.promise });

    const instance = { name: "new" } as unknown as NonNullable<SolveJob["instance"]>;
    applyEvents(
      [
        { type: "result", job_id: 1, result: RESULT },
        { type: "environment", job_id: 1, environment: ENVIRONMENT },
        { type: "instance", job_id: 1, instance },
      ],
      client,
    );
    reply.resolve(older);
    await fetched;

    expect(client.getQueryData<JobDetail>(["job", 1])).toMatchObject({ result: RESULT, environment: ENVIRONMENT, instance });
  });

  it("puts an export's live result on its open page", () => {
    const client = new QueryClient();
    client.setQueryData(["job", exportJobDetail.id], { ...exportJobDetail, result: null });

    applyEvents([{ type: "result", job_id: exportJobDetail.id, result: exportJobDetail.result }], client);

    expect(client.getQueryData<JobDetail>(["job", exportJobDetail.id])?.result).toEqual(exportJobDetail.result);
  });

  it("merges rows streamed during a fetch without duplicates", async () => {
    const client = watchedClient();
    const reply = deferred<RowsReply>();
    const fetched = client.fetchQuery({ queryKey: ["rows", 7], queryFn: () => reply.promise });

    applyEvents(
      [
        { type: "row", job_id: 7, row: row(1) },
        { type: "row", job_id: 7, row: row(2) },
      ],
      client,
    );
    reply.resolve(rowsReply(0, 1));
    await fetched;
    expect(cachedRows(client)).toEqual([0, 1, 2]);
  });

  it("drops the rows streamed during a fetch when the numbering restarts", async () => {
    const client = watchedClient();
    const old = client.fetchQuery({ queryKey: ["rows", 7], queryFn: () => new Promise<RowsReply>(() => {}) });
    old.catch(() => {}); // removing the query cancels its fetch
    applyEvents([{ type: "row", job_id: 7, row: row(2) }], client);
    applyEvents([{ type: "numbering_reset" }], client);

    await client.fetchQuery({ queryKey: ["rows", 7], queryFn: async () => rowsReply(0) });
    expect(cachedRows(client)).toEqual([0]);
  });

  it("drops the rows streamed during a fetch that an invalidation cancels", async () => {
    const client = watchedClient();
    client.setQueryData(["rows", 7], rowsReply(0));
    const replies = [deferred<RowsReply>(), deferred<RowsReply>()];
    let requests = 0;
    const page = new QueryObserver(client, { queryKey: ["rows", 7], queryFn: () => replies[requests++].promise });
    const leave = page.subscribe(() => {});
    expect(requests).toBe(1);
    applyEvents([{ type: "row", job_id: 7, row: row(2) }], client);

    const refetched = client.invalidateQueries({ queryKey: ["rows"] });
    expect(requests).toBe(2);
    replies[1].resolve(rowsReply(0, 1));
    await refetched;

    expect(cachedRows(client)).toEqual([0, 1]);
    leave();
  });

  it("drops the rows streamed during an attempt that fails, before the retry", async () => {
    const client = watchedClient();
    const first = deferred<RowsReply>();
    const load = vi.fn().mockReturnValueOnce(first.promise).mockResolvedValueOnce(rowsReply(0));
    // The app's query client retries once (createQueryClient in queries.ts).
    const fetched = client.fetchQuery({ queryKey: ["rows", 7], queryFn: load, retry: 1, retryDelay: 0 });
    applyEvents([{ type: "row", job_id: 7, row: row(2) }], client);
    first.reject(new Error("no reply"));
    await fetched;

    expect(load).toHaveBeenCalledTimes(2);
    expect(cachedRows(client)).toEqual([0]);
  });

  it("seeds the log lines from each job reply, and not again from a live event", async () => {
    const client = watchedClient();
    await client.fetchQuery({ queryKey: ["job", 1], queryFn: async () => detail({ logs: [["10:00:00", "a"]], log_first: 4 }) });
    expect(useLive.getState().logs[1]).toEqual([{ n: 4, line: ["10:00:00", "a"] }]);

    useLive.setState({ logs: {} });
    applyEvents([{ type: "environment", job_id: 1, environment: ENVIRONMENT }], client);
    expect(useLive.getState().logs[1]).toBeUndefined();
  });

  it("puts the environment of a job that has started into the job opened while it was queued", () => {
    // The page for a queued job has environment: null; the worker reports it later (A38).
    const client = new QueryClient();
    client.setQueryData(["job", 1], detail({ status: "queued" }));
    applyEvents([{ type: "environment", job_id: 1, environment: ENVIRONMENT }], client);
    expect(client.getQueryData<JobDetail>(["job", 1])!.environment).toEqual(ENVIRONMENT);
  });

  it("keeps an environment that arrives while the job is being fetched", async () => {
    const client = watchedClient();
    const reply = deferred<JobDetail>();
    const fetched = client.fetchQuery({ queryKey: ["job", 1], queryFn: () => reply.promise });

    applyEvents([{ type: "environment", job_id: 1, environment: ENVIRONMENT }], client);
    // The server answered before the worker reported.
    reply.resolve(detail({ status: "queued", environment: null }));
    await fetched;
    expect(client.getQueryData<JobDetail>(["job", 1])!.environment).toEqual(ENVIRONMENT);
  });

  it("does not let an old event overwrite a newer cached job", () => {
    const client = new QueryClient();
    client.setQueryData(["job", 1], detail({ rev: 5, status: "done" }));
    applyEvents([{ type: "job", job: summary({ rev: 4, status: "running" }) }], client);
    expect(client.getQueryData<JobDetail>(["job", 1])!.status).toBe("done");
  });

  it("keeps a deleted job out of the list when a late job event arrives", () => {
    // #365: the server finalized the job after the browser had deleted it.
    const client = new QueryClient();
    useLive.getState().upsertJob(summary({ rev: 3, status: "done" }));
    applyEvents([{ type: "deleted", job_id: 1 }], client);
    applyEvents([{ type: "job", job: summary({ rev: 4, status: "done" }) }], client);
    expect(useLive.getState().jobs[1]).toBeUndefined();
  });

  it("takes a deleted number again after the numbering restarts", () => {
    const client = new QueryClient();
    applyEvents([{ type: "deleted", job_id: 1 }, { type: "numbering_reset" }, { type: "job", job: summary({ rev: 1 }) }], client);
    expect(useLive.getState().jobs[1]).toBeDefined();
  });

  it("keeps no late log line of a deleted job, so a new job with its number streams its own lines", () => {
    const client = new QueryClient();
    const line = (n: number) => ({ type: "log" as const, job_id: 5, n, line: ["10:00:00", `line ${n}`] as [string, string] });
    applyEvents([line(300), { type: "deleted", job_id: 5 }, line(301)], client);
    applyEvents([line(302)], client);
    applyEvents([{ type: "numbering_reset" }, { type: "job", job: summary({ id: 5, label: "J5" }) }, line(1), line(2)], client);
    expect(useLive.getState().logs[5].map((entry) => entry.n)).toEqual([1, 2]);
  });

  it("drops a deleted job's lines that a late detail fetch put back, when the numbering restarts", () => {
    const client = new QueryClient();
    applyEvents([{ type: "deleted", job_id: 5 }], client);
    useLive.getState().seedLogs(5, 1, [["10:00:00", "old 1"], ["10:00:00", "old 2"], ["10:00:00", "old 3"]]);
    applyEvents([{ type: "numbering_reset" }, { type: "log", job_id: 5, n: 1, line: ["10:00:01", "new 1"] }], client);
    expect(useLive.getState().logs[5]).toEqual([{ n: 1, line: ["10:00:01", "new 1"] }]);
  });

  it("keeps the streamed lines of a job still running after a reconnect, and drops the rest", () => {
    // #420: a reconnect to the same server kept only the detail's last 400 lines.
    const live = useLive.getState();
    const lines = (from: number, to: number) =>
      Array.from({ length: to - from + 1 }, (_, i) => ({ n: from + i, line: ["10:00:00", `line ${from + i}`] as [string, string] }));
    const running = summary({ id: 7, status: "running", created_at: "t7" });
    live.setJobs([running, summary({ id: 8, status: "running", created_at: "t8" }), summary({ id: 9, status: "running", created_at: "t9" })]);
    live.appendLogs(7, lines(1, 500));
    live.appendLogs(8, lines(1, 5));
    live.appendLogs(9, lines(1, 5));

    // Job 8 finished meanwhile (or came back from a restarted server); job 9 is another job with that number.
    live.setJobs([running, summary({ id: 8, status: "done", created_at: "t8" }), summary({ id: 9, status: "running", created_at: "t9b" })]);
    live.seedLogs(7, 101, lines(101, 500).map((entry) => entry.line));

    const logs = useLive.getState().logs;
    expect(logs[7].map((entry) => entry.n)).toEqual(lines(1, 500).map((entry) => entry.n));
    expect(logs[8]).toBeUndefined();
    expect(logs[9]).toBeUndefined();
  });

  it("keeps a held-back notice for its lines before a detail that starts inside its run", () => {
    // #421: a notice at 420 stands for lines 380 to 420; a detail from 401 replaced it, and 380 to 400 vanished.
    const live = useLive.getState();
    const line = (n: number) => ["10:00:00", `line ${n}`] as [string, string];
    live.appendLogs(7, [{ n: 379, line: line(379) }, { n: 420, line: ["10:00:00", "... 41 more log lines (open the full log to see them)"], synthetic: true }]);
    live.seedLogs(7, 401, Array.from({ length: 30 }, (_, i) => line(401 + i)));
    expect(useLive.getState().logs[7].slice(0, 3).map((entry) => [entry.n, entry.line[1]])).toEqual([
      [379, "line 379"],
      [400, "... 21 more log lines (open the full log to see them)"],
      [401, "line 401"],
    ]);
    expect(useLive.getState().logs[7].map((entry) => entry.n).at(-1)).toBe(430);
  });

  it("counts only the lines after a detail in a notice whose lines the detail has in part, whichever comes first", () => {
    // #421: the notice at 420 stands for lines 380 to 420; the detail has 380 to 400 of them.
    const client = new QueryClient();
    const line = (n: number) => ["10:00:00", `line ${n}`] as [string, string];
    const seed = () => useLive.getState().seedLogs(7, 1, Array.from({ length: 400 }, (_, i) => line(i + 1)));
    const notice = () =>
      applyEvents(
        [
          { type: "log", job_id: 7, n: 420, line: ["10:00:00", "... 41 more log lines (open the full log to see them)"], synthetic: true },
          { type: "log", job_id: 7, n: 421, line: line(421) },
        ],
        client,
      );
    const shown = () => useLive.getState().logs[7].slice(-3).map((entry) => [entry.n, entry.line[1]]);
    const expected = [
      [400, "line 400"],
      [420, "... 20 more log lines (open the full log to see them)"],
      [421, "line 421"],
    ];
    seed();
    notice();
    expect(shown()).toEqual(expected);

    useLive.setState({ logs: {} });
    useLive.getState().appendLogs(7, [{ n: 379, line: line(379) }]);
    notice();
    expect(shown()[1]).toEqual([420, "... 41 more log lines (open the full log to see them)"]);
    seed();
    expect(shown()).toEqual(expected);
  });

  it("puts a notice in a gap before a streamed line, and a later detail replaces the part it has", () => {
    // #822: lines 501 to 899 were logged while the tab was offline.
    const live = useLive.getState();
    const line = (n: number) => ["10:00:00", `line ${n}`] as [string, string];
    const lines = (from: number, to: number) => Array.from({ length: to - from + 1 }, (_, i) => ({ n: from + i, line: line(from + i) }));
    const around = () => useLive.getState().logs[7].slice(499, 502).map((entry) => [entry.n, entry.line[1]]);
    live.appendLogs(7, lines(1, 500));
    live.appendLogs(7, lines(900, 1400));
    const gap = [[500, "line 500"], [899, "... 399 more log lines (open the full log to see them)"], [900, "line 900"]];
    expect(around()).toEqual(gap);

    live.seedLogs(7, 1001, lines(1001, 1400).map((entry) => entry.line));
    expect(around()).toEqual(gap);
    expect(useLive.getState().logs[7]).toHaveLength(1002);

    live.seedLogs(7, 701, lines(701, 1400).map((entry) => entry.line));
    expect(around()).toEqual([[500, "line 500"], [700, "... 200 more log lines (open the full log to see them)"], [701, "line 701"]]);
  });

  it("keeps the server's count in a notice that is a job's first line here", () => {
    applyEvents([{ type: "log", job_id: 7, n: 420, line: ["10:00:00", "... 41 more log lines (open the full log to see them)"], synthetic: true }], new QueryClient());
    expect(useLive.getState().logs[7][0].line[1]).toBe("... 41 more log lines (open the full log to see them)");
  });

  it("marks its own notice of a gap, so that a longer full log can recount it", () => {
    const live = useLive.getState();
    live.appendLogs(7, [{ n: 1, line: ["10:00:00", "line 1"] }]);
    live.seedLogs(7, 11, [["10:00:00", "line 11"]]);
    expect(useLive.getState().logs[7].map((entry) => entry.synthetic ?? false)).toEqual([false, true, false]);
  });

  it("marks the lines a job logged while the tab was offline", () => {
    const live = useLive.getState();
    const line = (n: number) => ["10:00:00", `line ${n}`] as [string, string];
    live.appendLogs(7, [1, 2, 3].map((n) => ({ n, line: line(n) })));
    live.seedLogs(7, 11, [line(11), line(12)]);
    expect(useLive.getState().logs[7].map((entry) => [entry.n, entry.line[1]])).toEqual([
      [1, "line 1"],
      [2, "line 2"],
      [3, "line 3"],
      [10, "... 7 more log lines (open the full log to see them)"],
      [11, "line 11"],
      [12, "line 12"],
    ]);
  });

  it("takes a deleted number again after a reconnect, which may have missed a numbering restart", () => {
    const client = new QueryClient();
    applyEvents([{ type: "deleted", job_id: 1 }], client);
    useLive.getState().setJobs([]);
    useLive.getState().upsertJob(summary({ rev: 1 }));
    expect(useLive.getState().jobs[1]).toBeDefined();
  });
});

describe("React Query", () => {
  // No live.ts code here: the flag is in the library's types but not in its docs, so an upgrade can
  // change it. Then replies are never merged, or each live event counts as a reply.
  it("still marks its own cache writes as manual (the live merge depends on it)", async () => {
    const client = new QueryClient();
    const events: QueryCacheNotifyEvent[] = [];
    client.getQueryCache().subscribe((event) => events.push(event));
    const successes = () =>
      events.splice(0).flatMap((event) => (event.type === "updated" && event.action.type === "success" ? [event.action.manual] : []));

    await client.fetchQuery({ queryKey: ["any"], queryFn: async () => 1 });
    expect(successes()).toEqual([undefined]);
    client.setQueryData(["any"], 2);
    expect(successes()).toEqual([true]);
  });
});

/** A stand-in for the browser's WebSocket: the test plays the server. */
class FakeSocket {
  static opened: FakeSocket[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((message: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  closed = false;
  constructor() {
    FakeSocket.opened.push(this);
  }
  close() {
    this.closed = true;
  }
  send(message: ServerMessage) {
    this.onmessage?.({ data: JSON.stringify(message) });
  }
}

describe("live connection", () => {
  beforeEach(() => {
    FakeSocket.opened = [];
    vi.stubGlobal("WebSocket", FakeSocket);
    useLive.setState({ jobs: {}, logs: {}, deleted: {} });
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("keeps the digits of a seed too large for a JavaScript number in a live row (#649)", () => {
    const queryClient = new QueryClient();
    queryClient.setQueryData(["rows", 1], { job_id: 1, label: "J1", rows: [] });
    const stop = startLiveConnection(queryClient);
    FakeSocket.opened[0].onmessage!({ data: '{"type": "batch", "events": [{"type": "row", "job_id": 1, "row": {"index": 0, "solver_seed": 9007199254740993}}]}' });

    expect(queryClient.getQueryData<{ rows: { solver_seed: unknown }[] }>(["rows", 1])!.rows[0].solver_seed).toBe("9007199254740993");
    stop();
  });

  it("keeps a row streamed during a fetch whose query function is a plain api.rows", async () => {
    const client = new QueryClient();
    const stop = startLiveConnection(client);
    const reply = deferred<RowsReply>();
    vi.spyOn(api, "rows").mockReturnValue(reply.promise);

    const fetched = client.fetchQuery({ queryKey: ["rows", 7], queryFn: () => api.rows(7) });
    // The server took its snapshot before row 2 finished; the row event overtakes the reply.
    FakeSocket.opened[0].send({ type: "batch", events: [{ type: "row", job_id: 7, row: row(2) }] });
    reply.resolve(rowsReply(0, 1));
    await fetched;

    expect(cachedRows(client)).toEqual([0, 1, 2]);
    stop();
  });

  it("does not put a row streamed during a failed fetch into the next reply", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const stop = startLiveConnection(client);
    const failing = deferred<RowsReply>();
    vi.spyOn(api, "rows").mockReturnValueOnce(failing.promise).mockResolvedValueOnce(rowsReply(0));

    const failed = client.fetchQuery(rowsOptions(7));
    FakeSocket.opened[0].send({ type: "batch", events: [{ type: "row", job_id: 7, row: row(2) }] });
    failing.reject(new Error("no reply"));
    await expect(failed).rejects.toThrow("no reply");
    await client.fetchQuery(rowsOptions(7));

    expect(cachedRows(client)).toEqual([0]);
    stop();
  });

  // The WebSocket connects while the page's first fetch runs: what the server stored between the
  // read and the hello came neither with the reply nor as an event (#625).
  const helloDuringFirstRows = async (job: Partial<JobSummary>, ...replies: RowsReply[]) => {
    const client = new QueryClient();
    const stop = startLiveConnection(client);
    const first = deferred<RowsReply>();
    const load = vi.spyOn(api, "rows").mockReturnValueOnce(first.promise);
    replies.slice(1).forEach((reply) => load.mockResolvedValueOnce(reply));
    const leave = new QueryObserver(client, rowsOptions(7)).subscribe(() => {});

    FakeSocket.opened[0].send({ type: "hello", version: "", jobs: [summary({ id: 7, kind: "benchmark", ...job })] });
    expect(load).toHaveBeenCalledTimes(1); // the first fetch goes on: a big benchmark must not load twice
    first.resolve(replies[0]);
    await vi.waitFor(() => expect(client.isFetching()).toBe(0));
    leave();
    stop();
    return { rows: cachedRows(client), requests: load.mock.calls.length };
  };

  it("fetches the rows once more when the connection opened during their first fetch", async () => {
    expect(await helloDuringFirstRows({ status: "running", row_count: 2 }, rowsReply(0), rowsReply(0, 1))).toEqual({ rows: [0, 1], requests: 2 });
  });

  it("does not trust the row count of a running benchmark, whose rows arrive out of order", async () => {
    // Rows 0 and 1 were stored at the hello. The reply missed row 1 and has row 2, stored later.
    expect(await helloDuringFirstRows({ status: "running", row_count: 2 }, rowsReply(0, 2), rowsReply(0, 1, 2))).toEqual({ rows: [0, 1, 2], requests: 2 });
  });

  it("fetches the rows of a finished benchmark once more only when some are missing", async () => {
    expect(await helloDuringFirstRows({ status: "done", row_count: 2 }, rowsReply(0), rowsReply(0, 1))).toEqual({ rows: [0, 1], requests: 2 });
    FakeSocket.opened = [];
    vi.restoreAllMocks();
    expect(await helloDuringFirstRows({ status: "done", row_count: 2 }, rowsReply(0, 1))).toEqual({ rows: [0, 1], requests: 1 });
  });

  it("fetches a job once more when the connection opened during its first fetch", async () => {
    const client = new QueryClient();
    const stop = startLiveConnection(client);
    const first = deferred<JobDetail>();
    const load = vi
      .spyOn(api, "job")
      .mockReturnValueOnce(first.promise)
      .mockResolvedValueOnce(detail({ rev: 2, status: "done", result: RESULT }));
    const leave = new QueryObserver(client, jobOptions(1)).subscribe(() => {});

    // The job finished after the read. The server can count up `rev` a moment later than the status.
    FakeSocket.opened[0].send({ type: "hello", version: "", jobs: [summary({ rev: 2, status: "done" })] });
    first.resolve(detail({ rev: 2, status: "running" }));
    await vi.waitFor(() => expect(client.isFetching()).toBe(0));

    expect(client.getQueryData<JobDetail>(["job", 1])).toMatchObject({ status: "done", result: RESULT });
    expect(load).toHaveBeenCalledTimes(2);
    leave();
    stop();
  });

  it("fetches a finished job once more only when the reply is older than the job list", async () => {
    for (const [rev, requests] of [[4, 1], [3, 2]]) {
      const client = new QueryClient();
      const stop = startLiveConnection(client);
      const finished = (value: number) => detail({ rev: value, status: "done", finished_at: "t", result: RESULT });
      const first = deferred<JobDetail>();
      const load = vi.spyOn(api, "job").mockReset().mockReturnValueOnce(first.promise).mockResolvedValueOnce(finished(4));
      const leave = new QueryObserver(client, jobOptions(1)).subscribe(() => {});

      FakeSocket.opened.at(-1)!.send({ type: "hello", version: "", jobs: [summary({ rev: 4, status: "done", finished_at: "t" })] });
      first.resolve(finished(rev));
      await vi.waitFor(() => expect(client.isFetching()).toBe(0));

      expect(load).toHaveBeenCalledTimes(requests);
      leave();
      stop();
    }
  });

  it("loads the server's job list again after a resync, which may have dropped a numbering restart", () => {
    const stop = startLiveConnection(new QueryClient());
    const first = FakeSocket.opened[0];
    first.send({ type: "hello", version: "", jobs: [summary({ id: 1 })] });
    first.send({ type: "batch", events: [{ type: "deleted", job_id: 1 }] });
    // The dropped messages held a numbering restart and a new J1; only the resync arrives.
    first.send({ type: "batch", events: [{ type: "resync" }] });

    const second = FakeSocket.opened.at(-1)!;
    expect(second).not.toBe(first);
    expect(first.closed).toBe(true);
    second.send({ type: "hello", version: "", jobs: [summary({ id: 1, title: "new" }), summary({ id: 2, label: "J2" })] });
    second.send({ type: "batch", events: [{ type: "job", job: summary({ id: 1, rev: 2, title: "new", status: "running" }) }] });

    const jobs = useLive.getState().jobs;
    expect(Object.keys(jobs).map(Number)).toEqual([1, 2]);
    expect(jobs[1].status).toBe("running");
    stop();
  });

  // #418: a tab that keeps falling behind loaded every open job again after each resync, without a pause.
  const RESYNC: ServerMessage = { type: "batch", events: [{ type: "resync" }] };
  const newest = () => FakeSocket.opened.at(-1)!;

  /** The newest connection opens: a tab is in step from then on. */
  const open = () => newest().onopen!();

  it("waits longer before each reconnect when the resyncs follow each other", () => {
    vi.useFakeTimers();
    const stop = startLiveConnection(new QueryClient());
    open();
    newest().send(RESYNC);
    expect(FakeSocket.opened).toHaveLength(2); // the first one reconnects at once

    for (const wait of [1000, 2000, 4000, 8000, 8000]) {
      const old = newest();
      open();
      expect(useLive.getState().connected).toBe(true);
      old.send(RESYNC);
      expect(old.closed).toBe(true); // the server stops sending to a tab that waits
      expect(useLive.getState().connected).toBe(false);
      vi.advanceTimersByTime(wait - 1);
      expect(newest()).toBe(old);
      vi.advanceTimersByTime(1);
      expect(newest()).not.toBe(old);
    }

    open();
    newest().send(RESYNC);
    const opened = FakeSocket.opened.length;
    stop();
    vi.advanceTimersByTime(60_000);
    expect(FakeSocket.opened).toHaveLength(opened);
  });

  it("reconnects at once again after a connection that stayed in step for five minutes", () => {
    vi.useFakeTimers();
    const stop = startLiveConnection(new QueryClient());
    const inStepFor = (time: number) => {
      open();
      vi.advanceTimersByTime(time);
      const old = newest();
      old.send(RESYNC);
      return newest() !== old; // true: it reconnected at once
    };
    expect(inStepFor(0)).toBe(true);
    expect(inStepFor(299_999)).toBe(false);
    vi.advanceTimersByTime(1000);
    expect(inStepFor(300_000)).toBe(true);

    // The time counts for a connection that the server closed, too.
    open();
    vi.advanceTimersByTime(300_000);
    newest().onclose!();
    vi.advanceTimersByTime(1000);
    expect(inStepFor(0)).toBe(true);
    stop();
  });

  it("does not count the time without a connection as in step", () => {
    vi.useFakeTimers();
    const stop = startLiveConnection(new QueryClient());
    open();
    newest().send(RESYNC);
    // The reconnect fails for more than five minutes (or a hidden tab's timer runs late).
    for (let i = 0; i < 12; i += 1) {
      newest().onclose!();
      vi.advanceTimersByTime(32_000);
    }
    open();
    const old = newest();
    old.send(RESYNC);
    expect(newest()).toBe(old);
    stop();
  });

  it("takes a deleted number again during the pause, whose resync may have dropped a numbering restart", () => {
    const stop = startLiveConnection(new QueryClient());
    newest().send(RESYNC);
    newest().send({ type: "batch", events: [{ type: "deleted", job_id: 1 }] });
    newest().send(RESYNC);
    useLive.getState().upsertJob(summary({ title: "the new J1" }));
    expect(useLive.getState().jobs[1]).toBeDefined();
    stop();
  });

  it("fetches a case again after a reconnect, which may have missed a numbering restart", () => {
    const client = new QueryClient();
    client.setQueryData(["case", 1, 0], { problem: "the old J1" });
    const stop = startLiveConnection(client);
    newest().send({ type: "hello", version: "", jobs: [] });
    expect(client.getQueryState(["case", 1, 0])!.isInvalidated).toBe(true);
    stop();
  });
});
