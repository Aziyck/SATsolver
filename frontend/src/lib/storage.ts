import { useCallback, useState } from "react";

/**
 * useState that remembers its value in localStorage (a per-browser convenience).
 * The third value is true while the last save failed (quota exceeded, storage disabled). The failed key is then
 * removed: an older save would otherwise come back after a reload as if it were the current value (#482).
 */
export function usePersistentState<T>(key: string, initial: () => T): [T, (update: T | ((previous: T) => T)) => void, boolean] {
  const [value, setValue] = useState<T>(() => {
    try {
      const stored = window.localStorage.getItem(key);
      if (stored !== null) return JSON.parse(stored) as T;
    } catch {
      // storage unavailable or corrupt: fall back to the initial value
    }
    return initial();
  });
  const [saveFailed, setSaveFailed] = useState(false);

  const update = useCallback(
    (next: T | ((previous: T) => T)) => {
      setValue((previous) => {
        const resolved = typeof next === "function" ? (next as (previous: T) => T)(previous) : next;
        try {
          window.localStorage.setItem(key, JSON.stringify(resolved));
          setSaveFailed(false);
        } catch {
          try {
            window.localStorage.removeItem(key);
          } catch {
            // storage disabled: there is no older save to come back
          }
          setSaveFailed(true);
        }
        return resolved;
      });
    },
    [key],
  );
  return [value, update, saveFailed];
}
