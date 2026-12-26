import { describe, expect, it } from "vitest";
import { DISKS, PROCESSES } from "./catalogue";
import { computeState, scenarioGraph } from "./player";
import { codeNameProblems, lengthProblems } from "./plainText";
import { SCENARIOS } from "./scenarios";

// Every scenario is in plain language (plan docs/plans/done/processes-page-plain-language.md).
describe("the plain text of the scenarios", () => {
  for (const s of SCENARIOS) {
    // Code names belong in "where"; the text a reader sees outside "In the code" names none.
    it(`"${s.id}" names no code in its steps, why texts, explanation or questions`, () => {
      expect(codeNameProblems(s)).toEqual([]);
    });

    it(`"${s.id}" keeps every step's what within the word limit`, () => {
      expect(lengthProblems(s)).toEqual([]);
    });
  }
});

// A step that tells the reader a message passes the Job list's lock must show the lock on the picture
// (issue #312); a step that says the lock is released is left out.
describe("the lock in the text of a step", () => {
  for (const s of SCENARIOS) {
    it(`"${s.id}" lights the lock in every step that names it`, () => {
      const missing = s.steps.flatMap((step, i) => (/\block\b/i.test(step.what) && !/releas/i.test(step.what) && !step.light?.includes("lock") && !step.lock && !step.badge ? [`step ${i + 1}`] : []));
      expect(missing).toEqual([]);
    });
  }
});

// #512: the start retry timer takes the lock like the Stop timer, so the text that lists the lock's users names it.
describe("the threads that change the jobs", () => {
  it("are listed with the start retry timer where the text says which threads share the lock", () => {
    const lists = SCENARIOS.flatMap((s) => s.steps.flatMap((step) => (step.why && /all change the same jobs/.test(step.why.text) ? [step.why.text] : [])));
    expect(lists.length).toBeGreaterThan(0);
    for (const text of lists) expect(text).toMatch(/start retry timer/i);
  });
});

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

