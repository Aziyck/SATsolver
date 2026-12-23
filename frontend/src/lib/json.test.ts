import { describe, expect, it } from "vitest";
import { parseJson } from "./json";

describe("parseJson", () => {
  it.each([
    ["9007199254740991", 9007199254740991],
    ["9007199254740992", "9007199254740992"],
    ["9007199254740993", "9007199254740993"],
    ["-9007199254740993", "-9007199254740993"],
    ["123456789012345678901234567890", "123456789012345678901234567890"],
  ])("reads the seed %s without losing a digit", (text, value) => {
    expect(parseJson(`{"seed": ${text}, "list": [1, ${text}]}`)).toEqual({ seed: value, list: [1, value] });
    expect(parseJson(`{"seed":${text}}`)).toEqual({ seed: value });
  });

  it("reads everything else as JSON.parse does", () => {
    const text = '{"elapsed": 0.12345678901234567, "big": 1e300, "n": 12345678901234567.5, "s": "a, 9007199254740993, \\"b", "x": [null, true, 7]}';
    expect(parseJson(text)).toEqual(JSON.parse(text));
    expect(parseJson(String.raw`{"a\\": 1, "s": "\\\", 9007199254740993, ", "t": "\\", "seed": 9007199254740993}`)).toEqual({
      "a\\": 1, s: '\\", 9007199254740993, ', t: "\\", seed: "9007199254740993",
    });
    expect(() => parseJson("{not json")).toThrow(SyntaxError);
  });
});
