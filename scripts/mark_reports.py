"""
The reports of scripts/compare_solvers.py: the pilot report, the pass mark reports, the screen report and the
result tables.

A report only formats rows that a result file already holds. It changes no number that a run measures,
so its functions and its thresholds live here, in a file that code_sha256() does not hash: the hash takes
scripts/compar*.py, and an edit of a report must not stop an unfinished measurement (#971). The marks that
decide when a run stops early (MARK_RULES and _lost_check) stay in scripts/compare_solvers.py.
"""

from __future__ import annotations

import math
import statistics
from typing import Any

from sat_core.models import STATUS_ERROR, STATUS_SAT, STATUS_UNKNOWN, STATUS_UNSAT
from sat_core.solver_registry import INTERPRETERS, SIMPLIFY_VALUES_FIELD, get_solver, simplify_switches
from scripts import compare_solvers
from scripts.compare_solvers import (
    CADICAL, CHECKS, CPP, LEAST_FORMULAS, MARK_RULES, ORIGINAL, PASSES, PILOT_LIMIT_SECONDS, REFERENCE_SOLVERS, SIMPLIFY_SETTINGS, Change, Rule,
    _change, _conflicts, _finished, _gain, _key, _lost_check, _measured_again, _par2, _pilot_sizes, _same_run, _seconds, _solved, _simplify_checks,
    _simplify_run, _table_runs, full_runs, mark_runs, mark_seeds, median_rows, pilot_runs, simplify_families, simplify_runs,
)
from scripts.comparison_set import LIMIT_SECONDS, Entry

# The thresholds of the reports, outside the code_sha256() hash (#971).
ESTIMATE_LIMITS = (30, 60, 120)
# The full run, as docs/plans/solver-techniques.md describes it.
FORMULA_VERSIONS = 3  # the original, simplified by CaDiCaL, simplified by WizSAT
MOST_FORMULAS = 50
TRIVIAL_SECONDS = 0.1  # a family solved faster than this gets another size: such a time says little
TIME_PER_CONFLICT_LIMIT = 0.05
CLEARLY_SLOWER = 0.05
CLEARLY_SLOWER_SECONDS = 0.1  # and by this much per run on average: a win on a hard formula is worth some milliseconds on an easy one (owner, 2027-01-01)
SIMPLIFY_RULE = Rule("time", 0.1, limits_time_per_conflict=False)
# The result tables.
TABLE_SOLVERS = ("dpll", "cdcl", "walksat", "probsat", "minisat22", "cadical195")  # their order in a table
REFERENCE_NAMES = {"minisat22": "MiniSat", "cadical195": "CaDiCaL"}
VERSION_NAMES = {ORIGINAL: "original", CADICAL: "simplified by CaDiCaL"}
CPP_WORDS = "written in C or C++"  # in every table with a time of a reference solver (the plan, "MUST NOT" 3)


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
                            files = len(compare_solvers.MAIN_SET[family])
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
        for family, entries in compare_solvers.MAIN_SET.items():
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
        queens = compare_solvers.QUEENS_SET[solver]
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
    for family, entries in compare_solvers.MAIN_SET.items():
        names = {entry.name for entry in entries}
        found = [by_run[key] for run in compare_solvers.screen_runs(option) if run.entry.name in names and (key := _key(run.identity)) in by_run]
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


def _solver_row(row: dict[str, Any]) -> tuple[str, str, tuple[tuple[str, Any], ...], str]:
    """The line of a table that a run belongs to: version, solver, the options that it changes, interpreter."""

    run = row["run"]
    options = tuple(sorted((name, value) for name, value in run["options"].items() if name != "random_seed"))
    return run.get("version", ORIGINAL), run["solver"], options, run["interpreter"]


def _line_order(line: tuple[str, str, tuple[tuple[str, Any], ...], str]) -> tuple[Any, ...]:
    version, solver, options, interpreter = line
    # CDCL with its new options off stands before the defaults, and CaDiCaL as shipped before the one set up like CDCL.
    later = bool(options) if solver == "cadical195" else not options
    return version != ORIGINAL, TABLE_SOLVERS.index(solver), later, options, (*INTERPRETERS, CPP).index(interpreter)


