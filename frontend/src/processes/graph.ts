import type { Edge, Node } from "@xyflow/react";
import { CHANNELS, PARTS, type Channel, type Part } from "./catalogue";

export type ChannelData = {
  kind: Channel["kind"];
  label?: string;
  both?: boolean;
  offset?: number;
  lane?: number;
  /** Fill level of a pipe or queue, 0 to 1. */
  fill?: number;
  /** A message travelling along the channel. */
  message?: string;
};

/** What the map shows of a part: its node type and size; threads and the lock sit inside their process. */
function toNode(part: Part): Node {
  const base = { id: part.id, position: { x: part.x, y: part.y }, draggable: false, selectable: false, connectable: false };
  switch (part.type) {
    case "process":
      return { ...base, type: "process", data: { label: part.label, kind: part.kind }, style: { width: part.w, height: part.h }, zIndex: 0 };
    case "thread":
      return { ...base, type: "thread", parentId: part.parent, data: { label: part.label, pool: part.pool, kind: kindOf(part.parent) }, style: { width: part.w, height: part.h }, zIndex: 1 };
    case "lock":
      return { ...base, type: "lock", parentId: part.parent, data: { label: part.label }, style: { width: part.w, height: part.h }, zIndex: 1 };
    case "db":
      return { ...base, type: "db", data: { label: part.label, sub: part.sub }, style: { width: part.w, height: part.h }, zIndex: 0 };
  }
}

function kindOf(processId: string) {
  const part = PARTS.find((p) => p.id === processId);
  return part?.type === "process" ? part.kind : "server";
}

/** The map's one moving message and one fill level: the job's event queue, as the plan's spike asks. */
const DEMO: Record<string, Pick<ChannelData, "fill" | "message">> = { "event-queue": { fill: 0.45, message: "event" } };

/** Only the connection points a channel uses are drawn: the rest would be dots with no meaning. */
function usedHandles(): Map<string, string[]> {
  const used = new Map<string, string[]>();
  for (const channel of CHANNELS) {
    for (const [part, handle] of [channel.from, channel.to]) {
      const list = used.get(part) ?? [];
      if (!list.includes(handle)) list.push(handle);
      used.set(part, list);
    }
  }
  return used;
}

export function buildGraph(): { nodes: Node[]; edges: Edge[] } {
  const used = usedHandles();
  const nodes = PARTS.map((part) => {
    const node = toNode(part);
    return { ...node, data: { ...node.data, handles: used.get(part.id) ?? [] } };
  });
  const edges: Edge[] = CHANNELS.map((channel) => ({
    id: channel.id,
    type: "channel",
    source: channel.from[0],
    sourceHandle: channel.from[1],
    target: channel.to[0],
    targetHandle: channel.to[1],
    zIndex: 2,
    interactionWidth: 0,
    data: { kind: channel.kind, label: channel.label, both: channel.both, offset: channel.offset, lane: channel.lane, ...DEMO[channel.id] } satisfies ChannelData,
  }));
  return { nodes, edges };
}
