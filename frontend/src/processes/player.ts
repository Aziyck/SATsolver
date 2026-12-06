// The scenario player as pure code: a scenario's picture, the state after N
// steps, the style sheet that shows it, and the page address. ScenarioPage
// draws what these return; tests run them without a browser.

import { CHANNELS, DEFAULT_LAYOUT, layoutParts, type Channel, type Layout, type Part, type Side } from "./catalogue";
import type { ChannelId, Id, PartId } from "./ids";

/** What a step does to one picture: the keys a step has in common with its `without` copy. */
export type Effects = {
  /** Parts and channels that start now and stay until they fade. */
  spawn?: Id[];
  fade?: Id[];
  /** Highlighted in this step only. */
  light?: Id[];
  /** Fill level of a pipe, queue or buffer, 0 to 1; stays until changed. */
  fill?: Partial<Record<ChannelId, number>>;
  /** Messages that travel in this step; `back` runs from the channel's end to its start. */
  move?: { on: ChannelId; item: string; back?: boolean }[];
  /** Who holds JobManager.lock in this step, and who waits in line. */
  lock?: { holder: PartId; waiting?: PartId[] };
  /** A pill on a part that stays until replaced; an empty text removes it. SAT, UNSAT, ... take the status colours; `fail` makes it red and shows the twin's explanation. */
  badge?: Badge | Badge[];
};

export type Badge = { on: PartId; text: string; fail?: boolean };

/** One step: what happens and where, and what the picture does. */
export type Step = Effects & {
  /** One or two sentences: what happens. */
  what: string;
  /** Code references, each "<path>:<name>"; tests/test_visualisation_refs.py checks them. */
  where: string[];
  /** Only on a design decision: the reason or the rejected alternative, and the ADR or guide section (a repo path, "#anchor" allowed). */
  why?: { text: string; link: string };
  /** A real duration, shown as a label ("1 s: watchdog check"). */
  clock?: string;
  /** Only in a twin scenario: what this step does to the copy "without"; the keys above are the as-built copy's. */
  without?: Effects;
};

/**
 * A what-if scenario draws its process twice on its page, "as built" and "without"
 * something, and plays one step on both.
 */
export type Twin = {
  /** The headings of the two copies. */
  built: string;
  without: string;
  /** The parts of the broken copy when they differ from the scenario's (a thread that does not exist is not drawn). */
  withoutParts?: PartId[];
  /** Channels of the broken copy that end elsewhere, because a part they ended on is not drawn there. */
  rewire?: Partial<Record<ChannelId, { from?: [PartId, Side]; to?: [PartId, Side] }>>;
  /** Shown under the broken copy once a red badge is on it: what went wrong, in a few sentences. */
  explanation: string;
  /** The two copies one above the other, or side by side. */
  arrange: "stack" | "side";
};

export type Copy = "built" | "without";

export type Scenario = {
  /** Used in the address: #/solve-cpython/12. */
  id: string;
  title: string;
  /** The parts this scenario draws (cards, rows, disks); a channel is drawn when both its ends are. */
  parts: PartId[];
  /** Where each card and disk sits on this scenario's page: [x, y]. */
  layout: Partial<Record<PartId, [number, number]>>;
  /** Alive before the first step. */
  start: Id[];
  /** Set on a what-if scenario (8 and 9). */
  twin?: Twin;
  /**
   * Set on a variant: the same process with an option switched on (Measure memory, VIS-6). A
   * variant is a scenario of its own, with its own id for the address and its own steps; the
   * picker lists it under `of`, and a toggle with `label` on that page switches to it.
   * `align` says, for each step of the variant, which step (from 0) of the scenario it varies
   * that moment belongs to; the toggle uses it to stay at the same moment. Without it the two
   * have the same steps.
   */
  variant?: { of: string; label: string; align?: number[] };
  steps: Step[];
  /** Two or three likely examiner questions, shown after the last step. */
  questions: { q: string; a: string }[];
};

export type Lock = { holder: string; waiting?: string[] };

export type StepState = {
  alive: Set<string>;
  lit: Set<string>;
  fill: Map<string, number>;
  moves: { on: string; item: string; back?: boolean }[];
  lock: Lock | null;
  badges: Map<string, string>;
  /** The parts whose badge is a failure (red). */
  fails: Set<string>;
  /** The copy "without", in a twin scenario. */
  without?: StepState;
};

