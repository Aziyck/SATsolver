import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useLive } from "../api/live";
import type { ExportEstimate, ExportFile, JobDetail, JobSummary } from "../api/types";
import { benchmarkJobDetail, exportJobDetail, jobSummary } from "../api/wireSamples";
import { renderWithApp } from "../test/render";
import { ExportButtons } from "./ExportButtons";

function benchmark(id: number, partial: Partial<JobDetail> = {}): JobDetail {
  return { ...benchmarkJobDetail, id, label: `J${id}`, result: { cnf_features_version: 1 }, ...partial } as JobDetail;
}

function file(name: string, choice: string | null, in_zip: ExportFile["in_zip"], bytes: number): ExportFile {
  return { name, holds: `What ${name} holds.`, choice, in_zip, bytes, included: in_zip !== "optional" };
}

const ESTIMATE: ExportEstimate = {
  files: [
    file("runs.csv", null, "always", 2048),
    file("manifest.json", null, "always", 1024),
    file("instances.csv", "instances", "default", 1024),
    file("dictionary.json", "dictionary", "default", 512),
    file("README.md", "dictionary", "default", 512),
    file("cnf/<cnf_sha256>.cnf", "cnf", "optional", 10240),
  ],
  total_bytes: 5120,
  snapshot_bytes: 9000,
  runs: 8,
  formulas: 4,
  unknown_formulas: 0,
};

function exportSummary(id: number, partial: Partial<JobSummary> = {}): JobSummary {
  return {
    ...jobSummary,
    id,
    rev: 1,
    label: `J${id}`,
    kind: "export",
    title: "Export J1",
    status: "queued",
    progress: { current: null, total: null, message: "" },
    export: { jobs: [1], files: ["instances", "dictionary"] },
    outdated: false,
    ...partial,
  };
}

function renderButtons(jobIds: number[], details: JobDetail[], estimate: ExportEstimate | null = ESTIMATE) {
  const queryData: Array<[readonly unknown[], unknown]> = details.map((detail) => [["job", detail.id], detail]);
  if (estimate) queryData.push([["export-estimate", jobIds], estimate]);
  return renderWithApp(<ExportButtons jobIds={jobIds} hasRows />, { queryData });
}

function openExport() {
  fireEvent.click(screen.getByRole("button", { name: "Export" }));
}

async function openDialog() {
  openExport();
  fireEvent.click(await screen.findByRole("button", { name: "Extended export" }));
  return within(await screen.findByRole("dialog", { name: "Extended export" }));
}

beforeEach(() => useLive.getState().setJobs([]));
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

/** Records the address of every download the component starts. */
function spyDownloads(): string[] {
  const clicks: string[] = [];
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
    clicks.push(this.getAttribute("href") ?? "");
  });
  return clicks;
}

describe("the Export button", () => {
  it("shows the two buttons, and a second click hides them", async () => {
    renderButtons([1], [benchmark(1)]);
    expect(screen.queryByRole("link", { name: "Benchmark CSV" })).toBeNull();
    openExport();
    expect((await screen.findByRole("link", { name: "Benchmark CSV" })).getAttribute("href")).toBe("/api/jobs/1/export.csv");
    expect(await screen.findByRole("button", { name: "Extended export" })).toBeTruthy();
    openExport();
    await waitFor(() => expect(screen.queryByRole("link", { name: "Benchmark CSV" })).toBeNull());
  });

  it("hides the two buttons on a click anywhere else", async () => {
    renderButtons([1], [benchmark(1)]);
    openExport();
    await screen.findByRole("link", { name: "Benchmark CSV" });
    fireEvent.mouseDown(document.body);
    await waitFor(() => expect(screen.queryByRole("link", { name: "Benchmark CSV" })).toBeNull());
  });

  it("downloads the runs of the compared benchmarks together", async () => {
    renderButtons([1, 4], [benchmark(1), benchmark(4)]);
    openExport();
    expect((await screen.findByRole("link", { name: "Benchmark CSV" })).getAttribute("href")).toBe("/api/export.csv?jobs=1,4");
  });

  it("greys out Extended export and names the compared benchmark that has no CNF features", async () => {
    renderButtons([1, 4], [benchmark(1), benchmark(4, { result: null })]);
    openExport();
    const extended = await screen.findByRole("button", { name: "Extended export" });
    expect(extended.getAttribute("data-disabled")).not.toBeNull();
    fireEvent.click(extended);
    expect(screen.queryByRole("dialog", { name: "Extended export" })).toBeNull();
    fireEvent.mouseEnter(extended);
    expect(await screen.findByText("J4 has no CNF features: it ran before they were computed")).toBeTruthy();
  });

  it("greys out Extended export while the benchmark runs", async () => {
    renderButtons([1], [benchmark(1, { status: "running" })]);
    openExport();
    const extended = await screen.findByRole("button", { name: "Extended export" });
    fireEvent.mouseEnter(extended);
    expect(await screen.findByText("J1 is running: it can be exported once it has finished")).toBeTruthy();
  });
});

