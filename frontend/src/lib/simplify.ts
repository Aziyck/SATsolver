import type { Field } from "../api/types";
import { changedFields, defaultValues, type Values } from "./params";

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

/** The user's choice in a stored job: a switch at the default of the job's solver is no choice. */
export function chosenIn(fields: Field[], stored: Values): Values {
  const values = simplifyValues(fields, stored);
  return Object.fromEntries(changedFields(splitFields(fields).simplify, values).map((field) => [field.name, values[field.name]]));
}
