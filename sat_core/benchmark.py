"""
Generic benchmark engine.

A benchmark request says which problem(s) to generate, over which parameter
grid, and which solvers to run on every generated instance:

    {
      "problems": ["graph_coloring"],
      "segments": [{"graph_mode": "gnp", "nodes": "10,20", "probability": [0.1, 0.3], "colors": 3}],
      "solvers": [{"solver": "cdcl"}, {"solver": "walksat", "options": {"noise": 0.4}}],
      "repeats": 3,
      "timeout": 30,
      "rules": [{"solver": "dpll", "action": "cap", "min_variables": 200, "seconds": 10}],
      "seed": 1
    }

- A segment is one parameter grid. Sweepable fields may hold lists or range
  strings ("1..20", "0.1..0.5:0.1"); the cases are their cartesian product.
  Several segments let one benchmark cover grids that are not rectangular.
- Several graph problems may be listed together (a "graph suite"): they share
  the graph fields, so every problem sees exactly the same graphs.
- repeats run each case again on the same formula. Each run of a solver with a
  random_seed option gets its own solver seed, derived so that the same request
  gives the same seeds, and its row records it (run_options, ADR 0019). More
  instances come from a wider seed range.
- The same solver may appear several times with different options (to
  compare heuristics); each entry gets its own label.
- "simplify": ["off", "basic", "all"] runs every solver entry once per value,
  each with other switches of "Simplify the formula" (SIMPLIFY_VALUES_FIELD).
  "best" is the solver's own default; equal to another value, it adds no run.
- rules cap the timeout of, or skip, a solver once the formula has at least
  min_variables variables (see ProblemInstance.size_variables).
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
import json
import math
import os
import re
import sys
import time
from typing import Any, Iterator

from problems import get_problem
from problems.base import ProblemSpec
from sat_core.answers import judge_answer
from sat_core.cnf_features import cnf_features
from sat_core.models import (
    ENCODING_FAILED,
    STATUS_CANCELLED,
    STATUS_ERROR,
    STATUS_SKIPPED,
    BenchmarkRow,
)
from sat_core.params import ParamError, non_default_params, refuse_broken_character, sweep_candidates
from sat_core.runtime import (
    EVENT_CNF_FEATURES,
    EVENT_LOG,
    EVENT_PLAN,
    EVENT_PROGRESS,
    EVENT_ROW,
    RunToken,
    cancel_requested,
    emit,
    skip_requested,
)
from sat_core.seeds import fresh_seed, solver_run_seed
from sat_core.solver_registry import (
    LOG_LEVELS,
    SIMPLIFY_FIELD,
    SIMPLIFY_FIELDS,
    SIMPLIFY_VALUES_FIELD,
    SOLVER_PYTHON_ENV,
    get_solver,
    options_summary,
    parse_interpreter,
    run_solver,
    simplify_switches,
)


MAX_BENCHMARK_RUNS = 200_000
MAX_ROW_DECODED_CHARS = 16_000
DEFAULT_TIMEOUT = 30.0
# What the solver child adds to a run's stats (sat_core/solver_process.py); a row keeps them only
# when the request asked to measure memory.
MEMORY_STATS = ("baseline_memory_mb", "peak_memory_mb")

# Default safety net for the recursive DPLL baseline on larger formulas.
# Presets and new benchmarks start with it; it can be edited or removed.
DPLL_FALLBACK_RULE = {"solver": "dpll", "action": "cap", "min_variables": 200, "seconds": 10.0}


@dataclass
class SolverRun:
    solver: str
    options: dict[str, Any]
    label: str
    # Its switches come from the request's `simplify`, so its rows store the options.
    from_simplify: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {"solver": self.solver, "options": self.options, "label": self.label}


@dataclass
class LimitRule:
    solver: str
    action: str
    min_variables: int = 0
    seconds: float | None = None

    def matches(self, solver: str, size_variables: int) -> bool:
        return self.solver in ("*", solver) and size_variables >= self.min_variables

    def describe(self) -> str:
        who = "every solver" if self.solver == "*" else get_solver(self.solver).title
        when = f" when variables >= {self.min_variables}" if self.min_variables else ""
        if self.action == "skip":
            return f"skip {who}{when}"
        return f"cap {who} at {self.seconds:g} s{when}"

    def to_dict(self) -> dict[str, Any]:
        return {"solver": self.solver, "action": self.action, "min_variables": self.min_variables, "seconds": self.seconds}


@dataclass
class BenchmarkCase:
    index: int
    problem: str
    params: dict[str, Any]
    repeat: int
    segment: int
    label: str


@dataclass
class BenchmarkPlan:
    problems: list[str]
    cases: list[BenchmarkCase]
    solvers: list[SolverRun]
    rules: list[LimitRule]
    timeout: float | None
    repeats: int
    log_level: str
    seed: int
    title: str = ""
    normalized: dict[str, Any] = field(default_factory=dict)
    # Cases solved at the same time (1 = one after another, the default).
    workers: int = 1
    # Every run in its own solver child, with its memory in the row's stats (MEM-4). run_benchmark
    # switches the child on (solver_child_for_memory); run_case only decides what a row keeps.
    measure_memory: bool = False

    @property
    def total_runs(self) -> int:
        return len(self.cases) * len(self.solvers)

    def summary(self, sample: int = 20) -> dict[str, Any]:
        estimates = [estimate_case(case) for case in self.cases]
        known = [estimate for estimate in estimates if estimate]
        largest = max(known, key=lambda estimate: estimate["clauses"], default=None)
        return {
            "cases": len(self.cases),
            "runs": self.total_runs,
            "solvers": [solver.label for solver in self.solvers],
            "rules": [rule.describe() for rule in self.rules],
            "largest": largest,
            "total_clauses": sum(estimate["clauses"] for estimate in known) if known else None,
            "sample": [
                {"problem": case.problem, "label": case.label, "repeat": case.repeat, "estimate": estimates[index]}
                for index, case in enumerate(self.cases[:sample])
            ],
            "seed": self.seed,
            "workers": self.workers,
            "measure_memory": self.measure_memory,
        }


def estimate_case(case: BenchmarkCase) -> dict[str, int] | None:
    try:
        return get_problem(case.problem).estimate(case.params)
    except Exception:  # noqa: BLE001 - estimates are best effort
        return None


# ---------------------------------------------------------------------------
# Request parsing
# ---------------------------------------------------------------------------

def _parse_simplify(raw: Any) -> list[str] | None:
    """The values of the request's `simplify`, each once; None when it has none."""

    if raw is None:
        return None
    try:
        values = list(dict.fromkeys(sweep_candidates(SIMPLIFY_VALUES_FIELD, raw, True)))
    except ValueError as exc:
        raise ParamError({"simplify": str(exc)}) from None
    if not values:  # a text of commas only
        raise ParamError({"simplify": "needs at least one value"})
    return values


