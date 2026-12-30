import type { BenchmarkRow, Fact, Field, InstanceInfo, SimplifiedInfo, SimplifyValues, Stats } from "../api/types";
import { formatSeconds } from "./format";
import { changedFields, defaultValues, visibleValues, type Values } from "./params";

/** The title of the section with these switches, on the Solve page and in the settings tables. */
export const SIMPLIFY_TITLE = "Simplify the formula";

/** The switches that make the formula smaller before a solver starts: the group of SIMPLIFY_FIELD in sat_core/solver_registry.py. */
const isSimplifyField = (field: Field) => field.group === "simplify";

/** A solver's fields in two lists: the switches that simplify the formula, and the solver's own options. */
export function splitFields(fields: Field[]): { simplify: Field[]; own: Field[] } {
  return { simplify: fields.filter(isSimplifyField), own: fields.filter((field) => !isSimplifyField(field)) };
}

/** What the switches show: what the user chose, for any solver, and else the default of this solver. */
export function simplifyValues(fields: Field[], chosen: Values | undefined): Values {
  return { ...defaultValues(splitFields(fields).simplify), ...chosen };
}

/** The switches as an encode request sends them: what the card shows, without a hidden one. */
export function sentSwitches(fields: Field[], chosen: Values | undefined): Values {
  return visibleValues(splitFields(fields).simplify, simplifyValues(fields, chosen));
}

/** The user's choice in a stored job: a switch at the default of the job's solver is no choice. */
export function chosenIn(fields: Field[], stored: Values): Values {
  const values = simplifyValues(fields, stored);
  return Object.fromEntries(changedFields(splitFields(fields).simplify, values).map((field) => [field.name, values[field.name]]));
}

/** The switches of a stored encode job that has none: it did not simplify, whatever a solver's default is. */
export function allOff(fields: Field[]): Values {
  return Object.fromEntries(splitFields(fields).simplify.map((field) => [field.name, false]));
}

/** The value of a benchmark's `simplify` with the switches of a solver entry. An entry that names no switch did not simplify. */
export function simplifyValueOf({ switches }: SimplifyValues, fields: Field[], options: Values): string {
  if (!splitFields(fields).simplify.some((field) => field.name in options)) return "off";
  const sent = Object.entries(sentSwitches(fields, options));
  return Object.keys(switches).find((value) => sent.every(([name, on]) => switches[value][name] === on)) ?? "off";
}

/** The size of the formula before simplifying, what each step removed, and the size that is left (not after a contradiction: the steps do not add up to it). */
export function sizeRows(instance: InstanceInfo, simplified: SimplifiedInfo): { label: string; variables: number; clauses: number }[] {
  return [
    { label: "Original", variables: instance.variables, clauses: instance.clauses },
    ...simplified.steps.map((step) => ({ ...step, label: `Removed by ${step.label}` })),
    ...(simplified.status === "UNSAT" ? [] : [{ label: "Simplified", variables: simplified.variables, clauses: simplified.clauses }]),
  ];
}

/** What simplifying left, for the facts of an instance; none for a job that did not simplify. */
export function simplifiedFacts({ simplified }: { simplified?: Pick<SimplifiedInfo, "status" | "variables" | "clauses"> | null }): Fact[] {
  if (!simplified) return [];
  if (simplified.status) return [{ label: "After simplifying", value: `nothing left to solve (${simplified.status})` }];
  return [
    { label: "Variables after simplifying", value: simplified.variables },
    { label: "Clauses after simplifying", value: simplified.clauses },
  ];
}

/** ", of which 1.40 s simplifying", to follow the time of a run; empty when the run did not simplify. */
export function simplifyingShare(stats: Stats): string {
  return typeof stats.simplify_seconds === "number" ? `, of which ${formatSeconds(stats.simplify_seconds)} simplifying` : "";
}

/** What the solver of a benchmark run got; null for a run that did not simplify, or that ended before it had. */
export function simplifiedRow({ stats, status }: BenchmarkRow): Pick<SimplifiedInfo, "status" | "variables" | "clauses"> | null {
  const { simplified_variables: variables, simplified_clauses: clauses } = stats;
  if (typeof variables !== "number" || typeof clauses !== "number") return null;
  // No time of the solver: it did not start, because simplifying decided the run.
  return { variables, clauses, status: stats.elapsed == null ? (status as SimplifiedInfo["status"]) : null };
}
