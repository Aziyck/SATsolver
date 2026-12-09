import type { LogLine } from "../api/types";

/** The key of a log line; two lines with the same time and text count as the same line. */
function lineKey([time, text]: LogLine): string {
  return `${time}\n${text}`;
}

/** How many times each line occurs in a full log, for withLiveTail. */
export function countLines(lines: LogLine[]): Map<string, number> {
  const counts = new Map<string, number>();
  for (const line of lines) counts.set(lineKey(line), (counts.get(lineKey(line)) ?? 0) + 1);
  return counts;
}

/**
 * The full log with the live lines that came after it appended.
 *
 * `after` is the last live line when the full log was requested. The live
 * lines after it can still be in the full log: the server took its snapshot
 * while they were on their way. Each such line is shown once, so a line is
 * left out only while the full log has an unused copy of it. `after` is
 * missing from `live` when the live list dropped it (it keeps only the last
 * lines); then every live line is newer, and the same rule applies.
 * The live lines up to the marker use up their copies in the full log first,
 * so a new line with the same second and text as an older one still shows.
 */
export function withLiveTail(full: LogLine[], fullCounts: Map<string, number>, after: LogLine | undefined, live: LogLine[]): LogLine[] {
  // Live lines keep their identity in the store, so the marker is found by reference.
  const start = after ? live.lastIndexOf(after) + 1 : 0;
  const fresh = live.slice(start);
  if (!fresh.length) return full;
  const used = countLines(live.slice(0, start));
  const tail = fresh.filter((line) => {
    const key = lineKey(line);
    const seen = used.get(key) ?? 0;
    used.set(key, seen + 1);
    return seen >= (fullCounts.get(key) ?? 0);
  });
  return tail.length ? [...full, ...tail] : full;
}
