import { SCENARIOS } from "../src/processes/scenarios";
import { expect, test } from "./fixtures";

// The page "How WizSAT runs" (frontend/processes/, built into frontend/dist/processes/)
// served by the real server at /processes/. The scenarios come from the same file the
// page is built from, so a new scenario is played here without touching this test.
const PAGE = "/processes/";

test.use({ viewport: { width: 1366, height: 768 } });

test("the map shows the database and the threads", async ({ page }) => {
  await page.goto(`${PAGE}#/map`);
  await expect(page.locator('.react-flow__node[data-id="db"]')).toBeVisible();
  await expect(page.locator('.react-flow__node[data-id="event-loop"]')).toContainText("event loop");
  await expect(page.getByLabel("Helper threads")).toBeChecked();
});

for (const scenario of SCENARIOS) {
  test(`plays "${scenario.id}" to its last step`, async ({ page }) => {
    test.setTimeout(90_000);
    const total = scenario.steps.length;
    await page.goto(`${PAGE}#/${scenario.id}/1`);
    await expect(page.getByTestId("step-label")).toHaveText(`Step 1 of ${total}`);

    await page.getByLabel("Speed").selectOption("8");
    await page.getByRole("button", { name: "Play" }).click();
    await expect(page.getByTestId("step-label")).toHaveText(`Step ${total} of ${total}`, { timeout: 60_000 });

    await expect(page.getByRole("alert")).toHaveCount(0);
    await expect(page.getByTestId("what")).toHaveText(scenario.steps[total - 1].what);
    // The examiner questions appear at the end, and playing stopped by itself.
    await expect(page.getByTestId("questions").locator("details")).toHaveCount(scenario.questions.length);
    await expect(page.getByRole("button", { name: "Play" })).toBeVisible();
  });
}

test("an address opens a scenario at a step, and the address follows the step", async ({ page }) => {
  const scenario = SCENARIOS[0];
  const total = scenario.steps.length;
  await page.goto(`${PAGE}#/${scenario.id}/4`);
  await expect(page.getByTestId("step-label")).toHaveText(`Step 4 of ${total}`);
  await expect(page.getByTestId("what")).toHaveText(scenario.steps[3].what);
  await expect(page.getByRole("status")).toHaveCount(0);

  await page.keyboard.press("ArrowRight");
  await expect(page.getByTestId("step-label")).toHaveText(`Step 5 of ${total}`);
  await expect(page).toHaveURL(new RegExp(`#/${scenario.id}/5$`));
  await page.keyboard.press("ArrowLeft");
  await page.keyboard.press("ArrowLeft");
  await expect(page).toHaveURL(new RegExp(`#/${scenario.id}/3$`));
  await page.getByRole("button", { name: "Restart" }).click();
  await expect(page).toHaveURL(new RegExp(`#/${scenario.id}/1$`));
});

