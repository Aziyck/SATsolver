import { describe, expect, it } from "vitest";
import type { Catalog } from "../api/types";
import { field } from "../test/fields";
import { EDGES, MODE, P } from "../test/graphFields";
import { row } from "../test/rows";
import {
  draftForCopy,
  draftFromRequest,
  isGraphSuite,
  isVisibleSweep,
  manifestFromDraft,
  mergeBenchmarks,
  requestFromDraft,
  sweepValue,
} from "./benchmark";

describe("field visibility", () => {
  it("treats swept choices as any-of", () => {
    expect(isVisibleSweep(P, { mode: ["manual", "gnp"] })).toBe(true);
    expect(isVisibleSweep(P, { mode: ["manual"] })).toBe(false);
  });

  it("converts values for the benchmark form", () => {
    expect(sweepValue(P, 0.3)).toBe("0.3");
    expect(sweepValue(P, [0.1, 0.2])).toBe("0.1, 0.2");
    expect(sweepValue(MODE, "gnp, manual")).toEqual(["gnp", "manual"]);
  });
});

describe("benchmark drafts", () => {
  const catalog = {
    problems: [{ key: "g", title: "G", fields: [MODE, P, EDGES], graph_based: true }],
    solvers: [{ key: "cdcl", title: "CDCL", fields: [field({ name: "restarts", kind: "bool", default: false })] }],
    defaults: { benchmark_timeout: 30, benchmark_rules: [] },
  } as unknown as Catalog;

  it("round-trips a request and drops hidden fields", () => {
    const draft = draftFromRequest(catalog, {
      problems: ["g"],
      segments: [{ mode: "gnp", p: "0.1, 0.2", edges: "1-2" }],
      solvers: [{ solver: "cdcl", options: { restarts: true } }],
      repeats: 2,
      timeout: null,
      rules: [{ solver: "dpll", action: "cap", min_variables: 200, seconds: 10 }],
      seed: 7,
      workers: 3,
    });
    const request = requestFromDraft(catalog, draft);
    expect(request.segments).toEqual([{ mode: ["gnp"], p: "0.1, 0.2" }]);
    expect(request.solvers).toEqual([{ solver: "cdcl", options: { restarts: true }, label: undefined }]);
    expect(request.timeout).toBeNull();
    expect(request.repeats).toBe(2);
    expect(request.seed).toBe(7);
    expect(request.workers).toBe(3);
    // Drafts stored before the setting existed run one case at a time.
    expect(requestFromDraft(catalog, { ...draft, workers: undefined as unknown as number }).workers).toBe(1);
  });

  it("reads the one-problem shorthand ('problem' and 'params') as the server does", () => {
    const shorthand = { problem: "g", params: { mode: "manual", edges: "3-4" }, solvers: [{ solver: "cdcl" }] };
    const draft = draftFromRequest(catalog, shorthand);
    expect(draft.problems).toEqual(["g"]);
    expect(draft.segments).toHaveLength(1);
    expect(draft.segments[0]).toMatchObject({ mode: ["manual"], edges: "3-4" });
    // It sends the benchmark of the explicit form, not a default one.
    const explicit = draftFromRequest(catalog, { problems: ["g"], segments: [shorthand.params], solvers: shorthand.solvers });
    expect(requestFromDraft(catalog, draft)).toEqual(requestFromDraft(catalog, explicit));
    expect(requestFromDraft(catalog, draft).segments).toEqual([{ mode: ["manual"], edges: "3-4" }]);
    // 'problems' and 'segments' win when both forms are present, as in the server.
    const both = draftFromRequest(catalog, { ...shorthand, problems: ["g"], segments: [{ mode: "gnp", p: "0.2" }] });
    expect(both.segments[0]).toMatchObject({ mode: ["gnp"], p: "0.2" });
  });

  it("reads a blank text timeout as no limit, as the server does", () => {
    const base = { problems: ["graph_coloring"], segments: [{}], solvers: [{ solver: "cdcl" }], repeats: 1, rules: [] };
    // The type says number | null, but a manifest file can hold text, and the server accepts it.
    const text = (timeout: string) => ({ ...base, timeout: timeout as unknown as number });
    for (const blank of [" ", "\t\n"]) {
      const draft = draftFromRequest(catalog, text(blank));
      expect(requestFromDraft(catalog, draft).timeout).toBeNull();
    }
    // A real limit survives, also as text with spaces around it.
    expect(requestFromDraft(catalog, draftFromRequest(catalog, text(" 5 "))).timeout).toBe(5);
  });

  it("gives a request without timeout the catalog's time limit, and keeps an explicit null as none", () => {
    const base = { problems: ["graph_coloring"], segments: [{}], solvers: [{ solver: "cdcl" }] };

    // The server plans such a request with DEFAULT_TIMEOUT, so the builder must show the same limit.
    expect(draftFromRequest(catalog, base).timeout).toBe(30);
    expect(draftFromRequest(catalog, { ...base, timeout: null }).timeout).toBe("");
    expect(draftFromRequest(catalog, { ...base, timeout: 5 }).timeout).toBe(5);
    // The other left-out settings already match the server: one repeat, no rules, a fresh seed (blank field).
    const draft = draftFromRequest(catalog, base);
    expect([draft.repeats, draft.rules, draft.seed]).toEqual([1, [], ""]);
  });

  it("sends measure_memory only when the draft asks for it, and copies it back from a request", () => {
    const base = { problems: ["graph_coloring"], segments: [{}], solvers: [{ solver: "cdcl" }], repeats: 1, timeout: 5, rules: [] };
    const draft = draftFromRequest(catalog, base);

    expect(requestFromDraft(catalog, draft).measure_memory).toBe(false);
    expect(requestFromDraft(catalog, { ...draft, measureMemory: true }).measure_memory).toBe(true);
    // Drafts stored before the setting existed, and requests of benchmarks that ran before it, do not measure.
    expect(requestFromDraft(catalog, { ...draft, measureMemory: undefined }).measure_memory).toBe(false);
    expect(draftFromRequest(catalog, { ...base, measure_memory: true }).measureMemory).toBe(true);
    expect(draftFromRequest(catalog, base).measureMemory).toBe(false);
  });

  it("keeps imported_from through the round trip, and sends none for a draft that has none", () => {
    const base = { problems: ["graph_coloring"], segments: [{}], solvers: [{ solver: "cdcl" }], repeats: 1, timeout: 5, rules: [] };
    const origin = { label: "J8", id: 8, exported_at: "2026-11-19T10:03:00+00:00", fingerprint: null, dropped: ["solvers.0.options.noise"] };

    const draft = draftFromRequest(catalog, { ...base, imported_from: origin });
    expect(draft.importedFrom).toEqual(origin);
    expect(requestFromDraft(catalog, draft).imported_from).toEqual(origin);
    // A draft stored before the setting existed, and a benchmark that was not imported, send no key at all.
    expect("imported_from" in requestFromDraft(catalog, draftFromRequest(catalog, base))).toBe(false);
    // The draft survives the localStorage round trip of the builder.
    expect(JSON.parse(JSON.stringify(draft)).importedFrom).toEqual(origin);
  });

  it("makes the copy of a past benchmark without its origin, so the copy shows no origin line", () => {
    const origin = { label: "J8", id: 8, exported_at: null, fingerprint: null, dropped: [] };
    const request = { problems: ["graph_coloring"], segments: [{}], solvers: [{ solver: "cdcl" }], repeats: 2, timeout: 5, rules: [], imported_from: origin };

    const copy = draftForCopy(catalog, request, "J8 (copy)");
    expect(copy.title).toBe("J8 (copy)");
    expect(copy.repeats).toBe(2);
    expect(copy.importedFrom).toBeUndefined();
    expect("imported_from" in requestFromDraft(catalog, copy)).toBe(false);
  });

  it("writes the form as a minimal manifest that opens as the same form", () => {
    const draft = {
      ...draftFromRequest(catalog, {
        problems: ["g"],
        segments: [{ mode: "gnp", p: "0.1, 0.2" }, { mode: "manual", edges: "1-2" }],
        solvers: [{ solver: "cdcl", options: { restarts: true }, label: "with restarts" }],
        repeats: 2,
        timeout: null,
        rules: [{ solver: "dpll", action: "cap", min_variables: 200, seconds: 10 }],
        seed: 7,
        workers: 3,
        measure_memory: true,
      }),
      title: "My sweep",
    };

    // Through a JSON file, as the download and the import read it.
    const manifest = JSON.parse(JSON.stringify(manifestFromDraft(catalog, draft, "pypy")));
    expect(Object.keys(manifest).sort()).toEqual(["benchmarks", "format_version"]);
    expect(manifest.format_version).toBe(1);
    expect(manifest.benchmarks).toHaveLength(1);
    expect(manifest.benchmarks[0].label).toBe("My sweep");

    // The builder opens an imported benchmark with the label as its title (BenchmarkBuilder).
    const back = { ...draftFromRequest(catalog, manifest.benchmarks[0].request), title: manifest.benchmarks[0].label };
    const withoutIds = (item: typeof draft) => ({ ...item, solvers: item.solvers.map(({ id: _id, ...rest }) => rest) });
    expect(withoutIds(back)).toEqual(withoutIds(draft));
    expect(manifest.benchmarks[0].request.interpreter).toBe("pypy");
  });

  it("gives a nameless form a label, because a manifest entry needs one", () => {
    const draft = draftFromRequest(catalog, { problems: ["g"], segments: [{}], solvers: [{ solver: "cdcl" }] });
    expect(manifestFromDraft(catalog, draft).benchmarks[0].label).toBe("Benchmark");
  });

  it("writes the manifest of an imported form without its origin", () => {
    const origin = { label: "J8", id: 8, exported_at: "2026-11-19T10:03:00+00:00", fingerprint: "abc", dropped: ["solvers.0.options.noise"] };
    const draft = draftFromRequest(catalog, { problems: ["graph_coloring"], segments: [{}], solvers: [{ solver: "cdcl" }], repeats: 1, timeout: 5, rules: [], imported_from: origin });
    expect(draft.importedFrom).toEqual(origin);

    const request = manifestFromDraft(catalog, draft).benchmarks[0].request;
    expect("imported_from" in request).toBe(false);
    // The form itself keeps its origin: only the file leaves it out.
    expect(requestFromDraft(catalog, draft).imported_from).toEqual(origin);
  });

  it("carries the interpreter the form chose, and runs on Python when none is given", () => {
    const draft = draftFromRequest(catalog, { problems: ["graph_coloring"], segments: [{}], solvers: [{ solver: "cdcl" }], repeats: 1, timeout: 5, rules: [] });

    expect(requestFromDraft(catalog, draft).interpreter).toBe("python");
    expect(requestFromDraft(catalog, draft, "pypy").interpreter).toBe("pypy");
  });
});

