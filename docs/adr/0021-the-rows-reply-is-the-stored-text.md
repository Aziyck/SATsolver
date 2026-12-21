# 0021. The rows reply is the stored text

- **Status:** Accepted (2026-12-21)
- **Decided by:** the owner, in #620

## Context

`GET /api/jobs/{id}/rows` read every row of a benchmark from the database,
parsed each one, and encoded them all again as JSON on the event loop. At
200,000 rows (the run limit) every other request, Stop included, waited about
1 s. The store's lock was only one part of that wait. A garbage collection
over the parsed rows, the freeing of them and the encoding were the others.

## Decision

The endpoint sends the JSON text of each row as the `rows` table holds it.
It reads and sends the text in batches of `ROW_BATCH`, and takes the store's
lock once per batch. The server does not parse a row for this reply. The one
exception is a batch that holds `Infinity` or `NaN`: they are not JSON, so the
reply has `null` there.

## Alternatives considered

- **Read in batches, but parse the rows.** The lock is free between batches.
  The garbage collection, the freeing and the encoding stay.
- **A second database connection for reads.** It also removes only the lock's
  part: a thread that asks for a job still waited about 0.3 s.
- **The stored text as one reply.** The longest wait was 0.41 to 0.48 s,
  because the server handles one text of 177 MB.

## Consequences

- At 200,000 rows the longest wait of another request is about 0.01 s, and
  the reply takes about 1.1 s instead of 4.6 s.
- The reply has the fields that the row had when it was stored. A change to
  old rows needs a migration of the table, or a rule in the frontend. A field
  computed at read time would bring the parsing back.
- The reply has no `Content-Length`. An error in the middle of the read, or a
  delete of the benchmark, ends the connection, and the browser's request
  fails. The reply never ends as valid JSON with a part of the rows.