describe("the extended export dialog", () => {
  it("lists each file with its size, the defaults checked, and explains a file when its name is hovered", async () => {
    renderButtons([1], [benchmark(1)]);
    const dialog = await openDialog();
    expect(dialog.getByText("runs.csv")).toBeTruthy();
    expect(dialog.getByText("README.md")).toBeTruthy();
    // runs.csv and manifest.json have no checkbox; the dictionary's two files share one.
    expect(dialog.getAllByRole("checkbox")).toHaveLength(3);
    expect((dialog.getByRole("checkbox", { name: "instances.csv" }) as HTMLInputElement).checked).toBe(true);
    expect((dialog.getByRole("checkbox", { name: "dictionary.json README.md" }) as HTMLInputElement).checked).toBe(true);
    expect((dialog.getByRole("checkbox", { name: "cnf/<cnf_sha256>.cnf" }) as HTMLInputElement).checked).toBe(false);
    expect(dialog.getByText("10 KB")).toBeTruthy();
    fireEvent.mouseEnter(dialog.getByText("manifest.json"));
    expect(await screen.findByText("What manifest.json holds.")).toBeTruthy();
  });

  it("updates the total when a box changes", async () => {
    renderButtons([1], [benchmark(1)]);
    const dialog = await openDialog();
    expect(dialog.getByTestId("export-total").textContent).toBe("5.0 KB");
    fireEvent.click(dialog.getByRole("checkbox", { name: "cnf/<cnf_sha256>.cnf" }));
    expect(dialog.getByTestId("export-total").textContent).toBe("15 KB");
    fireEvent.click(dialog.getByRole("checkbox", { name: "instances.csv" }));
    expect(dialog.getByTestId("export-total").textContent).toBe("14 KB");
  });

  it("starts an export job, shows its progress and Stop, then downloads the zip and the mismatch count", async () => {
    const requests: unknown[] = [];
    vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
      requests.push([url, JSON.parse(String(init.body))]);
      return new Response(JSON.stringify(exportSummary(9, { export: { jobs: [1], files: ["instances", "dictionary", "cnf"] } })), { status: 201 });
    });
    const clicks = spyDownloads();
    const { queryClient } = renderButtons([1], [benchmark(1)]);
    const dialog = await openDialog();
    fireEvent.click(dialog.getByRole("checkbox", { name: "cnf/<cnf_sha256>.cnf" }));
    fireEvent.click(dialog.getByRole("button", { name: "Start export" }));

    expect(await dialog.findByRole("button", { name: "Stop" })).toBeTruthy();
    expect(requests).toEqual([["/api/jobs", { kind: "export", request: { jobs: [1], files: ["instances", "dictionary", "cnf"] } }]]);
    act(() => useLive.getState().upsertJob(exportSummary(9, { rev: 2, status: "running", progress: { current: 1, total: 4, message: "1/4 cases" } })));
    expect(dialog.getByText(/1 of 4 cases/)).toBeTruthy();
    expect(clicks).toEqual([]);

    act(() => {
      queryClient.setQueryData(["job", 9], { ...exportJobDetail, id: 9, label: "J9", result: { ...exportJobDetail.result, mismatched_cases: 2 } });
      useLive.getState().upsertJob(exportSummary(9, { rev: 3, status: "done", progress: { current: 4, total: 4, message: "4/4 cases" } }));
    });
    await waitFor(() => expect(clicks).toEqual(["/api/jobs/9/files/export.zip"]));
    expect(dialog.getByText(/2 cases did not match the stored formula or could not be rebuilt/)).toBeTruthy();
    expect(dialog.queryByRole("button", { name: "Stop" })).toBeNull();
  });

  it("words one mismatched case as the export job's page does", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify(exportSummary(6, { status: "done" })), { status: 201 }));
    spyDownloads();
    const detail = { ...exportJobDetail, id: 6, label: "J6", result: { ...exportJobDetail.result, mismatched_cases: 1 } } as JobDetail;
    renderButtons([1], [benchmark(1), detail]);
    const dialog = await openDialog();
    fireEvent.click(dialog.getByRole("button", { name: "Start export" }));
    expect(await dialog.findByText(/1 case did not match the stored formula or could not be rebuilt/)).toBeTruthy();
  });

  it("links the done export that the same data matches, and downloads its zip", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify(exportSummary(6, { status: "done" })), { status: 201 }));
    const clicks = spyDownloads();
    renderButtons([1], [benchmark(1), { ...exportJobDetail, id: 6, label: "J6" } as JobDetail]);
    const dialog = await openDialog();
    fireEvent.click(dialog.getByRole("button", { name: "Start export" }));
    expect((await dialog.findByRole("link", { name: "J6" })).getAttribute("href")).toBe("/jobs/6");
    await waitFor(() => expect(clicks).toEqual(["/api/jobs/6/files/export.zip"]));
    // Each click downloads again, also when the server names the same done job.
    fireEvent.click(dialog.getByRole("button", { name: "Start export" }));
    await waitFor(() => expect(clicks).toEqual(["/api/jobs/6/files/export.zip", "/api/jobs/6/files/export.zip"]));
  });

  it("keeps a running export when the dialog closes, and still downloads its zip", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify(exportSummary(9)), { status: 201 }));
    const clicks = spyDownloads();
    const { queryClient } = renderButtons([1], [benchmark(1)]);
    let dialog = await openDialog();
    fireEvent.click(dialog.getByRole("button", { name: "Start export" }));
    await dialog.findByRole("button", { name: "Stop" });
    fireEvent.click(dialog.getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Extended export" })).toBeNull());

    act(() => {
      queryClient.setQueryData(["job", 9], { ...exportJobDetail, id: 9, label: "J9" });
      useLive.getState().upsertJob(exportSummary(9, { rev: 2, status: "done" }));
    });
    await waitFor(() => expect(clicks).toEqual(["/api/jobs/9/files/export.zip"]));
    dialog = await openDialog();
    expect(dialog.getByText(/is done: its zip is downloading/)).toBeTruthy();
    expect(clicks).toHaveLength(1);
  });

  it("does not wait for good when a compared benchmark cannot be loaded", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ detail: "Job not found" }), { status: 404 }));
    renderButtons([1, 4], [benchmark(1)]);
    openExport();
    const extended = await screen.findByRole("button", { name: "Extended export" });
    fireEvent.mouseEnter(extended);
    expect(await screen.findByText("J4 could not be loaded: it may have been deleted")).toBeTruthy();
  });

  it("lists earlier exports of the same choice and marks an outdated one", async () => {
    useLive.getState().setJobs([
      exportSummary(5, { status: "done", outdated: true }),
      exportSummary(7, { status: "done", export: { jobs: [1], files: ["instances"] } }),
    ]);
    renderButtons([1], [benchmark(1)]);
    const dialog = await openDialog();
    expect(dialog.getByRole("link", { name: "J5" }).getAttribute("href")).toBe("/jobs/5");
    expect(dialog.getByText("outdated")).toBeTruthy();
    // J7 holds other files.
    expect(dialog.queryByRole("link", { name: "J7" })).toBeNull();
  });
});
