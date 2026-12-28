# RetailOS V2 foundation

## Run on Windows

Development requires Python 3.12 x64 and Node.js 24 LTS with npm. From the repository root:

```powershell
cd v2
.\setup.ps1
npm.cmd start
```

Setup installs wheels into `.venv`, installs the npm lock with lifecycle scripts disabled, downloads the matching Electron binary with the package's bundled checksums, and compiles the React UI. Setup requires internet access. Subsequent launches use local files. Close the window to shut down, or run `npm.cmd run stop` from another terminal in `v2`. After editing the UI, run `npm.cmd run build` and relaunch. The installable release is scheduled for H.

For a fresh Standalone or Master account, provision the workspace's owner setup code before launch. Choose a unique username and a password of at least 12 characters. Open **Stores** to manage locations and **Users** to assign accounts a role and store access. Use **Account** to change your password. [RC2 owner setup](STAGE_P.md#preview-installation-and-owner-setup)

For a demonstration, start in a dedicated data directory by setting `RETAILOS_DATA_DIR` to an absolute path before `npm.cmd start`. Sign in as owner, then select **Overview → Load demonstration data**. This explicitly adds one synthetic store, three products, one customer and 30 total units of opening stock. A second invocation leaves the data as it is.

To run diagnostics without Electron, use `.\.venv\Scripts\python.exe -m backend` and stop it with Ctrl+C. Its JSON startup line reports the bound loopback port. Standalone launch supports health and readiness. Enrollment and authenticated APIs require the managed desktop connection. Development diagnostics and structured lifecycle/error events go to stderr.

| Setting | Default and meaning |
|---|---|
| `RETAILOS_DATA_DIR` | Absolute directory. Defaults to `%LOCALAPPDATA%\RetailOS\v2` on Windows. Contains `operations.sqlite3`, its WAL files and `analytics.duckdb`. Use a separate directory for experiments. |
| `RETAILOS_PORT` | Integer 0–65535. Zero lets the OS assign a free port. The service binds IPv4 loopback only. |

## Windows distribution

The 2.1 preview configuration gives the installer a separate app identity and uses explicit launch profiles and dedicated data directories. [Preview setup and qualification](STAGE_R.md)

From the prepared `v2` build environment, run `npm.cmd run build:windows`. Electron Builder packages the application entry points in ASAR, includes the compiled React renderer and a hash-verified CPython 3.14.11 x64 embeddable runtime, then builds an unsigned per-user NSIS installer. The build stages only backend Python modules and locked runtime wheels. V2's Python dependency lock and the original application's locks remain unchanged. The installer build dependencies are pinned in V2's npm lock.

The app runs from its installed resources with a direct, loopback-only bundled backend and a per-launch desktop key. It uses `%LOCALAPPDATA%\RetailOS\v2` for business data, with `desktop-profile` for Electron state. The developer and packaged launches use the same default business database path. Close the running app before using another launcher or upgrading. The installer keeps this data directory and does not require system Python or Node.js. The app disables production DevTools and unused Electron fuses and validates the ASAR archive at load. Startup and shutdown events are in `desktop-profile\desktop.log`, and backend events are in `backend.log` under the workspace.

H.2 installed and uninstalled `RetailOS-Setup-2.0.0-x64.exe` on the build laptop in a disposable path with spaces and a non-ASCII character. The installed app launched from a different working directory with system executables only on PATH, enrolled an owner, reopened the saved workspace, rejected a duplicate app process and closed its backend listener on both exits. The Start Menu shortcut and binaries were removed on uninstall and business data was retained. The installer is unsigned. Independent clean-machine installation was unavailable.

The verified installer is `v2/release-builds/20261223-091518-c5ee7622/artifacts/RetailOS-Setup-2.0.0-x64.exe`, 151,916,489 bytes, SHA-256 `0a95bc9fbe80fc98d79fcf8a5e21fff2a842d11f9eef59e8e9476f39dad53c99`. The test script is `powershell -NoProfile -File .\verify-windows.ps1 -Installer <installer-path>` from `v2`. It refuses to install over an existing RetailOS registration or shortcut.

