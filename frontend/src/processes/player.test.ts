import { describe, expect, it } from "vitest";
import { addressOf, computeState, lastGoodStep, parseAddress, scenarioGraph, stepCss, StepError, type Scenario } from "./player";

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