export function emptyState(s: Scenario): StepState {
  const state: StepState = { alive: new Set(), lit: new Set(), fill: new Map(), moves: [], lock: null, badges: new Map(), fails: new Set() };
  if (s.twin) state.without = emptyState({ ...s, twin: undefined });
  return state;
}

export class StepError extends Error {
  constructor(scenario: Scenario, step: number, message: string) {
    super(`Scenario "${scenario.id}", step ${step}: ${message}`);
  }
}

/** The layout of a scenario's page in the map's terms. */
export function scenarioLayout(s: Scenario): Layout {
  const positions: Layout["positions"] = {};
  for (const [id, at] of Object.entries(s.layout)) if (at) positions[id] = { x: at[0], y: at[1] };
  return { ...DEFAULT_LAYOUT, positions };
}

/** The parts a scenario draws in one copy, placed for its page, and the channels between them. */
export function scenarioGraph(s: Scenario, copy: Copy = "built"): { parts: Part[]; channels: Channel[]; layout: Layout } {
  const broken = copy === "without" && s.twin;
  const drawn = new Set<string>(broken && s.twin!.withoutParts ? s.twin!.withoutParts : s.parts);
  const layout = scenarioLayout(s);
  const parts = layoutParts(layout, true, (id) => drawn.has(id));
  const shown = new Set(parts.map((p) => p.id));
  const rewire = (broken && s.twin!.rewire) || {};
  const channels = CHANNELS.map((c) => ({ ...c, ...rewire[c.id as ChannelId] })).filter((c) => shown.has(c.from[0]) && shown.has(c.to[0]));
  return { parts, channels, layout };
}

const FILLABLE = new Set(["pipe", "queue", "buffer"]);

/**
 * The state after steps 0..upto (counted from 0), checking every step on the way;
 * in a twin scenario also the state of the copy "without", checked the same way.
 */
export function computeState(s: Scenario, upto: number): StepState {
  const state = replay(s, upto, "built");
  if (s.twin) state.without = replay(s, upto, "without");
  return state;
}

function replay(s: Scenario, upto: number, copy: Copy): StepState {
  const { parts, channels } = scenarioGraph(s, copy);
  const drawn = new Map<string, "part" | Channel>([...parts.map((p) => [p.id, "part"] as const), ...channels.map((c) => [c.id, c] as const)]);
  const known = new Set<string>([...layoutParts().map((p) => p.id), ...CHANNELS.map((c) => c.id)]);
  const where = copy === "without" ? "in the copy without" : "in this scenario";
  // A rewire that names no channel, or ends on a part the copy does not draw, would hide the channel silently.
  for (const [id, ends] of Object.entries((copy === "without" && s.twin?.rewire) || {})) {
    for (const [part] of [ends?.from, ends?.to].filter((e): e is [PartId, Side] => !!e)) {
      if (!CHANNELS.some((c) => c.id === id) || !parts.some((p) => p.id === part)) throw new StepError(s, 0, `rewire of "${id}" names "${part}", which is not drawn in the copy without`);
    }
  }
  const check = (n: number, id: string, field: string) => {
    if (drawn.has(id)) return;
    throw new StepError(s, n, known.has(id) ? `"${id}" in ${field} is not drawn ${where}` : `"${id}" in ${field} is not a part of the map`);
  };
  const state: StepState = { alive: new Set(), lit: new Set(), fill: new Map(), moves: [], lock: null, badges: new Map(), fails: new Set() };
  for (const id of s.start) {
    check(0, id, "start");
    state.alive.add(id);
  }
  for (let i = 0; i <= upto && i < s.steps.length; i++) {
    const step = s.steps[i];
    const n = i + 1;
    if (!step.what) throw new StepError(s, n, 'missing "what"');
    if (step.without && !s.twin) throw new StepError(s, n, '"without" is for a what-if scenario, and this one has no twin');
    const effects: Effects = copy === "without" ? (step.without ?? {}) : step;
    state.lit = new Set();
    state.moves = [];
    state.lock = null;
    for (const id of effects.spawn ?? []) {
      check(n, id, "spawn");
      state.alive.add(id);
    }
    for (const id of effects.fade ?? []) {
      check(n, id, "fade");
      state.alive.delete(id);
    }
    for (const id of effects.light ?? []) {
      check(n, id, "light");
      state.lit.add(id);
    }
    for (const [id, level] of Object.entries(effects.fill ?? {})) {
      check(n, id, "fill");
      const channel = drawn.get(id);
      if (channel === "part" || !channel || !FILLABLE.has(channel.kind)) throw new StepError(s, n, `"${id}" in fill has no fill level`);
      if (typeof level !== "number" || level < 0 || level > 1) throw new StepError(s, n, `fill of "${id}" must be a number from 0 to 1`);
      state.fill.set(id, level);
    }
    for (const m of effects.move ?? []) {
      check(n, m.on, "move");
      if (drawn.get(m.on) === "part") throw new StepError(s, n, `"${m.on}" in move is not a channel`);
      state.moves.push(m);
    }
    if (effects.lock) {
      check(n, effects.lock.holder, "lock holder");
      for (const id of effects.lock.waiting ?? []) check(n, id, "lock waiting");
      state.lock = effects.lock;
    }
    for (const badge of [effects.badge ?? []].flat()) {
      check(n, badge.on, "badge");
      state.fails.delete(badge.on);
      if (badge.text) {
        state.badges.set(badge.on, badge.text);
        if (badge.fail) state.fails.add(badge.on);
      } else state.badges.delete(badge.on);
    }
  }
  return state;
}

