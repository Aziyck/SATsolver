import csv
import dataclasses
import io
import itertools
import json
import os
import sys
import time
import unittest
from multiprocessing import get_context
from pathlib import Path
from unittest import mock

from sat_core.benchmark import (
    DPLL_FALLBACK_RULE,
    case_from_row,
    display_params,
    limits_for,
    parse_cases,
    parse_request,
    run_benchmark,
)
from sat_core.export import rows_to_csv
from sat_core import solver_registry
from sat_core.params import ParamError, ParamField
from sat_core.seeds import SEED_LIMIT, solver_run_seed
from sat_core.solver_registry import get_solver
from sat_core.presets import all_presets, get_preset
from sat_core.cnf_features import CNF_FEATURES_VERSION, cnf_features
from sat_core.jobs import benchmark_job
from problems import get_problem
from sat_core.runtime import (
    EVENT_CANCELLED,
    EVENT_CNF_FEATURES,
    EVENT_PLAN,
    EVENT_PROGRESS,
    EVENT_RESULT,
    EVENT_LOG,
    EVENT_ROW,
    RunToken,
)


def shared_token():
    """A job's token as run_job makes it: other processes read the time of the Skip (JobManager._start)."""
    return RunToken(skip_time=get_context("spawn").Value("d", 0.0, lock=False))


def skip_when(token, pressed):
    """An event callback that presses Skip at the first event for which `pressed` is true."""
    waiting = [True]

    def on_event(event):
        if waiting and pressed(event):
            waiting.clear()
            token.skip()

    return on_event


def case_starts(event):
    """True for the first log line of a case."""
    return event.type == EVENT_LOG and event.message.startswith("[")


def request(**overrides):
    base = {
        "problems": ["n_queens"],
        "segments": [{"size": "4, 5"}],
        "solvers": [{"solver": "cdcl"}],
        "repeats": 1,
        "timeout": 30,
    }
    base.update(overrides)
    return base


class PlanTests(unittest.TestCase):
    def test_grid_times_repeats_times_solvers(self):
        plan = parse_request(request(repeats=3, solvers=["cdcl", "dpll"]))

        self.assertEqual(len(plan.cases), 6)
        self.assertEqual(plan.total_runs, 12)
        self.assertEqual([case.label for case in plan.cases[:3]], ["n=4", "n=4", "n=4"])

    def test_segments_describe_non_rectangular_grids(self):
        plan = parse_request(
            request(
                problems=["random_3sat"],
                segments=[
                    {"variables": "20, 30", "ratio": "3, 4", "seed": "1..2"},
                    {"variables": "40", "ratio": "4", "seed": 1},
                ],
            )
        )

        self.assertEqual(len(plan.cases), 9)
        self.assertEqual([case.segment for case in plan.cases].count(1), 1)

    def test_every_repeat_keeps_the_parameters_of_its_case(self):
        plan = parse_request(request(problems=["random_3sat"], segments=[{"variables": 20, "seed": "5, 6"}], repeats=3))

        self.assertEqual([(case.params["seed"], case.repeat) for case in plan.cases], [(5, 1), (5, 2), (5, 3), (6, 1), (6, 2), (6, 3)])
        self.assertEqual(len({case.label for case in plan.cases}), 2)

    def test_blank_seed_uses_the_request_seed(self):
        plan = parse_request(request(problems=["random_3sat"], segments=[{"variables": 20, "seed": ""}], seed=42))

        self.assertEqual(plan.cases[0].params["seed"], 42)
        self.assertEqual(plan.seed, 42)

    def test_graph_suite_shares_graphs_and_groups_cases(self):
        plan = parse_request(
            request(
                problems=["clique", "independent_set", "graph_coloring"],
                segments=[{"nodes": 8, "probability": 0.4, "target": "2, 3", "colors": 3, "seed": "1..2"}],
            )
        )

        self.assertEqual(len(plan.cases), 10)
        self.assertEqual(
            [case.problem for case in plan.cases[:5]],
            ["clique", "clique", "independent_set", "independent_set", "graph_coloring"],
        )
        rows = run_benchmark(plan)
        graphs = {}
        for row in rows:
            graphs.setdefault(row.params["seed"], set()).add((row.params["nodes"], row.params["probability"]))
        self.assertEqual(len(rows), 10)

    def test_same_solver_twice_gets_distinct_labels(self):
        plan = parse_request(
            request(solvers=[{"solver": "cdcl", "options": {"branching": "moms"}}, {"solver": "cdcl"}, {"solver": "cdcl"}])
        )

        self.assertEqual([solver.label for solver in plan.solvers], ["CDCL (branching=MOMS)", "CDCL (defaults)", "CDCL (defaults) #2"])

    def test_a_negative_benchmark_seed_is_refused_but_a_stored_one_still_rebuilds(self):
        # #665: it ran, and then the Solve page refused the seed of its rows.
        raw = request(problems=["random_3sat"], segments=[{"variables": 20, "seed": ""}], seed=-5)
        with self.assertRaises(ParamError) as caught:
            parse_request(raw)
        self.assertEqual(caught.exception.errors, {"seed": "must be a non-negative integer"})
        self.assertEqual(parse_request({**raw, "seed": 0}).cases[0].params["seed"], 0)
        # The case view and the CNF export of a job stored before the check read its request with validate=False.
        self.assertEqual(parse_cases(raw, validate=False)[0].params["seed"], -5)

    def test_invalid_requests_name_the_field(self):
        checks = [
            (request(problems=[]), "problems"),
            (request(problems=["sudoku", "clique"]), "problems"),
            (request(solvers=[]), "solvers"),
            (request(solvers=[{"solver": "cdcl", "options": {"branching": "x"}}]), "solvers.0.options.branching"),
            (request(segments=[{"size": "0"}]), "segments.0.size"),
            (request(segments=[{"colors": 3}]), "segments.0.colors"),
            (request(repeats=0), "repeats"),
            *((request(**{key: float("inf")}), key) for key in ("repeats", "workers", "seed")),
            (request(rules=[{"solver": "dpll", "action": "skip", "min_variables": float("inf")}]), "rules.0.min_variables"),
            (request(rules=[{"solver": "dpll", "action": "cap"}]), "rules.0.seconds"),
            (request(timeout="soon"), "timeout"),
            *((request(timeout=value), "timeout") for value in ("inf", "nan", float("inf"), float("nan"), 10**400)),
            *(
                (request(rules=[{"solver": "dpll", "action": "cap", "seconds": value}]), "rules.0.seconds")
                for value in ("inf", "nan", float("inf"), float("nan"), 10**400)
            ),
        ]
        for raw, key in checks:
            with self.subTest(key=key, raw=raw):
                with self.assertRaises(ParamError) as context:
                    parse_request(raw)
                self.assertIn(key, context.exception.errors)


