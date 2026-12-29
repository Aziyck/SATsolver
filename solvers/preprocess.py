"""
Make a formula smaller before the search, and turn a model of the smaller one back.

simplify() keeps a formula SAT exactly when the original is SAT. It has three steps:

- Basic applies forced values and pure literals until nothing changes.
- Probing sets a literal for a try and propagates. A conflict proves the opposite value.
- Elimination replaces the clauses of a variable by their combinations.

The design is docs/plans/preprocessor.md.

The same formula has to give the same result on CPython and PyPy, so an order
goes by variable number or by position. The sets here answer `in` and are
never iterated, because the two order them differently.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from itertools import groupby
from operator import neg
import time

from sat_core.runtime import CancellationError, stop_requested
from solvers.formula import CHECK_EVERY_ITEMS, normalise_formula, until_stopped

# Basic applies values until it has read this many clauses and literals for them. A
# count and not seconds, so that a slow machine gives the same formula. Cleaning and
# listing the formula comes before and is not limited: without it nothing gets smaller.
BASIC_WORK_LIMIT = 10_000_000
# Probing makes no more values true after this much work, also inside a try. Making one value true
# reads each clause at most once. Listing the formula comes before and is not limited, as in Basic.
PROBING_WORK_LIMIT = 10_000_000
# Elimination starts nothing new after this much work. The combinations of a variable count before
# they are made, so one variable cannot go past it either.
ELIMINATION_WORK_LIMIT = 10_000_000


class _Work:
    """
    Counts the work done: one per clause and one per literal that is read.

    Asks the token at the start and once per CHECK_EVERY_ITEMS of work, so clauses
    with thousands of literals cannot hold up a stop. Raises CancellationError on a stop.
    """

    def __init__(self, cancel_token):
        self.cancel_token = cancel_token
        self.done = 0
        self.next_check = 0
        self.add(0)

    def add(self, amount):
        self.done += amount
        if self.done >= self.next_check:
            self.next_check = self.done + CHECK_EVERY_ITEMS
            if stop_requested(self.cancel_token):
                raise CancellationError()

    def read(self, clauses):
        for clause in clauses:
            self.add(1 + len(clause))
            yield clause


@dataclass
class Simplified:
    """What simplify() made of a formula."""

    # Always has the answer of the original: [] when SAT is decided, [[]] when UNSAT is.
    clauses: list[list[int]]
    # "SAT" or "UNSAT" when nothing is left to search.
    status: str | None
    # The variables of the original, sorted.
    variables: list[int]
    # In the order of their removal: a literal that got the value true, or a clause of an eliminated
    # variable. Such a clause has the literal of that variable first, which is true when no other one is.
    removed: list[int | list[int]] = field(default_factory=list)
    # Per step that is on: how many variables and clauses it removed (0 when it ended in a conflict), and its seconds.
    steps: dict[str, dict[str, float]] = field(default_factory=dict)

    @property
    def variables_left(self) -> int:
        """How many variables `clauses` has."""

        # Counted from the steps, not from the clauses: a run asks for it, and its time counts.
        return 0 if self.status else len(self.variables) - sum(int(step["variables"]) for step in self.steps.values())

    def restore(self, model: dict[int, bool]) -> dict[int, bool]:
        """A model of the original, from a model of `clauses` ({} when simplifying decided SAT)."""

        # A variable that is in no clause that is left and got no value can take any: True, as in DPLL.
        restored = {var: model.get(var, True) for var in self.variables}
        for entry in reversed(self.removed):
            if isinstance(entry, int):
                restored[abs(entry)] = entry > 0
            elif not any(restored[abs(lit)] == (lit > 0) for lit in entry):
                restored[abs(entry[0])] = entry[0] > 0
        return restored


def simplify(clauses, *, probing: bool, elimination: bool, cancel_token=None) -> Simplified:
    """
    Simplify a formula; the input stays as it is, and variables keep their numbers.

    Raises CancellationError once cancel_token asks to stop.
    """
    started = time.perf_counter()
    work = _Work(cancel_token)
    # No other name for the clean formula: it is freed as soon as a step has made a smaller one.
    left: list[list[int]] | None
    left, variables, has_empty_clause = normalise_formula(work.read(clauses))
    if has_empty_clause:
        left = None
    removed: list[int | list[int]] = []
    steps: dict[str, dict[str, float]] = {}
    size = (len(variables), len(clauses))

    def run(name, step):
        """Run a step and count what it removed. True when it changed the formula and something is left to solve."""
        nonlocal left, size, started
        counts = steps.setdefault(name, {"variables": 0, "clauses": 0, "seconds": 0.0})
        before = left if len(steps) > 1 else None  # the first step counts what cleaning removed too
        if left:
            left = step(left, variables, removed, work)
        changed = left is not before
        if left is not None and changed:
            variables_left: set[int] = set()
            for clause in work.read(left):
                variables_left.update(map(abs, clause))
            counts["variables"] += size[0] - len(variables_left)
            counts["clauses"] += size[1] - len(left)
            size = (len(variables_left), len(left))
        now = time.perf_counter()
        counts["seconds"] += now - started
        started = now
        return changed and bool(left)

    run("basic", _basic)
    for on, name, step in ((probing, "probing", _probing), (elimination, "elimination", _elimination)):
        # Without a change, Basic would only go on if it had met its limit.
        if on and run(name, step):
            run("basic", _basic)
    if left is None:
        return Simplified([[]], "UNSAT", variables, [], steps)
    return Simplified(left, None if left else "SAT", variables, removed, steps)


def _basic(formula, variables, removed, work):
    """
    Forced values and pure literals, until nothing changes or the work limit is met.

    Return the clauses that are left, or None for a conflict. The literals that
    become true are added to `removed`.
    """
    alive = [True] * len(formula)  # not satisfied by a value worked on so far
    free = []  # per clause: its literals that no value worked on so far makes false
    occurs = defaultdict(list)  # literal -> indices of its clauses; a dict, because the numbers can be huge
    true = set()
    trail = []  # the literals of `true` in order; each one is worked on once

    def assign(lit):
        if lit not in true and -lit not in true:
            true.add(lit)
            trail.append(lit)

    for index, clause in enumerate(work.read(formula)):
        free.append(len(clause))
        if len(clause) == 1:
            assign(clause[0])
        for lit in clause:
            occurs[lit].append(index)
    # Clauses alive per literal.
    count = {lit: len(indices) for lit, indices in until_stopped(occurs.items(), work.cancel_token)}
    for var in until_stopped(variables, work.cancel_token):
        if (var in count) != (-var in count):
            assign(var if var in count else -var)

    limit = work.done + BASIC_WORK_LIMIT
    for lit in trail:  # grows while it is read
        if work.done > limit:
            break
        for index in occurs[lit]:
            work.add(1)
            if alive[index]:
                alive[index] = False
                work.add(len(formula[index]))
                for other in formula[index]:
                    count[other] -= 1
                    if not count[other]:
                        assign(-other)  # a pure literal now
        for index in occurs.get(-lit, ()):
            work.add(1)
            if alive[index]:
                free[index] -= 1
                if free[index] == 1:
                    work.add(len(formula[index]))
                    # The last literal that is not false. None is found when that one is false
                    # too and not worked on yet: its own turn then finds the conflict.
                    for other in formula[index]:
                        if -other not in true:
                            assign(other)
                            break
                elif not free[index]:
                    return None

    if not trail:
        return formula
    removed.extend(trail)
    # The work limit can leave values that are not worked on: apply all of them here.
    return _apply(true, formula, work)


def _apply(true, formula, work):
    """The clauses that no literal of `true` satisfies, without their false literals; None for a conflict."""
    left = []
    for clause in work.read(formula):
        if true.isdisjoint(clause):
            clause = [lit for lit in clause if -lit not in true]
            if not clause:
                return None
            left.append(clause)
    return left


def _probing(formula, variables, removed, work):
    """
    Try each value, by variable number, and fix the opposite of one that leads to a conflict.
    Go round again until no value does, or the work limit is met.

    Return the clauses that are left, or None when both values of a variable
    lead to a conflict. The literals that become true are added to `removed`.
    """
    implied = defaultdict(list)  # literal -> the literals it forces, each through a clause of two
    watches = defaultdict(list)  # literal -> the longer clauses that watch it: two literals of each clause
    occurring = set()
    for clause in work.read(formula):
        occurring.update(clause)
        if len(clause) == 2:
            implied[-clause[0]].append(clause[1])
            implied[-clause[1]].append(clause[0])
        elif len(clause) > 2:  # Basic leaves a clause of one only at its limit; leaving it out here is safe
            clause = clause[:]  # propagate() changes the order of its literals
            watches[clause[0]].append(clause)
            watches[clause[1]].append(clause)
    variables = [var for var in until_stopped(variables, work.cancel_token) if var in occurring or -var in occurring]
    true = set()
    limit = work.done + PROBING_WORK_LIMIT

    def propagate(lit):
        """
        Make lit true, and all that follows. Return the new literals in order, and False for a conflict.
        At the work limit it stops early: the literals so far do follow, and no conflict was seen.
        """
        true.add(lit)
        trail = [lit]
        for lit in trail:  # grows while it is read
            if work.done > limit:
                break
            forced = implied.get(lit, ())
            work.add(1 + len(forced))
            for other in forced:
                if other not in true:
                    if -other in true:
                        return trail, False
                    true.add(other)
                    trail.append(other)
            false = -lit
            watching = watches.get(false)
            if not watching:
                continue
            kept = watches[false] = []
            for position, clause in enumerate(watching):
                if clause[0] == false:
                    clause[0], clause[1] = clause[1], false
                first = clause[0]
                if first in true:
                    work.add(1)
                    kept.append(clause)
                    continue
                for index in range(2, len(clause)):
                    other = clause[index]
                    if -other not in true:
                        clause[1], clause[index] = other, false
                        watches[other].append(clause)
                        work.add(index)
                        break
                else:
                    work.add(len(clause))
                    kept.append(clause)
                    if -first in true:
                        kept.extend(watching[position + 1 :])
                        return trail, False
                    true.add(first)
                    trail.append(first)
        return trail, True

    found = []
    harmless = set()  # tried since the last find, or followed from such a try: no conflict now either
    found_before = -1
    while found_before < len(found) and work.done <= limit:
        found_before = len(found)
        for lit in (lit for var in until_stopped(variables, work.cancel_token) for lit in (var, -var)):
            if work.done > limit:
                break
            if lit in harmless or lit in true or -lit in true:
                continue
            trail, worked = propagate(lit)
            true.difference_update(trail)
            if worked:
                harmless.update(trail)
                continue
            trail, worked = propagate(-lit)
            if not worked:
                return None
            found.extend(trail)
            harmless.clear()
    if not found:
        return formula
    removed.extend(found)
    return _apply(true, formula, work)


def _elimination(formula, variables, removed, work):
    """
    Replace the clauses of a variable by their combinations, by variable number, when that does not
    make more clauses. After each round, drop every clause that contains a smaller one, or the same
    one again. Go round until nothing changes, or the work limit is met.

    Return the clauses that are left, or None when a combination is empty, which is a conflict.
    For each variable, `removed` gets the clauses that restore() needs to find its value.
    """
    removed_before = len(removed)
    clauses = list(formula)  # None for a clause that is gone; the combinations go to the end
    occurs = defaultdict(list)  # literal -> indices of its clauses, also of some that are gone
    for index, clause in enumerate(work.read(formula)):
        for lit in clause:
            occurs[lit].append(index)
    todo = [var for var in until_stopped(variables, work.cancel_token) if var in occurs or -var in occurs]
    waiting = set(todo)
    limit = work.done + ELIMINATION_WORK_LIMIT

    def drop(index):
        for lit in clauses[index]:
            if abs(lit) not in waiting:  # it has fewer clauses now, so try it again
                waiting.add(abs(lit))
                todo.append(abs(lit))
        clauses[index] = None

    def drop_larger_clauses():
        shorter = defaultdict(list)  # literal -> shorter clauses, each under its rarest literal only
        work.add(len(clauses))
        indices = [index for index, clause in enumerate(until_stopped(clauses, work.cancel_token)) if clause]
        indices.sort(key=lambda index: len(clauses[index]))
        longest = len(clauses[indices[-1]]) if indices else 0

        def contains_a_shorter_one(clause):
            literals = set(clause)
            for lit in clause:
                for other in shorter.get(lit, ()):
                    work.add(1 + len(other))
                    if literals.issuperset(other):
                        return True
                    if work.done > limit:
                        return False
            return False

        for _, same_length in groupby(indices, key=lambda index: len(clauses[index])):
            seen = set()
            kept = []
            for index in same_length:
                clause = clauses[index]
                work.add(1 + len(clause))
                if work.done > limit:
                    return
                literals = tuple(sorted(clause))
                if literals in seen or contains_a_shorter_one(clause):
                    drop(index)
                else:
                    seen.add(literals)
                    kept.append(clause)
            if len(clause) == longest:
                return  # nothing is left to compare with these
            for clause in work.read(kept):
                shorter[min(clause, key=lambda lit: len(occurs[lit]))].append(clause)

    def eliminate(var):
        """False for a conflict."""
        for lit in (var, -var):
            work.add(len(occurs[lit]))
            occurs[lit] = [index for index in occurs[lit] if clauses[index]]
        lit = var if len(occurs[var]) <= len(occurs[-var]) else -var
        few, many = occurs[lit], occurs[-lit]
        rests = []  # the clauses of `few`, without lit
        pairs = []
        size = 0
        for index in few:
            work.add(1 + len(clauses[index]))
            rest = [other for other in clauses[index] if other != lit]
            rests.append(rest)
            opposite = set(map(neg, rest))
            opposite.add(lit)
            for other_index in many:
                clause = clauses[other_index]
                work.add(1 + len(clause))
                if opposite.isdisjoint(clause):  # else the combination is always true
                    pairs.append((rest, opposite, clause))
                    size += len(rest) + len(clause)
                if len(pairs) > len(few) + len(many) or work.done + size > limit:
                    return True
        for rest, opposite, clause in pairs:
            work.add(len(rest) + len(clause))
            combination = rest + [other for other in clause if -other not in opposite]
            if not combination:
                return False
            for other in combination:
                occurs[other].append(len(clauses))
            clauses.append(combination)
        removed.extend([lit, *rest] for rest in rests)
        if many:
            removed.append(-lit)
        for index in (*few, *many):
            drop(index)
        return True

    while todo:
        todo.sort()
        this_round, todo[:] = todo[:], []
        for var in this_round:
            if work.done > limit:
                break
            waiting.discard(var)
            if not eliminate(var):
                return None
        if work.done > limit:
            break
        # Not before the first round: on a big formula it would use up the limit, and no variable would go.
        drop_larger_clauses()

    left = [clause for clause in until_stopped(clauses, work.cancel_token) if clause]
    # Dropping a clause makes the list shorter, and all else adds to `removed`.
    return formula if len(left) == len(formula) and len(removed) == removed_before else left
