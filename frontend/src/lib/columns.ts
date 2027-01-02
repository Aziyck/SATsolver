/** Column widths of a table the user can resize. */

export const MIN_COLUMN_WIDTH = 40;

export type ColumnDef = {
  id: string;
  /** CSS grid track while no column was resized. */
  track: string;
  /** Width in pixels when the user resized another column before this one appeared. */
  width: number;
};

export type Widths = Record<string, number>;

/** The grid-template-columns value: the default tracks, or pixels for all columns once the user resized one. */
export function gridTemplate(columns: ColumnDef[], widths: Widths): string {
  const resizedAny = columns.some((column) => widths[column.id] !== undefined);
  return columns.map((column) => (resizedAny ? `${widths[column.id] ?? column.width}px` : column.track)).join(" ");
}

/** The widths after one column was set to `width`, clamped to the minimum. */
export function resized(widths: Widths, id: string, width: number): Widths {
  return { ...widths, [id]: Math.max(MIN_COLUMN_WIDTH, Math.round(width)) };
}

/** Stored widths read from localStorage: keep only finite numbers. */
export function parseWidths(value: unknown): Widths {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return {};
  return Object.fromEntries(Object.entries(value).filter((entry): entry is [string, number] => typeof entry[1] === "number" && Number.isFinite(entry[1])));
}

/** The pixels that the default tracks need at least, without the gaps: the first number of each track. */
export function leastWidth(columns: readonly ColumnDef[]): number {
  return columns.reduce((total, column) => total + Number(/\d+/.exec(column.track)?.[0] ?? 0), 0);
}
