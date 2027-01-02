"""
Job entry points, run inside worker processes.

The web server starts one process per job with run_job(). A job reports
everything through RunEvent objects put on a multiprocessing queue:
the environment it runs in (first), logs, progress, the encoded instance, the solver result or benchmark rows,
and finally done / cancelled / error. Payloads are plain JSON-friendly dicts;
the instance and result payloads are built as InstanceSummary and SolveOutcome
(sat_core/models.py) and sent through their to_dict().

Large artifacts are written to the job's work directory instead of being
sent through the queue: instance.cnf (DIMACS, with a "c wizsat" header so it
can be reopened), instance.simplified.cnf (what Simplify first left of it) and
model.txt (the satisfying assignment, if any).
"""

from __future__ import annotations

from dataclasses import replace
import os
from pathlib import Path
import time
import traceback
from typing import Any, Callable

from problems import get_problem
from problems.base import ProblemSpec
from sat_core.answers import judge_answer
from sat_core.benchmark import display_params, parse_request, parse_timeout, run_benchmark
from sat_core.cnf_features import CNF_FEATURES_VERSION, cnf_features
from sat_core.dimacs import app_header_comment, save_dimacs
from sat_core.environment import UNKNOWN_INTERPRETER, pypy_path, run_environment
from sat_core.export import (
    MACHINE_COLUMNS,
    PARTIAL_ZIP,
    SNAPSHOT_FILE,
    ZIP_FILE,
    machine_cells,
    parse_export_request,
    read_snapshot,
    write_export_zip,
)
from sat_core.models import STATUS_CANCELLED, InstanceSummary, ProblemInstance, SimplifiedSummary, SolveOutcome
from sat_core.params import ParamError, parse_params
from sat_core.runtime import (
    EVENT_CANCELLED,
    EVENT_CNF_FEATURES,
    EVENT_DONE,
    EVENT_ENVIRONMENT,
    EVENT_ERROR,
    EVENT_INSTANCE,
    EVENT_LOG,
    EVENT_PROGRESS,
    EVENT_RESULT,
    CancellationError,
    RunEvent,
    RunToken,
    collector_skips_formula,
)
from sat_core.memory import peak_memory_mb
from sat_core.solver_registry import (
    LOG_LEVELS,
    SIMPLIFY_FIELDS,
    SOLVER_PYTHON_ENV,
    SolverSpec,
    get_solver,
    options_summary,
    parse_interpreter,
    run_solver,
    simplified_text,
    simplify_formula,
)
from solvers.preprocess import Simplified


DEFAULT_SOLVE_TIMEOUT = 60.0

Emit = Callable[[RunEvent], None]


def lookup_problem(key: str | None) -> ProblemSpec:
    """The registered problem for a request, or a ParamError naming the "problem" field."""

    try:
        return get_problem(key or "")
    except ValueError as exc:
        raise ParamError({"problem": str(exc)}) from None


def visible_params(spec: ProblemSpec, params: dict[str, Any]) -> dict[str, Any]:
    """The parameters a problem actually uses; a hidden field is not stored with the job."""

    return {field.name: params[field.name] for field in spec.fields if field.visible(params) and field.name in params}


def parse_problem_request(raw: dict[str, Any]) -> tuple[ProblemSpec, dict[str, Any], dict[str, Any]]:
    """
    Check the problem half of a job request (encode and solve jobs).

    Returns the problem, its full parameters (a blank seed made concrete, so
    the instance can be rebuilt) and the normalized request: the problem key
    and the visible parameters.
    """

    spec = lookup_problem(raw.get("problem"))
    given = raw.get("params")
    if given and not isinstance(given, dict):
        raise ParamError({"params": "must be an object"})
    params = spec.resolve_seed(spec.parse(given))
    spec.check_size(params)
    return spec, params, {"problem": spec.key, "params": visible_params(spec, params)}


def parse_encode_request(raw: dict[str, Any]) -> tuple[ProblemSpec, dict[str, Any], dict[str, Any]]:
    """
    Check an encode request: parse_problem_request, and `simplify`, the switches that simplify the formula.

    A request without `simplify` stays without it, and builds the original formula only.
    """

    spec, params, normalized = parse_problem_request(raw)
    if raw.get("simplify") is not None:
        try:
            normalized["simplify"] = parse_params(SIMPLIFY_FIELDS, raw["simplify"])
        except ParamError as exc:
            raise exc.under("simplify") from None
    return spec, params, normalized


