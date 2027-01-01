"""
Compare WizSAT's solvers on a fixed set of formulas (docs/plans/solver-techniques.md).

    python scripts/compare_solvers.py --download    # fetch the SATLIB files of the set
    python scripts/compare_solvers.py --pilot       # how long the runs take, before the owner fixes the list
    python scripts/compare_solvers.py --option target_phases    # a pass mark run: one CDCL option on against off
    python scripts/compare_solvers.py --option target_phases --progress  # report from the rows done so far
    python scripts/compare_solvers.py --option target_phases --screen    # a fast filter by conflicts alone
    python scripts/compare_solvers.py --simplify dpll             # a pass mark run: each simplify setting against Off, for one solver
    python scripts/compare_solvers.py              # the full run: all rows on the main set, 120 s for each run, three times
    python scripts/compare_solvers.py --one-each   # the full run on one formula of each family: can the whole table be made?

The formulas are listed in scripts/comparison_set.py. The SATLIB files go into
output/comparison/satlib, which git ignores: no licence was found for them, so
the repository does not hold them.

The results go into output/comparison/full.jsonl, one JSON object per line. The
first line holds what the numbers depend on: the code, the machine, the
interpreters, the versions of the reference solvers that it runs, the limit and the default
settings of each solver. Each other line is one run, with the settings that it
changes, written as soon as it ends. After a stop, the same command continues
with the first run that is missing. When something in the first line changed, it
stops instead.

Each formula is solved on the CPython that starts this script and on PyPy, one
after the other. PyPy is found as in the app: WIZSAT_SOLVER_PYTHON, else pypy3
or pypy on PATH. Both run in the solver child, so their times and their peak
memory are measured in the same way. The "stats" of a row hold the memory in
MiB, or null when it is not known: a run that had to be ended at the limit
cannot report it. "elapsed" is the time of the solver, and "wall" is the time
of the whole run, with the start of the child and the building of the formula.

The reference solvers MiniSat 2.2 and CaDiCaL 1.9.5 are written in C++, and
PySAT makes them available to Python (ADR 0031). Each formula has three rows of
them: MiniSat, CaDiCaL as it is shipped, and CaDiCaL set up like our CDCL. Their
"interpreter" is "c++". Each run has a process of its own, which is ended at
the limit, so a TIMEOUT has no counts. "elapsed" begins with the list of clauses,
as for our solvers, so it also holds the time to hand them over to C++, which
"load_seconds" in the "stats" gives alone. The first memory reading holds Python,
this script, PySAT and the formula. PySAT has the core of MiniSat, without the
step of the minisat program that simplifies the formula first.

Each formula has two versions: the original, and the formula after CaDiCaL 1.9.5
simplified it (one round of its preprocessor), which PySAT also gives. The same
solvers run on both. A SAT answer on the second version is checked against the
original formula. The rows of that version have "version": "cadical" in "run".
Each row has "simplify_seconds", which is a part of no other time and is null on
the original, and "solved_by_simplifying". When simplifying alone solves the
formula, no solver starts, and "elapsed" of such a row is null.

The full run has two CDCL rows: "before", with the techniques that passed their mark switched off, and "after",
with the defaults. WalkSAT and ProbSAT run on the formulas with a solution. The three reference rows follow.

It does three whole passes, one after the other, so the first one already gives a whole table. A later pass does
only the runs that finished in the first one: not a timeout, not an ERROR, and not a formula that simplifying
solved. Local search gets the number of the pass as its seed. The rows of a later pass have "pass" in "run";
median_rows keeps one row for each run.

--one-each does the same on one formula of each family, into output/comparison/one-each.jsonl. It takes the first
formula with a solution, so that local search runs too, and else the first formula.

Ctrl+C also ends the solver. After a kill of the script, a reference solver can
run on for the limit and one minute more, because nothing can interrupt it. Wait
for that before you start the script again, or it disturbs the next times.

The pilot does the same for ten formulas of each family and for some of each
other size, with a limit of 10 minutes, and writes output/comparison/pilot.jsonl.
From these times it estimates the length of the full run and proposes sizes
and numbers of formulas (pilot_report). The report also goes into pilot.md
there: after an edit of the list, pilot.jsonl is refused like any other file.

A pass mark run (--option) decides whether a technique of CDCL stays ("Quality
targets" of the plan). It runs CDCL with the option off and on, one after the
other on the same shuffled formula: the first ten formulas of each family, in
two checks with other shuffles. It writes output/comparison/<option>.jsonl and
prints the verdict, which also goes into <option>.md there. CPython decides.
With --progress, it prints the report from the rows already in <option>.jsonl
without taking the lock, starting a solver or changing any file. A gain counts
only when both checks show it, so the run stops after the first CPython check
that leaves no family with it; --run-all runs the rest anyway.

A pass mark run of the simplify settings (--simplify, "Quality targets" of
docs/plans/preprocessor.md) does the same for one solver and five settings: Off,
Basic, and Basic with one or both of the other steps. Each copy of a formula runs
with all five, one after the other. CDCL takes the formulas of the other mark
runs, WalkSAT and ProbSAT those with a solution, and DPLL the small set. Two
sizes of N-Queens are added, in the original order and in four shuffles; they
are reported apart. It writes output/comparison/simplify-<solver>.jsonl and .md,
and --progress works here too. It has no early stop: the defaults need all runs.

A screen (--option and --screen) is a filter before a mark run, and no verdict.
It compares the option off and on by conflicts alone, which depend on neither
the interpreter nor the load: on PyPy, several runs at the same time, with the
solver in the worker process. It uses the formulas of a mark run with other
shuffles, stops a run after SCREEN_CONFLICT_LIMIT conflicts, prints a table and
writes no file.
"""

from __future__ import annotations

import argparse
import faulthandler
import functools
import hashlib
import http.client
import io
import json
import math
import multiprocessing
import os
import statistics
import subprocess
import sys
import tarfile
import threading
import time
import urllib.request
import zlib
from collections.abc import Callable, Iterable
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass, field, replace
from multiprocessing.connection import Connection
from pathlib import Path
from typing import Any, BinaryIO

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from problems import build_problem  # noqa: E402
from sat_core import solver_registry  # noqa: E402
from sat_core.dimacs import canonical_dimacs, parse_dimacs_text  # noqa: E402
from sat_core.environment import INTERPRETER_TIMEOUT_SECONDS, find_pypy, run_environment  # noqa: E402
from sat_core.memory import peak_memory_mb  # noqa: E402
from sat_core.models import STATUS_ERROR, STATUS_SAT, STATUS_TIMEOUT, STATUS_UNKNOWN, STATUS_UNSAT, SolveResult  # noqa: E402
from sat_core.seeds import rng_for  # noqa: E402
from sat_core.solver_process import START_UP_SECONDS  # noqa: E402
from sat_core.solver_registry import INTERPRETERS, SIMPLIFY_VALUES_FIELD, SOLVER_PYTHON_ENV, all_solvers, get_solver, run_solver, simplify_switches  # noqa: E402
from sat_core.verify import check_assignment  # noqa: E402
from sat_web.data_lock import DataFolderBusy, holding  # noqa: E402
from solvers.cdcl import cdcl  # noqa: E402
from scripts.comparison_set import LIMIT_SECONDS, MAIN_SET, OTHER_SIZES, QUEENS_SET, SHUFFLES, SMALL_SET, Encoded, Entry, Satlib  # noqa: E402

SATLIB_URL = "https://www.cs.ubc.ca/~hoos/SATLIB/Benchmarks/SAT/"
RESULTS_FOLDER = ROOT / "output" / "comparison"
SATLIB_FOLDER = RESULTS_FOLDER / "satlib"

PILOT_LIMIT_SECONDS = 600.0
ESTIMATE_LIMITS = (30, 60, 120)
# The full run, as docs/plans/solver-techniques.md describes it.
FORMULA_VERSIONS = 3  # the original, simplified by CaDiCaL, simplified by WizSAT
PASSES = 3
LEAST_FORMULAS, MOST_FORMULAS = 10, 50
TRIVIAL_SECONDS = 0.1  # a family solved faster than this gets another size: such a time says little

# The pass mark run: the first formulas of each family, and the shuffles of each formula in one check.
MARK_FORMULAS = 10
MARK_SHUFFLES = {"Logistics planning": 15, "Sudoku 25x25, 40% givens": 2}
USUAL_MARK_SHUFFLES = 6
CHECKS = 2  # a gain counts, and a family is clearly worse, only when each check shows it
TIME_PER_CONFLICT_LIMIT = 0.05

# The pass mark run of the simplify settings.
SIMPLIFY_SETTINGS = ("basic", "probing", "elimination", "all")  # each is compared with "off"
CLEARLY_SLOWER = 0.05
CLEARLY_SLOWER_SECONDS = 0.1  # and by this much per run on average: a win on a hard formula is worth some milliseconds on an easy one (owner, 2027-01-01)
QUEENS_ORDERS = range(5)  # shuffle seeds; 0 is the original order

SCREEN_SEED = 9000  # the first shuffle seed of a screen: no check of a mark run reaches it
SCREEN_CONFLICT_LIMIT = 300_000
SCREEN_WORKERS = 4

# The reference solvers, as PySAT names them, and their versions, which PySAT does not tell.
REFERENCE_SOLVERS = {"minisat22": "2.2", "cadical195": "1.9.5"}
CPP = "c++"  # the "interpreter" of a reference run
ORIGINAL, CADICAL = "original", "cadical"  # the versions of a formula: as listed, and after CaDiCaL simplified it

_system = os.name  # a name of its own, so a test can try both ways to start PyPy
# Student's t for a 95% interval with 1 to 4 degrees of freedom; the series in _t95 is too narrow there.
SMALL_T95 = (12.706, 4.303, 3.182, 2.776)


@dataclass(frozen=True)
class Rule:
    """When a technique passes its mark ("Quality targets" of the plan)."""

    measure: str  # "conflicts" or "time": what the gain is measured in
    gain: float  # how much less of it a family must show, such as 0.2
    family: str | None = None  # the one family that must show it; None: any family
    whole_interval: bool = True  # the whole interval must be below zero too
    limits_time_per_conflict: bool = True


