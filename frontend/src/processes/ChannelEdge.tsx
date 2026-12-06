import { BaseEdge, EdgeLabelRenderer, getSmoothStepPath, useReactFlow, type EdgeProps } from "@xyflow/react";
import { createContext, useContext, useEffect, useRef, type MouseEvent, type PointerEvent } from "react";
import { BUNDLE_LABEL, bundlePoint, endAnchor, gripOf, labelPoint, routeOf, shiftAfterDrag, type ChannelData } from "./graph";
import { useMedia, useStep } from "./stepContext";

/**
 * The route drag, shared by all lines: the live shift while one is dragged (so
 * a whole bundle follows the pointer), and the save on drop. MapPage provides it.
 */
export type RouteDrag = {
  /** Only the map lets the viewer drag lines; a scenario page does not. */
  enabled: boolean;
  live: { key: string; shift: number } | null;
  preview: (key: string, shift: number) => void;
  save: (key: string, shift: number) => void;
  cancel: () => void;
};
export const RouteContext = createContext<RouteDrag>({ enabled: false, live: null, preview: () => {}, save: () => {}, cancel: () => {} });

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
  const grip = drag.enabled ? gripOf(props, route) : null;
  const step_ = useStep();
  const moves = step_.moves.get(props.id) ?? [];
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
  // Every pipe, queue and buffer has a fill layer; a scenario step sets its level in CSS (stepCss).
  const fillable = thick || data.kind === "buffer";
  return (
    <g className={`channel channel-${data.kind}`}>
      <BaseEdge path={path} className="channel-base" markerEnd="url(#pm-arrow)" markerStart={data.both ? "url(#pm-arrow-start)" : undefined} interactionWidth={props.interactionWidth} />
      {grip && Math.abs(grip.y2 - grip.y1) > 8 ? (
        <path d={`M${grip.x},${grip.y1} V${grip.y2}`} className="route-grip nodrag nopan" {...handlers}>
          <title>Drag sideways to move this line</title>
        </path>
      ) : null}
      {fillable ? (
        // pathLength makes the dash length a percentage of the pipe, whatever its length.
        <path d={path} className="channel-fill" pathLength={100} strokeDasharray={`${(data.fill ?? 0) * 100} 100`} />
      ) : null}
      {data.message ? <Message path={path} x={midX} y={midY} text={data.message} loop /> : null}
      {moves.map((m, i) => (
        // Keyed by the step, so the trip starts again when the step changes.
        <Message key={`${step_.key}-${i}`} path={path} x={midX} y={midY} text={m.item} back={m.back} stopShort={data.stopShort} />
      ))}
      {data.label ? (
        <EdgeLabelRenderer>
          <div
            className={`channel-label channel-label-${data.kind}${data.bundle ? " in-bundle" : ""}`}
            data-edge={props.id}
            style={{ transform: end ? `translate(${end.shift}, -50%) translate(${end.x}px, ${end.y}px)` : `translate(-50%, -50%) translate(${labelX}px, ${labelY + (data.labelDy ?? 0)}px)` }}
          >
            {data.label}
          </div>
        </EdgeLabelRenderer>
      ) : null}
      {data.bundleLead ? (
        // One chip for the bundle; hover shows the three pipes' own chips instead (focusCss).
        <EdgeLabelRenderer>
          <div className="channel-label channel-label-pipe" data-bundle={data.bundle} style={{ transform: `translate(-50%, -50%) translate(${bundlePoint(props, step, [midX, midY]).join("px, ")}px)` }}>
            {BUNDLE_LABEL}
          </div>
        </EdgeLabelRenderer>
      ) : null}
    </g>
  );
}

/**
 * A message pill that travels along the channel (from its end to its start when
 * `back`): once per step in a scenario, round and round on the map. With reduced
 * motion it rests at the middle.
 */
function Message({ path, x, y, text, back, loop, stopShort = 0.2 }: { path: string; x: number; y: number; text: string; back?: boolean; loop?: boolean; stopShort?: number }) {
  const width = text.length * 6.4 + 12;
  const reduced = useMedia("(prefers-reduced-motion: reduce)");
  // A one-off trip starts when it is drawn: without this it would follow the svg's
  // own clock, which began when the edge first appeared, and arrive at once.
  const motion = useRef<SVGAnimateMotionElement>(null);
  useEffect(() => {
    if (!loop) motion.current?.beginElement();
  }, [loop]);
  const pill = (
    <>
      <rect x={-width / 2} y={-8} width={width} height={16} rx={8} />
      <text y={4} textAnchor="middle">
        {text}
      </text>
    </>
  );
  if (reduced) {
    return (
      <g className="message" transform={`translate(${x} ${y})`}>
        {pill}
      </g>
    );
  }
  return (
    <g className="message">
      {pill}
      <animateMotion
        ref={motion}
        begin={loop ? "0s" : "indefinite"}
        dur={loop ? "3s" : "1.4s"}
        repeatCount={loop ? "indefinite" : "1"}
        fill="freeze"
        path={path}
        // A one-off trip stops short of its end, so the pill does not cover the label it arrives at.
        keyPoints={loop ? (back ? "1;0" : "0;1") : back ? `1;${stopShort}` : `0;${1 - stopShort}`}
        keyTimes="0;1"
        calcMode="linear"
      />
    </g>
  );
}
