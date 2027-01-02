import type { Catalog, SimplifyValues, StatSpec } from "../api/types";
import { field } from "./fields";

/** A statistic as the API sends it, with every property not given left at its empty value. */
export function statSpec(partial: Partial<StatSpec> & Pick<StatSpec, "key">): StatSpec {
  return { label: partial.key, short: "", help: "", unit: "", csv: false, chart: false, decimals: 0, ...partial };
}

/** Three of the values that a benchmark offers under Simplify the formula, with their switches. */
export const SIMPLIFY: SimplifyValues = {
  ...field({
    name: "simplify", label: "Simplify the formula", kind: "choice", default: "off", sweepable: true, help: "Once for each value.",
    choices: [{ value: "off", label: "Off", help: "As it is." }, { value: "basic", label: "Basic", help: "Forced values." }, { value: "all", label: "Basic + Probing", help: "Both steps." }],
  }),
  switches: { off: { simplify: false, simplify_probing: false }, basic: { simplify: true, simplify_probing: false }, all: { simplify: true, simplify_probing: true } },
};

/** The switches among the options of a solver. */
export const SWITCHES = [
  field({ name: "simplify", label: "Simplify first", kind: "bool", default: false, group: "simplify" }),
  field({ name: "simplify_probing", label: "Probing", kind: "bool", default: true, group: "simplify", show_if: { simplify: [true] } }),
];

/** The catalog as GET /api/catalog sends it, with only what a test names filled in. */
export function catalog(partial: Partial<Catalog> = {}): Catalog {
  return {
    version: "test",
    problems: [],
    solvers: [],
    benchmark_simplify: SIMPLIFY,
    stats: [],
    cnf_features: [],
    presets: [],
    log_levels: ["normal"],
    interpreters: { pypy: { available: false, version: null } },
    limits: { max_clauses: 1, max_benchmark_runs: 1, max_workers: 1 },
    defaults: { solve_timeout: 1, benchmark_timeout: 1, benchmark_rules: [] },
    ...partial,
  };
}
