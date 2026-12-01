import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test } from "./fixtures";

// The page "How WizSAT runs" (docs/visualisations/processes/): static HTML served by
// the real server. The scenarios are read from the same file the page loads, so a new
// scenario is played here without touching this test.
const REPO = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const SCENARIOS_FILE = path.join(REPO, "docs/visualisations/processes/scenarios.js");

type Scenario = { id: string; title: string; steps: { what: string; why?: unknown }[]; questions: unknown[] };

const scenarioSource = fs.readFileSync(SCENARIOS_FILE, "utf8");
const scenarios: Scenario[] = (() => {
  const sandbox: { WIZSAT_SCENARIOS?: Scenario[] } = {};
  new Function("window", scenarioSource)(sandbox);
  return sandbox.WIZSAT_SCENARIOS ?? [];
})();

const PAGE = "/visualisations/processes/";

test.use({ viewport: { width: 1366, height: 768 } });

test("the scenarios file defines at least one scenario", () => {
  expect(scenarios.length).toBeGreaterThan(0);
});

for (const scenario of scenarios) {
  test(`plays "${scenario.id}" to its last step`, async ({ page }) => {
    test.setTimeout(90_000);
    const total = scenario.steps.length;
    await page.goto(`${PAGE}#${scenario.id}/1`);
    await expect(page.locator("#step-label")).toHaveText(`Step 1 of ${total}`);

    await page.locator("#speed").selectOption("8");
    await page.locator("#btn-play").click();
    await expect(page.locator("#step-label")).toHaveText(`Step ${total} of ${total}`, { timeout: 60_000 });

    await expect(page.locator("#error")).toBeHidden();
    await expect(page.locator("#what")).toHaveText(scenario.steps[total - 1].what);
    // The examiner questions appear at the end of the scenario.
    await expect(page.locator("#questions")).toBeVisible();
    await expect(page.locator("#question-list details")).toHaveCount(scenario.questions.length);
    // Playing stopped by itself at the last step.
    await expect(page.locator("#btn-play")).toHaveText("Play");
  });
}

test("an address opens a scenario at a step and follows the step", async ({ page }) => {
  const scenario = scenarios[0];
  await page.goto(`${PAGE}#${scenario.id}/4`);
  await expect(page.locator("#step-label")).toHaveText(`Step 4 of ${scenario.steps.length}`);
  await expect(page.locator("#what")).toHaveText(scenario.steps[3].what);
  await expect(page.locator("#notice")).toBeHidden();

  await page.keyboard.press("ArrowRight");
  await expect(page.locator("#step-label")).toHaveText(`Step 5 of ${scenario.steps.length}`);
  await expect(page).toHaveURL(new RegExp(`#${scenario.id}/5$`));

  await page.keyboard.press("ArrowLeft");
  await page.keyboard.press("ArrowLeft");
  await expect(page).toHaveURL(new RegExp(`#${scenario.id}/3$`));
  await page.getByRole("button", { name: "Restart" }).click();
  await expect(page).toHaveURL(new RegExp(`#${scenario.id}/1$`));
});

test("an address that does not exist opens the start and says so", async ({ page }) => {
  const first = scenarios[0];
  await page.goto(`${PAGE}#nowhere/3`);
  await expect(page.locator("#step-label")).toHaveText(`Step 1 of ${first.steps.length}`);
  await expect(page.locator("#notice")).toContainText("not found");
  await expect(page).toHaveURL(new RegExp(`#${first.id}/1$`));

  await page.goto(`${PAGE}#%`); // a bad escape is an unknown address, not a blank page
  await expect(page.locator("#notice")).toContainText("not found");
  await expect(page.locator("#step-label")).toHaveText(`Step 1 of ${first.steps.length}`);

  await page.goto(`${PAGE}#${first.id}/999`);
  await expect(page.locator("#step-label")).toHaveText(`Step 1 of ${first.steps.length}`);
  await expect(page.locator("#notice")).toContainText("does not exist");
  await expect(page.locator("#notice")).toContainText(String(first.steps.length));
});

test("the space bar plays and pauses, and the forward and back buttons step", async ({ page }) => {
  const scenario = scenarios[0];
  await page.goto(`${PAGE}#${scenario.id}/1`);
  await page.locator("#speed").selectOption("8");
  await page.keyboard.press("Space");
  await expect(page.locator("#btn-play")).toHaveText("Pause");
  await expect(page.locator("#step-label")).not.toHaveText(`Step 1 of ${scenario.steps.length}`);
  await page.keyboard.press("Space");
  await expect(page.locator("#btn-play")).toHaveText("Play");
  const shown = await page.locator("#step-label").textContent();
  await page.waitForTimeout(900);
  await expect(page.locator("#step-label")).toHaveText(shown!);

  await page.getByRole("button", { name: /Forward/ }).click();
  await page.getByRole("button", { name: /Back/ }).click();
  await expect(page.locator("#step-label")).toHaveText(shown!);
});

