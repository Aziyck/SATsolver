# Plan: solver techniques

- **Written:** 2026-12-26
- **Related:** idea #593 (this plan replaces it),
  idea #388 (its Part A, the preprocessor, is the next plan),
  [ADR 0031](../adr/0031-reference-solvers-stay-in-a-script.md)
  (reference solvers stay in a script),
  [ADR 0018](../adr/0018-the-solvers-stay-plain-python.md)
  (the solvers stay plain Python),
  [CDCL](../algorithms/cdcl.md),
  [Solver performance](../guide/performance.md),
  [thesis plan](../report/thesis-plan.md)
- **Issues:** #878

## Problem statement

Nothing compares WizSAT's solvers with the solvers used in practice. A reader
cannot tell how much of the gap is the cost of Python, and how much is a
better search. CaDiCaL also has search techniques that our CDCL lacks, and
nobody has measured which of them would help here. Luck makes such a
measurement hard: a setting that should not matter moved some results by up
to 30%.

The result needed: a fixed set of formulas that shows a real gain apart from
luck, the CDCL techniques that pass a mark set in advance, and one table that
compares our solvers with MiniSat and CaDiCaL.

## Requirements

### MUST

*The comparison set*

1. One list in the repository defines the **comparison set**: the eight
   families of "The families" below, and a **small set** for DPLL. Each entry
   has its source, its known status and its fingerprint (the CNF hash of the
   formula). The same entry gives the same formula on each machine.
2. One command downloads the SATLIB files into a folder that git ignores. It
   refuses a file whose fingerprint differs from the list, and names the file.
   The repository holds no SATLIB file.
3. Each run uses a **shuffled** copy of its formula: the variables renamed and
   the clauses reordered, from a seed. The signs of the literals do not change.

*Running the set*

4. Each run is written to a result file as soon as it ends. When the script,
   the computer or a solver stops, all finished runs are kept, and the same
   command continues with the first run that is missing.
5. A solver that crashes or runs out of memory gives one `ERROR` row with its
   message. The other runs go on.
6. The script runs one solver at a time.
7. Each run of a WizSAT solver happens on CPython and on PyPy. Both run in the
   solver child, so both are measured in the same way. The peak memory of each
   run is recorded too, also for a reference solver: it runs in a process of
   its own, which reads its peak with `peak_memory_mb()` (`sat_core/memory.py`)
   before and after the solving.
8. A SAT answer is checked against the original formula, also after the formula
   was simplified. An answer that is wrong, or that differs from the known
   status, is named in the output, and the script ends with an error.
