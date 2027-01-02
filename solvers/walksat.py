"""
WalkSAT and ProbSAT: incomplete local-search SAT solvers.

Both start from a random complete assignment and repeatedly flip one variable
of a randomly chosen unsatisfied clause. They differ only in which variable
of that clause they flip:

- WalkSAT (the SKC variant of Selman, Kautz and Cohen): if a variable can be
  flipped without breaking any satisfied clause, flip it (a "free" move).
  Otherwise, with probability `noise` flip a random variable of the clause,
  else the one that breaks the fewest clauses.
- ProbSAT (Balint and Schoening, 2012): pick a variable of the clause at
  random, with probability proportional to f(break), a function that falls
  steeply as break grows. No noise parameter: the randomness is in f.

"break" of a variable = number of currently satisfied clauses that would
become unsatisfied if it were flipped. It is kept up to date incrementally
(see LocalSearchState), so choosing a variable costs a few lookups.

Finding an assignment with no unsatisfied clause proves SAT. Running out of
tries and flips proves nothing: the result is UNKNOWN, never UNSAT.

docs/algorithms/walksat.md walks through an example.
"""

from __future__ import annotations

import sys
import time

from sat_core.runtime import EVENT_LOG, CancellationError, cancellation_status, emit, search_starts, stop_requested
from solvers.formula import (
    DebugLog,
    compact_numbering,
    flag,
    log_settings,
    make_rng,
    normalise_formula,
    occurrence_lists,
    positive_int,
    solver_options,
    solver_result,
    until_stopped,
)


# Cancel/timeout checks happen every CHECK_EVERY flips (see cdcl.py).
CHECK_EVERY = 1024

# One long try solves more than many short ones with the same flips: a new try
# throws the progress away (docs/guide/performance.md, "The defaults of local search").
DEFAULT_MAX_TRIES = 5
DEFAULT_MAX_FLIPS = 1_000_000

# WalkSAT/SKC noise that works best on random 3-SAT in the literature.
DEFAULT_NOISE = 0.567

# Adaptive noise, with the constants of Hoos (2002): seven variants solved
# about as many formulas (docs/guide/performance.md). The paper prints the
# decrease as 2 * 0.2. UBCSAT, a later solver of the same group, notes that the
# original code had 0.2 / 2 (src/adaptnovelty.c).
NOISE_UP = 0.2  # share of the way to 1 that a rise takes
NOISE_DOWN = NOISE_UP / 2  # share of itself that the noise loses after progress
STAGNATION_CLAUSES = 6  # flips without progress before a rise: clauses / 6

# ProbSAT's published defaults: for 3-SAT f(b) = (EPS + b) ** -cb with
# cb = 2.06; for longer clauses f(b) = cb ** -b with cb growing with the
# clause length k.
PROBSAT_EPS = 0.9
PROBSAT_POLY_CB = 2.06
PROBSAT_EXP_CB = {4: 3.0, 5: 3.7, 6: 5.1}
PROBSAT_EXP_CB_LONG = 5.4
# Ours, from k = 7 on (#980), when nearly all clauses have two literals: formula_cb() below.
# The encodings of problems/ have 95% or more of them. Most planning and circuit formulas and
# random 7-SAT have far fewer, and there the published value solved more.
CB_LONGEST = 7
CB_TWO_LITERAL_SHARE = 0.9
CB_FACTOR = 2
CB_LOWEST, CB_HIGHEST = 3.0, 20.0  # 20 is also the largest cb that the option accepts

# Adaptive cb (#970): the rule of the adaptive noise, with steps and a limit of our
# own (docs/guide/performance.md, "Adaptive cb in ProbSAT"). It moves a randomness between 0 and 1,
# which chooses one of CB_TABLES weight tables: a new table for each change would be slow.
DEFAULT_ADAPTIVE_CB = False
CB_RANGE = 4  # randomness 0 is cb * 4, and 1 is cb / 4
CB_TABLES = 21
RANDOMNESS_START = 0.5  # the table of the configured cb
RANDOMNESS_UP = 0.04
RANDOMNESS_DOWN = RANDOMNESS_UP / 2
CB_STAGNATION_CLAUSES = 24