const PART_IDS = new Set(layoutParts().map((p) => p.id));

/**
 * The boxes (not channels) that take part for the first time at a step: lit or spawned
 * there and in no earlier step, in either copy of a what-if scenario. A box that is only
 * on the picture, alive from the start, is not new until a step involves it.
 */
export function newParts(s: Scenario, step: number): string[] {
  const involved = (n: number) => [s.steps[n], s.steps[n].without ?? {}].flatMap((e) => [...(e.spawn ?? []), ...(e.light ?? [])]).filter((id) => PART_IDS.has(id));
  const seen = new Set(Array.from({ length: step }, (_, n) => involved(n)).flat());
  return [...new Set(involved(step))].filter((id) => !seen.has(id));
}

/**
 * The CSS that shows a step on the scenario's picture: what is drawn but not
 * alive is hidden, lit parts and channels stand out, pipes show their fill
 * level, and the lock's holder and waiting threads are outlined. A style sheet
 * keyed on ids, so the nodes never change and React Flow never measures again.
 */
export function stepCss(state: StepState, parts: Part[], channels: Channel[], scope = ""): string {
  const rules: string[] = [];
  // A twin scenario has two pictures with the same ids: each sheet is scoped to its own.
  const q = (selector: string) => (scope ? `${scope} ${selector}` : selector);
  const node = (id: string) => q(`.react-flow__node[data-id="${id}"]`);
  const edge = (id: string) => q(`.react-flow__edge[data-id="${id}"]`);
  const label = (attribute: string, value: string) => q(`.channel-label[data-${attribute}="${value}"]`);
  const isAlive = (id: string) => {
    if (!state.alive.has(id)) return false;
    const part = parts.find((p) => p.id === id);
    return part?.type === "row" ? state.alive.has(part.parent) : true;
  };
  // A bundle's one chip rides on its first channel (graphOf), so it hides with that one only.
  const leads = new Set(channels.filter((c, i) => c.bundle && channels.findIndex((d) => d.bundle === c.bundle) === i).map((c) => c.id));
  const hidden = [
    ...parts.filter((p) => !isAlive(p.id)).map((p) => node(p.id)),
    ...channels
      .filter((c) => !(state.alive.has(c.id) && isAlive(c.from[0]) && isAlive(c.to[0])))
      .flatMap((c) => [edge(c.id), label("edge", c.id), ...(leads.has(c.id) ? [label("bundle", c.bundle!)] : [])]),
  ];
  if (hidden.length) rules.push(`${hidden.join(", ")} { opacity: 0; pointer-events: none; }`);
  for (const id of state.lit) {
    if (parts.some((p) => p.id === id)) rules.push(`${node(id)} > div { outline: 3px solid var(--lit); outline-offset: 1px; }`);
    else rules.push(`${edge(id)} .channel { --wire: var(--lit-strong); --pipe: var(--lit-strong); }`, `${label("edge", id)} { border-color: var(--lit-strong); font-weight: 700; }`);
  }
  if (state.lock) {
    rules.push(`${node(state.lock.holder)} > div { outline: 3px solid var(--ink); outline-offset: 1px; }`);
    for (const id of state.lock.waiting ?? []) rules.push(`${node(id)} > div { outline: 2px dashed var(--ink); outline-offset: 1px; }`);
  }
  for (const [id, level] of state.fill) rules.push(`${edge(id)} .channel-fill { stroke-dasharray: ${Math.round(level * 100)} 100; }`);
  return rules.join("\n");
}