def _line_name(solver: str, options: tuple[tuple[str, Any], ...], interpreter: str, versions: dict[str, str]) -> str:
    if interpreter == CPP:
        setup = "" if solver != "cadical195" else ", set up like CDCL" if options else ", as shipped"
        return f"{REFERENCE_NAMES[solver]} {versions[solver]}{setup} ({CPP_WORDS})"
    changed = "".join(f", {name} {('off', 'on')[value] if isinstance(value, bool) else value}" for name, value in options)
    changed = changed or (", the defaults" if solver == "cdcl" else "")
    return f"{get_solver(solver).title}{changed}, {'CPython' if interpreter == 'python' else 'PyPy'}"


def _median(values: list[float | None]) -> float | None:
    known = [value for value in values if value is not None]
    return statistics.median(known) if known else None


def _number(value: float | None, digits: int) -> str:
    """An unknown value is an empty cell, never zero."""

    return "" if value is None else f"{value:.{digits}f}"


def _time(seconds: float | None) -> str:
    """Three decimals; a measured time below them is not shown as zero."""

    return "<0.001" if seconds is not None and seconds < 0.0005 else _number(seconds, 3)


def _not_final(rows: list[dict[str, Any]], limit: float) -> list[str]:
    """A line that says how many runs of the full run, or of --one-each, the rows do not hold; nothing when they hold all."""

    done = {_key(row["run"]) for row in rows}
    # As compare(): a run that did not finish in the first pass has no later pass.
    once = {_same_run(row["run"]) for row in rows if "pass" not in row["run"] and not _measured_again(row, limit)}
    one_each = done <= {_key(run.identity) for run in full_runs(True)}
    missing = sum(_key(run.identity) not in done and not (run.repeat > 1 and _same_run(run.identity) in once) for run in full_runs(one_each))
    if not missing:
        return []
    name = "one-each run" if one_each else "full run"
    return [f"Not final: {missing} run{'s' if missing > 1 else ''} of the {name} {'are' if missing > 1 else 'is'} missing."]


def _family_tables(
    families: dict[str, tuple[Entry, ...]], kept: list[dict[str, Any]], limit: float, versions: dict[str, str], title: str = ""
) -> tuple[list[str], list[str], list[str]]:
    """
    For each family that has rows: the lines of its table and of its memory table, and its line of the table of
    the time to simplify. `title` stands before the name of the family in each heading.
    """

    family_of = {entry.name: family for family, entries in families.items() for entry in entries}
    lines = sorted({_solver_row(row) for row in kept}, key=_line_order)
    main: list[str] = []
    memory: list[str] = []
    simplifying: list[str] = []
    for family, entries in families.items():
        found: dict[tuple[str, str, tuple[tuple[str, Any], ...], str], list[dict[str, Any]]] = {}
        seconds: dict[str, float] = {}  # formula -> the time to simplify it, the same in all its rows
        for row in kept:
            if family_of[row["run"]["formula"]] == family:
                found.setdefault(_solver_row(row), []).append(row)
                if row.get("simplify_seconds") is not None:
                    seconds[row["run"]["formula"]] = row["simplify_seconds"]
        if not found:
            continue
        main += ["", f"### {title}{family}", "", "| Solver | Version | Solved | Solved by simplifying | Median time, s | PAR-2, s | Median conflicts or flips |", "|" + "---|" * 7]
        memory += ["", f"### Memory: {title}{family}", "", "| Solver | Version | Runs with a number | Median peak, MiB | Median added by the solver, MiB |", "|" + "---|" * 5]
        has_solution = any(entry.status == STATUS_SAT for entry in entries)
        for line in lines:
            version, solver, options, interpreter = line
            local = interpreter != CPP and not get_solver(solver).complete
            start = f"| {_line_name(solver, options, interpreter, versions)} | {VERSION_NAMES[version]} |"
            if local and not has_solution:
                main.append(start + " - |" * 5)
                memory.append(start + " - |" * 3)
                continue
            if line not in found:
                continue
            # No solver started where simplifying solved the formula, so such a run is counted apart.
            ran = [row for row in found[line] if not row.get("solved_by_simplifying")]
            by_simplifying = "-" if version == ORIGINAL else str(len(found[line]) - len(ran))
            solved = [row for row in ran if _solved(row, limit)]
            par2 = statistics.fmean(_par2(row, limit) for row in ran) if ran else None
            count = _median([row["stats"].get("flips" if local else "conflicts") for row in solved])
            main.append(
                f"{start} {len(solved)}/{len(ran)} | {by_simplifying} | {_time(_median([row['elapsed'] for row in solved]))} | "
                f"{_time(par2)} | {_number(count, 0 if count is None or count == int(count) else 1)} |"
            )
            known = [row["stats"] for row in ran if row["stats"].get("peak_memory_mb") is not None]
            added = [stats["peak_memory_mb"] - stats["baseline_memory_mb"] for stats in known if stats.get("baseline_memory_mb") is not None]
            memory.append(f"{start} {len(known)}/{len(ran)} | {_number(_median([stats['peak_memory_mb'] for stats in known]), 1)} | {_number(_median(added), 1)} |")
        if seconds:
            simplifying.append(f"| {family} | {len(seconds)} | {_time(statistics.median(seconds.values()))} |")
    return main, memory, simplifying


