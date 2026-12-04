"""Input formula preparation shared by the SAT solvers."""

from collections.abc import Iterable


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
