# 0012. The process visualiser is a React Flow page in the frontend project

- **Status:** Accepted (2026-12-02)
- **Decided by:** the owner

## Context

The plan [process-visualiser](../plans/done/process-visualiser.md) needs one big
map of the runtime (processes with their threads, channels, the database) and
a page per scenario. The first build (VIS-1, hand-drawn SVG, no library, as
the other visualisers in `docs/visualisations/`) was rejected: every pipe was
a list of coordinates written by hand and missed its thread, threads were
plain rectangles, the database was missing.

## Decision

The page is a second entry of the `frontend/` project
(`frontend/processes/index.html`, code in `frontend/src/processes/`) built on
`@xyflow/react`. Processes are group nodes, threads are nodes inside them,
channels are edges between connection points. The page is bundled by the
frontend build, served by the Python server at `/processes/index.html`, and
loads nothing from another site.

## Alternatives considered

- **Hand-drawn SVG, no library:** tried, see Context; the pipe geometry is
  the part a library already does.
- **Standalone HTML with a vendored pan and zoom file:** the pipe
  coordinates would still be ours.
- **Animated mermaid or D3 from a CDN:** no nested boxes with lanes and fill
  levels; a CDN breaks offline use.
- **Automatic layout (ELK, dagre):** a second dependency for a handful of
  nodes; positions are written per scenario instead.

## Consequences

- One new frontend dependency to keep current; the Python side is unchanged.
- The page is built, not hand-written HTML, so it is not on GitHub Pages
  (which serves `docs/`); the app and the Learn page serve it.
- The other visualisers (`docs/visualisations/`) stay plain HTML.
- If React Flow cannot carry the nested threads and a moving message (the
  spike, item 0 of the plan), this ADR is superseded.