class SimplifyTests(unittest.TestCase):
    """The request field `simplify`: every solver entry runs once per value (plan preprocessor, "Simplifying in a benchmark")."""

    SWITCHES = {
        "off": (False, False, False),
        "basic": (True, False, False),
        "probing": (True, True, False),
        "elimination": (True, False, True),
        "all": (True, True, True),
    }

    def switches(self, options):
        return tuple(options[name] for name in ("simplify", "simplify_probing", "simplify_elimination"))

    def test_one_entry_per_solver_and_value_with_its_switches_and_a_label_of_its_own(self):
        plan = parse_request(request(simplify=["off", "basic", "all"], solvers=["cdcl", "dpll"]))
        values = [("cdcl", "off"), ("cdcl", "basic"), ("cdcl", "all"), ("dpll", "off"), ("dpll", "basic"), ("dpll", "all")]
        self.assertEqual([(run.solver, self.switches(run.options)) for run in plan.solvers], [(key, self.SWITCHES[value]) for key, value in values])
        self.assertEqual(
            [run.label for run in plan.solvers],
            ["CDCL, off", "CDCL, basic", "CDCL, basic + probing + elimination", "DPLL, off", "DPLL, basic", "DPLL, basic + probing + elimination"],
        )
        self.assertEqual((plan.total_runs, plan.summary()["runs"]), (12, 12))

    def test_every_value_sets_its_switches_and_one_value_adds_nothing_to_the_label(self):
        for value, switches in self.SWITCHES.items():
            with self.subTest(value=value):
                [run] = parse_request(request(simplify=[value])).solvers
                self.assertEqual((run.label, self.switches(run.options)), ("CDCL", switches))

    def test_the_labels_stay_distinct(self):
        self.assertFalse([choice.label for choice in solver_registry.SIMPLIFY_VALUES_FIELD.choices if ", " in choice.label])
        solvers = [{"solver": "cdcl", "label": "A"}, {"solver": "dpll", "label": "A, off"}, {"solver": "cdcl", "label": "A, off, off"}]
        labels = [run.label for run in parse_request(request(simplify=["off", "basic"], solvers=solvers)).solvers]
        self.assertEqual(len(set(labels)), 6, labels)
        moms = {"solver": "cdcl", "options": {"branching": "moms"}}
        labels = [run.label for run in parse_request(request(simplify=["off", "basic"], solvers=["cdcl", moms])).solvers]
        self.assertEqual(labels, ["CDCL (defaults), off", "CDCL (defaults), basic", "CDCL (branching=MOMS), off", "CDCL (branching=MOMS), basic"])

    def test_the_saved_request_keeps_the_field_and_gives_the_same_plan_again(self):
        # The workers, Rerun and "Edit as new" read the saved request.
        plan = parse_request(request(simplify=["all", "off", "all"], solvers=["cdcl", "dpll"], seed=1))
        self.assertEqual(plan.normalized["simplify"], ["all", "off"])
        self.assertEqual([entry["label"] for entry in plan.normalized["solvers"]], ["CDCL", "DPLL"])
        # The ticks are the one place for the switches.
        self.assertFalse([name for entry in plan.normalized["solvers"] for name in entry["options"] if name.startswith("simplify")])
        again = parse_request(plan.normalized)
        self.assertEqual((again.solvers, again.normalized), (plan.solvers, plan.normalized))

    def test_a_request_without_the_field_does_not_simplify_and_its_rows_have_no_new_key(self):
        # A solver whose own default is on (PRE-8): an older benchmark keeps its results.
        on = dataclasses.replace(get_solver("cdcl").fields[0], default=True)
        spec = dataclasses.replace(get_solver("cdcl"), fields=(on, *get_solver("cdcl").fields[1:]))
        with mock.patch.dict(solver_registry._SOLVERS, {"cdcl": spec}):
            for solvers in (["cdcl"], [{"solver": "cdcl"}], [{"solver": "cdcl", "options": {"branching": "moms"}}]):
                plan = parse_request(request(solvers=solvers))
                self.assertIs(plan.solvers[0].options["simplify"], False)
        for raw in (request(), request(simplify=None)):
            plan = parse_request(raw)
            self.assertNotIn("simplify", plan.normalized)
            for row in run_benchmark(plan):
                self.assertNotIn("solver_options", row.to_dict())
                self.assertFalse([name for name in row.stats if name.startswith("simplif")])
        # A switch in an entry still counts there.
        [run] = parse_request(request(solvers=[{"solver": "cdcl", "options": {"simplify": True}}])).solvers
        self.assertEqual(self.switches(run.options), (True, True, True))

    def test_best_is_the_measured_default_of_each_solver_and_an_equal_value_runs_once(self):
        specs = {key: dataclasses.replace(get_solver(key), simplify=on, simplify_setting=setting) for key, on, setting in (("cdcl", True, "probing"), ("dpll", False, "elimination"))}
        with mock.patch.dict(solver_registry._SOLVERS, specs):
            def runs(*values):
                return [(run.label, self.switches(run.options)) for run in parse_request(request(simplify=list(values), solvers=["cdcl", "dpll"])).solvers]

            self.assertEqual(runs("best"), [("CDCL", self.SWITCHES["probing"]), ("DPLL", self.SWITCHES["off"])])
            self.assertEqual(
                runs("off", "basic", "best"),
                [
                    ("CDCL, off", self.SWITCHES["off"]),
                    ("CDCL, basic", self.SWITCHES["basic"]),
                    ("CDCL, best for each solver", self.SWITCHES["probing"]),
                    ("DPLL, off (best for each solver)", self.SWITCHES["off"]),
                    ("DPLL, basic", self.SWITCHES["basic"]),
                ],
            )
            # The order of the ticks does not matter for the label.
            self.assertEqual(runs("best", "probing")[0][0], "CDCL, basic + probing (best for each solver)")
            plan = parse_request(request(simplify=["off", "best"], solvers=["dpll"]))
            self.assertEqual((len(plan.solvers), plan.normalized["simplify"]), (1, ["off", "best"]))
            self.assertEqual({row.solver_label for row in run_benchmark(plan)}, {"DPLL, off (best for each solver)"})

    def test_wrong_values_are_refused(self):
        for value in ([], ",", ["off", "turbo"], [["off"]], {"off": True}, "", 3):
            with self.subTest(value=value), self.assertRaises(ParamError) as caught:
                parse_request(request(simplify=value))
            self.assertEqual(list(caught.exception.errors), ["simplify"])

    def test_a_switch_in_an_entry_is_refused_beside_the_field(self):
        entry = {"solver": "cdcl", "options": {"simplify_probing": True}}
        with self.assertRaises(ParamError) as caught:
            parse_request(request(simplify=["basic"], solvers=["dpll", entry]))
        self.assertEqual(list(caught.exception.errors), ["solvers.1.options.simplify_probing"])

    def test_the_limit_on_runs_counts_the_values(self):
        cases = {"segments": [{"size": "4..8"}], "repeats": 10}  # 50 cases
        with mock.patch("sat_core.benchmark.MAX_BENCHMARK_RUNS", 149):
            parse_request(request(**cases, simplify=["off", "basic"]))
            with self.assertRaises(ParamError):
                parse_request(request(**cases, simplify=["off", "basic", "all"]))

    def test_the_rows_keep_their_switches_the_original_size_and_the_statistics(self):
        raw = request(problems=["sudoku"], segments=[{}], simplify=["off", "basic", "all"], solvers=["cdcl", "walksat"], seed=1)
        rows = run_benchmark(parse_request(raw))
        self.assertEqual([row.index for row in rows], list(range(6)))
        self.assertEqual(len({(row.cnf_sha256, row.variables, row.clauses, row.size_variables) for row in rows}), 1)
        names = ("simplified_variables", "simplified_clauses", "simplify_seconds")
        for row, value in zip(rows, ["off", "basic", "all"] * 2, strict=True):
            with self.subTest(label=row.solver_label):
                self.assertEqual(self.switches(row.to_dict()["solver_options"]), self.SWITCHES[value])
                self.assertEqual([name in row.stats for name in names], [value != "off"] * 3)
                if value != "off":
                    self.assertLess(row.stats["simplified_clauses"], row.clauses)
        # The two entries of one solver differ in the switches only, so they share the seed of the case.
        self.assertEqual(len({row.solver_seed for row in rows if row.solver == "walksat"}), 1)

        table = list(csv.DictReader(io.StringIO(rows_to_csv(rows))))
        for name in names:
            self.assertEqual([line[name] != "" for line in table], [False, True, True] * 2)
        self.assertEqual({spec.key for spec in solver_registry.STAT_SPECS if spec.key in names and spec.chart}, {"simplify_seconds"})

    def test_a_skipped_run_and_a_failed_encoding_keep_the_switches_too(self):
        skip = [{"solver": "*", "action": "skip"}]
        failing = request(problems=["dimacs"], segments=[{"cnf": "p cnf 1 1\n1 0\n"}], simplify=["basic"])
        with mock.patch.object(type(get_problem("dimacs")), "build", side_effect=ValueError("broken")):
            [failed] = run_benchmark(parse_request(failing))
        for row in (*run_benchmark(parse_request(request(simplify=["basic"], rules=skip))), failed):
            self.assertIn(row.status, ("SKIPPED", "ERROR"))
            self.assertEqual(self.switches(row.solver_options), self.SWITCHES["basic"])

    def test_a_limit_rule_compares_the_original_size(self):
        # Basic decides this Sudoku, so nothing of its 729 variables is left.
        size = 729
        for minimum, status in ((size, "SKIPPED"), (size + 1, "SAT")):
            rules = [{"solver": "*", "action": "skip", "min_variables": minimum}]
            [row] = run_benchmark(parse_request(request(problems=["sudoku"], segments=[{}], simplify=["all"], rules=rules)))
            self.assertEqual((row.size_variables, row.status), (size, status))

    def test_the_workers_give_the_rows_of_a_sequential_run(self):
        plan = parse_request(request(simplify=["off", "all"], solvers=["cdcl", "dpll"], workers=2))
        parallel = run_benchmark(plan)
        sequential = run_benchmark(dataclasses.replace(plan, workers=1))

        def key(rows):
            return sorted((row.index, row.solver_label, row.status, row.stats.get("simplified_clauses"), str(row.solver_options)) for row in rows)

        self.assertEqual(len(parallel), 8)
        self.assertEqual(key(parallel), key(sequential))


