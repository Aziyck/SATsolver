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

test("an export runs on after the page closes, and its page in the Jobs tab has the zip, Rerun and Delete", async ({ context, page }) => {
  const created = await page.request.post("/api/jobs", {
    data: { kind: "benchmark", request: { problems: ["n_queens"], segments: [{ size: "4..6" }], solvers: ["cdcl"] } },
  });
  const source = await created.json();
  await page.goto(`/benchmarks/${source.id}`);
  await expect(page.getByText("Done", { exact: true }).first()).toBeVisible({ timeout: 60_000 });
  await page.getByRole("button", { name: "Export" }).click();
  await page.getByRole("button", { name: "Extended export" }).click();
  const dialog = page.getByRole("dialog", { name: "Extended export" });
  await dialog.getByRole("checkbox", { name: "cnf/<cnf_sha256>.cnf" }).check({ force: true });
  await dialog.getByRole("button", { name: "Start export" }).click();
  await expect(dialog.getByText(/^J\d+/).first()).toBeVisible();
  await page.close();

  const again = await context.newPage();
  await again.goto("/jobs");
  await again.locator('label[for$="-export"]').click();
  const row = again.getByRole("row").filter({ has: again.getByRole("cell", { name: `Export ${source.label}`, exact: true }) });
  await expect(row).toHaveCount(1);
  await row.click();
  await expect(again).toHaveURL(/\/jobs\/\d+$/);
  const exportUrl = again.url();
  await expect(again.getByRole("link", { name: source.label })).toHaveAttribute("href", `/benchmarks/${source.id}`);
  const [download] = await Promise.all([again.waitForEvent("download"), again.getByRole("link", { name: "Download zip" }).click({ timeout: 60_000 })]);
  expect(download.suggestedFilename()).toMatch(/_export\.zip$/);
  const exportId = Number(exportUrl.split("/").pop());

  await again.getByRole("button", { name: "Rerun" }).click();
  await expect(again).not.toHaveURL(exportUrl);
  await expect(again.getByRole("link", { name: "Download zip" })).toBeVisible({ timeout: 60_000 });
  const rerun = await (await again.request.get(again.url().replace("/jobs/", "/api/jobs/"))).json();
  expect(rerun.request).toEqual({ jobs: [source.id], files: ["instances", "dictionary", "cnf"] });

  await again.goto(exportUrl);
  await again.getByRole("button", { name: "Delete job" }).click();
  await expect(again).toHaveURL(/\/jobs$/);
  expect((await again.request.get(`/api/jobs/${exportId}/files/export.zip`)).status()).toBe(404);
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
    .poll(async () => page.evaluate(() => window.localStorage.getItem("wizsat.benchmark.draft.v2") ?? ""))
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

test("the runs table shows the noise and the cb of local search, and each row reaches its last column", async ({ page }) => {
  const created = await page.request.post("/api/jobs", {
    data: { kind: "benchmark", request: { problems: ["n_queens"], segments: [{ size: "20" }], solvers: ["walksat", "probsat"] } },
  });
  const { id } = await created.json();
  await page.goto(`/benchmarks/${id}`);
  await expect(page.getByText("Done", { exact: true }).first()).toBeVisible({ timeout: 60_000 });
  await page.getByRole("tab", { name: /Runs/ }).click();

  const runs = page.getByRole("table", { name: "Solver runs" });
  await expect(runs.getByRole("row")).toHaveCount(3); // the rows come after the badge
  const headers = await runs.getByRole("columnheader").allTextContents();
  const cell = (solver: string, column: string) => runs.getByRole("row", { name: new RegExp(`, ${solver},`) }).getByRole("cell").nth(headers.indexOf(column));
  // The blank cb of 20-Queens is 14.7 (#980). It is a setting, not a count, so it keeps its decimals.
  await expect(cell("ProbSAT", "cb")).toHaveText("14.7");
  await expect(cell("ProbSAT", "Final noise")).toHaveText("-");
  await expect(cell("WalkSAT", "Final noise")).toHaveText(/^0\.\d{1,3}$/);
  await expect(cell("WalkSAT", "cb")).toHaveText("-");

  const row = (await runs.getByRole("row").nth(1).boundingBox())!;
  const last = (await runs.getByRole("row").nth(1).getByRole("cell").last().boundingBox())!;
  expect(last.x + last.width).toBeLessThanOrEqual(row.x + row.width);
});

test("an imported benchmark opens in the builder, starts, and its request records where it came from", async ({ page }) => {
  const manifest = {
    format_version: 1,
    exported_at: "2026-11-19T10:03:00+00:00",
    benchmarks: [
      {
        label: "J8",
        id: 8,
        // "bogus" is an option no solver has: the import drops it and says so.
        request: { problems: ["n_queens"], segments: [{ size: "4..5" }], solvers: [{ solver: "cdcl", options: { bogus: 1 } }], seed: 1 },
      },
      { label: "Old solver", request: { problems: ["n_queens"], segments: [{ size: 4 }], solvers: ["minisat"] } },
    ],
  };
  await page.goto("/benchmarks");
  await page.locator('input[type="file"]').setInputFiles({
    name: "manifest.json",
    mimeType: "application/json",
    buffer: Buffer.from(JSON.stringify(manifest)),
  });
  await expect(page.getByText("Unknown solver: minisat")).toBeVisible();

  await page.getByRole("button", { name: "Open in builder" }).click();
  await expect(page).toHaveURL(/\/benchmarks\/new$/);
  await expect(page.getByLabel("Name")).toHaveValue("J8");
  await expect(page.getByRole("note")).toContainText("solvers.0.options.bogus");

  const created = page.waitForResponse((response) => response.url().endsWith("/api/jobs") && response.request().method() === "POST");
  await page.getByRole("button", { name: "Start benchmark" }).click();
  const id = (await (await created).json()).id;
  await expect(page).toHaveURL(new RegExp(`/benchmarks/${id}$`));

  const stored = await (await page.request.get(`/api/jobs/${id}/request`)).json();
  expect(stored.imported_from).toEqual({
    label: "J8",
    id: 8,
    exported_at: "2026-11-19T10:03:00+00:00",
    fingerprint: null,
    dropped: ["solvers.0.options.bogus"],
  });
  await expect(page.getByText(/Imported from J8/)).toBeVisible();

  // The list is still there for the next benchmark.
  await page.getByRole("button", { name: "Benchmarks" }).click();
  await expect(page.getByText("Unknown solver: minisat")).toBeVisible();
});

test("the ticked benchmarks of an imported manifest start as one tag group", async ({ page }, testInfo) => {
  // One server for every test and repeat: a tag of its own keeps the counts exact.
  const tag = `e2e manifest ${testInfo.repeatEachIndex}-${testInfo.retry}`;
  const request = { problems: ["n_queens"], segments: [{ size: "4..5" }], solvers: ["cdcl"], seed: 1, workers: 1 };
  const manifest = {
    format_version: 1,
    benchmarks: [
      { label: "First", request },
      { label: "Second", request },
      { label: "Old solver", request: { ...request, solvers: ["minisat"] } },
    ],
  };
  await page.goto("/benchmarks");
  await page.locator('input[type="file"]').setInputFiles({ name: "manifest.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify(manifest)) });
  const list = page.getByRole("region", { name: "Imported benchmarks" });
  await list.getByRole("checkbox", { name: "Select all" }).check({ force: true });
  await list.getByRole("button", { name: "Run selected (2)" }).click();
  const dialog = page.getByRole("dialog", { name: "Run selected" });
  await dialog.getByRole("textbox", { name: "Tag" }).fill(tag);
  await dialog.getByRole("button", { name: "Start" }).click();
  await expect(dialog).toBeHidden();

  const { jobs } = await (await page.request.get("/api/jobs")).json();
  const group = jobs.filter((job: { tag: string | null }) => job.tag === tag);
  expect(group.map((job: { title: string }) => job.title).sort()).toEqual(["First", "Second"]);
  await expect.poll(async () => {
    const after = await (await page.request.get("/api/jobs")).json();
    return after.jobs.filter((job: { tag: string | null; status: string }) => job.tag === tag && job.status === "done").length;
  }, { timeout: 60_000 }).toBe(2);
});

test("a tag typed in the builder marks the benchmark, and its Results page removes it", async ({ page }) => {
  const tag = "e2e Group";
  await page.goto("/benchmarks/new?preset=3sat_phase_transition");
  await page.getByRole("textbox", { name: "Tag" }).fill(tag);
  await expect(page.getByText("Solver runs").first()).toBeVisible();
  await page.getByRole("button", { name: "Start benchmark" }).click();
  await expect(page).toHaveURL(/\/benchmarks\/\d+$/);
  const id = page.url().split("/").pop();

  await expect(page.getByText("Done", { exact: true }).first()).toBeVisible({ timeout: 120_000 });
  const field = page.getByRole("textbox", { name: "Tag" });
  await expect(field).toHaveValue(tag);
  await field.fill("");
  await page.getByRole("button", { name: "Save tag" }).click();
  await expect.poll(async () => (await (await page.request.get(`/api/jobs/${id}`)).json()).tag).toBeNull();
  await expect(field).toHaveValue("");
});

test("a click on a preset label ticks its presets, and Run selected starts them as one tag group", async ({ page }) => {
  await page.goto("/benchmarks");
  await page.getByRole("button", { name: "graphs", exact: true }).first().click();
  await page.getByRole("button", { name: "Run selected (3)" }).click();
  const dialog = page.getByRole("dialog", { name: "Run selected" });
  // One server for every repeat: a second one finds "graphs" in use and gets the next free name.
  const field = dialog.getByRole("textbox", { name: "Tag" });
  await expect(field).toHaveValue(/^graphs( \d+)?$/);
  const tag = await field.inputValue();
  await dialog.getByRole("button", { name: "Start" }).click();
  await expect(dialog).toBeHidden();

  const { jobs } = await (await page.request.get("/api/jobs")).json();
  expect(jobs.filter((job: { tag: string | null }) => job.tag === tag)).toHaveLength(3);
  // Stop them: these presets take long, and the tests after this one use the same server.
  await page.request.post("/api/benchmarks/group/stop", { data: { tag } });
});

test("Stop all cancels the running and the waiting benchmark of a tag", async ({ page }, testInfo) => {
  // One server for every test and repeat: a tag of its own keeps the counts exact.
  const tag = `e2e stop ${testInfo.repeatEachIndex}-${testInfo.retry}`;
  // 3-Queens has no solution, so WalkSAT runs until somebody stops it.
  const request = {
    problems: ["n_queens"],
    segments: [{ size: "3" }],
    solvers: [{ solver: "walksat", options: { max_tries: 1_000_000, max_flips: 1_000_000_000 } }],
    timeout: null,
  };
  const benchmarks = ["First", "Second"].map((title) => ({ title, request }));
  const created = await page.request.post("/api/benchmarks/group", { data: { tag, interpreter: "python", workers: 1, benchmarks } });
  expect(created.ok()).toBe(true);

  await page.goto("/benchmarks");
  const section = page.getByRole("region", { name: tag, exact: true });
  await expect(section.getByText("Running", { exact: true })).toBeVisible();
  await expect(section.getByText("Queued", { exact: true })).toBeVisible();
  await section.getByRole("button", { name: "Stop all" }).click();
  await expect(section.getByText("Cancelled", { exact: true })).toHaveCount(2);
  await expect(section.getByText("0 of 2 done")).toBeVisible();
  await expect(section.getByRole("button", { name: "Stop all" })).toBeDisabled();
});

test("Export on a tag opens its done benchmarks together, and both downloads cover them", async ({ page }, testInfo) => {
  // One server for every test and repeat: a tag of its own keeps the counts exact.
  const tag = `e2e export ${testInfo.repeatEachIndex}-${testInfo.retry}`;
  const request = { problems: ["n_queens"], segments: [{ size: "4..5" }], solvers: ["cdcl"] };
  const benchmarks = ["First", "Second"].map((title) => ({ title, request }));
  const created = await page.request.post("/api/benchmarks/group", { data: { tag, interpreter: "python", workers: 1, benchmarks } });
  const ids = (await created.json()).jobs.map((job: { id: number }) => job.id).sort((a: number, b: number) => a - b);

  await page.goto("/benchmarks");
  const section = page.getByRole("region", { name: tag, exact: true });
  await expect(section.getByText("2 of 2 done")).toBeVisible({ timeout: 60_000 });
  await section.getByRole("link", { name: "Export" }).click();
  await expect(page).toHaveURL(new RegExp(`/benchmarks/${ids[0]}\\?tag=`));
  await expect(page.getByRole("tab", { name: "Runs (4)" })).toBeVisible();

  await page.getByRole("button", { name: "Export" }).click();
  await expect(page.getByRole("link", { name: "Benchmark CSV" })).toHaveAttribute("href", `/api/export.csv?jobs=${ids.join(",")}`);
  await page.getByRole("button", { name: "Extended export" }).click();
  const dialog = page.getByRole("dialog", { name: "Extended export" });
  await expect(dialog.getByText(/^4 runs/)).toBeVisible();
  const [download] = await Promise.all([page.waitForEvent("download"), dialog.getByRole("button", { name: "Start export" }).click()]);
  expect(download.suggestedFilename()).toMatch(/_export\.zip$/);
});

test("the simplify ticks multiply the runs, and a row shows both sizes and offers both formulas", async ({ page }) => {
  await page.goto("/benchmarks/new");
  await page.locator("label").filter({ hasText: /^Sudoku$/ }).click();
  const ticks = page.getByRole("group", { name: "Simplify the formula" });
  await expect(ticks.getByRole("checkbox", { name: "Off" })).toBeChecked();
  await expect(page.getByText("1 cases x 1 solver", { exact: true })).toBeVisible();
  // force: Mantine draws its own box over the input, which Playwright then sees as covered.
  await ticks.getByRole("checkbox", { name: "Basic + Probing", exact: true }).check({ force: true });
  await expect(page.getByText("1 cases x 1 solver x 2 simplify values", { exact: true })).toBeVisible();
  await expect(page.getByText("CDCL, basic + probing", { exact: true })).toBeVisible();

  await page.getByRole("button", { name: "Start benchmark" }).click();
  await expect(page).toHaveURL(/\/benchmarks\/\d+$/);
  await expect(page.getByText("Done", { exact: true }).first()).toBeVisible({ timeout: 60_000 });

  await page.getByRole("tab", { name: /Runs/ }).click();
  const runs = page.getByRole("table", { name: "Solver runs" });
  await expect(runs.getByRole("columnheader", { name: "Simplifying time" })).toBeVisible();
  await runs.getByRole("row").filter({ hasText: "CDCL, basic + probing" }).click();
  const details = page.getByRole("dialog");
  await expect(details.getByText("CNF clauses")).toBeVisible();
  await expect(details.getByText("After simplifying").or(details.getByText("Clauses after simplifying")).first()).toBeVisible();
  for (const [name, file] of [["original", /_case\d+\.cnf$/], ["simplified", /_case\d+\.simplified\.cnf$/]] as const) {
    const [download] = await Promise.all([page.waitForEvent("download"), details.getByRole("button", { name: `Download ${name} CNF` }).click()]);
    expect(download.suggestedFilename()).toMatch(file);
  }

  // "Edit as new" brings the ticks back.
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Edit as new" }).click();
  await expect(page.getByRole("checkbox", { name: "Basic + Probing", exact: true })).toBeChecked();
  await expect(page.getByRole("checkbox", { name: "Basic", exact: true })).not.toBeChecked();
});

test("each simplify preset loads in the builder with all five values ticked and its solvers", async ({ page }) => {
  const ticks = ["Off", "Basic", "Basic + Probing", "Basic + Elimination", "Basic + Probing + Elimination"];
  const presets = [
    { key: "simplify_sudoku_complete", plan: "10 cases x 2 solvers x 5 simplify values", solvers: ["CDCL, off", "DPLL, off"] },
    { key: "simplify_sudoku_local", plan: "50 cases x 2 solvers x 5 simplify values", solvers: ["WalkSAT, off", "ProbSAT, off"] },
  ];
  for (const preset of presets) {
    await page.goto(`/benchmarks/new?preset=${preset.key}`);
    const group = page.getByRole("group", { name: "Simplify the formula" });
    for (const label of ticks) {
      await expect(group.getByRole("checkbox", { name: label, exact: true })).toBeChecked();
    }
    await expect(page.getByText(preset.plan, { exact: true })).toBeVisible();
    for (const solver of preset.solvers) {
      await expect(page.getByText(solver, { exact: true })).toBeVisible();
    }
  }
});