def _with_simplify(entries: list[SolverRun], values: list[str]) -> list[SolverRun]:
    """
    One run per solver entry and value of `simplify`; the label names the value when there are several.
    A solver whose "best" is another value of the list runs once for both, and the label names both.

    The labels stay distinct: those of the entries are, and no title holds the ", " before it.
    """

    titles = {choice.value: choice.label.lower() for choice in SIMPLIFY_VALUES_FIELD.choices}
    runs = []
    for entry in entries:
        best = get_solver(entry.solver).best_simplify
        for value in dict.fromkeys(best if value == "best" else value for value in values):
            title = titles[value]
            if value == best and "best" in values:
                title = f"{title} ({titles['best']})" if value in values else titles["best"]
            label = entry.label if len(values) == 1 else f"{entry.label}, {title}"
            runs.append(SolverRun(entry.solver, {**entry.options, **simplify_switches(value)}, label, from_simplify=True))
    return runs


def _parse_solvers(raw_solvers: Any, has_simplify: bool) -> list[SolverRun]:
    """The solver entries of a request. With `simplify` in the request, their options lack the switches it sets."""

    switches = {field.name for field in SIMPLIFY_FIELDS}
    if not isinstance(raw_solvers, list) or not raw_solvers:
        raise ParamError({"solvers": "select at least one solver"})
    runs = []
    for index, raw in enumerate(raw_solvers):
        if isinstance(raw, str):
            raw = {"solver": raw}
        if not isinstance(raw, dict) or "solver" not in raw:
            raise ParamError({f"solvers.{index}": "needs a solver key"})
        try:
            spec = get_solver(raw["solver"])
        except ValueError as exc:
            raise ParamError({f"solvers.{index}.solver": str(exc)}) from None
        options = raw.get("options")
        if options is None or isinstance(options, dict):
            if not has_simplify:
                # Off whatever the solver's default is, so that an older benchmark keeps its results.
                options = {SIMPLIFY_FIELD.name: False, **(options or {})}
            elif given := switches.intersection(options or {}):
                raise ParamError({f"solvers.{index}.options.{name}": "is set by simplify, for every solver" for name in given})
        try:
            options = spec.parse_options(options)
        except ParamError as exc:
            raise exc.under(f"solvers.{index}.options") from None
        label = str(raw.get("label") or "").strip()
        refuse_broken_character(f"solvers.{index}.label", label)
        runs.append(SolverRun(spec.key, options, label))

    # Give every entry a distinct label: "CDCL", or "CDCL (branching=MOMS)"
    # when the same solver appears more than once.
    counts: dict[str, int] = {}
    for run in runs:
        counts[run.solver] = counts.get(run.solver, 0) + 1
    seen: set[str] = set()
    for run in runs:
        spec = get_solver(run.solver)
        if not run.label:
            run.label = spec.title
            if counts[run.solver] > 1:
                run.label = f"{spec.title} ({options_summary(spec, run.options)})"
        base, suffix = run.label, 2
        while run.label in seen:
            run.label = f"{base} #{suffix}"
            suffix += 1
        seen.add(run.label)
        if has_simplify:
            run.options = {name: value for name, value in run.options.items() if name not in switches}
    return runs


