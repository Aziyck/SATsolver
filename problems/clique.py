"""
Clique of size k, in the two set encodings of Independent Set (the field
set_encoding), with the edge rule reversed: two nodes that are not adjacent
can never both be chosen.

slots (the default): k slots of x(s, v); a non-edge needs k(k-1) clauses.
With symmetry_breaking = on, the slots hold the nodes in rising order.
counter: one variable per node and exactly_k; a non-edge needs one clause.
"""

from __future__ import annotations

from typing import Any

from problems.base import fact, register_problem
from problems.encoding import comb2, exactly_k_size
from problems.graph import Graph, GraphProblemSpec, expected_edges, graph_fields
from problems.independent_set import (
    TARGET_FIELD,
    counter_clauses,
    decode_nodes,
    decode_selection,
    node_var,
    set_encoding_field,
    set_label,
    slot_clauses,
    slot_order_clauses,
    slot_symmetry_field,
    slot_var,
    validate_target,
)
from sat_core.models import ProblemInstance


@register_problem
class Clique(GraphProblemSpec):
    key = "clique"
    title = "Clique"
    summary = "Choose k nodes that are all connected to each other."
    description = (
        "Slots: variables x(s,v) mean slot s of the clique holds node v. Each of the k slots holds "
        "exactly one node, no node fills two slots, and two nodes without an edge between them "
        "are never both chosen. Counter: one variable per node, a counter allows exactly k chosen "
        "nodes, and one clause per missing edge."
    )
    image = "clique.jpg"
    fields = graph_fields(default_mode="gnp") + (TARGET_FIELD, set_encoding_field("missing edge", "k(k-1)"), slot_symmetry_field(title))

    def validate(self, params: dict[str, Any]) -> None:
        validate_target(params)

    def estimate(self, params: dict[str, Any]) -> dict[str, int]:
        n, k = params["nodes"], params["target"]
        non_edges = comb2(n) - expected_edges(params)
        if params["set_encoding"] == "counter":
            helpers, counter = exactly_k_size(n, k)
            return {"variables": n + helpers, "clauses": counter + int(non_edges)}
        order = (k - 1) * comb2(n) if params["symmetry_breaking"] == "on" else 0
        clauses = k + k * comb2(n) + n * comb2(k) + non_edges * k * (k - 1) + order
        return {"variables": n * k, "clauses": int(clauses)}

    def case_label(self, params: dict[str, Any]) -> str:
        return set_label(super().case_label(params), params)

    def encode_graph(self, graph: Graph, params: dict[str, Any]) -> ProblemInstance:
        nodes, target = graph.nodes, params["target"]
        adjacency = graph.adjacency()
        non_edges = [(u, v) for u in range(1, nodes + 1) for v in range(u + 1, nodes + 1) if v not in adjacency[u]]
        if params["set_encoding"] == "counter":
            return ProblemInstance(
                name=self.title,
                problem_type=self.key,
                clauses=counter_clauses(nodes, target) + [[-node_var(u), -node_var(v)] for u, v in non_edges],
                metadata={"target": target},
                decoder=lambda solution: decode_nodes(solution, nodes),
            )
        clauses = slot_clauses(nodes, target)
        for u, v in non_edges:
            for first in range(1, target + 1):
                for second in range(1, target + 1):
                    if first != second:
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
        adjacency = self.graph_of(instance).adjacency()
        for index, u in enumerate(selected):
            for v in selected[index + 1:]:
                if v not in adjacency[u]:
                    errors.append(f"nodes {u} and {v} are not adjacent")
        return errors

    def describe(self, instance: ProblemInstance) -> list[dict[str, Any]]:
        return [fact("Target k", instance.metadata["target"])] + super().describe(instance)
