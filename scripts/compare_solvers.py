"""
Compare WizSAT's solvers on a fixed set of formulas (docs/plans/solver-techniques.md).

    python scripts/compare_solvers.py --download    # fetch the SATLIB files of the set
    python scripts/compare_solvers.py --pilot       # how long the runs take, before the owner fixes the list
    python scripts/compare_solvers.py --option rephase    # a pass mark run: one CDCL option on against off
    python scripts/compare_solvers.py --option rephase --progress  # report from the rows done so far
    python scripts/compare_solvers.py              # run CDCL on the main set, 120 s for each run

The formulas are listed in scripts/comparison_set.py. The SATLIB files go into
output/comparison/satlib, which git ignores: no licence was found for them, so
the repository does not hold them.

The results go into output/comparison/full.jsonl, one JSON object per line. The
first line holds what the numbers depend on: the code, the machine, the
interpreters, the limit and the default settings of each solver. Each other
line is one run, with the settings that it changes, written as soon as it ends. After a stop, the same command continues with the first run that is
missing. When something in the first line changed, it stops instead.

Each formula is solved on the CPython that starts this script and on PyPy, one
after the other. PyPy is found as in the app: WIZSAT_SOLVER_PYTHON, else pypy3
or pypy on PATH. Both run in the solver child, so their times and their peak
memory are measured in the same way. The "stats" of a row hold the memory in
MiB, or null when it is not known: a run that had to be ended at the limit
cannot report it. "elapsed" is the time of the solver, and "wall" is the time
of the whole run, with the start of the child and the building of the formula.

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
without taking the lock, starting a solver or changing any file.
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import io
import json
import math
import os
import statistics
import subprocess
import sys
import tarfile
import time
import urllib.request
import zlib
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from problems import build_problem  # noqa: E402
from sat_core.dimacs import canonical_dimacs, parse_dimacs_text  # noqa: E402
from sat_core.environment import INTERPRETER_TIMEOUT_SECONDS, find_pypy, run_environment  # noqa: E402
from sat_core.models import STATUS_ERROR, STATUS_SAT, STATUS_TIMEOUT, STATUS_UNSAT  # noqa: E402
from sat_core.seeds import rng_for  # noqa: E402
from sat_core.solver_registry import INTERPRETERS, SOLVER_PYTHON_ENV, all_solvers, run_solver  # noqa: E402
from sat_core.verify import check_assignment  # noqa: E402
from sat_web.data_lock import DataFolderBusy, holding  # noqa: E402
from scripts.comparison_set import LIMIT_SECONDS, MAIN_SET, OTHER_SIZES, SHUFFLES, SMALL_SET, Encoded, Entry, Satlib  # noqa: E402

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
    "rephase": Rule("conflicts", 0.2),
    "bump_reasons": Rule("conflicts", 0.2),
    "minimise_learned": Rule("time", 0.1, limits_time_per_conflict=False),
}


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
    interpreter: str = "python"  # one of INTERPRETERS, as in the app: "python" is the CPython that starts this script

    @property
    def identity(self) -> dict[str, Any]:
        """What tells this run from the others in a result file."""

        return {"formula": self.entry.name, "shuffle_seed": self.shuffle_seed, "solver": self.solver, "options": self.options, "interpreter": self.interpreter}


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
    changed signs would hide it. The CNF hash and the seed alone decide the copy. So an encoder that only
    changes its order keeps its copies, and two formulas do not share a renaming that happens to suit a solver.
    """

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
    files = [*(ROOT / "solvers").rglob("*.py"), *(ROOT / "sat_core").rglob("*.py"), *(ROOT / "scripts").glob("compar*.py")]
    for path in sorted(files):
        content = path.read_bytes()
        digest.update(f"{path.relative_to(ROOT).as_posix()} {len(content)}\n".encode())
        digest.update(content)
    return digest.hexdigest()


def _pypy_version(path: str) -> str:
    """All of PyPy's sys.version. find_pypy() gives the Python version alone, and PyPy releases with other speeds can share that."""

    command = [path, "-c", "import sys; print(' '.join(sys.version.split()))"]
    return subprocess.run(command, capture_output=True, text=True, check=True, timeout=INTERPRETER_TIMEOUT_SECONDS).stdout.strip()