def _parse_rules(raw_rules: Any) -> list[LimitRule]:
    if raw_rules is None:
        return []
    if not isinstance(raw_rules, list):
        raise ParamError({"rules": "must be a list"})
    rules = []
    for index, raw in enumerate(raw_rules):
        prefix = f"rules.{index}"
        if not isinstance(raw, dict):
            raise ParamError({prefix: "must be an object"})
        solver = str(raw.get("solver", "*"))
        if solver != "*":
            try:
                solver = get_solver(solver).key
            except ValueError as exc:
                raise ParamError({f"{prefix}.solver": str(exc)}) from None
        action = raw.get("action", "cap")
        if action not in ("cap", "skip"):
            raise ParamError({f"{prefix}.action": "must be cap or skip"})
        try:
            min_variables = int(raw.get("min_variables") or 0)
        except (TypeError, ValueError, OverflowError):
            raise ParamError({f"{prefix}.min_variables": "must be a whole number"}) from None
        if min_variables < 0:
            raise ParamError({f"{prefix}.min_variables": "must not be negative"})
        seconds: Any = raw.get("seconds")
        if action == "cap":
            try:
                seconds = float(seconds)
            except (TypeError, ValueError, OverflowError):
                raise ParamError({f"{prefix}.seconds": "a cap needs a time in seconds"}) from None
            if not math.isfinite(seconds):
                raise ParamError({f"{prefix}.seconds": "must be a finite number"})
            if seconds < 0:
                raise ParamError({f"{prefix}.seconds": "must not be negative"})
        else:
            seconds = None
        rules.append(LimitRule(solver, action, min_variables, seconds))
    return rules


def parse_timeout(raw: Any) -> float | None:
    """A timeout in seconds; blank means none. Shared by benchmarks, solve jobs and the API."""

    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    try:
        timeout = float(raw)
    except (TypeError, ValueError, OverflowError):
        raise ParamError({"timeout": "must be a number of seconds"}) from None
    if not math.isfinite(timeout):
        raise ParamError({"timeout": "must be a finite number"})
    if timeout < 0:
        raise ParamError({"timeout": "must not be negative"})
    return timeout


def max_workers() -> int:
    """Parallel benchmark runs are capped at the number of CPU cores."""

    return max(1, os.cpu_count() or 1)


def _parse_workers(raw: Any) -> int:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return 1
    try:
        workers = int(raw)
    except (TypeError, ValueError, OverflowError):
        raise ParamError({"workers": "must be a whole number"}) from None
    limit = max_workers()
    if workers < 1 or workers > limit:
        raise ParamError({"workers": f"must be between 1 and {limit} (the CPU cores of this machine)"})
    return workers


