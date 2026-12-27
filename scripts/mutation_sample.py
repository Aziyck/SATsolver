"""
Measure how well the tests catch bugs: break the code on purpose, one small
change at a time, and see whether a test fails.

Each mutant flips one comparison (== and !=, < and <=, in and not in, ...),
swaps `and` and `or`, adds 1 to an integer or flips True and False. With
`--since`, a mutant can also drop one condition of an `and` or an `or`, or put
`pass` in place of a statement that is only a call, such as `work.add(1)` or
`await work.stop()`. A mutant is "killed" when the tests fail and "survives"
when they all pass. A survivor is either a missing test or an equivalent change
(one that cannot alter behaviour, such as `n > 1` to `n >= 1` in
`n * (n - 1) // 2`): read each one before acting on it.

    python scripts/mutation_sample.py problems/n_queens.py sat_core/verify.py
    python scripts/mutation_sample.py sat_core/*.py --per-module 20 --seed 3
    python scripts/mutation_sample.py --since 1a2b3c4 sat_core/seeds.py
    python scripts/mutation_sample.py --since 1a2b3c4 --part 1/3 sat_core/*.py
    python scripts/mutation_sample.py --since 1a2b3c4 --workers 2 sat_core/*.py
    python scripts/mutation_sample.py --since 1a2b3c4 --quick sat_core/*.py

The script has two modes. By default it samples places from the whole of each
file. With `--since <commit>` it tests every place in the lines that differ
between that commit and the working tree, and no other place. The line of a
place is the line of its operator or value, and a removed call covers every line
of its statement. To test a branch, give the commit where it left main
(`git merge-base origin/main HEAD`): `origin/main` itself also counts the lines
that only main changed since. A renamed file counts as new, so all its lines
are tested.

A run of many mutants takes hours. `--part 1/3` tests a third of the places of
all the files together; `--part 2/3` and `--part 3/3` test the others. Give each
part the same files and options, and do not change the files between the parts:
only then do they test every place once. `--since` with `--per-module 0` prints
the number of places in each file and runs no test.

`--workers 2` tests two mutants at the same time, each in its own copy of the
tree, and prints each result when it is known. Too many workers for the machine
make the tests slow. A slow test can go past a time limit of its own, or a run
past the limit of its run. Both count as killed, so a mutant that no test
catches can look like a tested one. A result `TIMEOUT` names a mutant that the
limit ended. It can be an endless loop, a wait that never ends (a removed `set`
or `release` call), too much load or a mutant that only makes the tests slow:
test it again with one worker and a `--timeout` when in doubt.

The limit of a mutant is 5 times what the same tests took without a mutant, at
least 60 seconds and at most 300. A `--timeout` that you give is the limit of
each run instead.

A killed `and/or` mutant does not prove that each condition has a test: a test
of one condition can also catch the swap of the operator next to another one.
The `drop` mutants of `--since` show such a condition. The default mode makes no
`drop` mutant and removes no call, so that its samples stay comparable with
older ones. A condition that is itself a group, such as `(b or c)`, is dropped
when all its lines changed.

A `killed` line ends with the name of the test that failed, after `<-`. A test
can also fail by chance or from too much load: check that the named test is
about the changed line.

A mutant runs only the test files that import its module, so the first pass is
fast; every survivor is then rerun against the whole suite before it is
reported. `--quick` leaves that rerun out, so a survivor takes seconds and not
minutes, but a test elsewhere in the suite can still catch it. A module that no
test file imports runs the whole suite also with `--quick`. A run ends at the
first test that fails. Tests that already fail on the unchanged source would
count every mutant as killed. So each worker runs them once before its first
mutant of a file, and the script stops if they fail. Coverage cannot replace
this: a function every test calls is fully covered even when no test checks its
answer.

The mutants are made in a temporary copy of the working tree, and the tests
run there, so the script never writes to your files. The copy holds the
uncommitted and the untracked files, but not the ignored ones and not the git
history. At the end, also on Ctrl+C and SIGTERM, the script stops the tests with
every process that they started, and removes every copy. After SIGKILL, or when
Windows ends the script, both can stay: the tests that run, and a
`wizsat-mutants-*` folder in the temp folder. A process that a test starts in a
session of its own is not stopped. On Windows, a child also stays when the test
process that started it ends before the timeout. Run the script alone: it starts
many test processes.
"""

