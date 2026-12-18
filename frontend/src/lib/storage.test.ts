import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { usePersistentState } from "./storage";

const KEY = "wizsat.test.value";

beforeEach(() => window.localStorage.clear());
afterEach(() => vi.restoreAllMocks());

describe("usePersistentState", () => {
  it("keeps each value and comes back with it", () => {
    const { result } = renderHook(() => usePersistentState(KEY, () => "start"));
    act(() => result.current[1]("next"));
    expect(result.current[2]).toBe(false);
    expect(JSON.parse(window.localStorage.getItem(KEY)!)).toBe("next");
    expect(renderHook(() => usePersistentState(KEY, () => "start")).result.current[0]).toBe("next");
  });

  it("removes the older save and says so when a save fails, so a reload starts fresh (#482)", () => {
    const { result } = renderHook(() => usePersistentState(KEY, () => "start"));
    act(() => result.current[1]("small"));
    const setItem = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("quota", "QuotaExceededError");
    });
    act(() => result.current[1]("too large"));
    expect(result.current[0]).toBe("too large");
    expect(result.current[2]).toBe(true);
    expect(window.localStorage.getItem(KEY)).toBeNull();
    expect(renderHook(() => usePersistentState(KEY, () => "start")).result.current[0]).toBe("start");

    setItem.mockRestore();
    act(() => result.current[1]("small again"));
    expect(result.current[2]).toBe(false);
  });
});
