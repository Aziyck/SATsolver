// Screenshot pages of a running WizSAT server, to check a UI change by eye.
//   node e2e/screenshot.mjs [--dark] <base-url> <out-dir> <path-or-hash>...
// Run from frontend/. Waits until the server answers, writes one PNG per path
// (1440x900, full page, like the e2e suite) and prints the files it wrote.
// A path is "/jobs" (the app routes by path, so a "#..." target loads "/");
// the server must already run (frontend/AGENTS.md says how).
import fs from "node:fs";
import path from "node:path";
import { chromium } from "@playwright/test"; // the version the e2e suite pins

const args = process.argv.slice(2);
const dark = args.includes("--dark");
const [base, outDir, ...targets] = args.filter((a) => a !== "--dark");
if (!/^https?:\/\//.test(base ?? "") || !outDir || targets.length === 0) {
  console.error("usage: node e2e/screenshot.mjs [--dark] <http://host:port> <out-dir> <path>...");
  process.exit(2);
}

const root = base.replace(/\/+$/, "");
const deadline = Date.now() + 60_000;
for (;;) {
  try {
    if ((await fetch(`${root}/api/health`, { signal: AbortSignal.timeout(2000) })).ok) break;
  } catch {
    // not listening yet, or a stuck answer: retry until the deadline
  }
  if (Date.now() > deadline) {
    console.error(`no answer from ${root}/api/health after 60 s`);
    process.exit(1);
  }
  await new Promise((r) => setTimeout(r, 250));
}

fs.mkdirSync(outDir, { recursive: true });
const browser = await chromium.launch();
try {
  const page = await browser.newPage({
    viewport: { width: 1440, height: 900 },
    colorScheme: dark ? "dark" : "light",
  });
  for (const [i, target] of targets.entries()) {
    await page.goto(`${root}${target.startsWith("/") ? "" : "/"}${target}`, { waitUntil: "networkidle" });
    // ECharts animates for about 1 s after the data arrives; shoot the finished chart.
    await page.waitForTimeout(1500);
    const name = target.replace(/[^A-Za-z0-9]+/g, "-").replace(/^-|-$/g, "") || "home";
    const file = path.resolve(outDir, `${String(i + 1).padStart(2, "0")}-${name}${dark ? "-dark" : ""}.png`);
    await page.screenshot({ path: file, fullPage: true });
    console.log(file);
  }
} finally {
  await browser.close();
}
