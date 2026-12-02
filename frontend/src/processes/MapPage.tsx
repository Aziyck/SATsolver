import { Background, ConnectionMode, Controls, Panel, ReactFlow, ViewportPortal, type Node, type OnNodesChange } from "@xyflow/react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { usePersistentState } from "../lib/storage";
import ChannelEdge, { RouteContext, type RouteDrag } from "./ChannelEdge";
import { DEFAULT_LAYOUT, PROCESSES, cleanLayout, reorder, type Part } from "./catalogue";
import { buildGraph, focusCss, focusOf, zonesOf } from "./graph";
import { DiskNode, ProcessNode, RowNode } from "./nodes";

const nodeTypes = { process: ProcessNode, row: RowNode, disk: DiskNode };
const edgeTypes = { channel: ChannelEdge };

const LAYOUT_KEY = "wizsat.processMap.layout";
const HELPERS_KEY = "wizsat.processMap.helpers";

type Target = { type: "node" | "edge"; id: string };

const WIRES: [string, string][] = [
  ["pipe", "pipe or queue between processes (fill level shown on it)"],
  ["buffer", "buffer or queue inside one process"],
  ["http", "HTTP request"],
  ["websocket", "WebSocket"],
  ["flag", "flag, signal or counter"],
  ["spawn", "starts a process"],
  ["watch", "waits for the other end to end"],
  ["lock", "takes JobManager.lock to read or change jobs"],
  ["db", "reads and writes the database"],
  ["file", "writes or reads files on disk"],
];

function Legend() {
  return (
    <Panel position="bottom-left" className="legend">
      <div className="legend-row">
        <span className="legend-thread thread-main">main</span>
        the thread that does the work; the process ends with it
      </div>
      <div className="legend-row">
        <span className="legend-thread thread-helper">daemon</span>
        a helper thread: it only waits on something
      </div>
      {WIRES.map(([kind, text]) => (
        <div key={kind} className="legend-row">
          <svg width="34" height="10" aria-hidden="true">
            <g className={`channel channel-${kind}`}>
              <path className="channel-base" d="M2,5 H32" />
            </g>
          </svg>
          {text}
        </div>
      ))}
      <div className="legend-hint">Hover a part or a line to follow it; click to keep it. Drag cards to move them, rows to reorder them, a line sideways to move it.</div>
    </Panel>
  );
}