def formula_cb(max_clause_length, variables, mixed):
    """
    ProbSAT's default cb for an encoded problem with long clauses (docs/algorithms/walksat.md, "ProbSAT").

    A long clause offers many flips, so the choice has to be greedier. Helper
    variables pull the other way: a flip first has to break the clauses that tie
    them to the others, such as (-x or y). `mixed` counts those: the clauses of 2
    or 3 literals with both signs. A pairwise encoding has none.
    """
    cb = CB_FACTOR * max_clause_length / ((1 + mixed / variables) * variables ** (1 / 6))
    return round(min(CB_HIGHEST, max(CB_LOWEST, cb)), 1)


def probsat_weights(max_clause_length, max_break, cb=None):
    """
    ProbSAT's f(break) for break = 0 .. max_break, as a lookup table.

    3-SAT (and shorter clauses) uses the polynomial (0.9 + b) ** -cb; longer
    clauses use the exponential cb ** -b. cb=None picks the published default for
    the clause length.
    """
    if max_clause_length <= 3:
        exponent = PROBSAT_POLY_CB if cb is None else cb
        return [(PROBSAT_EPS + b) ** -exponent for b in range(max_break + 1)], "poly", exponent
    base = cb if cb is not None else PROBSAT_EXP_CB.get(max_clause_length, PROBSAT_EXP_CB_LONG)
    return [base ** -b for b in range(max_break + 1)], "exp", base


def adaptive_cb_table(randomness, max_clause_length, max_break, cb):
    """(value, weights) of the adaptive cb: from CB_RANGE * cb at randomness 0 down to cb / CB_RANGE at 1."""
    # Below 1, cb ** -b would prefer the flips that break most clauses.
    value = max(cb * CB_RANGE ** (1 - 2 * randomness), min(cb, 1.0))
    weights = probsat_weights(max_clause_length, max_break, value)[0]
    # A large value reaches 0.0 at a few hundred breaks. With only zeros, the first literal would always win.
    return value, [max(weight, sys.float_info.min) for weight in weights]


class LocalSearchState:
    """
    A complete assignment plus the bookkeeping that makes one flip cheap.

    For every clause c:
      true_count[c]  how many of its literals are true;
      true_sum[c]    the sum of the variable numbers of its true literals.
    When true_count[c] == 1, true_sum[c] *is* the one true variable: the
    clause's "critical" variable, the one whose flip would break it.

    For every variable v:
      breaks[v]      number of clauses for which v is critical, i.e. its break.

    The unsatisfied clauses are kept in a list with an index map, so picking a
    random one, adding and removing are all O(1).

    Flipping v only touches the clauses that contain v (see flip()).
    """

    def __init__(self, clauses, variables, values, cancel_token=None):
        self.clauses = clauses
        self.cancel_token = cancel_token
        max_var = max(variables) if variables else 0
        self.offset = max_var
        self.values = values  # list indexed by variable: True / False
        self.occurs = occurrence_lists(clauses, max_var, cancel_token)
        count = len(clauses)
        self.true_count = [0] * count
        self.true_sum = [0] * count
        self.breaks = [0] * (max_var + 1)
        self.unsat = []
        self.unsat_pos = [-1] * count
        self.reset(values)

    def reset(self, values):
        """Recompute everything for a new assignment (used at each try). A stop raises CancellationError."""
        self.values = values
        breaks = self.breaks
        breaks[:] = [0] * len(breaks)
        self.unsat.clear()
        for index, clause in enumerate(until_stopped(self.clauses, self.cancel_token)):
            true = 0
            total = 0
            for lit in clause:
                if values[abs(lit)] == (lit > 0):
                    true += 1
                    total += abs(lit)
            self.true_count[index] = true
            self.true_sum[index] = total
            self.unsat_pos[index] = -1
            if true == 0:
                self.unsat_pos[index] = len(self.unsat)
                self.unsat.append(index)
            elif true == 1:
                breaks[total] += 1

    def make_of(self, variable):
        """Unsatisfied clauses that flipping variable would satisfy (for logs and tests)."""
        false_lit = -variable if self.values[variable] else variable
        return sum(1 for c in self.occurs[self.offset + false_lit] if self.true_count[c] == 0)

    def flip(self, variable):
        """
        Flip one variable and update the counters of the clauses containing it.

        The literal of `variable` that was true becomes false: its clauses lose
        a true literal. The opposite literal becomes true: its clauses gain one.
        Each change may make a clause unsatisfied or satisfied, or change which
        variable is its critical one.
        """
        offset = self.offset
        true_count = self.true_count
        true_sum = self.true_sum
        breaks = self.breaks
        unsat = self.unsat
        unsat_pos = self.unsat_pos
        was_true = variable if self.values[variable] else -variable

        for c in self.occurs[offset + was_true]:
            count = true_count[c] - 1
            true_count[c] = count
            true_sum[c] -= variable
            if count == 0:
                # Was critical for c; now c is unsatisfied.
                breaks[variable] -= 1
                unsat_pos[c] = len(unsat)
                unsat.append(c)
            elif count == 1:
                # The one remaining true variable becomes critical.
                breaks[true_sum[c]] += 1

        for c in self.occurs[offset - was_true]:
            count = true_count[c] + 1
            true_count[c] = count
            true_sum[c] += variable
            if count == 1:
                # c becomes satisfied, with `variable` as its critical one.
                breaks[variable] += 1
                position = unsat_pos[c]
                last = unsat.pop()
                if last != c:
                    unsat[position] = last
                    unsat_pos[last] = position
                unsat_pos[c] = -1
            elif count == 2:
                # The previously critical variable is no longer alone.
                breaks[true_sum[c] - variable] -= 1

        self.values[variable] = not self.values[variable]


