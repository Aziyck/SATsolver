// A quick test of the whole text, because the scan below is slower and the rows of a big benchmark are many MB.
const LARGE_INTEGER = /[[:,\s]-?\d{16}/;
const WHOLE_NUMBERS = /(^|[[:,\s])(-?\d{16,})(?![\d.eE])/g;

/** Where the string that opens at `quote` ends: the index after its closing quote. */
function stringEnd(text: string, quote: number): number {
  for (let end = text.indexOf('"', quote + 1); end >= 0; end = text.indexOf('"', end + 1)) {
    let slashes = 0;
    while (text[end - 1 - slashes] === "\\") slashes += 1;
    if (slashes % 2 === 0) return end + 1;
  }
  return text.length;
}

/** Put quotes around each whole number that a JavaScript number would round, outside strings only. */
function quoteLargeIntegers(text: string): string {
  let quoted = "";
  let copied = 0;
  for (let at = 0; at < text.length; ) {
    const found = text.indexOf('"', at);
    const quote = found < 0 ? text.length : found;
    if (quote - at >= 16) {
      const between = text.slice(at, quote);
      const changed = between.replace(WHOLE_NUMBERS, (all, before: string, digits: string) => (Number.isSafeInteger(Number(digits)) ? all : `${before}"${digits}"`));
      if (changed !== between) {
        quoted += text.slice(copied, at) + changed;
        copied = quote;
      }
    }
    at = found < 0 ? text.length : stringEnd(text, quote);
  }
  return quoted + text.slice(copied);
}

/**
 * JSON.parse, but a whole number too large for a JavaScript number (a seed above 2^53 - 1) comes as text with
 * all its digits (ADR 0022). The server sends the exact number and reads such a text back as the same number.
 * JSON.parse with a reviver does the same, but takes 13 s for the rows of the largest benchmark.
 */
export function parseJson(text: string): unknown {
  return JSON.parse(LARGE_INTEGER.test(text) ? quoteLargeIntegers(text) : text);
}