test("an unknown scenario opens the map and a step past the end opens step 1, each with one line", async ({ page }) => {
  const first = SCENARIOS[0];
  await page.goto(`${PAGE}#/nowhere/3`);
  await expect(page.getByRole("status")).toContainText("not found");
  await expect(page.locator('.react-flow__node[data-id="db"]')).toBeVisible();
  await expect(page).toHaveURL(/#\/map$/);

  await page.goto(`${PAGE}#/${first.id}/999`);
  await expect(page.getByTestId("step-label")).toHaveText(`Step 1 of ${first.steps.length}`);
  await expect(page.getByRole("status")).toContainText("does not exist");
});

test("the space bar plays and pauses, and the forward and back buttons step", async ({ page }) => {
  const scenario = SCENARIOS[0];
  await page.goto(`${PAGE}#/${scenario.id}/1`);
  await page.getByLabel("Speed").selectOption("8");
  await page.locator(".canvas").first().click({ position: { x: 5, y: 5 } });
  await page.keyboard.press("Space");
  await expect(page.getByRole("button", { name: "Pause" })).toBeVisible();
  await expect(page.getByTestId("step-label")).not.toHaveText(`Step 1 of ${scenario.steps.length}`);
  await page.keyboard.press("Space");
  await expect(page.getByRole("button", { name: "Play" })).toBeVisible();
  // Playback also stops by itself at the last step and shows Play: fail here if the
  // space bar did not pause, not later at a disabled Forward button.
  await expect(page.getByTestId("step-label")).not.toHaveText(`Step ${scenario.steps.length} of ${scenario.steps.length}`);
  const shown = await page.getByTestId("step-label").textContent();
  await page.waitForTimeout(900);
  await expect(page.getByTestId("step-label")).toHaveText(shown!);

  await page.getByRole("button", { name: /Forward/ }).click();
  await page.getByRole("button", { name: /Back/ }).click();
  await expect(page.getByTestId("step-label")).toHaveText(shown!);
});

test("a design decision has a why that opens from its marker; an easy step has none", async ({ page }) => {
  const scenario = SCENARIOS[0];
  const decision = scenario.steps.findIndex((step) => step.why);
  const easy = scenario.steps.findIndex((step) => !step.why);

  await page.goto(`${PAGE}#/${scenario.id}/${easy + 1}`);
  await expect(page.getByRole("button", { name: "Why this way?" })).toHaveCount(0);

  await page.goto(`${PAGE}#/${scenario.id}/${decision + 1}`);
  const marker = page.getByRole("button", { name: "Why this way?" });
  await expect(marker).toHaveAttribute("aria-expanded", "false");
  await marker.click();
  await expect(page.getByTestId("why")).toContainText(scenario.steps[decision].why!.text);
  await expect(page.getByTestId("why").locator("a")).toHaveAttribute("href", /^https:\/\/github\.com\/.+\/docs\/.+\.md/);
});

test("a scenario draws only its own parts", async ({ page }) => {
  const scenario = SCENARIOS[0];
  await page.goto(`${PAGE}#/${scenario.id}/1`);
  const drawn = await page.locator(".react-flow__node").evaluateAll((nodes) => nodes.map((n) => n.getAttribute("data-id")));
  expect(drawn.sort()).toEqual([...scenario.parts].sort());
});

// Scenarios 8 and 9 draw their process twice: as built, and without something (MUST 4).
for (const scenario of SCENARIOS.filter((s) => s.twin)) {
  test(`"${scenario.id}" draws its process twice and ends with a red failure on the broken copy`, async ({ page }) => {
    const total = scenario.steps.length;
    const ids = (copy: string) => page.locator(`.picture[data-copy="${copy}"] .react-flow__node`).evaluateAll((nodes) => nodes.map((n) => n.getAttribute("data-id")!).sort());
    await page.goto(`${PAGE}#/${scenario.id}/1`);
    expect(await ids("built")).toEqual([...scenario.parts].sort());
    expect(await ids("without")).toEqual([...(scenario.twin!.withoutParts ?? scenario.parts)].sort());
    await expect(page.getByTestId("failure")).toHaveCount(0);

    await page.goto(`${PAGE}#/${scenario.id}/${total}`);
    const failure = page.getByTestId("failure");
    await expect(failure).toContainText(scenario.twin!.explanation);
    // The red badge is on the broken copy only.
    await expect(page.locator('.picture[data-copy="without"] .badge-fail')).toHaveCount(1);
    await expect(page.locator('.picture[data-copy="built"] .badge-fail')).toHaveCount(0);
    await expect(page.locator('.picture[data-copy="without"] .badge-fail')).toBeVisible();
    // The two pictures, the explanation and the narration all fit the 1366x768 page.
    const box = await failure.boundingBox();
    expect(box!.y + box!.height).toBeLessThanOrEqual(768);
  });
}

// #267: text must stay inside its box. A row's note, a disk's lines and a card's title are measured in
// every step of every scenario, in both pictures of a what-if. A badge sits on the box's top edge on
// purpose, so it is checked sideways only. Light and dark colours do not change a box's size.
test("no text leaves its box in any step of any scenario", async ({ page }) => {
  test.setTimeout(240_000);
  await page.goto(PAGE);
  const outside: string[] = [];
  for (const scenario of SCENARIOS) {
    for (let step = 1; step <= scenario.steps.length; step++) {
      await page.evaluate((hash) => (location.hash = hash), `#/${scenario.id}/${step}`);
      await expect(page.getByTestId("step-label")).toHaveText(`Step ${step} of ${scenario.steps.length}`);
      await page.evaluate(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))));
      const found = await page.evaluate(() => {
        const tolerance = 1;
        const result: string[] = [];
        for (const box of document.querySelectorAll<HTMLElement>(".thread, .disk, .process-head")) {
          const outer = box.getBoundingClientRect();
          const name = `${box.closest(".picture")?.getAttribute("data-copy")}/${box.closest(".react-flow__node")?.getAttribute("data-id")}`;
          for (const part of box.querySelectorAll<HTMLElement>("*")) {
            if (part.closest(".react-flow__handle") || part.closest("svg")) continue;
            // The element's own box does not grow when its text runs out of it: measure the text too.
            const text = document.createRange();
            text.selectNodeContents(part);
            const own = part.getBoundingClientRect();
            const run = text.getBoundingClientRect();
            const inner = run.width ? { left: Math.min(own.left, run.left), right: Math.max(own.right, run.right), top: Math.min(own.top, run.top), bottom: Math.max(own.bottom, run.bottom), width: own.width, height: own.height } : own;
            if (!own.width && !own.height && !run.width) continue;
            const badge = part.closest(".badge") !== null;
            const sideways = inner.left < outer.left - tolerance || inner.right > outer.right + tolerance;
            const upright = !badge && (inner.top < outer.top - tolerance || inner.bottom > outer.bottom + tolerance);
            if (sideways || upright) result.push(`${name}: "${(part.textContent ?? "").trim().slice(0, 60)}"`);
          }
        }
        return result;
      });
      for (const item of new Set(found)) outside.push(`${scenario.id} step ${step}: ${item}`);
    }
  }
  expect(outside).toEqual([]);
});

