import { describe, expect, it } from "vitest";
import { CHANNELS, PARTS, processOf } from "./catalogue";

const threadsOf = (process: string) => PARTS.filter((p) => p.type === "thread" && p.parent === process);
const channel = (from: string, to: string) => CHANNELS.find((c) => c.from[0] === from && c.to[0] === to);

describe("the catalogue of the process map", () => {
  it("has no two parts or channels with the same id, and no channel named like a part", () => {
    const ids = [...PARTS.map((part) => part.id), ...CHANNELS.map((c) => c.id)];
    expect(new Set(ids).size).toBe(ids.length);
  });

  it("puts every thread inside a process that exists", () => {
    for (const part of PARTS.filter((p) => p.type === "thread" || p.type === "lock")) {
      expect(PARTS.find((p) => p.id === part.parent && p.type === "process"), `${part.id} -> ${part.parent}`).toBeDefined();
    }
  });

  it("ends every channel on a side of a part that exists", () => {
    for (const c of CHANNELS) {
      for (const [partId, side] of [c.from, c.to]) {
        expect(PARTS.find((p) => p.id === partId), `${c.id}: part "${partId}"`).toBeDefined();
        expect(["l", "r"], `${c.id}: side "${side}"`).toContain(side);
      }
    }
  });

  it("gives every process but the browser exactly one main thread, and its other threads a tag", () => {
    for (const card of PARTS.filter((p) => p.type === "process" && p.kind !== "browser")) {
      const threads = threadsOf(card.id);
      expect(threads.filter((t) => t.type === "thread" && t.role === "main").length, card.id).toBe(1);
      for (const t of threads) if (t.type === "thread") expect(t.tag, t.id).toBeTruthy();
    }
  });

  it("gives the database edges only from threads of the server (jobs never touch it)", () => {
    const touching = CHANNELS.filter((c) => c.from[0] === "db" || c.to[0] === "db");
    expect(touching.length).toBeGreaterThan(0);
    for (const c of touching) {
      const other = c.from[0] === "db" ? c.to[0] : c.from[0];
      expect(processOf(other), c.id).toBe("server");
    }
  });

  it("sends stdout lines through the lines queue and stderr only into a tail buffer (run_in_child)", () => {
    for (const p of ["job", "w1", "w2"]) {
      expect(channel(`${p}-reader-out`, `${p}-main`)?.id, p).toMatch(/^lines-/);
      expect(channel(`${p}-reader-err`, `${p}-main`)?.id, p).toMatch(/^stderr-tail-/);
      // Both stay inside the parent process.
      expect(channel(`${p}-reader-out`, `${p}-main`)?.kind, p).toBe("buffer");
    }
  });

  it("passes Stop and Skip to every pool worker through benchmark-mirror (run_parallel)", () => {
    for (const n of ["1", "2"]) {
      const kinds = CHANNELS.filter((c) => c.from[0] === "job-mirror" && c.to[0] === `w${n}-main`).map((c) => c.kind);
      expect(kinds.sort(), n).toEqual(["counter", "flag"]);
    }
  });

  it("shows the threads of plan MUST 2", () => {
    const labels = PARTS.filter((p) => p.type === "thread").map((p) => p.label);
    for (const wanted of [
      "event loop",
      "endpoint thread pool",
      "job-N (reader thread)",
      "Stop timer",
      "parent-watchdog",
      "event queue feeder",
      "benchmark-mirror",
      "inside ProcessPoolExecutor",
      "stdin-lifeline",
    ]) {
      expect(labels, wanted).toContain(wanted);
    }
    expect(PARTS.find((p) => p.id === "db")).toBeDefined();
    expect(PARTS.find((p) => p.id === "lock")).toBeDefined();
  });
});
