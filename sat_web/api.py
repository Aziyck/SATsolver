"""
FastAPI application: REST endpoints, the WebSocket event stream and the
static frontend.

All endpoints live under /api. Validation errors come back as HTTP 422 with
{"message": ..., "errors": {field: message}} so the UI can show them next to
the right input. See docs/guide/api.md for the full reference.
"""

from __future__ import annotations

import asyncio
import errno
import json
import logging
import logging.handlers
import queue
import sqlite3
import sys
import threading
from collections import OrderedDict
from contextlib import asynccontextmanager, contextmanager
from dataclasses import asdict, dataclass, replace
from dataclasses import field as dataclass_field
from pathlib import Path
from typing import Any, Callable, Collection, Iterable, Iterator, Literal, Sequence
from urllib.parse import urlsplit

from anyio import create_task_group
from anyio.abc import TaskGroup
from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from problems import all_problems, get_problem, release_parse_cache
from problems.base import MAX_CLAUSES
from sat_core.benchmark import BENCHMARK_REQUEST_KEYS, DEFAULT_TIMEOUT, default_title, LIMIT_RULE_KEYS, SOLVER_ENTRY_KEYS, DPLL_FALLBACK_RULE, MAX_BENCHMARK_RUNS, case_from_row, max_workers, parse_cases, parse_request
from sat_core.cnf_features import CNF_FEATURE_SPECS
from sat_core.dimacs import clauses_to_dimacs, app_header_comment
from sat_core.environment import VERSION, find_pypy
from sat_core.export import EXPORT_FORMAT_VERSION, ZIP_FILE, parse_export_request
from sat_core.jobs import DEFAULT_SOLVE_TIMEOUT, error_text, instance_summary, recorded_interpreter, lookup_problem, parse_encode_request, parse_solve_request, visible_params
from sat_core.models import OLD_REPEAT_RULE, made_under_old_repeat_rule
from sat_core.params import ParamError, ParamField, refuse_broken_character
from sat_core.presets import all_presets
from sat_core.runtime import CancellationError, RunToken
from sat_core.solver_registry import LOG_LEVELS, SIMPLIFY_VALUES_FIELD, STAT_SPECS, all_solvers, get_solver, simplified_text, simplify_formula, simplify_switches
from sat_web.config import Settings
from sat_web.data_lock import DataFolderBusy, holding
from sat_web.export_snapshot import export_estimate
from sat_web.formula_files import MissingFormula, with_case_text, with_file_marks
from sat_web.job import Job
from sat_web.lifecycle import FINISHED
from sat_web.manager import JobManager, disk_full
from sat_web.store import Store

log = logging.getLogger(__name__)

# The CNF line index keeps the offsets of this many files: a few viewers open at once (#104).
CNF_INDEX_FILES = 4


# The files of a job's folder that can be downloaded, and their media types. export.zip exists only
# once complete: the export job writes it under another name and renames it at the end.
DOWNLOADABLE_FILES = {"instance.cnf": "text/plain", "model.txt": "text/plain", ZIP_FILE: "application/zip"}


# The formulas of a job that can be read, by the `version` of a request.
CNF_FILES = {"original": "instance.cnf", "simplified": "instance.simplified.cnf"}
FormulaVersion = Literal["original", "simplified"]


# The longest tag of a benchmark (plan tagged-benchmarks, requirement 1).
MAX_TAG_LENGTH = 60


class ApiJSONResponse(JSONResponse):
    """A reply that may hold a lone surrogate, for example from a job stored before submit refused them (#729).

    UTF-8 cannot encode one, so such a reply is sent with JSON's own escapes. NaN and infinity are null.
    """

    def render(self, content: Any) -> bytes:
        try:
            return super().render(content)
        except ValueError:  # UnicodeEncodeError is one; NaN raises a plain one
            return json.dumps(json.loads(json.dumps(content), parse_constant=lambda _word: None)).encode()


class JobBody(BaseModel):
    kind: Literal["solve", "generate", "benchmark", "export"]
    request: dict[str, Any] = Field(default_factory=dict)
    title: str | None = None
    tag: str | None = None  # benchmarks only


class TagBody(BaseModel):
    tag: str | None  # no default: a body without it must not remove the tag


class GroupBenchmark(BaseModel):
    title: str | None = None
    request: dict[str, Any]


class GroupBody(BaseModel):
    tag: str
    interpreter: str  # for every benchmark, in place of the one in its request
    workers: int | None  # the same; null: as in each request
    benchmarks: list[GroupBenchmark]


class GroupTagBody(BaseModel):
    tag: str


class ParamsBody(BaseModel):
    params: dict[str, Any] = Field(default_factory=dict)


class PlanBody(BaseModel):
    request: dict[str, Any] = Field(default_factory=dict)


class ExportEstimateBody(BaseModel):
    jobs: Any = None  # checked by parse_export_request, so a bad value is a 422 naming the field
    files: Any = Field(default_factory=list)


class ClearBody(BaseModel):
    kinds: list[str] | None = None
    ids: list[int] | None = None  # only these jobs (the ones the Jobs list shows); None: every finished job


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _current_options(solver: Any, options: Any) -> Any:
    try:
        names = {field.name for field in get_solver(solver or "cdcl").fields}
    except ValueError:
        return options  # validate_job reports the unknown solver
    if not isinstance(options, dict):
        return options
    return {name: value for name, value in options.items() if name in names}


@dataclass
class CleanedRequest:
    """A benchmark request without the settings this app does not know, and what was dropped."""

    request: dict[str, Any]
    dropped: list[str] = dataclass_field(default_factory=list)  # paths, such as "solvers.1.options.noise"
    blocked: str | None = None  # why the request cannot run here; request is then the one given


def _known_keys(part: dict[str, Any], known: Collection[str], prefix: str, dropped: list[str]) -> dict[str, Any]:
    """The keys of one part of a request that are in `known`; each other key's path goes into `dropped`."""

    dropped.extend(f"{prefix}.{key}" if prefix else key for key in part if key not in known)
    return {key: value for key, value in part.items() if key in known}


def _known_choices(fields: Iterable[ParamField], values: dict[str, Any], prefix: str, dropped: list[str]) -> dict[str, Any]:
    """`values` with each choice value its field no longer offers removed; an empty choice falls back to the default.

    A removed choice value would block a whole old benchmark, though the user can pick another in a second (#483).
    Each one goes into `dropped` as "<path>=<old values>". Other wrong values are left for validation to report.
    """

    cleaned = dict(values)
    for spec_field in fields:
        value = values.get(spec_field.name)
        if spec_field.kind != "choice" or spec_field.name not in values or value is None:
            continue
        # The shapes the parser reads: one value, a list, or "a,b" text for a sweepable field (sweep_candidates).
        if isinstance(value, list):
            items = value
        elif isinstance(value, str) and spec_field.sweepable and "," in value:
            items = [item.strip() for item in value.split(",") if item.strip()]
        else:
            items = [value]
        allowed = spec_field.choice_values()
        # Only a value that was a choice once, a word, can be a removed one: a blank, a number or an object stays
        # a mistake that validation reports.
        if not all(isinstance(item, str) and item.strip() for item in items):
            continue
        unknown = [item for item in items if item not in allowed]
        if not unknown:
            continue
        kept = [item for item in items if item in allowed]
        path = f"{prefix}.{spec_field.name}" if prefix else spec_field.name
        dropped.append(f"{path}={','.join(unknown)}")
        if not kept:
            cleaned[spec_field.name] = spec_field.default
        else:
            cleaned[spec_field.name] = kept if isinstance(value, list) else ",".join(kept)
    return cleaned


