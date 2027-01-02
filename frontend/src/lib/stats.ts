import type { BenchmarkRequest, BenchmarkRow, StatSpec } from "../api/types";
import { formatCount, formatSeconds, statLabel } from "./format";

export type Aggregate = "median" | "mean" | "min" | "max";
/** `"elapsed"` or the key of a statistic in the catalog. */
export type Metric = string;

/** Every row has a time, so it is a measure of its own: it is not a statistic a solver reports. */
export const TIME_METRIC: Metric = "elapsed";

export interface MetricOption {
  value: Metric;
  label: string;
}

/** The measures the charts offer: time, then each statistic the catalog marks `chart`, in catalog order. */
export function chartMetrics(stats: readonly StatSpec[]): MetricOption[] {
  return [
    { value: TIME_METRIC, label: "Time" },
    ...stats.filter((spec) => spec.chart).map((spec) => ({ value: spec.key, label: spec.unit ? `${spec.label} (${spec.unit})` : spec.label })),
  ];
}

/** What a cell, a tooltip or an axis shows for a measurement taken outside the solver (it has a unit) that a run lacks: never taken, which is not 0. */
export const NOT_MEASURED = "not measured";

/** A measure's value as text: seconds for time, the catalog's unit for a statistic that has one, else a number with the catalog's decimals (a count has none). */
export function formatMetric(stats: readonly StatSpec[], metric: Metric, value: number | null | undefined): string {
  const spec = stats.find((item) => item.key === metric);
  const unit = spec?.unit;
  // A statistic with no unit is one the solver counts; a solver that does not have it shows "-", not "not measured".
  // Nor is a missing time: the run did not simplify.
  if (value === null || value === undefined) return unit && unit !== "s" ? NOT_MEASURED : "-";
  if (metric === TIME_METRIC || unit === "s") return formatSeconds(value);
  return unit ? `${value.toFixed(1)} ${unit}` : formatCount(Number(value.toFixed(spec?.decimals ?? 0)));
}

/** The option for one measure, also for a key the catalog no longer charts. */
export function metricOption(stats: readonly StatSpec[], metric: Metric): MetricOption {
  return chartMetrics(stats).find((option) => option.value === metric) ?? { value: metric, label: statLabel(metric, stats) };
}

/** Statuses that produced a measurement (skipped, cancelled and failed runs did not). */
export const MEASURED = new Set(["SAT", "UNSAT", "UNKNOWN", "TIMEOUT"]);

export function metricValue(row: BenchmarkRow, metric: Metric): number | null {
  if (!MEASURED.has(row.status)) return null;
  if (metric === TIME_METRIC) return row.elapsed;
  const value = row.stats[metric];
  return typeof value === "number" ? value : null;
}

export function aggregate(values: number[], how: Aggregate): number | null {
  if (!values.length) return null;
  const sorted = [...values].sort((a, b) => a - b);
  switch (how) {
    case "min":
      return sorted[0];
    case "max":
      return sorted[sorted.length - 1];
    case "mean":
      return sorted.reduce((sum, value) => sum + value, 0) / sorted.length;
    case "median": {
      const middle = Math.floor(sorted.length / 2);
      return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
    }
  }
}

export interface VaryingParam {
  name: string;
  numeric: boolean;
  values: unknown[];
}

/** Parameters whose value differs between rows (candidates for chart axes). */
export function varyingParams(rows: BenchmarkRow[]): VaryingParam[] {
  const seen = new Map<string, Map<string, unknown>>();
  for (const row of rows) {
    for (const [name, value] of Object.entries(row.params)) {
      if (value !== null && typeof value === "object") continue;
      const values = seen.get(name) ?? new Map<string, unknown>();
      values.set(JSON.stringify(value), value);
      seen.set(name, values);
    }
  }
  const result: VaryingParam[] = [];
  for (const [name, values] of seen) {
    const list = [...values.values()];
    if (list.length > 1) {
      result.push({ name, numeric: list.every((value) => typeof value === "number"), values: list });
    }
  }
  return result;
}

/** The x axis value that stands for "one group per case" rather than for a parameter. */
export const CASE_X = "__case";

/** Parameters worth putting on the x axis before any other, in this order. */
const PREFERRED_X = ["ratio", "probability", "average_degree", "edge_count", "givens", "variables", "nodes", "size", "target", "colors", "sat_percent"];

/** The most useful axes for rows that differ in the given parameters: x is a number if there is one, and the facet splits the charts by another parameter. */
export function defaultAxes(varying: readonly VaryingParam[]): { x: string; facet: string | null } {
  const numeric = varying.filter((item) => item.numeric);
  const x = PREFERRED_X.find((name) => numeric.some((item) => item.name === name)) ?? numeric[0]?.name ?? varying[0]?.name ?? CASE_X;
  const facet =
    varying.find((item) => item.name === "problem")?.name ??
    varying.find((item) => item.name !== x && item.name !== "seed" && item.values.length <= 6)?.name ??
    null;
  return { x, facet: facet === x ? null : facet };
}

