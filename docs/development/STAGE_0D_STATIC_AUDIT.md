# Stage 0D — Static repository audit

This record preserves the accepted 18 December 2026 audit of `retailos-v2` at `18c919f1eaa9525678d90260af0f70e568f66400`. Paths and line references below refer to that commit. Severity reflects the potential impact of using the prototype with business data.

## Executive summary

RetailOS has reusable analytical SQL, a DuckDB star schema, and React dashboard components. Its historical warehouse, scheduled CSV ingestion, and simulated live stream operate separately. Ingestion never promotes new batches into the warehouse, live orders never update sales or stock, and reorder predictions never become business transactions. Modernization needs reliable data ownership, transaction integrity and authorization before advanced automation or desktop packaging.

## Repository inventory and entry points

| Area | Role at the baseline |
|---|---|
| `src/data_generator.py` | Generates seven synthetic CSVs for stores, customers, products, sales, inventory, shipments and clickstream. |
| `src/ingestion/` | Batch CSV-to-Parquet ingestion, adaptive schema review, APScheduler jobs and the WebSocket simulator. |
| `src/transformation/`, `src/storage/` | Transaction cleaning, DuckDB construction, fact loaders, standalone SCD Type 2, RBAC views, partitioning and dataset export. |
| `src/analytics/`, `src/api/` | KPI SQL and Python equivalents, parameterized access views, API-key authorization and `uvicorn src.api.server:app`. |
| `src/intelligence/` | In-memory Random Forest risk classifier and Gradient Boosting reorder regressor. |
| `frontend/` | Next.js 16 and React 19 single-page dashboard. Main entry point is `frontend/src/app/page.tsx`. |
| `src/app_enhanced.py`, `dashboards/` | Main Streamlit dashboard, ML workbench and writable schema review UI. |
| `architecture/`, root test scripts, `src/verify_runtime.py` | Smoke tests and print-based diagnostics. Several initialize or modify DuckDB. |
| `docs/`, `docs/sample_dataset/` | Architecture, storage, setup and verification documents plus seven CSV previews. |
| Root deployment files | Python requirements, public configuration template, Dockerfiles and two-service Compose setup. |

The baseline tracked 86 files, including 33 Python files and two SQL files. The warehouse, raw data, models and runtime logs were absent. Static AST parsing passed for all 33 Python files and found no import cycle among the imports resolved by the audit. In the CSV previews, 195 of 200 sales rows referenced customers outside the customer sample, 115 referenced products outside the product sample, and all 200 inventory IDs were blank. These are independent previews of tables.

## Actual architecture

```mermaid
flowchart LR
    G[Generator] --> CSV[Raw CSV files]
    CSV --> Clean[Transaction cleaner]
    Clean --> Build[Manual warehouse builder]
    CSV --> Build
    Build --> DB[(DuckDB facts and dimensions)]
    DB --> API[FastAPI]
    API --> UI[Next.js dashboard]
    DB --> ST[Streamlit dashboards]
    S[Scheduler] --> Batch[CSV-to-Parquet snapshots]
    CSV --> Batch
    S --> Clean
    S --> P[Partition export of existing sales]
    DB --> P
    WS[WebSocket simulator] --> O[(Separate streaming orders)]
    WS --> ML[Per-order ML inference]
    DB --> ML
    ML --> L[(Prediction logs and alerts)]
    L --> API
    L --> ST
```

The scheduler initializes the schema manager without passing incoming rows through it. The current stream lacks customer, payment and source fields queried by the main Streamlit dashboard. Next.js reads the API once on page load, with six wired KPI requests and no WebSocket subscription. API startup writes RBAC views. Streamlit, the scheduler and the simulator can access DuckDB directly.

## Critical and high-severity findings

