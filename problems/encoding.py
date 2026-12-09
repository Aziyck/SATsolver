"""
Readable variable numbering and the at-most-one encodings shared by the encoders.

Variables are numbered so that a DIMACS file stays readable by eye: the
digits of a variable spell out what it means. For example the Sudoku
variable 10203 is "row 1, column 2 holds value 3", and graph-coloring
variable 203 is "node 2 has color 3".

The numbers are sparse (Sudoku 9x9 uses values up to 90909 for 729
variables). CDCL and DPLL index arrays by variable number; run_solver
renumbers compactly only formulas whose numbers are above 1,000,000 and
mostly unused, so the encodings stay readable in the logs.

Some encodings add helper variables. HelperVars numbers them after the
highest readable number of the instance, so the readable numbers stay the
same whatever the encoding, and a decoder that reads only them ignores the
helpers.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import NamedTuple

from sat_core.params import Choice, ParamField


def sudoku_var(row: int, col: int, value: int) -> int:
    """Row r, column c holds value v: r*10000 + c*100 + v (sizes up to 99)."""

    return row * 10_000 + col * 100 + value


def readable_pair_var(first: int, second: int, max_second: int) -> int:
    """
    Encode a (first, second) pair as a decimal number.

    The second part takes two digits, or more when max_second needs them:
    (2, 3, 10) -> 203 and (2, 101, 101) -> 2101.
    """

    width = 100
    while max_second >= width:
        width *= 10
    return first * width + second


def color_var(node: int, color: int, colors: int) -> int:
    """Graph coloring: node has color."""

    return readable_pair_var(node, color, colors)


def pairwise_at_most_one(literals: list[int]) -> list[list[int]]:
    """Naive at-most-one constraint: forbid every pair."""

    return [
        [-literals[i], -literals[j]]
        for i in range(len(literals))
        for j in range(i + 1, len(literals))
    ]


class HelperVars:
    """Hands out helper variable numbers, one after the other, above the highest readable number."""

    def __init__(self, highest_readable: int) -> None:
        self.last = highest_readable

    def new(self) -> int:
        self.last += 1
        return self.last


def sequential_at_most_one(literals: list[int], helpers: HelperVars) -> list[list[int]]:
    """
    Sequential counter (Sinz 2005): helper s_i means "one of the first i literals is true".

    x_i sets s_i, s_i carries on to s_(i+1), and x_(i+1) is refused once s_i is
    set. n-1 helpers and 3n-4 clauses, against n(n-1)/2 clauses pairwise.
    """

    n = len(literals)
    s = [helpers.new() for _ in range(n - 1)]
    clauses = [[-literals[0], s[0]]]
    for i in range(1, n - 1):
        clauses.append([-literals[i], s[i]])
        clauses.append([-s[i - 1], s[i]])
        clauses.append([-literals[i], -s[i - 1]])
    clauses.append([-literals[n - 1], -s[n - 2]])
    return clauses


class AmoEncoding(NamedTuple):
    """One at-most-one encoding: its form choice, its clauses and its size for a group of n >= 3 literals."""

    choice: Choice
    clauses: Callable[[list[int], HelperVars], list[list[int]]]
    size: Callable[[int], tuple[int, int]]  # (helper variables, clauses)


# The one list of encodings: at_most_one, at_most_one_size and the field's choices all read it.
AMO_ENCODINGS: dict[str, AmoEncoding] = {
    "pairwise": AmoEncoding(
        Choice("pairwise", "Pairwise", "Forbids every pair: no helper variables, n(n-1)/2 clauses per group."),
        lambda literals, _helpers: pairwise_at_most_one(literals),
        lambda n: (0, comb2(n)),
    ),
    "sequential": AmoEncoding(
        Choice("sequential", "Sequential", "A counter along the group: n-1 helper variables, 3n-4 clauses per group."),
        sequential_at_most_one,
        lambda n: (n - 1, 3 * n - 4),
    ),
}


def amo_encoding(name: str) -> AmoEncoding:
    if name not in AMO_ENCODINGS:
        raise ValueError(f"Unknown at-most-one encoding {name!r}")
    return AMO_ENCODINGS[name]


def at_most_one(literals: list[int], encoding: str, helpers: HelperVars) -> list[list[int]]:
    """
    Clauses that allow at most one of the literals to be true, in the chosen encoding.

    A group of at most 2 literals is always pairwise: one clause, which no
    encoding with helper variables beats.
    """

    chosen = amo_encoding(encoding)
    if len(literals) <= 2:
        return pairwise_at_most_one(literals)
    return chosen.clauses(literals, helpers)


def at_most_one_size(n: int, encoding: str) -> tuple[int, int]:
    """(helper variables, clauses) that at_most_one adds for a group of n literals, for estimate()."""

    chosen = amo_encoding(encoding)
    return (0, comb2(n)) if n <= 2 else chosen.size(n)


def amo_encoding_field() -> ParamField:
    """The "At-most-one encoding" field, the same for every problem that offers it."""

    return ParamField(
        "amo_encoding",
        "At-most-one encoding",
        "choice",
        default="pairwise",
        choices=tuple(encoding.choice for encoding in AMO_ENCODINGS.values()),
        sweepable=True,
        help="How each \"at most one of these\" group becomes clauses. Every choice has the same solutions.",
    )


def comb2(n: int) -> int:
    return n * (n - 1) // 2 if n > 1 else 0
