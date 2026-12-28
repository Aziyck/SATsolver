import type { BenchmarkRow } from "../api/types";

/** A run the user never got an answer from has no information to miss. */
const NOT_RUN = new Set(["SKIPPED", "CANCELLED"]);

/** The statistic keys that a run's solver has in each benchmark, by `job_id` and solver label. */
function expectedStats(rows: readonly BenchmarkRow[]): Map<string, Set<string>> {
  const byGroup = new Map<string, Set<string>>();
  for (const row of rows) {
    if (NOT_RUN.has(row.status)) continue;
    const group = groupOf(row);
    const keys = byGroup.get(group) ?? new Set<string>();
    for (const [key, value] of Object.entries(row.stats)) if (value !== null) keys.add(key);
    byGroup.set(group, keys);
  }
  return byGroup;
}

const groupOf = (row: BenchmarkRow) => `${row.job_id ?? ""}\u0000${row.solver_label}`;

/** Simplifying decided the run or used up its time, so its solver has no statistics to miss. */
const solverDidNotStart = (row: BenchmarkRow) => row.stats.simplify_seconds != null && row.stats.elapsed == null;

function missingIn(row: BenchmarkRow, expected: Map<string, Set<string>>): string[] {
  if (NOT_RUN.has(row.status)) return [];
  const missing: string[] = [];
  if (row.status === "ERROR") missing.push(`error: ${row.error ?? "no message"}`);
  // null: encoding failed. undefined: a row stored before the features existed, which is not a fault.
  if (row.cnf_sha256 === null) missing.push("no CNF features");
  // An ERROR run has no statistics; its message already explains that.
  if (row.status !== "ERROR" && !solverDidNotStart(row)) {
    const keys = [...(expected.get(groupOf(row)) ?? [])].filter((key) => row.stats[key] == null);
    // A run killed at its time limit has no statistics at all; one phrase reads better than every name.
    if (keys.length && Object.values(row.stats).every((value) => value === null)) missing.push("no statistics");
    else missing.push(...keys);
  }
  return missing;
}

/** What one run lacks: its error, its CNF features, or a statistic that other runs of its solver in its benchmark have. */
export function missingInformation(row: BenchmarkRow, rows: readonly BenchmarkRow[]): string[] {
  return missingIn(row, expectedStats(rows));
}

/** The incomplete runs among `rows`, each with its list; reads the rows once. */
export function incompleteRuns(rows: readonly BenchmarkRow[]): Map<BenchmarkRow, string[]> {
  const expected = expectedStats(rows);
  const result = new Map<BenchmarkRow, string[]>();
  for (const row of rows) {
    const missing = missingIn(row, expected);
    if (missing.length) result.set(row, missing);
  }
  return result;
}
