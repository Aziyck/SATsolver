import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { JobSummary, ManifestBenchmark, ManifestImport } from "../api/types";
import { catalog } from "../test/catalog";
import { field } from "../test/fields";
import { renderWithApp } from "../test/render";
import { emptyDraft } from "../lib/benchmark";
import BenchmarkBuilder, { DRAFT_KEY } from "./BenchmarkBuilder";
import BenchmarksPage from "./BenchmarksPage";

const origin = { label: "J8", id: 8, exported_at: "2026-11-19T10:03:00+00:00", fingerprint: "ab".repeat(32), dropped: ["solvers.0.options.noise"] };
const openEntry: ManifestBenchmark & { blocked: null } = {
  label: "J8",
  request: {
    problems: ["n_queens"],
    segments: [{ size: 6 }],
    solvers: [{ solver: "probsat", options: {} }],
    repeats: 3,
    timeout: 7,
    rules: [],
    seed: 5,
    imported_from: origin,
  },
  dropped: origin.dropped,
  blocked: null,
};
const manifest: ManifestImport = {
  format_version: 1,
  interpreter: "python",
  dropped: [],
  benchmarks: [
    openEntry,
    { label: "Old solver", request: { problems: ["n_queens"] }, dropped: [], blocked: "Unknown solver: minisat" },
  ],
};

const createdJob: JobSummary = {
  id: 9, rev: 1, label: "J9", kind: "benchmark", title: "Started job", status: "queued", created_at: "2026-12-10T10:00:00+00:00",
  started_at: null, finished_at: null, progress: { current: 0, total: 0, message: "" }, row_count: 0, problems: ["n_queens"], solver: null,
  interpreter: null, tag: null, result_status: null, verified: null, elapsed: null, error: null, export: null, outdated: false,
};

const testCatalog = catalog({
  problems: [
    {
      key: "n_queens",
      title: "N-Queens",
      summary: "",
      description: "",
      category: "",
      image: null,
      result_view: "assignment",
      graph_based: false,
      fields: [field({ name: "size", label: "Board size", kind: "int", default: 8, sweepable: true, min: 1 })],
    },
  ],
  // cdcl: the builder's empty draft starts on it, and the form is built before the import fills it.
  solvers: [
    { key: "cdcl", title: "CDCL", complete: true, summary: "", description: "", fields: [] },
    { key: "probsat", title: "ProbSAT", complete: false, summary: "", description: "", fields: [] },
  ],
});

/** Stub the server: the manifest and the plan answer fine, the plan refuses a negative time limit as the server does, and every call is logged. */
function stubServer(reply: ManifestImport = manifest) {
  const calls: Array<{ method: string; url: string; body: { request: Record<string, unknown> } }> = [];
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ method: init?.method ?? "GET", url, body });
    if (url === "/api/benchmarks/manifest") return new Response(JSON.stringify(reply));
    if (url === "/api/benchmarks/plan") {
      if (Number(body.request.timeout) < 0) {
        return new Response(JSON.stringify({ detail: "Fix the highlighted fields.", errors: { timeout: "must not be negative" } }), { status: 422 });
      }
      return new Response(JSON.stringify({ runs: 3, cases: 1, solvers: ["ProbSAT"], workers: 1, measure_memory: false, rules: [], sample: [], largest: null }));
    }
    if (url === "/api/jobs") return new Response(JSON.stringify(createdJob), { status: 201 });
    return new Response("{}", { status: 404 });
  });
  return calls;
}

function renderApp() {
  return renderWithApp(
    <Routes>
      <Route path="/benchmarks" element={<BenchmarksPage />} />
      <Route path="/benchmarks/new" element={<BenchmarkBuilder />} />
    </Routes>,
    { queryData: [[["catalog"], testCatalog]], initialEntries: ["/benchmarks"] },
  );
}

async function importAndOpen() {
  const input = document.querySelector<HTMLInputElement>('input[type="file"]')!;
  fireEvent.change(input, { target: { files: [new File(["{}"], "manifest.json", { type: "application/json" })] } });
  const entry = (await screen.findByText("J8")).closest<HTMLElement>("[data-manifest-entry]")!;
  fireEvent.click(within(entry).getByRole("button", { name: "Open in builder" }));
}