def _without_unknown_settings(request: dict[str, Any], *, reset_choices: bool = False) -> CleanedRequest:
    """Drop unknown keys from every part of the request; block on an unknown solver or problem name.

    A part that is not the expected shape is kept as it is: validation then reports it.
    `reset_choices` also resets removed choice values (_known_choices). Only the import asks for it: its list
    and the builder show what was reset, and a Rerun that changed the search unseen would not be a rerun.
    """

    dropped: list[str] = []
    blocked: list[str] = []
    cleaned = _known_keys(request, BENCHMARK_REQUEST_KEYS, "", dropped)
    if reset_choices:
        cleaned = _known_choices((SIMPLIFY_VALUES_FIELD,), cleaned, "", dropped)

    problem_keys = cleaned.get("problems") or ([cleaned["problem"]] if cleaned.get("problem") else [])
    # None: the known fields cannot be told, so the segments are left for validation to judge.
    field_names: set[str] | None = set() if isinstance(problem_keys, list) and problem_keys else None
    problem_fields: dict[str, ParamField] = {}
    for key in problem_keys if isinstance(problem_keys, list) else []:
        try:
            problem_fields.update((spec_field.name, spec_field) for spec_field in get_problem(key).fields)
            field_names = set(problem_fields)
        except (ValueError, TypeError):
            blocked.append(f"Unknown problem: {key}")
            field_names = None
            break
    # The parser's choice: "params" stands in for the grids only when "segments" is missing or null.
    segment_key = "segments" if cleaned.get("segments") is not None else "params"
    if field_names is not None and isinstance(cleaned.get(segment_key), (list, dict)):
        def keep_known(segment: Any, prefix: str) -> Any:
            if not isinstance(segment, dict):
                return segment
            dropped.extend(f"{prefix}.{name}" for name in segment if name not in field_names)
            known = {name: value for name, value in segment.items() if name in field_names}
            return _known_choices(problem_fields.values(), known, prefix, dropped) if reset_choices else known

        raw = cleaned[segment_key]
        cleaned[segment_key] = (
            [keep_known(segment, f"segments.{index}") for index, segment in enumerate(raw)]
            if isinstance(raw, list) else keep_known(raw, "params")
        )

    if isinstance(cleaned.get("solvers"), list):
        solvers = []
        for index, entry in enumerate(cleaned["solvers"]):
            name = entry.get("solver") if isinstance(entry, dict) else entry
            try:
                spec = get_solver(name) if isinstance(name, str) else None
            except ValueError:
                blocked.append(f"Unknown solver: {name}")
                spec = None
            if isinstance(entry, dict):
                entry = _known_keys(entry, SOLVER_ENTRY_KEYS, f"solvers.{index}", dropped)
            if spec is not None and isinstance(entry, dict) and isinstance(entry.get("options"), dict):
                names = {spec_field.name for spec_field in spec.fields}
                if cleaned.get("simplify") is not None:
                    names -= simplify_switches("off").keys()  # the field sets them, for every entry
                dropped.extend(f"solvers.{index}.options.{option}" for option in entry["options"] if option not in names)
                options = {option: value for option, value in entry["options"].items() if option in names}
                if reset_choices:
                    options = _known_choices(spec.fields, options, f"solvers.{index}.options", dropped)
                entry = {**entry, "options": options}
            solvers.append(entry)
        cleaned["solvers"] = solvers
    if isinstance(cleaned.get("rules"), list):
        cleaned["rules"] = [
            _known_keys(rule, LIMIT_RULE_KEYS, f"rules.{index}", dropped) if isinstance(rule, dict) else rule
            for index, rule in enumerate(cleaned["rules"])
        ]
    return CleanedRequest(cleaned, dropped, "; ".join(blocked) or None)


def clean_benchmark_request(request: Any, *, pypy_available: bool) -> CleanedRequest:
    """
    The one rule for a benchmark request saved or written elsewhere: unknown settings are dropped.

    A manifest import (plan benchmark-import-manifest) uses it, so an old export
    from before an option was removed (ProbSAT's noise, audit A3) still runs.
    Rerun drops unknown settings the same way (without_removed_options).
    Only here, a missing PyPy becomes Python and `workers` above the CPU cores is
    lowered to them; both are named in `dropped`.
    A request is blocked when it names a solver or a problem this app does
    not have, or is still invalid after the cleaning: then `blocked` holds the
    message the builder shows for that request (validate_job's ParamError).
    A request that is not blocked comes back normalized, as validate_job writes it,
    so the builder reads one shape and no shorthand (#479). Its seed and solver
    labels stay as the file gives them (absent: a None seed, no label): the parser
    would pick a random seed and labels nobody chose.
    New requests sent to POST /api/jobs are not cleaned: a mistyped option there
    is still an error.
    """

    if not isinstance(request, dict):
        return CleanedRequest(request, [], "the benchmark request must be an object")
    result = _without_unknown_settings(request, reset_choices=True)
    if result.request.get("interpreter") == "pypy" and not pypy_available:
        # A colleague without PyPy still gets the benchmark; only the speed differs (#477).
        result.request = {**result.request, "interpreter": "python"}
        result.dropped.append("interpreter=pypy")
    # More cores on the machine that wrote the file must not block it (#843). Rerun does not come this way.
    workers = result.request.get("workers", 1)
    try:
        too_many = int(workers) > max_workers()
    except (TypeError, ValueError, OverflowError):
        too_many = False  # validate_job refuses it
    if too_many:
        result.request = {**result.request, "workers": max_workers()}
        result.dropped.append(f"workers={workers}")
    if result.blocked is None:
        try:
            normalized, _ = validate_job("benchmark", result.request, None, pypy_available)
            # A label the parser made ("CDCL (branching=MOMS)") would outlive an edit of the options in the builder.
            # A label that is not text is left out: the builder trims it as a string (#492).
            solvers = [
                {**{key: value for key, value in entry.items() if key != "label"},
                 **({"label": given["label"]} if isinstance(given, dict) and isinstance(given.get("label"), str) else {})}
                for entry, given in zip(normalized["solvers"], result.request["solvers"])
            ]
            result.request = {**normalized, "solvers": solvers, "seed": result.request.get("seed")}
        except ParamError as exc:
            result.blocked = str(exc)
    if result.blocked is not None:
        result.request = request
    return result


class ManifestError(ValueError):
    """A file that is not a manifest this app can read; the message is shown to the user as it is."""


