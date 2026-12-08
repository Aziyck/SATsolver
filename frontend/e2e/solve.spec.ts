import path from "node:path";
import { fileURLToPath } from "node:url";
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
  await expect(page.getByText("Solver time")).toBeVisible();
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
  await expect(page.getByText("Solver time")).toBeVisible();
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

test("Delete on a solve job's page goes back to the Jobs list", async ({ page, browserErrors }) => {
  // The delete drops the job from the cache and unmounts the panel before a per-call onSuccess runs (#358).
  await page.goto("/solve/n_queens");
  await page.getByRole("button", { name: "Solve", exact: true }).click();
  await expect(page.getByText("Verified", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Full page" }).click();
  await expect(page).toHaveURL(/\/jobs\/\d+$/);
  const jobUrl = page.url();
  const apiUrl = jobUrl.replace("/jobs/", "/api/jobs/");
  const refetches: string[] = [];
  page.on("response", (response) => {
    if (response.status() === 404 && response.url() === apiUrl) refetches.push(response.url());
  });

  await page.getByRole("button", { name: "Delete job" }).click();
  await expect(page).toHaveURL(/\/jobs$/);
  await expect(page.getByText("Job not found")).toHaveCount(0);
  expect((await page.request.get(apiUrl)).status()).toBe(404);

  // Known (#363): the delete lets the page refetch the deleted job, and each call answers 404.
  // Drop exactly those console errors; a 404 for any other address still fails the test.
  await page.waitForLoadState("networkidle");
  const is404 = (error: string) => /status of 404/.test(error);
  await expect.poll(() => browserErrors.filter(is404).length).toBe(refetches.length);
  for (let i = browserErrors.length - 1; i >= 0; i--) {
    if (is404(browserErrors[i])) browserErrors.splice(i, 1);
  }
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

test("Ctrl+Enter solves from inside a field, and the Solve button stays in view", async ({ page }) => {
  await page.goto("/solve/random_3sat");
  await page.getByRole("textbox", { name: "Variables n" }).click();
  await page.keyboard.press("Control+Enter");
  await expect(page.getByText("Verified", { exact: true })).toBeVisible();

  await page.mouse.wheel(0, 2000);
  await expect(page.getByRole("button", { name: "Solve", exact: true })).toBeInViewport();
});
