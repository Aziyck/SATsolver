"""
Independent set of size k, in one of two set encodings (the field set_encoding).

slots (the default): variable x(s, v) = "slot s of the set holds node v",
numbered readable_pair_var(s, v, n). Using k slots turns "at least k nodes"
into "exactly k distinct nodes", which is equivalent for this decision
problem. Clauses:
- each slot holds exactly one node;
- a node fills at most one slot;
- the two ends of an edge are never both chosen (k^2 clauses per edge);
- with symmetry_breaking = on, slot s holds a smaller node number than slot
  s+1. The slots can hold the same nodes in any order, and only the rising
  order stays. The counter has no slots, so the field is hidden there.

counter: variable v = "node v is chosen", and a sequential counter
(exactly_k in problems/encoding.py) allows exactly k chosen nodes. Its helper
variables come after n. An edge needs one clause. Exactly k, not at least k,
keeps the decoded set at k nodes, so check stays the same.
"""

from __future__ import annotations

from typing import Any

from problems.base import fact, register_problem
from problems.encoding import HelperVars, comb2, exactly_k, exactly_k_size, label_with_choice, pairwise_at_most_one, readable_pair_var
from problems.graph import Graph, GraphProblemSpec, expected_edges, graph_fields, validate_graph_params
from sat_core.models import ProblemInstance
from sat_core.params import Choice, ParamError, ParamField


TARGET_FIELD = ParamField(
    "target",
    "Target size k",
    "int",
    default=3,
    minimum=1,
    maximum=500,
    sweepable=True,
    short="k",
)


def set_encoding_field(pair: str, slot_cost: str) -> ParamField:
    """The "Set encoding" field; pair names the node pair that the problem forbids, slot_cost its clauses with slots."""

    return ParamField(
        "set_encoding",
        "Set encoding",
        "choice",
        default="slots",
        choices=(
            Choice("slots", "Slots", f"k slots, each holding one node: n k variables, about k n^2/2 clauses, {slot_cost} clauses per {pair}."),
            Choice("counter", "Counter", f"One variable per node and a counter that allows exactly k: about n k helper variables, about 4 n k clauses, 1 clause per {pair}."),
        ),
        sweepable=True,
        help="How the k chosen nodes become clauses. Every choice has the same solutions.",
    )


def slot_symmetry_field(title: str) -> ParamField:
    """The "Symmetry breaking" field of the slots; title is that of the problem."""

    effect = "keeps the nodes of the k slots in rising order. It removes copies with the same nodes in another order. (k-1) n(n-1)/2 more clauses."
    return ParamField(
        "symmetry_breaking",
        "Symmetry breaking",
        "choice",
        default="off",
        choices=(
            Choice("off", "Off", f"{title}: only the rules, so the same nodes in another order of the slots are another solution. No extra clauses."),
            Choice("on", "On", f"{title}: {effect}"),
        ),
        sweepable=True,
        show_if=(("set_encoding", ("slots",)),),
        help=f"{title}: On {effect}",
    )


def node_var(node: int) -> int:
    """counter encoding: node v is chosen."""

    return node


def slot_var(slot: int, node: int, nodes: int) -> int:
    return readable_pair_var(slot, node, nodes)


def slot_clauses(nodes: int, target: int) -> list[list[int]]:
    """k slots, each with exactly one node, and no node in two slots."""

    clauses = []
    for slot in range(1, target + 1):
        clauses.append([slot_var(slot, node, nodes) for node in range(1, nodes + 1)])
        clauses += pairwise_at_most_one([slot_var(slot, node, nodes) for node in range(1, nodes + 1)])
    for node in range(1, nodes + 1):
        clauses += pairwise_at_most_one([slot_var(slot, node, nodes) for slot in range(1, target + 1)])
    return clauses


def slot_order_clauses(nodes: int, target: int) -> list[list[int]]:
    """Slot s holds a smaller node number than slot s+1. Equal numbers need no clause: a node fills at most one slot."""

    return [
        [-slot_var(slot, node, nodes), -slot_var(slot + 1, smaller, nodes)]
        for slot in range(1, target)
        for node in range(1, nodes + 1)
        for smaller in range(1, node)
    ]