| Severity | Finding | Baseline evidence |
|---|---|---|
| Critical | Missing or entirely invalid key configuration enables fixed demo credentials, including privileged roles. The browser receives a shared analyst key. | `src/api/auth.py:35-72`, `frontend/src/services/api.ts:12-33` |
| Critical | Separate processes contend for the embedded DuckDB file. The connection patterns are confirmed from source. Lock timing was untested. | `src/ingestion/batch_scheduler.py:25`, `src/ingestion/websocket_streaming.py:33`, `src/intelligence/ml_predictive_engine.py:58` |
| Critical | Rebuilding drops live business tables without a transaction around the whole rebuild or a tested recovery path. Some inputs are checked after the drops. | `src/transformation/build_schema.py:32-63,317-343`, `src/storage/populate_inventory.py:24-26` |
| Critical | The API marks each recommendation `executed`. The Reorder control has no handler and the queue is a placeholder. No purchase order, transfer or inventory transaction results. | `src/analytics/kpi.py:297-306`, `src/app_enhanced.py:170,326-329` |
| High | Scheduled batches and live orders never update sales facts or inventory. The default batch registry leaves required columns empty, and the adaptive schema expects a different date and ID contract. | `src/ingestion/batch_scheduler.py:119-164`, `src/ingestion/websocket_streaming.py:100-192`, `src/ingestion/batch_pipeline.py:260-269`, `src/ingestion/adaptive_schema_manager.py:27-50` |
| High | SCD Type 2 writes null surrogate keys, reads every matching snapshot and expires current rows before inserting replacements. The builder resets history. | `src/transformation/scd_type2.py:46-51,88-140`, `src/transformation/build_schema.py:121-139,252-257` |
| High | ML labels are deterministic functions of input stock and sales aggregates. The engine has no held-out evaluation and discards scheduled model instances. Its nominal seven-day features are full-history per-sale statistics. | `src/intelligence/ml_predictive_engine.py:18-52,105-139`, `src/ingestion/batch_scheduler.py:189-209` |
| High | Managers without a store assignment receive unfiltered masked data. Assigned managers also inherit the global analyst route and KPIs. Direct DuckDB access bypasses API roles. | `src/analytics/secure_views.py:14-51`, `src/api/auth.py:26,80-105`, `src/storage/access_control.py:16-25` |
| High | Fresh setup omits cleaning before warehouse build. Dashboard SQL and the live schema disagree. The API health check returns a fixed success response. | `README.md:43-71`, `src/transformation/build_schema.py:43-46`, `src/app_enhanced.py:97-113,179-187`, `src/api/server.py:52-54` |
| High | Repeat partition exports can duplicate sales. Historical artifacts contained two identical payloads in each date-region partition. | `src/storage/partitioning.py:11-50`, historical branch evidence below |
| High | Profit uses the selling price as cost. All 85 sample sales with a sampled product resolve to zero profit. Turnover divides chain-wide sales by average individual store snapshots, and the stockout API uses sales speed alone. | `src/storage/access_control.py:85-100`, `src/data_generator.py:83-88`, `src/analytics/kpi.py:107-189` |
| High | The scheduler starts outside its intended event loop, inserts null primary keys for metrics, suppresses partition failures and queries a missing quarantine table. | `src/ingestion/batch_scheduler.py:61-68,138-162,220-228,280-335` |
| High | Core tables lack enforced keys, inventory loading relies on a malformed CSV header, and there is no implemented backup and restore. Alerts lack deduplication and notification delivery is a stub. | `src/transformation/build_schema.py:70-307`, `src/storage/populate_inventory.py:28-59`, `docs/STORAGE.md:176-189`, `src/ingestion/websocket_streaming.py:148-174`, `src/ingestion/batch_scheduler.py:230-237` |
| High | Next.js 16.1.6 falls within published affected ranges. Deployment-specific exposure was untested. | `frontend/package.json:12` |

## Original requirement traceability

**I** means implemented and statically verified. **P** means partial. **R** means implemented with runtime verification required. **D** means defective. No original requirement was classified missing or unable to verify. This does not include new desktop or transactional requirements.

| # | Requirement | Status | Evidence |
|---|---|---|---|
| 1 | Batch ingestion | P | `src/ingestion/batch_pipeline.py:72-117,249-289` |
| 2 | Near-real-time ingestion | P | `src/ingestion/websocket_streaming.py:100-192` |
| 3 | Schema evolution | P | `src/ingestion/adaptive_schema_manager.py:90-257` |
| 4 | Automatic retries | I | `src/ingestion/batch_pipeline.py:123-138`, CSV reads |
| 5 | Deduplication | I | `src/transformation/data_cleaning.py:61-65` |
| 6 | Missing values | P | `src/transformation/data_cleaning.py:69-86` |
| 7 | Data validation | P | `src/ingestion/batch_pipeline.py:140-221,260-269` |
| 8 | Historical dimension tracking | D | `src/transformation/scd_type2.py:46-51,88-140` |
| 9 | Star or snowflake schema | I | `src/transformation/build_schema.py:66-307` |
| 10 | Sales fact | R | `src/transformation/build_schema.py:214-272` |
| 11 | Inventory fact | D | `src/storage/populate_inventory.py:28-59` |
| 12 | Shipment fact | R | `src/storage/populate_shipments.py:26-74` |
| 13 | Product dimension | I | `src/transformation/build_schema.py:146-176` |
| 14 | Store dimension | I | `src/transformation/build_schema.py:179-211` |
| 15 | Customer dimension | I | `src/transformation/build_schema.py:104-143` |
| 16 | Optimized analytical storage | R | `src/storage/warehouse.py:29-46`, `src/transformation/build_schema.py:317-343` |
| 17 | Partitioning | D | `src/storage/partitioning.py:11-50` |
| 18 | Authorized access to sensitive data | D | `src/api/auth.py:35-106`, `src/analytics/secure_views.py:30-51` |
| 19 | Daily revenue | I | `src/analytics/kpi_queries.sql:7-27` |
| 20 | Monthly revenue | I | `src/analytics/kpi_queries.sql:30-65` |
| 21 | City-wise sales | I | `src/analytics/kpi_queries.sql:68-85` |
| 22 | Top-selling products | I | `src/analytics/kpi_queries.sql:88-109` |
| 23 | Inventory turnover | D | `src/analytics/kpi_queries.sql:157-184` |
| 24 | Average delivery time | I | `src/analytics/kpi_queries.sql:187-205` |
| 25 | Seasonal demand trends | P | `src/analytics/kpi_queries.sql:208-250`, six months of generated sales |
| 26 | New versus returning shoppers | I | `src/analytics/kpi_queries.sql:253-285` |
| 27 | Customer lifetime value | I | `src/analytics/kpi_queries.sql:288-336`, historical revenue proxy |
| 28 | Market basket analysis | P | `src/analytics/kpi_queries.sql:339-386`, customer-day baskets |
| 29 | Architecture diagram | P | `docs/ARCHITECTURE.md:7-92`, some inaccurate integration edges |
| 30 | Data pipeline code | P | `src/ingestion/`, `src/transformation/` |
| 31 | Analytical dataset | P | `docs/sample_dataset/`, independent samples |
| 32 | Storage and security plan | I | `docs/STORAGE.md:1-189` |
| 33 | Data quality documentation | I | `docs/DATA_QUALITY.md:1-54` |
| 34 | Analytics scripts | I | `src/analytics/kpi_queries.sql:1-421` |
| 35 | Interactive dashboard | R | `frontend/src/app/page.tsx:22-151`, `src/app_enhanced.py:77-334` |