def _parse_measure_memory(raw: Any) -> bool:
    # Only a real boolean: "false" or 0 read as true by bool() would measure when the user said not to.
    if raw is None:
        return False
    if not isinstance(raw, bool):
        raise ParamError({"measure_memory": "must be true or false"})
    return raw


def _graph_signature(spec: ProblemSpec, params: dict[str, Any]) -> str:
    graph_values = {field.name: params.get(field.name) for field in spec.fields if field.group == "graph"}
    return json.dumps(graph_values, sort_keys=True, default=str)


@dataclass
class _Expansion:
    """What expanding a request's problems and grids gives, with the inputs it settled."""

    cases: list[BenchmarkCase]
    specs: list[ProblemSpec]
    segments: list[Any]
    repeats: int
    seed: int


def parse_cases(raw: dict[str, Any], validate: bool = True) -> list[BenchmarkCase]:
    """The cases of a benchmark request, without looking at its solvers or rules.

    The order is part of the contract: it sets every row index. A request
    without a seed gets a fresh one, so a caller that needs the same cases
    again passes a saved (normalized) request, which always carries its seed.
    """
    return _expand_cases(raw, validate=validate).cases


def case_from_row(row: dict[str, Any]) -> BenchmarkCase | None:
    """
    The case of a stored row of a graph problem, from the row's own parameters; None for another problem.

    The row's case_index does not hold for a graph suite: a field that one problem gains later can already
    be swept for another one, and the saved request then makes other cases. A field that the row does not
    name gets its default. The rows of other problems can shorten a value (a pasted formula), but those
    problems run alone, so their case_index holds.
    """

    spec = get_problem(row["problem"])
    if not spec.graph_based:
        return None
    params = dict(row["params"])
    # Set after the parse, which refuses the negative seed that an old job can have.
    seed = {"seed": params.pop("seed")} if "seed" in params else {}
    return BenchmarkCase(row["case_index"], spec.key, {**spec.expand(params, False)[0], **seed}, row["repeat"], 0, row["case_label"])


def _expand_cases(raw: dict[str, Any], solver_count: int = 1, validate: bool = True) -> _Expansion:
    if not isinstance(raw, dict):
        raise ParamError({"_": "the benchmark request must be an object"})

    problem_keys = raw.get("problems") or ([raw["problem"]] if raw.get("problem") else [])
    if not isinstance(problem_keys, list) or not problem_keys:
        raise ParamError({"problems": "select a problem"})
    specs = []
    for key in problem_keys:
        try:
            specs.append(get_problem(key))
        except ValueError as exc:
            raise ParamError({"problems": str(exc)}) from None
    if len(specs) != len({spec.key for spec in specs}):
        raise ParamError({"problems": "each problem can be selected once"})
    if len(specs) > 1 and not all(spec.graph_based for spec in specs):
        raise ParamError({"problems": "only graph problems can be benchmarked together"})

    segments = raw.get("segments")
    if segments is None:
        segments = [raw.get("params") or {}]
    if not isinstance(segments, list) or not segments:
        raise ParamError({"segments": "add at least one parameter grid"})

    try:
        repeats = int(raw.get("repeats", 1))
    except (TypeError, ValueError, OverflowError):
        raise ParamError({"repeats": "must be a whole number"}) from None
    if repeats < 1 or repeats > 1000:
        raise ParamError({"repeats": "must be between 1 and 1000"})

    base_seed = raw.get("seed")
    if base_seed is None or (isinstance(base_seed, str) and not base_seed.strip()):
        base_seed = fresh_seed()
    try:
        base_seed = int(base_seed)
    except (TypeError, ValueError, OverflowError):
        raise ParamError({"seed": "must be a whole number"}) from None
    if validate and base_seed < 0:  # as coerce does for a seed field; a job stored before the check still rebuilds
        raise ParamError({"seed": "must be a non-negative integer"})

    cases: list[BenchmarkCase] = []
    for segment_index, segment in enumerate(segments):
        if not isinstance(segment, dict):
            raise ParamError({f"segments.{segment_index}": "must be an object"})
        field_names = {field.name for spec in specs for field in spec.fields}
        unknown = [name for name in segment if name not in field_names]
        if unknown:
            raise ParamError({f"segments.{segment_index}.{name}": "unknown parameter" for name in unknown})

        # expanded[problem_index] = list of parameter dicts for that problem
        expanded = []
        for spec in specs:
            own = {name: value for name, value in segment.items() if any(f.name == name for f in spec.fields)}
            try:
                expanded.append(spec.expand(own, validate))
            except ParamError as exc:
                raise exc.under(f"segments.{segment_index}") from None

        def with_seed(spec: ProblemSpec, params: dict[str, Any]) -> dict[str, Any]:
            if spec.has_visible_seed(params) and params.get("seed") is None:
                return {**params, "seed": base_seed}
            return params

        if len(specs) == 1:
            spec = specs[0]
            for params in expanded[0]:
                for repeat in range(1, repeats + 1):
                    case_params = with_seed(spec, params)
                    cases.append(BenchmarkCase(0, spec.key, case_params, repeat, segment_index, spec.case_label(case_params)))
        else:
            # Group by graph so every problem runs on a graph before moving on.
            groups: dict[str, list[tuple[int, dict[str, Any]]]] = {}
            for problem_index, spec in enumerate(specs):
                for params in expanded[problem_index]:
                    groups.setdefault(_graph_signature(spec, params), []).append((problem_index, params))
            for members in groups.values():
                for repeat in range(1, repeats + 1):
                    for problem_index, params in members:
                        spec = specs[problem_index]
                        case_params = with_seed(spec, params)
                        cases.append(BenchmarkCase(0, spec.key, case_params, repeat, segment_index, spec.case_label(case_params)))

        # Stops a huge grid early. parse_cases counts one run per case, the
        # least a case can cost; parse_request passes the real solver count.
        if len(cases) * solver_count > MAX_BENCHMARK_RUNS:
            raise ParamError({"_": f"more than {MAX_BENCHMARK_RUNS:,} solver runs; narrow the grid"})

    for index, case in enumerate(cases):
        case.index = index
    return _Expansion(cases, specs, segments, repeats, base_seed)


