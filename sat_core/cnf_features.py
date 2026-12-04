"""
CNF features: a stable identity and cheap structural measures of a formula.

`cnf_features(instance)` is the one entry point; `CNF_FEATURE_SPECS` is the
one description of every field (key, label, unit, group, meaning), so labels
and units are read from it and never hard-coded elsewhere. Plan:
docs/plans/cnf-features.md.

Terms used in the definitions below: a *literal occurrence* is one literal in
one clause, so duplicates inside a clause count each time (nothing is
normalised, as in the hash); n is the number of distinct variables that occur,
m the number of clauses, L the number of literal occurrences.

This module holds the Identity, Size, Clause lengths and Polarity groups and
the bookkeeping keys. Fields that cannot be computed (a share of zero clauses,
the mean of no variables) are None, never 0.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import chain
import hashlib
import math
from time import perf_counter
from typing import Any

from sat_core.dimacs import canonical_dimacs_lines
from sat_core.models import ProblemInstance
from sat_core.runtime import EVENT_LOG, EventCallback, RunToken, cancel_requested, emit, timeout_requested

# Raised whenever a field is added, removed or redefined, the hash rule included.
CNF_FEATURES_VERSION = 1


@dataclass(frozen=True)
class CnfFeatureSpec:
    key: str
    label: str
    unit: str
    group: str
    meaning: str


def _spec(key: str, label: str, unit: str, group: str, meaning: str) -> CnfFeatureSpec:
    return CnfFeatureSpec(key, label, unit, group, meaning)


# `version` and `error` are bookkeeping, not features: they are not listed here.
CNF_FEATURE_SPECS: tuple[CnfFeatureSpec, ...] = (
    _spec("cnf_sha256", "CNF hash", "", "Identity",
          "SHA-256 of the canonical DIMACS text; equal hashes mean the same clauses."),
    _spec("cnf_variables", "Variables", "variables", "Size",
          "Distinct variables that occur in a clause."),
    _spec("cnf_max_variable", "Largest variable", "", "Size",
          "The largest variable number used; above the variable count when numbers are skipped."),
    _spec("cnf_clauses", "Clauses", "clauses", "Size",
          "Number of clauses, duplicates and empty clauses included."),
    _spec("cnf_literals", "Literal occurrences", "literals", "Size",
          "Total length of all clauses."),
    _spec("cnf_clause_variable_ratio", "Clauses per variable", "clauses/variable", "Size",
          "Clauses divided by distinct variables; empty when no variable occurs."),
    _spec("cnf_clause_length_min", "Shortest clause", "literals", "Clause lengths",
          "Fewest literals in a clause; 0 for an empty clause."),
    _spec("cnf_clause_length_mean", "Mean clause length", "literals", "Clause lengths",
          "Literal occurrences divided by clauses."),
    _spec("cnf_clause_length_max", "Longest clause", "literals", "Clause lengths",
          "Most literals in a clause."),
    _spec("cnf_unit_share", "Unit clauses", "fraction", "Clause lengths",
          "Share of clauses with exactly one literal."),
    _spec("cnf_binary_share", "Binary clauses", "fraction", "Clause lengths",
          "Share of clauses with exactly two literals."),
    _spec("cnf_ternary_share", "Ternary clauses", "fraction", "Clause lengths",
          "Share of clauses with exactly three literals."),
    _spec("cnf_horn_share", "Horn clauses", "fraction", "Clause lengths",
          "Share of clauses with at most one positive literal."),
    _spec("cnf_positive_share", "Positive literals", "fraction", "Polarity",
          "Share of literal occurrences that are positive."),
    _spec("cnf_pure_variables", "Pure variables", "variables", "Polarity",
          "Variables that occur with one sign only."),
    _spec("cnf_pure_fixpoint_variables", "Pure variables after elimination", "variables", "Polarity",
          "Variables absent from the formula left once pure literal elimination is repeated until nothing changes."),
    _spec("cnf_polarity_balance_mean", "Polarity balance, mean", "ratio", "Polarity",
          "Mean over variables of the rarer sign's occurrences divided by the commoner sign's: 1 balanced, 0 pure."),
    _spec("cnf_polarity_balance_std", "Polarity balance, std", "ratio", "Polarity",
          "Population standard deviation of the per-variable polarity balance."),
    _spec("cnf_polarity_balance_min", "Polarity balance, min", "ratio", "Polarity",
          "Lowest per-variable polarity balance."),
    _spec("cnf_polarity_balance_max", "Polarity balance, max", "ratio", "Polarity",
          "Highest per-variable polarity balance."),
    _spec("cnf_seconds", "Time to compute", "s", "Bookkeeping",
          "Seconds spent computing the features; not part of any run's elapsed time."),
)

_IS_POSITIVE = (0).__lt__  # C-level "lit > 0", to count a clause's positive literals
_KEYS = tuple(spec.key for spec in CNF_FEATURE_SPECS)


def cnf_features(
    instance: ProblemInstance,
    token: RunToken | None = None,
    event_callback: EventCallback | None = None,
) -> dict[str, Any]:
    """
    Compute the features of the instance's formula; `instance.clauses` is only read.

    Never raises: a failure comes back as `error` with every other field None
    except `version`, and one log line. A cancel requested between two passes
    returns the same shape with a "stopped" error, so partial values never look
    real. A skip or a run's timeout is not a stop here: a skipped case still
    needs its hash, and feature time never counts against a run (MUST 7).
    """

    started = perf_counter()
    try:
        values = _compute(instance, token)
    except Exception as exc:  # noqa: BLE001 - features must never change a run (MemoryError included)
        message = f"{type(exc).__name__}: {exc}"
        try:
            emit(event_callback, EVENT_LOG, f"   CNF features failed: {message}")
        except Exception:  # noqa: BLE001 - the log line is best effort; the result still says what failed
            pass
        return _failed(message)
    if values is None:
        return _failed("Stopped before the features were computed")
    values["cnf_seconds"] = perf_counter() - started
    return {"version": CNF_FEATURES_VERSION, **{key: values[key] for key in _KEYS}, "error": None}


def _failed(message: str) -> dict[str, Any]:
    return {"version": CNF_FEATURES_VERSION, **dict.fromkeys(_KEYS), "error": message}


def _cancelled(token: RunToken | None) -> bool:
    # is_cancelled() is also true once the token's timeout has run out; only a real cancel stops here.
    return cancel_requested(token) and not timeout_requested(token)


def _compute(instance: ProblemInstance, token: RunToken | None) -> dict[str, Any] | None:
    """The passes over the clauses; None when a cancel is seen between two of them."""

    clauses = instance.clauses

    if _cancelled(token):
        return None
    # Pass 1: lengths and literal occurrences.
    literal_counts = Counter(chain.from_iterable(clauses))
    length_counts = Counter(map(len, clauses))
    horn = sum(1 for clause in clauses if sum(map(_IS_POSITIVE, clause)) <= 1)
    variables = {abs(lit) for lit in literal_counts}
    m = len(clauses)
    n = len(variables)
    total = sum(literal_counts.values())

    if _cancelled(token):
        return None
    # Pass 2: polarity of each variable.
    positive = sum(count for lit, count in literal_counts.items() if lit > 0)
    balances = [
        min(literal_counts.get(v, 0), literal_counts.get(-v, 0)) / max(literal_counts.get(v, 0), literal_counts.get(-v, 0))
        for v in variables
    ]
    balance_mean = sum(balances) / n if n else None
    balance_std = math.sqrt(sum((b - balance_mean) ** 2 for b in balances) / n) if n else None

    if _cancelled(token):
        return None
    # Pass 3: pure literals, then the elimination fixpoint.
    pure = [lit for lit in literal_counts if -lit not in literal_counts]
    fixpoint = _pure_fixpoint_variables(clauses, literal_counts, pure, n)

    if _cancelled(token):
        return None
    # Pass 4: the hash, fed line by line so only the sorted copy is held, never the whole text.
    hasher = hashlib.sha256()
    for line in canonical_dimacs_lines(clauses):
        hasher.update(line.encode("ascii"))
    digest = hasher.hexdigest()

    return {
        "cnf_sha256": digest,
        "cnf_variables": n,
        "cnf_max_variable": max(variables, default=0),
        "cnf_clauses": m,
        "cnf_literals": total,
        "cnf_clause_variable_ratio": m / n if n else None,
        "cnf_clause_length_min": min(length_counts) if m else None,
        "cnf_clause_length_mean": total / m if m else None,
        "cnf_clause_length_max": max(length_counts) if m else None,
        "cnf_unit_share": length_counts[1] / m if m else None,
        "cnf_binary_share": length_counts[2] / m if m else None,
        "cnf_ternary_share": length_counts[3] / m if m else None,
        "cnf_horn_share": horn / m if m else None,
        "cnf_positive_share": positive / total if total else None,
        "cnf_pure_variables": len(pure),
        "cnf_pure_fixpoint_variables": fixpoint,
        "cnf_polarity_balance_mean": balance_mean,
        "cnf_polarity_balance_std": balance_std,
        "cnf_polarity_balance_min": min(balances) if n else None,
        "cnf_polarity_balance_max": max(balances) if n else None,
    }


def _pure_fixpoint_variables(clauses: list[list[int]], literal_counts: Counter, pure: list[int], n: int) -> int:
    """
    Variables absent from the formula once pure literal elimination has run to
    a fixpoint: a pure literal is set true, which removes every clause holding
    it, which can make another literal pure. A variable none of whose clauses
    are left counts as eliminated, whichever way it was emptied.
    """

    if not pure:
        return 0
    live = Counter(literal_counts)  # literal occurrences in the clauses not yet removed
    occurs: dict[int, list[int]] = defaultdict(list)
    for index, clause in enumerate(clauses):
        for lit in clause:
            occurs[lit].append(index)
    removed = bytearray(len(clauses))
    pending = list(pure)
    while pending:
        lit = pending.pop()
        # Counts only fall, so a literal that was pure stays pure until it vanishes.
        if live.get(lit, 0) == 0 or live.get(-lit, 0) != 0:
            continue
        for index in occurs[lit]:
            if removed[index]:
                continue
            removed[index] = 1
            for other in clauses[index]:
                live[other] -= 1
                if live[other] == 0:
                    del live[other]
                    if -other in live:
                        pending.append(-other)
    return n - len({abs(lit) for lit in live})