export function sortValues(values: unknown[]): unknown[] {
  return [...values].sort((a, b) =>
    typeof a === "number" && typeof b === "number" ? a - b : String(a).localeCompare(String(b), undefined, { numeric: true }),
  );
}

export interface SeriesPoint {
  x: unknown;
  value: number | null;
  count: number;
}

/** Group rows by series key and x value, and aggregate the metric. */
export function seriesByX(
  rows: BenchmarkRow[],
  xOf: (row: BenchmarkRow) => unknown,
  seriesOf: (row: BenchmarkRow) => string,
  metric: Metric,
  how: Aggregate,
): { series: string[]; xs: unknown[]; points: Map<string, SeriesPoint[]> } {
  const series: string[] = [];
  const xsMap = new Map<string, unknown>();
  const buckets = new Map<string, Map<string, number[]>>();
  for (const row of rows) {
    const key = seriesOf(row);
    if (!series.includes(key)) series.push(key);
    const x = xOf(row);
    const xKey = JSON.stringify(x);
    xsMap.set(xKey, x);
    const value = metricValue(row, metric);
    const byX = buckets.get(key) ?? new Map<string, number[]>();
    const values = byX.get(xKey) ?? [];
    if (value !== null) values.push(value);
    byX.set(xKey, values);
    buckets.set(key, byX);
  }
  const xs = sortValues([...xsMap.values()]);
  const points = new Map<string, SeriesPoint[]>();
  for (const key of series) {
    const byX = buckets.get(key) ?? new Map<string, number[]>();
    points.set(
      key,
      xs.map((x) => {
        const values = byX.get(JSON.stringify(x)) ?? [];
        return { x, value: aggregate(values, how), count: values.length };
      }),
    );
  }
  return { series, xs, points };
}

/** Share of each status per x value (for one solver or all). */
export function statusShares(rows: BenchmarkRow[], xOf: (row: BenchmarkRow) => unknown) {
  const xsMap = new Map<string, unknown>();
  const counts = new Map<string, Map<string, number>>();
  for (const row of rows) {
    const x = xOf(row);
    const key = JSON.stringify(x);
    xsMap.set(key, x);
    const byStatus = counts.get(key) ?? new Map<string, number>();
    byStatus.set(row.status, (byStatus.get(row.status) ?? 0) + 1);
    counts.set(key, byStatus);
  }
  const xs = sortValues([...xsMap.values()]);
  return xs.map((x) => {
    const byStatus = counts.get(JSON.stringify(x)) ?? new Map<string, number>();
    const total = [...byStatus.values()].reduce((sum, count) => sum + count, 0);
    return { x, total, counts: Object.fromEntries(byStatus) as Record<string, number> };
  });
}

export function statusCounts(rows: BenchmarkRow[]): Record<string, number> {
  const counts: Record<string, number> = {};
  for (const row of rows) counts[row.status] = (counts[row.status] ?? 0) + 1;
  return counts;
}

/** A run whose answer contradicts a generator guarantee, or whose model failed verification. */
export function isSuspicious(row: BenchmarkRow): boolean {
  return row.verified === false || (row.expected !== null && (row.status === "SAT" || row.status === "UNSAT") && row.status !== row.expected);
}

export function suspiciousRows(rows: BenchmarkRow[]): BenchmarkRow[] {
  return rows.filter(isSuspicious);
}

const BUILT_IN_SORT_KEYS = ["index", "case_label", "solver_label", "status", "elapsed"] as const;
type BuiltInSortKey = (typeof BUILT_IN_SORT_KEYS)[number];
/** A built-in column, or the key of a statistic the catalog marks `chart`. */
export type SortKey = BuiltInSortKey | (string & {});

function isBuiltInSortKey(key: string): key is BuiltInSortKey {
  return (BUILT_IN_SORT_KEYS as readonly string[]).includes(key);
}

/** What a run is sorted by; a run that lacks the statistic gets null, which sortRows puts last. */
export function sortValue(row: BenchmarkRow, key: SortKey): number | string | null {
  if (isBuiltInSortKey(key)) return row[key];
  const value = row.stats[key];
  return typeof value === "number" ? value : null;
}

/** A sorted copy: numbers by value, text with the numbers in it as numbers. */
export function sortRows(rows: readonly BenchmarkRow[], key: SortKey, desc: boolean): BenchmarkRow[] {
  return [...rows].sort((a, b) => {
    const x = sortValue(a, key);
    const y = sortValue(b, key);
    if (x === null || y === null) return x === y ? 0 : x === null ? 1 : -1; // runs without the value last, whichever way
    const order = typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y), undefined, { numeric: true });
    return desc ? -order : order;
  });
}