def walksat(
    clauses,
    max_tries=None,
    max_flips=None,
    noise=None,
    return_stats=False,
    event_callback=None,
    cancel_token=None,
    options=None,
    logging_options=None,
):
    """
    WalkSAT / ProbSAT local search.

    Options (keyword arguments or `options` keys; the old name
    `logging_options` still works):
    - selection_mode: "walksat" (default) or "probsat"
    - max_tries: tries, each from a new random assignment (default 5)
    - max_flips: flips per try (default 1,000,000)
    - noise: WalkSAT's random-move probability (default 0.567)
    - adaptive_noise: WalkSAT only; tune the noise during the run, starting from `noise` (default on)
    - cb: ProbSAT's break exponent/base (default: chosen from the formula)
    - adaptive_cb: ProbSAT only, for clauses of 4 literals or more; tune cb during the run, starting from `cb` (default off)
    - random_seed, mode (normal/periodic/debug), progress_interval

    Return:
    - dict {variable: True/False} if SAT
    - None when no solution is found within the budget (status UNKNOWN,
      which is not an UNSAT proof)
    - (solution, stats) when return_stats=True
    """
    started = time.perf_counter()
    settings = solver_options(options, logging_options)

    def probability(value, default):
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            return default
        return min(1.0, max(0.0, parsed))

    def positive_float_or_none(value):
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            return None
        return parsed if parsed > 0 else None

    max_tries = positive_int(settings.get("max_tries", max_tries), DEFAULT_MAX_TRIES)
    max_flips = positive_int(settings.get("max_flips", max_flips), DEFAULT_MAX_FLIPS)
    noise = probability(settings.get("noise", noise), DEFAULT_NOISE)
    selection_mode = "probsat" if settings.get("selection_mode") == "probsat" else "walksat"
    probsat = selection_mode == "probsat"
    adaptive_noise = flag(settings.get("adaptive_noise"), True) and not probsat
    cb_option = positive_float_or_none(settings.get("cb"))
    adaptive_cb = flag(settings.get("adaptive_cb"), DEFAULT_ADAPTIVE_CB) and probsat
    random_seed = settings.get("random_seed")
    rng = make_rng(random_seed)
    log_mode, progress_interval, verbose_limit = log_settings(settings, 10_000)
    log_debug = DebugLog("WalkSAT", log_mode, verbose_limit, event_callback)
    # One rule tunes both solvers during the run: `level` is WalkSAT's noise, or the randomness that chooses ProbSAT's cb.
    start_level, level_up, level_down = (RANDOMNESS_START, RANDOMNESS_UP, RANDOMNESS_DOWN) if probsat else (noise, NOISE_UP, NOISE_DOWN)
    level = start_level
    current_cb = cb_option

    stats = {
        "status": "UNKNOWN",
        "termination_reason": None,
        "selection_mode": selection_mode,
        "tries": 0,
        "flips": 0,
        "best_unsatisfied": None,
        "best_assignment": None,
        "restart_stats": [],
        "hard_clause_hits": {},
        "flip_break_total": 0,
        "last_break": 0,
        "elapsed": 0.0,
    }
    if probsat:
        stats.update({"cb": cb_option, "adaptive_cb": adaptive_cb, "final_cb": cb_option})
    else:
        stats.update(
            {
                "adaptive_noise": adaptive_noise,
                "free_flips": 0,
                "noise_flips": 0,
                "greedy_flips": 0,
                "final_noise": noise,
            }
        )
    last_progress_flips = 0

    def strategy_text():
        if probsat:
            shown_cb = f"{current_cb:.3g}" if adaptive_cb else current_cb
            return f"strategy=probsat, f={stats.get('weight_function', '?')}, cb={shown_cb}, adaptive_cb={'on' if adaptive_cb else 'off'}"
        return f"strategy=walksat, noise={level:.3g}, adaptive_noise={'on' if adaptive_noise else 'off'}"

    # Per-flip counters live in local variables (updating the stats dict on
    # every flip was a visible cost); sync_counters() copies them into stats.
    flips = 0
    break_total = 0
    last_break = 0
    free_flips = noise_flips = greedy_flips = 0

    def sync_counters():
        stats["flips"] = flips
        stats["flip_break_total"] = break_total
        stats["last_break"] = last_break
        if not probsat:
            stats["free_flips"] = free_flips
            stats["noise_flips"] = noise_flips
            stats["greedy_flips"] = greedy_flips

    def finish(solution, status):
        """Set final status fields and return the public result shape."""
        sync_counters()
        stats["status"] = status
        if status == "SAT":
            stats["termination_reason"] = "sat"
        elif status in ("TIMEOUT", "CANCELLED", "SKIPPED"):
            stats["termination_reason"] = status.lower()
        elif stats["termination_reason"] is None:
            stats["termination_reason"] = "budget_exhausted"
        if probsat:
            stats["final_cb"] = current_cb
        else:
            stats["final_noise"] = level
        stats["elapsed"] = time.perf_counter() - started
        return solver_result(solution, stats, return_stats)

    def log_progress(force=False):
        nonlocal last_progress_flips
        if log_mode not in ("periodic", "debug"):
            return
        if not force and flips - last_progress_flips < progress_interval:
            return
        sync_counters()
        last_progress_flips = flips
        emit(
            event_callback,
            EVENT_LOG,
            (
                "      WalkSAT progress: "
                f"tries={stats['tries']}, flips={stats['flips']}, "
                f"unsatisfied={len(state.unsat)}, "
                f"best_unsatisfied={min(best_unsatisfied, len(state.unsat))}, "
                f"{strategy_text()}, last_break={stats['last_break']}"
            ),
        )

    if stop_requested(cancel_token):
        return finish(None, cancellation_status(cancel_token))

    try:
        formula, variables, has_empty_clause = normalise_formula(until_stopped(clauses, cancel_token))
    except CancellationError:
        return finish(None, cancellation_status(cancel_token))
    # Local search learns nothing, so its stored literals are the formula's,
    # the same count CDCL starts from (MEM-5).
    stats["peak_stored_literals"] = sum(len(clause) for clause in formula)
    max_clause_length = max(map(len, formula), default=0)
    # The published cb was the best choice for short clauses: no range and no step beat it.
    adaptive_cb = adaptive_cb and max_clause_length > 3
    if probsat:
        stats["adaptive_cb"] = adaptive_cb
    if adaptive_cb or not probsat:
        # The second bound is ours: the share of the clauses of a huge formula is
        # more flips than a try has, so the level could never rise. At the default
        # flips it decides from 300,000 clauses for the noise, and 1,200,000 for cb.
        share = CB_STAGNATION_CLAUSES if probsat else STAGNATION_CLAUSES
        stagnation_limit = max(1, min(len(formula) // share, max_flips // 20))
        stats["stagnation_limit"] = stagnation_limit
    if has_empty_clause:
        stats["best_unsatisfied"] = 1
        stats["termination_reason"] = "empty_clause"
        return finish(None, "UNKNOWN")
    if not formula:
        model = {variable: False for variable in variables}
        stats["best_unsatisfied"] = 0
        stats["best_assignment"] = dict(model)
        return finish(model, "SAT")

    # Work on compact variable numbers 1..n; original[v - 1] maps them back.
    try:
        formula, original = compact_numbering(formula, variables, cancel_token)
        variables = list(range(1, len(original) + 1))
        values = [False] * (len(original) + 1)
        state = LocalSearchState(formula, variables, values, cancel_token)
        start_cb = cb_option
        if probsat and cb_option is None and max_clause_length >= CB_LONGEST:
            short = [clause for clause in until_stopped(formula, cancel_token) if len(clause) <= 3]
            if sum(len(clause) == 2 for clause in short) >= CB_TWO_LITERAL_SHARE * len(formula):
                mixed = sum(min(clause) < 0 < max(clause) for clause in until_stopped(short, cancel_token))
                start_cb = formula_cb(max_clause_length, len(variables), mixed)
    except CancellationError:
        return finish(None, cancellation_status(cancel_token))
    search_starts()
    hits = [0] * len(formula)
    breaks = state.breaks
    unsat = state.unsat

    if probsat:
        max_break = max(len(occ) for occ in state.occurs)
        weights, family, current_cb = probsat_weights(max_clause_length, max_break, start_cb)
        stats["cb"] = current_cb
        stats["weight_function"] = "(0.9 + break)^-cb" if family == "poly" else "cb^-break"

    cb_tables = {}

    def cb_table(randomness):
        """The (cb, weights) of the step nearest to `randomness`, made when the search first needs it: a table can be large."""
        step = round(randomness * (CB_TABLES - 1))
        if step not in cb_tables:
            cb_tables[step] = adaptive_cb_table(step / (CB_TABLES - 1), max_clause_length, max_break, stats["cb"])
        return cb_tables[step]

    if log_mode in ("periodic", "debug"):
        extra = f", stagnation_limit={stagnation_limit}" if adaptive_cb or not probsat else ""
        emit(event_callback, EVENT_LOG, f"      WalkSAT options: {strategy_text()}{extra}")

    adaptive = adaptive_noise or adaptive_cb
    best_unsatisfied = len(formula) + 1
    best_values = None
    countdown = CHECK_EVERY

    # End-of-run bookkeeping, shared by the three exits of the search (model
    # found, stopped, budget spent). Each runs once per try, never per flip.
    def end_try(final_unsatisfied):
        """Record the try that ends now in restart_stats."""
        stats["restart_stats"].append(
            {"try": try_index, "best_unsatisfied": try_best, "flips_until_best": try_flips_until_best, "final_unsatisfied": final_unsatisfied}
        )

    def export(best):
        """Fill hard_clause_hits and best_assignment from a values list (or None)."""
        stats["hard_clause_hits"] = {index: count for index, count in enumerate(hits) if count}
        stats["best_assignment"] = {original[v - 1]: best[v] for v in variables} if best else None

    for try_index in range(1, max_tries + 1):
        if stop_requested(cancel_token):
            # No try is open here, so no end_try(); earlier tries keep their best.
            export(best_values)
            return finish(None, cancellation_status(cancel_token))

        # Each try restarts from a fresh random assignment: a jump to another
        # region of the search space, not a logical backtrack.
        for variable in variables:
            values[variable] = rng.random() < 0.5
        try:
            state.reset(values)
        except CancellationError:
            # As above: this try has not started.
            export(best_values)
            return finish(None, cancellation_status(cancel_token))
        stats["tries"] = try_index
        try_best = len(unsat)
        # The level starts again too: a try that ends with almost no noise
        # would else keep the whole first descent of the next one greedy.
        level = start_level
        if adaptive_cb:
            current_cb, weights = cb_table(level)
        reference = len(unsat)
        flips_without_progress = 0
        has_stalled = False
        try_flips_until_best = 0
        log_debug(f"try {try_index}: random assignment with {len(unsat)} unsatisfied clauses")

        # One pass more than flips: the last one only checks what the last flip did.
        for flip_index in range(max_flips + 1):
            unsatisfied = len(unsat)
            if unsatisfied < try_best:
                try_best = unsatisfied
                try_flips_until_best = flip_index
            if unsatisfied < best_unsatisfied:
                best_unsatisfied = unsatisfied
                stats["best_unsatisfied"] = unsatisfied
                best_values = values[:]  # n + 1 entries thanks to compact numbering

            if unsatisfied == 0:
                # A complete assignment satisfying every clause is a
                # certificate of satisfiability.
                # try_flips_until_best is flip_index here: the new best is 0.
                end_try(0)
                export(values)
                log_progress(force=True)
                return finish(dict(stats["best_assignment"]), "SAT")
            if flip_index == max_flips:
                break

            countdown -= 1
            if countdown <= 0:
                countdown = CHECK_EVERY
                if stop_requested(cancel_token):
                    end_try(unsatisfied)
                    export(best_values)
                    return finish(None, cancellation_status(cancel_token))

            clause_index = unsat[rng.randrange(unsatisfied)]
            hits[clause_index] += 1
            clause = formula[clause_index]

            if probsat:
                # Sample a variable with probability proportional to f(break).
                clause_weights = [weights[breaks[abs(lit)]] for lit in clause]
                target = rng.random() * sum(clause_weights)
                variable = abs(clause[-1])
                running = 0.0
                for lit, weight in zip(clause, clause_weights):
                    running += weight
                    if running >= target:
                        variable = abs(lit)
                        break
                if log_mode == "debug" and log_debug.emitted < log_debug.limit:
                    log_debug(
                        f"probsat flip variable {original[variable - 1]} break={breaks[variable]} "
                        f"weight={weights[breaks[variable]]:.4g} of {sum(clause_weights):.4g}"
                    )
            else:
                # WalkSAT/SKC: a free move if there is one, else noise or greedy.
                best_break = None
                candidates = []
                for lit in clause:
                    b = breaks[abs(lit)]
                    if best_break is None or b < best_break:
                        best_break = b
                        candidates = [lit]
                    elif b == best_break:
                        candidates.append(lit)
                if best_break == 0:
                    variable = abs(candidates[rng.randrange(len(candidates))])
                    free_flips += 1
                    kind = "free"
                elif rng.random() < level:
                    variable = abs(clause[rng.randrange(len(clause))])
                    noise_flips += 1
                    kind = "noise"
                else:
                    variable = abs(candidates[rng.randrange(len(candidates))])
                    greedy_flips += 1
                    kind = "greedy"
                if log_mode == "debug" and log_debug.emitted < log_debug.limit:
                    log_debug(f"{kind} flip variable {original[variable - 1]} break={breaks[variable]}")

            last_break = breaks[variable]
            break_total += last_break
            state.flip(variable)
            flips += 1

            if adaptive:
                # Progress is fewer unsatisfied clauses than at the last progress
                # or rise, not a new best of the run: those soon stop.
                flips_without_progress += 1
                progress = len(unsat) < reference
                if progress or flips_without_progress >= stagnation_limit:
                    reference = len(unsat)
                    flips_without_progress = 0
                    # Unlike Hoos, keep the level in the first descent of a try:
                    # on a large random formula, its thousands of steps would
                    # take it to 0 for the rest of the try.
                    if has_stalled or not progress:
                        has_stalled = True
                        level += -level * level_down if progress else (1 - level) * level_up
                        before = current_cb
                        if probsat:
                            current_cb, weights = cb_table(level)
                        if log_mode == "debug" and log_debug.emitted < log_debug.limit:
                            reason = "progress" if progress else "stagnation"
                            if not probsat:
                                log_debug(f"adaptive noise {'reduced' if progress else 'increased'} to {level:.3g} after {reason}")
                            elif current_cb != before:  # most steps stay on the same table
                                log_debug(f"adaptive cb {'increased' if progress else 'reduced'} to {current_cb:.3g} after {reason}")
            if log_mode != "normal":
                log_progress()

        end_try(len(unsat))

    export(best_values)
    log_progress(force=True)
    stats["termination_reason"] = "budget_exhausted"
    return finish(None, "UNKNOWN")