# Every top-level key parse_request and _expand_cases read: the import and Rerun drop the others
# (sat_web.api.clean_benchmark_request). "problem" and "params" are the one-problem, one-grid shorthand.
def default_title(problem_titles: list[str], cases: int, solvers: int) -> str:
    """The title of a benchmark job started without one ("N-Queens: 3 cases x 2 solvers")."""

    return f"{' + '.join(problem_titles)}: {cases} cases x {solvers} solvers"


# A title of default_title's shape: the server made it, so it says nothing about an edited copy (#480).
DEFAULT_TITLE_PATTERN = re.compile(r".+: \d+ cases x \d+ solvers")


BENCHMARK_REQUEST_KEYS = frozenset({
    "problems", "problem", "segments", "params", "solvers", "repeats", "timeout", "rules",
    "simplify", "log_level", "seed", "title", "workers", "interpreter", "measure_memory", "imported_from",
})
# The keys _parse_solvers reads from one solver entry, and _parse_rules from one limit rule.
SOLVER_ENTRY_KEYS = frozenset({"solver", "options", "label"})
LIMIT_RULE_KEYS = frozenset({"solver", "action", "min_variables", "seconds"})


def _parse_imported_from(raw: Any) -> dict[str, Any]:
    """Check the origin a manifest import records (plan benchmark-import-manifest, MUST 10)."""

    def fail(message: str) -> ParamError:
        return ParamError({"imported_from": message})

    if not isinstance(raw, dict) or set(raw) != {"label", "id", "exported_at", "fingerprint", "dropped"}:
        raise fail("must be an object with label, id, exported_at, fingerprint and dropped")
    if not isinstance(raw["label"], str):
        raise fail("label must be text")
    # bool is an int in Python, but true is no job id.
    if raw["id"] is not None and (not isinstance(raw["id"], int) or isinstance(raw["id"], bool)):
        raise fail("id must be a whole number or null")
    for key in ("exported_at", "fingerprint"):
        if raw[key] is not None and not isinstance(raw[key], str):
            raise fail(f"{key} must be text or null")
    if not isinstance(raw["dropped"], list) or not all(isinstance(path, str) for path in raw["dropped"]):
        raise fail("dropped must be a list of setting paths")
    return dict(raw)


