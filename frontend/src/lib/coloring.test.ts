import { describe, expect, it } from "vitest";
import { pieSlices, severalColorsText } from "./coloring";

describe("coloring", () => {
  it("gives equal slices in the order of the colors, which repeat after the eighth", () => {
    expect(pieSlices([2, 10], ["a", "b", "c", "d", "e", "f", "g", "h"])).toEqual({ slice1: "b", slice2: "b", sliceSize: 50 });
  });

  it("draws at most the 16 slices that Cytoscape has", () => {
    const slices = pieSlices(Array.from({ length: 20 }, (_, index) => index + 1), ["a"]);
    expect(slices.slice16).toBe("a");
    expect(slices).not.toHaveProperty("slice17");
    expect(slices.sliceSize).toBe(100 / 16);
  });

  it("lists the nodes in order and shortens a list of more than 20", () => {
    expect(severalColorsText({ "12": [2, 4], "7": [1, 3] })).toMatch(/: 7 \(1, 3\), 12 \(2, 4\)\.$/);
    const many = (count: number) => severalColorsText(Object.fromEntries(Array.from({ length: count }, (_, index) => [index + 1, [1, 2]])));
    expect(many(20)).toMatch(/, 20 \(1, 2\)\.$/);
    expect(many(22)).toMatch(/, 20 \(1, 2\) and 2 more\.$/);
  });

  it("shortens the colors of a node after 8, and says when a pie leaves colors out", () => {
    const text = (count: number) => severalColorsText({ "1": Array.from({ length: count }, (_, index) => index + 1) });
    expect(text(8)).toMatch(/ 1 \(1, 2, 3, 4, 5, 6, 7, 8\)\.$/);
    expect(text(16)).toMatch(/ 1 \(1, 2, 3, 4, 5, 6, 7, 8 and 8 more\)\.$/);
    expect(text(17)).toMatch(/ 8 and 9 more\)\. A pie shows at most 16 colors\.$/);
  });
});
