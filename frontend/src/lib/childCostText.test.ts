import { describe, expect, it } from "vitest";
import builder from "../pages/BenchmarkBuilder.tsx?raw";
import { SCENARIOS } from "../processes/scenarios";

// A solver child costs 0.05 s per run on Linux and 0.3 s on Windows
// (docs/guide/performance.md, "The solver child process"). UI text that
// gives one figure alone misleads a reader on the other system.

/** Every string inside a value, however deep. */
function strings(value: unknown): string[] {
  if (typeof value === "string") return [value];
  if (value && typeof value === "object") return Object.values(value).flatMap(strings);
  return [];
}

// A "0.05 s" that is the child's start-up cost, not a poll interval ("every 0.05 s", "0.05 s: lines poll").
const START_UP_FIGURE = /(?<!every |within )0\.05 s(?!: (?:lines poll|POLL_SECONDS))/g;

/** The text around each start-up figure in `text`, whitespace collapsed. */
function around(text: string): string[] {
  const flat = text.replace(/\s+/g, " ");
  return [...flat.matchAll(START_UP_FIGURE)].map((m) => flat.slice(Math.max(0, m.index - 150), m.index + 150));
}

const sources = [
  ["the Measure memory help in BenchmarkBuilder.tsx", [builder]],
  ["the scenarios of the processes page", strings(SCENARIOS)],
] as const;

describe("the solver child's start-up cost in UI text", () => {
  for (const [name, texts] of sources) {
    it(`names the operating system of each figure in ${name}`, () => {
      const claims = texts.flatMap(around);
      expect(claims.length).toBeGreaterThan(0);
      for (const claim of claims) {
        expect(claim, claim).toMatch(/Linux/);
        expect(claim, claim).toMatch(/Windows/);
        expect(claim, claim).toMatch(/0\.3 s/);
      }
    });
  }
});
