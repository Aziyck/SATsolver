"""
N-Queens: place n queens on an n x n board with no two attacking.

Variable x(r, c) = "a queen stands on row r, column c", numbered
readable_pair_var(r, c, n).

Clauses:
- every row has at least one queen, and at most one;
- every column has at most one queen (with n queens in n rows this forces
  exactly one per column);
- no two queens share a diagonal;
- with implied_clauses = on, every column also has at least one queen. This
  follows from the clauses above, so no solution is lost;
- with symmetry_breaking = on, the queen of row 1 is not in the columns
  after ceil(n/2). A mirrored board is also a solution, and one of the two
  keeps that queen in the left half or the middle column.

Each row, column and diagonal is an "at most one" group, written in the
encoding chosen by the field amo_encoding (problems/encoding.py); helper
variables come after n_queens_var(n, n, n), and the decoder reads only the
readable numbers.
"""

from __future__ import annotations

from typing import Any

from problems.base import ProblemSpec, fact, register_problem
from problems.encoding import HelperVars, amo_encoding_field, at_most_one, at_most_one_size, label_with_amo, label_with_choice, readable_pair_var
from sat_core.models import STATUS_SAT, STATUS_UNSAT, ProblemInstance
from sat_core.params import Choice, ParamField


def n_queens_var(row: int, col: int, size: int) -> int:
    return readable_pair_var(row, col, size)


def diagonals(size: int) -> list[list[tuple[int, int]]]:
    """Every diagonal of both directions with at least 2 cells, each cell list from the top row down."""

    falling = [[(r, r - d) for r in range(1, size + 1) if 1 <= r - d <= size] for d in range(-(size - 1), size)]
    rising = [[(r, s - r) for r in range(1, size + 1) if 1 <= s - r <= size] for s in range(2, 2 * size + 1)]
    return [cells for cells in falling + rising if len(cells) > 1]


def n_queens_clauses(
    size: int, amo_encoding: str = "pairwise", implied_clauses: str = "off", symmetry_breaking: str = "off"
) -> list[list[int]]:
    helpers = HelperVars(n_queens_var(size, size, size))
    clauses = []
    for row in range(1, size + 1):
        cells = [n_queens_var(row, col, size) for col in range(1, size + 1)]
        clauses.append(cells)
        clauses += at_most_one(cells, amo_encoding, helpers)
    for col in range(1, size + 1):
        clauses += at_most_one([n_queens_var(row, col, size) for row in range(1, size + 1)], amo_encoding, helpers)
    for diagonal in diagonals(size):
        clauses += at_most_one([n_queens_var(row, col, size) for row, col in diagonal], amo_encoding, helpers)
    if implied_clauses == "on":  # after the rules, so their clauses keep their order
        clauses += [[n_queens_var(row, col, size) for row in range(1, size + 1)] for col in range(1, size + 1)]
    if symmetry_breaking == "on":
        clauses += [[-n_queens_var(1, col, size)] for col in range((size + 1) // 2 + 1, size + 1)]
    return clauses


def decode_queens(solution: dict[int, bool], size: int) -> dict[str, Any]:
    queens = []
    for row in range(1, size + 1):
        for col in range(1, size + 1):
            if solution.get(n_queens_var(row, col, size)):
                queens.append([row, col])
                break
    return {"queens": queens}


@register_problem
class NQueens(ProblemSpec):
    key = "n_queens"
    title = "N-Queens"
    summary = "Place n queens on an n x n board so that no two attack each other."
    description = (
        "Variables x(r,c) mean a queen stands on (r,c). Every row gets exactly one queen, every "
        "column at most one, and no diagonal holds two."
    )
    category = "puzzle"
    image = "n_queens.jpg"
    result_view = "queens"
    fields = (
        ParamField("size", "Board size n", "int", default=8, minimum=1, maximum=300, sweepable=True, short="n"),
        amo_encoding_field(),
        ParamField(
            "implied_clauses",
            "Implied clauses",
            "choice",
            default="off",
            choices=(
                Choice("off", "Off", "N-Queens: only the rules, which say that a column has at most one queen. No extra clauses."),
                Choice("on", "On", "N-Queens: also says that every column has a queen. The solutions stay the same. n more clauses."),
            ),
            sweepable=True,
            help="N-Queens: On also says that every column has a queen. The solutions stay the same. n more clauses.",
        ),
        ParamField(
            "symmetry_breaking",
            "Symmetry breaking",
            "choice",
            default="off",
            choices=(
                Choice("off", "Off", "N-Queens: only the rules, so a mirrored board is another solution. No extra clauses."),
                Choice("on", "On", "N-Queens: keeps the queen of row 1 in the left half of the board or the middle column. It removes mirrored copies of a board. n/2 more clauses, rounded down."),
            ),
            sweepable=True,
            help="N-Queens: On keeps the queen of row 1 in the left half of the board or the middle column. It removes mirrored copies of a board. n/2 more clauses, rounded down.",
        ),
    )

    def estimate(self, params: dict[str, Any]) -> dict[str, int]:
        n = params["size"]
        # 2n groups of n (rows, columns); per diagonal direction, two diagonals of each length 2..n-1 and one of n.
        groups = [(n, 2 * n + 2)] + [(length, 4) for length in range(2, n)]
        sizes = [(count, at_most_one_size(length, params["amo_encoding"])) for length, count in groups]
        implied = n if params["implied_clauses"] == "on" else 0
        fixed = n // 2 if params["symmetry_breaking"] == "on" else 0
        return {
            "variables": n * n + sum(count * helpers for count, (helpers, _clauses) in sizes),
            "clauses": n + implied + fixed + sum(count * clauses for count, (_helpers, clauses) in sizes),
        }

    def case_label(self, params: dict[str, Any]) -> str:
        label = label_with_choice(label_with_amo(super().case_label(params), params), params, "implied_clauses", "off", "implied")
        return label_with_choice(label, params, "symmetry_breaking", "off", "symmetry")

    def encode(self, params: dict[str, Any]) -> ProblemInstance:
        size = params["size"]
        return ProblemInstance(
            name=self.instance_name(params),
            problem_type=self.key,
            clauses=n_queens_clauses(size, params["amo_encoding"], params["implied_clauses"], params["symmetry_breaking"]),
            metadata={"size": size},
            decoder=lambda solution: decode_queens(solution, size),
        )

    def expected_status(self, instance: ProblemInstance) -> str | None:
        return STATUS_UNSAT if instance.metadata["size"] in (2, 3) else STATUS_SAT

    def check(self, instance: ProblemInstance, decoded: Any) -> list[str]:
        size = instance.metadata["size"]
        queens = decoded["queens"]
        errors = []
        if len(queens) != size:
            errors.append(f"expected {size} queens, found {len(queens)}")
        for index, (r1, c1) in enumerate(queens):
            for r2, c2 in queens[index + 1:]:
                if r1 == r2 or c1 == c2 or abs(r1 - r2) == abs(c1 - c2):
                    errors.append(f"queens at ({r1},{c1}) and ({r2},{c2}) attack each other")
        return errors[:20]

    def describe(self, instance: ProblemInstance) -> list[dict[str, Any]]:
        size = instance.metadata["size"]
        return [fact("Board", f"{size}x{size}"), fact("Queens", size)]

    def visual(self, instance: ProblemInstance) -> dict[str, Any]:
        return {"size": instance.metadata["size"]}

    def preview(self, params: dict[str, Any]) -> dict[str, Any] | None:
        return {"size": params["size"]}
