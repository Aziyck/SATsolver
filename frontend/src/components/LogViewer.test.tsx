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

/** Live lines as the WebSocket numbers them: [number, text], all in the same second. */
function appendLive(id: number, lines: Array<[number, string]>) {
  act(() => useLive.getState().appendLogs(id, lines.map(([n, text]) => ({ n, line: ["10:00:00", text] as LogLine, synthetic: text.startsWith("... ") }))));
}

function fullLog(first: number, texts: string[]) {
  return { first, logs: texts.map((text): LogLine => ["10:00:00", text]) };
}

describe("LogViewer", () => {
  it("shows an error when the full log cannot be loaded", async () => {
    vi.spyOn(api, "logs").mockRejectedValue(new ApiError(404, "Job not found"));
    renderWithApp(<LogViewer jobId={1} initial={[["10:00:00", "start"]]} />);
    fireEvent.click(screen.getByRole("button", { name: "Load full log" }));
    expect(await screen.findByText(/Job not found/)).toBeTruthy();
    expect(shownLines()).toEqual(["start"]);
  });

  it("appends the live lines numbered after the full log, each once", async () => {
    appendLive(1, [[1, "tick"], [2, "tick"]]);
    let resolve: (log: ReturnType<typeof fullLog>) => void = () => undefined;
    vi.spyOn(api, "logs").mockReturnValue(new Promise((done) => (resolve = done)));
    renderWithApp(<LogViewer jobId={1} />);
    fireEvent.click(screen.getByRole("button", { name: "Load full log" }));
    // Line 3 streams in while the request is in flight, and the server's snapshot has it too.
    appendLive(1, [[3, "tick"]]);
    await act(async () => resolve(fullLog(1, ["tick", "tick", "tick"])));
    await waitFor(() => expect(shownLines()).toEqual(["tick", "tick", "tick"]));
    // Same second and text as the lines before it, but a new line.
    appendLive(1, [[4, "tick"]]);
    await waitFor(() => expect(shownLines()).toEqual(["tick", "tick", "tick", "tick"]));
  });

  it("drops the held-back notice for lines the full log has, and counts only the missing ones in a later one", async () => {
    appendLive(1, [[1, "a"], [3, "... 2 more log lines (open the full log to see them)"], [4, "d"]]);
    vi.spyOn(api, "logs").mockResolvedValue(fullLog(1, ["a", "b", "c", "d"]));
    renderWithApp(<LogViewer jobId={1} />);
    fireEvent.click(screen.getByRole("button", { name: "Load full log" }));
    await waitFor(() => expect(shownLines()).toEqual(["a", "b", "c", "d"]));
    // The server held back lines 4 to 6; the full log has line 4.
    appendLive(1, [[6, "... 3 more log lines (open the full log to see them)"], [7, "g"]]);
    await waitFor(() => expect(shownLines()).toEqual(["a", "b", "c", "d", "... 2 more log lines (open the full log to see them)", "g"]));
  });

  it("shows the new job's log when the viewer switches jobs", async () => {
    vi.spyOn(api, "logs").mockResolvedValue(fullLog(1, ["full of job 1"]));
    const { rerender } = renderWithApp(<LogViewer jobId={1} initial={[["10:00:00", "job 1"]]} />);
    fireEvent.click(screen.getByRole("button", { name: "Load full log" }));
    await waitFor(() => expect(shownLines()).toEqual(["full of job 1"]));
    rerender(<LogViewer jobId={2} initial={[["10:00:00", "job 2"]]} />);
    await waitFor(() => expect(shownLines()).toEqual(["job 2"]));
  });

  it("loads the full log again when a reconnect drops the live lines, as a restarted server numbers from 1 again", async () => {
    appendLive(1, [[100, "old 100"]]);
    const logs = vi.spyOn(api, "logs").mockResolvedValueOnce(fullLog(99, ["old 99", "old 100"])).mockResolvedValue(fullLog(1, ["old 100", "end"]));
    renderWithApp(<LogViewer jobId={1} />);
    fireEvent.click(screen.getByRole("button", { name: "Load full log" }));
    await waitFor(() => expect(shownLines()).toEqual(["old 99", "old 100"]));
    act(() => useLive.getState().setJobs([]));
    await waitFor(() => expect(shownLines()).toEqual(["old 100", "end"]));
    expect(logs).toHaveBeenCalledTimes(2);
  });
});
