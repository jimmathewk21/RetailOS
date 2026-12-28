# Stage N3 network operations and consolidated analytics

N3 follows the local N2 checkpoint `77c1924`. The Master **Network** page is owner-only. It shows registered Stores, enrollment and revocation, last authenticated contact, last successful synchronization, reported pending counts, blocked events, catalog revisions and warehouse publication. Select a Store to review accepted stock balances and payment totals, or open published Analytics with that Store selected. The operational totals reflect facts Master has accepted. Date-filtered financial reports use the last reconciled publication.

Use **Overview** on Master for consolidated sales and inventory and **Analytics** for date, store, city, product and category reporting with scoped CSV export. Store-assigned Master roles see only their authorized Stores and assigned catalog options. Guest checkout supports the existing market basket report. Delivery, acquisition and identified-customer value require records that Stores do not synchronize, so those reports are marked unavailable. Master inventory publication uses the active products in each Store's acknowledged catalog revision. Schema 11 remains in place. DuckDB repopulates its derived catalog assignments at the next publication.

Store **Overview** shows the assigned organization and Store, bootstrap readiness, last Master contact, pending and acknowledged events, last successful exchange and errors. Local owners and checkout-authorized users can trigger synchronization. Enrollment, trust configuration and the explicit connection check stay owner-only. After bootstrap, Store checkout, receipts and inventory continue when Master is unreachable.

Contact states reflect last authenticated contact on the current clock. Online means within 10 seconds, recently seen means within 120 seconds and stale means older. Unknown means there is no recorded contact. Pending counts reflect the last device report. Warehouse publication is independent of device contact and the receipt of operational events. Revocation prevents subsequent Master acceptance when the device next authenticates. Preserve the original Store workspace and Windows account for reconciliation. [N2 recovery and scope](STAGE_N2.md#run-and-operate)

Launch on Windows from `v2` with `npm.cmd run build` followed by `npm.cmd start` in each configured PowerShell session. Use the [Master and Store environment blocks](STAGE_N1.md#start-the-runtimes) and [N2 catalog setup](STAGE_N2.md#run-and-operate). Give each runtime a dedicated directory. Keep physical LAN, installer qualification, replacement devices, key rotation and network recovery for separate acceptance.

## Integrated verification

Run in `v2` with the project Windows Python virtual environment and OpenSSL on PATH.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_network.py
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_sync.py
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
npm.cmd run build
$env:RETAILOS_SMOKE_SCREENSHOTS = Join-Path (Get-Location).Path 'release-builds/n3-evidence'
npm.cmd run test:desktop -- --network-only
$env:RETAILOS_SMOKE_SCREENSHOTS = ''
npm.cmd run test:desktop
```

- **Recovered backend acceptance:** The full suite finished with **42 tests passed in 137.954 s**. It includes all three N1 regressions and the complete N2/N3 synchronization fixture with a Master and two Store processes over verified loopback TLS and Windows DPAPI. N2's separate gate passed three N1 tests and one integration test. [N2 acceptance](STAGE_N2.md#acceptance)
- **Recovered synchronization measurements:** The final regression observed **498.3 ms** for enrollment, catalog bootstrap and acknowledgment across both Stores, and **1172.2 ms** for the restart and replay path through acknowledgment by both Stores. The latter includes Store process startup. These are single same-machine fixture measurements. The fixture verified offline checkout, payments, receipts and adjustments, outbox rollback, restart, committed-prefix delivery, lost acknowledgment, duplicate and conflicting IDs, version and payload rejection, scope checks and revocation. Master reconciled two payments totaling 3,150 paise. Published net revenue and gross profit were 3,150 and 1,600 paise, then 700 and 500 paise after Store A's reversal. At reversal reconciliation, Master stock matched the Stores at 7 tea, 3 soap and 7 rice. Store B's post-revocation offline sale stayed queued locally. The same-day report checked inventory turnover, product and Store ranking, seasonal demand, basket pairs and unavailable metrics.
- **Recovered Electron acceptance:** Four network launches passed in **12.842 s** and seven Standalone launches passed. The network workflow exercised real TLS enrollment, bootstrap, checkout, Store drill-down, scoped Analytics and CSV, restart, revocation and listener shutdown. The Standalone workflow verified U3 checkout and receipt persistence, recovery, and U2B synthetic isolation. Two earlier smoke attempts exposed timing assumptions around rendering the checkout button and refreshing the Store row. The successful fixture waits for those controls to render and exercises the same workflows.
- **Newly executed at closure:** The production TypeScript/Vite build passed again. The generated asset names matched the build used for Electron. The repository fetch confirmed the published N1 and local N2 checkpoints. The backend, three-runtime and Electron results were reused because the tested source was unchanged. Logs are under ignored `v2/.cache/` as `n3-backend.log`, `n3-desktop-network.log` and `n3-desktop-standalone.log`.
- **Screenshots:** Visually checked four fixture PNGs in ignored `v2/release-builds/n3-evidence/`. The network, Store and Store drill-down are at 1366 × 768. The consolidated dashboard is at 1920 × 1080. Captures show fictional data.

## Changed files

- Backend under `v2/backend/`: `analytics.py`, `app.py`, `catalog.py`, `network_admin.py`, `network_reporting.py`, `warehouse.py`.
- Renderer under `v2/ui/src/`: `analytics.tsx`, `dashboard.tsx`, `main.tsx`, `network.tsx`, `pos-cart.tsx`, `retail-shared.tsx`, `sales.tsx`, `workspace.css`.
- Verification: `v2/tests/test_sync.py`, `v2/desktop/network-smoke.cjs`, `v2/desktop/network-window.cjs`, `v2/desktop/smoke-window.cjs`.
- Documentation: `STAGE_N3.md`, `NETWORK_ARCHITECTURE.md`, `PROJECT_STATUS.md`, `V2_ARCHITECTURE.md`.

Local checkpoint message is `feat(network): add network operations dashboard and consolidated reporting`. The next checkpoint is owner acceptance and publication of N2 and N3.