def _parse_solve(raw: dict[str, Any]) -> tuple[ProblemSpec, dict[str, Any], SolverSpec, dict[str, Any]]:
    spec, params, normalized = parse_problem_request(raw)
    try:
        solver = get_solver(raw.get("solver") or "cdcl")
    except ValueError as exc:
        raise ParamError({"solver": str(exc)}) from None
    try:
        options = solver.parse_options(raw.get("options"))
    except ParamError as exc:
        raise exc.under("options") from None
    log_level = raw.get("log_level") or "normal"
    if log_level not in LOG_LEVELS:
        raise ParamError({"log_level": f"must be one of {', '.join(LOG_LEVELS)}"})
    interpreter = parse_interpreter(raw)
    normalized.update(
        interpreter=interpreter,
        solver=solver.key,
        options=options,
        timeout=parse_timeout(raw.get("timeout", DEFAULT_SOLVE_TIMEOUT)),
        log_level=log_level,
    )
    return spec, params, solver, normalized


def parse_solve_request(raw: dict[str, Any]) -> dict[str, Any]:
    """
    Check a solve request and return it normalized: problem, visible
    parameters, solver, parsed options, timeout, log level and interpreter.

    The API calls this before it stores a job and solve_job parses the stored
    request again when the job runs, so a script that runs a job directly is
    refused the same things. A normalized request parses to itself. Raises
    ParamError with the field names the UI shows: options.<name>, timeout,
    log_level, solver, problem, params (not an object) and the problem's own
    parameters.
    """

    return _parse_solve(raw)[3]


def instance_summary(spec: ProblemSpec, instance: ProblemInstance, encode_seconds: float, cnf_file: str | None) -> InstanceSummary:
    return InstanceSummary(
        name=instance.name,
        problem=spec.key,
        params=display_params(instance.params, spec),
        variables=instance.variable_count,
        clauses=instance.clause_count,
        size_variables=instance.size_variables,
        max_variable=instance.max_variable,
        facts=spec.describe(instance),
        visual=spec.visual(instance),
        expected=spec.expected_status(instance),
        encode_seconds=round(encode_seconds, 6),
        cnf_file=cnf_file,
    )


def write_cnf(workdir: str | None, spec: ProblemSpec, instance: ProblemInstance) -> str | None:
    if not workdir:
        return None
    comments = [instance.name, f"{instance.variable_count} variables, {instance.clause_count} clauses"]
    if spec.key != "dimacs":
        # Lets the UI reopen this file as the problem it was generated from.
        comments.append(app_header_comment(spec.key, display_params(instance.params, spec)))
    path = Path(workdir) / "instance.cnf"
    save_dimacs(path, instance.clauses, comments)
    return path.name


def write_model(workdir: str | None, solution: dict[int, bool]) -> str | None:
    if not workdir:
        return None
    path = Path(workdir) / "model.txt"
    literals = [variable if value else -variable for variable, value in sorted(solution.items())]
    lines = ["s SATISFIABLE"]
    for start in range(0, len(literals), 20):
        lines.append("v " + " ".join(str(lit) for lit in literals[start:start + 20]))
    lines.append("v 0")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path.name


def _build_instance(
    spec: ProblemSpec, params: dict[str, Any], workdir: str | None, emit_event: Emit, token: RunToken
) -> tuple[ProblemInstance, InstanceSummary, float | None]:
    """Encode, write the CNF, compute the features and send the instance event with the summary.

    Also returns the peak memory of the process once encoded and summarised, before the features: their
    temporary copy must not show in a solve's baseline_memory_mb (plan cnf-features, MUST 8).
    """

    emit_event(RunEvent(EVENT_LOG, f"Encoding {spec.title}: {spec.case_label(params) or 'default parameters'}"))
    started = time.perf_counter()
    instance = spec.build(params)
    encode_seconds = time.perf_counter() - started
    emit_event(
        RunEvent(
            EVENT_LOG,
            f"Encoded {instance.variable_count} variables and {instance.clause_count} clauses in {encode_seconds:.3f}s",
        )
    )
    summary = instance_summary(spec, instance, encode_seconds, write_cnf(workdir, spec, instance))
    encoded_peak_mb = peak_memory_mb()
    # Before the solve and outside it: their time is cnf_seconds, never part of a run's elapsed or
    # timeout. A cancel stops them between passes; the job then ends cancelled.
    features = cnf_features(instance, token, emit_event)
    summary = replace(summary, cnf_sha256=features["cnf_sha256"], cnf_features=features)
    emit_event(RunEvent(EVENT_INSTANCE, payload=summary.to_dict()))
    return instance, summary, encoded_peak_mb


