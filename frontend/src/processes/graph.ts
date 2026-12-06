import type { Edge, Node, Position } from "@xyflow/react";
import { DEFAULT_LAYOUT, HEAD, centreOf, layoutParts, processOf, routeKeyOf, visibleChannels, type Channel, type Layout, type Part, type Side, type Zone } from "./catalogue";

export type ChannelData = {
  kind: Channel["kind"];
  label?: string;
  both?: boolean;
  labelAt?: number;
  bundle?: string;
  /** The first channel of a bundle carries the bundle's one chip. */
  bundleLead?: boolean;
  labelNearEnd?: boolean;
  stopShort?: number;
  labelDy?: number;
  /** The route before the viewer's change, where the change is saved, and the shift saved there now. */
  route: RouteBase;
  routeKey: string;
  shift: number;
  /** Fill level of a pipe or queue, 0 to 1. */
  fill?: number;
  /** A message travelling along the channel. */
  message?: string;
};

/** A connection point: one end of one channel, on one side of a part, `top` pixels from the part's top. */
export type Port = { id: string; side: Side; top: number };

export const BUNDLE_LABEL = "stdin · stdout · stderr";

/** The map's one moving message and one fill level: the job's event queue, as the plan's spike asks. */
const DEMO: Record<string, Pick<ChannelData, "fill" | "message">> = { "event-queue": { fill: 0.45, message: "event" } };

/**
 * Every channel end becomes a port on its part. Ports on one side are spread
 * over the part's height and sorted by where the other end sits, so that
 * channels leaving one row do not cross each other.
 */
