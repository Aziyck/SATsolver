import { act, fireEvent, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderWithApp } from "../test/render";
import { layoutParts } from "./catalogue";
import { newParts } from "./player";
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
      "waiting: job event reader",
    ]);
  });

  it("draws a scenario that is not a twin once", () => {
    renderWithApp(<ScenarioPage scenario={SCENARIOS[0]} step={0} onStep={() => {}} />);
    expect(document.querySelectorAll(".picture")).toHaveLength(1);
    expect(screen.queryByTestId("failure")).toBeNull();
  });
});

describe("ScenarioPage narration (processes-page-plain-language MUST 5, 6)", () => {
  beforeEach(() => window.localStorage.clear());
  const parts = layoutParts();
  const partOf = (id: string) => parts.find((p) => p.id === id)!;

  it("lists the boxes new in a step with their sentence, and no card when none is new", () => {
    const step = scenario.steps.findIndex((_, i) => newParts(scenario, i).length > 0);
    const { rerender } = renderWithApp(<ScenarioPage scenario={scenario} step={step} onStep={() => {}} />);
    const card = screen.getByRole("region", { name: "New in this step" });
    for (const id of newParts(scenario, step)) {
      expect(card.textContent).toContain(partOf(id).label);
      expect(card.textContent).toContain(partOf(id).explain);
    }
    const quiet = scenario.steps.findIndex((_, i) => newParts(scenario, i).length === 0);
    rerender(<ScenarioPage scenario={scenario} step={quiet} onStep={() => {}} />);
    expect(screen.queryByRole("region", { name: "New in this step" })).toBeNull();
  });

  it("keeps the code collapsed at first, and open once opened, on the next step and in the next scenario", () => {
    const codeLinks = () => document.querySelectorAll(".where a").length;
    const { rerender, unmount } = renderWithApp(<ScenarioPage scenario={scenario} step={0} onStep={() => {}} />);
    const toggle = screen.getByRole("button", { name: "In the code" });
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    expect(codeLinks()).toBe(0);
    fireEvent.click(toggle);
    expect(codeLinks()).toBe(scenario.steps[0].where.length);
    rerender(<ScenarioPage scenario={scenario} step={1} onStep={() => {}} />);
    expect(screen.getByRole("button", { name: "In the code" }).getAttribute("aria-expanded")).toBe("true");
    expect(codeLinks()).toBe(scenario.steps[1].where.length);
    // The app mounts a new page for another scenario (App keys it by scenario).
    unmount();
    const other = SCENARIOS[1];
    renderWithApp(<ScenarioPage scenario={other} step={0} onStep={() => {}} />);
    expect(screen.getByRole("button", { name: "In the code" }).getAttribute("aria-expanded")).toBe("true");
    expect(codeLinks()).toBe(other.steps[0].where.length);
    // Closed, it stays closed the same way.
    fireEvent.click(screen.getByRole("button", { name: "In the code" }));
    expect(codeLinks()).toBe(0);
  });

  it("puts the code section at the bottom of the narration panel", () => {
    renderWithApp(<ScenarioPage scenario={scenario} step={scenario.steps.length - 1} onStep={() => {}} />);
    const cards = [...screen.getByRole("complementary", { name: "Narration" }).querySelectorAll("section")];
    expect(cards.at(-1)?.querySelector("button")?.textContent).toBe("In the code");
  });

  it("shows a box's sentence when the pointer rests on it", () => {
    renderWithApp(<ScenarioPage scenario={scenario} step={0} onStep={() => {}} />);
    for (const id of ["server", "event-loop", "db"]) {
      const box = document.querySelector(`.react-flow__node[data-id="${id}"] > div`)!;
      expect(box.getAttribute("title"), id).toBe(partOf(id).explain);
    }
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
