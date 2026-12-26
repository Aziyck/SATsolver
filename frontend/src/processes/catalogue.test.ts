import { describe, expect, it } from "vitest";
import { CHANNELS, DISKS, PROCESSES, ROWS, cleanLayout, layoutParts, processOf, reorder, visibleChannels, type Part } from "./catalogue";

const PARTS = layoutParts();
const ids = new Set(PARTS.map((p) => p.id));
const rowsOf = (card: string) => ROWS.filter((r) => r.parent === card);
const channel = (from: string, to: string) => CHANNELS.find((c) => c.from[0] === from && c.to[0] === to);

describe("the catalogue of the process map", () => {
  it("has no two parts or channels with the same id, and no channel named like a part", () => {
    const all = [...PARTS.map((p) => p.id), ...CHANNELS.map((c) => c.id)];
    expect(new Set(all).size).toBe(all.length);
  });

  it("lists every row in exactly one card, and every card's rows exist", () => {
    for (const row of ROWS) expect(PROCESSES.filter((p) => p.rows.includes(row.id)).map((p) => p.id), row.id).toEqual([row.parent]);
    for (const p of PROCESSES) for (const id of p.rows) expect(ROWS.some((r) => r.id === id), id).toBe(true);
  });

  it("ends every channel on a side of a part that exists", () => {
    for (const c of CHANNELS) {
      for (const [partId, side] of [c.from, c.to]) {
        expect(ids.has(partId), `${c.id}: part "${partId}"`).toBe(true);
        expect(["l", "r"], `${c.id}: side "${side}"`).toContain(side);
      }
    }
  });

  it("gives every process but the browser exactly one main thread, and its other threads a tag", () => {
    for (const card of PROCESSES.filter((p) => p.kind !== "browser")) {
      expect(rowsOf(card.id).filter((r) => r.role === "main").length, card.id).toBe(1);
      for (const r of rowsOf(card.id)) if (r.role === "helper") expect(r.tag, r.id).toBeTruthy();
    }
  });

  it("marks what does not always run with its lifetime", () => {
    for (const card of PROCESSES) expect(!!card.lifetime, card.id).toBe(card.zone === "job");
  });

  it("lets only the server reach the database: JobManager under its lock, and the endpoint pool past it", () => {
    const touching = CHANNELS.filter((c) => c.from[0] === "db" || c.to[0] === "db");
    expect(touching.map((c) => [c.from[0], c.to[0]])).toEqual([["lock", "db"], ["endpoint-pool", "db"]]);
    expect(processOf(PARTS, "lock")).toBe("server");
  });

  it("has every server thread that changes jobs take JobManager.lock", () => {
    for (const thread of ["event-loop", "endpoint-pool", "reader", "stop-timer", "start-retry-timer"]) expect(channel(thread, "lock")?.kind, thread).toBe("lock");
  });

  it("has the event loop hand slow work to the endpoint thread pool, which never talks HTTP (run_in_threadpool)", () => {
    const handOff = channel("event-loop", "endpoint-pool");
    expect(handOff).toMatchObject({ kind: "buffer", label: "hand off", both: true });
    expect(CHANNELS.some((c) => c.kind === "http" && (c.from[0] === "endpoint-pool" || c.to[0] === "endpoint-pool"))).toBe(false);
  });

  it("has pages read only the React Query cache, which live.ts patches", () => {
    expect(channel("live", "cache")?.kind).toBe("buffer");
    expect(channel("cache", "page")?.kind).toBe("buffer");
  });

  it("has the job write its files and the server only serve them", () => {
    expect(channel("job-main", "job-folder")?.kind).toBe("file");
    expect(channel("job-folder", "event-loop")?.kind).toBe("file");
    expect(channel("job-folder", "endpoint-pool")?.kind).toBe("file");
    expect(DISKS.find((d) => d.id === "job-folder")?.zone).toBe("server");
  });

  it("sends stdout lines through the lines queue and stderr only into a tail buffer (run_in_child)", () => {
    for (const p of ["job", "w1", "w2"]) {
      expect(channel(`${p}-reader-out`, `${p}-main`)?.id, p).toMatch(/^lines-/);
      expect(channel(`${p}-reader-err`, `${p}-main`)?.id, p).toMatch(/^stderr-tail-/);
      expect(channel(`${p}-reader-out`, `${p}-main`)?.kind, p).toBe("buffer");
    }
  });

  it("draws each solver child's three pipes as one bundle", () => {
    for (const n of ["job", "1", "2"]) {
      expect(CHANNELS.filter((c) => c.bundle === `std-${n}`).map((c) => c.id).sort(), n).toEqual([`pipe-stderr-${n}`, `pipe-stdin-${n}`, `pipe-stdout-${n}`]);
    }
  });

  it("passes Stop to every pool worker through benchmark-mirror, and hands it the skip time (run_cases_in_pool)", () => {
    for (const n of ["1", "2"]) {
      const from = (part: string) => CHANNELS.filter((c) => c.from[0] === part && c.to[0] === `w${n}-main`).map((c) => c.id);
      expect(from("job-mirror"), n).toEqual([`cancel-event-${n}`]);
      expect(from("job-main"), n).toEqual([`skip-time-${n}`]);
    }
  });

  it("shows the threads of plan MUST 2", () => {
    const labels = ROWS.map((r) => r.label);
    for (const wanted of ["event loop", "endpoint thread pool", "job event reader", "Stop timer", "Start retry timer", "console writer", "parent watchdog", "event queue feeder", "Stop relay", "process pool threads", "lifeline (stdin)"]) {
      expect(labels, wanted).toContain(wanted);
    }
  });

  it("gives every box a sentence that says what it is (processes-page-plain-language MUST 5)", () => {
    for (const part of PARTS) expect(part.explain?.trim().split(/\s+/).length ?? 0, part.id).toBeGreaterThanOrEqual(5);
  });

  it("names the code name in the sentence of a box whose label is plain (MUST 4)", () => {
    const code: Record<string, string> = {
      live: "live.ts",
      reader: "job-N",
      "start-retry-timer": "START_RETRY_SECONDS",
      lock: "JobManager",
      "console-writer": "console_writer",
      "job-watchdog": "parent-watchdog",
      "job-mirror": "benchmark-mirror",
      "job-pool": "ProcessPoolExecutor",
      "cj-lifeline": "stdin-lifeline",
      "w1-watchdog": "parent-watchdog",
      "c1-lifeline": "stdin-lifeline",
    };
    for (const [id, name] of Object.entries(code)) {
      const part = PARTS.find((p) => p.id === id)!;
      expect(part.label, id).not.toContain(name);
      expect(part.explain, id).toContain(name);
    }
  });
});

