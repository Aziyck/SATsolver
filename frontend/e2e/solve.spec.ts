import path from "node:path";
import { fileURLToPath } from "node:url";
import type { Page } from "@playwright/test";
import { expect, test } from "./fixtures";

const REPO = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");

test("the home page lists the problems", async ({ page }) => {
  await page.goto("/");
  await expect(page).toHaveURL(/\/solve$/);
  for (const title of ["Graph Coloring", "Sudoku", "N-Queens", "Random 3-SAT"]) {
    await expect(page.getByText(title, { exact: true }).first()).toBeVisible();
  }
});

test("solve graph coloring and check the answer", async ({ page }) => {
  await page.goto("/solve/graph_coloring");
  await page.getByRole("button", { name: "Solve", exact: true }).click();

  await expect(page.getByText("Verified", { exact: true })).toBeVisible();
  await expect(page.getByText("Run time")).toBeVisible();
  await expect(page).toHaveURL(/job=\d+/);

  await page.getByRole("tab", { name: /CNF/ }).click();
  await expect(page.getByText(/^p cnf \d+ \d+$/).first()).toBeVisible();
  await page.getByRole("tab", { name: /Log/ }).click();
  await expect(page.getByText(/Job done/)).toBeVisible();
});

test("solve a sudoku and an N-Queens board", async ({ page }) => {
  await page.goto("/solve/sudoku");
  await page.getByRole("button", { name: "Solve", exact: true }).click();
  await expect(page.getByText("Verified", { exact: true })).toBeVisible();

  await page.goto("/solve/n_queens");
  await page.getByRole("button", { name: "Solve", exact: true }).click();
  await expect(page.getByText("Verified", { exact: true })).toBeVisible();
  await expect(page.getByText("SAT", { exact: true }).first()).toBeVisible();
});

