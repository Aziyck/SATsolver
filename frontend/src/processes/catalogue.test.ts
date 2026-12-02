import { describe, expect, it } from "vitest";
import { CHANNELS, PARTS, handlesOf, processOf } from "./catalogue";

describe("the catalogue of the process map", () => {
  it("has no two parts with the same id", () => {
    const ids = PARTS.map((part) => part.id);
    expect(new Set(ids).size).toBe(ids.length);
    const channelIds = CHANNELS.map((channel) => channel.id);
    expect(new Set(channelIds).size).toBe(channelIds.length);
  });

  it("puts every thread inside a process that exists", () => {
    for (const part of PARTS.filter((p) => p.type === "thread" || p.type === "lock")) {
      expect(PARTS.find((p) => p.id === part.parent && p.type === "process"), `${part.id} -> ${part.parent}`).toBeDefined();
    }
  });

  it("ends every channel on a part and a connection point that exist", () => {
    for (const channel of CHANNELS) {
      for (const [partId, handle] of [channel.from, channel.to]) {
        const part = PARTS.find((p) => p.id === partId);
        expect(part, `${channel.id}: part "${partId}"`).toBeDefined();
        expect(handlesOf(part!), `${channel.id}: "${handle}" on "${partId}"`).toContain(handle);
      }
    }
  });

  it("gives the database edges only from threads of the server (jobs never touch it)", () => {
    const touching = CHANNELS.filter((channel) => channel.from[0] === "db" || channel.to[0] === "db");
    expect(touching.length).toBeGreaterThan(0);
    for (const channel of touching) {
      const other = channel.from[0] === "db" ? channel.to[0] : channel.from[0];
      expect(processOf(other), `${channel.id}`).toBe("server");
    }
  });

  it("shows the threads of plan MUST 2", () => {
    const labels = PARTS.filter((p) => p.type === "thread").map((p) => p.label);
    for (const wanted of [
      "event loop (main thread)",
      "endpoint thread pool",
      "job-N (reader thread)",
      "Stop timer",
      "parent-watchdog",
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
