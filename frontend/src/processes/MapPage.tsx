import { Background, ConnectionMode, Controls, Panel, ReactFlow } from "@xyflow/react";
import { useMemo } from "react";
import ChannelEdge from "./ChannelEdge";
import { buildGraph } from "./graph";
import { DbNode, LockNode, ProcessNode, ThreadNode } from "./nodes";

const nodeTypes = { process: ProcessNode, thread: ThreadNode, db: DbNode, lock: LockNode };
const edgeTypes = { channel: ChannelEdge };

const LEGEND: [string, string][] = [
  ["pipe", "pipe or queue (fill level shown on it)"],
  ["http", "HTTP request"],
  ["websocket", "WebSocket"],
  ["flag", "flag, signal or counter"],
  ["spawn", "starts a process"],
  ["watch", "waits for the other end to end"],
  ["db", "reads and writes the database"],
];

function Legend() {
  return (
    <Panel position="top-right" className="legend">
      {LEGEND.map(([kind, text]) => (
        <div key={kind}>
          <svg width="34" height="10" aria-hidden="true">
            <g className={`channel channel-${kind}`}>
              <path className="channel-base" d="M2,5 H32" style={{ markerEnd: "none" }} />
            </g>
          </svg>
          {text}
        </div>
      ))}
    </Panel>
  );
}

/** The whole runtime on one pan and zoom canvas. */
export default function MapPage() {
  const { nodes, edges } = useMemo(buildGraph, []);
  return (
    <div className="map-page">
      <header>
        <h1>How WizSAT runs</h1>
        <span>The map: every process, its threads, the database and the channels between them. Drag to pan, scroll to zoom.</span>
      </header>
      <main>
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
          connectionMode={ConnectionMode.Loose}
          nodesDraggable={false}
          nodesConnectable={false}
          elementsSelectable={false}
          fitView
          fitViewOptions={{ padding: 0.04 }}
          minZoom={0.15}
          maxZoom={2.5}
          proOptions={{ hideAttribution: true }}
          aria-label="Map of the browser, server, database, job, pool worker and solver child processes with their threads and channels"
        >
          <Background gap={28} />
          <Controls showInteractive={false} />
          <Legend />
        </ReactFlow>
      </main>
    </div>
  );
}
