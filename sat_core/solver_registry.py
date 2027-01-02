"""
Solver registry.

Each SolverSpec declares its options as ParamFields (so the web UI can render
them) and knows how to call the underlying algorithm in solvers/. run_solver
is the single entry point used by jobs and benchmarks: it applies timeouts,
simplifies the formula first when the options say so, emits start/finish logs, turns solver exceptions into an ERROR status instead
of crashing the whole job, and strips bulky internals from the stats.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
import os
import time
from typing import Any, Callable

from sat_core.models import (
    STATUS_CANCELLED,
    STATUS_ERROR,
    STATUS_SAT,
    STATUS_SKIPPED,
    STATUS_TIMEOUT,
    STATUS_UNKNOWN,
    STATUS_UNSAT,
    SolveResult,
)
from sat_core.params import Choice, ParamError, ParamField, check_field_order, parse_params
from sat_core.runtime import (
    EVENT_LOG,
    CancellationError,
    RunToken,
    cancellation_status,
    collector_skips_formula,
    emit,
    stop_requested,
)
from solvers.cdcl import cdcl
from solvers.dpll import dpll
from solvers.preprocess import Simplified, simplify
from solvers.walksat import DEFAULT_ADAPTIVE_CB, DEFAULT_MAX_FLIPS, DEFAULT_MAX_TRIES, DEFAULT_NOISE, walksat


LOG_LEVELS = ("normal", "periodic", "debug")

# The interpreter that runs every solver, in a child process
# (sat_core/solver_process.py). Unset or empty: solvers run in this process.
SOLVER_PYTHON_ENV = "WIZSAT_SOLVER_PYTHON"
# The request field that picks the interpreter of one job (INTERP-2): the setting above only
# says where PyPy is; a job runs on PyPy when its request says "pypy".
INTERPRETERS = ("python", "pypy")

# A runner is called as runner(clauses, options, log_options, event_callback, token, hand_over=False).
# log_options holds log settings only; hand_over is a run setting that only CDCL uses (OPT-10).
Runner = Callable[..., tuple[Any, dict[str, Any]]]


@dataclass(frozen=True)
class SolverSpec:
    key: str
    title: str
    complete: bool
    summary: str
    description: str
    fields: tuple[ParamField, ...]
    runner: Runner
    progress_interval: int = 1000
    simplify: bool = False  # the solver's own default of the switch Simplify first
    # The value of SIMPLIFY_VALUES_FIELD that this switch alone gives: the defaults of the other two.
    simplify_setting: str = "all"

    @property
    def best_simplify(self) -> str:
        """What "best" in SIMPLIFY_VALUES_FIELD means for this solver: its measured default (PRE-8)."""

        return self.simplify_setting if self.simplify else "off"

    def parse_options(self, options: dict[str, Any] | None) -> dict[str, Any]:
        return parse_params(self.fields, options)

    def default_options(self) -> dict[str, Any]:
        return self.parse_options({})

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "title": self.title,
            "complete": self.complete,
            "summary": self.summary,
            "description": self.description,
            "fields": [field.to_dict() for field in self.fields],
        }


# ---------------------------------------------------------------------------
# Option schemas
# ---------------------------------------------------------------------------

# register_solver puts these three before the fields of every solver, with the solver's own defaults.
SIMPLIFY_FIELD = ParamField(
    "simplify",
    "Simplify first",
    "bool",
    default=False,
    group="simplify",
    help=(
        "Makes the formula smaller before the solver starts: applies forced values and drops clauses that are "
        "true anyway. The answer stays correct for the original formula. Helps most on problems with givens, "
        "such as Sudoku. Its time counts in the run."
    ),
)
PROBING_FIELD = ParamField(
    "simplify_probing",
    "Probing",
    "bool",
    default=True,
    group=SIMPLIFY_FIELD.group,
    show_if=((SIMPLIFY_FIELD.name, (True,)),),
    help=(
        "Tries each value for a moment. When one leads to a contradiction, the opposite must be true. "
        "Finds more forced values, but takes longer on big formulas."
    ),
)
ELIMINATION_FIELD = ParamField(
    "simplify_elimination",
    "Elimination",
    "bool",
    default=True,
    group=SIMPLIFY_FIELD.group,
    show_if=PROBING_FIELD.show_if,
    help=(
        "Removes variables by combining their clauses, when that does not make the formula larger. Can halve the "
        "number of variables, but the clauses that stay get longer, which can slow down DPLL, WalkSAT and ProbSAT."
    ),
)

SIMPLIFY_FIELDS = (SIMPLIFY_FIELD, PROBING_FIELD, ELIMINATION_FIELD)

# How a benchmark sets the three switches: one value for all solvers, or several to compare. Every solver
# entry runs once per value (sat_core/benchmark.py).
SIMPLIFY_VALUES_FIELD = ParamField(
    "simplify",
    "Simplify the formula",
    "choice",
    default="off",
    sweepable=True,
    choices=(
        Choice("off", "Off", "The solver gets the formula as the encoder wrote it. Tick it too, to see what simplifying saves."),
        Choice("basic", "Basic", SIMPLIFY_FIELD.help),
        Choice("probing", "Basic + Probing", f"Basic, then Probing. {PROBING_FIELD.help}"),
        Choice("elimination", "Basic + Elimination", f"Basic, then Elimination. {ELIMINATION_FIELD.help}"),
        Choice("all", "Basic + Probing + Elimination", "All three steps. Usually removes the most, and takes the longest."),
        Choice(
            "best",
            "Best for each solver",
            "The setting that was measured best for the solver, which is also its default on the Solve page. Off for a solver "
            "that gains too little. When you tick the same setting too, the solver runs once for both.",
        ),
    ),
    help="Every solver runs once for each value you tick, on the same formula.",
)
# The switches of each value, in the order of SIMPLIFY_FIELDS. "best" stands for another one: SolverSpec.best_simplify.
_SIMPLIFY_VALUES = {
    "off": (False, False, False),
    "basic": (True, False, False),
    "probing": (True, True, False),
    "elimination": (True, False, True),
    "all": (True, True, True),
}


def simplify_switches(value: str) -> dict[str, bool]:
    """The solver options that a value of SIMPLIFY_VALUES_FIELD stands for; not "best", which each solver has its own for."""

    return {field.name: on for field, on in zip(SIMPLIFY_FIELDS, _SIMPLIFY_VALUES[value], strict=True)}


CDCL_BRANCHING = {
    "vsids": "VSIDS",
    "frequent": "Most frequent",
    "moms": "MOMS",
    "dlis": "DLIS",
    "random": "Random",
}
CDCL_PHASES = {
    "positive": "Positive first",
    "negative": "Negative first",
    "polarity": "Polarity based",
    "random": "Random",
}

CDCL_FIELDS = (
    ParamField(
        "branching",
        "Branching heuristic",
        "choice",
        default="vsids",
        choices=(
            Choice("vsids", "VSIDS", "Pick the most active variable; activity is bumped by conflicts."),
            Choice("frequent", "Most frequent", "Static: the variable with most occurrences."),
            Choice("moms", "MOMS", "Maximum occurrences in the shortest unresolved clauses."),
            Choice("dlis", "DLIS", "The literal that satisfies the most unresolved clauses."),
            Choice("random", "Random", "Uniform random unassigned variable (baseline)."),
        ),
        help="How CDCL chooses the next decision variable.",
    ),
    ParamField(
        "phase",
        "Initial phase",
        "choice",
        default="positive",
        choices=(
            Choice("positive", "Positive first", "Try True first (encoders use positive literals for choices)."),
            Choice("negative", "Negative first", "Try False first."),
            Choice("polarity", "Polarity based", "Use the more frequent polarity of each variable."),
            Choice("random", "Random", "Random value for every decision."),
        ),
        help="Value tried first for a variable that had no value yet. Later decisions try its target phase or its last value.",
    ),
    ParamField(
        "target_phases",
        "Target phases",
        "bool",
        default=True,
        help=(
            "A decision first tries the value that the variable had in the longest assignment without a conflict so far. "
            "This leads the search back to where it came closest to a solution."
        ),
        show_if=(("branching", ("vsids", "frequent", "moms", "random")), ("phase", ("positive", "negative", "polarity"))),
        advanced=True,
    ),
    ParamField(
        "restarts",
        "Restarts",
        "bool",
        default=True,
        help="Now and then drop all decisions and start again, keeping learned clauses and scores.",
    ),
    ParamField(
        "restart_strategy",
        "Restart schedule",
        "choice",
        default="luby",
        choices=(
            Choice("luby", "Luby", "Restart after 1, 1, 2, 1, 1, 2, 4, ... times the interval: mostly short runs, a few long ones."),
            Choice("fixed", "Fixed", "Restart after the same number of conflicts every time."),
        ),
        show_if=(("restarts", (True,)),),
        advanced=True,
    ),
    ParamField(
        "restart_interval",
        "Restart interval",
        "int",
        default=100,
        minimum=1,
        unit="conflicts",
        help="Conflicts per restart (the unit of the Luby schedule).",
        show_if=(("restarts", (True,)),),
        advanced=True,
    ),
    ParamField(
        "clause_deletion",
        "Clean up learned clauses",
        "bool",
        default=True,
        help="Periodically delete half of the weak learned clauses (high LBD, long, unused) so propagation stays fast.",
        advanced=True,
    ),
    ParamField(
        "learned_limit",
        "Learned clause limit",
        "int",
        default=None,
        optional=True,
        minimum=1,
        placeholder="automatic",
        help="A fixed cap instead of the automatic cleanup: when exceeded, the weakest clauses are deleted down to half of it.",
        show_if=(("clause_deletion", (True,)),),
        advanced=True,
    ),
    ParamField(
        "minimise_learned",
        "Minimise learned clauses",
        "bool",
        default=True,
        help="Remove each literal of a learned clause that its other literals imply. Shorter clauses are read faster and force values sooner.",
        advanced=True,
    ),
    ParamField(
        "bump_reasons",
        "Reason bumping",
        "bool",
        default=False,
        help=(
            "After a conflict, VSIDS also raises the scores of the variables that led to the learned clause, up to two steps back. "
            "It makes Clique faster and N-Queens much slower."
        ),
        show_if=(("branching", ("vsids",)),),
        advanced=True,
    ),
    ParamField(
        "random_seed",
        "Random seed",
        "seed",
        default=None,
        optional=True,
        placeholder="random",
        benchmark_placeholder="from the benchmark seed",
        help="Makes Random branching and Random phase reproducible.",
        advanced=True,
    ),
)

_BUDGET_FIELDS = (
    ParamField(
        "max_tries",
        "Max tries",
        "int",
        default=DEFAULT_MAX_TRIES,
        minimum=1,
        maximum=1_000_000,
        help="Random restarts: each try starts again from a fresh random assignment.",
    ),
    ParamField(
        "max_flips",
        "Max flips per try",
        "int",
        default=DEFAULT_MAX_FLIPS,
        minimum=1,
        maximum=1_000_000_000,
        help="Flips before giving up on a try. Tries x flips is the whole budget; then the answer is UNKNOWN.",
    ),
)
_LOCAL_SEARCH_SEED = ParamField(
    "random_seed",
    "Random seed",
    "seed",
    default=None,
    optional=True,
    placeholder="random",
    benchmark_placeholder="from the benchmark seed",
    help="Makes the local search reproducible.",
    advanced=True,
)

WALKSAT_FIELDS = _BUDGET_FIELDS + (
    ParamField(
        "noise",
        "Noise",
        "float",
        default=DEFAULT_NOISE,
        minimum=0.0,
        maximum=1.0,
        step=0.05,
        help=(
            "When no free move exists, the probability of flipping a random variable of the clause "
            "instead of the one that breaks the fewest clauses. 0.567 works best on random 3-SAT. "
            "With Adaptive noise on, this is only the value at the start of each try."
        ),
    ),
    ParamField(
        "adaptive_noise",
        "Adaptive noise",
        "bool",
        default=True,
        help=(
            "Tune the noise during the run, starting from the noise above. It rises when the number of "
            "false clauses stops falling, and goes down when it falls again. Turn it off to keep the noise fixed."
        ),
    ),
    _LOCAL_SEARCH_SEED,
)

PROBSAT_FIELDS = _BUDGET_FIELDS + (
    ParamField(
        "cb",
        "Break exponent cb",
        "float",
        default=None,
        optional=True,
        minimum=0.1,
        maximum=20.0,
        step=0.1,
        placeholder="automatic",
        help=(
            "How strongly low-break variables are preferred. Blank chooses from the formula: (0.9 + break)^-2.06 "
            "when the longest clause has up to 3 literals, else cb^-break with cb = 3.0 to 5.4 by its length. From 7 literals on, "
            "most encoded problems get their own cb from 3 to 20: higher for a longer clause, lower for more helper variables. "
            "With Adaptive cb on, this is only the value at the start of each try."
        ),
        advanced=True,
    ),
    ParamField(
        "adaptive_cb",
        "Adaptive cb",
        "bool",
        default=DEFAULT_ADAPTIVE_CB,
        help=(
            "Tune cb during the run, between a quarter and 4 times its start value, but not below 1. It goes down (more random) when the number of "
            "false clauses stops falling, and up (greedier) when it falls again. Does nothing when no clause has more than 3 literals."
        ),
    ),
    _LOCAL_SEARCH_SEED,
)

for _fields in (CDCL_FIELDS, WALKSAT_FIELDS, PROBSAT_FIELDS):
    check_field_order(_fields)


# ---------------------------------------------------------------------------
# Runners: translate typed options into the solvers' option dicts
# ---------------------------------------------------------------------------

def _run_cdcl(clauses, options, log_options, event_callback, token, hand_over=False):
    solver_options = dict(log_options)
    solver_options.update(
        {
            "hand_over": hand_over,
            "branching": CDCL_BRANCHING[options["branching"]],
            "initial_phase": CDCL_PHASES[options["phase"]],
            "target_phases": options["target_phases"],
            "restarts": options["restarts"],
            "restart_strategy": options["restart_strategy"],
            "restart_interval": options["restart_interval"],
            "clause_deletion": options["clause_deletion"],
            "learned_clause_limit": options["learned_limit"] if options["clause_deletion"] else None,
            "minimise_learned": options["minimise_learned"],
            "bump_reasons": options["bump_reasons"],
            "random_seed": options["random_seed"],
        }
    )
    return cdcl(
        clauses,
        return_stats=True,
        event_callback=event_callback,
        cancel_token=token,
        options=solver_options,
    )


def _run_dpll(clauses, options, log_options, event_callback, token, hand_over=False):
    return dpll(
        clauses,
        cancel_token=token,
        return_stats=True,
        event_callback=event_callback,
        options=dict(log_options),
    )


def _local_search_runner(selection_mode: str) -> Runner:
    def run(clauses, options, log_options, event_callback, token, hand_over=False):
        solver_options = dict(log_options)
        solver_options.update(options)
        solver_options["selection_mode"] = selection_mode
        return walksat(
            clauses,
            return_stats=True,
            event_callback=event_callback,
            cancel_token=token,
            options=solver_options,
        )

    return run


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

_SOLVERS: dict[str, SolverSpec] = {}


def register_solver(spec: SolverSpec) -> SolverSpec:
    if spec.key in _SOLVERS:
        raise ValueError(f"Solver {spec.key} is already registered")
    _, *steps = _SIMPLIFY_VALUES[spec.simplify_setting]
    switches = [replace(field, default=on) for field, on in zip(SIMPLIFY_FIELDS, (spec.simplify, *steps), strict=True)]
    spec = replace(spec, fields=(*switches, *spec.fields))
    check_field_order(spec.fields)
    _SOLVERS[spec.key] = spec
    return spec


def _normalise_key(name: str) -> str:
    return "".join(char for char in str(name).lower() if char.isalnum())


def get_solver(name: str) -> SolverSpec:
    key = _normalise_key(name)
    for spec in _SOLVERS.values():
        if key in (spec.key, _normalise_key(spec.title)):
            return spec
    raise ValueError(f"Unknown solver: {name}")


def all_solvers() -> list[SolverSpec]:
    return list(_SOLVERS.values())


register_solver(
    SolverSpec(
        key="cdcl",
        title="CDCL",
        complete=True,
        summary="Complete. Learns clauses from conflicts and backjumps; the strongest default.",
        description=(
            "Conflict-Driven Clause Learning: unit propagation with watched literals, First-UIP "
            "conflict analysis, learned clauses, non-chronological backjumping, VSIDS decisions, "
            "Luby restarts and periodic learned-clause cleanup. Proves both SAT and UNSAT."
        ),
        fields=CDCL_FIELDS,
        runner=_run_cdcl,
        progress_interval=2000,
    )
)
register_solver(
    SolverSpec(
        key="dpll",
        title="DPLL",
        complete=True,
        summary="Complete. The classic backtracking baseline, without learning.",
        description=(
            "Davis-Putnam-Logemann-Loveland: unit propagation plus branching on a variable from a "
            "shortest clause, with chronological backtracking (True first, then False). Proves "
            "SAT and UNSAT, but is much slower than CDCL on hard formulas because it never learns "
            "from a conflict."
        ),
        fields=(),
        runner=_run_dpll,
        progress_interval=2000,
    )
)
register_solver(
    SolverSpec(
        key="walksat",
        title="WalkSAT",
        complete=False,
        summary="Incomplete local search. Fast on large satisfiable formulas; UNKNOWN when no model is found.",
        description=(
            "WalkSAT/SKC: starts from a random assignment and repeatedly repairs a random unsatisfied "
            "clause. It flips a variable that breaks no other clause if there is one; otherwise a "
            "random variable of the clause (with probability noise) or the one that breaks the "
            "fewest clauses. Cannot prove UNSAT."
        ),
        fields=WALKSAT_FIELDS,
        runner=_local_search_runner("walksat"),
        progress_interval=25_000,
    )
)
register_solver(
    SolverSpec(
        key="probsat",
        title="ProbSAT",
        complete=False,
        summary="Incomplete local search. Strong on random k-SAT; UNKNOWN when no model is found.",
        description=(
            "ProbSAT (Balint and Schoening): the same loop as WalkSAT, but the variable to flip is "
            "drawn at random with probability proportional to f(break), which falls steeply as "
            "break grows. No noise parameter. Cannot prove UNSAT."
        ),
        fields=PROBSAT_FIELDS,
        runner=_local_search_runner("probsat"),
        progress_interval=25_000,
    )
)


# ---------------------------------------------------------------------------
# Running
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class StatSpec:
    """One statistic a solver reports. The catalog below is the only list of them."""

    key: str
    label: str  # "Learned clauses"
    short: str  # "learned", for the log summary; empty keeps the statistic out of it
    help: str  # one line
    unit: str = ""
    csv: bool = False  # a column in the benchmark CSV
    chart: bool = False  # a measure in the charts and a sortable column
    decimals: int = 0  # the most decimals to show when there is no unit; 0 is a count

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "short": self.short,
            "help": self.help,
            "unit": self.unit,
            "csv": self.csv,
            "chart": self.chart,
            "decimals": self.decimals,
        }


# The order is the order of the log summary and of the CSV columns. Adding a
# statistic to a solver means adding it here; tests/test_stat_catalog.py fails
# for a key a solver reports that is missing.
STAT_SPECS: tuple[StatSpec, ...] = (
    StatSpec("decisions", "Decisions", "decisions", "Times the solver guessed a value for a variable.", csv=True, chart=True),
    StatSpec(
        "conflicts",
        "Conflicts",
        "conflicts",
        "Times a guess led to a clause with every literal false, forcing a backtrack.",
        csv=True,
        chart=True,
    ),
    StatSpec(
        "propagations",
        "Propagations",
        "propagations",
        "Values forced by unit propagation (a clause with one literal left).",
        csv=True,
        chart=True,
    ),
    StatSpec(
        "learned_clauses",
        "Learned clauses",
        "learned",
        "Clauses CDCL derived from conflicts so it never repeats the same mistake.",
        csv=True,
        chart=True,
    ),
    StatSpec(
        "active_learned_clauses",
        "Active learned clauses",
        "",
        "Learned clauses still kept at the end (the rest were cleaned up).",
    ),
    StatSpec(
        "deleted_learned_clauses",
        "Deleted learned clauses",
        "deleted learned",
        "Learned clauses thrown away by the clean-ups to keep propagation fast.",
    ),
    StatSpec(
        "avg_lbd",
        "Average LBD",
        "avg LBD",
        "Average number of decision levels in a learned clause; lower means a more useful clause.",
    ),
    StatSpec(
        "restarts",
        "Restarts",
        "restarts",
        "Times CDCL dropped all its guesses (keeping what it learned) to start the search again.",
        csv=True,
    ),
    StatSpec("reductions", "Clause cleanups", "cleanups", "Times CDCL deleted its least useful learned clauses."),
    StatSpec("max_depth", "Max decision depth", "max depth", "Most guesses DPLL had open at the same time."),
    StatSpec(
        "tries",
        "Tries",
        "tries",
        "Random starting assignments used; each try runs at most 'max flips' flips.",
        csv=True,
    ),
    StatSpec("flips", "Flips", "flips", "Variables flipped in total over all tries.", csv=True, chart=True),
    StatSpec(
        "best_unsatisfied",
        "Best unsatisfied",
        "best unsatisfied",
        "Fewest clauses left false at any moment; 0 means a model was found.",
        csv=True,
    ),
    StatSpec("termination_reason", "Stopped because", "reason", "Why the search ended."),
    StatSpec("selection_mode", "Strategy", "", "How a variable is picked from a false clause."),
    StatSpec(
        "adaptive_noise",
        "Adaptive noise",
        "",
        "Whether WalkSAT tuned its noise during the run instead of keeping it fixed.",
    ),
    StatSpec(
        "final_noise",
        "Final noise",
        "final noise",
        "Noise at the end of the run (differs from the setting only with adaptive noise).",
        csv=True,
        chart=True,
        decimals=3,
    ),
    StatSpec(
        "stagnation_limit",
        "Stagnation limit",
        "",
        "Flips without progress before adaptive noise raises the noise, or adaptive cb lowers cb.",
    ),
    StatSpec(
        "free_flips",
        "Free flips",
        "free",
        "Flips that broke no clause; WalkSAT always takes such a move when it has one.",
    ),
    StatSpec(
        "noise_flips",
        "Random flips",
        "noise",
        "Flips of a random variable of the clause (taken with probability 'noise').",
    ),
    StatSpec(
        "greedy_flips",
        "Greedy flips",
        "greedy",
        "Flips of the variable that breaks the fewest clauses.",
    ),
    StatSpec(
        "cb",
        "cb",
        "",
        "Constant of ProbSAT's weight function: a higher value avoids flips that break clauses more strongly. "
        "The function is (0.9 + break)^-cb when no clause has more than 3 literals, else cb^-break, so do not compare cb between the two. "
        "With adaptive cb, the value at the start of each try.",
        csv=True,
        chart=True,
        decimals=2,
    ),
    StatSpec(
        "adaptive_cb",
        "Adaptive cb",
        "",
        "Whether ProbSAT tuned cb during the run instead of keeping it fixed. It never does when no clause has more than 3 literals.",
    ),
    StatSpec(
        "final_cb",
        "Final cb",
        "final cb",
        "cb at the end of the run (differs from cb only with adaptive cb). Empty for a run stored before that option existed.",
        csv=True,
        decimals=2,
    ),
    StatSpec(
        "weight_function",
        "Weight function",
        "",
        "ProbSAT's formula for turning a break count into a probability weight.",
    ),
    StatSpec(
        "flip_break_total",
        "Break total",
        "",
        "Sum of the break counts of every flip: clauses made false along the way.",
    ),
    StatSpec("last_break", "Last break", "", "Break count of the last flip."),
    StatSpec(
        "peak_stored_literals",
        "Stored literals",
        "stored literals",
        "Most literals the solver kept in clauses at once: the formula's, plus learned clauses "
        "for CDCL. Independent of Python and the machine, so it compares algorithms.",
        csv=True,
        chart=True,
    ),
    StatSpec(
        "elapsed",
        "Solver time",
        "",
        "Time spent inside the solver, without simplifying, encoding and checking.",
        unit="s",
    ),
    # Not reported by a solver: run_solver adds these three when Simplify first is on, and only then.
    StatSpec(
        "simplified_variables",
        "Variables after simplifying",
        "",
        "Variables in the formula that the solver got, after Simplify first; 0 when simplifying decided the formula.",
        csv=True,
    ),
    StatSpec(
        "simplified_clauses",
        "Clauses after simplifying",
        "",
        "Clauses in the formula that the solver got, after Simplify first. When simplifying decided the formula, "
        "0 for SAT and 1, the empty clause, for UNSAT.",
        csv=True,
    ),
    StatSpec(
        "simplify_seconds",
        "Simplifying time",
        "",
        "Time to make the formula smaller and to turn the model back into one of the original formula. "
        "It is part of the run's time, not of the solver time.",
        unit="s",
        csv=True,
        chart=True,
    ),
    # Not reported by a solver: solve_job (MEM-2) or the solver child (MEM-3) adds these two;
    # benchmark rows keep them only with measure_memory (MEM-4), so a row without them has an empty CSV
    # cell and "not measured" in the UI. The baseline is no chart measure: it is the subtrahend of the peak.
    StatSpec(
        "peak_memory_mb",
        "Peak memory",
        "",
        "The most memory the process that ran the solver used: the solve job's own process, the "
        "solver child of a solve job run on PyPy, or the run's own child in a benchmark with "
        "Measure memory on. Formula and interpreter included, so even "
        "a trivial run shows a few MiB.",
        unit="MiB",
        csv=True,
        chart=True,
    ),
    StatSpec(
        "baseline_memory_mb",
        "Memory before the solver",
        "",
        "The same process's peak once the formula was ready and the solver had not started: "
        "subtract it from the peak for the share of the solver, and of simplifying when it is on.",
        unit="MiB",
        csv=True,
    ),
)
_STAT_SPEC_KEYS = [spec.key for spec in STAT_SPECS]
if len(_STAT_SPEC_KEYS) != len(set(_STAT_SPEC_KEYS)):
    raise ValueError("A statistic is declared twice in STAT_SPECS")


def public_stats(stats: dict[str, Any]) -> dict[str, Any]:
    """Keep only small scalar statistics (drops best assignments, hit maps, ...)."""

    clean: dict[str, Any] = {}
    for key, value in stats.items():
        if key.startswith("_") or key == "status":
            continue
        if isinstance(value, (bool, int, str)) or value is None:
            clean[key] = value
        elif isinstance(value, float):
            clean[key] = round(value, 6)
    return clean


def stats_summary(stats: dict[str, Any]) -> str:
    parts = []
    for spec in STAT_SPECS:
        if spec.short and stats.get(spec.key) is not None:
            value = stats[spec.key]
            parts.append(f"{spec.short}={value:.3g}" if isinstance(value, float) else f"{spec.short}={value}")
    return ", ".join(parts)


def log_options_for(level: str, progress_interval: int) -> dict[str, Any]:
    if level not in LOG_LEVELS:
        raise ValueError(f"Unknown log level {level!r}; use one of {', '.join(LOG_LEVELS)}")
    if level == "normal":
        return {"mode": "normal"}
    return {
        "mode": level,
        "progress_interval": progress_interval,
        "verbose_limit": 300 if level == "debug" else 200,
    }


def options_summary(spec: SolverSpec, options: dict[str, Any]) -> str:
    """Compact description of the non-default options, e.g. "branching=MOMS; noise=0.3"."""

    defaults = spec.default_options()
    parts = []
    for field in spec.fields:
        value = options.get(field.name)
        if value == defaults.get(field.name) or not field.visible(options):
            continue
        if field.kind == "choice":
            value = next((choice.label for choice in field.choices if choice.value == value), value)
        elif isinstance(value, bool):
            value = "on" if value else "off"
        parts.append(f"{field.name}={value}")
    return "; ".join(parts) or "defaults"


def _error_message(solver: SolverSpec, exc: BaseException) -> str:
    if isinstance(exc, RecursionError):
        return (
            f"{solver.title} exceeded Python's recursion limit: this formula needs a deeper search "
            "tree than the recursive implementation supports. Try CDCL."
        )
    if isinstance(exc, MemoryError):
        return f"{solver.title} ran out of memory."
    return f"{solver.title} failed: {type(exc).__name__}: {exc}"


def parse_interpreter(raw: dict[str, Any]) -> str:
    """The request's "interpreter": "python" when the field is missing, else one of INTERPRETERS or a ParamError."""

    if "interpreter" not in raw:
        return "python"
    value = raw["interpreter"]
    if not isinstance(value, str) or value not in INTERPRETERS:
        raise ParamError({"interpreter": f"must be one of {', '.join(INTERPRETERS)}"})
    return value


