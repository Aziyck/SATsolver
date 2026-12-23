import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useLive } from "../api/live";
import type { JobDetail, JobSummary } from "../api/types";
import { exportJobDetail, jobSummary } from "../api/wireSamples";
import { renderWithApp } from "../test/render";
import { ExportJobPanel } from "./ExportJobPanel";

function exportJob(partial: Partial<JobDetail> = {}): JobDetail {
  return {
    ...exportJobDetail,
    id: 9,
    label: "J9",
    request: { jobs: [7, 8], files: ["instances", "dictionary"] },
    export: { jobs: [7, 8], files: ["instances", "dictionary"] },
    outdated: false,
    result: { fingerprint: "0".repeat(64), files: ["runs.csv", "manifest.json", "instances.csv", "dictionary.json", "README.md"], cases: 3, runs: 6, mismatched_cases: 0 },
    ...partial,
  } as JobDetail;
}

function summary(id: number, partial: Partial<JobSummary> = {}): JobSummary {
  return { ...jobSummary, id, rev: 1, label: `J${id}`, ...partial } as JobSummary;
}

function renderPanel(job: JobDetail, listed: JobSummary[] = [summary(7, { kind: "benchmark" }), summary(9, { kind: "export" })]) {
  useLive.getState().setJobs(listed);
  return renderWithApp(<ExportJobPanel jobId={job.id} onDeleted={() => undefined} />, { queryData: [[["job", job.id], job]] });
}

beforeEach(() => useLive.setState({ loaded: false, jobs: {} }));
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("the export job's page", () => {
  it("links the benchmarks it came from and shows a deleted one as deleted", () => {
    renderPanel(exportJob());
    expect(screen.getByRole("link", { name: "J7" }).getAttribute("href")).toBe("/benchmarks/7");
    // J8 is not in the job list: it was deleted, so it is no link.
    expect(screen.queryByRole("link", { name: /J8/ })).toBeNull();
    expect(screen.getByText("J8 (deleted)")).toBeTruthy();
  });

  it("names no source deleted before the job list has loaded", () => {
    // A create or rerun reply can list the export itself before the server's job list arrives.
    useLive.setState({ loaded: false, jobs: { 9: summary(9, { kind: "export" }) } });
    renderWithApp(<ExportJobPanel jobId={9} onDeleted={() => undefined} />, { queryData: [[["job", 9], exportJob()]] });
    expect(screen.queryByText(/deleted/)).toBeNull();
    expect(screen.getByRole("link", { name: "J8" })).toBeTruthy();
  });

  it("explains instead of rerunning an export whose source was deleted", () => {
    const calls: string[] = [];
    vi.stubGlobal("fetch", async (url: string) => {
      calls.push(url);
      return new Response("{}", { status: 201 });
    });
    renderPanel(exportJob({ outdated: true }));
    const rerun = screen.getByRole("button", { name: "Rerun" });
    expect(rerun.getAttribute("aria-disabled")).toBe("true");
    fireEvent.click(rerun);
    expect(calls).toEqual([]);
  });

  it("lists the files of the zip and offers it for download once done", () => {
    renderPanel(exportJob());
    expect(screen.getByText("runs.csv, manifest.json, instances.csv, dictionary.json, README.md")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Download zip" }).getAttribute("href")).toBe("/api/jobs/9/files/export.zip");
  });

  it("lists the chosen files while the zip is not made yet, and has no download", () => {
    renderPanel(exportJob({ status: "running", result: null, progress: { current: 1, total: 3, message: "" } }));
    expect(screen.getByText("instances, dictionary")).toBeTruthy();
    expect(screen.queryByRole("link", { name: "Download zip" })).toBeNull();
    expect(screen.getByText("1 of 3 cases")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Stop" })).toBeTruthy();
  });

  it("marks an outdated export", () => {
    renderPanel(exportJob({ outdated: true }));
    expect(screen.getByText("outdated")).toBeTruthy();
  });

  it("does not mark an export that is up to date", () => {
    renderPanel(exportJob());
    expect(screen.queryByText("outdated")).toBeNull();
  });

  it("shows the count of the mismatched cases", () => {
    renderPanel(exportJob({ result: { fingerprint: "0".repeat(64), files: ["runs.csv", "manifest.json"], cases: 3, runs: 6, mismatched_cases: 2 } }));
    expect(screen.getByText(/2 cases did not match the stored formula or could not be rebuilt/)).toBeTruthy();
  });

  it("reruns the export and deletes it through the job endpoints", async () => {
    const calls: string[] = [];
    vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
      calls.push(`${init.method ?? "GET"} ${url}`);
      if (init.method === "DELETE") return new Response(null, { status: 204 });
      return new Response(JSON.stringify(summary(10, { kind: "export" })), { status: 201 });
    });
    renderPanel(exportJob(), [summary(7, { kind: "benchmark" }), summary(8, { kind: "benchmark" }), summary(9, { kind: "export" })]);
    fireEvent.click(screen.getByRole("button", { name: "Rerun" }));
    await waitFor(() => expect(calls).toContain("POST /api/jobs/9/rerun"));
    fireEvent.click(screen.getByRole("button", { name: "Delete job" }));
    await waitFor(() => expect(calls).toContain("DELETE /api/jobs/9"));
  });
});
