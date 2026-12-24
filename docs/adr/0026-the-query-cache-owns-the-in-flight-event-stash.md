# 0026. The query cache owns the in-flight event stash

- **Status:** Accepted (2026-12-24)
- **Decided by:** the owner, in #131 (2026-12-19)

## Context

A row or a result can reach the browser over the WebSocket while a fetch of
the same job is in flight, and the reply can be older. `live.ts` keeps such
events and merges them into the reply. Before this decision, each caller ran
that merge: it wrapped its request in `trackFetch` and then called a merge
function. A caller that left out the wrapper lost rows (#131). A fetch that
failed never reached the merge, so its events went into a later job with the
same number (#132).

## Decision

The React Query cache decides when to stash and when to merge.

- `applyEvents` stashes an event only while the cache reports the query as
  fetching. The stash belongs to that one query.
- `watchQueryCache` listens to the cache. It merges the stash into each reply,
  and it empties the stash before each new request, a retry included.
- A query function only fetches. It knows nothing about the stash.

## Alternatives considered

- **Query defaults for `["rows"]`.** The defaults would hold the one tracked
  query function. A caller with its own `queryFn` overrides a default, so a
  caller could still lose rows.
- **A merge through `structuralSharing`.** React Query calls this option for
  each write to the cache, its own replies and ours alike, so the merge cannot
  tell them apart. It is also an option of a query, which a caller can leave
  out.

## Consequences

- A new caller of `["job", id]` or `["rows", id]` loses no events with a plain
  query function. Callers still use `jobOptions` and `rowsOptions`, which
  refuse the fetch of a deleted job without a request (#363).
- `fetchQuery` and `ensureQueryData` return the raw reply. Only the cache holds
  the merged one, so code reads it with `useQuery` or `useQueries`.
- The merge depends on `action.manual`, the flag that tells our cache writes
  from replies. React Query has it in its types, but not in its docs. A test in
  `frontend/src/api/live.test.ts` pins it, so an upgrade that changes the flag
  fails there.
- A test that needs the merge calls `watchQueryCache` on its query client.