// #287: chips must stay clear of each other and of a box's text. A chip is a channel label or a
// travelling message (measured where it rests at the end of its trip). Two labels may not overlap,
// and no chip may cover the text or a badge of a row, a disk or a card. A chip may touch a box's
// border: that is not text. Light and dark colours do not change a chip's size.
test("no chip covers another chip or a box's text in any step of any scenario", async ({ page }) => {
  test.setTimeout(240_000);
  await page.goto(PAGE);
  const covered: string[] = [];
  for (const scenario of SCENARIOS) {
    for (let step = 1; step <= scenario.steps.length; step++) {
      await page.evaluate((hash) => (location.hash = hash), `#/${scenario.id}/${step}`);
      await expect(page.getByTestId("step-label")).toHaveText(`Step ${step} of ${scenario.steps.length}`);
      await page.evaluate(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))));
      const found = await page.evaluate(() => {
        const tolerance = 1;
        // Skip the trip: freeze each picture where its messages end up.
        for (const svg of document.querySelectorAll<SVGSVGElement>("svg")) {
          svg.pauseAnimations();
          svg.setCurrentTime(svg.getCurrentTime() + 5);
        }
        const meets = (a: DOMRect, b: DOMRect) => a.left < b.right - tolerance && b.left < a.right - tolerance && a.top < b.bottom - tolerance && b.top < a.bottom - tolerance;
        const result: string[] = [];
        for (const picture of document.querySelectorAll<HTMLElement>(".picture")) {
          const copy = picture.getAttribute("data-copy");
          const labels = [...picture.querySelectorAll<HTMLElement>(".channel-label")].filter((el) => el.getBoundingClientRect().width > 0);
          const chips = [
            ...labels.map((el) => ({ el, name: `label "${el.textContent}"` })),
            ...[...picture.querySelectorAll<SVGGElement>(".message")].map((el) => ({ el, name: `message "${el.textContent}"` })),
          ];
          for (let i = 0; i < labels.length; i++) {
            for (let j = i + 1; j < labels.length; j++) {
              if (meets(labels[i].getBoundingClientRect(), labels[j].getBoundingClientRect())) result.push(`${copy}: label "${labels[i].textContent}" and label "${labels[j].textContent}"`);
            }
          }
          for (const box of picture.querySelectorAll<HTMLElement>(".thread, .disk, .process-head")) {
            const where = box.closest(".react-flow__node")?.getAttribute("data-id");
            const texts: { text: string; rect: DOMRect }[] = [];
            const walk = document.createTreeWalker(box, NodeFilter.SHOW_TEXT);
            for (let node = walk.nextNode(); node; node = walk.nextNode()) {
              const range = document.createRange();
              range.selectNodeContents(node);
              if (node.textContent?.trim() && range.getBoundingClientRect().width) texts.push({ text: node.textContent.trim(), rect: range.getBoundingClientRect() });
            }
            for (const badge of box.querySelectorAll<HTMLElement>(".badge")) texts.push({ text: `badge ${badge.textContent}`, rect: badge.getBoundingClientRect() });
            for (const chip of chips) {
              const rect = chip.el.getBoundingClientRect();
              for (const t of texts) if (meets(rect, t.rect)) result.push(`${copy}: ${chip.name} covers "${t.text.slice(0, 40)}" of ${where}`);
            }
          }
        }
        return result;
      });
      for (const item of new Set(found)) covered.push(`${scenario.id} step ${step}: ${item}`);
    }
  }
  expect(covered).toEqual([]);
});