def parse_request(raw: dict[str, Any]) -> BenchmarkPlan:
    if not isinstance(raw, dict):
        raise ParamError({"_": "the benchmark request must be an object"})

    # The cheap checks come before the grid is expanded.
    log_level = raw.get("log_level", "normal")
    if log_level not in LOG_LEVELS:
        raise ParamError({"log_level": f"must be one of {', '.join(LOG_LEVELS)}"})
    title = str(raw.get("title") or "")
    refuse_broken_character("title", title)
    workers = _parse_workers(raw.get("workers", 1))
    simplify = _parse_simplify(raw.get("simplify"))
    entries = _parse_solvers(raw.get("solvers"), simplify is not None)
    solvers = entries if simplify is None else _with_simplify(entries, simplify)
    rules = _parse_rules(raw.get("rules"))
    timeout = parse_timeout(raw.get("timeout", DEFAULT_TIMEOUT))
    interpreter = parse_interpreter(raw)
    measure_memory = _parse_measure_memory(raw.get("measure_memory"))
    imported_from = _parse_imported_from(raw["imported_from"]) if "imported_from" in raw else None

    expansion = _expand_cases(raw, len(solvers))

    normalized = {
        "problems": [spec.key for spec in expansion.specs],
        "segments": expansion.segments,
        "solvers": [entry.to_dict() for entry in entries],
        "repeats": expansion.repeats,
        "timeout": timeout,
        "rules": [rule.to_dict() for rule in rules],
        "log_level": log_level,
        "seed": expansion.seed,
        "title": title,
        "workers": workers,
        "interpreter": interpreter,
        "measure_memory": measure_memory,
    }
    # Only a request that has one of these carries it, so every other saved request stays as it was.
    if simplify is not None:
        normalized["simplify"] = simplify
    if imported_from is not None:
        normalized["imported_from"] = imported_from
    return BenchmarkPlan(
        problems=[spec.key for spec in expansion.specs],
        cases=expansion.cases,
        solvers=solvers,
        rules=rules,
        timeout=timeout,
        repeats=expansion.repeats,
        log_level=log_level,
        seed=expansion.seed,
        title=title,
        normalized=normalized,
        workers=workers,
        measure_memory=measure_memory,
    )


# ---------------------------------------------------------------------------
# Running
# ---------------------------------------------------------------------------

def display_params(params: dict[str, Any], spec: ProblemSpec | None = None) -> dict[str, Any]:
    """
    Parameters for rows and exports: only fields visible for these values
    (no G(n,p) probability on a manual graph), without bulky payloads such as
    CNF text.
    """

    if spec is not None:
        visible = {field.name for field in spec.fields if field.visible(params)}
        params = {name: value for name, value in params.items() if name in visible}
    clean = {}
    for name, value in params.items():
        if isinstance(value, dict) and "text" in value:
            clean[name] = value.get("name") or f"{len(value['text'])} chars"
        else:
            clean[name] = value
    return clean


def _small(value: Any, optional_keys: tuple[str, ...] = ()) -> Any:
    if value is None:
        return None
    try:
        text = json.dumps(value)
    except (TypeError, ValueError):
        return None
    if len(text) <= MAX_ROW_DECODED_CHARS:
        return value
    if any(key in value for key in optional_keys):
        return _small({key: item for key, item in value.items() if key not in optional_keys})
    return None


def limits_for(plan: BenchmarkPlan, solver: str, size_variables: int) -> tuple[bool, float | None, str | None]:
    """Return (skip, timeout, rule description) for one solver run."""

    timeout = plan.timeout
    applied = []
    for rule in plan.rules:
        if not rule.matches(solver, size_variables):
            continue
        if rule.action == "skip":
            return True, timeout, rule.describe()
        assert rule.seconds is not None  # parsing refuses a cap without a time
        if timeout is None or rule.seconds < timeout:
            timeout = rule.seconds
            applied.append(rule.describe())
    return False, timeout, (applied[-1] if applied else None)


