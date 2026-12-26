import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Route, Routes } from "react-router-dom";
import { applyEvents, useLive } from "../api/live";
import type { BenchmarkRow, JobDetail, JobSummary } from "../api/types";
import { benchmarkJobDetail, jobSummary } from "../api/wireSamples";
import { catalog } from "../test/catalog";
import { field } from "../test/fields";
import { emptyDraft } from "../lib/benchmark";
import { renderWithApp } from "../test/render";
import { row } from "../test/rows";
import BenchmarkBuilder, { DRAFT_KEY } from "./BenchmarkBuilder";
import BenchmarkResults from "./BenchmarkResults";

// jsdom has no canvas: the charts are not what these tests read.
vi.mock("../components/charts/EChart", () => ({ EChart: () => null }));

function summary(id: number, created_at: string): JobSummary {
  return { ...jobSummary, id, label: `J${id}`, kind: "benchmark", title: `Benchmark ${id}`, created_at, row_count: 1 };
}

function rowsOf(id: number, rows: BenchmarkRow[]) {
  return { job_id: id, label: `J${id}`, rows };
}

/** The results page of benchmark 1, with benchmark 2 in the live list; fetches of rows answer `serverRows`. */
function renderPage(serverRows: Record<number, BenchmarkRow[]> = {}, ownRows: BenchmarkRow[] | null = [row({ index: 0 })], repeats = 1, shownCatalog = catalog(), address = "/benchmarks/1") {
  const fetched: string[] = [];
  vi.stubGlobal("fetch", async (url: string) => {
    fetched.push(url);
    const id = Number(/\/api\/jobs\/(\d+)\/rows/.exec(url)?.[1]);
    if (serverRows[id]) return new Response(JSON.stringify(rowsOf(id, serverRows[id])));
    return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
  });
  const job: JobDetail = { ...benchmarkJobDetail, id: 1, label: "J1", request: { ...benchmarkJobDetail.request, repeats } };
  const view = renderWithApp(
    <Routes>
      <Route path="/benchmarks/new" element={<BenchmarkBuilder />} />
      <Route path="/benchmarks/:id" element={<BenchmarkResults />} />
    </Routes>,
    {
      initialEntries: [address],
      queryData: [
        [["catalog"], shownCatalog],
        [["job", 1], job],
        ...(ownRows ? [[["rows", 1], rowsOf(1, ownRows)] as [unknown[], unknown]] : []),
      ],
    },
  );
  return { ...view, fetched };
}

/** Pick benchmark `label` in "Compare with other benchmarks". */
function compareWith(label: RegExp) {
  fireEvent.click(screen.getByRole("textbox", { name: "Compare with other benchmarks" }));
  fireEvent.click(screen.getByRole("option", { name: label }));
}

function runsTab() {
  return screen.getByRole("tab", { name: /^Runs/ });
}