9. A **pilot** runs up to ten formulas of each family, and three of another size
   of each of our own families, with a limit of 10 minutes. It prints the time of each
   run and the estimated length of a full run at limits of 30, 60 and 120
   seconds. It also proposes the number of formulas of each family ("What
   the full run compares"). The owner then chooses the time limit, the sizes
   and the numbers. All are written into the list before the first pass mark
   run.

*Techniques in CDCL*

10. CDCL has an advanced option `target_phases`. "Target phases" below defines
    it.
11. CDCL has an advanced option `rephase`, measured with `target_phases` at its
    new default. "Rephasing" below defines it. Two runs with the same options
    still give the same conflicts, also without a random seed. (Measured and
    removed on 2026-12-31.)
12. CDCL has an advanced option `minimise_learned`, measured with
    `target_phases` at its new default (`rephase` was removed, see "Rephasing").
13. CDCL has an advanced option `bump_reasons`, measured with the options
    that stayed at their new defaults. "Reason bumping" below defines it.
14. A technique that passes its mark ("Quality targets") stays as an option
    and is **on** by default. A technique that fails is removed from the code.
    The docs keep its numbers and the reason.
15. With a new option off, the conflicts and the propagations are the same as
    before this plan, on every CDCL case of `scripts/solver_timings.py`.
16. With each option on and off, CDCL agrees with brute force in
    `tests/test_solver_agreement.py`.

*The comparison*

17. The script compares the solver rows of "What the full run compares" on two
    versions of each formula: the original, and the formula after CaDiCaL
    simplified it. DPLL is not in this table. It has its own table on the small
    set, with CDCL on the same formulas ("DPLL has its own table").
18. The table shows for each cell: solved out of all, the median time, PAR-2,
    and the median conflicts (flips for local search). A timeout counts as
    twice the limit in PAR-2. A count that is unknown is empty, never zero.
19. Memory has its own table: the peak of the process, and how much of it the
    solver added to the formula and the interpreter. A run that was ended at
    the limit without a number is empty, never zero.
20. The time to simplify has its own table and is never added to a solving
    time.
21. WalkSAT and ProbSAT run only on formulas known to be satisfiable. Their
    other cells show "-".
22. Each finished run of the full run is measured three times, and the table
    uses the median. A local search run gets another solver seed each time. A
    timeout is not measured again.
23. **The full run waits for the preprocessor plan.** It runs once, with a
    third version of each formula: simplified by WizSAT. Its task is blocked by
    #388 until that plan has a parent issue, and then by that parent issue.

*Docs*

24. A new page `docs/guide/solver-comparison.md` holds:
    - the result tables, with the machine, the interpreters, the limit, the
      commit and the settings of each solver;
    - what each number means, for a reader who does not know SAT solvers;
    - why the row "CaDiCaL, set up like CDCL" stands in for a rewrite of our
      CDCL in C++;
    - the techniques that WizSAT does not use, each with what it does, its
      numbers, and why it is left out;
    - the credits: CaDiCaL, MiniSat and PySAT are not ours, with their authors,
      licences and versions, and a link to SATLIB.
25. `docs/algorithms/cdcl.md` explains each new option with a small example,
    and `docs/guide/user-guide.md` lists it with its default.
26. The checklist of `docs/guide/benchmarking.md` no longer says to report only
    CPython. It says to measure on both, and to name the interpreter of each
    number.

### MUST NOT

1. Show a reference solver in the app, or install one with the app.
2. Change DPLL, WalkSAT or ProbSAT.
3. Give the time of a reference solver without the words "written in C or C++"
   in the same table.

## Non-goals

- **WizSAT's own preprocessor.** It is the next plan (#388, Part A). This plan
  only measures what a very good one can bring.
- **SATLIB formulas inside the app.** The Benchmarks page already takes `.cnf`
  files, one file per case.
- **SAT Competition formulas.** They are probably too large for solvers in
  Python.
- **Our CDCL rewritten in C++ or Rust.** #593 proposed it, to measure the cost
  of Python alone. This plan makes that idea obsolete. The row "CaDiCaL, set up
  like CDCL" runs nearly the same algorithm in C++, so its gap to our CDCL is
  mostly the language. It is not exact: CaDiCaL also stores its clauses in
  another way. A rewrite would be exact, but it is a second solver to write and
  to test. The owner may use this point in the thesis.
- **UNSAT proofs** (#591) and **solving again with small changes** (#592).

## Architecture and contracts

### The families

| Family | Source | Status | Formulas |
|---|---|---|---|
| Random 3-SAT, 200 variables | SATLIB `uf200-860` | SAT | 50 |
| Random 3-SAT, 150 variables | SATLIB `uuf150-645` | UNSAT | 50 |
| Flat graph colouring | SATLIB `flat200-479` | SAT | 50 |
| Logistics planning | SATLIB `logistics` | SAT | 4, with 12 shuffles each |
| Sudoku 25x25, 40% givens | our encoder | SAT | 10 |
| 3-colouring, 250 nodes, degree 4.6 | our encoder | both | 50 |
| Clique of 6, 40 nodes, degree 12 | our encoder | both, mostly UNSAT | 50 |
| Hamiltonian path, 25 nodes, degree 4.5 | our encoder | both, mostly SAT | 50 |

The owner chose the sizes, the numbers and the time limit of 120 seconds on
2026-12-28, after the pilot. The list is `scripts/comparison_set.py`. N-Queens
is not in the set: its formula has no random part. A family with too few files
uses several shuffles of each file.

### Target phases

- CDCL keeps the longest assignment without a conflict that it reached in the
  whole run (the **target phase** of each variable).
- For a decision, it tries the target phase first, then the saved phase, then
  the initial phase.
- The option has no effect where the value is chosen in another way: with
  "Random" as the initial phase, and with DLIS.
- The longest assignment is compared and copied once per conflict, never in
  propagation.

This is close to the simplest form in CaDiCaL (`target` on, `rephase` off), the
one that was measured. CaDiCaL saves the last value of every variable, and that
rule failed its mark in our CDCL
([numbers](../guide/performance.md#every-variable-as-in-cadical-951-tried-dropped)).
Inside CaDiCaL, its form gave 36% fewer conflicts on satisfiable random 3-SAT
(interval -46% to -24%, 200 pairs), and no clear change on the four other
families measured.

**Result (2026-12-31):** kept, on by default. In our CDCL it met its gain (42%
and 26% fewer conflicts on satisfiable random 3-SAT), and no family was clearly
worse. It missed the limit of 5% more time per conflict (13.2%). The owner
accepted that for this technique, because the total time went down by 36%
([numbers](../guide/performance.md#target-phases-solt-6-884)). The marks of the
other techniques do not change.

### Rephasing

Now and then CDCL replaces the saved phase of every variable, so that the search
looks at another part of the space. It also forgets the target phases then.

- The first time is after 1,000 conflicts. Each wait is 1,000 conflicts longer
  than the one before.
- The new values follow the order of CaDiCaL: the opposite of the initial
  phase, the best assignment so far, the opposite of the saved phase, best,
  random, best, the initial phase, best, and then again from the start.
- The random step uses a fixed seed when the run has none. Without that, CDCL
  with its defaults would give other conflicts on each run.
- CaDiCaL can also run a short local search here. That step stays out: it is the
  hybrid of the thesis (RQ3).

Inside CaDiCaL, compared with target phases alone, it gave 36% fewer conflicts
on Sudoku 25x25 (interval -50% to -17%, only 12 puzzles), and 5 puzzles stayed
unfinished instead of 9. The other four families showed no gain. 3-colouring got
slightly worse (5% more, interval 0% to 9%). That fits: it starts after 1,000
conflicts, so only long runs meet it.

**Result (2026-12-31):** removed. In our CDCL it failed its mark: no family
needed at least 20% fewer conflicts in the first check, and Sudoku 25x25 needed
111% more. Three versions closer to CaDiCaL did not meet the mark either
([numbers](../guide/performance.md#rephasing-solt-7-885-tried-dropped)). The
owner stopped the run in the second check, because the mark could no longer be
met. The techniques after it are measured without rephasing.

### Learned-clause minimisation

A learned clause loses each literal that its other literals imply. For example,
"A or B or C" becomes "A or B" when the formula says that C implies B. The code
exists in commit `03e36c3` ([#152](https://github.com/Aziyck/SATsolver/issues/152)).
It must be adapted: two-literal clauses are no longer `Clause` objects (OPT-3).
It was dropped then, because it saved about 3% of the time. Inside CaDiCaL it
gave 10% fewer conflicts on UNSAT random 3-SAT (interval -13% to -7%, 60 pairs).
Together with rephasing and target phases, Sudoku 25x25 needed 40% fewer
(interval -60% to -10%), on only 12 puzzles.

**Result (2027-01-01):** kept, on by default. It passed its mark: Clique took 25%
and 38% less time in the two checks, and no family was clearly worse. The total
time went down by 17% on CPython and stayed the same on PyPy
([numbers](../guide/performance.md#learned-clause-minimisation-solt-8-886)).

### Reason bumping

After a conflict, VSIDS raises the score of each variable that took part in it.
With reason bumping, it also raises the score of the variables behind the learned
clause: for each literal of the clause, the other literals of the reason that
forced it, and once more the reasons of those.

- This is the depth that was measured in CaDiCaL (two steps back).
- The option has an effect only with VSIDS. The other branching heuristics do not
  use this score.
- The extra work is done once per conflict, never in propagation.

Inside CaDiCaL, on top of the other three techniques, it gave 40% fewer conflicts
on Clique (interval -42% to -37%, 12 formulas) and 30% fewer on Sudoku 25x25
(interval -50% to -3%, 24 puzzles). The other four families showed no clear
change.

**Result (2027-01-01):** kept as an option, **off** by default. In our CDCL it met
its gain (Clique: 38% and 31% fewer conflicts, Hamiltonian path: 38% and 59%
fewer), and none of the eight families was clearly worse. It missed the limit of
5% more time per conflict (6.0%), and the total time went down by 22%. But
N-Queens, which is not in the comparison set, got many times slower. The mark
says to remove the option. The owner kept it as a choice for each problem (#867)
([numbers](../guide/performance.md#reason-bumping-solt-9-887)).

### The script

`scripts/compare_solvers.py`, with the comparison set in `scripts/comparison_set.py` and the reports in
`scripts/mark_reports.py`, both next to it:

```bash
python scripts/compare_solvers.py --download               # the SATLIB files
python scripts/compare_solvers.py --pilot                  # how long things take
python scripts/compare_solvers.py --option target_phases   # a pass mark: on against off
python scripts/compare_solvers.py --option target_phases --progress  # report from rows done so far
python scripts/compare_solvers.py --option target_phases --screen    # filter: conflicts only, minutes
python scripts/compare_solvers.py --option target_phases --run-all   # no early stop of a pass mark
python scripts/compare_solvers.py --simplify dpll          # a pass mark of the preprocessor plan: each simplify setting against Off
python scripts/compare_solvers.py                          # the full run
python scripts/compare_solvers.py --one-each               # the full run on one formula of each family
python scripts/compare_solvers.py --tables <result file>   # Markdown tables
```

- PyPy comes from `WIZSAT_SOLVER_PYTHON`, as in the app.
- The result files are in `output/comparison/`, which git ignores. A file
  starts with the commit, the machine, the interpreters, the versions of the
  reference solvers, the default settings of our solvers and the limit.
- `python-sat` goes into `requirements-dev.txt`. The app does not need it.

### What the full run compares

| Row | Interpreters |
|---|---|
| CDCL, before (the new options off) | CPython, PyPy |
| CDCL, after (the defaults) | CPython, PyPy |
| WalkSAT, ProbSAT | CPython, PyPy |
| MiniSat 2.2 | written in C++ |
| CaDiCaL 1.9.5, as it is shipped | written in C++ |
| CaDiCaL 1.9.5, set up like CDCL | written in C++ |

"Set up like CDCL" means VSIDS, Luby restarts and no technique that our CDCL
does not have. It separates the cost of Python from the gain of better
techniques. CaDiCaL 1.9.5 is used because PySAT cannot change the settings of
its newer 3.0.0.

**The number of formulas.** The full run has at least 10 formulas per family. A
family that both interpreters solve fast gets more, up to 50, because more
formulas leave less to luck and cost little there. The pilot proposes the
numbers so that no fast family takes longer than the slowest one. In a first try,
our CDCL needed 0.3 seconds or less on a formula of five of the eight families.
Logistics has only 4 files, so there it is more shuffles, not more formulas. A
family that is solved in a few milliseconds gets a bigger size first: such a
time says little.

**More formulas or harder ones.** The owner took the numbers that the pilot
proposed, and changed one size. Hamiltonian path started with 14 nodes and
degree 3, where most formulas were solved in milliseconds, so it has 25 nodes
and degree 4.5 now. The harder 3-SAT formulas (`uf250-1065`) stay out: ten of them would
add about two hours to the first pass. The list is fixed before the first pass
mark run, so that nobody picks the formulas after seeing the results.

**The settings.** Our solvers run with their default settings, the same for each
family. Only the row "CDCL, before" switches the new options off. A setting
picked for one family would hide what the solver does without help: choosing it
is the work of the automatic choice (#867). The result file names all settings.

**The length.** With this list, the first pass takes about 8.8 hours on the
owner's computer, and each later pass about 7.6 hours. This is an estimate from
up to ten formulas of each family. It leaves out the reference solvers and the
time to simplify.

### DPLL has its own table

DPLL was the first algorithm of WizSAT, written to learn how SAT solving works.
It has no learned clauses, so on the families above it mostly runs into the
time limit: with a limit of 5 seconds it finished on 2 of the 8 in a first try,
with 14 nodes in Hamiltonian path. Those timeouts would make the full run much
longer and say little.

DPLL therefore runs on the small set, with CDCL (the defaults) on the same
formulas. The table has the same formula versions as the main one, and the page
says why DPLL stands apart. The small set has 10 formulas of each family, in
sizes that DPLL mostly finishes. One is much harder than the others:
`sudoku16-10` needs 111 seconds on PyPy and reaches the limit on CPython. It
stays, because nobody drops a formula after seeing its result.

| Family | Source |
|---|---|
| Random 3-SAT, 100 variables, SAT and UNSAT | SATLIB `uf100-430`, `uuf100-430` |
| Sudoku 16x16, 50% givens | our encoder |
| 3-colouring, 100 nodes, degree 4.6 | our encoder |
| Clique of 6, 40 nodes, degree 12, as in the main set | our encoder |
| Hamiltonian path, 14 nodes, degree 3 | our encoder |

## Quality targets

These marks are set before our own CDCL is measured. A mark run compares the
option on and off on the same shuffled formulas, 60 per family (20 for
Sudoku): the first ten formulas of a family with 6 shuffles each (2 for Sudoku),
and the 4 logistics files with 15. The two take turns on one machine, in the session that builds the
technique. The gain is the geometric mean of the pairs, with its 95% interval.

| Technique | Passes when all of these hold on CPython |
|---|---|
| Target phases | at least 20% fewer conflicts on satisfiable random 3-SAT; no family clearly worse; at most 5% more time per conflict |
| Rephasing | at least 20% fewer conflicts on at least one family, with the whole interval below zero; no family clearly worse; at most 5% more time per conflict |
| Reason bumping | the same as for rephasing |
| Minimisation | at least 10% less time on at least one family, with the whole interval below zero; no family clearly worse |

- **Clearly worse** means that the whole interval of the conflicts is above
  zero, or that more than 5% fewer runs finish. The conflicts are compared on
  the pairs where both runs finished.
- **A family with unfinished runs**, such as Sudoku, can also show its gain in
  PAR-2: the same percentage, with the whole interval below zero.
- **Twice.** The check runs twice, with other shuffles. A gain counts only when
  both runs show it on the same family, and a family is clearly worse only when
  both runs show it.
- PyPy runs the same check. Its numbers are reported and decide nothing
  ([ADR 0018](../adr/0018-the-solvers-stay-plain-python.md)).
- **Screen.** `scripts/compare_solvers.py --option <name> --screen` compares the
  conflicts alone, on PyPy, in minutes. It is a filter before a mark run: it may
  only reject a clear failure. Anything close gets the full mark run. It cannot
  decide a mark in time (minimisation).
- **Early stop.** A mark run stops after the first CPython check that leaves no
  family with the gain in both checks, and the verdict is FAIL. `--run-all`
  runs the rest.

## Main flow and failures

1. The owner downloads the SATLIB files once.
2. The pilot shows how long the runs take. The owner chooses the limit and the
   sizes.
3. Each technique is built behind its option and runs its check. It becomes the
   default, or it goes.
4. The reference solvers and the simplified version are added to the script. A
   small run of one formula per family (`--one-each`) shows that the whole table
   can be made.
5. The preprocessor plan is built.
6. The owner starts the full run on their own computer, overnight, with nothing
   else running. It can take several nights.
7. The tables go into `docs/guide/solver-comparison.md`. **Success point:** a
   reader sees how each of our solvers compares, before and after.

Failure paths:

- **The computer stops in the middle of the full run.** The finished rows are
  on the disk. The same command goes on from there. A half-written last line is
  dropped, and that run is done again.
- **The code, the machine or the limit changed before the run goes on.** The
  numbers would not be comparable. The script names the difference and stops,
  and the owner starts a new file.
- **A reference solver does not stop at the limit.** PySAT cannot interrupt
  CaDiCaL. Each run is therefore its own process, which is ended at the limit.
  Its row says `TIMEOUT`, with empty counts.
- **Simplifying alone solves the formula.** There is nothing left for a solver.
  The table counts it apart, as "solved by simplifying".
- **SATLIB is not reachable, or a file changed.** The download names the file
  and stops. The families of our own encoders still run.
- **Two solvers disagree.** This is a bug in one of them, and more important
  than any time. The script ends with an error and names the formula.
- **No technique passes.** The defaults of CDCL do not change. The comparison
  still runs, with one CDCL row.

## Solutions and decision

**A. A script outside the app (chosen).** It runs the comparison set and writes
tables. The reference solvers are a development dependency.

**B. The reference solvers as solvers of the app** (the first idea of #593).
They would appear in the forms, the charts and the CSV, and any problem could
be compared with a few clicks. But CaDiCaL blocks the whole Python process
while it runs, so Stop and the time limits need extra code. It does not run on
PyPy, and one benchmark has one interpreter. Its times would stand in the
charts next to those of pure Python.

The deciding reason: a chart that mixes C++ and Python times misleads the
reader, and the comparison is needed only a few times.

**Downside of A:** the results are not on the Results page, and a new
comparison needs the command line.

### Considered and rejected

Each technique was switched on in CaDiCaL 1.9.5 on 2026-12-26, on shuffled
formulas. The interval is the 95% interval. The rows marked (A) had CaDiCaL set
up like our CDCL (422 pairs). The rows marked (B) had target phases, rephasing
and minimisation on as well (246 pairs: 3-SAT SAT and UNSAT, flat colouring,
Sudoku 25x25, 3-colouring, Clique). The rows marked (C) are 15 formulas without
shuffles, so a small change can be luck.

| Technique | What it does | Change in conflicts | Why not |
|---|---|---|---|
| Two search modes | takes turns between few restarts and very many restarts with another variable order | (B) more in all six families, clearly in four: UNSAT 3-SAT +44% (36 to 52), 3-colouring +49% (27 to 75), SAT 3-SAT +39% (5 to 82), Clique +22% (7 to 38) | worse here |
| Only the second of the two modes (Glucose restarts) | very many restarts | (B) about twice as many on UNSAT 3-SAT, three times on SAT 3-SAT; no Sudoku finished | much worse here |
| Chronological backtracking | undoes one level instead of many | (B) no clear gain; UNSAT 3-SAT +5% (0 to 10) | no gain |
| Shrinking | shortens learned clauses further | (B) no clear gain; UNSAT 3-SAT +5% (1 to 9) | no gain |
| Random walk | a short local search that sets the values | (B) SAT 3-SAT -9% (-17 to -1), no clear change elsewhere | small; it belongs to the hybrid of the thesis (RQ3) |
| Trail reuse | keeps part of the assignment at a restart | (A) UNSAT 3-SAT -4% (-7 to -1), 3-colouring -3% (-5 to -1) | too small for its code |
| On-the-fly subsumption, lucky phases | small shortcuts | (C) 8% and 2% more on UNSAT 3-SAT | no gain |
| Variable elimination, probing, vivification, subsumption, and the other simplifying steps | make the formula smaller | depends on the family | they belong to the preprocessor plan |

- **Rephasing** was first rejected here and is back in the plan: the owner asked
  for it, and its gain on Sudoku had been overlooked. **Reason bumping** came back
  in the same way, after a second measurement.
- **A one-time measurement.** Rejected: the full run is needed again after the
  preprocessor.
- **No option for a technique that wins.** Rejected: the thesis needs a before
  and after on the same code.
- **Several runs at the same time, on several cores.** Rejected: the runs share
  the memory and the processor's cache, so their times disturb each other.
- **DPLL in the main table.** Rejected by the owner: its timeouts would take
  most of the time of the full run.
- **Changing signs in the shuffle.** Rejected for this set: CDCL tries "true"
  first because that suits our encoders, and changed signs would hide it. The
  scrambled check of the thesis plan stays a separate one.

## Risks and open questions

| Risk or question | Effect | Response | Blocks the decision |
|---|---|---|---|
| The full run is long: 4 solver rows x 2 interpreters x 3 formula versions, three times, and the DPLL table | several nights | the pilot's estimate; the run continues after a stop; the owner can lower the number of formulas | no |
| A technique helps in CaDiCaL but not in our CDCL | a day of work without a gain | the mark decides, and the numbers go into the docs | no |
| A new default changes the results of an old benchmark when it is started again | old and new numbers differ | Rerun and Edit keep a new option off for a job that ran without it (`with_recorded_options`, SOLT-6); an older manifest file gets the default, and the docs say so | no |
| A mark run needs hours in a cloud session, which can end | the run is lost with the machine | the result file is copied out in parts, or the run moves to the owner's computer | no |
| The full run waits for another plan | this plan and its closing task stay open for longer | wanted by the owner: one long run instead of two | no |
| No licence was found for the SATLIB files | the repository may not pass them on | they are downloaded, never committed | no |
| PySAT stops shipping CaDiCaL 1.9.5 | the numbers cannot be repeated | the version of `python-sat` is pinned | no |
