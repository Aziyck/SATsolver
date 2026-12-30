import { fireEvent, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Catalog, InstanceInfo, JobDetail, SolveResult } from "../api/types";
import { simplifiedInstance } from "../api/wireSamples";
import { SIMPLIFY } from "../test/catalog";
import { field } from "../test/fields";
import { renderWithApp } from "../test/render";
import { SolveResultPanel } from "./SolveResultPanel";

const CATALOG: Catalog = {
  version: "test",
  problems: [],
  solvers: [
    {
      key: "cdcl",
      title: "CDCL",
      complete: true,
      summary: "Conflict-driven clause learning.",
      description: "",
      fields: [field({ name: "restarts", label: "Restarts", kind: "bool", default: true })],
    },
  ],
  benchmark_simplify: SIMPLIFY,
  stats: [],
  cnf_features: [],
  presets: [],
  log_levels: ["normal"],
  interpreters: { pypy: { available: false, version: null } },
  limits: { max_clauses: 1, max_benchmark_runs: 1, max_workers: 1 },
  defaults: { solve_timeout: 60, benchmark_timeout: 10, benchmark_rules: [] },
};

type SolveJob = Extract<JobDetail, { kind: "solve" | "generate" }>;

/** A solve job as GET /api/jobs/7 returns it; each test changes what it is about. */
function job(partial: Partial<SolveJob>): SolveJob {
  const solved = partial.result && "status" in partial.result ? partial.result : undefined;
  return {
    id: 7,
    rev: 1,
    label: "J7",
    kind: "solve",
    title: "Sudoku 4x4",
    status: "done",
    created_at: "2026-11-15T10:00:00Z",
    started_at: "2026-11-15T10:00:01Z",
    finished_at: "2026-11-15T10:00:02Z",
    progress: { current: 0, total: 0, message: "" },
    row_count: 0,
    problems: ["sudoku"],
    solver: "cdcl",
    interpreter: "python",
    tag: null,
    error: null,
    export: null,
    outdated: false,
    request: { problem: "sudoku", params: {}, solver: "cdcl", options: {} },
    instance: null,
    result: null,
    errors: null,
    environment: null,
    logs: [],
    log_first: 1,
    log_count: 0,
    ...partial,
    // The summary fields mirror the result, as in a real reply.
    result_status: solved?.status ?? null,
    verified: solved?.verified ?? null,
    elapsed: solved?.elapsed ?? null,
  };
}

function result(partial: Partial<SolveResult>): SolveResult {
  return {
    solver: "cdcl",
    solver_label: "CDCL",
    options: {},
    options_summary: "",
    status: "SAT",
    elapsed: 0.01,
    stats: { decisions: 3 },
    decoded: null,
    verified: null,
    check_errors: [],
    expected: null,
    timeout: 60,
    error: null,
    model_file: null,
    ...partial,
  };
}

function renderJob(detail: JobDetail, catalog: Catalog = CATALOG) {
  return renderWithApp(<SolveResultPanel jobId={detail.id} onEdit={() => {}} onOpenAs={() => {}} onDeleted={() => {}} />, {
    queryData: [
      [["job", detail.id], detail],
      [["catalog"], catalog],
    ],
  });
}

