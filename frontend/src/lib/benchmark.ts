import type { BenchmarkRequest, BenchmarkRow, Catalog, Field, ImportedFrom, Interpreter, JobSummary, Rule, SolverEntry } from "../api/types";
import { formatSeconds } from "./format";
import { changedOptions, cloneValue, isNumericKind, withDefaults, type Values } from "./params";
import { simplifyValueOf, splitFields } from "./simplify";

export interface SolverDraft {
  id: number;
  solver: string;
  options: Values;
  label: string;
}

export interface BenchmarkDraft {
  title: string;
  /** The tag to start the benchmark with. Not part of its request, so not of its manifest. Drafts saved before tags have none. */
  tag?: string;
  problems: string[];
  segments: Values[];
  solvers: SolverDraft[];
  /** The ticks under "Simplify the formula". Drafts saved before this setting existed have none (withTicks). */
  simplify?: string[];
  repeats: number | string;
  timeout: number | string;
  seed: number | string;
  logLevel: string;
  rules: Rule[];
  /** Cases solved at the same time; 1 runs them one after another. */
  workers: number | string;
  /** Every run in its own process, with its memory in the results. Drafts saved before this setting existed have none. */
  measureMemory?: boolean;
  /** Set when the draft was opened from an imported manifest; the form keeps it and the request sends it (BIM-4). */
  importedFrom?: ImportedFrom;
}

let nextId = 1;
export function newId(): number {
  nextId += 1;
  return Date.now() * 100 + nextId;
}

/** Fields of all selected problems, deduplicated by name (graph problems share their graph fields). */
export function unionFields(catalog: Catalog, problems: string[]): Field[] {
  const seen = new Map<string, Field>();
  for (const key of problems) {
    const spec = catalog.problems.find((problem) => problem.key === key);
    for (const field of spec?.fields ?? []) {
      const known = seen.get(field.name);
      // A field that one problem always shows stays shown, with its text: else that problem could not use it. The server hides it from the others.
      // shortcut: two different conditions keep the first, join them when two problems need that.
      if (!known || (Object.keys(known.show_if).length && !Object.keys(field.show_if).length)) seen.set(field.name, field);
    }
  }
  return [...seen.values()];
}

/** Benchmark-form value for a field: sweepable numbers are edited as text, sweepable choices as lists. */
export function sweepValue(field: Field, value: unknown): unknown {
  if (field.sweepable && field.kind === "choice") {
    if (Array.isArray(value)) return value.map(String);
    return String(value ?? field.default)
      .split(",")
      .map((item) => item.trim())
      .filter(Boolean);
  }
  if (field.sweepable && field.kind === "cnf") return Array.isArray(value) ? value : [value];
  if (field.sweepable && isNumericKind(field)) {
    if (Array.isArray(value)) return value.join(", ");
    return value === null || value === undefined ? "" : String(value);
  }
  return cloneValue(value);
}

export function sweepDefaults(fields: Field[]): Values {
  return Object.fromEntries(fields.map((field) => [field.name, sweepValue(field, field.default)]));
}

/** show_if check that accepts lists (a swept choice shows a field if any selected value allows it). */
export function isVisibleSweep(field: Field, values: Values): boolean {
  return Object.entries(field.show_if).every(([other, allowed]) => {
    const value = values[other];
    return Array.isArray(value) ? value.some((item) => allowed.includes(item)) : allowed.includes(value as never);
  });
}

/**
 * A draft with its ticks under "Simplify the formula". One from before them has the switches in its solver entries: the
 * ticks are then what the entries ran with, and entries that differ in the switches only become one, or each would run
 * once per tick. A label that told such entries apart, or that names a switch, goes.
 */
