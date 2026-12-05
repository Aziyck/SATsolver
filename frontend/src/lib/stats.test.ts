import { describe, expect, it } from "vitest";
import type { BenchmarkRow } from "../api/types";
import { statSpec } from "../test/catalog";
import { row } from "../test/rows";
import {
  aggregate,
  CASE_X,
  chartMetrics,
  defaultAxes,
  filterRows,
  metricOption,
  formatMetric,
  metricValue,
  type RowFilter,
  seriesByX,
  sortRows,
  sortValue,
  statusShares,
  suspiciousRows,
  varyingParams,
} from "./stats";

describe("stats", () => {
  const rows = [
    row({ params: { ratio: 3, n: 20 }, elapsed: 1 }),
    row({ params: { ratio: 3, n: 20 }, elapsed: 3 }),
    row({ params: { ratio: 4, n: 20 }, elapsed: 5, status: "UNSAT" }),
    row({ params: { ratio: 4, n: 20 }, elapsed: 0, status: "SKIPPED" }),
    row({ params: { ratio: 4, n: 20 }, solver_label: "DPLL", elapsed: 9 }),
  ];

  it("aggregates", () => {
    expect(aggregate([3, 1, 2], "median")).toBe(2);
    expect(aggregate([1, 2, 3, 4], "median")).toBe(2.5);
    expect(aggregate([1, 3], "mean")).toBe(2);
    expect(aggregate([], "max")).toBeNull();
  });

  it("finds the parameters that vary", () => {
    expect(varyingParams(rows).map((item) => item.name)).toEqual(["ratio"]);
  });

  it("groups series by x and ignores unmeasured runs", () => {
    const data = seriesByX(rows, (item) => item.params.ratio, (item) => item.solver_label, "elapsed", "median");
    expect(data.series).toEqual(["CDCL", "DPLL"]);
    expect(data.xs).toEqual([3, 4]);
    expect(data.points.get("CDCL")!.map((point) => point.value)).toEqual([2, 5]);
    expect(data.points.get("DPLL")!.map((point) => point.value)).toEqual([null, 9]);
  });

  it("computes status shares and flags suspicious answers", () => {
    const shares = statusShares(rows, (item) => item.params.ratio);
    expect(shares[1]).toEqual({ x: 4, total: 3, counts: { UNSAT: 1, SKIPPED: 1, SAT: 1 } });
    const flagged = suspiciousRows([row({ expected: "SAT", status: "UNSAT" }), row({ verified: false }), row({})]);
    expect(flagged).toHaveLength(2);
  });

  it("offers time, then the catalog's chart statistics, as measures", () => {
    const stats = [statSpec({ key: "restarts", label: "Restarts" }), statSpec({ key: "stored_literals", label: "Stored literals", chart: true })];
    expect(chartMetrics(stats)).toEqual([
      { value: "elapsed", label: "Time" },
      { value: "stored_literals", label: "Stored literals" },
    ]);
    expect(metricValue(row({ stats: { stored_literals: 42 } }), "stored_literals")).toBe(42);
  });

  it("puts a statistic's unit in its measure label, so a chart title and the select say MiB", () => {
    const stats = [statSpec({ key: "peak_memory_mb", label: "Peak memory", unit: "MiB", chart: true })];
    expect(chartMetrics(stats)[1]).toEqual({ value: "peak_memory_mb", label: "Peak memory (MiB)" });
  });

  it("formats a measure with its unit, and a value that is not there as not measured, never 0", () => {
    const stats = [
      statSpec({ key: "peak_memory_mb", label: "Peak memory", unit: "MiB", chart: true }),
      statSpec({ key: "conflicts", label: "Conflicts", chart: true }),
    ];
    expect(formatMetric(stats, "peak_memory_mb", 21.34)).toBe("21.3 MiB");
    expect(formatMetric(stats, "conflicts", 12345.4)).toBe("12,345");
    expect(formatMetric(stats, "elapsed", 0.25)).toBe("250.0 ms");
    for (const metric of ["peak_memory_mb", "conflicts", "elapsed"]) {
      expect(formatMetric(stats, metric, undefined)).toBe(metric === "peak_memory_mb" ? "not measured" : "-");
    }
    expect(formatMetric(stats, "peak_memory_mb", null)).toBe("not measured");
    expect(formatMetric(stats, "peak_memory_mb", 0)).toBe("0.0 MiB");
  });

  it("labels a measure the catalog no longer charts", () => {
    expect(metricOption([], "peak_memory")).toEqual({ value: "peak_memory", label: "Peak memory" });
  });
});

/** Rows whose parameters take the given values, one row per value of the first and second list. */
function sweep(first: [string, unknown[]], second?: [string, unknown[]]): BenchmarkRow[] {
  const rows: BenchmarkRow[] = [];
  for (const a of first[1]) {
    for (const b of second ? second[1] : [undefined]) {
      rows.push(row({ params: { [first[0]]: a, ...(second ? { [second[0]]: b } : {}) } }));
    }
  }
  return rows;
}

