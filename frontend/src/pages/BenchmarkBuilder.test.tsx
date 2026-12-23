import { screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { catalog } from "../test/catalog";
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
