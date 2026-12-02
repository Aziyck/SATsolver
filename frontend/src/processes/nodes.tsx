import { Handle, Position, type NodeProps } from "@xyflow/react";

const TOPS: Record<string, string> = { "1": "14%", "2": "38%", "3": "62%", "4": "86%" };

/** A process box: its title; the threads are nodes inside it. pl and pr are where spawn arrows start and end. */
export function ProcessNode({ data }: NodeProps) {
  const { label, kind, handles } = data as { label: string; kind: string; handles: string[] };
  return (
    <div className={`process process-${kind}`}>
      <div className="process-title">{label}</div>
      {handles.map((id) => (
        <Handle key={id} id={id} type="source" position={id === "pl" ? Position.Left : Position.Right} style={{ top: 17 }} isConnectable={false} />
      ))}
    </div>
  );
}

/** One thread: a lane with four connection points on each side. */
export function ThreadNode({ data }: NodeProps) {
  const { label, pool, kind, handles } = data as { label: string; pool?: boolean; kind: string; handles: string[] };
  return (
    <div className={`thread process-${kind}${pool ? " thread-pool" : ""}`}>
      <span>{label}</span>
      {handles.map((id) => (
        <Handle key={id} id={id} type="source" position={id.startsWith("l") ? Position.Left : Position.Right} style={{ top: TOPS[id.slice(1)] }} isConnectable={false} />
      ))}
    </div>
  );
}

/** The database: a cylinder-like box; three connection points on its left. */
export function DbNode({ data }: NodeProps) {
  const { label, sub, handles } = data as { label: string; sub: string; handles: string[] };
  return (
    <div className="db">
      <strong>{label}</strong>
      <span>{sub}</span>
      {handles.map((id) => (
        <Handle key={id} id={id} type="source" position={Position.Left} style={{ top: { l1: "28%", l2: "50%", l3: "72%" }[id] }} isConnectable={false} />
      ))}
    </div>
  );
}

/** JobManager.lock: one padlock that a thread holds while the others wait. */
export function LockNode({ data }: NodeProps) {
  const { label } = data as { label: string };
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
    </div>
  );
}
