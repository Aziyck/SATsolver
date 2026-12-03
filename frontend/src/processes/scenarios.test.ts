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

// Scenario 7 (docs/plans/process-visualiser.md, MUST 3): the server dies and the watchdogs end
// the job, then the pool workers, then each solver child; the next start marks the job interrupted.
describe("scenario 7, the server dies", () => {
  const s = SCENARIOS.find((x) => x.id === "server-dies")!;
  const firstLighting = (id: string) => s.steps.findIndex((step) => step.light?.includes(id as never));

  it("comes after Stop, in the plan's order", () => {
    expect(s).toBeDefined();
    expect(SCENARIOS.findIndex((x) => x.id === "server-dies")).toBeGreaterThan(SCENARIOS.findIndex((x) => x.id === "stop"));
  });

  it("shows the order: job watchdog (1 s), pool worker watchdogs, solver child lifelines, then the next start", () => {
    const job = firstLighting("job-watchdog");
    const worker = firstLighting("w1-watchdog");
    const child = firstLighting("c1-lifeline");
    const restart = s.steps.findIndex((step) => step.badge?.text.includes("interrupted"));
    expect(job).toBeGreaterThanOrEqual(0);
    expect(worker).toBeGreaterThan(job);
    expect(child).toBeGreaterThan(worker);
    expect(restart).toBeGreaterThan(child);
    expect(firstLighting("w2-watchdog")).toBeGreaterThan(job);
    expect(firstLighting("c2-lifeline")).toBeGreaterThan(worker);
    expect(s.steps[job].clock).toMatch(/1 s/);
    expect(s.steps[job].where).toContain("sat_core/parallel.py:exit_when_parent_dies");
    // The lifeline lights when its stdin closes; the step after it tells how the child ends.
    expect(s.steps.findIndex((step) => step.where.includes("sat_core/solver_process.py:exit_when_stdin_closes"))).toBeGreaterThanOrEqual(child);
    expect(s.steps[restart].where).toContain("sat_web/manager.py:JobManager._load");
    expect(s.steps[restart].where).toContain("sat_web/lifecycle.py:next_status");
  });

  it("ends each level in the order, with the server's threads gone first and the database kept", () => {
    const aliveAfter = (i: number) => computeState(s, i).alive;
    const job = firstLighting("job-watchdog");
    const worker = firstLighting("w1-watchdog");
    const child = firstLighting("c1-lifeline");
    expect(aliveAfter(0).has("reader")).toBe(true);
    expect(aliveAfter(1).has("reader")).toBe(false);
    expect(aliveAfter(1).has("db")).toBe(true);
    expect(aliveAfter(job).has("job-main")).toBe(true); // the watchdog has only noticed
    expect(aliveAfter(worker).has("job-main")).toBe(false);
    expect(aliveAfter(worker).has("w1-main")).toBe(true);
    expect(aliveAfter(child).has("w1-main")).toBe(false);
    expect(aliveAfter(child).has("c1-main")).toBe(true);
    const last = s.steps.length - 1;
    for (const id of ["job", "worker-1", "worker-2", "child-1", "child-2"]) expect(aliveAfter(last).has(id), id).toBe(false);
  });

  it("explains the design decisions with the ADR or the guide section", () => {
    const links = s.steps.flatMap((step) => (step.why ? [step.why.link] : []));
    expect(links.some((l) => l === "docs/adr/0006-the-solver-child-ends-with-its-stdin.md")).toBe(true);
    expect(links.some((l) => l === "docs/guide/how-it-works.md#daemons-and-the-watchdog")).toBe(true);
  });

  it("has an examiner question about a crash in the middle of a benchmark", () => {
    expect(s.questions.some((x) => /crash/i.test(x.q))).toBe(true);
  });
});
