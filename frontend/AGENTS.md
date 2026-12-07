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
- To take screenshots of a ref in one command, run from the repository root:
  `python scripts/screenshots.py shoot [--dark] <main|HEAD> <out-dir> <path>...`.
  It builds that ref (`main` in a temporary `git worktree` that links this
  `frontend/node_modules`), serves it on a free port and a temporary data
  dir, writes the PNGs and stops the server and removes the worktree. Use
  `main` for the "before" shots of a pull request and `HEAD` for the "after"
  shots. `main` means the commit where this branch left `origin/main`,
  fetched first, so the shots differ only by this branch. A ref with another
  `package-lock.json` gets its own `npm ci` instead of the link. `python scripts/screenshots.py print <issue> <what>=<path>...`
  prints the pull request's `## Screenshots` section from the committed
  `docs/images/<issue>-<what>-before.png` and `-after.png` files.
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
