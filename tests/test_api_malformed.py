"""
Valid requests with one random value made odd: no reply may be a server error (#747).

The seed is fixed, so each run sends the same requests. No job starts.
"""

import itertools
import json
import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

# First: it skips this module, or fails it, when the web dependencies are missing.
from test_api import local_client, make_settings

SEED = 747
# 360 changes in all missed #744. With 300 for each request, 20 seeds of 20 caught each of its three parts.
CHANGES_PER_REQUEST = 300

ODD_VALUES = (
    [],
    ["n_queens"],
    {},
    {"a": 1},
    "",
    "\ud835",  # half of a two-part Unicode character
    int("9" * 400),
    1e308,
    float("inf"),
    float("nan"),
    "1..2:inf",  # an infinite sweep step
    "0.1..0.2:1e-320",  # a step so small that the number of values is infinite
    None,
    True,
    -1,
)

SOLVE = {
    "problem": "clique",
    "params": {"graph_mode": "gnd", "nodes": 6, "average_degree": 2.5, "target": 3, "seed": 1},
    "solver": "walksat",
    "options": {"noise": 0.5},
    "timeout": 5,
    "log_level": "normal",
    "interpreter": "python",
}
BENCHMARK = {
    "problems": ["random_3sat"],
    "segments": [{"variables": "10..20:5", "ratio": "3, 4", "seed": 1}],
    "solvers": ["dpll", {"solver": "walksat", "options": {"noise": 0.5}, "label": "walk"}],
    "rules": [{"solver": "dpll", "action": "cap", "min_variables": 20, "seconds": 1}],
    "repeats": 2,
    "timeout": 5,
    "seed": 1,
    "title": "odd values",
    "workers": 1,
    "log_level": "normal",
    "interpreter": "python",
    "measure_memory": False,
}
GRAPHS = {
    "problems": ["clique", "independent_set"],
    "segments": [{"graph_mode": "gnm", "nodes": "5..7", "edge_count": 6, "target": 3}],
    "solvers": ["cdcl"],
}
MANIFEST = {
    "format_version": 1,
    "exported_at": "2026-01-01T00:00:00",
    "fingerprint": "abc",
    "benchmarks": [{"label": "one", "id": 1, "request": BENCHMARK}, {"label": "two", "id": 2, "request": GRAPHS}],
}

VALID = (
    ("/api/jobs", {"kind": "solve", "request": SOLVE, "title": "odd values"}),
    ("/api/jobs", {"kind": "benchmark", "request": BENCHMARK, "tag": "odd"}),
    ("/api/jobs", {"kind": "benchmark", "request": GRAPHS}),
    ("/api/benchmarks/group", {"tag": "group", "interpreter": "python", "workers": 1, "benchmarks": [{"title": "one", "request": BENCHMARK}, {"title": "two", "request": GRAPHS}]}),
    ("/api/benchmarks/group/stop", {"tag": "group"}),
    ("/api/benchmarks/group/rerun", {"tag": "group"}),
    ("/api/benchmarks/plan", {"request": BENCHMARK}),
    ("/api/benchmarks/plan", {"request": GRAPHS}),
    ("/api/benchmarks/manifest", MANIFEST),
)


def paths(value, path=()):
    """The path of every value inside `value`, containers included."""

    children = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ()
    for key, child in children:
        yield (*path, key)
        yield from paths(child, (*path, key))


def replaced(value, path, odd):
    copy = dict(value) if isinstance(value, dict) else list(value)
    copy[path[0]] = odd if len(path) == 1 else replaced(value[path[0]], path[1:], odd)
    return copy


class MalformedRequestTests(unittest.TestCase):
    def setUp(self):
        no_pypy = mock.patch("sat_web.api.find_pypy", return_value=None)
        no_pypy.start()
        self.addCleanup(no_pypy.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        settings = make_settings(folder.name, Path(folder.name) / "no-dist")
        settings.max_parallel_jobs = 0  # accepted jobs stay queued
        self.client = local_client(settings)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def send(self, endpoint, body):
        # json.dumps writes Infinity, NaN and a lone surrogate, which the client's json= argument refuses.
        text = json.dumps(body)
        try:
            response = self.client.post(endpoint, content=text, headers={"Content-Type": "application/json"})
        except Exception:
            self.fail(f"server error: POST {endpoint} {text}")
        self.assertLess(response.status_code, 500, f"POST {endpoint} {text}")
        return response

    def test_no_odd_value_gives_a_server_error(self):
        rng = random.Random(SEED)
        for endpoint, valid in VALID:
            # A request that is refused as it stands would test nothing past the first check.
            response = self.send(endpoint, valid)
            self.assertLess(response.status_code, 300, f"{endpoint} {valid}")
            # The manifest endpoint answers 200 for a refused benchmark too, and says so in "blocked".
            blocked = [entry["blocked"] for entry in response.json().get("benchmarks", []) if entry["blocked"]]
            self.assertEqual(blocked, [], f"{endpoint} {valid}")
            # sample, not choice: no change is sent twice.
            changes = list(itertools.product(paths(valid), ODD_VALUES))
            for place, odd in rng.sample(changes, min(CHANGES_PER_REQUEST, len(changes))):
                self.send(endpoint, replaced(valid, place, odd))


if __name__ == "__main__":
    unittest.main()
