# Stage U2B synthetic retail generator

## Workspace isolation

RetailOS resolves a primary data directory at startup. A fixed directory under it holds the synthetic workspace control file and two managed dataset slots. Each slot has its own SQLite and DuckDB databases. The backend takes an OS file lock across both modes for the sidecar lifetime. The selected slot must be marked ready and its SQLite analytical source identity must match its run identity. Sandbox backup, restore, CSV import, procurement and decision automation routes are unavailable. Primary workspace backup formats and schema versions are unchanged.

Workspace selection takes effect on a full desktop restart. If the sandbox account or dataset is unavailable, use `npm.cmd start -- --live-workspace` from `v2` to open the primary sign-in for one launch. In Data Hub, use **Keep current workspace on restart** to persist that selection. Each workspace authenticates against its own user database.

## Configuration and use

Open **Data Hub** as a primary owner, review the date range and scenario, and select **Preview volume**. The preview estimates shopping visits and bounds order lines. A visit becomes an order when stock can fulfill at least one line. Supply a sandbox owner username and password, then type **GENERATE** or **REPLACE**. A successful replacement creates a new sandbox owner and replaces the selectable dataset.

| Preset | Stores | Products | Customers | UTC days | Target visits per store per day |
|---|---:|---:|---:|---:|---:|
| Quick Demo | 2 | 30 | 100 | 30 | 10 |
| Business Simulation | 3 | 75 | 500 | 120 | 20 |
| Custom | 1–5 | 6–150 | 1–1,000 | 7–180 | 1–25 |

Choose complete historical UTC days between 2000 and yesterday. The seed can range from 0 to 2,147,483,647. The backend caps baseline visits at 9,000, actual visits at twice the baseline, and each order at four distinct lines. Balanced retail models routine replenishment. Supply disruption adds delayed replenishment and overstock for selected SKUs. The proposed ML Research preset exceeds the measured sizes and is unavailable.

After generation, select **Open synthetic sandbox on restart**, close RetailOS, and reopen it. Sign in with the new sandbox account. The synthetic badge is visible on sign-in and throughout the shell. Dashboard and Analytics start on the generated dates. In sandbox Data Hub, select **Open primary workspace on restart** to return, then sign in with the primary account. Existing fixed demos remain available.

## Deterministic generation

The normalized settings and generator version namespace business identities. The random seed drives product-specific prices and costs, store-specific popularity, complementary baskets, repeat and guest demand, weekday and seasonal effects, and shipment outcomes. Opening stock and receipts are posted through the inventory service. Sales and whole-order returns use existing order services with explicit historical times. Stock constrains checkout quantities. Paise values are snapped at sale time, including temporary promotional prices.

The generator writes daily store/product demand, lost demand, balances and promotion history to a separate local truth file. Existing analytics and prediction code read reconciled business facts through the normal warehouse, without the truth file. The worker checks source stock, chronology, orders and references before normal publication. A ready marker is installed only after publication and database closure. The previous slot remains selected during building, cancellation and failure.

Identical normalized settings and generator version reproduce historical business facts, including order and reversal identities, prices, dates, quantities, shipments and truth rows. Audit IDs and times, account hashes, publication checkpoints and database bytes can differ. All shoppers have fictional numbered names and blank contact details. Shipments use the existing delivery date validator. Returns are whole-order only. Retail discount, tax and payment workflows remain outside this stage.

## Lifecycle and access

An owner session is required for generator preview, start, cancel, workspace selection and metadata. The worker reports committed daily work from SQLite. Cancellation takes effect between transactions. An in-flight warehouse publication settles before cancellation completes. After an unclean shutdown, the next primary launch marks the unfinished job failed. A retry starts a fresh dataset.

Replacement stages into the unselected slot. The controller changes the selected dataset after source and warehouse reconciliation. The older slot stays until needed for a later replacement. Slot preparation refuses unknown files, symbolic links, junctions and hard-linked files. The backend derives all paths from the existing data directory and fixed slot names.

There is no schema migration. A sandbox-specific SQLite source identifier binds the ready run to its database and prevents synthetic backup restoration into the primary workspace. Primary backup format and validation still apply. Sandbox sessions, business data, models and truth are separate. Scheduled automation, procurement, backup/restore and CSV ingestion are unavailable in the sandbox. External messaging is absent. Any model results from generated data concern this simulated dataset.

