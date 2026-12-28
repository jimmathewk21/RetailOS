# Stage U1 application shell and executive dashboard

U1 replaces the status-first overview with published business metrics, preserves the local health check, and adds an always-available header and collapsible, keyboard-focusable navigation. The previous sign-in card becomes a photographic split layout. Workspaces share surface, form, table and focus styling without changing their routes or transactional behavior.

The dashboard shows signed net revenue, gross profit, posted order count and posted-order average from the existing analytics snapshot. Users with analytics access select a reporting period and an authorized store. Dates are inclusive UTC days. Inventory is the last warehouse snapshot for the selected store, regardless of sales period. Pending proposals and up to three recent unread alerts are separate scoped views across the user's authorized stores. Pending warehouse updates are explicitly labeled. Staff use the operational overview and order shortcut. A missing publication, empty sales selection, unloaded request, and failed request each have their own states. Daily amounts are available in a table next to the trend.

## Retail photograph

`v2/ui/src/retail-interior.jpg` is an original 1672 × 941 photorealistic image generated for RetailOS with built-in OpenAI ImageGen, then encoded as JPEG quality 82. The 286,922-byte file is bundled locally. No third-party stock image or asset-specific license was used. The repository README identifies the project as MIT licensed.

Generation prompt

> Photorealistic-natural architectural editorial photograph, wide landscape. A modern premium supermarket interior with orderly shelves, a warm produce display, natural wooden fixtures, emerald green accents and softly lit ceiling strips. Deep perspective with a well-lit aisle and visible realistic retail objects concentrated to the right and center, naturally darker on the left for a separate white text overlay. Contemporary but believable, rich restrained colors, clean photographic detail, no people, no text, no logos, no graphics or interface.

## Files

- UI implementation in `v2/ui/src/main.tsx`, `dashboard.tsx`, `analytics.tsx`, `workspace.css`, and `retail-interior.jpg`.
- Desktop workflow and viewport verification in `v2/desktop/smoke-window.cjs` and `v2/desktop/smoke.cjs`.
- Checkpoint and architecture in `docs/development/PROJECT_STATUS.md`, `V2_ARCHITECTURE.md`, and this document.

## Verification

From `v2`, run `npm.cmd run build`, `npm.cmd run test:desktop`, and `.\.venv\Scripts\python.exe -m unittest discover -s tests -v`. Set `RETAILOS_SMOKE_SCREENSHOTS` to an absolute output directory when running the desktop smoke to capture the sign-in page, populated dashboard and a scrolled predictive workspace at all three requested viewport sizes. Local evidence is under `v2/release-builds/u1-evidence/`.

- Backend regression passed all 28 tests in 65.248 seconds. TypeScript and the production Vite build passed.
- The Windows Electron smoke passed all three disposable launches. It checked an unpublished dashboard, populated authorized totals, the staff overview, manager and analyst store scope, a controlled analytics failure and retry, sidebar collapse, Tab focus, long-page scrolling, and existing retail, analytics, procurement, transfer and recovery workflows. All listeners closed.
- Nine renderer screenshots cover each combination of sign-in, dashboard and long workspace at 1024 × 768, 1366 × 768 and 1920 × 1080. Viewport assertions reject horizontal overflow. Screenshots were taken with synthetic data and empty credential fields.

The screenshot harness briefly displays its disposable test window for reliable Windows compositor capture. An initial hidden-window capture timed out. A wide-viewport inspection also found an inherited content width cap, which was adjusted and verified with the final build and capture run. The installed V2.0.0 release and installer were outside this verification. Legacy audit and installer tests were skipped.
