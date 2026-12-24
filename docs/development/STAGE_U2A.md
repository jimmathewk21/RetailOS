# Stage U2A inventory and advanced analytics workspaces

## Inventory

Choose a store to see total SKU balances, units on hand, positive low-stock balances and zero balances. The overview shows the SQLite read time and covers the selected store across all filters. Stock status compares counted units with the saved threshold. The product label indicates inactive catalog entries separately.

Search by SKU or product name, filter by category and status, and sort by SKU, name or quantity. The stock list shows 25 rows per page. A keyboard-accessible **View details** dialog shows the SKU, category, quantity, threshold, signed ledger total, movement count and last movement time. It displays a reconciliation result and the product's paged movement history. General movement history remains available on the inventory page.

Owners and assigned managers can record opening stock, receipts and signed adjustments and update thresholds for active stores. The forms reuse the stock-write API and its validation, request identifiers, audit events and guarded quantity changes.

## Analytics

Sales, Operations and Customers group the existing reports in the U1 shell. The scope shows requested dates and selected filters. Each report shows its actual inclusive UTC dates and the latest publication time. The workspace distinguishes first publication pending, stale published results, loading, request failure, empty data and insufficient history.

| KPI | Workspace presentation |
|---|---|
| Revenue | Monthly and paged daily net revenue with signed bars, order counts, gross profit and complete-month comparison when the prior period supports it |
| City and store sales | Leading cities by net revenue and city and store drill-down tables |
| Product performance | Leading products by net revenue, rankings by revenue and units, and category detail |
| Inventory turnover | Observed-history turnover and valuation, coverage days and published stock exceptions |
| Delivery performance | Completed and pending shipment counts and observed duration, on-time and overdue metrics |
| Seasonal demand | Monthly observed units with category and ranked product breakdowns |
| Customer acquisition | Monthly new and returning identified buyers with separate series |
| Historical customer value | Realized revenue, gross profit, average value, purchase frequency and repeat buyers in the report period |
| Market baskets | Actual unreversed orders, pair frequency, support, directional confidence and lift |

Chart rows expose exact values on hover and keyboard focus. Selecting a row keeps its values visible. Charts identify their units and the customer chart labels both series. The current drill-down table can be saved as a UTF-8 CSV with its dates, filters, rank limit and publication details. Exported values use the displayed precision. Text beginning with spreadsheet formula characters is prefixed with an apostrophe. Ranking limits and the active page of daily revenue apply to exports.

## API and authorization

- `GET /api/stores/{store_id}/inventory/workspace` returns an authorized store summary, available categories, matching count and sorted page. All reads share a SQLite snapshot. Sort choices use a fixed allowlist and filters use bound SQL parameters.
- `GET /api/stores/{store_id}/inventory/workspace/{product_id}` returns a store balance and its ledger aggregate. It checks store permission before looking up the product and returns 404 for an unstocked product in scope.
- Existing movement, stock-write, threshold and analytical routes retain their contracts. CSV is built in the renderer from the displayed rows of the authorized analytics response. There is no CSV API, schema migration or new dependency.

## Changed files

- `v2/backend/inventory.py` and `v2/tests/test_retail.py`
- `v2/ui/src/stock.tsx`, `v2/ui/src/analytics.tsx` and `v2/ui/src/workspace.css`
- `v2/desktop/smoke-window.cjs`
- `docs/development/PROJECT_STATUS.md`, `V2_ARCHITECTURE.md` and this stage record

## Verification

Run from `v2` on Windows with the project environment installed.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_retail.py -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
npm.cmd run build
$env:RETAILOS_SMOKE_SCREENSHOTS = Join-Path (Get-Location).Path 'release-builds/u2a-evidence'
npm.cmd run test:desktop
```

The resumed focused retail suite passed all five tests in 9.682 seconds. The complete V2 backend suite passed all 29 tests. The role fixture expects 11 units when Staff reads after the Manager's one-unit adjustment and 10 when Analyst reads after Staff's one-unit sale. Direct out-of-scope inventory workspace, detail and history requests returned HTTP 403.

The production TypeScript and Vite build passed. Vite reported 93.27 kB gzip JavaScript and 4.17 kB gzip CSS.

The final Windows Electron run passed all three disposable launches and verified that all listeners closed. It exercised receipt, signed adjustment, rejection of insufficient stock, threshold edits, name and SKU search, category and stock status filters, product movement history, and ledger reconciliation. It opened all nine KPI reports and checked daily and monthly periods, city/store/product scope, visible zero revenue, unavailable turnover, pending and stale publications, and recovery from an injected report error. It verified the U1 dashboard and navigation, keyboard focus, sticky shell, and persistence after backup and restore. The Analyst's downloaded store CSV contained its reporting dates and Demo Market's ₹257.50, with the other synthetic stores excluded. Direct cross-store requests were denied.

An initial desktop launch hit an AppContainer access check in the tool sandbox. Running the smoke outside that tool sandbox kept Electron's sandbox enabled. While resuming, the smoke harness was synchronized with asynchronous filter and report updates. The initial 1024 px Revenue capture exposed page-level table overflow. The final layout confines overflow to the table area and keeps the store selector readable against the dark banner.

### Screenshot evidence

The ignored directory `v2/release-builds/u2a-evidence/` contains 27 PNG captures. Each prefix below has captures at 1024 × 768, 1366 × 768 and 1920 × 1080. The desktop smoke checked page width at each viewport, and a separate check verified the PNG dimensions.

| Workspace | Filename prefixes |
|---|---|
| Inventory | `inventory-`, `inventory-detail-`, `inventory-empty-` |
| Analytics | `analytics-`, `analytics-revenue-`, `analytics-empty-` |
| U1 regression | `sign-in-`, `dashboard-`, `long-workspace-` |

### Git checkpoint

The checkpoint follows U1 commit `acd2509` on `retailos-v2-next`. Its commit subject is `feat(ui): enhance inventory and advanced analytics workspaces`. Ignore rules keep screenshot evidence and generated artifacts out of the commit. Only the owner pushes after acceptance.

## Limits and next checkpoint

Operational summaries use balances created through existing stock operations or threshold setup. Analytical availability depends on the latest warehouse publication and observed records. Shipment rows have no product link. CSV is limited to visible aggregate tables. Runtime performance benchmarking, installer qualification and the U2B synthetic data generator are deferred. The owner reviews U2A before work begins on U2B.