def _simplify_instance(instance: ProblemInstance, switches: dict[str, Any], token: RunToken) -> tuple[Simplified, float]:
    """The simplified formula and the seconds it took. Raises CancellationError on a stop."""

    started = time.perf_counter()
    with collector_skips_formula():
        simplified = simplify_formula(instance.clauses, switches, token)
    return simplified, time.perf_counter() - started


def _send_simplified(summary: InstanceSummary, simplified: Simplified, seconds: float, workdir: str | None, emit_event: Emit, token: RunToken) -> None:
    """
    Compute the features of the simplified formula, write it, and send the instance event again, now with both.

    On a stop it raises CancellationError, and neither writes nor sends anything.
    """

    # Not the problem's own key: the features that hold for one problem only do not hold for what is left.
    left = ProblemInstance(name=f"{summary.name}, simplified", problem_type="dimacs", clauses=simplified.clauses)
    features = cnf_features(left, token, emit_event)
    token.raise_if_cancelled()
    cnf_file = None
    if workdir:
        path = Path(workdir) / "instance.simplified.cnf"
        # Renamed at the end: the server serves whatever has the final name, and a write can be cut off.
        part = path.with_suffix(".part")
        try:
            # No app header: opened again, this file must not pass for the formula of the problem.
            save_dimacs(part, left.clauses, [left.name, simplified_text(simplified)])
            part.replace(path)
        finally:
            part.unlink(missing_ok=True)
        cnf_file = path.name
    # Stored before the page gets the hash that it reads them by.
    emit_event(RunEvent(EVENT_CNF_FEATURES, payload=features))
    shown = SimplifiedSummary(
        variables=simplified.variables_left,
        clauses=len(simplified.clauses),
        status=simplified.status,
        seconds=round(seconds, 6),
        steps=[
            {"label": step.capitalize(), "variables": counts["variables"], "clauses": counts["clauses"]}
            for step, counts in simplified.steps.items()
        ],
        cnf_file=cnf_file,
        cnf_sha256=features["cnf_sha256"],
    )
    emit_event(RunEvent(EVENT_INSTANCE, payload=replace(summary, simplified=shown.to_dict()).to_dict()))


def generate_job(request: dict[str, Any], workdir: str | None, emit_event: Emit, token: RunToken) -> bool:
    spec, params, parsed = parse_encode_request(request)
    switches = parsed.get("simplify")
    emit_event(RunEvent(EVENT_PROGRESS, "Encoding", current=0, total=1))
    instance, summary, _ = _build_instance(spec, params, workdir, emit_event, token)
    if token.is_cancelled():
        return False  # stopped before the features were complete: the job's work was cut short
    if switches and switches["simplify"]:
        emit_event(RunEvent(EVENT_PROGRESS, "Simplifying", current=0, total=1))
        try:
            simplified, seconds = _simplify_instance(instance, switches, token)
            emit_event(RunEvent(EVENT_LOG, f"Simplified the formula in {seconds:.4f}s: {simplified_text(simplified)}."))
            _send_simplified(summary, simplified, seconds, workdir, emit_event, token)
        except CancellationError:
            return False
    emit_event(RunEvent(EVENT_PROGRESS, "Encoded", current=1, total=1))
    return True