import argparse
import ast
import contextlib
import os
import random
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path
from queue import SimpleQueue

ROOT = Path(__file__).resolve().parents[1]

# A mutant can make a test loop or wait for ever. The floor keeps load from ending the run of a fast test.
LIMIT_FACTOR = 5
LIMIT_FLOOR = 60
LIMIT_CEILING = 300  # also the limit of the run without a mutant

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
    operator is a place of its own, so a mutant never alters an unchanged one. Each
    condition is one too (its `drop` mutant removes it), and so is each statement that
    is only a call (its `call` mutant removes it).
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
                for number, value in enumerate(node.values):
                    inner = value
                    while isinstance(inner, ast.UnaryOp) and isinstance(inner.op, ast.Not):
                        inner = inner.operand
                    is_group = isinstance(inner, ast.BoolOp)
                    lines = list(range(value.lineno, value.end_lineno + 1)) or [value.lineno]  # 3.10, as above
                    sites.append(("drop", node.lineno, node.col_offset, (is_and, number, is_group, ast.unparse(value)), lines))
            else:
                sites.append(("and/or", node.lineno, node.col_offset, (is_and, None), sum(operators, [])))
        elif isinstance(node, ast.Constant) and type(node.value) is int:
            sites.append(("int+1", node.lineno, node.col_offset, 0, [node.lineno]))
        elif isinstance(node, ast.Constant) and type(node.value) is bool:
            sites.append(("bool", node.lineno, node.col_offset, 0, [node.lineno]))
        elif each_operator and isinstance(node, ast.Expr):
            value = node.value.value if isinstance(node.value, ast.Await) else node.value
            if isinstance(value, ast.Call):
                lines = list(range(node.lineno, node.end_lineno + 1))
                sites.append(("call", node.lineno, node.col_offset, ast.unparse(node), lines))
    return sites


def is_changed(site, changed):
    """Whether `--since` tests this place: a changed line holds part of what its mutant alters."""

    if site[0] == "drop" and site[3][2]:  # a group of conditions: dropping it must not remove an unchanged one
        return changed.issuperset(site[4])
    return not changed.isdisjoint(site[4])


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


def part_of(text):
    """The two numbers of `--part`: `2/3` is the second of three parts."""

    match = re.fullmatch(r"(\d+)/(\d+)", text)
    if not match or not 1 <= int(match[1]) <= int(match[2]):
        raise argparse.ArgumentTypeError(f"{text!r} is not a part such as 1/3, 2/3 or 3/3")
    return int(match[1]), int(match[2])


def changed_lines(commit, relative, source):
    """The numbers of the lines of a file that were added or changed since the commit."""

    file = relative.as_posix()
    if git("ls-files", "--others", "--", file):  # `git diff` says nothing about a file that git does not track
        return set(range(1, len(source.encode().splitlines()) + 1))  # of bytes: a form feed ends no line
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
        elif kind == "drop" and isinstance(node, ast.BoolOp) and isinstance(node.op, ast.And) == index[0]:
            del node.values[index[1]]  # one value may be left: ast.unparse writes it without an operator
        elif kind == "int+1" and isinstance(node, ast.Constant) and type(node.value) is int:
            node.value += 1
        elif kind == "bool" and isinstance(node, ast.Constant) and type(node.value) is bool:
            node.value = not node.value
        elif kind == "call" and isinstance(node, ast.Expr):
            node.value = ast.Name("pass")  # unparses to the statement `pass`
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


# `python -m unittest`, which also writes the name of the first failed test to a file. It asks the result
# object: the text of the report can hold other names, from a failure message or from a clean-up that failed.
RUN_TESTS = """
import os, sys, unittest

sys.path[0] = os.getcwd()  # as with -m: a test that changes folder must not change what it imports
record = sys.argv.pop(1)


def note(test):
    if not os.path.exists(record):
        with open(record, "w", encoding="utf-8", errors="backslashreplace") as file:
            file.write(str(test)[:200])


class Result(unittest.TextTestResult):
    def addError(self, test, err):
        note(test)
        super().addError(test, err)

    def addFailure(self, test, err):
        note(test)
        super().addFailure(test, err)

    def addSubTest(self, test, subtest, err):
        if err is not None:
            note(subtest)
        super().addSubTest(test, subtest, err)

    def addUnexpectedSuccess(self, test):
        note(test)
        super().addUnexpectedSuccess(test)


class Runner(unittest.TextTestRunner):
    resultclass = Result


unittest.main(module=None, argv=["python -m unittest", *sys.argv[1:]], testRunner=Runner)
"""


