"""
CSV export of benchmark rows.

One format for every problem: base columns, one column per parameter, the
statistics the catalog marks for the CSV (sat_core.solver_registry), the error
message and last the machine the run happened on.

The extended export (docs/plans/benchmark-export.md) adds `write_runs_csv`
(the same columns, then the CNF features of each row's formula) and
`write_instances_csv` (one row per formula). Both are pure: they read rows and
features table entries and write to a text stream.

The data dictionary (`dictionary`, `dictionary_json`, `readme_text`) describes
every column of those two files and every file of the zip. It is built from the
catalogues that own the columns, so a new statistic, parameter or feature shows
up in it without an edit here.
"""

from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import asdict, dataclass
from functools import lru_cache
from typing import Any, Iterable, Mapping, Sequence, TextIO

from problems import all_problems
from problems.base import ProblemSpec
from sat_core.cnf_features import CNF_FEATURE_SPECS, cnf_features
from sat_core.models import ENCODING_FAILED, STATUSES, BenchmarkRow, ProblemInstance
from sat_core.params import ParamField
from sat_core.solver_registry import STAT_SPECS


STAT_COLUMNS = tuple(spec.key for spec in STAT_SPECS if spec.csv)
BASE_COLUMNS = (
    "benchmark",
    "case",
    "problem",
    "case_label",
    "repeat",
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
# After "error", so no column that was there before moves. One set of cells per
# row, not header comments: the file stays a valid CSV, and benchmarks from
# different machines can share it (docs/plans/done/run-metadata.md).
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
    """One CSV format for every problem: base columns, one column per parameter, stats, machine.

    `benchmark_label` (the job label, J12) and `environment` (a job's
    run_environment()) apply to every row that does not carry its own
    "benchmark_label" or "environment" key; a combined export of several jobs
    sets them per row.
    """

    param_names, columns = csv_columns(rows)
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(columns)
    for row in rows:
        writer.writerow(_run_values(row, param_names, benchmark_label, environment))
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
# FORMAT_CHANGES. The manifest carries it as `format_version`.
EXPORT_FORMAT_VERSION = 1
FORMAT_CHANGES: tuple[tuple[int, str], ...] = (
    (1, "First version: runs.csv, instances.csv, manifest.json, dictionary.json, README.md and the cnf folder."),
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
        "which run used which formula, and the cases whose rebuilt formula did not match.",
        None,
        "always",
    ),
    ExportFile(
        "instances.csv",
        "One line per distinct formula: its hash, problem, parameters and CNF features. No solver results.",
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
        "One DIMACS file per distinct formula, named by its hash; the runs of one formula share one file.",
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
    Column("solver", "text", "", _RUN, "Solver key, such as cdcl or walksat."),
    Column("solver_label", "text", "", _RUN, "Label of the solver entry in this benchmark, such as CDCL (VSIDS); it names the solver options."),
    Column("status", "text", "", _RUN, "Outcome of the run: " + ", ".join(STATUSES) + ". UNKNOWN is never UNSAT."),
    Column("expected", "text", "", _RUN, "SAT or UNSAT when the case is satisfiable or not by construction; empty when unknown."),
    Column("verified", "boolean", "", _RUN, "True when a SAT answer passed the checks of the model and of the problem; empty for other statuses."),
    Column("elapsed", "number", "s", _RUN, "Time the solver ran, in seconds."),
    Column("size_variables", "integer", "variables", _SIZE, "The size the limit rules compare with their threshold."),
    Column("timeout", "number", "s", _LIMITS, "The time limit that applied to this run; empty when there was none."),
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
    Column("cnf_match", "boolean", "", _BOOKKEEPING, "Whether the formula rebuilt for the export has the hash of the run; empty when no CNF files were asked for."),
)

_PARAMETER_TYPES = {"int": "integer", "seed": "integer", "float": "number", "bool": "boolean"}
# How a parameter whose cell is not a plain number or word is written (see _csv_value and display_params).
_PARAMETER_NOTES = {
    "edges": "Written as a JSON list of edges.",
    "sudoku_grid": "Written as a JSON list of rows.",
    "cnf": "The name of the formula, or its size in characters when it has no name.",
}


@lru_cache(maxsize=1)
def _feature_types() -> dict[str, str]:
    """The type of each feature column, read from the values the catalogue computes for a sample formula.

    The catalogue gives a unit but no type, and a unit does not tell a count from a mean. The type of a
    field does not depend on the formula, and the sample is chosen so that no field is empty (a
    random 3-SAT problem type has a threshold ratio, and the formula has no conflict). A field that is
    empty for the sample has no type to read, so it raises: extend the sample.
    """

    sample = ProblemInstance(
        name="sample", problem_type="random_3sat", clauses=[[1, 2, 3], [-1, 2], [-2, -3, 1], [3, -1, 2]]
    )
    values = cnf_features(sample)
    types = {}
    for key in FEATURE_KEYS:
        value = values[key]
        if value is None:
            raise ValueError(f"The sample formula gives no value for {key}, so its type is unknown")
        if isinstance(value, bool):
            types[key] = "boolean"
        elif isinstance(value, int):
            types[key] = "integer"
        elif isinstance(value, float):
            types[key] = "number"
        else:
            types[key] = "text"
    return types


def _feature_columns() -> list[Column]:
    types = _feature_types()
    return [Column(spec.key, types[spec.key], spec.unit, spec.group, spec.meaning) for spec in CNF_FEATURE_SPECS]


def _statistic_columns() -> list[Column]:
    # Counts are integers; the memory columns are the ones with a unit.
    return [
        Column(spec.key, "number" if spec.unit else "integer", spec.unit, _STATS, spec.help)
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
