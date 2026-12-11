# 0015. The server cleans an imported manifest

- **Status:** Accepted (2026-12-10, with the plan; recorded when the plan closed)
- **Decided by:** the repository owner
- **Plan:** [benchmark-import-manifest.md](../plans/done/benchmark-import-manifest.md)

## Context

The `manifest.json` of an extended export holds the full request of each
benchmark. An import opens these requests in the builder. A request made by
an older WizSAT can name settings that this copy no longer knows, such as
ProbSAT's old `noise` option. Rerun already drops removed solver options in
Python. The owner also wants to check a hand-written manifest without a
browser.

## Decision

The server cleans each request of a manifest. `POST /api/benchmarks/manifest`
removes each unknown setting with `clean_benchmark_request` in
`sat_web/api.py`, names it in a dropped list, and blocks a request that names
an unknown solver or problem, or that fails validation. It starts no job. The
builder opens from the cleaned request only.

The origin of an imported benchmark lives in its request, as `imported_from`,
and not in a new job column.

## Alternatives considered

- **The browser cleans:** the page compares the manifest with
  `GET /api/catalog` and opens the builder directly. Rerun's rule would then
  have a second copy in TypeScript that can drift, and a hand-written file
  could not be checked with one `curl`.
- **A job column for the origin:** a schema change for one line of text. The
  request needs no migration and goes into later exports on its own.
- **Refusing any unknown setting:** old exports would stop loading at the
  first renamed option.

## Consequences

- One rule for unknown settings, in Python, shared by the import and Rerun.
- A new request sent to `POST /api/jobs` is still not cleaned: a mistyped
  option there stays an error.
- The page needs one round trip to the server before it lists the
  benchmarks.
- The builder carries `imported_from` through its draft and sends it with
  the request.
