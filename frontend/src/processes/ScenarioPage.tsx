import { Background, ConnectionMode, ReactFlow } from "@xyflow/react";
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { REPOSITORY_URL } from "../lib/learn";
import { usePersistentState } from "../lib/storage";
import { layoutParts } from "./catalogue";
import ChannelEdge from "./ChannelEdge";
import { graphOf } from "./graph";
import { DiskNode, ProcessNode, RowNode } from "./nodes";
import { computeState, emptyState, lastGoodStep, newParts, scenarioGraph, stepCss, type Copy, type Scenario, type StepState } from "./player";
import { StepContext, type StepView } from "./stepContext";

const nodeTypes = { process: ProcessNode, row: RowNode, disk: DiskNode };
const edgeTypes = { channel: ChannelEdge };
const SPEEDS = [0.5, 1, 2, 4, 8];
const CODE_OPEN_KEY = "wizsat.processMap.codeOpen";
/** Every part with its label and explanation; neither depends on the layout. */
const PARTS = layoutParts();

function labelOf(scenario: Scenario, id: string): string {
  const { parts } = scenarioGraph(scenario);
  const part = parts.find((p) => p.id === id);
  return part ? part.label : id;
}

/** "path:name" as a link to the file in the repository, and the name. */
function Where({ refs }: { refs: string[] }) {
  return (
    <ul className="where">
      {refs.map((ref) => {
        const cut = ref.lastIndexOf(":");
        const path = ref.slice(0, cut);
        return (
          <li key={ref}>
            <a href={`${REPOSITORY_URL}/${path}`} target="_blank" rel="noreferrer">
              {path}
            </a>
            <code>{ref.slice(cut + 1)}</code>
          </li>
        );
      })}
    </ul>
  );
}

/** The picture of one copy: the scenario's parts as the state after the shown step has them. */
function Picture({ scenario, copy, state, stepKey }: { scenario: Scenario; copy: Copy; state: StepState; stepKey: string }) {
  const { parts, channels, layout } = useMemo(() => scenarioGraph(scenario, copy), [scenario, copy]);
  const graph = useMemo(() => graphOf(parts, channels, layout), [parts, channels, layout]);
  const view = useMemo<StepView>(() => {
    const moves = new Map<string, { item: string; back?: boolean }[]>();
    for (const m of state.moves) moves.set(m.on, [...(moves.get(m.on) ?? []), m]);
    const notes = new Map<string, string[]>();
    if (state.lock) {
      const waiting = state.lock.waiting?.map((id) => labelOf(scenario, id)) ?? [];
      notes.set("lock", [`held by ${labelOf(scenario, state.lock.holder)}`, ...(waiting.length ? [`waiting: ${waiting.join(", ")}`] : [])]);
    }
    return { key: `${scenario.id}-${copy}-${stepKey}`, moves, badges: state.badges, fails: state.fails, notes };
  }, [state, scenario, copy, stepKey]);
  // Scoped to this picture: a twin scenario has two pictures with the same part ids.
  const css = useMemo(() => stepCss(state, parts, channels, `.picture[data-copy="${copy}"]`), [state, parts, channels, copy]);
  const heading = scenario.twin ? `, ${copy === "built" ? scenario.twin.built : scenario.twin.without}` : "";
  return (
    <div className="picture" data-copy={copy}>
      <style>{css}</style>
      <StepContext.Provider value={view}>
        <ReactFlow
          id={`flow-${copy}`}
          nodes={graph.nodes}
          edges={graph.edges}
          nodeTypes={nodeTypes}
          edgeTypes={edgeTypes}
          connectionMode={ConnectionMode.Loose}
          nodesDraggable={false}
          nodesConnectable={false}
          elementsSelectable={false}
          fitView
          // Left room for lines that loop out of a card's left side (the server's lock and database lines).
          fitViewOptions={{ padding: { top: "24px", left: "72px", right: "24px", bottom: "24px" } }}
          minZoom={0.15}
          maxZoom={2.5}
          proOptions={{ hideAttribution: true }}
          aria-label={`Picture of the scenario "${scenario.title}"${heading}`}
        >
          <Background gap={28} />
        </ReactFlow>
      </StepContext.Provider>
    </div>
  );
}

