import type { Scheme } from "./palette";

/** Where Mantine keeps the theme choice of the main app: "light", "dark" or "auto", as plain text (not JSON). */
export const COLOR_SCHEME_KEY = "mantine-color-scheme-value";

/** Light or dark from the saved choice and the system setting; "auto", no value or an unknown value follow the system. */
export function resolveScheme(saved: string | null, systemDark: boolean): Scheme {
  if (saved === "light" || saved === "dark") return saved;
  return systemDark ? "dark" : "light";
}

/** The saved choice, or null when there is none or the storage is unavailable. Not usePersistentState: Mantine's value is not JSON. */
export function readSavedScheme(): string | null {
  try {
    return window.localStorage.getItem(COLOR_SCHEME_KEY);
  } catch {
    return null;
  }
}

/** Save a choice for both pages; a failure is ignored (the switch then has no effect). */
export function saveScheme(scheme: Scheme): void {
  try {
    window.localStorage.setItem(COLOR_SCHEME_KEY, scheme);
  } catch {
    // storage disabled: nothing to save
  }
}
