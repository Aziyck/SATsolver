# Plan: "How WizSAT runs" in plain language

- **Status:** done (2026-12-07). Every task is closed; PLP-13 (#282) was
  the last. It removed the two Measure memory variants instead of rewriting
  them (see Delivery task 3).
- **Written:** 2026-12-05
- **Related:** [process-visualiser.md](process-visualiser.md) (the page
  as built; this plan changes its MUST 5, "Narration"),
  [ADR 0012](../../adr/0012-the-process-visualiser-is-a-react-flow-page.md)
  (React Flow), [How it works](../../guide/how-it-works.md#jobs) (the facts the
  page shows), issue #267 (the lock box's text runs out of its box; separate,
  either can go first)
- **Issues:** #269

## Problem statement

The "How WizSAT runs" page (`/processes/`) shows how a request moves through
the browser, the server, the job processes and the solver children, step by
step. Someone new to the project cannot follow it. Of its 144 steps, 98 name
code in their text (`_start`, `JobManager.submit`, `run_in_threadpool`,
`max_parallel_jobs`). Words such as "event loop", "endpoint pool", "flag" or
"GIL" are used without being explained, and several boxes on the picture
carry code names ("JobManager", "benchmark-mirror", "live.ts (WebSocket)").
Most steps run to three or four sentences, although the header of
`scenarios.ts` asks for one or two. The page was built so that each step names
its function and file, and that habit carried code names into the text itself.
The result needed is a page that a developer new to the repository can read
from start to finish without opening the code, while a developer who wants the
code still finds it one click away, and the check that the named code exists
stays.

**Reader.** A developer new to the repository: knows what a process, a thread
and a lock are, does not know this code. The thesis examiners read the same
page.

## Requirements

### MUST

1. **Plain step text.** The text a reader sees (a step's *what*, its *why*
   text, a what-if scenario's explanation, the examiner questions and their
   answers) names no code. It may use the labels of boxes and lines as the
   picture draws them, and a short allowed list of common technical words
   (WebSocket, SQLite, PyPy, CPython, GIL, HTTP, and those added in review).
2. **A test for code names.** A test fails when that text contains a
   `snake_case` word, a word that starts with `_`, a `Name.member` pair, a file
   name (`.py`, `.ts`, `.tsx`), a joined capitalised word (`JobManager`), or a
   call with brackets (`cancel()`). The failure names the scenario, the step
   and the word.
3. **A length limit.** A test fails when one step's *what* is longer than
   50 words. The "one or two sentences" advice stays in the header of
   `scenarios.ts` as guidance; no test counts sentences.
4. **Plain labels.** A box or line whose label is a code name gets a plain
   label ("JobManager" becomes, for example, "Job list (one lock)";
   "benchmark-mirror" a name that says what the thread relays; "put()" and
   "run_in_threadpool" plain verbs). The code name moves into that box's
   explanation (MUST 5). The part and channel ids in `ids.ts` do not change.
5. **Box explanations.** Every box has one plain sentence that says what it
   is and why it is there, kept in one place: the box's entry in
   `catalogue.ts`. A test fails when a box has none.
   - In a scenario, the narration panel shows a "New in this step" card that
     lists each box with its sentence on the first step that lights it or
     makes it appear. A box that is only on the picture, not yet involved,
     is not listed there.
   - On the map and in a scenario, hovering a box shows its sentence.
6. **"In the code".** The step's code references (today's "Where") move into
   a section titled "In the code", collapsed by default at the bottom of the
   narration panel. Once opened or closed it stays so while the reader steps
   through and across scenarios. `tests/test_visualisation_refs.py` keeps
   checking every reference, unchanged.
7. **Facts are checked on the picture, not on wording.** The tests in
   `scenarios.test.ts` that look for words in a step's text
   (`benchmark-mirror`, `counter`, `0.1 s`, `0.2 s`, `case numbers`,
   `and so on`, `Skip`) check the same facts on the step's data instead
   (which line a message moves along, which box is lit, which code a step
   links, its clock label). A word check stays only where the fact is the
   wording itself and the word is plain.
8. **Every scenario is rewritten.** All 9 scenarios meet MUST 1 and 3.
   The two "Measure memory" variants are removed, not rewritten (amended
   2026-12-07, see Delivery task 3). A rewrite keeps
   each scenario's steps telling the same story: no fact a test checks is
   lost, and a step that does two things may become two steps.

### SHOULD

1. A step's text uses the same plain label for a box as the picture shows,
   so the reader can find it on the picture by its name.
2. A detail a developer needs but a newcomer does not (a setting's name, an
   exact timeout constant) is left out of the text when the linked guide
   section already says it, rather than squeezed into the step.

### MUST NOT

1. Change what the page shows happening: the order of events, the boxes and
   lines, the animation. This plan changes words and the narration panel only.
2. Remove the code references or weaken `tests/test_visualisation_refs.py`.
3. Rename a part or channel id (the scenarios, the tests and the saved map
   layout use them).

## Non-goals

- **A second text for experts** (a beginner/expert switch). Rejected below.
- **A reader with no programming background.** Explaining processes and
  threads from zero would double the page; the reader is a developer.
- **New scenarios or a changed animation.** The facts stay; only how they are
  told changes.
- **The layout fix of #267.** A separate issue; it touches the same panel
  area but not the text.

## Architecture and contracts

What changes, by file (all in `frontend/src/processes/`):

