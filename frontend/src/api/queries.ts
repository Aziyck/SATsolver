import { queryOptions, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { notifications } from "@mantine/notifications";
import { api, ApiError } from "./client";
import { mergeJobSnapshot, mergeRowsSnapshot, trackFetch, useLive } from "./live";
import type { JobKind, ProblemSpec, SolverSpec, StatSpec } from "./types";

export function useCatalog() {
  return useQuery({ queryKey: ["catalog"], queryFn: api.catalog, staleTime: Infinity });
}

export function useProblem(key: string | undefined): ProblemSpec | undefined {
  const { data } = useCatalog();
  return data?.problems.find((problem) => problem.key === key);
}

const NO_STATS: StatSpec[] = [];

/** The statistics the solvers report (labels, explanations, which ones are charted). Empty until the catalog has loaded. */
export function useStatSpecs(): readonly StatSpec[] {
  const { data } = useCatalog();
  return data?.stats ?? NO_STATS;
}

export function useSolverSpecs(): Record<string, SolverSpec> {
  const { data } = useCatalog();
  return Object.fromEntries((data?.solvers ?? []).map((solver) => [solver.key, solver]));
}

/** The detail of job `id`, for useQuery and useQueries alike; live events patch it (api/live.ts). */
export function jobOptions(id: number | null | undefined) {
  return queryOptions({
    queryKey: ["job", id],
    queryFn: async () => {
      const job = mergeJobSnapshot(await trackFetch(id as number, () => api.job(id as number)));
      useLive.getState().seedLogs(job.id, job.log_first, job.logs);
      return job;
    },
    enabled: typeof id === "number" && id > 0,
  });
}

export function useJob(id: number | null | undefined) {
  return useQuery(jobOptions(id));
}

/**
 * The row list of benchmark `id`, for useQuery and useQueries alike. Every fetch
 * of ["rows", id] must go through trackFetch: a row streamed while the request is
 * in flight is in neither the reply nor a cached list it could patch (A22).
 */
export function rowsOptions(id: number | null | undefined) {
  return queryOptions({
    queryKey: ["rows", id],
    queryFn: async () => mergeRowsSnapshot(id as number, await trackFetch(id as number, () => api.rows(id as number))),
    enabled: typeof id === "number" && id > 0,
  });
}

export function useRows(id: number | null | undefined) {
  return useQuery(rowsOptions(id));
}

function notifyError(title: string) {
  return (error: unknown) => {
    const message = error instanceof ApiError ? error.message : String(error);
    notifications.show({ color: "red", title, message });
  };
}

export function useCreateJob() {
  const upsertJob = useLive((state) => state.upsertJob);
  return useMutation({
    mutationFn: ({ kind, body, title }: { kind: JobKind; body: unknown; title?: string }) => api.createJob(kind, body, title),
    onSuccess: (job) => upsertJob(job),
  });
}

export function useJobActions() {
  const queryClient = useQueryClient();
  const upsertJob = useLive((state) => state.upsertJob);
  const removeJob = useLive((state) => state.removeJob);

  const cancel = useMutation({ mutationFn: api.cancel, onSuccess: upsertJob, onError: notifyError("Could not cancel") });
  const skip = useMutation({ mutationFn: api.skip, onSuccess: upsertJob, onError: notifyError("Could not skip") });
  const rerun = useMutation({ mutationFn: api.rerun, onSuccess: upsertJob, onError: notifyError("Could not rerun") });
  const forget = (id: number) => {
    removeJob(id);
    queryClient.removeQueries({ queryKey: ["job", id] });
    queryClient.removeQueries({ queryKey: ["rows", id] });
  };
  const remove = useMutation({ mutationFn: api.remove, onSuccess: (_data, id) => forget(id), onError: notifyError("Could not delete") });
  // One DELETE per job, not POST /api/jobs/clear: the clear endpoint knows only the kind, so it
  // would also delete the finished jobs that the page's search hides (#359).
  const clear = useMutation({
    mutationFn: async (ids: number[]) => {
      const results = await Promise.allSettled(
        ids.map(async (id) => {
          try {
            await api.remove(id);
          } catch (error) {
            // 404: another tab or a WebSocket event deleted it first, which is what the user wants.
            if (!(error instanceof ApiError && error.status === 404)) throw error;
          }
          forget(id);
        }),
      );
      const failed = results.filter((result): result is PromiseRejectedResult => result.status === "rejected");
      if (failed.length) throw new Error(`${failed.length} of ${ids.length} jobs were not deleted: ${failed[0].reason instanceof Error ? failed[0].reason.message : failed[0].reason}`);
    },
    onError: notifyError("Could not delete every job"),
  });
  const resetNumbering = useMutation({ mutationFn: api.resetNumbering, onError: notifyError("Could not restart the numbering") });
  return { cancel, skip, rerun, remove, clear, resetNumbering };
}