describe("SolveResultPanel", () => {
  it("shows progress and a Stop button while the job runs", () => {
    renderJob(job({ status: "running", finished_at: null, progress: { current: 0, total: 0, message: "Solving with CDCL" } }));
    expect(screen.getByRole("progressbar")).toBeTruthy();
    expect(screen.getByText(/Solving with CDCL/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Stop" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Rerun" })).toBeNull();
  });

  it("shows a verified SAT answer", () => {
    renderJob(job({ result: result({ status: "SAT", verified: true }) }));
    expect(screen.getByText("SAT")).toBeTruthy();
    expect(screen.getByText("Verified")).toBeTruthy();
    expect(screen.queryByRole("progressbar")).toBeNull();
    expect(screen.getByRole("button", { name: "Rerun" })).toBeTruthy();
  });

  it("raises an alert when the answer fails its checks", () => {
    renderJob(job({ result: result({ status: "SAT", verified: false, check_errors: ["Row 2 has two 4s."] }) }));
    expect(screen.getByText("The answer did not pass the checks")).toBeTruthy();
    expect(screen.getByText("Row 2 has two 4s.")).toBeTruthy();
    expect(screen.getByText("Failed")).toBeTruthy();
    expect(screen.queryByText("Verified")).toBeNull();
  });

  it("shows UNKNOWN as UNKNOWN, never as UNSAT", () => {
    renderJob(job({ result: result({ status: "UNKNOWN", solver: "walksat", solver_label: "WalkSAT" }) }));
    expect(screen.getByText("UNKNOWN")).toBeTruthy();
    expect(screen.getByText(/Stopped without an answer/)).toBeTruthy();
    expect(screen.queryByText("UNSAT")).toBeNull();
    // "Proof" is what the Check column says for UNSAT.
    expect(screen.queryByText("Proof")).toBeNull();
  });

  it("shows the error of a failed job", () => {
    renderJob(job({ status: "failed", error: "Invalid parameters.", errors: { size: "must be 4 or 9" } }));
    expect(screen.getByText("The job failed")).toBeTruthy();
    expect(screen.getByText("Invalid parameters.")).toBeTruthy();
    expect(screen.getByText("size: must be 4 or 9")).toBeTruthy();
  });

  it("shows the machine in the Settings tab, or that it was not recorded", () => {
    const environment = {
      python_implementation: "CPython",
      python_version: "3.12.0",
      os: "Linux 6.8.0 (x86_64)",
      cpu_model: "Test CPU",
      cpu_logical_cores: 8,
      cpu_physical_cores: 4,
      ram_total_gb: 15.5,
      wizsat_version: "2.0.0",
      git_commit: "0000000",
      git_dirty: false,
    };
    const { unmount } = renderJob(job({ result: result({ status: "SAT" }), environment }));
    fireEvent.click(screen.getByRole("tab", { name: "Settings" }));
    expect(screen.getByText("CPython 3.12.0")).toBeTruthy();
    expect(screen.getByText("4 physical, 8 logical")).toBeTruthy();
    unmount();

    renderJob(job({ result: result({ status: "SAT" }), environment: null }));
    fireEvent.click(screen.getByRole("tab", { name: "Settings" }));
    expect(screen.getByText(/not recorded/)).toBeTruthy();
  });

  it("has a Settings tab only for a job with a solver", () => {
    const { unmount } = renderJob(job({ result: result({ status: "SAT" }) }));
    expect(screen.getByRole("tab", { name: "Settings" })).toBeTruthy();
    unmount();

    // The same solve job, only without a solver.
    renderJob(job({ solver: null, request: { problem: "sudoku", params: {} } }));
    expect(screen.queryByRole("tab", { name: "Settings" })).toBeNull();
    expect(screen.getByRole("tab", { name: "Log" })).toBeTruthy();
  });
});

