import { Background, ConnectionMode, Controls, Panel, ReactFlow } from "@xyflow/react";
import { useMemo, useState } from "react";
import ChannelEdge from "./ChannelEdge";
import { buildGraph, focusCss, focusOf } from "./graph";
import { DbNode, LockNode, ProcessNode, ThreadNode } from "./nodes";

const nodeTypes = { process: ProcessNode, thread: ThreadNode, db: DbNode, lock: LockNode };
const edgeTypes = { channel: ChannelEdge };

type Target = { type: "node" | "edge"; id: string };

const WIRES: [string, string][] = [
  ["pipe", "pipe or queue between processes (fill level shown on it)"],
  ["buffer", "buffer or queue inside one process"],
  ["http", "HTTP request"],
  ["websocket", "WebSocket"],
  ["flag", "flag, signal or counter"],
  ["spawn", "starts a process"],
  ["watch", "waits for the other end to end"],
  ["db", "reads and writes the database"],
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
      <div className="legend-hint">Hover a part or a line to follow it; click to keep it.</div>
    </Panel>
  );
}

/** The whole runtime on one pan and zoom canvas. */
export default function MapPage() {
  const { nodes, edges } = useMemo(buildGraph, []);
  const [hovered, setHovered] = useState<Target | null>(null);
  const [pinned, setPinned] = useState<Target | null>(null);
  const focus = pinned ?? hovered;
  const css = useMemo(() => focusCss(focus && focusOf(focus)), [focus]);

  return (
    <div className="map-page">
      <header>
        <h1>How WizSAT runs</h1>
        <span>The map: every process, its threads, the database and the channels between them. Drag to pan, scroll to zoom.</span>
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
        <ReactFlow
          nodes={nodes}
          edges={edges}
          nodeTypes={nodeTypes}
          edgeTypes={edgeTypes}
          // Every port is drawn as a source; loose mode lets an edge end on one.
          connectionMode={ConnectionMode.Loose}
          nodesDraggable={false}
          nodesConnectable={false}
          elementsSelectable={false}
          onNodeMouseEnter={(_, node) => setHovered({ type: "node", id: node.id })}
          onNodeMouseLeave={() => setHovered(null)}
          onEdgeMouseEnter={(_, edge) => setHovered({ type: "edge", id: edge.id })}
          onEdgeMouseLeave={() => setHovered(null)}
          onNodeClick={(_, node) => setPinned((p) => (p?.type === "node" && p.id === node.id ? null : { type: "node", id: node.id }))}
          onEdgeClick={(_, edge) => setPinned((p) => (p?.type === "edge" && p.id === edge.id ? null : { type: "edge", id: edge.id }))}
          onPaneClick={() => setPinned(null)}
          fitView
          fitViewOptions={{ padding: 0.04 }}
          minZoom={0.15}
          maxZoom={2.5}
          proOptions={{ hideAttribution: true }}
          aria-label="Map of the browser, server, database, job, pool worker and solver child processes with their threads and channels"
        >
          <Background gap={28} />
          <Controls showInteractive={false} position="top-right" />
          <Legend />
        </ReactFlow>
      </main>
    </div>
  );
}