/** The number of a run in the Runs table: "1.2" for instance 1, repeat 2, or "3" for case 3 of a benchmark without repeats. */
export interface RunNumber {
  text: string;
  /** What the number means in words. */
  title: string;
  /** Instance and repeat, or the case number and 0: what the number is sorted by. */
  first: number;
  repeat: number;
}

/** What the numbers of a benchmark depend on: its repeats, and whether it has more than one problem. */
export type RepeatPlan = Pick<BenchmarkRequest, "repeats" | "problems">;

/**
 * The number of every row. `plans` holds the request of each benchmark by its label; the repeats of
 * a benchmark whose request is not loaded yet are read from its rows.
 */
export function runNumbers(rows: readonly BenchmarkRow[], plans: ReadonlyMap<string | undefined, RepeatPlan>): Map<BenchmarkRow, RunNumber> {
  const benchmarks = new Map<string | undefined, BenchmarkRow[]>();
  for (const row of rows) {
    const own = benchmarks.get(row.benchmark_label);
    if (own) own.push(row);
    else benchmarks.set(row.benchmark_label, [row]);
  }
  const numbers = new Map<BenchmarkRow, RunNumber>();
  for (const [label, own] of benchmarks) {
    const plan = plans.get(label);
    const repeats = plan ? (plan.repeats ?? 1) : own.reduce((most, row) => Math.max(most, row.repeat), 1);
    const suite = plan ? (plan.problems?.length ?? 1) > 1 : new Set(own.map((row) => row.problem)).size > 1;
    // Before ADR 0019 a repeat could be another formula, so such a benchmark shows its case numbers.
    const oldRule = own.some((row) => row.repeat > 1 && row.solver_seed === undefined);
    const instances = suite ? suiteInstances(own) : null;
    for (const row of own) {
      const caseNumber = row.case_index + 1;
      if (repeats <= 1 || oldRule) {
        numbers.set(row, { text: String(caseNumber), title: `Case ${caseNumber}`, first: caseNumber, repeat: 0 });
        continue;
      }
      const first = instances?.get(row.case_index) ?? Math.floor(row.case_index / repeats) + 1;
      numbers.set(row, { text: `${first}.${row.repeat}`, title: `Instance ${first}, repeat ${row.repeat} (case ${caseNumber})`, first, repeat: row.repeat });
    }
  }
  return numbers;
}

/**
 * The instance number of each case of a graph suite, where the problems of one graph take turns
 * within each repeat: the n-th case with one label and repeat belongs to the n-th instance of that label.
 * shortcut: counts the cases that have rows, so a suite stopped while several workers ran can skip
 * an unfinished instance; store an instance number on the row if that matters.
 */
function suiteInstances(rows: readonly BenchmarkRow[]): Map<number, number> {
  const cases = new Map(rows.map((row) => [row.case_index, row]));
  const seen = new Map<string, number>();
  const instances = new Map<string, number>();
  const result = new Map<number, number>();
  for (const [index, row] of [...cases].sort(([a], [b]) => a - b)) {
    const label = JSON.stringify([row.problem, row.case_label]);
    const nth = seen.get(`${label}${row.repeat}`) ?? 0;
    seen.set(`${label}${row.repeat}`, nth + 1);
    const instance = `${label}#${nth}`;
    if (!instances.has(instance)) instances.set(instance, instances.size + 1);
    result.set(index, instances.get(instance)!);
  }
  return result;
}

/** A copy sorted by the number of the run, so the repeats of an instance stand together. */
export function sortByNumber(rows: readonly BenchmarkRow[], numbers: ReadonlyMap<BenchmarkRow, RunNumber>, desc: boolean): BenchmarkRow[] {
  return [...rows].sort((a, b) => {
    const x = numbers.get(a)!;
    const y = numbers.get(b)!;
    const order = x.first - y.first || x.repeat - y.repeat || a.index - b.index;
    return desc ? -order : order;
  });
}

/** What the Runs table shows: an empty list means "any". */
export interface RowFilter {
  statuses: readonly string[];
  solvers: readonly string[];
  /** Text of the case label, in any letter case. */
  query: string;
  onlySuspicious: boolean;
}

export function filterRows(rows: readonly BenchmarkRow[], filter: RowFilter): BenchmarkRow[] {
  const text = filter.query.toLowerCase();
  return rows.filter(
    (row) =>
      (!filter.statuses.length || filter.statuses.includes(row.status)) &&
      (!filter.solvers.length || filter.solvers.includes(row.solver_label)) &&
      (!filter.onlySuspicious || isSuspicious(row)) &&
      (!text || row.case_label.toLowerCase().includes(text)),
  );
}
