from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from functools import cached_property
from typing import Any, Callable


Decoder = Callable[[dict[int, bool]], Any]

# Public run statuses. SAT/UNSAT are proofs; UNKNOWN means an incomplete
# solver (or a conflict limit) stopped without a conclusion.
STATUS_SAT = "SAT"
STATUS_UNSAT = "UNSAT"
STATUS_UNKNOWN = "UNKNOWN"
STATUS_TIMEOUT = "TIMEOUT"
STATUS_CANCELLED = "CANCELLED"
STATUS_SKIPPED = "SKIPPED"
STATUS_ERROR = "ERROR"
STATUSES = (
    STATUS_SAT,
    STATUS_UNSAT,
    STATUS_UNKNOWN,
    STATUS_TIMEOUT,
    STATUS_CANCELLED,
    STATUS_SKIPPED,
    STATUS_ERROR,
)
# The start of a benchmark row's error when its case could not be encoded (it then has no formula).
ENCODING_FAILED = "Encoding failed"


@dataclass
class ProblemInstance:
    """
    A CNF formula plus everything needed to explain it.

    problem_type is the registry key of the problem (for example
    "graph_coloring"). params are the validated parameters the instance was
    built from, so the same instance can be rebuilt later. metadata holds
    JSON-friendly facts produced while encoding (edge counts, the effective
    seed, ...). decoder turns a SAT model back into a problem answer.
    """

    name: str
    problem_type: str
    clauses: list[list[int]]
    metadata: dict[str, Any] = field(default_factory=dict)
    decoder: Decoder | None = None
    params: dict[str, Any] = field(default_factory=dict)

    # The two counts walk every clause, and a benchmark case reads them once per solver entry (A24).
    # They are counted on the first read and kept. That is safe because nothing changes `clauses`
    # after `build` returns: the solvers only read it, and `hand_over` runs on the solver child's copy.
    @cached_property
    def variable_count(self) -> int:
        return len({abs(lit) for clause in self.clauses for lit in clause})

    @cached_property
    def max_variable(self) -> int:
        return max((abs(lit) for clause in self.clauses for lit in clause), default=0)

    @property
    def clause_count(self) -> int:
        return len(self.clauses)

    @property
    def size_variables(self) -> int:
        """
        Variable count used by benchmark limit rules.

        Generators with a declared size (n for Random 3-SAT, the header count
        for DIMACS) store it in metadata["variables"]; otherwise the number of
        distinct CNF variables is used.
        """

        declared = self.metadata.get("variables")
        if isinstance(declared, int) and declared > 0:
            return declared
        return self.variable_count

    def decode_solution(self, solution: dict[int, bool] | None) -> Any:
        if solution is None:
            return None
        if self.decoder is None:
            return None
        return self.decoder(solution)


@dataclass
class SolveResult:
    solver: str
    status: str
    elapsed: float
    solution: dict[int, bool] | None
    stats: dict[str, Any] = field(default_factory=dict)
    clauses: int = 0
    error: str | None = None


def _to_dict(value: Any) -> dict[str, Any]:
    """
    The fields of a dataclass as a dict, in field order.

    Not asdict(): that deep-copies every value, including the large grids of a
    visual, for a dict that goes straight onto a queue. The values are shared,
    so do not change them.
    """

    return {item.name: getattr(value, item.name) for item in fields(value)}


@dataclass(frozen=True)
class SimplifiedSummary:
    """What simplifying made of an instance's formula, for the UI. The formula itself is in `cnf_file`."""

    variables: int
    clauses: int
    # "SAT" or "UNSAT" when simplifying decided the formula, so that nothing is left to solve.
    status: str | None
    seconds: float
    # Per step that is on: {"label", "variables", "clauses"}, the last two counting what it removed.
    steps: list[dict[str, Any]]
    cnf_file: str | None
    # The key of its features; None when they failed or were stopped.
    cnf_sha256: str | None

    def to_dict(self) -> dict[str, Any]:
        return _to_dict(self)


@dataclass(frozen=True)
class InstanceSummary:
    """What an encoded instance looks like to the UI: the payload of an instance event."""

    name: str
    problem: str
    params: dict[str, Any]
    variables: int
    clauses: int
    size_variables: int
    max_variable: int
    facts: list[dict[str, Any]]
    visual: Any
    expected: str | None
    encode_seconds: float
    cnf_file: str | None
    # None when the features failed, were stopped or not computed (a rebuilt benchmark case). The
    # full features ride along in the event only: the server stores them once per hash and the job
    # keeps the hash (ADR 0011).
    cnf_sha256: str | None = None
    cnf_features: dict[str, Any] | None = None
    # A SimplifiedSummary as a dict, in the second instance event of a job with Simplify first on.
    simplified: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return _to_dict(self)


@dataclass(frozen=True)
class SolveOutcome:
    """What a solve job's run came to: the payload of a result event."""

    solver: str
    solver_label: str
    options: dict[str, Any]
    options_summary: str
    status: str
    elapsed: float
    stats: dict[str, Any]
    decoded: Any
    verified: bool | None
    check_errors: list[str]
    expected: str | None
    timeout: float | None
    error: str | None
    model_file: str | None

    def to_dict(self) -> dict[str, Any]:
        return _to_dict(self)


OLD_REPEAT_RULE = "This row was made under the old repeat rule, so its formula cannot be rebuilt."


def made_under_old_repeat_rule(row: dict[str, Any]) -> bool:
    """
    Whether a stored row is from before ADR 0019, when a repeat above 1 could run on another instance.

    A solver_seed of None is a new row too (a solver without a seed, a skipped run).
    """

    return row.get("repeat", 1) > 1 and "solver_seed" not in row


@dataclass
class BenchmarkRow:
    """One solver run inside a benchmark."""

    index: int
    case_index: int
    problem: str
    case_label: str
    params: dict[str, Any]
    repeat: int
    solver: str
    solver_label: str
    status: str
    elapsed: float
    variables: int
    clauses: int
    size_variables: int = 0
    expected: str | None = None
    verified: bool | None = None
    check_errors: list[str] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)
    timeout: float | None = None
    rule: str | None = None
    error: str | None = None
    decoded: Any = None
    # The case's formula; its features are stored once per hash on the server (ADR 0011). None when encoding failed.
    cnf_sha256: str | None = None
    # The random_seed the run used. None for a solver without that option and when nothing ran (0 is a seed).
    solver_seed: int | None = None
    # The options of the run's solver entry, the switches that simplify the formula among them. Only in a benchmark
    # whose request has `simplify`: its saved solver entries lack the switches.
    solver_options: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        row = asdict(self)
        if self.solver_options is None:
            del row["solver_options"]  # the rows of every other benchmark stay as they were
        return row
