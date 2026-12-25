import { QueryClient, queryOptions, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { notifications } from "@mantine/notifications";
import { api, ApiError } from "./client";
import { applyEvents, useLive } from "./live";
import type { JobKind, JobSummary, ProblemSpec, SolverSpec, StatSpec } from "./types";

export function createQueryClient(): QueryClient {
  // The server is usually on this machine: a browser that reports "offline" can still reach it (#758).
  // "always" turns refetchOnReconnect off; it stays on for a server on another computer (--host).
  return new QueryClient({
    defaultOptions: {
      queries: { networkMode: "always", refetchOnReconnect: true, refetchOnWindowFocus: false, retry: 1 },
      mutations: { networkMode: "always" },
    },
  });
}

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

/**
 * A page that is still open when its job is deleted fetches the job again (its cache entry was
 * removed). The answer is known, so the fetch fails here without a request that logs a 404 (#363).
 */
function refuseDeleted(id: number) {
  if (useLive.getState().deleted[id]) throw new ApiError(404, `Job ${id} was deleted`);
}

/** The detail of job `id`, for useQuery and useQueries alike; live events patch it (api/live.ts). */
export function jobOptions(id: number | null | undefined) {
  return queryOptions({
    queryKey: ["job", id],
    queryFn: async () => {
      refuseDeleted(id as number);
      return api.job(id as number);
    },
    enabled: typeof id === "number" && id > 0,
  });
}

export function useJob(id: number | null | undefined) {
  return useQuery(jobOptions(id));
}

/** The row list of benchmark `id`, for useQuery and useQueries alike; live events patch it (api/live.ts). */
export function rowsOptions(id: number | null | undefined) {
  return queryOptions({
    queryKey: ["rows", id],
    queryFn: async () => {
      refuseDeleted(id as number);
      return api.rows(id as number);
    },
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
    mutationFn: ({ kind, body, title, tag }: { kind: JobKind; body: unknown; title?: string; tag?: string }) => api.createJob(kind, body, title, tag),
    onSuccess: (job) => upsertJob(job),
  });
}

export function useStartGroup() {
  const upsertJob = useLive((state) => state.upsertJob);
  // No notification: the dialog shows a refusal, and stays open.
  return useMutation({ mutationFn: api.startGroup, onSuccess: ({ jobs }) => jobs.forEach(upsertJob) });
}

/** Stop all and Rerun unfinished of one tag group. */
export function useGroupAction() {
  const queryClient = useQueryClient();
  // No notification: the section of the tag shows a refusal.
  return useMutation({
    mutationFn: ({ action, tag }: { action: "stopGroup" | "rerunGroup"; tag: string }) => api[action](tag),
    onSuccess: async ({ jobs }, { action }) => {
      applyEvents(jobs.map((job) => ({ type: "job" as const, job })), queryClient);
      // A rerun also takes the tag off the old benchmarks, which the reply does not name. Without a
      // connection no event brings them (#418). A failure here is not one of the rerun: the next hello brings the list.
      if (action === "rerunGroup" && !useLive.getState().connected) {
        const list = await api.jobs().catch(() => []);
        applyEvents(list.map((job) => ({ type: "job" as const, job })), queryClient);
      }
    },
  });
}

export function useJobActions() {
  const queryClient = useQueryClient();
  const upsertJob = useLive((state) => state.upsertJob);
  const removeJob = useLive((state) => state.removeJob);

  // As the live event does: a job page reads the detail, and a tab without a connection gets no event (#418).
  const patchJob = (job: JobSummary) => applyEvents([{ type: "job", job }], queryClient);
  const cancel = useMutation({ mutationFn: api.cancel, onSuccess: patchJob, onError: notifyError("Could not cancel") });
  const skip = useMutation({ mutationFn: api.skip, onSuccess: patchJob, onError: notifyError("Could not skip") });
  const rerun = useMutation({
    mutationFn: api.rerun,
    onSuccess: (job, id) => {
      upsertJob(job);
      // The tag moved to the new benchmark. Without a connection no event says so of the old one (#418).
      const old = useLive.getState().jobs[id];
      if (job.tag && old) patchJob({ ...old, tag: null });
    },
    onError: notifyError("Could not rerun"),
  });
  // No notification: the Tag field shows the message. The page reads the tag from the job detail, which the live
  // event patches; the refetch brings it when the connection is down, and the save is pending until then.
  const setTag = useMutation({
    mutationFn: ({ id, tag }: { id: number; tag: string | null }) => api.setTag(id, tag),
    onSuccess: (job) => {
      upsertJob(job);
      return queryClient.invalidateQueries({ queryKey: ["job", job.id], exact: true });
    },
  });
  const forget = (id: number) => {
    removeJob(id);
    queryClient.removeQueries({ queryKey: ["job", id] });
    queryClient.removeQueries({ queryKey: ["rows", id] });
  };
  const remove = useMutation({ mutationFn: api.remove, onSuccess: (_data, id) => forget(id), onError: notifyError("Could not delete") });
  // The ids of the jobs that the list shows, so a search keeps the hidden jobs (#359), in one
  // request (#367). The server skips an id that another tab deleted first.
  const clear = useMutation({
    mutationFn: (ids: number[]) => api.clear(ids),
    onSuccess: ({ deleted }) => deleted.forEach(forget),
    onError: notifyError("Could not delete the finished jobs"),
  });
  // The numbering_reset live event clears what the browser holds under the old numbers, in order with
  // the other events. A tab without a connection does not get it, and would refuse the new J1 as a
  // deleted job (#418).
  const resetNumbering = useMutation({
    mutationFn: api.resetNumbering,
    onSuccess: () => {
      if (!useLive.getState().connected) applyEvents([{ type: "numbering_reset" }], queryClient);
    },
    onError: notifyError("Could not restart the numbering"),
  });
  return { cancel, skip, rerun, setTag, remove, clear, resetNumbering };
}