// The plan's order (docs/plans/done/process-visualiser.md, MUST 3): a solve, a sequential benchmark, Stop.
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

  // #632: JobManager.rows_reply takes no lock, so the step that reads the rows draws the pool's own line.
  it("reads the rows from the endpoint thread pool to the Database, not through the Job list", () => {
    const s = byId("benchmark-sequential");
    const read = s.steps.findIndex((step) => step.where.includes("sat_web/manager.py:JobManager.rows_reply"));
    const { lit, alive } = computeState(s, read);
    expect(lit).toContain("db-pool");
    expect(alive).toContain("db-pool");
    expect(lit).not.toContain("db-save");
    expect(scenarioGraph(s).channels.find((c) => c.id === "db-pool")).toMatchObject({ from: ["endpoint-pool", "l"], to: ["db", "l"] });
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

// Scenarios 4 to 6 (VIS-3): a solve on PyPy, a parallel benchmark with Skip, the full picture.
describe("scenarios 4, 5 and 6", () => {
  const byId = (id: string) => SCENARIOS.find((s) => s.id === id)!;
  const idsOf = (id: string) => scenarioGraph(byId(id)).parts.map((p) => p.id);
  const channelsOf = (id: string) => scenarioGraph(byId(id)).channels.map((c) => c.id);
  const whereOf = (id: string) => byId(id).steps.flatMap((step) => step.where);

  it("come after scenarios 1 to 3, in the plan's order", () => {
    expect(SCENARIOS.slice(0, 6).map((s) => s.id)).toEqual(["solve-cpython", "benchmark-sequential", "stop", "solve-pypy", "benchmark-parallel", "full-picture"]);
  });

  it("every step names its code, and a decision's why links an ADR or a guide section", () => {
    for (const id of ["solve-pypy", "benchmark-parallel", "full-picture"]) {
      for (const [i, step] of byId(id).steps.entries()) {
        expect(step.where.length, `${id} step ${i + 1}`).toBeGreaterThan(0);
        if (step.why) expect(step.why.link, `${id} step ${i + 1}`).toMatch(/^docs\/(adr|guide)\/[\w.-]+\.md(#[\w-]+)?$/);
      }
    }
  });

  it("the PyPy solve draws the child, its three pipe threads, the lines queue and the lifeline, and no pool", () => {
    const ids = idsOf("solve-pypy");
    for (const wanted of ["job", "job-main", "job-writer", "job-reader-out", "job-reader-err", "child-job", "cj-main", "cj-lifeline"]) expect(ids, wanted).toContain(wanted);
    for (const unwanted of ["job-pool", "job-mirror", "worker-1", "child-1"]) expect(ids, unwanted).not.toContain(unwanted);
    expect(channelsOf("solve-pypy")).toEqual(expect.arrayContaining(["pipe-stdin-job", "pipe-stdout-job", "pipe-stderr-job", "lines-job", "stderr-tail-job", "lifeline-job"]));
    expect(whereOf("solve-pypy")).toEqual(expect.arrayContaining(["sat_core/solver_process.py:run_in_child", "sat_core/solver_process.py:exit_when_stdin_closes"]));
  });

  it("the PyPy solve starts the three threads before the request is written, and the lifeline after it is read", () => {
    const s = byId("solve-pypy");
    const threads = s.steps.findIndex((step) => ["job-writer", "job-reader-out", "job-reader-err"].every((id) => step.spawn?.includes(id as never)));
    const request = s.steps.findIndex((step) => step.move?.some((m) => m.on === "pipe-stdin-job"));
    const lifeline = s.steps.findIndex((step) => step.spawn?.includes("cj-lifeline"));
    expect(threads).toBeGreaterThanOrEqual(0);
    expect(request).toBeGreaterThan(threads);
    expect(lifeline).toBeGreaterThan(request);
    // The child ends with the run: the picture shows it gone at the end, with the job process still there.
    const end = computeState(s, s.steps.length - 1);
    expect(end.alive.has("child-job")).toBe(false);
    expect(computeState(s, lifeline).alive.has("child-job")).toBe(true);
    expect(s.steps.some((step) => step.why?.link.includes("0006"))).toBe(true);
  });

  it("the parallel benchmark draws the pool, the relay and the skip time, and no solver child", () => {
    const ids = idsOf("benchmark-parallel");
    for (const wanted of ["job-pool", "job-mirror", "worker-1", "w1-main", "w1-watchdog", "worker-2", "w2-main"]) expect(ids, wanted).toContain(wanted);
    for (const unwanted of ["child-job", "child-1", "child-2", "job-writer"]) expect(ids, unwanted).not.toContain(unwanted);
    expect(channelsOf("benchmark-parallel")).toEqual(expect.arrayContaining(["tasks-1", "results-1", "cancel-event-1", "skip-time-1", "token", "watch-worker-1"]));
  });

  it("the pool is sent case numbers, never formulas", () => {
    for (const id of ["benchmark-parallel", "full-picture"]) {
      const sent = byId(id).steps.flatMap((step) => step.move ?? []).filter((m) => /^tasks-/.test(m.on));
      expect(sent.length, id).toBeGreaterThan(0);
      for (const m of sent) expect(m.item, id).toMatch(/^case \d+$/);
    }
  });

  it("Skip goes to both workers without the relay and Stop two ways, with no line on the map for the second", () => {
    for (const id of ["benchmark-parallel", "full-picture"]) {
      const s = byId(id);
      const skip = s.steps.findIndex((step) => step.move?.some((m) => m.on === "skip-time-1"));
      expect(skip, id).toBeGreaterThan(0);
      // Skip is one shared number, which both workers see: no relay carries it, and never a cancel event.
      expect(s.steps[skip].light, id).not.toContain("job-mirror");
      expect(s.steps[skip].move?.some((m) => m.on === "skip-time"), id).toBe(true);
      expect(s.steps[skip].move?.some((m) => m.on === "skip-time-2"), id).toBe(true);
      expect(s.steps[skip].move?.some((m) => /^cancel-event/.test(m.on)), id).toBe(false);
      // The relay sets the pool's cancel event every 0.1 s; the main thread sets it too, every 0.2 s and when a worker fails.
      const stop = s.steps.filter((step) => step.move?.some((m) => m.on === "cancel-event-1") && /0\.1 s/.test(step.clock ?? "") && /0\.2 s/.test(step.clock ?? ""));
      expect(stop.length, id).toBe(1);
      expect(stop[0].where, id).toEqual(expect.arrayContaining(["sat_core/parallel.py:run_cases_in_pool"]));
      // "A worker fails" has no line of its own on the map: that fact is the wording, and "fail" is a plain word.
      expect(stop[0].what, id).toMatch(/fail/);
      // Both ways take part: the relay and the main thread light, and the event reaches both workers.
      expect(stop[0].light, id).toEqual(expect.arrayContaining(["job-mirror", "job-main"]));
      expect((stop[0].move ?? []).map((m) => m.on).sort(), id).toEqual(["cancel-event-1", "cancel-event-2"]);
      // No line was added for the main thread's own way: the only cancel lines are the flag and the
      // catalogue's cancel events, and the Stop step moves only along those events.
      expect(channelsOf(id).filter((c) => /cancel/.test(c)).sort(), id).toEqual(["cancel-event-1", "cancel-event-2", "cancel-flag"]);
      for (const m of stop[0].move ?? []) expect(m.on, id).toMatch(/^cancel-event-\d$/);
      for (const lit of stop[0].light ?? []) expect(["job-mirror", "job-main", "token", "cancel-event-1", "cancel-event-2"], id).toContain(lit);
    }
  });

  it("the full picture has two workers with one child each, says 'and so on', and has every level alive at once", () => {
    const s = byId("full-picture");
    const ids = idsOf("full-picture");
    for (const wanted of ["server", "job", "worker-1", "worker-2", "child-1", "child-2", "job-pool", "job-mirror"]) expect(ids, wanted).toContain(wanted);
    for (const unwanted of ["worker-3", "child-job", "job-writer", "browser"]) expect(ids, unwanted).not.toContain(unwanted);
    // The picture cannot show the workers it leaves out, so the text says so: the fact is the wording, in plain words.
    expect(s.steps.map((step) => step.what).join("\n")).toMatch(/and so on/);
    const together = s.steps.findIndex((_, i) => ["server", "job", "worker-1", "worker-2", "child-1", "child-2"].every((id) => computeState(s, i).alive.has(id)));
    expect(together).toBeGreaterThanOrEqual(0);
  });

  it("the full picture fits a 1366x768 window: its picture is zoomed to at least 0.55", () => {
    // The picture's pane is the window less the 360 px narration panel; the header and controls take about 180 px.
    const { parts } = scenarioGraph(byId("full-picture"));
    const boxes = parts.filter((p) => p.type !== "row");
    const width = Math.max(...boxes.map((p) => p.x + p.w)) - Math.min(...boxes.map((p) => p.x));
    const height = Math.max(...boxes.map((p) => p.y + p.h)) - Math.min(...boxes.map((p) => p.y));
    const zoom = Math.min((1366 - 360 - 48) / width, (768 - 180 - 48) / height);
    expect(zoom).toBeGreaterThanOrEqual(0.55);
  });
});

// Scenario 7 (docs/plans/done/process-visualiser.md, MUST 3): the server dies and the watchdogs end
// the job, then the pool workers, then each solver child; the next start marks the job interrupted.
describe("scenario 7, the server dies", () => {
  const s = SCENARIOS.find((x) => x.id === "server-dies")!;
  const firstLighting = (id: string) => s.steps.findIndex((step) => step.light?.includes(id as never));

  it("comes after the full picture, in the plan's order", () => {
    expect(s).toBeDefined();
    expect(SCENARIOS.findIndex((x) => x.id === "server-dies")).toBeGreaterThan(SCENARIOS.findIndex((x) => x.id === "full-picture"));
  });

  it("shows the order: job watchdog (1 s), pool worker watchdogs, solver child lifelines, then the next start", () => {
    const job = firstLighting("job-watchdog");
    const worker = firstLighting("w1-watchdog");
    const child = firstLighting("c1-lifeline");
    const restart = s.steps.findIndex((step) => [step.badge ?? []].flat().some((b) => b.text.includes("interrupted")));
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
// The plan's scenarios 8 and 9 (docs/plans/done/process-visualiser.md, MUST 3 and 4).
describe("the what-if scenarios", () => {
  const byId = (id: string) => SCENARIOS.find((s) => s.id === id)!;

  it("come last of the nine, no pipe threads before no lock", () => {
    expect(SCENARIOS).toHaveLength(9);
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

// Measure memory has no scenario of its own: the full picture tells it next to PyPy, because both send
// every run to a solver child (sat_core/benchmark.py:solver_child_for_memory).
describe("Measure memory in the full picture", () => {
  const s = SCENARIOS.find((x) => x.id === "full-picture")!;
  const where = s.steps.flatMap((step) => step.where);

  it("is the only reason besides PyPy that a benchmark has solver children", () => {
    // Step 1: the job sets the child setting for PyPy or for Measure memory, before the pool exists.
    expect(s.steps[0].where).toEqual(expect.arrayContaining(["sat_core/jobs.py:choose_solver_python", "sat_core/benchmark.py:solver_child_for_memory"]));
    // Which interpreter runs the children is in no step's data, so the text says it: the fact is the wording.
    expect(s.steps[0].what).toMatch(/PyPy/);
    expect(s.steps[0].what).toMatch(/Measure memory/);
    expect(s.steps[0].why?.text).toMatch(/CPython/);
    // The sequential benchmark on CPython draws no child.
    const sequential = scenarioGraph(SCENARIOS.find((x) => x.id === "benchmark-sequential")!).parts.map((p) => p.id);
    expect(sequential).not.toContain("child-job");
  });

  it("reads each run's memory in the run's own child, and says why", () => {
    expect(where).toEqual(expect.arrayContaining(["sat_core/solver_process.py:serve", "sat_core/memory.py:peak_memory_mb"]));
    // The reason is given where the child ends: a peak only grows, so only a process of one run has the run's own.
    expect(s.steps.some((step) => step.why?.link === "docs/guide/benchmarking.md#measuring-memory" && /peak/.test(step.why.text))).toBe(true);
    expect(s.questions.some((x) => /Measure memory/.test(x.a))).toBe(true);
  });
});
