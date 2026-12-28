# RetailOS V2 2.0.0 Windows release candidate

This record applies to the original 2.0.0 build. The separate 2.1 preview candidate uses a different Windows app identity and workspace. [Preview installation and qualification](STAGE_R.md)

## Install and start

1. Use a Windows x64 PC. Close any running RetailOS window and back up an existing V2 workspace before upgrading.
2. Use `RetailOS-Setup-2.0.0-x64.exe` from the release candidate build below. Verify the SHA-256 with `Get-FileHash -Algorithm SHA256 -LiteralPath 'C:\path\to\RetailOS-Setup-2.0.0-x64.exe'`.
3. Run the setup and choose the installation directory. Setup installs for the current user and creates **Start → RetailOS**. The app includes its runtimes and requires no separately installed Python, Node.js, npm, Git, or VS Code.
4. Open RetailOS. On a fresh workspace, create an owner with a password of at least 12 characters. In **Account**, generate and store an offline recovery credential. Save a backup from **Backups** before making significant changes to your workspace.

The installer is unsigned, so Windows SmartScreen may warn or policy may prevent installation. Compare the file against a checksum supplied by the owner. Uninstall through **Settings → Apps → Installed apps → RetailOS**. The application files and Start Menu shortcut are removed. Business data, backups, and diagnostics remain under `%LOCALAPPDATA%\RetailOS\v2`.

### Verified local artifact

| Item | Value |
|---|---|
| File | `RetailOS-Setup-2.0.0-x64.exe` |
| Location in repository | `v2/release-builds/20261223-091518-c5ee7622/artifacts/RetailOS-Setup-2.0.0-x64.exe` |
| Size | 151,916,489 bytes |
| SHA-256 | `0a95bc9fbe80fc98d79fcf8a5e21fff2a842d11f9eef59e8e9476f39dad53c99` |

## Use the workspace

| Task | Where to start |
|---|---|
| Accounts and permissions | **Users** for an owner to create accounts and assign stores. Managers can manage operations and procurement in assigned stores. Staff can post sales within scope. Analysts have scoped read access. |
| Retail operations | Create stores, products, and customers, record incoming stock in **Inventory**, and post one or more items in **Orders**. View movement and order history. Whole-order reversal restores the recorded quantities. |
| Import and publish | In **Data Hub**, select a CSV dataset, preview validation and duplicates, confirm accepted rows, and synchronize the warehouse. |
| Analytics | Review freshness, filter by date and scope, and explore the nine categories. Missing data is shown as unavailable. |
| Predictive intelligence | In a disposable workspace, open **AI**, load the predictive demo, publish the source, and train. Review coverage, forecast, stockout risk, and recommendations. |
| Approvals and procurement | In **Decision Centre**, an owner or scoped manager creates, reviews, and explicitly executes a replenishment proposal. Receive the whole purchase order to add stock. An owner can approve and execute an immediate internal transfer. |
| Offline recovery | On the sign-in screen, choose **Recover owner account** and supply its unused credential. Set a replacement password and sign in again. Generate a fresh recovery credential after use. |
| Backup and restore | An owner downloads a ZIP from **Backups**. Select a trusted backup and type **RESTORE** to schedule it. Reopen RetailOS, sign in with an owner account from the backup, and verify balances. Keep ZIPs private because they contain unencrypted business data. |

