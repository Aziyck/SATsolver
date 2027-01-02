// Types mirroring the JSON returned by the Python API (sat_web/api.py).

export type FieldKind = "int" | "float" | "bool" | "choice" | "text" | "seed" | "edges" | "sudoku_grid" | "cnf";

export interface Choice {
  value: string;
  label: string;
  help: string;
}

export interface Field {
  name: string;
  label: string;
  kind: FieldKind;
  default: unknown;
  help: string;
  min: number | null;
  max: number | null;
  step: number | null;
  choices: Choice[];
  optional: boolean;
  sweepable: boolean;
  group: string;
  show_if: Record<string, unknown[]>;
  placeholder: string;
  /** What a blank means in a benchmark; "" when it means the same as on the Solve page. */
  benchmark_placeholder: string;
  unit: string;
  advanced: boolean;
  short: string;
}

/** The values that a benchmark offers for `simplify`, and the switches among a solver's options that each stands for. "best" has none: it means the defaults of each solver. */
export type SimplifyValues = Field & { switches: Record<string, Record<string, boolean>> };

export type ResultView = "sudoku" | "queens" | "graph" | "assignment";

export interface ProblemSpec {
  key: string;
  title: string;
  summary: string;
  description: string;
  category: string;
  image: string | null;
  result_view: ResultView;
  graph_based: boolean;
  fields: Field[];
}

export interface SolverSpec {
  key: string;
  title: string;
  complete: boolean;
  summary: string;
  description: string;
  fields: Field[];
}

export interface Rule {
  solver: string;
  action: "cap" | "skip";
  min_variables: number;
  seconds: number | null;
}

export interface SolverEntry {
  solver: string;
  options?: Record<string, unknown>;
  label?: string;
}

/** Where a job's solvers run (INTERP-2): its own process, or a child of the PyPy the catalog reports. */
export type Interpreter = "python" | "pypy";

export interface BenchmarkRequest {
  problems: string[];
  segments: Record<string, unknown>[];
  solvers: SolverEntry[];
  repeats: number;
  timeout: number | null;
  rules: Rule[];
  /** Every solver entry runs once per value; off when missing. The entries then have no switches of their own. */
  simplify?: string[];
  log_level?: string;
  seed?: number | string | null;
  title?: string;
  workers?: number;
  /** Run every solver run in its own process and record its memory (MEM-4); off when missing. */
  measure_memory?: boolean;
  interpreter?: Interpreter;
  /** Where an imported benchmark came from; only a benchmark opened from a manifest has it. */
  imported_from?: ImportedFrom;
}

/** The origin a manifest import records in the request; null where the manifest lacks the value. */
export interface ImportedFrom {
  label: string;
  id: number | null;
  exported_at: string | null;
  fingerprint: string | null;
  /** Paths of the settings the import dropped, such as "solvers.1.options.noise". */
  dropped: string[];
}

/**
 * One benchmark of an imported manifest. An open one has its request as the server normalized it: the shorthands
 * of a hand-written file are written out and every setting it left out has its default, but the seed stays as the
 * file gave it (null when it has none). A blocked one keeps the request as the file gave
 * it, which can be anything (null when the entry has none).
 */
export type ManifestBenchmark = { label: string; dropped: string[] } & (
  | { request: BenchmarkRequest; blocked: null }
  | { request: unknown; blocked: string }
);

/** The answer of POST /api/benchmarks/manifest. */
export interface ManifestImport {
  format_version: number;
  /** The one interpreter of the file. */
  interpreter: Interpreter;
  /** "interpreter=<value>": a top-level value that is no interpreter, or "pypy" when the server found no PyPy. */
  dropped: string[];
  benchmarks: ManifestBenchmark[];
}

/** The body of POST /api/benchmarks/group: benchmarks that start with one tag. */
export interface GroupStart {
  tag: string;
  interpreter: Interpreter;
  /** Null: each request keeps its own. */
  workers: number | null;
  benchmarks: Array<{ title: string; request: BenchmarkRequest }>;
}

