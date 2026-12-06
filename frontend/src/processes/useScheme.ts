import { useSyncExternalStore } from "react";
import { COLOR_SCHEME_KEY, readSavedScheme, resolveScheme, saveScheme } from "../lib/colorScheme";
import type { Scheme } from "../lib/palette";

const DARK = "(prefers-color-scheme: dark)";
const writes = new Set<() => void>();

/** The scheme the page shows now: the choice saved by either page, else the system setting. */
export function currentScheme(): Scheme {
  return resolveScheme(readSavedScheme(), window.matchMedia(DARK).matches);
}

function subscribe(changed: () => void) {
  const list = window.matchMedia(DARK);
  const onStorage = (e: StorageEvent) => {
    if (e.key === null || e.key === COLOR_SCHEME_KEY) changed();
  };
  list.addEventListener("change", changed);
  window.addEventListener("storage", onStorage);
  writes.add(changed);
  return () => {
    list.removeEventListener("change", changed);
    window.removeEventListener("storage", onStorage);
    writes.delete(changed);
  };
}

/** The shown scheme, followed while the page is open: a choice made here, in another tab, or a change of the system setting. */
export const useScheme = (): Scheme => useSyncExternalStore(subscribe, currentScheme);

/** Save a choice and tell every part of this page (the "storage" event reaches only other tabs). */
export function chooseScheme(scheme: Scheme): void {
  saveScheme(scheme);
  writes.forEach((changed) => changed());
}