def tests_fail(tree, test_modules, timeout):
    """Run the tests in the copy: the name of the failed test, "timeout", or None when they all pass."""

    exit_if_stopped()  # a worker may have taken this mutant after the signal
    # Python reuses compiled code for a file with the same size and modification second, so a
    # mutant written within a second of an earlier one of the same size would run that one.
    # The variable, unlike -B, also reaches the interpreters that the tests start.
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    # A test run by name does not get tests/ on the path, as `discover -s tests` does.
    # An entry that names the working tree would hide the mutant from a child in another folder. Adding the
    # copy when no entry asks for it would hide a mutant that breaks how a program finds the repository.
    inherited = filter(None, env.get("PYTHONPATH", "").split(os.pathsep))
    env["PYTHONPATH"] = os.pathsep.join([str(tree / "tests"), *(path_in_copy(tree, entry) for entry in inherited)])
    # The file for the name is outside the copy of the tree. A test that outlives the run can hold its folder.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        record = Path(folder) / "failed"
        command = [sys.executable, "-c", RUN_TESTS, str(record)]
        command += [*(test_modules or ["discover", "-s", "tests"]), "--failfast"]
        code, timed_out = run_process(command, tree, env, timeout)
        exit_if_stopped()
        if timed_out:
            return "timeout"
        if not code:
            return None
        if record.exists():
            return record.read_text(encoding="utf-8")
        return f"no failed test recorded (exit code {code})"


def run_process(command, tree, env, timeout):
    """Run the command: its exit code, and whether it reached the timeout."""

    # A session of their own puts the tests and all their children in one process group. Without pipes, a
    # child that outlives its test cannot hold the run until the timeout, which would count as killed.
    process = subprocess.Popen(command, cwd=tree, env=env, start_new_session=True,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.monotonic() + timeout
    timed_out = False
    try:
        while process.poll() is None and not timed_out and not stop_signals:
            with contextlib.suppress(subprocess.TimeoutExpired):
                process.wait(0.1)
            timed_out = process.returncode is None and time.monotonic() > deadline
        code = process.returncode  # before stop_all, which ends a process that still runs
    finally:
        stop_all(process)
    return code, timed_out


def stop_all(process):
    """Stop a test process and every process that it started."""

    if stop_signals:  # the user waits, but give the tests a moment to remove their temporary files
        if os.name != "nt":  # on Windows, Ctrl+C reaches the tests too
            kill_group(process, signal.SIGINT)
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(3)
    if os.name != "nt":
        kill_group(process, signal.SIGKILL)
    elif process.poll() is None:  # taskkill finds the children through their parent, so only while that one runs
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True)
        process.kill()  # does nothing after a taskkill that worked
    process.wait()


def kill_group(process, number):
    # Mostly the tests ended and left no process. macOS answers PermissionError when only ended ones are left.
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(process.pid, number)


# The stop signals that came. A handler that raised could break off `Popen`, or the clean-up after an earlier
# signal, and leave the tests running. So it only takes a note, which every worker reads.
stop_signals = []


def exit_if_stopped():
    if stop_signals:
        sys.exit(128 + stop_signals[0])


def note_signal(number, _frame):
    stop_signals.append(number)


def require_passing(tree, test_modules, timeout):
    """Stop the script when the tests fail before any mutant is made."""

    outcome = tests_fail(tree, test_modules, timeout)
    named = " ".join(test_modules) or "the whole suite"
    if outcome == "timeout":
        sys.exit(f"The tests did not end within {timeout} seconds on the unchanged source ({named}): "
                 "give a longer --timeout or fewer --workers.")
    if outcome:
        sys.exit(f"The tests fail on the unchanged source ({named}): {outcome}. Fix them first. "
                 "When they pass on their own, give fewer --workers.")


