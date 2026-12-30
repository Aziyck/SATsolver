import { parseJson } from "../lib/json";
import type {
  BenchmarkRequest,
  BenchmarkRow,
  Catalog,
  CnfFeatures,
  ExportEstimate,
  ExportRequest,
  FormulaVersion,
  GroupStart,
  JobDetail,
  JobKind,
  JobSummary,
  LogLine,
  ManifestImport,
  PlanSummary,
  PreviewResponse,
  RowCase,
  RowSimplified,
} from "./types";

/** An API failure. `errors` maps field names (e.g. "nodes", "segments.0.ratio") to messages. */
export class ApiError extends Error {
  status: number;
  errors: Record<string, string>;

  constructor(status: number, message: string, errors: Record<string, string> = {}) {
    super(message);
    this.status = status;
    this.errors = errors;
  }
}

const unreachable = () => new ApiError(0, "Cannot reach the WizSAT server. Is it still running?");

/** A connection cut before or during a reply rejects with the browser's own text: say what happened instead. */
const reach = <T>(reply: Promise<T>): Promise<T> =>
  reply.catch(() => {
    throw unreachable();
  });

/** The reply of a request that succeeded; a failure throws an ApiError with the server's message. */
async function send(path: string, init?: RequestInit): Promise<Response> {
  const response = await reach(
    fetch(path, {
      ...init,
      headers: { "content-type": "application/json", ...(init?.headers ?? {}) },
    }),
  );
  if (!response.ok) {
    const text = await reach(response.text());
    const record = ((text ? safeJson(text) : null) ?? {}) as { message?: string; errors?: Record<string, string>; detail?: unknown };
    const message =
      record.message ?? (typeof record.detail === "string" ? record.detail : `Request failed (${response.status})`);
    throw new ApiError(response.status, message, record.errors ?? {});
  }
  return response;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await send(path, init);
  if (response.status === 204) {
    return undefined as T;
  }
  const text = await reach(response.text());
  return (text ? safeJson(text) : null) as T;
}

function safeJson(text: string): unknown {
  try {
    return parseJson(text);
  } catch {
    return { message: text };
  }
}

const post = <T>(path: string, body?: unknown) =>
  request<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });

export const api = {
  catalog: () => request<Catalog>("/api/catalog"),
  preview: (problem: string, params: Record<string, unknown>) =>
    post<PreviewResponse>(`/api/problems/${problem}/preview`, { params }),
  plan: (benchmark: BenchmarkRequest) => post<PlanSummary>("/api/benchmarks/plan", { request: benchmark }),
  jobs: () => request<{ jobs: JobSummary[] }>("/api/jobs").then((data) => data.jobs),
  job: (id: number) => request<JobDetail>(`/api/jobs/${id}`),
  /** The job's request in full; its type follows the job's kind, so pass a job already narrowed on `kind`. */
  jobRequest: <J extends JobDetail>(job: J) => request<J["request"]>(`/api/jobs/${job.id}/request`),
  rows: (id: number) => request<{ job_id: number; label: string; rows: BenchmarkRow[] }>(`/api/jobs/${id}/rows`),
  /** Every kept line of the job's log; `first` is the number of the first one. */
  logs: (id: number) => request<{ first: number; logs: LogLine[] }>(`/api/jobs/${id}/logs`),
  createJob: (kind: JobKind, body: unknown, title?: string, tag?: string) =>
    post<JobSummary>("/api/jobs", { kind, request: body, title, tag }),
  startGroup: (body: GroupStart) => post<{ jobs: JobSummary[] }>("/api/benchmarks/group", body),
  /** Cancel the waiting benchmarks of a tag and stop its running one. */
  stopGroup: (tag: string) => post<{ jobs: JobSummary[] }>("/api/benchmarks/group/stop", { tag }),
  /** Rerun the failed, cancelled and interrupted benchmarks of a tag. */
  rerunGroup: (tag: string) => post<{ jobs: JobSummary[] }>("/api/benchmarks/group/rerun", { tag }),
  /** Set the tag of a finished benchmark, or remove it with null. */
  setTag: (id: number, tag: string | null) => request<JobSummary>(`/api/jobs/${id}`, { method: "PATCH", body: JSON.stringify({ tag }) }),
  cancel: (id: number) => post<JobSummary>(`/api/jobs/${id}/cancel`),
  skip: (id: number) => post<JobSummary>(`/api/jobs/${id}/skip`),
  rerun: (id: number) => post<JobSummary>(`/api/jobs/${id}/rerun`),
  remove: (id: number) => request<void>(`/api/jobs/${id}`, { method: "DELETE" }),
  /** Delete those of `ids` that are finished jobs; the reply names the ones deleted. */
  clear: (ids: number[]) => post<{ deleted: number[] }>("/api/jobs/clear", { ids }),
  resetNumbering: () => post<void>("/api/jobs/reset-numbering"),
  cnf: (id: number, version: FormulaVersion, offset: number, limit: number) =>
    request<{ offset: number; lines: string[]; total: number }>(`/api/jobs/${id}/cnf?version=${version}&offset=${offset}&limit=${limit}`),
  rowCase: (id: number, index: number) => request<RowCase>(`/api/jobs/${id}/rows/${index}/case`),
  /** Slow for a large formula: the server simplifies it again, until `signal` aborts. */
  rowSimplified: (id: number, index: number, signal?: AbortSignal) => request<RowSimplified>(`/api/jobs/${id}/rows/${index}/simplified`, { signal }),
  rowCnf: (id: number, index: number, version: FormulaVersion = "original") => send(urls.rowCnf(id, index, version)).then((response) => reach(response.blob())),
  cnfFeatures: (sha256: string) => request<CnfFeatures>(`/api/cnf-features/${sha256}`),
  /** Read a manifest (already parsed) and clean its benchmarks; starts no job. */
  importManifest: (manifest: unknown) => post<ManifestImport>("/api/benchmarks/manifest", manifest),
  exportEstimate: (body: ExportRequest) => post<ExportEstimate>("/api/exports/estimate", body),
};

export const urls = {
  file: (id: number, name: string) => `/api/jobs/${id}/files/${name}`,
  /** A job's formula. The simplified one exists only when the instance has `simplified`. */
  cnf: (id: number, version: FormulaVersion) => `/api/jobs/${id}/files/instance.cnf${version === "simplified" ? "?version=simplified" : ""}`,
  exportCsv: (id: number) => `/api/jobs/${id}/export.csv`,
  exportMany: (ids: number[]) => `/api/export.csv?jobs=${ids.join(",")}`,
  exportZip: (id: number) => `/api/jobs/${id}/files/export.zip`,
  rowCnf: (id: number, index: number, version: FormulaVersion) => `/api/jobs/${id}/rows/${index}/cnf${version === "simplified" ? "?version=simplified" : ""}`,
  media: (name: string) => `/media/${name}`,
};
