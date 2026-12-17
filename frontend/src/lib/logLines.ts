import type { LogLine, NumberedLine } from "../api/types";

/** A full log fetched from the server; `first` is the number of its first line. */
export interface NumberedLog {
  first: number;
  lines: LogLine[];
}

/**
 * The full log, followed by the live lines that came after it. A live line numbered
 * inside the full log is dropped; so is a held-back notice for lines the full log
 * has, as the notice carries the number of the last line it stands for.
 */
export function withFullLog(full: NumberedLog, live: NumberedLine[] | undefined): LogLine[] {
  const next = full.first + full.lines.length;
  return [...full.lines, ...(live ?? []).filter((entry) => entry.n >= next).map((entry) => entry.line)];
}
