# 0030. A clause option shares its field name between problems

- **Status:** Proposed (2026-12-26), accepted with the merge of #838
- **Decided by:** the repository owner, with the plan
  [implied-and-symmetry-clauses](../plans/done/implied-and-symmetry-clauses.md)
- **Extends:** [ADR 0014](0014-an-encoding-is-an-option-of-its-problem.md),
  which stays

## Context

ADR 0014 makes an encoding a field of its problem. It set aside one field name
`encoding` for all problems, because one CSV column would mix two meanings. The
plan added fields that add clauses or leave clauses out. The clauses differ
between problems: symmetry breaking fixes the colors of a clique in Graph
Coloring, and it keeps a queen in the left half of the board in N-Queens.

## Decision

- An option that adds clauses or leaves clauses out is a field of its problem,
  as an encoding is.
- Problems share a field name when its values answer the same question.
  `implied_clauses` and `symmetry_breaking` ask "are the extra clauses there?",
  with `off` (default) and `on`. The column `problem` says which rule it was.
- Each explanation starts with the title of its problem, because a benchmark
  with several problems shows one text per field.
- The field is a `choice`, not a `bool`, so that a benchmark can select both
  values.

## Alternatives considered

- **One field name per problem**, such as `clique_colors`. Set aside: a graph
  suite would need one field per problem to switch symmetry breaking on.
- **More values of `amo_encoding`.** Set aside: an option could then not be
  combined with each at-most-one encoding.
- **A detector that finds such clauses in any CNF.** Set aside for these
  options: it cannot find the clique colors or the slot order without a general
  search for symmetries.

## Consequences

- One value of `symmetry_breaking` applies to every problem of a graph suite
  that has the field. A rerun of a suite from before a problem had the field
  uses the value for that problem too
  ([Benchmarking](../guide/benchmarking.md)).
- A comparison of `on` with `off` holds within one problem, not across problems.
