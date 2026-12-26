import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { useLive } from "../api/live";
import { jobSummary } from "../api/wireSamples";
import type { Catalog } from "../api/types";
import { catalog } from "../test/catalog";
import { field } from "../test/fields";
import { renderWithApp } from "../test/render";
import { emptyDraft } from "../lib/benchmark";
import BenchmarkBuilder, { DRAFT_KEY } from "./BenchmarkBuilder";

const testCatalog = catalog({ solvers: [{ key: "cdcl", title: "CDCL", complete: true, summary: "", description: "", fields: [] }] });

afterEach(() => {
  vi.unstubAllGlobals();
  window.localStorage.clear();
});

it("says under Repeats that a repeat keeps the instance and takes a new solver seed (#603)", () => {
  vi.stubGlobal("fetch", async () => new Response("{}", { status: 404 }));
  renderWithApp(<BenchmarkBuilder />, { queryData: [[["catalog"], testCatalog]] });
  expect(screen.getByText(/A repeat runs the same instance with a new solver seed\..*wider seed range/)).toBeTruthy();
});

it("says that the benchmark seed is used for grids and for solvers without a seed (#660)", () => {
  vi.stubGlobal("fetch", async () => new Response("{}", { status: 404 }));
  renderWithApp(<BenchmarkBuilder />, { queryData: [[["catalog"], testCatalog]] });
  expect(screen.getByText("For grids and solvers without a seed")).toBeTruthy();
});

it("says in a solver entry that a blank random seed comes from the benchmark seed (#668)", () => {
  vi.stubGlobal("fetch", async () => new Response("{}", { status: 404 }));
  const seed = field({ name: "random_seed", label: "Random seed", kind: "seed", optional: true, placeholder: "random", benchmark_placeholder: "from the benchmark seed" });
  const seeded = catalog({ solvers: [{ ...testCatalog.solvers[0], fields: [seed] }] });
  renderWithApp(<BenchmarkBuilder />, { queryData: [[["catalog"], seeded]] });
  expect(screen.getByRole("textbox", { name: "Random seed" })).toHaveProperty("placeholder", "from the benchmark seed");
});

it("marks the name and the solver label that the server refused (#731)", async () => {
  const errors = { title: "broken character in the name", "solvers.0.label": "broken character in the label" };
  vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ message: "refused", errors }), { status: 422 }));
  renderWithApp(<BenchmarkBuilder />, { queryData: [[["catalog"], testCatalog]] });
  expect(await screen.findByText("broken character in the label")).toBeTruthy();
  expect(screen.getByRole("textbox", { name: "Solver label" }).getAttribute("aria-invalid")).toBe("true");
  expect(screen.getByRole("textbox", { name: "Name" }).getAttribute("aria-invalid")).toBe("true");
});

it("offers the tags in use and starts the benchmark with the typed tag, trimmed", async () => {
  const bodies: Array<Record<string, unknown>> = [];
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    if (url !== "/api/jobs") return new Promise<Response>(() => {}); // a refused plan would disable the Start button
    bodies.push(JSON.parse(String(init?.body)));
    return new Response(JSON.stringify({ message: "refused", errors: { tag: "the benchmarks run on PyPy" } }), { status: 422 });
  });
  useLive.getState().setJobs([{ ...jobSummary, id: 1, kind: "benchmark", tag: "encodings" }]);
  renderWithApp(<BenchmarkBuilder />, { queryData: [[["catalog"], testCatalog]] });
  const tag = screen.getByRole("textbox", { name: "Tag" });
  const start = screen.getByRole("button", { name: "Start benchmark" });

  fireEvent.click(start);
  await waitFor(() => expect(bodies).toHaveLength(1));
  expect(bodies[0].tag).toBeUndefined();
  await screen.findByText("the benchmarks run on PyPy", { selector: ".mantine-InputWrapper-error" }); // the Start button is free again

  fireEvent.click(tag);
  expect(screen.getByRole("option", { name: "encodings" })).toBeTruthy();
  fireEvent.change(tag, { target: { value: " new group " } });
  fireEvent.click(start);
  await waitFor(() => expect(bodies).toHaveLength(2));
  expect(bodies[1].tag).toBe("new group");
  expect(await screen.findByText("the benchmarks run on PyPy", { selector: ".mantine-InputWrapper-error" })).toBeTruthy();
});

it("keeps the typed tag when a preset loads from the menu", async () => {
  vi.stubGlobal("fetch", () => new Promise<Response>(() => {}));
  const preset = { key: "p", title: "Preset P", description: "", labels: [], cases: 1, runs: 1, request: {} } as unknown as Catalog["presets"][number];
  renderWithApp(<BenchmarkBuilder />, { queryData: [[["catalog"], { ...testCatalog, presets: [preset] }]] });
  fireEvent.change(screen.getByRole("textbox", { name: "Tag" }), { target: { value: "encodings" } });
  fireEvent.click(screen.getByRole("button", { name: "Load a preset" }));
  fireEvent.click(await screen.findByRole("menuitem", { name: /Preset P/ }));
  expect(screen.getByRole("textbox", { name: "Name" })).toHaveProperty("value", "Preset P");
  expect(screen.getByRole("textbox", { name: "Tag" })).toHaveProperty("value", "encodings");
});

it("selects the default of a field that a saved draft lacks, and sweeps it with the next choice (#829)", async () => {
  vi.stubGlobal("fetch", () => new Promise<Response>(() => {}));
  const implied = field({
    name: "implied_clauses", label: "Implied clauses", kind: "choice", default: "off", sweepable: true,
    choices: [{ value: "off", label: "Off", help: "" }, { value: "on", label: "On", help: "" }],
  });
  const problem = { key: "sudoku", title: "Sudoku", summary: "", description: "", category: "", image: null, result_view: "assignment" as const, graph_based: false, fields: [implied] };
  const withSudoku = { ...testCatalog, problems: [problem] };
  window.localStorage.setItem(DRAFT_KEY, JSON.stringify({ ...emptyDraft(withSudoku, "sudoku"), segments: [{}] }));
  renderWithApp(<BenchmarkBuilder />, { queryData: [[["catalog"], withSudoku]] });
  expect(screen.getByRole("checkbox", { name: "Off" })).toHaveProperty("checked", true);
  fireEvent.click(screen.getByRole("checkbox", { name: "On" }));
  expect(screen.getByRole("checkbox", { name: "Off" })).toHaveProperty("checked", true);
  expect(screen.getByRole("checkbox", { name: "On" })).toHaveProperty("checked", true);
});
