import { describe, expect, it } from "vitest";
import { addressOf, baseScenarios, computeState, lastGoodStep, newParts, parseAddress, scenarioGraph, stepCss, StepError, switchVariant, variantPair, type Scenario } from "./player";
import { SCENARIOS } from "./scenarios";

const scenario: Scenario = {
  id: "tiny",
  title: "A tiny scenario",
  parts: ["browser", "page", "server", "event-loop", "lock", "job", "job-main", "job-feeder", "reader", "db"],
  layout: { browser: [0, 0], server: [400, 0], job: [800, 0], db: [400, 400] },
  start: ["browser", "page", "server", "event-loop", "http"],
  steps: [
    { what: "Ask.", where: ["sat_web/api.py:create_job"], light: ["page", "http"], move: [{ on: "http", item: "POST" }] },
    { what: "Start.", where: ["sat_web/manager.py:JobManager._start"], spawn: ["job", "job-main", "event-queue", "reader", "job-feeder"], lock: { holder: "event-loop", waiting: ["reader"] } },
    { what: "Send.", where: ["sat_core/jobs.py:execute_job"], fill: { "event-queue": 0.5 }, badge: { on: "job", text: "SAT" } },
    { what: "End.", where: ["sat_core/jobs.py:execute_job"], fade: ["job", "job-main"], fill: { "event-queue": 0 } },
  ],
  questions: [{ q: "Why?", a: "Because." }],
};

describe("a scenario's picture", () => {
  const { parts, channels } = scenarioGraph(scenario);

  it("draws only the parts it lists, at the places it gives", () => {
    expect(parts.map((p) => p.id).sort()).toEqual([...scenario.parts].sort());
    expect(parts.find((p) => p.id === "server")).toMatchObject({ x: 400, y: 0 });
  });

  it("draws a channel only when both its ends are drawn", () => {
    const ids = channels.map((c) => c.id);
    expect(ids).toContain("http");
    expect(ids).toContain("event-queue");
    expect(ids).toContain("db-save");
    expect(ids).not.toContain("websocket"); // live is not drawn
    expect(ids).not.toContain("terminate"); // the Stop timer is not drawn
  });
});

describe("the boxes new at a step", () => {
  it("lists a box on the first step that lights or spawns it, and never a channel", () => {
    expect(newParts(scenario, 0)).toEqual(["page"]);
    expect(newParts(scenario, 1)).toEqual(["job", "job-main", "reader", "job-feeder"]);
    expect(newParts(scenario, 2)).toEqual([]);
  });

  it("does not list a box again, nor one that is only on the picture", () => {
    const again: Scenario = { ...scenario, steps: [...scenario.steps, { what: "Again.", where: [], light: ["page", "job-main", "db"] }] };
    expect(newParts(again, 4)).toEqual(["db"]);
    // On the picture from the start (or holding the lock) is not taking part yet.
    const all = again.steps.flatMap((_, i) => newParts(again, i));
    expect(all).not.toContain("server");
    expect(all).not.toContain("event-loop");
  });

  it("counts what a what-if step does to the copy without", () => {
    const twin: Scenario = {
      ...scenario,
      twin: { built: "As built", without: "Without", explanation: "x", arrange: "stack" },
      steps: [
        { what: "One.", where: [], light: ["page"], without: { light: ["db"] } },
        { what: "Two.", where: [], light: ["db"] },
      ],
    };
    expect(newParts(twin, 0)).toEqual(["page", "db"]);
    expect(newParts(twin, 1)).toEqual([]);
  });

  it("lists every box of every scenario at most once", () => {
    for (const s of SCENARIOS) {
      const all = s.steps.flatMap((_, i) => newParts(s, i));
      expect(new Set(all).size, s.id).toBe(all.length);
    }
  });
});

