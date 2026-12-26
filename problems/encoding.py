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

import math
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


COMMANDER_GROUP = 3
# Up to these sizes a group is written pairwise: there pairwise has no more clauses and no helpers (#395).
COMMANDER_PAIRWISE_UP_TO = 5
PRODUCT_PAIRWISE_UP_TO = 6


def commander_at_most_one(literals: list[int], helpers: HelperVars) -> list[list[int]]:
    """
    Commander encoding (Klieber and Kwon 2007), with groups of 3.

    Each group gets a commander variable that every literal of the group sets
    (a single literal is its own commander). The group is pairwise, and the
    commanders are an at-most-one group of their own, one level up. Only
    "literal implies commander" is needed: two true literals in one group
    break the pairwise clause, and in two groups they set two commanders.
    """

    if len(literals) <= COMMANDER_PAIRWISE_UP_TO:
        return pairwise_at_most_one(literals)
    clauses: list[list[int]] = []
    commanders = []
    for start in range(0, len(literals), COMMANDER_GROUP):
        group = literals[start:start + COMMANDER_GROUP]
        if len(group) == 1:
            commanders.append(group[0])
            continue
        commander = helpers.new()
        commanders.append(commander)
        clauses += pairwise_at_most_one(group)
        clauses += [[-literal, commander] for literal in group]
    return clauses + commander_at_most_one(commanders, helpers)


def commander_size(n: int) -> tuple[int, int]:
    if n <= COMMANDER_PAIRWISE_UP_TO:
        return 0, comb2(n)
    full, rest = divmod(n, COMMANDER_GROUP)
    helper_count, clause_count = full, full * (comb2(COMMANDER_GROUP) + COMMANDER_GROUP)
    if rest == 2:  # a group of 1 needs no commander
        helper_count, clause_count = helper_count + 1, clause_count + 1 + 2
    upper_helpers, upper_clauses = commander_size(full + (rest > 0))
    return helper_count + upper_helpers, clause_count + upper_clauses


def product_at_most_one(literals: list[int], helpers: HelperVars) -> list[list[int]]:
    """
    Product encoding (Chen 2010): the literals sit in a grid of p rows and q = ceil(sqrt n) columns.

    A literal sets the variable of its row and the variable of its column. The
    row variables and the column variables are each an at-most-one group of
    their own. Two true literals differ in a row or a column, so they set two
    row variables or two column variables.
    """

    n = len(literals)
    if n <= PRODUCT_PAIRWISE_UP_TO:
        return pairwise_at_most_one(literals)
    columns = math.isqrt(n - 1) + 1  # ceil(sqrt(n))
    rows = -(-n // columns)
    row_vars = [helpers.new() for _ in range(rows)]
    column_vars = [helpers.new() for _ in range(columns)]
    clauses = []
    for index, literal in enumerate(literals):
        clauses.append([-literal, row_vars[index // columns]])
        clauses.append([-literal, column_vars[index % columns]])
    return clauses + product_at_most_one(row_vars, helpers) + product_at_most_one(column_vars, helpers)


def product_size(n: int) -> tuple[int, int]:
    if n <= PRODUCT_PAIRWISE_UP_TO:
        return 0, comb2(n)
    columns = math.isqrt(n - 1) + 1
    rows = -(-n // columns)
    row_helpers, row_clauses = product_size(rows)
    column_helpers, column_clauses = product_size(columns)
    return rows + columns + row_helpers + column_helpers, 2 * n + row_clauses + column_clauses


def binary_at_most_one(literals: list[int], helpers: HelperVars) -> list[list[int]]:
    """
    Binary encoding (Frisch et al. 2005): ceil(log2 n) helper bits spell the index of the true literal.

    Literal i forces every bit to its value in the binary form of i. Two
    different indices differ in one bit, which would need both values.
    """

    bits = [helpers.new() for _ in range(binary_bit_count(len(literals)))]
    return [
        [-literal, bit if (index >> position) & 1 else -bit]
        for index, literal in enumerate(literals)
        for position, bit in enumerate(bits)
    ]


def binary_bit_count(n: int) -> int:
    return (n - 1).bit_length()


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
    "commander": AmoEncoding(
        Choice("commander", "Commander", "A leader per group of 3, then the leaders: about n/2 helper variables, under 3n clauses per group."),
        commander_at_most_one,
        commander_size,
    ),
    "product": AmoEncoding(
        Choice("product", "Product", "The literals in a grid, one variable per row and column: 2 sqrt(n) to 4 sqrt(n) helper variables, under 3n clauses per group."),
        product_at_most_one,
        product_size,
    ),
    "binary": AmoEncoding(
        Choice("binary", "Binary", "Helper bits spell the index of the true literal: ceil(log2 n) helper variables, n ceil(log2 n) clauses per group."),
        binary_at_most_one,
        lambda n: (binary_bit_count(n), n * binary_bit_count(n)),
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


def exactly_k(literals: list[int], k: int, helpers: HelperVars) -> list[list[int]]:
    """
    Sequential counter (after Sinz 2005) that allows exactly k of the literals to be true.

    Helper r(i, j), for j <= min(i, k), means "at least j of the first i
    literals are true". The clauses fix it both ways: upward (a true literal
    or an earlier register sets it) so that r(i-1, k) can refuse the next
    literal, and downward (it needs an earlier register or the literal) so
    that the final unit clause r(n, k) can ask for k. A register with j > i is
    false and gets no variable. Each allowed assignment of the literals has
    exactly one assignment of the helpers.
    """

    n = len(literals)
    if not 0 <= k <= n:
        raise ValueError(f"exactly {k} of {n} literals is not possible")
    if k == 0:
        return [[-literal] for literal in literals]
    registers: list[dict[int, int]] = []
    clauses = []
    for i, literal in enumerate(literals):
        earlier = registers[-1] if registers else {}
        here = {j: helpers.new() for j in range(1, min(i + 1, k) + 1)}
        for j, register in here.items():
            same = earlier.get(j)  # at least j among the earlier literals
            if j == 1:
                clauses.append([-literal, register])
            else:
                clauses.append([-literal, -earlier[j - 1], register])
                clauses.append([-register, earlier[j - 1]] + ([same] if same else []))
            if same:
                clauses.append([-same, register])
            clauses.append([-register, literal] + ([same] if same else []))
        if k in earlier:
            clauses.append([-literal, -earlier[k]])
        registers.append(here)
    clauses.append([registers[-1][k]])
    return clauses


def exactly_k_size(n: int, k: int) -> tuple[int, int]:
    """(helper variables, clauses) that exactly_k adds for n literals, for estimate()."""

    if k == 0:
        return 0, n
    # Row i has min(i, k) registers, so n k - k(k-1)/2 in all. Each register has two clauses with
    # its literal, one more down when j > 1, and one up from the earlier row when that has j; each
    # row after the k-th refuses one literal; and the final unit clause. In all 4 H - 2k + 1.
    helper_count = n * k - comb2(k)
    return helper_count, 4 * helper_count - 2 * k + 1


def label_with_choice(label: str, params: dict, field: str, default: str, short: str) -> str:
    """A case label with the choice added: the default keeps today's labels, another value must not share them in a sweep."""

    value = params.get(field, default)
    return label if value == default else f"{label} {short}={value}"


def label_with_amo(label: str, params: dict) -> str:
    return label_with_choice(label, params, "amo_encoding", "pairwise", "amo")


def comb2(n: int) -> int:
    return n * (n - 1) // 2 if n > 1 else 0