## Verification

Run from `v2` with the project dependencies installed.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_synthetic.py -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
npm.cmd run build
npm.cmd run test:desktop -- --retail-only
$env:RETAILOS_SMOKE_SCREENSHOTS = Join-Path (Get-Location).Path 'release-builds/u2b-evidence'
npm.cmd run test:desktop -- --synthetic-only
```

Focused tests passed **5/5** in **30.510 s**. They checked replay-equivalent orders, movements, shipments and truth rows, changed seeds, volume limits, exclusive startup, invalid paths and links, role scope, inventory and monetary reconciliation, publication, cancellation, interruption and preservation of the previous dataset on failure.

The complete V2 backend suite passed **34/34** in **95.557 s**. TypeScript and the production Vite build passed. The final retail Electron run passed three launches, including fixed demos, import, role scope, analytics, prediction, procurement and backup/restore. All three listeners closed. Installer and legacy tests were outside this checkpoint.

### Measured workloads

Single local observations, generator version 1, seed 173, **Supply disruption**. The test laptop ran Windows 11 build 26300 with an Intel Core i5-13450HX, 15.69 GiB RAM, Python 3.12.10 and Node 24.16.0. Generation time includes source reconciliation. Publication uses the normal reconciled warehouse pipeline. Runtime memory and CPU peaks were unmeasured.

| Input | Visits | Orders | Sale lines | Reversals | Stock movements | Shipments | Generation | Publication | SQLite | DuckDB | Truth |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Quick, Oct 1–30 2025 | 614 | 611 | 1,523 | 9 | 1,715 | 8 | 0.879 s | 0.657 s | 2,793,472 B | 6,041,600 B | 526,918 B |
| Business, Aug 1–Nov 28 2025 | 6,201 | 6,182 | 16,231 | 162 | 18,300 | 51 | 9.276 s | 6.447 s | 24,784,896 B | 10,760,192 B | 7,901,342 B |

Quick net revenue and gross profit were ₹2,87,278.10 and ₹1,04,782.62. Business net revenue and gross profit were ₹30,66,885.10 and ₹11,33,152.12. All 60 Quick balances and 225 Business balances matched their ledgers. Quick recorded 100 unmet units and Business recorded 870.

### Desktop evidence

The final four-launch synthetic workflow passed on Windows. It previewed volume, observed committed-day progress, published a Business Simulation dataset, authenticated in the sandbox, checked the dashboard and product ledger, viewed all nine KPI reports, and trained the existing predictive model. The dataset and model were present after restart. A fourth launch returned to the primary account and checked store, catalog, stock and users. All four listeners closed.

Screenshots are under the ignored directory `v2/release-builds/u2b-evidence/`. The five prefixes are `synthetic-configuration`, `synthetic-result`, `synthetic-dashboard`, `synthetic-inventory` and `synthetic-analytics`, each captured at 1024 × 768, 1366 × 768 and 1920 × 1080. The desktop harness checked viewport overflow and the PNG dimensions were verified separately.

## Changed files and checkpoint

- Backend: `__main__.py`, `accounts.py`, `app.py`, `catalog.py`, `ingestion.py`, `inventory.py`, `orders.py`, `recovery.py`, `synthetic.py`, `synthetic_jobs.py`, and `synthetic_workspace.py`.
- Renderer: `analytics.tsx`, `api.ts`, `dashboard.tsx`, `data-hub.tsx`, `main.tsx`, `synthetic.tsx`, and `workspace.css`.
- Desktop and tests: `desktop/workspace.cjs`, `desktop/smoke.cjs`, `desktop/smoke-window.cjs`, `desktop/synthetic-smoke.cjs`, and `tests/test_synthetic.py`.
- Documentation: `PROJECT_STATUS.md`, `V2_ARCHITECTURE.md`, and this record.

Branch `retailos-v2-next` started clean at `8a0baf0` with zero divergence after fetching origin. The local checkpoint subject is `feat(data): add isolated deterministic retail data generator`. Only the owner pushes. After owner acceptance, U3 is the next checkpoint. Installer packaging, release qualification, POS expansion, new models and distributed operation are deferred.