export interface Preset {
  key: string;
  title: string;
  description: string;
  labels: string[];
  request: BenchmarkRequest;
  cases: number;
  runs: number;
  rules: string[];
}

export interface StatSpec {
  key: string;
  label: string;
  short: string;
  help: string;
  unit: string;
  csv: boolean;
  chart: boolean;
  /** The most decimals to show when there is no unit; 0 is a count. */
  decimals: number;
}

/** One CNF feature, from CNF_FEATURE_SPECS in sat_core/cnf_features.py. */
export interface CnfFeatureSpec {
  key: string;
  label: string;
  unit: string;
  /** How a consumer formats the value: a JSON number can be a count or a float that happens to be whole. */
  type: "text" | "integer" | "number" | "boolean";
  group: string;
  meaning: string;
}

/**
 * The CNF features of one formula: `version`, `error` and one value per catalog key
 * (all null except `version` when `error` is set). GET /api/cnf-features/{sha256}.
 */
export type CnfFeatures = Record<string, number | string | boolean | null> & { version: number; error: string | null };

export interface Catalog {
  version: string;
  problems: ProblemSpec[];
  solvers: SolverSpec[];
  benchmark_simplify: SimplifyValues;
  stats: StatSpec[];
  cnf_features: CnfFeatureSpec[];
  presets: Preset[];
  log_levels: string[];
  interpreters: { pypy: { available: boolean; version: string | null } };
  limits: { max_clauses: number; max_benchmark_runs: number; max_workers: number };
  defaults: { solve_timeout: number; benchmark_timeout: number; benchmark_rules: Rule[] };
}

export type JobKind = "solve" | "generate" | "benchmark" | "export";
export type JobStatus = "queued" | "running" | "cancelling" | "done" | "failed" | "cancelled" | "interrupted";
export type RunStatus = "SAT" | "UNSAT" | "UNKNOWN" | "TIMEOUT" | "CANCELLED" | "SKIPPED" | "ERROR";

export interface Progress {
  current: number | null;
  total: number | null;
  message: string;
}

export interface JobSummary {
  id: number;
  /** Increases with every published update; lets the client ignore stale copies. */
  rev: number;
  label: string;
  kind: JobKind;
  title: string;
  status: JobStatus;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  progress: Progress;
  row_count: number;
  problems: string[];
  solver: string | null;
  /** Where the job's solvers run; null for a job that runs no solver (generate). */
  interpreter: Interpreter | null;
  /** The tag of a benchmark (GLOSSARY.md); null for one without a tag and for the other kinds. */
  tag: string | null;
  result_status: RunStatus | null;
  verified: boolean | null;
  elapsed: number | null;
  error: string | null;
  /** An export job's request (which benchmarks, which files); null for the other kinds. */
  export: ExportRequest | null;
  /** A done export whose sources or format changed after it was made (plan benchmark-export, MUST 14); false otherwise. */
  outdated: boolean;
}

/** The body of an export job and of POST /api/exports/estimate. `files` holds the checkbox keys (`choice`) of ExportFile. */
export interface ExportRequest {
  jobs: number[];
  files: string[];
}

/** An export job's result. `files` names the files of the zip; `mismatched_cases` counts the cases that did not match the stored formula or could not be rebuilt. */
export interface ExportResult {
  fingerprint: string;
  /** The format of the zip (EXPORT_FORMAT_VERSION in sat_core/export.py); missing on an export made before #647. */
  format_version?: number;
  files: string[];
  cases: number;
  runs: number;
  mismatched_cases: number;
  /** The stored mark: its data changed. The badge reads `outdated` of the job summary, which also checks the format and that the export is done. */
  outdated?: boolean;
}

