import type { BenchmarkRow } from "../api/types";

/** A benchmark row with every property not given left at a plain SAT, verified run. */
export function row(partial: Partial<BenchmarkRow>): BenchmarkRow {
  return {
    index: 0,
    case_index: 0,
    problem: "random_3sat",
    case_label: "",
    params: {},
    repeat: 1,
    solver: "cdcl",
    solver_label: "CDCL",
    status: "SAT",
    elapsed: 1,
    variables: 10,
    clauses: 40,
    size_variables: 10,
    expected: null,
    verified: true,
    check_errors: [],
    stats: {},
    timeout: 30,
    rule: null,
    error: null,
    decoded: null,
    ...partial,
  };
}
