import { Handle, Position, type NodeProps } from "@xyflow/react";
import { RUN_STATUS_ORDER, runStatusColor } from "../lib/palette";
import type { Role, StoreIcon } from "./catalogue";
import type { Port } from "./graph";
import { useMedia, useStep } from "./stepContext";

const isStatus = (text: string) => (RUN_STATUS_ORDER as readonly string[]).includes(text);

/** A pill a scenario puts on a part; a run status takes the app's status colour, anything else is neutral. */
function Badge({ id }: { id: string }) {
  const step = useStep();
  const text = step.badges.get(id);
  const fail = step.fails.has(id);
  const scheme = useMedia("(prefers-color-scheme: dark)") ? "dark" : "light";
  if (!text) return null;
  const status = isStatus(text) && !fail;
  return (
    <span className={`badge${status ? " badge-status" : ""}${fail ? " badge-fail" : ""}`} style={status ? { background: runStatusColor(text, scheme) } : undefined}>
      {text}
    </span>
  );
}

/** The connection points of a part; every one is the end of a channel. */
function Ports({ ports }: { ports: Port[] }) {
  return ports.map((port) => (
    <Handle key={port.id} id={port.id} type="source" position={port.side === "l" ? Position.Left : Position.Right} style={{ top: port.top }} isConnectable={false} />
  ));
}

/** Small line icons for the stores: a cache, the job list, a database, a folder. */
function StoreGlyph({ icon }: { icon: StoreIcon }) {
  return (
    <svg width="22" height="22" viewBox="0 0 22 22" aria-hidden="true" className="store-icon">
      {icon === "db" ? (
        <>
          <ellipse cx="11" cy="5" rx="8" ry="3" />
          <path d="M3,5 V17 a8,3 0 0 0 16,0 V5" />
          <path d="M3,11 a8,3 0 0 0 16,0" />
        </>
      ) : icon === "folder" ? (
        <path d="M2,6 a2,2 0 0 1 2,-2 h5 l2,2 h7 a2,2 0 0 1 2,2 v9 a2,2 0 0 1 -2,2 h-14 a2,2 0 0 1 -2,-2 z" />
      ) : icon === "jobs" ? (
        <>
          <rect x="3" y="9" width="16" height="11" rx="2" />
          <path d="M7,9 V6 a4,4 0 0 1 8,0 V9" />
        </>
      ) : (
        <>
          <rect x="3" y="3" width="16" height="16" rx="3" />
          <path d="M3,9 H19 M3,14 H19" />
        </>
      )}
    </svg>
  );
}

/** A process card: a header in the process kind's colour, its lifetime when it does not always run; its rows are nodes inside it. */
export function ProcessNode({ id, data }: NodeProps) {
  const { label, explain, kind, lifetime, ports } = data as { label: string; explain: string; kind: string; lifetime?: string; ports: Port[] };
  return (
    <div className={`process process-${kind}`} title={explain}>
      <div className="process-head">
        <span className="process-title">{label}</span>
        <Badge id={id} />
        <span className="process-type">{lifetime ?? "process"}</span>
      </div>
      <Ports ports={ports} />
    </div>
  );
}

/** One row of a card: the main thread is tall and bold, a helper is slim and only waits, a store holds data. */
export function RowNode({ id, data }: NodeProps) {
  const { label, explain, role, tag, sub, icon, kind, ports } = data as { label: string; explain: string; role: Role; tag?: string; sub?: string; icon?: StoreIcon; kind: string; ports: Port[] };
  const note = useStep().notes.get(id);
  // The map's legend says that rows can be dragged; the hover text says what the row is.
  return (
    <div className={`thread thread-${role} process-${kind}`} title={explain}>
      {icon ? <StoreGlyph icon={icon} /> : null}
      <span className="thread-label">
        {label}
        {note ? note.map((line) => <small key={line} className="thread-note">{line}</small>) : sub ? <small>{sub}</small> : null}
      </span>
      <Badge id={id} />
      {tag ? <span className="thread-tag">{tag}</span> : null}
      <Ports ports={ports} />
    </div>
  );
}

/** A store outside every process: a file on disk, written and read by the parts its lines name. */
export function DiskNode({ id, data }: NodeProps) {
  const { label, explain, sub, lifetime, icon, ports } = data as { label: string; explain: string; sub: string; lifetime: string; icon: StoreIcon; ports: Port[] };
  return (
    <div className="disk" title={explain}>
      <StoreGlyph icon={icon} />
      <span>
        <strong>{label}</strong>
        <small>{sub}</small>
        <small className="disk-life">{lifetime}</small>
      </span>
      <Badge id={id} />
      <Ports ports={ports} />
    </div>
  );
}
