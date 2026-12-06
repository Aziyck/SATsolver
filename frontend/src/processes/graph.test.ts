import { Position } from "@xyflow/react";
import { describe, expect, it } from "vitest";
import { CHANNELS, centreOf, layoutParts } from "./catalogue";
import { buildGraph, bundlePoint, endAnchor, focusCss, focusOf, canDragRoute, gripOf, labelPoint, portsOf, routeOf, shiftAfterDrag, shiftRange, type ChannelData, type RouteBase, type Port, zonesOf } from "./graph";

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
    const parts = layoutParts({ positions: { db: { x: 400, y: 900 } }, order: {}, routes: {} });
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

  it("puts a bundle's chip on the last piece of its first pipe, a little after the turn", () => {
    // The turn is at x = 100; the piece to the target (x = 200) is 100 long, and 30% of it is 30.
    expect(bundlePoint(e, 0.5, [100, 50])).toEqual([130, 90]);
    // Turn at x = 190: the last piece is too short, so the chip keeps the middle.
    expect(bundlePoint(e, 0.95, [100, 50])).toEqual([100, 50]);
  });

  it("sits just outside the card a merged line arrives at, growing away from it", () => {
    expect(endAnchor(e)).toEqual({ x: 186, y: 90, shift: "-100%" });
    expect(endAnchor({ ...e, targetPosition: Position.Right })).toEqual({ x: 214, y: 90, shift: "0%" });
  });

  it("keeps the middle of a loop", () => {
    expect(labelPoint({ ...e, targetPosition: Position.Right }, 0.5, [7, 8])).toEqual([7, 8]);
    expect(labelPoint({ ...e, targetPosition: Position.Right }, 0.5, [7, 8], 0.25)).toEqual([7, 30]);
  });
});

describe("dragging a line's route", () => {
  const across = { sourceX: 100, sourceY: 0, targetX: 300, targetY: 80, sourcePosition: Position.Right, targetPosition: Position.Left };
  const back = { ...across, sourceX: 300, targetX: 100, sourcePosition: Position.Left, targetPosition: Position.Right };
  const rightLoop = { ...across, targetX: 100, sourcePosition: Position.Right, targetPosition: Position.Right };
  const leftLoop = { ...rightLoop, sourcePosition: Position.Left, targetPosition: Position.Left };
  const line: RouteBase = { loop: false, lane: 0.5, offset: 18, range: shiftRange([0.5]) };
  const loop: RouteBase = { loop: true, lane: 0.5, offset: 18, range: [0, 0] };

  it("moves the turn with the pointer, both ways round", () => {
    const shift = shiftAfterDrag(across, line, 0, 40);
    expect(shift).toBeCloseTo(0.2);
    expect(gripOf(across, routeOf(line, shift))!.x).toBeCloseTo(240);
    expect(gripOf(back, routeOf(line, shiftAfterDrag(back, line, 0, 40)))!.x).toBeCloseTo(240);
  });

  it("adds to the shift already saved", () => {
    expect(shiftAfterDrag(across, line, 0.1, 20)).toBeCloseTo(0.2);
  });

  it("keeps the turn between the two cards", () => {
    expect(routeOf(line, shiftAfterDrag(across, line, 0, 1000)).lane).toBeCloseTo(0.97);
    expect(routeOf(line, shiftAfterDrag(across, line, 0, -1000)).lane).toBeCloseTo(0.03);
  });

  it("widens a loop when dragged away from its card, and keeps it off the card", () => {
    expect(shiftAfterDrag(rightLoop, loop, 0, 10)).toBe(10);
    expect(routeOf(loop, shiftAfterDrag(rightLoop, loop, 0, -100)).offset).toBe(4);
    expect(shiftAfterDrag(leftLoop, loop, 0, -10)).toBe(10);
  });

  it("clamps a bundle's shift so that every pipe in it stays between the cards, and none drifts", () => {
    const range = shiftRange([0.1, 0.115, 0.13]);
    const pipes = [0.1, 0.115, 0.13].map((lane): RouteBase => ({ loop: false, lane, offset: 18, range }));
    const shift = shiftAfterDrag(across, pipes[0], 0, 10_000);
    const lanes = pipes.map((p) => routeOf(p, shift).lane);
    expect(lanes[2]).toBeCloseTo(0.97);
    expect(lanes[1] - lanes[0]).toBeCloseTo(0.015);
    // Dragging another pipe of the clamped bundle back a little moves it by exactly that much.
    const back10 = shiftAfterDrag(across, pipes[2], shift, -10);
    expect(routeOf(pipes[2], back10).lane).toBeCloseTo(0.97 - 0.05);
  });

  it("offers no grip where the cards were dragged past each other", () => {
    const crossed = { ...across, sourceX: 300, targetX: 100 };
    expect(canDragRoute(crossed)).toBe(false);
    expect(gripOf(crossed, routeOf(line, 0))).toBeNull();
    expect(canDragRoute(across) && canDragRoute(back) && canDragRoute(rightLoop)).toBe(true);
  });

  it("moves a whole std bundle together and leaves other lines alone", () => {
    const before = buildGraph();
    const after = buildGraph({ positions: {}, order: {}, routes: { "std-job": 0.1 } });
    const lane = (g: typeof before, id: string) => {
      const d = g.edges.find((e) => e.id === id)!.data as ChannelData;
      return routeOf(d.route, d.shift).lane;
    };
    for (const id of ["pipe-stdin-job", "pipe-stdout-job", "pipe-stderr-job"]) expect(lane(after, id) - lane(before, id), id).toBeCloseTo(0.1);
    expect(lane(after, "pipe-stdin-1")).toBe(lane(before, "pipe-stdin-1"));
  });
});
