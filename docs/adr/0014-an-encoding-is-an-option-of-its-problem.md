# 0014. An encoding is an option of its problem

- **Status:** Proposed (2026-12-08), accepted with the merge of the
  [encodings plan](../plans/done/encodings.md)
- **Decided by:** the repository owner

## Context

Each problem had one fixed encoding. The owner wants to compare encodings with
the same meaning and a different clause shape (pairwise, sequential counter,
commander, product, binary; slots or a counter), on the same instances, for
every solver. Benchmarks compare what a parameter field sweeps.

## Decision

- An encoding is a `ParamField` of the problem that offers it: `amo_encoding`
  for Sudoku, N-Queens and Hamiltonian Path, `set_encoding` for Independent
  Set and Clique. Each problem offers only the choices that make sense for it.
- The default is the encoding from before the field existed, with the same
  set of clauses; their order may change. A request without the field means
  the default. Old stored data need not stay comparable.
- The encodings are written once, in `problems/encoding.py`. Helper variables
  are numbered after the instance's highest readable variable number.
- A new problem picks from the shared encodings, or adds a new one there
  ([Adding a problem](../guide/adding-a-problem.md)).

## Alternatives considered

- **Each encoding as its own registered problem.** Set aside: it multiplies
  the problem cards, and a benchmark cannot sweep the encoding.
- **One encoding setting per job, for every problem.** Set aside: most choices
  exist only for some problems, and a benchmark with several problems would
  need a rule per problem.
- **One shared field name `encoding`.** Set aside: in a benchmark with several
  problems, one CSV column would mix two meanings.

## Consequences

- Each new choice adds a branch to the encoder and `estimate()` of every
  problem that offers it.
- A different encoding gives a different CNF hash, so the CNF features are
  stored per encoding.
- Limit rules count helper variables, so one encoding of a case can be capped
  and another not.