def run_options(plan: BenchmarkPlan, case: BenchmarkCase, solver: SolverRun) -> dict[str, Any]:
    """The options of one run: the entry's own, with the run's seed for a solver that has random_seed."""

    if not any(field.name == "random_seed" for field in get_solver(solver.solver).fields):
        return solver.options
    params = non_default_params(get_problem(case.problem).fields, case.params)
    seed = solver_run_seed(solver.options.get("random_seed"), plan.seed, case.problem, params, case.repeat)
    return {**solver.options, "random_seed": seed}


def _row(case, instance, spec, solver, index, **values) -> BenchmarkRow:
    defaults = dict(
        index=index,
        case_index=case.index,
        problem=case.problem,
        case_label=case.label,
        params=display_params(case.params, spec),
        repeat=case.repeat,
        solver=solver.solver,
        solver_label=solver.label,
        elapsed=0.0,
        variables=instance.variable_count if instance else 0,
        clauses=instance.clause_count if instance else 0,
        size_variables=instance.size_variables if instance else 0,
        expected=spec.expected_status(instance) if instance else None,
        solver_options=solver.options if solver.from_simplify else None,
    )
    defaults.update(values)
    return BenchmarkRow(**defaults)


@contextmanager
def solver_child_for_memory(plan: BenchmarkPlan) -> Iterator[None]:
    """
    While the plan runs, send every run to a solver child when it measures memory (MEM-4).

    A process's peak only ever grows, so a run's own peak exists only in a process
    that ran just that run. run_solver uses a child when WIZSAT_SOLVER_PYTHON is set;
    a job on PyPy has set it already (choose_solver_python), otherwise it is set here
    to this interpreter and removed afterwards. Pool workers are spawned inside, so
    they inherit it.
    """

    if not plan.measure_memory or os.environ.get(SOLVER_PYTHON_ENV, "").strip():
        yield
        return
    if not sys.executable:
        # Embedded or frozen Python: no path to start a child of, so no run could be measured.
        raise ParamError({"measure_memory": "this Python cannot start a copy of itself, so memory cannot be measured"})
    os.environ[SOLVER_PYTHON_ENV] = sys.executable
    try:
        yield
    finally:
        os.environ.pop(SOLVER_PYTHON_ENV, None)


def run_benchmark(
    plan: BenchmarkPlan,
    event_callback=None,
    cancel_token: RunToken | None = None,
) -> list[BenchmarkRow]:
    """
    Run every case of the plan with every solver and return the rows.

    With plan.workers == 1 the cases run one after another in this process.
    With more workers they run in a process pool (sat_core.parallel); the
    rows are the same, only their arrival order and the timings differ.

    A Stop returns the rows finished so far. No event says so here:
    execute_job sends the one final event of a job, from the missing rows.
    """

    rows: list[BenchmarkRow] = []
    total = plan.total_runs
    workers_text = f", {plan.workers} cases at a time" if plan.workers > 1 else ""
    emit(
        event_callback,
        EVENT_PLAN,
        f"Benchmark: {len(plan.cases)} cases x {len(plan.solvers)} solver entries = {total} runs{workers_text}",
        payload={"cases": len(plan.cases), "runs": total, "solvers": [solver.label for solver in plan.solvers]},
        current=0,
        total=total,
    )
    for rule in plan.rules:
        emit(event_callback, EVENT_LOG, f"Rule: {rule.describe()}")

    def add(row: BenchmarkRow) -> None:
        rows.append(row)
        emit(event_callback, EVENT_ROW, payload={"row": row.to_dict()}, current=len(rows), total=total)
        emit(event_callback, EVENT_PROGRESS, f"{len(rows)}/{total} runs", current=len(rows), total=total)

    with solver_child_for_memory(plan):
        if plan.workers > 1 and len(plan.cases) > 1:
            from sat_core.parallel import run_cases_in_pool

            run_cases_in_pool(plan, add, event_callback, cancel_token)
        else:
            for case in plan.cases:
                if not run_case(plan, case, add, event_callback, cancel_token):
                    break

    return rows


