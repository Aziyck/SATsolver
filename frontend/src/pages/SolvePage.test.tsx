import { fireEvent, screen } from "@testing-library/react";
import { Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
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
