import { describe, expect, it } from "vitest";
import { CHANNELS, layoutParts } from "./catalogue";
import { CHANNEL_IDS, PART_IDS } from "./ids";

describe("the typed ids", () => {
  it("are exactly the catalogue's parts", () => {
    expect([...PART_IDS].sort()).toEqual(layoutParts().map((p) => p.id).sort());
  });

  it("are exactly the catalogue's channels", () => {
    expect([...CHANNEL_IDS].sort()).toEqual(CHANNELS.map((c) => c.id).sort());
  });
});