describe("the viewer's layout", () => {
  it("drops unknown ids, bad points and duplicate rows, and adds missing rows back", () => {
    const layout = cleanLayout({
      positions: { job: { x: 5, y: 6 }, nope: { x: 1, y: 1 }, server: { x: "a", y: 2 }, db: { x: 1, y: Number.NaN } },
      order: { child: ["x"], "child-job": ["cj-lifeline", "cj-lifeline", "ghost"], browser: "not a list" },
    });
    expect(layout.positions).toEqual({ job: { x: 5, y: 6 } });
    expect(layout.order).toEqual({ "child-job": ["cj-lifeline", "cj-main"] });
  });

  it("falls back to the default for anything that is not a layout", () => {
    for (const raw of [null, 3, "x", [], { positions: 1, order: 2, routes: 3 }]) expect(cleanLayout(raw)).toEqual({ positions: {}, order: {}, routes: {} });
  });

  it("keeps route changes for lines, bundles and merged lines only, and only numbers", () => {
    const { routes } = cleanLayout({
      routes: { http: 0.1, "std-job": -0.05, "tasks-1+results-1": 0.2, ghost: 0.3, "http+ghost": 0.1, websocket: "far", put: Number.POSITIVE_INFINITY },
    });
    expect(routes).toEqual({ http: 0.1, "std-job": -0.05, "tasks-1+results-1": 0.2 });
  });

  it("keeps hidden rows in place when the visible ones are reordered", () => {
    expect(reorder(["main", "a", "b", "c"], ["main", "c"])).toEqual(["main", "a", "b", "c"]);
    expect(reorder(["main", "a", "b", "c"], ["c", "main"])).toEqual(["c", "a", "b", "main"]);
    expect(reorder(["m", "h1", "s"], ["s", "m"])).toEqual(["s", "h1", "m"]);
  });

  it("places a card where the layout says and stacks its rows in the layout's order", () => {
    const parts = layoutParts({ positions: { "child-job": { x: 10, y: 20 } }, order: { "child-job": ["cj-lifeline", "cj-main"] }, routes: {} });
    const card = parts.find((p) => p.id === "child-job")!;
    expect([card.x, card.y]).toEqual([10, 20]);
    const rows = parts.filter((p): p is Extract<Part, { type: "row" }> => p.type === "row" && p.parent === "child-job");
    expect(rows.sort((a, b) => a.y - b.y).map((r) => r.id)).toEqual(["cj-lifeline", "cj-main"]);
  });
});

describe("the helper threads switch", () => {
  const parts = layoutParts(undefined, false);
  const channels = visibleChannels(parts);
  const shown = new Set(parts.map((p) => p.id));

  it("leaves out helper threads and keeps main threads and stores", () => {
    expect(shown.has("job-feeder")).toBe(false);
    expect(shown.has("job-main")).toBe(true);
    expect(shown.has("lock")).toBe(true);
    expect(parts.find((p) => p.id === "job")!.h).toBeLessThan(layoutParts().find((p) => p.id === "job")!.h);
  });

  it("ends a channel of a hidden thread on its card, and drops channels that stayed inside one card", () => {
    const queue = channels.find((c) => c.merged?.includes("event-queue") || c.id === "event-queue")!;
    expect([queue.from[0], queue.to[0]].sort()).toEqual(["job", "server"]);
    expect(channels.some((c) => ["put", "lines-job", "lock-reader", "token"].includes(c.id))).toBe(false);
    for (const c of channels) for (const [id] of [c.from, c.to]) expect(shown.has(id), `${c.id}: ${id}`).toBe(true);
  });

  it("joins two cards by one line that names every channel it stands for", () => {
    const pipes = channels.find((c) => c.merged?.includes("pipe-stdin-job"))!;
    expect(pipes.merged!.sort()).toEqual(["pipe-stderr-job", "pipe-stdin-job", "pipe-stdout-job"]);
    expect(pipes.label).toBe("stdin \u00b7 stdout \u00b7 stderr");
    expect(pipes.both).toBe(true);
    const pool = channels.find((c) => c.merged?.includes("tasks-2"))!;
    expect(pool.label).toBe("tasks \u00b7 results \u00b7 cancel event");
    expect(pool.kind).toBe("queue");
    // Channels whose ends were both shown stay apart.
    expect(channels.some((c) => c.id === "spawn-worker-2")).toBe(true);
    const merged = channels.flatMap((c) => c.merged ?? []);
    expect(new Set(merged).size).toBe(merged.length);
  });
});