export function portsOf(parts: Part[], channels: Channel[]): Map<string, Port[]> {
  const ends = new Map<string, { id: string; side: Side; otherY: number; otherX: number }[]>();
  for (const channel of channels) {
    const pairs: [[string, Side], [string, Side], string][] = [
      [channel.from, channel.to, `${channel.id}:s`],
      [channel.to, channel.from, `${channel.id}:t`],
    ];
    for (const [[part, side], [other], id] of pairs) {
      const centre = centreOf(parts, other);
      const list = ends.get(part) ?? [];
      list.push({ id, side, otherY: centre.y, otherX: centre.x });
      ends.set(part, list);
    }
  }
  const ports = new Map<string, Port[]>();
  for (const [partId, list] of ends) {
    const part = parts.find((p) => p.id === partId)!;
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
  if (part.type === "process") {
    // A card's own ports (spawn, terminate, watch) sit in its header band while they fit there,
    // clear of the rows; with helpers hidden more channels end on the card, and they use its height.
    if (n <= 4) return n === 1 ? HEAD / 2 : 7 + (i * (HEAD - 14)) / (n - 1);
    return 7 + (i * (part.h - 14)) / (n - 1);
  }
  return (part.h * (i + 1)) / (n + 1);
}

function kindOf(parts: Part[], processId: string) {
  const part = parts.find((p) => p.id === processId);
  if (part?.type !== "process") throw new Error(`"${processId}" is not a process`);
  return part.kind;
}

/** What the map shows of a part: its node type and size; rows sit inside their card. */
function toNode(parts: Part[], part: Part, ports: Port[]): Node {
  const base = { id: part.id, position: { x: part.x, y: part.y }, selectable: false, connectable: false, draggable: true, style: { width: part.w, height: part.h } };
  switch (part.type) {
    case "process":
      return { ...base, type: "process", data: { label: part.label, explain: part.explain, kind: part.kind, lifetime: part.lifetime, ports }, zIndex: 0 };
    case "row":
      // A row moves only up and down inside its card; MapPage keeps its x.
      return { ...base, type: "row", parentId: part.parent, extent: "parent", data: { ...part, kind: kindOf(parts, part.parent), ports }, zIndex: 1 };
    case "disk":
      return { ...base, type: "disk", data: { label: part.label, explain: part.explain, sub: part.sub, lifetime: part.lifetime, icon: part.icon, ports }, zIndex: 0 };
  }
}

export type Graph = { parts: Part[]; channels: Channel[]; nodes: Node[]; edges: Edge[] };

/** The map: every part for the viewer's layout, or only main threads and stores with helpers off. */
export function buildGraph(layout: Layout = DEFAULT_LAYOUT, helpers = true): Graph {
  const parts = layoutParts(layout, helpers);
  return graphOf(parts, visibleChannels(parts), layout, true, DEMO);
}

/** Nodes and edges for placed parts and the channels between them; a scenario draws without dragging. */
export function graphOf(parts: Part[], channels: Channel[], layout: Layout = DEFAULT_LAYOUT, draggable = false, demo: typeof DEMO = {}): Graph {
  const ports = portsOf(parts, channels);
  const nodes = parts.map((part) => ({ ...toNode(parts, part, ports.get(part.id) ?? []), draggable }));
  const leads = new Set<string>();
  const edges: Edge[] = channels.map((channel) => {
    const bundleLead = !!channel.bundle && !leads.has(channel.bundle);
    if (channel.bundle) leads.add(channel.bundle);
    const routeKey = routeKeyOf(channel);
    const route: RouteBase = {
      loop: channel.from[1] === channel.to[1],
      lane: channel.lane ?? 0.5,
      offset: channel.offset ?? DEFAULT_OFFSET,
      range: shiftRange(channels.filter((c) => routeKeyOf(c) === routeKey).map((c) => c.lane ?? 0.5)),
    };
    return {
      id: channel.id,
      type: "channel",
      source: channel.from[0],
      sourceHandle: `${channel.id}:s`,
      target: channel.to[0],
      targetHandle: `${channel.id}:t`,
      zIndex: 2,
      interactionWidth: 14,
      data: {
        kind: channel.kind,
        label: channel.label,
        both: channel.both,
        route,
        routeKey,
        shift: layout.routes[routeKey] ?? 0,
        labelAt: channel.labelAt,
        bundle: channel.bundle,
        bundleLead,
        labelNearEnd: channel.labelNearEnd,
        stopShort: channel.stopShort,
        labelDy: channel.labelDy,
        ...demo[channel.id],
      } satisfies ChannelData,
    };
  });
  return { parts, channels, nodes, edges };
}

export const ZONE_LABELS: Record<Zone, string> = {
  browser: "Browser",
  server: "Server: always running",
  job: "Per job: exists only while a job runs",
};

/** The zone frames drawn behind the cards: each encloses its cards and disks, wherever they were dragged. */
export function zonesOf(parts: Part[]): { zone: Zone; label: string; x: number; y: number; w: number; h: number }[] {
  const PAD = 22;
  const TITLE = 28;
  return (["browser", "server", "job"] as const).flatMap((zone) => {
    const mine = parts.filter((p): p is Exclude<Part, { type: "row" }> => p.type !== "row" && p.zone === zone);
    if (!mine.length) return [];
    const x0 = Math.min(...mine.map((p) => p.x)) - PAD;
    const y0 = Math.min(...mine.map((p) => p.y)) - PAD - TITLE;
    const x1 = Math.max(...mine.map((p) => p.x + p.w)) + PAD;
    const y1 = Math.max(...mine.map((p) => p.y + p.h)) + PAD;
    return [{ zone, label: ZONE_LABELS[zone], x: x0, y: y0, w: x1 - x0, h: y1 - y0 }];
  });
}

/**
 * What a hover (or a click that pins it) brings forward: a channel with the two
 * parts it joins (a bundled pipe: the whole bundle), or a part with every
 * channel that touches it (for a card: also its rows' channels) and the parts
 * at their other ends.
 */
export function focusOf(target: { type: "node" | "edge"; id: string }, parts: Part[], channels: Channel[]): { nodes: Set<string>; edges: Set<string> } {
  const nodes = new Set<string>();
  const edges = new Set<string>();
  const addNode = (id: string) => {
    nodes.add(id);
    const card = processOf(parts, id);
    if (card) nodes.add(card);
  };
  const addChannel = (c: Channel) => {
    edges.add(c.id);
    addNode(c.from[0]);
    addNode(c.to[0]);
  };
  if (target.type === "edge") {
    const channel = channels.find((c) => c.id === target.id);
    if (!channel) return { nodes, edges };
    channels.filter((c) => c === channel || (channel.bundle && c.bundle === channel.bundle)).forEach(addChannel);
    return { nodes, edges };
  }
  const own = new Set([target.id, ...parts.filter((p) => p.type === "row" && p.parent === target.id).map((p) => p.id)]);
  own.forEach(addNode);
  for (const c of channels) if (own.has(c.from[0]) || own.has(c.to[0])) addChannel(c);
  return { nodes, edges };
}

/**
 * The CSS that shows a focus: everything fades except the parts and channels in
 * it. Done with a style sheet keyed on ids, not by changing the nodes: new node
 * objects make React Flow measure them again and hide the edges meanwhile. A
 * bundle in focus shows its pipes' own chips instead of the bundle's one chip.
 */
export function focusCss(focus: { nodes: Set<string>; edges: Set<string> } | null, channels: Channel[] = []): string {
  if (!focus) return "";
  const nodes = [...focus.nodes].map((id) => `.react-flow__node[data-id="${id}"]`);
  const edges = [...focus.edges].map((id) => `.react-flow__edge[data-id="${id}"] .channel`);
  const labels = [...focus.edges].map((id) => `.channel-label[data-edge="${id}"]`);
  const bundles = [...new Set(channels.filter((c) => c.bundle && focus.edges.has(c.id)).map((c) => c.bundle!))];
  return [
    ".react-flow__node, .react-flow__edge .channel, .channel-label { opacity: 0.15; }",
    nodes.length ? `${nodes.join(", ")} { opacity: 1; }` : "",
    edges.length ? `${edges.join(", ")} { opacity: 1; --wire: var(--ink); --pipe: var(--ink); }` : "",
    labels.length ? `${labels.join(", ")} { opacity: 1; display: block; border-color: var(--ink); font-weight: 700; }` : "",
    bundles.length ? `${bundles.map((b) => `.channel-label[data-bundle="${b}"]`).join(", ")} { display: none; }` : "",
  ]
    .filter(Boolean)
    .join("\n");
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
  at?: number,
): [number, number] {
  // A loop's chip sits on its vertical piece: in the middle, or `at` of the way from the source's height.
  if (e.sourcePosition === e.targetPosition) return at === undefined ? middle : [middle[0], e.sourceY + (e.targetY - e.sourceY) * at];
  at ??= 0.5;
  const turnX = e.sourceX + (e.targetX - e.sourceX) * step;
  if (Math.abs(turnX - e.sourceX) >= ROOM_FOR_LABEL) return [e.sourceX + (turnX - e.sourceX) * at, e.sourceY];
  if (Math.abs(e.targetX - turnX) >= ROOM_FOR_LABEL) return [turnX + (e.targetX - turnX) * at, e.targetY];
  return [turnX, (e.sourceY + e.targetY) / 2];
}

/**
 * Where the one chip of a bundle goes: on the last straight piece of the first pipe, a short way
 * after its turn. The middle of the bundle's trunk lies on the cards' edges and on their badges.
 */
export function bundlePoint(e: { sourceX: number; targetX: number; targetY: number }, step: number, middle: [number, number]): [number, number] {
  const turnX = e.sourceX + (e.targetX - e.sourceX) * step;
  // A dragged turn can leave a last piece too short for the chip: fall back to the trunk's middle.
  if (Math.abs(e.targetX - turnX) < ROOM_FOR_LABEL) return middle;
  return [turnX + (e.targetX - turnX) * 0.3, e.targetY];
}

/**
 * A chip that sits just outside the card a line arrives at, growing away from
 * it: for merged lines, whose long names would not fit on a short last piece.
 */
export function endAnchor(e: { targetX: number; targetY: number; targetPosition: Position }): { x: number; y: number; shift: string } {
  const GAP = 14;
  return e.targetPosition === "left" ? { x: e.targetX - GAP, y: e.targetY, shift: "-100%" } : { x: e.targetX + GAP, y: e.targetY, shift: "0%" };
}

/** The loop distance a line keeps from its card when the catalogue gives none. */
export const DEFAULT_OFFSET = 18;
/** A dragged turn stays this far (as a fraction of the gap) from either card. */
const LANE_MIN = 0.03;
/** A dragged loop stays this many pixels from its card. */
const LOOP_MIN = 4;

const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));

