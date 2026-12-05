import { describe, expect, it } from "vitest";
import { formatSeconds } from "./format";

describe("formatSeconds", () => {
  it("formats durations", () => {
    expect(formatSeconds(0.0005)).toBe("500 µs");
    expect(formatSeconds(0.25)).toBe("250.0 ms");
    expect(formatSeconds(75)).toBe("1 min 15 s");
  });
});