MARK_RULES = {
    "target_phases": Rule("conflicts", 0.2, family="Random 3-SAT, 200 variables", whole_interval=False),
    "bump_reasons": Rule("conflicts", 0.2),
    "minimise_learned": Rule("time", 0.1, limits_time_per_conflict=False),
}
SIMPLIFY_RULE = Rule("time", 0.1, limits_time_per_conflict=False)


class FormulaError(Exception):
    """A formula of the comparison set is missing or is not the listed one; the message names it."""


class ComparisonError(Exception):
    """The results cannot be trusted, or are not complete; the message says why."""


@dataclass(frozen=True)
class Run:
    """One solver on one shuffled copy of a formula."""

    entry: Entry
    shuffle_seed: int
    solver: str
    options: dict[str, Any] = field(default_factory=dict)
    interpreter: str = "python"  # one of INTERPRETERS, as in the app: "python" is the CPython that starts this script; or CPP
    version: str = ORIGINAL  # or CADICAL
    repeat: int = 1  # the pass of the full run, up to PASSES

    @property
    def identity(self) -> dict[str, Any]:
        """What tells this run from the others in a result file."""

        identity = {"formula": self.entry.name, "shuffle_seed": self.shuffle_seed, "solver": self.solver, "options": self.options, "interpreter": self.interpreter}
        # Only another version and a later pass are named, so that --progress still finds the rows of an older result file.
        if self.version != ORIGINAL:
            identity["version"] = self.version
        if self.repeat > 1:
            identity["pass"] = self.repeat
        return identity


def cadical_like_cdcl() -> dict[str, int]:
    """
    The settings of CaDiCaL 1.9.5 that make it search like our CDCL with its defaults: the same restarts, and no
    technique that CDCL does not have and a setting can switch off. A technique that is on by default in CDCL
    is on here too.

    The names are those of CaDiCaL's src/options.hpp. PySAT ignores a wrong one without an error, so a test
    checks that each setting changes the search.
    What CaDiCaL has in common with CDCL by default: the first value is true, and the scores fade by 0.95.
    What stays different is the clean-up of the learned clauses. Each wait is 300 conflicts longer than the one before,
    as in CDCL, but the first is 300 and not 2000: "reduceint" sets both numbers. And no setting stops CaDiCaL from
    computing the glue of a clause again when it uses it, or from sparing the clauses used since the last clean-up.
    """

    defaults = next(spec.default_options() for spec in all_solvers() if spec.key == "cdcl")
    return {
        "stabilizeonly": 1,  # the mode with VSIDS and Luby restarts, never the other one
        "reluctant": defaults["restart_interval"],  # the unit of the Luby restarts
        "restartreusetrail": 0,
        "reducetarget": 50,  # a clean-up deletes half of the weak learned clauses, and keeps the glue clauses
        "reducetier2glue": 2,
        "target": int(defaults["target_phases"]),
        "minimize": int(defaults["minimise_learned"]),
        "bumpreason": int(defaults["bump_reasons"]),
        "rephase": 0,  # also the short local search that is a part of it
        "shrink": 0,
        "chrono": 0,
        "otfs": 0,
        "eagersubsume": 0,
        "inprocessing": 0,  # all steps that simplify the formula during the search
        "lucky": 0,
    }


def reference_runs(entry: Entry, shuffle_seed: int) -> list[Run]:
    """MiniSat, CaDiCaL as it is shipped, and CaDiCaL set up like CDCL."""

    settings: list[tuple[str, dict[str, Any]]] = [("minisat22", {}), ("cadical195", {}), ("cadical195", cadical_like_cdcl())]
    return [Run(entry, shuffle_seed, solver, options, CPP) for solver, options in settings]


@dataclass(frozen=True)
class Simplified:
    """A formula after CaDiCaL simplified it."""

    clauses: list[list[int]]
    status: str | None  # SAT or UNSAT when simplifying alone solved the formula
    seconds: float
    restore: Callable[[dict[int, bool]], dict[int, bool]]  # a model of `clauses` to one of the original formula


def simplify(clauses: list[list[int]]) -> Simplified:
    """One round of the preprocessor of CaDiCaL 1.9.5, the version of the reference rows."""

    from pysat.process import Processor

    # CaDiCaL depends on the order of the clauses. So the CNF hash alone decides the result, as for a shuffled copy.
    clauses = parse_dimacs_text(canonical_dimacs(clauses))
    started = time.perf_counter()
    # shortcut: in this process, with no limit, so a crash here ends the script; move it to a process of its own
    # when a formula outside the fixed list needs it (the restore of a model then has to happen there too).
    processor = Processor(bootstrap_with=clauses, engine="cd195")
    try:
        formula = processor.process()
    except Exception as error:  # PySAT raises an error of its own for Ctrl+C, and not KeyboardInterrupt
        if "keyboard interrupt" in str(error):
            raise KeyboardInterrupt from None
        raise
    seconds = time.perf_counter() - started

    def restore(solution: dict[int, bool]) -> dict[int, bool]:
        model = processor.restore([variable if value else -variable for variable, value in solution.items()])
        return {abs(lit): lit > 0 for lit in model}

    status = STATUS_UNSAT if not processor.status else None if formula.clauses else STATUS_SAT
    return Simplified(formula.clauses, status, seconds, restore)


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def cnf_sha256(clauses: list[list[int]]) -> str:
    """The CNF hash (ADR 0009)."""

    return _sha256(canonical_dimacs(clauses))


def _checked(entry: Entry, name: str, clauses: list[list[int]]) -> list[list[int]]:
    found = cnf_sha256(clauses)
    if found != entry.cnf_sha256:
        raise FormulaError(f"{name} is not the formula of the list: its CNF hash is {found}, the list has {entry.cnf_sha256 or 'none'}")
    return clauses


def _parsed(entry: Entry, name: str, data: bytes) -> list[list[int]]:
    try:
        clauses = parse_dimacs_text(data.decode("ascii"))
    except ValueError as error:  # not ASCII, or not DIMACS
        raise FormulaError(f"{name} is not the formula of the list: {error}") from None
    return _checked(entry, name, clauses)


def load_formula(entry: Entry, folder: Path = SATLIB_FOLDER) -> list[list[int]]:
    """The clauses of an entry, checked against its CNF hash."""

    if isinstance(entry.source, Encoded):
        return _checked(entry, entry.name, build_problem(entry.source.problem, entry.source.params).clauses)
    path = folder / entry.source.file
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        raise FormulaError(f"{path} is missing: run python scripts/compare_solvers.py --download") from None
    return _parsed(entry, str(path), data)


def _is_ready(entry: Entry, folder: Path) -> bool:
    try:
        load_formula(entry, folder)
    except FormulaError:
        return False
    return True


def download(entries: Iterable[Entry], folder: Path) -> None:
    """Fetch the SATLIB files of `entries` that `folder` does not hold yet. Stops at the first one that is not the listed file."""

    archives: dict[str, dict[str, Entry]] = {}
    for entry in entries:
        if isinstance(entry.source, Satlib) and not _is_ready(entry, folder):
            archives.setdefault(entry.source.archive, {})[entry.source.file] = entry
    folder.mkdir(parents=True, exist_ok=True)
    for archive, wanted in archives.items():
        url = SATLIB_URL + archive
        print(f"Downloading {url}", flush=True)
        try:
            with urllib.request.urlopen(url, timeout=60) as reply:
                data = reply.read()
            with tarfile.open(fileobj=io.BytesIO(data)) as tar:
                # Only the listed names are read, by their last part, so the archive never chooses a path on this machine.
                files = {name: tar.extractfile(member).read() for member in tar if member.isfile() and (name := Path(member.name).name) in wanted}
        except (OSError, http.client.HTTPException, tarfile.TarError, EOFError, zlib.error) as error:
            raise FormulaError(f"cannot download {url} (for {', '.join(wanted)}): {error}") from None
        for name, entry in wanted.items():
            if name not in files:
                raise FormulaError(f"{name} is not in {url} any more")
            _parsed(entry, f"{name} from {url}", files[name])
            (folder / name).write_bytes(files[name])


def shuffled(clauses: list[list[int]], seed: int) -> tuple[list[list[int]], dict[int, int]]:
    """
    A copy of a formula with its variables renamed and its clauses reordered, and the new name of each variable.

    The new names are 1 to n, and the signs stay: CDCL tries "true" first because that suits our encoders, and
    changed signs would hide it. The CNF hash and the seed alone decide the copy, except for seed 0. So an encoder that only
    changes its order keeps its copies, and two formulas do not share a renaming that happens to suit a solver.
    Seed 0 gives the formula itself, in the order of the encoder.
    """

    if seed == 0:
        return clauses, {abs(lit): abs(lit) for clause in clauses for lit in clause}
    text = canonical_dimacs(clauses)
    rng = rng_for("shuffle", _sha256(text), seed)
    clauses = parse_dimacs_text(text)
    variables = sorted({abs(lit) for clause in clauses for lit in clause})
    names = list(range(1, len(variables) + 1))
    rng.shuffle(names)
    renamed = dict(zip(variables, names))
    copy = [[renamed[lit] if lit > 0 else -renamed[-lit] for lit in clause] for clause in clauses]
    rng.shuffle(copy)
    return copy, renamed


def code_sha256() -> str:
    """A hash of all the code that can change the numbers. The commit alone does not show an edit that is not committed."""

    digest = hashlib.sha256()
    # The encoders too: the CNF hash of a formula does not see its order, which seed 0 keeps.
    files = [*(ROOT / "solvers").rglob("*.py"), *(ROOT / "problems").rglob("*.py"), *(ROOT / "sat_core").rglob("*.py"), *(ROOT / "scripts").glob("compar*.py")]
    for path in sorted(files):
        content = path.read_bytes()
        digest.update(f"{path.relative_to(ROOT).as_posix()} {len(content)}\n".encode())
        digest.update(content)
    return digest.hexdigest()