export function withTicks<Draft extends Pick<BenchmarkDraft, "solvers" | "simplify">>(catalog: Catalog, draft: Draft): Draft & { simplify: string[] } {
  if (draft.simplify) return { ...draft, simplify: draft.simplify };
  const entries = draft.solvers.map((entry) => {
    const fields = catalog.solvers.find((solver) => solver.key === entry.solver)?.fields ?? [];
    const own = splitFields(fields).own.map((field) => entry.options[field.name] ?? field.default);
    return { entry, value: simplifyValueOf(catalog.benchmark_simplify, fields, entry.options), key: JSON.stringify([entry.solver, own]) };
  });
  const solvers = entries.flatMap(({ entry, value, key }, index) => {
    const sameButSwitches = (other: (typeof entries)[number]) => other.key === key && other.value !== value;
    if (entries.slice(0, index).some(sameButSwitches)) return [];
    return [entries.some(sameButSwitches) || /\bsimplify(_\w+)?=/.test(entry.label) ? { ...entry, label: "" } : entry];
  });
  const ticks = catalog.benchmark_simplify.choices.map((choice) => choice.value).filter((value) => entries.some((entry) => entry.value === value));
  return { ...draft, solvers, simplify: ticks.length ? ticks : ["off"] };
}

export function emptyDraft(catalog: Catalog, problem = "random_3sat"): BenchmarkDraft {
  const fields = unionFields(catalog, [problem]);
  return {
    title: "",
    problems: [problem],
    segments: [sweepDefaults(fields)],
    solvers: [{ id: newId(), solver: "cdcl", options: {}, label: "" }],
    simplify: ["off"],
    repeats: 1,
    timeout: catalog.defaults.benchmark_timeout,
    seed: 1,
    logLevel: "normal",
    rules: catalog.defaults.benchmark_rules.map((rule) => ({ ...rule })),
    workers: 1,
    measureMemory: false,
  };
}

/**
 * Turn a stored request (a preset, a past job or a manifest entry) into an editable draft.
 * It reads the full shape only: the server writes a manifest's shorthands out
 * (`clean_benchmark_request` in sat_web/api.py), so none is read here.
 */
export function draftFromRequest(catalog: Catalog, request: Partial<BenchmarkRequest>): BenchmarkDraft {
  const problems = request.problems?.length ? request.problems : ["random_3sat"];
  const fields = unionFields(catalog, problems);
  const given = request.segments ?? [{}];
  const segments = (given.length ? given : [{}]).map((segment) => {
    const values = sweepDefaults(fields);
    for (const [name, value] of Object.entries(segment)) {
      const field = fields.find((item) => item.name === name);
      if (field) values[name] = sweepValue(field, value);
    }
    return values;
  });
  const drafted = withTicks(catalog, {
    title: request.title ?? "",
    problems,
    segments,
    solvers: (request.solvers ?? []).map((entry) => ({
      id: newId(),
      solver: entry.solver,
      options: entry.options ?? {},
      label: entry.label ?? "",
    })),
    simplify: request.simplify,
    repeats: request.repeats ?? 1,
    // null is "none" (blank field).
    timeout: request.timeout ?? "",
    seed: request.seed ?? "",
    logLevel: request.log_level ?? "normal",
    rules: (request.rules ?? []).map((rule) => ({ ...rule })),
    workers: request.workers ?? 1,
    measureMemory: request.measure_memory === true,
    importedFrom: request.imported_from,
  });
  return {
    ...drafted,
    solvers: drafted.solvers.map((entry) => {
      const spec = catalog.solvers.find((solver) => solver.key === entry.solver);
      return spec ? { ...entry, options: changedOptions(splitFields(spec.fields).own, entry.options) } : entry;
    }),
  };
}

/** The title of a benchmark opened from a manifest: its request's title, or its label when the title is blank (#480). */
export function importedTitle(imported: { label: string; request: BenchmarkRequest }): string {
  return imported.request.title?.trim() || imported.label;
}

/**
 * True when the draft is still the form of a fresh visit: opening an import over it loses nothing (#481).
 * Solver ids are new on every emptyDraft, and a draft saved before measureMemory or a solver option existed has none.
 */