describe("merging the rows of compared benchmarks", () => {
  const own = { jobId: 7, label: "My sweep", rows: [row({ index: 0, params: { ratio: 3 } }), row({ index: 1, params: { ratio: 4 } })] };
  const other = { jobId: 12, label: "J12", rows: [row({ index: 0, params: { ratio: 3 } })] };

  it("labels the rows of one benchmark with its label and job, and adds no parameter", () => {
    const merged = mergeBenchmarks(own, []);

    expect(merged.map((item) => [item.benchmark_label, item.job_id])).toEqual([["My sweep", 7], ["My sweep", 7]]);
    expect(merged.map((item) => item.params)).toEqual([{ ratio: 3 }, { ratio: 4 }]);
  });

  it("puts the own rows first in a comparison and keeps each row's job apart from its label", () => {
    const merged = mergeBenchmarks(own, [other]);

    expect(merged.map((item) => [item.benchmark_label, item.job_id])).toEqual([["My sweep", 7], ["My sweep", 7], ["J12", 12]]);
    // The job id is its own field: nothing needs to be read back out of the label.
    expect(merged[0].job_id).toBe(own.jobId);
  });

  it("adds the benchmark as a chartable parameter only when comparing", () => {
    expect(mergeBenchmarks(own, [other]).map((item) => item.params.benchmark)).toEqual(["My sweep", "My sweep", "J12"]);
    // The parameter was called run before #290.
    expect(mergeBenchmarks(own, [other]).every((item) => !("run" in item.params))).toBe(true);
    expect(mergeBenchmarks(own, []).every((item) => !("benchmark" in item.params))).toBe(true);
  });

  it("adds the problem as a chartable parameter for a graph suite, to every row", () => {
    const suite = { jobId: 3, label: "J3", rows: [row({ problem: "clique", params: { n: 5 } }), row({ problem: "graph_coloring", params: { n: 5 } })] };

    expect(isGraphSuite(suite.rows)).toBe(true);
    expect(mergeBenchmarks(suite, [other]).map((item) => item.params.problem)).toEqual(["clique", "graph_coloring", "random_3sat"]);
    expect(mergeBenchmarks(own, []).every((item) => !("problem" in item.params))).toBe(true);
    expect(isGraphSuite(own.rows)).toBe(false);
  });

  it("does not change the rows it is given", () => {
    mergeBenchmarks(own, [other]);

    expect(own.rows[0].benchmark_label).toBeUndefined();
    expect(own.rows[0].params).toEqual({ ratio: 3 });
  });
});
