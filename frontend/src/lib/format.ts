import type { StatSpec } from "../api/types";

export function formatSeconds(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || Number.isNaN(seconds)) return "-";
  if (seconds === 0) return "0 s";
  if (seconds < 0.001) return `${(seconds * 1e6).toFixed(0)} µs`;
  if (seconds < 1) return `${(seconds * 1000).toFixed(seconds < 0.01 ? 2 : 1)} ms`;
  if (seconds < 60) return `${seconds.toFixed(seconds < 10 ? 2 : 1)} s`;
  const minutes = Math.floor(seconds / 60);
  return `${minutes} min ${Math.round(seconds - minutes * 60)} s`;
}

const compact = new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 });
const grouped = new Intl.NumberFormat("en");

export function formatCount(value: number | null | undefined, style: "grouped" | "compact" = "grouped"): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "-";
  return style === "compact" && Math.abs(value) >= 10_000 ? compact.format(value) : grouped.format(value);
}

/** A file size: one decimal below 10 units, none above, so "1.5 KB" and "171 KB". */
export function formatBytes(bytes: number): string {
  const units = ["B", "KB", "MB", "GB"];
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  if (unit === 0) return `${value} B`;
  return `${value.toFixed(value < 10 ? 1 : 0)} ${units[unit]}`;
}

export function formatStat(value: unknown): string {
  if (value === null || value === undefined || value === "") return "-";
  if (typeof value === "number") return Number.isInteger(value) ? grouped.format(value) : value.toPrecision(4);
  if (typeof value === "boolean") return value ? "on" : "off";
  return String(value);
}

export function formatTime(iso: string | null | undefined): string {
  if (!iso) return "-";
  const date = new Date(iso);
  const today = new Date();
  const sameDay = date.toDateString() === today.toDateString();
  return sameDay
    ? date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })
    : date.toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

export function duration(start: string | null, end: string | null): number | null {
  if (!start) return null;
  const finish = end ? new Date(end).getTime() : Date.now();
  return (finish - new Date(start).getTime()) / 1000;
}

/** The label of a statistic: the catalog's, or the key made readable when the catalog lacks it. */
export function statLabel(key: string, stats: readonly StatSpec[]): string {
  return stats.find((spec) => spec.key === key)?.label ?? key.replace(/_/g, " ").replace(/^\w/, (char) => char.toUpperCase());
}

/** The one-line explanation of a statistic, or "" when the catalog lacks it. */
export function statHelp(key: string, stats: readonly StatSpec[]): string {
  return stats.find((spec) => spec.key === key)?.help ?? "";
}