class ParseCasesTests(unittest.TestCase):
    def test_cases_come_from_the_request_without_its_solvers(self):
        raw = request(segments=[{"size": "4, 5"}], repeats=2, solvers=[{"solver": "no_such_solver"}], rules="garbage")

        with self.assertRaises(ParamError):
            parse_request(raw)
        cases = parse_cases(raw)

        self.assertEqual([case.index for case in cases], [0, 1, 2, 3])
        self.assertEqual([case.params["size"] for case in cases], [4, 4, 5, 5])

    def test_parse_request_uses_the_same_cases(self):
        raw = request(problems=["random_3sat"], segments=[{"variables": 20, "ratio": "3, 4", "seed": ""}], repeats=2, seed=7)

        self.assertEqual(parse_cases(raw), parse_request(raw).cases)

    def test_the_cases_of_a_saved_request_do_not_change_with_its_solvers(self):
        raw = request(solvers=["cdcl", "dpll"])
        saved = parse_request(raw).normalized

        self.assertEqual(parse_cases(saved), parse_request(raw).cases)

    def test_a_graph_row_gives_its_own_case(self):
        segments = [
            {"graph_mode": "gnp", "nodes": "6, 7", "probability": "0.1..0.3:0.1", "seed": "", "symmetry_breaking": "on, off", "set_encoding": "slots, counter"},
            {"graph_mode": "gnd", "nodes": 6, "average_degree": 2, "seed": 3},
            {"graph_mode": "manual", "nodes": 5, "edges": "1-2, 2-3"},
        ]
        problems = ["graph_coloring", "independent_set", "clique", "hamiltonian_path"]
        for seed in (7, -5):  # a job stored before the check can have a negative benchmark seed
            for case in parse_cases(request(problems=problems, segments=segments, repeats=2, seed=seed), validate=False):
                spec = get_problem(case.problem)
                row = json.loads(json.dumps({"case_index": case.index, "problem": case.problem, "params": display_params(case.params, spec), "repeat": case.repeat, "case_label": case.label}))
                with self.subTest(row=row):
                    rebuilt = case_from_row(row)
                    self.assertEqual((rebuilt.problem, rebuilt.repeat, rebuilt.label), (case.problem, case.repeat, case.label))
                    self.assertEqual(spec.build(rebuilt.params).clauses, spec.build(case.params).clauses)

    def test_a_row_of_another_problem_does_not_hold_its_case(self):
        # Two pasted formulas without a name look the same in their rows.
        self.assertIsNone(case_from_row({"case_index": 0, "problem": "dimacs", "params": {"cnf": "14 chars"}, "repeat": 1, "case_label": ""}))

    def test_cases_listed_without_validation_keep_their_order(self):
        # The row view lists cases unchecked so it parses only one formula (#260); row indexes rely on the order.
        raw = request(problems=["random_3sat"], segments=[{"variables": "20, 30", "ratio": "3, 4", "seed": ""}], repeats=2, seed=7)
        self.assertEqual(parse_cases(raw, validate=False), parse_cases(raw))

        files = request(problems=["dimacs"], segments=[{"cnf": [{"name": "bad.cnf", "text": "not dimacs"}, {"name": "ok.cnf", "text": "p cnf 1 1\n1 0\n"}]}])
        with self.assertRaises(ParamError):
            parse_cases(files)
        self.assertEqual([case.params["cnf"]["name"] for case in parse_cases(files, validate=False)], ["bad.cnf", "ok.cnf"])

    def test_case_errors_are_raised_without_solvers_too(self):
        with self.assertRaises(ParamError) as context:
            parse_cases(request(segments=[{"size": "0"}]))
        self.assertIn("segments.0.size", context.exception.errors)

    def test_a_grid_over_the_run_limit_is_refused_while_expanding(self):
        with mock.patch("sat_core.benchmark.MAX_BENCHMARK_RUNS", 3):
            with self.assertRaises(ParamError) as context:
                parse_cases(request(segments=[{"size": "4, 5, 6, 7"}]))
        self.assertIn("_", context.exception.errors)


class RunLimitTests(unittest.TestCase):
    def test_the_run_limit_counts_every_solver(self):
        raw = request(segments=[{"size": "4, 5"}], solvers=["cdcl", "dpll"])
        with mock.patch("sat_core.benchmark.MAX_BENCHMARK_RUNS", 3):
            with self.assertRaises(ParamError) as context:
                parse_request(raw)
        self.assertIn("_", context.exception.errors)
        with mock.patch("sat_core.benchmark.MAX_BENCHMARK_RUNS", 4):
            self.assertEqual(parse_request(raw).total_runs, 4)


class RuleTests(unittest.TestCase):
    def test_caps_take_the_smallest_limit_and_skips_win(self):
        plan = parse_request(
            request(
                timeout=30,
                rules=[
                    {"solver": "dpll", "action": "cap", "min_variables": 100, "seconds": 10},
                    {"solver": "*", "action": "cap", "min_variables": 0, "seconds": 20},
                    {"solver": "dpll", "action": "skip", "min_variables": 500},
                ],
            )
        )

        self.assertEqual(limits_for(plan, "cdcl", 50)[:2], (False, 20))
        self.assertEqual(limits_for(plan, "dpll", 150)[:2], (False, 10))
        self.assertEqual(limits_for(plan, "dpll", 600)[0], True)

    def test_rules_apply_during_a_run(self):
        plan = parse_request(
            request(
                segments=[{"size": 5}],
                solvers=["cdcl", "dpll"],
                rules=[{"solver": "dpll", "action": "skip", "min_variables": 10}],
            )
        )
        rows = run_benchmark(plan)

        self.assertEqual([row.status for row in rows], ["SAT", "SKIPPED"])
        self.assertEqual(rows[1].rule, "skip DPLL when variables >= 10")

    def test_zero_cap_times_out(self):
        rows = run_benchmark(parse_request(request(segments=[{"size": 5}], rules=[{"solver": "cdcl", "action": "cap", "seconds": 0}])))

        self.assertEqual(rows[0].status, "TIMEOUT")
        self.assertEqual(rows[0].timeout, 0)