def run_solver(
    clauses: list[list[int]],
    solver: str,
    options: dict[str, Any] | None = None,
    *,
    timeout: float | None = None,
    log_level: str = "normal",
    progress_interval: int | None = None,
    event_callback=None,
    cancel_token: RunToken | None = None,
    label: str | None = None,
    hand_over: bool = False,
    on_simplified: Callable[[Simplified], None] | None = None,
) -> SolveResult:
    """
    Run one solver on a CNF formula.

    timeout is in seconds (None means no limit, 0 times out immediately). It
    limits simplifying and the solver, not the start of a child process.
    hand_over=True is for a caller that does not read `clauses` afterwards:
    CDCL then empties the list while it reads it, so the formula is held once
    during the search (OPT-10). The other solvers leave it as it is, and so
    does a run in a child process (WIZSAT_SOLVER_PYTHON): the child hands
    over its own copy. With `simplify` on, the list is emptied for every
    solver, once the smaller formula is made.
    With the option `simplify` on, the solver gets the simplified formula, and
    the result has a model of the original one.
    on_simplified gets the simplified formula before the solver starts, for a
    caller that keeps it: the solver then leaves it as it is, so it is held
    twice during the search. It is not called for a run in a child process.
    The returned SolveResult never raises for solver-side failures; they come
    back as status ERROR with a readable message.
    """

    spec = get_solver(solver)
    parsed = spec.parse_options(options)
    name = label or spec.title
    clause_count = len(clauses)  # counted now: a handed-over list is empty after the solve
    # Made just before the clock of the run starts (simplifying, or the solver's own): a timed-out
    # run's elapsed is then no shorter than its limit, apart from the moment between the two clocks.
    token = RunToken(timeout_seconds=timeout, parent=cancel_token) if timeout is not None else cancel_token

    def result(status, elapsed=0.0, solution=None, stats=None, error=None):
        return SolveResult(
            solver=spec.key,
            status=status,
            elapsed=elapsed,
            solution=solution,
            stats=stats or {},
            clauses=clause_count,
            error=error,
        )

    if stop_requested(token):
        status = cancellation_status(token)
        emit(event_callback, EVENT_LOG, f"{name} {_status_phrase(status)} before starting.")
        return result(status)

    # An unknown log level raises here, before a child process starts.
    log_options = log_options_for(log_level, progress_interval or spec.progress_interval)
    python = os.environ.get(SOLVER_PYTHON_ENV, "").strip()
    if python:
        # Imported here: solver_process imports this module, and without the
        # setting nothing of it is needed.
        from sat_core.solver_process import KILLED_BY_TIME_LIMIT, SolverProcessError, run_in_child

        request = {
            "clauses": clauses,
            "solver": spec.key,
            "options": options,
            "log_level": log_level,
            "progress_interval": progress_interval,
            "timeout": timeout,
            "label": label,
        }
        # The caller's token, not `token`: the child enforces the timeout on
        # its own clock, which starts later than ours.
        try:
            line = run_in_child(python, request, event_callback, cancel_token)
        except SolverProcessError as exc:
            message = str(exc)
            emit(event_callback, EVENT_LOG, f"{name} error: {message}")
            return result(STATUS_ERROR, error=message)
        if line.get("killed"):
            # The child could not say how its run ended, so the parent does.
            status, elapsed = line["status"], line["elapsed"]
            message = f"{name} {_status_phrase(status)} after {elapsed:.4f}s."
            if line["killed"] == KILLED_BY_TIME_LIMIT:
                message += " The solver process was still running past its time limit and was ended."
            emit(event_callback, EVENT_LOG, message)
            return result(status, elapsed)
        return result(line["status"], line["elapsed"], line["solution"], line["stats"], line["error"])

    own_options = {field.name: parsed[field.name] for field in spec.fields if field.group != SIMPLIFY_FIELD.group}
    seed = parsed.get("random_seed")
    emit(event_callback, EVENT_LOG, f"Solving with {name}{'' if seed is None else f' (run seed {seed})'}...")
    started = time.perf_counter()
    try:
        with collector_skips_formula():
            if parsed["simplify"]:

                def solve(left):
                    return spec.runner(left, own_options, log_options, event_callback, token, hand_over=on_simplified is None)

                solution, raw_stats = _simplify_and_solve(clauses, parsed, solve, name, event_callback, token, hand_over, on_simplified)
            else:
                solution, raw_stats = spec.runner(clauses, own_options, log_options, event_callback, token, hand_over=hand_over)
    except Exception as exc:  # noqa: BLE001 - reported as an ERROR status
        elapsed = time.perf_counter() - started
        message = _error_message(spec, exc)
        emit(event_callback, EVENT_LOG, f"{name} error after {elapsed:.4f}s: {message}")
        return result(STATUS_ERROR, elapsed, error=message)

    if parsed["simplify"]:
        elapsed = raw_stats["simplify_seconds"] + raw_stats.get("elapsed", 0.0)  # no "elapsed": the solver did not start
    else:
        elapsed = raw_stats.get("elapsed", time.perf_counter() - started)
    default_status = STATUS_SAT if solution is not None else (STATUS_UNSAT if spec.complete else STATUS_UNKNOWN)
    status = raw_stats.get("status") or default_status
    stats = public_stats(raw_stats)

    if status in (STATUS_CANCELLED, STATUS_TIMEOUT, STATUS_SKIPPED):
        emit(event_callback, EVENT_LOG, f"{name} {_status_phrase(status)} after {elapsed:.4f}s.")
    else:
        emit(event_callback, EVENT_LOG, f"{name} finished: {status} in {elapsed:.4f}s.")
    summary = stats_summary(stats)
    if summary and status != STATUS_CANCELLED:
        emit(event_callback, EVENT_LOG, f"{name} stats: {summary}")

    if status != STATUS_SAT:
        solution = None
    return result(status, elapsed, solution, stats)


