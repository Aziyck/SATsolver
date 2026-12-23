# 0022. A large seed is text only in the frontend

- **Status:** Accepted (2026-12-23)
- **Decided by:** the owner, in #649

## Context

A seed may be any whole number that is not negative. JavaScript rounds a whole
number above 2^53 - 1 when it reads JSON, so the results page showed another
seed than the run used. Python, the database and the CSV hold the exact number.

## Decision

The server keeps sending the exact JSON number. The frontend reads such a
number as text (`parseJson` in `frontend/src/lib/json.ts`), shows its digits
and sends the text back. The server reads the text as the number. The backend
has no limit and no format that exists for one frontend.

## Alternatives considered

- **Refuse a seed above 2^53 - 1 in `sat_core`.** This puts a limit of
  JavaScript into the solver core.
- **The server sends a large seed as text.** Each other client then gets two
  types for one field, and the rows reply has to look for large numbers in
  text that it otherwise sends as it is (ADR 0021).

## Consequences

- A field that may hold a large seed has the type `number | string` in
  `frontend/src/api/types.ts`.
- A parameter with a large seed among its values counts as text on the
  results page, so a chart over it has one group per value.
- New frontend code that reads a server reply uses `parseJson`, not
  `JSON.parse`. Another frontend in JavaScript needs a rule of its own.
