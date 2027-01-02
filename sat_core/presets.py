"""
Benchmark presets.

A preset is just a benchmark request (see sat_core.benchmark) with a name.
The UI loads a preset into the benchmark builder, where every value (grids,
seeds, solvers, timeouts and limit rules) stays editable. Case counts and
summaries are computed from the request itself, so they cannot drift from
what actually runs.

To add a preset, append a BenchmarkPreset to PRESETS.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sat_core.benchmark import DPLL_FALLBACK_RULE, parse_request


ALL_SOLVERS = [{"solver": "cdcl"}, {"solver": "dpll"}, {"solver": "walksat"}, {"solver": "probsat"}]


@dataclass(frozen=True)
class BenchmarkPreset:
    key: str
    title: str
    description: str
    request: dict[str, Any]
    labels: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        plan = parse_request(self.request)
        return {
            "key": self.key,
            "title": self.title,
            "description": self.description,
            "labels": list(self.labels),
            "request": self.request,
            "cases": len(plan.cases),
            "runs": plan.total_runs,
            "rules": [rule.describe() for rule in plan.rules],
        }


PRESETS: list[BenchmarkPreset] = [
    BenchmarkPreset(
        key="3sat_planted",
        title="Random 3-SAT A: Planted SAT",
        description=(
            "Satisfiable-by-construction formulas across sizes and densities. Compares complete "
            "and local-search solvers where every answer should be SAT."
        ),
        labels=("random 3-sat", "report"),
        request={
            "problems": ["random_3sat"],
            "segments": [
                {"variables": "50, 100, 150, 200", "ratio": "2.5, 3.5, 4.25, 5.5", "mode": "planted", "seed": "1..20"},
                {"variables": "300", "ratio": "3.5, 4.25, 5.5", "mode": "planted", "seed": "1..10"},
            ],
            "solvers": ALL_SOLVERS,
            "repeats": 1,
            "timeout": 30,
            "rules": [
                {"solver": "dpll", "action": "skip", "min_variables": 200},
                DPLL_FALLBACK_RULE,
            ],
            "seed": 1,
        },
    ),
    BenchmarkPreset(
        key="3sat_forced_unsat",
        title="Random 3-SAT B: Forced UNSAT",
        description=(
            "Formulas with a small unsatisfiable core. Only complete solvers can prove UNSAT, so "
            "this compares CDCL with the DPLL baseline."
        ),
        labels=("random 3-sat", "report"),
        request={
            "problems": ["random_3sat"],
            "segments": [
                {"variables": "50, 100", "ratio": "3.5, 4.25, 5.5", "mode": "forced_unsat", "seed": "1..10"},
                {"variables": "150, 200", "ratio": "4.25, 5.5", "mode": "forced_unsat", "seed": "1..10"},
            ],
            "solvers": [{"solver": "cdcl"}, {"solver": "dpll"}],
            "repeats": 1,
            "timeout": 30,
            "rules": [
                {"solver": "dpll", "action": "cap", "min_variables": 150, "seconds": 10},
                {"solver": "dpll", "action": "skip", "min_variables": 200},
                DPLL_FALLBACK_RULE,
            ],
            "seed": 1,
        },
    ),
    BenchmarkPreset(
        key="3sat_mixed",
        title="Random 3-SAT C: Mixed SAT/UNSAT",
        description=(
            "At the phase transition (ratio 4.25), each formula is planted SAT with the given "
            "probability and forced UNSAT otherwise. Local search is capped at 1 s because it "
            "cannot finish on UNSAT formulas."
        ),
        labels=("random 3-sat", "report"),
        request={
            "problems": ["random_3sat"],
            "segments": [
                {"variables": "100, 150, 200", "ratio": "4.25", "mode": "mixed", "sat_percent": "30, 50, 70", "seed": "1..30"},
            ],
            "solvers": ALL_SOLVERS,
            "repeats": 1,
            "timeout": 30,
            "rules": [
                {"solver": "walksat", "action": "cap", "min_variables": 0, "seconds": 1},
                {"solver": "probsat", "action": "cap", "min_variables": 0, "seconds": 1},
                DPLL_FALLBACK_RULE,
            ],
            "seed": 1,
        },
    ),
    BenchmarkPreset(
        key="3sat_phase_transition",
        title="Random 3-SAT phase transition",
        description=(
            "Plain random formulas from ratio 3 to 6. Plot the SAT share and the median time "
            "against the ratio to see the easy-hard-easy pattern peaking near 4.26."
        ),
        labels=("random 3-sat", "classic"),
        request={
            "problems": ["random_3sat"],
            "segments": [{"variables": "30, 50", "ratio": "3..6:0.25", "mode": "random", "seed": "1..10"}],
            "solvers": [{"solver": "cdcl"}],
            "repeats": 1,
            "timeout": 30,
            "rules": [DPLL_FALLBACK_RULE],
            "seed": 1,
        },
    ),
    BenchmarkPreset(
        key="cdcl_heuristics",
        title="CDCL branching heuristics",
        description="The same hard random formulas solved by CDCL with four branching heuristics.",
        labels=("solvers",),
        request={
            "problems": ["random_3sat"],
            "segments": [{"variables": "60", "ratio": "4.26", "mode": "random", "seed": "1..10"}],
            "solvers": [
                {"solver": "cdcl", "options": {"branching": "vsids"}, "label": "CDCL VSIDS"},
                {"solver": "cdcl", "options": {"branching": "moms"}, "label": "CDCL MOMS"},
                {"solver": "cdcl", "options": {"branching": "dlis"}, "label": "CDCL DLIS"},
                {"solver": "cdcl", "options": {"branching": "random", "random_seed": 1}, "label": "CDCL random"},
            ],
            # One random search can be lucky or unlucky; each repeat gives CDCL random a new solver seed.
            "repeats": 5,
            "timeout": 30,
            "rules": [DPLL_FALLBACK_RULE],
            "seed": 1,
        },
    ),
    BenchmarkPreset(
        key="graph_suite",
        title="Graph suite: Clique vs Independent Set",
        description="Clique and Independent Set on exactly the same random graphs, for two target sizes.",
        labels=("graphs",),
        request={
            "problems": ["clique", "independent_set"],
            "segments": [{"graph_mode": "gnp", "nodes": "10, 20, 30", "probability": "0.3, 0.5", "target": "3, 4", "seed": "1..5"}],
            "solvers": [{"solver": "cdcl"}],
            "repeats": 1,
            "timeout": 30,
            "rules": [DPLL_FALLBACK_RULE],
            "seed": 1,
        },
    ),
    BenchmarkPreset(
        key="coloring_threshold",
        title="3-coloring threshold",
        description=(
            "Graph 3-coloring on G(n,d) graphs with growing average degree; random graphs stop "
            "being 3-colorable around d = 4.7."
        ),
        labels=("graphs", "classic"),
        request={
            "problems": ["graph_coloring"],
            "segments": [{"graph_mode": "gnd", "nodes": "20, 40", "average_degree": "2..6:0.5", "colors": 3, "seed": "1..5"}],
            "solvers": [{"solver": "cdcl"}],
            "repeats": 1,
            "timeout": 30,
            "rules": [DPLL_FALLBACK_RULE],
            "seed": 1,
        },
    ),
    BenchmarkPreset(
        key="coloring_colors_per_node",
        title="Colors per node: exactly one vs at least one",
        description=(
            "Graph 4-coloring on the same G(n,d) graphs with both values of Colors per node. Every graph has a "
            "coloring. Open a run with At least one: a node with several colors is drawn as a pie."
        ),
        labels=("graphs",),
        request={
            "problems": ["graph_coloring"],
            "segments": [
                {
                    "graph_mode": "gnd",
                    "nodes": "20, 50",
                    "average_degree": "4",
                    "colors": 4,
                    "node_colors": "exactly_one, at_least_one",
                    # Fixed seeds whose graphs all have a 4-coloring; tests/test_benchmark.py checks it.
                    "seed": "1..5",
                }
            ],
            "solvers": ALL_SOLVERS,
            "repeats": 1,
            "timeout": 30,
            "rules": [DPLL_FALLBACK_RULE],
            "seed": 1,
        },
    ),
    BenchmarkPreset(
        key="sudoku_sizes",
        title="Sudoku sizes",
        description="Generated puzzles of growing size with fewer or more givens, CDCL against DPLL.",
        labels=("puzzles",),
        request={
            "problems": ["sudoku"],
            "segments": [{"source": "generated", "size": "4, 9, 16", "givens": "30, 50", "seed": "1..3"}],
            "solvers": [{"solver": "cdcl"}, {"solver": "dpll"}],
            "repeats": 1,
            "timeout": 30,
            "rules": [DPLL_FALLBACK_RULE],
            "seed": 1,
        },
    ),
]


AMO_ENCODINGS = "pairwise, sequential, commander, product, binary"
SET_ENCODINGS = "slots, counter"


def _encoding_presets(
    name: str,
    title: str,
    problems: list[str],
    complete_segments: list[dict[str, Any]],
    local_segments: list[dict[str, Any]],
    what: str,
) -> list[BenchmarkPreset]:
    """
    The two presets of one encoding comparison: complete solvers, then local search.

    A deterministic solver gains nothing from a second run, so CDCL and DPLL
    run once. Local search is random, so WalkSAT and ProbSAT run 5 repeats,
    each with a new solver seed, on the instances of the complete solvers.
    Local search gets its own N-Queens sizes. On a case without a solution it
    spends its whole budget: UNKNOWN, or TIMEOUT when the time limit comes first.
    """

    def preset(
        kind: str, segments: list[dict[str, Any]], solvers: list[dict[str, Any]], repeats: int, about: str
    ) -> BenchmarkPreset:
        return BenchmarkPreset(
            key=f"encodings_{name}_{kind}",
            title=f"Encodings, {title}: {about}",
            description=f"{what} Solved by {about}.",
            labels=("encodings",),
            request={
                "problems": problems,
                "segments": segments,
                "solvers": solvers,
                "repeats": repeats,
                "timeout": 30,
                "rules": [DPLL_FALLBACK_RULE],
                "seed": 1,
            },
        )

    return [
        preset("complete", complete_segments, [{"solver": "cdcl"}, {"solver": "dpll"}], 1, "CDCL and DPLL"),
        preset("local", local_segments, [{"solver": "walksat"}, {"solver": "probsat"}], 5, "WalkSAT and ProbSAT, 5 repeats"),
    ]


_HAMILTONIAN_SEGMENT = {
    "graph_mode": "gnp",
    "nodes": "12, 16, 20, 24",
    "probability": "0.3",
    "seed": "1..5",
    "amo_encoding": AMO_ENCODINGS,
}
_SUDOKU_SEGMENT = {"source": "generated", "size": "9, 16", "givens": "40", "seed": "1..5", "amo_encoding": AMO_ENCODINGS}
_GRAPH_SUITE_SEGMENT = {
    "graph_mode": "gnp",
    "nodes": "20, 30, 40",
    "probability": "0.5",
    "target": "5, 7",
    "seed": "1..5",
    "set_encoding": SET_ENCODINGS,
}

_QUEENS_IMPLIED_SEGMENT = {"amo_encoding": "pairwise, sequential", "implied_clauses": "off, on"}
_SUDOKU_IMPLIED_SEGMENT = {**_SUDOKU_SEGMENT, **_QUEENS_IMPLIED_SEGMENT, "givens": "30, 40, 50"}
_COLORING_SEGMENT = {
    "graph_mode": "gnd",
    "seed": "1..5",
    "symmetry_breaking": "off, on",
    "node_colors": "exactly_one, at_least_one",
}
# Degrees around the point where G(n,d) graphs stop being k-colorable, so that both answers occur.
_COLORING_SEGMENTS = [
    {**_COLORING_SEGMENT, "colors": 3, "nodes": "200, 300", "average_degree": "4.3, 4.6, 4.9"},
    {**_COLORING_SEGMENT, "colors": 5, "nodes": "40, 60", "average_degree": "11, 12, 13"},
]

# Chapter 4 of the thesis (research question RQ2): encodings and clause options, each with every solver on the same instances.
PRESETS += [
    *_encoding_presets(
        "queens",
        "N-Queens",
        ["n_queens"],
        [{"size": "16, 24, 32, 48", "amo_encoding": AMO_ENCODINGS}],
        [{"size": "12, 16, 20, 24", "amo_encoding": AMO_ENCODINGS}],
        "N-Queens with each at-most-one encoding. Every board has a solution.",
    ),
    *_encoding_presets(
        "sudoku",
        "Sudoku",
        ["sudoku"],
        [_SUDOKU_SEGMENT],
        [_SUDOKU_SEGMENT],
        "Generated 9x9 and 16x16 puzzles with 40% givens, each at-most-one encoding.",
    ),
    *_encoding_presets(
        "hamiltonian",
        "Hamiltonian Path",
        ["hamiltonian_path"],
        [_HAMILTONIAN_SEGMENT],
        [_HAMILTONIAN_SEGMENT],
        "Hamiltonian Path on G(n,p) graphs with each at-most-one encoding. Answers are SAT and UNSAT.",
    ),
    *_encoding_presets(
        "graphs",
        "Clique and Independent Set",
        ["clique", "independent_set"],
        [_GRAPH_SUITE_SEGMENT],
        [_GRAPH_SUITE_SEGMENT],
        "Clique and Independent Set on the same G(n,p) graphs with the slots and counter encodings. Answers are SAT and UNSAT.",
    ),
    *_encoding_presets(
        "queens_implied",
        "N-Queens implied clauses",
        ["n_queens"],
        [{**_QUEENS_IMPLIED_SEGMENT, "size": "16, 24, 32, 48, 64"}],
        [{**_QUEENS_IMPLIED_SEGMENT, "size": "12, 16, 20, 24"}],
        "N-Queens without and with implied clauses, two at-most-one encodings. Every board has a solution.",
    ),
    *_encoding_presets(
        "sudoku_implied",
        "Sudoku implied clauses",
        ["sudoku"],
        [_SUDOKU_IMPLIED_SEGMENT],
        [_SUDOKU_IMPLIED_SEGMENT],
        "Generated 9x9 and 16x16 puzzles without and with implied clauses, two at-most-one encodings.",
    ),
    *_encoding_presets(
        "coloring",
        "Graph Coloring",
        ["graph_coloring"],
        _COLORING_SEGMENTS,
        _COLORING_SEGMENTS,
        "Graph 3- and 5-coloring on G(n,d) graphs, with and without symmetry breaking and with both values "
        "of Colors per node. Answers are SAT and UNSAT.",
    ),
]


SIMPLIFY_FIVE_VALUES = ["off", "basic", "probing", "elimination", "all"]
_SIMPLIFY_SUDOKU_SEGMENT = {"source": "generated", "size": "9, 16", "givens": "40", "seed": "1..5"}


def _simplify_presets() -> list[BenchmarkPreset]:
    """Two presets that compare the five simplify settings on generated Sudoku: complete solvers, then local search."""

    def preset(kind: str, solvers: list[dict[str, Any]], repeats: int, about: str) -> BenchmarkPreset:
        return BenchmarkPreset(
            key=f"simplify_sudoku_{kind}",
            title=f"Simplify the formula, Sudoku: {about}",
            description=(
                "Generated 9x9 and 16x16 puzzles with 40% givens, across Off, Basic, Basic + Probing, "
                f"Basic + Elimination and all three steps. Every puzzle has a solution. Solved by {about}."
            ),
            labels=("simplify",),
            request={
                "problems": ["sudoku"],
                "segments": [_SIMPLIFY_SUDOKU_SEGMENT],
                "simplify": list(SIMPLIFY_FIVE_VALUES),
                "solvers": solvers,
                "repeats": repeats,
                "timeout": 30,
                "rules": [DPLL_FALLBACK_RULE],
                "seed": 1,
            },
        )

    return [
        preset("complete", [{"solver": "cdcl"}, {"solver": "dpll"}], 1, "CDCL and DPLL"),
        preset("local", [{"solver": "walksat"}, {"solver": "probsat"}], 5, "WalkSAT and ProbSAT, 5 repeats"),
    ]


PRESETS += _simplify_presets()


def all_presets() -> list[BenchmarkPreset]:
    return list(PRESETS)


def get_preset(key: str) -> BenchmarkPreset:
    for preset in PRESETS:
        if preset.key == key:
            return preset
    raise ValueError(f"Unknown preset: {key}")
