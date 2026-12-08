# Rules for `frontend/`

- Server data goes through React Query (`api/queries.ts`); live updates patch
  the cache in `api/live.ts`. Per-browser preferences go through
  `lib/storage.ts` (localStorage, wrapped in try/catch).
- Keep `api/types.ts` in sync with the JSON the API returns.
  `tests/test_wire_samples.py` records real payloads in
  `api/wireSamples.ts`, where `npm run typecheck` checks each against its
  type, missing and unknown fields alike (except inside values typed `any` or
  `Record<string, unknown>`). After a deliberate payload change,
  run that test with `WIZSAT_RECORD_GOLDEN=1`, then fix `types.ts`.
- Charts follow the dataviz rules already in `lib/palette.ts` and
  `components/charts/`: fixed categorical order, one y-axis (use facets
  instead of a second axis), a table view next to every chart, status colors
  only for statuses, text never in series colors.
- Pure logic lives in `lib/` with vitest tests, one `lib/<module>.test.ts`
  per module, beside it; components stay thin.
  Component tests render through `renderWithApp()` (`src/test/render.tsx`)
  and use Testing Library queries.
- `npm run lint` (ESLint: React's hook rules, typescript-eslint recommended)
  fails on warnings too. Mark a deliberate exception on its line,
  `// eslint-disable-next-line <rule> -- <why>`; the rules turned off in
  `eslint.config.js` say why there.
- Parameter fields and statistic keys come from `GET /api/catalog`; never
  declare one here (root `AGENTS.md`, "Rules that hold everywhere").
- For the shots of a pull request, run from the repository root:
  `python scripts/screenshots.py pair [--dark] [--setup <file.json>] [--script <file.mjs>] <issue> <what>=<path>...`.
  It shoots `main` (the commit where this branch left `origin/main`, fetched
  first) and `HEAD` (the working tree) with the same paths and setup, saves
  `docs/images/<issue>-<what>-before.png` and `-after.png`, commits only
  those files, and prints the `## Screenshots` section. Paste it unchanged.
  It also prints the size of each image. Open an image only when a size or
  a flag looks wrong. A pair with the same bytes is flagged and left out
  (its images of an earlier run are deleted): the page shows no change, or
  the address is wrong. When no pair is left, the command ends with an error. When the change is truly not visible, write
  `No visible change: <reason>` under `## Screenshots` instead; the "Pull
  request check" accepts it and prints the reason. A page whose numbers
  change on each run (times) never gives a pair with the same bytes.
- A page that needs data: `--setup` names a JSON list of API steps that run
  on each server before the shots, `{"post": "/api/jobs", "body": {...}}`,
  `{"wait": <job id>}` (until it is `done`; an error when it fails) and
  `{"delete": "/api/jobs/<id>"}`. A fresh data dir gives the first job the id 1.
  `scripts/screenshot_setups/finished_benchmark.json` makes a finished
  benchmark, so `<what>=/benchmarks/1` shows its results page. A page that
  needs clicks: `--script` runs your Playwright script in place of
  `e2e/screenshot.mjs`, with the same arguments, and it writes `01-...png`,
  `02-...png` in the order of the paths. Copy `e2e/screenshot.mjs` into
  `frontend/e2e/` and add the clicks, so that it imports the pinned Playwright.
- The builds are kept. The build of a commit other than `HEAD` goes to
  `wizsat-screenshot-builds/<commit>` in the clone's shared git folder
  (`git rev-parse --git-common-dir`), so every worktree of the clone reuses
  it, and a second run on the same `main` commit builds nothing. The newest
  five stay; a build used in the last hour is never removed. The build of
  `HEAD` is skipped when `frontend/dist` is fresh (the check of
  `python -m sat_web`). A ref with another `package-lock.json` gets its own
  `npm ci` instead of the link to this `frontend/node_modules`.
- `python scripts/screenshots.py shoot [options] <main|HEAD|ref> <out-dir> <path>...`
  takes the shots of one ref into a folder (the "before" shots at the start
  of an item). `python scripts/screenshots.py print <issue> <what>=<path>...`
  prints the section again from the committed images.
- To check a UI change by eye against a server you started yourself, start
  it on a temp data dir
  (`--skip-build --no-browser --strict-port`, after `npm run build`), then
  run from `frontend/`:
  `node e2e/screenshot.mjs [--dark] <base-url> <out-dir> <path>...`. It waits
  for the server, writes one 1440x900 PNG per path (`/`, `/jobs`; the app
  routes by path, not hash) and prints the files; open them to look. Git
  Bash rewrites an argument that starts with `/`: set `MSYS_NO_PATHCONV=1`
  there. To click through a flow first, copy the script: it shows how to
  import the pinned Playwright (`@playwright/test`, run from `frontend/`).
- An e2e test that depends on timing (playback, animation, polling,
  debounce) is new or changed: before the pull request, run it with
  `npx playwright test <spec> -g "<name>" --repeat-each 20` and give the
  result in the pull request body. Three passes of a flaky test prove
  nothing (#191 passed three runs, then failed on `main`).
