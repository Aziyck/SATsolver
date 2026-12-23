"""
CNF features: a stable identity and cheap structural measures of a formula.

`cnf_features(instance)` is the one entry point; `CNF_FEATURE_SPECS` is the
one description of every field (key, label, unit, type, group, meaning), so
labels, units and types are read from it and never hard-coded elsewhere; a
consumer formats a value by its spec's type, not by the value. Every field is
defined in docs/algorithms/cnf-features.md.

Terms used in the definitions below: a *literal occurrence* is one literal in
one clause, so duplicates inside a clause count each time (nothing is
normalised, as in the hash); n is the number of distinct variables that occur,
m the number of clauses, L the number of literal occurrences.

The groups: Identity, Size, Clause lengths, Polarity, Variable degree,
Structure, Random 3-SAT, Regularity and the bookkeeping keys. Fields that
cannot be computed (a share of zero clauses, the mean of no variables) are
None, never 0. The Structure fields read the formula by what it means, not by
how it is written: a clause is its set of literals, so `(1 1)` is a unit and
`(1 1 2)` is binary.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cached_property
from itertools import chain, compress
import hashlib
import math
from operator import mul
from time import perf_counter
from typing import Any, Literal, get_args
import zlib

from sat_core.dimacs import canonical_dimacs_lines
from sat_core.models import ProblemInstance
from sat_core.runtime import EVENT_LOG, EventCallback, RunToken, cancel_requested, emit, timeout_requested

# Raised whenever a field is added, removed or redefined, the hash rule included. Version 1 is
# the whole Tier 1 set (CNF-1 and CNF-2): nothing stored or sent features before it was complete.
CNF_FEATURES_VERSION = 1


# The four types of the export's data dictionary. A "number" is a float, also when its value is
# whole, so a mean of exactly 3 is not formatted like a count.
FeatureType = Literal["text", "integer", "number", "boolean"]


@dataclass(frozen=True)
class CnfFeatureSpec:
    key: str
    label: str
    unit: str
    type: FeatureType
    group: str
    meaning: str


def _spec(key: str, label: str, unit: str, value_type: FeatureType, group: str, meaning: str) -> CnfFeatureSpec:
    # Checked here, so a misspelt type fails when the module loads, not in a consumer.
    if value_type not in get_args(FeatureType):
        raise ValueError(f"{key}: unknown feature type {value_type!r}")
    return CnfFeatureSpec(key, label, unit, value_type, group, meaning)


# `version` and `error` are bookkeeping, not features: they are not listed here.
CNF_FEATURE_SPECS: tuple[CnfFeatureSpec, ...] = (
    _spec("cnf_sha256", "CNF hash", "", "text", "Identity",
          "SHA-256 of the canonical DIMACS text; equal hashes mean the same clauses."),
    _spec("cnf_variables", "Variables", "variables", "integer", "Size",
          "Distinct variables that occur in a clause."),
    _spec("cnf_max_variable", "Largest variable", "", "integer", "Size",
          "The largest variable number used; above the variable count when numbers are skipped."),
    _spec("cnf_clauses", "Clauses", "clauses", "integer", "Size",
          "Number of clauses, duplicates and empty clauses included."),
    _spec("cnf_literals", "Literal occurrences", "literals", "integer", "Size",
          "Total length of all clauses."),
    _spec("cnf_clause_variable_ratio", "Clauses per variable", "clauses/variable", "number", "Size",
          "Clauses divided by distinct variables; empty when no variable occurs."),
    _spec("cnf_clause_length_min", "Shortest clause", "literals", "integer", "Clause lengths",
          "Fewest literals in a clause; 0 for an empty clause."),
    _spec("cnf_clause_length_mean", "Mean clause length", "literals", "number", "Clause lengths",
          "Literal occurrences divided by clauses."),
    _spec("cnf_clause_length_max", "Longest clause", "literals", "integer", "Clause lengths",
          "Most literals in a clause."),
    _spec("cnf_unit_share", "Unit clauses", "fraction", "number", "Clause lengths",
          "Share of clauses with exactly one literal."),
    _spec("cnf_binary_share", "Binary clauses", "fraction", "number", "Clause lengths",
          "Share of clauses with exactly two literals."),
    _spec("cnf_ternary_share", "Ternary clauses", "fraction", "number", "Clause lengths",
          "Share of clauses with exactly three literals."),
    _spec("cnf_horn_share", "Horn clauses", "fraction", "number", "Clause lengths",
          "Share of clauses with at most one positive literal."),
    _spec("cnf_positive_share", "Positive literals", "fraction", "number", "Polarity",
          "Share of literal occurrences that are positive."),
    _spec("cnf_pure_variables", "Pure variables", "variables", "integer", "Polarity",
          "Variables that occur with one sign only."),
    _spec("cnf_pure_fixpoint_variables", "Pure variables after elimination", "variables", "integer", "Polarity",
          "Variables absent from the formula left once pure literal elimination is repeated until nothing changes."),
    _spec("cnf_polarity_balance_mean", "Polarity balance, mean", "ratio", "number", "Polarity",
          "Mean over variables of the rarer sign's occurrences divided by the commoner sign's: 1 balanced, 0 pure."),
    _spec("cnf_polarity_balance_std", "Polarity balance, std", "ratio", "number", "Polarity",
          "Population standard deviation of the per-variable polarity balance."),
    _spec("cnf_polarity_balance_min", "Polarity balance, min", "ratio", "number", "Polarity",
          "Lowest per-variable polarity balance."),
    _spec("cnf_polarity_balance_max", "Polarity balance, max", "ratio", "number", "Polarity",
          "Highest per-variable polarity balance."),
    _spec("cnf_degree_mean", "Variable degree, mean", "occurrences", "number", "Variable degree",
          "Mean over variables of the degree, the number of literal occurrences of the variable in either sign."),
    _spec("cnf_degree_std", "Variable degree, std", "occurrences", "number", "Variable degree",
          "Population standard deviation of the variable degree."),
    _spec("cnf_degree_max", "Variable degree, max", "occurrences", "integer", "Variable degree",
          "The highest variable degree."),
    _spec("cnf_degree_gini", "Variable degree, Gini", "ratio", "number", "Variable degree",
          "Gini coefficient of the variable degrees: 0 when every variable has the same degree, towards 1 when a few carry most occurrences."),
    _spec("cnf_components", "Connected components", "components", "integer", "Structure",
          "Connected components of the variable graph, where two variables are joined when they share a clause."),
    _spec("cnf_largest_component_share", "Largest component", "fraction", "number", "Structure",
          "Variables in the largest connected component divided by the variable count."),
    _spec("cnf_root_units", "Variables fixed by unit propagation", "variables", "integer", "Structure",
          "Variables whose value unit propagation forces with no decisions; empty when propagation meets a conflict."),
    _spec("cnf_root_conflict", "Conflict by unit propagation", "", "boolean", "Structure",
          "True when unit propagation with no decisions falsifies a clause (an empty clause included): the formula is UNSAT."),
    _spec("cnf_implication_sccs", "Implication classes", "classes", "integer", "Structure",
          "Strongly connected components of two or more literals in the binary implication graph; a component and its mirror image (every literal negated) count once."),
    _spec("cnf_equivalent_variables", "Equivalent variables", "variables", "integer", "Structure",
          "Variables that lie in an implication class together with a different variable: equal to it or to its negation in every model."),
    _spec("cnf_threshold_ratio", "Distance to the 3-SAT threshold", "ratio", "number", "Random 3-SAT",
          "Clauses per variable divided by 4.267, the satisfiability threshold of uniform random 3-SAT; empty for every other problem."),
    _spec("cnf_compression_ratio", "Compression ratio", "ratio", "number", "Regularity",
          "zlib-compressed size of the canonical DIMACS text divided by its size; low means a regular formula."),
    _spec("cnf_seconds", "Time to compute", "s", "number", "Bookkeeping",
          "Seconds spent computing the features; not part of any run's elapsed time."),
)

_IS_POSITIVE = (0).__lt__  # C-level "lit > 0", to count a clause's positive literals
_IS_BINARY = (2).__eq__
# Satisfiability threshold of uniform random 3-SAT (clauses per variable). The key is
# problems/random_3sat.py's; sat_core cannot import it, a test pins the two together.
_RANDOM_3SAT_KEY = "random_3sat"
_RANDOM_3SAT_THRESHOLD = 4.267
# zlib level 1 is 5 times faster than the default 6 on a 9 MB text (0.26 s against 1.3 s) and still
# measures regularity; the ratio is only comparable between formulas at the same level.
_COMPRESSION_LEVEL = 1
_PURE_SCAN_ROUNDS = 8  # rounds of pure literal elimination done by scanning before the occurrence table is built
_HASH_CHUNK_LINES = 4096  # lines joined before each hash/compress call, so the per-call cost is spread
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
    formula = _Formula(clauses)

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
    # Pass 2: polarity and degree of each variable.
    positive = sum(count for lit, count in literal_counts.items() if lit > 0)
    balances = []
    degrees = []
    for v in variables:
        up = literal_counts.get(v, 0)
        down = literal_counts.get(-v, 0)
        balances.append(min(up, down) / max(up, down))
        degrees.append(up + down)
    balance_mean, balance_std = _mean_and_std(balances)
    degree_mean, degree_std = _mean_and_std(degrees)
    degree_gini = _gini(degrees, total)

    if _cancelled(token):
        return None
    # Pass 3: pure literals, then the elimination fixpoint.
    pure = [lit for lit in literal_counts if -lit not in literal_counts]
    fixpoint = _pure_fixpoint_variables(clauses, literal_counts, pure, n, formula)

    if _cancelled(token):
        return None
    # Pass 4: connected components of the variable graph.
    component_sizes = _component_sizes(clauses)

    if _cancelled(token):
        return None
    # Pass 5: unit propagation at level 0.
    root_units, root_conflict = _root_propagation(clauses, formula)
    # The occurrence table's last user is done: free it, so it never sits next to the
    # implication graph or the sorted canonical copy in the job's memory peak (MUST 8).
    formula.__dict__.pop("occurs", None)

    if _cancelled(token):
        return None
    # Pass 6: strongly connected components of the binary implication graph.
    sccs, equivalent = _implication_classes(clauses, formula)

    if _cancelled(token):
        return None
    # Pass 7: the hash and the compression ratio, fed chunk by chunk so only the sorted copy is held, never the whole text.
    digest, compression = _hash_and_compression(clauses)

    ratio = m / n if n else None
    return {
        "cnf_sha256": digest,
        "cnf_variables": n,
        "cnf_max_variable": max(variables, default=0),
        "cnf_clauses": m,
        "cnf_literals": total,
        "cnf_clause_variable_ratio": ratio,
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
        "cnf_degree_mean": degree_mean,
        "cnf_degree_std": degree_std,
        "cnf_degree_max": max(degrees) if n else None,
        "cnf_degree_gini": degree_gini,
        "cnf_components": len(component_sizes),
        "cnf_largest_component_share": max(component_sizes) / n if n else None,
        "cnf_root_units": root_units,
        "cnf_root_conflict": root_conflict,
        "cnf_implication_sccs": sccs,
        "cnf_equivalent_variables": equivalent,
        "cnf_threshold_ratio": (
            ratio / _RANDOM_3SAT_THRESHOLD if ratio is not None and instance.problem_type == _RANDOM_3SAT_KEY else None
        ),
        "cnf_compression_ratio": compression,
    }


class _Formula:
    """Tables several passes share, each built on first use: a pass that has nothing to do never pays for them."""

    def __init__(self, clauses: list[list[int]]) -> None:
        self.clauses = clauses

    @cached_property
    def sizes(self) -> list[int]:
        """Distinct literals per clause: the clause as a set, so (1 1) has size 1."""

        return list(map(len, map(set, self.clauses)))

    @cached_property
    def occurs(self) -> dict[int, list[int]]:
        """For each literal, the indexes of the clauses that hold it (a repeated literal lists its clause once)."""

        table: dict[int, list[int]] = defaultdict(list)
        for index, (clause, size) in enumerate(zip(self.clauses, self.sizes)):
            for lit in clause if size == len(clause) else set(clause):
                table[lit].append(index)
        return table


def _mean_and_std(values: Sequence[float]) -> tuple[float | None, float | None]:
    """Mean and population standard deviation; None for both without values."""

    n = len(values)
    if not n:
        return None, None
    mean = sum(values) / n
    return mean, math.sqrt(sum((value - mean) ** 2 for value in values) / n)


def _gini(degrees: list[int], total: int) -> float | None:
    """Gini coefficient of the degrees from the sorted values: (2 sum(i x_i) - (n + 1) sum(x)) / (n sum(x)), in exact integers."""

    n = len(degrees)
    if not n:
        return None
    weighted = sum(map(mul, range(1, n + 1), sorted(degrees)))
    return (2 * weighted - (n + 1) * total) / (n * total)


def _hash_and_compression(clauses: list[list[int]]) -> tuple[str, float]:
    """SHA-256 of the canonical DIMACS text, and the zlib size of the same text over its plain size."""

    hasher = hashlib.sha256()
    compressor = zlib.compressobj(_COMPRESSION_LEVEL)
    plain = packed = 0
    chunk: list[str] = []

    def feed() -> None:
        nonlocal plain, packed
        data = "".join(chunk).encode("ascii")
        chunk.clear()
        hasher.update(data)
        packed += len(compressor.compress(data))
        plain += len(data)

    for line in canonical_dimacs_lines(clauses):
        chunk.append(line)
        if len(chunk) >= _HASH_CHUNK_LINES:
            feed()
    feed()
    packed += len(compressor.flush())
    return hasher.hexdigest(), packed / plain  # the header line makes plain at least 10 bytes


def _component_sizes(clauses: list[list[int]]) -> list[int]:
    """
    Sizes of the connected components of the variable graph (two variables are
    joined when a clause holds both). Each variable points at the member list
    of its component; a clause that joins two components moves the smaller
    list into the larger, so every variable moves at most log n times.
    """

    members_of: dict[int, list[int]] = {}
    for clause in clauses:
        joined: list[int] | None = None
        for lit in clause:
            var = lit if lit > 0 else -lit
            members = members_of.get(var)
            if members is None:
                if joined is None:
                    joined = [var]
                else:
                    joined.append(var)
                members_of[var] = joined
            elif joined is None:
                joined = members
            elif members is not joined:
                if len(members) > len(joined):
                    members, joined = joined, members
                joined.extend(members)
                for moved in members:
                    members_of[moved] = joined
    return [len(members) for members in {id(members): members for members in members_of.values()}.values()]


def _root_propagation(clauses: list[list[int]], formula: _Formula) -> tuple[int | None, bool]:
    """
    Unit propagation with no decisions: (variables it fixes, whether it falsifies a clause).

    The count is None on a conflict: which variables were fixed before the
    conflict was met depends on the order of the clauses, and the same formula
    must give the same features. Without a conflict the fixed set is the same
    in any order.
    """

    sizes = formula.sizes
    if 0 in sizes:
        return None, True  # an empty clause
    if 1 not in sizes:
        return 0, False  # nothing to propagate: the occurrence table is never built

    occurs = formula.occurs
    remaining = list(sizes)  # literals of each clause not yet false
    satisfied = bytearray(len(clauses))
    true_lits: set[int] = set()
    queue: list[int] = []
    for index in compress(range(len(clauses)), map((1).__eq__, sizes)):
        lit = clauses[index][0]
        if -lit in true_lits:
            return None, True
        if lit not in true_lits:
            true_lits.add(lit)
            queue.append(lit)
    while queue:
        lit = queue.pop()
        for index in occurs.get(lit, ()):
            satisfied[index] = 1
        for index in occurs.get(-lit, ()):
            if satisfied[index]:
                continue
            remaining[index] -= 1
            if remaining[index] > 1:
                continue
            # One literal is left (or none: the clause is falsified). A literal already queued
            # false counts as false here even before its turn, so the scan skips it.
            for other in clauses[index]:
                if -other not in true_lits:
                    break
            else:
                return None, True
            if other not in true_lits:
                true_lits.add(other)
                queue.append(other)
    return len(true_lits), False


def _implication_classes(clauses: list[list[int]], formula: _Formula) -> tuple[int, int]:
    """
    (implication classes, equivalent variables) from the strongly connected
    components of the binary implication graph: a clause (a b) gives the
    edges -a -> b and -b -> a. The graph is symmetric under negating every
    literal, so a component with two literals or more comes with a mirror image;
    the pair counts once. A component holding both signs of a variable is its
    own mirror image.
    """

    sizes = formula.sizes
    if 2 not in sizes:
        return 0, 0
    graph: dict[int, list[int]] = defaultdict(list)
    for clause in compress(clauses, map(_IS_BINARY, sizes)):
        a, b = set(clause)
        graph[-a].append(b)
        graph[-b].append(a)

    # Tarjan's algorithm, with the recursion kept on an explicit stack.
    order: dict[int, int] = {}
    low: dict[int, int] = {}
    on_stack: set[int] = set()
    stack: list[int] = []
    own_mirror = 0
    paired = 0
    equivalent: set[int] = set()
    for root in list(graph):
        if root in order:
            continue
        order[root] = low[root] = len(order)
        stack.append(root)
        on_stack.add(root)
        work = [(root, iter(graph[root]))]
        while work:
            node, successors = work[-1]
            for nxt in successors:
                if nxt not in order:
                    order[nxt] = low[nxt] = len(order)
                    stack.append(nxt)
                    on_stack.add(nxt)
                    work.append((nxt, iter(graph.get(nxt, ()))))
                    break
                if nxt in on_stack and order[nxt] < low[node]:
                    low[node] = order[nxt]
            else:
                work.pop()
                if work and low[node] < low[work[-1][0]]:
                    low[work[-1][0]] = low[node]
                if low[node] != order[node]:
                    continue
                component = []
                while True:
                    member = stack.pop()
                    on_stack.discard(member)
                    component.append(member)
                    if member == node:
                        break
                if len(component) < 2:
                    continue
                members = set(component)
                if any(-lit in members for lit in members):
                    own_mirror += 1
                else:
                    paired += 1
                component_vars = {abs(lit) for lit in members}
                if len(component_vars) >= 2:
                    equivalent |= component_vars
    return own_mirror + paired // 2, len(equivalent)


def _pure_fixpoint_variables(
    clauses: list[list[int]], literal_counts: Counter, pure: list[int], n: int, formula: _Formula,
) -> int:
    """
    Variables absent from the formula once pure literal elimination has run to
    a fixpoint: a pure literal is set true, which removes every clause holding
    it, which can make another literal pure. A variable none of whose clauses
    are left counts as eliminated, whichever way it was emptied.

    The first rounds scan the clauses with a C-level set test, which is cheap
    when few literals are pure (random formulas: a few dozen at 100,000
    variables). A longer cascade (structured encodings) would cost one scan
    per round, so after _PURE_SCAN_ROUNDS the occurrence table takes over.
    """

    if not pure:
        return 0
    live = Counter(literal_counts)  # literal occurrences in the clauses not yet removed
    removed = bytearray(len(clauses))

    def remove(index: int, candidates: list[int]) -> None:
        removed[index] = 1
        for other in clauses[index]:
            live[other] -= 1
            if live[other] == 0:
                del live[other]
                if -other in live:
                    candidates.append(-other)  # may have just become pure

    candidates = list(pure)  # the occurrence phase pops from it; the caller's list stays whole
    for _ in range(_PURE_SCAN_ROUNDS):
        # Counts only fall, so a literal that was pure stays pure until it vanishes.
        pure_now = {lit for lit in candidates if lit in live and -lit not in live}
        candidates = []
        if not pure_now:
            break
        for index, disjoint in enumerate(map(pure_now.isdisjoint, clauses)):
            if not disjoint and not removed[index]:
                remove(index, candidates)
    else:
        occurs = formula.occurs
        pending = candidates
        while pending:
            lit = pending.pop()
            if lit not in live or -lit in live:
                continue
            for index in occurs[lit]:
                if not removed[index]:
                    remove(index, pending)
    return n - len({abs(lit) for lit in live})
