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

describe("ScenarioPage of a what-if scenario", () => {
  const twin = SCENARIOS.find((s) => s.id === "no-lock")!;
  const last = twin.steps.length - 1;

  it("shows the process twice, under their own headings", () => {
    renderWithApp(<ScenarioPage scenario={twin} step={0} onStep={() => {}} />);
    expect(screen.getByRole("heading", { name: twin.twin!.built })).toBeTruthy();
    expect(screen.getByRole("heading", { name: twin.twin!.without })).toBeTruthy();
    expect(document.querySelectorAll(".picture")).toHaveLength(2);
  });

  it("shows the failure and its explanation only at the end, under the broken copy", () => {
    const { rerender } = renderWithApp(<ScenarioPage scenario={twin} step={last - 1} onStep={() => {}} />);
    expect(screen.queryByTestId("failure")).toBeNull();
    rerender(<ScenarioPage scenario={twin} step={last} onStep={() => {}} />);
    const failure = screen.getByTestId("failure");
    expect(failure.textContent).toContain(twin.twin!.explanation);
    expect(failure.textContent).toMatch(/done shown as cancelled/);
    expect(failure.closest(".twin-pane")?.querySelector("h3")?.textContent).toBe(twin.twin!.without);
  });

  it("draws who holds the lock and who waits as two lines of the JobManager row (#267)", () => {
    // One joined line ran out of the row's box; the e2e test measures the boxes, this one the lines.
    const waiting = twin.steps.findIndex((step) => step.lock?.holder === "event-loop" && step.lock.waiting?.includes("reader"));
    renderWithApp(<ScenarioPage scenario={twin} step={waiting} onStep={() => {}} />);
    const built = document.querySelector('.picture[data-copy="built"] .react-flow__node[data-id="lock"]')!;
    expect([...built.querySelectorAll(".thread-note")].map((line) => line.textContent)).toEqual([
      "held by event loop",
      "waiting: job-N (reader thread)",
    ]);
  });

  it("draws a scenario that is not a twin once", () => {
    renderWithApp(<ScenarioPage scenario={SCENARIOS[0]} step={0} onStep={() => {}} />);
    expect(document.querySelectorAll(".picture")).toHaveLength(1);
    expect(screen.queryByTestId("failure")).toBeNull();
  });
});

describe("ScenarioPage with a variant toggle (VIS-6)", () => {
  const toggle = (on: boolean, onToggle = () => {}) => ({ label: "Measure memory", on, onToggle });

  it("shows no toggle when the scenario has no variant", () => {
    renderWithApp(<ScenarioPage scenario={scenario} step={0} onStep={() => {}} />);
    expect(screen.queryByRole("checkbox", { name: "Measure memory" })).toBeNull();
  });

  it("shows the toggle off on the base and on on the variant, and a click asks to switch", () => {
    const onToggle = vi.fn();
    const { rerender } = renderWithApp(<ScenarioPage scenario={scenario} step={0} onStep={() => {}} variant={toggle(false, onToggle)} />);
    const box = screen.getByRole("checkbox", { name: "Measure memory" }) as HTMLInputElement;
    expect(box.checked).toBe(false);
    fireEvent.click(box);
    expect(onToggle).toHaveBeenCalledTimes(1);
    rerender(<ScenarioPage scenario={scenario} step={0} onStep={() => {}} variant={toggle(true, onToggle)} />);
    expect((screen.getByRole("checkbox", { name: "Measure memory" }) as HTMLInputElement).checked).toBe(true);
  });

  it("leaves the space bar to the focused toggle", () => {
    const onToggle = vi.fn();
    renderWithApp(<ScenarioPage scenario={scenario} step={0} onStep={() => {}} variant={toggle(false, onToggle)} />);
    act(() => void fireEvent.keyDown(screen.getByRole("checkbox", { name: "Measure memory" }), { key: " " }));
    expect(screen.getByRole("button", { name: "Play" })).toBeTruthy();
  });
});
