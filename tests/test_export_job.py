"""The export job and its snapshot (plan benchmark-export, EXP-4).

The job runs here in this process (execute_job), as a worker process runs it,
on a snapshot written by write_snapshot from a small real benchmark.
"""

import copy
import csv
import hashlib
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from problems import get_problem
from sat_core.benchmark import parse_cases, parse_request, run_benchmark
from sat_core.cnf_features import cnf_features
from sat_core.export import PARTIAL_ZIP, SNAPSHOT_FILE, ZIP_FILE, parse_export_request, read_snapshot, write_snapshot
from sat_core.jobs import execute_job
from sat_core.params import ParamError
from sat_core.runtime import EVENT_CANCELLED, EVENT_DONE, EVENT_ERROR, EVENT_LOG, EVENT_PROGRESS, EVENT_RESULT, RunToken

REQUEST = {
    "problems": ["random_3sat"],
    "segments": [{"variables": "6, 8", "ratio": "3.0", "mode": "planted", "seed": "1..2"}],
    "solvers": [{"solver": "cdcl"}, {"solver": "dpll"}],
    "seed": 1,
}
PLAN = parse_request(REQUEST)
ROWS = [row.to_dict() for row in run_benchmark(PLAN)]
CASES = len(PLAN.cases)  # 4 cases, 2 solvers: 8 rows
ENTRIES = {}
for _case in parse_cases(PLAN.normalized):
    _entry = cnf_features(get_problem(_case.problem).build(_case.params))
    ENTRIES[(_entry["cnf_sha256"], _entry["version"])] = _entry
VERSION = next(iter(ENTRIES))[1]


def header(job_id=1, request=None):
    return {
        "label": f"J{job_id}",
        "id": job_id,
        "request": copy.deepcopy(request or PLAN.normalized),
        "cnf_features_version": VERSION,
        "environment": {"git_commit": "abc1234", "git_dirty": False},
    }


class SnapshotCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.snapshot = self.folder / SNAPSHOT_FILE
        self.looked_up = []

    def entry(self, sha256, version):
        self.looked_up.append((sha256, version))
        return copy.deepcopy(ENTRIES.get((sha256, version)))

    def write(self, headers=None, rows=None):
        rows_of = rows or {}
        return write_snapshot(self.snapshot, headers or [header()], lambda job_id: copy.deepcopy(rows_of.get(job_id, ROWS)), self.entry)

    def run_job(self, files=("instances", "dictionary", "cnf"), token=None):
        events = []
        execute_job("export", {"jobs": [1], "files": list(files)}, str(self.folder), events.append, token or RunToken())
        return events

    def zip_names(self):
        with zipfile.ZipFile(self.folder / ZIP_FILE) as archive:
            return archive.namelist()

    def zip_read(self, name):
        with zipfile.ZipFile(self.folder / ZIP_FILE) as archive:
            return archive.read(name).decode("utf-8")


