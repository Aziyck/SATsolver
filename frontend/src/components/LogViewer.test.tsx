import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, api } from "../api/client";
import { useLive } from "../api/live";
import type { LogLine } from "../api/types";
import { renderWithApp } from "../test/render";
import { LogViewer } from "./Display";

// jsdom lays out nothing, so the virtual list would show no line; give every element a size.
beforeEach(() => {
  vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(400);
  vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockReturnValue(600);
  useLive.setState({ logs: {} });
});
afterEach(() => vi.restoreAllMocks());

function shownLines(): string[] {
  return Array.from(document.querySelectorAll(".wz-line")).map((line) => line.lastChild?.textContent ?? "");
}

function appendLive(id: number, lines: LogLine[]) {
  act(() => useLive.getState().appendLogs(id, lines));
}

describe("LogViewer", () => {
  it("shows an error when the full log cannot be loaded", async () => {
    vi.spyOn(api, "logs").mockRejectedValue(new ApiError(404, "Job not found"));
    renderWithApp(<LogViewer jobId={1} initial={[["10:00:00", "start"]]} />);
    fireEvent.click(screen.getByRole("button", { name: "Load full log" }));
    expect(await screen.findByText(/Job not found/)).toBeTruthy();
    expect(shownLines()).toEqual(["start"]);
  });

  it("keeps showing live lines that arrive after the full log, without duplicates", async () => {
    appendLive(1, [["10:00:00", "a"], ["10:00:01", "b"]]);
    let resolve: (lines: LogLine[]) => void = () => undefined;
    vi.spyOn(api, "logs").mockReturnValue(new Promise((done) => (resolve = done)));
    renderWithApp(<LogViewer jobId={1} />);
    fireEvent.click(screen.getByRole("button", { name: "Load full log" }));
    // "c" streams in while the request is in flight, and the server's snapshot has it too.
    appendLive(1, [["10:00:02", "c"]]);
    await act(async () => resolve([["09:59:59", "older"], ["10:00:00", "a"], ["10:00:01", "b"], ["10:00:02", "c"]]));
    await waitFor(() => expect(shownLines()).toEqual(["older", "a", "b", "c"]));
    appendLive(1, [["10:00:03", "d"]]);
    await waitFor(() => expect(shownLines()).toEqual(["older", "a", "b", "c", "d"]));
  });

  it("shows the new job's log when the viewer switches jobs", async () => {
    vi.spyOn(api, "logs").mockResolvedValue([["10:00:00", "full of job 1"]]);
    const { rerender } = renderWithApp(<LogViewer jobId={1} initial={[["10:00:00", "job 1"]]} />);
    fireEvent.click(screen.getByRole("button", { name: "Load full log" }));
    await waitFor(() => expect(shownLines()).toEqual(["full of job 1"]));
    rerender(<LogViewer jobId={2} initial={[["10:00:00", "job 2"]]} />);
    await waitFor(() => expect(shownLines()).toEqual(["job 2"]));
  });
});
