import type { Edge, Node, Position } from "@xyflow/react";
import { CHANNELS, HEAD, PARTS, centreOf, type Channel, type Part, type Side } from "./catalogue";

export type ChannelData = {
  kind: Channel["kind"];
  label?: string;
  both?: boolean;
  offset?: number;
  lane?: number;
  labelAt?: number;
  /** Fill level of a pipe or queue, 0 to 1. */
  fill?: number;
  /** A message travelling along the channel. */
  message?: string;
};

/** A connection point: one end of one channel, on one side of a part, `top` pixels from the part's top. */
export type Port = { id: string; side: Side; top: number };

/** The map's one moving message and one fill level: the job's event queue, as the plan's spike asks. */
const DEMO: Record<string, Pick<ChannelData, "fill" | "message">> = { "event-queue": { fill: 0.45, message: "event" } };

/**
 * Every channel end becomes a port on its part. Ports on one side are spread
 * over the part's height and sorted by where the other end sits, so that
 * channels leaving one row do not cross each other.
 */
export function portsOf(): Map<string, Port[]> {
  const ends = new Map<string, { id: string; side: Side; otherY: number; otherX: number }[]>();
  for (const channel of CHANNELS) {
    const pairs: [[string, Side], [string, Side], string][] = [
      [channel.from, channel.to, `${channel.id}:s`],
      [channel.to, channel.from, `${channel.id}:t`],
    ];
    for (const [[part, side], [other], id] of pairs) {
      const centre = centreOf(other);
      const list = ends.get(part) ?? [];
      list.push({ id, side, otherY: centre.y, otherX: centre.x });
      ends.set(part, list);
    }
  }
  const ports = new Map<string, Port[]>();
  for (const [partId, list] of ends) {
    const part = PARTS.find((p) => p.id === partId)!;
    const result: Port[] = [];
    for (const side of ["l", "r"] as const) {
      const mine = list.filter((end) => end.side === side).sort((a, b) => a.otherY - b.otherY || a.otherX - b.otherX);
      mine.forEach((end, i) => result.push({ id: end.id, side, top: portTop(part, i, mine.length) }));
    }
    ports.set(partId, result);
  }
  return ports;
}

function portTop(part: Part, i: number, n: number): number {
  // A process's own ports (spawn, terminate, watch) sit in its header band, clear of the thread rows.
  if (part.type === "process") return n === 1 ? HEAD / 2 : 7 + (i * (HEAD - 14)) / (n - 1);
  return (part.h * (i + 1)) / (n + 1);
}

function kindOf(processId: string) {
  const part = PARTS.find((p) => p.id === processId);
  if (part?.type !== "process") throw new Error(`"${processId}" is not a process`);
  return part.kind;
}

/** What the map shows of a part: its node type and size; threads and the lock sit inside their process. */
function toNode(part: Part, ports: Port[]): Node {
  const base = { id: part.id, position: { x: part.x, y: part.y }, draggable: false, selectable: false, connectable: false, style: { width: part.w, height: part.h } };
  switch (part.type) {
    case "process":
      return { ...base, type: "process", data: { label: part.label, kind: part.kind, ports }, zIndex: 0 };
    case "thread":
      return { ...base, type: "thread", parentId: part.parent, data: { label: part.label, role: part.role, tag: part.tag, kind: kindOf(part.parent), ports }, zIndex: 1 };
    case "lock":
      return { ...base, type: "lock", parentId: part.parent, data: { label: part.label, ports }, zIndex: 1 };
    case "db":
      return { ...base, type: "db", data: { label: part.label, sub: part.sub, ports }, zIndex: 0 };
  }
}

export function buildGraph(): { nodes: Node[]; edges: Edge[] } {
  const ports = portsOf();
  const nodes = PARTS.map((part) => toNode(part, ports.get(part.id) ?? []));
  const edges: Edge[] = CHANNELS.map((channel) => ({
    id: channel.id,
    type: "channel",
    source: channel.from[0],
    sourceHandle: `${channel.id}:s`,
    target: channel.to[0],
    targetHandle: `${channel.id}:t`,
    zIndex: 2,
    interactionWidth: 14,
    data: { kind: channel.kind, label: channel.label, both: channel.both, offset: channel.offset, lane: channel.lane, labelAt: channel.labelAt, ...DEMO[channel.id] } satisfies ChannelData,
  }));
  return { nodes, edges };
}

