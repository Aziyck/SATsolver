import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import type { ElementDefinition } from "cytoscape";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError } from "../api/client";
import type { BenchmarkRequest, BenchmarkRow, ProblemSpec, ResultView, RowCase } from "../api/types";
import * as files from "../lib/download";
import { CATEGORICAL } from "../lib/palette";
import { catalog } from "../test/catalog";
import { field } from "../test/fields";
import { row } from "../test/rows";
import { renderWithApp } from "../test/render";
import { RowDrawer } from "./BenchmarkRowDrawer";

// Cytoscape draws on a canvas that jsdom lacks. The fake keeps what the page hands to the graph.
const drawn = vi.hoisted(() => ({ elements: [] as ElementDefinition[] }));
vi.mock("cytoscape", () => {
  const none = { forEach() {}, filter: () => ({ length: 0 }), remove() {}, addClass() {}, removeClass() {} };
  const instance = {
    on() {},
    destroy() {},
    nodes: () => none,
    elements: () => none,
    batch: (callback: () => void) => callback(),
    add: (elements: ElementDefinition[]) => {
      drawn.elements = elements;
    },
    style() {},
    layout: () => ({ run() {} }),
    $id: () => none,
    fit() {},
  };
  return { default: () => instance };
});

const JOB = 7;
const REQUEST: BenchmarkRequest = { problems: [], segments: [], solvers: [], repeats: 1, timeout: null, rules: [] };

function problem(key: string, result_view: ResultView): ProblemSpec {
  return { key, title: key, summary: "", description: "", category: "", image: null, result_view, graph_based: result_view === "graph", fields: [] };
}

/** Open the drawer on one run: the row, the instance its case rebuilds, and what the page needs of the catalog. */
function open(run: BenchmarkRow, view: ResultView, visual: unknown) {
  const rowCase: RowCase = {
    row: run,
    problem: run.problem,
    params: {},
    instance: {
      name: run.case_label,
      problem: run.problem,
      params: {},
      variables: run.variables,
      clauses: run.clauses,
      size_variables: run.size_variables,
      max_variable: run.variables,
      facts: [],
      visual,
      expected: null,
      encode_seconds: 0,
      cnf_file: null,
    },
  };
  return renderWithApp(
    <RowDrawer row={run} missing={[]} jobId={JOB} request={REQUEST} catalog={catalog({ problems: [problem(run.problem, view)] })} onClose={() => {}} />,
    { queryData: [[["case", JOB, run.index], rowCase]] },
  );
}

const nodeData = () => drawn.elements.filter((element) => !("source" in element.data)).map((element) => element.data);
const edgeData = () => drawn.elements.filter((element) => "source" in element.data).map((element) => element.data);

