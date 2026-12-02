import { act, fireEvent, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderWithApp } from "../test/render";
import ScenarioPage from "./ScenarioPage";
import { SCENARIOS } from "./scenarios";

const scenario = SCENARIOS[0];

describe("ScenarioPage keys (#205)", () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("keeps one keydown listener while the steps change", () => {
    // Re-adding the listener after every render left a gap: a space press that came after
    // a step was drawn but before React ran its effects found the old listener removed and
    // the new one added too late for that event, and playback did not pause.
    const onStep = vi.fn();
    const { rerender } = renderWithApp(<ScenarioPage scenario={scenario} step={0} onStep={onStep} />);
    // Counted from here: React Flow adds key listeners of its own once, at the first render.
    const added = vi.spyOn(window, "addEventListener");
    const removed = vi.spyOn(window, "removeEventListener");
    for (const step of [1, 2, 3]) rerender(<ScenarioPage scenario={scenario} step={step} onStep={onStep} />);
    const keydown = (spy: typeof added) => spy.mock.calls.filter(([type]) => type === "keydown").length;
    expect(keydown(added)).toBe(0);
    expect(keydown(removed)).toBe(0);
  });

  it("the space bar still plays and pauses with the state of the latest render", () => {
    // Fake timers: playback must not step on its own while the test runs.
    vi.useFakeTimers();
    const onStep = vi.fn();
    const { rerender } = renderWithApp(<ScenarioPage scenario={scenario} step={0} onStep={onStep} />);
    act(() => void fireEvent.keyDown(document.body, { key: " " }));
    expect(screen.getByRole("button", { name: "Pause" })).toBeTruthy();
    rerender(<ScenarioPage scenario={scenario} step={1} onStep={onStep} />);
    act(() => void fireEvent.keyDown(document.body, { key: " " }));
    expect(screen.getByRole("button", { name: "Play" })).toBeTruthy();
    expect(onStep).not.toHaveBeenCalled();
    // The arrows step from the latest step, not the one the listener was added at.
    act(() => void fireEvent.keyDown(document.body, { key: "ArrowRight" }));
    expect(onStep).toHaveBeenLastCalledWith(2);
  });

  it("leaves the space bar to the speed select and to a focused button", () => {
    const onStep = vi.fn();
    renderWithApp(<ScenarioPage scenario={scenario} step={0} onStep={onStep} />);
    // Checked after each press: two wrong toggles would cancel out.
    act(() => void fireEvent.keyDown(screen.getByRole("combobox", { name: "Speed" }), { key: " " }));
    expect(screen.getByRole("button", { name: "Play" })).toBeTruthy();
    act(() => void fireEvent.keyDown(screen.getByRole("button", { name: "Restart" }), { key: " " }));
    expect(screen.getByRole("button", { name: "Play" })).toBeTruthy();
    act(() => void fireEvent.keyDown(screen.getByRole("button", { name: "Play" }), { key: " " }));
    expect(screen.getByRole("button", { name: "Pause" })).toBeTruthy();
  });
});