/**
 * What a hover (or a click that pins it) brings forward: a channel with the two
 * parts it joins, or a part with every channel that touches it (for a process:
 * also its threads' channels) and the parts at their other ends.
 */
export function focusOf(target: { type: "node" | "edge"; id: string }): { nodes: Set<string>; edges: Set<string> } {
  const parentOf = (id: string) => {
    const part = PARTS.find((p) => p.id === id);
    return part && (part.type === "thread" || part.type === "lock") ? part.parent : undefined;
  };
  const nodes = new Set<string>();
  const edges = new Set<string>();
  const addNode = (id: string) => {
    nodes.add(id);
    const parent = parentOf(id);
    if (parent) nodes.add(parent);
  };
  if (target.type === "edge") {
    const channel = CHANNELS.find((c) => c.id === target.id);
    if (!channel) return { nodes, edges };
    edges.add(channel.id);
    addNode(channel.from[0]);
    addNode(channel.to[0]);
    return { nodes, edges };
  }
  const own = new Set([target.id, ...PARTS.filter((p) => (p.type === "thread" || p.type === "lock") && p.parent === target.id).map((p) => p.id)]);
  own.forEach(addNode);
  for (const channel of CHANNELS) {
    if (own.has(channel.from[0]) || own.has(channel.to[0])) {
      edges.add(channel.id);
      addNode(channel.from[0]);
      addNode(channel.to[0]);
    }
  }
  return { nodes, edges };
}

/** Shorter than this, a horizontal piece of a route cannot carry its label chip. */
const ROOM_FOR_LABEL = 70;

/**
 * Where a channel's label chip goes: on a straight piece of its own route, near
 * where it starts, so it does not sit on the shared middle of a gap where other
 * channels turn. A loop (both ends on the same side) keeps the path's middle.
 */
export function labelPoint(
  e: { sourceX: number; sourceY: number; targetX: number; targetY: number; sourcePosition: Position; targetPosition: Position },
  step: number,
  middle: [number, number],
  at = 0.5,
): [number, number] {
  if (e.sourcePosition === e.targetPosition) return middle;
  const turnX = e.sourceX + (e.targetX - e.sourceX) * step;
  if (Math.abs(turnX - e.sourceX) >= ROOM_FOR_LABEL) return [e.sourceX + (turnX - e.sourceX) * at, e.sourceY];
  if (Math.abs(e.targetX - turnX) >= ROOM_FOR_LABEL) return [turnX + (e.targetX - turnX) * at, e.targetY];
  return [turnX, (e.sourceY + e.targetY) / 2];
}

/**
 * The CSS that shows a focus: everything fades except the parts and channels in
 * it. Done with a style sheet keyed on ids, not by changing the nodes: new node
 * objects make React Flow measure them again and hide the edges meanwhile.
 */
export function focusCss(focus: { nodes: Set<string>; edges: Set<string> } | null): string {
  if (!focus) return "";
  const nodes = [...focus.nodes].map((id) => `.react-flow__node[data-id="${id}"]`);
  const edges = [...focus.edges].map((id) => `.react-flow__edge[data-id="${id}"] .channel`);
  const labels = [...focus.edges].map((id) => `.channel-label[data-edge="${id}"]`);
  return [
    ".react-flow__node, .react-flow__edge .channel, .channel-label { opacity: 0.15; }",
    nodes.length ? `${nodes.join(", ")} { opacity: 1; }` : "",
    edges.length ? `${edges.join(", ")} { opacity: 1; --wire: var(--ink); --pipe: var(--ink); }` : "",
    labels.length ? `${labels.join(", ")} { opacity: 1; border-color: var(--ink); font-weight: 700; }` : "",
  ].join("\n");
}