describe("replaying the steps", () => {
  it("keeps what was spawned and drops what faded; lights, moves and the lock last one step", () => {
    const two = computeState(scenario, 1);
    expect(two.alive.has("job-main")).toBe(true);
    expect(two.lock).toEqual({ holder: "event-loop", waiting: ["reader"] });
    expect(two.lit.size).toBe(0);
    expect(two.moves).toEqual([]);
    const four = computeState(scenario, 3);
    expect(four.alive.has("job")).toBe(false);
    expect(four.alive.has("reader")).toBe(true);
    expect(four.lock).toBeNull();
    expect(four.fill.get("event-queue")).toBe(0);
    expect(four.badges.get("job")).toBe("SAT");
  });

  it("names the scenario and the step of a part it does not draw, or does not know", () => {
    const bad = (step: object) => ({ ...scenario, steps: [scenario.steps[0], { what: "x", where: [], ...step }] }) as Scenario;
    expect(() => computeState(bad({ light: ["live"] }), 1)).toThrow('Scenario "tiny", step 2: "live" in light is not drawn in this scenario');
    expect(() => computeState(bad({ light: ["nope"] }), 1)).toThrow('Scenario "tiny", step 2: "nope" in light is not a part of the map');
    expect(() => computeState(bad({ fill: { http: 0.5 } }), 1)).toThrow("has no fill level");
    expect(() => computeState(bad({ fill: { "event-queue": 2 } }), 1)).toThrow("from 0 to 1");
    expect(() => computeState(bad({ move: [{ on: "page", item: "x" }] }), 1)).toThrow("is not a channel");
    expect(() => computeState(bad({ what: "" }), 1)).toThrow('missing "what"');
    expect(computeState(scenario, 0)).toBeTruthy();
    expect(() => computeState(scenario, 0)).not.toThrow(StepError);
  });
});

describe("the last good step", () => {
  const broken = { ...scenario, steps: scenario.steps.map((s, i) => (i === 2 ? { ...s, light: ["live" as const] } : s)) };

  it("is the step itself when it plays", () => {
    expect(lastGoodStep(scenario, 3)).toEqual({ good: 3, error: null });
  });

  it("is the step before the first bad one, for the bad step and every later one", () => {
    for (const asked of [2, 3]) {
      const { good, error } = lastGoodStep(broken, asked);
      expect(good).toBe(1);
      expect(error).toContain('Scenario "tiny", step 3');
    }
    expect(lastGoodStep(broken, 1).error).toBeNull();
  });

  it("is none when even the start is bad", () => {
    expect(lastGoodStep({ ...scenario, start: ["live"] }, 0).good).toBe(-1);
  });
});

