"""
Conflict-Driven Clause Learning (CDCL) SAT solver.

CDCL extends DPLL with an implication graph. Forced assignments remember the
clause that implied them, conflicts are analysed to derive learned clauses, and
the solver backjumps directly to the decision level where the learned clause
becomes useful. Watched literals make propagation cheap, VSIDS activity (kept
in a priority queue) picks decisions, Luby restarts and periodic learned-clause
cleanup keep long searches fast.

docs/algorithms/cdcl.md explains every part in prose; the comments here point
at the matching section.
"""

from collections import defaultdict
from dataclasses import dataclass
import gc
import sys
import time

from sat_core.runtime import EVENT_LOG, CancellationError, cancellation_status, emit, search_starts, stop_requested
from solvers.formula import (
    DebugLog,
    array_numbering,
    flag,
    lists_per_literal,
    log_settings,
    make_rng,
    normalise_formula,
    positive_int,
    solver_options,
    solver_result,
    until_stopped,
)


# Asking the cancel token whether to stop is cheap but not free (it reads a
# multiprocessing Event and the clock). Doing it on every watch visit cost a
# third of the run time, so propagation only checks every CHECK_EVERY visits,
# which is still well under a millisecond between checks.
CHECK_EVERY = 2048

# Literal values, stored per literal (see "val" below).
TRUE = 1
FALSE = -1
UNASSIGNED = 0

# Automatic learned-clause cleanup, as in Glucose: the first cleanup happens
# after REDUCE_FIRST conflicts and each later one waits REDUCE_STEP longer.
REDUCE_FIRST = 2000
REDUCE_STEP = 300

# On PyPy, a handed-over formula (OPT-10) runs a full collection after every
# so many clauses read, and one at the end. PyPy frees released clauses only
# at a major collection, which otherwise comes after the solver's copy has
# grown: 110-Queens in a PyPy child peaked at 932 MiB without them, 725 MiB
# with this value (solve 0.1 s slower) and 671 MiB with half of it (0.3-0.6 s
# slower). CPython frees each clause at once, so it runs none: they would
# only add to the solve's time.
HAND_OVER_COLLECT_EVERY = 1_000_000 if sys.implementation.name == "pypy" else None

# Learned clauses with LBD <= GLUE_LBD ("glue clauses") are never deleted by
# the automatic cleanup; they connect only a couple of decision levels and
# tend to stay useful for the whole search.
GLUE_LBD = 2


@dataclass(eq=False, slots=True)
class Clause:
    """
    One CNF clause plus solver metadata.

    lits[0] and lits[1] are the two watched literals (see propagate). learnt
    marks a clause derived from conflict analysis. LBD counts how many decision
    levels the clause touched when it was learned; lower values often indicate
    stronger clauses. deleted marks a learned clause removed by cleanup; it is
    dropped from watch lists lazily, the next time propagation meets it.
    """
    lits: list[int]
    learnt: bool = False
    created: int = 0
    lbd: int | None = None
    last_used: int = 0
    deleted: bool = False


def clause_lbd(lits, levels):
    """Return the number of distinct decision levels touched by clause lits."""
    return len({levels[abs(lit)] for lit in lits})


def learned_clause_delete_key(clause):
    """
    Sort key for learned-clause deletion. Larger keys are worse clauses.

    Binary and low-LBD clauses are deliberately protected by lower key values;
    among equals, clauses used recently in propagation or conflict analysis
    are kept.
    """
    lbd = clause.lbd if clause.lbd is not None else len(clause.lits) + 1000
    binary_penalty = 0 if len(clause.lits) <= 2 else 1
    return (
        binary_penalty,
        lbd,
        len(clause.lits),
        -clause.last_used,
        -clause.created,
    )


def learned_clauses_to_delete(learned, locked, learned_clause_limit):
    """
    Choose learned clauses to delete so that at most learned_clause_limit stay.

    Clauses currently used as implication reasons are locked: deleting them
    would break the implication graph needed for later conflict analysis.
    """
    remove_count = len(learned) - learned_clause_limit
    if remove_count <= 0:
        return set()

    unlocked = [clause for clause in learned if clause not in locked]
    if not unlocked:
        return set()

    removable = sorted(unlocked, key=learned_clause_delete_key, reverse=True)
    return set(removable[:remove_count])


def luby(index):
    """
    The Luby sequence 1, 1, 2, 1, 1, 2, 4, 1, 1, 2, 1, 1, 2, 4, 8, ... (index from 0).

    Restart i happens after luby(i) * restart_interval conflicts: mostly short
    runs, with occasional long ones so hard instances can still be finished.
    """
    size, seq = 1, 0
    while size < index + 1:
        seq += 1
        size = 2 * size + 1
    while size - 1 != index:
        size = (size - 1) >> 1
        seq -= 1
        index %= size
    return 1 << seq


def _choice(value, allowed, default):
    """The allowed option that value names (case, "_" and "-" ignored), else default."""
    if value is None:
        return default
    canonical = str(value).strip().lower().replace("_", " ").replace("-", " ")
    for option in allowed:
        if canonical == option.lower():
            return option
    return default


def _optional_positive_int(value):
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


