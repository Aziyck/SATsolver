import { BaseEdge, EdgeLabelRenderer, getSmoothStepPath, useReactFlow, type EdgeProps } from "@xyflow/react";
import { createContext, useContext, useRef, useSyncExternalStore, type MouseEvent, type PointerEvent } from "react";
import { BUNDLE_LABEL, endAnchor, gripOf, labelPoint, routeOf, shiftAfterDrag, type ChannelData } from "./graph";

/**
 * The route drag, shared by all lines: the live shift while one is dragged (so
 * a whole bundle follows the pointer), and the save on drop. MapPage provides it.
 */
export type RouteDrag = {
  live: { key: string; shift: number } | null;
  preview: (key: string, shift: number) => void;
  save: (key: string, shift: number) => void;
  cancel: () => void;
};
export const RouteContext = createContext<RouteDrag>({ live: null, preview: () => {}, save: () => {}, cancel: () => {} });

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
  const drag = useContext(RouteContext);
  const { getZoom } = useReactFlow();
  const shift = drag.live?.key === data.routeKey ? drag.live.shift : data.shift;
  const route = routeOf(data.route, shift);
  // The pointer that grabbed the grip, and whether it moved (then its click must not pin the line).
  const grab = useRef<{ x: number; moved: boolean } | null>(null);
  const moved = useRef(false);
  // lane is counted from the left end, whichever end the channel starts at.
  const step = props.sourceX < props.targetX ? route.lane : 1 - route.lane;
  const [path, midX, midY] = getSmoothStepPath({
    sourceX: props.sourceX,
    sourceY: props.sourceY,
    sourcePosition: props.sourcePosition,
    targetX: props.targetX,
    targetY: props.targetY,
    targetPosition: props.targetPosition,
    borderRadius: 8,
    offset: route.offset,
    stepPosition: step,
  });
  const grip = gripOf(props, route);
  const end_ = () => {
    grab.current = null;
    drag.cancel();
  };
  const handlers = {
    onPointerDown: (e: PointerEvent) => {
      // The grip handles its own pointer: no pan, no card drag.
      e.stopPropagation();
      (e.currentTarget as Element).setPointerCapture(e.pointerId);
      grab.current = { x: e.clientX, moved: false };
    },
    onPointerMove: (e: PointerEvent) => {
      if (!grab.current) return;
      grab.current.moved = true;
      drag.preview(data.routeKey, shiftAfterDrag(props, data.route, data.shift, (e.clientX - grab.current.x) / getZoom()));
    },
    onPointerUp: (e: PointerEvent) => {
      const g = grab.current;
      moved.current = !!g?.moved;
      if (g?.moved) drag.save(data.routeKey, shiftAfterDrag(props, data.route, data.shift, (e.clientX - g.x) / getZoom()));
      else end_();
      grab.current = null;
    },
    // A touch gesture or a lost window cancels the drag: nothing is saved.
    onPointerCancel: end_,
    onLostPointerCapture: () => {
      if (grab.current) end_();
    },
    onClick: (e: MouseEvent) => {
      if (moved.current) e.stopPropagation();
      moved.current = false;
    },
  };
  const [labelX, labelY] = labelPoint(props, step, [midX, midY], data.labelAt);
  const end = data.labelNearEnd ? endAnchor(props) : null;
  const thick = data.kind === "pipe" || data.kind === "queue";
  return (
    <g className={`channel channel-${data.kind}`}>
      <BaseEdge id={props.id} path={path} className="channel-base" markerEnd="url(#pm-arrow)" markerStart={data.both ? "url(#pm-arrow-start)" : undefined} interactionWidth={props.interactionWidth} />
      {grip && Math.abs(grip.y2 - grip.y1) > 8 ? (
        <path d={`M${grip.x},${grip.y1} V${grip.y2}`} className="route-grip nodrag nopan" {...handlers}>
          <title>Drag sideways to move this line</title>
        </path>
      ) : null}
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