/**
 * The step to show for a requested one: the step itself when it plays, else the
 * last step before the first bad one (-1 when even the start is bad), with the
 * error. A bad step at n makes every later step bad too, since a state is the
 * replay of all steps before it.
 */
export function lastGoodStep(s: Scenario, step: number): { good: number; error: string | null } {
  try {
    computeState(s, step);
    return { good: step, error: null };
  } catch (error) {
    if (!(error instanceof StepError)) throw error;
    // The error names the step counted from 1, and 0 for the start.
    const failed = Number(/step (\d+):/.exec(error.message)?.[1] ?? 0);
    return { good: Math.max(-1, failed - 2), error: error.message };
  }
}

/** The scenarios the picker lists: a variant is reached by the toggle of its base. */
export function baseScenarios(scenarios: Scenario[]): Scenario[] {
  return scenarios.filter((s) => !s.variant);
}

/** A scenario and the variant it has, whichever of the two is given; `variant` is null when there is none. */
export function variantPair(scenarios: Scenario[], s: Scenario): { base: Scenario; variant: Scenario | null } {
  const base = s.variant ? (scenarios.find((x) => x.id === s.variant!.of) ?? s) : s;
  const variant = s.variant ? s : (scenarios.find((x) => x.variant?.of === base.id) ?? null);
  return { base, variant };
}

export type Address = { view: "map"; notice?: string } | { view: "scenario"; index: number; step: number; notice?: string };

/** What the address names: #/map, or #/<scenario>/<step> with steps counted from 1. */
export function parseAddress(hash: string, scenarios: Scenario[]): Address {
  let raw = hash.replace(/^#\/?/, "");
  try {
    raw = decodeURIComponent(raw);
  } catch {
    // A bad %-escape is an unknown address, not a blank page.
    raw = "\u0000";
  }
  if (!raw || raw === "map") return { view: "map" };
  const [id, stepText] = raw.split("/");
  const index = scenarios.findIndex((s) => s.id === id);
  if (index < 0) return { view: "map", notice: `Address "#/${raw}" not found: showing the map.` };
  if (stepText === undefined || stepText === "") return { view: "scenario", index, step: 0 };
  const n = /^\d+$/.test(stepText) ? Number(stepText) : 0;
  const total = scenarios[index].steps.length;
  if (n < 1 || n > total) {
    return { view: "scenario", index, step: 0, notice: `Step "${stepText}" does not exist in "${scenarios[index].title}" (it has ${total} steps): showing step 1.` };
  }
  return { view: "scenario", index, step: n - 1 };
}

export function addressOf(a: Address, scenarios: Scenario[]): string {
  return a.view === "map" ? "#/map" : `#/${scenarios[a.index].id}/${a.step + 1}`;
}

/**
 * The address of the other scenario of a pair at the same moment, for the toggle: the step the
 * variant's `align` names, else the same step number (the last one when that scenario has
 * fewer). A scenario with no variant stays where it is.
 */
export function switchVariant(scenarios: Scenario[], s: Scenario, step: number): Address {
  const { base, variant } = variantPair(scenarios, s);
  const target = !variant ? s : s === base ? variant : base;
  const align = variant?.variant?.align;
  let to = step;
  if (variant && align) {
    // Base to variant: the first step of the variant that belongs to that moment.
    const found = s === base ? align.indexOf(step) : align[step];
    if (found !== undefined && found >= 0) to = found;
  }
  return { view: "scenario", index: scenarios.indexOf(target), step: Math.min(to, target.steps.length - 1) };
}
