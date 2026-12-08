import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useLive } from "../api/live";
import type { JobSummary } from "../api/types";
import { jobSummary } from "../api/wireSamples";
import { isActive } from "../lib/status";
import { renderWithApp } from "../test/render";
import JobsPage from "./JobsPage";

function job(id: number, partial: Partial<JobSummary> = {}): JobSummary {
  return { ...jobSummary, id, rev: 1, label: `J${id}`, title: `Job ${id}`, ...partial } as JobSummary;
}

/**
 * Stub the server: a DELETE removes one job; POST /api/jobs/clear removes every finished job of
 * the given kinds, as JobManager.clear_finished does. Each call is logged, so a test sees it.
 */
function stubServer(deleteStatus: Record<string, number> = {}) {
  const calls: string[] = [];
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    calls.push(`${method} ${url}`);
    if (method === "DELETE") {
      const status = deleteStatus[url] ?? 204;
      return new Response(status === 204 ? null : JSON.stringify({ detail: "refused" }), { status });
    }
    const { kinds } = JSON.parse(String(init?.body ?? "{}")) as { kinds: string[] | null };
    const deleted = Object.values(useLive.getState().jobs)
      .filter((j) => !isActive(j.status) && (!kinds || kinds.includes(j.kind)))
      .map((j) => j.id);
    return new Response(JSON.stringify({ deleted }), { status: 200 });
  });
  return calls;
}

beforeEach(() => useLive.setState({ loaded: false, jobs: {} }));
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
    expect(calls.filter((call) => call.startsWith("DELETE") || call.includes("/clear"))).toEqual(["DELETE /api/jobs/7"]);
  });

  it("deletes every finished job of the kind when no search is set", async () => {
    const calls = stubServer();
    useLive.getState().setJobs([job(7, { kind: "export" }), job(8, { kind: "export" }), job(9, { kind: "solve" })]);
    renderWithApp(<JobsPage />);
    fireEvent.click(screen.getByText("Exports"));
    fireEvent.click(screen.getByRole("button", { name: /Delete finished \(2\)/ }));

    await waitFor(() => expect(Object.keys(useLive.getState().jobs)).toEqual(["9"]));
    expect(calls.filter((call) => call.startsWith("DELETE") || call.includes("/clear")).sort()).toEqual(["DELETE /api/jobs/7", "DELETE /api/jobs/8"]);
  });

  it("counts a job that is already gone as deleted and keeps one the server refused", async () => {
    stubServer({ "/api/jobs/8": 404, "/api/jobs/9": 409 });
    useLive.getState().setJobs([job(7), job(8), job(9)]);
    renderWithApp(<JobsPage />);
    fireEvent.click(screen.getByRole("button", { name: /Delete finished \(3\)/ }));

    await waitFor(() => expect(Object.keys(useLive.getState().jobs)).toEqual(["9"]));
  });
});