export function isEmptyDraft(catalog: Catalog, draft: BenchmarkDraft): boolean {
  const options = (entry: BenchmarkDraft["solvers"][number]) =>
    withDefaults(catalog.solvers.find((solver) => solver.key === entry.solver)?.fields ?? [], entry.options);
  // The settings that an older draft can lack stand apart: the order of its keys must not count.
  const comparable = (item: BenchmarkDraft) => {
    const { simplify, solvers } = withTicks(catalog, item);
    const rest = { ...item, tag: undefined, measureMemory: undefined, simplify: undefined, solvers: undefined };
    return JSON.stringify([rest, item.tag || "", item.measureMemory ?? false, simplify, solvers.map((solver) => ({ ...solver, id: 0, options: options(solver) }))]);
  };
  return comparable(draft) === comparable(emptyDraft(catalog));
}

/** `label` when no job has that tag, else the first free of "label 2", "label 3", ... */
export function nextFreeTag(label: string, inUse: readonly string[]): string {
  let tag = label;
  for (let number = 2; inUse.includes(tag); number += 1) tag = `${label} ${number}`;
  return tag;
}

/**
 * The errors of a refused group start, for its dialog. `fields` are those of the settings all its benchmarks share;
 * the server reports them at the first benchmark. A message names its benchmark by title, not by place in the list.
 */
export function groupErrors(errors: Record<string, string>, titles: readonly string[]) {
  const fields: { tag?: string; workers?: string; interpreter?: string } = {};
  const messages: string[] = [];
  for (const [key, message] of Object.entries(errors)) {
    const [, place, field] = /^benchmarks\.(\d+)\.?(.*)$/.exec(key) ?? [];
    if (key === "tag") fields.tag = message;
    else if (field === "workers" || field === "interpreter") fields[field] = message;
    else messages.push(place === undefined ? message : [titles[Number(place)], field, message].filter(Boolean).join(": "));
  }
  return { fields, messages };
}

/** The tags that jobs have now, each once, for a Tag field to offer. */
export function tagsInUse(jobs: readonly Pick<JobSummary, "tag">[]): string[] {
  return [...new Set(jobs.flatMap((job) => job.tag ?? []))].sort((a, b) => a.localeCompare(b));
}

/**
 * The groups of "Your benchmarks": one for each tag, in the order of their first benchmark in `jobs`, then the
 * untagged benchmarks (tag null).
 */
export function groupByTag<J extends Pick<JobSummary, "tag">>(jobs: readonly J[]): { tag: string | null; jobs: J[] }[] {
  const groups = new Map<string | null, J[]>();
  for (const job of jobs) {
    const list = groups.get(job.tag);
    if (list) list.push(job);
    else groups.set(job.tag, [job]);
  }
  return [...groups].map(([tag, list]) => ({ tag, jobs: list })).sort((a, b) => Number(a.tag === null) - Number(b.tag === null));
}

/** The done benchmarks of a tag and the others, each in the order of their job numbers (the tag's export). */
export function doneOfTag<J extends Pick<JobSummary, "id" | "tag" | "status">>(jobs: readonly J[], tag: string): { done: J[]; rest: J[] } {
  const tagged = jobs.filter((job) => job.tag === tag).sort((a, b) => a.id - b.id);
  return { done: tagged.filter((job) => job.status === "done"), rest: tagged.filter((job) => job.status !== "done") };
}

/** The draft of "Edit as new": a copy is a new benchmark, so it does not carry the origin of an imported one. */
export function draftForCopy(catalog: Catalog, request: BenchmarkRequest, title: string): BenchmarkDraft {
  return { ...draftFromRequest(catalog, request), title, importedFrom: undefined };
}