test("open a DIMACS file", async ({ page }) => {
  await page.goto("/solve/dimacs");
  await page.locator('input[type="file"]').setInputFiles(path.join(REPO, "input/examples/sudoku_4x4.cnf"));
  await expect(page.getByText("sudoku_4x4.cnf", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Solve", exact: true }).click();
  await expect(page.getByText("Run time")).toBeVisible();
  await expect(page.getByText("SAT", { exact: true }).first()).toBeVisible();
});

test("Edit puts a DIMACS job's exact text back in the form", async ({ page }) => {
  // The job detail carries only the text's length (A4): Edit fetches the stored request, comments included.
  const text = "c keep this comment\np cnf 2 1\n1 2 0\n";
  await page.goto("/solve/dimacs");
  const box = page.getByLabel("DIMACS text");
  await box.fill(text);
  await page.getByRole("button", { name: "Solve", exact: true }).click();
  await expect(page.getByText("SAT", { exact: true }).first()).toBeVisible();

  await box.fill("p cnf 1 1\n1 0\n");
  await page.getByRole("button", { name: "Edit" }).click();
  await expect(box).toHaveValue(text);
});

test("invalid input shows a field error instead of starting a job", async ({ page }) => {
  await page.goto("/solve/dimacs");
  await page.getByLabel("DIMACS text").fill("p cnf 2 1\n1 x 0\n");
  await page.getByRole("button", { name: "Solve", exact: true }).click();
  await expect(page.getByText(/line 2/i).first()).toBeVisible();
  await expect(page).not.toHaveURL(/job=/);
});

test("a solve job has a full page with the log", async ({ page }) => {
  await page.goto("/solve/n_queens");
  await page.getByRole("button", { name: "Solve", exact: true }).click();
  await expect(page.getByText("Verified", { exact: true })).toBeVisible();

  await page.getByRole("button", { name: "Full page" }).click();
  await expect(page).toHaveURL(/\/jobs\/\d+$/);
  await page.getByRole("tab", { name: /Log/ }).click();
  await expect(page.getByText(/Job done/)).toBeVisible();

  // The Jobs list opens the same page, and Edit goes back to the form.
  await page.goto("/jobs");
  await page.getByRole("row").filter({ hasText: "N-Queens" }).first().click();
  await expect(page).toHaveURL(/\/jobs\/\d+$/);
  await page.getByRole("button", { name: "Edit" }).click();
  await expect(page).toHaveURL(/\/solve\/n_queens$/);
  await expect(page.getByRole("button", { name: "Solve", exact: true })).toBeVisible();
});

/** The 404 replies the page receives from now on; the browser logs each one as a console error. */
function notFound(page: Page): string[] {
  const urls: string[] = [];
  page.on("response", (response) => {
    if (response.status() === 404) urls.push(response.url());
  });
  return urls;
}

test("Delete on a solve job's page goes back to the Jobs list without fetching the job again", async ({ page }) => {
  // The delete drops the job from the cache and unmounts the panel before a per-call onSuccess runs (#358).
  // The page must not fetch the deleted job again, which the browser logs as a 404 (#363).
  await page.goto("/solve/n_queens");
  await page.getByRole("button", { name: "Solve", exact: true }).click();
  await expect(page.getByText("Verified", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Full page" }).click();
  await expect(page).toHaveURL(/\/jobs\/\d+$/);
  const apiUrl = page.url().replace("/jobs/", "/api/jobs/");
  const refetches = notFound(page);

  await page.getByRole("button", { name: "Delete job" }).click();
  await expect(page).toHaveURL(/\/jobs$/);
  await expect(page.getByText("Job not found")).toHaveCount(0);
  await page.waitForLoadState("networkidle");
  expect(refetches).toEqual([]);
  expect((await page.request.get(apiUrl)).status()).toBe(404);
});

test("Delete on an export job's page goes back to the Jobs list without fetching the job again", async ({ page }) => {
  const source = await (
    await page.request.post("/api/jobs", { data: { kind: "benchmark", request: { problems: ["n_queens"], segments: [{ size: "4..5" }], solvers: ["cdcl"] } } })
  ).json();
  await expect.poll(async () => (await (await page.request.get(`/api/jobs/${source.id}`)).json()).status, { timeout: 60_000 }).toBe("done");
  const created = await page.request.post("/api/jobs", { data: { kind: "export", request: { jobs: [source.id], files: [] } } });
  expect(created.status()).toBe(201);
  const exported = await created.json();
  await page.goto(`/jobs/${exported.id}`);
  await expect(page.getByRole("link", { name: "Download zip" })).toBeVisible();
  const refetches = notFound(page);

  await page.getByRole("button", { name: "Delete job" }).click();
  await expect(page).toHaveURL(/\/jobs$/);
  await page.waitForLoadState("networkidle");
  expect(refetches).toEqual([]);
  expect((await page.request.get(`/api/jobs/${exported.id}`)).status()).toBe(404);
});

test("a job deleted right after it finishes stays out of the Jobs list", async ({ page }) => {
  // #365: the server sent the job's final summary after its deleted event, and the row came back.
  // The window lasts until the worker process exits, a few hundred ms: every step is quick.
  await page.goto("/solve/n_queens");
  const [created] = await Promise.all([
    page.waitForResponse((response) => response.url().endsWith("/api/jobs") && response.request().method() === "POST"),
    page.getByRole("button", { name: "Solve", exact: true }).click(),
  ]);
  const { label } = await created.json();
  await expect(page.getByText("Verified", { exact: true })).toBeVisible();
  await page.getByRole("link", { name: "Jobs" }).click();
  await page.getByRole("button", { name: `Delete ${label}` }).click();

  const rows = page.getByRole("row").filter({ has: page.getByRole("cell", { name: label, exact: true }) });
  await expect(rows).toHaveCount(0);
  await page.waitForTimeout(1000);
  await expect(rows).toHaveCount(0);
});

test("solver options reset to their defaults and show up in the job's settings", async ({ page }) => {
  await page.goto("/solve/n_queens");
  await page.locator('label[for$="-walksat"]').click();
  const noise = page.getByRole("textbox", { name: "Noise" });
  await noise.fill("0.3");
  await page.getByRole("button", { name: "Reset 1 changed option" }).click();
  await expect(noise).toHaveValue("0.567");
  await expect(page.getByRole("button", { name: /Reset \d+ changed/ })).toHaveCount(0);

  await noise.fill("0.3");
  await page.getByRole("button", { name: "Solve", exact: true }).click();
  await expect(page.getByText("Verified", { exact: true })).toBeVisible();
  await page.getByRole("tab", { name: "Settings" }).click();
  const row = page.getByRole("row", { name: /^Noise / });
  await expect(row).toContainText("0.3");
  await expect(row).toContainText("changed");
  await expect(row).toContainText("0.567");
  // The Machine block: the page opened while the job was queued and still shows what the
  // worker reported (A38).
  await expect(page.getByText("Machine", { exact: true })).toBeVisible();
  // A paragraph, not the "Run with" switch, whose PyPy option also carries a version.
  await expect(page.locator("p").filter({ hasText: /^(CPython|PyPy) \d+\.\d+/ })).toBeVisible();
});

test("Simplify first stays on for another solver, simplifies the formula and shows in the job's settings", async ({ page }) => {
  await page.goto("/solve/sudoku");
  const simplify = page.getByRole("switch", { name: /Simplify first/ });
  const probing = page.getByRole("switch", { name: /Probing/ });
  const elimination = page.getByRole("switch", { name: /Elimination/ });
  await expect(simplify).toBeVisible();
  await expect(probing).toHaveCount(0);
  await expect(elimination).toHaveCount(0);
  await simplify.check({ force: true });
  await expect(probing).toBeChecked();
  await expect(elimination).toBeChecked();
  await page.locator(".wz-label-help", { hasText: "Elimination" }).locator(".wz-help-icon").hover();
  await expect(page.getByText(/Removes variables by combining their clauses/)).toBeVisible();
  await page.locator('label[for$="-dpll"]').click();
  await expect(simplify).toBeChecked();
  await page.getByRole("button", { name: "Solve", exact: true }).click();
  await expect(page.getByText("Verified", { exact: true })).toBeVisible();
  await page.getByRole("tab", { name: "Statistics" }).click();
  await expect(page.getByText("Clauses after simplifying")).toBeVisible();
  await page.getByRole("tab", { name: "Settings" }).click();
  await expect(page.getByRole("row", { name: "Simplify the formula" })).toBeVisible();
  await expect(page.getByRole("row", { name: /^Simplify first / })).toContainText("On");
  await expect(page.getByRole("row", { name: /^Probing / })).toContainText("On");
  await expect(page.getByRole("row", { name: /^Elimination / })).toContainText("On");

  await page.getByRole("button", { name: "Reset Simplify first to its default" }).click();
  await expect(simplify).not.toBeChecked();
});

test("Encode only and Solve with Simplify first show the simplified formula next to the original", async ({ page }) => {
  await page.goto("/solve/sudoku");
  // The puzzle of the form is decided by simplifying; the generated one leaves something for CDCL.
  await page.locator('label[for$="-generated"]').click();
  await page.getByRole("switch", { name: /Simplify first/ }).check({ force: true });
  await page.getByRole("button", { name: "Encode only" }).click();
  await expect(page.getByText("Clauses after simplifying")).toBeVisible();

  const cnf = page.getByRole("tab", { name: "CNF" });
  const simplified = page.getByRole("radio", { name: "Simplified" });
  const header = page.getByText(/^p cnf \d+ \d+$/);
  await cnf.click();
  await expect(simplified).toBeChecked();
  await expect(page.getByText(/The solver gets this formula/)).toBeVisible();
  await expect(page.getByRole("row", { name: /^Removed by Elimination / })).toBeVisible();
  const clauses = await page.getByRole("row", { name: /^Simplified / }).getByRole("cell").last().innerText();
  await expect(header).toHaveText(new RegExp(` ${clauses}$`));
  await page.getByRole("button", { name: "CNF features" }).click();
  await expect(page.getByRole("row", { name: new RegExp(`^Clauses ${clauses} `) })).toBeVisible();
  const [download] = await Promise.all([page.waitForEvent("download"), page.getByRole("link", { name: "Download .cnf" }).click()]);
  expect(download.suggestedFilename()).toMatch(/^J\d+_instance\.simplified\.cnf$/);

  await page.locator('label[for$="-original"]').click();
  await expect(header).toHaveText(/^p cnf 90909 11777$/);
  await expect(page.getByRole("link", { name: "Download .cnf" })).toHaveAttribute("href", /\/files\/instance\.cnf$/);

  await page.getByRole("button", { name: "Solve", exact: true }).click();
  await expect(page.getByText("Verified", { exact: true })).toBeVisible();
  await expect(page.getByText(/, of which .+ simplifying$/).first()).toBeVisible();
  await cnf.click();
  await expect(simplified).toBeChecked();
  await expect(page.getByRole("row", { name: /^Simplified / })).toContainText(clauses);

  await page.getByRole("switch", { name: /Simplify first/ }).uncheck({ force: true });
  await page.getByRole("button", { name: "Encode only" }).click();
  await expect(page.getByText("Run time")).toHaveCount(0);
  await cnf.click();
  await expect(header).toHaveText(/^p cnf 90909 11777$/);
  await expect(simplified).toHaveCount(0);
});

test("Ctrl+Enter solves from inside a field, and the Solve button stays in view", async ({ page }) => {
  await page.goto("/solve/random_3sat");
  await page.getByRole("textbox", { name: "Variables n" }).click();
  await page.keyboard.press("Control+Enter");
  await expect(page.getByText("Verified", { exact: true })).toBeVisible();

  await page.mouse.wheel(0, 2000);
  await expect(page.getByRole("button", { name: "Solve", exact: true })).toBeInViewport();
});
