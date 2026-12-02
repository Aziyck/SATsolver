import { Handle, Position, type NodeProps } from "@xyflow/react";
import type { Port } from "./graph";

/** The connection points of a part; every one is the end of a channel. */
function Ports({ ports }: { ports: Port[] }) {
  return ports.map((port) => (
    <Handle key={port.id} id={port.id} type="source" position={port.side === "l" ? Position.Left : Position.Right} style={{ top: port.top }} isConnectable={false} />
  ));
}

/** A process card: a header in the process kind's colour; its threads are rows inside it. */
export function ProcessNode({ data }: NodeProps) {
  const { label, kind, ports } = data as { label: string; kind: string; ports: Port[] };
  return (
    <div className={`process process-${kind}`}>
      <div className="process-head">
        <span className="process-title">{label}</span>
        <span className="process-type">process</span>
      </div>
      <Ports ports={ports} />
    </div>
  );
}

/** One thread: the main thread is a tall, bold row; a helper is a slim row that only waits. */
export function ThreadNode({ data }: NodeProps) {
  const { label, role, tag, kind, ports } = data as { label: string; role: string; tag?: string; kind: string; ports: Port[] };
  return (
    <div className={`thread thread-${role} process-${kind}`}>
      <span className="thread-label">{label}</span>
      {tag ? <span className="thread-tag">{tag}</span> : null}
      <Ports ports={ports} />
    </div>
  );
}

/** The database: one SQLite file, written only by the server process. */
export function DbNode({ data }: NodeProps) {
  const { label, sub, ports } = data as { label: string; sub: string; ports: Port[] };
  return (
    <div className="db">
      <svg width="22" height="26" viewBox="0 0 22 26" aria-hidden="true" className="db-icon">
        <ellipse cx="11" cy="5" rx="9" ry="3.5" />
        <path d="M2,5 V21 a9,3.5 0 0 0 18,0 V5" />
        <path d="M2,13 a9,3.5 0 0 0 18,0" />
      </svg>
      <span>
        <strong>{label}</strong>
        <small>{sub}</small>
      </span>
      <Ports ports={ports} />
    </div>
  );
}

/** JobManager.lock: one padlock that a thread holds while the others wait. */
export function LockNode({ data }: NodeProps) {
  const { label, ports } = data as { label: string; ports: Port[] };
  return (
    <div className="lock">
      <svg width="22" height="24" viewBox="0 0 22 24" aria-hidden="true">
        <path className="lock-shackle" d="M5,11 V7 a6,6 0 0 1 12,0 V11" />
        <rect className="lock-body" x="2" y="11" width="18" height="12" rx="3" />
      </svg>
      <span>
        <strong>{label}</strong>
        <small>free</small>
      </span>
      <Ports ports={ports} />
    </div>
  );
}
