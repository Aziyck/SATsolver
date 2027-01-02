# Thesis plan

- **Written:** 2026-12-19, first version. The owner adapts it. Order of work: 2027-01-01.
- **Time left:** until June 2027.
- **Related:** [application chapter](application-chapter.md),
  [benchmark plan](benchmark-plan.md), [table templates](table-templates.md),
  [encodings](../algorithms/encodings.md), [CNF features](../algorithms/cnf-features.md).

This file says what the thesis claims, which chapters carry the claims, and in
which order the work gets done. It is a plan for people, not an item list:
the items stay GitHub issues.

## What to do next

The list to tick off, in order, as of 2 January 2027. The reasons and the details of each
step are in [Order of work](#order-of-work); "step 6" below is step 6 there. A line starts
with its issue, when it has one. An issue marked "idea" has no tasks yet: start it with
`/write-plan`. When its plan exists, the tasks of the plan take its place here.

### 1. Finish the current plans (until about 17 January)

- [ ] **[#907] (PRE-8):** wait for the measurements of WalkSAT and ProbSAT, then read and merge the
      pull request.
- [ ] **[#908], [#909] (PRE-9, PRE-10):** the page about preprocessing, then close the preprocessor
      plan.
- [ ] **[#895] (SOLT-17):** the guides for the new CDCL options. This one can start now.
- [ ] **[#893] (SOLT-15), the code only:** add the formulas that WizSAT simplified. The long run
      comes after Round C.
- [ ] **[#867] and [#957] (ideas), one plan for the pilot and Rounds A, B and C:** `/write-plan`
      with [#867], and [#957] for the pilot. It must settle these points before any result is seen:
  - the rule that picks "the best 2 or 3 encodings";
  - the number of seeds for each problem;
  - the missing presets: symmetry breaking on N-Queens, Hamiltonian path, Clique and Independent
    Set, and implied clauses with `commander`, `product` and `binary`;
  - the seeds and sizes that are kept apart for the automatic choice;
  - optional, [#865] (idea): graphs that are sure to have a coloring. It changes a generator, so it
    must come before the freeze.
- [ ] **Settle [the work with the colleague](#work-with-the-colleague):** the division of work, and
      the date of the hybrid. Ask the supervisor if it is one thesis or two.
- [ ] **Start the bibliography.**
- [ ] **Freeze (step 4):** write the commit and the PyPy version here: `________`.

### 2. Find what matters (second half of January)

- [ ] **[#867], the missing presets:** add them. They do not change a solver or an encoding, so they
      can come after the freeze.
- [ ] **[#957], the pilot (step 5):** a few runs of each preset. They give the real time of Round A,
      and show if WalkSAT and ProbSAT need other settings on some problem. Without a pilot, the
      worst case of Round A is about 66 hours.
- [ ] **[#867], Round A (step 6):** every encoding, with all four solvers. Result: the best 2 or 3
      encodings for each problem and solver.
- [ ] **[#867], Round B (step 7):** one solver option at a time, on those encodings. Result: the
      options that matter.

### 3. Collect the final data and start to write (February and March)

- [ ] **[#867], Round C (step 8):** the final data, overnight. Chapter 4 and the automatic choice
      use it.
- [ ] **Comparisons (step 9):** CaDiCaL on the formulas of Round C, and CPython against PyPy on a
      small set.
- [ ] **[#893] (SOLT-15), the full run:** three or four nights, after Round C. Then the comparison
      page ([#894]), and close the plan ([#896]).
- [ ] **[#414] (idea), the hybrid (step 10):** the colleague's solver, with clause weighting as an
      option, on the formulas of Round C, by the end of March.
- [ ] **[#934] (idea), the writing (step 11):** refresh `docs/report/` first. Then chapters 2 and 3,
      the screenshots, and a draft of chapter 4 for the supervisor.

### 4. Finish (April to June)

- [ ] **[#867], the automatic choice (step 12):** simple rules or a small decision tree, compared
      with the single best solver on formulas that it has not seen. **[#408] (idea)**, more CNF
      features, only when the cheap features choose badly.
- [ ] **Chapters 5 and 6,** then the introduction, the conclusions and the abstract (step 14).
- [ ] **Prepare the defence.** No new features in June.
- [ ] Only when the writing is on time: the optional extras (step 13).

### After each round

- [ ] Make the extended export, and keep a copy off the computer.
- [ ] Write half a page: what won, and what was a surprise.

### Where the open ideas fit

| Idea | Where it belongs |
|---|---|
| [#867], the large benchmark group | It **is** the plan for Rounds A, B and C, and its data feeds the automatic choice. Its other part, new default benchmarks, starts with the missing presets. Close it when the plan exists |
| [#957], local search settings | Mostly built: the budget and adaptive noise ([#969]), and a `cb` that follows the formula ([#980]). The pilot (step 5) checks what is left: whether some problem needs other settings, or longer tries |
| [#924], self-subsumption (`future work`) | Future work (owner, 2 January). With it, CDCL is 66% faster on Clique and 35% faster on 3-colouring than with *Simplify first* off, but much slower on N-Queens and Independent Set. An example for the automatic choice |
| [#934], refresh `docs/report/` | The start of the writing (step 11), when both plans are closed |
| [#408], more CNF features | Step 13, only when the cheap features choose badly |
| [#414], clause weighting | An option for the hybrid (step 10) |
| [#865], graphs that are sure to have a coloring | Optional. It gives local search fairer graph colouring formulas, so it is useful only before Round A |

An idea without another label has its place in the table above. Two labels mark the others:

- **`future work`:** not for the thesis. [#388] (the pattern library), [#412], [#413], [#591], [#592] and [#924].
  Round A can move [#413] up, when it shows that the counter of `set_encoding` is the limit.
- **`if time`:** a plus, only when the thesis is on time. None of them changes a result, except [#427]. They can be
  built after the freeze and until the end of May, for example in cloud sessions while the computer runs a round. In this order:
  1. [#411], the benchmark charts: they help to read the rounds, and chapter 4 can use them.
  2. [#946], the look of the app, before the screenshots of step 11. Then [#944] and [#945], which follow it.
  3. [#590] and [#587], the replay of a solve and the explanation of an encoding: good for the defence.
  4. [#943], English and Romanian: last, because it touches every text of the app.
  5. [#427], more problems: after the freeze a new problem is in the app only, not in the data of the thesis.

When time runs short, cut in [this order](#when-time-runs-short). From the freeze until the end of March,
change a solver, an encoding or the benchmark engine only for a bug that blocks a run or makes a result wrong.

[#388]: https://github.com/Aziyck/SATsolver/issues/388
[#408]: https://github.com/Aziyck/SATsolver/issues/408
[#411]: https://github.com/Aziyck/SATsolver/issues/411
[#412]: https://github.com/Aziyck/SATsolver/issues/412
[#413]: https://github.com/Aziyck/SATsolver/issues/413
[#414]: https://github.com/Aziyck/SATsolver/issues/414
[#427]: https://github.com/Aziyck/SATsolver/issues/427
[#587]: https://github.com/Aziyck/SATsolver/issues/587
[#590]: https://github.com/Aziyck/SATsolver/issues/590
[#591]: https://github.com/Aziyck/SATsolver/issues/591
[#592]: https://github.com/Aziyck/SATsolver/issues/592
[#865]: https://github.com/Aziyck/SATsolver/issues/865
[#867]: https://github.com/Aziyck/SATsolver/issues/867
[#893]: https://github.com/Aziyck/SATsolver/issues/893
[#894]: https://github.com/Aziyck/SATsolver/issues/894
[#895]: https://github.com/Aziyck/SATsolver/issues/895
[#896]: https://github.com/Aziyck/SATsolver/issues/896
[#907]: https://github.com/Aziyck/SATsolver/issues/907
[#908]: https://github.com/Aziyck/SATsolver/issues/908
[#909]: https://github.com/Aziyck/SATsolver/issues/909
[#924]: https://github.com/Aziyck/SATsolver/issues/924
[#934]: https://github.com/Aziyck/SATsolver/issues/934
[#943]: https://github.com/Aziyck/SATsolver/issues/943
[#944]: https://github.com/Aziyck/SATsolver/issues/944
[#945]: https://github.com/Aziyck/SATsolver/issues/945
[#946]: https://github.com/Aziyck/SATsolver/issues/946
[#957]: https://github.com/Aziyck/SATsolver/issues/957
[#969]: https://github.com/Aziyck/SATsolver/issues/969
[#980]: https://github.com/Aziyck/SATsolver/issues/980

## Goals

| # | Goal | What the thesis shows |
|---|---|---|
| G1 | Develop and improve the web application | WizSAT as a reproducible workbench: its design, its engineering process and its quality checks (chapter 3) |
| G2 | Analyse CNF encodings, minimal and extended | how the encoding of the same problem changes the work of each solver family (chapter 4) |
| G3 | A custom algorithm | a small hybrid of local search and CDCL, measured against its own parts (chapter 5) |
| G4 | Automatic choice of the algorithm | a selector that picks the encoding, the solver and, where they matter, its options per instance (chapter 6) |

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
- **RQ4 (selection).** Can a cheap selector that picks the encoding, the
  solver and the options that matter close a useful share of the gap between
  the single best solver and the virtual best solver?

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
| 4 | Experiments: replication and encodings | RQ1 and RQ2 | [benchmark-plan.md](benchmark-plan.md), [random-3sat-benchmark-plan.md](random-3sat-benchmark-plan.md) | presets ready, no runs yet |
| 5 | A hybrid of local search and CDCL | RQ3 | - | not started |
| 6 | Choosing the encoding and the solver | RQ4 | - | not started |
| 7 | Conclusions and future work | answers to RQ1 to RQ4, limitations, threats to validity | - | to write last |
| - | Bibliography | every paper cited in chapters 2 to 6 | - | to start now |
| - | Appendices | how to repeat each experiment, the user guide, the CNF feature catalogue | [user guide](../guide/user-guide.md), [CNF features](../algorithms/cnf-features.md) | to assemble |

## Order of work

The owner's plan of 2027-01-01. The goal is to measure which encoding, solver and
options work best for each problem, and then to use that data to choose them
automatically. The dates are estimates, without exams and coursework.

### January: build and explore

| # | Step | What to do | Done when |
|---|---|---|---|
| 1 | Groups of benchmarks | the tag plan (#610 to #618) | done: a group can be started, stopped, rerun and exported |
| 2 | Extended clauses (#388, part B) | implied clauses and symmetry breaking | done: an option of each problem, off by default, with presets |
| 3 | Check against other solvers | MiniSat and CaDiCaL in a separate script (SOLT-10, #888) | no answer differs on the comparison set |
| 4 | **Freeze, about 17 January** | stop changing solvers, encodings and their defaults. Note the commit and the PyPy version | all later data comes from one version |
| 5 | Pilot: local search settings (#957) | check the defaults of #969 on each problem, against a few other values of `cb` and of the noise | it is known with which settings WalkSAT and ProbSAT run in Round A |
| 6 | Round A: encodings | every encoding, the extended clauses on and off, all four solvers at their default settings, and local search also with the settings of the pilot where these are better | the best 2 or 3 encodings for each problem and solver are known |
| 7 | Round B: options | on those encodings, change one solver option at a time | it is known which options matter |

- **Before the freeze** come only four items, in this order:
  1. #969: better default settings for WalkSAT and ProbSAT. Built in pull request #977.
  2. #970: a `cb` of ProbSAT that adapts during the run. Built in pull request #981, as
     an option that is off by default.
  3. #980: a default `cb` that follows the formula, in place of the two values 5.4 and 10.
     Done on 2 January (pull request #982).
  4. PRE-8 (#907): the defaults of *Simplify first*. It measures CDCL and DPLL first, then
     WalkSAT with the defaults of #969 and ProbSAT with those of #980. Then it closes.
- After SOLT-9, CDCL gets no new technique. After the freeze, a solver changes only
  when it gives a wrong result.
- **Why a pilot before Round A.** A solver that fails with every encoding cannot show
  which encoding is best for it. With the old defaults, ProbSAT solved no Sudoku 25x25.
  #969 repaired that, so the pilot is smaller now: it checks the new defaults on
  each problem. It changes options only, not the code or the defaults, so it can run
  after the freeze. Two known cases to check: N-Queens with `commander` gets a `cb` of 3.5
  to 5, and about 7 is better there. After Elimination a Sudoku 25x25 gets 5.4, and 14 was better
  in a small check. Three rules:
  - `cb` is another function when no clause has more than 3 literals, so choose its
    value apart for those formulas.
  - Give both solvers the same number of settings to try.
  - Use other seeds than Rounds A, B and C, so that no setting is chosen on the
    formulas that measure it.
- **Round B starts with the options that already showed an effect:** target
  phases, clause minimising, reason bumping and *Simplify first*. For local search
  these are `cb`, the noise and the flips of each try (#969). Adaptive noise is on by
  default: switch it off in a run that compares noise values. Adaptive `cb` (#970) is off
  by default, and is one more option to compare.
- **When January gets short,** make Round B smaller before the freeze moves.
- Also in January: start the bibliography, and settle "Work with the colleague".

### February and March: lighter work

| # | Step | What to do | Done when |
|---|---|---|---|
| 8 | Round C: final data | the best combinations, more sizes, and enough seeds (below). Run it overnight | the dataset for chapter 4 and for the automatic choice exists |
| 9 | Comparisons | CaDiCaL on the formulas of Round C; CPython against PyPy on a small set; the full run of the solver comparison (SOLT-15, #893) | one table or chart for each |
| 10 | Hybrid (the colleague) | add it as a normal solver, and run it on the instances of Round C | its results are in the dataset by the end of March |
| 11 | Writing | chapters 2 and 3, the screenshots, a draft of chapter 4 | the drafts are ready for the supervisor |

- **Seeds in Round C:** about 60 for a family whose formulas mostly have a
  solution, and 20 where they have none ("Luck on formulas with a solution" says
  why). With 20 pairs of Sudoku runs, luck alone can look like a factor of about
  1.7; with 60 pairs, of about 1.35.
- **The computer is the narrow point.** The full run of the solver comparison
  needs three or four nights: its pilot says about 24 hours, without the time to
  simplify and the runs of MiniSat and CaDiCaL. Round C goes first.

### April to June: finish

| # | Step | What to do | Done when |
|---|---|---|---|
| 12 | Automatic choice (April and May) | find the patterns, then build simple rules or a small decision tree | it is compared with the single best solver on unseen instances |
| 13 | Optional extras | a Rust or C port of basic CDCL, an "Auto" button in the app, the probing features of #408, and the ideas with the label `if time` | only when the writing is on time |
| 14 | Final writing (May and June) | chapters 5 and 6, introduction, conclusions, abstract, preparation of the defence | no new features in June |

### Notes for the hybrid (chapter 5)

- First version: run ProbSAT for a short budget, then start CDCL with the best
  assignment as its first phases.
- Target phases come before the initial phase, so the hybrid must say what
  happens to them. One choice is to load the assignment of ProbSAT as the first
  target phases.
- Second version: a fixed schedule ("ProbSAT for t seconds, then CDCL").
- Option: clause weighting for local search (#414).
- Compare with each part alone and with the virtual best solver.

### Notes for the automatic choice (chapter 6)

- The encoding must be chosen before the formula exists, so the encoding choice
  uses problem parameters (n, density, k). The choice of the solver and its
  options can use the CNF features.
- Baselines: the single best solver and the virtual best solver. Report the share
  of the gap that the selector closes.
- Hold out whole problem families and sizes in cross-validation.
- Count the feature time in the selector's time.

### Questions that the data must answer

1. Is `binary` really the fastest encoding for Sudoku 16x16, and for which
   solvers?
2. Does the best encoding depend on the solver?
3. Do the extended clauses help, and where?
4. Do the same encodings win in CaDiCaL?
5. Does the automatic choice beat one fixed solver?

### When time runs short

Cut in this order: the Rust or C port, the "Auto" button, the extended clauses of
graph colouring, a part of Round B. Protect Round C, the analysis of the
automatic choice, and the writing.

Future work, not for this thesis: the open issues with the label `future work`.

## What the solver measurements already show

From SOLT-6 to SOLT-9, #969 and #970 (December 2026 and January 2027). The numbers are in the
[performance guide](../guide/performance.md), and the lessons for the selector in
#867.

| Finding | Evidence | Used in |
|---|---|---|
| A technique that helps CaDiCaL can hurt here | rephasing: 36% fewer conflicts on Sudoku 25x25 inside CaDiCaL, 111% more in our CDCL (first check). It was removed | chapters 5 and 7 |
| One option helps some problems and hurts others | target phases: 65% less time on Sudoku 25x25, 14% more on Clique. Reason bumping: 41% less on Clique, and 22 s instead of 0.24 s on 40-Queens | RQ4: the selector can choose options too |
| The interpreter changes the answer | clause minimising: 17% less time in total on CPython, no change on PyPy | rule 2 |
| Default settings can be unfair to local search | with new defaults (#969), WalkSAT solves 895 instead of 618 of 970 runs on the comparison set, and ProbSAT 888 instead of 585 | RQ2, Round B |
| The best setting depends on the encoding | ProbSAT with the new budget, N-Queens with `product`: `cb` 5.4 solves 15 of 20 runs, and 10 solves 3. Hamiltonian path with `pairwise`: 70 and 77 of 85 | RQ2, RQ4: the encoding must be visible in the features of the selector |
| No single value of a setting is best, and a value that adapts during the run does not solve this | ProbSAT with an adaptive `cb`, one try: Hamiltonian path with 25 nodes goes from 136 to 181 of 205 runs, and Sudoku 25x25 from 12 to 3 of 50. In total 5.7% more, below the mark of 10%. The best fixed `cb` goes from 3 (N-Queens with `binary`) to 20 (Hamiltonian path) | RQ4: why chapter 6 chooses for each formula |
| Cheap features of the formula predict a good setting | the `cb` of ProbSAT computed from the longest clause, the mixed short clauses and the number of variables (#980): 917 instead of 833 of 1,090 runs with one try, and 375 instead of 315 of 590 runs on families that no earlier measurement had | RQ4: a small first case of the selector (below) |
| Predicting a setting is not the same as solving more | variable degree and the share of positive literals explained the last `cb` of adaptive runs best (R2 = 0.70 on families left out). Scored by solved runs, they reach 65% of the best possible, and the old rule 74% | RQ4: score the selector by what it solves |
| A rule can depend on something that does not matter | the first version of the rule for `cb` changed with the signs of the literals, and with the option *Implied clauses*. The review found it, not the measurements | chapter 6: test the selector for both |
| The better local search depends on the problem | Sudoku 25x25: ProbSAT 30 and WalkSAT 5 of 50 runs. Hamiltonian path, 25 nodes: 195 (after #980) and 201 of 205 | RQ4 |
| A test set can hide a loss | reason bumping was clearly worse on none of eight families, and N-Queens was not one of them. `cb` 10 looked good until the other encodings were measured | rule 11 |
| The formulas that choose a setting make it look better | adaptive `cb`, formulas with long clauses: 32% more solved runs on the formulas that chose its constants (Sudoku 25x25 left out), and 9.5% on the others | rule 14 |

**The first case of the selector.** `cb` has the same steps as the plan of chapter 6, at a small
size: read cheap features, predict a setting, and test the prediction on a whole family
that the fit did not see. So it can be the introductory example of that chapter. The steps of #980:

| Step | What was done |
|---|---|
| Measure | 8 fixed values of `cb` on 187 formulas of 35 families, 5,206 runs |
| Compare rules | the share of the best possible on families left out: the old rule 74%, two features 82%, three features 86% |
| Choose | round constants: the longest clause to the power 1, the mixed clauses to -1, the variables to -1/6 |
| Test | other formulas, with marks set before the runs: 10.1% more solved runs with one try, 4.6% with the default budget |

Two limits belong in the text. Only 26 of the families could score the rule, so it can fit
them partly by chance. And two encodings with nearly the same features can need another setting: N-Queens
with `commander` needs about 7 and with `product` about 3.

**For the threats to validity (chapter 7):** each technique had a mark that was
set before it was measured. Target phases and reason bumping missed the limit of
5% more time per conflict, and the owner kept both as options, target phases on
by default. The thesis must say so. For #969 it must also say three things: the limits
of the rule for `cb` were set after a part of the results was known, ProbSAT had more
settings to choose from than WalkSAT, and the larger budget makes a run without a
solution longer. Adaptive `cb` (#970) missed two marks: at least 10% more solved runs, and no family
that loses more than 5%. The owner kept it as an option, off by default. Its marks were judged with one
try, because with the full budget even a perfect solver would gain only 9% on the comparison set.
That was decided before the runs.
For #980 the thesis must say four things. The rule missed one mark: N-Queens with `commander` solves
127 of 160 runs instead of 151 with one try, and the owner accepted that. It reads three
numbers and a limit, one more than the issue had allowed. The limit that keeps the published value for planning
formulas was set after a first look at the measuring runs. And the rule was corrected after the review, and the formulas that
changed were measured again.

## Rules for every experiment

1. Run timings alone, with `workers` at 1 and no other heavy job.
2. Use PyPy for every timing in the thesis, and say so in the text. Two
   comparisons are exceptions: CPython against PyPy, and the reference solvers.
   The defaults of CDCL were decided on CPython, and an option can gain there
   and not on PyPy. The thesis must say this too.
3. Report the machine-independent counters (decisions, conflicts,
   propagations, flips) next to the times. The solvers are pure Python, so a
   time also measures the implementation.
4. Use PAR-2: a run that does not finish counts as twice the time limit.
5. Report SAT and UNSAT cases apart. `UNKNOWN` is never `UNSAT`.
6. Give local search several seeds, and report medians and solved shares.
7. Check one key result with a scrambled formula (variables, clauses and
   signs permuted), so an ordering accident cannot explain it.
8. Check one key trend with a solver written in C++ (MiniSat or CaDiCaL through
   PySAT), in `scripts/compare_solvers.py` only. The app does not show these
   solvers (ADR 0031).
9. Keep the extended export of every benchmark behind a figure. Its
   manifest lets anyone repeat the benchmark.
10. Give a formula that has a solution many shuffles (other variable names and
    clause order), also with CDCL. One run says little there, as the next
    section shows.
11. Measure a setting on every problem of the app before it becomes a default or
    a rule of the selector, also on a problem outside the test set and with every
    encoding.
12. Run a small pilot first, to estimate the time.
13. Keep the runs that fail or reach the time limit.
14. Keep some seeds and sizes apart, to test the automatic choice.
15. For Sudoku, use 16x16 or puzzles with exactly one solution. The generator
    gives puzzles with many solutions, which hides the effect of an encoding.
16. After each round, make an extended export, keep a copy off the computer, and
    write half a page on what won and what was a surprise.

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
results. The thesis must name two exceptions. Target phases and reason bumping
missed a mark, and the owner kept both: target phases on by default, reason bumping
off (above). And the owner changed a mark of PRE-8
after the first CDCL runs: a slowdown below 0.1 seconds per run does not count.
Each family is measured twice, with other shuffles, and a gain counts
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
| New features eat the writing time | the freeze of 17 January, and no new features in June; fixes that change no measured result wait |
| Improving CDCL has no end | SOLT-9 was the last technique; ideas go into an issue |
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
