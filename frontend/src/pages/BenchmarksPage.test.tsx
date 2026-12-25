import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useLive } from "../api/live";
import type { Catalog, JobSummary } from "../api/types";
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
  const renderPresets = () => renderWithApp(<BenchmarksPage />, { queryData: [[["catalog"], catalog({ presets, limits: { max_clauses: 1, max_benchmark_runs: 1, max_workers: 4 } })]] });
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
