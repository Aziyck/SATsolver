import { describe, expect, it } from "vitest";
import { field } from "../test/fields";
import { chosenIn, simplifyValues, splitFields } from "./simplify";

const fieldsWithDefault = (on: boolean) => [
  field({ name: "simplify", kind: "bool", default: on, group: "simplify" }),
  field({ name: "probing", kind: "bool", default: true, group: "simplify", show_if: { simplify: [true] } }),
  field({ name: "noise", kind: "int", default: 5 }),
];

describe("the switches that simplify the formula", () => {
  it("are apart from the solver's own options", () => {
    const { simplify, own } = splitFields(fieldsWithDefault(false));
    expect([simplify, own].map((list) => list.map((item) => item.name))).toEqual([["simplify", "probing"], ["noise"]]);
  });

  it("show the solver's defaults, and the user's choice over them", () => {
    expect(simplifyValues(fieldsWithDefault(true), undefined)).toEqual({ simplify: true, probing: true });
    expect(simplifyValues(fieldsWithDefault(true), { simplify: false })).toEqual({ simplify: false, probing: true });
  });

  it("take from a job only what differs from the default of its solver", () => {
    expect(chosenIn(fieldsWithDefault(false), { simplify: true, probing: false, noise: 9 })).toEqual({ simplify: true, probing: false });
    expect(chosenIn(fieldsWithDefault(true), { simplify: true, probing: true })).toEqual({});
    // A job made before the switches existed, and a switch that the job did not use.
    expect(chosenIn(fieldsWithDefault(false), { noise: 9 })).toEqual({});
    expect(chosenIn(fieldsWithDefault(false), { simplify: false, probing: false })).toEqual({});
  });
});
