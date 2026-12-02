import { BaseEdge, EdgeLabelRenderer, getSmoothStepPath, type EdgeProps } from "@xyflow/react";
import { useSyncExternalStore } from "react";
import { BUNDLE_LABEL, endAnchor, labelPoint, type ChannelData } from "./graph";

const REDUCE = "(prefers-reduced-motion: reduce)";

/** Follows the system setting while the page is open, not only when it loads. */
function useReducedMotion(): boolean {
  return useSyncExternalStore(
    (changed) => {
      const query = window.matchMedia(REDUCE);
      query.addEventListener("change", changed);
      return () => query.removeEventListener("change", changed);
    },
    () => window.matchMedia(REDUCE).matches,
  );
}

/** A channel: a pipe, queue, flag, request, ... drawn between two connection points. */
export default function ChannelEdge(props: EdgeProps) {
  const data = props.data as ChannelData;
  // lane is counted from the left end, whichever end the channel starts at.
  const step = data.lane === undefined ? 0.5 : props.sourceX < props.targetX ? data.lane : 1 - data.lane;
  const [path, midX, midY] = getSmoothStepPath({
    sourceX: props.sourceX,
    sourceY: props.sourceY,
    sourcePosition: props.sourcePosition,
    targetX: props.targetX,
    targetY: props.targetY,
    targetPosition: props.targetPosition,
    borderRadius: 8,
    offset: data.offset ?? 18,
    stepPosition: step,
  });
  const [labelX, labelY] = labelPoint(props, step, [midX, midY], data.labelAt);
  const end = data.labelNearEnd ? endAnchor(props) : null;
  const thick = data.kind === "pipe" || data.kind === "queue";
  return (
    <g className={`channel channel-${data.kind}`}>
      <BaseEdge id={props.id} path={path} className="channel-base" markerEnd="url(#pm-arrow)" markerStart={data.both ? "url(#pm-arrow-start)" : undefined} interactionWidth={props.interactionWidth} />
      {thick && data.fill !== undefined ? (
        // pathLength makes the dash length a percentage of the pipe, whatever its length.
        <path d={path} className="channel-fill" pathLength={100} strokeDasharray={`${data.fill * 100} 100`} />
      ) : null}
      {data.message ? <Message path={path} x={midX} y={midY} text={data.message} /> : null}
      {data.label ? (
        <EdgeLabelRenderer>
          <div
            className={`channel-label channel-label-${data.kind}${data.bundle ? " in-bundle" : ""}`}
            data-edge={props.id}
            style={{ transform: end ? `translate(${end.shift}, -50%) translate(${end.x}px, ${end.y}px)` : `translate(-50%, -50%) translate(${labelX}px, ${labelY}px)` }}
          >
            {data.label}
          </div>
        </EdgeLabelRenderer>
      ) : null}
      {data.bundleLead ? (
        // One chip for the bundle; hover shows the three pipes' own chips instead (focusCss).
        <EdgeLabelRenderer>
          <div className="channel-label channel-label-pipe" data-bundle={data.bundle} style={{ transform: `translate(-50%, -50%) translate(${midX}px, ${midY}px)` }}>
            {BUNDLE_LABEL}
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
  if (useReducedMotion()) {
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
