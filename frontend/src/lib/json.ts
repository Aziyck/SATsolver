/** The source text of a number, which TypeScript's JSON.parse type does not have yet. */
type Reviver = (key: string, value: unknown, context?: { source?: string }) => unknown;

// A quick test of the whole text: a reviver is slow, and the rows of a big benchmark are many MB.
const LARGE_INTEGER = /[[:,\s]-?\d{16}/;

const keepDigits: Reviver = (_key, value, context) =>
  typeof value === "number" && !Number.isSafeInteger(value) && context?.source && /^-?\d+$/.test(context.source) ? context.source : value;

/**
 * JSON.parse, but a whole number too large for a JavaScript number (a seed above 2^53 - 1) comes as text with
 * all its digits (#649). The server sends the exact number and reads such a text back as the same number.
 * shortcut: a browser without the reviver's context (Firefox before 135, Safari before 18.4) still rounds it.
 */
export function parseJson(text: string): unknown {
  return LARGE_INTEGER.test(text) ? JSON.parse(text, keepDigits as (key: string, value: unknown) => unknown) : JSON.parse(text);
}
