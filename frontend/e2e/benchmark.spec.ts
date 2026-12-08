import { expect, test } from "./fixtures";

test("run a preset benchmark and read the results", async ({ page }) => {
  await page.goto("/benchmarks");
  await expect(page.getByText("Random 3-SAT phase transition").first()).toBeVisible();

  await page.goto("/benchmarks/new?preset=3sat_phase_transition");
  await expect(page.getByText("Solver runs").first()).toBeVisible();
  await page.getByRole("button", { name: "Start benchmark" }).click();

  await expect(page).toHaveURL(/\/benchmarks\/\d+$/);
  await expect(page.getByText("Done", { exact: true }).first()).toBeVisible({ timeout: 120_000 });
  await expect(page.locator("canvas").first()).toBeVisible();

  await page.getByRole("tab", { name: /Runs/ }).click();
  const runs = page.getByRole("table", { name: "Solver runs" });
  await expect(runs.getByRole("row")).not.toHaveCount(0);
  // Memory was not measured: the column is there and says so, never 0.
  await expect(runs.getByRole("columnheader", { name: "Peak memory" })).toBeVisible();
  const memoryColumn = (await runs.getByRole("columnheader").allTextContents()).findIndex((text) => text.startsWith("Peak memory"));
  expect(memoryColumn).toBeGreaterThan(0);
  await expect(runs.getByRole("row").nth(1).getByRole("cell").nth(memoryColumn)).toHaveText("not measured");
  await runs.getByRole("row").nth(1).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.keyboard.press("Escape");

  await page.getByRole("button", { name: "Export" }).click();
  const [download] = await Promise.all([page.waitForEvent("download"), page.getByRole("link", { name: "Benchmark CSV" }).click()]);
  expect(download.suggestedFilename()).toMatch(/\.csv$/);
});

test("the extended export starts an export job and downloads its zip", async ({ page }) => {
  const created = await page.request.post("/api/jobs", {
    data: { kind: "benchmark", request: { problems: ["n_queens"], segments: [{ size: "4..5" }], solvers: ["cdcl"] } },
  });
  const { id } = await created.json();
  await page.goto(`/benchmarks/${id}`);
  await expect(page.getByText("Done", { exact: true }).first()).toBeVisible({ timeout: 60_000 });

  await page.getByRole("button", { name: "Export" }).click();
  await page.getByRole("button", { name: "Extended export" }).click();
  const dialog = page.getByRole("dialog", { name: "Extended export" });
  await expect(dialog.getByText("manifest.json")).toBeVisible();
  // force: Mantine draws its own box over the input, which Playwright then sees as covered.
  await dialog.getByRole("checkbox", { name: "cnf/<cnf_sha256>.cnf" }).check({ force: true });
  const [download] = await Promise.all([page.waitForEvent("download"), dialog.getByRole("button", { name: "Start export" }).click()]);
  expect(download.suggestedFilename()).toMatch(/_export\.zip$/);
  await expect(dialog.getByText(/is done: its zip is downloading/)).toBeVisible();
});

test("jobs and learn pages", async ({ page }) => {
  await page.goto("/jobs");
  await expect(page.getByRole("heading", { name: "Jobs" })).toBeVisible();

  await page.goto("/learn");
  await page.locator('main a[href="/learn/cdcl"]').first().click();
  await expect(page).toHaveURL(/\/learn\/cdcl$/);
  await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
});