def _pypy_version(path: str) -> str:
    """All of PyPy's sys.version. find_pypy() gives the Python version alone, and PyPy releases with other speeds can share that."""

    command = [path, "-c", "import sys; print(' '.join(sys.version.split()))"]
    return subprocess.run(command, capture_output=True, text=True, check=True, timeout=INTERPRETER_TIMEOUT_SECONDS).stdout.strip()


def _reference_versions() -> dict[str, str]:
    try:
        import pysat.solvers  # also loads the C++ part, so a broken one stops the script here and not in each run
    except ImportError as error:
        raise ComparisonError(f"python-sat holds the reference solvers and cannot be loaded ({error}): run python -m pip install -r requirements-dev.txt") from None
    return {**REFERENCE_SOLVERS, "python-sat": pysat.__version__}


def _header(limit: float, pypy_version: str, with_reference: bool) -> dict[str, Any]:
    # run_environment names this interpreter, which also runs the solvers of the "python" runs.
    return {
        **run_environment(),
        "pypy_version": pypy_version,
        "code_sha256": code_sha256(),
        "solver_defaults": {spec.key: spec.default_options() for spec in all_solvers()},
        "reference_solvers": _reference_versions() if with_reference else {},
        "limit_seconds": limit,
    }


def _check_header(path: Path, old: dict[str, Any], new: dict[str, Any]) -> None:
    changed = [name for name in {**old, **new} if old.get(name) != new.get(name)]
    # A commit that leaves the code of the hash alone, such as a change of a guide, changes no number.
    if set(changed) <= {"git_commit", "git_dirty"}:
        return
    differences = "".join(f"\n  {name}: {old.get(name)} in the file, {new.get(name)} now" for name in changed)
    raise ComparisonError(f"{path} cannot go on, because its numbers would not be comparable:{differences}\nTo start again, rename or delete the file.")


def _parsed_line(path: Path, number: int, line: bytes) -> dict[str, Any]:
    try:
        parsed = json.loads(line)
    except ValueError:
        raise ComparisonError(f"line {number} of {path} is broken. To start again, rename or delete the file.") from None
    if not isinstance(parsed, dict):
        raise ComparisonError(f"line {number} of {path} is broken. To start again, rename or delete the file.")
    return parsed


def _read_lines(path: Path, data: bytes) -> tuple[bytes, list[dict[str, Any]]]:
    whole = data[: data.rfind(b"\n") + 1]  # without a last line that was cut off while it was written
    lines = [_parsed_line(path, number, line) for number, line in enumerate(whole.splitlines(), 1)]
    for number, row in enumerate(lines[1:], 2):
        if not isinstance(row.get("run"), dict):
            raise ComparisonError(f"line {number} of {path} is broken. To start again, rename or delete the file.")
    return whole, lines


def _append(file: BinaryIO, line: dict[str, Any]) -> None:
    file.write(json.dumps(line).encode("ascii") + b"\n")
    file.flush()
    os.fsync(file.fileno())  # the row must also survive a computer that stops


def _key(identity: dict[str, Any]) -> str:
    return json.dumps(identity, sort_keys=True)


def _same_run(identity: dict[str, Any]) -> str:
    """What the passes of one run share: all but the pass, and the seed that a local search gets from it."""

    options = {name: value for name, value in identity["options"].items() if name != "random_seed"}
    return _key({**identity, "options": options, "pass": None})


def _measured_again(row: dict[str, Any], limit: float) -> bool:
    """A later pass repeats a run that finished. Where simplifying solved the formula, there is no time to repeat."""

    return not row.get("solved_by_simplifying") and _finished(row, limit)


def _wrong(run: Run, result: SolveResult, clauses: list[list[int]], renamed: dict[int, int], simplified: Simplified | None = None) -> str | None:
    """Why the answer of a run on the shuffled copy is wrong for `clauses`, the original formula; None when it is not."""

    if result.status in (STATUS_SAT, STATUS_UNSAT) and result.status != run.entry.status:
        return f"the answer is {result.status}, but the known status is {run.entry.status}"
    if result.status == STATUS_SAT:
        names = result.solution
        # A variable without a value stays out, as check_assignment expects.
        solution = None if names is None else {old: names[new] for old, new in renamed.items() if new in names}
        if simplified is not None and solution is not None:
            # Rebuilding the removed variables can flip a value, and so repair a model that the solver got wrong.
            if not check_assignment(simplified.clauses, solution):
                return "the answer SAT does not satisfy the simplified formula"
            solution = simplified.restore(solution)
        if not check_assignment(clauses, solution):
            return "the answer SAT does not satisfy the original formula"
    return None


def _reference_child(connection: Connection, solver: str, options: dict[str, int], give_up_after: float) -> None:
    """
    The process of one reference run. Gets the clauses, sends None when the solving starts, then the fields of its SolveResult.

    The process ends itself after `give_up_after` seconds, for when the script was killed and nobody else ends it.
    Only faulthandler can do that: CaDiCaL holds Python's lock (the GIL) while it solves, so no Python thread runs.
    """

    faulthandler.dump_traceback_later(give_up_after, exit=True)
    from pysat.solvers import Solver  # before the first reading of the memory, which must not count PySAT as the solver's

    clauses = connection.recv()
    baseline = peak_memory_mb()
    connection.send(None)
    started = time.perf_counter()
    try:
        with Solver(name=solver) as instance:
            if options:
                instance.configure(options)  # CaDiCaL takes settings only before the first clause
            instance.append_formula(clauses)
            loaded = time.perf_counter() - started
            satisfiable = instance.solve()
            elapsed = time.perf_counter() - started
            peak = peak_memory_mb()
            model = instance.get_model() if satisfiable else None
            connection.send({
                "status": STATUS_SAT if satisfiable else STATUS_UNSAT,
                "elapsed": elapsed,
                "solution": None if model is None else {abs(lit): lit > 0 for lit in model},
                "stats": {**instance.accum_stats(), "load_seconds": loaded, "baseline_memory_mb": baseline, "peak_memory_mb": peak},
            })
    except Exception as error:  # noqa: BLE001 - one ERROR row, MemoryError included
        connection.send({"status": STATUS_ERROR, "elapsed": time.perf_counter() - started, "error": f"{type(error).__name__}: {error}"})


def _run_reference(clauses: list[list[int]], solver: str, options: dict[str, int], limit: float) -> SolveResult:
    """
    Solve `clauses` with a reference solver in a process of its own, which is ended at the limit: PySAT cannot interrupt CaDiCaL.

    The limit counts from the start of the solving, as in the solver child.
    """

    context = multiprocessing.get_context("spawn")  # a fork would begin with the memory of this process
    connection, other_end = context.Pipe()
    child = context.Process(target=_reference_child, args=(other_end, solver, options, START_UP_SECONDS + limit), daemon=True)
    child.start()
    other_end.close()  # only the child holds it now, so its death ends send() and recv()
    try:
        connection.send(clauses)  # not as an argument of the process: a death while it reads them would stop start(), and the script
        connection.recv()
        started = time.perf_counter()
        if connection.poll(limit):
            fields = connection.recv()
        else:
            fields = {"status": STATUS_TIMEOUT, "elapsed": time.perf_counter() - started}
    except (EOFError, OSError):  # the child died; which one it is depends on the moment and on the system
        child.join()
        fields = {"status": STATUS_ERROR, "elapsed": 0.0, "error": f"The process of {solver} ended without a result (exit code {child.exitcode})."}
    finally:
        child.kill()
        child.join()
        connection.close()
    return SolveResult(solver=solver, clauses=len(clauses), **{"solution": None, **fields})


def _run_own(run: Run, clauses: list[list[int]], limit: float, python: str) -> SolveResult:
    """Solve `clauses` with a solver of WizSAT in a child process of `python`."""

    setting = os.environ.get(SOLVER_PYTHON_ENV)  # the user's, which find_pypy() reads
    os.environ[SOLVER_PYTHON_ENV] = python  # also for CPython: a child reports its own memory, and its crash does not end the script
    try:
        return run_solver(clauses, run.solver, run.options, timeout=limit)
    finally:
        if setting is None:
            del os.environ[SOLVER_PYTHON_ENV]
        else:
            os.environ[SOLVER_PYTHON_ENV] = setting


def _run_row(run: Run, clauses: list[list[int]], limit: float, python: str, simplified: Simplified | None) -> dict[str, Any]:
    """
    Do one run in a child process of `python` and check its answer against `clauses`, the original formula.

    With `simplified`, the solver gets that formula. When simplifying solved it, no solver starts.
    """

    if simplified is not None and simplified.status is not None:
        renamed: dict[int, int] = {}
        result = SolveResult(solver=run.solver, status=simplified.status, elapsed=0.0, solution={}, clauses=0)
    else:
        copy, renamed = shuffled(clauses if simplified is None else simplified.clauses, run.shuffle_seed)
        result = _run_reference(copy, run.solver, run.options, limit) if run.interpreter == CPP else _run_own(run, copy, limit, python)
    stats = {"baseline_memory_mb": None, "peak_memory_mb": None, **result.stats}
    row = {"run": run.identity, "status": result.status, "elapsed": result.elapsed, "stats": stats, "error": result.error, "wrong": _wrong(run, result, clauses, renamed, simplified)}
    row["simplify_seconds"] = None if simplified is None else simplified.seconds
    row["solved_by_simplifying"] = simplified is not None and simplified.status is not None
    if row["solved_by_simplifying"]:
        row["elapsed"] = None  # nothing was solved after the simplifying, and an unknown time is empty, never zero
    return row


def _check_answer(row: dict[str, Any]) -> None:
    if row.get("wrong"):
        formula = row["run"].get("formula", "unknown")
        raise ComparisonError(f"Wrong answer on {formula}: {row['wrong']}. The run: {_key(row['run'])}")


