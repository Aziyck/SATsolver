import { createContext, useContext, useSyncExternalStore } from "react";

/**
 * What a scenario step adds to the picture beyond the style sheet: the messages
 * travelling this step, the badges, and the note on the JobManager row (who holds
 * the lock). Nodes and edges read it, so the nodes themselves never change.
 */
export type StepView = {
  /** Changes with every step, so a message starts its trip again. */
  key: string;
  moves: Map<string, { item: string; back?: boolean }[]>;
  badges: Map<string, string>;
  /** The parts whose badge is a failure: red. */
  fails: Set<string>;
  /** Lines drawn under a row's label, one per line (the lock's holder, then who waits). */
  notes: Map<string, string[]>;
};

export const EMPTY_STEP: StepView = { key: "", moves: new Map(), badges: new Map(), fails: new Set(), notes: new Map() };

export const StepContext = createContext<StepView>(EMPTY_STEP);

export const useStep = () => useContext(StepContext);

/** A media query, followed while the page is open (reduced motion, the colour scheme), not only read once. */
export function useMedia(query: string): boolean {
  return useSyncExternalStore(
    (changed) => {
      const list = window.matchMedia(query);
      list.addEventListener("change", changed);
      return () => list.removeEventListener("change", changed);
    },
    () => window.matchMedia(query).matches,
  );
}
