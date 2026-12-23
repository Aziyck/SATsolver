import { screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { catalog } from "../test/catalog";
import { field } from "../test/fields";
import { renderWithApp } from "../test/render";
import BenchmarkBuilder from "./BenchmarkBuilder";

const testCatalog = catalog({ solvers: [{ key: "cdcl", title: "CDCL", complete: true, summary: "", description: "", fields: [] }] });

afterEach(() => vi.unstubAllGlobals());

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