test("a design decision has a why that opens from its marker; an easy step has none", async ({ page }) => {
  const scenario = scenarios[0];
  const decision = scenario.steps.findIndex((step) => step.why);
  const easy = scenario.steps.findIndex((step) => !step.why);
  expect(decision).toBeGreaterThanOrEqual(0);

  await page.goto(`${PAGE}#${scenario.id}/${easy + 1}`);
  await expect(page.locator("#why-marker")).toBeHidden();

  await page.goto(`${PAGE}#${scenario.id}/${decision + 1}`);
  const marker = page.locator("#why-marker");
  await expect(marker).toBeVisible();
  await expect(page.locator("#why-text")).toBeHidden();
  await marker.focus();
  await page.keyboard.press("Space"); // a focused button keeps the space bar
  await expect(page.locator("#why-text")).toBeVisible();
  await expect(page.locator("#btn-play")).toHaveText("Play");
  await expect(page.locator("#why-text a")).toHaveAttribute("href", /^https:\/\/github\.com\/.+\/docs\/.+\.md/);
});

test("the map draws every part in the same place in every scenario", async ({ page }) => {
  await page.goto(`${PAGE}#${scenarios[0].id}/1`);
  const boxes = async () =>
    page.evaluate(() =>
      Array.from(document.querySelectorAll<SVGGElement>("#map .box")).map((box) => {
        const rect = box.querySelector("rect")!;
        return `${box.dataset.id}:${rect.getAttribute("x")},${rect.getAttribute("y")}`;
      }),
    );
  const first = await boxes();
  expect(first).toEqual(expect.arrayContaining(["browser:8,40", expect.stringMatching(/^server:/), expect.stringMatching(/^job:/)]));
  for (const scenario of scenarios) {
    await page.goto(`${PAGE}#${scenario.id}/${scenario.steps.length}`);
    expect(await boxes()).toEqual(first);
  }
});

test("a step that names a part not on the map shows an error and keeps the last good step", async ({ page, browserErrors }) => {
  const broken = scenarioSource.replace('light: ["event-loop", "endpoint-pool"]', 'light: ["event-loop", "no-such-thread"]');
  expect(broken).not.toBe(scenarioSource);
  await page.route("**/visualisations/processes/scenarios.js", (route) => route.fulfill({ contentType: "text/javascript", body: broken }));
  await page.goto(`${PAGE}#${scenarios[0].id}/2`);
  await expect(page.locator("#step-label")).toHaveText(`Step 2 of ${scenarios[0].steps.length}`);

  await page.keyboard.press("ArrowRight"); // step 3 is the broken one
  await expect(page.locator("#error")).toContainText(`Scenario "${scenarios[0].id}", step 3`);
  await expect(page.locator("#error")).toContainText("no-such-thread");
  await expect(page.locator("#step-label")).toHaveText(`Step 2 of ${scenarios[0].steps.length}`);
  await expect(page).toHaveURL(new RegExp(`#${scenarios[0].id}/2$`));
  expect(browserErrors).toEqual([]);
});

test("scenarios.js that does not load shows one line instead of an empty map", async ({ page, browserErrors }) => {
  await page.route("**/visualisations/processes/scenarios.js", (route) => route.fulfill({ contentType: "text/javascript", body: "window.WIZSAT_SCENARIOS = [ {" }));
  await page.goto(PAGE);
  await expect(page.getByText("scenarios could not be loaded")).toBeVisible();
  await expect(page.locator("#map")).toHaveCount(0);
  // The syntax error is the browser's own report of the broken file.
  expect(browserErrors.some((error) => /SyntaxError|Unexpected/.test(error))).toBe(true);
  browserErrors.length = 0;
});

test("below 1366x768 the page says it is best viewed full screen", async ({ page }) => {
  await page.goto(PAGE);
  await expect(page.locator("#small-note")).toBeHidden();
  await page.setViewportSize({ width: 1280, height: 720 });
  await expect(page.locator("#small-note")).toHaveText("best viewed full screen (F11)");
  // The layout is kept, not reflowed: the page scrolls.
  const widths = await page.evaluate(() => ({ scroll: document.documentElement.scrollWidth, map: document.querySelector("#map")!.getBoundingClientRect().width }));
  expect(widths.scroll).toBeGreaterThanOrEqual(1366);
  expect(widths.map).toBeGreaterThan(900);
});

test("with reduced motion a message does not travel; otherwise it does", async ({ page }) => {
  const scenario = scenarios[0];
  const moving = scenario.steps.findIndex((_, index) => index > 0); // step 2 sends a request
  const transform = () => page.locator("#map .msg").first().getAttribute("transform");

  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto(`${PAGE}#${scenario.id}/${moving}`);
  await page.keyboard.press("ArrowRight");
  const first = await transform();
  await page.waitForTimeout(250);
  expect(await transform()).toBe(first);
  // The narration is text on the page, not only in the picture.
  await expect(page.locator("#what")).toHaveText(scenario.steps[moving].what);

  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.goto(`${PAGE}#${scenario.id}/${moving}`);
  await page.keyboard.press("ArrowRight");
  const early = await transform();
  await page.waitForTimeout(1200);
  expect(await transform()).not.toBe(early);
});

test("the colour scheme follows the system", async ({ page }) => {
  const background = () => page.evaluate(() => getComputedStyle(document.body).backgroundColor);
  await page.emulateMedia({ colorScheme: "light" });
  await page.goto(PAGE);
  const light = await background();
  await page.emulateMedia({ colorScheme: "dark" });
  const dark = await background();
  expect(light).not.toBe(dark);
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
  await expect(tab.locator("#step-label")).toContainText("Step 1 of");
});
