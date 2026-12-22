# RetailOS V2 foundation

## Run on Windows

Development requires Python 3.12 x64 and Node.js 24 LTS with npm. From the repository root:

```powershell
cd v2
.\setup.ps1
npm.cmd start
```

Setup installs wheels into `.venv`, installs the npm lock with lifecycle scripts disabled, downloads the matching Electron binary with the package's bundled checksums, and compiles the React UI. Setup requires internet access. Subsequent launches use local files. Close the window to shut down, or run `npm.cmd run stop` from another terminal in `v2`. After editing the UI, run `npm.cmd run build` and relaunch. The installable release is scheduled for H.

On the first launch, create the owner account with a unique username and a password of at least 12 characters. Open **Stores** to manage locations and **Users** to assign accounts a role and store access. Use **Account** to change your password.

For a demonstration, start in a dedicated data directory by setting `RETAILOS_DATA_DIR` to an absolute path before `npm.cmd start`. Sign in as owner, then select **Overview → Load demonstration data**. This explicitly adds one synthetic store, three products, one customer and 30 total units of opening stock. A second invocation leaves the data as it is.

To run diagnostics without Electron, use `.\.venv\Scripts\python.exe -m backend` and stop it with Ctrl+C. Its JSON startup line reports the bound loopback port. Standalone launch supports health and readiness. Enrollment and authenticated APIs require the managed desktop connection. Development diagnostics and structured lifecycle/error events go to stderr.

| Setting | Default and meaning |
|---|---|
| `RETAILOS_DATA_DIR` | Absolute directory. Defaults to `%LOCALAPPDATA%\RetailOS\v2` on Windows. Contains `operations.sqlite3`, its WAL files and `analytics.duckdb`. Use a separate directory for experiments. |
| `RETAILOS_PORT` | Integer 0–65535. Zero lets the OS assign a free port. The service binds IPv4 loopback only. |

## Runtime and ownership

Electron owns one Python sidecar. FastAPI initializes both stores before announcing the bound port, serves the bundled Vite/React/TypeScript UI and exposes the API at the same origin. The sandboxed renderer has no Node access, preload bridge, database handles or credentials. Navigation is confined to the workspace origin and permission requests and new windows are denied. Electron closes its private stdin pipe to stop the sidecar. Loss of the parent also closes the pipe. FastAPI lifespan closes the warehouse on shutdown.

| Boundary | Decision and trade-off |
|---|---|
| Shell and UI | Electron keeps a consistent Windows renderer at the cost of a larger installer. React with plain CSS keeps this first screen small. Use Recharts in E when analytical views exist. |
| Operational writes | SQLite is authoritative. Each write unit uses its own connection with foreign keys, WAL and an explicit transaction. The versioned migrations and `PRAGMA user_version` advance together. A future schema version fails startup. |
| Analytical writes | One backend process owns the DuckDB writer. Its publication context serializes a transaction, commits on success and rolls back on failure. A competing backend on the same data directory fails startup. In D, publish derived snapshots with a source watermark and keep readers on committed data. No distributed transaction spans the two files. |
| Service boundary | `/api/health` reports process liveness. `/api/ready` probes SQLite schema/access and the DuckDB connection. A failed check returns HTTP 503 with an error code and message. The UI shows the observation time and offers a fresh check. |
| Deferred tools | D adds pandas, PyArrow and Parquet. F adds scikit-learn through explicit training jobs. G owns APScheduler start/stop and job deduplication. H bundles the Python backend and migration resources with Electron Builder. Install each when its module lands. |

## Data model and transaction boundaries

Migration 1 establishes users, roles, permission relationships and audit events. Migration 2 preserves those records and adds role grants, store identities, store assignments, sessions and a durable enrollment marker. Audit events reference an optional actor for system events. Append a migration to `backend/storage.py` for changes to an existing schema. Never edit an already released migration.