def time_limit(seconds):
    """The limit of a mutant's run, from the seconds that its tests took without a mutant."""

    return min(LIMIT_CEILING, max(LIMIT_FLOOR, LIMIT_FACTOR * seconds))


def run_mutant(tree, path, site, test_modules, timeout):
    original = path.read_bytes()  # bytes, so that the line endings come back too
    path.write_text(mutate(path.read_text(encoding="utf-8"), site), encoding="utf-8")
    try:
        return tests_fail(tree, test_modules, timeout)
    finally:
        path.write_bytes(original)


def as_finished(pool, function, jobs):
    """Run the function on every job in the pool, and yield each job with its result when it is done."""

    futures = {pool.submit(function, job): job for job in jobs}
    pending = set(futures)
    while pending:
        # On Windows, a signal handler runs only when the wait ends, so the wait is short.
        done, pending = wait(pending, 0.1, FIRST_COMPLETED)
        exit_if_stopped()  # before the results: on Windows, Ctrl+C also fails the tests themselves
        for future in [future for future in futures if future in done]:
            yield futures[future], future.result()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("modules", nargs="+", help="source files, relative to the repository root")
    parser.add_argument("--since", type=commit_id, metavar="COMMIT",
                        help="test only the lines that differ between this commit and the working tree "
                             "(default: sample the whole file)")
    parser.add_argument("--per-module", type=int,
                        help="mutants per module (default 12; with --since, every place)")
    parser.add_argument("--seed", type=int, default=1, help="which sites are sampled (default 1)")
    parser.add_argument("--part", type=part_of, default=(1, 1), metavar="K/N",
                        help="test only part K of N of the places, to spread them over N runs")
    parser.add_argument("--workers", type=int, default=1, metavar="N",
                        help="test N mutants at the same time (default 1); too much load can push a test "
                             "past a time limit, which counts as killed")
    parser.add_argument("--quick", action="store_true",
                        help="do not rerun a survivor against the whole suite")
    parser.add_argument("--timeout", type=int,
                        help="seconds per test run (default: 5 times the run without a mutant, at least 60, at most "
                             "300); a timeout counts as killed, and its line says TIMEOUT")
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("--workers must be at least 1")
    if args.per_module is None and args.since is None:
        args.per_module = 12

    # Windows cannot delete the folder of a process that still runs; the results stand all the same.
    with tempfile.TemporaryDirectory(prefix="wizsat-mutants-", ignore_cleanup_errors=True) as folder:
        tree = Path(folder).resolve() / "1"  # the copies of the other workers go next to it
        tree.mkdir()
        copy_tree(tree)
        sample(tree, args)