/**
 * A line's route before the viewer's shift: a loop beside one card (its offset
 * moves) or a line between two cards (its lane moves). `range` bounds the shift
 * so that every line sharing the route key (a bundle) stays between its cards.
 */
export type RouteBase = { loop: boolean; lane: number; offset: number; range: [number, number] };

/** The route drawn for a base and a saved or live shift. */
export function routeOf(base: RouteBase, shift: number): { lane: number; offset: number } {
  return base.loop ? { lane: base.lane, offset: Math.max(LOOP_MIN, base.offset + shift) } : { lane: base.lane + clamp(shift, ...base.range), offset: base.offset };
}

/** The shift range for lines sharing one route key: wide enough for the lines, never past their cards. */
export function shiftRange(lanes: number[]): [number, number] {
  return [LANE_MIN - Math.min(...lanes), 1 - LANE_MIN - Math.max(...lanes)];
}

type Ends = { sourceX: number; sourceY: number; targetX: number; targetY: number; sourcePosition: Position; targetPosition: Position };

/**
 * Whether the route has a vertical piece where the drag expects it: a loop, or a
 * line whose ends face each other. A card dragged past the other one makes React
 * Flow route around the cards, and there the lane moves another piece.
 */
export function canDragRoute(e: Ends): boolean {
  if (e.sourcePosition === e.targetPosition) return true;
  return (e.sourcePosition === "right" && e.sourceX < e.targetX) || (e.sourcePosition === "left" && e.sourceX > e.targetX);
}