test("below 1366x768 the page says it is best viewed full screen and keeps its layout", async ({ page }) => {
  await page.goto(`${PAGE}#/${SCENARIOS[0].id}/1`);
  await expect(page.locator(".small-note")).toBeHidden();
  await page.setViewportSize({ width: 1280, height: 720 });
  await expect(page.locator(".small-note")).toHaveText("best viewed full screen (F11)");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeGreaterThanOrEqual(1366);
});

test("with reduced motion a message rests; otherwise it travels", async ({ page }) => {
  const scenario = SCENARIOS[0];
  const moving = scenario.steps.findIndex((step) => step.move?.length) + 1;
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto(`${PAGE}#/${scenario.id}/${moving}`);
  await expect(page.locator(".message").first()).toBeAttached();
  await expect(page.locator(".message animateMotion")).toHaveCount(0);
  // The narration is text on the page, not only in the picture.
  await expect(page.getByTestId("what")).toHaveText(scenario.steps[moving - 1].what);

  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.goto(`${PAGE}#/${scenario.id}/${moving}`);
  await expect(page.locator(".message animateMotion").first()).toBeAttached();
});

test("with reduced motion a what-if's messages rest in both copies, and its narration is text", async ({ page }) => {
  const scenario = SCENARIOS.find((s) => s.id === "no-pipe-threads")!;
  const moving = scenario.steps.findIndex((step) => step.move?.length && step.without?.move?.length) + 1;
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto(`${PAGE}#/${scenario.id}/${moving}`);
  for (const copy of ["built", "without"]) await expect(page.locator(`.picture[data-copy="${copy}"] .message`).first()).toBeAttached();
  await expect(page.locator(".message animateMotion")).toHaveCount(0);
  await expect(page.getByTestId("what")).toHaveText(scenario.steps[moving - 1].what);
});

test("the colour scheme follows the system", async ({ page }) => {
  const background = () => page.evaluate(() => getComputedStyle(document.body).backgroundColor);
  await page.emulateMedia({ colorScheme: "light" });
  await page.goto(PAGE);
  const light = await background();
  await page.emulateMedia({ colorScheme: "dark" });
  await expect.poll(background).not.toBe(light);
});

test("the Learn page lists the page and opens it full screen in a new tab, not framed", async ({ page }) => {
  await page.goto("/learn");
  await page.getByText("How WizSAT runs", { exact: true }).first().click();
  const open = page.getByRole("link", { name: /Open full screen/ });
  await expect(open).toHaveAttribute("href", PAGE);
  await expect(open).toHaveAttribute("target", "_blank");
  await expect(page.locator("iframe")).toHaveCount(0);
  const popup = page.waitForEvent("popup");
  await open.click();
  const tab = await popup;
  await expect(tab.locator('.react-flow__node[data-id="db"]')).toBeVisible();
});

