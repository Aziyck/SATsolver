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
10. Give a formula that has a solution many shuffles (other variable names and
    clause order), also with CDCL. One run says little there, as the next
    section shows.

## Luck on formulas with a solution

Two checks of the same CDCL option disagreed about Sudoku 25x25. With
`minimise_learned` (SOLT-8), the time went up by 49% in one check and down by
34% in the other. With `bump_reasons` (SOLT-9), the conflicts went down by 7% and
up by 14%. All four 95% intervals include zero. Sudoku itself is not the reason.

The runs of SOLT-9 with the option off show the size of the luck. The formula and
the settings stay the same, and only the shuffle differs (12 shuffles of each
formula, 4 for Sudoku, 30 for logistics planning). "Typical luck" is the factor
of one standard deviation of the conflicts, on a log scale:

| Formulas | Solution? | Formulas measured | Typical luck |
|---|---|---:|---:|
| 3-colouring, 250 nodes | no | 7 | 1.06 |
| Clique of 6, 40 nodes | no | 9 | 1.07 |
| Random 3-SAT, 150 variables | no | 10 | 1.10 |
| Hamiltonian path, 25 nodes | no | 2 | 1.48 |
| Logistics planning | yes | 4 | 1.40 |
| **Sudoku 25x25** | yes | 10 | **2.28** |
| Random 3-SAT, 200 variables | yes | 10 | 2.34 |
| Clique of 6, 40 nodes | yes | 1 | 2.40 |
| Flat graph colouring | yes | 10 | 3.02 |
| 3-colouring, 250 nodes | yes | 3 | 3.55 |
| Hamiltonian path, 25 nodes | yes | 8 | 3.74 |

- **With a solution**, the luck is large, except on logistics planning. The solver
  stops at the first solution that it finds, so one other decision can make a run
  much shorter or longer. Every puzzle in this Sudoku family has a solution.
- **Without a solution**, the solver must rule out everything, so the luck mostly
  evens out. Hamiltonian path has only 2 such formulas, so its 1.48 says little.
- **Within one family the difference is the same.** The 3-colouring formulas
  without a solution have a factor of 1.06, and those with one have 3.55.
- **Sudoku looks worse than it is.** A check has 20 pairs of Sudoku runs, and 60
  of the other families. A comparison with 60 pairs gave a clear answer: 40%
  fewer conflicts with `bump_reasons`, with an interval from -53% to -25%.

The table is measured. The reasons in the first two points are the usual
explanation, and this measurement fits them but does not prove them. Two Sudoku runs reached the
limit of 120 s and count with the conflicts they had then, so the real factor of
Sudoku is a little higher. The numbers come from `python scripts/compare_solvers.py
--option bump_reasons` on 2027-01-01.

## Threats to validity: the defaults of the solvers

The defaults of the CDCL options (SOLT-6 to SOLT-9) and of **Simplify first**
(PRE-8, #907) come from measurements on a fixed set of formulas. They are the
best settings on the measured families, not in general. Chapter 7 must say so.

| Limit | What it means |
|---|---|
| Few families | CDCL is measured on eight: two of random 3-SAT, two of graph colouring, and logistics planning, Sudoku, Clique and Hamiltonian path. Independent Set is not covered. N-Queens is no part of the marks; PRE-8 measures it apart, as a safety check. |
| Mostly one size for each family | A setting can help at one size and hurt at another. |
| One encoding for each problem | Another encoding gives another formula, so the same setting can behave differently. |
| Each family counts the same | PRE-8 chooses the setting with the lowest mean PAR-2 over the families. The equal weight is a choice: a user who solves only Sudoku can have another best setting. |
| Another set for some solvers | DPLL runs on a small set. WalkSAT and ProbSAT run only on formulas with a solution, and Clique has two of those. So the numbers of PRE-8 do not compare the solvers with each other. |
| CPython decides | PyPy is measured too, but does not decide. The timings of the thesis use PyPy (rule 2), where another setting can be the best. |

**What limits the risk.** The formulas and the marks were fixed before the
results. Each family is measured twice, with other shuffles, and a gain counts
only when both checks show it. A setting that is clearly slower on one family in
both checks misses its mark, also when its average is better.

**An example of the risk.** `bump_reasons` (SOLT-9) took 22% less time in total on
the eight families, and no family was clearly worse. Then 40-Queens, which is not
one of them, took 22.1 s in place of 0.24 s (one run each). So the option is off
by default.

**Future work.** More families, sizes and encodings, and a choice for each problem
in place of one default for each solver (#867, and the selector of chapter 6). The
selector holds out whole families and sizes, which tests if its choice also works
on a family that it has not seen.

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
- [ ] Threats to validity, in chapter 7. The points about the defaults are
      [above](#threats-to-validity-the-defaults-of-the-solvers).
- [ ] Appendix: how to repeat each experiment from its manifest.
- [ ] A statement on how the software was developed, AI agents included, in
      the form the university asks for (chapter 3, section 3.10).
- [ ] The division of work with the colleague (above).
- [ ] [defense-questions.md](defense-questions.md): questions on the
      encodings, the hybrid and the selector.
- [ ] [screenshot-checklist.md](screenshot-checklist.md): the encoding field,
      the CNF features, the export and the processes page.
- [ ] Abstract, in English and Romanian if the university asks for both.
