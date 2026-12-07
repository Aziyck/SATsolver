// The checks that keep the text of "How WizSAT runs" plain and short (plan
// docs/plans/done/processes-page-plain-language.md, MUST 1 to 3). Pure code: the
// tests in scenarios.test.ts apply it to every scenario; nothing here is shown.

import type { Scenario } from "./player";

/** The most words in one step's "what". One constant, so the owner can change the limit in one place. */
export const MAX_WHAT_WORDS = 50;

/**
 * Technical words that look like code to the patterns below but are plain to a developer. A word
 * joins this list in the pull request that needs it, with the reviewer's agreement; the patterns
 * are not loosened.
 */
export const ALLOWED_WORDS: readonly string[] = ["WebSocket", "SQLite", "PyPy", "CPython", "GIL", "HTTP", "MiB"];

// One pattern for each kind of code name. A name needs two letters on each side of a dot, so "e.g."
// and "0.1 s" pass; a file name needs only one. A call with brackets skips a plural: "step(s)",
// "process(es)", "child(ren)".
const CODE_NAME_PATTERNS: RegExp[] = [
  /\b[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+\b/g, // snake_case, also CAPITAL_CASE
  /(?<!\w)_\w+/g, // starts with an underscore
  /\b[A-Za-z_]\w+\.[A-Za-z_]\w+\b/g, // Name.member
  /\b\w+\.(?:py|tsx?)\b/g, // a file name, also a short one (a.py)
  /\b[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]+)+\b/g, // JobManager
  /\b[a-z]+(?:[A-Z][a-z0-9]+)+\b/g, // useJob
  /\b(?=\w*[a-z])(?=\w*[A-Z]\w*[A-Z])[A-Za-z][A-Za-z0-9]*\b/g, // a joined word with an acronym: VmHWM, JSONResponse, toJSON
  /\b[A-Za-z_]\w*\((?!(?:s|es|ren)\))[^)\n]*\)/g, // cancel(), stop(token)
];

/** An allowed word, also in the plural ("WebSockets"), and the plural of an acronym ("CPUs"). */
const isAllowed = (word: string) => ALLOWED_WORDS.includes(word) || (word.endsWith("s") && ALLOWED_WORDS.includes(word.slice(0, -1))) || /^[A-Z]{2,}s$/.test(word);

/** The code names in a text, each once, in the order they first appear. A name inside a longer one is not listed. */
export function findCodeNames(text: string): string[] {
  const found: { start: number; end: number; word: string }[] = [];
  for (const pattern of CODE_NAME_PATTERNS) {
    for (const m of text.matchAll(pattern)) {
      if (!isAllowed(m[0])) found.push({ start: m.index, end: m.index + m[0].length, word: m[0] });
    }
  }
  // Longest first at one position, so a name inside another ("JobManager" in "JobManager.lock") is dropped.
  found.sort((a, b) => a.start - b.start || b.end - a.end);
  const outermost: typeof found = [];
  for (const f of found) {
    const last = outermost[outermost.length - 1];
    if (!last || f.start >= last.end) outermost.push(f);
  }
  return [...new Set(outermost.map((f) => f.word))];
}

export function countWords(text: string): number {
  const trimmed = text.trim();
  return trimmed === "" ? 0 : trimmed.split(/\s+/).length;
}

/**
 * The text a reader sees outside "In the code": each piece with the name a failure message gives it.
 * The clock label is narration shown on the picture, so it is read too.
 */
export function readerTexts(s: Scenario): { label: string; text: string }[] {
  const texts: { label: string; text: string }[] = [];
  for (const [i, step] of s.steps.entries()) {
    texts.push({ label: `step ${i + 1} (what)`, text: step.what });
    if (step.why) texts.push({ label: `step ${i + 1} (why)`, text: step.why.text });
    if (step.clock) texts.push({ label: `step ${i + 1} (clock)`, text: step.clock });
  }
  if (s.twin) texts.push({ label: "explanation of the broken copy", text: s.twin.explanation });
  for (const [i, x] of s.questions.entries()) {
    texts.push({ label: `question ${i + 1}`, text: x.q }, { label: `answer ${i + 1}`, text: x.a });
  }
  return texts;
}

/** One line per code name in a scenario's reader text: scenario, place, word. Empty when the text is plain. */
export function codeNameProblems(s: Scenario): string[] {
  return readerTexts(s).flatMap(({ label, text }) => findCodeNames(text).map((word) => `${s.id}, ${label}: "${word}"`));
}

/** One line per step whose "what" is longer than the limit. */
export function lengthProblems(s: Scenario): string[] {
  return s.steps.flatMap((step, i) => {
    const words = countWords(step.what);
    return words > MAX_WHAT_WORDS ? [`${s.id}, step ${i + 1}: ${words} words, the limit is ${MAX_WHAT_WORDS}`] : [];
  });
}
