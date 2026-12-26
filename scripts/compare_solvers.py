"""
Compare WizSAT's solvers on a fixed set of formulas (docs/plans/solver-techniques.md).

    python scripts/compare_solvers.py --download    # fetch the SATLIB files of the set

The formulas are listed in scripts/comparison_set.py. The SATLIB files go into
output/comparison/satlib, which git ignores: no licence was found for them, so
the repository does not hold them.
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import io
import sys
import tarfile
import urllib.request
import zlib
from collections.abc import Iterable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from problems import build_problem  # noqa: E402
from sat_core.dimacs import canonical_dimacs, parse_dimacs_text  # noqa: E402
from sat_core.seeds import rng_for  # noqa: E402
from scripts.comparison_set import MAIN_SET, SMALL_SET, Encoded, Entry, Satlib  # noqa: E402

SATLIB_URL = "https://www.cs.ubc.ca/~hoos/SATLIB/Benchmarks/SAT/"
SATLIB_FOLDER = ROOT / "output" / "comparison" / "satlib"


class FormulaError(Exception):
    """A formula of the comparison set is missing or is not the listed one; the message names it."""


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


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Compare WizSAT's solvers on a fixed set of formulas.")
    parser.add_argument("--download", action="store_true", required=True, help="fetch the SATLIB files of the comparison set")
    parser.parse_args(argv)
    try:
        download((entry for family in (*MAIN_SET.values(), *SMALL_SET.values()) for entry in family), SATLIB_FOLDER)
    except (FormulaError, OSError) as error:  # OSError: the folder cannot be read or written
        sys.exit(str(error))
    print(f"All SATLIB files are in {SATLIB_FOLDER}")


if __name__ == "__main__":
    main()
