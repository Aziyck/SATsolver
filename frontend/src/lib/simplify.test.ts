import { describe, expect, it } from "vitest";
import { SIMPLIFY, SWITCHES } from "../test/catalog";
import { field } from "../test/fields";
import { row } from "../test/rows";
import { simplifiedInstance } from "../api/wireSamples";
import { chosenIn, sentSwitches, simplifiedFacts, simplifiedRow, simplifyingShare, simplifyValueOf, simplifyValues, sizeRows, splitFields } from "./simplify";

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

  it("go into a request without a hidden one", () => {
    expect(sentSwitches(fieldsWithDefault(true), { probing: false })).toEqual({ simplify: true, probing: false });
    expect(sentSwitches(fieldsWithDefault(true), { simplify: false })).toEqual({ simplify: false });
  });
});

describe("what simplifying made of a formula", () => {
  const { simplified } = simplifiedInstance;

  it("is a table from the original size over each step to the size that is left", () => {
    expect(sizeRows(simplifiedInstance, simplified)).toEqual([
      { label: "Original", variables: 16, clauses: 80 },
      { label: "Removed by Basic", variables: 0, clauses: 0 },
      { label: "Removed by Probing", variables: 8, clauses: 60 },
      { label: "Simplified", variables: 8, clauses: 20 },
    ]);
  });

  it("has no size left after a contradiction, which the steps do not add up to", () => {
    expect(sizeRows(simplifiedInstance, { ...simplified, status: "UNSAT", variables: 0, clauses: 1 }).map((row) => row.label)).toEqual([
      "Original",
      "Removed by Basic",
      "Removed by Probing",
    ]);
  });

  it("is a few facts about the instance, and none without simplifying", () => {
    expect(simplifiedFacts(simplifiedInstance)).toEqual([
      { label: "Variables after simplifying", value: 8 },
      { label: "Clauses after simplifying", value: 20 },
    ]);
    expect(simplifiedFacts({ ...simplifiedInstance, simplified: { ...simplified, status: "UNSAT" } })).toEqual([
      { label: "After simplifying", value: "nothing left to solve (UNSAT)" },
    ]);
    expect(simplifiedFacts({ ...simplifiedInstance, simplified: null })).toEqual([]);
  });

  it("names its share of the run time only when the run simplified", () => {
    expect(simplifyingShare({ simplify_seconds: 1.4 })).toBe(", of which 1.40 s simplifying");
    // Too fast to measure is still a time.
    expect(simplifyingShare({ simplify_seconds: 0 })).toMatch(/simplifying$/);
    expect(simplifyingShare({ decisions: 3 })).toBe("");
  });
});

describe("simplifying in a benchmark", () => {
  it.each([
    ["no switch", {}, "off"],
    ["off, with a switch that is hidden then", { simplify: false, simplify_probing: true }, "off"],
    ["on, with the other switch at its default", { simplify: true }, "all"],
    ["on alone", { simplify: true, simplify_probing: false }, "basic"],
  ])("finds the value of an entry with %s", (_name, options, value) => {
    expect(simplifyValueOf(SIMPLIFY, SWITCHES, options)).toBe(value);
  });

  it("tells what the solver of a run got", () => {
    const sizes = { simplified_variables: 8, simplified_clauses: 20, simplify_seconds: 1 };
    expect(simplifiedRow(row({ stats: { ...sizes, elapsed: 0 } }))).toEqual({ variables: 8, clauses: 20, status: null });
    expect(simplifiedRow(row({ status: "UNSAT", stats: { ...sizes, simplified_variables: 0, simplified_clauses: 1 } }))).toEqual({ variables: 0, clauses: 1, status: "UNSAT" });
    // It ended while it was simplifying, or it did not simplify.
    expect(simplifiedRow(row({ status: "TIMEOUT", stats: { simplify_seconds: 1 } }))).toBeNull();
    expect(simplifiedRow(row({ stats: { elapsed: 1 } }))).toBeNull();
  });
});
