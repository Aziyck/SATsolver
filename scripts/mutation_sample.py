"""
Measure how well the tests catch bugs: break the code on purpose, one small
change at a time, and see whether a test fails.

Each mutant flips one comparison (== and !=, < and <=, in and not in, ...),
swaps `and` and `or`, adds 1 to an integer or flips True and False. A mutant
is "killed" when the tests fail and "survives" when they all pass. A
survivor is either a missing test or an equivalent change (one that cannot
alter behaviour, such as `n > 1` to `n >= 1` in `n * (n - 1) // 2`): read
each one before acting on it.

    python scripts/mutation_sample.py problems/n_queens.py sat_core/verify.py
    python scripts/mutation_sample.py sat_core/*.py --per-module 20 --seed 3

A mutant runs only the test files that import its module, so the first pass
is fast; every survivor is then rerun against the whole suite before it is
reported. Tests that already fail on the unchanged source would count every
mutant as killed, so the script runs them once first and stops if they do.
Coverage cannot replace this: a function every test calls is fully covered
even when no test checks its answer.

The mutants are made in a temporary copy of the working tree, and the tests
run there, so the script never writes to your files. The copy holds the
uncommitted and the untracked files, but not the ignored ones and not the git
history. It is removed at the end, also on Ctrl+C. A run that is stopped from
outside leaves its `wizsat-mutants-*` folder in the temp folder, and so can, on
Windows, a test process that is still running. Run the script alone: it starts
many test processes.
"""

import argparse
import ast
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SWAPS = {
    ast.Eq: ast.NotEq, ast.NotEq: ast.Eq,
    ast.Lt: ast.LtE, ast.LtE: ast.Lt,
    ast.Gt: ast.GtE, ast.GtE: ast.Gt,
    ast.In: ast.NotIn, ast.NotIn: ast.In,
    ast.Is: ast.IsNot, ast.IsNot: ast.Is,
}


def mutation_sites(tree):
    """Every place one mutant can be made: (kind, line, column, index)."""

    sites = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            for index, op in enumerate(node.ops):
                if type(op) in SWAPS:
                    sites.append(("compare", node.lineno, node.col_offset, index))
        elif isinstance(node, ast.BoolOp):
            sites.append(("and/or", node.lineno, node.col_offset, 0))
        elif isinstance(node, ast.Constant) and type(node.value) is int:
            sites.append(("int+1", node.lineno, node.col_offset, 0))
        elif isinstance(node, ast.Constant) and type(node.value) is bool:
            sites.append(("bool", node.lineno, node.col_offset, 0))
    return sites


def mutate(source, site):
    """Return the source with one site changed."""

    kind, line, column, index = site
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if getattr(node, "lineno", None) != line or getattr(node, "col_offset", None) != column:
            continue
        if kind == "compare" and isinstance(node, ast.Compare):
            node.ops[index] = SWAPS[type(node.ops[index])]()
        elif kind == "and/or" and isinstance(node, ast.BoolOp):
            node.op = ast.Or() if isinstance(node.op, ast.And) else ast.And()
        elif kind == "int+1" and isinstance(node, ast.Constant) and type(node.value) is int:
            node.value += 1
        elif kind == "bool" and isinstance(node, ast.Constant) and type(node.value) is bool:
            node.value = not node.value
        else:
            continue
        return ast.unparse(tree)
    raise ValueError(f"site not found: {site}")


def copy_tree(target):
    """Copy the working tree to `target`: tracked and untracked files, not the ignored ones."""

    try:
        listed = subprocess.check_output(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=ROOT)
    except (OSError, subprocess.CalledProcessError) as exc:
        sys.exit(f"The script needs git and a git checkout to list the files to copy ({exc}).")
    for name in set(filter(None, os.fsdecode(listed).split("\0"))):
        source = ROOT / name
        # git also lists a deleted file until the deletion is staged, and an untracked repository as a folder.
        if source.is_file() or source.is_symlink():
            (target / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target / name, follow_symlinks=False)


def tests_importing(tree, module_path):
    """Test modules whose source names the module (import or from-import)."""

    dotted = ".".join(module_path.with_suffix("").parts)
    package, _, name = dotted.rpartition(".")
    pattern = re.compile(rf"\b{re.escape(dotted)}\b|from {re.escape(package)} import [^\n]*\b{re.escape(name)}\b")
    return sorted(
        f"tests.{path.stem}"
        for path in (tree / "tests").glob("test_*.py")
        if pattern.search(path.read_text(encoding="utf-8"))
    )