def simplify_formula(clauses: list[list[int]], options: dict[str, Any], cancel_token: RunToken | None = None) -> Simplified:
    """simplify() with the steps that the switches of SIMPLIFY_FIELDS name in `options`."""

    return simplify(clauses, probing=options["simplify_probing"], elimination=options["simplify_elimination"], cancel_token=cancel_token)


def simplified_text(simplified: Simplified) -> str:
    """What is left of the formula and what each step removed, for the log and the file."""

    if simplified.status is not None:
        return f"nothing is left to solve: {simplified.status}"
    steps = "; ".join(
        f"{step} removed {counts['variables']} variables and {counts['clauses']} clauses" for step, counts in simplified.steps.items()
    )
    return f"{simplified.variables_left} variables and {len(simplified.clauses)} clauses are left ({steps})"


def _simplify_and_solve(clauses, options, solve, name, event_callback, token, hand_over, on_simplified) -> tuple[Any, dict[str, Any]]:
    """
    Simplify the formula, call `solve` on what is left, and turn its model back: (solution, stats).

    `solve` is not called when simplifying decides the formula or is stopped. The
    stats then hold the status and nothing of the solver, not even "elapsed".
    """

    started = time.perf_counter()
    try:
        simplified = simplify_formula(clauses, options, token)
    except CancellationError:
        emit(event_callback, EVENT_LOG, f"{name} was stopped while simplifying the formula; the solver did not start.")
        return None, {"status": cancellation_status(token), "simplify_seconds": time.perf_counter() - started}
    if hand_over:
        clauses.clear()
    if on_simplified is not None:
        on_simplified(simplified)
    seconds = time.perf_counter() - started

    solution: dict[int, bool] | None
    stats: dict[str, Any] = {
        "simplified_variables": simplified.variables_left,
        "simplified_clauses": len(simplified.clauses),
    }
    if simplified.status is not None:
        message = f"Simplifying decided the formula in {seconds:.4f}s: {simplified.status}. {name} did not start."
        solution = {} if simplified.status == STATUS_SAT else None
        stats["status"] = simplified.status
    else:
        message = f"{name} simplified the formula in {seconds:.4f}s: {simplified_text(simplified)}."
    emit(event_callback, EVENT_LOG, message)

    # Read again: the time limit runs until the solver starts, so nothing before that may be left out.
    seconds = time.perf_counter() - started
    if simplified.status is None:
        solver_started = time.perf_counter()
        solution, solver_stats = solve(simplified.clauses)
        stats = {"elapsed": time.perf_counter() - solver_started, **solver_stats, **stats}
    if solution is not None:
        restore_started = time.perf_counter()
        solution = simplified.restore(solution)
        seconds += time.perf_counter() - restore_started
    stats["simplify_seconds"] = seconds
    return solution, stats


def _status_phrase(status: str) -> str:
    return {
        STATUS_TIMEOUT: "timed out",
        STATUS_SKIPPED: "skipped",
        STATUS_CANCELLED: "cancelled",
    }.get(status, status.lower())