@dataclass(frozen=True)
class CdclOptions:
    """The search options of one cdcl() run, as _read_options() parsed them."""
    branching: str
    initial_phase: str
    target_phases: bool
    restarts: bool
    restart_strategy: str
    restart_interval: int
    learned_clause_limit: int | None
    auto_cleanup: bool
    minimise_learned: bool
    bump_reasons: bool


def _read_options(settings):
    """Parse cdcl()'s search options; an unknown or missing value takes its default."""
    learned_clause_limit = _optional_positive_int(settings.get("learned_clause_limit"))
    return CdclOptions(
        branching=_choice(
            settings.get("branching"),
            ("VSIDS", "Most frequent", "MOMS", "DLIS", "Random"),
            "VSIDS",
        ),
        initial_phase=_choice(
            settings.get("initial_phase"),
            ("Positive first", "Negative first", "Polarity based", "Random"),
            "Positive first",
        ),
        target_phases=flag(settings.get("target_phases"), True),
        restarts=flag(settings.get("restarts"), True),
        restart_strategy=_choice(settings.get("restart_strategy"), ("luby", "fixed"), "luby"),
        restart_interval=positive_int(settings.get("restart_interval"), 100),
        learned_clause_limit=learned_clause_limit,
        # A fixed limit replaces the automatic schedule.
        auto_cleanup=flag(settings.get("clause_deletion"), True) and learned_clause_limit is None,
        minimise_learned=flag(settings.get("minimise_learned"), True),
        bump_reasons=flag(settings.get("bump_reasons"), False),
    )


def _handed_over(clauses):
    """
    Yield the caller's clauses in order and let go of each one once read; empty the list at the end.

    Emptied, not just dropped: the caller's frames still refer to the list.
    Freed one by one, so the caller's copy shrinks while normalise_formula
    builds the solver's own, and the two are never whole at the same time (OPT-10).
    """
    every = HAND_OVER_COLLECT_EVERY
    for index, clause in enumerate(clauses):
        clauses[index] = None
        if every and index % every == every - 1:
            gc.collect()
        yield clause
    clauses.clear()
    if every:
        gc.collect()