def _header(limit: float, pypy_version: str) -> dict[str, Any]:
    # run_environment names this interpreter, which also runs the solvers of the "python" runs.
    return {
        **run_environment(),
        "pypy_version": pypy_version,
        "code_sha256": code_sha256(),
        "solver_defaults": {spec.key: spec.default_options() for spec in all_solvers()},
        "reference_solvers": {},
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


def _run_row(run: Run, clauses: list[list[int]], limit: float, python: str) -> dict[str, Any]:
    """Do one run in a child process of `python` and check its answer against `clauses`, the original formula."""

    copy, renamed = shuffled(clauses, run.shuffle_seed)
    setting = os.environ.get(SOLVER_PYTHON_ENV)  # the user's, which find_pypy() reads
    os.environ[SOLVER_PYTHON_ENV] = python  # also for CPython: a child reports its own memory, and its crash does not end the script
    try:
        result = run_solver(copy, run.solver, run.options, timeout=limit)
    finally:
        if setting is None:
            del os.environ[SOLVER_PYTHON_ENV]
        else:
            os.environ[SOLVER_PYTHON_ENV] = setting
    wrong = None
    if result.status in (STATUS_SAT, STATUS_UNSAT) and result.status != run.entry.status:
        wrong = f"the answer is {result.status}, but the known status is {run.entry.status}"
    elif result.status == STATUS_SAT:
        names = result.solution
        # A variable without a value stays out, as check_assignment expects.
        solution = None if names is None else {old: names[new] for old, new in renamed.items() if new in names}
        if not check_assignment(clauses, solution):
            wrong = "the answer SAT does not satisfy the original formula"
    stats = {"baseline_memory_mb": None, "peak_memory_mb": None, **result.stats}
    return {"run": run.identity, "status": result.status, "elapsed": result.elapsed, "stats": stats, "error": result.error, "wrong": wrong}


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


def compare(runs: list[Run], limit: float, path: Path) -> list[dict[str, Any]]:
    """
    Do the runs that the result file `path` does not hold yet, one at a time. Returns all rows of the file.

    ComparisonError at the first wrong answer: it is a bug, and it matters more than any time. The row of
    that run stays in the file, so the same command ends with the same error until the code is changed.
    A formula that cannot be loaded does not hold up the others: the error comes after the last run.
    """

    pypy = find_pypy()
    if pypy is None:
        raise ComparisonError(
            f"No PyPy with Python 3.10 or newer was found: {SOLVER_PYTHON_ENV} is '{os.environ.get(SOLVER_PYTHON_ENV, '')}'. "
            "Set it to the path of PyPy, or leave it empty to use the pypy3 or pypy on PATH."
        )
    header = _header(limit, _pypy_version(pypy["path"]))
    if header["python_implementation"] != "CPython":
        raise ComparisonError("Start this script with CPython: it runs each solver on the Python that starts it and on PyPy.")
    pythons = {"python": sys.executable, "pypy": pypy["path"]}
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
        for number, run in enumerate(runs, 1):
            if _key(run.identity) in done or run.entry.name in missing:
                continue
            started = time.perf_counter()
            try:
                clauses = load_formula(run.entry, SATLIB_FOLDER)
            except (FormulaError, OSError) as error:
                missing[run.entry.name] = str(error)
                print(f"[{number}/{len(runs)}] {run.entry.name} is left out: {error}", flush=True)
                continue
            row = _run_row(run, clauses, limit, pythons[run.interpreter])
            row["wall"] = time.perf_counter() - started
            # The solver child reads the code from the disk, so an edit during a long night would mix two versions.
            if code_sha256() != header["code_sha256"]:
                raise ComparisonError(f"The code changed during the run of {run.solver} on {run.entry.name}, so that run is not in {path}.")
            _append(file, row)
            rows.append(row)
            print(f"[{number}/{len(runs)}] {run.entry.name} {run.solver} on {run.interpreter} {row['status']} {row['elapsed']:.2f} s {row['error'] or ''}".rstrip(), flush=True)
            _check_answer(row)
    errors = sum(row["status"] == STATUS_ERROR for row in rows)
    if errors:
        print(f"{errors} run{'s' if errors > 1 else ''} ended as ERROR. To do them again, delete their lines from {path}.")
    if missing:
        raise ComparisonError("Not all formulas could be run:\n" + "\n".join(missing.values()))
    return rows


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
    return row["stats"]["conflicts"] + 1  # a formula can be solved without any conflict, and the ratio needs a number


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
                changes = {
                    "conflicts": _change([_conflicts(on) / _conflicts(off) for off, on in both]),
                    "time": _change([on["elapsed"] / off["elapsed"] for off, on in both]),
                }
                par2 = None
                if min(finished) < len(pairs):
                    cost = [[row["elapsed"] if _finished(row, limit) else 2 * limit for row in pair] for pair in pairs]
                    par2 = _change([on / off for off, on in cost])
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

                shown = []
                main_change = changes[rule.measure]
                if main_change is not None and main_change[0] <= -rule.gain and (main_change[2] < 0 or not rule.whole_interval):
                    shown.append(rule.measure)
                if par2 is not None and par2[0] <= -rule.gain and par2[2] < 0:
                    shown.append("PAR-2")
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

    if not gains:
        reasons.insert(0, f"{rule.family or 'no family'} {'does not show' if rule.family else 'shows'} at least {wanted[rule.measure]} in both checks")
    verdict = f"FAIL: {'; '.join(reasons)}." if reasons else f"PASS: {'; '.join(gains)}."
    head = [f"Pass mark run of {option}: CDCL with the option on against off, limit {limit:g} s.", ""]
    if missing:
        unpaired = len(present) - 2 * completed_pairs
        extra = f" ({unpaired} unpaired run{'s' if unpaired > 1 else ''}, not in the tables)" if unpaired else ""
        head.append(f"Not final: {len(present)}/{len(runs)} runs done, {missing} missing{extra}.")
    if cpython_missing:
        noun = "run is" if cpython_missing == 1 else "runs are"
        head.append(f"Verdict: not yet, {cpython_missing} of {len(cpython_runs)} CPython {noun} missing.")
    else:
        head.append(f"Verdict: {verdict}")
    errors = sum(row["status"] == STATUS_ERROR for row in present)
    if errors:
        head.append(f"{errors} run{'s' if errors > 1 else ''} ended as ERROR. Such a run counts as unfinished.")
    return "\n".join(head + lines)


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
    parser.add_argument("--pilot", action="store_true", help="time the formulas of the list and of the other sizes (limit 10 minutes), estimate the full run and propose the numbers of formulas")
    parser.add_argument("--option", choices=sorted(MARK_RULES), help="pass mark run: CDCL with this option on against off, and pass or fail (hours)")
    parser.add_argument("--progress", action="store_true", help="print the report from the rows done so far for --option, without running any solver or taking the lock")
    parser.add_argument("--limit", type=float, help=f"time limit of each run in seconds (default {LIMIT_SECONDS:.0f}, the choice of the owner)")
    args = parser.parse_args(argv)
    if args.pilot and (args.download or args.limit is not None):
        parser.error("--pilot has its own limit and runs alone")
    if args.option and (args.pilot or args.download):
        parser.error("--option runs alone")
    if args.progress and not args.option:
        parser.error("--progress needs --option")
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
                report = mark_report(args.option, compare(runs, limit, path), limit)
                (RESULTS_FOLDER / f"{args.option}.md").write_text(report + "\n", encoding="ascii")
                print("\n" + report)
        else:
            limit = LIMIT_SECONDS if args.limit is None else args.limit
            path = RESULTS_FOLDER / "full.jsonl"
            copies = [(entry, seed) for family, entries in MAIN_SET.items() for entry in entries for seed in range(1, SHUFFLES.get(family, 1) + 1)]
            compare([Run(entry, seed, "cdcl", interpreter=name) for entry, seed in copies for name in INTERPRETERS], limit, path)
            print(f"All runs are in {path}")
    except (FormulaError, ComparisonError, OSError) as error:  # OSError: a file or a folder cannot be read or written
        sys.exit(str(error))
    except DataFolderBusy:
        sys.exit("Another copy of this script is running, and two solvers at the same time disturb each other's times.")
    except KeyboardInterrupt:
        sys.exit("Stopped. The same command continues with what is missing.")


if __name__ == "__main__":
    main()
