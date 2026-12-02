import { describe, expect, it } from "vitest";
import { CHANNELS, PARTS } from "./catalogue";
import { buildGraph } from "./graph";

describe("the graph built from the catalogue", () => {
  const { nodes, edges } = buildGraph();

  it("has a node for every part and an edge for every channel", () => {
    expect(nodes.map((n) => n.id).sort()).toEqual(PARTS.map((p) => p.id).sort());
    expect(edges.map((e) => e.id).sort()).toEqual(CHANNELS.map((c) => c.id).sort());
  });

  it("nests threads and the lock in the process they belong to", () => {
    for (const part of PARTS) {
      const node = nodes.find((n) => n.id === part.id)!;
      expect(node.parentId, part.id).toBe(part.type === "thread" || part.type === "lock" ? part.parent : undefined);
    }
  });

  it("draws every connection point an edge ends on", () => {
    for (const edge of edges) {
      for (const [id, handle] of [[edge.source, edge.sourceHandle], [edge.target, edge.targetHandle]] as const) {
        const node = nodes.find((n) => n.id === id)!;
        expect((node.data as { handles: string[] }).handles, `${edge.id}: ${handle} on ${id}`).toContain(handle);
      }
    }
  });
});
