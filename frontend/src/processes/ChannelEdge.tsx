import { BaseEdge, EdgeLabelRenderer, getSmoothStepPath, type EdgeProps } from "@xyflow/react";
import type { ChannelData } from "./graph";

const reducedMotion = () => typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/** A channel: a pipe, queue, flag, request, ... drawn between two connection points. */
export default function ChannelEdge(props: EdgeProps) {
  const data = props.data as ChannelData;
  const [path, labelX, labelY] = getSmoothStepPath({
    sourceX: props.sourceX,
    sourceY: props.sourceY,
    sourcePosition: props.sourcePosition,
    targetX: props.targetX,
    targetY: props.targetY,
    targetPosition: props.targetPosition,
    borderRadius: 8,
    offset: data.offset ?? 18,
    // lane is counted from the left end, whichever end the channel starts at.
    stepPosition: data.lane === undefined ? 0.5 : props.sourceX < props.targetX ? data.lane : 1 - data.lane,
  });
  const thick = data.kind === "pipe" || data.kind === "queue";
  return (
    <g className={`channel channel-${data.kind}`}>
      <BaseEdge id={props.id} path={path} className="channel-base" markerEnd="url(#pm-arrow)" markerStart={data.both ? "url(#pm-arrow-start)" : undefined} />
      {thick && data.fill !== undefined ? (
        // pathLength makes the dash length a percentage of the pipe, whatever its length.
        <path d={path} className="channel-fill" pathLength={100} strokeDasharray={`${data.fill * 100} 100`} />
      ) : null}
      {data.message ? <Message path={path} x={labelX} y={labelY} text={data.message} /> : null}
      {data.label ? (
        <EdgeLabelRenderer>
          <div className="channel-label" style={{ transform: `translate(-50%, -50%) translate(${labelX}px, ${labelY + (data.message ? 18 : 0)}px)` }}>
            {data.label}
          </div>
        </EdgeLabelRenderer>
      ) : null}
    </g>
  );
}

/** A message pill that travels along the channel; with reduced motion it rests at the middle. */
function Message({ path, x, y, text }: { path: string; x: number; y: number; text: string }) {
  const width = text.length * 6.4 + 12;
  const pill = (
    <>
      <rect x={-width / 2} y={-8} width={width} height={16} rx={8} />
      <text y={4} textAnchor="middle">
        {text}
      </text>
    </>
  );
  if (reducedMotion()) {
    return (
      <g className="message" transform={`translate(${x} ${y})`}>
        {pill}
      </g>
    );
  }
  return (
    <g className="message">
      {pill}
      <animateMotion dur="3s" repeatCount="indefinite" path={path} />
    </g>
  );
}