test("Measure memory is off until switched on, shows in the plan and puts memory in the rows", async ({ page }) => {
  await page.goto("/benchmarks/new");
  const memory = page.getByRole("switch", { name: "Measure memory" });
  await expect(memory).not.toBeChecked();
  await expect(page.getByText("Solver runs").first()).toBeVisible();
  await expect(page.getByText(/Memory measured/)).toHaveCount(0);

  await memory.check({ force: true });
  await expect(page.getByText(/Memory measured/)).toBeVisible();
  const created = page.waitForResponse((response) => response.url().endsWith("/api/jobs") && response.request().method() === "POST");
  await page.getByRole("button", { name: "Start benchmark" }).click();
  const response = await created;
  expect(response.request().postDataJSON().request.measure_memory).toBe(true);

  const id = (await response.json()).id;
  await expect(page.getByText("Done", { exact: true }).first()).toBeVisible({ timeout: 120_000 });
  const { rows } = await (await page.request.get(`/api/jobs/${id}/rows`)).json();
  expect(rows.length).toBeGreaterThan(0);
  for (const row of rows) {
    expect(row.stats.baseline_memory_mb).toBeGreaterThan(0);
    expect(row.stats.peak_memory_mb).toBeGreaterThanOrEqual(row.stats.baseline_memory_mb);
  }
  await page.getByRole("tab", { name: /Runs/ }).click();
  const measured = page.getByRole("table", { name: "Solver runs" });
  const column = (await measured.getByRole("columnheader").allTextContents()).findIndex((text) => text.startsWith("Peak memory"));
  await expect(measured.getByRole("row").nth(1).getByRole("cell").nth(column)).toHaveText(/^[\d.,]+ MiB$/);
  await page.getByRole("tab", { name: /Setup/ }).click();
  await expect(page.getByText("Measure memory", { exact: true })).toBeVisible();
});

test("Edit as new on a DIMACS benchmark copies each file's text into the builder", async ({ page }) => {
  // The job detail carries only each file's length (#255, #256): the copy fetches the full request.
  const text = "c kept in the copy\np cnf 2 1\n1 2 0\n";
  const created = await page.request.post("/api/jobs", {
    data: { kind: "benchmark", request: { problems: ["dimacs"], segments: [{ cnf: [{ name: "kept.cnf", text }] }], solvers: ["cdcl"] } },
  });
  const { id } = await created.json();
  await page.goto(`/benchmarks/${id}`);
  await expect(page.getByText("Done", { exact: true }).first()).toBeVisible({ timeout: 60_000 });

  await page.getByRole("button", { name: "Edit as new" }).click();
  await expect(page).toHaveURL(/\/benchmarks\/new$/);
  await expect
    .poll(async () => page.evaluate(() => window.localStorage.getItem("wizsat.benchmark.draft") ?? ""))
    .toContain(JSON.stringify(text).slice(1, -1));
});

test("a column of the runs table can be resized, and keeps its width after a reload", async ({ page }) => {
  const created = await page.request.post("/api/jobs", {
    data: { kind: "benchmark", request: { problems: ["dimacs"], segments: [{ cnf: [{ name: "small.cnf", text: "p cnf 2 1\n1 2 0\n" }] }], solvers: ["cdcl"] } },
  });
  const { id } = await created.json();
  await page.goto(`/benchmarks/${id}`);
  await expect(page.getByText("Done", { exact: true }).first()).toBeVisible({ timeout: 60_000 });
  await page.getByRole("tab", { name: /Runs/ }).click();

  const runs = page.getByRole("table", { name: "Solver runs" });
  const header = runs.getByRole("columnheader", { name: "Propagations" });
  const width = async () => (await header.boundingBox())!.width;
  const before = await width();
  const handle = runs.getByRole("separator", { name: "Resize the Propagations column" });
  const box = (await handle.boundingBox())!;
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width / 2 + 60, box.y + box.height / 2, { steps: 4 });
  await page.mouse.up();
  expect(await width()).toBeCloseTo(before + 60, 0);
  // The cells move with their header.
  const index = (await runs.getByRole("columnheader").allTextContents()).indexOf("Propagations");
  const cell = runs.getByRole("row").nth(1).getByRole("cell").nth(index);
  expect((await cell.boundingBox())!.x).toBeCloseTo((await header.boundingBox())!.x, 0);

  await page.reload();
  await page.getByRole("tab", { name: /Runs/ }).click();
  await expect.poll(width).toBeCloseTo(before + 60, 0);

  // A double-click on a handle puts every column back to its default width.
  await handle.dblclick();
  await expect.poll(width).toBeCloseTo(before, 0);
});
