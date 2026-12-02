import { describe, expect, it } from "vitest";
import { DISKS, PROCESSES } from "./catalogue";
import { computeState } from "./player";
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
