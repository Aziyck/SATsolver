import { describe, expect, it } from "vitest";
import type { LogLine } from "../api/types";
import { countLines, withLiveTail } from "./logLines";

function merged(full: LogLine[], after: LogLine | undefined, live: LogLine[]): string[] {
  return withLiveTail(full, countLines(full), after, live).map(([, text]) => text);
}

describe("withLiveTail", () => {
  const a: LogLine = ["10:00:00", "a"];
  const b: LogLine = ["10:00:01", "b"];
  const c: LogLine = ["10:00:02", "c"];

  it("appends the live lines after the marker", () => {
    expect(merged([a, b], a, [a, b, c])).toEqual(["a", "b", "c"]);
  });

  it("takes every live line when there was no marker", () => {
    expect(merged([a], undefined, [b])).toEqual(["a", "b"]);
  });

  it("takes every live line when the marker dropped out of the live list", () => {
    expect(merged([a, b], ["09:00:00", "gone"], [b, c])).toEqual(["a", "b", "c"]);
  });

  it("keeps a repeated line that is newer than its copy in the full log", () => {
    const tick: LogLine = ["10:00:03", "tick"];
    expect(merged([a, tick], a, [a, ["10:00:03", "tick"], ["10:00:03", "tick"]])).toEqual(["a", "tick", "tick"]);
  });

  it("keeps a new line equal to one shown before the marker", () => {
    const tick: LogLine = ["10:00:03", "tick"];
    expect(merged([a, tick], tick, [a, tick, ["10:00:03", "tick"]])).toEqual(["a", "tick", "tick"]);
  });

  it("returns the full log itself when nothing is new", () => {
    const full = [a, b];
    expect(withLiveTail(full, countLines(full), b, [a, b])).toBe(full);
  });
});