[Retail operations](V2_ARCHITECTURE.md#retail-operations) · [Data Hub](V2_ARCHITECTURE.md#data-hub) · [Analytics](V2_ARCHITECTURE.md#analytics) · [Predictive intelligence](V2_ARCHITECTURE.md#predictive-intelligence) · [Decision Centre demo](V2_ARCHITECTURE.md#decision-centre) · [Workspace recovery](V2_ARCHITECTURE.md#workspace-recovery)

### Try the candidate in a separate workspace

Set an absolute, unused `RETAILOS_DATA_DIR` before launching the installed executable. For the default per-user installation on Windows PowerShell:

```powershell
$env:RETAILOS_DATA_DIR = Join-Path $env:TEMP ('RetailOS acceptance ' + [guid]::NewGuid().ToString('N'))
& "$env:LOCALAPPDATA\Programs\RetailOS\RetailOS.exe"
```

Use the selected installation directory if you chose a custom location. Enroll a test owner. Load demonstration data, record a stock receipt, and post a sale. Publish from Data Hub and check Analytics. Run the Decision Centre demo, create a backup, and restore it in the disposable workspace. Reopen the app to check persistence. Launch from Start Menu for your ordinary workspace.

## Troubleshooting

- **Workspace unavailable or startup failure.** Close other RetailOS instances using the workspace and check free space and access to the data directory. In that workspace, review `backend.log` and `desktop-profile\desktop.log`.
- **Reports or recommendations are stale.** Publish from Data Hub. Retrain in AI when the source changes. If an approval is superseded, review the updated recommendation and prepare a new proposal.
- **Recovery credential or password unavailable.** Ask another active owner if present. Recovery requires a previously issued, unused credential for an active owner. Retain backup passwords and credentials separately from backup files.
- **Restore cannot be applied.** Check that the ZIP is intact and came from this release's schema. The previous workspace is retained when a restore is rejected or rolled back. A startup restore leaves a `pre-restore-*.zip` safety copy in the workspace.

## Build and verify the installer

Use a Windows x64 developer machine with the existing project Python 3.12 and Node.js toolchain. From `v2`:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1
npm.cmd run build:windows
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\verify-windows.ps1 -Installer '<absolute installer path>'
```

The build prints the path, byte count, and hash and writes them to `installer.json`. The verification script refuses to install over an existing RetailOS registration or shortcut. A separate `-Executable '<path to win-unpacked\RetailOS.exe>' -MeasureBusiness` run exercises the packaged app and captures timings without performing an installation.

## Verification and performance

On December 23, 2026, the complete backend regression suite passed **28 tests** using the exact bundled Python runtime and backend files. This covered all nine KPI categories, role/store restrictions, one-time recovery and session revocation, unsafe or corrupt archives, restore rollback, procurement and receipts, atomic transfer and warehouse reconciliation. The legacy audit suite was skipped.

The production frontend build and the three-launch Electron acceptance passed at 1,024 × 720. The workflow posted a ₹257.50 two-line order, deducted two units of tea and one of soap, previewed an invalid and a duplicate CSV row, and confirmed the valid row. Purchase execution held inventory steady until a two-unit ₹130 receipt. A Coast-to-Hill transfer moved two units with no change in combined stock. The desktop workflow downloaded and restored an actual backup ZIP on restart. Business balances and receipts survived. A store created after the backup was absent. All three listeners closed. Native Windows accessibility controls separately exercised the packaged executable's enrollment, login, publication and training workflow. The full transaction workflow ran in the Electron smoke launcher using the matching compiled renderer, while the bundled backend suite independently checked the packaged services.

The verified installer was installed and uninstalled locally in a disposable path with spaces and non-ASCII characters. The installed executable ran with only Windows directories on PATH and used the bundled Python process. Both launches preserved the data directory and released the listener. The package fuses disabled RunAsNode, Node options and inspect flags, and extra file privileges. It required ASAR and enabled ASAR integrity validation. Installer signature status was `NotSigned`. No independent clean-machine run was performed. A duplicate invocation emitted a Chromium cache warning during testing and the second process exited without starting a competing backend.

### Observed timings

Windows 11 build 26300 on an Intel Core i5-13450HX laptop with approximately 16 GiB RAM. These are single local observations from disposable synthetic workspaces. Fresh means the first launch of the tested workspace. The laptop was already running. UI timings include renderer work and 100 ms polling.

| Measurement | Result |
|---|---:|
| Installed cold and warm launch to visible window | 15.436 s / 2.104 s |
| Installed cold and warm launch to backend readiness | 14.871 s / 1.863 s |
| Local analytics HTTP latency after one warm-up | 153.3 ms median, 141.0–186.5 ms across seven requests |
| Packaged analytics publication and report rendering | 381 ms |
| Packaged predictive source publication | 256 ms |
| Packaged model training and result rendering | 1.769 s |
| Installed process-tree working set, fresh and warm | 933,322,752 / 487,886,848 bytes |
| Installed shutdown and listener release, fresh and warm | 2.498 s / 2.361 s |
| Installer / installed application | 151,916,489 / 459,240,796 bytes |

The HTTP sample used the seven-order, four-month analytics fixture. The packaged UI run published the analytics fixture and two 175-day predictive series alongside the opening-stock demo. The working set sums the desktop process and its direct children and can count shared pages more than once.

From `v2`, use `npm.cmd run build` and `npm.cmd run test:desktop` for the frontend and Electron workflow. Set `$bundle` to the absolute path of `win-unpacked\resources\runtime\python\python.exe` from the same build to reproduce the packaged backend checks:

```powershell
& $bundle -B -m unittest discover -s tests -v
& $bundle -B -c "import sys, runpy; sys.path.insert(0,'tests'); runpy.run_module('measure_analytics',run_name='__main__')"
```

## Release notes and scope

Version 2.0.0 brings the original project into a local Windows workflow with authenticated retail transactions, CSV validation and warehouse publication, nine KPI categories, forecast and stockout models, and explicit approval and execution. It adds offline owner recovery, verified workspace backups, and a standalone installer. SQLite is authoritative. DuckDB is rebuilt after restore, and derived dimension history restarts at that point.

The original requirements below follow the baseline traceability audit and the accelerated V2 roadmap. The Windows candidate covers the scoped workflow and leaves some original requirements deferred. [Original requirement audit](STAGE_0D_STATIC_AUDIT.md#original-requirement-traceability)

| Original or roadmap requirement | Status | V2 scope |
|---|---|---|
| Batch pipeline, data quality, deduplication, required fields, and validation (1, 5–7, 30, 33) | Implemented and verified | Preview and confirm CSV imports. Invalid, repeated, or conflicting records cannot silently overwrite accepted data. Job and row outcomes are retained. |
| Automatic source retries and adaptive schema evolution (3–4) | Deferred | Transactional retry and idempotent confirmation support operator reattempts. Schemas are versioned and explicit. |
| Near-real-time ingestion (2) | Implemented with limitations | Retail writes commit immediately to SQLite. Timed or manual publication updates analytics. External streaming ingestion is deferred. |
| Warehouse stars, facts, dimensions, optimized storage and dataset (9–16, 31) | Implemented and verified | DuckDB stores sales, inventory, and shipments with product, store, customer, and date dimensions. Deterministic datasets verify results. |
| Historical dimensions (8) | Implemented with limitations | Publication records observed changes. It cannot reconstruct history before observation or across a rebuild from a workspace backup. |
| Partitioning and Parquet ingestion, export, and storage (17) | Deferred | Local snapshots use DuckDB tables. Parquet partitioning and interchange were excluded from release qualification. |
| Historical sales backfill and incremental publication | Deferred | Current sales imports use transactional posting. Warehouse publication reconciles a full snapshot. |
| Sensitive access, architecture, storage/security, analytics scripts, and interactive dashboard (18, 29, 32, 34–35) | Implemented and verified | Loopback desktop, scoped access, architecture guide, parameterized analytical queries, freshness and interactive filters. |
| All nine KPIs (19–28) | Implemented and verified | Daily and monthly revenue, city/store sales, top products, inventory turnover, delivery, observed seasonal demand, acquisition, historical customer value, and order-level baskets. Inventory valuation requires evidenced costs. |
| Forecasting, stockout risk, and recommendation evidence | Implemented with limitations | Deterministic temporal evaluation and labeled fallbacks use synthetic data. Independent real-world model evaluation is deferred. |
| Approved procurement, transfers, receipts, and reversals | Implemented with limitations | Durable transactional receipts and immediate internal transfers. Partial purchase receipts, partial sales returns, and physical dispatch tracking are deferred. |
| Automation and external notifications | Implemented with limitations | Automation creates proposals and scoped in-app alerts. External notifications and supplier transmission are deferred. |
| Windows installer, offline recovery, backup and restore | Implemented and verified | Local Windows x64 package. Backups are limited to this schema and a 128 MiB SQLite database. Independent clean-machine qualification remains pending. |
| macOS packaging | Not applicable to the current Windows release | No macOS installer was built. |

## Owner release checklist

Verify the hash on an independent Windows x64 machine and test an install, owner enrollment, demo sale, restart, and uninstall with a disposable workspace. Review the known limitations and accept the release candidate. After acceptance, the owner can push the branch, create the final version tag for the accepted commit, and publish the installer and SHA-256 with the release notes. Record a replacement checksum if code signing or rebuilding changes the binary.