// The Measure memory toggle of scenarios 2 and 6 (VIS-6). Each variant is a scenario with its own
// address; the loop above already plays both to their last step.
test("the Measure memory toggle switches between a scenario and its variant at the same step", async ({ page }) => {
  const base = SCENARIOS.find((s) => s.id === "benchmark-sequential")!;
  const variant = SCENARIOS.find((s) => s.id === "benchmark-sequential-memory")!;
  await page.goto(`${PAGE}#/${base.id}/6`);
  const toggle = page.getByRole("checkbox", { name: "Measure memory" });
  await expect(toggle).not.toBeChecked();
  await expect(page.locator('.react-flow__node[data-id="child-job"]')).toHaveCount(0);

  await toggle.check();
  await expect(page).toHaveURL(new RegExp(`#/${variant.id}/6$`));
  await expect(page.getByTestId("step-label")).toHaveText(`Step 6 of ${variant.steps.length}`);
  await expect(page.getByRole("checkbox", { name: "Measure memory" })).toBeChecked();
  await expect(page.locator('.react-flow__node[data-id="child-job"]')).toHaveCount(1);

  // The step with the child alive shows it; the address of that moment opens with the toggle on.
  const alive = variant.steps.findIndex((step) => step.spawn?.includes("child-job")) + 1;
  await page.goto(`${PAGE}#/${variant.id}/${alive}`);
  await expect(page.getByRole("checkbox", { name: "Measure memory" })).toBeChecked();
  await expect(page.locator('.react-flow__node[data-id="child-job"]')).toBeVisible();
  await expect(page.getByTestId("what")).toHaveText(variant.steps[alive - 1].what);

  // The toggle keeps the moment, not the number: the variant's extra steps all go back to the base step they belong to.
  await page.getByRole("checkbox", { name: "Measure memory" }).uncheck();
  const moment = variant.variant!.align![alive - 1] + 1;
  await expect(page).toHaveURL(new RegExp(`#/${base.id}/${moment}$`));
  await expect(page.getByRole("checkbox", { name: "Measure memory" })).not.toBeChecked();
  await expect(page.getByRole("checkbox", { name: "Measure memory" })).toBeFocused();
  await expect(page.getByTestId("what")).toHaveText(base.steps[moment - 1].what);
  // And forward again: the first variant step of that base step.
  await page.getByRole("checkbox", { name: "Measure memory" }).check();
  await expect(page).toHaveURL(new RegExp(`#/${variant.id}/${variant.variant!.align!.indexOf(moment - 1) + 1}$`));
});

test("only the scenarios with a variant have the toggle, and the picker lists the nine, a variant under its base", async ({ page }) => {
  await page.goto(`${PAGE}#/full-picture/1`);
  await expect(page.getByRole("checkbox", { name: "Measure memory" })).toBeVisible();
  await page.goto(`${PAGE}#/solve-cpython/1`);
  await expect(page.getByRole("checkbox", { name: "Measure memory" })).toHaveCount(0);
  const options = page.getByRole("combobox", { name: "Scenario" }).locator("option:not([disabled])");
  await expect(options).toHaveCount(SCENARIOS.filter((s) => !s.variant).length);
  // While a variant is shown the picker has its entry, and picking the base goes back to it.
  await page.goto(`${PAGE}#/full-picture-memory/2`);
  const picker = page.getByRole("combobox", { name: "Scenario" });
  await expect(picker).toHaveValue("full-picture-memory");
  await expect(options).toHaveCount(SCENARIOS.filter((s) => !s.variant).length + 1);
  await picker.selectOption("full-picture");
  await expect(page).toHaveURL(/#\/full-picture\/1$/);
});

// The page shares the theme choice with the main app: Mantine's key in localStorage.
const expectScheme = (page: import("@playwright/test").Page, want: string) => expect(page.locator("html")).toHaveAttribute("data-scheme", want);

test("the theme switch changes the page, survives a reload and shows in the main app", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "light" });
  await page.goto(`${PAGE}#/map`);
  await expectScheme(page, "light");
  await page.getByRole("button", { name: "Dark theme" }).click();
  await expectScheme(page, "dark");
  await page.reload();
  await expectScheme(page, "dark");
  await expect(page.getByRole("button", { name: "Light theme" })).toBeVisible();
  await page.goto("/");
  await expect(page.locator("html")).toHaveAttribute("data-mantine-color-scheme", "dark");
});

test("a theme chosen in the main app shows on the page, and with no choice the page follows the system", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "light" });
  await page.goto(`${PAGE}#/map`);
  await page.evaluate(() => window.localStorage.setItem("mantine-color-scheme-value", "dark"));
  await page.reload();
  await expectScheme(page, "dark");
  await page.evaluate(() => window.localStorage.setItem("mantine-color-scheme-value", "auto"));
  await page.reload();
  await expectScheme(page, "light");
  await page.evaluate(() => window.localStorage.removeItem("mantine-color-scheme-value"));
  await page.emulateMedia({ colorScheme: "dark" });
  await page.reload();
  await expectScheme(page, "dark");
});
