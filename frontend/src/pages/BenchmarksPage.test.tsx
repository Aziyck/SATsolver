import { fireEvent, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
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
