import { describe, expect, it } from "vitest";
import { formatBytes, formatSeconds } from "./format";

describe("formatSeconds", () => {
  it("formats durations", () => {
    expect(formatSeconds(0.0005)).toBe("500 µs");
    expect(formatSeconds(0.25)).toBe("250.0 ms");
    expect(formatSeconds(75)).toBe("1 min 15 s");
  });
});

describe("formatBytes", () => {
  it("formats sizes in powers of 1024", () => {
    expect(formatBytes(0)).toBe("0 B");
    expect(formatBytes(900)).toBe("900 B");
    expect(formatBytes(1536)).toBe("1.5 KB");
    expect(formatBytes(175289)).toBe("171 KB");
    expect(formatBytes(5 * 1024 * 1024)).toBe("5.0 MB");
    expect(formatBytes(3 * 1024 ** 3)).toBe("3.0 GB");
  });
});