def read_results(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Read the header and finished rows of a result file without taking the lock or changing anything."""

    try:
        data = path.read_bytes()
    except FileNotFoundError:
        raise ComparisonError(f"{path} does not exist yet.") from None
    _, lines = _read_lines(path, data)
    if not lines:
        return {}, []
    rows = lines[1:]
    for row in rows:
        _check_answer(row)
    return lines[0], rows


def compare(runs: list[Run], limit: float, path: Path, stop: Callable[[int, list[dict[str, Any]]], bool] | None = None) -> list[dict[str, Any]]:
    """
    Do the runs that the result file `path` does not hold yet, one at a time. Returns all rows of the file.

    ComparisonError at the first wrong answer: it is a bug, and it matters more than any time. The row of
    that run stays in the file, so the same command ends with the same error until the code is changed.
    A formula that cannot be loaded does not hold up the others: the error comes after the last run.
    `stop` gets the number of runs before the next one and the rows so far; when it says yes, the rest is left.
    """

    pypy = find_pypy()
    if pypy is None:
        raise ComparisonError(
            f"No PyPy with Python 3.10 or newer was found: {SOLVER_PYTHON_ENV} is '{os.environ.get(SOLVER_PYTHON_ENV, '')}'. "
            "Set it to the path of PyPy, or leave it empty to use the pypy3 or pypy on PATH."
        )
    header = _header(limit, _pypy_version(pypy["path"]), any(run.interpreter == CPP or run.version == CADICAL for run in runs))
    if header["python_implementation"] != "CPython":
        raise ComparisonError("Start this script with CPython: it runs each solver on the Python that starts it and on PyPy.")
    pythons = {"python": sys.executable, "pypy": pypy["path"], CPP: sys.executable}
    missing: dict[str, str] = {}  # the error of each formula that cannot be loaded
    path.parent.mkdir(parents=True, exist_ok=True)
    # The lock keeps a second copy of the script away: two solvers at the same time disturb each other's times.
    with holding(path.parent, ""), path.open("a+b") as file:
        file.seek(0)
        whole, lines = _read_lines(path, file.read())
        if lines:
            _check_header(path, lines[0], header)
        file.truncate(len(whole))
        if not lines:
            _append(file, header)
        rows = lines[1:]
        for row in rows:
            _check_answer(row)
        done = {_key(row["run"]) for row in rows}
        once = {_same_run(row["run"]) for row in rows if "pass" not in row["run"] and not _measured_again(row, limit)}  # no later pass
        last: tuple[str, Simplified] | None = None  # the formula that was simplified last, for its other runs
        for number, run in enumerate(runs, 1):
            if stop and stop(number - 1, rows):
                break
            if _key(run.identity) in done or run.entry.name in missing or (run.repeat > 1 and _same_run(run.identity) in once):
                continue
            started = time.perf_counter()
            try:
                clauses = load_formula(run.entry, SATLIB_FOLDER)
            except (FormulaError, OSError) as error:
                missing[run.entry.name] = str(error)
                print(f"[{number}/{len(runs)}] {run.entry.name} is left out: {error}", flush=True)
                continue
            loading = time.perf_counter() - started
            simplified = None
            if run.version == CADICAL:
                if last is None or last[0] != run.entry.name:
                    formula = simplify(clauses)
                    # A finished row keeps its time, so one formula has one time also after a stop.
                    times = (row["simplify_seconds"] for row in rows if row["run"]["formula"] == run.entry.name and "version" in row["run"])
                    last = (run.entry.name, replace(formula, seconds=next(times, formula.seconds)))
                simplified = last[1]
            started = time.perf_counter() - loading  # the time to simplify is not a part of "wall"
            row = _run_row(run, clauses, limit, pythons[run.interpreter], simplified)
            row["wall"] = time.perf_counter() - started
            # The solver child reads the code from the disk, so an edit during a long night would mix two versions.
            if code_sha256() != header["code_sha256"]:
                raise ComparisonError(f"The code changed during the run of {run.solver} on {run.entry.name}, so that run is not in {path}.")
            _append(file, row)
            rows.append(row)
            if run.repeat == 1 and not _measured_again(row, limit):
                once.add(_same_run(row["run"]))
            if run.interpreter == CPP:
                solver = f"{run.solver} like CDCL" if run.options else run.solver
            else:
                solver = " ".join([run.solver, *(f"{option}={value}" for option, value in run.options.items())])
            again = f" pass {run.repeat}" if run.repeat > 1 else ""
            name = run.entry.name if run.version == ORIGINAL else f"{run.entry.name} simplified"
            took = "by simplifying" if row["elapsed"] is None else f"{row['elapsed']:.2f} s"
            print(f"[{number}/{len(runs)}] {name} {solver} on {run.interpreter}{again} {row['status']} {took} {row['error'] or ''}".rstrip(), flush=True)
            _check_answer(row)
    errors = sum(row["status"] == STATUS_ERROR for row in rows)
    if errors:
        print(f"{errors} run{'s' if errors > 1 else ''} ended as ERROR. To do them again, delete their lines from {path}.")
    if missing:
        raise ComparisonError("Not all formulas could be run:\n" + "\n".join(missing.values()))
    return rows


def full_runs(copies: list[tuple[Entry, int]]) -> list[Run]:
    """The full run on these shuffled formulas: every row on both versions, one whole pass after the other."""

    defaults = get_solver("cdcl").default_options()
    before = {name: False for name in MARK_RULES if defaults[name]}  # the techniques that passed their mark
    cdcl_options = [before, {}] if before else [{}]
    runs = []
    for number in range(1, PASSES + 1):
        for entry, seed in copies:
            local = ("walksat", "probsat") if entry.status == STATUS_SAT else ()
            rows = [("cdcl", options) for options in cdcl_options] + [(solver, {"random_seed": number}) for solver in local]
            own = [Run(entry, seed, solver, options, name) for solver, options in rows for name in INTERPRETERS]
            runs += [replace(run, version=version, repeat=number) for version in (ORIGINAL, CADICAL) for run in (*own, *reference_runs(entry, seed))]
    return runs


def median_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    One row for each run of the full run: that of the pass with the median time, where a run without an answer is
    the slowest. With two passes, as after a stop, it is the faster one.
    """

    def time_to_answer(row: dict[str, Any]) -> tuple[bool, float]:
        # Without an answer after each one with an answer. elapsed is None only when simplifying solved the formula.
        return row["status"] not in (STATUS_SAT, STATUS_UNSAT), row["elapsed"] or 0.0

    passes: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        passes.setdefault(_same_run(row["run"]), []).append(row)
    return [sorted(same, key=time_to_answer)[(len(same) - 1) // 2] for same in passes.values()]


def _table_runs(entry: Entry, main: bool) -> list[Run]:
    """The runs of one formula in the main table, or in the table of DPLL."""

    solvers = ["cdcl"] if main else ["dpll", "cdcl"]
    if main and entry.status == STATUS_SAT:
        solvers += ["walksat", "probsat"]
    return [
        Run(entry, 1, solver, {"random_seed": 1} if solver in ("walksat", "probsat") else {}, interpreter)
        for solver in solvers
        for interpreter in INTERPRETERS
    ]


def _pilot_sizes(main: bool) -> dict[str, dict[str, tuple[Entry, ...]]]:
    """
    family -> size -> the formulas that the pilot runs. The size of the list comes first.

    Ten formulas of a family of the list, and not three: the first three can be much easier than the others.
    """

    families = MAIN_SET if main else SMALL_SET
    return {family: {family: entries[:LEAST_FORMULAS], **OTHER_SIZES.get(family, {})} for family, entries in families.items()}


def pilot_runs() -> list[Run]:
    runs = [run for main in (True, False) for sizes in _pilot_sizes(main).values() for entries in sizes.values() for entry in entries for run in _table_runs(entry, main)]
    return list({_key(run.identity): run for run in runs}.values())  # both sets hold Clique


def _finished(row: dict[str, Any], limit: float) -> bool:
    return row["status"] not in (STATUS_TIMEOUT, STATUS_ERROR) and row["elapsed"] <= limit


def _solved(row: dict[str, Any], limit: float) -> bool:
    """Finished with an answer: a local search that gave up (UNKNOWN) did not solve its formula."""

    return row["status"] != STATUS_UNKNOWN and _finished(row, limit)


def _seconds(row: dict[str, Any]) -> float:
    """The time of the solver. A solver process that died gives none, so there it is the time of the whole run."""

    return row["wall"] if row["status"] == STATUS_ERROR else row["elapsed"]


def pilot_report(rows: list[dict[str, Any]]) -> str:
    """The times of the pilot, the estimated length of the full run at each limit, and the proposed sizes and numbers."""

    by_run = {_key(row["run"]): row for row in rows}

    def rows_of(entries: tuple[Entry, ...], main: bool, solver: str = "") -> list[dict[str, Any]]:
        return [by_run[_key(run.identity)] for entry in entries for run in _table_runs(entry, main) if solver in ("", run.solver)]

    def hours(entries: tuple[Entry, ...], main: bool, limit: float, first_pass: bool) -> float:
        """One pass over LEAST_FORMULAS formulas of this size. Only the first pass does the runs that do not finish."""

        seconds = 0.0
        for row in rows_of(entries, main):
            if first_pass or _finished(row, limit):
                cost = min(_seconds(row), limit) + row["wall"] - _seconds(row)
                seconds += cost * (2 if main and row["run"]["solver"] == "cdcl" else 1)  # CDCL before and after the new options
        return seconds / len(entries) * LEAST_FORMULAS * FORMULA_VERSIONS / 3600

    def proposed_size(sizes: dict[str, tuple[Entry, ...]], main: bool, limit: float) -> str | None:
        """The first size that is not trivial on CPython and on which most runs finish."""

        for size, entries in sizes.items():
            found = rows_of(entries, main, "cdcl" if main else "dpll")
            seconds = statistics.median(_seconds(row) for row in found if row["run"]["interpreter"] == "python")
            if seconds >= TRIVIAL_SECONDS and 2 * sum(_finished(row, limit) for row in found) > len(found):
                return size
        return None

    pairs: dict[tuple[str, str], list[str]] = {}  # (formula, solver) -> CPython, PyPy
    for run in pilot_runs():
        row = by_run[_key(run.identity)]
        shown = f"{row['status']} {row['elapsed']:.2f} s" if _finished(row, math.inf) else row["status"]
        pairs.setdefault((run.entry.name, run.solver), []).append(shown)
    times = ["| Formula | Solver | CPython | PyPy |", "|---|---|---|---|"]
    times += [f"| {formula} | {solver} | {' | '.join(both)} |" for (formula, solver), both in pairs.items()]

    totals = ["| Limit | First pass | Each later pass | All passes |", "|---|---|---|---|"]
    lines: dict[tuple[bool, str], list[str]] = {}  # (main, size) -> its cell for each limit
    for limit in ESTIMATE_LIMITS:
        first = later = 0.0
        for main in (True, False):
            families = _pilot_sizes(main)
            fitting = {family: proposed_size(sizes, main, limit) for family, sizes in families.items()}
            take = {family: size or family for family, size in fitting.items()}  # without a fitting size, the one of the list
            slowest = max(hours(sizes[take[family]], main, limit, True) for family, sizes in families.items())
            for family, sizes in families.items():
                for size, entries in sizes.items():
                    ten = hours(entries, main, limit, True)
                    cell = f"{ten:.2f} h"
                    if size == take[family]:
                        number, text = LEAST_FORMULAS, str(LEAST_FORMULAS)
                        if main:  # as many as fit into the time of the slowest family
                            number = min(MOST_FORMULAS, max(LEAST_FORMULAS, int(slowest / ten * LEAST_FORMULAS)))
                            text = str(number)
                            files = len(MAIN_SET[family])
                            if files < LEAST_FORMULAS:
                                shuffles = max(math.ceil(LEAST_FORMULAS / files), number // files)
                                number, text = files * shuffles, f"{files} x {shuffles} shuffles"
                        cell += f", take {text}" + ("" if fitting[family] else " (no size fits)")
                        first += ten * number / LEAST_FORMULAS
                        later += hours(entries, main, limit, False) * number / LEAST_FORMULAS
                    lines.setdefault((main, size), []).append(cell)
        totals.append(f"| {limit} s | {first:.1f} h | {later:.1f} h | {first + (PASSES - 1) * later:.1f} h |")

    def table(main: bool) -> list[str]:
        head = ["| Size | " + " | ".join(f"{limit} s" for limit in ESTIMATE_LIMITS) + " |", "|---" * (len(ESTIMATE_LIMITS) + 1) + "|"]
        return head + [f"| {size} | {' | '.join(cells)} |" for (is_main, size), cells in lines.items() if is_main == main]

    return "\n".join(
        [
            f"Times of the pilot (limit {PILOT_LIMIT_SECONDS:.0f} s):",
            "",
            *times,
            "",
            f"Main set: the hours of one pass over {LEAST_FORMULAS} formulas at each limit, and the proposed number where the size is proposed:",
            "",
            *table(True),
            "",
            "Small set, for DPLL:",
            "",
            *table(False),
            "",
            "The full run with the proposed sizes and numbers:",
            "",
            *totals,
            "",
            f"Counted: {FORMULA_VERSIONS} versions of each formula, all taken to be as slow as the original, and CDCL twice in the main set (before and after the new options).",
            "CDCL on Clique is counted in both sets, although one run can serve both.",
            "Not counted: MiniSat, CaDiCaL and the time to simplify. A timeout is not measured again in a later pass.",
            f"A size fits when most runs of CDCL (small set: DPLL) finish, and half of those on CPython need {TRIVIAL_SECONDS} s or more. A size that is not in the list was timed on three formulas only.",
        ]
    )


def mark_seeds(family: str) -> list[range]:
    """The shuffle seeds of each check of a pass mark run."""

    number = MARK_SHUFFLES.get(family, USUAL_MARK_SHUFFLES)
    return [range(check * number + 1, (check + 1) * number + 1) for check in range(CHECKS)]


def mark_runs(option: str) -> list[Run]:
    """The runs of a pass mark run. Off and on take turns on each copy, so a change of the machine meets both."""

    return [
        Run(entry, seed, "cdcl", {option: on}, interpreter)
        for interpreter in INTERPRETERS  # CPython first: it decides
        for check in range(CHECKS)
        for family, entries in MAIN_SET.items()
        for entry in entries[:MARK_FORMULAS]
        for seed in mark_seeds(family)[check]
        for on in (False, True)
    ]


Change = tuple[float, float, float]  # the change as a part (-0.2: 20% less), and the ends of its 95% interval


def _t95(freedom: int) -> float:
    if freedom <= len(SMALL_T95):
        return SMALL_T95[freedom - 1]
    z = 1.959964
    return z + (z**3 + z) / (4 * freedom) + (5 * z**5 + 16 * z**3 + 3 * z) / (96 * freedom**2)


def _change(ratios: list[float]) -> Change | None:
    """The geometric mean of the ratios on/off of the pairs, as a change. None without a pair."""

    if not ratios:
        return None
    logs = [math.log(ratio) for ratio in ratios]
    mean = statistics.fmean(logs)
    half = _t95(len(logs) - 1) * statistics.stdev(logs) / math.sqrt(len(logs)) if len(logs) > 1 else math.inf
    return math.expm1(mean), math.expm1(mean - half), math.expm1(mean + half)


def _shown(change: Change | None) -> str:
    return "-" if change is None else f"{change[0]:+.1%} [{change[1]:+.1%}, {change[2]:+.1%}]"


def _shown_pct(change: float | None) -> str:
    if change is None:
        return "-"
    if abs(change) < 1e-12:
        change = 0.0
    return f"{change:+.1%}"


def _timed_out(row: dict[str, Any], limit: float) -> bool:
    return row["status"] != STATUS_ERROR and not _finished(row, limit)


def _conflicts(row: dict[str, Any]) -> int:
    # A formula can be solved without any conflict, and the ratio needs a number. Local search and a run that
    # simplifying decided have no count.
    return (row["stats"].get("conflicts") or 0) + 1


def _weighted_change(parts: list[tuple[float, float]]) -> float | None:
    """Weighted geometric mean of (log ratio, weight) pairs, as a change."""

    total = sum(weight for _, weight in parts)
    if not total:
        return None
    return math.expm1(sum(log * weight for log, weight in parts) / total)


def _propagation_changes(both: list[tuple[dict[str, Any], dict[str, Any]]]) -> tuple[float | None, float | None]:
    """The change in propagations per conflict and in time per propagation, on against off."""

    with_props = [
        (off, on)
        for off, on in both
        if off["stats"].get("propagations") is not None and on["stats"].get("propagations") is not None
    ]
    if not with_props:
        return None, None
    off_seconds = sum(off["elapsed"] for off, _ in with_props)
    on_seconds = sum(on["elapsed"] for _, on in with_props)
    off_conflicts = sum(_conflicts(off) for off, _ in with_props)
    on_conflicts = sum(_conflicts(on) for _, on in with_props)
    off_props = sum(off["stats"]["propagations"] for off, _ in with_props)
    on_props = sum(on["stats"]["propagations"] for _, on in with_props)
    ppc = (on_props / on_conflicts) / (off_props / off_conflicts) - 1 if off_props > 0 else None
    tpp = (on_seconds / on_props) / (off_seconds / off_props) - 1 if off_props > 0 and on_props > 0 and off_seconds > 0 else None
    return ppc, tpp


def _par2(row: dict[str, Any], limit: float) -> float:
    return row["elapsed"] if _solved(row, limit) else 2 * limit


def _gain(rule: Rule, pairs: list[tuple[dict[str, Any], dict[str, Any]]], limit: float) -> tuple[list[str], dict[str, Change | None], Change | None]:
    """What shows the gain of `rule` in the pairs of one family and check, the changes, and the change in PAR-2."""

    finished = [(off, on) for off, on in pairs if _solved(off, limit) and _solved(on, limit)]
    changes = {
        "conflicts": _change([_conflicts(on) / _conflicts(off) for off, on in finished]),
        "time": _change([on["elapsed"] / off["elapsed"] for off, on in finished]),
    }
    par2 = None
    if len(finished) < len(pairs):
        par2 = _change([_par2(on, limit) / _par2(off, limit) for off, on in pairs])
    shown = []
    main_change = changes[rule.measure]
    if main_change is not None and main_change[0] <= -rule.gain and (main_change[2] < 0 or not rule.whole_interval):
        shown.append(rule.measure)
    if par2 is not None and par2[0] <= -rule.gain and par2[2] < 0:
        shown.append("PAR-2")
    return shown, changes, par2


def _lost_check(option: str, rows: list[dict[str, Any]], limit: float) -> int:
    """
    The first CPython check after which no family can show the gain in both checks; 0 while one still can.

    Only a check with all its rows counts.
    """

    rule = MARK_RULES[option]
    by_run = {_key(row["run"]): row for row in rows}
    runs = [run for run in mark_runs(option) if run.interpreter == "python"]
    size = len(runs) // CHECKS
    able = [rule.family] if rule.family else list(MAIN_SET)
    for check in range(CHECKS):
        part = runs[check * size : (check + 1) * size]
        if any(_key(run.identity) not in by_run for run in part):
            return 0
        found = {family: [by_run[_key(run.identity)] for run in part if run.entry in MAIN_SET.get(family, ())] for family in able}
        able = [family for family in able if _gain(rule, list(zip(found[family][::2], found[family][1::2])), limit)[0]]
        if not able:
            return check + 1
    return 0


def mark_report(option: str, rows: list[dict[str, Any]], limit: float) -> str:
    """The change of each family on each interpreter, and whether the technique passes its mark on CPython."""

    rule = MARK_RULES[option]
    by_run = {_key(row["run"]): row for row in rows}
    runs = mark_runs(option)
    present = [by_run[key] for run in runs if (key := _key(run.identity)) in by_run]
    missing = len(runs) - len(present)
    cpython_runs = [run for run in runs if run.interpreter == "python"]
    cpython_missing = sum(_key(run.identity) not in by_run for run in cpython_runs)
    completed_pairs = 0
    lines: list[str] = []
    reasons: list[str] = []  # why it fails
    gains: list[str] = []
    wanted = {name: f"{rule.gain:.0%} {word}" for name, word in (("conflicts", "fewer conflicts"), ("time", "less time"), ("PAR-2", "less PAR-2"))}
    for interpreter in INTERPRETERS:
        decides = interpreter == "python"
        lines += [
            "",
            "CPython (decides):" if decides else "PyPy (reported, decides nothing):",
            "",
            "| Family | Check | Pairs | Finished, off | Finished, on | Timeouts, off | Timeouts, on | Seconds, off | Seconds, on | Conflicts | Time | PAR-2 | Propagations/conflict | Time/propagation | Clearly worse |",
            "|" + "---|" * 15,
        ]
        per_conflict: list[tuple[float, float]] = []  # of each family: log of the change, and its weight
        per_ppc: list[tuple[float, float]] = []
        per_tpp: list[tuple[float, float]] = []
        total_pairs = 0
        total_seconds = [0.0, 0.0]
        total_timeouts = [0, 0]
        for family, entries in MAIN_SET.items():
            names = {entry.name for entry in entries}
            gained = worse = 0  # the number of checks that show it
            measures: list[str] = []  # what showed the gain, in the checks that did
            sums = [[0.0, 0], [0.0, 0]]  # off, on: seconds and conflicts of the pairs where both runs finished
            prop_sums = [[0.0, 0, 0], [0.0, 0, 0]]  # off, on: seconds, conflicts and propagations where both finished with propagations
            for check, seeds in enumerate(mark_seeds(family)):
                expected = [
                    run
                    for run in runs
                    if run.interpreter == interpreter and run.entry.name in names and run.shuffle_seed in seeds
                ]
                expected_pairs = list(zip(expected[::2], expected[1::2]))
                pairs = [
                    (off_row, on_row)
                    for off_run, on_run in expected_pairs
                    if (off_row := by_run.get(_key(off_run.identity))) is not None
                    and (on_row := by_run.get(_key(on_run.identity))) is not None
                ]
                total_pairs += len(pairs)
                completed_pairs += len(pairs)
                finished = [sum(_finished(pair[side], limit) for pair in pairs) for side in (0, 1)]
                timeouts = [sum(_timed_out(pair[side], limit) for pair in pairs) for side in (0, 1)]
                seconds = [sum(_seconds(pair[side]) for pair in pairs) for side in (0, 1)]
                for side in (0, 1):
                    total_seconds[side] += seconds[side]
                    total_timeouts[side] += timeouts[side]
                both = [(off, on) for off, on in pairs if _finished(off, limit) and _finished(on, limit)]
                shown, changes, par2 = _gain(rule, pairs, limit)
                ppc, tpp = _propagation_changes(both)
                for pair in both:
                    has_props = all(row["stats"].get("propagations") is not None for row in pair)
                    for side, row in enumerate(pair):
                        sums[side][0] += row["elapsed"]
                        sums[side][1] += _conflicts(row)
                        if has_props:
                            prop_sums[side][0] += row["elapsed"]
                            prop_sums[side][1] += _conflicts(row)
                            prop_sums[side][2] += row["stats"]["propagations"]

                gained += bool(shown)
                measures += shown
                conflicts = changes["conflicts"]
                # "More than 5% fewer runs finish": 5% of all runs of the check, so one lost run of 20 is not enough.
                clearly = (conflicts is not None and conflicts[1] > 0) or 20 * (finished[0] - finished[1]) > len(pairs)
                worse += clearly
                if pairs:
                    pair_cells = (
                        f"{finished[0]}/{len(pairs)} | {finished[1]}/{len(pairs)} | "
                        f"{timeouts[0]} | {timeouts[1]} | {seconds[0]:.1f} | {seconds[1]:.1f}"
                    )
                    worse_cell = "yes" if clearly else "no"
                else:
                    pair_cells = "- | - | - | - | - | -"
                    worse_cell = "-"
                lines.append(
                    f"| {family} | {check + 1} | {len(pairs)}/{len(expected_pairs)} | {pair_cells} | "
                    f"{_shown(conflicts)} | {_shown(changes['time'])} | {_shown(par2) if par2 else ''} | "
                    f"{_shown_pct(ppc)} | {_shown_pct(tpp)} | {worse_cell} |"
                )
            if decides and gained == CHECKS and rule.family in (None, family):
                gains.append(f"{family} shows at least {' and '.join(wanted[name] for name in wanted if name in measures)} in both checks")
            if decides and worse == CHECKS:
                reasons.append(f"{family} is clearly worse in both checks")
            if sums[0][1] and sums[0][0] > 0 and sums[1][0] > 0:
                (off_seconds, off_conflicts), (on_seconds, on_conflicts) = sums
                per_conflict.append((math.log(on_seconds / on_conflicts / (off_seconds / off_conflicts)), off_seconds))
            # Both logs need positive seconds and propagations; skipping both keeps them over the same families.
            if prop_sums[0][2] > 0 and prop_sums[1][2] > 0 and prop_sums[0][0] > 0 and prop_sums[1][0] > 0:
                (p_off_s, p_off_c, p_off_p), (p_on_s, p_on_c, p_on_p) = prop_sums
                per_ppc.append((math.log((p_on_p / p_on_c) / (p_off_p / p_off_c)), p_off_s))
                per_tpp.append((math.log((p_on_s / p_on_p) / (p_off_s / p_off_p)), p_off_s))
        time_per_conflict = _weighted_change(per_conflict)
        ppc_cost = _weighted_change(per_ppc)
        tpp_cost = _weighted_change(per_tpp)
        if total_pairs:
            total_delta = f" ({_shown_pct(total_seconds[1] / total_seconds[0] - 1)})" if total_seconds[0] > 0 else ""
            total_line = f"Total time: {total_seconds[0]:.1f} s off, {total_seconds[1]:.1f} s on{total_delta}; timeouts: {total_timeouts[0]} off, {total_timeouts[1]} on."
        else:
            total_line = "Total time: -."
        lines += [
            "",
            total_line,
            f"Time per conflict: {_shown_pct(time_per_conflict)} (each family's seconds by its conflicts, a longer family counts more).",
            f"Propagations per conflict: {_shown_pct(ppc_cost)}; time per propagation: {_shown_pct(tpp_cost)}.",
        ]
        if decides and rule.limits_time_per_conflict and time_per_conflict is not None and time_per_conflict > TIME_PER_CONFLICT_LIMIT:
            reasons.append(f"the time per conflict is {time_per_conflict:+.1%}, more than {TIME_PER_CONFLICT_LIMIT:.0%}")

    lost = _lost_check(option, rows, limit) if missing else 0
    if not gains:
        where = "in check 1, and a gain counts only in both checks" if lost == 1 else "in both checks"
        reasons.insert(0, f"{rule.family or 'no family'} {'does not show' if rule.family else 'shows'} at least {wanted[rule.measure]} {where}")
    if lost and cpython_missing:
        del reasons[1:]  # the other reasons would come from a check that is not done
    verdict = f"FAIL: {'; '.join(reasons)}." if reasons else f"PASS: {'; '.join(gains)}."
    head = [f"Pass mark run of {option}: CDCL with the option on against off, limit {limit:g} s.", ""]
    if lost:
        # "Decided", not "stopped": with --run-all the run goes on, and --progress prints this too.
        kept = "" if limit == LIMIT_SECONDS else f" --limit {limit:g}"
        head.append(f"The verdict is already decided after check {lost}; {len(present)}/{len(runs)} runs done. To run the rest: python scripts/compare_solvers.py --option {option} --run-all{kept}")
    elif missing:
        unpaired = len(present) - 2 * completed_pairs
        extra = f" ({unpaired} unpaired run{'s' if unpaired > 1 else ''}, not in the tables)" if unpaired else ""
        head.append(f"Not final: {len(present)}/{len(runs)} runs done, {missing} missing{extra}.")
    if cpython_missing and not lost:
        noun = "run is" if cpython_missing == 1 else "runs are"
        head.append(f"Verdict: not yet, {cpython_missing} of {len(cpython_runs)} CPython {noun} missing.")
    else:
        head.append(f"Verdict: {verdict}")
    errors = sum(row["status"] == STATUS_ERROR for row in present)
    if errors:
        head.append(f"{errors} run{'s' if errors > 1 else ''} ended as ERROR. Such a run counts as unfinished.")
    return "\n".join(head + lines)


def simplify_families(solver: str) -> dict[str, tuple[Entry, ...]]:
    """The families of the mark run of the simplify settings: the small set for DPLL, and only satisfiable formulas for local search."""

    complete = get_solver(solver).complete
    families = {
        family: tuple(entry for entry in entries if complete or entry.status == STATUS_SAT)[:MARK_FORMULAS]
        for family, entries in (SMALL_SET if solver == "dpll" else MAIN_SET).items()
    }
    return {family: entries for family, entries in families.items() if entries}


def _simplify_checks(solver: str) -> list[tuple[str, int, tuple[Entry, ...], range]]:
    """Family, check, formulas and shuffle seeds, in the order of the run. N-Queens comes last, as check 0."""

    families = simplify_families(solver)
    checks = [(family, check + 1, entries, mark_seeds(family)[check]) for check in range(CHECKS) for family, entries in families.items()]
    return checks + [(family, 0, entries, QUEENS_ORDERS) for family, entries in QUEENS_SET[solver].items()]


def _simplify_run(solver: str, entry: Entry, seed: int, setting: str, interpreter: str) -> Run:
    random_seed = {} if get_solver(solver).complete else {"random_seed": 1}
    return Run(entry, seed, solver, {**simplify_switches(setting), **random_seed}, interpreter)


def simplify_runs(solver: str) -> list[Run]:
    """The runs of a mark run of the simplify settings. The five settings take turns on each copy."""

    return [
        _simplify_run(solver, entry, seed, setting, interpreter)
        for interpreter in INTERPRETERS  # CPython first: it decides
        for _, _, entries, seeds in _simplify_checks(solver)
        for entry in entries
        for seed in seeds
        for setting in ("off", *SIMPLIFY_SETTINGS)
    ]


def simplify_report(solver: str, rows: list[dict[str, Any]], limit: float) -> str:
    """
    The change of each simplify setting against Off, and the defaults that the marks give the solver.

    A gain and a clearly slower family count only when both checks show them. N-Queens has one check and is no
    part of the marks: a setting that is clearly slower there needs the owner's yes to become a default.
    """

    title = get_solver(solver).title
    names = {choice.value: choice.label for choice in SIMPLIFY_VALUES_FIELD.choices}
    by_run = {_key(row["run"]): row for row in rows}
    runs = simplify_runs(solver)
    missing = sum(_key(run.identity) not in by_run for run in runs)
    cpython_missing = sum(run.interpreter == "python" and _key(run.identity) not in by_run for run in runs)
    lines: list[str] = []
    verdicts: list[str] = []
    default = ""

    def cell(seconds: float) -> str:
        return "-" if math.isnan(seconds) else f"{seconds:.2f}"

    def compared(before: str, after: str, interpreter: str) -> tuple[list[str], list[str], list[str], list[str], list[str]]:
        """
        The table of one setting against another; the families that gain and are clearly slower in both checks; the
        N-Queens that are clearly slower; and what the part alone would call slower, which does not count.
        """

        table = [
            "",
            f"{names[after]} against {names[before]}:",
            "",
            "| Family | Check | Pairs | Solved, before | Solved, after | Seconds, before | Seconds, after | Time | PAR-2 | Simplifying, s | Gain | Clearly slower |",
            "|" + "---|" * 12,
        ]
        gains: list[str] = []
        slower: list[str] = []
        slightly: list[str] = []
        for family, check, entries, seeds in _simplify_checks(solver):
            copies = [(entry, seed) for entry in entries for seed in seeds]
            found = [tuple(by_run.get(_key(_simplify_run(solver, *copy, setting, interpreter).identity)) for setting in (before, after)) for copy in copies]
            pairs = [(off, on) for off, on in found if off is not None and on is not None]
            solved = [sum(_solved(pair[side], limit) for pair in pairs) for side in (0, 1)]
            seconds = [sum(_seconds(pair[side]) for pair in pairs) for side in (0, 1)]
            shown, changes, par2 = _gain(SIMPLIFY_RULE, pairs, limit)
            change = changes["time"]
            extra = [on["elapsed"] - off["elapsed"] for off, on in pairs if _solved(off, limit) and _solved(on, limit)]
            by_part = change is not None and change[0] >= CLEARLY_SLOWER and change[1] > 0
            worse = (by_part and statistics.fmean(extra) >= CLEARLY_SLOWER_SECONDS) or 20 * (solved[0] - solved[1]) > len(pairs)
            if shown:
                gains.append(family)
            if worse:
                slower.append(family)
            if by_part:
                slightly.append(family)
            simplifying = sum(on["stats"].get("simplify_seconds") or 0 for _, on in pairs)
            table.append(
                f"| {family} | {check or ''} | {len(pairs)}/{len(copies)} | {solved[0]}/{len(pairs)} | {solved[1]}/{len(pairs)} | {seconds[0]:.1f} | {seconds[1]:.1f} | "
                f"{_shown(change)} | {_shown(par2) if par2 else ''} | {simplifying:.1f} | {'yes' if shown else 'no'} | {'yes' if worse else f'below {CLEARLY_SLOWER_SECONDS} s' if by_part else 'no'} |"
            )
        queens = QUEENS_SET[solver]
        both = [[family for family in dict.fromkeys(found) if found.count(family) == (1 if family in queens else CHECKS)] for found in (gains, slower, slightly)]
        return (
            table,
            [family for family in both[0] if family not in queens],
            [family for family in both[1] if family not in queens],
            [family for family in both[1] if family in queens],
            [family for family in both[2] if family not in both[1]],
        )

    for interpreter in INTERPRETERS:
        decides = interpreter == "python"
        lines += ["", f"# {'CPython (decides)' if decides else 'PyPy (reported, decides nothing)'}"]
        costs: dict[str, dict[str, float]] = {}  # setting -> the mean PAR-2 of each family, over the copies that ran with every setting
        for setting in ("off", *SIMPLIFY_SETTINGS):
            costs[setting] = {}
            for family, entries in simplify_families(solver).items():
                copies = [(entry, seed) for entry in entries for seeds in mark_seeds(family) for seed in seeds]
                turns = [{other: by_run.get(_key(_simplify_run(solver, *copy, other, interpreter).identity)) for other in ("off", *SIMPLIFY_SETTINGS)} for copy in copies]
                found = [_par2(turn[setting], limit) for turn in turns if all(turn.values())]
                costs[setting][family] = statistics.fmean(found) if found else math.nan
        # Each family counts the same, so the number of its shuffles cannot decide.
        overall = {setting: statistics.fmean(found.values()) for setting, found in costs.items()}
        lines += ["", "Mean PAR-2 in seconds:", "", f"| Family | {' | '.join(names[setting] for setting in costs)} |", "|" + "---|" * (len(costs) + 1)]
        lines += [f"| {family} | {' | '.join(cell(costs[setting][family]) for setting in costs)} |" for family in simplify_families(solver)]
        lines.append(f"| All families | {' | '.join(map(cell, overall.values()))} |")

        marks = {}
        for setting in SIMPLIFY_SETTINGS:
            table, *marks[setting] = compared("off", setting, interpreter)
            lines += table
        own_gains = {}
        for setting in ("probing", "elimination"):
            table, own_gains[setting], *_ = compared("basic", setting, interpreter)
            lines += table
        if not decides:
            continue
        for setting, (gains, slower, queens, slightly) in marks.items():
            text = f"gains on {', '.join(gains)}" if gains else "no gain"
            if slower:
                text += f"; clearly slower on {', '.join(slower)}"
            if queens:
                text += f"; clearly slower on {', '.join(queens)}, which is no part of the marks"
            if slightly:
                text += f"; slower by less than {CLEARLY_SLOWER_SECONDS} s per run in a check on {', '.join(slightly)}, which does not count"
            if setting in own_gains:
                own = own_gains[setting]
                text += f"; over Basic alone: {'gains on ' + ', '.join(own) if own else 'no gain'}"
            verdicts.append(f"- {names[setting]}: {text}.")
        # A setting that Off beats on average is no default either, whatever it gains on one family.
        passing = [setting for setting, (gains, slower, *_) in marks.items() if gains and not slower and overall[setting] < overall["off"]]
        best = min(passing or SIMPLIFY_SETTINGS, key=lambda setting: overall[setting])
        queens = marks[best][2]
        switches = {name: "on" if on else "off" for name, on in simplify_switches(best).items()}
        default = f"Simplify first {'on' if passing else 'off'}, with Probing {switches['simplify_probing']} and Elimination {switches['simplify_elimination']}"
        if passing and queens:
            default += f"; needs the owner's yes: clearly slower on {', '.join(queens)}"

    head = [f"Pass mark run of the simplify settings: {title}, limit {limit:g} s.", ""]
    if missing:
        head.append(f"Not final: {len(runs) - missing}/{len(runs)} runs done.")
    if cpython_missing:
        head.append(f"Default for {title}: not yet, {cpython_missing} CPython runs are missing.")
    else:
        head += [f"Default for {title}: {default}.", "", "A gain: at least 10% less time or PAR-2, with the whole interval below zero, in both checks:", "", *verdicts]
    errors = sum(row["status"] == STATUS_ERROR for row in rows)
    if errors:
        head.append(f"{errors} run{'s' if errors > 1 else ''} ended as ERROR. Such a run counts as unsolved.")
    return "\n".join(head + lines)


def screen_seeds(family: str) -> range:
    """The shuffle seeds of a screen. Sudoku gets as many as the others, because its conflicts vary the most."""

    return range(SCREEN_SEED, SCREEN_SEED + max(USUAL_MARK_SHUFFLES, MARK_SHUFFLES.get(family, 0)))


def screen_runs(option: str) -> list[Run]:
    return [
        Run(entry, seed, "cdcl", {option: on})
        for family, entries in MAIN_SET.items()
        for entry in entries[:MARK_FORMULAS]
        for seed in screen_seeds(family)
        for on in (False, True)
    ]


def _exit_with_parent() -> None:
    parent = multiprocessing.parent_process()
    if parent is not None:
        parent.join()
        os._exit(1)


def _screen_worker(conflict_limit: int) -> None:
    """Set up a worker process: the solver runs in it, and stops after `conflict_limit` conflicts."""

    os.environ.pop(SOLVER_PYTHON_ENV, None)
    # A screen that is killed must not leave workers behind: they hold the lock of the result folder.
    threading.Thread(target=_exit_with_parent, daemon=True).start()
    # No option of run_solver limits the conflicts, and only this worker process sees the change.
    solver_registry.cdcl = functools.partial(cdcl, max_conflicts=conflict_limit)


def _screen_row(task: tuple[Run, Path]) -> dict[str, Any]:
    run, folder = task
    clauses = load_formula(run.entry, folder)
    copy, renamed = shuffled(clauses, run.shuffle_seed)
    result = run_solver(copy, run.solver, run.options)
    return {"run": run.identity, "status": result.status, "stats": result.stats, "error": result.error, "wrong": _wrong(run, result, clauses, renamed)}


def screen(option: str, workers: int, conflict_limit: int = SCREEN_CONFLICT_LIMIT) -> str:
    """Do the runs of a screen, `workers` at a time, and return its report. ComparisonError at the first wrong answer."""

    runs = screen_runs(option)
    _check_files(runs)
    rows = []
    RESULTS_FOLDER.mkdir(parents=True, exist_ok=True)
    # The lock of a mark run: the workers would disturb its times.
    with holding(RESULTS_FOLDER, ""):
        # Not multiprocessing.Pool: it waits for ever for the run of a worker that died.
        pool = ProcessPoolExecutor(workers, initializer=_screen_worker, initargs=(conflict_limit,))
        try:
            # map keeps the order of the runs, so the number of workers cannot change the table.
            for number, row in enumerate(pool.map(_screen_row, [(run, SATLIB_FOLDER) for run in runs]), 1):
                _check_answer(row)
                rows.append(row)
                if row["status"] == STATUS_ERROR:  # a screen writes no file, so this is the only place that shows it
                    print(f"{row['run']['formula']}, shuffle {row['run']['shuffle_seed']}: {row['error']}", flush=True)
                if number % 100 == 0 or number == len(runs):
                    print(f"[{number}/{len(runs)}] runs done", flush=True)
        except BrokenProcessPool:
            raise ComparisonError("A worker process of the screen died, perhaps for lack of memory: try a smaller --workers.") from None
        finally:
            pool.shutdown(cancel_futures=True)
    return screen_report(option, rows, conflict_limit)


def screen_report(option: str, rows: list[dict[str, Any]], conflict_limit: int) -> str:
    """The change in conflicts of each family. It gives no verdict."""

    by_run = {_key(row["run"]): row for row in rows}
    lines = [
        f"Screen of {option}: CDCL with the option on against off, by conflicts alone; a run stops after {conflict_limit} conflicts.",
        f"It is a filter, not a verdict: it may only reject a clear failure. For anything close: python scripts/compare_solvers.py --option {option}",
    ]
    if MARK_RULES[option].measure == "time":
        lines.append(f"Conflicts cannot decide {option}: its mark is in time.")
    lines += ["", "| Family | Pairs | Cut off, off | Cut off, on | Conflicts |", "|---|---|---|---|---|"]
    for family, entries in MAIN_SET.items():
        names = {entry.name for entry in entries}
        found = [by_run[key] for run in screen_runs(option) if run.entry.name in names and (key := _key(run.identity)) in by_run]
        pairs = list(zip(found[::2], found[1::2]))
        both = [(off, on) for off, on in pairs if {off["status"], on["status"]} <= {STATUS_SAT, STATUS_UNSAT}]
        cut = [sum(pair[side]["status"] == STATUS_UNKNOWN for pair in pairs) for side in (0, 1)]
        change = _change([_conflicts(on) / _conflicts(off) for off, on in both])
        lines.append(f"| {family} | {len(both)} | {cut[0]} | {cut[1]} | {_shown(change)} |")
    if any(row["status"] == STATUS_UNKNOWN for row in rows):
        lines += ["", "A pair with a cut-off run is left out of the change of its family. Read the change beside the cut-off counts."]
    errors = sum(row["status"] == STATUS_ERROR for row in rows)
    if errors:
        lines += ["", f"{errors} run{'s' if errors > 1 else ''} ended as ERROR and {'are' if errors > 1 else 'is'} not in a pair."]
    return "\n".join(lines)


def _screen_on_pypy(option: str, workers: int) -> None:
    """Start the screen again on PyPy, which runs CDCL several times faster."""

    pypy = find_pypy()
    if pypy is None:
        raise ComparisonError(f"No PyPy with Python 3.10 or newer was found. Set {SOLVER_PYTHON_ENV} to its path.")
    command = [pypy["path"], __file__, "--option", option, "--screen", "--workers", str(workers)]
    if _system == "posix":
        os.execv(pypy["path"], command)  # one process: who stops the command stops the screen
    sys.exit(subprocess.run(command, check=False).returncode)


def _option_fields() -> set[str]:
    return next(set(spec.default_options()) for spec in all_solvers() if spec.key == "cdcl")


def _check_files(runs: list[Run]) -> None:
    """A missing or changed formula must show now, not after hours without a report."""

    for entry in {run.entry.name: run.entry for run in runs}.values():
        load_formula(entry, SATLIB_FOLDER)


def _header_limit(path: Path, header: dict[str, Any]) -> float:
    if "limit_seconds" not in header:
        return LIMIT_SECONDS
    raw = header["limit_seconds"]
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not 0 < raw < math.inf:
        raise ComparisonError(f"line 1 of {path} has a broken limit_seconds.")
    return float(raw)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Compare WizSAT's solvers on a fixed set of formulas.")
    parser.add_argument("--download", action="store_true", help="fetch the SATLIB files of the comparison set, and run nothing")
    parser.add_argument("--one-each", action="store_true", help="the full run on one formula of each family, into output/comparison/one-each.jsonl: can the whole table be made?")
    parser.add_argument("--pilot", action="store_true", help="time the formulas of the list and of the other sizes (limit 10 minutes), estimate the full run and propose the numbers of formulas")
    parser.add_argument("--option", choices=sorted(MARK_RULES), help="pass mark run: CDCL with this option on against off, and pass or fail (hours)")
    parser.add_argument("--simplify", choices=[spec.key for spec in all_solvers()], help="pass mark run: each simplify setting against Off for this solver, and the defaults that the marks give it (hours)")
    parser.add_argument("--progress", action="store_true", help="print the report from the rows done so far for --option or --simplify, without running any solver or taking the lock")
    parser.add_argument("--screen", action="store_true", help="a fast filter before a mark run of --option: the change in conflicts of each family on PyPy (minutes); no verdict and no file")
    parser.add_argument("--workers", type=int, help=f"runs of --screen at the same time (default {SCREEN_WORKERS})")
    parser.add_argument("--run-all", action="store_true", help="do all runs of the mark run of --option, also after a check that already decides FAIL")
    parser.add_argument("--limit", type=float, help=f"time limit of each run in seconds (default {LIMIT_SECONDS:.0f}, the choice of the owner)")
    args = parser.parse_args(argv)
    if args.one_each and (args.download or args.pilot or args.option or args.simplify):
        parser.error("--one-each takes only --limit")
    if args.pilot and (args.download or args.limit is not None):
        parser.error("--pilot has its own limit and runs alone")
    if args.option and (args.pilot or args.download):
        parser.error("--option runs alone")
    if args.simplify and (args.option or args.pilot or args.download):
        parser.error("--simplify runs alone")
    if args.progress and not (args.option or args.simplify):
        parser.error("--progress needs --option or --simplify")
    for flag, given in (("--screen", args.screen), ("--run-all", args.run_all)):
        if given and not args.option:
            parser.error(f"{flag} needs --option")
    if args.screen and (args.progress or args.run_all or args.limit is not None):
        parser.error("--screen takes only --option and --workers")
    if args.progress and args.run_all:
        parser.error("--progress runs nothing, so it does not take --run-all")
    if args.workers is not None and (not args.screen or args.workers < 1):
        parser.error("--workers is a positive number for --screen")
    if args.limit is not None and not 0 < args.limit < math.inf:
        parser.error("--limit must be a positive number")
    try:
        if args.download:
            others = [entries for sizes in OTHER_SIZES.values() for entries in sizes.values()]
            download((entry for family in (*MAIN_SET.values(), *SMALL_SET.values(), *others) for entry in family), SATLIB_FOLDER)
            print(f"All SATLIB files are in {SATLIB_FOLDER}")
        elif args.pilot:
            runs = pilot_runs()
            _check_files(runs)
            report = pilot_report(compare(runs, PILOT_LIMIT_SECONDS, RESULTS_FOLDER / "pilot.jsonl"))
            (RESULTS_FOLDER / "pilot.md").write_text(report + "\n", encoding="ascii")
            print("\n" + report)
        elif args.screen:
            if args.option not in _option_fields():
                sys.exit(f"CDCL has no option {args.option} yet, so there is nothing to compare.")
            workers = SCREEN_WORKERS if args.workers is None else args.workers
            if sys.implementation.name != "pypy":
                _screen_on_pypy(args.option, workers)
            print("\n" + screen(args.option, workers))
        elif args.simplify:
            path = RESULTS_FOLDER / f"simplify-{args.simplify}.jsonl"
            if args.progress:
                header, rows = read_results(path)
                print(simplify_report(args.simplify, rows, _header_limit(path, header) if args.limit is None else args.limit))
            else:
                limit = LIMIT_SECONDS if args.limit is None else args.limit
                runs = simplify_runs(args.simplify)
                _check_files(runs)
                report = simplify_report(args.simplify, compare(runs, limit, path), limit)
                path.with_suffix(".md").write_text(report + "\n", encoding="ascii")
                print("\n" + report)
        elif args.option:
            path = RESULTS_FOLDER / f"{args.option}.jsonl"
            if args.progress:
                header, rows = read_results(path)
                limit = _header_limit(path, header) if args.limit is None else args.limit
                print(mark_report(args.option, rows, limit))
            else:
                if args.option not in _option_fields():
                    sys.exit(f"CDCL has no option {args.option} yet, so there is nothing to compare.")
                limit = LIMIT_SECONDS if args.limit is None else args.limit
                runs = mark_runs(args.option)
                _check_files(runs)
                check_size = len(runs) // (len(INTERPRETERS) * CHECKS)  # the runs of one check on one interpreter

                def decided(done: int, rows: list[dict[str, Any]]) -> bool:
                    # Looked at only between two CPython checks, and before PyPy.
                    return done in [check_size * (check + 1) for check in range(CHECKS)] and _lost_check(args.option, rows, limit) > 0

                report = mark_report(args.option, compare(runs, limit, path, stop=None if args.run_all else decided), limit)
                (RESULTS_FOLDER / f"{args.option}.md").write_text(report + "\n", encoding="ascii")
                print("\n" + report)
        else:
            limit = LIMIT_SECONDS if args.limit is None else args.limit
            if args.one_each:
                path = RESULTS_FOLDER / "one-each.jsonl"
                copies = [(next((entry for entry in entries if entry.status == STATUS_SAT), entries[0]), 1) for entries in MAIN_SET.values()]
            else:
                path = RESULTS_FOLDER / "full.jsonl"
                copies = [(entry, seed) for family, entries in MAIN_SET.items() for entry in entries for seed in range(1, SHUFFLES.get(family, 1) + 1)]
            runs = full_runs(copies)
            compare(runs, limit, path)
            print(f"All runs are in {path}")
    except (FormulaError, ComparisonError, OSError) as error:  # OSError: a file or a folder cannot be read or written
        sys.exit(str(error))
    except DataFolderBusy:
        sys.exit("Another copy of this script is running, and two solvers at the same time disturb each other's times.")
    except KeyboardInterrupt:
        sys.exit("Stopped. A screen keeps nothing, so the same command starts again." if args.screen else "Stopped. The same command continues with what is missing.")


if __name__ == "__main__":
    main()
