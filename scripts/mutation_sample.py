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
    python scripts/mutation_sample.py --since 1a2b3c4 sat_core/seeds.py

The script has two modes. By default it samples places from the whole of each
file. With `--since <commit>` it tests every place in the lines that differ
between that commit and the working tree, and no other place. The line of a
place is the line of its operator or value. To test a branch, give the commit
where it left main (`git merge-base origin/main HEAD`): `origin/main` itself
also counts the lines that only main changed since. A renamed file counts as
new, so all its lines are tested.

A killed `and/or` mutant does not prove that each condition has a test: a test
of one condition can also catch the swap of the operator next to another one.

A mutant runs only the test files that import its module, so the first pass
is fast; every survivor is then rerun against the whole suite before it is
reported. Tests that already fail on the unchanged source would count every
mutant as killed, so the script runs them once first and stops if they do.
Coverage cannot replace this: a function every test calls is fully covered
even when no test checks its answer.

The source file is restored after each mutant, also on Ctrl+C. Run it alone
(it starts many test processes), and check `git status` afterwards. Commit your
work first: a run that is stopped from outside leaves a mutant in the file (#676).
"""

import argparse
import ast
import os
import random
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SWAPS = {
    ast.Eq: ast.NotEq, ast.NotEq: ast.Eq,
    ast.Lt: ast.LtE, ast.LtE: ast.Lt,
    ast.Gt: ast.GtE, ast.GtE: ast.Gt,
    ast.In: ast.NotIn, ast.NotIn: ast.In,
    ast.Is: ast.IsNot, ast.IsNot: ast.Is,
}


def operator_lines(source_lines, left, right):
    """The lines of the operator between two operands: the text there that is no bracket or comment."""

    lines = []
    for line in range(left.end_lineno, right.lineno + 1):
        start = left.end_col_offset if line == left.end_lineno else 0
        end = right.col_offset if line == right.lineno else None
        if source_lines[line - 1][start:end].split(b"#")[0].strip(b" \t\f()\\"):
            lines.append(line)
    # Python 3.10 gives wrong columns inside a multi-line f-string. Without a line, --since would drop the place.
    return lines or list(range(left.end_lineno, right.lineno + 1))


def mutation_sites(source, each_operator=False):
    """
    Every place one mutant can be made: (kind, line, column, index, altered lines).

    `line` and `column` are where Python says the expression starts. In an expression
    over several lines, the mutant can alter other lines: those of its operators.
    The mutant of `a and b and c` swaps both operators. With `each_operator`, each
    operator is a place of its own, so a mutant never alters an unchanged one.
    """

    source_lines = source.encode("utf-8").split(b"\n")  # ast counts columns in UTF-8 bytes
    sites = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Compare):
            operands = [node.left, *node.comparators]
            for index, op in enumerate(node.ops):
                if type(op) in SWAPS:
                    lines = operator_lines(source_lines, operands[index], operands[index + 1])
                    sites.append(("compare", node.lineno, node.col_offset, index, lines))
        elif isinstance(node, ast.BoolOp):
            # In `a and b or c` both expressions start at `a`: the index says which one is meant.
            is_and = isinstance(node.op, ast.And)
            operators = [operator_lines(source_lines, left, right) for left, right in zip(node.values, node.values[1:])]
            if each_operator:
                sites += [("and/or", node.lineno, node.col_offset, (is_and, number), lines)
                          for number, lines in enumerate(operators)]
            else:
                sites.append(("and/or", node.lineno, node.col_offset, (is_and, None), sum(operators, [])))
        elif isinstance(node, ast.Constant) and type(node.value) is int:
            sites.append(("int+1", node.lineno, node.col_offset, 0, [node.lineno]))
        elif isinstance(node, ast.Constant) and type(node.value) is bool:
            sites.append(("bool", node.lineno, node.col_offset, 0, [node.lineno]))
    return sites


def git(*arguments):
    """The output of a git command in the repository. A failure raises: it must not look like an empty answer."""

    # GIT_DIFF_OPTS would add unchanged lines to the hunks, whatever the options say.
    env = {name: value for name, value in os.environ.items() if name != "GIT_DIFF_OPTS"}
    return subprocess.run(["git", *arguments], cwd=ROOT, env=env, check=True, stdout=subprocess.PIPE,
                          encoding="utf-8", errors="replace").stdout


def commit_id(name):
    """The ID of the commit that `--since` names, so a commit made during the run does not move it."""

    try:
        found = git("rev-parse", "--verify", "--quiet", f"{name}^{{commit}}").strip()
    except subprocess.CalledProcessError:
        found = ""
    if not found.isalnum():  # git answers `^HEAD`, which excludes a commit, with `^<ID>`
        raise argparse.ArgumentTypeError(f"unknown commit: {name!r}")
    return found


def changed_lines(commit, relative, source):
    """The numbers of the lines of a file that were added or changed since the commit."""

    file = relative.as_posix()
    if git("ls-files", "--others", "--", file):  # `git diff` says nothing about a file that git does not track
        return set(range(1, len(source.splitlines()) + 1))
    if not git("ls-files", "--", file):  # Windows and macOS also open `Sat_core/seeds.py`
        sys.exit(f"git does not know the file {file}: write its path as git does, with the same capitals.")
    # The options switch off the user's git settings that change the shape of the output.
    diff = git("diff", "--unified=0", "--inter-hunk-context=0", "--no-color", "--no-ext-diff", "--no-textconv",
               "--text", commit, "--", file)
    lines = set()
    for start, count in re.findall(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@", diff, re.MULTILINE):
        lines.update(range(int(start), int(start) + int(count or 1)))
    return lines


def mutate(source, site):
    """Return the source with one site changed."""

    kind, line, column, index, _ = site
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if getattr(node, "lineno", None) != line or getattr(node, "col_offset", None) != column:
            continue
        if kind == "compare" and isinstance(node, ast.Compare):
            node.ops[index] = SWAPS[type(node.ops[index])]()
        elif kind == "and/or" and isinstance(node, ast.BoolOp) and isinstance(node.op, ast.And) == index[0]:
            if index[1] is not None:  # swap one operator: the parts before and after it keep theirs
                parts = node.values[:index[1] + 1], node.values[index[1] + 1:]
                node.values = [part[0] if len(part) == 1 else ast.BoolOp(node.op, part) for part in parts]
            node.op = ast.Or() if index[0] else ast.And()
        elif kind == "int+1" and isinstance(node, ast.Constant) and type(node.value) is int:
            node.value += 1
        elif kind == "bool" and isinstance(node, ast.Constant) and type(node.value) is bool:
            node.value = not node.value
        else:
            continue
        return ast.unparse(tree)
    raise ValueError(f"site not found: {site}")


def tests_importing(module_path):
    """Test modules whose source names the module (import or from-import)."""

    dotted = ".".join(module_path.with_suffix("").parts)
    package, _, name = dotted.rpartition(".")
    pattern = re.compile(rf"\b{re.escape(dotted)}\b|from {re.escape(package)} import [^\n]*\b{re.escape(name)}\b")
    return sorted(
        f"tests.{path.stem}"
        for path in (ROOT / "tests").glob("test_*.py")
        if pattern.search(path.read_text(encoding="utf-8"))
    )


def tests_fail(test_modules, timeout):
    # Python reuses compiled code for a file with the same size and modification second, so a
    # mutant written within a second of an earlier one of the same size would run that one.
    # The variable, unlike -B, also reaches the interpreters that the tests start.
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    # A test run by name does not get tests/ on the path, as `discover -s tests` does.
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(ROOT / "tests"), env.get("PYTHONPATH")]))
    command = [sys.executable, "-m", "unittest"]
    command += test_modules if test_modules else ["discover", "-s", "tests"]
    try:
        result = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return True
    return result.returncode != 0


def require_passing(test_modules, timeout):
    """Stop the script when the tests fail before any mutant is made."""

    if tests_fail(test_modules, timeout):
        named = " ".join(test_modules) or "the whole suite"
        sys.exit(f"The tests fail on the unchanged source ({named}): fix them first.")


def run_mutant(path, source, site, test_modules, timeout):
    path.write_text(mutate(source, site), encoding="utf-8")
    try:
        return tests_fail(test_modules, timeout)
    finally:
        path.write_text(source, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="Sample mutants of the given modules and run the tests against each.")
    parser.add_argument("modules", nargs="+", help="source files, relative to the repository root")
    parser.add_argument("--since", type=commit_id, metavar="COMMIT",
                        help="test only the lines that differ between this commit and the working tree "
                             "(default: sample the whole file)")
    parser.add_argument("--per-module", type=int,
                        help="mutants per module (default 12; with --since, every place)")
    parser.add_argument("--seed", type=int, default=1, help="which sites are sampled (default 1)")
    parser.add_argument("--timeout", type=int, default=300, help="seconds per test run; a timeout counts as killed")
    args = parser.parse_args()
    if args.per_module is None and args.since is None:
        args.per_module = 12

    killed = survived = 0
    suite_checked = False
    for name in args.modules:
        relative = Path(name)
        path = ROOT / relative
        source = path.read_text(encoding="utf-8")
        sites = mutation_sites(source, each_operator=args.since is not None)
        if args.since is not None:
            changed = changed_lines(args.since, relative, source)
            sites = [site for site in sites if changed.intersection(site[4])]
            print(f"{relative}: {len(sites)} places for a mutant in the {len(changed)} lines "
                  f"changed since {args.since[:10]}", flush=True)
            if not sites:
                continue
        random.Random(args.seed).shuffle(sites)
        test_modules = tests_importing(relative)
        require_passing(test_modules, args.timeout)  # no test modules: the whole suite
        suite_checked = suite_checked or not test_modules
        lines = source.splitlines()
        for site in sites[:args.per_module]:
            caught = run_mutant(path, source, site, test_modules, args.timeout)
            if not caught and test_modules:
                if not suite_checked:
                    require_passing([], args.timeout)
                    suite_checked = True
                caught = run_mutant(path, source, site, [], args.timeout)
            killed += caught
            survived += not caught
            label = "killed  " if caught else "SURVIVED"
            line = site[1] if args.since is None else min(changed.intersection(site[4]))
            print(f"{label} {relative}:{line} {site[0]:8} {lines[line - 1].strip()[:90]}", flush=True)

    total = killed + survived
    if total:
        print(f"\n{killed} of {total} mutants killed ({100 * killed // total}%), {survived} survived")


if __name__ == "__main__":
    main()
