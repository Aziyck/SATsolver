# 0009. The CNF hash is the SHA-256 of the canonical DIMACS text

- **Status:** Accepted (2026-11-30, when the plan's pull request merges)
- **Decided by:** the repository owner
- **Plan:** [cnf-features.md](../plans/done/cnf-features.md)

## Context

Statistical analysis of benchmark results needs to know which runs saw the
same formula, across solvers, repeats and benchmarks. The CNF hash is stored
in every row and used as a join key, so once data exists, changing how it is
computed splits old data from new. The same formula can reach the app with
its clauses and literals in different orders (a DIMACS file reordered by hand,
an encoder changed to emit clauses in another order).

## Decision

`cnf_sha256` is the SHA-256 of the canonical DIMACS text of the formula:

- each clause's literals sorted by variable, then negative before positive;
- the clauses sorted as integer sequences;
- the header `p cnf <max variable> <clause count>`;
- one clause per line, literals separated by one space, ending in ` 0`,
  lines ending in `\n`, encoded as ASCII, no comments. An empty clause is
  the line `0`.

Nothing else is normalised: duplicate clauses, duplicate literals inside a
clause and tautologies are kept, and variables are not renumbered. The export
plan writes exactly this text, so `sha256sum` of an exported file equals the
hash in its rows.

## Alternatives considered

- **An order-independent hash** (sum of per-clause hashes modulo 2^256): no
  sorted copy, so less memory at the clause limit. Rejected because the value
  cannot be checked with a standard tool on a file.
- **A canonical renaming of variables**, so isomorphic formulas share a hash:
  as hard as graph isomorphism in general, and slow in pure Python.
- **Hashing the encoder's DIMACS as written:** two encodings of the same
  formula in a different order would differ.

## Consequences

- Runs can be grouped by formula with one column, and an exported CNF file can
  be checked against its rows with `sha256sum`.
- Computing the hash needs a sorted copy of the clauses, about the formula's
  size again in memory for a moment.
- The header uses the largest variable, not a DIMACS file's declared count,
  so a file that declares unused variables hashes like the same file without
  them.
- Changing the rule needs a new ADR and a way to tell old hashes from new.