def _text_or_none(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def read_manifest(manifest: Any, *, pypy_available: bool) -> dict[str, Any]:
    """
    The benchmarks of an export manifest, each cleaned and checked, for the import list.

    Raises ManifestError with one message when the file is not a manifest this
    app can read. Each benchmark gets its label, its cleaned request carrying
    `imported_from`, the dropped settings, and a blocking message or None;
    a blocked one keeps the request as given. A request that names no interpreter
    gets the one beside its benchmark, else the file's own key. The file has one
    `interpreter`: its own key; else the one its open benchmarks share; else
    Python. The file's `dropped` lists a
    key that is no interpreter, and PyPy when the server has none. Keys of the manifest
    other than format_version, exported_at, fingerprint, interpreter and the
    benchmarks' label, id, interpreter and request are ignored, so a hand-written manifest
    needs only the first and the last.
    """

    if not isinstance(manifest, dict):
        raise ManifestError("This file is not a WizSAT manifest: it must be a JSON object.")
    version = manifest.get("format_version")
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise ManifestError(f"This file has no valid format_version (found {version!r}): it is not a WizSAT manifest.")
    if version > EXPORT_FORMAT_VERSION:
        raise ManifestError(f"This file was made by a newer WizSAT (format {version}). Update WizSAT to load it.")
    if not isinstance(manifest.get("benchmarks"), list):
        raise ManifestError("This file is not a WizSAT manifest: it has no benchmarks list.")

    dropped: list[str] = []
    interpreter = manifest.get("interpreter")
    if interpreter not in (None, "python", "pypy"):
        dropped.append(f"interpreter={interpreter}")
        interpreter = None

    benchmarks: list[dict[str, Any]] = []
    used: set[str | None] = set()  # the interpreters of the open benchmarks
    for index, item in enumerate(manifest["benchmarks"]):
        item = item if isinstance(item, dict) else {}
        label = item.get("label") if isinstance(item.get("label"), str) and item["label"].strip() else f"Benchmark {index + 1}"
        request = item.get("request")
        if not isinstance(request, dict):
            benchmarks.append({"label": label, "request": request, "dropped": [], "blocked": "This benchmark has no request."})
            continue
        # An earlier import's origin is replaced, never nested (MUST 10), so it is not a dropped setting.
        given = {key: value for key, value in request.items() if key != "imported_from"}
        # A request from before the field ran on what its entry names (#814), else on what the file names (#809).
        own = item.get("interpreter")
        recorded = own if own in ("python", "pypy") else interpreter
        if recorded is not None:
            given.setdefault("interpreter", recorded)
        result = clean_benchmark_request(given, pypy_available=pypy_available)
        cleaned = result.request
        if own not in (None, "python", "pypy") and "interpreter" not in request:
            result.dropped.append(f"interpreter={own}")
        if result.blocked is None:
            # From `given`: the cleaning already replaced a missing PyPy.
            used.add(recorded_interpreter("benchmark", given, None))
            job_id = item.get("id")
            cleaned = {**cleaned, "imported_from": {
                "label": label,
                "id": job_id if isinstance(job_id, int) and not isinstance(job_id, bool) else None,
                "exported_at": _text_or_none(manifest.get("exported_at")),
                "fingerprint": _text_or_none(manifest.get("fingerprint")),
                "dropped": result.dropped,
            }}
        else:
            cleaned = request
        benchmarks.append({"label": label, "request": cleaned, "dropped": result.dropped, "blocked": result.blocked})
    if interpreter is None:
        interpreter = used.pop() if len(used) == 1 else "python"
    if interpreter == "pypy" and not pypy_available:
        interpreter = "python"
        dropped.append("interpreter=pypy")
    return {"format_version": version, "interpreter": interpreter, "dropped": dropped, "benchmarks": benchmarks}


def without_removed_options(kind: str, request: dict[str, Any]) -> dict[str, Any]:
    """
    A saved request with the settings that no longer exist dropped.

    Jobs saved before a solver lost an option (ProbSAT's noise and
    adaptive_noise) would otherwise fail validation on Rerun. A benchmark
    gets the import's rule for unknown settings, which also drops unknown
    segment fields and top-level keys. New requests are not
    cleaned: a mistyped option there is still an error.
    """

    if kind == "solve" and "options" in request:
        return {**request, "options": _current_options(request.get("solver"), request["options"])}
    if kind == "benchmark":
        # An unknown name is left for validate_job, which refuses it with the same message.
        return _without_unknown_settings(request).request
    return request


def with_recorded_interpreter(job: Job, request: dict[str, Any]) -> dict[str, Any]:
    """A saved request that names no interpreter, with the one its job recorded.

    Jobs saved before INTERP-2 ran on PyPy whenever the server had
    WIZSAT_SOLVER_PYTHON set, and their requests do not say so. Rerun takes
    the interpreter from the job's environment record instead of defaulting
    to Python, so the new times compare with the old ones.
    """

    interpreter = recorded_interpreter(job.kind, request, job.environment)
    if interpreter is None or "interpreter" in request:
        return request
    return {**request, "interpreter": interpreter}


def parse_tag(tag: str | None) -> str | None:
    """The tag of a job request or a tag change, trimmed; None means no tag."""

    if tag is None:
        return None
    tag = tag.strip()
    # isprintable refuses a line break, a broken character, and an invisible one, which would make two tags look the same.
    if not 1 <= len(tag) <= MAX_TAG_LENGTH or not tag.isprintable():
        raise ParamError({"tag": f"must be one line of 1 to {MAX_TAG_LENGTH} visible characters"})
    return tag


def group_tag(tag: str) -> str:
    """The tag of a call for a tag group, where it is required."""

    parsed = parse_tag(tag)
    assert parsed is not None  # only a missing tag gives None
    return parsed


def validate_job(
    kind: str, request: dict[str, Any], title: str | None, pypy_available: bool = False
) -> tuple[dict[str, Any], str]:
    """Check a job request and return (normalized request, title).

    A solve or benchmark request that names "pypy" is refused here, with the
    other field errors, when the server found no PyPy (`pypy_available`, from
    the catalog): a job that could only fail never gets queued (INTERP-2).
    """

    refuse_broken_character("title", title or "")
    try:
        normalized, default_title = _validate_job(kind, request, title)
    finally:
        release_parse_cache()  # the worker parses the text for itself; the server keeps none (#505)
    if normalized.get("interpreter") == "pypy" and not pypy_available:
        raise ParamError({"interpreter": "PyPy was not found on this server: install it, then add its folder to PATH or set WIZSAT_SOLVER_PYTHON, and restart"})
    return normalized, default_title


def _validate_job(kind: str, request: dict[str, Any], title: str | None) -> tuple[dict[str, Any], str]:
    if kind == "generate":
        spec, params, normalized = parse_encode_request(request)
        return normalized, title or f"Encode {spec.title}: {spec.case_label(params)}".strip()
    if kind == "solve":
        normalized = parse_solve_request(request)
        spec = get_problem(normalized["problem"])
        label = spec.case_label(spec.parse(normalized["params"]))
        return normalized, title or f"{spec.title}: {label} ({get_solver(normalized['solver']).title})"
    if kind == "export":
        # Whether each job can be exported is checked by JobManager.submit, which reads the jobs.
        normalized = parse_export_request(request)
        return normalized, title or "Export " + " + ".join(f"J{job_id}" for job_id in normalized["jobs"])

    plan = parse_request(request)
    titles = [get_problem(key).title for key in plan.problems]
    return plan.normalized, title or plan.title or default_title(titles, len(plan.cases), len(plan.normalized["solvers"]))


class CnfLineIndex:
    """Byte offsets of line starts, for paging big CNF files; kept for the last CNF_INDEX_FILES files paged."""

    def __init__(self) -> None:
        # Oldest use first. A 2-million-line file costs about 77 MB of offsets (#104).
        self._cache: OrderedDict[str, tuple[float, list[int]]] = OrderedDict()
        # Requests page in the thread pool, so two threads can change the cache at once.
        self._lock = threading.Lock()

    def cached_paths(self) -> set[str]:
        with self._lock:
            return set(self._cache)

    def lines(self, path: Path, offset: int, limit: int) -> tuple[list[str], int]:
        stat = path.stat()
        key = str(path)
        with self._lock:
            cached = self._cache.get(key)
            if cached is not None:
                self._cache.move_to_end(key)
        if cached is None or cached[0] != stat.st_mtime:
            # Outside the lock: reading a big file must not hold up the pages of other files.
            offsets = [0]
            with path.open("rb") as handle:
                data = handle.read()
            position = data.find(b"\n")
            while position != -1:
                offsets.append(position + 1)
                position = data.find(b"\n", position + 1)
            if offsets[-1] >= len(data):
                offsets.pop()
            cached = (stat.st_mtime, offsets)
            with self._lock:
                self._cache[key] = cached
                self._cache.move_to_end(key)
                while len(self._cache) > CNF_INDEX_FILES:
                    self._cache.popitem(last=False)
        offsets = cached[1]
        total = len(offsets)
        if offset >= total:
            return [], total
        end = min(total, offset + limit)
        with path.open("rb") as handle:
            handle.seek(offsets[offset])
            size = (offsets[end] - offsets[offset]) if end < total else -1
            chunk = handle.read(size)
        return chunk.decode("utf-8", errors="replace").splitlines(), total


def header_host(header: str | None) -> str:
    """The name in a Host header, without the port: 'LOCALHOST:8000' -> 'localhost', '[::1]:8000' -> '[::1]'."""

    name = (header or "").strip().lower()
    if name.startswith("["):
        return name[: name.find("]") + 1]
    return name.partition(":")[0]


def origin_host(origin: str) -> str | None:
    """The host of an Origin header, written as a Host header would; None when it is not an http(s) origin."""

    try:
        parts = urlsplit(origin)
        host = parts.hostname
    except ValueError:
        return None
    # "null" (sandboxed frames, file:// pages) has no scheme.
    if parts.scheme not in ("http", "https") or not host:
        return None
    return f"[{host}]" if ":" in host else host


def write_failure(cause: BaseException | None, reply: str) -> HTTPException:
    """The reply to a write that failed: 507 when the disk is full, otherwise 500 (#799)."""

    full = disk_full(cause) or (isinstance(cause, OSError) and cause.errno in (errno.ENOSPC, errno.EDQUOT))
    return HTTPException(507 if full else 500, reply)


def start_failure(exc: BaseException | None, settings: Settings) -> str | None:
    """What the user can do about a failed start; None for an error whose traceback is the best report."""

    if isinstance(exc, DataFolderBusy):
        return str(exc)
    if isinstance(exc, sqlite3.OperationalError) and "database is locked" in str(exc):
        return (
            f"Another program has the database {settings.db_path} open.\n"
            "         Close that program (a database viewer, a notebook), then start WizSAT again."
        )
    if isinstance(exc, sqlite3.OperationalError) and "unable to open database file" in str(exc):
        # No room for a new file, or no permission to make one: SQLite says the same for both.
        cause = "the disk is probably full, or you may not write to this folder"
    elif isinstance(exc, sqlite3.OperationalError) and "disk I/O error" in str(exc):
        # SQLite also says this when a read fails.
        cause = "the disk is probably full, or it has a fault"
    elif (isinstance(exc, sqlite3.OperationalError) and disk_full(exc)) or (isinstance(exc, OSError) and exc.errno in (errno.ENOSPC, errno.EDQUOT)):
        cause = "the disk is probably full"
    else:
        return None
    failure = f"WizSAT cannot use the data folder {settings.data_dir} ({exc}): {cause}.\n"
    if not settings.db_path.exists():
        # A first start: the folder holds nothing to delete or to keep.
        return failure + "         Free some space on that disk, or set WIZSAT_DATA_DIR to a folder on another disk."
    return (
        f"{failure}"
        f"         Free some space on that disk, then start WizSAT again. The folders in {settings.jobs_dir}\n"
        "         hold the formula, model and export files of each job: delete those you do not need.\n"
        f"         Keep every file whose name starts with {settings.db_path.name}: they hold the jobs and their results."
    )


class PlainStartError:
    """ASGI middleware: the console gets the text of start_failure, where Starlette sends the traceback."""

    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self.app = app
        self.settings = settings

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def send_plain(message: Message) -> None:
            if message["type"] == "lifespan.startup.failed":
                # Starlette sends this message while it handles the exception.
                text = start_failure(sys.exc_info()[1], self.settings)
                if text is not None:
                    message = {**message, "message": f"[wizsat] {text}"}
            await send(message)

        await self.app(scope, receive, send_plain if scope["type"] == "lifespan" else send)


class LocalOnlyGuard:
    """
    ASGI middleware: only this machine's own pages may use the server.

    The server has no login, and a page on any website can make the user's
    browser send requests to 127.0.0.1. Two header checks stop that:

    - Host must be an allowed name (400 otherwise). This stops DNS rebinding,
      where a hostile name resolves to 127.0.0.1 and so counts as same-origin.
    - Origin, when present, must name an allowed host on any port (403
      otherwise). Browsers add it to every cross-site POST, fetch and
      WebSocket, and a page cannot forge it. Requests without it (curl,
      scripts, same-origin page loads) pass.

    A browser sends no Origin on a navigation, a frame or an image load, so
    two more rules cover those (audit item A13):

    - /api refuses Sec-Fetch-Site: cross-site (403), which stops another
      site from loading API URLs as images or frames. The page itself stays
      open to links from other sites; curl sends no Sec-Fetch-Site and passes.
    - Every reply forbids framing by another site, so a page cannot lay the
      app under a transparent overlay and steer the user's clicks. (The bare
      500 for an unhandled error is sent outside this middleware; it has
      nothing to click.)

    Browsers send Sec-Fetch-Site only to trustworthy origins (localhost,
    127.0.0.1, https), so under --host on a plain-http LAN name only the
    framing headers apply; accepted, see finding A26.
    """

    def __init__(self, app: ASGIApp, allowed_hosts: Collection[str]) -> None:
        self.app = app
        self.allowed_hosts = frozenset(allowed_hosts)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        origin = headers.get("origin")
        path = scope["path"]
        refusal: Response
        if header_host(headers.get("host")) not in self.allowed_hosts:
            refusal = PlainTextResponse(HOST_REFUSED, status_code=400)
        elif origin is not None and origin_host(origin) not in self.allowed_hosts:
            refusal = JSONResponse({"detail": "Requests from this Origin are not allowed"}, status_code=403)
        elif (path == "/api" or path.startswith("/api/")) and headers.get("sec-fetch-site") == "cross-site":
            refusal = JSONResponse({"detail": "Requests from another site are not allowed"}, status_code=403)
        else:
            await self.app(scope, receive, _no_foreign_frames(send))
            return
        if scope["type"] == "websocket":
            # A close before accept() refuses the handshake (HTTP 403).
            await send({"type": "websocket.close", "code": 1008})
        else:
            await refusal(scope, receive, _no_foreign_frames(send))


def _no_foreign_frames(send: Send) -> Send:
    """Add the headers that forbid framing by another site to an HTTP reply."""

    async def wrapped(message: Message) -> None:
        if message["type"] == "http.response.start":
            headers = MutableHeaders(scope=message)
            # frame-ancestors for current browsers, X-Frame-Options for those that ignore CSP.
            headers["Content-Security-Policy"] = "frame-ancestors 'self'"
            headers["X-Frame-Options"] = "SAMEORIGIN"
        await send(message)

    return wrapped


HOST_REFUSED = (
    "WizSAT does not answer for this host name. To use it under this name, start the server with the name "
    "in the WIZSAT_ALLOWED_HOSTS environment variable (comma-separated, without the port)."
)


async def while_connected(request: Request, work: Callable[[RunToken], Any]) -> Any:
    """`work(token)` on the endpoint pool. The token stops it when the client no longer waits for the reply."""

    token = RunToken()

    async def watch() -> None:
        while not await request.is_disconnected():
            await asyncio.sleep(0.2)
        token.cancel()

    watcher = asyncio.create_task(watch())
    try:
        return await run_in_threadpool(work, token)
    except CancellationError:
        raise HTTPException(499, "The client closed the request") from None  # nobody reads it
    finally:
        watcher.cancel()


def catalog() -> dict[str, Any]:
    pypy = find_pypy()  # one probe per server: create_app builds the catalog once, at start-up
    return {
        "version": VERSION,
        "problems": [spec.to_dict() for spec in all_problems()],
        "solvers": [spec.to_dict() for spec in all_solvers()],
        "benchmark_simplify": {
            **SIMPLIFY_VALUES_FIELD.to_dict(),
            # Not for "best", which means other switches for each solver: its defaults.
            "switches": {value: simplify_switches(value) for value in SIMPLIFY_VALUES_FIELD.choice_values() if value != "best"},
        },
        "stats": [spec.to_dict() for spec in STAT_SPECS],
        "cnf_features": [asdict(spec) for spec in CNF_FEATURE_SPECS],
        "presets": [preset.to_dict() for preset in all_presets()],
        "log_levels": list(LOG_LEVELS),
        # Availability and version only: the path names a folder of the owner's disk (INTERP-1).
        "interpreters": {"pypy": {"available": pypy is not None, "version": pypy["version"] if pypy else None}},
        "limits": {"max_clauses": MAX_CLAUSES, "max_benchmark_runs": MAX_BENCHMARK_RUNS, "max_workers": max_workers()},
        "defaults": {
            "solve_timeout": DEFAULT_SOLVE_TIMEOUT,
            "benchmark_timeout": DEFAULT_TIMEOUT,
            "benchmark_rules": [DPLL_FALLBACK_RULE],
        },
    }


# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------

@contextmanager
def console_writer() -> Iterator[None]:
    """Write what the server (`sat_web`) logs to the console on a thread of its own.

    A console can stop taking output for as long as it likes: on Windows, while text in it is selected.
    A thread that wrote to it then waited, often with a lock that every page and job needs (#516).
    The end waits until every line is written.
    """

    lines: queue.SimpleQueue[logging.LogRecord] = queue.SimpleQueue()
    handler = logging.handlers.QueueHandler(lines)
    # lastResort is what writes these lines with no handler set: warnings and errors, as plain text, to stderr.
    writer = logging.handlers.QueueListener(lines, *filter(None, [logging.lastResort]))
    server_log = logging.getLogger("sat_web")
    writer.start()
    server_log.addHandler(handler)
    try:
        yield
    finally:
        server_log.removeHandler(handler)
        writer.stop()


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        settings.ensure_dirs()
        # One server per data folder: a second one would mark this one's running jobs as
        # interrupted. Taken before the database is opened, held until the server stops (#498).
        with console_writer(), holding(settings.data_dir, settings.address):
            # The catalog runs the PyPy probe (find_pypy, up to a few seconds): once, here, so the
            # first page load does not wait for it and concurrent requests do not each start one.
            catalog_cache.update(await run_in_threadpool(catalog))
            store = Store(settings.db_path)
            manager = JobManager(settings, store)
            manager.attach_loop(asyncio.get_running_loop())
            app.state.manager = manager
            flusher = asyncio.create_task(manager.flush_summaries())
            try:
                yield
            finally:
                flusher.cancel()
                await run_in_threadpool(manager.shutdown)
                store.close()

    app = FastAPI(title="WizSAT", version=VERSION, lifespan=lifespan, default_response_class=ApiJSONResponse)
    app.state.settings = settings
    app.add_middleware(LocalOnlyGuard, allowed_hosts=settings.allowed_hosts)
    app.add_middleware(PlainStartError, settings=settings)
    cnf_index = CnfLineIndex()
    catalog_cache: dict[str, Any] = {}
    app.state.catalog = catalog_cache  # job validation reads which interpreters the server found

    def manager_of(request: Request | WebSocket) -> JobManager:
        return request.app.state.manager

    def pypy_available() -> bool:
        # Empty before the lifespan has built the catalog: no PyPy then.
        return bool(catalog_cache.get("interpreters", {}).get("pypy", {}).get("available"))

    def job_or_404(request: Request, job_id: int) -> Job:
        try:
            return manager_of(request).get(job_id)
        except KeyError:
            raise HTTPException(404, f"Job {job_id} not found") from None

    async def csv_or_404(request: Request, jobs: list[Job], filename: str) -> StreamingResponse:
        try:
            pieces = await run_in_threadpool(manager_of(request).csv_reply, jobs)
        except KeyError as exc:
            raise HTTPException(404, f"Job {exc.args[0]} was deleted while its rows were read") from None
        # Starlette runs the iterator in the endpoint thread pool, one batch at a time.
        return StreamingResponse(
            # An old file name can hold a lone surrogate (#729).
            (piece.encode("utf-8", "backslashreplace") for piece in pieces), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{filename}"'}
        )

    @app.exception_handler(ParamError)
    async def param_error_handler(_request: Request, exc: ParamError):
        return ApiJSONResponse(status_code=422, content={"message": str(exc), "errors": exc.errors})

    # FastAPI's own two handlers, with a reply that can quote a broken character.
    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(_request: Request, exc: StarletteHTTPException):
        return ApiJSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def body_error_handler(_request: Request, exc: RequestValidationError):
        return ApiJSONResponse({"detail": jsonable_encoder(exc.errors())}, status_code=422)

    # -- catalog & previews ---------------------------------------------------

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        return {"ok": True, "version": VERSION}

    @app.get("/api/catalog")
    async def get_catalog() -> dict[str, Any]:
        return catalog_cache

    @app.get("/api/cnf-features/{sha256}")
    async def get_cnf_features(request: Request, sha256: str) -> dict[str, Any]:
        # The highest features version stored for the formula (ADR 0011); none yet is a 404.
        entry = await run_in_threadpool(manager_of(request).cnf_features, sha256)
        if entry is None:
            raise HTTPException(404, "No CNF features are stored for this hash")
        return entry

    @app.post("/api/exports/estimate")
    async def estimate_export_size(request: Request, body: ExportEstimateBody) -> dict[str, Any]:
        """The size of each file of an extended export, for the dialog. It rebuilds no case and starts no job."""

        normalized = parse_export_request(body.model_dump())
        return await run_in_threadpool(export_estimate, manager_of(request), normalized)

    @app.post("/api/problems/{key}/preview")
    async def preview(key: str, body: ParamsBody) -> dict[str, Any]:
        def work() -> dict[str, Any]:
            try:
                spec = lookup_problem(key)
                params = spec.parse(body.params)
                try:
                    estimate = spec.estimate(params)
                except ParamError:
                    estimate = None
                return {
                    "label": spec.case_label(params),
                    "estimate": estimate,
                    "too_large": bool(estimate and estimate["clauses"] > MAX_CLAUSES),
                    "preview": spec.preview(params),
                }
            finally:
                release_parse_cache()

        return await run_in_threadpool(work)

    @app.post("/api/benchmarks/manifest")
    async def import_manifest(request: Request) -> dict[str, Any]:
        # The body is read by hand: a file that is not JSON gets the same one-line 422 as any other non-manifest.
        try:
            manifest = await request.json()
        except ValueError:
            raise HTTPException(422, "This file is not JSON, so it is not a WizSAT manifest.") from None
        try:
            return await run_in_threadpool(read_manifest, manifest, pypy_available=pypy_available())
        except ManifestError as exc:
            raise HTTPException(422, str(exc)) from None

    @app.post("/api/benchmarks/plan")
    async def plan_benchmark(body: PlanBody) -> dict[str, Any]:
        def work() -> dict[str, Any]:
            try:
                return parse_request(body.request).summary()
            finally:
                release_parse_cache()

        return await run_in_threadpool(work)

    @app.post("/api/benchmarks/group", status_code=201)
    async def start_group(request: Request, body: GroupBody) -> dict[str, Any]:
        """Start benchmarks with one tag: all of them, or none when one is refused."""

        tag = group_tag(body.tag)
        if not body.benchmarks:
            raise ParamError({"benchmarks": "choose at least one benchmark"})
        shared: dict[str, Any] = {"interpreter": body.interpreter}
        if body.workers is not None:
            shared["workers"] = body.workers

        def validated() -> list[tuple[dict[str, Any], str]]:
            starts = []
            for place, benchmark in enumerate(body.benchmarks):
                try:
                    starts.append(validate_job("benchmark", {**benchmark.request, **shared}, benchmark.title, pypy_available()))
                except ParamError as exc:
                    raise exc.under(f"benchmarks.{place}") from None
            return starts

        return await submit_group(request, tag, validated)

    async def submit_group(
        request: Request, tag: str, validated: Callable[[], list[tuple[dict[str, Any], str]]], rerun_of: Sequence[Job] = ()
    ) -> dict[str, Any]:
        manager = manager_of(request)
        try:
            jobs = await run_in_threadpool(lambda: manager.submit_group(tag, validated(), rerun_of))
        except sqlite3.Error as exc:
            log.error("The benchmarks could not be created: %s", exc)
            raise write_failure(exc, f"The benchmarks could not be created: {error_text(exc)}") from None
        return {"jobs": [manager.summary(job) for job in jobs]}

    @app.post("/api/benchmarks/group/stop")
    async def stop_group(request: Request, body: GroupTagBody) -> dict[str, Any]:
        """Cancel the waiting benchmarks of a tag and stop its running one."""

        manager = manager_of(request)
        jobs = await run_in_threadpool(manager.stop_group, group_tag(body.tag))
        return {"jobs": [manager.summary(job) for job in jobs]}

    @app.post("/api/benchmarks/group/rerun", status_code=201)
    async def rerun_group(request: Request, body: GroupTagBody) -> dict[str, Any]:
        """Rerun the failed, cancelled and interrupted benchmarks of a tag: all of them, or none when one is refused."""

        tag = group_tag(body.tag)
        manager = manager_of(request)
        unfinished = manager.unfinished(tag)
        if not unfinished:
            raise ParamError({"tag": f'no benchmark with the tag "{tag}" is failed, cancelled or interrupted'})

        def validated() -> list[tuple[dict[str, Any], str]]:
            starts = []
            for job in unfinished:
                try:
                    stored = manager.full_request(job)
                    if stored is None:
                        raise ParamError({"": "it was deleted meanwhile"})
                    starts.append(validate_rerun(job, stored))
                except MissingFormula as exc:
                    raise ParamError({job.label: f"its formula file is missing ({exc})"}) from None
                except ParamError as exc:
                    raise exc.under(job.label) from None
            return starts

        return await submit_group(request, tag, validated, unfinished)

    # -- jobs -----------------------------------------------------------------

    @app.get("/api/jobs")
    async def list_jobs(request: Request) -> dict[str, Any]:
        return {"jobs": manager_of(request).summaries()}

    @app.post("/api/jobs", status_code=201)
    async def create_job(request: Request, body: JobBody) -> dict[str, Any]:
        tag = parse_tag(body.tag)
        normalized, title = await run_in_threadpool(validate_job, body.kind, body.request, body.title, pypy_available())
        return await submit(request, body.kind, normalized, title, tag=tag)

    async def submit(
        request: Request, kind: str, normalized: dict[str, Any], title: str, tag: str | None = None, rerun_of: Job | None = None
    ) -> dict[str, Any]:
        manager = manager_of(request)
        try:
            # On the endpoint pool: a write can wait for a slow disk (#751), and an export
            # reads its sources' rows and writes its snapshot (megabytes).
            job = await run_in_threadpool(manager.submit, kind, normalized, title, tag, rerun_of)
        except sqlite3.Error as exc:
            log.error("The job could not be created: %s", exc)
            raise write_failure(exc, f"The job could not be created: {error_text(exc)}") from None
        except OSError as exc:  # only an export raises one: the manager handles a failed input file itself
            # The reply names the file without its folder (#501); the server's console gets the full text.
            log.error("The export's snapshot could not be written: %s", exc)
            raise write_failure(exc, f"The export's snapshot could not be written: {error_text(exc)}") from None
        return manager.summary(job)

    @app.get("/api/jobs/{job_id}")
    async def get_job(request: Request, job_id: int) -> dict[str, Any]:
        return manager_of(request).detail(job_or_404(request, job_id))

    def formula_missing(request: Request, job: Job, exc: MissingFormula) -> HTTPException:
        # A delete that ran meanwhile removed the folder: that is a 404, not a hand-edited folder.
        job_or_404(request, job.id)
        return HTTPException(409, f"This job's formula file is missing ({exc}): its folder was changed by hand, or a delete on a full disk removed it.")

    async def saved_request(request: Request, job: Job, read_files: bool = True) -> dict[str, Any]:
        """The job's request, its CNF texts read from the job's folder (#255) unless `read_files` is False."""

        manager = manager_of(request)
        try:
            stored = await run_in_threadpool(manager.full_request if read_files else manager.stored_request, job)
        except MissingFormula as exc:
            raise formula_missing(request, job, exc) from None
        if stored is None:
            raise HTTPException(404, "Job not found")
        return stored

    @app.get("/api/jobs/{job_id}/request")
    async def get_job_request(request: Request, job_id: int) -> dict[str, Any]:
        # The detail above carries a CNF text's length only (A4); Edit reads the text here.
        return await saved_request(request, job_or_404(request, job_id))

    @app.get("/api/jobs/{job_id}/rows")
    async def get_rows(request: Request, job_id: int) -> StreamingResponse:
        job = job_or_404(request, job_id)
        # Starlette runs the generator in the endpoint thread pool, one batch at a time.
        return StreamingResponse(manager_of(request).rows_reply(job), media_type="application/json")

    @app.get("/api/jobs/{job_id}/logs")
    async def get_logs(request: Request, job_id: int) -> dict[str, Any]:
        job = job_or_404(request, job_id)
        first, logs = manager_of(request).log_snapshot(job)
        return {"job_id": job_id, "first": first, "logs": logs}

    @app.post("/api/jobs/{job_id}/cancel")
    async def cancel_job(request: Request, job_id: int) -> dict[str, Any]:
        job_or_404(request, job_id)
        manager = manager_of(request)
        return manager.summary(manager.cancel(job_id))

    @app.post("/api/jobs/{job_id}/skip")
    async def skip_case(request: Request, job_id: int) -> dict[str, Any]:
        manager = manager_of(request)
        try:
            # Not after job_or_404: its wait for the lock would come before skip() takes the time (#850).
            job = manager.skip(job_id)
        except KeyError:
            raise HTTPException(404, f"Job {job_id} not found") from None
        return manager.summary(job)

    def validate_rerun(job: Job, stored: dict[str, Any]) -> tuple[dict[str, Any], str]:
        saved = with_recorded_interpreter(job, without_removed_options(job.kind, stored))
        return validate_job(job.kind, saved, job.title, pypy_available())

    @app.post("/api/jobs/{job_id}/rerun", status_code=201)
    async def rerun_job(request: Request, job_id: int) -> dict[str, Any]:
        job = job_or_404(request, job_id)
        # Read before the request: a benchmark that ends during the call was active, and its tag stays.
        before = manager_of(request).summary(job)
        tag = before["tag"] if before["status"] in FINISHED else None
        stored = await saved_request(request, job)
        normalized, title = await run_in_threadpool(validate_rerun, job, stored)
        # Rerun makes the export again even when a done one of the same data exists (plan MUST 13).
        return await submit(request, job.kind, normalized, title, tag=tag, rerun_of=job)

    @app.patch("/api/jobs/{job_id}")
    async def change_tag(request: Request, job_id: int, body: TagBody) -> dict[str, Any]:
        tag = parse_tag(body.tag)
        manager = manager_of(request)
        try:
            return manager.summary(await run_in_threadpool(manager.set_tag, job_id, tag))
        except KeyError:
            raise HTTPException(404, f"Job {job_id} not found") from None
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from None
        except sqlite3.Error as exc:
            log.error("The tag of J%s could not be saved: %s", job_id, exc)
            raise write_failure(exc, f"The tag of J{job_id} could not be saved: {error_text(exc)}") from None

    @app.delete("/api/jobs/{job_id}", status_code=204)
    async def delete_job(request: Request, job_id: int) -> Response:
        try:
            await run_in_threadpool(manager_of(request).delete, job_id)
        except KeyError:
            # Unknown, or deleted by a request that ran at the same time (#362).
            raise HTTPException(404, f"Job {job_id} not found") from None
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from None
        except sqlite3.Error as exc:
            log.error("J%s could not be deleted: %s", job_id, exc)
            raise write_failure(exc, f"J{job_id} could not be deleted: {error_text(exc)}") from None
        return Response(status_code=204)

    @app.post("/api/jobs/clear")
    async def clear_jobs(request: Request, body: ClearBody) -> dict[str, Any]:
        try:
            deleted = await run_in_threadpool(manager_of(request).clear_finished, body.kinds, body.ids)
        except RuntimeError as exc:
            log.error("Delete finished: %s", exc)
            raise write_failure(exc.__cause__, str(exc)) from None
        return {"deleted": deleted}

    @app.post("/api/jobs/reset-numbering", status_code=204)
    async def reset_numbering(request: Request) -> Response:
        try:
            await run_in_threadpool(manager_of(request).reset_numbering)
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from None
        except sqlite3.Error as exc:
            log.error("The numbering could not be restarted: %s", exc)
            raise write_failure(exc, f"The numbering could not be restarted: {error_text(exc)}") from None
        return Response(status_code=204)

    @app.get("/api/jobs/{job_id}/files/{name}")
    async def download_file(request: Request, job_id: int, name: str, version: FormulaVersion = "original") -> FileResponse:
        job = job_or_404(request, job_id)
        path = job.workdir / (CNF_FILES[version] if name == "instance.cnf" else name)
        if name not in DOWNLOADABLE_FILES or not path.is_file():
            raise HTTPException(404, "File not found")
        return FileResponse(path, filename=f"{job.label}_{path.name}", media_type=DOWNLOADABLE_FILES[name])

    @app.get("/api/jobs/{job_id}/cnf")
    async def cnf_lines(
        request: Request,
        job_id: int,
        offset: int = Query(0, ge=0),
        limit: int = Query(500, ge=1, le=5000),
        version: FormulaVersion = "original",
    ) -> dict[str, Any]:
        job = job_or_404(request, job_id)
        path = job.workdir / CNF_FILES[version]
        if not path.is_file():
            raise HTTPException(404, "This job has no CNF file")
        lines, total = await run_in_threadpool(cnf_index.lines, path, offset, limit)
        return {"offset": offset, "lines": lines, "total": total}

    @app.get("/api/jobs/{job_id}/export.csv")
    async def export_job(request: Request, job_id: int) -> StreamingResponse:
        job = job_or_404(request, job_id)
        return await csv_or_404(request, [job], f"{job.label}_benchmark.csv")

    @app.get("/api/export.csv")
    async def export_jobs(request: Request, jobs: str = Query(..., description="Comma-separated job ids")) -> StreamingResponse:
        sources = []
        for raw_id in jobs.split(","):
            if not raw_id.strip():
                continue
            try:
                job_id = int(raw_id)
            except ValueError:
                raise HTTPException(400, f"Not a job id: {raw_id.strip()}") from None
            sources.append(job_or_404(request, job_id))
        return await csv_or_404(request, sources, f"benchmark_{'_'.join(job.label for job in sources) or 'empty'}.csv")

    def benchmark_or_400(job: Job) -> Job:
        # Before the job's request is loaded: a solve job gets this answer, not one about its formula.
        if job.kind != "benchmark":
            raise HTTPException(400, "Only benchmark rows can be rebuilt")
        return job

    def _rebuild_case(request: Request, job: Job, stored: dict[str, Any], row: dict[str, Any] | None):
        if row is None:
            raise HTTPException(404, "Row not found")
        if made_under_old_repeat_rule(row):
            raise HTTPException(409, OLD_REPEAT_RULE)
        # Cases do not depend on solvers: options a solver has since lost cannot fail this. Validating
        # every case would parse every formula of the benchmark (#260): list them unchecked, then read
        # and build only this row's.
        case = case_from_row(row) or parse_cases(with_file_marks(stored), validate=False)[row["case_index"]]
        try:
            case = replace(case, params=with_case_text(case.params, job.workdir))
        except MissingFormula as exc:
            raise formula_missing(request, job, exc) from None
        spec = get_problem(case.problem)
        try:
            instance = spec.build(case.params)
        finally:
            release_parse_cache()
        return row, case, spec, instance

    @app.get("/api/jobs/{job_id}/rows/{index}/case")
    async def row_case(request: Request, job_id: int, index: int) -> dict[str, Any]:
        job = benchmark_or_400(job_or_404(request, job_id))
        row = await run_in_threadpool(manager_of(request).row, job, index)
        stored = await saved_request(request, job, read_files=False)

        def work() -> dict[str, Any]:
            found, case, spec, instance = _rebuild_case(request, job, stored, row)
            return {
                "row": found,
                "problem": spec.key,
                "params": visible_params(spec, case.params),
                "instance": instance_summary(spec, instance, 0.0, None).to_dict(),
            }

        return await run_in_threadpool(work)

    def _simplified_again(request: Request, job: Job, stored: dict[str, Any], row: dict[str, Any] | None, token: RunToken | None = None):
        """The formula that a run's solver got, made again: (its instance, the formula, whether it has the row's size)."""

        if row is not None and row["stats"].get("simplified_clauses") is None:
            raise HTTPException(404, "This run has no simplified formula")
        found, _case, _spec, instance = _rebuild_case(request, job, stored, row)
        options = found.get("solver_options")
        if options is None:  # the switches are in the solver entry itself: the request has no `simplify`
            options = stored["solvers"][found["index"] % len(stored["solvers"])]["options"]
        # A run from before Probing and Elimination existed names neither: it ran without them.
        simplified = simplify_formula(instance.clauses, {**simplify_switches("off"), **options}, token)
        size = (found["stats"]["simplified_variables"], found["stats"]["simplified_clauses"])
        return instance, simplified, (simplified.variables_left, len(simplified.clauses)) == size

    @app.get("/api/jobs/{job_id}/rows/{index}/simplified")
    async def row_simplified(request: Request, job_id: int, index: int) -> dict[str, Any]:
        """Apart from the case: simplifying a large formula takes seconds, and the page shows the answer meanwhile."""

        job = benchmark_or_400(job_or_404(request, job_id))
        row = await run_in_threadpool(manager_of(request).row, job, index)
        stored = await saved_request(request, job, read_files=False)

        def work(token: RunToken) -> dict[str, Any]:
            _instance, simplified, matches = _simplified_again(request, job, stored, row, token)
            return {"variables": simplified.variables_left, "clauses": len(simplified.clauses), "matches": matches}

        return await while_connected(request, work)

    @app.get("/api/jobs/{job_id}/rows/{index}/cnf")
    async def row_cnf(request: Request, job_id: int, index: int, version: FormulaVersion = "original") -> PlainTextResponse:
        job = benchmark_or_400(job_or_404(request, job_id))
        row = await run_in_threadpool(manager_of(request).row, job, index)
        stored = await saved_request(request, job, read_files=False)

        def work() -> str:
            if version == "simplified":
                small, simplified, matches = _simplified_again(request, job, stored, row)
                if not matches:
                    raise HTTPException(409, "The simplified formula has another size than the one that this run solved, so it cannot be offered.")
                return clauses_to_dimacs(simplified.clauses, [f"{small.name}, simplified", simplified_text(simplified)])
            _row, case, spec, instance = _rebuild_case(request, job, stored, row)
            comments = [instance.name]
            if spec.key != "dimacs":
                comments.append(app_header_comment(spec.key, visible_params(spec, case.params)))
            return clauses_to_dimacs(instance.clauses, comments)

        text = await run_in_threadpool(work)
        return PlainTextResponse(
            text.encode("utf-8", "backslashreplace"),  # an old file name can hold a lone surrogate (#729)
            headers={"Content-Disposition": f'attachment; filename="{job.label}_case{index + 1}{".simplified" if version == "simplified" else ""}.cnf"'},
        )

    # -- live events ----------------------------------------------------------

    @app.websocket("/api/ws")
    async def events(websocket: WebSocket) -> None:
        await websocket.accept()
        manager = manager_of(websocket)
        subscriber = manager.subscribe()

        async def send_events(tasks: TaskGroup) -> None:
            try:
                await websocket.send_json({"type": "hello", "version": VERSION, "jobs": manager.summaries()})
                while True:
                    message = await subscriber.get()
                    batch = [message]
                    while not subscriber.empty() and len(batch) < 500:
                        batch.append(subscriber.get_nowait())
                    await websocket.send_json({"type": "batch", "events": batch})
            except (WebSocketDisconnect, RuntimeError):
                # A send can notice the close before the receive loop does.
                tasks.cancel_scope.cancel()

        try:
            async with create_task_group() as tasks:
                tasks.start_soon(send_events, tasks)
                # A browser close or server shutdown must wake an idle subscriber.
                while (await websocket.receive())["type"] != "websocket.disconnect":
                    pass
                tasks.cancel_scope.cancel()
        finally:
            manager.unsubscribe(subscriber)

    # -- static files ---------------------------------------------------------

    if settings.assets_dir.is_dir():
        app.mount("/media", StaticFiles(directory=settings.assets_dir), name="media")
    if settings.visualisations_dir.is_dir():
        app.mount("/visualisations", StaticFiles(directory=settings.visualisations_dir, html=True), name="visualisations")

    dist = settings.frontend_dist
    index_file = dist / "index.html"
    if (dist / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="frontend-assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def frontend(full_path: str) -> Response:
        if full_path.startswith("api/"):
            raise HTTPException(404, "Not found")
        if not index_file.is_file():
            return HTMLResponse(NOT_BUILT_PAGE, status_code=503)
        root = dist.resolve()
        candidate = (dist / full_path).resolve()
        if full_path and root in candidate.parents:
            # A folder is a page of its own (a second Vite entry, such as processes/): its index.html.
            if candidate.is_dir():
                if not full_path.endswith("/"):
                    # As a static server does: relative URLs in the page then resolve inside the folder.
                    return RedirectResponse("/" + full_path.lstrip("/") + "/")
                # Resolved again: a symlinked index.html must not lead out of dist either.
                candidate = (candidate / "index.html").resolve()
            if candidate.is_file() and root in candidate.parents:
                return FileResponse(candidate)
        return FileResponse(index_file)

    return app


NOT_BUILT_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>WizSAT</title>
<style>body{font-family:system-ui,sans-serif;max-width:40rem;margin:4rem auto;padding:0 1rem;line-height:1.5}
code{background:#eee;padding:.1rem .3rem;border-radius:4px}</style></head>
<body><h1>WizSAT server is running</h1>
<p>The web interface has not been built yet. Stop the server and start it with</p>
<p><code>python -m sat_web</code></p>
<p>which builds the interface automatically (Node.js 20+ is required), or build it yourself with
<code>cd frontend</code>, <code>npm install</code>, <code>npm run build</code>.</p>
<p>The API is available under <code>/api</code>; see <a href="/docs">/docs</a>.</p>
</body></html>
"""