def run_case(plan: BenchmarkPlan, case: BenchmarkCase, add, event_callback=None, cancel_token: RunToken | None = None) -> bool:
    """
    Encode one case once and run every solver of the plan on that CNF.

    add(row) receives each finished row. Row indices are case.index *
    len(plan.solvers) + solver position, so they do not depend on the order
    in which cases finish. Returns False when the benchmark was cancelled.
    """

    # First: a Skip is for the cases that had started when the user pressed it (#850).
    if cancel_token is not None:
        cancel_token = cancel_token.for_case()
    if cancel_requested(cancel_token):
        return False

    spec = get_problem(case.problem)
    prefix = f"[{case.index + 1}/{len(plan.cases)}]"
    repeat_text = f" repeat {case.repeat}" if plan.repeats > 1 else ""
    emit(event_callback, EVENT_LOG, f"{prefix} {spec.title}: {case.label}{repeat_text}")
    first_index = case.index * len(plan.solvers)

    try:
        started = time.perf_counter()
        instance = spec.build(case.params)
        encode_seconds = time.perf_counter() - started
    except Exception as exc:  # noqa: BLE001 - one bad case must not stop the sweep
        message = str(exc) if isinstance(exc, ParamError) else f"{type(exc).__name__}: {exc}"
        emit(event_callback, EVENT_LOG, f"   encoding failed: {message}")
        for position, solver in enumerate(plan.solvers):
            add(_row(case, None, spec, solver, first_index + position, status=STATUS_ERROR, error=f"{ENCODING_FAILED}: {message}"))
        return True

    emit(
        event_callback,
        EVENT_LOG,
        f"   {instance.variable_count} variables, {instance.clause_count} clauses (encoded in {encode_seconds:.3f}s)",
    )
    # Once per case, before the first run and outside it: feature time is the features' cnf_seconds,
    # never part of a run's elapsed or timeout. A cancel stops them between passes; the case then ends
    # as a cancel during encoding does, with no row. A skip is not checked: skipped rows need the hash.
    features = cnf_features(instance, cancel_token, event_callback)
    if cancel_requested(cancel_token):
        return False
    emit(event_callback, EVENT_CNF_FEATURES, payload=features)
    cnf_sha256 = features["cnf_sha256"]

    def skip_rest(position: int) -> None:
        remaining = plan.solvers[position:]
        if remaining:
            emit(event_callback, EVENT_LOG, "   skip requested: remaining runs of this case are SKIPPED")
        for offset, skipped in enumerate(remaining):
            add(_row(case, instance, spec, skipped, first_index + position + offset, status=STATUS_SKIPPED, rule="skipped by user", cnf_sha256=cnf_sha256))

    for position, solver in enumerate(plan.solvers):
        index = first_index + position
        if cancel_requested(cancel_token):
            return False

        if skip_requested(cancel_token):
            skip_rest(position)
            return True

        skip, timeout, rule_text = limits_for(plan, solver.solver, instance.size_variables)
        if skip:
            emit(event_callback, EVENT_LOG, f"   {solver.label}: skipped ({rule_text})")
            add(_row(case, instance, spec, solver, index, status=STATUS_SKIPPED, rule=rule_text, timeout=timeout, cnf_sha256=cnf_sha256))
            continue

        options = run_options(plan, case, solver)
        result = run_solver(
            instance.clauses,
            solver.solver,
            options,
            timeout=timeout,
            log_level=plan.log_level,
            event_callback=event_callback,
            cancel_token=cancel_token,
            label=solver.label,
        )
        if result.status == STATUS_CANCELLED:
            return False

        verdict = judge_answer(spec, instance, result)
        # A run on PyPy is in a child anyway and the child reports its memory; without the option
        # the rows do not carry it, so what a row holds follows from the request alone.
        stats = result.stats if plan.measure_memory else {key: value for key, value in result.stats.items() if key not in MEMORY_STATS}

        add(
            _row(
                case,
                instance,
                spec,
                solver,
                index,
                status=result.status,
                elapsed=result.elapsed,
                verified=verdict.verified,
                check_errors=verdict.errors,
                stats=stats,
                timeout=timeout,
                rule="skipped by user" if result.status == STATUS_SKIPPED else rule_text,
                error=result.error,
                decoded=_small(verdict.decoded, spec.optional_answer_keys),
                cnf_sha256=cnf_sha256,
                solver_seed=None if result.status == STATUS_SKIPPED else options.get("random_seed"),
            )
        )

        if result.status == STATUS_SKIPPED:
            skip_rest(position + 1)
            return True

    return True
