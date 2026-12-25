import type { LogLine, NumberedLine } from "../api/types";

/** A full log fetched from the server; `first` is the number of its first line. */
export interface NumberedLog {
  first: number;
  lines: LogLine[];
}

/** The notice, in the server's words (`JobManager._log`), that the `count` lines up to number `n` are missing. */
export function heldBackNotice(n: number, count: number, time: string): NumberedLine {
  return { n, line: [time, `... ${count} more log lines (open the full log to see them)`], synthetic: true };
}

/**
 * The live lines numbered after `last`, the last line already shown. A held-back notice has the
 * number of the last line it stands for, so one with nothing left to stand for goes too. The server
 * counted a notice's lines without knowing `last`: a notice that comes first is counted again (#421).
 */
export function linesAfter(last: number, live: NumberedLine[]): NumberedLine[] {
  const [head, ...rest] = live.filter((entry) => entry.n > last);
  if (!head) return [];
  return [head.synthetic ? heldBackNotice(head.n, head.n - last, head.line[0]) : head, ...rest];
}

/** The full log, followed by the live lines that came after it. */
export function withFullLog(full: NumberedLog, live: NumberedLine[] | undefined): LogLine[] {
  const last = full.first + full.lines.length - 1;
  return [...full.lines, ...linesAfter(last, live ?? []).map((entry) => entry.line)];
}