/** The whole runtime on one pan and zoom canvas; the viewer's layout is kept in this browser. */
export default function MapPage() {
  const [saved, setSaved] = usePersistentState<unknown>(LAYOUT_KEY, () => DEFAULT_LAYOUT);
  const [helpersSaved, setHelpers] = usePersistentState<unknown>(HELPERS_KEY, () => true);
  const helpers = helpersSaved !== false;
  const layout = useMemo(() => cleanLayout(saved), [saved]);
  const graph = useMemo(() => buildGraph(layout, helpers), [layout, helpers]);

  // The nodes are kept here while a drag runs; a drop commits the layout and the graph is rebuilt from it.
  const [nodes, setNodes] = useState<Node[]>(graph.nodes);
  useEffect(() => setNodes(graph.nodes), [graph]);
  const rowX = useMemo(() => new Map(graph.parts.filter((p) => p.type === "row").map((p) => [p.id, p.x])), [graph]);
  const onNodesChange: OnNodesChange = useCallback(
    (changes) => {
      // A row only moves up and down inside its card.
      for (const change of changes.getByType("position")) {
        const x = rowX.get(change.id);
        if (x !== undefined && change.position) change.position = { x, y: change.position.y };
      }
      setNodes((current) => changes.applyTo(current));
    },
    [rowX],
  );

  const onNodeDragStop = useCallback(
    (_: unknown, node: Node) => {
      if (node.parentId) {
        const card = node.parentId;
        const visible = nodes
          .filter((n) => n.parentId === card)
          .map((n) => (n.id === node.id ? node : n))
          .sort((a, b) => a.position.y - b.position.y)
          .map((n) => n.id);
        const full = layout.order[card] ?? PROCESSES.find((p) => p.id === card)!.rows;
        setSaved({ ...layout, order: { ...layout.order, [card]: reorder(full, visible) } });
      } else {
        setSaved({ ...layout, positions: { ...layout.positions, [node.id]: { x: Math.round(node.position.x), y: Math.round(node.position.y) } } });
      }
    },
    [nodes, layout, setSaved],
  );

  // A line being dragged: its live shift, shared so that a whole bundle follows; a drop saves it.
  const [liveRoute, setLiveRoute] = useState<RouteDrag["live"]>(null);
  const routeDrag = useMemo<RouteDrag>(
    () => ({
      live: liveRoute,
      preview: (key, shift) => setLiveRoute({ key, shift }),
      save: (key, shift) => {
        setSaved({ ...layout, routes: { ...layout.routes, [key]: shift } });
        setLiveRoute(null);
      },
      cancel: () => setLiveRoute(null),
    }),
    [liveRoute, layout, setSaved],
  );

  // The zones follow the cards while they are dragged.
  const zones = useMemo(() => {
    const at = new Map(nodes.map((n) => [n.id, n.position]));
    const moved = graph.parts.map((p): Part => (p.type === "row" ? p : { ...p, ...(at.get(p.id) ?? {}) }));
    return zonesOf(moved);
  }, [nodes, graph]);

  const [hovered, setHovered] = useState<Target | null>(null);
  const [pinned, setPinned] = useState<Target | null>(null);
  const exists = (t: Target | null) => t && (t.type === "node" ? graph.parts.some((p) => p.id === t.id) : graph.channels.some((c) => c.id === t.id));
  const focus = exists(pinned) ? pinned : exists(hovered) ? hovered : null;
  const css = useMemo(() => focusCss(focus && focusOf(focus, graph.parts, graph.channels), graph.channels), [focus, graph]);

  return (
    <div className="map-page">
      <header>
        <h1>How WizSAT runs</h1>
        <span>The map: every process, its threads, the stores and the channels between them. Drag to pan, scroll to zoom.</span>
      </header>
      <main>
        <style>{css}</style>
        {/* One arrowhead for every channel; context-stroke takes the colour of the channel it ends. */}
        <svg width="0" height="0" style={{ position: "absolute" }} aria-hidden="true">
          <defs>
            <marker id="pm-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="11" markerHeight="11" markerUnits="userSpaceOnUse" orient="auto">
              <path d="M0,0 L10,5 L0,10 z" fill="context-stroke" />
            </marker>
            <marker id="pm-arrow-start" viewBox="0 0 10 10" refX="1" refY="5" markerWidth="11" markerHeight="11" markerUnits="userSpaceOnUse" orient="auto-start-reverse">
              <path d="M0,0 L10,5 L0,10 z" fill="context-stroke" />
            </marker>
          </defs>
        </svg>
        <RouteContext.Provider value={routeDrag}>
        <ReactFlow
          nodes={nodes}
          edges={graph.edges}
          nodeTypes={nodeTypes}
          edgeTypes={edgeTypes}
          onNodesChange={onNodesChange}
          onNodeDragStop={onNodeDragStop}
          // Every port is drawn as a source; loose mode lets an edge end on one.
          connectionMode={ConnectionMode.Loose}
          nodesConnectable={false}
          elementsSelectable={false}
          nodeDragThreshold={4}
          onNodeMouseEnter={(_, node) => setHovered({ type: "node", id: node.id })}
          onNodeMouseLeave={() => setHovered(null)}
          onEdgeMouseEnter={(_, edge) => setHovered({ type: "edge", id: edge.id })}
          onEdgeMouseLeave={() => setHovered(null)}
          onNodeClick={(_, node) => setPinned((p) => (p?.type === "node" && p.id === node.id ? null : { type: "node", id: node.id }))}
          onEdgeClick={(_, edge) => setPinned((p) => (p?.type === "edge" && p.id === edge.id ? null : { type: "edge", id: edge.id }))}
          onPaneClick={() => setPinned(null)}
          fitView
          fitViewOptions={{ padding: { top: "60px", left: "36px", right: "36px", bottom: "16px" } }}
          minZoom={0.15}
          maxZoom={2.5}
          proOptions={{ hideAttribution: true }}
          aria-label="Map of the browser, server, database, job, pool worker and solver child processes with their threads and channels"
        >
          <ViewportPortal>
            {zones.map((z) => (
              <div key={z.zone} className={`zone zone-${z.zone}`} style={{ transform: `translate(${z.x}px, ${z.y}px)`, width: z.w, height: z.h }}>
                <span>{z.label}</span>
              </div>
            ))}
          </ViewportPortal>
          <Background gap={28} />
          <Controls showInteractive={false} position="top-right" />
          <Panel position="top-left" className="toolbar">
            <label>
              <input type="checkbox" checked={helpers} onChange={(e) => setHelpers(e.currentTarget.checked)} />
              Helper threads
            </label>
            <button type="button" onClick={() => setSaved(DEFAULT_LAYOUT)}>
              Reset layout
            </button>
          </Panel>
          <Legend />
        </ReactFlow>
        </RouteContext.Provider>
      </main>
    </div>
  );
}