def counter_clauses(nodes: int, target: int) -> list[list[int]]:
    """Exactly target of the node variables are true; the helpers come after the highest node number."""

    return exactly_k([node_var(node) for node in range(1, nodes + 1)], target, HelperVars(node_var(nodes)))


def decode_nodes(solution: dict[int, bool], nodes: int) -> dict[str, Any]:
    return {"selected": [node for node in range(1, nodes + 1) if solution.get(node_var(node))]}


def set_label(label: str, params: dict[str, Any]) -> str:
    label = label_with_choice(label, params, "set_encoding", "slots", "set")
    return label_with_choice(label, params, "symmetry_breaking", "off", "symmetry")


def decode_selection(solution: dict[int, bool], nodes: int, target: int) -> dict[str, Any]:
    selected = []
    for slot in range(1, target + 1):
        for node in range(1, nodes + 1):
            if solution.get(slot_var(slot, node, nodes)):
                selected.append(node)
                break
    return {"selected": sorted(selected)}


def validate_target(params: dict[str, Any]) -> None:
    validate_graph_params(params)
    if params["target"] > params["nodes"]:
        raise ParamError({"target": f"k must be between 1 and the number of nodes ({params['nodes']})"})


@register_problem
class IndependentSet(GraphProblemSpec):
    key = "independent_set"
    title = "Independent Set"
    summary = "Choose k nodes with no edge between any two of them."
    description = (
        "Slots: variables x(s,v) mean slot s of the set holds node v. Each of the k slots holds exactly "
        "one node, no node fills two slots, and the ends of an edge are never both chosen. "
        "Counter: one variable per node, a counter allows exactly k chosen nodes, and one clause per edge."
    )
    image = "independent_set.jpg"
    fields = graph_fields() + (TARGET_FIELD, set_encoding_field("edge", "k^2"), slot_symmetry_field(title))

    def validate(self, params: dict[str, Any]) -> None:
        validate_target(params)

    def estimate(self, params: dict[str, Any]) -> dict[str, int]:
        n, k = params["nodes"], params["target"]
        if params["set_encoding"] == "counter":
            helpers, counter = exactly_k_size(n, k)
            return {"variables": n + helpers, "clauses": counter + int(expected_edges(params))}
        order = (k - 1) * comb2(n) if params["symmetry_breaking"] == "on" else 0
        clauses = k + k * comb2(n) + n * comb2(k) + expected_edges(params) * k * k + order
        return {"variables": n * k, "clauses": int(clauses)}

    def case_label(self, params: dict[str, Any]) -> str:
        return set_label(super().case_label(params), params)

    def encode_graph(self, graph: Graph, params: dict[str, Any]) -> ProblemInstance:
        nodes, target = graph.nodes, params["target"]
        if params["set_encoding"] == "counter":
            return ProblemInstance(
                name=self.title,
                problem_type=self.key,
                clauses=counter_clauses(nodes, target) + [[-node_var(u), -node_var(v)] for u, v in graph.edges],
                metadata={"target": target},
                decoder=lambda solution: decode_nodes(solution, nodes),
            )
        clauses = slot_clauses(nodes, target)
        for u, v in graph.edges:
            for first in range(1, target + 1):
                for second in range(1, target + 1):
                    clauses.append([-slot_var(first, u, nodes), -slot_var(second, v, nodes)])
        if params["symmetry_breaking"] == "on":  # last, so the clauses above keep their order
            clauses += slot_order_clauses(nodes, target)
        return ProblemInstance(
            name=self.title,
            problem_type=self.key,
            clauses=clauses,
            metadata={"target": target},
            decoder=lambda solution: decode_selection(solution, nodes, target),
        )

    def check(self, instance: ProblemInstance, decoded: Any) -> list[str]:
        selected = decoded["selected"]
        errors = []
        if len(set(selected)) != instance.metadata["target"]:
            errors.append(f"expected {instance.metadata['target']} distinct nodes, got {len(set(selected))}")
        chosen = set(selected)
        for u, v in self.graph_of(instance).edges:
            if u in chosen and v in chosen:
                errors.append(f"nodes {u} and {v} are adjacent")
        return errors

    def describe(self, instance: ProblemInstance) -> list[dict[str, Any]]:
        return [fact("Target k", instance.metadata["target"])] + super().describe(instance)