/** The request a draft makes. The interpreter is not part of the draft: the form keeps it for one visit (InterpreterSwitch). */
export function requestFromDraft(catalog: Catalog, draft: BenchmarkDraft, interpreter: Interpreter = "python"): BenchmarkRequest {
  const fields = unionFields(catalog, draft.problems);
  const { simplify, solvers } = withTicks(catalog, draft);
  return {
    title: draft.title || undefined,
    problems: draft.problems,
    segments: draft.segments.map((values) =>
      Object.fromEntries(fields.filter((field) => isVisibleSweep(field, values)).map((field) => [field.name, values[field.name]])),
    ),
    solvers: solvers.map((entry) => {
      const spec = catalog.solvers.find((solver) => solver.key === entry.solver);
      const own = splitFields(spec?.fields ?? []).own;
      const merged = withDefaults(own, entry.options);
      const options = Object.fromEntries(own.map((field) => [field.name, merged[field.name]]));
      return { solver: entry.solver, options, label: entry.label.trim() || undefined };
    }),
    // Off alone is what a request without the field means; its rows then stay smaller.
    ...(simplify.join() === "off" ? {} : { simplify }),
    repeats: Number(draft.repeats) || 1,
    // Blank after trimming is "no limit", as in parse_timeout (sat_core/benchmark.py); Number(" ") would be 0.
    timeout: draft.timeout === null || String(draft.timeout).trim() === "" ? null : Number(draft.timeout),
    rules: draft.rules,
    log_level: draft.logLevel,
    seed: draft.seed === "" ? null : draft.seed,
    // Drafts saved before this setting existed have no workers value.
    workers: Number(draft.workers ?? 1) || 1,
    measure_memory: draft.measureMemory === true,
    interpreter,
    ...(draft.importedFrom ? { imported_from: draft.importedFrom } : {}),
  };
}

/** The `format_version` of the manifest an extended export writes: EXPORT_FORMAT_VERSION in sat_core/export.py (tests/test_export_dictionary.py checks it). */
export const MANIFEST_FORMAT_VERSION = 4;

/** The form as a minimal manifest of one benchmark. "Import manifest" reads it back as the same form; the label is the title. */
export function manifestFromDraft(catalog: Catalog, draft: BenchmarkDraft, interpreter: Interpreter = "python") {
  // The file is a new benchmark, so it does not name the export the form came from (as draftForCopy).
  const request = requestFromDraft(catalog, { ...draft, importedFrom: undefined }, interpreter);
  return {
    format_version: MANIFEST_FORMAT_VERSION,
    benchmarks: [{ label: draft.title.trim() || "Benchmark", request }],
  };
}

/** The rows of one benchmark job, as the results page loads them. */
export interface BenchmarkRows {
  jobId: number;
  label: string;
  rows: readonly BenchmarkRow[];
}

/** True when the rows come from more than one problem (a graph suite): the problem then becomes a chartable parameter. */
export function isGraphSuite(rows: readonly BenchmarkRow[]): boolean {
  return new Set(rows.map((row) => row.problem)).size > 1;
}

/**
 * The rows of a benchmark and of the benchmarks compared with it, as one list
 * for the charts and the Runs table: the own rows first, each row labelled with
 * its benchmark (`benchmark_label`) and carrying the id of its job (`job_id`).
 * The problem (when the merged rows hold more than one, as a graph suite does) and
 * the benchmark (when comparing) are added to `params`, so they can be a chart axis
 * like any parameter. A compared suite counts too, not only the own rows (#134).
 */
export function mergeBenchmarks(own: BenchmarkRows, compared: readonly BenchmarkRows[]): BenchmarkRow[] {
  const suite = isGraphSuite([own, ...compared].flatMap((benchmark) => benchmark.rows));
  const comparing = compared.length > 0;
  return [own, ...compared].flatMap((benchmark) =>
    benchmark.rows.map((row) => ({
      ...row,
      benchmark_label: benchmark.label,
      job_id: benchmark.jobId,
      params: { ...row.params, ...(suite ? { problem: row.problem } : {}), ...(comparing ? { benchmark: benchmark.label } : {}) },
    })),
  );
}

/** A limit rule in words, for the Setup tab. */
export function ruleText(rule: Rule, catalog: Catalog): string {
  const solver = catalog.solvers.find((item) => item.key === rule.solver)?.title ?? rule.solver;
  const action = rule.action === "skip" ? "skip" : `cap the time at ${formatSeconds(rule.seconds ?? 0)}`;
  return `${solver}: ${action} from ${rule.min_variables} variables`;
}

/** The solver entry that produced a row: rows are numbered case * solvers + position. With `simplify` in the request, the row has its own `solver_options`. */
export function entryForRow(request: BenchmarkRequest, rowIndex: number): SolverEntry | undefined {
  const solvers = request.solvers ?? [];
  return solvers.length ? solvers[rowIndex % solvers.length] : undefined;
}
