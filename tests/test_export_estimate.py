"""The size estimate of the extended export (plan benchmark-export, EXP-5).

The estimate is checked against the real files: a small benchmark is run, its
zip and its snapshot are written, and each estimate must be within a factor of
two of the real size (the plan's SHOULD). The entries are real ones, computed by
cnf_features.
"""

import copy
import io
import json
import random
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from problems import get_problem
from sat_core import export
from sat_core.benchmark import parse_cases, parse_request, run_benchmark
from sat_core.cnf_features import cnf_features
from sat_core.export import EXPORT_FILES, ExportSource, estimate_export, write_export_zip, write_instances_csv, write_runs_csv, write_snapshot

REQUEST = {
    "problems": ["random_3sat"],
    "segments": [{"variables": "20, 60", "ratio": "4.0", "mode": "planted", "seed": "1..3"}],
    "solvers": [{"solver": "cdcl"}, {"solver": "dpll"}],
    "seed": 1,
}
PLAN = parse_request(REQUEST)
ROWS = [row.to_dict() for row in run_benchmark(PLAN)]
ENTRIES = {}
for _case in parse_cases(PLAN.normalized):
    _entry = cnf_features(get_problem(_case.problem).build(_case.params))
    ENTRIES[_entry["cnf_sha256"]] = _entry
VERSION = next(iter(ENTRIES.values()))["version"]
ALL_CHOICES = ["instances", "dictionary", "cnf"]


def source(job_id=1):
    return ExportSource(
        label=f"J{job_id}",
        id=job_id,
        request=copy.deepcopy(PLAN.normalized),
        cnf_features_version=VERSION,
        rows=copy.deepcopy(ROWS),
        environment={"git_commit": "abc1234", "git_dirty": False},
    )


def estimate_with(sources, load_entry, files):
    """estimate_export on sources whose rows are in memory; each row is found by its place in its source."""

    rows = {item.id: [dict(row, index=n) for n, row in enumerate(item.rows)] for item in sources}
    lines = [
        {"label": s.label, "id": s.id, "request": s.request, "cnf_features_version": s.cnf_features_version, "environment": s.environment}
        for s in sources
    ]
    return estimate_export(lines, lambda job_id: iter(rows[job_id]), lambda job_id, index: rows[job_id][index], load_entry, files)


def estimate(sources, files, entries=None):
    table = ENTRIES if entries is None else entries
    return estimate_with(sources, lambda sha, version: table.get(sha), files)


def by_name(result):
    return {file["name"]: file for file in result["files"]}


