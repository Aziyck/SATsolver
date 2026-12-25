import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { JobSummary } from "../api/types";
import { jobSummary } from "../api/wireSamples";
import { renderWithApp } from "../test/render";
import { JobCard } from "./JobsDrawer";

const running = { ...jobSummary, status: "running", result_status: null } as JobSummary;

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("JobCard", () => {
  it("keeps the Cancel button out of the open button (#455)", () => {
    const error = vi.spyOn(console, "error").mockImplementation(() => {});
    const { container } = renderWithApp(<JobCard job={running} onOpen={() => {}} />);
    // React names the nesting in a console error; the DOM check is the real rule.
    expect(error.mock.calls.flat().join(" ")).not.toMatch(/cannot (contain|be a descendant of)/);
    expect(container.querySelector("button button")).toBeNull();
    expect(screen.getAllByRole("button").map((button) => button.getAttribute("aria-label"))).toEqual(["Open J7", "Cancel J7"]);
  });

  it("opens the job on a click on the card, and cancels without opening it", async () => {
    const calls: string[] = [];
    vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
      calls.push(`${init?.method ?? "GET"} ${url}`);
      return new Response(JSON.stringify({ ...running, status: "cancelled" }), { status: 200 });
    });
    const onOpen = vi.fn();
    renderWithApp(<JobCard job={running} onOpen={onOpen} />);

    fireEvent.click(screen.getByLabelText("Cancel J7"));
    await waitFor(() => expect(calls).toEqual(["POST /api/jobs/7/cancel"]));
    expect(onOpen).not.toHaveBeenCalled();

    fireEvent.click(screen.getByLabelText("Open J7"));
    expect(onOpen).toHaveBeenCalledTimes(1);
  });

  it("shows no Cancel button on a finished job", () => {
    renderWithApp(<JobCard job={jobSummary as JobSummary} onOpen={() => {}} />);
    expect(screen.queryByLabelText("Cancel J7")).toBeNull();
  });

  it("shows the tag as a badge", () => {
    renderWithApp(<JobCard job={{ ...running, tag: "encodings" }} onOpen={() => {}} />);
    expect(screen.getByTitle("Tag: encodings").textContent).toBe("encodings");
  });
});
