# Adding a problem or a solver

Problems and solvers are plug-ins: each one is declared in a single place and
the rest of the app (forms, previews, benchmarks, CSV, API) picks it up from
the declaration. This guide walks through a complete new problem, then a new
solver. Read [Architecture](architecture.md) first if you have not.

## Adding a problem

As an example we add **Vertex Cover**: choose k nodes so that every edge has
at least one chosen end. It is a graph problem, so it reuses the graph inputs
(`G(n,p)`, `G(n,m)`, `G(n,d)`, manual edges), the graph drawing and graph
suites.

### 1. Design the encoding

Write it down before coding. Reuse the slot encoding of Independent Set and
Clique:

- variable `x(s, v)`: "slot s of the cover holds node v", for slots
  `1..k` and nodes `1..n`, numbered `readable_pair_var(s, v, n)`;
- each slot holds exactly one node, and no node fills two slots (so the cover
  has exactly k distinct nodes);
- for every edge `(u, v)`: some slot holds u or some slot holds v, that is
  the clause `x(1,u) or ... or x(k,u) or x(1,v) or ... or x(k,v)`.

Size: `n*k` variables; `k` + `k*C(n,2)` + `n*C(k,2)` + `|E|` clauses. A cover
of size k exists if and only if the formula is satisfiable (a smaller cover
can always be padded with extra nodes).

Build the clauses from the shared encodings in `problems/encoding.py`. Do not
write the loops by hand:

- "At most one of these": use `at_most_one(literals, encoding, helpers)`. To
  let the user choose the encoding, add `amo_encoding_field()` to the fields,
  as Sudoku, N-Queens and Hamiltonian Path do.
- "Exactly k of these": use `exactly_k(literals, k, helpers)`. Independent
  Set and Clique use it for their `counter` choice.
- "Exactly k distinct nodes": reuse the slots of `problems/independent_set.py`
  (`slot_clauses`, `slot_var`), as Vertex Cover does below.

When none fits, add the new encoding to `problems/encoding.py`, next to the
others, with its size function for `estimate()`. A new at-most-one encoding
is one more entry in `AMO_ENCODINGS`.

