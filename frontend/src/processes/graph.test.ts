import { Position } from "@xyflow/react";
import { describe, expect, it } from "vitest";
import { CHANNELS, centreOf, layoutParts } from "./catalogue";
import { buildGraph, endAnchor, focusCss, focusOf, labelPoint, portsOf, zonesOf, type Port } from "./graph";

describe("the graph built from the catalogue", () => {
  const { parts, channels, nodes, edges } = buildGraph();

  it("has a node for every part and an edge for every channel", () => {
    expect(nodes.map((n) => n.id).sort()).toEqual(parts.map((p) => p.id).sort());
    expect(edges.map((e) => e.id).sort()).toEqual(CHANNELS.map((c) => c.id).sort());
  });

  it("nests rows in the card they belong to", () => {
    for (const part of parts) {
      expect(nodes.find((n) => n.id === part.id)!.parentId, part.id).toBe(part.type === "row" ? part.parent : undefined);
    }
  });

  it("draws a port for both ends of every edge, on the side the catalogue names", () => {
    for (const edge of edges) {
      const channel = channels.find((c) => c.id === edge.id)!;
      for (const [id, handle, side] of [
        [edge.source, edge.sourceHandle, channel.from[1]],
        [edge.target, edge.targetHandle, channel.to[1]],
      ] as const) {
        const ports = (nodes.find((n) => n.id === id)!.data as { ports: Port[] }).ports;
        expect(ports.find((p) => p.id === handle)?.side, `${edge.id}: ${handle} on ${id}`).toBe(side);
      }
    }
  });

  it("orders the ports of one side by where the other end sits, top to bottom", () => {
    const otherY = (portId: string) => {
      const [channelId, end] = portId.split(":");
      const c = channels.find((x) => x.id === channelId)!;
      return centreOf(parts, (end === "s" ? c.to : c.from)[0]).y;
    };
    for (const [partId, ports] of portsOf(parts, channels)) {
      for (const side of ["l", "r"]) {
        const mine = ports.filter((p) => p.side === side);
        for (let i = 1; i < mine.length; i++) {
          expect(mine[i].top, `${partId} ${side}`).toBeGreaterThan(mine[i - 1].top);
          expect(otherY(mine[i].id), `${partId} ${side}`).toBeGreaterThanOrEqual(otherY(mine[i - 1].id));
        }
      }
    }
  });

  it("gives each bundle one chip, on its first channel", () => {
    const leads = edges.filter((e) => (e.data as { bundleLead?: boolean }).bundleLead).map((e) => e.id);
    expect(leads.sort()).toEqual(["pipe-stdin-1", "pipe-stdin-2", "pipe-stdin-job"]);
  });

  it("still builds with the helper threads hidden", () => {
    const hidden = buildGraph(undefined, false);
    expect(hidden.nodes.some((n) => n.id === "job-feeder")).toBe(false);
    expect(hidden.edges.length).toBeLessThan(edges.length * 0.6);
  });
});

describe("the zones", () => {
  it("enclose their cards and disks, and move with them", () => {
    const parts = layoutParts({ positions: { db: { x: 400, y: 900 } }, order: {} });
    const server = zonesOf(parts).find((z) => z.zone === "server")!;
    expect(server.y + server.h).toBeGreaterThan(900 + 72);
    const job = zonesOf(parts).find((z) => z.zone === "job")!;
    for (const p of parts) {
      if (p.type !== "process" || p.zone !== "job") continue;
      expect(p.x >= job.x && p.x + p.w <= job.x + job.w && p.y >= job.y && p.y + p.h <= job.y + job.h, p.id).toBe(true);
    }
  });
});

describe("focus on hover", () => {
  const { parts, channels } = buildGraph();

  it("brings a channel forward with the two parts it joins and their cards", () => {
    const { nodes, edges } = focusOf({ type: "edge", id: "event-queue" }, parts, channels);
    expect([...edges]).toEqual(["event-queue"]);
    expect([...nodes].sort()).toEqual(["job", "job-feeder", "reader", "server"]);
  });

  it("brings a whole bundle forward when one of its pipes is hovered", () => {
    const { edges } = focusOf({ type: "edge", id: "pipe-stdout-job" }, parts, channels);
    expect([...edges].sort()).toEqual(["pipe-stderr-job", "pipe-stdin-job", "pipe-stdout-job"]);
  });

  it("brings a card forward with its rows' channels and the parts at their other ends", () => {
    const { nodes, edges } = focusOf({ type: "node", id: "child-job" }, parts, channels);
    expect(edges.has("pipe-stdin-job")).toBe(true);
    expect(edges.has("lifeline-job")).toBe(true);
    expect(edges.has("pipe-stdin-1")).toBe(false);
    expect(nodes.has("job-writer")).toBe(true);
    expect(nodes.has("worker-1")).toBe(false);
  });

  it("brings a thread forward without its sibling threads' channels", () => {
    const { edges } = focusOf({ type: "node", id: "job-reader-err" }, parts, channels);
    expect(edges.has("pipe-stderr-job")).toBe(true);
    expect(edges.has("pipe-stdout-job")).toBe(false);
  });
});

describe("the focus style sheet", () => {
  it("is empty without a focus", () => {
    expect(focusCss(null)).toBe("");
  });

  it("fades everything and brings back exactly the focused parts, channels and their labels", () => {
    const css = focusCss({ nodes: new Set(["job"]), edges: new Set(["put"]) });
    expect(css).toContain(".react-flow__node, .react-flow__edge .channel, .channel-label { opacity: 0.15; }");
    expect(css).toContain('.react-flow__node[data-id="job"] { opacity: 1; }');
    expect(css).toContain('.react-flow__edge[data-id="put"] .channel');
    expect(css).toContain('.channel-label[data-edge="put"]');
    expect(css).not.toContain("server");
    expect(css).not.toContain("data-bundle");
  });

  it("swaps a bundle's one chip for its pipes' own chips", () => {
    const css = focusCss({ nodes: new Set(), edges: new Set(["pipe-stdin-job"]) }, CHANNELS);
    expect(css).toContain('.channel-label[data-bundle="std-job"] { display: none; }');
    expect(css).toContain('.channel-label[data-edge="pipe-stdin-job"] { opacity: 1; display: block;');
  });
});

describe("where a label chip goes", () => {
  const e = { sourceX: 0, sourceY: 10, targetX: 200, targetY: 90, sourcePosition: Position.Right, targetPosition: Position.Left };

  it("sits on the first straight piece when it has room", () => {
    expect(labelPoint(e, 0.5, [100, 50])).toEqual([50, 10]);
  });

  it("moves to the last piece when the first is too short", () => {
    expect(labelPoint(e, 0.1, [100, 50])).toEqual([110, 90]);
  });

  it("sits further along its piece when told to", () => {
    expect(labelPoint(e, 0.5, [100, 50], 0.25)).toEqual([25, 10]);
  });

  it("sits just outside the card a merged line arrives at, growing away from it", () => {
    expect(endAnchor(e)).toEqual({ x: 186, y: 90, shift: "-100%" });
    expect(endAnchor({ ...e, targetPosition: Position.Right })).toEqual({ x: 214, y: 90, shift: "0%" });
  });

  it("keeps the middle of a loop", () => {
    expect(labelPoint({ ...e, targetPosition: Position.Right }, 0.5, [7, 8])).toEqual([7, 8]);
  });
});