class SizeEstimateCase(unittest.TestCase):
    def real_sizes(self, sources, files):
        """The sizes of the zip's entries (not compressed), and of the snapshot, as really written."""

        with tempfile.TemporaryDirectory() as folder:
            zip_path = Path(folder) / "export.zip"
            features = {(sha, VERSION): entry for sha, entry in ENTRIES.items()}
            write_export_zip(zip_path, sources, features, files, commit="abc1234", fingerprint="f" * 64, interpreters={s.id: "python" for s in sources})
            with zipfile.ZipFile(zip_path) as archive:
                infos = {info.filename: info.file_size for info in archive.infolist()}
            snapshot = Path(folder) / "snapshot.jsonl"
            by_id = {item.id: item for item in sources}
            write_snapshot(
                snapshot,
                [{"label": s.label, "id": s.id, "request": s.request, "cnf_features_version": VERSION, "environment": s.environment} for s in sources],
                lambda job_id: by_id[job_id].rows,
                lambda sha, version: ENTRIES.get(sha),
            )
            return infos, snapshot.stat().st_size

    def assert_close(self, estimated, real, what):
        # The plan asks for a factor of two (SHOULD); the estimate is far better, and a tight bound
        # catches a wrong term (a missing "0" per clause, ignored feature cells) that the factor would hide.
        self.assertGreater(estimated, 0, what)
        self.assertAlmostEqual(estimated / real, 1, delta=0.1, msg=f"{what}: estimated {estimated}, real {real}")

    def test_every_file_and_the_snapshot_are_close_to_the_real_size(self):
        # The third benchmark has more rows than the sample, so the mean line size is really sampled.
        big = source(3)
        big.rows = big.rows * 60
        sources = [source(1), source(2), big]
        result = estimate(sources, ALL_CHOICES)
        infos, snapshot = self.real_sizes(sources, ALL_CHOICES)
        files = by_name(result)
        for name in ("runs.csv", "manifest.json", "instances.csv", "dictionary.json", "README.md"):
            self.assert_close(files[name]["bytes"], infos[name], name)
        real_cnf = sum(size for name, size in infos.items() if name.startswith("cnf/"))
        self.assert_close(files["cnf/<cnf_sha256>.cnf"]["bytes"], real_cnf, "the CNF files")
        self.assert_close(result["snapshot_bytes"], snapshot, "the snapshot")
        self.assertEqual(result["runs"], 62 * len(ROWS))

    def test_a_title_with_accented_letters_is_counted_as_utf_8(self):
        # The manifest holds 2 bytes for each letter, not its JSON escape of 6.
        item = source()
        item.request["title"] = "\u0103" * 5000
        infos, _ = self.real_sizes([item], [])
        self.assert_close(by_name(estimate([item], []))["manifest.json"]["bytes"], infos["manifest.json"], "manifest.json")

    def test_the_total_adds_the_files_that_are_in_the_zip_and_only_those(self):
        sources = [source()]
        always = estimate(sources, [])
        sizes = by_name(always)
        self.assertEqual(always["total_bytes"], sizes["runs.csv"]["bytes"] + sizes["manifest.json"]["bytes"])
        self.assertEqual([name for name, file in sizes.items() if file["included"]], ["runs.csv", "manifest.json"])
        # Every file keeps its estimate when it is not chosen: the dialog shows it next to the unchecked box.
        self.assertTrue(all(file["bytes"] > 0 for file in sizes.values()))
        # One choice adds both its files.
        both = estimate(sources, ["dictionary"])
        sizes = by_name(both)
        self.assertEqual(
            both["total_bytes"],
            sum(sizes[name]["bytes"] for name in ("runs.csv", "manifest.json", "dictionary.json", "README.md")),
        )

    def test_a_formula_that_several_benchmarks_share_is_one_cnf_file(self):
        one = estimate([source(1)], ["cnf"])
        two = estimate([source(1), source(2)], ["cnf"])
        self.assertEqual(by_name(two)["cnf/<cnf_sha256>.cnf"]["bytes"], by_name(one)["cnf/<cnf_sha256>.cnf"]["bytes"])
        self.assertEqual(two["formulas"], one["formulas"])
        self.assertEqual(one["formulas"], len(ENTRIES))
        self.assertGreater(by_name(two)["runs.csv"]["bytes"], 1.5 * by_name(one)["runs.csv"]["bytes"])
        self.assertEqual(by_name(two)["instances.csv"]["bytes"], by_name(one)["instances.csv"]["bytes"])

    def test_a_row_made_under_the_old_repeat_rule_adds_no_cnf_file(self):
        # The zip does not rebuild the case of such a row, so it has no file for it.
        old = source(1)
        for row in old.rows:
            if row["case_index"] > 0:
                row["repeat"] = 2
                del row["solver_seed"]
        result = estimate([old], ["cnf"])
        infos, _ = self.real_sizes([old], ["cnf"])
        files = [size for name, size in infos.items() if name.startswith("cnf/")]
        self.assertEqual(len(files), 1)
        self.assertEqual(result["formulas"], len(ENTRIES))  # the runs still have them all
        self.assert_close(by_name(result)["cnf/<cnf_sha256>.cnf"]["bytes"], sum(files), "the CNF files")
        # A newer benchmark with the same formulas brings their files back, whichever comes first.
        every_file = by_name(estimate([source(2)], ["cnf"]))["cnf/<cnf_sha256>.cnf"]["bytes"]
        for sources in ([old, source(2)], [source(2), old]):
            self.assertEqual(by_name(estimate(sources, ["cnf"]))["cnf/<cnf_sha256>.cnf"]["bytes"], every_file)
        # A formula without a file has no size to miss.
        self.assertEqual(estimate([old], ["cnf"], {})["unknown_formulas"], 1)

    def test_a_formula_without_an_entry_is_counted_and_adds_no_cnf_bytes(self):
        kept = dict(list(ENTRIES.items())[:-1])
        result = estimate([source()], ["cnf"], kept)
        self.assertEqual(result["unknown_formulas"], 1)
        self.assertEqual(estimate([source()], ["cnf"])["unknown_formulas"], 0)
        self.assertLess(by_name(result)["cnf/<cnf_sha256>.cnf"]["bytes"], by_name(estimate([source()], ["cnf"]))["cnf/<cnf_sha256>.cnf"]["bytes"])

    def test_each_formula_is_read_at_its_benchmarks_version(self):
        # A later version failed on every formula: a benchmark of the earlier version still counts their CNF files.
        failed = {sha: {"cnf_sha256": sha, "version": VERSION + 1, "error": "failed"} for sha in ENTRIES}
        asked = []

        def load_entry(sha, version):
            asked.append(version)
            return ENTRIES.get(sha) if version == VERSION else failed.get(sha)

        result = estimate_with([source()], load_entry, ["cnf"])
        self.assertEqual(set(asked), {VERSION})  # a usable entry at the version: no fallback read
        self.assertEqual(result["unknown_formulas"], 0)
        self.assertEqual(by_name(result)["cnf/<cnf_sha256>.cnf"]["bytes"], by_name(estimate([source()], ["cnf"]))["cnf/<cnf_sha256>.cnf"]["bytes"])
        later = source(2)
        later.cnf_features_version = VERSION + 1
        both = estimate_with([source(1), later], load_entry, ["cnf"])
        self.assertEqual((both["formulas"], both["unknown_formulas"]), (len(ENTRIES), 0))
        # The zip writes the CNF files of an error version too: the newest usable entry sizes them.
        alone = estimate_with([later], lambda sha, version: failed.get(sha) if version == VERSION + 1 else ENTRIES.get(sha), ["cnf"])
        self.assertEqual(alone["unknown_formulas"], 0)
        self.assertEqual(by_name(alone)["cnf/<cnf_sha256>.cnf"]["bytes"], by_name(result)["cnf/<cnf_sha256>.cnf"]["bytes"])
        nowhere = estimate_with([later], lambda sha, version: failed.get(sha), ["cnf"])
        self.assertEqual(nowhere["unknown_formulas"], len(ENTRIES))

    def test_the_estimate_does_not_rebuild_a_case(self):
        with mock.patch.object(export, "_default_build", side_effect=AssertionError("rebuilt a case")):
            estimate([source()], ALL_CHOICES)

    def test_the_descriptions_are_the_ones_of_the_dictionary_source(self):
        result = estimate([source()], [])
        self.assertEqual(
            [(file["name"], file["holds"], file["choice"], file["in_zip"]) for file in result["files"]],
            [(file.name, file.holds, file.choice, file.in_zip) for file in EXPORT_FILES],
        )

    def test_a_larger_benchmark_gives_a_larger_estimate(self):
        # A wrong estimate that ignored the row count would pass the checks above.
        big = source()
        big.rows = big.rows * 5
        self.assertGreater(by_name(estimate([big], []))["runs.csv"]["bytes"], 4 * by_name(estimate([source()], []))["runs.csv"]["bytes"])


