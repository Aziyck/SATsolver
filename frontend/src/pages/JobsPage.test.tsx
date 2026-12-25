import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { applyEvents, useLive } from "../api/live";
import type { JobSummary } from "../api/types";
import { jobSummary } from "../api/wireSamples";
import { isActive } from "../lib/status";
import { renderWithApp } from "../test/render";
import JobsPage from "./JobsPage";

function job(id: number, partial: Partial<JobSummary> = {}): JobSummary {
  return { ...jobSummary, id, rev: 1, label: `J${id}`, title: `Job ${id}`, ...partial } as JobSummary;
}

/**
 * Stub the server: POST /api/jobs/clear deletes the finished jobs among `ids`, as
 * JobManager.clear_finished does, except those in `gone` (another tab deleted them first).
 * Each call is logged with its body, so a test sees it.
 */
function stubServer(gone: number[] = []) {
  const calls: string[] = [];
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    calls.push(`${init?.method ?? "GET"} ${url} ${init?.body ?? ""}`.trim());
    const { ids } = JSON.parse(String(init?.body ?? "{}")) as { ids: number[] };
    const deleted = ids.filter((id) => !gone.includes(id) && !isActive(useLive.getState().jobs[id].status));
    return new Response(JSON.stringify({ deleted }), { status: 200 });
  });
  return calls;
}

beforeEach(() => useLive.setState({ loaded: false, jobs: {}, deleted: {} }));
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("Delete finished", () => {
  it("deletes exactly the finished jobs the search leaves in the list", async () => {
    const calls = stubServer();
    // J7 is the one finished export that matches "J7". J17 matches too but still runs.
    // J8 is a finished export the search hides. J9 is a finished solve.
    useLive.getState().setJobs([
      job(7, { kind: "export" }),
      job(17, { kind: "export", status: "running", result_status: null }),
      job(8, { kind: "export" }),
      job(9, { kind: "solve" }),
    ]);
    renderWithApp(<JobsPage />);
    fireEvent.click(screen.getByText("Exports"));
    fireEvent.change(screen.getByLabelText("Search jobs"), { target: { value: "J7" } });

    const button = screen.getByRole("button", { name: /Delete finished/ });
    expect(button.textContent).toContain("Delete finished (1)");
    fireEvent.click(button);

    await waitFor(() => expect(Object.keys(useLive.getState().jobs).sort()).toEqual(["17", "8", "9"]));
    expect(calls).toEqual(['POST /api/jobs/clear {"ids":[7]}']);
  });

  it("deletes every finished job of the kind when no search is set", async () => {
    const calls = stubServer();
    useLive.getState().setJobs([job(7, { kind: "export" }), job(8, { kind: "export" }), job(9, { kind: "solve" })]);
    renderWithApp(<JobsPage />);
    fireEvent.click(screen.getByText("Exports"));
    fireEvent.click(screen.getByRole("button", { name: /Delete finished \(2\)/ }));

    await waitFor(() => expect(Object.keys(useLive.getState().jobs)).toEqual(["9"]));
    expect(calls).toEqual(['POST /api/jobs/clear {"ids":[8,7]}']);
  });

  it("drops from the list only the jobs the server deleted", async () => {
    stubServer([8]);
    useLive.getState().setJobs([job(7), job(8), job(9)]);
    renderWithApp(<JobsPage />);
    fireEvent.click(screen.getByRole("button", { name: /Delete finished \(3\)/ }));

    // J8 went in another tab: its own deleted event removes it from this list.
    await waitFor(() => expect(Object.keys(useLive.getState().jobs)).toEqual(["8"]));
  });
});

describe("Restart numbering", () => {
  const restart = async (connected: boolean) => {
    vi.stubGlobal("fetch", async () => new Response(null, { status: 204 }));
    useLive.setState({ connected, loaded: true, deleted: { 1: true } });
    const { queryClient } = renderWithApp(<JobsPage />, { queryData: [[["case", 1, 0], { problem: "the old J1" }]] });
    fireEvent.click(screen.getByRole("button", { name: "Restart numbering" }));
    fireEvent.click(await screen.findByRole("button", { name: "Restart at J1" }));
    await waitFor(() => expect(queryClient.getMutationCache().getAll().map((mutation) => mutation.state.status)).toEqual(["success"]));
    return queryClient;
  };
  afterEach(() => useLive.setState({ connected: false }));

  it("leaves the record of deleted jobs to the live event, not to the reply (#418)", async () => {
    const queryClient = await restart(true);
    expect(useLive.getState().deleted).toEqual({ 1: true });

    applyEvents([{ type: "numbering_reset" }], queryClient);
    expect(useLive.getState().deleted).toEqual({});
  });

  it("shows the new J1 in a tab without a connection, which gets no live event", async () => {
    const queryClient = await restart(false);
    expect(queryClient.getQueryData(["case", 1, 0])).toBeUndefined();
    act(() => useLive.getState().upsertJob(job(1, { title: "the new J1" })));
    expect(screen.getByText("the new J1")).toBeTruthy();
  });
});

describe("Cancel", () => {
  it("puts the new status into the open job's detail without a live event (#418)", async () => {
    const running = job(1, { status: "running" });
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ ...running, rev: 2, status: "cancelling" }), { status: 200 }));
    useLive.getState().setJobs([running]);
    const { queryClient } = renderWithApp(<JobsPage />, { queryData: [[["job", 1], { ...running, logs: [] }]] });
    fireEvent.click(screen.getByRole("button", { name: "Cancel J1" }));

    await waitFor(() => expect(queryClient.getQueryData(["job", 1])).toMatchObject({ status: "cancelling" }));
    expect(useLive.getState().jobs[1].status).toBe("cancelling");
  });
});

describe("the tag", () => {
  it("shows as a badge, and the search matches it", () => {
    useLive.getState().setJobs([job(1, { kind: "benchmark", tag: "Encodings" }), job(2, { kind: "benchmark", tag: null })]);
    renderWithApp(<JobsPage />);
    expect(screen.getByTitle("Tag: Encodings")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Search jobs"), { target: { value: "encod" } });
    expect(screen.getByText("Job 1")).toBeTruthy();
    expect(screen.queryByText("Job 2")).toBeNull();
  });
});