class PresetTests(unittest.TestCase):
    def test_random_3sat_preset_sizes(self):
        counts = {preset.key: preset.to_dict()["cases"] for preset in all_presets()}

        self.assertEqual(counts["3sat_planted"], 350)
        self.assertEqual(counts["3sat_forced_unsat"], 100)
        self.assertEqual(counts["3sat_mixed"], 270)

    def test_preset_seed_ranges(self):
        seeds = {case.params["seed"] for case in parse_request(get_preset("3sat_mixed").request).cases}
        self.assertEqual(seeds, set(range(1, 31)))

        plan = parse_request(get_preset("3sat_planted").request)
        seeds_300 = {case.params["seed"] for case in plan.cases if case.params["variables"] == 300}
        self.assertEqual(seeds_300, set(range(1, 11)))

    def test_preset_b_caps_dpll_at_150_and_skips_it_at_200(self):
        plan = parse_request(get_preset("3sat_forced_unsat").request)

        self.assertEqual(limits_for(plan, "dpll", 100)[:2], (False, 30))
        self.assertEqual(limits_for(plan, "dpll", 150)[:2], (False, 10))
        self.assertTrue(limits_for(plan, "dpll", 200)[0])
        self.assertEqual(limits_for(plan, "cdcl", 200)[:2], (False, 30))

    def test_dpll_fallback_cap_is_ten_seconds(self):
        self.assertEqual(DPLL_FALLBACK_RULE["seconds"], 10.0)
        plan = parse_request(get_preset("3sat_mixed").request)
        self.assertEqual(limits_for(plan, "dpll", 200)[:2], (False, 10))
        self.assertEqual(limits_for(plan, "walksat", 100)[:2], (False, 1))

    def test_the_heuristics_preset_repeats_its_random_entry_with_new_seeds(self):
        preset = get_preset("cdcl_heuristics")
        plan = parse_request(preset.request)
        self.assertEqual((len(plan.cases), plan.total_runs), (50, 200))
        self.assertEqual(
            {(case.params["seed"], case.repeat) for case in plan.cases},
            {(seed, repeat) for seed in range(1, 11) for repeat in range(1, 6)},
        )

        # One of its formulas is enough to see the seeds.
        rows = run_benchmark(parse_request({**preset.request, "segments": [{**preset.request["segments"][0], "seed": 1}]}))
        random_rows = [row for row in rows if row.solver_label == "CDCL random"]
        self.assertEqual([row.repeat for row in random_rows], [1, 2, 3, 4, 5])
        self.assertEqual(random_rows[0].solver_seed, 1)
        self.assertEqual(len({row.solver_seed for row in random_rows}), 5)
        self.assertEqual(len({row.cnf_sha256 for row in random_rows}), 1)

    def test_encoding_presets_compare_every_encoding_with_every_solver(self):
        keys = [
            f"encodings_{name}_{kind}"
            for name in ("queens", "sudoku", "hamiltonian", "graphs", "queens_implied", "sudoku_implied", "coloring")
            for kind in ("complete", "local")
        ]
        amo = ["pairwise", "sequential", "commander", "product", "binary"]
        implied = {"implied_clauses": ["off", "on"], "amo_encoding": ["pairwise", "sequential"]}
        compared = {
            "queens": {"amo_encoding": amo},
            "sudoku": {"amo_encoding": amo},
            "hamiltonian": {"amo_encoding": amo},
            "graphs": {"set_encoding": ["slots", "counter"]},
            "queens_implied": implied,
            "sudoku_implied": implied,
            "coloring": {"symmetry_breaking": ["off", "on"], "node_colors": ["exactly_one", "at_least_one"]},
        }
        # Cases of each preset: the sizes of docs/guide/benchmarking.md.
        COUNTS = dict(zip(keys, [20, 100, 50, 250, 100, 500, 120, 600, 20, 80, 120, 600, 240, 1200]))
        for key in keys:
            with self.subTest(preset=key):
                preset = get_preset(key)
                request = preset.request
                self.assertIn("encodings", preset.labels)
                local = key.endswith("_local")
                solvers = [(s["solver"], s.get("options", {}).get("random_seed")) for s in request["solvers"]]
                if local:
                    self.assertEqual(solvers, [("walksat", None), ("probsat", None)])
                else:
                    self.assertEqual(solvers, [("cdcl", None), ("dpll", None)])
                self.assertEqual(request["repeats"], 5 if local else 1)
                self.assertEqual(request["seed"], 1)  # the solver seeds of the runs derive from it
                self.assertIn(DPLL_FALLBACK_RULE, request["rules"])
                plan = parse_request(request)
                fields = compared[key.removeprefix("encodings_").rsplit("_", 1)[0]]
                for segment in range(len(request["segments"])):
                    cases = [c for c in plan.cases if c.segment == segment]
                    self.assertEqual(
                        {tuple(c.params[f] for f in fields) for c in cases}, set(itertools.product(*fields.values()))
                    )
                    if "seed" in cases[0].params:
                        self.assertEqual({c.params["seed"] for c in cases}, set(range(1, 6)))
                self.assertEqual(preset.to_dict()["cases"], COUNTS[key])

    def test_simplify_presets_tick_the_five_values_for_complete_and_local_solvers(self):
        five = ["off", "basic", "probing", "elimination", "all"]
        expected = [
            ("simplify_sudoku_complete", [("cdcl", None), ("dpll", None)], 1, 10, 100),
            ("simplify_sudoku_local", [("walksat", None), ("probsat", None)], 5, 50, 500),
        ]
        for key, solvers, repeats, cases, runs in expected:
            with self.subTest(preset=key):
                preset = get_preset(key)
                req = preset.request
                self.assertIn("simplify", preset.labels)
                self.assertEqual(req["problems"], ["sudoku"])
                self.assertEqual(req["simplify"], five)
                self.assertEqual([(s["solver"], s.get("options", {}).get("random_seed")) for s in req["solvers"]], solvers)
                self.assertEqual(req["repeats"], repeats)
                self.assertEqual(req["timeout"], 30)
                self.assertEqual(req["seed"], 1)
                self.assertIn(DPLL_FALLBACK_RULE, req["rules"])
                plan = parse_request(req)
                self.assertEqual(len(plan.solvers), 10)
                self.assertEqual((preset.to_dict()["cases"], preset.to_dict()["runs"]), (cases, runs))
                self.assertEqual({c.params["size"] for c in plan.cases}, {9, 16})
                self.assertEqual({c.params["givens"] for c in plan.cases}, {40})
                self.assertEqual({c.params["seed"] for c in plan.cases}, set(range(1, 6)))

    def test_every_preset_parses(self):
        for preset in all_presets():
            with self.subTest(preset=preset.key):
                self.assertGreater(preset.to_dict()["runs"], 0)


    def test_the_colors_per_node_preset_is_all_sat_and_shows_nodes_with_several_colors(self):
        rows = run_benchmark(parse_request(get_preset("coloring_colors_per_node").request))

        self.assertEqual(len(rows), 80)
        self.assertEqual({(row.status, row.verified) for row in rows}, {("SAT", True)})
        several = {
            (row.solver, row.params["node_colors"], row.params["nodes"], row.params["seed"])
            for row in rows
            if "extra_colors" in row.decoded
        }
        self.assertEqual({value for _, value, _, _ in several}, {"at_least_one"})
        self.assertEqual(
            {(nodes, seed) for solver, _, nodes, seed in several if solver == "cdcl"},
            {(nodes, seed) for nodes in (20, 50) for seed in range(1, 6)},
        )