| File | Change |
|---|---|
| `catalogue.ts` | every part gets `explain: string`; code-name labels become plain |
| `ScenarioPage.tsx` | "New in this step" card; "Where" becomes the collapsed "In the code" |
| `nodes.tsx`, `MapPage.tsx` | a box shows its explanation on hover |
| `scenarios.ts` | the text of every step, why, explanation and question; header rule updated (code names only in `where`, 50 words) |
| `scenarios.test.ts` | the plain-text and length tests; word checks moved to data (MUST 7) |
| a new pure helper with its test | which boxes are new at a step (first lit or spawned), and the code-name check |

The part shape gains one field:

```ts
type Part = { /* as today */ explain: string };
```

The code-name test keeps, while the rewrite is under way, a list of the
scenario ids not yet rewritten; it skips those, and each rewrite task removes
its id. The last task leaves the list empty, and the list is then deleted.

## Main flow and failures

**Main flow.** A newcomer opens `/processes/`, picks "A solve on CPython"
and steps through. Each step's text says in plain words what happens; a box
that takes part for the first time is explained in the "New in this step"
card; the picture's labels match the words. A developer who wants the code
opens "In the code" once and it stays open. **Success point:** the reader
reaches the last step of a scenario without meeting a code name outside "In
the code", and every box that took part was explained.

**Failure paths.**

- **A rewrite drops a fact.** A step is shortened and the detail it carried
  was the point (for example, why the pool is sent case numbers and not
  formulas). The fact checks of MUST 7 fail when the data loses it; when only
  the wording carried it, the reviewer compares the old and new text of each
  step, and the scenario's guide link must still hold the fact. If the guide
  does not, the fact stays in the step.
- **The code-name test flags a plain word.** A word such as "Pre-check" or a
  product name trips a pattern. The fix is an entry in the allowed list, in
  the same pull request, with the reviewer's agreement; the pattern is not
  loosened.
- **A plain label drifts from the docs.** `how-it-works.md` and the code say
  "JobManager"; the picture says "Job list". The box's explanation names the
  code name, and "In the code" links it, so a developer can map one to the
  other.
- **A first step lights many boxes.** The "New in this step" card grows long
  on the first step of the full picture. The card lists only lit or spawned
  boxes (MUST 5); if it is still too long, the scenario's first step is split.
- **Code changes after the rewrite.** A renamed function still breaks
  `tests/test_visualisation_refs.py`; the plain text, which names no code, does
  not need a change. This is the coupling the plan removes from the text.

## Solutions and decision

**A. Plain text, code behind a collapsed section (chosen).** One text per
step, written for the newcomer; code references kept as they are, collapsed;
a box explanation per box in the catalogue. The tests guard the plainness and
the facts.

**B. Two texts per step and a switch (beginner / developer).** Each step
keeps today's technical text and gets a second, plain one; a switch in the
header picks which is shown. The developer loses nothing and the newcomer gets
a plain version.

**Decision: A.** The deciding reason: B doubles the text of 144 steps and
the two drift apart, since every later change to a scenario must be made
twice and nothing checks that they still agree. A has one text, which the
tests keep plain. **Downside of A:** a developer who liked the code names in
the flow of the text now opens "In the code" and reads the names apart from
the sentence; the box explanations and the plain labels must carry the
mapping from words to code.

### Considered and rejected

- **Drop the code references and their test.** Rejected by the owner: the
  test is cheap, it keeps the page from describing code that is gone, and the
  collapsed section keeps it out of the newcomer's way.
- **A test that counts sentences.** Unreliable ("0.1 s." and "e.g." end a
  sentence for a counter); a word limit is enough.
- **An always visible legend of every box.** The full picture has some 30
  boxes; a list that long is read by nobody. Explaining a box when it takes
  part is the moment the reader needs it.
- **An ADR.** The change is easy to reverse and recorded here; the finished
  visualiser plan stays as written.

## Delivery

1. **The page change:** MUST 2 to 7, with the code-name test skipping every
   scenario (the list of not yet rewritten ids holds all 11).
2. **Rewrite scenario 1, "A solve on CPython".** Done when it meets MUST 1
   and 3 and the owner has read it and accepted the tone. Every other rewrite
   is blocked by this task.
3. **Rewrite the other 10 scenarios,** one task each: sequential benchmark,
   Stop and the force stop, solve on PyPy, parallel benchmark with Skip, the
   full picture, the server dies, what if no pipe threads, what if no
   JobManager.lock, and the two Measure memory variants. The last one deletes
   the list of not yet rewritten ids.

   *Amended 2026-12-07 (#282):* the two Measure memory variants are removed
   instead of rewritten, with their "Measure memory" checkbox. A benchmark
   with Measure memory sends every run to a solver child, as PyPy does, so
   the full picture tells both: it becomes "Parallel benchmark with solver
   children". It keeps the variants' facts: the child on the job's own
   Python, the setting made before the pool starts, and the two memory
   readings with the reason for a child per run. The task for the sequential
   variant (#281) is closed as not planned. So the rewrites cover 9
   scenarios, not 11, and this task (#282), merged last, deletes the list
   of not yet rewritten ids.

## Risks and open questions

| Risk or question | Effect | Response | Blocks the decision |
|---|---|---|---|
| 1. The tone of the first rewrite does not suit the owner | ten rewrites in the wrong voice | task 2 ends with the owner's reading; the others wait on it | no |
| 2. 50 words is too short to keep every fact | a step must split into two, or a fact is lost | the limit is one constant; a step that does two things may become two steps; raise the limit after task 2 if the owner wants | no |
| 3. Plain labels make the picture disagree with `how-it-works.md` | a developer reading both is confused | each box's explanation names the code name; the guide may later adopt the plain labels | no |
| 4. A rewrite loses a fact only the wording carried | the page teaches less | reviewer compares old and new text per step; the guide link must hold the fact | no |
| 5. #267 and task 1 both change the narration panel area | merge conflict | whichever lands second rebases; the two touch different elements | no |