def tables_report(rows: list[dict[str, Any]], limit: float, versions: dict[str, str]) -> str:
    """
    For each family: the main table and the memory table, and the table of the time to simplify. DPLL stands
    apart, with CDCL (the defaults), on the small set.

    Each run counts once, with the pass of the median time (median_rows).
    `versions` are the reference solvers that made the rows, as the header of the file names them.
    """

    versions = {**REFERENCE_SOLVERS, **versions}
    main_names = {entry.name for entries in compare_solvers.MAIN_SET.values() for entry in entries}
    small_names = {entry.name for entries in compare_solvers.SMALL_SET.values() for entry in entries}
    medians = median_rows(rows)
    kept = [row for row in medians if row["run"]["formula"] in main_names and row["run"]["solver"] != "dpll"]
    # The two sets share Clique formulas, so its CDCL runs count here only with its new options on, and only beside a run of DPLL.
    by_dpll = {row["run"]["formula"] for row in medians if row["run"]["solver"] == "dpll" and row["run"]["formula"] in small_names}
    apart = [
        row
        for row in medians
        if row["run"]["formula"] in by_dpll and (row["run"]["solver"] == "dpll" or (row["run"]["solver"] == "cdcl" and not row["run"]["options"]))
    ]
    if not kept and not apart:
        raise compare_solvers.ComparisonError("The file holds no run of the main set or of DPLL, so there is no table.")

    main, memory, simplifying = _family_tables(compare_solvers.MAIN_SET, kept, limit, versions)
    small, small_memory, small_simplifying = _family_tables(compare_solvers.SMALL_SET, apart, limit, versions, "Small set: ")

    def time_table(title: str, lines: list[str]) -> list[str]:
        if not lines:
            return []
        head = f"| Family | Formulas | Median time to simplify with CaDiCaL {versions['cadical195']} ({CPP_WORDS}), s |"
        return ["", f"## {title}", "", "This time is not a part of any time above.", "", head, "|---|---|---|", *lines]

    if memory:
        memory = ["", "## Memory", "", "The peak of the solver process, and how much of it the solver added to the formula and the interpreter.", *memory]
    if small:
        why = (
            "DPLL learns no clauses, so it would reach the limit on most formulas above. It runs on a small set, with CDCL (the defaults) "
            "on the same formulas. They are smaller ones, but Clique takes the first ten formulas from above."
        )
        small = ["", "## DPLL on the small set", "", why, *small, *small_memory, *time_table("Time to simplify the small set", small_simplifying)]
    errors = len({id(row) for row in (*kept, *apart) if row["status"] == STATUS_ERROR})  # a CDCL run of Clique is in both
    notes = _not_final(rows, limit)
    if errors:
        notes.append(f"{errors} run{'s' if errors > 1 else ''} ended as ERROR. Such a run counts as unsolved.")
    return "\n".join(
        [
            f"## Results (limit {limit:g} s)",
            "",
            *(line for note in notes for line in (note, "")),
            "Solved: the runs with an answer, out of the runs that a solver did. Median time and median conflicts or flips: over the solved runs.",
            f"PAR-2: the mean time of the runs that a solver did, where a run without an answer counts as {2 * limit:g} s.",
            "WalkSAT and ProbSAT run only on the formulas of a family that have a solution.",
            "Where simplifying solved formulas, the two versions of a family cover other runs, so compare solvers within one version.",
            'An empty cell: the value is not known. "-": there is no such run.',
            *main,
            *memory,
            *time_table("Time to simplify", simplifying),
            *small,
        ]
    )
