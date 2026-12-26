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
