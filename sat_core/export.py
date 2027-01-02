"""
CSV export of benchmark rows.

One format for every problem: base columns, one column per parameter, the
statistics the catalog marks for the CSV (sat_core.solver_registry), the error
message and last the machine the run happened on.

The extended export (docs/plans/done/benchmark-export.md) adds `write_runs_csv`
(the same columns, then the CNF features of each row's formula) and
`write_instances_csv` (one row per formula). Both are pure: they read rows and
features table entries and write to a text stream.

`write_export_zip` writes the whole zip to disk, entry by entry: it rebuilds each
case, checks its hash, adds its CNF file, and then writes the CSV files, the
dictionary and the manifest.

The data dictionary (`dictionary`, `dictionary_json`, `readme_text`) describes
every column of those two files and every file of the zip. It is built from the
catalogues that own the columns, so a new statistic, parameter or feature shows
up in it without an edit here.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import random
import re
import zipfile
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Mapping, Sequence, TextIO

from problems import all_problems
from problems.base import ProblemSpec, get_problem
from sat_core.benchmark import BenchmarkCase, case_from_row, parse_cases
from sat_core.cnf_features import CNF_FEATURE_SPECS
from sat_core.dimacs import canonical_dimacs_lines
from sat_core.models import ENCODING_FAILED, OLD_REPEAT_RULE, STATUSES, BenchmarkRow, made_under_old_repeat_rule
from sat_core.params import ParamError, ParamField
from sat_core.runtime import RunToken, stop_requested
from sat_core.solver_registry import STAT_SPECS


STAT_COLUMNS = tuple(spec.key for spec in STAT_SPECS if spec.csv)
BASE_COLUMNS = (
    "benchmark",
    "case",
    "problem",
    "case_label",
    "repeat",
    "solver_seed",
    "solver",
    "solver_label",
    "status",
    "expected",
    "verified",
    "elapsed",
    "cnf_variables",
    "cnf_clauses",
    "size_variables",
    "timeout",
    "rule",
)
# Last, after "error". One set of cells per row, not header comments: the file
# stays a valid CSV, and benchmarks from different machines can share it
# (docs/plans/done/run-metadata.md).
MACHINE_COLUMNS = ("python", "cpu", "cores", "ram_gb", "os", "wizsat_commit")

# Extended export. A feature key that is already a column (cnf_variables, cnf_clauses) is written
# once, in its old place; the rest follow the machine columns in catalogue order.
FEATURE_KEYS = tuple(spec.key for spec in CNF_FEATURE_SPECS)
NEW_FEATURE_COLUMNS = tuple(key for key in FEATURE_KEYS if key not in BASE_COLUMNS)
FEATURE_STATUS_COLUMNS = ("cnf_features_version", "cnf_features_error", "cnf_match")
EXTENDED_RESERVED = frozenset(FEATURE_KEYS) | set(FEATURE_STATUS_COLUMNS)
NO_STORED_FEATURES = "no stored features"


_PARAM_PREFIX = re.compile(r"^(param_)+")


def csv_columns(
    rows: Iterable[BenchmarkRow | dict[str, Any]], extra_reserved: Iterable[str] = ()
) -> tuple[list[str], list[str]]:
    """Parameter columns (in first-seen order) and all columns.

    `extra_reserved` names more columns that a parameter must not take; the plain CSV has none.
    """

    param_names: list[str] = []
    for row in rows:
        params = row.params if isinstance(row, BenchmarkRow) else row.get("params", {})
        for name in params:
            if name not in param_names:
                param_names.append(name)
    reserved = set(BASE_COLUMNS) | set(STAT_COLUMNS) | set(MACHINE_COLUMNS) | {"error"} | set(extra_reserved)
    # A name that only looks like an earlier prefixed header ("param_status") is prefixed too, so two
    # parameters never share a header, whatever the order they appear in.
    headers = [f"param_{name}" if _PARAM_PREFIX.sub("", name) in reserved else name for name in param_names]
    columns = list(BASE_COLUMNS[:4]) + headers + list(BASE_COLUMNS[4:]) + list(STAT_COLUMNS) + ["error"] + list(MACHINE_COLUMNS)
    return param_names, columns


def rows_to_csv(
    rows: list[BenchmarkRow | dict[str, Any]], benchmark_label: str = "", environment: dict[str, Any] | None = None
) -> str:
    """The plain CSV of rows that are all in memory, as one text (csv_pieces)."""

    return "".join(csv_pieces([rows], *csv_columns(rows), benchmark_label, environment))


def csv_pieces(
    batches: Iterable[Iterable[BenchmarkRow | dict[str, Any]]],
    param_names: list[str],
    columns: list[str],
    benchmark_label: str = "",
    environment: dict[str, Any] | None = None,
) -> Iterator[str]:
    """One CSV format for every problem: base columns, one column per parameter, stats, machine.

    The header, then one text per batch, so the rows of a big benchmark are never all in
    memory (#624). `param_names` and `columns` are csv_columns() of the same rows.

    `benchmark_label` (the job label, J12) and `environment` (a job's
    run_environment()) apply to every row that does not carry its own
    "benchmark_label" or "environment" key; a combined export of several jobs
    sets them per row.
    """

    yield _csv_text([columns])
    for batch in batches:
        yield _csv_text(_run_values(row, param_names, benchmark_label, environment) for row in batch)


def _csv_text(lines: Iterable[list[Any]]) -> str:
    buffer = io.StringIO()
    csv.writer(buffer, lineterminator="\n").writerows(lines)
    return buffer.getvalue()


def _run_values(
    row: BenchmarkRow | dict[str, Any], param_names: list[str], benchmark_label: str, environment: dict[str, Any] | None
) -> list[Any]:
    """The cells of one row of the plain CSV, in the order of csv_columns()."""

    data = row.to_dict() if isinstance(row, BenchmarkRow) else row
    label = data.get("benchmark_label", benchmark_label)
    params = data.get("params", {})
    stats = data.get("stats", {})
    values = [label, data["case_index"] + 1, data["problem"], data["case_label"]]
    values += [_csv_value(params.get(name, "")) for name in param_names]
    values += [
        data["repeat"],
        _csv_value(data.get("solver_seed")),
        data["solver"],
        data["solver_label"],
        data["status"],
        data.get("expected") or "",
        "" if data.get("verified") is None else data["verified"],
        f"{data['elapsed']:.6f}",
        data["variables"],
        data["clauses"],
        data.get("size_variables", ""),
        "" if data.get("timeout") is None else data["timeout"],
        data.get("rule") or "",
    ]
    values += [stats.get(name, "") for name in STAT_COLUMNS]
    values.append(data.get("error") or "")
    values += machine_cells(data.get("environment", environment))
    return values


# What the extended export reads of the features table: an entry per (hash, features version),
# as the store keeps it. The version is part of the key because one hash can have an entry of
# two versions (plan benchmark-export, "Risks").
FeatureTable = Mapping[tuple[str, int], dict[str, Any]]


def write_runs_csv(
    out: TextIO,
    rows: Iterable[BenchmarkRow | dict[str, Any]],
    features: FeatureTable,
    benchmark_label: str = "",
    environment: dict[str, Any] | None = None,
    cnf_features_version: int | None = None,
) -> None:
    """
    runs.csv of the extended export: the plain CSV's columns, then the CNF features of each row's formula.

    The feature cells come from the entry of the row's `cnf_sha256` at the
    benchmark's features version, found in `features`. A row dict may carry its
    own "cnf_features_version" and "cnf_match" (true, false, or None when no CNF
    files were asked for); `cnf_features_version` here applies to rows without
    one, as `benchmark_label` does. A hash with no usable entry leaves the
    feature cells empty and names the reason in `cnf_features_error`.
    """

    rows = [_as_dict(row) for row in rows]  # read twice: for the columns, then for the cells
    param_names, columns = csv_columns(rows, EXTENDED_RESERVED)
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(columns + list(NEW_FEATURE_COLUMNS) + list(FEATURE_STATUS_COLUMNS))
    for data in rows:
        version = _version_of(data, cnf_features_version)
        sha256 = data.get("cnf_sha256")
        entry, error = _usable_entry(features, sha256, version)
        values = _run_values(data, param_names, benchmark_label, environment)
        values += _feature_cells(entry, NEW_FEATURE_COLUMNS, sha256)
        match = data.get("cnf_match")
        values += ["" if version is None else version, error, "" if match is None else match]
        writer.writerow(values)


def write_instances_csv(
    out: TextIO,
    rows: Iterable[BenchmarkRow | dict[str, Any]],
    features: FeatureTable,
    cnf_features_version: int | None = None,
) -> None:
    """
    instances.csv of the extended export: one row per distinct pair of formula hash and features version.

    The columns are the hash, the version, the problem, the parameters of the
    case, then the other CNF features and the error. The problem and the
    parameters are those of the first row that meets the pair. A case without a
    hash (its encoding or its features failed) still gets one row, with an empty
    hash and feature cells, so a failed case stays visible; its error cell holds
    the encoding error when there is one.
    """

    rows = [_as_dict(row) for row in rows]  # read twice: for the columns, then for the cells
    param_names, columns = csv_columns(rows, EXTENDED_RESERVED)
    problem_column = columns.index("problem")
    # The parameter columns follow the problem column directly (csv_columns puts them after case_label).
    param_columns = columns[problem_column + 2 : problem_column + 2 + len(param_names)]
    other_features = tuple(key for key in FEATURE_KEYS if key != "cnf_sha256")
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["cnf_sha256", "cnf_features_version", "problem", *param_columns, *other_features, "cnf_features_error"])
    seen: set[tuple[Any, ...]] = set()
    for data in rows:
        sha256 = data.get("cnf_sha256")
        version = _version_of(data, cnf_features_version)
        # Without a hash there is no formula to share: every solver entry of the case had the same
        # failure, so the case is the unit (its benchmark and index name it).
        key = (sha256, version) if sha256 else (None, version, data.get("benchmark_label"), data["case_index"])
        if key in seen:
            continue
        seen.add(key)
        entry, error = _usable_entry(features, sha256, version)
        row_error = data.get("error") or ""
        if not sha256 and row_error.startswith(ENCODING_FAILED):
            error = row_error
        params = data.get("params", {})
        values = [sha256 or "", "" if version is None else version, data["problem"]]
        values += [_csv_value(params.get(name, "")) for name in param_names]
        values += _feature_cells(entry, other_features, sha256)
        values.append(error)
        writer.writerow(values)


def _as_dict(row: BenchmarkRow | dict[str, Any]) -> dict[str, Any]:
    return row.to_dict() if isinstance(row, BenchmarkRow) else row


def _version_of(data: dict[str, Any], default: int | None) -> int | None:
    """The row's own features version; the benchmark's when the row has none (missing or None)."""

    version = data.get("cnf_features_version")
    return default if version is None else version


def _usable_entry(
    features: FeatureTable, sha256: str | None, version: int | None
) -> tuple[dict[str, Any] | None, str]:
    """The entry to read the feature cells from and the error cell: (entry, "") or (None, why not)."""

    entry = features.get((sha256, version)) if sha256 and version is not None else None
    if entry is None:
        return None, NO_STORED_FEATURES
    if entry.get("error") is not None:
        return None, str(entry["error"])
    return entry, ""


def _feature_cells(entry: dict[str, Any] | None, keys: Iterable[str], sha256: str | None) -> list[Any]:
    """One cell per key; empty without an entry. The hash cell is the row's own, so it still names the CNF file."""

    cells = []
    for key in keys:
        value = sha256 if key == "cnf_sha256" else (entry or {}).get(key)
        cells.append(_csv_value(value))
    return cells


def machine_cells(environment: dict[str, Any] | None) -> list[Any]:
    """The MACHINE_COLUMNS cells of a job's environment; a fact that is not there is an empty cell.

    `environment` is None for a benchmark stored before the environment was
    recorded, and a fact inside it is None when it could not be read.
    """

    env = environment or {}
    interpreter = " ".join(str(env[key]) for key in ("python_implementation", "python_version") if env.get(key))
    commit = env.get("git_commit")
    if commit and env.get("git_dirty"):
        # A timing from changed code is not the timing of that commit.
        commit += "-dirty"
    cells = [
        interpreter,
        env.get("cpu_model"),
        env.get("cpu_logical_cores"),
        env.get("ram_total_gb"),
        env.get("os"),
        commit,
    ]
    return ["" if cell is None else cell for cell in cells]


def _csv_value(value: Any) -> Any:
    if isinstance(value, (list, dict)):
        return json.dumps(value, separators=(",", ":"))
    if value is None:
        return ""
    return value


# ---------------------------------------------------------------------------
# The data dictionary (plan benchmark-export, MUST 10)
# ---------------------------------------------------------------------------

# Raised when a column or a file of the zip is added, removed or redefined, and described in
# FORMAT_CHANGES. The manifest carries it as `format_version`, and so does the export job's result:
# "Start export" does not reuse a zip of another version (Job.outdated in sat_web/job.py).
EXPORT_FORMAT_VERSION = 4
FORMAT_CHANGES: tuple[tuple[int, str], ...] = (
    (1, "First version: runs.csv, instances.csv, manifest.json, dictionary.json, README.md and the cnf folder."),
    (2, "runs.csv has the column solver_seed after repeat: the random seed the run used."),
    (3, "runs.csv has the columns simplified_variables, simplified_clauses and simplify_seconds, empty for a run that did not simplify."),
    (4, "runs.csv has the columns final_noise (WalkSAT), cb and final_cb (ProbSAT), empty for the other solvers."),
)


@dataclass(frozen=True)
class ExportFile:
    """One file of the zip. `choice` is the key of the dialog's checkbox that adds it (None: no checkbox)."""

    name: str
    holds: str
    choice: str | None
    in_zip: str  # "always", "default" (checked at first) or "optional" (unchecked at first)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# The one place that says what a file holds: the README, dictionary.json and the dialog's hover
# texts all read it. The order is the order of the dialog.
EXPORT_FILES: tuple[ExportFile, ...] = (
    ExportFile(
        "runs.csv",
        "One line per run: the CSV of the Results page, with the CNF feature columns and cnf_match added at the end.",
        None,
        "always",
    ),
    ExportFile(
        "manifest.json",
        "How the data was made: the export time, the app's commit, each benchmark with the request that started it, "
        "which run used which formula, and the cases that did not match the stored formula or could not be rebuilt.",
        None,
        "always",
    ),
    ExportFile(
        "instances.csv",
        "One line per distinct original formula: its hash, problem, parameters and CNF features. No solver results.",
        "instances",
        "default",
    ),
    ExportFile(
        "dictionary.json",
        "What every column of runs.csv and instances.csv means (name, type, unit, group, meaning), for a program.",
        "dictionary",
        "default",
    ),
    ExportFile(
        "README.md",
        "The same dictionary as tables, with the file list and the changes between format versions, for a person.",
        "dictionary",
        "default",
    ),
    ExportFile(
        "cnf/<cnf_sha256>.cnf",
        "One DIMACS file per distinct original formula, named by its hash; the runs of one formula share one file.",
        "cnf",
        "optional",
    ),
)


@dataclass(frozen=True)
class Column:
    """One entry of the dictionary. An empty `unit` means the column has none."""

    name: str
    type: str  # "text", "integer", "number" or "boolean"
    unit: str
    group: str
    meaning: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


PARAMETER_GROUP = "Case parameters"
_RUN, _SIZE, _LIMITS, _STATS, _ERROR, _MACHINE, _BOOKKEEPING = (
    "Run", "Size", "Limits", "Statistics", "Error", "Machine", "Bookkeeping"
)

# What no catalogue owns: the base columns, the error, the machine and the status columns. The columns
# of the other catalogues (statistics, parameters, features) are described by their own catalogue.
_OWN_COLUMNS: tuple[Column, ...] = (
    Column("benchmark", "text", "", _RUN, "Label of the benchmark job the run belongs to (J12); tells benchmarks apart when several are exported."),
    Column("case", "integer", "", _RUN, "Case number inside its benchmark, from 1."),
    Column("problem", "text", "", _RUN, "Problem key, such as random_3sat or graph_coloring."),
    Column("case_label", "text", "", _RUN, "Readable description of the case."),
    Column("repeat", "integer", "", _RUN, "Repeat number of the case, from 1."),
    Column("solver_seed", "integer", "", _RUN, "The random seed the run of the solver used; empty for a solver without a random seed, a skipped run, a case whose encoding failed and a run stored before the seed was recorded."),
    Column("solver", "text", "", _RUN, "Solver key, such as cdcl or walksat."),
    Column("solver_label", "text", "", _RUN, "Label of the solver entry in this benchmark, such as CDCL (VSIDS); it names the solver options."),
    Column("status", "text", "", _RUN, "Outcome of the run: " + ", ".join(STATUSES) + ". UNKNOWN is never UNSAT."),
    Column("expected", "text", "", _RUN, "SAT or UNSAT when the case is satisfiable or not by construction; empty when unknown."),
    Column("verified", "boolean", "", _RUN, "True when a SAT answer passed the checks of the model and of the problem; empty for other statuses."),
    Column("elapsed", "number", "s", _RUN, "Time of the run, in seconds: the solver, and simplifying when it was on."),
    Column("size_variables", "integer", "variables", _SIZE, "The size the limit rules compare with their threshold."),
    Column("timeout", "number", "s", _LIMITS, "The time limit that applied to this run, counted from the start of the solver, or of simplifying when it was on; empty when there was none."),
    Column("rule", "text", "", _LIMITS, "The limit rule that applied to this run, if any."),
    Column("error", "text", "", _ERROR, "Error message of an ERROR run, or of a case whose encoding failed; empty otherwise."),
    Column("python", "text", "", _MACHINE, "The interpreter that ran the solvers, such as CPython 3.11.15."),
    Column("cpu", "text", "", _MACHINE, "Model of the processor."),
    Column("cores", "integer", "cores", _MACHINE, "Logical cores of the processor."),
    Column("ram_gb", "number", "GiB", _MACHINE, "RAM the run could use; the container's limit when that is smaller."),
    Column("os", "text", "", _MACHINE, "Operating system, release and architecture."),
    Column("wizsat_commit", "text", "", _MACHINE, "Git commit of WizSAT; -dirty is added when the working tree had uncommitted changes."),
    Column("cnf_features_version", "integer", "", _BOOKKEEPING, "Version of the CNF feature catalogue that computed the features; empty when the benchmark has none."),
    Column("cnf_features_error", "text", "", _BOOKKEEPING, "Why the feature cells are empty: the error of the computation, the encoding error, or no stored features; empty when they are filled."),
    Column("cnf_match", "boolean", "", _BOOKKEEPING, "True when the formula rebuilt for the export has the hash of every run of the case; False when a run of the case has another hash or none, or the case could not be rebuilt; empty when no CNF files were asked for."),
)

_PARAMETER_TYPES = {"int": "integer", "seed": "integer", "float": "number", "bool": "boolean"}
# How a parameter whose cell is not a plain number or word is written (see _csv_value and display_params).
_PARAMETER_NOTES = {
    "edges": "Written as a JSON list of edges.",
    "sudoku_grid": "Written as a JSON list of rows.",
    "cnf": "The name of the formula, or its size in characters when it has no name.",
}


def _feature_columns() -> list[Column]:
    return [Column(spec.key, spec.type, spec.unit, spec.group, spec.meaning) for spec in CNF_FEATURE_SPECS]


def _statistic_columns() -> list[Column]:
    # Counts are integers; memory and time have a unit, and the settings of local search have decimals.
    return [
        Column(spec.key, "number" if spec.unit or spec.decimals else "integer", spec.unit, _STATS, spec.help)
        for spec in STAT_SPECS
        if spec.csv
    ]


UNKNOWN_PARAMETER = (
    "A parameter of a stored case that no problem has today: it was renamed or removed after the benchmark ran."
)


def _describe_field(field: ParamField) -> str:
    parts = [f"{field.label or field.name}."]
    if field.help:
        parts.append(field.help)
    if field.choices:
        parts.append("Values: " + ", ".join(field.choice_values()) + ".")
    if field.kind in _PARAMETER_NOTES:
        parts.append(_PARAMETER_NOTES[field.kind])
    return " ".join(parts)


def _parameter_column(fields: list[tuple[ProblemSpec, ParamField]], header: str) -> Column:
    """
    One entry for a parameter column, which several problems may share by name.

    Problems whose fields read the same share one description; when they differ (sudoku's size has
    four values, n_queens' any), each description names its problems, so no value is put on the wrong
    problem. No field (a name only stored rows have) gives the UNKNOWN_PARAMETER entry.
    """

    if not fields:
        return Column(header, "text", "", PARAMETER_GROUP, UNKNOWN_PARAMETER)
    problems_of: dict[str, list[str]] = {}
    for spec, field in fields:
        problems_of.setdefault(_describe_field(field), []).append(spec.key)
    if len(problems_of) == 1:
        [(text, keys)] = problems_of.items()
        meaning = f"{text} Used by: {', '.join(keys)}."
    else:
        meaning = " ".join(f"For {', '.join(keys)}: {text}" for text, keys in problems_of.items())
    types = {_PARAMETER_TYPES.get(field.kind, "text") for _, field in fields}
    unit = next((field.unit for _, field in fields if field.unit), "")
    return Column(header, types.pop() if len(types) == 1 else "text", unit, PARAMETER_GROUP, meaning)


def dictionary(
    problems: Sequence[ProblemSpec] | None = None, rows: Iterable[BenchmarkRow | dict[str, Any]] = ()
) -> dict[str, Any]:
    """
    The data dictionary of the extended export, ready for JSON.

    `columns` has one list of entries per CSV file, in the order of the file's columns. A parameter
    column is listed for every parameter of `problems` (the registry by default), and for every
    parameter of the exported `rows` that no problem has any more: the header of an export of those
    rows is then a part of the list. The entries come from the catalogues that own the columns. A
    column without an entry raises KeyError here; tests/test_export_dictionary.py turns that into a
    failing test before a new column reaches an export.
    """

    by_name: dict[str, list[tuple[ProblemSpec, ParamField]]] = {}
    for spec in all_problems() if problems is None else problems:
        for field in spec.fields:
            by_name.setdefault(field.name, []).append((spec, field))
    for row in rows:
        for name in _as_dict(row).get("params", {}):
            by_name.setdefault(name, [])
    # csv_columns decides the header of a parameter (the `param_` prefix), so the dictionary cannot disagree with the CSV.
    param_names, columns = csv_columns([{"params": dict.fromkeys(by_name)}], EXTENDED_RESERVED)
    headers = columns[len(BASE_COLUMNS[:4]) : len(BASE_COLUMNS[:4]) + len(param_names)]

    entries = {column.name: column for column in (*_OWN_COLUMNS, *_statistic_columns(), *_feature_columns())}
    for name, header in zip(param_names, headers):
        entries[header] = _parameter_column(by_name[name], header)

    runs = columns + list(NEW_FEATURE_COLUMNS) + list(FEATURE_STATUS_COLUMNS)
    other_features = [key for key in FEATURE_KEYS if key != "cnf_sha256"]
    instances = ["cnf_sha256", "cnf_features_version", "problem", *headers, *other_features, "cnf_features_error"]
    return {
        "format_version": EXPORT_FORMAT_VERSION,
        "files": [file.to_dict() for file in EXPORT_FILES],
        "columns": {
            "runs.csv": [entries[name].to_dict() for name in runs],
            "instances.csv": [entries[name].to_dict() for name in instances],
        },
        "changes": [{"format_version": version, "change": text} for version, text in FORMAT_CHANGES],
    }


def dictionary_json(
    problems: Sequence[ProblemSpec] | None = None, rows: Iterable[BenchmarkRow | dict[str, Any]] = ()
) -> str:
    """dictionary.json: the dictionary as indented JSON text."""

    return json.dumps(dictionary(problems, rows), indent=2, ensure_ascii=False) + "\n"


def readme_text(
    problems: Sequence[ProblemSpec] | None = None, rows: Iterable[BenchmarkRow | dict[str, Any]] = ()
) -> str:
    """README.md: the same dictionary as tables, with the file list and the changes between versions."""

    data = dictionary(problems, rows)
    lines = [
        "# WizSAT extended export: data dictionary",
        "",
        f"Format version {data['format_version']}. `dictionary.json` holds the same entries for a program.",
        "",
        "An empty cell in a CSV file means the value is not known or does not apply.",
        "",
        "## Files",
        "",
        "| File | In the zip | What it holds |",
        "|---|---|---|",
    ]
    in_zip = {"always": "always", "default": "chosen by default", "optional": "when chosen"}
    for file in data["files"]:
        lines.append(f"| `{file['name']}` | {in_zip[file['in_zip']]} | {_cell(file['holds'])} |")
    lines += [
        "",
        "## Simplified formulas",
        "",
        "`instances.csv` and the `cnf` folder hold the original formulas only. "
        "A run that simplified its formula keeps the original hash and records the smaller size in "
        "`simplified_variables`, `simplified_clauses` and `simplify_seconds`. "
        "`solver_label` in `runs.csv` and `simplify` in `manifest.json` name the switches that each run used.",
        "",
        "To rebuild a simplified formula in WizSAT:",
        "",
        "1. Check out the commit in `wizsat_commit` of `manifest.json`.",
        "2. Load `cnf/<cnf_sha256>.cnf` on the Solve page under DIMACS CNF, or open the case from `manifest.json`.",
        "3. Turn on **Simplify first**, and set **Probing** and **Elimination** to match the run.",
        "4. Press **Encode only** to build the simplified formula.",
        "5. Download the formula from the **Simplified** tab.",
        "",
        "To rebuild a simplified formula from Python, load the original file and call `simplify`:",
        "",
        "```python",
        "from sat_core.dimacs import clauses_to_dimacs, load_dimacs",
        "from solvers.preprocess import simplify",
        "",
        'clauses = load_dimacs("cnf/<cnf_sha256>.cnf")',
        "simplified = simplify(clauses, probing=True, elimination=False)",
        "text = clauses_to_dimacs(simplified.clauses)",
        "```",
    ]
    for name, entries in data["columns"].items():
        lines += ["", f"## {name}", "", "| Column | Type | Unit | Group | Meaning |", "|---|---|---|---|---|"]
        for entry in entries:
            cells = " | ".join(_cell(entry[key]) for key in ("type", "unit", "group", "meaning"))
            lines.append(f"| `{entry['name']}` | {cells} |")
    lines += ["", "## Changes between format versions", ""]
    lines += [f"- Version {change['format_version']}: {change['change']}" for change in data["changes"]]
    return "\n".join(lines) + "\n"


def _cell(text: str) -> str:
    """A table cell: a pipe would end it, so it is escaped."""

    return text.replace("|", "\\|")


# ---------------------------------------------------------------------------
# The zip (plan benchmark-export, MUST 6, 7 and 9)
# ---------------------------------------------------------------------------

# Lines of the canonical text held at once while it is hashed or written (about 100 KB).
_CNF_CHUNK_LINES = 4096


@dataclass
class ExportSource:
    """
    One source benchmark of an export, as the job's snapshot holds it.

    `request` is the benchmark's full stored request, with the text of each pasted formula in it
    (the zip rebuilds the cases from it, and the manifest keeps it so the benchmark can run again).
    `rows` are the stored rows (dicts), each with its `cnf_sha256`. `environment` is the job's
    run_environment(), for the machine columns of runs.csv.
    """

    label: str
    id: int
    request: dict[str, Any]
    cnf_features_version: int | None
    rows: list[dict[str, Any]]
    environment: dict[str, Any] | None = None


class _Stopped(Exception):
    """The token asked the export to stop."""


def _default_build(case: BenchmarkCase) -> list[list[int]]:
    """The clauses of a case, built as "Download CNF" builds them (sat_web/api.py _rebuild_case)."""

    return get_problem(case.problem).build(case.params).clauses


def _error_text(exc: Exception) -> str:
    # The same text a run's row gets when its encoding fails (sat_core.benchmark.run_case).
    return str(exc) if isinstance(exc, ParamError) else f"{type(exc).__name__}: {exc}"


def _canonical_chunks(clauses: list[list[int]]) -> Iterator[bytes]:
    """The canonical DIMACS text of ADR 0009 as chunks of bytes; only a sorted copy of the clauses is held."""

    chunk: list[str] = []
    for line in canonical_dimacs_lines(clauses):
        chunk.append(line)
        if len(chunk) >= _CNF_CHUNK_LINES:
            yield "".join(chunk).encode("ascii")
            chunk.clear()
    if chunk:
        yield "".join(chunk).encode("ascii")


def _canonical_sha256(clauses: list[list[int]]) -> str:
    hasher = hashlib.sha256()
    for data in _canonical_chunks(clauses):
        hasher.update(data)
    return hasher.hexdigest()


def _check_stop(token: RunToken | None) -> None:
    if stop_requested(token):
        raise _Stopped


def _write_cnf_files(
    archive: zipfile.ZipFile,
    sources: Sequence[ExportSource],
    build_case: Callable[[BenchmarkCase], list[list[int]]],
    token: RunToken | None,
    progress: Callable[[int, int], None] | None,
) -> list[dict[str, Any]]:
    """
    Rebuild each case, compare its hash with its rows', and add its CNF file when they agree.

    Returns the mismatched cases (the manifest's list). Only one case's formula is alive at a time.
    """

    jobs = []  # (source, a row of the case, the stored hashes of its rows, made under the old repeat rule), in the order of the sources
    for source in sources:
        hashes: dict[int, list[str | None]] = {}
        first_rows: dict[int, dict[str, Any]] = {}
        old_cases: set[int] = set()
        for row in source.rows:
            hashes.setdefault(row["case_index"], []).append(row.get("cnf_sha256"))
            first_rows.setdefault(row["case_index"], row)
            if made_under_old_repeat_rule(row):
                old_cases.add(row["case_index"])
        jobs += [(source, first_rows[index], hashes[index], index in old_cases) for index in sorted(hashes)]

    mismatches: list[dict[str, Any]] = []
    written: set[str] = set()
    cases: dict[int, BenchmarkCase] = {}
    cases_of: ExportSource | None = None
    parse_error: str | None = None
    for done, (source, row, stored, old_rule) in enumerate(jobs, start=1):
        _check_stop(token)
        if source is not cases_of:  # the jobs are grouped by source: parse each request once
            cases_of, cases, parse_error = source, {}, None
            try:
                # Unchecked, as "Download CNF" lists them (#260): a check would parse every pasted formula
                # up front, without a stop check. build_case checks the one case it builds.
                cases = {case.index: case for case in parse_cases(source.request, validate=False)}
            except Exception as exc:  # noqa: BLE001 - a request that does not read any more fails each of its cases
                parse_error = _error_text(exc)
        error = rebuilt = None
        try:
            if old_rule:
                error = OLD_REPEAT_RULE
            elif (own := case_from_row(row)) is None and parse_error is not None:
                error = parse_error
            elif (case := own or cases.get(row["case_index"])) is None:
                error = f"the request has no case {row['case_index'] + 1}"
            else:
                clauses = build_case(case)
                rebuilt = _canonical_sha256(clauses)
        except Exception as exc:  # noqa: BLE001 - one bad case must not stop the export
            error = _error_text(exc)
        if error is None and rebuilt is not None and set(stored) == {rebuilt}:
            if rebuilt not in written:
                written.add(rebuilt)
                # Two passes (hash, then write) so a case that does not match leaves no file in the zip.
                with archive.open(f"cnf/{rebuilt}.cnf", "w", force_zip64=True) as entry:
                    for data in _canonical_chunks(clauses):
                        entry.write(data)
        else:
            mismatches.append(
                {
                    "benchmark": source.label,
                    "benchmark_id": source.id,
                    "case": row["case_index"] + 1,
                    "stored_sha256": sorted({sha for sha in stored if sha}),
                    "rebuilt_sha256": rebuilt,
                    "error": error,
                }
            )
        clauses = []  # the next case is built with no earlier formula alive
        if progress is not None:
            progress(done, len(jobs))
    return mismatches


def _utf8(text: str) -> bytes:
    """UTF-8 with a lone surrogate, which an old job's formula can hold (#729), as \\ud800: in JSON, its escape."""

    return text.encode("utf-8", "backslashreplace")


def _write_text(archive: zipfile.ZipFile, name: str, write: Callable[[TextIO], None]) -> None:
    # The size of an entry is not known before it is written; without zip64 one over 2 GiB fails at close.
    with archive.open(name, "w", force_zip64=True) as entry, io.TextIOWrapper(
        entry, encoding="utf-8", errors="backslashreplace", newline=""
    ) as out:
        write(out)


def write_export_zip(
    path: str | Path,
    sources: Sequence[ExportSource],
    features: FeatureTable,
    files: Iterable[str],
    *,
    commit: str,
    fingerprint: str,
    exported_at: str | None = None,
    interpreters: Mapping[int, str] | None = None,
    build_case: Callable[[BenchmarkCase], list[list[int]]] | None = None,
    token: RunToken | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> dict[str, Any] | None:
    """
    Write the extended export of `sources` to the zip at `path`, one entry at a time, and return its manifest.

    `files` are the dialog's choices ("instances", "dictionary", "cnf"); runs.csv and manifest.json are
    always written. With "cnf", each case is rebuilt from its benchmark's request, and its hash is compared
    with the hashes of its rows: when they agree the case's file `cnf/<sha256>.cnf` is added (one file per
    distinct hash), otherwise no file is added, the runs of the case get `cnf_match` false and the case is
    listed in the manifest. A case that fails to encode counts as a mismatch, with its error.
    A case with a row made under the old repeat rule (ADR 0019) is a mismatch too: it is not rebuilt. Without
    "cnf" nothing is rebuilt and `cnf_match` stays empty.

    The CNF files come first because runs.csv carries `cnf_match`. `fingerprint` is the SHA-256 of the
    snapshot, taken by the caller. `progress(done, total)` is called after each case of the CNF check, so
    only with "cnf"; the CSV files and the rest take little time next to it. `interpreters` gives, by
    source id, the interpreter that each benchmark ran on: the manifest names it beside the benchmark, and
    also at the top when all are the same. When `token` asks to
    stop, the partial zip is deleted and the result is None; a failed write deletes it and raises.
    """

    choices = set(files)
    interpreters = interpreters or {}
    shared = set(interpreters.values())
    path = Path(path)
    archive_files = [file for file in EXPORT_FILES if file.choice is None or file.choice in choices]
    try:
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
            mismatches: list[dict[str, Any]] = []
            if "cnf" in choices:
                mismatches = _write_cnf_files(archive, sources, build_case or _default_build, token, progress)
            _check_stop(token)
            failed = {(entry["benchmark_id"], entry["case"] - 1) for entry in mismatches}

            def export_rows() -> Iterator[dict[str, Any]]:
                for source in sources:
                    for row in source.rows:
                        match = None if "cnf" not in choices else (source.id, row["case_index"]) not in failed
                        yield {
                            **row,
                            "benchmark_label": source.label,
                            "environment": source.environment,
                            "cnf_features_version": source.cnf_features_version,
                            "cnf_match": match,
                        }

            _write_text(archive, "runs.csv", lambda out: write_runs_csv(out, export_rows(), features))
            if "instances" in choices:
                _check_stop(token)
                _write_text(archive, "instances.csv", lambda out: write_instances_csv(out, export_rows(), features))
            if "dictionary" in choices:
                _check_stop(token)
                all_rows = [row for source in sources for row in source.rows]
                archive.writestr("dictionary.json", dictionary_json(rows=all_rows))
                archive.writestr("README.md", readme_text(rows=all_rows))
            _check_stop(token)
            manifest = {
                "format_version": EXPORT_FORMAT_VERSION,
                "exported_at": exported_at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "wizsat_commit": commit,
                "fingerprint": fingerprint,
                "files": [file.name for file in archive_files],
                **({"interpreter": next(iter(shared))} if len(shared) == 1 else {}),
                "benchmarks": [
                    {
                        "label": source.label,
                        "id": source.id,
                        "cnf_features_version": source.cnf_features_version,
                        **({"interpreter": interpreters[source.id]} if source.id in interpreters else {}),
                        "request": source.request,
                    }
                    for source in sources
                ],
                "runs": [
                    {
                        "benchmark": source.label,
                        "benchmark_id": source.id,
                        "row": row.get("index"),
                        "cnf_sha256": row.get("cnf_sha256"),
                    }
                    for source in sources
                    for row in source.rows
                ],
                "mismatched_cases": mismatches,
            }
            archive.writestr("manifest.json", _utf8(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"))
        return manifest
    except _Stopped:
        path.unlink(missing_ok=True)
        return None
    except BaseException:
        path.unlink(missing_ok=True)
        raise


# ---------------------------------------------------------------------------
# The size estimate (plan benchmark-export, MUST 2 and SHOULD)
# ---------------------------------------------------------------------------

_SAMPLE_ROWS = 200  # rows written through the real writer to measure the mean size of a CSV line


def _sample(items: Sequence[Any]) -> Sequence[Any]:
    """At most _SAMPLE_ROWS items from the whole list, in their order; the same list gives the same sample."""

    if len(items) <= _SAMPLE_ROWS:
        return items
    # Random positions, not a fixed stride: a stride that is a multiple of the solver count samples one solver only.
    return [items[index] for index in sorted(random.Random(0).sample(range(len(items)), _SAMPLE_ROWS))]


def _csv_size(
    write: Callable[[TextIO, Sequence[dict[str, Any]]], None], sample: Sequence[dict[str, Any]], names: Iterable[str], count: int
) -> int:
    """Size in bytes of a CSV file of `count` rows, from the header and the mean line of a sample of them.

    `names` are the parameters of all the rows, not only of the sample.
    """

    if not count:
        return 0
    # Every parameter of every row, on each sampled line: the real file has a column for a parameter
    # that only a few rows have, and an empty cell for it on all the other lines.
    out = io.StringIO(newline="")
    write(out, [{**row, "params": {name: row.get("params", {}).get(name, "") for name in names}} for row in sample])
    text = out.getvalue()
    header = len(_utf8(text.split("\n", 1)[0])) + 1
    return header + round((len(_utf8(text)) - header) / len(sample) * count)


def _snapshot_size(kind: str, **fields: Any) -> int:
    return len(_snapshot_line({"type": kind, **fields}).encode("ascii"))


def _digits_up_to(top: int) -> int:
    """How many digits the numbers 1..top have together."""

    total, low, width = 0, 1, 1
    while low <= top:
        total += (min(top, low * 10 - 1) - low + 1) * width
        low, width = low * 10, width + 1
    return total


def _cnf_size(entry: dict[str, Any]) -> int | None:
    """
    Size of the canonical DIMACS file of a formula, from its features table entry; None without usable numbers.

    A literal takes its variable's digits, a space and, when negative, a minus sign. Variables are
    taken as spread over 1..largest variable. Each clause adds "0\n", and the header "p cnf V C\n".
    """

    counts: Iterator[Any] = (entry.get(key) for key in ("cnf_max_variable", "cnf_clauses", "cnf_literals", "cnf_positive_share"))
    top, clauses, literals, positive = counts
    if entry.get("error") is not None or not all(isinstance(n, (int, float)) for n in (top, clauses, literals)):
        return None
    negative = 0.5 if positive is None else 1 - positive
    digits = _digits_up_to(top) / top if top else 0
    return round(len(f"p cnf {top} {clauses}\n") + literals * (digits + 1 + negative) + clauses * 2)


def estimate_export(
    sources: Sequence[dict[str, Any]],
    load_rows: Callable[[int], Iterable[dict[str, Any]]],
    load_row: Callable[[int, int], dict[str, Any]],
    load_entry: Callable[[str, int | None], dict[str, Any] | None],
    files: Iterable[str],
) -> dict[str, Any]:
    """
    The size of each file of an extended export and of its snapshot, without rebuilding a case.

    Each source is {label, id, request, cnf_features_version, environment}, as write_snapshot takes it.
    `load_rows(id)` gives a benchmark's stored rows and `load_row(id, index)` one of them. The rows are
    gone through one by one and not kept, so `load_rows` should be an iterator that reads them in batches:
    all the rows of a very large benchmark in memory hold up the server (#629).

    `load_entry(sha256, version)` gives the features table entry of a formula at a benchmark's
    `cnf_features_version`, or None, as write_snapshot reads it; with version None, the newest entry. Each file's `bytes` is its
    size before the zip compresses it, given also for a file that `files` (the dialog's choices) leaves
    out; `included` says whether the zip has it, and `total_bytes` adds the included ones. The CSV files
    and the manifest are measured on a sample of their lines, the dictionary is made as the export makes
    it, and each CNF file is computed from its entry's counts. Each source's `request` is counted as given:
    pass the full request, with the texts of pasted formulas, as the snapshot and the manifest hold it.
    `unknown_formulas` counts the formulas with no usable entry at any of their versions: they add
    nothing to the CNF files.
    """

    choices = set(files)
    source_of = {source["id"]: source for source in sources}
    # (source id, row index) of each row, and of the rows write_instances_csv keeps. The sample is chosen
    # after the read, because the number of instances is not known before it, and only then read again.
    places: list[tuple[int, int]] = []
    first_of_pair: dict[tuple[Any, ...], tuple[int, int]] = {}
    names: dict[str, None] = {}  # the parameters of all the rows, in first-seen order
    instance_names: dict[str, None] = {}  # those of the rows in first_of_pair
    # One CNF file per hash, whatever its versions: any version with usable counts sizes it. Without
    # one at the benchmarks' versions, the newest entry (version None) does.
    cnf_sizes: dict[str, int | None] = {}
    # The hashes with a file: the zip does not rebuild a case made under the old repeat rule (ADR 0019).
    rebuilt: set[str] = set()
    snapshot = 0
    for source in sources:
        snapshot += _snapshot_size("benchmark", **source)
        version = source["cnf_features_version"]
        for row in load_rows(source["id"]):
            sha256 = row.get("cnf_sha256")
            if sha256 and not made_under_old_repeat_rule(row):
                rebuilt.add(sha256)
            params = dict.fromkeys(row.get("params", {}))
            place = (source["id"], row["index"])
            places.append(place)
            names.update(params)
            key = (sha256, version) if sha256 else (None, version, source["label"], row["case_index"])
            if key in first_of_pair:
                continue
            first_of_pair[key] = place
            instance_names.update(params)
            if sha256:
                entry = load_entry(sha256, version)
                snapshot += _snapshot_size("features", cnf_sha256=sha256, cnf_features_version=version, entry=entry)
                if cnf_sizes.get(sha256) is None:
                    cnf_sizes[sha256] = None if entry is None else _cnf_size(entry)
    for sha256, size in cnf_sizes.items():
        if size is None:
            newest = load_entry(sha256, None)
            cnf_sizes[sha256] = None if newest is None else _cnf_size(newest)

    def csv_size(write: Callable[..., None], sample: list[tuple[int, dict[str, Any]]], param_names: Iterable[str], count: int) -> int:
        rows = []
        features = {}
        for source_id, row in sample:
            source = source_of[source_id]
            version = source["cnf_features_version"]
            rows.append({**row, "benchmark_label": source["label"], "environment": source["environment"], "cnf_features_version": version})
            sha256 = row.get("cnf_sha256")
            if sha256 and version is not None and (sha256, version) not in features:
                entry = load_entry(sha256, version)
                if entry is not None:
                    features[(sha256, version)] = entry
        return _csv_size(lambda out, part: write(out, part, features), rows, param_names, count)

    def read(sampled: Sequence[tuple[int, int]]) -> list[tuple[int, dict[str, Any]]]:
        return [(source_id, load_row(source_id, index)) for source_id, index in sampled]

    sample = read(_sample(places))
    dictionary_rows = [{"params": names}]  # the dictionary reads only the parameter names of the rows
    sizes = {
        "runs.csv": csv_size(write_runs_csv, sample, names, len(places)),
        "instances.csv": csv_size(
            write_instances_csv, read(_sample(list(first_of_pair.values()))), instance_names, len(first_of_pair)
        ),
        "cnf/<cnf_sha256>.cnf": sum(cnf_sizes[sha256] or 0 for sha256 in rebuilt),
        "dictionary.json": len(dictionary_json(rows=dictionary_rows).encode("utf-8")),
        "README.md": len(readme_text(rows=dictionary_rows).encode("utf-8")),
    }

    def pretty(value: Any) -> int:
        return len(_utf8(json.dumps(value, indent=2, ensure_ascii=False) + "\n"))

    shell = {
        "format_version": EXPORT_FORMAT_VERSION,
        "exported_at": "0000-00-00T00:00:00+00:00",
        "wizsat_commit": "0" * 40,
        "fingerprint": "0" * 64,
        "files": [file.name for file in EXPORT_FILES],
        # "python" stands for either interpreter: the two names differ by two bytes.
        "benchmarks": [
            {**{key: source[key] for key in ("label", "id", "cnf_features_version", "request")}, "interpreter": "python"}
            for source in sources
        ],
        "runs": [],
        "mismatched_cases": [],
    }
    # One run entry costs what adding it to the list costs; the mean over a sample covers hash and label lengths.
    runs = [
        {"benchmark": source_of[source_id]["label"], "benchmark_id": source_id, "row": row["index"], "cnf_sha256": row.get("cnf_sha256")}
        for source_id, row in sample
    ]
    per_run = (sum(pretty({**shell, "runs": [run]}) - pretty(shell) for run in runs) / len(runs)) if runs else 0
    sizes["manifest.json"] = pretty(shell) + round(per_run * len(places))

    listed = []
    for file in EXPORT_FILES:
        name = file.name
        listed.append({**file.to_dict(), "bytes": sizes[name], "included": file.choice is None or file.choice in choices})
    if sample:
        snapshot += round(sum(_snapshot_size("row", benchmark=0, row=row) for _, row in sample) / len(sample) * len(places))
    return {
        "files": listed,
        "total_bytes": sum(file["bytes"] for file in listed if file["included"]),
        "snapshot_bytes": snapshot,
        "runs": len(places),
        "formulas": len(cnf_sizes),
        "unknown_formulas": sum(cnf_sizes[sha256] is None for sha256 in rebuilt),
    }


# ---------------------------------------------------------------------------
# The export job's request and snapshot (plan benchmark-export, MUST 12; ADR 0010)
# ---------------------------------------------------------------------------

# In the export job's folder. The snapshot is written by the server when the job is created and
# deleted by the job when it ends; the zip is written under PARTIAL_ZIP and renamed to ZIP_FILE once
# complete, so a half-written zip is never served.
SNAPSHOT_FILE = "snapshot.jsonl"
ZIP_FILE = "export.zip"
PARTIAL_ZIP = "export.zip.part"
EXPORT_CHOICES = tuple(dict.fromkeys(file.choice for file in EXPORT_FILES if file.choice))


def parse_export_request(raw: dict[str, Any]) -> dict[str, Any]:
    """
    Check an export request and return it normalized: {"jobs": [ids], "files": [choices]}.

    `jobs` keeps its order (the order of runs.csv) without repeats; `files` follows the order of
    EXPORT_FILES. runs.csv and manifest.json are always written, so they are not choices. Raises
    ParamError naming "jobs" or "files". Whether each job can be exported is the server's check.
    """

    jobs = raw.get("jobs")
    if not isinstance(jobs, list) or not jobs or not all(type(job) is int for job in jobs):
        raise ParamError({"jobs": "must be a non-empty list of benchmark job ids"})
    files = raw.get("files", [])
    if not isinstance(files, list) or any(choice not in EXPORT_CHOICES for choice in files):
        raise ParamError({"files": f"must be a list of: {', '.join(EXPORT_CHOICES)}"})
    return {"jobs": list(dict.fromkeys(jobs)), "files": [choice for choice in EXPORT_CHOICES if choice in files]}


def _snapshot_line(item: dict[str, Any]) -> str:
    # Sorted keys: the same data always gives the same bytes, so the same fingerprint. ASCII: a stored
    # request may hold a lone surrogate, which UTF-8 cannot encode (a formula from before A51, for example).
    return json.dumps(item, sort_keys=True, ensure_ascii=True, separators=(",", ":")) + "\n"


def write_snapshot(
    path: str | Path,
    sources: Iterable[dict[str, Any]],
    load_rows: Callable[[int], Iterable[dict[str, Any]]],
    load_entry: Callable[[str, int], dict[str, Any] | None],
) -> str:
    """
    Write the export job's snapshot and return its fingerprint, as read_snapshot gives it.

    JSON lines: one per source benchmark, one per stored row, then one per distinct hash.

    Each source is {label, id, request (with its formula texts), cnf_features_version, environment}.
    `load_rows(id)` gives a benchmark's stored rows. They are written one by one and not kept, so it should be an
    iterator that reads them in batches: a list of all of them took 88 MB for 20,000 runs (#710). `load_entry(sha256,
    version)` gives a features table entry, or None, which is written as a line with "entry": null.
    A failed write deletes the file and raises.
    """

    path = Path(path)
    pairs: dict[tuple[str, int], None] = {}  # the distinct (hash, version) pairs, in first-seen order
    hasher = hashlib.sha256()
    try:
        with open(path, "wb") as out:

            def write(item: dict[str, Any]) -> None:
                line = _snapshot_line(item).encode("ascii")
                hasher.update(line)
                out.write(line)

            for source in sources:
                write({"type": "benchmark", **source})
                version = source["cnf_features_version"]
                for row in load_rows(source["id"]):
                    write({"type": "row", "benchmark": source["id"], "row": row})
                    if row.get("cnf_sha256"):
                        pairs[(row["cnf_sha256"], version)] = None
            for sha256, version in pairs:
                write({"type": "features", "cnf_sha256": sha256, "cnf_features_version": version, "entry": load_entry(sha256, version)})
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return hasher.hexdigest()


def read_snapshot(path: str | Path) -> tuple[list[ExportSource], dict[tuple[str, int], dict[str, Any]], str]:
    """The sources, the features table entries by (hash, version), and the fingerprint (SHA-256 of the file's bytes)."""

    hasher = hashlib.sha256()
    sources: dict[int, ExportSource] = {}
    features: dict[tuple[str, int], dict[str, Any]] = {}
    with open(path, "rb") as handle:
        for raw in handle:
            hasher.update(raw)
            item = json.loads(raw)
            if item["type"] == "benchmark":
                sources[item["id"]] = ExportSource(
                    label=item["label"],
                    id=item["id"],
                    request=item["request"],
                    cnf_features_version=item["cnf_features_version"],
                    rows=[],
                    environment=item.get("environment"),
                )
            elif item["type"] == "row":
                sources[item["benchmark"]].rows.append(item["row"])
            elif item["entry"] is not None:
                features[(item["cnf_sha256"], item["cnf_features_version"])] = item["entry"]
    return list(sources.values()), features, hasher.hexdigest()
