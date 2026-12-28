import { describe, expect, it } from "vitest";
import { row } from "../test/rows";
import { incompleteRuns, missingInformation } from "./incomplete";

const SHA = "a".repeat(64);
const full = { decisions: 10, conflicts: 2 };

describe("missingInformation", () => {
  it("is empty for a complete run", () => {
    const rows = [row({ index: 0, cnf_sha256: SHA, stats: full }), row({ index: 1, cnf_sha256: SHA, stats: full })];
    expect(missingInformation(rows[0], rows)).toEqual([]);
  });

  it("names the message of an ERROR run", () => {
    const bad = row({ index: 0, status: "ERROR", error: "boom", cnf_sha256: SHA });
    expect(missingInformation(bad, [bad, row({ index: 1, cnf_sha256: SHA, stats: full })])).toEqual(["error: boom"]);
  });

  it("names a run without a formula hash, but not an old run that has no hash key at all", () => {
    const noHash = row({ index: 0, cnf_sha256: null, stats: full });
    const old = row({ index: 1, stats: full });
    expect(missingInformation(noHash, [noHash, old])).toEqual(["no CNF features"]);
    expect(missingInformation(old, [noHash, old])).toEqual([]);
  });

  it("names a statistic that other runs of the same solver have", () => {
    const lacking = row({ index: 0, cnf_sha256: SHA, stats: { decisions: 10 } });
    const rows = [lacking, row({ index: 1, cnf_sha256: SHA, stats: full })];
    expect(missingInformation(lacking, rows)).toEqual(["conflicts"]);
  });

  it("says no statistics, not every name, when a run has none of them", () => {
    const empty = row({ index: 0, status: "TIMEOUT", cnf_sha256: SHA, stats: {} });
    expect(missingInformation(empty, [empty, row({ index: 1, cnf_sha256: SHA, stats: full })])).toEqual(["no statistics"]);
  });

  it("compares a run only with its own solver and its own benchmark", () => {
    const lacking = row({ index: 0, cnf_sha256: SHA, stats: { decisions: 10 }, job_id: 1 });
    const otherSolver = row({ index: 1, cnf_sha256: SHA, stats: full, solver_label: "DPLL", job_id: 1 });
    const otherBenchmark = row({ index: 2, cnf_sha256: SHA, stats: full, job_id: 2 });
    expect(missingInformation(lacking, [lacking, otherSolver, otherBenchmark])).toEqual([]);
  });

  it("does not mark SKIPPED or CANCELLED runs", () => {
    const rows = [row({ index: 0, cnf_sha256: SHA, stats: full }), row({ index: 1, status: "SKIPPED", cnf_sha256: null }), row({ index: 2, status: "CANCELLED", cnf_sha256: null })];
    expect(missingInformation(rows[1], rows)).toEqual([]);
    expect(missingInformation(rows[2], rows)).toEqual([]);
  });

  it("does not take a statistic from a SKIPPED run as expected", () => {
    const run = row({ index: 0, cnf_sha256: SHA, stats: {} });
    const skipped = row({ index: 1, status: "SKIPPED", stats: full });
    expect(missingInformation(run, [run, skipped])).toEqual([]);
  });

  it("expects no statistic of a solver that did not start, because simplifying decided the run or used up its time", () => {
    const solved = row({ index: 0, cnf_sha256: SHA, stats: { ...full, elapsed: 0.1, simplified_clauses: 20, simplify_seconds: 0.1 } });
    const decided = row({ index: 1, cnf_sha256: SHA, stats: { simplified_clauses: 0, simplify_seconds: 0.1 } });
    const stopped = row({ index: 2, status: "TIMEOUT", cnf_sha256: SHA, stats: { simplify_seconds: 5 } });
    const lacking = row({ index: 3, cnf_sha256: SHA, stats: { decisions: 10, elapsed: 0.1, simplified_clauses: 20, simplify_seconds: 0.1 } });
    const rows = [solved, decided, stopped, lacking];
    expect([...incompleteRuns(rows)]).toEqual([[lacking, ["conflicts"]]]);
  });

  it("lists the statistics of an ERROR run only through its message", () => {
    const bad = row({ index: 0, status: "ERROR", error: "boom", cnf_sha256: SHA, stats: {} });
    expect(missingInformation(bad, [bad, row({ index: 1, cnf_sha256: SHA, stats: full })])).toEqual(["error: boom"]);
  });
});

describe("incompleteRuns", () => {
  it("maps each incomplete run to its list and leaves the complete ones out", () => {
    const bad = row({ index: 0, cnf_sha256: null, stats: full });
    const fine = row({ index: 1, cnf_sha256: SHA, stats: full });
    const map = incompleteRuns([bad, fine]);
    expect([...map.keys()]).toEqual([bad]);
    expect(map.get(bad)).toEqual(["no CNF features"]);
  });
});
