# Thesis plan

- **Written:** 2026-12-19, first version. The owner adapts it.
- **Time left:** about six months.
- **Related:** [application chapter](application-chapter.md),
  [benchmark plan](benchmark-plan.md), [table templates](table-templates.md),
  [encodings](../algorithms/encodings.md), [CNF features](../algorithms/cnf-features.md).

This file says what the thesis claims, which chapters carry the claims, and in
which order the work gets done. It is a plan for people, not an item list:
the items stay GitHub issues.

## Goals

| # | Goal | What the thesis shows |
|---|---|---|
| G1 | Develop and improve the web application | WizSAT as a reproducible workbench: its design, its engineering process and its quality checks (chapter 3) |
| G2 | Analyse CNF encodings, minimal and extended | how the encoding of the same problem changes the work of each solver family (chapter 4) |
| G3 | A custom algorithm | a small hybrid of local search and CDCL, measured against its own parts (chapter 5) |
| G4 | Automatic choice of the algorithm | a selector that picks an (encoding, solver) pair per instance (chapter 6) |

## Research questions

- **RQ1 (replication).** Does WizSAT reproduce the known results on random
  3-SAT: the phase transition near a ratio of 4.26, and local search winning
  on satisfiable formulas below it?
- **RQ2 (encodings).** For each problem, how much do the at-most-one
  encodings, the set encodings and the extended clauses change the effort of
  each solver? Is the best encoding for CDCL also the best for WalkSAT and
  ProbSAT?
- **RQ3 (custom algorithm).** Does a short ProbSAT run that seeds the CDCL
  phases, or a fixed schedule of the two, bring CDCL closer to the best of
  the four solvers on the encoded problems?
- **RQ4 (selection).** Can a cheap selector that picks the encoding and the
  solver close a useful share of the gap between the single best solver and
  the virtual best solver?

## Position against the literature

Both main ideas exist in the literature, so the thesis does not claim them
as new. The research notes behind this section came from a literature review
in December 2026; chapter 2 cites the papers.

| Idea | Known work | What this thesis adds |
|---|---|---|
| Solver performance depends on the instance | Mitchell, Selman and Levesque 1992; Nudelman et al. 2004; SATzilla 2008 | a replication inside WizSAT (RQ1), not a new result |
| Encodings change solve time | Lynce and Ouaknine 2006 (Sudoku); Sinz 2005, Klieber and Kwon 2007, Nguyen et al. 2020 (at-most-one); Gent 2002 (support encoding and WalkSAT) | the interaction of encoding and solver family, local search included, on six classic problems (RQ2) |
| Automatic algorithm selection | SATzilla, AutoFolio, ASlib | a small, transparent selector that picks the encoding too, judged against the single best and virtual best solvers (RQ4) |
| Automatic encoding selection | Proteus 2014; Ulrich-Oltean, Nightingale and Walker 2023 | the same question for local-search solvers, which those works leave out |
| Hybrid of local search and CDCL | the rephasing in CaDiCaL and Kissat | a didactic version, measured with machine-independent counters (RQ3) |

## Chapters

| # | Chapter | Content | Source in the repository | State |
|---|---|---|---|---|
| - | Abstract | English and Romanian, if the university asks for both | - | to write last |
| 1 | Introduction | motivation, RQ1 to RQ4, contributions, structure | this file | to write |
| 2 | Background and related work | P vs NP, SAT, DPLL, CDCL, local search, encodings, algorithm selection | [algorithm-analysis.md](algorithm-analysis.md) section 7 and 8.1, the literature review | to write |
| 3 | Design and implementation of WizSAT | architecture, encoders, solvers, benchmarks, data, engineering process | [application-chapter.md](application-chapter.md) | first version |
| 4 | Experiments: replication and encodings | RQ1 and RQ2 | [benchmark-plan.md](benchmark-plan.md), [random-3sat-benchmark-plan.md](random-3sat-benchmark-plan.md) | presets to add, no runs yet |
| 5 | A hybrid of local search and CDCL | RQ3 | - | not started |
| 6 | Choosing the encoding and the solver | RQ4 | - | not started |
| 7 | Conclusions and future work | answers to RQ1 to RQ4, limitations, threats to validity | - | to write last |
| - | Bibliography | every paper cited in chapters 2 to 6 | - | to start now |
| - | Appendices | how to repeat each experiment, the user guide, the CNF feature catalogue | [user guide](../guide/user-guide.md), [CNF features](../algorithms/cnf-features.md) | to assemble |

## Order of work

### 1. Make the measurements trustworthy

- #139: with the solver child, the variables of a formula are counted twice.
- #140: a run killed at its time limit reports an `elapsed` below the limit.
- #578: a running benchmark keeps every row in the server's memory.

The thesis runs use PyPy, and #139 and #140 change the times measured
through the PyPy child. So they come before any run whose numbers go into
the thesis.

### 2. The encoding presets (#588)

Add presets that sweep every encoding of a problem, on the same instances:

- N-Queens, Sudoku and Hamiltonian Path: `amo_encoding`, all 5 choices.
- Clique and Independent Set: `set_encoding`, `slots` and `counter`.
- Separate presets for the complete solvers (CDCL, DPLL, 1 repeat) and for
  the local-search solvers (WalkSAT, ProbSAT, 5 repeats). A repeat gives a
  complete solver nothing new, and local search needs several seeds.