beforeEach(() => {
  useLive.setState({ loaded: true, deleted: {}, logs: {}, jobs: { 1: summary(1, "2026-12-01T10:00:00Z"), 2: summary(2, "2026-12-01T11:00:00Z") } });
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("the tag", () => {
  /** The page of benchmark 1 with `partial` over its detail; a PATCH answers `status`. */
  function renderTagged(partial: Partial<JobDetail>, status = 200) {
    const { queryClient } = renderPage();
    act(() => {
      queryClient.setQueryData(["job", 1], (job: JobDetail) => ({ ...job, ...partial }));
    });
    const patches: string[] = [];
    vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
      if (init?.method !== "PATCH") return new Response("{}", { status: 404 });
      patches.push(`${url} ${init.body}`);
      const reply = status === 200 ? { ...summary(1, "2026-12-01T10:00:00Z"), rev: 99 } : { message: "J1 is running" };
      return new Response(JSON.stringify(reply), { status });
    });
    return patches;
  }

  it.each([
    ["sets", null, "encodings", '{"tag":"encodings"}'],
    ["changes", "encodings", "other", '{"tag":"other"}'],
    ["removes", "encodings", " ", '{"tag":null}'],
  ])("%s the tag of a finished benchmark", async (_name, tag, typed, body) => {
    const patches = renderTagged({ status: "done", tag });
    await waitFor(() => expect(screen.getByRole("textbox", { name: "Tag" })).toHaveProperty("value", tag ?? ""));
    const input = screen.getByRole("textbox", { name: "Tag" });
    const save = screen.getByRole("button", { name: "Save tag" });
    expect(save).toHaveProperty("disabled", true);
    fireEvent.change(input, { target: { value: typed } });
    fireEvent.click(save);
    await waitFor(() => expect(patches).toEqual([`/api/jobs/1 ${body}`]));
  });

  it("shows the saved tag without a live event, keeps the focus, and takes no text during the save", async () => {
    renderPage();
    let answer = () => {};
    vi.stubGlobal("fetch", (_url: string, init?: RequestInit) => {
      const saved = { ...benchmarkJobDetail, id: 1, status: "done", tag: "b", rev: 99 };
      if (init?.method !== "PATCH") return Promise.resolve(new Response(JSON.stringify(saved)));
      return new Promise<Response>((resolve) => {
        answer = () => resolve(new Response(JSON.stringify({ ...summary(1, "2026-12-01T10:00:00Z"), tag: "b", rev: 99 })));
      });
    });
    const input = await screen.findByRole("textbox", { name: "Tag" });
    input.focus();
    fireEvent.change(input, { target: { value: " b " } });
    fireEvent.submit(input);
    await waitFor(() => expect(input).toHaveProperty("readOnly", true));
    answer();
    await waitFor(() => expect(input).toHaveProperty("value", "b")); // trimmed: the saved tag, not the typed text
    expect(input).toHaveProperty("readOnly", false);
    expect(document.activeElement).toBe(input);
    expect(screen.getByRole("button", { name: "Save tag" })).toHaveProperty("disabled", true);
  });

  it("offers the other tags while the field holds the saved one", async () => {
    useLive.getState().upsertJob({ ...summary(2, "2026-12-01T11:00:00Z"), tag: "queens" });
    useLive.getState().upsertJob({ ...summary(3, "2026-12-01T12:00:00Z"), tag: "encodings" });
    renderTagged({ status: "done", tag: "encodings" });
    await waitFor(() => expect(screen.getByRole("textbox", { name: "Tag" })).toHaveProperty("value", "encodings"));
    const input = screen.getByRole("textbox", { name: "Tag" });
    fireEvent.click(input);
    expect(screen.getByRole("option", { name: "queens" })).toBeTruthy();
    fireEvent.change(input, { target: { value: "enc" } });
    expect(screen.queryByRole("option", { name: "queens" })).toBeNull();
  });

  it("shows the message of a refused change", async () => {
    renderTagged({ status: "done", tag: null }, 409);
    fireEvent.change(await screen.findByRole("textbox", { name: "Tag" }), { target: { value: "x" } });
    fireEvent.click(screen.getByRole("button", { name: "Save tag" }));
    await screen.findByText("J1 is running");
  });

  it.each(["queued", "running", "cancelling"] as const)("shows the tag of a %s benchmark without a way to change it", async (status) => {
    renderTagged({ status, tag: "encodings" });
    await screen.findByTitle("Tag: encodings");
    expect(screen.queryByRole("textbox", { name: "Tag" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Save tag" })).toBeNull();
  });

  /** A catalog with the solver of the job: the builder needs it. */
  const withCdcl = () => catalog({ solvers: [{ key: "cdcl", title: "CDCL", complete: true, summary: "", description: "", fields: [] }] });

  it("fills the builder's Tag field on Edit as new and changes no tag", async () => {
    const { queryClient } = renderPage({}, [row({ index: 0 })], 1, withCdcl());
    act(() => {
      queryClient.setQueryData(["job", 1], (job: JobDetail) => ({ ...job, status: "done", tag: "encodings" }));
    });
    const calls: string[] = [];
    vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
      calls.push(`${init?.method ?? "GET"} ${url}`);
      return new Response(JSON.stringify(benchmarkJobDetail.request));
    });
    fireEvent.click(await screen.findByRole("button", { name: "Edit as new" }));
    await waitFor(() => expect(screen.getByRole("textbox", { name: "Tag" })).toHaveProperty("value", "encodings"));
    expect(calls.filter((call) => !call.endsWith("/api/benchmarks/plan"))).toEqual(["GET /api/jobs/1/request"]);
    window.localStorage.clear();
  });

  it("opens the copy in the builder when the browser cannot save it, not an older draft (#842)", async () => {
    const shown = withCdcl();
    window.localStorage.setItem(DRAFT_KEY, JSON.stringify({ ...emptyDraft(shown), title: "Older", tag: "old-tag", repeats: 9 }));
    const { queryClient } = renderPage({}, [row({ index: 0 })], 1, shown);
    act(() => {
      queryClient.setQueryData(["job", 1], (job: JobDetail) => ({ ...job, status: "done", title: "Sweep", tag: "encodings" }));
    });
    vi.stubGlobal("fetch", async (url: string) =>
      url === "/api/jobs/1/request"
        ? new Response(JSON.stringify({ ...benchmarkJobDetail.request, repeats: 4 }))
        : new Response("{}", { status: 404 }),
    );
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("quota", "QuotaExceededError");
    });
    fireEvent.click(await screen.findByRole("button", { name: "Edit as new" }));

    expect(await screen.findByRole("heading", { name: "New benchmark" })).toBeTruthy();
    await waitFor(() => expect((screen.getByLabelText("Name") as HTMLInputElement).value).toBe("Sweep (copy)"));
    expect((screen.getByLabelText("Repeats") as HTMLInputElement).value).toBe("4");
    expect((screen.getByRole("textbox", { name: "Tag" }) as HTMLInputElement).value).toBe("encodings");
    window.localStorage.clear();
  });
});