def sample(tree, args):
    """Run the tests of the copy `tree` against the sampled mutants, and print each result."""

    paths = [(tree / name).resolve() for name in args.modules]
    for name, path in zip(args.modules, paths):
        if not path.is_file() or not path.is_relative_to(tree):  # an absolute path or a link can lead out of the copy
            sys.exit(f"{name} is not a file of the repository, relative to its root (an ignored file is not copied).")
    sources = {}
    for name, path in zip(args.modules, paths):  # all of them now: a bad file must not end a run that takes hours
        try:
            sources[path] = path.read_text(encoding="utf-8")
            ast.parse(sources[path], filename=name)
        except (SyntaxError, ValueError) as exc:  # ValueError: bytes that are not UTF-8, or a NUL byte
            sys.exit(f"{name} cannot be read as UTF-8 Python source: {exc}")
    paths = list(sources)  # each file once
    if args.part[1] > 1:  # the parts depend on the order; without them, it stays as given, as in older samples
        paths.sort()
    changes = {}
    if args.since is not None:  # asked now: an edit during the run would move the lines away from those of the copy
        changes = {path: changed_lines(args.since, path.relative_to(tree), sources[path]) for path in paths}

    part, parts = args.part
    earlier = 0  # places of the files before this one: the parts are even over all files together
    jobs = []
    for path in paths:
        relative = path.relative_to(tree)
        sites = mutation_sites(sources[path], each_operator=args.since is not None)
        if args.since is not None:
            changed = changes[path]
            sites = [site for site in sites if is_changed(site, changed)]
            print(f"{relative}: {len(sites)} places for a mutant in the {len(changed)} lines "
                  f"changed since {args.since[:10]}", flush=True)
        random.Random(args.seed).shuffle(sites)
        sites = sites[:args.per_module]
        chosen = sites[(part - 1 - earlier) % parts::parts]
        earlier += len(sites)
        if chosen:
            test_modules = tuple(tests_importing(tree, relative))
            jobs += [(path, test_modules, site) for site in chosen]

    outcomes = []
    unchecked = 0  # survivors that --quick did not run against the whole suite
    with contextlib.closing(try_mutants(tree, jobs, args)) as results:  # a print that fails must stop the workers
        for (path, test_modules, site), outcome in results:
            outcomes.append(outcome)
            unchecked += args.quick and bool(test_modules) and not outcome
            label = "TIMEOUT " if outcome == "timeout" else "killed  " if outcome else "SURVIVED"
            line = site[1] if args.since is None else min(changes[path].intersection(site[4]))
            text = sources[path].split("\n")[line - 1].strip()[:90]  # splitlines() also splits at a form feed
            if site[0] == "drop":  # a line can hold several conditions
                text = f"`{site[3][3][:60]}` from: {text}"
            elif site[0] == "call":  # the changed line can be an argument: show the whole statement
                text = site[3][:90]
            if outcome and outcome != "timeout":
                text = f"{text}  <- {outcome}"
            print(f"{label} {path.relative_to(tree)}:{line} {site[0]:8} {text}", flush=True)

    total = len(outcomes)
    if parts > 1:
        print(f"\npart {part}/{parts}: {total} of {earlier} places")
    if total:
        survived = outcomes.count(None)
        late = f", {outcomes.count('timeout')} of them by the timeout" if "timeout" in outcomes else ""
        print(f"\n{total - survived} of {total} mutants killed ({100 * (total - survived) // total}%){late}, "
              f"{survived} survived")
    if unchecked:
        print(f"--quick: {unchecked} of the survivors did not run against the whole suite, "
              "only against the test files that import their module.")


def try_mutants(tree, jobs, args):
    """
    Yield each job (file, its test modules, place) with what `tests_fail` says about its mutant.

    Each worker holds one copy of the tree at a time, so no test sees the mutant of another worker.
    """

    if not jobs:
        return
    workers = min(args.workers, len(jobs))
    trees = SimpleQueue()
    trees.put(tree)
    for number in range(2, workers + 1):  # of the first copy: the working tree can change meanwhile
        trees.put(shutil.copytree(tree, tree.with_name(str(number)), symlinks=True))
    limits = {}  # by copy and file (None: the whole suite), once its tests passed without a mutant

    def check(copy, file, test_modules):
        # In each copy, because an earlier mutant can leave files behind in it that fail a test.
        if (copy, file) not in limits:
            start = time.monotonic()
            require_passing(copy, test_modules, LIMIT_CEILING if args.timeout is None else args.timeout)
            took = time.monotonic() - start
            limits[copy, file] = time_limit(took) if args.timeout is None else args.timeout
        return limits[copy, file]

    def verdict(job):
        path, test_modules, site = job
        copy = trees.get()
        try:
            target = copy / path.relative_to(tree)
            limit = check(copy, path, test_modules)  # no test modules: the whole suite
            outcome = run_mutant(copy, target, site, test_modules, limit)
            if outcome or not test_modules or args.quick:
                return outcome
            return run_mutant(copy, target, site, (), check(copy, None, ()))
        finally:
            trees.put(copy)

    with ThreadPoolExecutor(workers) as pool:
        try:
            yield from as_finished(pool, verdict, jobs)
        except BaseException:  # also when the caller fails: leaving the pool waits for all its work
            stop_signals.append(signal.SIGTERM)
            pool.shutdown(wait=False, cancel_futures=True)
            raise


if __name__ == "__main__":
    # The tests run in a session of their own, so no key press, closed terminal or `timeout` command reaches them.
    for signal_name in ("SIGINT", "SIGTERM", "SIGHUP", "SIGQUIT"):
        number = getattr(signal, signal_name, None)  # Windows has only the first two
        if number is not None and signal.getsignal(number) != signal.SIG_IGN:  # `nohup` makes the script ignore it
            signal.signal(number, note_signal)
    main()