/** One scenario: its own picture, the narration cards and the controls. */
export default function ScenarioPage({
  scenario,
  step,
  onStep,
  variant,
}: {
  scenario: Scenario;
  step: number;
  onStep: (step: number) => void;
  /** The toggle of a scenario that has a variant (Measure memory): on when this is the variant; a click switches to the other. */
  variant?: { label: string; on: boolean; onToggle: () => void };
}) {
  const total = scenario.steps.length;

  // A bad step shows its error and the page stays on the last good step: the error stays
  // until the viewer moves, even after the address has gone back to the good step.
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(1);
  const [error, setError] = useState<string | null>(null);
  const checked = useMemo(() => lastGoodStep(scenario, step), [scenario, step]);
  const shown = checked.error ? checked.good : step;
  useEffect(() => {
    if (!checked.error) return;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- a bad step found by the check shows its error and stops playback
    setError(checked.error);
    setPlaying(false);
    if (checked.good >= 0) onStep(checked.good);
  }, [checked, onStep]);
  // Nothing alive when even the start is bad: an empty picture with the error, never a half-drawn one.
  const state = useMemo<StepState>(
    () => (shown >= 0 ? computeState(scenario, shown) : emptyState(scenario)),
    [scenario, shown],
  );

  const [whyOpen, setWhyOpen] = useState(false);
  // Kept in this browser: the page is mounted again for each scenario, and a reader who opened the code wants it open there too.
  const [codeOpen, setCodeOpen] = usePersistentState(CODE_OPEN_KEY, () => false);
  // eslint-disable-next-line react-hooks/set-state-in-effect -- the why panel closes when the shown step changes
  useEffect(() => setWhyOpen(false), [shown]);

  // Playing steps from the address's step; it stops at the last one, or at a bad one.
  useEffect(() => {
    if (!playing) return;
    if (step >= total - 1) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- playback stops at the last step
      setPlaying(false);
      return;
    }
    const timer = window.setTimeout(() => onStep(step + 1), 3200 / speed);
    return () => window.clearTimeout(timer);
  }, [playing, step, speed, total, onStep]);

  // Keys and buttons step from the address's step, read through a ref: two quick presses
  // must not both start from a step that has not been drawn yet.
  const asked = useRef(step);
  // eslint-disable-next-line react-hooks/refs -- written in render on purpose: a press right after must see this step, not wait for an effect
  asked.current = step;
  const move = (to: number) => {
    setError(null);
    onStep(to);
  };
  const forward = () => {
    setPlaying(false);
    if (asked.current < total - 1) move(asked.current + 1);
  };
  const back = () => {
    setPlaying(false);
    if (asked.current > 0) move(asked.current - 1);
  };
  const restart = () => {
    setPlaying(false);
    move(0);
  };
  const togglePlay = () => {
    if (playing) return setPlaying(false);
    if (asked.current >= total - 1) move(0);
    setPlaying(true);
  };

  // The listener is added once and calls the latest render's actions through a ref (#205).
  // Re-adding it after every render left a gap during playback: a press that came after a
  // step was drawn but before the effects ran found the old listener gone and the new one
  // added too late for that event, so the space bar did not pause.
  const actions = useRef({ forward, back, restart, togglePlay });
  useLayoutEffect(() => {
    actions.current = { forward, back, restart, togglePlay };
  });
  useEffect(() => {
    const key = (event: KeyboardEvent) => {
      const { forward, back, restart, togglePlay } = actions.current;
      const target = event.target as HTMLElement | null;
      const tag = target?.tagName;
      if (tag === "SELECT" || tag === "INPUT" || event.ctrlKey || event.metaKey || event.altKey) return;
      if (event.key === "ArrowRight") {
        event.preventDefault();
        forward();
      } else if (event.key === "ArrowLeft") {
        event.preventDefault();
        back();
      } else if (event.key === "Home") {
        event.preventDefault();
        restart();
      } else if (event.key === " ") {
        // A focused button (but Play) or question keeps the space bar for itself.
        if ((tag === "BUTTON" && target?.dataset.role !== "play") || tag === "SUMMARY") return;
        event.preventDefault();
        if (!event.repeat) togglePlay();
      }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, []);

  const current = scenario.steps[Math.max(shown, 0)];
  const last = shown === total - 1;
  const fresh = useMemo(() => (shown < 0 ? [] : newParts(scenario, shown).map((id) => PARTS.find((p) => p.id === id)!)), [scenario, shown]);
  return (
    <div className="scenario">
      <main className="canvas">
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
        {scenario.twin && state.without ? (
          <div className={`twin twin-${scenario.twin.arrange}`}>
            <section className="twin-pane">
              <h3>{scenario.twin.built}</h3>
              <Picture key={scenario.id} scenario={scenario} copy="built" state={state} stepKey={String(shown)} />
            </section>
            <section className="twin-pane">
              <h3>{scenario.twin.without}</h3>
              <Picture key={scenario.id} scenario={scenario} copy="without" state={state.without} stepKey={String(shown)} />
              {state.without.fails.size ? (
                <p className="failure" data-testid="failure">
                  <strong>{[...state.without.fails].map((id) => state.without!.badges.get(id)).join(", ")}.</strong> {scenario.twin.explanation}
                </p>
              ) : null}
            </section>
          </div>
        ) : (
          // Keyed by the scenario: a variant is another picture, which React Flow must fit again.
          <Picture key={scenario.id} scenario={scenario} copy="built" state={state} stepKey={String(shown)} />
        )}
      </main>

      <aside className="panel" aria-label="Narration">
        <div className="panel-head">
          <strong>{scenario.title}</strong>
          <span data-testid="step-label">
            Step {shown + 1} of {total}
          </span>
        </div>
        <div className="clock">
          <b>Real time:</b> {current.clock ?? "-"}
        </div>
        {error ? (
          <div className="step-error" role="alert">
            {error}
          </div>
        ) : null}
        <section className="card">
          <h2>What</h2>
          <p data-testid="what">{current.what}</p>
        </section>
        {fresh.length ? (
          <section className="card" aria-labelledby="new-parts">
            <h2 id="new-parts">New in this step</h2>
            <ul className="new-parts">
              {fresh.map((part) => (
                <li key={part.id}>
                  <strong>{part.label}</strong> {part.explain}
                </li>
              ))}
            </ul>
          </section>
        ) : null}
        {current.why ? (
          <section className="card card-why">
            <button type="button" className="why-marker" aria-expanded={whyOpen} onClick={() => setWhyOpen((o) => !o)}>
              Why this way?
            </button>
            {whyOpen ? (
              <p data-testid="why">
                {current.why.text}{" "}
                <a href={`${REPOSITORY_URL}/${current.why.link}`} target="_blank" rel="noreferrer">
                  {current.why.link.split("#")[0].split("/").pop()}
                </a>
              </p>
            ) : null}
          </section>
        ) : null}
        {last ? (
          <section className="card questions" data-testid="questions">
            <h2>Questions an examiner may ask</h2>
            {scenario.questions.map((item) => (
              <details key={item.q}>
                <summary>{item.q}</summary>
                <p>{item.a}</p>
              </details>
            ))}
          </section>
        ) : null}
        {current.where.length ? (
          <section className="card card-code">
            <button type="button" className="code-toggle" aria-expanded={codeOpen} onClick={() => setCodeOpen((o) => !o)}>
              In the code
            </button>
            {codeOpen ? <Where refs={current.where} /> : null}
          </section>
        ) : null}
      </aside>

      <footer className="controls">
        <div className="buttons">
          <button type="button" onClick={restart} title="Restart (Home)">
            Restart
          </button>
          <button type="button" onClick={back} disabled={shown === 0} title="Step back (left arrow)">
            &larr; Back
          </button>
          <button type="button" data-role="play" onClick={togglePlay} title="Play or pause (space bar)">
            {playing ? "Pause" : "Play"}
          </button>
          <button type="button" onClick={forward} disabled={last} title="Step forward (right arrow)">
            Forward &rarr;
          </button>
          <label>
            Speed
            <select aria-label="Speed" value={speed} onChange={(e) => setSpeed(Number(e.currentTarget.value))}>
              {SPEEDS.map((s) => (
                <option key={s} value={s}>
                  {s}x
                </option>
              ))}
            </select>
          </label>
          {variant ? (
            <label className="variant-toggle">
              <input type="checkbox" checked={variant.on} onChange={variant.onToggle} />
              {variant.label}
            </label>
          ) : null}
          <span className="hint">arrow keys step, space plays; diamonds mark design decisions</span>
        </div>
        <div className="track" role="group" aria-label="Steps">
          {scenario.steps.map((s, i) => (
            <button
              key={i}
              type="button"
              className={`${s.why ? "decision " : ""}${i < shown ? "done" : i === shown ? "current" : ""}`}
              aria-label={`Step ${i + 1}${s.why ? " (design decision)" : ""}`}
              title={`Step ${i + 1}${s.why ? " (design decision)" : ""}`}
              onClick={() => {
                setPlaying(false);
                move(i);
              }}
            />
          ))}
        </div>
      </footer>
    </div>
  );
}