describe("the text of a queued benchmark", () => {
  it.each([
    [null, "Waiting for a free worker..."],
    ["encodings", "Waiting for a free worker, or for another tagged benchmark to end..."],
  ])("names what it can wait for with the tag %s (#769)", async (tag, text) => {
    const { queryClient } = renderPage();
    act(() => {
      queryClient.setQueryData(["job", 1], (job: JobDetail) => ({ ...job, status: "queued", tag }));
    });
    await screen.findByText(text); // throws when it is not there
  });
});

describe("opened by a tag's Export (TAG-10)", () => {
  const tagged = (id: number, status: JobSummary["status"]): JobSummary => ({ ...summary(id, `2026-12-01T1${id}:00:00Z`), tag: "a b", status });
  const jobs = () => ({ 1: tagged(1, "done"), 2: tagged(2, "done"), 3: tagged(3, "failed"), 4: { ...summary(4, "2026-12-01T14:00:00Z"), tag: "other", status: "done" as const } });
  const openByTag = (rows: Record<number, BenchmarkRow[]> = { 2: [row({ index: 0 })] }) =>
    renderPage(rows, [row({ index: 0 })], 1, catalog(), "/benchmarks/1?tag=a%20b");
  const csv = () => {
    fireEvent.click(screen.getByRole("button", { name: "Export" }));
    return screen.getByRole("link", { name: "Benchmark CSV" }).getAttribute("href");
  };

  it("chooses the other done benchmarks of the tag and names the ones it left out", async () => {
    useLive.setState({ jobs: jobs() });
    openByTag();
    await waitFor(() => expect(runsTab().textContent).toContain("Runs (2)"));
    expect(screen.getByText(/J3 \(failed\)/)).toBeTruthy();
    expect(screen.queryByText(/J4 \(/)).toBeNull();
    expect(csv()).toBe("/api/export.csv?jobs=1,2");
  });

  it("waits for the job list, then leaves the choice to the user", async () => {
    useLive.setState({ loaded: false, jobs: {} });
    openByTag();
    act(() => useLive.getState().setJobs(Object.values(jobs())));
    await waitFor(() => expect(runsTab().textContent).toContain("Runs (2)"));
    compareWith(/J2: Benchmark 2/); // a second pick removes it
    act(() => useLive.getState().setJobs(Object.values(jobs())));
    expect(runsTab().textContent).toContain("Runs (1)");
  });

  it("names the tag's benchmarks of now: not one that lost the tag, and the one a rerun added", async () => {
    useLive.setState({ jobs: jobs() });
    openByTag();
    await screen.findByText(/J3 \(failed\)/);
    act(() => {
      useLive.getState().upsertJob({ ...tagged(3, "failed"), tag: null, rev: 99 });
      useLive.getState().upsertJob({ ...tagged(5, "queued"), rev: 99 });
    });
    expect(screen.queryByText(/J3 \(/)).toBeNull();
    expect(screen.getByText(/J5 \(queued\)/)).toBeTruthy();
  });

  it("drops the note on the page of another benchmark", async () => {
    useLive.setState({ jobs: jobs() });
    const { queryClient } = renderPage({ 2: [row({ index: 0 })], 4: [row({ index: 0 })] }, [row({ index: 0 })], 1, catalog(), "/benchmarks/1?tag=a%20b");
    act(() => queryClient.setQueryData(["job", 4], { ...benchmarkJobDetail, id: 4, label: "J4", status: "done" }));
    await screen.findByText(/J3 \(failed\)/);
    act(() => queryClient.setQueryData(["job", 1], (job: JobDetail) => ({ ...job, status: "done" })));
    vi.stubGlobal("fetch", async (url: string) =>
      url.endsWith("/rerun") ? new Response(JSON.stringify({ ...tagged(4, "done"), rev: 99 })) : new Response("{}", { status: 404 }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Rerun" }));
    await waitFor(() => expect(screen.queryByText(/Left out of the tag/)).toBeNull());
  });

  it("takes the tag off the old benchmark after a rerun while the live connection is down, without a second request (#618)", async () => {
    useLive.setState({ jobs: jobs(), connected: false });
    const { queryClient } = openByTag();
    act(() => queryClient.setQueryData(["job", 1], (job: JobDetail) => ({ ...job, status: "done", tag: "a b" })));
    const urls: string[] = [];
    vi.stubGlobal("fetch", async (url: string) => {
      urls.push(url);
      return url.endsWith("/rerun") ? new Response(JSON.stringify(tagged(6, "queued"))) : new Response("{}", { status: 404 });
    });
    fireEvent.click(await screen.findByRole("button", { name: "Rerun" }));
    await waitFor(() => expect(useLive.getState().jobs[6]?.tag).toBe("a b"));
    expect(useLive.getState().jobs[1].tag).toBeNull();
    expect(queryClient.getQueryData<JobDetail>(["job", 1])?.tag).toBeNull();
    expect(urls).not.toContain("/api/jobs");
  });

  it("ignores the tag when the page's benchmark does not have it", async () => {
    useLive.setState({ jobs: { ...jobs(), 1: { ...tagged(1, "done"), tag: null } } });
    openByTag();
    await waitFor(() => expect(runsTab().textContent).toContain("Runs (1)"));
    expect(screen.queryByText(/Left out of the tag/)).toBeNull();
  });

  it("names a benchmark without CNF features in the greyed-out Extended export", async () => {
    useLive.setState({ jobs: jobs() });
    const { queryClient } = openByTag();
    act(() => {
      queryClient.setQueryData(["job", 1], (job: JobDetail) => ({ ...job, status: "done", result: { cnf_features_version: 1 } }));
      queryClient.setQueryData(["job", 2], { ...benchmarkJobDetail, id: 2, label: "J2", status: "done", result: null });
    });
    await waitFor(() => expect(runsTab().textContent).toContain("Runs (2)"));
    fireEvent.click(screen.getByRole("button", { name: "Export" }));
    const extended = screen.getByRole("button", { name: "Extended export" });
    expect(extended.getAttribute("aria-disabled")).toBe("true");
    fireEvent.mouseEnter(extended);
    expect(await screen.findByText("J2 has no CNF features: it ran before they were computed")).toBeTruthy();
  });
});

describe("the Skip case button", () => {
  it("says before the press that every running case is skipped, not one (#861)", async () => {
    const { queryClient } = renderPage();
    act(() => {
      queryClient.setQueryData(["job", 1], (job: JobDetail) => ({ ...job, status: "running" }));
    });
    fireEvent.mouseEnter(await screen.findByRole("button", { name: "Skip case" }));
    expect((await screen.findByRole("tooltip")).textContent).toBe("Skip the unfinished runs of every case that runs now, and continue");
  });
});

describe("the Runs table", () => {
  it("numbers the repeats of an instance 1.1 and 1.2, and says what that means (#662)", async () => {
    // jsdom has no layout: without a height, the virtualised table renders no rows.
    vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(520);
    const cases = [["seed=1", 1], ["seed=1", 2], ["seed=2", 1], ["seed=2", 2]] as const;
    renderPage({}, cases.map(([case_label, repeat], index) => row({ index, case_index: index, case_label, repeat, solver_seed: 7 })), 2);
    fireEvent.click(runsTab());

    const rows = await screen.findAllByRole("row", { name: /^Run / });
    const cells = rows.map((element) => within(element).getAllByRole("cell").slice(0, 2).map((cell) => cell.textContent));
    expect(cells).toEqual([
      ["1.1", "seed=1"],
      ["1.2", "seed=1"],
      ["2.1", "seed=2"],
      ["2.2", "seed=2"],
    ]);
    expect(within(rows[1]).getByTitle("Instance 1, repeat 2 (case 2)").textContent).toBe("1.2");
    expect(screen.getByText(/1\.2 means instance 1, repeat 2/)).toBeTruthy();
    expect(rows[1].getAttribute("aria-label")).toMatch(/^Run 1\.2: seed=1, CDCL/);
  });

  it("shows plain numbers and no explanation without repeats (#662)", async () => {
    vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(520);
    renderPage();
    fireEvent.click(runsTab());

    const [only] = await screen.findAllByRole("row", { name: /^Run 1: / });
    expect(within(only).getAllByRole("cell")[0].textContent).toBe("1");
    expect(screen.queryByText(/means instance/)).toBeNull();
  });
});

describe("comparing benchmarks", () => {
  it("shows both patches of a compared run's rows, also when they carry the same update time (#130)", async () => {
    const { queryClient } = renderPage({ 2: [row({ index: 0 })] });
    compareWith(/J2: Benchmark 2/);
    await waitFor(() => expect(runsTab().textContent).toContain("Runs (2)"));

    const now = Date.now();
    act(() => {
      queryClient.setQueryData(["rows", 2], rowsOf(2, [row({ index: 0 }), row({ index: 1 })]), { updatedAt: now });
    });
    await waitFor(() => expect(runsTab().textContent).toContain("Runs (3)"));
    act(() => {
      queryClient.setQueryData(["rows", 2], rowsOf(2, [row({ index: 0 }), row({ index: 1 }), row({ index: 2 })]), { updatedAt: now });
    });

    // React Query tells its observers on a timer, so the page shows a patch a moment later.
    await waitFor(() => expect(runsTab().textContent).toContain("Runs (4)"));
  });

  it("shows the Problem column when the compared run is a graph suite (#134)", async () => {
    renderPage({ 2: [row({ index: 0, problem: "clique" }), row({ index: 1, problem: "graph_coloring" })] });
    fireEvent.click(runsTab());
    expect(screen.queryByRole("columnheader", { name: /^Problem/ })).toBeNull();

    compareWith(/J2: Benchmark 2/);

    expect(await screen.findByRole("columnheader", { name: /^Problem/ })).toBeTruthy();
  });

  it("drops a compared run that is deleted, and does not fetch it again (#133)", async () => {
    const { queryClient, fetched } = renderPage({ 2: [row({ index: 0 })] });
    compareWith(/J2: Benchmark 2/);
    await waitFor(() => expect(runsTab().textContent).toContain("Runs (2)"));

    const before = fetched.length;
    act(() => applyEvents([{ type: "deleted", job_id: 2 }], queryClient));

    await waitFor(() => expect(runsTab().textContent).toContain("Runs (1)"));
    const picker = screen.getByRole("textbox", { name: "Compare with other benchmarks" }).closest(".mantine-MultiSelect-root") as HTMLElement;
    expect(within(picker).queryByText(/J2/)).toBeNull();
    expect(fetched.slice(before).filter((url) => url.startsWith("/api/jobs/2"))).toEqual([]);
  });

  it("does not mix in a new job that took a compared run's number after a numbering reset (#133)", async () => {
    const { queryClient, fetched } = renderPage({ 2: [row({ index: 0 })] });
    compareWith(/J2: Benchmark 2/);
    await waitFor(() => expect(runsTab().textContent).toContain("Runs (2)"));

    const before = fetched.length;
    // Every job was deleted and the numbers restarted: new benchmarks took numbers 1 and 2.
    act(() => {
      applyEvents([{ type: "deleted", job_id: 1 }, { type: "deleted", job_id: 2 }, { type: "numbering_reset" }], queryClient);
      queryClient.setQueryData(["job", 1], { ...benchmarkJobDetail, id: 1, label: "J1" });
      queryClient.setQueryData(["rows", 1], rowsOf(1, [row({ index: 0 })]));
      useLive.getState().upsertJob(summary(1, "2026-12-02T09:00:00Z"));
      useLive.getState().upsertJob({ ...summary(2, "2026-12-02T09:01:00Z"), title: "Newer benchmark" });
    });

    await waitFor(() => expect(runsTab().textContent).toContain("Runs (1)"));
    expect(fetched.slice(before).filter((url) => url.startsWith("/api/jobs/2"))).toEqual([]);
  });
});

describe("a blank random seed on the Setup tab (#668)", () => {
  const { solvers } = benchmarkJobDetail.request as { solvers: { solver: string }[] };
  const random_seed = field({ name: "random_seed", label: "Random seed", kind: "seed", optional: true, placeholder: "random", benchmark_placeholder: "from the benchmark seed" });
  const seeded = catalog({ solvers: [{ key: solvers[0].solver, title: "Solver", complete: true, summary: "", description: "", fields: [random_seed] }] });
  const used = (cell: HTMLElement) => cell.closest("tr")!.querySelectorAll("td")[1].textContent;

  it.each([
    ["whose runs have a solver seed", { solver_seed: 7 }, "from the benchmark seed"],
    ["from before runs had a solver seed", {}, "random"],
  ])("says what it means in a benchmark %s", (_what, seed, shown) => {
    renderPage({}, [row({ index: 0, ...seed })], 1, seeded);
    fireEvent.click(screen.getByRole("tab", { name: "Setup" }));
    expect(used(screen.getAllByText("Random seed")[0])).toBe(shown);
  });

  it("is not shown before the rows say which of the two it is", async () => {
    renderPage({ 1: [row({ index: 0 })] }, null, 1, seeded);
    fireEvent.click(screen.getByRole("tab", { name: "Setup" }));
    expect(screen.queryByText("Random seed")).toBeNull();
    expect(used((await screen.findAllByText("Random seed"))[0])).toBe("random");
  });
});
