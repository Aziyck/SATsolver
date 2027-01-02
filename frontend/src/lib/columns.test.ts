import { describe, expect, it } from "vitest";
import { MIN_COLUMN_WIDTH, gridTemplate, leastWidth, parseWidths, resized } from "./columns";

const COLUMNS = [
  { id: "index", track: "60px", width: 60 },
  { id: "case", track: "minmax(180px, 2fr)", width: 180 },
];

describe("gridTemplate", () => {
  it("uses the default tracks while no column was resized", () => {
    expect(gridTemplate(COLUMNS, {})).toBe("60px minmax(180px, 2fr)");
  });

  it("uses pixels for every column once one was resized", () => {
    expect(gridTemplate(COLUMNS, { case: 250 })).toBe("60px 250px");
  });
});

describe("leastWidth", () => {
  it("adds the fixed tracks and the smallest size of the flexible ones", () => {
    expect(leastWidth(COLUMNS)).toBe(240);
  });
});

describe("resized", () => {
  it("keeps the other columns at their measured widths", () => {
    expect(resized({ index: 60, case: 300 }, "case", 340)).toEqual({ index: 60, case: 340 });
  });

  it("never makes a column narrower than the minimum", () => {
    expect(resized({}, "case", 3).case).toBe(MIN_COLUMN_WIDTH);
  });
});

describe("parseWidths", () => {
  it("keeps finite numbers and drops everything else", () => {
    expect(parseWidths({ index: 70, case: "wide", solver: null, time: Infinity })).toEqual({ index: 70 });
    expect(parseWidths("corrupt")).toEqual({});
    expect(parseWidths([1, 2])).toEqual({});
  });
});
