"""
Graph k-coloring.

Variable x(v, c) = "node v has color c", numbered color_var(v, c, k).

Clauses:
- every node has at least one color:        x(v,1) or ... or x(v,k)
- every node has at most one color:         not x(v,a) or not x(v,b)
  (left out with node_colors = at_least_one: a node with several colors can
  drop all but one; the decoder takes the lowest
  and lists all of them in extra_colors)
- adjacent nodes never share a color:       not x(u,c) or not x(v,c)
- with symmetry_breaking = on, the nodes of one clique get the colors
  1, 2, 3, ...:                             x(v1,1), x(v2,2), x(v3,3), ...
  Their colors all differ, so any coloring can be renamed to have them.
"""

from __future__ import annotations

from typing import Any

from problems.base import fact, register_problem
from problems.encoding import color_var, comb2, label_with_choice, pairwise_at_most_one
from problems.graph import Graph, GraphProblemSpec, expected_edges, graph_fields
from sat_core.models import ProblemInstance
from sat_core.params import Choice, ParamField


def greedy_clique(graph: Graph) -> list[int]:
    """A clique, not always the largest: nodes by falling degree, then rising number, each kept if adjacent to all kept ones."""

    adjacency = graph.adjacency()
    clique: list[int] = []
    for node in sorted(adjacency, key=lambda node: (-len(adjacency[node]), node)):
        if adjacency[node].issuperset(clique):
            clique.append(node)
    return clique


def coloring_clauses(graph: Graph, colors: int, node_colors: str = "exactly_one", symmetry_breaking: str = "off") -> list[list[int]]:
    clauses = []
    for node in range(1, graph.nodes + 1):
        clauses.append([color_var(node, color, colors) for color in range(1, colors + 1)])
    for node in range(1, graph.nodes + 1) if node_colors == "exactly_one" else ():
        clauses += pairwise_at_most_one([color_var(node, color, colors) for color in range(1, colors + 1)])
    for u, v in graph.edges:
        for color in range(1, colors + 1):
            clauses.append([-color_var(u, color, colors), -color_var(v, color, colors)])
    if symmetry_breaking == "on":  # last, so the clauses above keep their order
        # A clique larger than k has no color left for the other nodes: the clauses above make that UNSAT.
        clauses += [[color_var(node, color, colors)] for color, node in enumerate(greedy_clique(graph)[:colors], start=1)]
    return clauses


def decode_coloring(solution: dict[int, bool], nodes: int, colors: int) -> dict[str, Any]:
    coloring = []
    extra_colors = {}
    for node in range(1, nodes + 1):
        chosen = [color for color in range(1, colors + 1) if solution.get(color_var(node, color, colors))]
        coloring.append(chosen[0] if chosen else 0)
        if len(chosen) > 1:
            extra_colors[str(node)] = chosen  # a text key, as JSON stores it
    answer: dict[str, Any] = {"coloring": coloring, "colors_used": len({color for color in coloring if color})}
    return answer | {"extra_colors": extra_colors} if extra_colors else answer


@register_problem
class GraphColoring(GraphProblemSpec):
    key = "graph_coloring"
    title = "Graph Coloring"
    summary = "Color every node with one of k colors so that adjacent nodes differ."
    description = (
        "Variables x(v,c) mean node v has color c. Each node gets at least one color, and the two "
        "ends of every edge get different colors. With Colors per node at Exactly one, each node "
        "also gets at most one color. SAT means the graph is k-colorable."
    )
    image = "graph_coloring.jpg"
    optional_answer_keys = ("extra_colors",)
    fields = graph_fields() + (
        ParamField("colors", "Colors k", "int", default=3, minimum=1, maximum=64, sweepable=True, short="k"),
        ParamField(
            "symmetry_breaking",
            "Symmetry breaking",
            "choice",
            default="off",
            choices=(
                Choice("off", "Off", "Graph Coloring: only the rules, so a coloring with two colors swapped is another solution. No extra clauses."),
                Choice(
                    "on",
                    "On",
                    "Graph Coloring: gives fixed colors to nodes that are all joined to each other. "
                    "It removes copies of a coloring with the colors swapped. At most k more clauses.",
                ),
            ),
            sweepable=True,
            help=(
                "Graph Coloring: On gives fixed colors to nodes that are all joined to each other. "
                "It removes copies of a coloring with the colors swapped. At most k more clauses."
            ),
        ),
        ParamField(
            "node_colors",
            "Colors per node",
            "choice",
            default="exactly_one",
            choices=(
                Choice("exactly_one", "Exactly one", "Graph Coloring: every node has exactly one color. k(k-1)/2 clauses per node forbid a second color."),
                Choice(
                    "at_least_one",
                    "At least one",
                    "Graph Coloring: leaves out the clauses that forbid two colors on a node. "
                    "The answer uses the lowest color. k(k-1)/2 fewer clauses per node.",
                ),
            ),
            sweepable=True,
            help=(
                "Graph Coloring: At least one leaves out the clauses that forbid two colors on a node. "
                "The answer uses the lowest color. k(k-1)/2 fewer clauses per node."
            ),
        ),
    )

    def estimate(self, params: dict[str, Any]) -> dict[str, int]:
        nodes, colors = params["nodes"], params["colors"]
        one_color = nodes * comb2(colors) if params["node_colors"] == "exactly_one" else 0
        # The size of the clique is known only once the graph is built.
        fixed_colors = min(colors, nodes) if params["symmetry_breaking"] == "on" else 0
        clauses = nodes + one_color + expected_edges(params) * colors + fixed_colors
        return {"variables": nodes * colors, "clauses": int(clauses)}

    def case_label(self, params: dict[str, Any]) -> str:
        label = label_with_choice(super().case_label(params), params, "symmetry_breaking", "off", "symmetry")
        return label_with_choice(label, params, "node_colors", "exactly_one", "node_colors")

    def encode_graph(self, graph: Graph, params: dict[str, Any]) -> ProblemInstance:
        colors = params["colors"]
        nodes = graph.nodes
        return ProblemInstance(
            name=self.title,
            problem_type=self.key,
            clauses=coloring_clauses(graph, colors, params["node_colors"], params["symmetry_breaking"]),
            metadata={"colors": colors},
            decoder=lambda solution: decode_coloring(solution, nodes, colors),
        )

    def check(self, instance: ProblemInstance, decoded: Any) -> list[str]:
        coloring = decoded["coloring"]
        errors = [f"node {index} has no color" for index, color in enumerate(coloring, start=1) if not color]
        for u, v in self.graph_of(instance).edges:
            if coloring[u - 1] and coloring[u - 1] == coloring[v - 1]:
                errors.append(f"edge {u}-{v} joins two nodes of color {coloring[u - 1]}")
        return errors

    def describe(self, instance: ProblemInstance) -> list[dict[str, Any]]:
        return [fact("Colors k", instance.metadata["colors"])] + super().describe(instance)
