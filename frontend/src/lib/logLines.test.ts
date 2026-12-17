import { describe, expect, it } from "vitest";
import type { LogLine, NumberedLine } from "../api/types";
import { withFullLog } from "./logLines";

const line = (n: number): LogLine => ["10:00:00", `line ${n}`];
const numbered = (n: number, text?: string): NumberedLine => ({ n, line: text ? ["10:00:00", text] : line(n) });

describe("withFullLog", () => {
  const full = { first: 3, lines: [line(3), line(4), line(5)] };

  it("returns the full log alone when no live line came later", () => {
    expect(withFullLog(full, [numbered(4), numbered(5)])).toEqual([line(3), line(4), line(5)]);
    expect(withFullLog(full, undefined)).toEqual([line(3), line(4), line(5)]);
  });

  it("adds the live lines numbered after the full log's last line, in order", () => {
    expect(withFullLog(full, [numbered(5), numbered(6), numbered(7)])).toEqual([line(3), line(4), line(5), line(6), line(7)]);
  });

  it("drops a held-back notice whose last line the full log already has", () => {
    // The notice carries the number of the last line it stands for: 5 is inside the full log.
    const notice = numbered(5, "(12 lines held back)");
    expect(withFullLog(full, [notice, numbered(6)])).toEqual([line(3), line(4), line(5), line(6)]);
  });
});