def solve_job(request: dict[str, Any], workdir: str | None, emit_event: Emit, token: RunToken) -> bool:
    spec, params, solver, parsed = _parse_solve(request)
    options, timeout, log_level = parsed["options"], parsed["timeout"], parsed["log_level"]

    emit_event(RunEvent(EVENT_PROGRESS, "Encoding", current=0, total=2))
    instance, summary, encoded_peak_mb = _build_instance(spec, params, workdir, emit_event, token)
    if token.is_cancelled():
        return False
    emit_event(RunEvent(EVENT_PROGRESS, f"Solving with {solver.title}", current=1, total=2))

    # The job process runs this one solve, so its peak is the run's, encoded formula included.
    # With the solver child (WIZSAT_SOLVER_PYTHON) the solver is not in this process: the child
    # measures its own and sends them with its stats (MEM-3).
    in_process = not os.environ.get(SOLVER_PYTHON_ENV, "").strip()
    baseline_mb = encoded_peak_mb if in_process else None

    simplified: list[Simplified] = []
    result = run_solver(
        instance.clauses,
        solver.key,
        options,
        timeout=timeout,
        log_level=log_level,
        event_callback=emit_event,
        cancel_token=token,
        on_simplified=simplified.append,
    )

    peak_mb = peak_memory_mb() if in_process else None
    if baseline_mb is not None and peak_mb is not None:  # not measured: absent, never 0
        result.stats["baseline_memory_mb"] = round(baseline_mb, 1)
        result.stats["peak_memory_mb"] = round(peak_mb, 1)

    verdict = judge_answer(spec, instance, result)
    model_file = None
    if verdict.verified is not None:
        assert result.solution is not None  # judge_answer gives a verdict only on a model
        model_file = write_model(workdir, result.solution)
        emit_event(
            RunEvent(
                EVENT_LOG,
                "Verified: every clause is satisfied"
                if verdict.verified
                else "Verification FAILED: " + "; ".join(verdict.errors[:3]),
            )
        )

    expected = spec.expected_status(instance)
    if expected and result.status in ("SAT", "UNSAT") and result.status != expected:
        emit_event(RunEvent(EVENT_LOG, f"Warning: expected {expected} for this generator, solver said {result.status}"))

    emit_event(
        RunEvent(
            EVENT_RESULT,
            payload=SolveOutcome(
                solver=solver.key,
                solver_label=solver.title,
                options=options,
                options_summary=options_summary(solver, options),
                status=result.status,
                elapsed=result.elapsed,
                stats=result.stats,
                decoded=verdict.decoded,
                verified=verdict.verified,
                check_errors=verdict.errors,
                expected=expected,
                timeout=timeout,
                error=result.error,
                model_file=model_file,
            ).to_dict(),
        )
    )
    # In the statistics only when the run got past simplifying; a stopped job does no more work.
    if "simplified_clauses" in result.stats and result.status != STATUS_CANCELLED:
        emit_event(RunEvent(EVENT_PROGRESS, "Preparing the simplified formula for the CNF tab", current=1, total=2))
        try:
            if not simplified:  # it stayed in the solver child, and the same formula always gives the same one
                simplified.append(_simplify_instance(instance, options, token)[0])
            _send_simplified(summary, simplified[0], result.stats["simplify_seconds"], workdir, emit_event, token)
        except CancellationError:
            emit_event(RunEvent(EVENT_LOG, "Stopped before the simplified formula was ready."))
            return False
        except Exception as exc:  # noqa: BLE001 - the run has its answer: a full disk now must not fail the job
            emit_event(RunEvent(EVENT_LOG, f"The simplified formula cannot be shown: {error_text(exc)}"))
    emit_event(RunEvent(EVENT_PROGRESS, f"Finished: {result.status}", current=2, total=2))
    # The solver reports a Stop during the search as a CANCELLED result.
    return result.status != STATUS_CANCELLED


def benchmark_job(request: dict[str, Any], workdir: str | None, emit_event: Emit, token: RunToken) -> bool:
    plan = parse_request(request)
    # The job's stored result: which feature set its rows' hashes point to. A benchmark run before the
    # features has no result, so an export can tell without reading its rows (plan cnf-features, MUST 12).
    emit_event(RunEvent(EVENT_RESULT, payload={"cnf_features_version": CNF_FEATURES_VERSION}))
    # run_benchmark returns normally after a Stop, with the rows it finished.
    return len(run_benchmark(plan, event_callback=emit_event, cancel_token=token)) == plan.total_runs