describe("the style sheet of a step", () => {
  it("hides what is drawn but not alive, and shows lights, fill levels and the lock", () => {
    const { parts, channels } = scenarioGraph(scenario);
    const css = stepCss(computeState(scenario, 1), parts, channels);
    expect(css).toContain('.react-flow__node[data-id="db"]'); // drawn, never spawned: hidden
    expect(css).toMatch(/\.react-flow__node\[data-id="db"\][^{]*\{[^}]*opacity: 0/);
    expect(css).toContain('.react-flow__node[data-id="event-loop"] > div { outline');
    expect(css).toContain('.react-flow__node[data-id="reader"] > div { outline: 2px dashed');
    const three = stepCss(computeState(scenario, 2), parts, channels);
    expect(three).toContain('.react-flow__edge[data-id="event-queue"] .channel-fill { stroke-dasharray: 50 100; }');
    expect(three).not.toMatch(/data-id="job-main"\][^{]*\{[^}]*opacity: 0/);
  });

  it("hides a bundle's one chip with its first pipe only", () => {
    const pypy: Scenario = {
      ...scenario,
      parts: ["job", "job-main", "job-writer", "job-reader-out", "child-job", "cj-main"],
      layout: { job: [0, 0], "child-job": [500, 0] },
      start: ["job", "job-main", "job-writer", "job-reader-out", "child-job", "cj-main", "pipe-stdout-job"],
      steps: [{ what: "x", where: [] }],
    };
    const { parts, channels } = scenarioGraph(pypy);
    const css = stepCss(computeState(pypy, 0), parts, channels);
    expect(css).toContain('.channel-label[data-edge="pipe-stdin-job"]');
    expect(css).toContain('.channel-label[data-bundle="std-job"]'); // stdin, the lead, is not alive
    const lead = { ...pypy, start: [...pypy.start.filter((id) => id !== "pipe-stdout-job"), "pipe-stdin-job" as const] };
    expect(stepCss(computeState(lead, 0), parts, channels)).not.toContain('data-bundle="std-job"');
  });
});

describe("the address", () => {
  const scenarios = [scenario];

  it("opens the map by default and on #/map", () => {
    expect(parseAddress("", scenarios)).toEqual({ view: "map" });
    expect(parseAddress("#/map", scenarios)).toEqual({ view: "map" });
  });

  it("opens a scenario at a step, counted from 1", () => {
    expect(parseAddress("#/tiny/3", scenarios)).toEqual({ view: "scenario", index: 0, step: 2 });
    expect(parseAddress("#/tiny", scenarios)).toEqual({ view: "scenario", index: 0, step: 0 });
  });

  it("opens the map for an unknown scenario, and step 1 for a step past the end, and says so", () => {
    expect(parseAddress("#/nowhere/2", scenarios)).toMatchObject({ view: "map", notice: expect.stringContaining("not found") });
    expect(parseAddress("#/%", scenarios)).toMatchObject({ view: "map", notice: expect.stringContaining("not found") });
    expect(parseAddress("#/tiny/99", scenarios)).toMatchObject({ view: "scenario", step: 0, notice: expect.stringContaining("has 4 steps") });
    expect(parseAddress("#/tiny/0", scenarios)).toMatchObject({ step: 0, notice: expect.any(String) });
  });

  it("writes the address back", () => {
    expect(addressOf({ view: "map" }, scenarios)).toBe("#/map");
    expect(addressOf({ view: "scenario", index: 0, step: 2 }, scenarios)).toBe("#/tiny/3");
  });
});

// A what-if scenario draws its card twice: as built, and without something. The plain keys of a
// step are the as-built copy's; `without` holds the other copy's own effects for the same step.
describe("a what-if scenario (twin)", () => {
  const twin: Scenario = {
    id: "twin",
    title: "A twin",
    parts: ["job", "job-main", "job-writer", "child-job", "cj-main"],
    layout: { job: [0, 0], "child-job": [500, 0] },
    start: ["job", "job-main", "child-job", "cj-main"],
    twin: {
      built: "As built",
      without: "Without the writer",
      withoutParts: ["job", "job-main", "child-job", "cj-main"],
      rewire: { "pipe-stdin-job": { from: ["job-main", "r"] } },
      explanation: "Both wait.",
      arrange: "stack",
    },
    steps: [
      { what: "Start.", where: ["sat_core/solver_process.py:run_in_child"], spawn: ["job-writer", "pipe-stdin-job"], without: { spawn: ["pipe-stdin-job"] } },
      { what: "Fill.", where: ["sat_core/solver_process.py:run_in_child"], fill: { "pipe-stdin-job": 0.5 }, without: { fill: { "pipe-stdin-job": 1 }, badge: { on: "job", text: "stuck", fail: true } } },
    ],
    questions: [{ q: "Why?", a: "Because." }],
  };

  it("replays each copy with its own effects", () => {
    const state = computeState(twin, 1);
    expect(state.fill.get("pipe-stdin-job")).toBe(0.5);
    expect(state.alive.has("job-writer")).toBe(true);
    expect(state.badges.size).toBe(0);
    expect(state.without?.fill.get("pipe-stdin-job")).toBe(1);
    expect(state.without?.alive.has("job-writer")).toBe(false);
    expect(state.without?.badges.get("job")).toBe("stuck");
    expect(state.without?.fails.has("job")).toBe(true);
    expect(state.fails.size).toBe(0);
  });

  it("has no second copy in a scenario that is not a twin", () => {
    expect(computeState(scenario, 1).without).toBeUndefined();
  });

  it("draws the broken copy with its own parts and its channels rewired", () => {
    const built = scenarioGraph(twin, "built");
    const broken = scenarioGraph(twin, "without");
    expect(built.parts.map((p) => p.id)).toContain("job-writer");
    expect(broken.parts.map((p) => p.id)).not.toContain("job-writer");
    expect(built.channels.find((c) => c.id === "pipe-stdin-job")?.from[0]).toBe("job-writer");
    expect(broken.channels.find((c) => c.id === "pipe-stdin-job")?.from).toEqual(["job-main", "r"]);
  });

  it("names the step and the copy when a step names a part that copy does not draw", () => {
    const bad = (without: object) => ({ ...twin, steps: [twin.steps[0], { what: "x", where: [], without }] }) as Scenario;
    expect(() => computeState(bad({ light: ["job-writer"] }), 1)).toThrow('Scenario "twin", step 2: "job-writer" in light is not drawn in the copy without');
    // The as-built copy may name it.
    expect(() => computeState({ ...twin, steps: [twin.steps[0], { what: "x", where: [], light: ["job-writer"] }] }, 1)).not.toThrow();
  });

  it("refuses a rewire that ends on a part the broken copy does not draw", () => {
    const bad = { ...twin, twin: { ...twin.twin!, rewire: { "pipe-stdin-job": { from: ["job-writer", "r"] } } } } as Scenario;
    expect(() => computeState(bad, 0)).toThrow('Scenario "twin", step 0: rewire of "pipe-stdin-job" names "job-writer"');
  });

  it("refuses a without key in a scenario that has no twin", () => {
    const bad = { ...scenario, steps: [{ what: "x", where: [], without: { light: ["page"] } }] } as Scenario;
    expect(() => computeState(bad, 0)).toThrow("has no twin");
  });

  it("checks the broken copy too when asking for the last good step", () => {
    const bad = { ...twin, steps: [twin.steps[0], { what: "x", where: [], without: { light: ["job-writer"] } }] } as Scenario;
    expect(lastGoodStep(bad, 1).good).toBe(0);
  });

  it("scopes a style sheet to one copy, so two copies of a part do not share rules", () => {
    const { parts, channels } = scenarioGraph(twin, "without");
    const css = stepCss(computeState(twin, 1).without!, parts, channels, ".picture-b");
    expect(css).toContain('.picture-b .react-flow__edge[data-id="spawn-child-job"]');
    for (const rule of css.split("\n")) for (const selector of rule.split("{")[0].split(",")) expect(selector.trim().startsWith(".picture-b ")).toBe(true);
  });
});

// A variant is a scenario of its own (own id, own steps) that a toggle on its base reaches (VIS-6).
describe("variants", () => {
  const variant: Scenario = { ...scenario, id: "tiny-memory", title: "A tiny scenario, with memory", variant: { of: "tiny", label: "Measure memory" }, steps: [...scenario.steps, { what: "More.", where: ["sat_core/jobs.py:execute_job"] }] };
  const other: Scenario = { ...scenario, id: "other", title: "Another" };
  const all = [scenario, other, variant];

  it("the picker lists the scenarios that are not variants", () => {
    expect(baseScenarios(all).map((s) => s.id)).toEqual(["tiny", "other"]);
  });

  it("pairs a scenario with its variant from either side, and a scenario without one with none", () => {
    expect(variantPair(all, scenario)).toEqual({ base: scenario, variant });
    expect(variantPair(all, variant)).toEqual({ base: scenario, variant });
    expect(variantPair(all, other)).toEqual({ base: other, variant: null });
  });

  it("an address names a variant by its own id", () => {
    expect(parseAddress("#/tiny-memory/5", all)).toEqual({ view: "scenario", index: 2, step: 4 });
    expect(addressOf({ view: "scenario", index: 2, step: 4 }, all)).toBe("#/tiny-memory/5");
    // The base has four steps and the variant five: a step the base lacks is not found there.
    expect(parseAddress("#/tiny/5", all)).toMatchObject({ step: 0, notice: expect.any(String) });
  });

  it("switching goes to the other scenario of the pair at the same step, or at its last one when it has fewer", () => {
    expect(switchVariant(all, scenario, 2)).toEqual({ view: "scenario", index: 2, step: 2 });
    expect(switchVariant(all, variant, 2)).toEqual({ view: "scenario", index: 0, step: 2 });
    expect(switchVariant(all, variant, 4)).toEqual({ view: "scenario", index: 0, step: 3 });
  });

  it("switching uses the variant's align to stay at the same moment", () => {
    // Variant steps 2 to 4 (0-based 1..3) all belong to base step 2 (0-based 1); the variant has two more steps than the base.
    const aligned: Scenario = { ...variant, variant: { of: "tiny", label: "Measure memory", align: [0, 1, 1, 1, 2, 3] }, steps: [...variant.steps, { what: "Again.", where: ["sat_core/jobs.py:execute_job"] }] };
    const list = [scenario, other, aligned];
    expect(switchVariant(list, scenario, 1)).toEqual({ view: "scenario", index: 2, step: 1 });
    expect(switchVariant(list, scenario, 3)).toEqual({ view: "scenario", index: 2, step: 5 });
    expect(switchVariant(list, aligned, 3)).toEqual({ view: "scenario", index: 0, step: 1 });
    expect(switchVariant(list, aligned, 5)).toEqual({ view: "scenario", index: 0, step: 3 });
  });

  it("switching a scenario with no variant stays where it is", () => {
    expect(switchVariant(all, other, 1)).toEqual({ view: "scenario", index: 1, step: 1 });
  });
});