/** The shift to save after the viewer dragged the route's vertical piece `dx` canvas pixels to the right. */
export function shiftAfterDrag(e: Ends, base: RouteBase, shift: number, dx: number): number {
  const now = routeOf(base, shift);
  if (base.loop) {
    // A loop on the left side grows when dragged left.
    const offset = Math.max(LOOP_MIN, now.offset + (e.sourcePosition === "left" ? -dx : dx));
    return offset - base.offset;
  }
  const span = e.targetX - e.sourceX;
  if (span === 0) return shift;
  // lane is counted from the left end: the turn moves by dx, the step by dx / span.
  const lane = now.lane + (span > 0 ? dx / span : -dx / span);
  return clamp(lane - base.lane, ...base.range);
}

/** Where a line's draggable vertical piece runs: its x, from the source's height to the target's; null where it cannot be dragged. */
export function gripOf(e: Ends, route: { lane: number; offset: number }): { x: number; y1: number; y2: number } | null {
  if (!canDragRoute(e)) return null;
  if (e.sourcePosition === e.targetPosition) {
    const x = e.sourcePosition === "left" ? Math.min(e.sourceX, e.targetX) - route.offset : Math.max(e.sourceX, e.targetX) + route.offset;
    return { x, y1: e.sourceY, y2: e.targetY };
  }
  const step = e.sourceX < e.targetX ? route.lane : 1 - route.lane;
  return { x: e.sourceX + (e.targetX - e.sourceX) * step, y1: e.sourceY, y2: e.targetY };
}