The post-build npm audit reported zero findings with development dependencies omitted. The full lock retained seven high and one low build-only reports involving minimatch, plist and their dependents. The packaged ASAR contains only the launcher and its package manifest. The Windows build uses pinned tar, semver and minimatch updates where applicable. Electron is itself bundled despite being a build dependency. The checked stable release is Electron 45.8.2 with Chromium 156.0.8078.159 and Node.js 24.24.0. Package advisory results cover reported package versions and provide no assurance against defects in the browser or native runtimes. [Electron release details](https://releases.electronjs.org/release/v45.8.2)

## Runtime and ownership

The network branch adds opt-in Master and Store runtimes with separate local database directories. Standalone remains the default. Master enrolls scoped devices over a dedicated TLS listener and publishes versioned catalogs. Bootstrapped Stores use local POS and inventory offline. Schema 11 adds catalog revisions and transactional delivery ledgers. Master reconciles accepted events into its operational database and publishes the derived warehouse. [Master–Store architecture](NETWORK_ARCHITECTURE.md)

Master Network shows device contact, transaction delivery and warehouse publication separately. Owners can drill into accepted Store stock and payments. Master Overview and Analytics use the published warehouse, including Store-scoped filters and exports. Store Overview shows readiness, local synchronization progress and errors. [N3 workflows and verification](STAGE_N3.md)

```mermaid
flowchart LR
    User[RetailOS user] --> UI[Sandboxed Electron renderer]
    UI -->|Loopback API| API[FastAPI backend]
    API -->|Authorized transactions| SQLite[(SQLite operations)]
    SQLite -->|Reconciled publication| DuckDB[(DuckDB analytics)]
    DuckDB -->|Reports and model input| API
    SQLite -->|Owner backup| ZIP[Versioned backup ZIP]
    ZIP -->|Validated restore on startup| SQLite
```

Electron owns one Python sidecar. FastAPI initializes both stores before announcing the bound port, serves the bundled Vite/React/TypeScript UI and exposes the API at the same origin. The sandboxed renderer has no Node access, preload bridge, database handles or credentials. Navigation is confined to the workspace origin and permission requests and new windows are denied. Electron closes its private stdin pipe to stop the sidecar. Loss of the parent also closes the pipe. FastAPI lifespan closes the warehouse on shutdown.

| Boundary | Decision and trade-off |
|---|---|
| Shell and UI | Electron keeps a consistent Windows renderer at the cost of a larger installer. The analytics workspace uses React, native tables and CSS charts with the existing dependency lock. |
| Operational writes | SQLite is authoritative. Each write unit uses its own connection with foreign keys, WAL and an explicit transaction. The versioned migrations and `PRAGMA user_version` advance together. A future schema version fails startup. |
| Analytical writes | One backend process owns DuckDB. Its publication context serializes each snapshot transaction. A competing backend on the same data directory fails startup. The published tables and checkpoint commit together. SQLite commits independently. |
| Service boundary | `/api/health` reports process liveness. `/api/ready` probes SQLite schema/access and the DuckDB connection. A failed check returns HTTP 503 with an error code and message. The UI shows the observation time and offers a fresh check. |
| Deferred tools | H bundles the Python backend and migration resources with Electron Builder. CSV ingestion, predictive models and the bounded decision evaluation loop use the existing dependency locks. |

## Data model and transaction boundaries

Migration 1 establishes users, roles, permission relationships and audit events. Migration 2 preserves those records and adds role grants, store identities, store assignments, sessions and a durable enrollment marker. Audit events reference an optional actor for system events. Append a migration to `backend/storage.py` for changes to an existing schema. Never edit an already released migration.

| Stage | Owner and planned integrity rules |
|---|---|
| B · identity | Users have unique case-insensitive login names. Foreign keys and composite keys enforce unique memberships and grants. A single transaction enrolls the first owner and sets the one-time marker. Changing access requires an owner and preserves at least one active owner. |
| C · retail | Migration 3 extends existing stores and adds product and customer identities, store-product balances, immutable sales lines, linked reversals, inventory movements and versioned retail events. Deactivation preserves history. |
| C/G · supply | Supplier purchase orders have item lines. Shipments reference the originating order or transfer; transfers have distinct source and destination stores. Receipt/dispatch posts its linked movements once. |
| D/E · ingestion and analytics | Migration 4 adds imports, quarantined rows, stable source receipts, shipment observations and a transactional source revision. Migration 5 adds inventory cost observations and the analytics demo marker. |
| F/G · decisions | Migration 6 records per-series predictive artifacts and stable advisory IDs. Migration 7 adds immutable decision terms, review and execution history, suppliers, purchase orders, notifications and owner scheduling policy. |

## Local identity and access

Electron creates a new internal credential per launch and attaches it at the network layer only to requests for its backend origin. The workspace renderer uses a nonpersistent, sandboxed browser partition. The backend requires that credential for protected APIs and checks the exact origin on writes. A successful login sets a Secure, HttpOnly, SameSite=Strict session cookie. SQLite stores only a digest of the random session token with an eight-hour expiry. Logout removes the session. A password or access change revokes all sessions for the affected account. Argon2id hashes passwords using the parameters from the [OWASP password storage guidance](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html). Login and password verification share a process-local limit of ten attempts per minute.

Owners administer users and have access across stores. Store Managers can read and write retail and inventory data for assigned stores. Staff can read inventory and perform limited retail operations for assigned stores. Analysts have assigned-store read access to analytics and AI information. The Stage B endpoints enforce user and store permissions. Later modules must use `principal` within their read snapshot or write transaction and use its permission and store checks before querying or mutating business data.

The desktop boundary assumes a trusted OS account. Other software with equivalent local privileges may access the process or data files. The rate-limit window resets when the sidecar restarts. A forgotten last-owner password has no recovery workflow in Stage B. Packaged-app security and recovery remain release checks.

## Retail operations

The **Orders** workspace includes the Point of Sale. The cashier requests a stock-checked quote, then records one cash, UPI or card payment. POS checkout revalidates prices and quantities and writes the payment with the order and stock ledger in one SQLite transaction. History and printable receipts use persisted sale details. [Cashier workflow and checkout contracts](STAGE_U3.md)

**Products**, **Stores** and **Customers** provide owner catalog management. **Inventory** shows balances, low-stock thresholds and movement history. **Orders** lets authorized users post one or more items, choose a customer or anonymous sale and view posted order details. Owners and assigned managers can record whole-order reversals. A reversal restores the original quantities even if a catalog record is now inactive.

| Operation | Owner | Store Manager | Staff | Analyst |
|---|---|---|---|---|
| View store identities, balances, movements and sales | All stores | Assigned stores | Assigned stores | Assigned stores, read-only |
| Read shared product catalog | Yes, including cost | Yes, including cost | Yes, selling price | Yes, selling price |
| Read customer directory | All, including contact | Active name and ID for sales | Active name and ID for sales | No |
| Manage products, stores, customers and demo data | Yes | No | No | No |
| Record stock or edit thresholds | All active stores | Assigned active stores | No | No |
| Post orders | All active stores | Assigned active stores | Assigned active stores | No |
| Reverse posted orders | All stores | Assigned stores | No | No |

Orders use integer INR minor units. Products supply the authoritative selling price and cost at posting time. Lines snapshot the SKU, name, price and cost. Order headers snapshot the customer name. A SQLite `BEGIN IMMEDIATE` transaction verifies current access, commits order and item rows, adjusts inventory with guarded updates, appends movements and audit records, and saves the publication event. Balances cannot go negative. Reversals use a separate linked row and compensating movements. The original sale stays intact.

Clients supply a request ID for order posting and manual stock changes. Repeating the same store, request ID and normalized input returns the original record. Reusing the ID with different input returns a conflict. The desktop keeps the retry key for the current form and unchanged input. Order reversals are unique per order.

In **Inventory**, choose an authorized store, then search by SKU or product name and apply category, status and sort filters. The overview totals describe all recorded balances at that store. The table pages through the filtered results. **View details** opens product movement history and compares on-hand quantity with the sum of recorded ledger movements. **Receive or adjust stock** opens the existing movement and threshold forms for owners and assigned managers in active stores. [Inventory workspace details](STAGE_U2A.md#inventory)

Version 1 of `retail_events` references the SQLite store and either a posted/reversed order or a manual inventory movement. Order events link to sale/reversal movements via `order_id`. Retail writes stay in SQLite.

## Data Hub

Owners can use **Synthetic retail data** to preview, generate and publish a reproducible retail dataset. The generator writes to managed sandbox databases and creates an independent owner account. Use the Data Hub switch and restart RetailOS to enter or leave the sandbox. The shell displays its mode, and the backend separates its data, authentication and permitted modules. [Generator workflow and limits](STAGE_U2B.md)

Sign in as owner and open **Data Hub**. Choose a dataset and UTF-8 comma-delimited CSV, then select **Preview file**. Review the row outcomes and select **Confirm import** to apply valid records. **Synchronize warehouse** publishes the latest consistent SQLite snapshot. Both actions, import history, quarantine and global publication status are owner-only in the backend.

Files may include a UTF-8 BOM and have a header, up to 512 KiB and up to 1,000 data records. Header order is flexible. Blank rows are skipped. Additional or duplicate headers and malformed quoting are file errors. Per-record problems stay in the job as quarantined rows. References are case-insensitive and unique per dataset across the workspace. Boolean values are `true` or `false`. Blank optional `active` defaults to true.

| Dataset | Required headers | Optional headers and behavior |
|---|---|---|
| Products | `sku,name,category,cost_minor,price_minor` | `active`. Prices and costs are whole INR paise. Existing SKUs are protected. |
| Stores | `code,name,city,region` | `active`. Existing store codes are protected. |
| Customers | `customer_ref,name` | `contact,active`. Import references link sales to the durable customer ID. |
| Inventory | `movement_ref,store_code,sku,kind,quantity,reason` | Whole units; kind is `opening`, `receipt` or `adjustment`. Existing balance and active store/product checks apply. |
| Sales | `order_ref,store_code,sku,quantity` | `customer_ref` refers to a previously imported customer; blank means anonymous. All lines for an order must be in one file under one reference and agree on store and customer. Each product appears once. Uses current catalog prices/costs and confirmation time. The contract is for posting operational sales. |
| Shipments | `shipment_ref,store_code,shipped_date,promised_date` | `delivered_date` is blank for an incomplete shipment. Dates use YYYY-MM-DD. Actual shipment observations feed analytics and leave operational balances untouched. |

Preview runs the business services in a rollback-only scope, including stock checks across valid rows in file order. Confirmation revalidates the eligible rows and commits each complete business unit or quarantines it. Stage C stock and sale services still write the ledger, audit and publication events. A repeated file displays its existing job. A repeated normalized reference is skipped, and conflicting data under an existing reference is rejected. Confirmed jobs are immutable. To retry rejected records, submit a corrected file with the rejected records, including every line of any rejected order. Import job and quarantine records stay in SQLite.

### Warehouse publication

One serialized DuckDB writer publishes a full snapshot in bounded insert batches. SQLite snapshot triggers track catalog, balance, shipment and event changes. The DuckDB checkpoint stores SQLite source ID and revision, maximum retail event sequence and publication timestamp in the same transaction as the tables. Automatic refresh checks every 60 seconds and skips an unchanged revision. The Data Hub reports pending changes, last success and any failure since startup. Reconciliation checks order and reversal counts, minor-unit totals, line counts, units and stock balances against the ledger. A failure rolls back the warehouse snapshot while leaving committed SQLite operations available. The last success remains available after restart.

| Table | Grain and semantics |
|---|---|
| `dim_product`, `dim_store`, `dim_customer`, `dim_date` | One per durable entity or calendar date. Store includes city and region. The customer dimension carries identity, registration and activity; contact details stay in SQLite. The continuous UTC calendar covers source dates through the publication date and any later promised delivery date. |
| `dim_product_history`, `dim_customer_history` | One row per observed changed entity and publication revision. Observations start with the first successful publication. Immutable sale lines preserve the actual SKU, name, price and cost at posting. |
| `fact_sales` | One row per retail event and order item. Posted sales are positive and reversal rows are signed negative on the reversal date. Stable order IDs support actual baskets. |
| `fact_inventory`, `fact_inventory_movements` | One current balance per store/product and one row per recorded movement. History starts with recorded movements. |
| `fact_shipments` | One row per explicitly imported shipment. Incomplete shipments retain a null delivery date. |

Parquet, historical sales backfill, and a full historical dimension audit trail are deferred. Procurement is handled in the Decision Centre. Warehouse publication rebuilds and reconciles a full snapshot.

## Analytics

The U1 Executive Dashboard reads the existing authorized analytics snapshot. Its sales period and store filter apply to sales, while inventory summarizes the latest publication for that store scope. Decision activity loads independently through the scoped decision and notification endpoints. [Dashboard implementation and verification](STAGE_U1.md)

Open **Analytics** as owner, manager or analyst. Managers and analysts see only their assigned stores. Staff have no access. Under **Report filters**, apply store, city, product, category and ranking filters together. Date ranges are inclusive UTC days, limited to 366 days. The report states the dates covered by the publication and flags pending updates. The backend authorizes the store selection and applies the scope before aggregating DuckDB facts. One writer lock keeps a report and its publication checkpoint consistent. Reload fetches the latest snapshot, and owners can publish pending changes. CSV downloads contain the displayed rows of a single drill-down table and the report scope. [Analytics workspace details](STAGE_U2A.md#analytics)

| KPI | Definition |
|---|---|
| Revenue | Daily and monthly signed sales at historical prices and costs. Posted order and reversal counts appear separately. Average order value uses posted revenue and posted orders. Margin requires positive net revenue. Month growth compares adjacent complete calendar months in the range; a zero or negative prior month has no growth rate. |
| City and store | Current published city assignments, signed sales, net units and posted order counts. Contribution divides by positive filtered net revenue. |
| Products | Revenue, units and gross profit ranked by product, plus category aggregates. Rankings and pairs accept limits from 1 to 50. |
| Inventory | Period net cost of goods sold divided by mean daily aggregate closing value across included store/product pairs. Each closing value uses the last evidenced quantity and movement-time cost. Movement costs before migration 5 remain unknown. Missing coverage, nonpositive valuation or negative period cost suppresses turnover. Current active balances and stock exceptions are labeled separately. |
| Delivery | Cohort by shipped date. Completions and on-time rates use deliveries observed by the report cutoff. Pending shipments are overdue when promised before the cutoff. Product/category filters have no delivery meaning because shipment rows have no product link. |
| Seasonal demand | Calendar-aligned monthly net units, by category and ranked product. The dashboard labels it historical demand. |
| Customer acquisition | Stable IDs and the earliest visible purchase among selected authorized locations across the available history. Reversed orders and anonymous customers are excluded. Product selection filters activity without redefining first purchase. Earlier unobserved purchases can change acquisition classification. |
| Historical customer value | Signed realized revenue and gross profit for identified customers. Average value divides by distinct customers with signed activity. Frequency and repeat-buyer share use qualifying, unreversed purchases in the selected period. |
| Market baskets | Actual unreversed order IDs, including single-item orders in the denominator. Report shows frequency, support, both directions of confidence and lift. Product/category filters choose baskets containing a matching item and pairs with at least one matching item. |

For a repeat-safe synthetic demonstration, use a dedicated application data directory. Sign in as owner, open **Analytics**, choose **Load analytics demo**, then **Publish analytics**. This creates two stores and cities, two products, three customers, seven sales with repeat and same-day orders, one reversal, four months of inventory evidence and three shipment observations. It selects four completed calendar months relative to installation. The demo records use the retail transaction services and shipment import rules. The reserved codes are checked before any existing record could be changed.

Verification reconciled ₹32.30 net revenue, ₹13.00 cost, ₹19.30 gross profit, 15 net units, seven posted orders and one reversal. The inventory valuation matched an independent daily sum across both stores; clearing the opening costs made turnover unavailable. Two completed shipments averaged four days, with 50% on time. The product pair occurred twice in six eligible orders, with lift 0.8. The Electron workflow verifies demo publication, visible chart bars, city filtering, baskets and reload.

## Predictive intelligence

Stage M compares a bounded random forest and lagged ridge with three baselines using chronological rolling origins. Master trains against reconciled Store facts. Store runtimes have no model training endpoint. [Stage M methods and results](STAGE_M.md)

Open **AI** as owner, manager or analyst. Managers and analysts see only assigned-store artifacts. Owners alone can seed, publish or train. To demonstrate the full workflow, use a disposable data directory, choose **Load predictive demo**, **Publish predictive source**, then **Train models**. The repeat-safe demo simulates 175 days of retail activity for each of two store-product series through the existing order and inventory services. Simulated latent demand varies by calendar and has occasional spikes. A sale is limited by available stock, and future stockout labels come from the realized movement ledger. The synthetic fixture establishes no real-world accuracy.

Stage F is accepted for the demonstration release. Its evaluation is confined to the documented synthetic data and observed availability; it does not establish real-world forecast or stockout accuracy.

| Component | Method and limits |
|---|---|
| Temporal data | Up to the 16 most active published store-product pairs and 210 calendar days through the last complete UTC day before publication. Use posted units and revenue as observed at posting time. Carry closing stock from recorded movements. A day with unknown opening stock or any recorded zero stock is excluded as a demand target. A zero-sale day with continuous observed availability is a usable zero. Product and store attributes remain descriptive to avoid projecting current catalog attributes into historical features. |
| Demand | Seasonal naive, a recent moving average and regularized regression on lags, rolling mean and weekday. Evaluate 7, 14 and 30 days on matched rolling origins with disjoint validation and holdout target windows. Select by validation MAE and report holdout MAE, RMSE and WAPE. WAPE is unavailable when the actual sum is zero. Each origin needs at least 14 usable days in the preceding 28 and at least half of its targets observed for scoring. Origins may overlap within a window. Comparison measures forecast errors on observable demand days. Short histories can use a labeled seven-day average fallback. No forecast intervals are estimated. |
| Stockout | Label whether a known stock balance hit zero on any of the following three complete days. Features use data through the origin day. Training and holdout labels have disjoint time spans. A balanced logistic classifier requires at least eight examples of each class in training and four of each class in holdout. Report prevalence, confusion counts, precision, recall, F1 and balanced accuracy. The model score is uncalibrated. Sparse or single-class series use stock versus three days of forecast demand, with a separate unavailable state where appropriate. |
| Reorder | Integer ceiling of forecast demand for assumed lead days plus safety days, less published on-hand units, with a floor of zero. Include stock cover, urgency, and cost in integer paise using the published product unit cost. The Decision Centre subtracts open inbound orders during proposal creation and review. A recommendation is unique to a model run and pair. Training never issues purchase orders, alters stock or posts sales. |
| Revenue anomalies | Compare the last 14 complete days with earlier same weekdays from up to eight preceding weeks. Require at least four comparable weekdays. Use a median and robust range, and return the observed value, expected range and deviation. Flags are observations for review. |

One explicit background worker trains from a consistent DuckDB snapshot and releases its database lock before fitting. A SQLite transaction publishes the complete model generation and advice together. Identical publication and settings reuse their prior generation. Failed or interrupted runs preserve the previous valid generation. Startup loads persisted results. The UI shows publication age and flags stale models when newer operational or published data is available.

Recorded synthetic seven-day holdouts used five origins per series. Coast had 174 usable days and 35 target-day errors. Its selected seasonal-naive model recorded MAE 1.6857 units, RMSE 4.8902 and WAPE 29.21%, versus MAE 3.3367 for moving average and 2.2663 for ridge. Hill had 104 usable days and 20 target-day errors. Seasonal naive recorded MAE 0.4750, RMSE 0.7796 and WAPE 10.67%. Its stockout holdout had 36 positives in 51 outcomes, with precision 100%, recall 83.33% and F1 90.91%. Coast had no positive holdout labels and used the stock-coverage rule. The synthetic fixture fixes the relative demand and replenishment phases so the approval demo has enough observable data across install dates.

## Decision Centre

Stage D adds an Intelligence view with advisory, human approval and owner-governed autonomous review tasks. Master runs local review workflows without writing Store inventory or procurement transactions. Schema 12 adds scoped intelligence decisions, policy, audit history and task receipts. [Stage D safeguards and workflow](STAGE_D.md)

Owners and store managers can propose, review and execute replenishments and receive or cancel open purchase orders. Managers are restricted to assigned stores. Transfer proposals, approvals and execution require owner authority. Managers and analysts can view a transfer and its notifications only if assigned to both stores. Analysts have read-only business access and can mark their own notifications read. Staff have no Decision Centre access. Only owners manage suppliers or automation.

| State | Permitted transition |
|---|---|
| Pending | Approved, rejected, cancelled, expired or superseded |
| Approved | Executed or execution failed after explicit confirmation. Cancelled, expired and superseded remain possible before execution. |
| Execution failed | Retry the same frozen approved terms, or cancel, expire or supersede. Every blocked or failed execution records a separate attempt. |
| Executed, rejected, cancelled, expired, superseded | Terminal. The decision terms and history remain available. |

Approval, rejection and cancellation require a reason. Approval and execution are separate authorized requests and can be performed by the same authorized account. SQLite serializes concurrent edits. The approval terms, reviewers and state history are frozen or append-only. Duplicate active proposals for a destination and product share the existing slot. Duplicate execution returns the original receipt. Time-expired proposals appear expired immediately, and the next attempted transition or evaluation records that state.

Proposal quantity is the ceiling of forecast demand minus live on-hand and open inbound units, capped by policy. Transfers are also capped by source availability above the greater of the configured reserve and source reorder threshold. Default policy is 1,000 units, a 24-hour review window, 48-hour maximum publication age and a four-unit minimum source reserve. The configurable ₹50,000 threshold affects priority and never waives human approval. Priority adds up to 30 for current stock, 20 for coverage below lead time, 15 for the share of demand covered by the action, 15 for high classified risk or 7 for high heuristic risk, 10 for evaluated demand evidence and 10 for fresher data. A proposal at or above the cost threshold loses five points. The UI labels scores of 65 and above urgent.

Approval and execution compare frozen stock, inbound, thresholds, cost, terms, source identity, model age and recommendation semantics. A newer warehouse revision on its own does not invalidate an unrelated proposal. A materially changed input supersedes the proposal. Refresh the source and prepare a new review when needed. The Decision Centre prices purchases in integer paise and labels a transfer's frozen value as inventory value.

Executing replenishment creates an internal open purchase order and leaves stock unchanged. The whole-order receipt requires explicit confirmation and the exact authorized quantity. The receipt commits order status, inventory, the ledger, audit history and a retail publication event together. Duplicate receipts return the original result. Unreceived orders may be cancelled. Immediate internal transfers atomically write equal-and-opposite source and destination ledger entries, two publication events and a receipt. A transfer records a bookkeeping redistribution; physical dispatch and delivery are outside this stage.

Owner-enabled automation is off by default and uses a 300-second interval until changed. At most one evaluation runs at a time. It generates review proposals, expires up to 100 old records per run and deduplicates stockout and anomaly alerts by entity and observation date. A manual owner evaluation is available while scheduling is disabled. Restart marks interrupted evaluations failed, resumes enabled schedules and preserves the last success. Scheduling stops if the enabling account loses owner access. The worker never trains models or executes proposals. Notifications and suppliers are local records. No messages are sent to suppliers, email, or WhatsApp.

For a disposable demonstration, load, publish and train the **AI** demo first. In **Decision Centre → Automation**, set the proposal quantity limit to two units so the first receipt leaves unmet demand. Add a synthetic supplier, create a Hill replenishment proposal, approve it with a reason and explicitly execute it. The execution receipt shows zero inventory change. In **Purchase orders**, receive both units and check the ledger reference. Return to **AI** to publish and train again. Open a Hill **Immediate internal transfer** from Coast, approve and execute it as owner, then publish from **Data Hub**. Verify that Hill increased by two, Coast decreased by two and combined stock stayed constant. The AI demo loader is repeat-safe; existing evaluated, approved and executed records remain in history.

## Workspace recovery

Schema 13 adds WhatsApp policy, protected recipient numbers, a durable outbox and delivery history. A Standalone restore preserves that history and requires new consent and verification before the worker can dispatch. [Notification delivery and recovery](STAGE_W.md)

After first enrollment, an owner can open **Account → Offline owner recovery**, enter the current password and save the generated credential offline. Each owner can have one 256-bit random credential at a time. The database stores its SHA-256 digest. **Recover owner account** on the sign-in screen resets only the active owner who issued that credential, consumes it, revokes that owner's sessions and records the recovery in the audit log. Existing databases gain the feature through schema 8 and require an authenticated owner to issue a credential. There is no fallback if all owner passwords and previously issued credentials are lost.

In **Backups**, an owner can download a ZIP or select one and type **RESTORE**. Store the download separately in a private location. The ZIP is unencrypted and includes business records and Argon2id password hashes. It excludes sessions and owner recovery credentials. Version 1 contains a manifest and a consistent SQLite snapshot created with the online backup API. The manifest records schema, creation time, size and SHA-256. The checksum detects corruption. Only restore trusted copies from a known workspace. The database limit is 128 MiB. The current release accepts its own schema version.

The request verifies the archive structure, checksum, SQLite schema and integrity, foreign keys, and presence of an active owner. It stages the restore for the next launch. The owner can cancel before closing RetailOS. At startup, the backend holds its single-writer lock, validates the staged database, writes a pre-restore ZIP in the data directory, and replaces the operational state through SQLite's backup API. It assigns a fresh warehouse source identity and rebuilds DuckDB before serving. Derived warehouse history starts over, persisted model records remain available and models need retraining for the restored publication. Scheduled decisions are disabled until re-enabled. If the warehouse rebuild fails, the backend restores the pre-restore business data. After a restore, sign in with the backup's owner password and generate a fresh recovery credential.

H.1 verification on December 23, 2026 covered migration from Stage G, repeated startup, failed migration rollback, rejection of a newer schema, competing backend ownership and persistence after forcibly stopping the disposable backend process. The recovery tests covered wrong and replaced credentials, a concurrent reset with one winner, session revocation, unsafe ZIP members, checksum mismatch, cancellation and injected warehouse rebuild failure. A restored synthetic sales and procurement workspace retained orders, accounts, inventory, decisions, audit records and execution receipts. DuckDB balances reconciled. The production UI built successfully.

Electron uses a sandboxed, context-isolated renderer and has no renderer IPC bridge. It blocks external navigation, popups, webviews and permission requests. The backend listens on IPv4 loopback, checks its per-launch desktop credential and the origin of writes, and sends a restrictive CSP and no-store API responses. Role and store checks remain server-side. SQLite uses bound values, Argon2id verifies passwords, session tokens are stored as digests, and CSV ingestion limits files to 512 KiB. Local Windows users with access to the data directory can read business data or replace application files. Protect the profile and backup locations with normal Windows account controls. The npm registry and exact-version PyPI metadata reported no findings for the reviewed V2 locks at this checkpoint. The checks use published advisory metadata and cannot guarantee absence of vulnerabilities.

## Verification and release gates

From `v2`, run `.\.venv\Scripts\python.exe -m unittest discover -s tests -v`, `npm.cmd run build` and `npm.cmd run test:desktop`. The backend suite covers catalog validation, scope, migrations, retry, competing sales, minor-unit totals, reversals, a failure injected at publication, and ledger reconciliation. The disposable Windows smoke test enrolls an owner, installs demo data, receives stock, posts an order, then restarts to confirm the resulting balance and order history. It also checks staff visibility and listener release.

Stage C's two-line API fixture posted ₹65.11 and restored both balances to 10 on reversal, matching the sums of the ledger quantities. A forced event insert failure left no sale or deduction, and only one competing order committed when stock could cover one. The desktop fixture moved from 10 to 14 to 12 units after a receipt and a ₹202.50 sale. Restart preserved the 12 units and the posted sale.

Stage D's imported two-line sale totaled ₹4.48. After reversal, DuckDB contained four signed sales rows, zero net units and zero net revenue. Six stock movements reconciled to 15 units on hand. Two shipment records included one incomplete shipment. A reconciliation failure preserved the previous 23-unit warehouse snapshot and its checkpoint, and publication succeeded after restart and correction. The Windows Data Hub smoke test confirmed one valid CSV row, quarantined one invalid row and verified the publication and import history after restart.

On December 23, 2026, all 24 V2 backend tests, the production frontend build and the Windows Electron smoke test passed. The two-unit ₹130 purchase left stock unchanged until receipt, which added two units once. A Coast-to-Hill transfer debited two units and credited two units. DuckDB balances matched SQLite after publication. An injected failure rolled back the transfer and its publication events, and concurrent execution requests returned the same receipt. Restart preserved the receipts and resumed the enabled schedule. Scheduled evaluation left purchase orders, execution receipts, inventory movements and publication events unchanged. Electron exercised proposal, approval, purchase execution, goods receipt, transfer and warehouse publication. Both loopback listeners closed.

Stage H passed all 28 backend tests against the bundled Python runtime and the three-launch Windows Electron workflow. Electron posted a two-line sale for ₹257.50, imported one valid CSV row while rejecting an invalid row and skipping a duplicate, and verified store scope for manager, staff, and analyst accounts. It executed procurement and an internal transfer, downloaded a ZIP, staged a restore, and reopened the restored workspace. Inventory and receipts survived. A store created after the backup was absent after restore. The packaged executable separately verified enrollment, restart, analytics publication, and model training with development tools removed from PATH. Packaged backend and renderer files matched the production sources and built output. [Release verification and measurements](WINDOWS_RELEASE.md#verification-and-performance)

Stage A verification passed on Windows with Python 3.12.10 and Node 24.16.0. Running setup again rebuilt the installed frontend from the npm lock and confirmed the pinned Python environment. All five backend tests passed. A competing backend failed to start while the DuckDB writer was open, a failed publication rolled back, and the committed value persisted after reopening. The renderer smoke test passed. A separate run through the desktop entry point served the bundled UI and reported schema 1 ready. The stop command and desktop process both exited successfully, and the loopback listener closed.