Helper variables are the variables that an encoding adds and that the answer
does not read. Take them from one `HelperVars(highest_readable)` per instance.
It numbers them one after the other, above the highest readable number. So
the readable numbers are the same for every choice, and the decoder ignores
the helpers. [Encodings](../algorithms/encodings.md#at-most-one-encodings)
describes each choice and its size.

If the problem offers an encoding field, add it to the tables of the tests.
In `tests/test_encodings.py`, add the field to `ENCODING_FIELDS`, SAT and
UNSAT instances to `AGREEMENT_CASES`, and an instance with few solutions to
`ENUMERABLE_CASES`. In `tests/test_encoding_sweep.py`, add a sweep of the
field to `SWEEPS`. The tests then check every combination of the values of the
problem's fields: the same status and answers, helpers above the readable
numbers, an `estimate()` that matches the instance, a case label per
combination and a CSV column. `symmetry_breaking` differs in one point: it
removes answers ([Optional clauses](#optional-clauses)).

#### Optional clauses

Some clauses are not needed, but they can change how fast a solver is. Offer
them as a field, so that a benchmark can compare both values:

- `implied_clauses`: the problem has a rule that follows from its other
  clauses and that a solver finds only by search. In Sudoku, "each digit
  appears at least once in each row, column and box" follows from "at most
  once" and "each cell has a digit".
- `symmetry_breaking`: many solutions are copies of each other, for example a
  coloring with two colors swapped. The clauses must keep at least one copy of
  each solution. Write down why they do: a wrong rule gives a false UNSAT,
  which the app cannot always detect.
  Two rules on one problem can be correct alone and wrong together, so a
  second rule needs a proof and a test of both.

- A field that leaves clauses out: the encoder writes clauses that the answer
  does not need, such as "at most one color per node" in Graph Coloring
  (`node_colors`). The decoder must still give a valid answer, and the kept
  clauses keep their order. Its values name what they keep, the default is the
  full formula, and the rules below about texts, `estimate()`, labels and test
  tables hold for it too.

Leave the field out when no case holds. When you add clauses, copy
`implied_clauses` of `problems/sudoku.py`:

- Use a `choice` field with the values `off` (default) and `on`, and
  `sweepable=True`. Do not use a `bool`: in a benchmark, the user cannot
  select both of its values.
- Start each text with the title of the problem. A benchmark with several
  problems shows one text per field: that of the first problem, or of the
  first problem that always shows the field when others hide it (`show_if`).
- Say in the text of each value what it adds and how many clauses. The Solve
  page shows the text of the selected value. Say in `help` what `on` adds,
  because the benchmark builder shows `help`.
- Add the clauses after all the others. With `off`, the encoder must give the
  same clauses in the same order as without the field.
- Count the clauses in `estimate()`. When their number is known only once the
  instance is built, count the most there can be, and allow the difference in
  `test_estimate_equals_the_built_instance_or_is_at_most_5_percent_above`.
- Add the value to the case label with `label_with_choice`
  (`problems/encoding.py`). It leaves the label of the default as it was.
- Add the field to the same test tables as an encoding field. For
  `symmetry_breaking`, also add small instances to `SYMMETRY_CASES`, and to
  `COPIES_OF_AN_ANSWER` a function that lists the copies of an answer. The
  tests then check that each answer with `on` is also an answer with `off`, and
  that each answer with `off` is a copy of one that is kept. When the decoder
  hides the difference between two copies, add a function to
  `ANSWERS_WITH_COPIES` that lists the answers with it (Independent Set and
  Clique do so, because their decoder sorts the nodes). Graph Coloring
  (`problems/graph_coloring.py`) is the example. N-Queens and Hamiltonian Path
  are shorter ones.

### 2. Write the module

Create `problems/vertex_cover.py`:

```python
"""
Vertex cover of size k.

Variable x(s, v) = "slot s of the cover holds node v", numbered
readable_pair_var(s, v, n).

Clauses:
- each slot holds exactly one node, and a node fills at most one slot;
- every edge has a chosen end: x(1,u) or ... or x(k,u) or x(1,v) or ... or x(k,v).
"""

from __future__ import annotations

from typing import Any

from problems.base import fact, register_problem
from problems.encoding import comb2
from problems.graph import Graph, GraphProblemSpec, expected_edges, graph_fields
from problems.independent_set import TARGET_FIELD, decode_selection, slot_clauses, slot_var, validate_target
from sat_core.models import ProblemInstance


@register_problem
class VertexCover(GraphProblemSpec):
    key = "vertex_cover"
    title = "Vertex Cover"
    summary = "Choose k nodes so that every edge touches at least one of them."
    description = (
        "Variables x(s,v) mean slot s of the cover holds node v. Each of the k slots holds "
        "exactly one node, no node fills two slots, and every edge has a chosen end."
    )
    fields = graph_fields() + (TARGET_FIELD,)

    def validate(self, params: dict[str, Any]) -> None:
        validate_target(params)

    def estimate(self, params: dict[str, Any]) -> dict[str, int]:
        n, k = params["nodes"], params["target"]
        clauses = k + k * comb2(n) + n * comb2(k) + expected_edges(params)
        return {"variables": n * k, "clauses": int(clauses)}

    def encode_graph(self, graph: Graph, params: dict[str, Any]) -> ProblemInstance:
        nodes, target = graph.nodes, params["target"]
        clauses = slot_clauses(nodes, target)
        for u, v in graph.edges:
            clauses.append(
                [slot_var(slot, u, nodes) for slot in range(1, target + 1)]
                + [slot_var(slot, v, nodes) for slot in range(1, target + 1)]
            )
        return ProblemInstance(
            name=self.title,
            problem_type=self.key,
            clauses=clauses,
            metadata={"target": target},
            decoder=lambda solution: decode_selection(solution, nodes, target),
        )

    def check(self, instance: ProblemInstance, decoded: Any) -> list[str]:
        chosen = set(decoded["selected"])
        errors = []
        if len(chosen) != instance.metadata["target"]:
            errors.append(f"expected {instance.metadata['target']} distinct nodes, got {len(chosen)}")
        for u, v in self.graph_of(instance).edges:
            if u not in chosen and v not in chosen:
                errors.append(f"edge {u}-{v} is not covered")
        return errors[:20]

    def describe(self, instance: ProblemInstance) -> list[dict[str, Any]]:
        return [fact("Target k", instance.metadata["target"])] + super().describe(instance)
```

What each piece does:

| Member | Used for |
|---|---|
| `key`, `title`, `summary`, `description` | URLs, cards, the (i) help, the catalog |
| `fields` | the form, validation, benchmark sweeps, CSV columns, case labels |
| `validate()` | cross-field checks, raised as `ParamError({field: message})` |
| `estimate()` | the size badge, the plan panel, and the `MAX_CLAUSES` guard; keep it close to the real counts |
| `encode_graph()` / `encode()` | the CNF and a decoder that turns a model into the answer |
| `check()` | an independent check of the decoded answer; an empty list means valid |
| `describe()` | facts listed under the answer |

#### Parameter fields

A `ParamField` (`sat_core/params.py`) is the single description of a
parameter. It drives validation, benchmark sweeps, CSV columns, case labels,
the forms with their reset buttons, and the Settings/Setup tables on job
pages. The frontend never hard-codes a field: declaring or changing one in
Python is enough.

| Option | Effect |
|---|---|
| kind | `int`, `float`, `bool`, `choice`, `text`, `seed`, `edges`, `sudoku_grid`, `cnf` |
| `default`, `minimum`, `maximum`, `step`, `unit`, `placeholder`, `optional` | validation and how the input looks |
| `benchmark_placeholder` | what a blank value means in a benchmark, when that is not `placeholder`: the solver seed is `random` on the Solve page and `from the benchmark seed` in a benchmark |
| `help` | shown next to the input and in the Settings/Setup tables, so say what the option does, not just its name. A sweepable `choice` field needs one: the benchmark builder does not show the texts of its choices |
| `sweepable=True` | benchmarks may pass a list or a range (`"1..30"`, `"0.1..0.5:0.1"`) |
| `show_if=(("graph_mode", ("manual",)),)` | the field exists only while another field has one of those values; a hidden field keeps its default |
| `short="n"` | the field is part of the case label (`n=50 r=4.26 ...`) |
| `advanced=True` | the field sits under "Advanced options" |
| `group` | the fields that belong together: `graph` for the shared graph fields, `simplify` for the switches that simplify the formula before a solver starts |

A new field whose default keeps the old formula changes no derived solver
seed. A changed default does change the derived seeds of the problem: say so
in the pull request ([ADR 0023](../adr/0023-only-changed-parameters-count-in-a-derived-seed.md)).

A field may only depend (`show_if`) on fields declared before it and
shown always (no `show_if` of their own: the server and the form would
disagree about a field hidden behind a hidden one); `check_field_order`
enforces both when the problem is registered. Report bad
values as `ParamError({field_name: message})`: the API returns them as
`422 {"message", "errors"}` and the forms show each message at its field.

`GraphProblemSpec` supplies `encode()` (build the graph, then call
`encode_graph`), `visual()` and `preview()` (the graph drawing), and the graph
facts. For a problem that is not a graph, subclass `ProblemSpec` directly and
implement `encode(params)` plus, if useful, `visual()` and `preview()`; see
`problems/n_queens.py` for a small complete example.

Optional hooks:

- `expected_status(instance)`: return `"SAT"` or `"UNSAT"` when the answer is
  known by construction (planted formulas, N-Queens with n = 2 or 3).
  Benchmarks flag answers that contradict it.
- `case_label(params)`: override the automatic label built from the fields'
  `short` names.
- `optional_answer_keys`: keys of the decoded answer that a benchmark row
  drops when the answer is longer than 16,000 characters with them.
- `result_view`: how the answer is drawn. Graph problems use `graph`, which
  highlights `decoded["selected"]` nodes, a `decoded["path"]`, or a
  `decoded["coloring"]` (with `decoded["extra_colors"]`, a node with several
  colors is a pie). Other views: `sudoku` (`decoded["grid"]`), `queens`
  (`decoded["queens"]`), `assignment` (`decoded["bits"]`).

### 3. Register it

Add the import to `problems/__init__.py`. The position sets the order of the
cards in the UI:

```python
from problems import clique  # noqa: F401
from problems import vertex_cover  # noqa: F401
from problems import random_3sat  # noqa: F401
```

Optionally add a card picture `assets/vertex_cover.jpg` and set
`image = "vertex_cover.jpg"` on the class.

That is all for the backend. Restart `python -m sat_web` and the problem
appears on the Solve page, in the benchmark builder (and, being a graph
problem, in graph suites with the other graph problems).

### 4. Test it

Add tests to `tests/test_problems.py` (or a new `tests/test_vertex_cover.py`):

```python
import unittest

from problems import build_problem, get_problem
from sat_core.solver_registry import run_solver


class VertexCoverTests(unittest.TestCase):
    def solve(self, params):
        spec = get_problem("vertex_cover")
        instance = build_problem("vertex_cover", params)
        result = run_solver(instance.clauses, "cdcl")
        decoded = spec.decode(instance, result.solution) if result.solution else None
        return spec, instance, result, decoded

    def test_path_graph_needs_two_nodes(self):
        params = {"graph_mode": "manual", "nodes": 4, "edges": "1-2, 2-3, 3-4", "target": 2}
        spec, instance, result, decoded = self.solve(params)
        self.assertEqual(result.status, "SAT")
        self.assertEqual(spec.check(instance, decoded), [])

        spec, instance, result, decoded = self.solve({**params, "target": 1})
        self.assertEqual(result.status, "UNSAT")

    def test_estimate_matches_manual_graph(self):
        params = {"graph_mode": "manual", "nodes": 5, "edges": "1-2, 2-3, 4-5", "target": 2}
        instance = build_problem("vertex_cover", params)
        estimate = get_problem("vertex_cover").estimate(get_problem("vertex_cover").parse(params))
        self.assertEqual(estimate["clauses"], len(instance.clauses))
        self.assertEqual(estimate["variables"], instance.variable_count)

    def test_check_rejects_an_uncovered_edge(self):
        instance = build_problem("vertex_cover", {"graph_mode": "manual", "nodes": 3, "edges": "1-2, 2-3", "target": 1})
        errors = get_problem("vertex_cover").check(instance, {"selected": [1]})
        self.assertIn("edge 2-3 is not covered", errors)
```

Good tests for any encoder:

- a tiny SAT instance and a tiny UNSAT instance, solved with CDCL;
- `check()` accepts the solver's answer and rejects a broken one: add the
  problem to `WRONG_ANSWERS` in `tests/test_problems.py` (a test fails for a
  problem with its own `check()` that is missing there);
- `estimate()` equals the real counts on a manual input, or is an upper bound
  when a count is known only once the instance is built;
- for generators: the same seed gives the same instance;
- for a graph problem: CDCL agrees with an answer found without SAT, on small
  random graphs. Add the problem to `tests/test_graph_encodings.py`.

Then run `python scripts/run_tests.py` (or `python -m unittest discover -s tests`).

### 5. Document it

Add the encoding to [docs/algorithms/encodings.md](../algorithms/encodings.md)
and the problem to the table in the [user guide](user-guide.md).

### A new kind of answer picture

Only needed when none of `sudoku`, `queens`, `graph` or `assignment` fits:

1. add the name to `RESULT_VIEWS` in `problems/base.py`;
2. add it to the `ResultView` type in `frontend/src/api/types.ts`;
3. write a component in `frontend/src/components/views/` that draws
   `visual` (the input, from `ProblemSpec.visual()`) and `decoded` (the
   answer, or `null` before solving);
4. add a `case` for it in `frontend/src/components/views/ProblemViews.tsx`.

## Adding a solver

### 1. Implement it

Put the algorithm in `solvers/<name>.py`. Follow the shape of the existing
solvers:

```python
from sat_core.runtime import EVENT_LOG, cancellation_status, emit, search_starts, stop_requested


def my_solver(clauses, *, return_stats=False, event_callback=None, cancel_token=None, options=None):
    options = options or {}
    stats = {"status": None, "decisions": 0}
    ...                                          # the setup: copy the formula
    search_starts()
    for step in ...:
        if stop_requested(cancel_token):          # cancel, skip or timeout
            stats["status"] = cancellation_status(cancel_token)
            return (None, stats) if return_stats else None
        ...
    emit(event_callback, EVENT_LOG, "my_solver: found a model")
    stats["status"] = "SAT"
    return (model, stats) if return_stats else model
```

- Input: a list of clauses, each a list of non-zero ints (DIMACS literals).
- Output: `{variable: bool}` for a model, or `None`.
- Put `status` in the stats when the answer is not plain SAT/UNSAT:
  `TIMEOUT`, `CANCELLED`, `SKIPPED` (from `cancellation_status`), or
  `UNKNOWN` for an incomplete solver that gave up.
- Numeric stats (`decisions`, `conflicts`, `propagations`, `flips`, ...)
  appear in the UI and the CSV; use the existing names where they fit. For a
  new name, declare it once as a `StatSpec` in `STAT_SPECS`
  (`sat_core/solver_registry.py`): label, short name for the log line, one-line
  explanation, and whether it is a CSV column or a chart measure. A number
  without a unit that is not a count also sets `decimals`, or the page rounds it.
  `tests/test_stat_catalog.py` fails for a key a solver reports that the
  catalog lacks. The frontend reads labels, explanations, chart measures and
  sortable columns from the catalog, so the `StatSpec` is the only place to
  edit.
- If you keep arrays indexed by variable, mind sparse numbers: the encoders'
  readable numbers are sparse, and a DIMACS file can name one huge number.
  `array_numbering` in `solvers/formula.py` renumbers 1..n when that pays,
  as `cdcl()` and `dpll()` show (`compact_numbering` always does, as in
  `walksat()`); map the model and the debug lines back to the original
  numbers.
- Check `stop_requested(cancel_token)` often enough (every few thousand
  steps) that cancel and timeouts react within a fraction of a second. A pass
  over the whole formula takes seconds on a big one: loop over
  `until_stopped(clauses, cancel_token)` (`solvers/formula.py`), and catch its
  `CancellationError`.

### 2. Register it

In `sat_core/solver_registry.py`, declare its options and a runner that maps
them to your function's arguments:

```python
MY_FIELDS = (
    ParamField("max_steps", "Max steps", "int", default=100_000, minimum=1, help="Give up after this many steps."),
    ParamField("random_seed", "Random seed", "seed", default=None, optional=True, advanced=True,
               placeholder="random", benchmark_placeholder="from the benchmark seed"),
)


def _run_my_solver(clauses, options, log_options, event_callback, token, hand_over=False):
    solver_options = dict(log_options)
    solver_options.update(options)
    return my_solver(clauses, return_stats=True, event_callback=event_callback,
                     cancel_token=token, options=solver_options)


register_solver(
    SolverSpec(
        key="mysolver",
        title="MySolver",
        complete=False,            # True only if it can prove UNSAT
        summary="One line for the solver picker.",
        description="A few sentences for the help text.",
        fields=MY_FIELDS,
        runner=_run_my_solver,
    )
)
```

`log_options` holds the log settings only. `hand_over` is `True` when the caller
no longer reads `clauses`; only CDCL uses it, and a runner that does not may
ignore it, as `_run_my_solver` does.

Do not declare the switches **Simplify first**, **Probing** and **Elimination**: `register_solver`
puts them before the fields of every solver. Simplify first is off, unless the
`SolverSpec` has `simplify=True`. Its `simplify_setting` names the steps that Simplify first
then starts with: `"basic"`, `"probing"`, `"elimination"` or `"all"`, which is the default. When it is on, `run_solver()` gives the runner the simplified
formula and turns the runner's model back into one of the original. The solver
needs no code for it, and `options` holds only the fields that the solver
declares.

`run_solver()` turns Python's garbage collector off before it calls the
runner. Call `search_starts()` (`sat_core/runtime.py`) in the solver once its
copy of the formula is built and before the search starts. It turns the
collector on again. A solver that does not call it runs without the collector
to its end ([why](performance.md#the-garbage-collector-and-big-formulas)).

`run_solver()` wraps the runner: it applies the time limit, turns exceptions
into `ERROR` results, fills in SAT/UNSAT/UNKNOWN from `complete` when the
stats carry no status, and keeps only scalar stats. The solver now
appears in
the Solve page, the benchmark builder, limit rules and the API, and its
options in the job Settings and benchmark Setup tables (with their `help`
text), with reset-to-default buttons in the forms.

### 3. Test it

- Add the solver to `SEARCHES` in `tests/test_runtime.py`, which checks that it
  calls `search_starts()`.
- Add `tests/test_<name>.py`: small SAT and UNSAT formulas, a formula with
  unit clauses and duplicates, cancellation (a token cancelled up front
  returns `CANCELLED`), and a timeout.
- Add it to `tests/test_solver_agreement.py`: a complete solver must agree
  with brute force on random small formulas; an incomplete one must find a
  model of every satisfiable one and return `UNKNOWN` for the rest (give it a
  small budget there, or the UNSAT cases take long).
- `python scripts/benchmark_cdcl.py` runs every registered solver on the
  example files; check that yours appears and agrees with CDCL.

### 4. Document it

Add a page under `docs/algorithms/` (it shows up on the Learn page) and a
line in the solver table of the [user guide](user-guide.md).
