import { describe, expect, it } from "vitest";
import type { BenchmarkRequest, Catalog } from "../api/types";
import { catalog, SIMPLIFY, SWITCHES } from "../test/catalog";
import { field } from "../test/fields";
import { EDGES, MODE, P } from "../test/graphFields";
import { row } from "../test/rows";
import {
  draftForCopy,
  draftFromRequest,
  emptyDraft,
  entryForRow,
  importedTitle,
  isEmptyDraft,
  doneOfTag, groupByTag,
  groupErrors,
  nextFreeTag,
  tagsInUse,
  isGraphSuite,
  isVisibleSweep,
  manifestFromDraft,
  mergeBenchmarks,
  requestFromDraft,
  ruleText,
  sweepValue,
  unionFields,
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
    benchmark_simplify: SIMPLIFY,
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

  it("keeps a field that one problem hides and another always shows, whatever the order of the problems", () => {
    // Independent Set shows symmetry_breaking only for the slots, Graph Coloring always.
    const encoding = field({ name: "set_encoding", kind: "choice", default: "slots", sweepable: true });
    const always = field({ name: "symmetry_breaking", kind: "choice", default: "off", sweepable: true, help: "Colors" });
    const both = {
      ...catalog,
      problems: [
        { key: "sets", title: "Sets", fields: [encoding, { ...always, help: "Sets", show_if: { set_encoding: ["slots"] } }], graph_based: true },
        { key: "colors", title: "Colors", fields: [always], graph_based: true },
      ],
    } as unknown as Catalog;
    expect(unionFields(both, ["sets", "colors"]).map((item) => [item.name, item.help])).toEqual([["set_encoding", ""], ["symmetry_breaking", "Colors"]]);
    const segment = { set_encoding: "counter", symmetry_breaking: "off, on" };
    const sent = (problems: string[]) => requestFromDraft(both, draftFromRequest(both, { problems, segments: [segment], solvers: [] })).segments;
    for (const problems of [["sets", "colors"], ["colors", "sets"]]) {
      expect(sent(problems)).toEqual([{ set_encoding: ["counter"], symmetry_breaking: ["off", "on"] }]);
    }
    expect(sent(["sets"])).toEqual([{ set_encoding: ["counter"] }]);
  });

  it("reads a blank text timeout of the form as no limit, as the server does", () => {
    const draft = draftFromRequest(catalog, { problems: ["graph_coloring"], segments: [{}], solvers: [{ solver: "cdcl" }], repeats: 1, timeout: 5, rules: [] });
    // The field of the form holds text, and Number(" ") would be 0.
    for (const blank of [" ", "\t\n"]) {
      expect(requestFromDraft(catalog, { ...draft, timeout: blank as unknown as number }).timeout).toBeNull();
    }
    // A real limit survives, also as text with spaces around it.
    expect(requestFromDraft(catalog, { ...draft, timeout: " 5 " as unknown as number }).timeout).toBe(5);
    // null is "none" (a blank field), a number stays.
    expect(draftFromRequest(catalog, { problems: ["graph_coloring"], segments: [{}], solvers: [], timeout: null }).timeout).toBe("");
    expect(draft.timeout).toBe(5);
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
    expect(manifest.format_version).toBe(4);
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

  it("gives a form named only with spaces the same label (#476)", () => {
    const draft = { ...draftFromRequest(catalog, { problems: ["g"], segments: [{}], solvers: [{ solver: "cdcl" }] }), title: "   " };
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

  it("tells an untouched form from a changed one (#481)", () => {
    expect(isEmptyDraft(catalog, emptyDraft(catalog))).toBe(true);
    // A draft saved before measureMemory existed is still empty.
    expect(isEmptyDraft(catalog, { ...emptyDraft(catalog), measureMemory: undefined })).toBe(true);
    expect(isEmptyDraft(catalog, { ...emptyDraft(catalog), title: "My sweep" })).toBe(false);
    expect(isEmptyDraft(catalog, { ...emptyDraft(catalog), tag: "" })).toBe(true);
    expect(isEmptyDraft(catalog, { ...emptyDraft(catalog), tag: "encodings" })).toBe(false);
    expect(isEmptyDraft(catalog, { ...emptyDraft(catalog), repeats: 2 })).toBe(false);
    const draft = emptyDraft(catalog);
    expect(isEmptyDraft(catalog, { ...draft, solvers: [{ ...draft.solvers[0], options: { restarts: true } }] })).toBe(false);
    // Nor does an option that the solver got after the draft was saved change an empty form.
    const [solver, ...others] = catalog.solvers;
    const later = { ...catalog, solvers: [{ ...solver, fields: [field({ name: "simplify", kind: "bool", default: false }), ...solver.fields] }, ...others] };
    expect(isEmptyDraft(later, draft)).toBe(true);
    expect(isEmptyDraft(later, { ...draft, solvers: [{ ...draft.solvers[0], options: { simplify: true } }] })).toBe(false);
  });

  it("titles an import with its request's title, and with its label when the title is blank (#480)", () => {
    const request: BenchmarkRequest = { problems: ["g"], segments: [{}], solvers: [{ solver: "cdcl" }], repeats: 1, timeout: 5, rules: [] };
    expect(importedTitle({ label: "J4", request: { ...request, title: "Sudoku sweep" } })).toBe("Sudoku sweep");
    expect(importedTitle({ label: "J4", request: { ...request, title: "  " } })).toBe("J4");
    expect(importedTitle({ label: "Queens", request })).toBe("Queens");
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

  it("adds the problem to every row when a compared benchmark is the graph suite (#134)", () => {
    const single = { jobId: 7, label: "J7", rows: [row({ problem: "graph_coloring", params: { n: 5 } })] };
    const suite = { jobId: 3, label: "J3", rows: [row({ problem: "clique", params: { n: 5 } }), row({ problem: "graph_coloring", params: { n: 5 } })] };

    expect(mergeBenchmarks(single, [suite]).map((item) => item.params.problem)).toEqual(["graph_coloring", "clique", "graph_coloring"]);
  });

  it("adds no problem when every compared benchmark has the same single problem", () => {
    const first = { jobId: 7, label: "J7", rows: [row({ problem: "clique" })] };
    const second = { jobId: 8, label: "J8", rows: [row({ problem: "clique" })] };

    expect(mergeBenchmarks(first, [second]).every((item) => !("problem" in item.params))).toBe(true);
  });

  it("does not change the rows it is given", () => {
    mergeBenchmarks(own, [other]);

    expect(own.rows[0].benchmark_label).toBeUndefined();
    expect(own.rows[0].params).toEqual({ ratio: 3 });
  });
});

describe("simplify in a draft", () => {
  const cdcl = { key: "cdcl", title: "CDCL", complete: true, summary: "", description: "", fields: [...SWITCHES, field({ name: "restarts", kind: "bool", default: true })] };
  const cat = catalog({ solvers: [cdcl] });
  const base = { problems: [], segments: [{}], repeats: 1, timeout: 5, rules: [] };

  it("round-trips the values, and the entries do not send the switches", () => {
    const draft = draftFromRequest(cat, { ...base, simplify: ["off", "all"], solvers: [{ solver: "cdcl", options: { restarts: false } }] });
    const request = requestFromDraft(cat, draft);
    expect(request.simplify).toEqual(["off", "all"]);
    expect(request.solvers).toEqual([{ solver: "cdcl", options: { restarts: false }, label: undefined }]);
    expect(requestFromDraft(cat, draftFromRequest(cat, request))).toEqual(request);
  });

  it("sends no field for Off alone, which is what a request without it means", () => {
    expect("simplify" in requestFromDraft(cat, emptyDraft(cat))).toBe(false);
    expect(requestFromDraft(cat, { ...emptyDraft(cat), simplify: ["basic"] }).simplify).toEqual(["basic"]);
  });

  it("ticks what the entries of an older request or a saved draft did, in the order of the ticks", () => {
    const solvers = [{ solver: "cdcl", options: { simplify: true } }, { solver: "cdcl", options: { simplify: true, simplify_probing: false } }, { solver: "cdcl", options: { simplify: false } }];
    expect(draftFromRequest(cat, { ...base, solvers }).simplify).toEqual(["off", "basic", "all"]);
    // A draft from before the field, read from the browser: its entries hold the switches.
    const saved = JSON.parse(JSON.stringify({ ...emptyDraft(cat), simplify: undefined }));
    expect(requestFromDraft(cat, saved).simplify).toBeUndefined();
    expect(requestFromDraft(cat, { ...saved, solvers: [{ ...saved.solvers[0], options: { simplify: true, restarts: true } }] }).simplify).toEqual(["all"]);
    expect(isEmptyDraft(cat, saved)).toBe(true);
    expect(isEmptyDraft(cat, { ...saved, simplify: ["basic"] })).toBe(false);
  });

  it("makes one entry of older entries that differ in the switches only, so no run is added", () => {
    const off = { simplify: false, simplify_probing: true };
    const on = { simplify: true, simplify_probing: true };
    const convert = (solvers: BenchmarkRequest["solvers"]) =>
      requestFromDraft(cat, draftFromRequest(cat, { ...base, solvers })).solvers.map(({ options, label }) => [options?.restarts, label ?? ""]);
    expect(convert([{ solver: "cdcl", options: off, label: "CDCL (defaults)" }, { solver: "cdcl", options: on, label: "CDCL (simplify=on)" }])).toEqual([[true, ""]]);
    // Another option keeps its entry and its label, but not a label that names a switch.
    expect(convert([{ solver: "cdcl", options: off, label: "Mine" }, { solver: "cdcl", options: { ...on, restarts: false }, label: "CDCL (simplify=on; restarts=off)" }])).toEqual([[true, "Mine"], [false, ""]]);
    // The same entry twice stays twice, as does everything of a request with the field.
    const twice = [{ solver: "cdcl", options: on, label: "A" }, { solver: "cdcl", options: on, label: "B" }];
    expect(convert(twice)).toEqual([[true, "A"], [true, "B"]]);
    expect(draftFromRequest(cat, { ...base, solvers: twice, simplify: ["off"] }).solvers).toHaveLength(2);
  });

  it("stores only non-default solver options in a draft and fills catalog defaults when building a request (#973)", () => {
    expect(emptyDraft(cat).solvers[0].options).toEqual({});
    expect(draftFromRequest(cat, { ...base, solvers: [{ solver: "cdcl", options: { restarts: true } }] }).solvers[0].options).toEqual({});
    expect(draftFromRequest(cat, { ...base, solvers: [{ solver: "cdcl", options: { restarts: false } }] }).solvers[0].options).toEqual({ restarts: false });
    expect(requestFromDraft(cat, emptyDraft(cat)).solvers[0].options).toEqual({ restarts: true });
  });
});

describe("entryForRow", () => {
  const request = (solvers: BenchmarkRequest["solvers"]): BenchmarkRequest => ({ problems: ["sudoku"], segments: [{}], solvers, repeats: 1, timeout: 10, rules: [] });

  // Rows are numbered case index x number of solvers + solver position.
  it.each([
    { entries: 1, rows: [0, 1, 2], positions: [0, 0, 0] },
    { entries: 2, rows: [0, 1, 2, 3], positions: [0, 1, 0, 1] },
    { entries: 3, rows: [0, 1, 2, 3, 4, 5, 7], positions: [0, 1, 2, 0, 1, 2, 1] },
  ])("maps rows to solver entries with $entries entries", ({ entries, rows, positions }) => {
    const solvers = Array.from({ length: entries }, (_, position) => ({ solver: "cdcl", label: `entry ${position}` }));
    const req = request(solvers);
    expect(rows.map((index) => entryForRow(req, index)?.label)).toEqual(positions.map((position) => `entry ${position}`));
  });

  it("has no entry when the request lists no solvers", () => {
    expect(entryForRow(request([]), 0)).toBeUndefined();
  });
});

describe("ruleText", () => {
  const cat = catalog({ solvers: [{ key: "cdcl", title: "CDCL", complete: true, summary: "", description: "", fields: [] }] });

  it("says skip, or the time cap, from the variable count", () => {
    expect(ruleText({ solver: "cdcl", action: "skip", min_variables: 200, seconds: null }, cat)).toBe("CDCL: skip from 200 variables");
    expect(ruleText({ solver: "cdcl", action: "cap", min_variables: 50, seconds: 2 }, cat)).toBe("CDCL: cap the time at 2.00 s from 50 variables");
  });

  it("falls back to the solver key when the catalog does not know it", () => {
    expect(ruleText({ solver: "mystery", action: "skip", min_variables: 1, seconds: null }, cat)).toBe("mystery: skip from 1 variables");
  });
});

it("lists each tag in use once, sorted, and keeps tags that differ by case apart", () => {
  expect(tagsInUse([{ tag: "b" }, { tag: null }, { tag: "B" }, { tag: "b" }, { tag: "a" }])).toEqual(["a", "b", "B"]);
});

it("offers a label as the tag, or its next free name", () => {
  expect(nextFreeTag("encodings", [])).toBe("encodings");
  expect(nextFreeTag("encodings", ["encodings"])).toBe("encodings 2");
  expect(nextFreeTag("encodings", ["encodings", "encodings 2", "encodings 4"])).toBe("encodings 3");
  expect(nextFreeTag("encodings", ["encodings 2"])).toBe("encodings");
});

it("names the refused benchmark of a group, and keeps the errors of the shared fields apart", () => {
  const titles = ["A", "B"];
  expect(groupErrors({ "benchmarks.1.solvers": "unknown", "benchmarks.0": "bad", benchmarks: "choose one" }, titles)).toEqual({
    fields: {},
    messages: ["B: solvers: unknown", "A: bad", "choose one"],
  });
  expect(groupErrors({ tag: "too long", "benchmarks.0.workers": "too many", "benchmarks.0.interpreter": "no PyPy" }, titles)).toEqual({
    fields: { tag: "too long", workers: "too many", interpreter: "no PyPy" },
    messages: [],
  });
});

describe("groupByTag", () => {
  it("keeps the order of the tags' first benchmarks, and puts the untagged ones last", () => {
    const jobs = [null, "b", "a", "b"].map((tag, id) => ({ tag, id }));
    expect(groupByTag(jobs).map((group) => [group.tag, group.jobs.map((job) => job.id)])).toEqual([
      ["b", [1, 3]],
      ["a", [2]],
      [null, [0]],
    ]);
  });
});

describe("doneOfTag", () => {
  it("parts the tag's benchmarks into done and the rest, in job number order", () => {
    const job = (id: number, tag: string | null, status: "done" | "failed") => ({ id, tag, status });
    const { done, rest } = doneOfTag([job(9, "t", "done"), job(3, "t", "failed"), job(2, "t", "done"), job(1, "u", "done"), job(4, null, "done")], "t");
    expect([done.map((item) => item.id), rest.map((item) => item.id)]).toEqual([[2, 9], [3]]);
  });
});
