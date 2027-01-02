import type { Field } from "../api/types";

export type Values = Record<string, unknown>;

/** Default value of every field (the server applies the same defaults). */
export function defaultValues(fields: Field[]): Values {
  return Object.fromEntries(fields.map((field) => [field.name, cloneValue(field.default)]));
}

export function cloneValue<T>(value: T): T {
  return value === null || typeof value !== "object" ? value : (JSON.parse(JSON.stringify(value)) as T);
}

/** Mirrors ParamField.visible on the server: every show_if condition must hold. */
export function isVisible(field: Field, values: Values): boolean {
  return Object.entries(field.show_if).every(([other, allowed]) => allowed.includes(values[other] as never));
}

export function visibleFields(fields: Field[], values: Values): Field[] {
  return fields.filter((field) => isVisible(field, values));
}

/** Values of visible fields only, as sent to the server. */
export function visibleValues(fields: Field[], values: Values): Values {
  return Object.fromEntries(visibleFields(fields, values).map((field) => [field.name, values[field.name]]));
}

/**
 * The form's values after loading stored ones (a job, a benchmark case). A shown field they lack reads as its
 * default, as on the server: the job is older than the field. A hidden field keeps what the form holds.
 */
export function withStoredValues(fields: Field[], current: Values | undefined, stored: Values): Values {
  return { ...current, ...visibleValues(fields, { ...defaultValues(fields), ...stored }) };
}

export function isNumericKind(field: Field): boolean {
  return field.kind === "int" || field.kind === "float" || field.kind === "seed";
}

/** Fields narrow enough to share a row in compact mode (the Solve page): plain numbers and switches. */
export function isShortField(field: Field): boolean {
  return (isNumericKind(field) && !field.choices.length) || field.kind === "bool";
}

/**
 * Rows of the compact form: consecutive short fields form one group, every
 * other field a group of its own. The form shows a group of two or more as
 * one two-column row.
 */
export function compactGroups(fields: Field[]): Field[][] {
  const groups: Field[][] = [];
  let shortRun: Field[] | null = null;
  for (const field of fields) {
    if (!isShortField(field)) {
      groups.push([field]);
      shortRun = null;
    } else if (shortRun) shortRun.push(field);
    else groups.push((shortRun = [field]));
  }
  return groups;
}

/** True for a whole number that a JavaScript number would round; lib/json.ts keeps such a seed as text. */
function isLargeInteger(text: string): boolean {
  return /^\s*-?\d+\s*$/.test(text) && !Number.isSafeInteger(Number(text));
}

/** MAX_SWEEP_VALUES of sat_core/params.py; tests/fixtures/number_list_cases.json checks both sides. */
const MAX_SWEEP_VALUES = 10000;

/**
 * Parse "10, 20, 30", "1..20" or "0.1..0.5:0.1" like the server does.
 * Returns the numbers, or an error message. A number too large for JavaScript is a text with its digits.
 */
export function parseNumberList(text: string, integer: boolean): (number | string)[] | string {
  const normalized = text.trim().replace(/\s*(\.\.|:)\s*/g, "$1");
  if (!normalized) return "enter at least one value";
  const values: (number | string)[] = [];
  for (const item of normalized.split(/[,;\s]+/).filter(Boolean)) {
    const range = /^(-?[\d.eE+-]+)\.\.(-?[\d.eE+-]+)(?::(-?[\d.eE+-]+))?$/.exec(item);
    if (range) {
      const start = Number(range[1]);
      const stop = Number(range[2]);
      const step = range[3] === undefined ? 1 : Number(range[3]);
      if ([start, stop, step].some((n) => Number.isNaN(n))) return `invalid range "${item}"`;
      if (integer && ![start, stop, step].every(Number.isInteger)) return `"${item}" needs whole numbers`;
      // BigInt reads digits only, so a range with an end like 1e3 stays with numbers.
      const large = integer && isLargeInteger(range[2]) && [range[1], range[3] ?? "1"].every((text) => /^-?\d+$/.test(text));
      if (step <= 0) return `range "${item}" needs a positive step`;
      const span = large ? Number(BigInt(range[2]) - BigInt(range[1])) : stop - start;
      if (span < 0) return `range "${item}" ends before it starts`;
      const count = Math.floor(span / step + 1e-9) + 1;
      if (values.length + count > MAX_SWEEP_VALUES) return `too many values (limit ${MAX_SWEEP_VALUES})`;
      for (let index = 0; index < count; index += 1) {
        if (large) values.push(String(BigInt(range[1]) + BigInt(index) * BigInt(range[3] ?? 1)));
        else values.push(integer ? start + index * step : Math.round((start + index * step) * 1e10) / 1e10);
      }
    } else {
      const value = Number(item);
      if (Number.isNaN(value)) return `"${item}" is not a number`;
      if (integer && !Number.isInteger(value)) return `"${item}" is not a whole number`;
      values.push(integer && isLargeInteger(item) ? item : value);
    }
  }
  return values;
}