Totals are 16 implemented, 10 partial, 4 requiring runtime verification and 5 defective.

## Component classification

| Classification | Components and rationale |
|---|---|
| Retain | FastAPI, DuckDB for analytics, Parquet as an interchange format, React/TypeScript presentation primitives, stat cards, skeletons, product-pair display, prediction logging concept and npm lockfile. These have independent reuse value. |
| Refactor | Generator, batch ingest, cleaner, SQL schema and KPI queries, warehouse connection utility, shipment and sample exporters, access views, API server, most Next.js components and types, ML workbench, API smoke test, Python dependency setup, Docker files and documentation. Preserve useful behavior while correcting contracts, security and consistency. |
| Rewrite | Adaptive schema manager, scheduler, WebSocket simulator for operational use, warehouse builder, SCD Type 2, inventory loader, partition export lifecycle, authentication and config, frontend API adapter, schema review, predictive engine, alert mechanism, KPI/schema/ML tests and runtime diagnostics. The current designs lack foundational guarantees. |
| Remove after replacement | Standalone customer/store initialization, builder compatibility wrapper, main Streamlit application after UI migration, unused starter assets and the import/compile diagnostics. |
| Introduce | Operational orders and order items, inventory movements, transfers, procurement, migrations, user sessions and store-scoped permissions, immutable audit trail, ingestion checkpoints, approvals, notification adapter, model evaluation/versioning, backup/restore, process supervision, desktop installers, automated tests/CI and observability. |

## Alternative branches

- `main` and `retailos-v2` shared `18c919f`. The local tracking ref `origin/deployment-app` was at `9e0db46`, with 2 branch-only commits, 10 baseline-only commits and 79 changed files. It contains a second FastAPI entry point, a duplicate Next.js starter, older Streamlit navigation, and threshold-based recommendations with fixed probabilities. There is a five-minute alert check and an attempted write to `auto_reorders`, with no corresponding initialization in that branch. See `origin/deployment-app:src/intelligence/ml_predictive_engine.py:39-95`.
- The local tracking ref `origin/streamlit-dashboard` was at `8d9ba06`, with 3 branch-only commits, 15 baseline-only commits and 1,561 changed files. The historical Streamlit KPI page reads six CSV extracts. Its Prophet, Random Forest and Gradient Boosting code includes schema mismatches, rule-derived targets and random splitting of time-dependent data. See `origin/streamlit-dashboard:streamlit_kpi_dashboard.py:309-328` and `origin/streamlit-dashboard:src/intelligence/ml_predictive_engine.py:70-357`.
- Parquet metadata on the historical Streamlit branch showed zero inventory and shipment rows and 98,670 rows in the sales export. Each of 728 date-region folders held two Parquet files with identical pre-footer payloads. A combined scan of those files would count 197,340 sales rows. That is a verified historical artifact defect. The same exporter leaves a repeat-write risk at the baseline.

## Runtime limitations

Stage 0D performed static inspection, Python AST parsing, sample CSV checks, lockfile inspection and historical Parquet metadata and payload comparisons. Dependency installation, project imports, tests, services, warehouse reads or writes, and model training were outside that stage. Historical reports of timings, successful builds and model behavior were treated as historical claims. Installation, SQLite or other operational-store decisions, exact DuckDB lock behavior, end-to-end KPI reconciliation, predictive quality and Windows/macOS packaging remained open. No stack was selected.
