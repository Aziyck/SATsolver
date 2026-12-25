"""
The files of pasted formulas: a job keeps each one in its folder, not in the database (ADR 0013).

Plain functions on a request and a job folder: no job list, lock, thread or process.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from problems import get_problem

# A pasted or dropped formula is kept in its job's folder, not in the database (#255):
# the stored request holds {name, text_length, file} where the text was.
INPUTS_DIR = "inputs"


class MissingFormula(Exception):
    """A job's formula file is gone (its folder was deleted by hand)."""


def _cnf_fields(request: dict[str, Any]) -> set[str]:
    """Names of the request's `cnf`-kind fields: only their values are formulas."""

    keys = request.get("problems") or ([request["problem"]] if request.get("problem") else [])
    names: set[str] = set()
    for key in keys:
        try:
            names |= {field.name for field in get_problem(key).fields if field.kind == "cnf"}
        except ValueError:
            pass  # a problem removed since the job was saved
    return names


def _map_cnf(request: dict[str, Any], change: Callable[[dict[str, Any]], dict[str, Any]]) -> dict[str, Any]:
    """`request` with `change` applied to each CNF value of its params and benchmark segments; `request` itself when it has none.

    A value is a DIMACS string (accepted from API callers in benchmark segments), {name, text}, or the
    stored {name, text_length, file}; a benchmark field may hold a list of them.
    """

    found = False

    def visit(value: Any) -> Any:
        nonlocal found
        if isinstance(value, list):
            return [visit(item) for item in value]
        if isinstance(value, str):
            value = {"name": "", "text": value}
        if isinstance(value, dict) and (isinstance(value.get("text"), str) or "file" in value):
            found = True
            return change(value)
        return value

    names = _cnf_fields(request)
    if not names:
        return request
    mapped = dict(request)
    if isinstance(request.get("params"), dict):
        mapped["params"] = {name: visit(value) if name in names else value for name, value in request["params"].items()}
    if isinstance(request.get("segments"), list):
        mapped["segments"] = [
            {name: visit(value) if name in names else value for name, value in segment.items()} if isinstance(segment, dict) else segment
            for segment in request["segments"]
        ]
    return mapped if found else request


def without_cnf_text(request: dict[str, Any]) -> dict[str, Any]:
    """`request` with each CNF value as {name, text_length}: what job details and memory hold (A4, #256)."""

    def trim(value: dict[str, Any]) -> dict[str, Any]:
        text = value.get("text")
        return {"name": value.get("name", ""), "text_length": len(text) if isinstance(text, str) else value.get("text_length")}

    return _map_cnf(request, trim)


def split_cnf_text(request: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    """The request to store (each CNF text replaced by a file name) and the files to write."""

    files: dict[str, str] = {}

    def to_file(value: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(value.get("text"), str):
            return value
        name = f"{len(files)}.cnf"
        files[name] = value["text"]
        return {"name": value.get("name", ""), "text_length": len(value["text"]), "file": name}

    return _map_cnf(request, to_file), files


def write_inputs(workdir: Path, files: dict[str, str]) -> None:
    folder = workdir / INPUTS_DIR
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        # newline="": the text comes back byte for byte (CRLF included) when Edit reads it.
        with open(folder / name, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)


def _read_formula(workdir: Path, file: str, name: str) -> str:
    try:
        with open(workdir / INPUTS_DIR / Path(file).name, encoding="utf-8", newline="") as handle:
            return handle.read()
    except OSError:
        raise MissingFormula(name or file) from None


def with_cnf_text(stored: dict[str, Any], workdir: Path) -> dict[str, Any]:
    """The stored request with each file name replaced by the file's text; raises MissingFormula."""

    def from_file(value: dict[str, Any]) -> dict[str, Any]:
        if "file" not in value:
            return value  # text kept in the request: a job saved before #255, or one whose folder could not be written
        return {"name": value.get("name", ""), "text": _read_formula(workdir, value["file"], value.get("name", ""))}

    return _map_cnf(stored, from_file)


# Stands in for a stored formula's text while a benchmark's cases are listed without validation (#260):
# a NUL never starts a formula that passed the DIMACS parser at submit.
_FILE_MARK = "\0wizsat-file:"


def with_file_marks(stored: dict[str, Any]) -> dict[str, Any]:
    """The stored request with each formula file as a marked file name in place of its text, for parse_cases(validate=False)."""

    def mark(value: dict[str, Any]) -> dict[str, Any]:
        return {"name": value.get("name", ""), "text": _FILE_MARK + str(value["file"])} if "file" in value else value

    return _map_cnf(stored, mark)


def with_case_text(params: dict[str, Any], workdir: Path) -> dict[str, Any]:
    """One case's params with each marked file name replaced by that file's text; raises MissingFormula."""

    def fill(value: Any) -> Any:
        text = value.get("text") if isinstance(value, dict) else None
        if isinstance(text, str) and text.startswith(_FILE_MARK):
            return {**value, "text": _read_formula(workdir, text[len(_FILE_MARK):], value.get("name", ""))}
        return value

    return {name: fill(value) for name, value in params.items()}