/** Human-friendly version of a parameter value for labels and tables. */
export function formatValue(value: unknown): string {
  if (value === null || value === undefined || value === "") return "-";
  if (typeof value === "number") return Number.isInteger(value) ? String(value) : String(Number(value.toPrecision(6)));
  if (typeof value === "boolean") return value ? "yes" : "no";
  if (Array.isArray(value)) return `${value.length} items`;
  if (typeof value === "object") {
    const record = value as { name?: string };
    return record.name ?? "object";
  }
  return String(value);
}

export function choiceLabel(field: Field | undefined, value: unknown): string {
  if (!field) return formatValue(value);
  const choice = field.choices.find((item) => item.value === String(value));
  return choice ? choice.label : formatValue(value);
}

/** Field errors from the API can be nested ("segments.0.nodes"); pick those under a prefix. */
export function errorsUnder(errors: Record<string, string>, prefix: string): Record<string, string> {
  const result: Record<string, string> = {};
  for (const [key, message] of Object.entries(errors)) {
    if (key.startsWith(`${prefix}.`)) result[key.slice(prefix.length + 1)] = message;
  }
  return result;
}

export function isBlank(value: unknown): boolean {
  return value === null || value === undefined || value === "";
}

/** True when value equals the field's default. Blank, null and undefined count as the same; "3" equals 3. */
export function isDefaultValue(field: Field, value: unknown): boolean {
  const fallback = field.default;
  if (isBlank(value) || isBlank(fallback)) return isBlank(value) && isBlank(fallback);
  if (isNumericKind(field)) return Number(value) === Number(fallback);
  return JSON.stringify(value) === JSON.stringify(fallback);
}

/** Visible fields whose value differs from the default. */
export function changedFields(fields: Field[], values: Values): Field[] {
  return visibleFields(fields, values).filter((field) => !isDefaultValue(field, values[field.name]));
}

/** Field values with catalog defaults filled in for every missing or undefined option. */
export function withDefaults(fields: Field[], overrides: Values | undefined): Values {
  const values = defaultValues(fields);
  for (const [name, value] of Object.entries(overrides ?? {})) {
    if (value !== undefined) values[name] = value;
  }
  return values;
}

/** Only the entries in `values` that belong to `fields` and differ from the current default (for browser storage). */
export function changedOptions(fields: Field[], values: Values): Values {
  const byName = new Map(fields.map((field) => [field.name, field]));
  const changed: Values = {};
  for (const [name, value] of Object.entries(values)) {
    const field = byName.get(name);
    if (!field || value === undefined) continue;
    // Keep non-canonical numeric text (such as "30." or "30.0") while typing; drop values matching the default
    // (including blanks for fields whose default is blank, while keeping "" for fields with a non-blank default).
    const typingNumber = typeof value === "string" && value !== "" && isNumericKind(field) && String(Number(value)) !== value.trim();
    if (typingNumber || !isDefaultValue(field, value)) changed[name] = value;
  }
  return changed;
}

/** The fields as a benchmark shows them: a blank says what it means there. */
export function benchmarkFields(fields: Field[]): Field[] {
  return fields.map((field) => ({ ...field, placeholder: field.benchmark_placeholder || field.placeholder }));
}

/** A value as a person would say it: choice labels, On/Off, the placeholder for blanks ("automatic"). */
export function displayValue(field: Field, value: unknown): string {
  if (isBlank(value)) return field.placeholder || "none";
  if (field.kind === "bool") return value ? "On" : "Off";
  if (field.kind === "choice" || field.choices.length) return choiceLabel(field, value);
  if (field.kind === "seed") return String(value); // as it is typed, without thousands separators
  const number = typeof value === "string" && isNumericKind(field) ? (isLargeInteger(value) ? BigInt(value) : Number(value)) : value;
  const text = typeof number === "bigint" || Number.isInteger(number) ? (number as number | bigint).toLocaleString("en-US") : formatValue(number);
  return field.unit ? `${text} ${field.unit}` : text;
}
