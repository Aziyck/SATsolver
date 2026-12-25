import type { ExportFile, ExportRequest, JobDetail, JobStatus, JobSummary } from "../api/types";
import { isActive } from "./status";

/**
 * A benchmark to export, as its job detail gives it. `cnfFeaturesVersion` is undefined until the detail
 * has loaded; `failed` says that it will not load (the job was deleted, or the server did not answer).
 */
export interface ExportSourceState {
  label: string;
  status: JobStatus;
  cnfFeaturesVersion: number | null | undefined;
  failed?: boolean;
}

/** A benchmark's CNF features version: null for a benchmark run before the features (its result is null). */
export function featuresVersion(result: JobDetail["result"]): number | null {
  return result && "cnf_features_version" in result ? result.cnf_features_version : null;
}

/** Why "Extended export" is greyed out for these benchmarks (the first that blocks it), or null when they can be exported. */
export function extendedExportBlocker(sources: readonly ExportSourceState[]): string | null {
  for (const source of sources) {
    if (source.cnfFeaturesVersion === undefined) {
      return source.failed ? `${source.label} could not be loaded: it may have been deleted` : `Loading ${source.label}...`;
    }
    // The same two refusals as the server's, in the same order (export_sources in sat_web/export_snapshot.py).
    if (isActive(source.status)) return `${source.label} is ${source.status}: it can be exported once it has finished`;
    if (source.cnfFeaturesVersion === null) return `${source.label} has no CNF features: it ran before they were computed`;
  }
  return null;
}

/** The checkboxes that start checked: the server marks their files "default". */
export function defaultChoices(files: readonly ExportFile[]): string[] {
  return [...new Set(files.flatMap((item) => (item.choice !== null && item.in_zip === "default" ? [item.choice] : [])))];
}

/** One row of the dialog: the files one checkbox adds, or one file the zip always has (`choice` null). */
export interface ExportGroup {
  choice: string | null;
  files: ExportFile[];
}

export function exportGroups(files: readonly ExportFile[]): ExportGroup[] {
  const groups: ExportGroup[] = [];
  for (const item of files) {
    const group = item.choice === null ? undefined : groups.find((candidate) => candidate.choice === item.choice);
    if (group) group.files.push(item);
    else groups.push({ choice: item.choice, files: [item] });
  }
  return groups;
}

/** The body of an export job: the benchmarks, and the checked choices once each, in the order of the files. */
export function exportRequest(jobs: readonly number[], files: readonly ExportFile[], chosen: readonly string[]): ExportRequest {
  const choices = files.flatMap((item) => (item.choice !== null && chosen.includes(item.choice) ? [item.choice] : []));
  return { jobs: [...jobs], files: [...new Set(choices)] };
}

/** The size of the zip's files before compression: the always-included ones and the checked ones. */
export function exportTotal(files: readonly ExportFile[], chosen: readonly string[]): number {
  return files.reduce((sum, item) => (item.choice === null || chosen.includes(item.choice) ? sum + item.bytes : sum), 0);
}

/** The done exports of the same benchmarks (in the same order, as the server matches them) and the same files, newest first. */
export function sameExports(jobs: readonly JobSummary[], request: ExportRequest): JobSummary[] {
  const files = [...request.files].sort().join();
  return jobs
    .filter(
      (job) =>
        job.kind === "export" &&
        job.status === "done" &&
        job.export !== null &&
        job.export.jobs.join() === request.jobs.join() &&
        [...job.export.files].sort().join() === files,
    )
    .sort((a, b) => b.id - a.id);
}