- All presets share the preset label `encodings`, so the preset list shows
  them together.
- A short pilot run chooses the sizes. The slowest solver reaches the time
  limit on some cases, but not on all of them.

### 3. Chapter 4: run the presets

- Run the random 3-SAT presets (RQ1) and the encoding presets (RQ2) on PyPy,
  with `workers` at 1.
- Report SAT and UNSAT cases apart. Local search can never finish an UNSAT
  case.
- Fill the tables in [table-templates.md](table-templates.md) from the CSV.

### 4. Extended clauses (#388, part B)

Write the plan with `/write-plan`, then build it:

- Sudoku extended: each digit at least once per row, column and box.
- Graph coloring: symmetry breaking (a fixed clique, or node 1 fixed to
  colour 1), and the variant without the per-node at-most-one clauses.
- N-Queens: each column has a queen.

The Sudoku generator gives puzzles with many solutions, and #388 shows that
this hides the effect. Measure on 16x16 puzzles, or add puzzles with exactly
one solution.

### 5. The benchmark view and the features (#411, part of #408)

- Collect the colleague's concrete examples first. #411 and #408 both wait
  for them.
- From #408, add failed-literal probing and a short ProbSAT probe. They are
  the cheap features a selector needs. Louvain modularity needs `networkx`
  or a hand-written version: the owner decides.

### 6. Chapter 5: the hybrid

- First version: run ProbSAT for a short budget, then start CDCL with the
  best assignment as its initial phase. CDCL already has an
  `initial_phase` option.
- Second version: a fixed schedule ("ProbSAT for t seconds, then CDCL").
- Option: clause weighting for local search (#414).
- Compare with each part alone and with the virtual best solver.

### 7. Chapter 6: the selector

- Train a decision tree or a random forest on the benchmark rows and the
  CNF features.
- The encoding must be chosen before the formula exists, so the encoding
  choice uses problem parameters (n, density, k). The solver choice can use
  the CNF features.
- Baselines: the single best solver and the virtual best solver. Report the
  share of the gap that the selector closes.
- Hold out whole problem families and sizes in cross-validation.
- Count the feature time in the selector's time.
- Later, if time allows: an "Auto" solver in the app.

## Timeline

| Month | Work |
|---|---|
| 1 (January) | #139, #140, #578; the encoding presets (#588); pilot runs; start the bibliography |
| 2 | Chapter 4 runs; #388 part B; first draft of chapters 2 and 3 |
| 3 | Chapter 4 written; #411 and the probing features |
| 4 | Chapter 5: the hybrid, its runs and its text |
| 5 | Chapter 6: the selector, its runs and its text |
| 6 | Introduction, conclusions, abstract, appendices, defence questions; no new features |

## Rules for every experiment

1. Run timings alone, with `workers` at 1 and no other heavy job.
2. Use PyPy for every timing in the thesis, and say so in the text.
3. Report the machine-independent counters (decisions, conflicts,
   propagations, flips) next to the times. The solvers are pure Python, so a
   time also measures the implementation.
4. Use PAR-2: a run that does not finish counts as twice the time limit.
5. Report SAT and UNSAT cases apart. `UNKNOWN` is never `UNSAT`.
6. Give local search several seeds, and report medians and solved shares.
7. Check one key result with a scrambled formula (variables, clauses and
   signs permuted), so an ordering accident cannot explain it.
8. Check one key trend with a solver written in C (CaDiCaL or Kissat through
   PySAT), in an analysis script only. ADR 0018 keeps the app's solvers plain
   Python, so this script lives outside the app.
9. Keep the extended export of every benchmark behind a figure. Its
   manifest lets anyone repeat the benchmark.

## Work with the colleague

TODO, to agree with the colleague and the supervisor:

- which research question each thesis answers, so the two theses do not
  claim the same result;
- who wrote which part of WizSAT, stated in both theses;
- one CSV format: the extended export already gives runs, instances and a
  data dictionary;
- the statistics: paired tests per instance (Wilcoxon signed-rank),
  censored times for runs that hit the limit, and no averages across SAT and
  UNSAT.

## Risks

| Risk | What to do |
|---|---|
| Pure Python times mislead | counters, PyPy, one check with a C solver |
| No effect visible because the instances are too easy | pilot runs that size the presets |
| The selector learns the generators by heart | hold out families and sizes |
| New features eat the writing time | no new features in month 6; fixes that change no measured result wait |
| A claim turns out to be known | check chapter 2 with the supervisor before claiming anything as new |

## Still to write

- [ ] Bibliography (BibTeX or the university's format), started now.
- [ ] Chapter 2: background and related work, from the literature review.
- [ ] Chapters 4 to 6, from the runs.
- [ ] Threats to validity, in chapter 7.
- [ ] Appendix: how to repeat each experiment from its manifest.
- [ ] A statement on how the software was developed, AI agents included, in
      the form the university asks for (chapter 3, section 3.10).
- [ ] The division of work with the colleague (above).
- [ ] [defense-questions.md](defense-questions.md): questions on the
      encodings, the hybrid and the selector.
- [ ] [screenshot-checklist.md](screenshot-checklist.md): the encoding field,
      the CNF features, the export and the processes page.
- [ ] Abstract, in English and Romanian if the university asks for both.