describe("The simplified formula", () => {
  const { simplified } = simplifiedInstance;
  const withInstance = (partial: Partial<InstanceInfo> = {}): InstanceInfo => ({ ...simplifiedInstance, cnf_file: "instance.cnf", ...partial });
  const catalog: Catalog = {
    ...CATALOG,
    problems: [{ key: "n_queens", title: "N-Queens", summary: "", description: "", category: "", image: null, result_view: "queens", graph_based: false, fields: [] }],
  };
  const ofQueens = (partial: Partial<SolveJob>) => job({ problems: ["n_queens"], ...partial });
  const requested: string[] = [];
  const openCnf = () => fireEvent.click(screen.getByRole("tab", { name: "CNF" }));
  const part = (name: string) => screen.getByRole("radio", { name }) as HTMLInputElement;

  beforeEach(() => {
    requested.length = 0;
    vi.stubGlobal("fetch", async (url: string) => {
      requested.push(url);
      return new Response(JSON.stringify(url.includes("/cnf-features/") ? { error: "none" } : { offset: 0, lines: ["p cnf 1 1"], total: 1 }));
    });
  });
  afterEach(() => vi.unstubAllGlobals());

  it("opens first in the CNF tab, with its sizes and its own download and features", async () => {
    renderJob(job({ kind: "generate", solver: null, instance: withInstance() }));
    openCnf();
    expect(part("Simplified").checked).toBe(true);
    expect(screen.getByText(/The solver gets this formula/)).toBeTruthy();
    expect(screen.getByRole("row", { name: "Removed by Probing 8 60" })).toBeTruthy();
    expect((await screen.findByRole("link", { name: "Download .cnf" })).getAttribute("href")).toBe("/api/jobs/7/files/instance.cnf?version=simplified");
    fireEvent.click(screen.getByRole("button", { name: "CNF features" }));
    await screen.findByText(/could not be computed/);
    expect(requested).toEqual(["/api/jobs/7/cnf?version=simplified&offset=0&limit=500", `/api/cnf-features/${simplified.cnf_sha256}`]);
  });

  it("has the original next to it, with its own download and features", async () => {
    renderJob(job({ kind: "generate", solver: null, instance: withInstance() }));
    openCnf();
    fireEvent.click(screen.getByRole("button", { name: "CNF features" }));
    fireEvent.click(part("Original"));
    expect((await screen.findByRole("link", { name: "Download .cnf" })).getAttribute("href")).toBe("/api/jobs/7/files/instance.cnf");
    expect(screen.queryByText(/The solver gets this formula/)).toBeNull();
    expect(requested).toContain("/api/jobs/7/cnf?version=original&offset=0&limit=500");
    expect(requested).toContain(`/api/cnf-features/${simplifiedInstance.cnf_sha256}`);
  });

  it("says that nothing is left when simplifying decided the formula, and still offers it", async () => {
    renderJob(job({ instance: withInstance({ simplified: { ...simplified, status: "UNSAT", variables: 0, clauses: 1 } }) }));
    openCnf();
    expect(screen.getByText(/Nothing left to solve/).textContent).toContain("UNSAT");
    expect(screen.queryByText(/The solver gets this formula/)).toBeNull();
    expect((await screen.findByRole("link", { name: "Download .cnf" })).getAttribute("href")).toBe("/api/jobs/7/files/instance.cnf?version=simplified");
    expect(screen.getByRole("button", { name: "CNF features" })).toBeTruthy();
    expect(part("Original")).toBeTruthy();
    expect(screen.getByRole("row", { name: "Removed by Probing 8 60" })).toBeTruthy();
  });

  it("shows the sizes with the answer, and its time in the run time", () => {
    renderJob(ofQueens({ instance: withInstance(), result: result({ elapsed: 2.1, stats: { simplify_seconds: 1.4 } }) }), catalog);
    expect(screen.getByText("Variables after simplifying").parentElement?.textContent).toBe("Variables after simplifying8");
    // Each formula has its features in the CNF tab.
    expect(screen.queryByRole("button", { name: "CNF features" })).toBeNull();
    expect(screen.getByText("Run time").parentElement?.textContent).toBe("Run time2.10 s, of which 1.40 s simplifying");
  });

  it.each([null, undefined])("is not mentioned for a job that did not simplify (%s)", async (none) => {
    renderJob(ofQueens({ instance: withInstance({ simplified: none }), result: result({ elapsed: 2.1 }) }), catalog);
    expect(screen.getByText("CNF clauses")).toBeTruthy();
    expect(screen.getByText("Run time").parentElement?.textContent).toBe("Run time2.10 s");
    expect(screen.getByRole("button", { name: "CNF features" })).toBeTruthy();
    openCnf();
    expect(await screen.findByRole("link", { name: "Download .cnf" })).toBeTruthy();
    expect(screen.queryByRole("radio")).toBeNull();
    expect(screen.queryByText(/simplif/i)).toBeNull();
    expect(screen.queryByRole("button", { name: "CNF features" })).toBeNull();
  });
});