def source_of(rows, job_id=1, entries_version=None):
    return ExportSource(f"J{job_id}", job_id, {}, entries_version, rows, None)


class SampleCase(unittest.TestCase):
    def real_csv(self, rows):
        out = io.StringIO(newline="")
        write_runs_csv(out, rows, {}, "J1")
        return len(out.getvalue().encode("utf-8"))

    def test_the_sample_holds_at_most_two_hundred_rows(self):
        for count in (1, 199, 200, 399, 400, 1001):
            with self.subTest(count=count):
                self.assertLessEqual(len(export._sample(list(range(count)))), 200)

    def test_rows_that_alternate_in_size_are_all_sampled(self):
        # Two solvers per case: a stride that is a multiple of two would see only one of them.
        rows = [dict(ROWS[0], index=n, error="" if n % 2 else "x" * 300) for n in range(1200)]
        estimated = by_name(estimate([source_of(rows)], []))["runs.csv"]["bytes"]
        self.assertAlmostEqual(estimated / self.real_csv(rows), 1, delta=0.1)

    def test_a_parameter_that_only_a_few_rows_have_still_gets_its_column_on_every_line(self):
        rare = {f"rare_{n}": "" for n in range(60)}
        rows = [dict(ROWS[0], index=n, params=dict(ROWS[0]["params"], **(rare if n == 7 else {}))) for n in range(1000)]
        estimated = by_name(estimate([source_of(rows)], []))["runs.csv"]["bytes"]
        self.assertAlmostEqual(estimated / self.real_csv(rows), 1, delta=0.1)

    def test_the_sizes_are_those_of_the_same_sampled_lines_as_ever(self):
        # #629: the rows are read one by one, and the sample is chosen after them. It must stay the same
        # random places: among all the rows of all the benchmarks, and among the first rows of the formulas.
        def rows_of(count, name, start):
            return [
                dict(
                    ROWS[0], index=n, case_index=n // 2, case_label="x" * (n % 37), error="e" * (n % 11),
                    # Some cases have no hash (their encoding failed): each is a line of its own in instances.csv.
                    cnf_sha256=None if n // 2 % 50 == 0 else f"{start + n // 6:064x}",
                    # Only the second row of a formula has "late": a column of runs.csv and not of instances.csv.
                    params={"size": n} | ({name: "y" * (n % 5)} if n % 6 else {}) | ({"late": 1} if n == 601 else {}),
                )
                for n in range(count)
            ]

        sources = [source_of(rows_of(1500, "a", 0), 1, VERSION), source_of(rows_of(1101, "b", 200), 2, VERSION)]
        rows = [{**row, "benchmark_label": s.label, "environment": None, "cnf_features_version": VERSION} for s in sources for row in s.rows]
        firsts = {}
        for row in rows:
            firsts.setdefault(row["cnf_sha256"] or (row["benchmark_label"], row["case_index"]), row)

        def size(write, items):
            names = dict.fromkeys(name for row in items for name in row["params"])
            places = sorted(random.Random(0).sample(range(len(items)), 200))
            out = io.StringIO(newline="")
            write(out, [{**items[n], "params": {name: items[n]["params"].get(name, "") for name in names}} for n in places], {})
            header, lines = out.getvalue().split("\n", 1)
            return len(header) + 1 + round(len(lines) / 200 * len(items))

        files = by_name(estimate(sources, []))
        self.assertGreater(len(firsts), 400)
        self.assertEqual(files["runs.csv"]["bytes"], size(write_runs_csv, rows))
        self.assertEqual(files["instances.csv"]["bytes"], size(write_instances_csv, list(firsts.values())))

    def test_a_formula_of_two_features_versions_has_two_lines_in_the_snapshot(self):
        later = source(2)
        later.cnf_features_version = VERSION + 1
        one = estimate([source(1)], [])["snapshot_bytes"]
        two = estimate([source(1), later], [])["snapshot_bytes"]
        features_lines = sum(len(json.dumps(entry)) for entry in ENTRIES.values())
        # The second benchmark adds its rows and a second line per formula.
        self.assertGreater(two - one, len(json.dumps(ROWS)) + features_lines * 0.9)


if __name__ == "__main__":
    unittest.main()