def export_job(request: dict[str, Any], workdir: str | None, emit_event: Emit, token: RunToken) -> bool:
    """
    Write the extended export of the snapshot in `workdir` to export.zip there (plan benchmark-export, MUST 12).

    The server wrote the snapshot when it created the job; this process reads only that file, never
    the database (ADR 0010). The snapshot is deleted when the job ends, however it ends. Progress
    counts cases; only the CNF files rebuild cases, so without them it jumps from 0 to the end.
    """

    files = parse_export_request(request)["files"]
    folder = Path(workdir or ".")
    snapshot, partial = folder / SNAPSHOT_FILE, folder / PARTIAL_ZIP
    try:
        sources, features, fingerprint = read_snapshot(snapshot)
        cases = len({(source.id, row["case_index"]) for source in sources for row in source.rows})
        runs = sum(len(source.rows) for source in sources)
        emit_event(RunEvent(EVENT_LOG, f"Exporting {runs} runs of {cases} cases from {', '.join(s.label for s in sources)}"))
        emit_event(RunEvent(EVENT_PROGRESS, f"0/{cases} cases", current=0, total=cases))

        def progress(done: int, total: int) -> None:
            emit_event(RunEvent(EVENT_PROGRESS, f"{done}/{total} cases", current=done, total=total))

        # The commit of the code that writes the zip, as runs.csv writes it ("-dirty" for changed code).
        commit = machine_cells(run_environment({}))[MACHINE_COLUMNS.index("wizsat_commit")]
        interpreters = {source.id: recorded_interpreter("benchmark", source.request, source.environment) or "python" for source in sources}  # a benchmark always has one
        manifest = write_export_zip(
            partial, sources, features, files, commit=commit, fingerprint=fingerprint, token=token, progress=progress,
            interpreters=interpreters,
        )
        if manifest is None:
            return False  # stopped: write_export_zip deleted the partial zip
        partial.replace(folder / ZIP_FILE)
    finally:
        snapshot.unlink(missing_ok=True)
        partial.unlink(missing_ok=True)
    mismatched = len(manifest["mismatched_cases"])
    if mismatched:
        emit_event(RunEvent(EVENT_LOG, f"{mismatched} case{'s' if mismatched != 1 else ''} did not match the stored formula or could not be rebuilt; their CNF files are left out"))
    emit_event(
        RunEvent(
            EVENT_RESULT,
            payload={
                "fingerprint": fingerprint,
                "format_version": manifest["format_version"],
                "files": manifest["files"],
                "cases": cases,
                "runs": runs,
                "mismatched_cases": mismatched,
            },
        )
    )
    return True


JOB_FUNCTIONS = {"solve": solve_job, "generate": generate_job, "benchmark": benchmark_job, "export": export_job}
# The kinds whose work runs in run_solver, so under WIZSAT_SOLVER_PYTHON when it is set.
SOLVER_KINDS = {"solve", "benchmark"}


def recorded_interpreter(kind: str, request: dict[str, Any], environment: dict[str, Any] | None) -> str | None:
    """The interpreter a job's solvers run on, "python" or "pypy"; None for a job that runs no solver.

    The request's choice when it has one (every job submitted since INTERP-2).
    A job saved before the field existed ran on PyPy exactly when the server
    had WIZSAT_SOLVER_PYTHON set. Its environment record then names PyPy, or
    "unknown" when PyPy did not answer the probe in time (F10): only that
    interpreter is probed, the job's own is read in-process and always
    answers. One rule for the job summary (INTERP-4) and for Rerun
    (sat_web/api.py).
    """

    if kind not in SOLVER_KINDS:
        return None
    if "interpreter" in request:
        return "pypy" if request["interpreter"] == "pypy" else "python"
    recorded = (environment or {}).get("python_implementation")
    return "pypy" if recorded in ("PyPy", UNKNOWN_INTERPRETER["python_implementation"]) else "python"


# Options that a solver got after jobs with it were saved, and the value that matches what it did before.
OPTIONS_ADDED_LATER: dict[str, dict[str, Any]] = {
    "cdcl": {"target_phases": False, "minimise_learned": False},
    "probsat": {"adaptive_cb": False},
}


def with_recorded_options(kind: str, request: dict[str, Any]) -> dict[str, Any]:
    """A saved request with the options that its solvers did not have yet, set to what the solvers did then.

    A new job is saved with every option, so a missing one says that the job is
    older. Without this, the job would show today's default, and Rerun would
    make another search. The server reads all its jobs through this at its
    start, so an entry of another shape passes unchanged.
    """

    def filled(entry: Any) -> Any:
        if not isinstance(entry, dict) or not isinstance(entry.get("options"), dict):
            return entry
        return {**entry, "options": {**OPTIONS_ADDED_LATER.get(str(entry.get("solver")), {}), **entry["options"]}}

    if kind == "solve":
        return filled(request)
    if kind == "benchmark" and isinstance(request.get("solvers"), list):
        return {**request, "solvers": [filled(entry) for entry in request["solvers"]]}
    return request


