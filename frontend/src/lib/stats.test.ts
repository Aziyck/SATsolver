import { describe, expect, it } from "vitest";
import type { BenchmarkRow } from "../api/types";
import { statSpec } from "../test/catalog";
import { row } from "../test/rows";
import {
  aggregate,
  runNumbers,
  sortByNumber,
  type RepeatPlan,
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

  it("treats a parameter with a large seed as text, because a number axis would round it (#649)", () => {
    const seeds = [9007199254740991, "9007199254740993"].map((seed) => row({ params: { seed } }));
    expect(varyingParams(seeds)).toEqual([{ name: "seed", numeric: false, values: [9007199254740991, "9007199254740993"] }]);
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

  it("keeps the decimals of a setting, and only as many as the catalog says", () => {
    const stats = [statSpec({ key: "cb", label: "cb", chart: true, decimals: 2 }), statSpec({ key: "flips", label: "Flips", chart: true })];
    expect(formatMetric(stats, "cb", 14.7)).toBe("14.7");
    expect(formatMetric(stats, "cb", 20)).toBe("20");
    expect(formatMetric(stats, "cb", 6.2345)).toBe("6.23");
    expect(formatMetric(stats, "cb", null)).toBe("-");
    expect(formatMetric(stats, "flips", 1234.56)).toBe("1,235");
  });

  it("writes a time like the run time, and a run that did not simplify as -", () => {
    const stats = [statSpec({ key: "simplify_seconds", label: "Simplifying time", unit: "s", chart: true })];
    expect(formatMetric(stats, "simplify_seconds", 0.0123)).toBe("12.3 ms");
    expect(formatMetric(stats, "simplify_seconds", undefined)).toBe("-");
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

describe("runNumbers", () => {
  const single = { repeats: 2, problems: ["clique"] };
  const suite = { repeats: 2, problems: ["clique", "independent_set"] };
  const texts = (rows: BenchmarkRow[], plan?: RepeatPlan) => {
    const numbers = runNumbers(rows, new Map(plan ? [[undefined, plan]] : []));
    return rows.map((item) => numbers.get(item)!.text);
  };
  /** One row per case: [case label, repeat, problem]. */
  const cases = (...list: [string, number, string?][]) =>
    list.map(([case_label, repeat, problem = "clique"], case_index) => row({ index: case_index, case_index, case_label, repeat, problem, solver_seed: 7 }));
  const four = cases(["s=1", 1], ["s=1", 2], ["s=2", 1], ["s=2", 2]);
  const graphs = cases(["g1", 1, "clique"], ["g1", 1, "independent_set"], ["g1", 2, "clique"], ["g1", 2, "independent_set"], ["g2", 1, "clique"], ["g2", 2, "clique"]);

  it("gives every repeat of an instance the same first number, with or without the request", () => {
    expect(texts(four, single)).toEqual(["1.1", "1.2", "2.1", "2.2"]);
    expect(texts(four)).toEqual(["1.1", "1.2", "2.1", "2.2"]);
  });

  it("keeps the numbers when earlier cases or every repeat 2 are missing from a stopped benchmark", () => {
    expect(texts(four.slice(2), single)).toEqual(["2.1", "2.2"]);
    expect(texts([four[0], four[2]], single)).toEqual(["1.1", "2.1"]);
  });

  it("follows a graph suite, whose problems take turns within a repeat", () => {
    expect(texts(graphs, suite)).toEqual(["1.1", "2.1", "1.2", "2.2", "3.1", "3.2"]);
  });

  it("keeps the instances of a suite with a duplicated value apart", () => {
    const rows = cases(["k=3", 1], ["k=3", 1], ["k=3", 1, "independent_set"], ["k=3", 2], ["k=3", 2], ["k=3", 2, "independent_set"]);
    expect(texts(rows, suite)).toEqual(["1.1", "2.1", "3.1", "1.2", "2.2", "3.2"]);
  });

  it("shows the case number alone without repeats, also next to a benchmark with repeats", () => {
    const plain = [0, 4].map((index) => row({ index, case_index: index, benchmark_label: "J1" }));
    const repeated = four.slice(0, 2).map((item) => ({ ...item, benchmark_label: "J2" }));
    const rows = [...plain, ...repeated];
    const numbers = runNumbers(rows, new Map([["J1", { ...single, repeats: 1 }], ["J2", single]]));
    expect(rows.map((item) => numbers.get(item)!.text)).toEqual(["1", "5", "1.1", "1.2"]);
  });

  it("shows the case number alone for rows of the old repeat rule, whose repeats were other formulas", () => {
    const old = four.map(({ solver_seed: _seed, ...item }) => item);
    expect(texts(old, single)).toEqual(["1", "2", "3", "4"]);
  });

  it("says in words what the number means, with the case number of the log", () => {
    expect(runNumbers(four, new Map([[undefined, single]])).get(four[3])!.title).toBe("Instance 2, repeat 2 (case 4)");
  });

  it("sorts the repeats of an instance next to each other, and each case's solvers by row", () => {
    const rows = [...graphs, row({ ...graphs[0], index: 9 })];
    const numbers = runNumbers(rows, new Map([[undefined, suite]]));
    expect(sortByNumber(rows, numbers, false).map((item) => item.index)).toEqual([0, 9, 2, 1, 3, 4, 5]);
    expect(sortByNumber(rows, numbers, true).map((item) => item.index)).toEqual([5, 4, 3, 1, 2, 9, 0]);
  });
});