| Stage | Owner and planned integrity rules |
|---|---|
| B · identity | Users have unique case-insensitive login names. Foreign keys and composite keys enforce unique memberships and grants. A single transaction enrolls the first owner and sets the one-time marker. Changing access requires an owner and preserves at least one active owner. |
| C · retail | Migration 3 extends existing stores and adds product and customer identities, store-product balances, immutable sales lines, linked reversals, inventory movements and versioned retail events. Deactivation preserves history. |
| C/G · supply | Supplier purchase orders have item lines. Shipments reference the originating order or transfer; transfers have distinct source and destination stores. Receipt/dispatch posts its linked movements once. |
| D/E · ingestion and analytics | Jobs own source batches. A unique source/event identity controls replay in the same transaction as operational effects. Publish reconciled facts/dimensions to DuckDB. Define calendar, order, customer, stock and shipment grain before exposing the nine KPIs. |
| F/G · decisions | Predictions record model version, input time and horizon. Recommendations reference predictions. Approvals reference one recommendation and actor. Execution references one approved decision and one committed business transaction through a unique key. Alerts record severity, entity, deduplication identity, acknowledgement and resolution. Record the audit event with each state change. |

## Local identity and access

Electron creates a new internal credential per launch and attaches it at the network layer only to requests for its backend origin. The workspace renderer uses a nonpersistent, sandboxed browser partition. The backend requires that credential for protected APIs and checks the exact origin on writes. A successful login sets a Secure, HttpOnly, SameSite=Strict session cookie. SQLite stores only a digest of the random session token with an eight-hour expiry. Logout removes the session. A password or access change revokes all sessions for the affected account. Argon2id hashes passwords using the parameters from the [OWASP password storage guidance](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html). Login and password verification share a process-local limit of ten attempts per minute.

Owners administer users and have access across stores. Store Managers can read and write retail and inventory data for assigned stores. Staff can read inventory and perform limited retail operations for assigned stores. Analysts have assigned-store read access to analytics and AI information. The Stage B endpoints enforce user and store permissions. Later modules must use `principal` within their read snapshot or write transaction and use its permission and store checks before querying or mutating business data.

The desktop boundary assumes a trusted OS account. Other software with equivalent local privileges may access the process or data files. The rate-limit window resets when the sidecar restarts. A forgotten last-owner password has no recovery workflow in Stage B. Packaged-app security and recovery remain release checks.

## Retail operations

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

Stage D can consume `retail_events` by ascending `sequence`, deduplicate on `id` and dispatch by `kind` and `version`. Version 1 references the SQLite store and either a posted/reversed order or a manual inventory movement. Order events also reconcile their sale/reversal movements via `order_id`. Stage D must define dimension snapshots, watermark advancement and idempotent DuckDB publication. The retail workflows do not write to DuckDB.

## Verification and release gates

From `v2`, run `.\.venv\Scripts\python.exe -m unittest discover -s tests -v`, `npm.cmd run build` and `npm.cmd run test:desktop`. The backend suite covers catalog validation, scope, migrations, retry, competing sales, minor-unit totals, reversals, a failure injected at publication, and ledger reconciliation. The disposable Windows smoke test enrolls an owner, installs demo data, receives stock, posts an order, then restarts to confirm the resulting balance and order history. It also checks staff visibility and listener release.

Stage C's two-line API fixture posted ₹65.11 and restored both balances to 10 on reversal, matching the sums of the ledger quantities. A forced event insert failure left no sale or deduction, and only one competing order committed when stock could cover one. The desktop fixture moved from 10 to 14 to 12 units after a receipt and a ₹202.50 sale. Restart preserved the 12 units and the posted sale.

Dependency locks are independent of the legacy application. The Stage A npm audit and exact-release PyPI advisory metadata checks reported no published findings for the versions checked. They cover package metadata only. Business-endpoint authorization, resource budgets, backup/restore, packaging on a clean Windows machine and end-to-end retail workflows remain release gates.

Stage A verification passed on Windows with Python 3.12.10 and Node 24.16.0. Running setup again rebuilt the installed frontend from the npm lock and confirmed the pinned Python environment. All five backend tests passed. A competing backend failed to start while the DuckDB writer was open, a failed publication rolled back, and the committed value persisted after reopening. The renderer smoke test passed. A separate run through the desktop entry point served the bundled UI and reported schema 1 ready. The stop command and desktop process both exited successfully, and the loopback listener closed.