class RunTests(unittest.TestCase):
    def test_a_row_too_long_with_its_extra_colors_keeps_the_coloring(self):
        params = {"graph_mode": "gnd", "nodes": 20, "average_degree": 4, "colors": 4, "seed": 1, "node_colors": "at_least_one"}
        plan = parse_request(request(problems=["graph_coloring"], segments=[params]))
        full = run_benchmark(plan)[0].decoded
        with mock.patch("sat_core.benchmark.MAX_ROW_DECODED_CHARS", len(json.dumps(full)) - 1):
            row = run_benchmark(plan)[0]

        self.assertIn("extra_colors", full)
        self.assertEqual(row.decoded, {key: value for key, value in full.items() if key != "extra_colors"})

    def test_events_and_rows(self):
        events = []
        rows = run_benchmark(parse_request(request(solvers=["cdcl", "walksat"])), event_callback=events.append)

        self.assertEqual(len(rows), 4)
        self.assertEqual(events[0].type, EVENT_PLAN)
        self.assertEqual(sum(1 for event in events if event.type == EVENT_ROW), 4)
        progress = [event for event in events if event.type == EVENT_PROGRESS]
        self.assertEqual((progress[-1].current, progress[-1].total), (4, 4))
        self.assertTrue(all(row.verified for row in rows if row.status == "SAT"))
        self.assertEqual(rows[0].expected, "SAT")

    def test_solver_errors_do_not_stop_the_benchmark(self):
        big_chain = {"cnf": {"name": "deep.cnf", "text": " 0\n".join(f"{2 * i + 1} {2 * i + 2}" for i in range(1500)) + " 0\n"}}
        plan = parse_request(
            request(
                problems=["dimacs"],
                segments=[{"cnf": [big_chain["cnf"], {"name": "small.cnf", "text": "1 0\n"}]}],
                solvers=["dpll", "cdcl"],
                timeout=None,
            )
        )
        # DPLL fails on the first case only.
        real = get_solver("dpll")

        def flaky(clauses, *args, **kwargs):
            if len(clauses) > 1:
                raise RecursionError("maximum recursion depth exceeded")
            return real.runner(clauses, *args, **kwargs)

        with mock.patch.dict(solver_registry._SOLVERS, {"dpll": dataclasses.replace(real, runner=flaky)}):
            rows = run_benchmark(plan)

        self.assertEqual([row.status for row in rows], ["ERROR", "SAT", "SAT", "SAT"])
        self.assertIn("recursion", rows[0].error)
        self.assertEqual(rows[0].params["cnf"], "deep.cnf")

    def test_encoding_errors_become_error_rows(self):
        plan = parse_request(request(problems=["clique"], segments=[{"nodes": 3, "target": 3, "seed": 1}]))
        plan.cases[0].params["target"] = 99  # bypasses validation, as a broken case would
        rows = run_benchmark(plan)

        self.assertEqual(rows[0].status, "ERROR")
        self.assertTrue(rows[0].error.startswith("Encoding failed"))

    def test_skip_marks_the_current_case_and_continues(self):
        token = RunToken()

        rows = run_benchmark(parse_request(request(solvers=["cdcl", "dpll"])), skip_when(token, case_starts), token)

        self.assertEqual([row.status for row in rows], ["SKIPPED", "SKIPPED", "SAT", "SAT"])

    def test_a_skip_never_reaches_the_next_case(self):
        # #849: a Skip after the last run of a case, or before a failed encoding, skipped the whole next case.
        def rows_with_skip(pressed, broken=False):
            """The status of each run, with Skip pressed at the first event for which `pressed` is true."""
            token, seen = RunToken(), []

            def press(event):
                if pressed(event):
                    seen.append(event)
                    return True
                return False

            plan = parse_request(request(segments=[{"size": "4..6"}], solvers=["cdcl", "dpll"]))
            if broken:
                plan.cases[0].params["size"] = "x"  # bypasses validation, as a broken case would
            rows = run_benchmark(plan, skip_when(token, press), token)
            self.assertEqual(len(seen), 1, "Skip was never pressed")
            return [row.status for row in rows]

        for name, pressed, broken, first_case in (
            ("first run", lambda event: event.type == EVENT_ROW and event.current == 1, False, ["SAT", "SKIPPED"]),
            ("last run", lambda event: event.type == EVENT_ROW and event.current == 2, False, ["SAT", "SAT"]),
            ("failed encoding", lambda event: event.type == EVENT_LOG and event.message.startswith("[1/3]"), True, ["ERROR", "ERROR"]),
        ):
            with self.subTest(name):
                self.assertEqual(rows_with_skip(pressed, broken), first_case + ["SAT"] * 4)

    def test_cancel_stops_before_the_next_run(self):
        token = RunToken()
        token.cancel()
        events = []

        rows = run_benchmark(parse_request(request()), event_callback=events.append, cancel_token=token)

        self.assertEqual(rows, [])
        self.assertFalse(any(event.type == EVENT_CANCELLED for event in events))  # execute_job sends it (A27)


