import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { BenchmarkRequest, Catalog, RunEnvironment, SolverSpec } from "../api/types";
import { SIMPLIFY, SWITCHES } from "../test/catalog";
import { field } from "../test/fields";
import { renderWithApp } from "../test/render";
import { BenchmarkSetup } from "./BenchmarkSetup";

const CDCL: SolverSpec = {
  key: "cdcl",
  title: "CDCL",
  complete: true,
  summary: "Conflict-driven clause learning.",
  description: "",
  fields: [field({ name: "restart_interval", label: "Restart interval", kind: "int", default: 100, unit: "conflicts" })],
};

const CATALOG: Catalog = {
  version: "test",
  problems: [],
  solvers: [CDCL],
  benchmark_simplify: SIMPLIFY,
  stats: [],
  cnf_features: [],
  presets: [],
  log_levels: ["normal"],
  interpreters: { pypy: { available: false, version: null } },
  limits: { max_clauses: 1, max_benchmark_runs: 1, max_workers: 1 },
  defaults: { solve_timeout: 1, benchmark_timeout: 1, benchmark_rules: [] },
};

function request(solvers: BenchmarkRequest["solvers"], rules: BenchmarkRequest["rules"] = []): BenchmarkRequest {
  return { problems: ["sudoku"], segments: [{}], solvers, repeats: 1, timeout: 10, rules };
}

/** True when `first` comes before `second` in the page. */
const before = (first: Node, second: Node) => Boolean(first.compareDocumentPosition(second) & Node.DOCUMENT_POSITION_FOLLOWING);

const ENVIRONMENT: RunEnvironment = {
  python_implementation: "PyPy",
  python_version: "3.10.14",
  os: "Linux 6.8.0 (x86_64)",
  cpu_model: "Test CPU",
  cpu_logical_cores: 4,
  cpu_physical_cores: null,
  ram_total_gb: 8,
  wizsat_version: "2.0.0",
  git_commit: "abc1234",
  git_dirty: true,
};

describe("BenchmarkSetup", () => {
  it("names the simplify values once, not as switches of each solver", () => {
    const withSwitches = { ...CATALOG, solvers: [{ ...CDCL, fields: [...SWITCHES, ...CDCL.fields] }] };
    const entries = [{ solver: "cdcl", options: { restart_interval: 100 } }];
    const { unmount } = renderWithApp(<BenchmarkSetup request={{ ...request(entries), simplify: ["off", "all"] }} catalog={withSwitches} environment={null} />);
    expect(screen.getByText("Simplify the formula").parentElement?.textContent).toBe("Simplify the formulaOff; Basic + Probing");
    expect(screen.queryByText("Simplify first")).toBeNull();
    unmount();

    // A benchmark whose entries hold the switches still shows them there.
    renderWithApp(<BenchmarkSetup request={request([{ solver: "cdcl", options: { simplify: true } }])} catalog={withSwitches} environment={null} />);
    expect(screen.getByText("Simplify first")).toBeTruthy();
  });

  it("shows the machine the benchmark ran on, or that it was not recorded", () => {
    const { unmount } = renderWithApp(<BenchmarkSetup request={request([{ solver: "cdcl" }])} catalog={CATALOG} environment={ENVIRONMENT} />);
    expect(screen.getByText("PyPy 3.10.14")).toBeTruthy();
    expect(screen.getByText("Test CPU")).toBeTruthy();
    expect(screen.getByText("2.0.0, commit abc1234 with uncommitted changes")).toBeTruthy();
    unmount();

    renderWithApp(<BenchmarkSetup request={request([{ solver: "cdcl" }])} catalog={CATALOG} environment={null} />);
    expect(screen.getByText(/not recorded/)).toBeTruthy();
  });

  it("lists every solver entry with its label and its options", () => {
    const solvers = [
      { solver: "cdcl", label: "CDCL fast", options: { restart_interval: 50 } },
      { solver: "cdcl", options: { restart_interval: 400 } },
      { solver: "gone" },
    ];
    renderWithApp(<BenchmarkSetup request={request(solvers)} catalog={CATALOG} environment={null} />);

    const fast = screen.getByText("CDCL fast");
    const plain = screen.getByText("CDCL");
    const gone = screen.getByText("gone");
    const fastOptions = screen.getByText("50 conflicts");
    const plainOptions = screen.getByText("400 conflicts");
    // Each entry's options follow its own label, in request order.
    expect(before(fast, fastOptions) && before(fastOptions, plain)).toBe(true);
    expect(before(plain, plainOptions) && before(plainOptions, gone)).toBe(true);
    expect(screen.getByText("This solver is no longer available.")).toBeTruthy();
  });

  it("says where a blank solver seed comes from, but not for a benchmark from before such seeds (#668)", () => {
    const seed = field({ name: "random_seed", label: "Random seed", kind: "seed", optional: true, placeholder: "random", benchmark_placeholder: "from the benchmark seed" });
    const seeded = { ...CATALOG, solvers: [{ ...CDCL, fields: [seed] }] };
    const used = () => screen.getByText("Random seed").closest("tr")!.querySelectorAll("td")[1].textContent;
    const { unmount } = renderWithApp(<BenchmarkSetup request={request([{ solver: "cdcl" }])} catalog={seeded} environment={null} />);
    expect(used()).toBe("from the benchmark seed");
    unmount();

    renderWithApp(<BenchmarkSetup request={request([{ solver: "cdcl" }])} catalog={seeded} environment={null} hasSolverSeeds={false} />);
    expect(used()).toBe("random");
  });

  it("says whether memory was measured: no for a benchmark that does not say", () => {
    const { unmount } = renderWithApp(<BenchmarkSetup request={request([{ solver: "cdcl" }])} catalog={CATALOG} environment={null} />);
    expect(screen.getByText("Measure memory").nextElementSibling?.textContent).toBe("no");
    unmount();

    renderWithApp(<BenchmarkSetup request={{ ...request([{ solver: "cdcl" }]), measure_memory: true }} catalog={CATALOG} environment={null} />);
    expect(screen.getByText("Measure memory").nextElementSibling?.textContent).toMatch(/^yes/);
  });

  it("says None when there are no limit rules", () => {
    renderWithApp(<BenchmarkSetup request={request([{ solver: "cdcl" }])} catalog={CATALOG} environment={null} />);
    expect(screen.getByText(/^None: every solver ran every case/)).toBeTruthy();
  });

  it("lists the limit rules when there are some", () => {
    const rules = [{ solver: "cdcl", action: "skip" as const, min_variables: 200, seconds: null }];
    renderWithApp(<BenchmarkSetup request={request([{ solver: "cdcl" }], rules)} catalog={CATALOG} environment={null} />);
    expect(screen.getByText("CDCL: skip from 200 variables")).toBeTruthy();
    expect(screen.queryByText(/^None: every solver/)).toBeNull();
  });
});