def cdcl(
    clauses,
    max_conflicts=None,
    return_stats=False,
    event_callback=None,
    cancel_token=None,
    options=None,
    logging_options=None,
):
    """
    Conflict-Driven Clause Learning SAT solver.

    The solver maintains a partial assignment, a trail ordered by time, and
    reason clauses for propagated literals. A conflict triggers First-UIP
    analysis, which produces a learned clause and a non-chronological
    backjump level.

    Options (all optional) are read from `options` (its old name,
    `logging_options`, still works):
    - branching: VSIDS (default), Most frequent, MOMS, DLIS, Random
    - initial_phase: Positive first (default), Negative first, Polarity based, Random
    - target_phases: True (default) or False: a decision tries the value from
      the longest assignment without a conflict first
    - restarts: True (default) or False
    - restart_strategy: luby (default) or fixed
    - restart_interval: conflicts per restart unit (default 100)
    - clause_deletion: True (default) for the automatic learned-clause cleanup
    - learned_clause_limit: a fixed cap on learned clauses instead of the
      automatic schedule
    - minimise_learned: True (default) or False: a learned clause loses each
      literal that its other literals imply
    - bump_reasons: True or False (default): after a conflict, VSIDS also
      raises the variables up to two steps behind the learned clause
    - random_seed, mode (normal/periodic/debug), progress_interval
    - hand_over: True when the caller no longer reads `clauses`: the solver
      lets go of each clause as it reads it and leaves the list empty, so
      the formula is held once. Default False: the list stays unchanged.

    Return:
    - dict {variable: True/False} if SAT
    - None if UNSAT
    - (solution, stats) when return_stats=True
    """
    started = time.perf_counter()
    stats = {
        "status": "UNKNOWN",
        "decisions": 0,
        "propagations": 0,
        "conflicts": 0,
        "learned_clauses": 0,
        "active_learned_clauses": 0,
        "deleted_learned_clauses": 0,
        "avg_lbd": 0.0,
        "restarts": 0,
        "reductions": 0,
        "elapsed": 0.0,
    }
    settings = solver_options(options, logging_options)
    log_mode, progress_interval, verbose_limit = log_settings(settings, 100)
    log_debug = DebugLog("CDCL", log_mode, verbose_limit, event_callback)

    options = _read_options(settings)
    # Plain locals, not options.x: the closures below read these on every
    # conflict or decision (branching_mode in bump_var, initial_phase_mode in
    # choose_phase), where an attribute lookup costs time.
    branching_mode = options.branching
    initial_phase_mode = options.initial_phase
    target_phases = options.target_phases
    restarts_enabled = options.restarts
    auto_cleanup = options.auto_cleanup
    restart_strategy = options.restart_strategy
    restart_interval = options.restart_interval
    learned_clause_limit = options.learned_clause_limit
    minimise_learned = options.minimise_learned
    bump_reasons = options.bump_reasons and branching_mode == "VSIDS"  # the other heuristics read no activity
    rng = make_rng(settings.get("random_seed"))
    last_progress_work = 0

    # Learned-clause statistics are kept as running totals. (Recomputing them
    # by scanning every clause after each conflict used to take 40% of the
    # time on large formulas.) The count is len(learned_db), kept here so that
    # finish() can read it on every path, also before the formula is read.
    learned_db = []
    learned_lbd_sum = 0
    # Literals stored in clauses (input plus learned) and their running
    # maximum: the solver's own memory measure, independent of Python. Updated
    # only where a learned clause is added or deleted, never in propagation.
    # None until the formula is normalised, so a run stopped before has no value.
    stored_literals = 0
    stored_literals_peak = None

    def refresh_learned_stats():
        learned_count = len(learned_db)
        stats["active_learned_clauses"] = learned_count
        stats["avg_lbd"] = learned_lbd_sum / learned_count if learned_count else 0.0
        if stored_literals_peak is not None:
            stats["peak_stored_literals"] = stored_literals_peak

    def log_progress(force=False):
        nonlocal last_progress_work
        if log_mode not in ("periodic", "debug"):
            return

        work = stats["decisions"] + stats["conflicts"] + stats["propagations"]
        if not force and work - last_progress_work < progress_interval:
            return

        last_progress_work = work
        refresh_learned_stats()
        emit(
            event_callback,
            EVENT_LOG,
            (
                "      CDCL progress: "
                f"decisions={stats['decisions']}, "
                f"conflicts={stats['conflicts']}, "
                f"propagations={stats['propagations']}, "
                f"learned={stats['learned_clauses']} "
                f"active learned={stats['active_learned_clauses']} "
                f"deleted learned={stats['deleted_learned_clauses']} "
                f"restarts={stats['restarts']} "
                f"avg_lbd={stats['avg_lbd']:.2f}"
            ),
        )

    def finish(solution, status):
        stats["status"] = status
        stats["elapsed"] = time.perf_counter() - started
        refresh_learned_stats()
        return solver_result(solution, stats, return_stats)

    if stop_requested(cancel_token):
        return finish(None, cancellation_status(cancel_token))

    hand_over = flag(settings.get("hand_over"), False)
    source = until_stopped(_handed_over(clauses) if hand_over else clauses, cancel_token)
    try:
        normalised, variables, has_empty_clause = normalise_formula(source)
    except CancellationError:
        return finish(None, cancellation_status(cancel_token))
    stored_literals = sum(len(lits) for lits in normalised)
    stored_literals_peak = stored_literals

    if has_empty_clause:
        return finish(None, "UNSAT")

    if not normalised:
        # Only tautologies (or nothing): any assignment works.
        return finish({var: True for var in variables}, "SAT")

    # Sparse numbers are renumbered 1..n, so the arrays below are not sized
    # by one huge number. original[v - 1] maps v back for the model and the
    # debug lines.
    try:
        normalised, variables, original = array_numbering(normalised, variables, cancel_token)
    except CancellationError:
        return finish(None, cancellation_status(cancel_token))

    def name(lit):
        """The caller's number of a compact literal, for debug lines."""
        return original[lit - 1] if lit > 0 else -original[-lit - 1]

    # Per-variable arrays, indexed by variable number. reasons[var] is the
    # clause that forced var; None means it was a decision (or is unassigned).
    # An input clause of two literals has no Clause object: its reason is the
    # int of its other literal, which was false (see binary_watches).
    max_var = len(original)
    levels = [0] * (max_var + 1)          # decision level of each assignment
    reasons = [None] * (max_var + 1)      # clause that forced each propagation
    saved_phase = [None] * (max_var + 1)  # last value used for each variable
    # Values of the longest assignment without a conflict so far; None for a
    # variable outside it, and for all of them when the option is off.
    target_phase = [None] * (max_var + 1)
    target_trail = []  # its literals, in the order of the trail
    target_shared = 0  # how many of them still start the trail: a longer assignment copies only what follows
    activity = [0.0] * (max_var + 1)      # VSIDS score
    preferred_phase = [True] * (max_var + 1)
    seen: list[bool | None] = [False] * (max_var + 1)  # scratch marks for conflict analysis (None: see implied)

    # Per-literal arrays, indexed by offset + lit so that -max_var..max_var fit
    # in one list. val[offset + lit] is TRUE, FALSE or UNASSIGNED: checking a
    # literal is one list lookup instead of a function call. It is the only
    # record of the assignment: variable var is unassigned when
    # val[offset + var] is UNASSIGNED.
    offset = max_var
    val = [UNASSIGNED] * (2 * max_var + 1)
    # Input clauses of two literals, the "at most one" pairs of the encodings,
    # live only here: binary_watches[offset + a] holds b for each clause
    # (a or b). When a becomes false, b is forced, with no watch to move.
    # That also saves a Clause object and a literal list per pair, nearly all
    # of the clauses of a large N-Queens. Learned two-literal clauses stay
    # Clause objects, so cleanup and the learned-clause statistics count them.
    try:
        watches = lists_per_literal(max_var, cancel_token)  # clauses watching each literal
        binary_watches = lists_per_literal(max_var, cancel_token)
    except CancellationError:
        return finish(None, cancellation_status(cancel_token))

    original_clauses = []
    cancelled = object()
    countdown = CHECK_EVERY

    # The trail is the chronological assignment stack. Each item is a literal:
    # x means x=True, -x means x=False. trail_lim stores where each decision
    # level begins, so backjumping can erase whole levels at once.
    trail = []
    trail_lim = []
    qhead = 0

    var_inc = 1.0
    var_decay = 0.95

    # Initial scores approximate which variables are syntactically important
    # before any conflicts have been seen. Later, conflict analysis bumps the
    # activity of variables involved in learned clauses.
    occurrence_count = [0] * (max_var + 1)
    try:
        for clause in until_stopped(normalised, cancel_token):
            for lit in clause:
                var = abs(lit)
                activity[var] += 1.0
                occurrence_count[var] += 1
    except CancellationError:
        return finish(None, cancellation_status(cancel_token))

    # "Positive first" keeps preferred_phase all True and needs no loop. The
    # app's encoders use positive literals as constructive choices (place a
    # queen, choose a color, select a node). Counting literal polarity heavily
    # favours False on pairwise "at most one" clauses.
    if initial_phase_mode == "Negative first":
        for var in variables:
            preferred_phase[var] = False
    elif initial_phase_mode == "Polarity based":
        polarity_score = [0] * (max_var + 1)
        try:
            for clause in until_stopped(normalised, cancel_token):
                for lit in clause:
                    polarity_score[abs(lit)] += 1 if lit > 0 else -1
        except CancellationError:
            return finish(None, cancellation_status(cancel_token))
        for var in variables:
            preferred_phase[var] = polarity_score[var] >= 0
    elif initial_phase_mode == "Random":
        # Draw the bits in variable order, as before, so seeded runs repeat.
        for var in variables:
            preferred_phase[var] = bool(rng.getrandbits(1))

    # -- Decision order heap --------------------------------------------------
    # VSIDS (and the static "most frequent" order) need "the unassigned
    # variable with the highest score" at every decision. Scanning all
    # variables each time is O(n); a binary max-heap makes it O(log n). The
    # heap is lazy, as in MiniSat: assigned variables may stay in it and are
    # skipped when popped, and backtracking puts unassigned variables back.
    use_heap = branching_mode in ("VSIDS", "Most frequent")
    heap_key = activity if branching_mode == "VSIDS" else occurrence_count
    heap = []
    heap_pos = [-1] * (max_var + 1)  # index of each variable in heap, -1 if absent

    def better(a, b):
        """Heap order: higher score first, smaller variable number on ties."""
        key_a, key_b = heap_key[a], heap_key[b]
        return key_a > key_b or (key_a == key_b and a < b)

    def heap_up(index):
        var = heap[index]
        while index > 0:
            parent_index = (index - 1) >> 1
            parent = heap[parent_index]
            if not better(var, parent):
                break
            heap[index] = parent
            heap_pos[parent] = index
            index = parent_index
        heap[index] = var
        heap_pos[var] = index

    def heap_down(index):
        var = heap[index]
        size = len(heap)
        while True:
            child = 2 * index + 1
            if child >= size:
                break
            right = child + 1
            if right < size and better(heap[right], heap[child]):
                child = right
            child_var = heap[child]
            if not better(child_var, var):
                break
            heap[index] = child_var
            heap_pos[child_var] = index
            index = child
        heap[index] = var
        heap_pos[var] = index

    def heap_insert(var):
        if heap_pos[var] >= 0:
            return
        heap_pos[var] = len(heap)
        heap.append(var)
        heap_up(len(heap) - 1)

    def heap_pop():
        top = heap[0]
        last = heap.pop()
        heap_pos[top] = -1
        if heap:
            heap[0] = last
            heap_pos[last] = 0
            heap_down(0)
        return top

    if use_heap:
        try:
            for var in until_stopped(variables, cancel_token):
                heap_insert(var)
        except CancellationError:
            return finish(None, cancellation_status(cancel_token))

    def current_level():
        return len(trail_lim)

    def enqueue(lit, reason):
        """
        Assign a literal.

        reason=None means this is a decision. Otherwise reason is the clause
        that became unit and forced the assignment, or for an input clause of
        two literals the other literal, as an int.
        """
        current = val[offset + lit]
        if current != UNASSIGNED:
            return current == TRUE

        var = abs(lit)
        value = lit > 0
        val[offset + lit] = TRUE
        val[offset - lit] = FALSE
        levels[var] = len(trail_lim)
        reasons[var] = reason
        saved_phase[var] = value
        trail.append(lit)

        if reason is not None:
            stats["propagations"] += 1

        return True

    def add_clause(lits, learnt=False, lbd=None):
        """
        Create a clause and watch its first two literals.

        During propagation we only revisit clauses watching the literal that
        just became false. That avoids scanning every clause after every
        assignment, which is the main practical speedup over simple DPLL.
        """
        nonlocal learned_lbd_sum, stored_literals, stored_literals_peak
        # The caller counts a learned clause in stats["learned_clauses"] after
        # this call, so the new clause is number learned_clauses + 1.
        created = stats["learned_clauses"] + 1 if learnt else 0
        # An input clause keeps the fresh list that normalise_formula built (the
        # caller's list is never reused), so the formula is not stored twice:
        # 80 bytes less per clause (OPT-7). A learned clause keeps its own
        # copy: the saving is in the input formula, not in the learned clauses.
        clause = Clause(list(lits) if learnt else lits, learnt=learnt, created=created, lbd=lbd)
        watches[offset + clause.lits[0]].append(clause)
        if len(clause.lits) > 1:
            watches[offset + clause.lits[1]].append(clause)
        if learnt:
            learned_db.append(clause)
            learned_lbd_sum += lbd or 0
            # Input clauses were counted when the formula was read.
            stored_literals += len(clause.lits)
            if stored_literals > stored_literals_peak:
                stored_literals_peak = stored_literals
        else:
            original_clauses.append(clause)
        return clause

    for index, lits in enumerate(normalised):
        if index % CHECK_EVERY == 0 and stop_requested(cancel_token):
            return finish(None, cancellation_status(cancel_token))

        if len(lits) == 2:
            first, second = lits
            binary_watches[offset + first].append(second)
            binary_watches[offset + second].append(first)
            # Let go of the pair's list now, not after the loop: the peak is
            # inside this loop, where the lists and the partner entries meet.
            normalised[index] = None
            continue

        # Input unit clauses are facts at decision level 0. If two such facts
        # contradict each other, the formula is UNSAT without any search.
        clause = add_clause(lits)
        if len(lits) == 1:
            log_debug(f"unit clause forces {name(lits[0])}")
            if not enqueue(lits[0], clause):
                return finish(None, "UNSAT")

    # The setup loop was the last reader. A two-literal clause lives on only as
    # partner entries in binary_watches, so its list can go now (#545).
    del normalised
    search_starts()

    def propagate():
        """
        Boolean constraint propagation with two watched literals.

        Every clause watches lits[0] and lits[1]. When a watched literal
        becomes false the clause looks for another literal that is not false
        and watches that one instead. If there is none, the clause is unit
        (lits[0] is forced) or, if lits[0] is false too, conflicting.
        Input clauses of two literals go first, through binary_watches.
        Returns the conflicting clause (a pair of literals for a two-literal
        input clause), None, or `cancelled`.
        """
        nonlocal qhead, countdown

        while qhead < len(trail):
            false_lit = -trail[qhead]
            qhead += 1

            # Two-literal clauses (false_lit or other): other is forced.
            partners = binary_watches[offset + false_lit]
            if partners:
                countdown -= len(partners)
                if countdown <= 0:
                    countdown = CHECK_EVERY
                    if stop_requested(cancel_token):
                        return cancelled
                for other in partners:
                    value = val[offset + other]
                    if value == UNASSIGNED:
                        enqueue(other, false_lit)
                    elif value == FALSE:
                        return (other, false_lit)

            watch_list = watches[offset + false_lit]
            i = 0
            # Track the length by hand: calling len() on every step showed up
            # in the profile.
            remaining = len(watch_list)

            while i < remaining:
                countdown -= 1
                if countdown <= 0:
                    countdown = CHECK_EVERY
                    if stop_requested(cancel_token):
                        return cancelled

                clause = watch_list[i]
                if clause.deleted:
                    # Lazy deletion: drop clauses removed by cleanup here.
                    watch_list[i] = watch_list[-1]
                    watch_list.pop()
                    remaining -= 1
                    continue

                lits = clause.lits
                size = len(lits)
                if size == 1:
                    # A unit clause whose only literal is false.
                    return clause

                # Keep the false literal in position 1.
                if lits[0] == false_lit:
                    lits[0], lits[1] = lits[1], false_lit
                first = lits[0]

                if val[offset + first] == TRUE:
                    # The clause is already satisfied; keep watching.
                    i += 1
                    continue

                # Look for a replacement watch among lits[2:].
                for k in range(2, size):
                    candidate = lits[k]
                    if val[offset + candidate] != FALSE:
                        lits[1], lits[k] = candidate, false_lit
                        watches[offset + candidate].append(clause)
                        watch_list[i] = watch_list[-1]
                        watch_list.pop()
                        remaining -= 1
                        break
                else:
                    # No replacement: every literal but lits[0] is false.
                    if val[offset + first] == FALSE:
                        return clause
                    enqueue(first, clause)
                    clause.last_used = stats["conflicts"]
                    i += 1

        return None

    def bump_var(var):
        """Increase a variable's VSIDS activity after a conflict."""
        nonlocal var_inc

        activity[var] += var_inc

        # Keep floating point values bounded during long runs. Scaling every
        # score by the same factor keeps the heap order intact.
        if activity[var] > 1e100:
            for v in variables:
                activity[v] *= 1e-100
            var_inc *= 1e-100

        if branching_mode == "VSIDS" and heap_pos[var] >= 0:
            heap_up(heap_pos[var])

    def decay_activity():
        """Make future conflict bumps relatively more important."""
        nonlocal var_inc
        var_inc /= var_decay

    def analyse_conflict(conflict_clause):
        """
        First-UIP conflict analysis.

        The learned clause is built by resolving the conflict clause with the
        reasons of current-level assignments until only one current-level
        literal remains. That literal is the first UIP, and the learned clause
        becomes asserting after we backjump.

        Returns (learned literals, backjump level). learnt[0] is the asserting
        literal and learnt[1] the literal with the highest remaining level, so
        those two are the right ones to watch after the backjump.
        """
        learnt = []
        touched = []
        path_count = 0
        scan = len(trail) - 1
        clause = conflict_clause
        skip_var = None
        decision_level = current_level()
        conflicts_now = stats["conflicts"]

        while True:
            kind = clause.__class__
            if kind is int:
                # The reason of a two-literal input clause is its other,
                # false literal; the implied literal is skip_var anyway.
                lits = (clause,)
            elif kind is tuple:
                # A two-literal input clause in conflict.
                lits = clause
            else:
                if clause.learnt:
                    clause.last_used = conflicts_now
                lits = clause.lits
            for lit in lits:
                var = abs(lit)

                if var == skip_var or seen[var] or levels[var] == 0:
                    continue

                seen[var] = True
                touched.append(var)
                bump_var(var)

                if levels[var] == decision_level:
                    path_count += 1
                else:
                    learnt.append(lit)

            # Walk the trail back to the next marked variable. One is always
            # left while path_count > 0, so the scan never runs off the trail.
            while True:
                pivot = trail[scan]
                scan -= 1
                if seen[abs(pivot)]:
                    break

            pivot_var = abs(pivot)
            seen[pivot_var] = False
            path_count -= 1

            # The level's decision is its earliest literal, so path_count is
            # already 0 when the scan reaches it: reason is never None here.
            if path_count == 0:
                learnt.insert(0, -pivot)
                break

            clause = reasons[pivot_var]
            skip_var = pivot_var

        raised = set(touched) if bump_reasons else None  # before minimise() adds to touched
        if minimise_learned:
            learnt = minimise(learnt, touched)
        if raised is not None:
            raise_reasons(learnt, raised)

        for var in touched:
            seen[var] = False

        # learnt has no repeated literal: seen[] admits each variable once, and
        # only the asserting literal comes from the current level.

        # All literals except learnt[0] are false at the backjump level.
        # Jump to the highest of those levels so learnt[0] becomes unit.
        backjump_level = 0
        best = 1
        for index in range(1, len(learnt)):
            level = levels[abs(learnt[index])]
            if level > backjump_level:
                backjump_level = level
                best = index
        if len(learnt) > 2:
            learnt[1], learnt[best] = learnt[best], learnt[1]

        return learnt, backjump_level

    def minimise(learnt, touched):
        """
        Return the learned clause without the literals that its others imply.

        On entry, seen[] marks the variables of learnt[1:]. The check marks
        more, and adds them to touched, so that the caller clears them.
        """
        lit_levels = [levels[abs(lit)] for lit in learnt]
        clause_levels = set()
        shared_levels = set()
        for level in lit_levels:
            (shared_levels if level in clause_levels else clause_levels).add(level)
        # The reason of a literal has another literal of the same level. So the only literal of
        # its level, such as the asserting one, always stays, and the clause keeps its LBD.
        if not shared_levels:
            return learnt
        return [
            lit for lit, level in zip(learnt, lit_levels)
            if level not in shared_levels or reasons[abs(lit)] is None or not implied(abs(lit), clause_levels, touched)
        ]

    def implied(var, clause_levels, touched):
        """
        Whether the other literals of the learned clause imply the one of var.

        They do when each path back through the reasons ends in a literal of
        the clause or of level 0. The walk is depth-first, without recursion:
        a path can be longer than Python allows. seen[] keeps what it finds for
        the rest of this conflict: True for a variable of the clause or one
        that the clause implies, None for one that it does not imply.
        """
        path = [var]
        unread = [iter(reason_lits(var))]
        while path:
            for lit in unread[-1]:
                other = abs(lit)
                mark = seen[other]
                # Also true for the variable whose reason this is.
                if mark:
                    continue
                level = levels[other]
                if level == 0:
                    continue
                if mark is None or reasons[other] is None or level not in clause_levels:
                    # var itself is in the clause, so its mark stays True.
                    for failed in path[1:]:
                        seen[failed] = None
                    return False
                seen[other] = True
                touched.append(other)
                path.append(other)
                unread.append(iter(reason_lits(other)))
                break
            else:
                path.pop()
                unread.pop()
        return True

    def reason_lits(var):
        """The literals of the clause that forced var; for a two-literal input clause, only the other one."""
        reason = reasons[var]
        return (reason,) if reason.__class__ is int else reason.lits

    def raise_reasons(learnt, raised):
        """
        Raise the scores of the variables up to two steps behind the learned clause.

        One step behind a literal are the other literals of its reason, two
        steps behind it are those of their reasons. raised holds the variables
        that the conflict analysis raised already: each goes up once.
        shortcut: no limit on the work, add one if long reasons make conflicts slow.
        """
        step = [abs(lit) for lit in learnt]
        met = set(step)
        for _ in range(2):
            behind = []
            for var in step:
                if reasons[var] is None:
                    continue
                for lit in reason_lits(var):
                    other = abs(lit)
                    if other in met or levels[other] == 0:
                        continue
                    met.add(other)
                    behind.append(other)
                    if other not in raised:
                        bump_var(other)
            step = behind

    def backtrack(level):
        """
        Remove all assignments above 'level'.

        This is the "non-chronological" part of CDCL: after learning, we jump
        directly to the useful level instead of undoing one decision at a time.
        """
        nonlocal qhead, target_shared

        if current_level() <= level:
            return
        start = trail_lim[level]
        del trail_lim[level:]
        target_shared = min(target_shared, start)

        for lit in trail[start:]:
            var = abs(lit)
            val[offset + lit] = UNASSIGNED
            val[offset - lit] = UNASSIGNED
            reasons[var] = None
            if use_heap:
                heap_insert(var)

        del trail[start:]
        qhead = min(qhead, len(trail))

    def locked_clauses():
        """Learned clauses that currently justify an assignment on the trail."""
        locked = set()
        for lit in trail:
            reason = reasons[abs(lit)]
            # An int reason is a two-literal input clause, never learned.
            if reason is not None and reason.__class__ is not int and reason.learnt:
                locked.add(reason)
        return locked

    def reduce_learned(keep=None):
        """
        Delete weak learned clauses (high LBD, long, not used recently).

        keep=None is the automatic schedule: binary and glue clauses always
        stay, and half of the other learned clauses go. A number is a fixed
        limit: at most that many learned clauses stay. Clauses that are the
        reason of a current assignment are never deleted.
        Deleted clauses are only flagged here; propagate drops them from the
        watch lists when it next meets them, so no watch list is rebuilt.
        """
        nonlocal learned_db, learned_lbd_sum, stored_literals
        if keep is None:
            candidates = [
                clause for clause in learned_db
                if len(clause.lits) > 2 and (clause.lbd is None or clause.lbd > GLUE_LBD)
            ]
            keep = len(candidates) // 2
        else:
            candidates = learned_db

        remove_set = learned_clauses_to_delete(candidates, locked_clauses(), keep)
        if not remove_set:
            return

        for clause in remove_set:
            clause.deleted = True
            learned_lbd_sum -= clause.lbd or 0
            # Counted as gone now, though propagate drops the clause from its
            # watch lists only when it next meets it.
            stored_literals -= len(clause.lits)
        learned_db = [clause for clause in learned_db if not clause.deleted]
        stats["deleted_learned_clauses"] += len(remove_set)
        stats["reductions"] += 1
        log_debug(f"cleanup removed {len(remove_set)} learned clauses, {len(learned_db)} left")

    def stored_clause_lits():
        """Yield the literals of every clause: Clause objects, then input pairs."""
        for clause_list in (original_clauses, learned_db):
            for clause in clause_list:
                yield clause.lits
        for index, partners in enumerate(binary_watches):
            lit = index - offset
            for other in partners:
                # Each pair sits in the lists of both its literals; yield it once.
                if lit < other:
                    yield (lit, other)

    def unresolved_clause_lits():
        """Yield the still-unresolved literals of clauses not yet satisfied."""
        for lits in stored_clause_lits():
            unresolved = []
            for lit in lits:
                value = val[offset + lit]
                if value == TRUE:
                    break
                if value == UNASSIGNED:
                    unresolved.append(lit)
            else:
                if unresolved:
                    yield unresolved

    def pick_heap_var():
        """VSIDS / most frequent: the unassigned variable with the best score."""
        while heap:
            var = heap_pop()
            if val[offset + var] == UNASSIGNED:
                return var
        return None

    def pick_moms_var():
        """
        MOMS heuristic: focus on variables in the shortest unresolved clauses.

        Such clauses are nearest to unit propagation or conflict. MOMS and
        DLIS look at every clause at every decision, which is what makes them
        expensive on large formulas.
        """
        shortest = None
        scores = defaultdict(int)
        for unresolved in unresolved_clause_lits():
            length = len(unresolved)
            if shortest is None or length < shortest:
                shortest = length
                scores.clear()
            if length == shortest:
                for lit in unresolved:
                    scores[abs(lit)] += 1

        if not scores:
            return None
        return max(scores, key=lambda var: (scores[var], occurrence_count[var], -var))

    def pick_dlis_decision():
        """
        DLIS heuristic: choose the literal satisfying the most unresolved clauses.

        Unlike variable-only heuristics, DLIS also suggests the branch phase.
        """
        literal_scores = defaultdict(int)
        for unresolved in unresolved_clause_lits():
            for lit in unresolved:
                literal_scores[lit] += 1

        if not literal_scores:
            return None, None

        best_lit = max(literal_scores, key=lambda lit: (literal_scores[lit], occurrence_count[abs(lit)], abs(lit)))
        return abs(best_lit), best_lit > 0

    def pick_random_var():
        """Random branch choice, useful as a baseline heuristic."""
        candidates = [var for var in variables if val[offset + var] == UNASSIGNED]
        return rng.choice(candidates) if candidates else None

    def pick_branch_decision():
        """Dispatch to the configured branching heuristic."""
        if use_heap:
            return pick_heap_var(), None
        if branching_mode == "MOMS":
            return pick_moms_var(), None
        if branching_mode == "DLIS":
            return pick_dlis_decision()
        return pick_random_var(), None

    def choose_phase(var, branch_phase=None):
        """
        Choose the truth value for a decision variable.

        target_phase leads back to the longest assignment without a conflict.
        saved_phase implements phase saving: after a variable was useful with a
        truth value, later decisions try that value again.
        """
        if branch_phase is not None:
            return branch_phase
        if initial_phase_mode == "Random":
            return bool(rng.getrandbits(1))
        if target_phase[var] is not None:
            return target_phase[var]
        if saved_phase[var] is not None:
            return saved_phase[var]
        return preferred_phase[var]

    # Counts every restart point, also one at level 0 that stats["restarts"] skips.
    luby_index = 0
    conflicts_since_restart = 0
    restart_limit = restart_interval * (luby(0) if restart_strategy == "luby" else 1)
    reduce_interval = REDUCE_FIRST
    next_reduce = REDUCE_FIRST

    def on_conflict(conflict):
        """
        Handle one conflict: learn, backjump, then clean up or restart when due.

        Returns the final status when the run ends here ("UNSAT" for a
        level-0 conflict, "UNKNOWN" when max_conflicts is spent), else None.
        Called once per conflict, so it may be a function call; the hot parts
        it uses (analyse_conflict, backtrack, enqueue) stay closures.
        """
        nonlocal conflicts_since_restart, luby_index, restart_limit, reduce_interval, next_reduce
        nonlocal target_shared
        stats["conflicts"] += 1
        conflicts_since_restart += 1
        if log_mode == "debug" and log_debug.emitted < log_debug.limit:
            log_debug(f"conflict {stats['conflicts']} at level {current_level()}")
        log_progress()

        # A level-0 conflict means the original formula itself is
        # contradictory under all mandatory propagations.
        if current_level() == 0:
            return "UNSAT"

        if max_conflicts is not None and stats["conflicts"] >= max_conflicts:
            return "UNKNOWN"

        # The levels below this one were propagated without a conflict.
        size = trail_lim[-1]
        if target_phases and size > len(target_trail):
            for lit in target_trail[target_shared:]:
                target_phase[abs(lit)] = None
            target_trail[target_shared:] = trail[target_shared:size]
            for lit in target_trail[target_shared:]:
                target_phase[abs(lit)] = lit > 0
            target_shared = size

        # Resolve the conflict through the implication graph, learn a new
        # clause, and jump to the level where that clause becomes asserting.
        learnt_lits, backjump_level = analyse_conflict(conflict)
        decay_activity()
        if log_mode == "debug" and log_debug.emitted < log_debug.limit:
            log_debug(f"learned clause size {len(learnt_lits)}; backjump to level {backjump_level}")

        learnt_lbd = clause_lbd(learnt_lits, levels)
        learnt_clause = add_clause(learnt_lits, learnt=True, lbd=learnt_lbd)
        stats["learned_clauses"] += 1
        if log_mode == "debug" and log_debug.emitted < log_debug.limit:
            log_debug(f"learned clause LBD {learnt_lbd}")

        backtrack(backjump_level)

        # The learned clause is now unit, and its first literal is
        # unassigned after the backjump. Enqueueing it makes the solver
        # immediately avoid the same conflict pattern.
        enqueue(learnt_lits[0], learnt_clause)

        # Learned-clause cleanup: either the automatic schedule or, with a
        # fixed limit, halve the database whenever it grows past the limit.
        if auto_cleanup and stats["conflicts"] >= next_reduce:
            reduce_learned()
            reduce_interval += REDUCE_STEP
            next_reduce = stats["conflicts"] + reduce_interval
        elif learned_clause_limit is not None and len(learned_db) > learned_clause_limit:
            reduce_learned(learned_clause_limit // 2)

        if restarts_enabled and conflicts_since_restart >= restart_limit:
            # A restart discards the current decisions but keeps learned
            # clauses (and VSIDS scores, target and saved phases), so the search
            # starts again from a stronger formula.
            conflicts_since_restart = 0
            luby_index += 1
            if restart_strategy == "luby":
                restart_limit = restart_interval * luby(luby_index)
            if current_level() > 0:
                stats["restarts"] += 1
                log_debug(f"restart {stats['restarts']} after {stats['conflicts']} conflicts")
                backtrack(0)
        return None

    while True:
        countdown -= 1
        if countdown <= 0:
            countdown = CHECK_EVERY
            if stop_requested(cancel_token):
                return finish(None, cancellation_status(cancel_token))

        conflict = propagate()

        if conflict is cancelled:
            return finish(None, cancellation_status(cancel_token))

        if conflict is not None:
            status = on_conflict(conflict)
            if status is not None:
                return finish(None, status)
            continue

        decision_var, branch_phase = pick_branch_decision()

        if decision_var is None:
            # No decision is needed: every clause is satisfied. (VSIDS stops
            # here once every variable has a value; MOMS and DLIS stop as soon
            # as no unresolved clause is left, and the variables that are
            # still free can take any value, so they get their preferred one.)
            solution = {
                original[var - 1]: val[offset + var] == TRUE if val[offset + var] != UNASSIGNED else preferred_phase[var]
                for var in variables
            }
            return finish(solution, "SAT")

        # Start a new decision level. Subsequent propagations record this level
        # and can later be erased together by backtracking/backjumping.
        trail_lim.append(len(trail))
        stats["decisions"] += 1

        value = choose_phase(decision_var, branch_phase)

        # The guards on per-decision and per-conflict debug lines skip
        # building the text (and the name() call) outside debug mode.
        if log_mode == "debug" and log_debug.emitted < log_debug.limit:
            log_debug(f"decision {stats['decisions']} at level {current_level()}: {name(decision_var)}={value}")
        log_progress()
        enqueue(decision_var if value else -decision_var, reason=None)
