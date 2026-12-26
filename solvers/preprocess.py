"""
Make a formula smaller before the search, and turn a model of the smaller one back.

simplify() keeps a formula SAT exactly when the original is SAT. It has one
step, Basic: apply forced values and pure literals until nothing changes. The
design, with the steps still to come, is docs/plans/preprocessor.md.

The same formula has to give the same result on CPython and PyPy, so an order
goes by variable number or by position. The sets here answer `in` and are
never iterated, because the two order them differently.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
import time

from sat_core.runtime import CancellationError, stop_requested
from solvers.formula import CHECK_EVERY_ITEMS, normalise_formula, until_stopped

# Basic applies values until it has read this many clauses and literals for them. A
# count and not seconds, so that a slow machine gives the same formula. Cleaning and
# listing the formula comes before and is not limited: without it nothing gets smaller.
BASIC_WORK_LIMIT = 10_000_000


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
    # The literals that got the value true, in the order of their removal.
    removed: list[int] = field(default_factory=list)
    # Per step: how many variables and clauses it removed (0 when it ended in a conflict), and its seconds.
    steps: dict[str, dict[str, float]] = field(default_factory=dict)

    def restore(self, model: dict[int, bool]) -> dict[int, bool]:
        """A model of the original, from a model of `clauses` ({} when simplifying decided SAT)."""

        # A variable that is in no clause that is left and got no value can take any: True, as in DPLL.
        restored = {var: model.get(var, True) for var in self.variables}
        for lit in reversed(self.removed):
            restored[abs(lit)] = lit > 0
        return restored


def simplify(clauses, *, probing: bool, elimination: bool, cancel_token=None) -> Simplified:
    """
    Simplify a formula; the input stays as it is, and variables keep their numbers.

    `probing` and `elimination` do nothing yet. Raises CancellationError once
    cancel_token asks to stop.
    """
    started = time.perf_counter()
    work = _Work(cancel_token)
    formula, variables, has_empty_clause = normalise_formula(work.read(clauses))
    removed: list[int] = []
    left = None if has_empty_clause else _basic(formula, variables, removed, work)
    step = {"variables": 0, "clauses": 0, "seconds": 0.0}
    status: str | None = "UNSAT"
    if left is None:
        # A conflict made nothing smaller: it ended the step.
        left = [[]]
    else:
        status = None if left else "SAT"
        variables_left: set[int] = set()
        for clause in work.read(left):
            variables_left.update(map(abs, clause))
        step["variables"] = len(variables) - len(variables_left)
        step["clauses"] = len(clauses) - len(left)
    step["seconds"] = time.perf_counter() - started
    return Simplified(left, status, variables, removed, {"basic": step})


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
    # The work limit can leave values that are not worked on: apply all of them here.
    left = []
    for index, clause in enumerate(work.read(formula)):
        if alive[index] and true.isdisjoint(clause):
            clause = [lit for lit in clause if -lit not in true]
            if not clause:
                return None
            left.append(clause)
    removed.extend(trail)
    return left
