import { fireEvent, screen, waitFor } from "@testing-library/react";
import { Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { jobDetail } from "../api/wireSamples";
import { catalog } from "../test/catalog";
import { field } from "../test/fields";
import { renderWithApp } from "../test/render";
import SolvePage from "./SolvePage";

const testCatalog = catalog({
  problems: [
    {
      key: "dimacs",
      title: "DIMACS file",
      summary: "",
      description: "",
      category: "",
      image: null,
      result_view: "assignment",
      graph_based: false,
      fields: [field({ name: "cnf_text", label: "CNF", kind: "text", default: "" })],
    },
  ],
  solvers: [{ key: "cdcl", title: "CDCL", complete: true, summary: "", description: "", fields: [] }],
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  window.localStorage.clear();
});

describe("A Solve form too large for the browser (#544)", () => {
  it("shows a note when the browser cannot keep the form", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ estimate: null, too_large: false })));
    renderWithApp(
      <Routes>
        <Route path="/solve/:problem" element={<SolvePage />} />
      </Routes>,
      { queryData: [[["catalog"], testCatalog]], initialEntries: ["/solve/dimacs"] },
    );
    const input = await screen.findByLabelText("CNF");
    fireEvent.change(input, { target: { value: "p cnf 1 1\n1 0\n" } });
    expect(screen.queryByText(/too large to keep in the browser/)).toBeNull();

    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("quota", "QuotaExceededError");
    });
    fireEvent.change(input, { target: { value: "p cnf 2 1\n1 2 0\n" } });

    expect((await screen.findByRole("status")).textContent).toContain("This formula is too large to keep in the browser");
  });
});

it("still says random for a blank random seed: only a benchmark derives it (#668)", async () => {
  vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ estimate: null, too_large: false })));
  const seed = field({ name: "random_seed", label: "Random seed", kind: "seed", optional: true, placeholder: "random", benchmark_placeholder: "from the benchmark seed" });
  renderWithApp(
    <Routes>
      <Route path="/solve/:problem" element={<SolvePage />} />
    </Routes>,
    { queryData: [[["catalog"], { ...testCatalog, solvers: [{ ...testCatalog.solvers[0], fields: [seed] }] }]], initialEntries: ["/solve/dimacs"] },
  );
  expect(await screen.findByRole("textbox", { name: "Random seed" })).toHaveProperty("placeholder", "random");
});

describe("Values from a job made before a field existed (#829)", () => {
  const implied = field({
    name: "implied_clauses", label: "Implied clauses", kind: "choice", default: "off",
    choices: [{ value: "off", label: "Off", help: "" }, { value: "on", label: "On", help: "" }],
  });
  const size = field({ name: "size", label: "Size", kind: "int", default: 9 });
  const noise = field({ name: "noise", label: "Noise", kind: "int", default: 5 });
  const sudokuCatalog = {
    ...testCatalog,
    problems: [{ ...testCatalog.problems[0], key: "sudoku", title: "Sudoku", fields: [size, implied] }],
    solvers: [{ ...testCatalog.solvers[0], fields: [noise] }],
  };
  const old = { problem: "sudoku", params: { size: 4 }, solver: "cdcl", options: {} };

  function open(state: unknown) {
    window.localStorage.setItem("wizsat.solve.values", JSON.stringify({ sudoku: { size: 16, implied_clauses: "on" } }));
    window.localStorage.setItem("wizsat.solve.solver", JSON.stringify({ solver: "cdcl", options: { cdcl: { noise: 7 } }, timeout: 60, logLevel: "normal" }));
    const job = { ...jobDetail, id: 7, problems: ["sudoku"], request: old };
    vi.stubGlobal("fetch", async (url: string) => {
      if (url === "/api/jobs/7/request") return new Response(JSON.stringify(old));
      if (url.startsWith("/api/jobs/7")) return new Response(JSON.stringify(job));
      return new Response(JSON.stringify({ estimate: null, too_large: false }));
    });
    renderWithApp(
      <Routes>
        <Route path="/solve/:problem" element={<SolvePage />} />
      </Routes>,
      { queryData: [[["catalog"], sudokuCatalog]], initialEntries: [{ pathname: "/solve/sudoku", state }] },
    );
  }

  it.each([
    ["Open in Solve", { params: old.params }],
    ["Edit", { editJob: 7 }],
  ])("%s reads a field the job lacks as its default, not as the form's value", async (_name, state) => {
    open(state);
    await waitFor(() => expect(screen.getByRole("textbox", { name: "Size" })).toHaveProperty("value", "4"));
    expect(screen.getByRole("radio", { name: "Off" })).toHaveProperty("checked", true);
  });

  it("Edit reads a solver option the job lacks as its default", async () => {
    open({ editJob: 7 });
    await waitFor(() => expect(screen.getByRole("textbox", { name: "Size" })).toHaveProperty("value", "4"));
    expect(screen.getByRole("textbox", { name: "Noise" })).toHaveProperty("value", "5");
  });
});

