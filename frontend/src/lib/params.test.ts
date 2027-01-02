import { describe, expect, it } from "vitest";
import numberListCases from "../../../tests/fixtures/number_list_cases.json";
import { field } from "../test/fields";
import { EDGES, MODE, P } from "../test/graphFields";
import { benchmarkFields, changedFields, changedOptions, compactGroups, defaultValues, displayValue, isDefaultValue, isShortField, isVisible, parseNumberList, visibleValues, withDefaults, withStoredValues } from "./params";

// The same cases run on the server in tests/test_number_list_agreement.py: both sides must agree.
type NumberListCase = { text: string; integer: boolean; values?: number[]; texts?: string[]; count?: number; error?: string };
// The words of each error kind in the form's message.
const KIND_WORDS: Record<string, RegExp> = {
  empty: /enter at least one value/,
  "ends before it starts": /ends before it starts/,
  "positive step": /needs a positive step/,
  "not a whole number": /is not a whole number|needs whole numbers/,
  "not a number": /is not a number|invalid range/,
  "too many values": /too many values \(limit 10000\)/,
};

describe("parseNumberList agrees with the server", () => {
  it.each(numberListCases.cases as NumberListCase[])("$text (integer: $integer)", ({ text, integer, values, texts, count, error }) => {
    const parsed = parseNumberList(text, integer);
    if (error) expect(parsed).toMatch(KIND_WORDS[error]);
    else if (texts) expect((parsed as (number | string)[]).map(String)).toEqual(texts);
    else if (count !== undefined) expect((parsed as (number | string)[]).length).toBe(count);
    else expect(parsed).toEqual(values);
  });
});

describe("field visibility", () => {
  it("follows show_if", () => {
    const values = defaultValues([MODE, P, EDGES]);
    expect(isVisible(P, values)).toBe(true);
    expect(isVisible(EDGES, values)).toBe(false);
    expect(visibleValues([MODE, P, EDGES], values)).toEqual({ mode: "gnp", p: 0.3 });
  });
});

describe("withStoredValues", () => {
  it("resets a shown field that the stored values lack, and keeps what is typed in a hidden one", () => {
    const current = { ...defaultValues([MODE, P, EDGES]), [P.name]: 0.9, [EDGES.name]: "1-2" };
    const stored = { [MODE.name]: MODE.default };
    expect(withStoredValues([MODE, P, EDGES], current, stored)).toEqual({ [MODE.name]: MODE.default, [P.name]: P.default, [EDGES.name]: "1-2" });
  });
});

describe("defaults and display", () => {
  const noise = field({ name: "noise", kind: "float", default: 0.567 });
  const cb = field({ name: "cb", kind: "float", default: null, placeholder: "automatic" });
  const restarts = field({ name: "restarts", kind: "bool", default: true });
  const strategy = field({
    name: "strategy",
    kind: "choice",
    default: "luby",
    choices: [
      { value: "luby", label: "Luby sequence", help: "" },
      { value: "fixed", label: "Fixed interval", help: "" },
    ],
  });
  const timeout = field({ name: "timeout", kind: "float", default: 30, unit: "s" });

  it("treats blanks alike and compares numbers by value", () => {
    expect(isDefaultValue(noise, 0.567)).toBe(true);
    expect(isDefaultValue(noise, "0.567")).toBe(true);
    expect(isDefaultValue(noise, 0.5)).toBe(false);
    expect(isDefaultValue(cb, "")).toBe(true);
    expect(isDefaultValue(cb, undefined)).toBe(true);
    expect(isDefaultValue(cb, 3)).toBe(false);
    expect(isDefaultValue(restarts, false)).toBe(false);
  });

  it("lists only the changed fields", () => {
    const changed = changedFields([noise, cb, restarts], { noise: 0.4, cb: null, restarts: true });
    expect(changed.map((item) => item.name)).toEqual(["noise"]);
  });

  it("keeps only non-default known options for browser storage, and fills defaults back", () => {
    const fields = [noise, cb, restarts, timeout];
    expect(changedOptions(fields, { noise: 0.567, cb: "", restarts: false, unknown: 9, timeout: undefined })).toEqual({ restarts: false });
    // Clearing a field with a non-blank default keeps "" so the input does not snap back; a canonical string matching the default drops.
    expect(changedOptions(fields, { timeout: "" })).toEqual({ timeout: "" });
    expect(changedOptions(fields, { timeout: "30" })).toEqual({});
    // Keep non-canonical numeric text such as "30." while the user is still typing.
    expect(changedOptions(fields, { timeout: "30." })).toEqual({ timeout: "30." });
    expect(withDefaults(fields, { restarts: false, timeout: undefined })).toEqual({ noise: 0.567, cb: null, restarts: false, timeout: 30 });
  });

  it("says values the way a person would", () => {
    expect(displayValue(cb, null)).toBe("automatic");
    expect(displayValue(restarts, false)).toBe("Off");
    expect(displayValue(strategy, "fixed")).toBe("Fixed interval");
    expect(displayValue(timeout, 30)).toBe("30 s");
    expect(displayValue(field({ name: "flips", kind: "int" }), 100000)).toBe("100,000");
    // A seed is shown as it is typed on the Solve page (#605).
    expect(displayValue(field({ name: "random_seed", kind: "seed" }), 1734528811)).toBe("1734528811");
    // A large seed comes as text (#649): as a number it would lose its last digits.
    expect(displayValue(field({ name: "random_seed", kind: "seed" }), "9007199254740993")).toBe("9007199254740993");
  });
});

describe("compact form rows", () => {
  const a = field({ name: "a", kind: "int" });
  const b = field({ name: "b", kind: "bool" });
  const choice = field({
    name: "choice",
    kind: "choice",
    choices: [
      { value: "x", label: "X", help: "" },
      { value: "y", label: "Y", help: "" },
    ],
  });
  const d = field({ name: "d", kind: "float" });
  const names = (groups: { name: string }[][]) => groups.map((group) => group.map((item) => item.name));

  it("groups consecutive short fields and leaves every other field alone", () => {
    expect(names(compactGroups([a, b, choice, d]))).toEqual([["a", "b"], ["choice"], ["d"]]);
    expect(names(compactGroups([a, choice, b, d]))).toEqual([["a"], ["choice"], ["b", "d"]]);
    expect(compactGroups([])).toEqual([]);
  });

  it("keeps a long field in a group of its own, also next to another long field", () => {
    const text = field({ name: "text", kind: "text" });
    expect(names(compactGroups([text, choice, a]))).toEqual([["text"], ["choice"], ["a"]]);
  });

  it("counts a switch as short and a number with choices as not short", () => {
    expect(isShortField(b)).toBe(true);
    expect(isShortField(a)).toBe(true);
    const withChoices = field({ name: "n", kind: "int", choices: [{ value: "1", label: "One", help: "" }] });
    expect(isShortField(withChoices)).toBe(false);
    expect(isShortField(choice)).toBe(false);
  });
});

it("benchmarkFields shows the benchmark's text for a blank, and keeps the field's own when it has none", () => {
  const seed = field({ name: "random_seed", kind: "seed", placeholder: "random", benchmark_placeholder: "from the benchmark seed" });
  const cb = field({ name: "cb", kind: "float", placeholder: "automatic" });
  expect(benchmarkFields([seed, cb]).map((item) => displayValue(item, null))).toEqual(["from the benchmark seed", "automatic"]);
  expect(displayValue(seed, null)).toBe("random");
});