def choose_solver_python(kind: str, request: dict[str, Any]) -> str | None:
    """Make this job process run its solvers where the request says; return the interpreter path, or None for this process.

    Sets or clears WIZSAT_SOLVER_PYTHON in this process's own environment, which
    run_solver and the pool workers of a benchmark read when they start a run
    (RUNNER-2, RUNNER-5). A job process lives for one job, so nothing leaks to
    the next. "python" clears the setting even when the server was started with
    it: the setting only says where PyPy is (INTERP-2). A generate job runs no
    solver and is left alone.
    """

    if kind not in SOLVER_KINDS:
        return None
    if parse_interpreter(request) == "python":
        os.environ.pop(SOLVER_PYTHON_ENV, None)
        return None
    # The path the server probed when it started (find_pypy), found the same way, not probed again.
    path = pypy_path()
    if path is None:
        # The server found PyPy when it accepted the job; the environment changed since.
        raise ParamError({"interpreter": "PyPy is no longer where the server found it at start-up (WIZSAT_SOLVER_PYTHON or pypy3/pypy on PATH)"})
    os.environ[SOLVER_PYTHON_ENV] = path
    return path


def error_text(exc: Exception) -> str:
    """The exception as `Type: message`, safe to show to network clients (#501).

    An OSError names its files by their full path, and the data folder's path
    names the user. Here it names them by their file name; the full text stays
    in the server's own log.
    """

    if isinstance(exc, OSError) and exc.strerror and exc.filename is not None:
        names = " -> ".join(repr(_file_name(name)) for name in (exc.filename, exc.filename2) if name is not None)
        return f"{type(exc).__name__}: [Errno {exc.errno}] {exc.strerror}: {names}"
    return f"{type(exc).__name__}: {exc}"


def _file_name(name: Any) -> Any:
    # A file descriptor (an int) names no folder; it stays as it is.
    return os.path.basename(os.fsdecode(name)) if isinstance(name, (str, bytes, os.PathLike)) else name


def execute_job(
    kind: str,
    request: dict[str, Any],
    workdir: str | None,
    emit_event: Emit,
    token: RunToken,
    machine: dict[str, Any] | None = None,
) -> None:
    """Run a job in the current process and always finish with done/cancelled/error.

    A job body returns True when it did all its work, and the job then ends
    done even if a Stop arrived after the work was finished (finding A18 in docs/reviews/findings.md).
    `machine` is the server's machine_facts(); without it this process reads them.
    """

    try:
        # First, before the request is checked: a job that fails still records where it ran.
        # A job on PyPy runs its solvers under that interpreter, so it is the one recorded
        # (RUNNER-6). run_solver reads the setting choose_solver_python made, the same way,
        # for every run. A generate job encodes in this process and runs no solver, so it
        # records this interpreter.
        choice_error = None
        try:
            solver_python = choose_solver_python(kind, request)
        except ParamError as exc:
            solver_python, choice_error = None, exc
        emit_event(RunEvent(EVENT_ENVIRONMENT, payload=run_environment(machine, solver_python)))
        if choice_error is not None:
            raise choice_error
        if kind not in JOB_FUNCTIONS:
            raise ValueError(f"Unknown job kind: {kind}")
        completed = JOB_FUNCTIONS[kind](request, workdir, emit_event, token)
    except ParamError as exc:
        emit_event(RunEvent(EVENT_ERROR, str(exc), payload={"errors": exc.errors}))
        return
    except Exception as exc:  # noqa: BLE001 - reported to the UI
        # The traceback keeps the full paths: the server logs it and never sends it (#501).
        emit_event(RunEvent(EVENT_ERROR, error_text(exc), payload={"traceback": traceback.format_exc()}))
        return
    if completed:
        emit_event(RunEvent(EVENT_DONE, "Finished."))
    else:
        emit_event(RunEvent(EVENT_CANCELLED, "Cancelled."))


def run_job(
    kind: str,
    request: dict[str, Any],
    workdir: str | None,
    event_queue,
    cancel_event,
    skip_time,
    machine: dict[str, Any] | None = None,
) -> None:
    """Process target: bridge execute_job to a multiprocessing queue."""

    from sat_core.parallel import exit_when_parent_dies

    exit_when_parent_dies()
    token = RunToken(cancel_event, skip_time=skip_time)
    execute_job(kind, request, workdir, event_queue.put, token, machine)