describe("default chart axes", () => {
  it("uses the case as the axis when no parameter varies", () => {
    expect(defaultAxes(varyingParams(sweep(["ratio", [4]])))).toEqual({ x: CASE_X, facet: null });
  });

  it("uses the one swept parameter as the axis and splits nothing", () => {
    expect(defaultAxes(varyingParams(sweep(["ratio", [3, 4, 5]])))).toEqual({ x: "ratio", facet: null });
  });

  it("prefers the first known axis name and splits by the other parameter", () => {
    const varying = varyingParams(sweep(["nodes", [10, 20]], ["ratio", [3, 4]]));
    expect(defaultAxes(varying)).toEqual({ x: "ratio", facet: "nodes" });
  });

  it("splits by problem when the problem varies", () => {
    const varying = varyingParams(sweep(["ratio", [3, 4]], ["problem", ["random_3sat", "clique"]]));
    expect(defaultAxes(varying)).toEqual({ x: "ratio", facet: "problem" });
  });

  it("has no split when only the problem varies", () => {
    expect(defaultAxes(varyingParams(sweep(["problem", ["random_3sat", "clique"]])))).toEqual({ x: "problem", facet: null });
  });

  it("falls back to a text parameter as the axis", () => {
    expect(defaultAxes(varyingParams(sweep(["mode", ["random", "planted"]])))).toEqual({ x: "mode", facet: null });
  });

  it("never splits by the seed or by a parameter with more than six values", () => {
    expect(defaultAxes(varyingParams(sweep(["ratio", [3, 4]], ["seed", [1, 2]])))).toEqual({ x: "ratio", facet: null });
    expect(defaultAxes(varyingParams(sweep(["ratio", [3, 4]], ["colors", [1, 2, 3, 4, 5, 6, 7]])))).toEqual({ x: "ratio", facet: null });
  });
});

describe("sorting runs", () => {
  const rows = [
    row({ index: 0, case_label: "n=10", elapsed: 5, stats: { conflicts: 30 } }),
    row({ index: 1, case_label: "n=2", elapsed: 1, stats: {} }),
    row({ index: 2, case_label: "n=100", elapsed: 3, stats: { conflicts: 7 } }),
  ];
  const order = (key: string, desc: boolean) => sortRows(rows, key, desc).map((item) => item.index);

  it("sorts by a built-in column, in both directions", () => {
    expect(order("elapsed", false)).toEqual([1, 2, 0]);
    expect(order("elapsed", true)).toEqual([0, 2, 1]);
    expect(order("index", true)).toEqual([2, 1, 0]);
  });

  it("sorts text with the numbers in it as numbers", () => {
    expect(order("case_label", false)).toEqual([1, 0, 2]);
  });

  it("sorts by a statistic and puts a run that lacks it last, whichever way", () => {
    expect(sortValue(rows[1], "conflicts")).toBeNull();
    expect(order("conflicts", false)).toEqual([2, 0, 1]);
    expect(order("conflicts", true)).toEqual([0, 2, 1]);
  });

  it("does not change the list it is given", () => {
    const before = rows.map((item) => item.index);
    sortRows(rows, "elapsed", true);
    expect(rows.map((item) => item.index)).toEqual(before);
  });
});

describe("filtering runs", () => {
  const rows = [
    row({ index: 0, case_label: "n=10 ratio=3", status: "SAT", solver_label: "CDCL" }),
    row({ index: 1, case_label: "n=10 ratio=5", status: "UNSAT", solver_label: "DPLL" }),
    row({ index: 2, case_label: "N=20 ratio=3", status: "TIMEOUT", solver_label: "CDCL" }),
    row({ index: 3, case_label: "n=20 ratio=5", status: "SAT", solver_label: "DPLL", verified: false }),
  ];
  const none: RowFilter = { statuses: [], solvers: [], query: "", onlySuspicious: false };
  const kept = (filter: Partial<RowFilter>) => filterRows(rows, { ...none, ...filter }).map((item) => item.index);

  it("keeps every run when no filter is set", () => {
    expect(kept({})).toEqual([0, 1, 2, 3]);
  });

  it("filters by status, by solver and by the text of the case, ignoring case", () => {
    expect(kept({ statuses: ["SAT", "TIMEOUT"] })).toEqual([0, 2, 3]);
    expect(kept({ solvers: ["DPLL"] })).toEqual([1, 3]);
    expect(kept({ query: "n=20" })).toEqual([2, 3]);
  });

  it("keeps only suspicious runs on request", () => {
    expect(kept({ onlySuspicious: true })).toEqual([3]);
  });

  it("combines the filters", () => {
    expect(kept({ statuses: ["SAT"], solvers: ["DPLL"], query: "ratio=5" })).toEqual([3]);
    expect(kept({ statuses: ["UNSAT"], onlySuspicious: true })).toEqual([]);
  });
});
