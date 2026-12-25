import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useLive } from "../api/live";
import type { Catalog, JobStatus, JobSummary } from "../api/types";
import { manifestImport } from "../api/wireSamples";
import { catalog } from "../test/catalog";
import { renderWithApp } from "../test/render";
import BenchmarksPage from "./BenchmarksPage";

/** Stub the server: every call is logged, and POST /api/benchmarks/manifest answers `reply`. */
function stubServer(reply: { status: number; body: unknown }) {
  const calls: Array<{ method: string; url: string; body: unknown; contentType: string | null }> = [];
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    calls.push({
      method: init?.method ?? "GET",
      url,
      body: init?.body,
      contentType: new Headers(init?.headers).get("content-type"),
    });
    return new Response(JSON.stringify(reply.body), { status: reply.status });
  });
  return calls;
}

function renderPage() {
  return renderWithApp(<BenchmarksPage />, { queryData: [[["catalog"], catalog()]] });
}

/** Pick `text` as the file of the "Import manifest" button. */
function pickFile(text: string) {
  const input = document.querySelector<HTMLInputElement>('input[type="file"]')!;
  const file = new File([text], "manifest.json", { type: "application/json" });
  fireEvent.change(input, { target: { files: [file] } });
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("Import manifest", () => {
  it("lists each benchmark with its label and its dropped settings, and a blocked one with its reason", async () => {
    const calls = stubServer({ status: 200, body: manifestImport });
    renderPage();
    const file = JSON.stringify({ format_version: 1, benchmarks: [{ label: "J8", request: {} }] });
    pickFile(file);

    expect(await screen.findByText("J8")).toBeTruthy();
    expect(screen.getByText(/solvers\.0\.options\.noise/)).toBeTruthy();
    expect(screen.getByText("Old solver")).toBeTruthy();
    expect(screen.getByText("Unknown solver: minisat")).toBeTruthy();
    expect(screen.getByText("This benchmark has no request.")).toBeTruthy();

    // The browser posts the file's JSON as the body, not the file as an upload.
    expect(calls).toHaveLength(1);
    expect(calls[0].method).toBe("POST");
    expect(calls[0].url).toBe("/api/benchmarks/manifest");
    expect(calls[0].body).toBe(file);
    expect(calls[0].contentType).toBe("application/json");
  });

  it("posts a seed too large for a JavaScript number with all its digits, and 2.0 as 2", async () => {
    const calls = stubServer({ status: 200, body: manifestImport });
    renderPage();
    pickFile('{ "format_version": 2.0, "benchmarks": [{ "label": "J8", "request": { "seed": 9007199254740993 } }] }');
    await screen.findByText("J8");

    expect(calls[0].body).toBe('{"format_version":2,"benchmarks":[{"label":"J8","request":{"seed":"9007199254740993"}}]}');
  });

  it("makes a blocked entry unclickable and starts no benchmark", async () => {
    const calls = stubServer({ status: 200, body: manifestImport });
    renderPage();
    pickFile('{"format_version": 1, "benchmarks": []}');
    await screen.findByText("Old solver");

    expect(screen.getByText("J8").closest("[data-manifest-entry]")!.getAttribute("data-blocked")).toBe("false");
    for (const name of ["Old solver", "No request"]) {
      const entry = screen.getByText(name).closest("[data-manifest-entry]")!;
      expect(entry.getAttribute("data-blocked")).toBe("true");
      expect(entry.querySelector("button, a")).toBeNull();
    }
    // Only the manifest call went out: the import creates no job.
    expect(calls.map((call) => `${call.method} ${call.url}`)).toEqual(["POST /api/benchmarks/manifest"]);
  });

  it("shows one message and no list for a file that is not JSON, without calling the server", async () => {
    const calls = stubServer({ status: 200, body: manifestImport });
    renderPage();
    pickFile("{not json");

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("not valid JSON");
    expect(screen.queryByText("J8")).toBeNull();
    expect(calls).toHaveLength(0);
  });

  it("shows the 422 message, the newer-version one included, and no list", async () => {
    const message = "This file was made by a newer WizSAT (format 3). Update WizSAT to load it.";
    stubServer({ status: 422, body: { detail: message } });
    renderPage();
    pickFile('{"format_version": 3, "benchmarks": []}');

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain(message);
    expect(screen.queryByText("J8")).toBeNull();
  });

  it("imports the same file again after a pick, so a fixed manifest can be loaded", async () => {
    stubServer({ status: 200, body: manifestImport });
    renderPage();
    // A browser fires change only when the input's value differs, so the page must clear it after each pick.
    // jsdom keeps a file input's value empty, so the test watches the writes to it instead.
    const input = document.querySelector<HTMLInputElement>('input[type="file"]')!;
    const writes: string[] = [];
    Object.defineProperty(input, "value", { configurable: true, get: () => "", set: (value: string) => writes.push(value) });
    pickFile('{"format_version": 1, "benchmarks": []}');
    await screen.findByText("J8");
    expect(writes).toEqual([""]);
  });

  it("drops the list of an earlier file when the next file fails", async () => {
    stubServer({ status: 200, body: manifestImport });
    renderPage();
    pickFile('{"format_version": 1, "benchmarks": []}');
    await screen.findByText("J8");

    pickFile("{not json");
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(screen.queryByText("J8")).toBeNull();
  });
});

describe("Run selected", () => {
  const preset = (key: string, labels: string[]) =>
    ({ key, title: `Preset ${key}`, description: "", labels, cases: 1, runs: 1, request: { problems: [key], interpreter: "python" } }) as unknown as Catalog["presets"][number];
  const presets = [preset("a", ["encodings"]), preset("b", ["encodings", "report"]), preset("c", ["report"])];
  const tagged = (...tags: string[]) => useLive.setState({ jobs: Object.fromEntries(tags.map((tag, id) => [id, { id, tag, kind: "solve" } as unknown as JobSummary])) });
  const renderPresets = (more: Partial<Catalog> = {}) => renderWithApp(<BenchmarksPage />, { queryData: [[["catalog"], catalog({ presets, limits: { max_clauses: 1, max_benchmark_runs: 1, max_workers: 4 }, ...more })]] });
  const ticked = () => presets.filter((item) => (screen.getByRole("checkbox", { name: `Select ${item.title}` }) as HTMLInputElement).checked).map((item) => item.key);
  const clickLabel = (label: string) => fireEvent.click(screen.getAllByRole("button", { name: label })[0]);
  const openDialog = () => fireEvent.click(screen.getByRole("button", { name: /^Run selected/ }));
  const tagField = () => screen.getByRole("textbox", { name: "Tag" }) as HTMLInputElement;
  const start = () => screen.getByRole("button", { name: "Start" }) as HTMLButtonElement;

  beforeEach(() => useLive.setState({ loaded: true }));
  afterEach(() => useLive.setState({ jobs: {}, loaded: false }));

  it("waits for the job list, which says which tags are in use", () => {
    useLive.setState({ loaded: false });
    renderPresets();
    clickLabel("encodings");
    expect((screen.getByRole("button", { name: /^Run selected/ }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("offers the last clicked label that a ticked preset still has", () => {
    renderPresets();
    clickLabel("encodings");
    clickLabel("report");
    // The second click on "report" also unticks b; a still has "encodings".
    clickLabel("report");
    openDialog();
    expect(tagField().value).toBe("encodings");
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Select Preset c" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Select Preset a" }));
    openDialog();
    expect(tagField().value).toBe("");
  });

  it("does not say that nothing started when the connection was cut", async () => {
    vi.stubGlobal("fetch", async () => Promise.reject(new TypeError("cut")));
    renderPresets();
    clickLabel("encodings");
    openDialog();
    fireEvent.click(start());
    expect(await screen.findByText(/Look at "Your benchmarks"/)).toBeTruthy();
    expect(screen.queryByText("Nothing was started")).toBeNull();
  });

  it("shows no join text for its own benchmarks, which arrive before the reply", async () => {
    vi.stubGlobal("fetch", () => new Promise(() => {}));
    renderPresets();
    clickLabel("encodings");
    openDialog();
    fireEvent.click(start());
    await waitFor(() => expect((screen.getByRole("button", { name: "Cancel" }) as HTMLButtonElement).disabled).toBe(true));
    act(() => tagged("encodings"));
    expect(screen.queryByText(/join/)).toBeNull();
  });

  it("cannot be changed during the call: a change would drop the reply and allow a second start (#618)", async () => {
    vi.stubGlobal("fetch", () => new Promise(() => {}));
    renderPresets({ interpreters: { pypy: { available: true, version: "7.3" } } });
    clickLabel("encodings");
    openDialog();
    await waitFor(() => expect(screen.getByRole("dialog").contains(document.activeElement)).toBe(true)); // the opening dialog moves the focus
    const workers = screen.getByRole("textbox", { name: "Parallel cases" }) as HTMLInputElement;
    expect([tagField().readOnly, workers.readOnly]).toEqual([false, false]);
    fireEvent.change(workers, { target: { value: "99" } }); // above the maximum: leaving the field corrects it
    fireEvent.click(start());
    await waitFor(() => expect(start().disabled).toBe(true));
    fireEvent.blur(workers);
    expect([tagField().readOnly, workers.readOnly]).toEqual([true, true]);
    fireEvent.click(screen.getByRole("radio", { name: /^PyPy/ }));
    expect((screen.getByRole("radio", { name: "Python" }) as HTMLInputElement).checked).toBe(true);
    await act(async () => {}); // a reset() shows up only after the mutation has told the page
    expect([start().disabled, workers.value]).toEqual([true, "99"]);
  });

  it("ticks every preset with a label on a click, and unticks them on the second", () => {
    renderPresets();
    expect((screen.getByRole("button", { name: /^Run selected/ }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole("checkbox", { name: "Select Preset c" }));
    clickLabel("encodings");
    expect(ticked()).toEqual(["a", "b", "c"]);
    clickLabel("encodings");
    expect(ticked()).toEqual(["c"]);
  });

  it("starts the tag field empty after ticks by hand, and requires a tag", () => {
    renderPresets();
    fireEvent.click(screen.getByRole("checkbox", { name: "Select Preset a" }));
    openDialog();
    expect(tagField().value).toBe("");
    expect(start().disabled).toBe(true);
    expect(screen.getByText(/disturbs/)).toBeTruthy();
  });

  it("puts the next free name of the clicked label in the field, and says who joins a tag in use", () => {
    tagged("encodings", "encodings", "encodings 2");
    renderPresets();
    clickLabel("encodings");
    openDialog();
    expect(tagField().value).toBe("encodings 3");
    expect(screen.queryByText(/join/)).toBeNull();
    fireEvent.change(tagField(), { target: { value: " encodings " } });
    expect(screen.getByText(/2 benchmarks have this tag\. The new ones join them\./)).toBeTruthy();
  });

  it("posts the ticked presets as one group, then closes and clears the ticks", async () => {
    const calls = stubServer({ status: 201, body: { jobs: [] } });
    renderPresets();
    clickLabel("encodings");
    openDialog();
    fireEvent.click(start());
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(calls.map((call) => `${call.method} ${call.url}`)).toEqual(["POST /api/benchmarks/group"]);
    expect(JSON.parse(calls[0].body as string)).toEqual({
      tag: "encodings",
      interpreter: "python",
      workers: 1,
      benchmarks: [presets[0], presets[1]].map(({ title, request }) => ({ title, request })),
    });
    expect(ticked()).toEqual([]);
  });

  it("stays open with the ticks and names the refused benchmark", async () => {
    stubServer({ status: 422, body: { message: "refused", errors: { "benchmarks.1.solvers": "unknown solver" } } });
    renderPresets();
    clickLabel("encodings");
    openDialog();
    fireEvent.click(start());
    expect(await screen.findByText("Preset b: solvers: unknown solver")).toBeTruthy();
    expect(screen.getByRole("dialog")).toBeTruthy();
    expect(ticked()).toEqual(["a", "b"]);
  });
});

describe("Run selected from a manifest", () => {
  const request = (interpreter: string) => ({ problems: ["n_queens"], workers: 2, interpreter });
  const file = (extra: object = {}) => ({
    format_version: 1,
    interpreter: "python",
    dropped: [] as string[],
    benchmarks: [
      { label: "J8", request: request("python"), dropped: [], blocked: null },
      { label: "Old solver", request: {}, dropped: [], blocked: "Unknown solver: minisat" },
      { label: "J9", request: { ...request("python"), title: "Own title" }, dropped: [], blocked: null },
    ],
    ...extra,
  });
  const withPypy = { interpreters: { pypy: { available: true, version: "7.3" } }, limits: { max_clauses: 1, max_benchmark_runs: 1, max_workers: 4 } };

  async function importList(manifest: object, extra: Partial<Catalog> = withPypy) {
    const calls: Array<{ url: string; body: string }> = [];
    vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
      calls.push({ url, body: init?.body as string });
      const group = url === "/api/benchmarks/group";
      return new Response(JSON.stringify(group ? { jobs: [] } : manifest), { status: group ? 201 : 200 });
    });
    renderWithApp(<BenchmarksPage />, { queryData: [[["catalog"], catalog(extra)]] });
    pickFile('{"format_version": 1, "benchmarks": []}');
    await screen.findByText("J8");
    return calls;
  }

  const list = () => within(screen.getByRole("region", { name: "Imported benchmarks" }));
  const box = (name: string) => list().getByRole("checkbox", { name }) as HTMLInputElement;
  const run = () => list().getByRole("button", { name: /^Run selected/ }) as HTMLButtonElement;
  const dialog = () => within(screen.getByRole("dialog"));
  const startWithTag = () => {
    fireEvent.change(dialog().getByRole("textbox", { name: "Tag" }), { target: { value: "file" } });
    fireEvent.click(dialog().getByRole("button", { name: "Start" }));
  };

  beforeEach(() => useLive.setState({ loaded: true }));
  afterEach(() => useLive.setState({ jobs: {}, loaded: false }));

  it("ticks one by one or all at once, and never a blocked benchmark", async () => {
    await importList(file());
    expect(run().disabled).toBe(true);
    expect(list().queryByRole("checkbox", { name: "Select Old solver" })).toBeNull();

    fireEvent.click(box("Select J8"));
    expect(run().textContent).toBe("Run selected (1)");
    expect(box("Select all").indeterminate).toBe(true);
    fireEvent.click(box("Select all"));
    expect([box("Select J8").checked, box("Select J9").checked, box("Select all").checked]).toEqual([true, true, true]);
    expect(run().textContent).toBe("Run selected (2)");
    fireEvent.click(box("Select all"));
    expect([box("Select J8").checked, box("Select J9").checked]).toEqual([false, false]);
    expect(run().disabled).toBe(true);
  });

  it("starts at the file's interpreter and workers, with an empty tag, then clears the ticks", async () => {
    const calls = await importList(file({ interpreter: "pypy" }));
    fireEvent.click(box("Select all"));
    fireEvent.click(run());
    expect((dialog().getByRole("textbox", { name: "Tag" }) as HTMLInputElement).value).toBe("");
    const workers = dialog().getByRole("textbox", { name: "Parallel cases" }) as HTMLInputElement;
    expect([workers.value, workers.placeholder]).toEqual(["", "as in the file"]);
    startWithTag();
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());

    expect(JSON.parse(calls[1].body)).toEqual({
      tag: "file",
      interpreter: "pypy",
      workers: null,
      benchmarks: [
        { title: "J8", request: request("python") },
        { title: "Own title", request: { ...request("python"), title: "Own title" } },
      ],
    });
    expect(box("Select J8").checked).toBe(false);
  });

  it("replaces the file's workers with one number for all", async () => {
    const calls = await importList(file());
    fireEvent.click(box("Select J8"));
    fireEvent.click(run());
    fireEvent.change(dialog().getByRole("textbox", { name: "Parallel cases" }), { target: { value: "3" } });
    startWithTag();
    await waitFor(() => expect(calls).toHaveLength(2));
    expect(JSON.parse(calls[1].body).workers).toBe(3);
  });

  it.each([
    ["PyPy that the server did not find", ["interpreter=pypy"], /PyPy was not found on this server/],
    ["an interpreter that does not exist", ["interpreter=PyPy"], /The file names the interpreter "PyPy", which does not exist, so it was not used/],
  ])("starts at Python and says so for %s", async (_case, dropped, message) => {
    const calls = await importList(file({ dropped }), { limits: withPypy.limits });
    fireEvent.click(box("Select J8"));
    fireEvent.click(run());
    expect(dialog().getByText(message)).toBeTruthy();
    startWithTag();
    await waitFor(() => expect(calls).toHaveLength(2));
    expect(JSON.parse(calls[1].body).interpreter).toBe("python");
  });

  it("drops the ticks when another file is imported", async () => {
    await importList(file());
    fireEvent.click(box("Select J8"));
    pickFile('{"format_version": 1, "benchmarks": []}');
    await waitFor(() => expect(box("Select J8").checked).toBe(false));
  });
});

describe("Your benchmarks by tag", () => {
  const bench = (id: number, tag: string | null, status: JobStatus, kind: JobSummary["kind"] = "benchmark") =>
    ({ id, rev: 1, tag, status, kind, label: `J${id}`, title: `Bench ${id}`, problems: [], progress: {}, row_count: 0, elapsed: null, result_status: null, interpreter: null, created_at: "2026-12-25T10:00:00" }) as unknown as JobSummary;
  const hold = (...list: JobSummary[]) => useLive.setState({ jobs: Object.fromEntries(list.map((job) => [job.id, job])) });
  const section = (name: string) => within(screen.getByRole("region", { name }));
  const button = (tag: string, name: string) => section(tag).getByRole("button", { name }) as HTMLButtonElement;

  beforeEach(() => useLive.setState({ loaded: true, connected: true }));
  afterEach(() => useLive.setState({ jobs: {}, loaded: false, connected: false, deleted: {} }));

  it("has one section per tag with its progress, and a section for the untagged ones", () => {
    hold(bench(1, "enc", "done"), bench(2, "enc", "failed"), bench(3, "graphs", "running"), bench(4, null, "done"), bench(5, "enc", "done", "export"));
    renderPage();
    expect(section("enc").getByText("1 of 2 done")).toBeTruthy();
    expect(section("enc").getByRole("button", { name: "Open J2" })).toBeTruthy();
    expect(section("graphs").getByText("0 of 1 done")).toBeTruthy();
    expect(section("Without a tag").getByRole("button", { name: "Open J4" })).toBeTruthy();
    expect(section("Without a tag").queryByRole("button", { name: "Stop all" })).toBeNull();
    expect([button("enc", "Stop all").disabled, button("enc", "Rerun unfinished").disabled]).toEqual([true, false]);
    expect([button("graphs", "Stop all").disabled, button("graphs", "Rerun unfinished").disabled]).toEqual([false, true]);
  });

  it("links a tag's Export to its first done benchmark, and greys it out with none (TAG-10)", async () => {
    hold(bench(3, "a b", "done"), bench(2, "a b", "done"), bench(1, "a b", "failed"), bench(4, "none", "failed"));
    renderPage();
    expect(section("a b").getByRole("link", { name: "Export" }).getAttribute("href")).toBe("/benchmarks/2?tag=a%20b");
    expect(button("none", "Export").getAttribute("aria-disabled")).toBe("true");
    fireEvent.focus(button("none", "Export")); // a keyboard user gets the reason too
    expect(await screen.findByText("No benchmark of this tag is done yet")).toBeTruthy();
  });

  it("gives no heading to the untagged ones when no benchmark has a tag", () => {
    hold(bench(1, null, "done"));
    renderPage();
    expect(screen.queryByText("Without a tag")).toBeNull();
    expect(screen.getByRole("button", { name: "Open J1" })).toBeTruthy();
  });

  it("follows a deleted benchmark out of its group", () => {
    hold(bench(1, "enc", "done"), bench(2, "enc", "failed"));
    renderPage();
    act(() => useLive.getState().removeJob(2));
    expect(section("enc").getByText("1 of 1 done")).toBeTruthy();
  });

  it.each([
    ["Stop all", "running", "/api/benchmarks/group/stop", "cancelled"],
    ["Rerun unfinished", "failed", "/api/benchmarks/group/rerun", "queued"],
  ] as const)("%s posts the tag and takes the jobs of the reply", async (name, status, url, after) => {
    hold(bench(1, "enc", status));
    const calls = stubServer({ status: 200, body: { jobs: [{ ...bench(after === "queued" ? 2 : 1, "enc", after), rev: 2 }] } });
    renderPage();
    fireEvent.click(button("enc", name));
    await waitFor(() => expect(Object.values(useLive.getState().jobs).some((job) => job.status === after)).toBe(true));
    expect(calls.map((call) => [call.method, call.url, JSON.parse(call.body as string)])).toEqual([["POST", url, { tag: "enc" }]]);
  });

  it("shows the message of a refused rerun in its section", async () => {
    hold(bench(1, "enc", "failed"), bench(2, "graphs", "failed"));
    stubServer({ status: 422, body: { message: "J1.solvers: unknown solver", errors: { "J1.solvers": "unknown solver" } } });
    renderPage();
    fireEvent.click(button("enc", "Rerun unfinished"));
    expect((await section("enc").findByRole("alert")).textContent).toContain("J1.solvers: unknown solver");
    expect(section("graphs").queryByRole("alert")).toBeNull();
  });

  it("moves the tag off the old benchmarks after a rerun while the live connection is down", async () => {
    useLive.setState({ connected: false });
    hold(bench(1, "enc", "failed"));
    const rerun = bench(2, "enc", "queued");
    vi.stubGlobal("fetch", async (url: string) =>
      new Response(JSON.stringify({ jobs: url === "/api/jobs" ? [{ ...bench(1, null, "failed"), rev: 2 }, rerun] : [rerun] }), { status: 200 }),
    );
    renderPage();
    fireEvent.click(button("enc", "Rerun unfinished"));
    await waitFor(() => expect(useLive.getState().jobs[1].tag).toBeNull());
    expect(section("enc").getByText("0 of 1 done")).toBeTruthy();
  });

  it("reports no failure when only the job list after a rerun cannot be read (#618)", async () => {
    useLive.setState({ connected: false });
    hold(bench(1, "enc", "failed"));
    const urls: string[] = [];
    vi.stubGlobal("fetch", async (url: string) => {
      urls.push(url);
      if (url === "/api/jobs") throw new TypeError("cut");
      return new Response(JSON.stringify({ jobs: [bench(2, "enc", "queued")] }), { status: 201 });
    });
    renderPage();
    fireEvent.click(button("enc", "Rerun unfinished"));
    await waitFor(() => expect(urls).toContain("/api/jobs"));
    await waitFor(() => expect(button("enc", "Stop all").disabled).toBe(false)); // the action has ended
    expect(section("enc").queryByRole("alert")).toBeNull();
  });

  it("offers neither action while a benchmark of the tag is stopping and none waits or runs", () => {
    hold(bench(1, "enc", "cancelling"), bench(2, "enc", "cancelled"));
    renderPage();
    expect([button("enc", "Stop all").disabled, button("enc", "Rerun unfinished").disabled]).toEqual([true, true]);
  });

  it("allows one action at a time, so no reply is lost", async () => {
    hold(bench(1, "enc", "running"), bench(2, "enc", "failed"));
    vi.stubGlobal("fetch", () => new Promise(() => {}));
    renderPage();
    fireEvent.click(button("enc", "Rerun unfinished"));
    await waitFor(() => expect(button("enc", "Stop all").disabled).toBe(true));
  });

  it("does not say that an action failed when the connection was cut", async () => {
    hold(bench(1, "enc", "failed"));
    vi.stubGlobal("fetch", async () => Promise.reject(new TypeError("cut")));
    renderPage();
    fireEvent.click(button("enc", "Rerun unfinished"));
    expect((await section("enc").findByRole("alert")).textContent).toContain("may have happened");
  });
});