beforeEach(() => window.localStorage.clear());
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("Opening an imported benchmark in the builder", () => {
  it("fills the builder with the cleaned request, the label as title and the dropped list above the form", async () => {
    stubServer();
    renderApp();
    await importAndOpen();

    expect(await screen.findByRole("heading", { name: "New benchmark" })).toBeTruthy();
    expect((screen.getByLabelText("Name") as HTMLInputElement).value).toBe("J8");
    expect((screen.getByLabelText(/Board size/) as HTMLInputElement).value).toBe("6");
    expect((screen.getByLabelText("Repeats") as HTMLInputElement).value).toBe("3");
    expect((screen.getByLabelText(/Time limit/) as HTMLInputElement).value).toBe("7");
    const note = screen.getByRole("note");
    expect(note.textContent).toContain("Imported from J8");
    expect(note.textContent).toContain("solvers.0.options.noise");
  });

  it("opens an import over an untouched form without asking (#481)", async () => {
    stubServer();
    renderApp();
    await importAndOpen();
    expect((await screen.findByLabelText("Name") as HTMLInputElement).value).toBe("J8");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("titles the builder with the request's title, not the job label (#480)", async () => {
    const entry = openEntry;
    stubServer({ ...manifest, benchmarks: [{ ...entry, request: { ...entry.request, title: "Sudoku sweep" } }] });
    renderApp();
    await importAndOpen();
    expect((await screen.findByLabelText("Name") as HTMLInputElement).value).toBe("Sudoku sweep");
  });

  it("asks before it replaces a changed form, and keeps the form on no (#481)", async () => {
    stubServer();
    window.localStorage.setItem(DRAFT_KEY, JSON.stringify({ ...emptyDraft(testCatalog), title: "Half built", repeats: 5 }));
    renderApp();
    await importAndOpen();

    const prompt = await screen.findByRole("dialog");
    expect(prompt.textContent).toContain("Replace the benchmark you are building with J8?");
    expect((screen.getByLabelText("Name") as HTMLInputElement).value).toBe("Half built");
    fireEvent.click(within(prompt).getByRole("button", { name: "Keep my benchmark" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect((screen.getByLabelText("Name") as HTMLInputElement).value).toBe("Half built");
    expect((screen.getByLabelText("Repeats") as HTMLInputElement).value).toBe("5");
  });

  it("leaves a kept form on Python, and moves a replaced one to the import's PyPy", async () => {
    const withPypy = { ...testCatalog, interpreters: { pypy: { available: true, version: "7.3" } } };
    const pypyEntry = { ...openEntry, request: { ...openEntry.request, interpreter: "pypy" as const } };
    for (const [answer, expected] of [["Keep my benchmark", "python"], ["Replace", "pypy"]] as const) {
      stubServer({ ...manifest, benchmarks: [pypyEntry] });
      window.localStorage.setItem(DRAFT_KEY, JSON.stringify({ ...emptyDraft(withPypy), title: "Half built" }));
      const view = renderWithApp(
        <Routes>
          <Route path="/benchmarks" element={<BenchmarksPage />} />
          <Route path="/benchmarks/new" element={<BenchmarkBuilder />} />
        </Routes>,
        { queryData: [[["catalog"], withPypy]], initialEntries: ["/benchmarks"] },
      );
      await importAndOpen();
      fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: answer }));
      await waitFor(() => expect((screen.getByRole("radio", { name: /PyPy/ }) as HTMLInputElement).checked).toBe(expected === "pypy"));
      view.unmount();
      vi.unstubAllGlobals();
    }
  });

  it("replaces a changed form with the import on yes (#481)", async () => {
    stubServer();
    window.localStorage.setItem(DRAFT_KEY, JSON.stringify({ ...emptyDraft(testCatalog), title: "Half built" }));
    renderApp();
    await importAndOpen();

    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Replace" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect((screen.getByLabelText("Name") as HTMLInputElement).value).toBe("J8");
    expect(screen.getByRole("note").textContent).toContain("Imported from J8");
  });

  it("says in the list and in the builder that PyPy was not found (#477)", async () => {
    const entry = openEntry;
    const dropped = [...origin.dropped, "interpreter=pypy"];
    const withPypy: ManifestImport = {
      ...manifest,
      benchmarks: [{ ...entry, request: { ...entry.request, interpreter: "python", imported_from: { ...origin, dropped } }, dropped }],
    };
    stubServer(withPypy);
    renderApp();
    const input = document.querySelector<HTMLInputElement>('input[type="file"]')!;
    fireEvent.change(input, { target: { files: [new File(["{}"], "manifest.json", { type: "application/json" })] } });
    const card = (await screen.findByText("J8")).closest<HTMLElement>("[data-manifest-entry]")!;
    expect(within(card).getByText(/PyPy was not found on this server/)).toBeTruthy();

    fireEvent.click(within(card).getByRole("button", { name: "Open in builder" }));
    const note = (await screen.findByRole("note")).textContent;
    expect(note).toContain("PyPy was not found on this server");
    expect(note).toContain("so they are dropped: solvers.0.options.noise.");
  });

  it("does not call a missing PyPy an unknown setting (#874)", async () => {
    const dropped = ["interpreter=pypy"];
    stubServer({ ...manifest, benchmarks: [{ ...openEntry, request: { ...openEntry.request, imported_from: { ...origin, dropped } }, dropped }] });
    renderApp();
    await importAndOpen();
    const note = (await screen.findByRole("note")).textContent;
    expect(note).not.toContain("no longer knows");
    expect(note).toContain("PyPy was not found on this server");
  });

  it("starts the edited benchmark with imported_from in its request", async () => {
    const calls = stubServer();
    renderApp();
    await importAndOpen();
    await screen.findByRole("heading", { name: "New benchmark" });

    fireEvent.change(screen.getByLabelText("Repeats"), { target: { value: "4" } });
    await waitFor(() => expect(calls.some((call) => call.url === "/api/benchmarks/plan" && call.body.request.repeats === 4)).toBe(true));
    fireEvent.click(screen.getByRole("button", { name: "Start benchmark" }));

    await waitFor(() => expect(calls.some((call) => call.url === "/api/jobs")).toBe(true));
    const sent = calls.find((call) => call.url === "/api/jobs")!.body.request;
    expect(sent.imported_from).toEqual(origin);
    expect(sent.repeats).toBe(4);
    expect(sent.solvers).toEqual([{ solver: "probsat", options: {} }]);
  });

  it("keeps the import list reachable after the builder", async () => {
    stubServer();
    renderApp();
    await importAndOpen();
    await screen.findByRole("heading", { name: "New benchmark" });

    fireEvent.click(screen.getByRole("button", { name: "Benchmarks" }));
    expect(await screen.findByText("Old solver")).toBeTruthy();
    expect(screen.getByText("J8")).toBeTruthy();
  });

  it("refuses an edit that makes the request invalid with the builder's usual check, and keeps the list", async () => {
    stubServer();
    renderApp();
    await importAndOpen();
    await screen.findByRole("heading", { name: "New benchmark" });
    // The imported request is valid: Start is open until the edit.
    await waitFor(() => expect((screen.getByRole("button", { name: "Start benchmark" }) as HTMLButtonElement).disabled).toBe(false));

    fireEvent.change(screen.getByLabelText(/Time limit/), { target: { value: "-1" } });
    expect(await screen.findByText("Fix the highlighted fields")).toBeTruthy();
    expect(screen.getByText("must not be negative")).toBeTruthy();
    expect((screen.getByRole("button", { name: "Start benchmark" }) as HTMLButtonElement).disabled).toBe(true);

    fireEvent.click(screen.getByRole("button", { name: "Benchmarks" }));
    expect(await screen.findByText("Old solver")).toBeTruthy();
  });

  it("drops the origin when the form is reset", async () => {
    stubServer();
    renderApp();
    await importAndOpen();
    await screen.findByRole("note");

    fireEvent.click(screen.getByRole("button", { name: "Reset the form" }));
    expect(screen.queryByRole("note")).toBeNull();
  });
});

describe("Saving the builder form as a manifest", () => {
  it("downloads one benchmark in the minimal shape and starts no job", async () => {
    const calls = stubServer();
    const blobs: Blob[] = [];
    URL.createObjectURL = vi.fn((blob: Blob) => (blobs.push(blob), "blob:manifest"));
    URL.revokeObjectURL = vi.fn();
    const clicked: Array<{ download: string; href: string }> = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      clicked.push({ download: this.download, href: this.href });
    });
    renderWithApp(<BenchmarkBuilder />, { queryData: [[["catalog"], testCatalog]], initialEntries: ["/benchmarks/new"] });
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "My sweep" } });
    fireEvent.change(screen.getByLabelText("Repeats"), { target: { value: "4" } });
    // The button waits for the plan of the edited form (#467).
    await waitFor(() => expect((screen.getByRole("button", { name: "Save as manifest" }) as HTMLButtonElement).disabled).toBe(false));

    fireEvent.click(screen.getByRole("button", { name: "Save as manifest" }));

    expect(clicked).toHaveLength(1);
    expect(clicked[0].download).toMatch(/\.json$/);
    expect(blobs).toHaveLength(1);
    // jsdom's Blob has no text().
    const text = await new Promise<string>((resolve) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result));
      reader.readAsText(blobs[0]);
    });
    const file = JSON.parse(text);
    expect(Object.keys(file).sort()).toEqual(["benchmarks", "format_version"]);
    expect(file.format_version).toBe(4);
    expect(file.benchmarks).toHaveLength(1);
    expect(file.benchmarks[0].label).toBe("My sweep");
    expect(file.benchmarks[0].request.repeats).toBe(4);
    expect(calls.filter((call) => call.method === "POST" && call.url === "/api/jobs")).toHaveLength(0);
  });

  it("cannot save a form with errors, because the import would list it as blocked", async () => {
    stubServer();
    renderWithApp(<BenchmarkBuilder />, { queryData: [[["catalog"], testCatalog]], initialEntries: ["/benchmarks/new"] });
    const save = () => screen.getByRole("button", { name: "Save as manifest" }) as HTMLButtonElement;
    await waitFor(() => expect(save().disabled).toBe(false));

    fireEvent.change(screen.getByLabelText(/Time limit/), { target: { value: "-1" } });
    expect(await screen.findByText("Fix the highlighted fields")).toBeTruthy();
    expect(save().disabled).toBe(true);
  });

  it("is off from the edit until the plan of that edit returns, then on again (#467)", async () => {
    stubServer();
    renderWithApp(<BenchmarkBuilder />, { queryData: [[["catalog"], testCatalog]], initialEntries: ["/benchmarks/new"] });
    const save = () => screen.getByRole("button", { name: "Save as manifest" }) as HTMLButtonElement;
    await waitFor(() => expect(save().disabled).toBe(false));

    // Before the debounced plan has even been asked for, the old valid plan no longer counts.
    fireEvent.change(screen.getByLabelText(/Time limit/), { target: { value: "-1" } });
    expect(save().disabled).toBe(true);
    expect(await screen.findByText("Fix the highlighted fields")).toBeTruthy();

    fireEvent.change(screen.getByLabelText(/Time limit/), { target: { value: "9" } });
    expect(save().disabled).toBe(true);
    await waitFor(() => expect(save().disabled).toBe(false));
    expect(screen.queryByText("Fix the highlighted fields")).toBeNull();
  });

  it("explains on hover why it cannot save (#476)", async () => {
    stubServer();
    renderWithApp(<BenchmarkBuilder />, { queryData: [[["catalog"], testCatalog]], initialEntries: ["/benchmarks/new"] });
    fireEvent.change(await screen.findByLabelText(/Time limit/), { target: { value: "-1" } });
    expect(await screen.findByText("Fix the highlighted fields")).toBeTruthy();
    fireEvent.mouseEnter(screen.getByRole("button", { name: "Save as manifest" }).parentElement!);
    expect((await screen.findByRole("tooltip")).textContent).toMatch(/Fix the highlighted fields first/);
  });
});

describe("A form too large for the browser (#482)", () => {
  it("shows a note and leaves no older save for a reload", async () => {
    stubServer();
    window.localStorage.setItem(DRAFT_KEY, JSON.stringify({ ...emptyDraft(testCatalog), title: "Older" }));
    renderWithApp(<BenchmarkBuilder />, { queryData: [[["catalog"], testCatalog]], initialEntries: ["/benchmarks/new"] });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("quota", "QuotaExceededError");
    });
    fireEvent.change(await screen.findByLabelText("Name"), { target: { value: "Newer" } });

    expect((await screen.findByRole("status")).textContent).toContain("too large to keep in the browser");
    expect(window.localStorage.getItem(DRAFT_KEY)).toBeNull();
  });
});