class SolverSeedTests(unittest.TestCase):
    """A repeat runs the same formula with a new solver seed (plan repeat-rule, RPT-1)."""

    BUDGET = {"max_tries": 1, "max_flips": 50}
    LOCAL = {"solver": "walksat", "options": BUDGET}

    def run_spied(self, raw, **kwargs):
        """The rows of a request, and the options each run_solver call got, by row order."""

        passed = []

        def spy(clauses, solver, options, **values):
            passed.append(dict(options))
            return solver_registry.run_solver(clauses, solver, options, **values)

        with mock.patch("sat_core.benchmark.run_solver", spy):
            rows = run_benchmark(parse_request(raw), **kwargs)
        return rows, passed

    def seeded_request(self, **overrides):
        return request(**{
            "problems": ["random_3sat"],
            "segments": [{"variables": 20, "ratio": "3, 4", "mode": "random", "seed": "1..2"}],
            "solvers": [self.LOCAL],
            "repeats": 3,
            "seed": 7,
            **overrides,
        })

    def test_the_repeats_of_a_case_run_on_one_formula(self):
        suite = {"problems": ["clique", "independent_set"], "segments": [{"nodes": 8, "probability": 0.4, "target": 3, "seed": "1..2"}]}
        for overrides in ({}, suite):
            with self.subTest(overrides=overrides):
                hashes = {}
                for row in run_benchmark(parse_request(self.seeded_request(**overrides))):
                    hashes.setdefault((row.problem, row.case_label), []).append(row.cnf_sha256)
                self.assertEqual(len(hashes), 4)
                for found in hashes.values():
                    self.assertEqual(len(found), 3)
                    self.assertEqual(len(set(found)), 1)
                self.assertEqual(len({found[0] for found in hashes.values()}), 4)

    def test_every_run_of_a_seeded_solver_uses_the_seed_of_its_row(self):
        solvers = [spec.key for spec in solver_registry.all_solvers() if any(field.name == "random_seed" for field in spec.fields)]
        self.assertLessEqual({"cdcl", "walksat", "probsat"}, set(solvers))
        entries = [{"solver": key, "options": {} if key == "cdcl" else self.BUDGET} for key in solvers]
        raw = self.seeded_request(solvers=entries)

        rows, passed = self.run_spied(raw)

        self.assertEqual(len(rows), 12 * len(solvers))
        self.assertEqual([row.solver_seed for row in rows], [options["random_seed"] for options in passed])
        self.assertTrue(all(isinstance(row.solver_seed, int) for row in rows))
        again = run_benchmark(parse_request(raw))
        self.assertEqual([row.solver_seed for row in again], [row.solver_seed for row in rows])
        # Local search follows its seed, so the runs themselves are the same too.
        self.assertEqual([row.stats.get("flips") for row in again], [row.stats.get("flips") for row in rows])

    def test_an_entry_with_a_seed_uses_it_first_and_derives_the_later_ones(self):
        for seed in (3, 0):
            with self.subTest(seed=seed):
                raw = self.seeded_request(solvers=[{"solver": "walksat", "options": {**self.BUDGET, "random_seed": seed}}])
                plan = parse_request(raw)
                seeds = [row.solver_seed for row in run_benchmark(plan)]

                self.assertEqual(seeds[0], seed)
                self.assertEqual(len(set(seeds[:3])), 3)
                # From the entry's seed and the repeat alone: every case gets the same three.
                self.assertEqual(seeds, seeds[:3] * 4)
                # The derived seeds are for their run only.
                self.assertEqual(plan.solvers[0].options["random_seed"], seed)

    def test_the_log_line_of_a_run_names_its_solver_seed(self):
        events = []
        raw = self.seeded_request(solvers=[self.LOCAL, "dpll"], segments=[{"variables": 20, "ratio": 3, "seed": 1}])

        rows = run_benchmark(parse_request(raw), event_callback=events.append)

        lines = [event.message for event in events if event.type == EVENT_LOG and event.message.startswith("Solving with")]
        self.assertEqual(
            lines,
            [f"Solving with {row.solver_label} (run seed {row.solver_seed})..." if row.solver == "walksat" else "Solving with DPLL..." for row in rows],
        )

    def test_no_two_repeats_of_a_case_share_a_seed(self):
        # 1000 is the most repeats a request may have; hashing each repeat on its own gave seed 588 a pair.
        for seed in (0, 588, SEED_LIMIT - 1, 10**12):
            with self.subTest(seed=seed):
                self.assertEqual(len({solver_run_seed(seed, 1, "n_queens", {}, repeat) for repeat in range(1, 1001)}), 1000)
        self.assertEqual(len({solver_run_seed(None, 1, "n_queens", {"size": 4}, repeat) for repeat in range(1, 1001)}), 1000)

    def test_the_first_repeat_keeps_a_typed_seed_above_the_derived_range(self):
        self.assertEqual(solver_run_seed(10**12, 1, "n_queens", {}, 1), 10**12)

    def test_the_derived_seeds_stay_the_same_between_versions(self):
        # A changed value here means that a rerun of a stored benchmark no longer repeats its local-search runs.
        self.assertEqual([solver_run_seed(3, 1, "n_queens", {"size": 4}, repeat) for repeat in (1, 2, 3)], [3, 1090680730, 33877809])
        self.assertEqual([solver_run_seed(None, 1, "n_queens", {"size": 4}, repeat) for repeat in (1, 2, 3)], [1336308800, 1521145337, 1705981874])

    def test_an_entry_without_a_seed_derives_one_from_the_case(self):
        seeds = [row.solver_seed for row in run_benchmark(parse_request(self.seeded_request()))]
        other = [row.solver_seed for row in run_benchmark(parse_request(self.seeded_request(seed=8)))]

        self.assertEqual(len(set(seeds)), 12)
        self.assertFalse(set(seeds) & set(other))

    def seeds_of(self, problem, segment):
        raw = self.seeded_request(problems=[problem], segments=[segment], repeats=2)
        return [row.solver_seed for row in run_benchmark(parse_request(raw))]

    def test_the_file_name_of_a_formula_does_not_change_its_seed(self):
        def loaded(name, text):
            return self.seeds_of("dimacs", {"cnf": {"name": name, "text": text}})

        formula = "p cnf 2 1\n1 2 0\n"
        self.assertEqual(loaded("a.cnf", formula), loaded("b.cnf", formula))
        self.assertNotEqual(loaded("a.cnf", formula), loaded("a.cnf", "p cnf 2 1\n1 -2 0\n"))
        # The example formula is the default of the field: its name does not count either.
        example = get_problem("dimacs").field("cnf").default["text"]
        self.assertEqual(loaded("a.cnf", example), self.seeds_of("dimacs", {}))

    def test_a_field_added_at_its_default_does_not_change_the_seed(self):
        spec = get_problem("n_queens")
        before = self.seeds_of("n_queens", {"size": 5})
        added = (
            ParamField("extra", "Extra", "int", default=1),
            # The parsed value of these two differs from the default as it is written in the field.
            ParamField("extra_edges", "Extra edges", "edges", default="2-1, 2-3"),
            ParamField("extra_cnf", "Extra formula", "cnf", default="p cnf 1 1\n1 0\n"),
            ParamField("hidden_edges", "Hidden edges", "edges", default="2-1", show_if=(("extra", (2,)),)),
        )
        with mock.patch.object(type(spec), "fields", spec.fields + added):
            self.assertEqual(self.seeds_of("n_queens", {"size": 5}), before)
            for changed in ({"extra": 2}, {"extra_edges": "1-2"}, {"extra_cnf": "p cnf 1 1\n-1 0\n"}):
                with self.subTest(changed=changed):
                    self.assertNotEqual(self.seeds_of("n_queens", {"size": 5, **changed}), before)

    def test_cases_with_different_formulas_get_different_seeds(self):
        grids = {
            "n_queens": [{"size": "4..8"}, {"size": 8, "amo_encoding": "sequential"}],
            "graph_coloring": [
                {"nodes": "9, 10", "seed": "1..3"},
                {"graph_mode": "manual", "nodes": 10},
                {"graph_mode": "manual", "nodes": 10, "edges": "1-2, 2-3"},
            ],
        }
        for problem, segments in grids.items():
            with self.subTest(problem=problem):
                rows = run_benchmark(parse_request(self.seeded_request(problems=[problem], segments=segments, repeats=1)))
                self.assertEqual(len({row.cnf_sha256 for row in rows}), len(rows))
                self.assertEqual(len({row.solver_seed for row in rows}), len(rows))

    def test_two_problems_on_one_graph_get_different_seeds(self):
        problems = ["graph_coloring", "hamiltonian_path", "clique", "independent_set"]
        rows = run_benchmark(parse_request(self.seeded_request(problems=problems, segments=[{"nodes": 6}], repeats=1)))
        self.assertEqual(len({row.solver_seed for row in rows}), 4)

    def test_the_seeds_of_a_request_stay_the_same_between_versions(self):
        # Also pins which parameters count: size 4 does, and the encoding at its default does not.
        self.assertEqual(self.seeds_of("n_queens", {"size": 4}), [solver_run_seed(None, 7, "n_queens", {"size": 4}, repeat) for repeat in (1, 2)])

    def test_the_place_of_an_entry_does_not_change_its_seed(self):
        probsat = {"solver": "probsat", "options": self.BUDGET}
        orders = ([self.LOCAL, probsat, "dpll"], ["dpll", probsat, self.LOCAL], [probsat])
        found = []
        for solvers in orders:
            by_run = {}
            for row in run_benchmark(parse_request(self.seeded_request(solvers=solvers))):
                by_run.setdefault((row.case_label, row.repeat), set()).add((row.solver, row.solver_seed))
            found.append(by_run)

        self.assertEqual(found[0], found[1])
        for run, entries in found[0].items():
            seeds = dict(entries)
            self.assertEqual(seeds["walksat"], seeds["probsat"])
            self.assertEqual(found[2][run], {("probsat", seeds["probsat"])})

    def test_a_solver_without_the_option_gets_no_seed(self):
        rows, passed = self.run_spied(self.seeded_request(solvers=["dpll"]))

        self.assertTrue(all("random_seed" not in options for options in passed))
        self.assertEqual({(row.status in ("SAT", "UNSAT"), row.error, row.solver_seed) for row in rows}, {(True, None, None)})
        self.assertIn("solver_seed", rows[0].to_dict())

    def test_the_seed_does_not_change_the_default_search_of_cdcl(self):
        raw = self.seeded_request(segments=[{"variables": 50, "ratio": 4.25, "mode": "random", "seed": 1}], solvers=["cdcl"])
        rows = run_benchmark(parse_request(raw))

        self.assertEqual(len({row.solver_seed for row in rows}), 3)
        self.assertEqual(len({(row.stats["conflicts"], row.stats["decisions"]) for row in rows}), 1)
        self.assertGreater(rows[0].stats["conflicts"], 0)

    def test_a_run_that_did_not_take_place_has_no_seed(self):
        by_rule = request(solvers=[self.LOCAL], rules=[{"solver": "walksat", "action": "skip", "min_variables": 0}])
        self.assertEqual([(row.status, row.solver_seed) for row in run_benchmark(parse_request(by_rule))], [("SKIPPED", None)] * 2)

        token = RunToken()
        by_user = run_benchmark(parse_request(request(segments=[{"size": 4}], solvers=[self.LOCAL, "cdcl"])), skip_when(token, case_starts), token)
        self.assertEqual([(row.status, row.solver_seed) for row in by_user], [("SKIPPED", None)] * 2)

        broken = parse_request(request(segments=[{"size": 4}], solvers=[self.LOCAL]))
        broken.cases[0].params["size"] = "x"  # bypasses validation, as a broken case would
        self.assertEqual([(row.status, row.solver_seed) for row in run_benchmark(broken)], [("ERROR", None)])

    def test_a_run_skipped_while_it_solves_has_no_seed(self):
        token = RunToken()

        def skip_now(clauses, solver, options, **values):
            token.skip()
            return solver_registry.run_solver(clauses, solver, options, **values)

        raw = request(segments=[{"size": 4}], solvers=[{"solver": "walksat", "options": {"max_tries": 1000}}])
        with mock.patch("sat_core.benchmark.run_solver", skip_now):
            rows = run_benchmark(parse_request(raw), cancel_token=token)
        self.assertEqual([(row.status, row.solver_seed) for row in rows], [("SKIPPED", None)])


