import { describe, expect, it } from "vitest";
import { formatEdges, parseEdges, toggleEdge } from "./edges";

describe("edges", () => {
  it("parses, dedupes and toggles", () => {
    const { edges, errors } = parseEdges("2-1, 1-2\n3 4, 5-5, x");
    expect(edges).toEqual([
      [1, 2],
      [3, 4],
    ]);
    expect(errors).toHaveLength(2);
    expect(formatEdges(toggleEdge(edges, 4, 3))).toBe("1-2");
    expect(formatEdges(toggleEdge(edges, 2, 5))).toBe("1-2, 2-5, 3-4");
  });
});
