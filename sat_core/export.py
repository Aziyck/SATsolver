"""
CSV export of benchmark rows.

One format for every problem: base columns, one column per parameter, the
statistics the catalog marks for the CSV (sat_core.solver_registry), the error
message and last the machine the run happened on.

The extended export (docs/plans/benchmark-export.md) adds `write_runs_csv`
(the same columns, then the CNF features of each row's formula) and
`write_instances_csv` (one row per formula). Both are pure: they read rows and
features table entries and write to a text stream.
"""

from __future__ import annotations

import csv
import io
import json
from typing import Any, Iterable, Mapping, TextIO

from sat_core.cnf_features import CNF_FEATURE_SPECS
from sat_core.models import ENCODING_FAILED, BenchmarkRow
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
    headers = [f"param_{name}" if name in reserved else name for name in param_names]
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