class CnfFeatureTests(unittest.TestCase):
    """Plan cnf-features, MUST 1, 6, 7: the features of a case are computed and sent once, rows carry the hash."""

    def features_events(self, events):
        return [event for event in events if event.type == EVENT_CNF_FEATURES]

    def test_every_row_carries_the_hash_and_the_features_are_sent_once_per_case(self):
        events = []
        plan = parse_request(request(solvers=["cdcl", "dpll"], rules=[{"solver": "dpll", "action": "skip"}]))

        rows = run_benchmark(plan, event_callback=events.append)

        sent = self.features_events(events)
        self.assertEqual(len(sent), 2)
        expected = [cnf_features(get_problem(case.problem).build(case.params))["cnf_sha256"] for case in plan.cases]
        self.assertEqual([event.payload["cnf_sha256"] for event in sent], expected)
        self.assertEqual([row.cnf_sha256 for row in rows], [expected[0], expected[0], expected[1], expected[1]])
        self.assertEqual([row.status for row in rows], ["SAT", "SKIPPED", "SAT", "SKIPPED"])
        self.assertEqual(sent[0].payload["version"], CNF_FEATURES_VERSION)
        # Sent before the case's first row, so the server has the entry the row refers to.
        self.assertLess(events.index(sent[0]), next(i for i, event in enumerate(events) if event.type == EVENT_ROW))

    def test_rows_skipped_by_the_user_carry_the_hash(self):
        token = RunToken()

        rows = run_benchmark(parse_request(request(solvers=["cdcl", "dpll"])), skip_when(token, case_starts), token)

        self.assertEqual([row.status for row in rows[:2]], ["SKIPPED", "SKIPPED"])
        self.assertIsNotNone(rows[0].cnf_sha256)
        self.assertEqual(rows[1].cnf_sha256, rows[0].cnf_sha256)
        self.assertNotEqual(rows[2].cnf_sha256, rows[0].cnf_sha256)

    def test_a_case_whose_encoding_failed_has_no_hash_and_sends_no_features(self):
        events = []
        plan = parse_request(request(problems=["clique"], segments=[{"nodes": 3, "target": 3, "seed": 1}]))
        plan.cases[0].params["target"] = 99

        rows = run_benchmark(plan, event_callback=events.append)

        self.assertIsNone(rows[0].cnf_sha256)
        self.assertIn("cnf_sha256", rows[0].to_dict())
        self.assertEqual(self.features_events(events), [])

    def test_a_cancel_during_the_features_ends_the_benchmark_with_no_row_of_that_case(self):
        token = RunToken()
        events = []

        def cancel_while_computing(instance, cancel_token=None, event_callback=None):
            token.cancel()
            return cnf_features(instance, cancel_token, event_callback)

        with mock.patch("sat_core.benchmark.cnf_features", side_effect=cancel_while_computing):
            rows = run_benchmark(parse_request(request()), event_callback=events.append, cancel_token=token)

        self.assertEqual(rows, [])
        self.assertFalse(any(event.type == EVENT_CANCELLED for event in events))

    def test_feature_time_is_in_no_run_elapsed_nor_its_timeout(self):
        def slow(instance, cancel_token=None, event_callback=None):
            time.sleep(0.4)
            return cnf_features(instance, cancel_token, event_callback)

        with mock.patch("sat_core.benchmark.cnf_features", side_effect=slow):
            rows = run_benchmark(parse_request(request(segments=[{"size": "4"}], timeout=0.3)))

        self.assertEqual(rows[0].status, "SAT")
        self.assertLess(rows[0].elapsed, 0.2)  # well below the 0.4 s the features took

    def test_a_parallel_benchmark_sends_the_features_of_each_case_and_hashes_its_rows(self):
        raw = request(segments=[{"size": "4, 5, 6"}], solvers=["cdcl", "dpll"])
        sequential = run_benchmark(parse_request(raw))
        events = []

        parallel = run_benchmark(parse_request({**raw, "workers": 2}), event_callback=events.append)

        self.assertEqual(
            sorted((row.index, row.cnf_sha256) for row in parallel),
            sorted((row.index, row.cnf_sha256) for row in sequential),
        )
        self.assertEqual(
            sorted(event.payload["cnf_sha256"] for event in self.features_events(events)),
            sorted({row.cnf_sha256 for row in sequential}),
        )

    def test_the_benchmark_job_records_the_features_version_in_its_result(self):
        events = []

        benchmark_job(request(segments=[{"size": "4"}]), None, events.append, RunToken())

        results = [event.payload for event in events if event.type == EVENT_RESULT]
        self.assertEqual(results, [{"cnf_features_version": CNF_FEATURES_VERSION}])


class ParallelTests(unittest.TestCase):
    """workers > 1 runs cases in a process pool; the rows must not change."""

    def test_parallel_rows_match_sequential_rows(self):
        raw = request(
            problems=["random_3sat"],
            segments=[{"variables": "20, 30", "ratio": "3, 5", "mode": "random", "seed": "1..2"}],
            solvers=["cdcl", "dpll"],
        )
        sequential = run_benchmark(parse_request(raw))
        parallel = run_benchmark(parse_request({**raw, "workers": 2}))

        def key(rows):
            return sorted((row.index, row.case_index, row.solver, row.status, row.clauses, row.verified) for row in rows)

        self.assertEqual(len(parallel), 16)
        self.assertEqual(key(parallel), key(sequential))

    def test_parallel_runs_have_the_solver_seeds_and_the_work_of_sequential_runs(self):
        # Without a benchmark seed: the workers must use the one the job drew, not draw their own.
        budget = {"max_tries": 2, "max_flips": 200}
        plan = parse_request(request(
            problems=["random_3sat"],
            segments=[{"variables": 20, "ratio": "3, 6", "mode": "random", "seed": "1..2"}],
            solvers=[
                # The default search of CDCL does not read its seed; with random branching a wrong seed shows.
                {"solver": "cdcl", "options": {"branching": "random"}},
                "dpll",
                {"solver": "walksat", "options": {**budget, "random_seed": 1}},
                {"solver": "probsat", "options": budget},
            ],
            repeats=3,
            workers=2,
        ))
        parallel = run_benchmark(plan)
        # On the job's own plan: one built from plan.normalized, as the workers build theirs, would share its mistakes.
        sequential = run_benchmark(dataclasses.replace(plan, workers=1))

        def key(rows):
            counts = ("conflicts", "decisions", "flips")
            return sorted(
                (row.index, row.repeat, row.solver, row.solver_seed, row.status, [row.stats.get(name) for name in counts])
                for row in rows
            )

        self.assertEqual(len(parallel), 48)
        self.assertEqual(key(parallel), key(sequential))
        self.assertEqual({row.solver for row in parallel if row.solver_seed is None}, {"dpll"})
        self.assertEqual({row.status for row in parallel} - {"SAT", "UNSAT", "UNKNOWN"}, set())

    def test_cancel_stops_a_parallel_benchmark(self):
        token = RunToken()
        events = []

        def on_event(event):
            events.append(event)
            if event.type == EVENT_ROW and not token.is_cancelled():
                # Wait before Stop, so the workers run every case that was
                # submitted. A longer queue then shows as more rows.
                time.sleep(0.5)
                token.cancel()

        raw = request(segments=[{"size": "4..30"}], solvers=["cdcl"], workers=2)
        rows = run_benchmark(parse_request(raw), event_callback=on_event, cancel_token=token)

        # The first row stops the job in the loop pass that receives it,
        # before more cases are submitted. So only the cases submitted at
        # the start give a row: 2 workers * 2 cases queued per worker
        # (QUEUE_PER_WORKER in sat_core/parallel.py), one solver each.
        self.assertLessEqual(len(rows), 4)
        self.assertFalse(any(event.type == EVENT_CANCELLED for event in events))

    def test_a_skip_in_a_parallel_benchmark_leaves_the_cases_that_start_after_it(self):
        # #850: the workers learned of a Skip up to 0.1 s late, and skipped the case that ran by then.
        # WalkSAT never ends on case 0 (3 queens, UNSAT), so that case runs at the press. The others take about 1 ms.
        raw = request(
            segments=[{"size": 3}] + [{"size": 4}] * 300,
            solvers=[{"solver": "walksat", "options": {"max_tries": 10**6}}],
            workers=2,
        )
        token = shared_token()
        pressed_at = 20  # rows

        rows = run_benchmark(parse_request(raw), skip_when(token, lambda event: event.type == EVENT_ROW and event.current == pressed_at), token)

        self.assertEqual(len(rows), 301)
        skipped = sorted(row.case_index for row in rows if row.status == "SKIPPED")
        self.assertEqual(skipped[:1], [0], "the case that ran at the press was not skipped")
        # A case that ran at the press was submitted by then: at most 2 workers * 2 cases (QUEUE_PER_WORKER) have no row yet.
        self.assertLess(skipped[-1], pressed_at + 4, "a case that started after the press was skipped")
        self.assertLessEqual(len(skipped), 2)
        self.assertEqual({row.status for row in rows if row.case_index not in skipped}, {"SAT"})

    def test_a_skip_before_the_first_case_skips_nothing(self):
        for workers in (1, 2):
            with self.subTest(workers=workers):
                token = shared_token()
                token.skip()
                rows = run_benchmark(parse_request(request(workers=workers)), cancel_token=token)
                self.assertEqual([row.status for row in rows], ["SAT", "SAT"])

    def test_workers_are_validated(self):
        with self.assertRaises(ParamError) as context:
            parse_request(request(workers=0))
        self.assertIn("workers", context.exception.errors)
        self.assertEqual(parse_request(request()).workers, 1)
        for blank in (None, "", "  "):
            with self.subTest(blank=blank):
                self.assertEqual(parse_request(request(workers=blank)).workers, 1)