/** One file of the extended export, as POST /api/exports/estimate lists it. */
export interface ExportFile {
  name: string;
  /** What the file holds: the hover text of its name. */
  holds: string;
  /** The key of the checkbox that adds it; null for a file the zip always has. */
  choice: string | null;
  /** "always", "default" (checked at first) or "optional" (unchecked at first). */
  in_zip: "always" | "default" | "optional";
  /** Its size before the zip compresses it. */
  bytes: number;
  included: boolean;
}

export interface ExportEstimate {
  files: ExportFile[];
  total_bytes: number;
  snapshot_bytes: number;
  runs: number;
  formulas: number;
  unknown_formulas: number;
}

export interface Fact {
  label: string;
  value: string | number;
  hint?: string;
}

export interface Estimate {
  variables: number;
  clauses: number;
}

/** What simplifying made of an instance's formula. The formula itself: `GET /api/jobs/{id}/cnf?version=simplified`. */
export interface SimplifiedInfo {
  variables: number;
  clauses: number;
  /** Set when simplifying decided the formula: nothing is left to solve. */
  status: "SAT" | "UNSAT" | null;
  seconds: number;
  /** Per step that is on: how many variables and clauses it removed. */
  steps: { label: string; variables: number; clauses: number }[];
  cnf_file: string | null;
  /** The key of its CNF features; null when they failed or were stopped. */
  cnf_sha256: string | null;
}

/** The two formulas of a job that simplified: the encoder's, and what the solver gets. */
export type FormulaVersion = "original" | "simplified";

export interface InstanceInfo {
  name: string;
  problem: string;
  params: Record<string, unknown>;
  variables: number;
  clauses: number;
  size_variables: number;
  max_variable: number;
  facts: Fact[];
  // eslint-disable-next-line @typescript-eslint/no-explicit-any -- the shape depends on the problem; that problem's view reads it
  visual: any;
  expected: RunStatus | null;
  encode_seconds: number;
  cnf_file: string | null;
  /** The CNF hash: null when the features failed or were stopped, or for a rebuilt benchmark case; absent on older jobs. */
  cnf_sha256?: string | null;
  /** Only in the live instance event; the job's stored instance keeps the hash alone. Null for a rebuilt benchmark case. */
  cnf_features?: CnfFeatures | null;
  /** Null until the formula is simplified, and for good without Simplify first; absent on older jobs. */
  simplified?: SimplifiedInfo | null;
}

export type Stats = Record<string, number | string | boolean | null>;

/** A benchmark job's result: the CNF features version its rows' hashes point to. `result` is null on a benchmark run before the features. */
export interface BenchmarkResult {
  cnf_features_version: number;
}

export interface SolveResult {
  solver: string;
  solver_label: string;
  options: Record<string, unknown>;
  options_summary: string;
  status: RunStatus;
  elapsed: number;
  stats: Stats;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any -- the shape depends on the problem; that problem's view reads it
  decoded: any;
  verified: boolean | null;
  check_errors: string[];
  expected: RunStatus | null;
  timeout: number | null;
  error: string | null;
  model_file: string | null;
}

export type LogLine = [string, string];

/** A log line with its number in the job's log, counted from 1. A held-back notice has the number of the last line it stands for. */
export interface NumberedLine {
  n: number;
  line: LogLine;
  /** True for a held-back notice. */
  synthetic?: boolean;
}

export interface SolveRequest {
  problem: string;
  params: Record<string, unknown>;
  solver?: string;
  options?: Record<string, unknown>;
  timeout?: number | null;
  log_level?: string;
  interpreter?: Interpreter;
  /** The switches of an encode job, which has no solver options. */
  simplify?: Record<string, unknown>;
}

/** The machine and software a job ran on (sat_core/environment.py). The nullable facts are null when they could not be read. */
export interface RunEnvironment {
  python_implementation: string;
  python_version: string;
  os: string | null;
  cpu_model: string | null;
  cpu_logical_cores: number | null;
  cpu_physical_cores: number | null;
  ram_total_gb: number | null;
  wizsat_version: string;
  git_commit: string | null;
  git_dirty: boolean | null;
}