class SnapshotTests(SnapshotCase):
    def test_one_line_per_benchmark_per_row_and_per_distinct_hash_and_it_reads_back(self):
        self.write([header(1), header(2)])
        lines = [json.loads(line) for line in self.snapshot.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([line["type"] for line in lines].count("benchmark"), 2)
        self.assertEqual([line["type"] for line in lines].count("row"), 2 * len(ROWS))
        # Two benchmarks of one request share their formulas: one entry line, and one lookup, per hash.
        self.assertEqual([line["type"] for line in lines].count("features"), CASES)
        self.assertEqual(sorted(self.looked_up), sorted(set(self.looked_up)))

        sources, features, fingerprint = read_snapshot(self.snapshot)
        self.assertEqual([(source.label, source.id) for source in sources], [("J1", 1), ("J2", 2)])
        self.assertEqual(sources[0].rows, ROWS)
        self.assertEqual(sources[0].request, PLAN.normalized)
        self.assertEqual(sources[0].environment["git_commit"], "abc1234")
        self.assertEqual(dict(features), ENTRIES)
        self.assertEqual(fingerprint, hashlib.sha256(self.snapshot.read_bytes()).hexdigest())

    def test_a_hash_without_an_entry_gets_a_line_that_says_so(self):
        rows = copy.deepcopy(ROWS)
        for row in rows:
            row["cnf_sha256"] = "0" * 64
        self.write(rows={1: rows})
        lines = [json.loads(line) for line in self.snapshot.read_text(encoding="utf-8").splitlines()]
        [features] = [line for line in lines if line["type"] == "features"]
        self.assertEqual((features["cnf_sha256"], features["entry"]), ("0" * 64, None))
        self.assertEqual(dict(read_snapshot(self.snapshot)[1]), {})

    def test_a_request_stored_with_a_lone_surrogate_is_written_and_read_back(self):
        request = {**PLAN.normalized, "title": "odd \ud800 text"}
        self.write([header(request=request)])
        self.assertEqual(read_snapshot(self.snapshot)[0][0].request["title"], "odd \ud800 text")

    def test_the_same_data_gives_the_same_fingerprint(self):
        written = self.write()
        first = read_snapshot(self.snapshot)[2]
        # The server matches a done export by the fingerprint write_snapshot gives (MUST 14).
        self.assertEqual(written, first)
        self.write()
        self.assertEqual(read_snapshot(self.snapshot)[2], first)
        rows = copy.deepcopy(ROWS)
        rows[0]["elapsed"] += 1
        self.write(rows={1: rows})
        self.assertNotEqual(read_snapshot(self.snapshot)[2], first)


class ManifestInterpreterTests(SnapshotCase):
    """The manifest's top-level interpreter (plan tagged-benchmarks, requirement 21)."""

    def manifest(self, *benchmarks):
        headers = []
        for job_id, (interpreter, implementation) in enumerate(benchmarks, 1):
            entry = header(job_id)
            entry["request"].pop("interpreter", None)
            if interpreter:
                entry["request"]["interpreter"] = interpreter
            entry["environment"]["python_implementation"] = implementation
            headers.append(entry)
        self.write(headers)
        self.run_job(files=())
        return json.loads(self.zip_read("manifest.json"))

    def test_one_shared_interpreter_is_named_and_each_request_stays_as_it_is(self):
        # The second benchmark is from before the field: its environment says that it ran on PyPy.
        manifest = self.manifest(("pypy", "PyPy"), (None, "PyPy"))
        self.assertEqual(manifest["interpreter"], "pypy")
        self.assertEqual([item["request"].get("interpreter") for item in manifest["benchmarks"]], ["pypy", None])

    def test_mixed_interpreters_give_no_key(self):
        self.assertNotIn("interpreter", self.manifest(("python", "CPython"), ("pypy", "PyPy")))

    def test_each_benchmark_names_the_interpreter_that_it_ran_on(self):
        # #814: the second benchmark is from before the field, so only its entry can say that it ran on PyPy.
        manifest = self.manifest(("python", "CPython"), (None, "PyPy"))
        self.assertEqual([item.get("interpreter") for item in manifest["benchmarks"]], ["python", "pypy"])
        self.assertEqual([item["request"].get("interpreter") for item in manifest["benchmarks"]], ["python", None])


class RequestTests(unittest.TestCase):
    def test_a_request_is_normalized_and_bad_ones_name_their_field(self):
        self.assertEqual(
            parse_export_request({"jobs": [3, 1, 3], "files": ["cnf", "instances"]}),
            {"jobs": [3, 1], "files": ["instances", "cnf"]},
        )
        self.assertEqual(parse_export_request({"jobs": [1]}), {"jobs": [1], "files": []})
        for raw, field in (
            ({"jobs": []}, "jobs"),
            ({"jobs": "1"}, "jobs"),
            ({"jobs": [True]}, "jobs"),
            ({"jobs": [1.5]}, "jobs"),
            ({"jobs": [1], "files": ["runs"]}, "files"),
            ({"jobs": [1], "files": "cnf"}, "files"),
        ):
            with self.subTest(raw=raw):
                with self.assertRaises(ParamError) as caught:
                    parse_export_request(raw)
                self.assertIn(field, caught.exception.errors)


class ExportJobTests(SnapshotCase):
    def test_the_job_writes_the_zip_reports_progress_by_case_and_deletes_the_snapshot(self):
        self.write()
        fingerprint = hashlib.sha256(self.snapshot.read_bytes()).hexdigest()
        events = self.run_job()

        self.assertEqual(events[-1].type, EVENT_DONE, [event.message for event in events])
        self.assertFalse(self.snapshot.exists())
        self.assertFalse((self.folder / PARTIAL_ZIP).exists())
        self.assertIn("runs.csv", self.zip_names())
        self.assertEqual(len([name for name in self.zip_names() if name.startswith("cnf/")]), CASES)
        manifest = json.loads(self.zip_read("manifest.json"))
        self.assertEqual(manifest["fingerprint"], fingerprint)
        self.assertEqual([b["label"] for b in manifest["benchmarks"]], ["J1"])
        self.assertEqual(len(list(csv.DictReader(io.StringIO(self.zip_read("runs.csv"))))), len(ROWS))

        progress = [(event.current, event.total) for event in events if event.type == EVENT_PROGRESS]
        self.assertEqual(progress[0], (0, CASES))
        self.assertEqual(progress[-1], (CASES, CASES))
        self.assertEqual(len(progress), CASES + 1)
        [result] = [event.payload for event in events if event.type == EVENT_RESULT]
        self.assertEqual(result["fingerprint"], fingerprint)
        self.assertEqual(result["format_version"], manifest["format_version"])
        self.assertEqual(result["mismatched_cases"], 0)
        self.assertEqual((result["cases"], result["runs"]), (CASES, len(ROWS)))

    def test_without_cnf_files_progress_still_counts_cases(self):
        self.write()
        events = self.run_job(files=("instances",))
        self.assertEqual(events[-1].type, EVENT_DONE)
        self.assertEqual([(e.current, e.total) for e in events if e.type == EVENT_PROGRESS][0], (0, CASES))
        self.assertNotIn("dictionary.json", self.zip_names())

    def test_a_mismatch_count_is_in_the_result_and_the_log_when_the_job_ends(self):
        rows = copy.deepcopy(ROWS)
        rows[0]["cnf_sha256"] = "1" * 64
        self.write(rows={1: rows})
        events = self.run_job()
        self.assertEqual(events[-1].type, EVENT_DONE)
        [result] = [event.payload for event in events if event.type == EVENT_RESULT]
        self.assertEqual(result["mismatched_cases"], 1)
        logs = [event.message for event in events if event.type == EVENT_LOG]
        self.assertIn("1 case did not match the stored formula or could not be rebuilt; their CNF files are left out", logs)

    def test_stop_deletes_the_partial_zip_and_the_snapshot_and_ends_cancelled(self):
        self.write()
        token = RunToken()
        token.cancel()
        events = self.run_job(token=token)
        self.assertEqual(events[-1].type, EVENT_CANCELLED)
        self.assertEqual(sorted(path.name for path in self.folder.iterdir()), [])

    def test_stop_between_cases_ends_cancelled(self):
        self.write()
        token = RunToken()
        events = []

        def emit(event):
            events.append(event)
            if event.type == EVENT_PROGRESS and event.current == 2:
                token.cancel()

        execute_job("export", {"jobs": [1], "files": ["cnf"]}, str(self.folder), emit, token)
        self.assertEqual(events[-1].type, EVENT_CANCELLED)
        self.assertLess(max(e.current for e in events if e.type == EVENT_PROGRESS), CASES)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_a_full_disk_deletes_the_partial_zip_and_fails_with_the_message(self):
        self.write()
        full = OSError(28, "No space left on device")
        with mock.patch("sat_core.export.write_runs_csv", side_effect=full):
            events = self.run_job()
        self.assertEqual(events[-1].type, EVENT_ERROR)
        self.assertIn("No space left on device", events[-1].message)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_a_missing_snapshot_fails_the_job(self):
        events = self.run_job()
        self.assertEqual(events[-1].type, EVENT_ERROR)
        self.assertEqual(list(self.folder.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
