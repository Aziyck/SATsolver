import { describe, expect, it } from "vitest";
import { DISKS, PROCESSES } from "./catalogue";
import { computeState, scenarioGraph } from "./player";
import { SCENARIOS } from "./scenarios";

describe("the scenarios", () => {
  it("have unique ids that fit in an address", () => {
    const ids = SCENARIOS.map((s) => s.id);
    expect(new Set(ids).size).toBe(ids.length);
    for (const id of ids) expect(id).toMatch(/^[a-z0-9-]+$/);
  });

  for (const s of SCENARIOS) {
    it(`"${s.id}" plays every step without an error`, () => {
      for (let i = 0; i < s.steps.length; i++) expect(() => computeState(s, i), `step ${i + 1}`).not.toThrow();
    });

    it(`"${s.id}" places every card and disk it draws`, () => {
      for (const id of s.parts) if (PROCESSES.some((p) => p.id === id) || DISKS.some((d) => d.id === id)) expect(s.layout[id], id).toBeDefined();
    });

    it(`"${s.id}" ends with two or three questions, and explains some decisions`, () => {
      expect(s.questions.length).toBeGreaterThanOrEqual(2);
      expect(s.questions.length).toBeLessThanOrEqual(3);
      expect(s.steps.some((step) => step.why)).toBe(true);
      expect(s.steps.some((step) => !step.why)).toBe(true);
    });
  }
});

// The plan's order (docs/plans/process-visualiser.md, MUST 3): a solve, a sequential benchmark, Stop.
describe("scenarios 2 and 3", () => {
  const byId = (id: string) => SCENARIOS.find((s) => s.id === id)!;

  it("come right after the solve, in the plan's order", () => {
    expect(SCENARIOS.slice(0, 3).map((s) => s.id)).toEqual(["solve-cpython", "benchmark-sequential", "stop"]);
  });

  it("the sequential benchmark is one job process that sends a row event per run, with no pool and no solver child", () => {
    const s = byId("benchmark-sequential");
    const { parts } = scenarioGraph(s);
    const ids = parts.map((p) => p.id);
    for (const wanted of ["job", "job-main", "job-feeder", "reader", "lock", "db"]) expect(ids, wanted).toContain(wanted);
    for (const unwanted of ["job-pool", "job-mirror", "worker-1", "child-job"]) expect(ids, unwanted).not.toContain(unwanted);
    const rowSteps = s.steps.filter((step) => step.move?.some((m) => m.on === "event-queue" && m.item.startsWith("row")));
    expect(rowSteps.length).toBeGreaterThanOrEqual(2);
    expect(s.steps.some((step) => step.where.includes("sat_core/benchmark.py:run_case"))).toBe(true);
  });

  it("Stop shows the normal Stop and the force stop after CANCEL_GRACE_SECONDS", () => {
    const s = byId("stop");
    const { channels } = scenarioGraph(s);
    expect(channels.map((c) => c.id)).toEqual(expect.arrayContaining(["cancel-flag", "terminate", "lock-timer"]));
    const grace = (step: (typeof s.steps)[number]) => step.where.includes("sat_web/manager.py:CANCEL_GRACE_SECONDS");
    expect(s.steps.some(grace)).toBe(true);
    // The force stop: the timer's terminate line lights up and the job process is gone afterwards.
    const force = s.steps.findIndex((step) => step.light?.includes("terminate"));
    expect(force).toBeGreaterThan(0);
    expect(s.steps[force].clock).toMatch(/3 s/);
    expect(computeState(s, force - 1).alive.has("job")).toBe(true);
    expect(computeState(s, force + 1).alive.has("job")).toBe(false);
    // The normal Stop comes first and the job ends without the terminate line.
    const normal = s.steps.findIndex((step) => step.light?.includes("cancel-flag"));
    expect(normal).toBeGreaterThanOrEqual(0);
    expect(normal).toBeLessThan(force);
    expect(s.steps.slice(0, force).some((step) => step.light?.includes("terminate"))).toBe(false);
  });

  it("each shows the lock where the plan says the threads take it", () => {
    for (const id of ["benchmark-sequential", "stop"]) expect(byId(id).steps.some((step) => step.lock?.holder === "reader"), id).toBe(true);
    expect(byId("stop").steps.some((step) => step.lock?.holder === "stop-timer")).toBe(true);
  });
});

// The plan's scenarios 8 and 9 (docs/plans/process-visualiser.md, MUST 3 and 4).
describe("the what-if scenarios", () => {
  const byId = (id: string) => SCENARIOS.find((s) => s.id === id)!;

  it("come last, no pipe threads before no lock", () => {
    expect(SCENARIOS.slice(-2).map((s) => s.id)).toEqual(["no-pipe-threads", "no-lock"]);
  });

  it("show the broken copy ending in a red badge that names the failure, and the as-built copy ending well", () => {
    const names: Record<string, RegExp> = { "no-pipe-threads": /both waiting for good/, "no-lock": /done shown as cancelled/ };
    for (const [id, name] of Object.entries(names)) {
      const s = byId(id);
      expect(s.twin, id).toBeDefined();
      expect(s.twin!.explanation.length, id).toBeGreaterThan(40);
      const end = computeState(s, s.steps.length - 1);
      expect([...end.without!.fails].length, id).toBeGreaterThan(0);
      const failure = [...end.without!.fails].map((part) => end.without!.badges.get(part)).join(" ");
      expect(failure, id).toMatch(name);
      expect(end.fails.size, id).toBe(0);
      // Not red before the last step: the failure is where the story ends.
      expect(computeState(s, s.steps.length - 2).without!.fails.size, id).toBe(0);
    }
  });

  it("no pipe threads: the writer and the two readers exist only as built, and the pipes of the broken copy end on the main thread", () => {
    const s = byId("no-pipe-threads");
    const built = scenarioGraph(s, "built");
    const broken = scenarioGraph(s, "without");
    const threads = ["job-writer", "job-reader-out", "job-reader-err"];
    for (const t of threads) {
      expect(built.parts.map((p) => p.id), t).toContain(t);
      expect(broken.parts.map((p) => p.id), t).not.toContain(t);
    }
    for (const id of ["pipe-stdin-job", "pipe-stdout-job", "pipe-stderr-job"]) {
      const ends = broken.channels.find((c) => c.id === id)!;
      expect([ends.from[0], ends.to[0]], id).toContain("job-main");
    }
    // The deadlock: both pipes full at the end, in the copy without the threads only.
    const end = computeState(s, s.steps.length - 1);
    expect(end.without!.fill.get("pipe-stdin-job")).toBe(1);
    expect(end.without!.fill.get("pipe-stderr-job")).toBe(1);
    expect(end.fill.get("pipe-stderr-job") ?? 0).toBeLessThan(1);
  });

  it("no lock: one server card; as built the lock is held by the event loop, then the reader; without it nobody holds it", () => {
    const s = byId("no-lock");
    const { parts } = scenarioGraph(s);
    expect(parts.filter((p) => p.type === "process").map((p) => p.id)).toEqual(["server"]);
    expect(s.steps.some((step) => step.lock?.holder === "event-loop" && step.lock.waiting?.includes("reader"))).toBe(true);
    expect(s.steps.some((step) => step.lock?.holder === "reader")).toBe(true);
    for (const step of s.steps) expect(step.without?.lock).toBeUndefined();
    // The same two events end differently: done as built, cancelled without the lock.
    const end = computeState(s, s.steps.length - 1);
    expect(end.badges.get("lock")).toMatch(/done/);
    expect(end.without!.badges.get("lock")).toMatch(/cancelled/);
  });
});