interface JobDetailFields extends Omit<JobSummary, "kind"> {
  instance: InstanceInfo | null;
  result: SolveResult | BenchmarkResult | ExportResult | null;
  errors: Record<string, string> | null;
  /** Null until the worker has started, and for jobs stored before it was recorded. */
  environment: RunEnvironment | null;
  logs: LogLine[];
  /** The number of the first line of `logs`; the lines are consecutive. */
  log_first: number;
  log_count: number;
}

/**
 * A solve and an encode (generate) job keep a SolveRequest, a benchmark a BenchmarkRequest: narrow on `kind`.
 * A CNF value in the request (in `params`, or a benchmark's `segments`) is `{name, text_length}`, without its text: `api.jobRequest` returns the request in full.
 */
export type JobDetail =
  | (JobDetailFields & { kind: "solve" | "generate"; request: SolveRequest })
  | (JobDetailFields & { kind: "benchmark"; request: BenchmarkRequest })
  | (JobDetailFields & { kind: "export"; request: ExportRequest });

export interface BenchmarkRow {
  index: number;
  case_index: number;
  problem: string;
  case_label: string;
  params: Record<string, unknown>;
  repeat: number;
  solver: string;
  solver_label: string;
  status: RunStatus;
  elapsed: number;
  variables: number;
  clauses: number;
  size_variables: number;
  expected: RunStatus | null;
  verified: boolean | null;
  check_errors: string[];
  stats: Stats;
  timeout: number | null;
  rule: string | null;
  error: string | null;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any -- the shape depends on the problem; that problem's view reads it
  decoded: any;
  /** The case's formula, whose features are read with GET /api/cnf-features/{sha256}; null when encoding failed, absent on rows stored before the features. */
  cnf_sha256?: string | null;
  /** The random seed the run used, as text when it is too large for a JavaScript number (lib/json.ts); null for a solver without that option, for a skipped run and for a case whose encoding failed, absent on rows made before it was recorded. */
  solver_seed?: number | string | null;
  /** The options of the run's solver entry, with its switches; only when the request has `simplify`. */
  solver_options?: Record<string, unknown>;
  /** Set on the client when rows of several benchmarks are shown together (lib/benchmark.ts, mergeBenchmarks). */
  benchmark_label?: string;
  job_id?: number;
}

export interface PlanSummary {
  cases: number;
  runs: number;
  solvers: string[];
  rules: string[];
  largest: Estimate | null;
  total_clauses: number | null;
  sample: { problem: string; label: string; repeat: number; estimate: Estimate | null }[];
  seed: number | string;
  workers: number;
  measure_memory: boolean;
}

export interface PreviewResponse {
  label: string;
  estimate: Estimate | null;
  too_large: boolean;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any -- the shape depends on the problem; that problem's view reads it
  preview: any;
}

/** The simplified formula of a run, made again. `matches` is false when it has another size than the row says. */
export interface RowSimplified {
  variables: number;
  clauses: number;
  matches: boolean;
}

export interface RowCase {
  row: BenchmarkRow;
  problem: string;
  params: Record<string, unknown>;
  instance: InstanceInfo;
}

export type LiveEvent =
  | { type: "job"; job: JobSummary }
  | { type: "log"; job_id: number; n: number; line: LogLine; synthetic?: boolean }
  | { type: "environment"; job_id: number; environment: RunEnvironment }
  | { type: "instance"; job_id: number; instance: InstanceInfo }
  | { type: "result"; job_id: number; result: SolveResult | BenchmarkResult | ExportResult }
  | { type: "row"; job_id: number; row: BenchmarkRow }
  | { type: "deleted"; job_id: number }
  | { type: "numbering_reset" }
  | { type: "resync" };

export type ServerMessage =
  | { type: "hello"; version: string; jobs: JobSummary[] }
  | { type: "batch"; events: LiveEvent[] };