describe("Simplify the formula", () => {
  // Two solvers with other defaults, as after the measurements of the preprocessor plan (PRE-8).
  const simplify = (on: boolean) => field({ name: "simplify", label: "Simplify first", kind: "bool", default: on, group: "simplify" });
  const noise = field({ name: "noise", label: "Noise", kind: "int", default: 5 });
  const solver = testCatalog.solvers[0];
  const twoSolvers = {
    ...testCatalog,
    solvers: [
      { ...solver, fields: [simplify(false), noise] },
      { ...solver, key: "dpll", title: "DPLL", fields: [simplify(true)] },
    ],
  };
  const sent: { options: Record<string, unknown>; simplify?: Record<string, unknown> }[] = [];

  function open(state?: unknown, stored: Record<string, unknown> = {}) {
    sent.length = 0;
    vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
      if (url === "/api/jobs/7/request") return new Response(JSON.stringify(stored));
      if (url.startsWith("/api/jobs/7")) return new Response(JSON.stringify({ ...jobDetail, id: 7, problems: ["dimacs"], request: stored }));
      if (url === "/api/jobs" && init?.method === "POST") {
        sent.push(JSON.parse(String(init.body)).request);
        return new Response(JSON.stringify({ message: "stop here" }), { status: 422 });
      }
      return new Response(JSON.stringify({ estimate: null, too_large: false }));
    });
    renderWithApp(
      <Routes>
        <Route path="/solve/:problem" element={<SolvePage />} />
      </Routes>,
      { queryData: [[["catalog"], twoSolvers]], initialEntries: [{ pathname: "/solve/dimacs", state }] },
    );
  }
  const theSwitch = () => screen.getByRole("switch", { name: /Simplify first/ }) as HTMLInputElement;
  const pick = (title: string) => fireEvent.click(screen.getByRole("radio", { name: title }));
  const solve = async () => {
    const before = sent.length;
    fireEvent.click(screen.getByRole("button", { name: "Solve" }));
    await waitFor(() => expect(sent.length).toBe(before + 1));
    return sent[before].options;
  };

  it("Encode only sends the switches as the card shows them", async () => {
    open();
    const encode = async () => {
      const before = sent.length;
      fireEvent.click(screen.getByRole("button", { name: "Encode only" }));
      await waitFor(() => expect(sent.length).toBe(before + 1));
      return sent[before];
    };
    expect(await encode()).toEqual({ problem: "dimacs", params: { cnf_text: "" }, simplify: { simplify: false } });
    pick("DPLL");
    expect((await encode()).simplify).toEqual({ simplify: true });
    fireEvent.click(theSwitch());
    expect((await encode()).simplify).toEqual({ simplify: false });
  });

  it.each([
    ["with the switch on", "cdcl", { simplify: { simplify: true } }, true],
    ["made before the switches", "cdcl", {}, false],
    // It did not simplify, also when the selected solver does so by default.
    ["made before the switches, for DPLL", "dpll", {}, false],
  ])("Edit of an encode job %s brings back its switch", async (_name, solver, stored, on) => {
    window.localStorage.setItem("wizsat.solve.solver", JSON.stringify({ solver, options: {}, simplify: { simplify: !on }, timeout: 60, logLevel: "normal" }));
    open({ editJob: 7 }, { problem: "dimacs", params: { cnf_text: "x" }, ...stored });
    await waitFor(() => expect(screen.getByLabelText("CNF")).toHaveProperty("value", "x"));
    expect(theSwitch().checked).toBe(on);
  });

  it("stands in a card of its own, before the solver", () => {
    open();
    const titles = screen.getAllByText(/^(Input|Simplify the formula|Solver)$/).map((item) => item.textContent);
    expect(titles).toEqual(["Input", "Simplify the formula", "Solver"]);
    expect(screen.getAllByRole("switch")).toHaveLength(1);
  });

  it("follows the default of the selected solver until it is touched", async () => {
    open();
    expect(theSwitch().checked).toBe(false);
    pick("DPLL");
    expect(theSwitch().checked).toBe(true);
    expect(await solve()).toEqual({ simplify: true });
    pick("CDCL");
    expect(theSwitch().checked).toBe(false);
    expect(await solve()).toEqual({ simplify: false, noise: 5 });
  });

  it("keeps the user's choice when the solver changes, also a choice that is this solver's default", async () => {
    open();
    fireEvent.click(theSwitch());
    fireEvent.click(theSwitch());
    pick("DPLL");
    expect(theSwitch().checked).toBe(false);
    expect(await solve()).toEqual({ simplify: false });
  });

  it.each(["Reset Simplify first to its default", "Reset 1 changed option"])("%s: back to the solver's default, and it follows the solver again", (button) => {
    open();
    fireEvent.click(theSwitch());
    expect(theSwitch().checked).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: button }));
    expect(theSwitch().checked).toBe(false);
    pick("DPLL");
    expect(theSwitch().checked).toBe(true);
  });

  it("is not reset with the solver's own options", () => {
    open();
    fireEvent.click(theSwitch());
    fireEvent.change(screen.getByRole("textbox", { name: "Noise" }), { target: { value: "7" } });
    const resets = screen.getAllByRole("button", { name: "Reset 1 changed option" });
    expect(resets).toHaveLength(2);
    fireEvent.click(resets[1]);
    expect(screen.getByRole("textbox", { name: "Noise" })).toHaveProperty("value", "5");
    expect(theSwitch().checked).toBe(true);
  });

  it("Edit brings back the switch of the job; one at its default follows the solver", async () => {
    open({ editJob: 7 }, { problem: "dimacs", params: { cnf_text: "x" }, solver: "cdcl", options: { simplify: true, noise: 8 } });
    await waitFor(() => expect(screen.getByRole("textbox", { name: "Noise" })).toHaveProperty("value", "8"));
    expect(theSwitch().checked).toBe(true);
  });

  it("Edit of a job at the default leaves the switch untouched", async () => {
    window.localStorage.setItem("wizsat.solve.solver", JSON.stringify({ solver: "cdcl", options: {}, simplify: { simplify: true }, timeout: 60, logLevel: "normal" }));
    open({ editJob: 7 }, { problem: "dimacs", params: { cnf_text: "x" }, solver: "cdcl", options: { noise: 8 } });
    await waitFor(() => expect(screen.getByRole("textbox", { name: "Noise" })).toHaveProperty("value", "8"));
    expect(theSwitch().checked).toBe(false);
    pick("DPLL");
    expect(theSwitch().checked).toBe(true);
  });
});