class MeasureMemoryTests(unittest.TestCase):
    """The "measure_memory" option (MEM-4, docs/plans/done/memory-measurement.md)."""

    MEMORY_KEYS = {"baseline_memory_mb", "peak_memory_mb"}

    def rows(self, **overrides):
        # The job process sets WIZSAT_SOLVER_PYTHON for a run that measures (choose_solver_python);
        # here the child is switched on by hand, to look at the rows alone.
        with mock.patch.dict(os.environ, {"WIZSAT_SOLVER_PYTHON": sys.executable}):
            return run_benchmark(parse_request(request(segments=[{"size": "4, 5"}], solvers=["cdcl", "dpll"], **overrides)))

    def test_it_is_off_by_default_and_a_boolean(self):
        self.assertIs(parse_request(request()).measure_memory, False)
        self.assertIs(parse_request(request()).normalized["measure_memory"], False)
        self.assertIs(parse_request(request(measure_memory=True)).measure_memory, True)
        self.assertIs(parse_request(request(measure_memory=True)).normalized["measure_memory"], True)
        for bad in ("yes", 1, 0, "true", []):
            with self.subTest(bad), self.assertRaises(ParamError) as context:
                parse_request(request(measure_memory=bad))
            self.assertIn("measure_memory", context.exception.errors)

    def test_the_plan_summary_says_so_only_through_its_flag(self):
        self.assertIs(parse_request(request()).summary()["measure_memory"], False)
        self.assertIs(parse_request(request(measure_memory=True)).summary()["measure_memory"], True)

    def test_with_it_on_every_row_has_a_peak_at_least_its_baseline(self):
        rows = self.rows(measure_memory=True)

        self.assertEqual(len(rows), 4)
        for row in rows:
            with self.subTest(index=row.index):
                self.assertGreater(row.stats["baseline_memory_mb"], 0)
                self.assertGreaterEqual(row.stats["peak_memory_mb"], row.stats["baseline_memory_mb"])

    def test_the_csv_has_the_memory_columns_filled_only_for_measured_rows(self):
        # MEM-6: a row without the measurement has an empty cell, never 0.
        for measured in (True, False):
            rows = self.rows(measure_memory=measured)
            table = list(csv.DictReader(io.StringIO(rows_to_csv(rows))))
            self.assertEqual(len(table), 4)
            for row in table:
                with self.subTest(measured=measured, solver=row["solver"]):
                    self.assertGreater(float(row["peak_stored_literals"]), 0)
                    for name in ("peak_memory_mb", "baseline_memory_mb"):
                        if measured:
                            self.assertGreater(float(row[name]), 0)
                        else:
                            self.assertEqual(row[name], "")

    def test_run_benchmark_starts_the_child_itself_and_restores_the_setting(self):
        # Not only through a job: a script calling run_benchmark gets the numbers it asked for.
        with mock.patch.dict(os.environ):
            os.environ.pop("WIZSAT_SOLVER_PYTHON", None)
            rows = run_benchmark(parse_request(request(measure_memory=True)))
            self.assertNotIn("WIZSAT_SOLVER_PYTHON", os.environ)

        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertGreaterEqual(row.stats["peak_memory_mb"], row.stats["baseline_memory_mb"])

    def test_an_interpreter_that_cannot_start_itself_refuses_instead_of_measuring_nothing(self):
        with mock.patch.dict(os.environ), mock.patch("sys.executable", ""):
            os.environ.pop("WIZSAT_SOLVER_PYTHON", None)
            with self.assertRaises(ParamError) as context:
                run_benchmark(parse_request(request(measure_memory=True)))
        self.assertIn("measure_memory", context.exception.errors)

    def test_with_it_off_no_row_carries_memory_even_when_the_run_was_in_a_child(self):
        # A job on PyPy runs every run in a child, and the child reports its memory (MEM-3).
        # Off means the rows do not carry it, whatever the interpreter.
        for rows in (self.rows(), self.rows(measure_memory=False)):
            self.assertEqual(len(rows), 4)
            for row in rows:
                with self.subTest(index=row.index):
                    self.assertIn("decisions", row.stats)  # it ran, in the child
                    self.assertFalse(self.MEMORY_KEYS & set(row.stats))
                    self.assertFalse(self.MEMORY_KEYS & set(row.to_dict()["stats"]))


class CsvTests(unittest.TestCase):
    def test_one_format_with_parameter_columns(self):
        rows = run_benchmark(parse_request(request(problems=["random_3sat"], segments=[{"variables": 20, "ratio": "3, 4", "seed": 1}])))
        table = list(csv.DictReader(io.StringIO(rows_to_csv(rows, benchmark_label="J1"))))

        self.assertEqual(len(table), 2)
        self.assertEqual(table[0]["benchmark"], "J1")
        self.assertNotIn("run", table[0])
        self.assertEqual(table[0]["variables"], "20")
        self.assertEqual(table[0]["cnf_clauses"], "60")
        self.assertEqual(table[1]["ratio"], "4.0")
        self.assertEqual(table[0]["mode"], "planted")
        self.assertNotIn("sat_percent", table[0])
        self.assertEqual(table[0]["status"], "SAT")
        self.assertEqual(table[0]["verified"], "True")

    def test_csv_of_a_fixed_benchmark_is_unchanged(self):
        # Recorded before the statistics became a catalog (ARCH-2); the columns and values must not move. META-4
        # added the machine columns after the last one; this run has no environment, so their cells are empty.
        # PRE-6 added the three simplify columns after peak_stored_literals; no entry here simplifies, so they are empty.
        # RPT-3 added solver_seed after repeat; the benchmark seed is fixed, because the seed of CDCL comes from it.
        # #669 changed the rule that derives that seed, and so the two seeds of CDCL.
        # #983 added final_noise, cb and final_cb after best_unsatisfied; the adaptive noise depends on the flips.
        # The elapsed column varies between runs, so it is blanked. The counts of the seeded local searches
        # depend on the Python version's random module, so only whether they are filled is kept ("x").
        raw = request(
            problems=["random_3sat"],
            segments=[{"variables": 20, "ratio": "3, 5", "seed": 1}],
            solvers=[
                {"solver": "cdcl"},
                {"solver": "dpll"},
                {"solver": "walksat", "options": {"random_seed": 3, "max_tries": 2, "max_flips": 500}},
                {"solver": "probsat", "options": {"random_seed": 3, "max_tries": 2, "max_flips": 500}},
            ],
            seed=1,
        )
        table = list(csv.reader(io.StringIO(rows_to_csv(run_benchmark(parse_request(raw)), benchmark_label="J1"))))
        column = {name: index for index, name in enumerate(table[0])}
        for row in table[1:]:
            row[column["elapsed"]] = ""
            if row[column["solver"]] in ("walksat", "probsat"):
                for name in ("tries", "flips", "best_unsatisfied", "final_noise"):
                    row[column[name]] = "x" if row[column[name]] != "" else ""
        buffer = io.StringIO()
        csv.writer(buffer, lineterminator="\n").writerows(table)

        golden = Path(__file__).parent / "fixtures" / "benchmark_csv.golden.csv"
        self.assertEqual(buffer.getvalue(), golden.read_text(encoding="utf-8").replace("\r\n", "\n"))


if __name__ == "__main__":
    unittest.main()
