# RetailOS 2.0 project status

RetailOS V2 is the Windows desktop application under `v2/`. The consolidation branch is `retailos-final-polish`. The annotated `retailos-v2-baseline` tag preserves the original prototype at `18c919f1eaa9525678d90260af0f70e568f66400`.

| Stage | Status | Deliverable |
|---|---|---|
| 0A–0C | Accepted | Prior project checkpoints |
| 0D | Accepted | [Static repository audit](STAGE_0D_STATIC_AUDIT.md) |
| 0E.1 | Accepted | [Isolated environment and dependency results](STAGE_0E1_ENVIRONMENT_VERIFICATION.md) |
| 0E.2 | Accepted | [Data pipeline and warehouse runtime verification](STAGE_0E2_DATA_PIPELINE_WAREHOUSE_VERIFICATION.md) |
| 0E.3 | Accepted | [KPI and API runtime verification](STAGE_0E3_KPI_API_RUNTIME_VERIFICATION.md) |
| 0E.4 | Accepted | [Service lifecycle, concurrency and recovery audit](STAGE_0E4_SERVICE_CONCURRENCY_RECOVERY_AUDIT.md) |
| 0E.5 | Accepted | [ML, decision and alert runtime audit](STAGE_0E5_ML_DECISION_ALERT_RUNTIME_AUDIT.md) |
| 0E.6 | Accepted | [Frontend and dashboard runtime verification](STAGE_0E6_FRONTEND_DASHBOARD_RUNTIME_VERIFICATION.md) |
| A | Accepted | [Architecture, Windows launch instructions and foundation checks](V2_ARCHITECTURE.md) |
| B | Accepted | [Local enrollment, sessions, user administration and store permissions](V2_ARCHITECTURE.md#local-identity-and-access) |
| C | Accepted | [Catalog, stock ledger, orders, reversals and publication markers](V2_ARCHITECTURE.md#retail-operations) |
| D | Accepted | [Data Hub imports, quarantine and reconciled DuckDB publication](V2_ARCHITECTURE.md#data-hub) |
| E | Accepted | [Nine KPI categories and store-scoped analytics](V2_ARCHITECTURE.md#analytics) |
| F | Accepted for the demonstration release | [Synthetic evaluation and model coverage limitations](V2_ARCHITECTURE.md#predictive-intelligence) |
| G | Accepted | [Decision Centre, procurement, immediate transfers and automation](V2_ARCHITECTURE.md#decision-centre) |
| H.1 | Verified | [Local security, Stage G upgrade, account recovery and backups](V2_ARCHITECTURE.md#workspace-recovery) |
| H.2 | Verified on the build laptop | [Standalone Windows x64 packaging and installer](V2_ARCHITECTURE.md#windows-distribution) |
| H.3 | Verified locally, pending owner acceptance | [Integrated acceptance and Windows 2.0.0 release candidate](WINDOWS_RELEASE.md#verification-and-performance) |
| U1 | Verified locally, pending owner acceptance | [Application shell and executive dashboard](STAGE_U1.md) |
| U2A | Verified locally, pending owner acceptance | [Inventory and advanced analytics workspaces](STAGE_U2A.md) |
| U2B | Verified locally, pending owner acceptance | [Isolated synthetic retail data generator](STAGE_U2B.md) |
| U3 | Verified locally, pending owner acceptance | [Point of sale, checkout and receipts](STAGE_U3.md) |
| N1 | Verified locally, pending owner acceptance | [Master–Store runtimes and secure enrollment](STAGE_N1.md) |
| N2 | Verified locally, pending owner acceptance | [Offline Store operations and durable synchronization](STAGE_N2.md) |
| N3 | Verified locally, pending owner acceptance | [Network operations workspace and consolidated reporting](STAGE_N3.md) |
| M | Verified locally, pending owner acceptance | [Retail forecasting and inventory risk](STAGE_M.md) |
| D | Verified locally, pending owner acceptance | [Policy-governed decision intelligence](STAGE_D.md) |
| W | Simulation and adapter mocks verified locally | [WhatsApp notifications and consent](STAGE_W.md) |
| R | Locally qualified release candidate, pending owner acceptance | [Windows 2.1.0-rc.1 Preview installation and qualification](STAGE_R.md) |
| P | RC2 built and packaged runtimes verified. Installer acceptance pending | [Final product polish and release status](STAGE_P.md) |
| P2 | Repository consolidation | [Removal manifest and publication plan](STAGE_P2.md) |

The accelerated plan supersedes standalone 0E.7–0E.9. Stage H is the final accelerated stage. Advanced optimization, WhatsApp, conversational AI, macOS packaging and enterprise infrastructure are deferred.

Stage G passed all 24 V2 backend tests, the production frontend build and the Windows Electron workflow on December 23, 2026. Procurement supports whole-order receipts, transfers post immediately, and automation creates proposals and local alerts for review.

Stage H passed all 28 backend tests with the bundled runtime, the production frontend build, the three-launch Electron business workflow, and packaged Windows tests. Installation and uninstallation were verified on the development laptop. Independent clean-machine verification and owner acceptance remain pending.

## Baseline findings carried into V2

- The historical warehouse, batch scheduler and simulated order stream have separate data paths. Establish a single source for operational transactions and agree how those transactions update analytical facts.
- Stage 0E.4 confirmed that an independent scheduler connection blocks API reads and streaming writes. Health still reports success. A startup lock can leave role views unavailable until restart. Centralize write ownership and define readiness and recovery before running these services together.
- The scheduler fails before dispatch without a running event loop. Independent batch jobs can report success after export failure. A matched live order left sales and stock unchanged, and a committed order missed its subscriber. Stage 0E.5 verified training-enabled streaming on synthetic data, repeated alerts and a generator that outlives server cancellation.
- Interrupted replacement left sales missing or inventory empty. The combined DuckDB 2.0.1 build still fails at shipment registration and loses all 23 previously loaded shipments in the synthetic fixture. A safe publication boundary and tested recovery procedure are required.
- Default demo credentials, browser-exposed keys and incomplete store isolation prevent use with real business data.
- All 34 recommendations returned in the Stage 0E.5 decision API probes were labeled executed without matching business transactions. Concurrent predictions reused one ID, the workbench ranked Low before Critical and the Reorder button left the database unchanged.
- Stage 0E.6 reproduced nine current-day orders displayed as zero, stale KPI cards until reload, and approval history inconsistent with the selected request. The browser also labeled a stale zero-unit recommendation executed. These controls and displays require verified state before operational use.
- With pandas 3.1.2, the CSV cleaner fails on the date comparison. Runtime checks confirmed null customer surrogate keys, duplicate current versions, store-key reassignment and sales duplication on partition replay.
- Stage 0E.3 exercised all nine KPI categories and 17 registered routes. Turnover mixes store and chain aggregation, growth skips empty months, and customer-day baskets merge separate orders. Null or zero values cause HTTP 500 on several routes, and the health route reports success with an uninitialized warehouse.
- Both models learn formulas from their inputs and use all-history line statistics labeled as seven-day demand. The application has no held-out evaluation. On one independent synthetic horizon, the classifier missed 73 of 119 shortages. No real-world accuracy is established. Retraining did not replace the resident stream model.
- Dependency resolution, fresh setup and frontend checks for the original application are tracked in 0E.1. V2 uses separate project-local locks and environments.

## Git policy

Preserve baseline history, attribution and tag. Agents create granular, meaningful Conventional Commits when the task authorizes them. Only the repository owner pushes, once per accepted development substage. Internal checkpoints need no separate push. See [AGENTS.md](../../AGENTS.md).