describe("the details of a benchmark run", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("explains why a SAT run without a stored answer shows only the input", () => {
    open(row({ problem: "n_queens", status: "SAT", decoded: null }), "queens", { size: 4 });

    expect(screen.getByText(/has no stored answer/)).toBeTruthy();
    expect(screen.getByText("Input")).toBeTruthy();
    expect(screen.queryAllByLabelText(/^Queen at/)).toHaveLength(0);
  });

  it.each([
    ["graph_coloring", "graph", { too_large: true, edge_count: 9000 }, /too many to draw/],
    ["n_queens", "queens", { size: 65 }, /are not drawn/],
  ] as const)("does not say that the input is shown when the %s box cannot draw it", (key, view, visual, note) => {
    open(row({ problem: key, status: "SAT", decoded: null }), view, visual);

    expect(screen.getByText(note)).toBeTruthy();
    expect(screen.getByText(/has no stored answer/)).toBeTruthy();
    expect(screen.queryByText(/input is shown/i)).toBeNull();
  });

  it("leaves the reason to the checks when the decoder failed", () => {
    open(row({ problem: "n_queens", status: "SAT", decoded: null, verified: false, check_errors: ["decoding failed: boom"] }), "queens", { size: 4 });

    expect(screen.getByText("decoding failed: boom")).toBeTruthy();
    expect(screen.queryByText(/has no stored answer/)).toBeNull();
  });

  it("gives no such explanation for a run that has no answer by nature", () => {
    open(row({ problem: "n_queens", status: "TIMEOUT", decoded: null }), "queens", { size: 4 });

    expect(screen.queryByText(/has no stored answer/)).toBeNull();
    expect(screen.getByText("Input")).toBeTruthy();
  });

  it("draws a Graph Coloring answer on all five vertices and both edges, each in its stored colour", () => {
    // Vertex 5 has no edge: it must still be drawn, in the colour the answer gives it.
    open(row({ problem: "graph_coloring", decoded: { coloring: [1, 2, 1, 2, 3], colors_used: 3 } }), "graph", { nodes: 5, edges: [[1, 2], [3, 4]] });

    expect(screen.getByText("Answer")).toBeTruthy();
    expect(screen.queryByText(/has no stored answer/)).toBeNull();
    expect(nodeData().map((data) => [data.id, data.colorIndex, data.fill])).toEqual(
      [1, 2, 1, 2, 3].map((color, index) => [String(index + 1), color, CATEGORICAL.light[color - 1]]),
    );
    expect(edgeData().map((data) => [data.source, data.target])).toEqual([["1", "2"], ["3", "4"]]);
    expect(screen.getByText("color 3")).toBeTruthy();
  });

  it("draws a node with several colors as a pie, and names its colors in the legend and in words", () => {
    // Color 3 is only in the pie of node 1: the legend must have it too.
    const decoded = { coloring: [1, 2], colors_used: 2, extra_colors: { "1": [1, 3] } };
    open(row({ problem: "graph_coloring", decoded }), "graph", { nodes: 2, edges: [[1, 2]] });

    const [first, second] = nodeData();
    expect([first.fill, first.slice1, first.slice2, first.sliceSize]).toEqual([CATEGORICAL.light[0], CATEGORICAL.light[0], CATEGORICAL.light[2], 50]);
    expect(first).not.toHaveProperty("slice3");
    expect(second).not.toHaveProperty("slice1");
    expect(screen.getByText("color 3")).toBeTruthy();
    expect(screen.getByText(/uses the lowest color.*: 1 \(1, 3\)\.$/)).toBeTruthy();
  });

  it("says nothing about several colors when each node has one", () => {
    open(row({ problem: "graph_coloring", decoded: { coloring: [1, 2], colors_used: 2 } }), "graph", { nodes: 2, edges: [[1, 2]] });

    expect(screen.queryByText(/lowest color/)).toBeNull();
  });

  it("places the queens of an N-Queens answer on the board", () => {
    open(row({ problem: "n_queens", decoded: { queens: [[1, 2], [2, 4], [3, 1], [4, 3]] } }), "queens", { size: 4 });

    expect(screen.getByText("Answer")).toBeTruthy();
    const queens = screen.getAllByLabelText(/^Queen at/).map((cell) => cell.getAttribute("aria-label"));
    expect(queens).toEqual(["Queen at row 1, column 2", "Queen at row 2, column 4", "Queen at row 3, column 1", "Queen at row 4, column 3"]);
  });

  it.each([
    ["the derived seed of a repeat of a seeded entry", 3, 99, "99", "1 of 1 options changed"],
    ["the derived seed of an entry without one, not as a change", null, 99, "99", "Every option at its default"],
    ["the derived seed as it is typed on the Solve page", null, 1734528811, "1734528811", "Every option at its default"],
    ["a seed of 0", null, 0, "0", "Every option at its default"],
    ["the entry's own value for a run that has no seed", 3, null, "3", "1 of 1 options changed"],
  ])("shows in the solver settings %s", (_what, entrySeed, solver_seed, shown, changed) => {
    const solver = { key: "walksat", title: "WalkSAT", complete: false, summary: "", description: "", fields: [field({ name: "start_seed", label: "Random seed", kind: "seed", default: null, optional: true })] };
    const run = row({ problem: "n_queens", solver: "walksat", solver_seed });
    renderWithApp(
      <RowDrawer
        row={run}
        missing={[]}
        jobId={JOB}
        request={{ ...REQUEST, solvers: [{ solver: "walksat", options: { start_seed: entrySeed } }] }}
        catalog={catalog({ problems: [problem("n_queens", "queens")], solvers: [solver] })}
        onClose={() => {}}
      />,
      { queryData: [[["case", JOB, run.index], null]] },
    );

    expect(within(screen.getByText("Random seed").closest("tr")!).getByText(shown)).toBeTruthy();
    expect(screen.getByText(new RegExp(changed))).toBeTruthy();
  });

  it.each([
    ["a skipped run", { solver_seed: null }, "from the benchmark seed"],
    ["a run stored before runs had a seed", {}, "random"],
  ])("says for %s what its blank random seed means (#668)", (_what, seed, shown) => {
    const random_seed = field({ name: "random_seed", label: "Random seed", kind: "seed", optional: true, placeholder: "random", benchmark_placeholder: "from the benchmark seed" });
    const solver = { key: "walksat", title: "WalkSAT", complete: false, summary: "", description: "", fields: [random_seed] };
    const run = row({ problem: "n_queens", solver: "walksat", ...seed });
    renderWithApp(
      <RowDrawer
        row={run}
        missing={[]}
        jobId={JOB}
        request={{ ...REQUEST, solvers: [{ solver: "walksat" }] }}
        catalog={catalog({ problems: [problem("n_queens", "queens")], solvers: [solver] })}
        onClose={() => {}}
      />,
      { queryData: [[["case", JOB, run.index], null]] },
    );

    expect([...screen.getByText("Random seed").closest("tr")!.querySelectorAll("td")].slice(1).map((cell) => cell.textContent)).toEqual([shown, shown]);
  });

  it.each([
    [1734528811, "1734528811"], // as it is typed on the Solve page, without thousands separators
    [0, "0"],
    ["9007199254740993", "9007199254740993"], // a large seed comes as text (#649)
  ])("shows the solver seed %s of the run", (solver_seed, shown) => {
    open(row({ problem: "n_queens", solver: "walksat", solver_seed }), "queens", { size: 4 });

    expect(within(screen.getByText("Solver seed").parentElement!).getByText(shown)).toBeTruthy();
  });

  it.each([
    ["is null", { solver_seed: null }],
    ["is missing", {}],
  ])("shows no solver seed when the row's %s", (_what, seed) => {
    open(row({ problem: "n_queens", ...seed }), "queens", { size: 4 });

    expect(screen.getByText("Repeat")).toBeTruthy();
    expect(screen.queryByText("Solver seed")).toBeNull();
  });

  it("says why the server does not rebuild the case, and keeps Open in Solve disabled", async () => {
    const run = row({ problem: "n_queens", repeat: 2 });
    const rowCase = vi.spyOn(api, "rowCase").mockRejectedValue(new ApiError(409, "This row was made under the old repeat rule."));
    renderWithApp(
      <RowDrawer row={run} missing={[]} jobId={JOB} request={REQUEST} catalog={catalog({ problems: [problem("n_queens", "queens")] })} onClose={() => {}} />,
    );

    expect(await screen.findByText(/This row was made under the old repeat rule\./)).toBeTruthy();
    expect(rowCase).toHaveBeenCalledWith(JOB, run.index);
    expect(rowCase).toHaveBeenCalledTimes(1); // a refused row stays refused: no second request
    expect(screen.getByRole("button", { name: "Open in Solve" })).toHaveProperty("disabled", true);
  });

  it("asks once more when the server could not be reached", async () => {
    const rowCase = vi.spyOn(api, "rowCase").mockRejectedValue(new ApiError(0, "The server cannot be reached."));
    renderWithApp(
      <RowDrawer row={row({ problem: "n_queens" })} missing={[]} jobId={JOB} request={REQUEST} catalog={catalog({ problems: [problem("n_queens", "queens")] })} onClose={() => {}} />,
    );

    expect(await screen.findByText(/The server cannot be reached\./, {}, { timeout: 4000 })).toBeTruthy();
    expect(rowCase).toHaveBeenCalledTimes(2);
  });

  it("saves the CNF of a run under the name the server gives it", async () => {
    vi.stubGlobal("fetch", async () => new Response("p cnf 1 1\n1 0\n"));
    const saved = vi.spyOn(files, "downloadBlob").mockImplementation(() => {});
    open(row({ problem: "n_queens", index: 3 }), "queens", { size: 4 });

    fireEvent.click(screen.getByRole("button", { name: "Download CNF" }));
    await waitFor(() => expect(saved).toHaveBeenCalledWith(expect.anything(), "J7_case4.cnf"));
    expect(await saved.mock.calls[0][0].text()).toBe("p cnf 1 1\n1 0\n");
  });

  it("shows why the server refuses the CNF, also when the case was rebuilt before", async () => {
    const fetched = vi.fn(async () => new Response(JSON.stringify({ detail: "The formula file is missing." }), { status: 409 }));
    vi.stubGlobal("fetch", fetched);
    const saved = vi.spyOn(files, "downloadBlob").mockImplementation(() => {});
    open(row({ problem: "n_queens", index: 3 }), "queens", { size: 4 });

    fireEvent.click(screen.getByRole("button", { name: "Download CNF" }));
    expect(await screen.findByText("The formula file is missing.")).toBeTruthy();
    expect(fetched).toHaveBeenCalledWith("/api/jobs/7/rows/3/cnf", expect.anything());
    expect(saved).not.toHaveBeenCalled();
  });

  it("marks the chosen vertices of an Independent Set answer", () => {
    open(row({ problem: "independent_set", decoded: { selected: [1, 4] } }), "graph", { nodes: 4, edges: [[1, 2], [2, 3], [3, 4]] });

    expect(screen.getByText("Answer")).toBeTruthy();
    expect(nodeData().map((data) => data.role)).toEqual(["selected", "", "", "selected"]);
    expect(screen.getByText("chosen: 1, 4")).toBeTruthy();
  });
});
