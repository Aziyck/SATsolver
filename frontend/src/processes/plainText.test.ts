import { describe, expect, it } from "vitest";
import type { Scenario, Step } from "./player";
import { ALLOWED_WORDS, MAX_WHAT_WORDS, codeNameProblems, countWords, findCodeNames, lengthProblems, readerTexts } from "./plainText";

describe("findCodeNames", () => {
  // One text for each kind of code name the plan lists (MUST 2).
  const kinds: [string, string, string][] = [
    ["a snake_case word", "It sets max_parallel_jobs first.", "max_parallel_jobs"],
    ["a snake_case constant", "It waits for CANCEL_GRACE_SECONDS.", "CANCEL_GRACE_SECONDS"],
    ["a word that starts with _", "Then _start runs.", "_start"],
    ["a Name.member pair", "It takes JobManager.lock.", "JobManager.lock"],
    ["a Name.member pair in lower case", "It calls os.exit.", "os.exit"],
    ["a .py file name", "See parallel.py for it.", "parallel.py"],
    ["a .ts file name", "live.ts opens the socket.", "live.ts"],
    ["a .tsx file name", "It draws ScenarioPage.tsx.", "ScenarioPage.tsx"],
    ["a short file name", "It runs a.py once.", "a.py"],
    ["a joined word with an acronym inside", "Linux reports VmHWM for it.", "VmHWM"],
    ["a joined word that starts with an acronym", "The server returns a JSONResponse.", "JSONResponse"],
    ["a joined word that ends with an acronym", "The page calls toJSON on it.", "toJSON"],
    ["a joined capitalised word", "The JobManager keeps a list.", "JobManager"],
    ["a joined word that starts in lower case", "The page calls useJob once.", "useJob"],
    ["a call with brackets", "The job calls put() once.", "put()"],
    ["a call with an argument", "It asks stop(token) often.", "stop(token)"],
  ];

  for (const [kind, text, word] of kinds) {
    it(`finds ${kind}`, () => {
      expect(findCodeNames(text)).toContain(word);
    });
  }

  it("lists each word once, in the order it first appears", () => {
    expect(findCodeNames("_start calls _apply, then _start again.")).toEqual(["_start", "_apply"]);
  });

  it("leaves plain text alone", () => {
    const plain = [
      "The server hands the check to a thread, so the event loop keeps serving others.",
      "Every 0.1 s the mirror reads the token, e.g. for Stop, i.e. every time.",
      "The Job list (one lock) holds the jobs; J1: queued, then J1: running.",
      "A run takes 0.25 s and the page shows step(s), process(es) and child(ren).",
      "The solvers report SAT and UNSAT; the jobs have IDs and use two CPUs.",
    ];
    for (const text of plain) expect(findCodeNames(text), text).toEqual([]);
  });

  it("allows the common technical words and their plurals, and only those", () => {
    expect(ALLOWED_WORDS).toEqual(["WebSocket", "SQLite", "PyPy", "CPython", "GIL", "HTTP", "MiB"]);
    expect(findCodeNames("The WebSocket and SQLite and PyPy and CPython and GIL and HTTP, 12 MiB.")).toEqual([]);
    expect(findCodeNames("Two WebSockets are open.")).toEqual([]);
    expect(findCodeNames("It uses WebSocketServer.")).toEqual(["WebSocketServer"]);
  });
});

describe("countWords", () => {
  it("counts words split by any white space", () => {
    expect(countWords("")).toBe(0);
    expect(countWords("  one  two\nthree\t")).toBe(3);
  });
});

/** A scenario with one step, for the checks below. */
function scenarioWith(what: string, extra: Partial<Step> = {}): Scenario {
  return {
    id: "fake",
    title: "Fake",
    parts: [],
    layout: {},
    start: [],
    steps: [{ what: "A plain first step.", where: [] }, { what, where: [], ...extra }],
    questions: [{ q: "A plain question?", a: "A plain answer." }],
  };
}

describe("readerTexts", () => {
  it("lists the what, the why, the clock label, the twin's explanation and every question and answer, each with a name", () => {
    const s = scenarioWith("Second.", { why: { text: "Because.", link: "docs/guide/x.md" }, clock: "1 s: check" });
    s.twin = { built: "a", without: "b", explanation: "It broke.", arrange: "side" };
    s.questions = [{ q: "Q1?", a: "A1." }, { q: "Q2?", a: "A2." }];
    expect(readerTexts(s)).toEqual([
      { label: "step 1 (what)", text: "A plain first step." },
      { label: "step 2 (what)", text: "Second." },
      { label: "step 2 (why)", text: "Because." },
      { label: "step 2 (clock)", text: "1 s: check" },
      { label: "explanation of the broken copy", text: "It broke." },
      { label: "question 1", text: "Q1?" },
      { label: "answer 1", text: "A1." },
      { label: "question 2", text: "Q2?" },
      { label: "answer 2", text: "A2." },
    ]);
  });
});

describe("codeNameProblems", () => {
  it("is empty for a plain scenario", () => {
    expect(codeNameProblems(scenarioWith("The page sends the request."))).toEqual([]);
  });

  it("names the scenario, the step and the word", () => {
    expect(codeNameProblems(scenarioWith("The server calls _start next."))).toEqual(['fake, step 2 (what): "_start"']);
  });

  it("looks in the why text, the clock label, the twin's explanation and the questions too", () => {
    const s = scenarioWith("Plain.", { why: { text: "Because of JobManager.lock.", link: "docs/guide/x.md" }, clock: "3 s: CANCEL_GRACE_SECONDS" });
    s.twin = { built: "a", without: "b", explanation: "The reader_thread died.", arrange: "side" };
    s.questions = [{ q: "Why run_in_threadpool?", a: "No idea." }, { q: "Fine?", a: "See live.ts." }];
    expect(codeNameProblems(s)).toEqual([
      'fake, step 2 (why): "JobManager.lock"',
      'fake, step 2 (clock): "CANCEL_GRACE_SECONDS"',
      'fake, explanation of the broken copy: "reader_thread"',
      'fake, question 1: "run_in_threadpool"',
      'fake, answer 2: "live.ts"',
    ]);
  });

  it("does not read the code references of a step", () => {
    expect(codeNameProblems(scenarioWith("Plain.", { where: ["sat_web/manager.py:JobManager._start"] }))).toEqual([]);
  });
});

describe("lengthProblems", () => {
  const words = (n: number) => Array.from({ length: n }, (_, i) => `w${i}`.replace(/\d/g, "x")).join(" ");

  it("sets the limit at 50 words", () => {
    expect(MAX_WHAT_WORDS).toBe(50);
  });

  it("accepts a what of 50 words and fails a what of 51", () => {
    expect(lengthProblems(scenarioWith(words(50)))).toEqual([]);
    expect(lengthProblems(scenarioWith(words(51)))).toEqual(["fake, step 2: 51 words, the limit is 50"]);
  });

  it("does not count the why text", () => {
    expect(lengthProblems(scenarioWith("Short.", { why: { text: words(80), link: "docs/guide/x.md" } }))).toEqual([]);
  });
});