def path_in_copy(tree, entry):
    """The same folder of the copy for a PYTHONPATH entry inside the working tree, else the entry itself."""

    path = Path(entry).resolve()
    if Path(entry).is_absolute() and path.is_relative_to(ROOT) and (tree / path.relative_to(ROOT)).is_dir():
        return str(tree / path.relative_to(ROOT))
    return entry


def tests_fail(tree, test_modules, timeout):
    # Python reuses compiled code for a file with the same size and modification second, so a
    # mutant written within a second of an earlier one of the same size would run that one.
    # The variable, unlike -B, also reaches the interpreters that the tests start.
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    # A test run by name does not get tests/ on the path, as `discover -s tests` does.
    # An entry that names the working tree would hide the mutant from a child in another folder. Adding the
    # copy when no entry asks for it would hide a mutant that breaks how a program finds the repository.
    inherited = filter(None, env.get("PYTHONPATH", "").split(os.pathsep))
    env["PYTHONPATH"] = os.pathsep.join([str(tree / "tests"), *(path_in_copy(tree, entry) for entry in inherited)])
    command = [sys.executable, "-m", "unittest"]
    command += test_modules if test_modules else ["discover", "-s", "tests"]
    try:
        result = subprocess.run(command, cwd=tree, env=env, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return True
    return result.returncode != 0


def require_passing(tree, test_modules, timeout):
    """Stop the script when the tests fail before any mutant is made."""

    if tests_fail(tree, test_modules, timeout):
        named = " ".join(test_modules) or "the whole suite"
        sys.exit(f"The tests fail on the unchanged source ({named}): fix them first.")


def run_mutant(tree, path, site, test_modules, timeout):
    original = path.read_bytes()  # bytes, so that the line endings come back too
    path.write_text(mutate(path.read_text(encoding="utf-8"), site), encoding="utf-8")
    try:
        return tests_fail(tree, test_modules, timeout)
    finally:
        path.write_bytes(original)


def main():
    parser = argparse.ArgumentParser(description="Sample mutants of the given modules and run the tests against each.")
    parser.add_argument("modules", nargs="+", help="source files, relative to the repository root")
    parser.add_argument("--per-module", type=int, default=12, help="mutants per module (default 12)")
    parser.add_argument("--seed", type=int, default=1, help="which sites are sampled (default 1)")
    parser.add_argument("--timeout", type=int, default=300, help="seconds per test run; a timeout counts as killed")
    args = parser.parse_args()

    # Windows cannot delete the folder of a process that still runs; the results stand all the same.
    with tempfile.TemporaryDirectory(prefix="wizsat-mutants-", ignore_cleanup_errors=True) as folder:
        tree = Path(folder).resolve()
        copy_tree(tree)
        sample(tree, args)


def sample(tree, args):
    """Run the tests of the copy `tree` against the sampled mutants, and print each result."""

    paths = [(tree / name).resolve() for name in args.modules]
    for name, path in zip(args.modules, paths):
        if not path.is_file() or not path.is_relative_to(tree):  # an absolute path or a link can lead out of the copy
            sys.exit(f"{name} is not a file of the repository, relative to its root (an ignored file is not copied).")

    killed = survived = 0
    suite_checked = False
    for path in paths:
        relative = path.relative_to(tree)
        source = path.read_text(encoding="utf-8")
        sites = mutation_sites(ast.parse(source))
        random.Random(args.seed).shuffle(sites)
        test_modules = tests_importing(tree, relative)
        require_passing(tree, test_modules, args.timeout)  # no test modules: the whole suite
        suite_checked = suite_checked or not test_modules
        lines = source.splitlines()
        for site in sites[:args.per_module]:
            caught = run_mutant(tree, path, site, test_modules, args.timeout)
            if not caught and test_modules:
                if not suite_checked:
                    require_passing(tree, [], args.timeout)
                    suite_checked = True
                caught = run_mutant(tree, path, site, [], args.timeout)
            killed += caught
            survived += not caught
            label = "killed  " if caught else "SURVIVED"
            print(f"{label} {relative}:{site[1]} {site[0]:8} {lines[site[1] - 1].strip()[:90]}", flush=True)

    total = killed + survived
    if total:
        print(f"\n{killed} of {total} mutants killed ({100 * killed // total}%), {survived} survived")


if __name__ == "__main__":
    main()
