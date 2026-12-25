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

  it("counts only the lines after the full log in a notice whose lines the full log has in part", () => {
    // #421: the notice at 420 stands for lines 380 to 420; only 401 to 420 are missing.
    const long = { first: 1, lines: Array.from({ length: 400 }, (_, i) => line(i + 1)) };
    const later = { ...numbered(480, "... 7 more log lines (open the full log to see them)"), synthetic: true };
    const live = [numbered(379), { ...numbered(420, "... 41 more log lines (open the full log to see them)"), synthetic: true }, numbered(421), later];
    expect(withFullLog(long, live).slice(399).map(([, text]) => text)).toEqual([
      "line 400",
      "... 20 more log lines (open the full log to see them)",
      "line 421",
      "... 7 more log lines (open the full log to see them)",
    ]);
  });

  it("puts a notice in a gap between the full log and the first live line", () => {
    // #822: the store keeps only the last lines, so it can start long after the full log ends.
    expect(withFullLog(full, [numbered(9), numbered(10)])).toEqual([
      ...full.lines,
      ["10:00:00", "... 3 more log lines (open the full log to see them)"],
      line(9),
      line(10),
    ]);
  });
});
