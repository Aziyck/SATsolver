# Plan: memory use in the results

- **Status:** done (2026-12-04; MEM-1 to MEM-3 done 2026-11-23, MEM-4 2026-12-01, MEM-5 2026-12-03, MEM-6 and MEM-7 2026-12-02; MEM-8 dropped 2026-12-04)
- **Written:** 2026-10-19; tasks rewritten 2026-11-13
- **Issues:** #100
- **Depends on:** the solver runner ([pypy-solver-runner.md](pypy-solver-runner.md),
  RUNNER-1 to RUNNER-5) and the run metadata ([run-metadata.md](run-metadata.md)).
  MEM-1, MEM-2 and MEM-5 can start before the runner exists.
- **Related:** [Benchmarking](../../guide/benchmarking.md),
  [audit A2](../../reviews/2026-10-16-audit.md) (one huge variable number can
  exhaust memory), `docs/report/table-templates.md` (Table 8 lists "benchmarks
  do not measure memory" as a limitation)
- Difficulty and the rules for an item: [README.md](../README.md)

## Goal

Every solver run can report how much memory it needed, next to its time, in
the run details, the Runs table, the charts and the CSV. The numbers must be
honest: the same run gives the same number wherever it sits in a benchmark.

## Non-goals

- Memory of the web server or the browser.
- Exact byte counts of individual Python objects.
- A new dependency (`psutil` would help, but the project avoids runtime
  dependencies).

## Why the obvious ways mislead (measured 2026-10-19)

CPython 3.11 on Linux. Each finding below changes the design.

| Approach | What happened | Problem |
|---|---|---|
| Peak memory of the shared job process (`resource.getrusage(...).ru_maxrss`) | CDCL on 3-SAT n=200 showed 39 MB; after a Sudoku 16x16 run the peak stayed at 116 MB, so the same 3-SAT run again would report 116 MB | The value only ever goes up. In a benchmark every row after a big case reports that case's peak. It also includes the interpreter, the imports and the encoding. |
| The same 3-SAT run alone in a fresh child process | baseline 17 MB, peak 21 MB | Exact for that run. Cost: starting a child with the solver imports took about 0.05 s. |
| `tracemalloc` (Python's allocation tracker) | the same CDCL run took 25.6 s instead of 3.7 s (7x slower); traced Python peak 3.6 MB | Precise, but it ruins the times, and it only sees Python allocations, not the process. |
| `ru_maxrss` in a child started by `subprocess` (Linux, measured 2026-11-23 while MEM-1) | a child of a 316 MB process read 316 MB at start and still 316 MB after allocating 50 MB; `VmHWM` in `/proc/self/status` read 11.9 MB, then 62.2 MB | On Linux the child inherits its parent's peak in `ru_maxrss`, even after the parent freed the memory. The solver child would report the job process's peak. `VmHWM` belongs to the process alone. |
| A thread sampling the process memory | not measured | Python's allocator keeps freed memory for reuse, so a later run can use a lot without the number moving; short spikes between samples are missed. |

How the numbers above were taken, to repeat them: in one Python process, build
the instances with `problems.build_problem`, call `run_solver` and read
`resource.getrusage(resource.RUSAGE_SELF).ru_maxrss` (kilobytes on Linux)
after each run. For the child, run the same code with `subprocess.run([sys.executable,
"-c", code])` and read the value inside the child.

## The two measures

1. **Peak memory of the run** (process level, real-world).
   - Taken in a process that runs exactly one solver run: a child started by
     the solver runner, or the job process of a solve job (which already runs
     one solve).
   - Record `peak_memory_mb` and `baseline_memory_mb` (measured in the child
     after the imports and after reading the clauses, before the solver
     starts). The UI shows the peak and offers "peak minus baseline" as the
     solver's own share.
   - Reading the peak, standard library only:
     - Linux: `VmHWM` in `/proc/self/status`, in kilobytes (decided
       2026-11-23, MEM-1): `ru_maxrss` carries the parent's peak into a child
       (table above). `resource.getrusage(...).ru_maxrss`, also kilobytes, is
       only the fallback when `/proc` cannot be read; there a child can still
       report its parent's peak.
     - macOS: `resource.getrusage(...).ru_maxrss` returns bytes. In F9 the
       child reported its own peak with a 150 MiB allocation held in the parent.
     - Windows: `GetProcessMemoryInfo` from `psapi.dll` through `ctypes`,
       field `PeakWorkingSetSize` (bytes).
   - Depends on the interpreter: PyPy uses memory differently from CPython, so
     the run metadata (interpreter, machine) must be shown with it.

2. **Peak stored literals** (algorithm level, reproducible).
   - Counted by the solver itself, independent of Python, the interpreter and
     the machine. For comparing algorithms in the thesis this is the cleaner
     number; peak memory is the practical one next to it.
   - CDCL: literals of the input clauses plus learned literals, with the
     running maximum. Update it where `add_clause()` adds a learned clause and
     where `reduce_learned()` deletes; never in the propagation loop.
   - DPLL and WalkSAT/ProbSAT store the formula plus structures proportional to
     it and learn nothing, so their value equals the input literal count. Report
     it anyway, so the column is filled for every solver and the comparison
     shows that only CDCL grows.
   - Stat key `peak_stored_literals`; also `learned_literals_peak` for CDCL if
     the split is useful.

## Design

- **Solve jobs** already run in their own process (one job, one solve), so
  they can report peak memory without the runner:
  - read the baseline after encoding;
  - read the peak after the solver returns.

  The number includes the encoded formula. Say so in the label ("peak memory
  of the job").
- **Benchmarks** need the runner. They run many cases in the same job process
  (or in parallel workers that also run many cases), so the per-run number only
  exists when each run is its own child.
  - New benchmark option "Measure memory" (off by default), shown under Run
    settings next to Parallel cases.
  - When on, every run goes through the solver runner, even on CPython.
  - The help text says what it costs: about 0.05 s per run to start a child,
    which is nothing for long runs but about 2.8 hours on a 200,000-run
    benchmark of tiny cases.
- **Where the numbers live:**
  - Both measures are plain scalar stats, so they flow through `public_stats()`
    in `sat_core/solver_registry.py` into `SolveResult.stats` and
    `BenchmarkRow.stats` without a schema change.
  - Declare `peak_memory_mb`, `baseline_memory_mb` and `peak_stored_literals`
    as `StatSpec` entries in `STAT_SPECS` (`sat_core/solver_registry.py`):
    label, one-line explanation, `csv=True` for the CSV column, and
    `chart=True` for the two that are chart measures. ARCH-2 and ARCH-3
    ([architecture plan](architecture.md)) made that the only list: the CSV,
    the log line, the labels, the chart measures and the Runs table columns
    all derive from it.
- **UI:**
  - "Peak memory" in the run drawer and the solve job's Statistics tab.
  - An optional column in the Runs table.
  - "Peak memory" and "Stored literals" as measures in the charts
    (`chart=True` on their `StatSpec`).
  - Charts follow the existing dataviz rules: one y-axis. Memory and time are
    separate measures, never a second axis on the same chart.
- **Rows without the measurement** (option off, or older benchmarks): show
  "not measured", never 0.

## Dropped: a memory limit and status MEMOUT

Dropped 2026-12-04 (MEM-8, [#148](https://github.com/Aziyck/SATsolver/issues/148),
closed as not planned): a new status in every table and chart, process limits
that work only on Linux and macOS, and timeouts already stop runaway runs. The
design stays as a record.

SAT competitions report runs that exceed a memory limit as their own status.
With every run in its own child, a per-run limit becomes possible:

- Linux/macOS: the child sets `resource.setrlimit(resource.RLIMIT_AS, ...)` at
  start; an allocation over the limit raises `MemoryError`, which the child
  catches and reports as `MEMOUT`. If the child is killed instead, the parent
  reports `MEMOUT` when the exit reason says so, else `ERROR`.
- Windows: limits need job objects (`CreateJobObject` with a memory limit),
  noticeably more code; leave it out at first and show the option as
  unavailable there.
- A new status touches several places:
  - the `STATUS_*` constants in `sat_core/models.py`;
  - the "Statuses" rule in `AGENTS.md` ("Rules that hold everywhere");
  - the frontend status colours (`frontend/src/lib/status.tsx`, where status colours are
    reserved for statuses);
  - the charts' status shares, CSV counts and docs.
  
  Like `TIMEOUT`, `MEMOUT` is "no answer", never `UNSAT`.
- This also turns audit A2 ("one huge variable number freezes the machine")
  into a clean MEMOUT row instead of a frozen machine.

## Tasks

The tasks are the sub-issues of
[#100](https://github.com/Aziyck/SATsolver/issues/100). The done ones stay
here as a record.

- [x] **MEM-1. Read a process's peak memory on every platform** - Done 2026-11-23.
  - **Difficulty:** medium (three operating systems, units differ)
  - **How:** a new module `sat_core/memory.py` with `peak_memory_mb()`,
    standard library only: `resource.getrusage` on Linux (kilobytes) and macOS
    (bytes), `GetProcessMemoryInfo` through `ctypes` on Windows. Returns
    `None` where unsupported.
  - **Done when:** tests show a positive number on the CI platforms (Ubuntu,
    Windows), a value that grows by roughly the right amount after allocating
    a 50 MB list, and `None` instead of an exception when the platform call is
    patched to fail.
  - **Decided (2026-11-23):** Linux reads `VmHWM` from `/proc/self/status`,
    with `getrusage` as the fallback, because `ru_maxrss` in a child reports
    its parent's peak (measured, see "Why the obvious ways mislead").
  - **Built as:** `peak_memory_mb()` in `sat_core/memory.py` (base layer).
    [F9](../../reviews/findings.md) verified the macOS `ru_maxrss` path with a
    large parent allocation.
    The unit is MiB (1024**2 bytes), like `ram_total_gb` in GiB; the stats
    keep the `_mb` names. The growth test allocates 50 MB in a fresh
    interpreter: the peak never falls, so in the test process an earlier
    test's higher peak would hide the growth.

- [x] **MEM-2. Solve jobs report peak memory** - Done 2026-11-23.
  - **Difficulty:** easy
  - **Blocked by:** MEM-1
  - **How:** in `solve_job` (`sat_core/jobs.py`), read the baseline after
    encoding and the peak after the solver returns; store `peak_memory_mb` and
    `baseline_memory_mb` as stats. The number includes the encoded formula;
    label it "peak memory of the job".
  - **Done when:** an API test finds both stats on a finished solve job with
    peak >= baseline > 0, and the Statistics tab shows them with a label and
    an explanation (the `StatSpec` entries in `STAT_SPECS`).
  - **Built as:** `solve_job` reads `peak_memory_mb()` before and after
    `run_solver` and adds `baseline_memory_mb` and `peak_memory_mb` (one
    decimal, MiB) to the result's stats; a reading that is `None` leaves
    both out. Declared in `STAT_SPECS` with unit `MiB` and without `csv` and
    `chart` (MEM-6 turns them on). `StatsTable` puts the catalog's unit after
    a number. With `WIZSAT_SOLVER_PYTHON` set, `solve_job` reports neither:
    the solver is then not in the job process, so the job's peak would say
    nothing about it; MEM-3 measures inside the child. The numbers join the
    timings as values the golden tests (`tests/fixtures/solve_payloads.golden.json`,
    `frontend/src/api/wireSamples.ts`) set to 0.0.

- [x] **MEM-3. The solver runner reports memory per run** - Done 2026-11-23.
  - **Difficulty:** easy
  - **Not hard:** `sat_core/solver_process.py` is a hard trigger, but this
    adds two measurements to the child and two fields to the result line.
    The read loop, the threads and the kill paths stay as they are, and
    their tests pass unchanged. Touching those makes it hard.
  - **Blocked by:** MEM-1, RUNNER-2
  - **How:** the child measures its baseline after reading the clauses and its
    peak after the solver returns, and sends both with the result.
  - **Done when:** with the runner on, running the same small case twice in
    one benchmark gives similar peaks, including after a much larger case ran
    in between (the bug this design avoids).
  - **Built as:** `serve()` in `sat_core/solver_process.py` reads
    `peak_memory_mb()` once the request is parsed and again after
    `run_solver`, and adds `baseline_memory_mb` and `peak_memory_mb` to the
    result line's `stats`, so the protocol, its parser and the read loop are
    unchanged. A run the parent kills has no stats, so no memory. A solve job
    with the child now shows the child's numbers (MEM-2 reads none in the
    job process then); the two `StatSpec` labels became "Peak memory" and
    "Memory before the solver", since a child is one run, not a job.
    Measured (`ChildMemoryTests`): a small case, then 300,000 clauses, then
    the small case again; the second small peak is within 5 MiB of the
    first, and the large one over 20 MiB above. The same test passed on macOS
    in [F9](../../reviews/findings.md).
    Since INTERP-2 a job uses the child when its request names `pypy`;
    `solve_job` still decides from `WIZSAT_SOLVER_PYTHON`, which
    `choose_solver_python` sets or clears before the job runs.

- [x] **MEM-4. Benchmark option "Measure memory"** - Done 2026-12-01.
  - **Difficulty:** medium
  - **Built as:** request field `measure_memory` (a JSON boolean, off by
    default; anything else is a `ParamError`), parsed in `parse_request` into
    `BenchmarkPlan.measure_memory` and echoed in the plan summary. When it is
    true and `WIZSAT_SOLVER_PYTHON` is unset (not on PyPy),
    `solver_child_for_memory()` in `run_benchmark` (`sat_core/benchmark.py`)
    sets it to `sys.executable` for the length of the run and removes it
    afterwards, so `run_solver` sends every run to a child and the pool workers
    inherit it, whether a job or a script calls `run_benchmark`; no change in
    `solver_process.py`, `parallel.py` or `jobs.py`. An interpreter without a
    `sys.executable` (embedded) refuses with a `ParamError`. The job still
    records its own interpreter. `run_case` keeps `baseline_memory_mb` and `peak_memory_mb` in
    a row's stats only when the option is on, so on PyPy (always a child)
    off means no memory too. The builder has a **Measure memory** switch with
    the cost in its help text, the Plan panel says "Memory measured" when on,
    and the Setup tab has a **Measure memory** line. A solve job ignores the
    field.

- [x] **MEM-5. Solvers count their peak stored literals** - Done 2026-12-03.
  - **Difficulty:** hard (solver code; speed must not change)
  - **Built as:** stat `peak_stored_literals`, counted after each solver's
    normalisation (repeated literals and tautologies dropped, the same rule
    in all three), so every solver reports the same input count for the same
    formula. DPLL and WalkSAT/ProbSAT set it once after normalising. CDCL
    keeps a running count, raised in `add_clause()` for a learned clause and
    lowered in `reduce_learned()`, with its maximum reported; a deleted
    clause counts as gone at the clean-up, before propagation unhooks it. A
    run stopped before the formula is normalised has no value; one stopped
    while CDCL builds its input clauses reports the full input count. Declared in
    `STAT_SPECS` as "Stored literals" without `csv` and `chart` (MEM-6 turns
    them on); `learned_literals_peak` was left out, since the peak minus the
    input count gives it. Tests: `tests/test_stored_literals.py`.
    `scripts/solver_timings.py` before and after: the same conflicts on every
    case that finishes, and times within the run-to-run spread (Sudoku 25x25
    gave 44.8 s and 53.2 s on the unchanged code, 52.9 s after).

- [x] **MEM-6. Memory in the CSV, the table and the charts** - Done 2026-12-02.
  - **Difficulty:** medium
  - **Built as:** `peak_memory_mb` (`csv`, `chart`), `baseline_memory_mb`
    (`csv` only: it is the subtrahend of the peak, not a measure of its own)
    and `peak_stored_literals` (`csv`, `chart`) in `STAT_SPECS`; the CSV
    columns, the chart measures and the Runs table columns follow from the
    flags. Each CSV column is `export.STAT_COLUMNS`, in catalog order, after
    `best_unsatisfied`, so the two golden CSVs gained three columns. A measure
    with a unit shows it ("Peak memory (MiB)" in the selects and chart titles,
    "21.3 MiB" in cells and tooltips), and a row without a value shows "not
    measured" (`formatMetric` in `frontend/src/lib/stats.ts`), an empty CSV
    cell, never 0. Only a statistic with a unit (the memory numbers, taken
    outside the solver) says "not measured"; a count the solver does not have
    (a WalkSAT row has no conflicts) keeps "-". In the Runs table a missing
    value sorts last, whichever way. The run
    drawer's Statistics table lists only the numbers a run has, so a run
    without memory has no "Peak memory" line there.

- [x] **MEM-7. Documentation** - Done 2026-12-02.
  - **Difficulty:** easy
  - **Built as:** "Measuring memory" in `docs/guide/benchmarking.md` says what
    the numbers include, what the baseline is for, that stored literals are
    in every run, and the cost; a new "Memory" section in
    `docs/guide/performance.md` holds the measurements of this plan (the
    table of approaches, the per-run table of 2026-12-02, the MEM-5 timing
    check); the user guide's option text links to both.
    `docs/report/table-templates.md` (Table 8) is untouched: the report
    folder is edited only on request.

## Rules for results (thesis)

- Report peak memory with the interpreter and machine (run metadata). Compare
  memory only between runs on the same interpreter.
- The CPython baseline (about 17 MB with the solvers imported) is in every
  peak. For small instances it dominates, so either report "peak minus
  baseline" or state the baseline.
- For comparing algorithms, prefer peak stored literals; use peak memory for
  "what does this need on a real machine".

## Considered and rejected

- **`tracemalloc`:** 7x slower in the measurement above, so times measured
  in the same run become useless; it also misses non-Python memory.
- **`ru_maxrss` of the shared job process or of the parallel workers:** only
  ever grows, so rows after a big case are wrong (measured above).
- **A sampling thread:** misses short spikes and cannot see memory that
  Python's allocator keeps for reuse.
- **`psutil`:** convenient, but a new runtime dependency for what three short
  standard-library branches can do.
- **Always running every solve in a child (memory on by default):** about
  0.05 s per run is too much for large benchmarks of tiny cases. Opt-in keeps
  the default fast.
