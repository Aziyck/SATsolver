import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { useLive } from "../api/live";
import { benchmarkSimplify, jobSummary } from "../api/wireSamples";
import type { Catalog } from "../api/types";
import { catalog, SIMPLIFY, SWITCHES } from "../test/catalog";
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

it("ticks the simplify values before the solvers, explains each, and leaves the switches out of a solver entry", async () => {
  const bodies: Array<{ request: { simplify?: string[] } }> = [];
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    if (url !== "/api/jobs") return new Promise<Response>(() => {});
    bodies.push(JSON.parse(String(init?.body)));
    return new Response(JSON.stringify({ message: "refused", errors: { simplify: "is refused" } }), { status: 422 });
  });
  const withSwitches = catalog({ solvers: [{ ...testCatalog.solvers[0], fields: SWITCHES }] });
  renderWithApp(<BenchmarkBuilder />, { queryData: [[["catalog"], withSwitches]] });
  const tick = (name: string) => screen.getByRole("checkbox", { name });
  expect(screen.getByText("Simplify the formula").compareDocumentPosition(screen.getByText("Solvers")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  for (const help of ["As it is.", "Forced values.", "Both steps."]) expect(screen.getByText(help)).toBeTruthy();
  expect(screen.queryByText("Simplify first")).toBeNull();

  // One value stays ticked.
  fireEvent.click(tick("Off"));
  expect(tick("Off")).toHaveProperty("checked", true);
  fireEvent.click(tick("Basic + Probing"));
  fireEvent.click(tick("Basic"));
  fireEvent.click(screen.getByRole("button", { name: "Start benchmark" }));
  await waitFor(() => expect(bodies).toHaveLength(1));
  expect(bodies[0].request.simplify).toEqual(["off", "basic", "all"]);
  expect(await screen.findByText("is refused")).toBeTruthy();
});

it("offers Best for each solver, and says when a solver runs once because it equals another tick", async () => {
  // Best equals Basic here, so a third tick adds no run.
  const solvers = ["CDCL, off", "CDCL, basic (best for each solver)"];
  vi.stubGlobal("fetch", async (url: string) => {
    if (url !== "/api/benchmarks/plan") return new Promise<Response>(() => {});
    return new Response(JSON.stringify({ cases: 3, runs: 3 * solvers.length, solvers, rules: [], largest: null, total_clauses: null, sample: [], seed: 1, workers: 1, measure_memory: false }));
  });
  const withBest = catalog({
    solvers: [{ ...testCatalog.solvers[0], fields: SWITCHES }],
    benchmark_simplify: { ...benchmarkSimplify, switches: SIMPLIFY.switches },
  });
  renderWithApp(<BenchmarkBuilder />, { queryData: [[["catalog"], withBest]] });
  fireEvent.click(screen.getByRole("checkbox", { name: "Best for each solver" }));
  expect(await screen.findByText(/3 cases x 1 solver x 2 simplify values$/)).toBeTruthy();
  fireEvent.click(screen.getByRole("checkbox", { name: "Basic" }));
  expect(await screen.findByText(/3 simplify values, without repeats of an equal setting/)).toBeTruthy();
});

it("keeps the ticks of a form saved before them when a solver is added (its entries hold the switches)", async () => {
  vi.stubGlobal("fetch", () => new Promise<Response>(() => {}));
  const withSwitches = catalog({ solvers: [{ ...testCatalog.solvers[0], fields: SWITCHES }] });
  const { simplify: _ticks, ...old } = emptyDraft(withSwitches);
  window.localStorage.setItem(DRAFT_KEY, JSON.stringify({ ...old, solvers: [{ ...old.solvers[0], options: { simplify: true, simplify_probing: true } }] }));
  renderWithApp(<BenchmarkBuilder />, { queryData: [[["catalog"], withSwitches]] });
  const ticks = () => ["Off", "Basic", "Basic + Probing"].map((name) => (screen.getByRole("checkbox", { name }) as HTMLInputElement).checked);
  expect(ticks()).toEqual([false, false, true]);
  fireEvent.click(screen.getByRole("button", { name: "Add solver" }));
  fireEvent.click(await screen.findByRole("menuitem", { name: /CDCL/ }));
  await waitFor(() => expect(screen.getAllByRole("textbox", { name: "Solver label" })).toHaveLength(2));
  expect(ticks()).toEqual([false, false, true]);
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

it("loads a simplify preset with all five values ticked and its solvers", async () => {
  vi.stubGlobal("fetch", () => new Promise<Response>(() => {}));
  const fiveSimplify = {
    ...field({
      name: "simplify", label: "Simplify the formula", kind: "choice", default: "off", sweepable: true, help: "Once for each value.",
      choices: [
        { value: "off", label: "Off", help: "As it is." },
        { value: "basic", label: "Basic", help: "Forced values." },
        { value: "probing", label: "Basic + Probing", help: "Basic and Probing." },
        { value: "elimination", label: "Basic + Elimination", help: "Basic and Elimination." },
        { value: "all", label: "Basic + Probing + Elimination", help: "All three steps." },
      ],
    }),
    switches: {
      off: { simplify: false, simplify_probing: false, simplify_elimination: false },
      basic: { simplify: true, simplify_probing: false, simplify_elimination: false },
      probing: { simplify: true, simplify_probing: true, simplify_elimination: false },
      elimination: { simplify: true, simplify_probing: false, simplify_elimination: true },
      all: { simplify: true, simplify_probing: true, simplify_elimination: true },
    },
  };
  const solvers = [
    { key: "cdcl", title: "CDCL", complete: true, summary: "", description: "", fields: [] },
    { key: "dpll", title: "DPLL", complete: true, summary: "", description: "", fields: [] },
  ];
  const preset = {
    key: "simplify_sudoku_complete",
    title: "Simplify the formula, Sudoku: CDCL and DPLL",
    description: "",
    labels: ["simplify"],
    cases: 10,
    runs: 100,
    request: {
      problems: ["sudoku"],
      segments: [{ source: "generated", size: "9, 16", givens: "40", seed: "1..5" }],
      simplify: ["off", "basic", "probing", "elimination", "all"],
      solvers: [{ solver: "cdcl" }, { solver: "dpll" }],
      repeats: 1,
      timeout: 30,
      rules: [],
      seed: 1,
    },
  } as unknown as Catalog["presets"][number];
  renderWithApp(<BenchmarkBuilder />, {
    queryData: [[["catalog"], catalog({ solvers, benchmark_simplify: fiveSimplify, presets: [preset] })]],
  });
  fireEvent.click(screen.getByRole("button", { name: "Load a preset" }));
  fireEvent.click(await screen.findByRole("menuitem", { name: /Simplify the formula, Sudoku: CDCL and DPLL/ }));
  for (const label of ["Off", "Basic", "Basic + Probing", "Basic + Elimination", "Basic + Probing + Elimination"]) {
    expect(screen.getByRole("checkbox", { name: label })).toHaveProperty("checked", true);
  }
  expect(screen.getAllByRole("textbox", { name: "Solver label" })).toHaveLength(2);
  expect(screen.getByText("CDCL")).toBeTruthy();
  expect(screen.getByText("DPLL")).toBeTruthy();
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
  // The first Off is the field's; the second one is a tick of Simplify the formula.
  const off = () => screen.getAllByRole("checkbox", { name: "Off" })[0];
  expect(off()).toHaveProperty("checked", true);
  fireEvent.click(screen.getByRole("checkbox", { name: "On" }));
  expect(off()).toHaveProperty("checked", true);
  expect(screen.getByRole("checkbox", { name: "On" })).toHaveProperty("checked", true);
});
