"""Input formula preparation and option/log setup shared by the SAT solvers."""

from collections.abc import Iterable
from itertools import islice
import random

from sat_core.runtime import EVENT_LOG, CancellationError, emit, stop_requested

LOG_MODES = ("normal", "periodic", "debug")
# A pass over the formula asks the cancel token once per this many clauses or variables.
CHECK_EVERY_ITEMS = 2048


def until_stopped(items, cancel_token):
    """
    Yield the items; raise CancellationError once cancel_token asks to stop.

    For the passes over all clauses or variables, which take seconds on a big formula
    (#619). Asked between blocks, not on every item, and never before the
    first block: the solver has just asked, and a small formula pays nothing.
    """
    remaining = iter(items)
    yield from islice(remaining, CHECK_EVERY_ITEMS)
    while block := list(islice(remaining, CHECK_EVERY_ITEMS)):
        if stop_requested(cancel_token):
            raise CancellationError()
        yield from block


def normalise_formula(clauses: Iterable[Iterable[int]]) -> tuple[list[list[int]], list[int], bool]:
    """Return the surviving clauses, sorted variables and an empty-clause flag."""
    clean_clauses = []
    variables = set()
    has_empty_clause = False

    for clause in clauses:
        seen = set()
        clean = []
        tautology = False
        for lit in clause:
            lit = int(lit)
            if lit == 0:
                continue
            # The model needs variables that only occur in a dropped clause.
            variables.add(abs(lit))
            if -lit in seen:
                tautology = True
            elif lit not in seen:
                seen.add(lit)
                clean.append(lit)

        if tautology:
            continue
        if clean:
            clean_clauses.append(clean)
        else:
            has_empty_clause = True

    return clean_clauses, sorted(variables), has_empty_clause


def compact_numbering(formula, variables, cancel_token=None):
    """Renumber the variables 1..n, in the order of the sorted list `variables`.

    Encoders use sparse, readable numbers (a 9x9 Sudoku goes up to 90909 for
    729 variables), and every per-variable array would otherwise be as long
    as the largest number. The order is kept, so each heuristic breaks ties
    the same way and the search does not change. Return (formula, original):
    original[v - 1] is the caller's number of the compact variable v.
    """
    original = list(variables)
    if not original or original[-1] == len(original):
        # Already 1..n: skip the copy, which costs a pass over every literal.
        return formula, original
    compact_of = {var: index + 1 for index, var in enumerate(original)}
    return [[compact_of[lit] if lit > 0 else -compact_of[-lit] for lit in clause] for clause in until_stopped(formula, cancel_token)], original


def array_numbering(formula, variables, cancel_token=None):
    """(formula, variables, original) for a solver with arrays indexed by variable.

    Renumbers 1..n (compact_numbering) only when the largest number is above
    the number of literals: then arrays as long as the largest number would
    cost more than copying the formula. Copying the 700,000 literals of
    60-Queens costs more than arrays 1.7 times too long. When the numbers are
    kept, original is the identity: original[v - 1] == v.
    """
    largest = variables[-1] if variables else 0
    if largest > sum(len(clause) for clause in formula):
        formula, original = compact_numbering(formula, variables, cancel_token)
        return formula, range(1, len(original) + 1), original
    return formula, variables, range(1, largest + 1)


def lists_per_literal(max_var, cancel_token=None):
    """One empty list per literal, for indices max_var + lit. Seconds for a million variables, so a stop ends it."""
    return [[] for _ in until_stopped(range(2 * max_var + 1), cancel_token)]


def occurrence_lists(formula, max_var, cancel_token=None):
    """occurs[max_var + lit] = indices of the clauses that contain lit.

    The offset keeps negative literals at non-negative positions. Built once
    per solve, so the plain loops are fine.
    """
    occurs = lists_per_literal(max_var, cancel_token)
    for index, clause in enumerate(until_stopped(formula, cancel_token)):
        for lit in clause:
            occurs[max_var + lit].append(index)
    return occurs


def positive_int(value, default):
    """An int of at least 1; `default` when the value is not a number."""
    try:
        return max(1, int(value))
    except (TypeError, ValueError):
        return default


def flag(value, default=False):
    """A boolean option: booleans, numbers or strings such as "yes" and "enabled"."""
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on", "enabled")
    return bool(value)


def make_rng(seed):
    """A seeded generator; an unseeded one for None or an empty string (0 is a seed)."""
    return random.Random(seed) if seed not in (None, "") else random.Random()


def solver_options(options, logging_options):
    """
    The options dict of one run. `options` is the name; `logging_options` is
    its old name, kept so callers written for it still work (audit item A25).
    """
    if options is not None and logging_options is not None:
        raise TypeError("pass options or logging_options, not both")
    return (options if options is not None else logging_options) or {}


def log_settings(options, default_interval):
    """(mode, progress interval, debug line limit) from a solver's options."""
    mode = options.get("mode", "normal")
    if mode not in LOG_MODES:
        mode = "normal"
    return (
        mode,
        positive_int(options.get("progress_interval"), default_interval),
        positive_int(options.get("verbose_limit"), 120),
    )


class DebugLog:
    """Debug lines of one run: only in debug mode, at most `limit` of them."""

    def __init__(self, prefix, mode, limit, event_callback):
        self.prefix = prefix
        self.mode = mode
        self.limit = limit
        self.event_callback = event_callback
        self.emitted = 0

    def __call__(self, message):
        if self.mode != "debug" or self.emitted >= self.limit:
            return
        self.emitted += 1
        emit(self.event_callback, EVENT_LOG, f"      {self.prefix} debug: {message}")


def solver_result(solution, stats, return_stats):
    """The public result shape: the model alone, or (model, stats)."""
    return (solution, stats) if return_stats else solution
