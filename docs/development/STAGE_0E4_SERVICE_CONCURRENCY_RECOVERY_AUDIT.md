# Stage 0E.4 — Service lifecycle, concurrency and recovery audit

## Executive summary

**Audit complete, pending owner acceptance. The baseline cannot safely operate as multiple cooperating services against one warehouse file.** The API served valid revenue until a scheduler connection acquired the file. Then health stayed green and revenue failed. Releasing a startup lock restored plain queries, but role views required another startup. A rebuild interrupted after its first drop left the entire sales table missing. Interrupting inventory replacement left 27 sales and zero inventory rows.

The scheduler failed before dispatch on both launches. A separate job run reported success after a partition failure. A matched five-unit order reached live storage and a subscriber without changing stock, customer records, sales or daily revenue. A durable insert could also go undelivered. These are separate failures of ownership, publication and recovery.

Of **39 assessed capabilities**, 14 were VERIFIED, 3 PARTIALLY VERIFIED and 22 FAILED. All 39 observations passed the evidence checks. The denominator includes engine controls and harness cleanup. It excludes blocked and untested paths. It measures neither production readiness nor 22 independent root causes. No fixes, dependency changes or architecture selection were made.

## Environment and checkpoint

- 20 December 2026, Windows 11 x64, branch `retailos-v2`, clean start at `ee26bddde2b835e96173d443d9e25ebb200c93c5`. The local `origin/retailos-v2` matched, 0 ahead and 0 behind. No remote refresh. Annotated `retailos-v2-baseline` object `e75bf439eebce2512a87e88bdbe3b4ff1dc0230b` still resolves to `18c919f1eaa9525678d90260af0f70e568f66400`. Baseline differences at entry were AGENTS and development documentation only.
- Evidence root **E** is `C:\Users\jimk7\Desktop\Projects\DevspaceHackathon\RetailOS-runtime-audit\evidence\stage-0e4`. All file references to cases, logs and drivers below are relative to E. The isolated workspace is two levels above E. Its root had no warehouse before or after.
- Python 3.12.10, DuckDB 2.0.1, pandas 3.1.2, PyArrow 26.0.1, FastAPI 0.168.3, Uvicorn 0.58.0, APScheduler 3.11.3, websockets 17.4, Streamlit 1.68.0, Node 24.16.0, Next.js 16.1.6. The 52-distribution freeze matched 0E.1. The 351 installed frontend package versions matched the lock and installed metadata before and after.
- Archive SHA-256 `30a7cc2f579f27b6c9af8a70c15f9ac4f1129f868f774059a430b1c588a06c78`. All 86 files matched the export. Case Python sources matched archive bytes. All 1,965 prior evidence files matched the preflight manifest at completion. Existing manifests independently verified 1,317 older files, 102 Stage 0E.2 artifacts and 15 Stage 0E.3 databases. Previously unmanifested files have a before/after comparison only.
- Initial physical memory was 15.69 GiB total and 2.61 GiB available. Disk space was 107.33 GiB free. One unrelated Node process and 30 TCP listener entries were present. No existing RetailOS service was identified. The final inventory showed the same Node PID and listener set. See `initial-host.json`, `final-host.json`, `cleanup.json`.
- **33 disposable cases, 95 snapshots.** Each populated case started from a closed copy of the synthetic 0E.2 `shipment-standalone` database, SHA-256 `387faad002c543b18217161ea3c0e51d4c81eb6f919ab5da5dac871dde18f3dc`, 3,420,160 bytes. The missing-file case recorded absence before startup. Each `cases/<name>/initial.json` records the exact initial files, hashes, row counts and SQL. The seed had 24 customers, 20 products, 20 stores, 366 dates, zero external events, 27 distinct sales totaling 59 units and 1,752 revenue, 24 inventory rows totaling 214 units and 23 shipments. All sales dimension joins resolved. Inventory sums span snapshots and serve as integrity checks only.

### Safety and measurement choices

Startup review covered the API lifespan, scheduler imports, jobs, stream constructor, ML constructor, dashboard scripts, installed launchers and client request hooks before execution. All listeners used 127.0.0.1 and OS-assigned free ports. Occupied-port tests used audit-owned sockets. API keys were synthetic and ephemeral. Uvicorn ran one worker without reload. Next used a copy of the existing production build, offline npm configuration and disabled telemetry. Streamlit ran headless with an isolated home, telemetry off and refresh off. No business system, browser assets, external notifications, generator CLI or model training ran.

The harness used two concurrent workers for contention. Python thread barriers and per-case file signals held transactions or jobs open until the competing operation completed. Selected Python line events paused unchanged code **after** a specific durable action. Only a participating child invoked `os._exit(73)` on release. This bypasses normal cleanup in that child. Timing reflects those deliberate holds. Abrupt exit covered a process failure only. No machine or storage failure was simulated. The harness used 25 GiB disk and 1 GiB available-memory stop thresholds, bounded waits and per-process timeouts. It never terminated another user's process.

## Runtime architecture and service ownership

The diagram maps source paths. A dashed link identifies a route limited by startup or training restrictions. Arrows identify callers. The batch does not call the builder, and no order-to-facts or order-to-stock path was found.

```mermaid
flowchart LR
  Browser["Next.js browser client"] -->|six HTTP reads| API["Uvicorn / FastAPI"]
  API -->|startup RW views, request RO| DB[(retail.duckdb)]
  Scheduler["Scheduler process / asyncio"] -->|RW runs, metrics, schema| DB
  Scheduler -. "job, CLI fails before dispatch" .-> Batch["CSV batch + cleaner"]
  Batch --> Files["Raw snapshots and cleaned Parquet"]
  Scheduler -. "job" .-> Export["Partition export"]
  Export -->|RW connection, reads facts| DB
  Export --> Parts["Date and region Parquet"]
  Files -->|manual build input| Build["Warehouse builder / loaders"]
  Build -->|RW replacement| DB
  Stream["WebSocket process / asyncio"] -->|RW live orders and alerts| DB
  Stream -->|broadcast| Client["External subscriber, audit client only"]
  Stream -. "constructor" .-> ML["ML engine / trains on init"]
  Scheduler -. "retraining job" .-> ML
  ML -->|RW reasoning log| DB
  UI["Streamlit main / script threads"] -->|cached RO| DB
  Review["Schema UI / ML workbench"] -->|RW directly or via engine| DB
```

**R** means the named path was exercised, **C** means a component was isolated, **S** means source inspection only in this stage. RO and RW denote the requested connection mode. Paths below are relative to `src/` unless otherwise shown. Scripts without a service loop run synchronously in their invoking process and have no independent jobs. Each SQL statement commits independently unless a transaction is named. Files are outside those transactions.

| Component and entry | Owner, startup and shutdown | Connection, work, dependencies and failure behavior |
|---|---|---|
| R · `api/server.py:28–54`, `storage/warehouse.py:31–46`, `analytics/{kpi,secure_views}.py` | Uvicorn event loop owns lifespan. Sync routes use worker threads. Server shutdown drains requests. | Startup RW creates four access views. Per-query RO context closes in finally. Startup exceptions print a warning. Ordinary SQL failures can surface as 500. Health never probes DB. API keys come from the environment. No scheduler or trainer runs here. |
| R/C · `ingestion/batch_scheduler.py:19–68,239–341` | Direct CLI constructs scheduler, registers jobs and calls start. Intended asyncio loop, interrupt handler only around later work. | Persistent RW handle creates run and metric tables. Separate status, metric and cleanup statements. No explicit close. File and stderr logs. Constructor errors propagate. Jobs catch many errors. Synchronous I/O inside async jobs can block the loop. |
| R · `ingestion/batch_pipeline.py:72–138,234–286`, `transformation/data_cleaning.py:19–145` | CLI or scheduler coroutine runs pandas inline. Returns or raises, no worker supervision. | CSV reads, time-stamped Parquet, optional quarantine CSV, separate cleaned file and report. No DB handle or atomic publication. Three read attempts, then zero counts. Cleaner prefers CSV and propagates errors. |
| C · `ingestion/adaptive_schema_manager.py:19–88,175–230` | Scheduler constructs and initializes it. Also callable independently. | Additional RW handle creates sequences, log and approval queue. Separate inserts, no explicit close. Registry initialization ran. Scheduled rows never went through its policy. Setup errors reach the job. |
| C · `ingestion/websocket_streaming.py:27–70,84–218` | CLI constructs, then asyncio starts an untracked generator before serving clients. Handler registers and unregisters in finally. | Persistent RW for live orders and alerts, separate inserts and broadcasts. No close or task join. Optional import succeeds here, leading to training on construction. Generator catches loop errors and waits 3 s. Broadcast gathers exceptions without checking them. Incoming frames are discarded. No independent application subscriber found. |
| R · `storage/warehouse_builder.py:13–28` delegates to `transformation/build_schema.py:317–348` | CLI or callable, one foreground build, close in finally. | RW. Checks some files, drops tables, reloads dimensions and facts from CSV and Parquet, calls loaders on that handle. Exceptions escape after earlier commits. |
| R · `storage/populate_inventory.py:19–74`, `storage/populate_shipments.py:26–82` | Builder borrows handle or each CLI owns and closes a fresh one. | Map CSV to dimensions, stage, delete, then insert. Missing inputs or registration failures propagate. No transaction spans replacement. |
| S · `transformation/{load_initial_customers,load_stores,scd_type2}.py`, each `main()` | Independent foreground utilities. No explicit connection teardown. | Direct RW, local CSV/history, dimension creation, replacement or version changes. Multiple statements, no coordinated repair of referencing facts. Exceptions can end a partial run. |
| R/S · `storage/partitioning.py:11–107`, `storage/export_sample_dataset.py:24–74` | Scheduled sales export exercised. Benchmark and sample CLIs inspected. | Export and benchmark open RW for reads and close on selected exits. Date/region Parquet appends outside DB. Caller suppresses export errors. RO sample exporter closes in finally and writes separate CSVs. |
| R/S · `storage/access_control.py:34–168` | API borrows a startup handle. CLI opens RW and closes in finally. | View DDL per statement. Standalone verification and samples require populated facts. Library errors propagate to lifespan. |
| R · `app_enhanced.py:23–31,88–114,177–187,331–334` | Streamlit owns server and script threads. Reruns share a cached resource. Optional five-second refresh is off by default. | Cached RO without explicit close. Reads stream, schema, ML and run logs. Broad catches can display zeros or hide errors. HTTP health and two separate script renders exercised. |
| S · repository `dashboards/schema_dashboard.py:12–104`, `dashboards/ml_dashboard.py:16` | Streamlit script reruns. Review buttons update status. ML workbench constructs an engine at load. | Schema UI uses RW and closes at normal end, reruns/errors can skip close. ML handle belongs to its engine. Both depend on initialized local tables. No group transaction. |
| R · repository `frontend/package.json`, `src/app/page.tsx:22–28`, `src/hooks/useApi.ts:12–45`, `src/services/api.ts:30–76` under frontend | Next production Node process, signal cleanup. Browser effects fetch six KPIs and ignore results after unmount. | HTTP only, configured public API URL/key. No DB, WebSocket, durable queue or polling. Hook records errors. Only server HTML exercised. |
| S · `intelligence/ml_predictive_engine.py:57–85,105–145,210–235` | Caller constructs synchronously from CLI, workbench, stream or retraining job. | Long-lived RW, initializes log and trains from analytical data. Prediction logs via MAX + 1 and a separate insert. No explicit close. Caller may catch failures. No durable model handoff found. |
| S · `analytics/kpi.py:272–307`, scheduler `:185,230–237`, stream `:144–174` | Decision reads on request. Failure alert awaited inline. ML alerts inline in generator. | RO decision errors return an empty list. A log row can be labeled executed. No order mutation. Failure alert is a no-op. ML alert insert and broadcast are separate operations. |
| S · `verify_runtime.py:24–114`, repository `test_kpi_queries.py`, `test_schema_manager.py`, `architecture/test_ml_engine.py`, `smoke_test_api.py` | Manual diagnostic processes. The runtime checker uses asyncio and constructs components. | Direct RW probes, view/registry writes and ML constructors, or loopback HTTP in the smoke test. Mixed explicit close and process cleanup, errors printed or caught. No production supervisor. |

The container commands in `Dockerfile.backend`, `Dockerfile.frontend` and `docker-compose.yml` describe separate API and UI processes. They do not coordinate all warehouse users. No containers were started. Config-based paths resolve under the source tree while several standalone utilities use relative paths. Each case used matching working and source roots to ensure real contention on the same file.

## Service startup and shutdown

| Case | Classification | Observation |
|---|---|---|
| `api-live` | VERIFIED | Four sequential starts on one port. Three graceful exits 0, one controlled abrupt exit 73, subsequent restart successful. Healthy daily revenue returned 490 and 1,262. Every measured stop released its port. |
| `api-live/occupied`, `bad-config` | VERIFIED | Second Uvicorn initialized lifespan, then failed bind with Windows 10048, exit 3. Incumbent kept serving. CLI rejected noninteger port, exit 2. Scheduler rejected invalid WS_PORT on config import, exit 1. This tests integer parsing only. |
| `api-missing` | FAILED | Lifespan created a 12,288-byte empty file. View creation warned. Health 200, daily revenue 500. |
| `api-contended` | FAILED | With scheduler RW already held, health 200 and revenue 500. Release restored revenue 200, but analyst sales still failed with missing view. Restart created four views and analyst sales returned 200. |
| `dashboard`, `ws-live/reader` | VERIFIED host, FAILED data | Streamlit health 200, signal shutdown exit 0. Two AppTest renders against nine live rows both showed zero orders and a misleading missing-table warning. No page interaction or ML workbench. |
| `web-ui` | VERIFIED | Existing Next build served GET / with RetailOS dashboard title. Harness emitted SIGTERM to the registered Node handler, exit 0 and port released. Browser execution NOT TESTED. |
| `scheduler` | FAILED | Two direct CLI launches exited 1 before immediate ingestion. Monitoring tables persisted, zero runs. |
| Original WebSocket launcher and ML workbench | BLOCKED | Constructor calls training when the installed ML import succeeds. Unchanged methods were tested separately below. |

The completed API series recorded **27 explicit HTTP checks** including health, 20 HTTP 200 and seven HTTP 500. Readiness polling, Streamlit and Next requests are excluded. No automatic application-level lock retry was observed.

## Scheduler verification

`python src/ingestion/batch_scheduler.py` called `setup_schedules()` then `AsyncIOScheduler.start()` at line 325 before entering a loop. Installed `apscheduler/schedulers/asyncio.py:36` called `asyncio.get_running_loop()` and raised `RuntimeError: no running event loop`. The subsequent `asyncio.run()`, `run_forever()` and shutdown handler were never reached. A later nested-loop failure is a static risk only.

**Independent component tests in `jobs`.** The original registration was invoked twice in a running loop. Eight pending entries resolved to four when started **paused** with replacement enabled. Each showed max instances 1, coalescing enabled and one second of misfire grace. The definition specifies batch every six hours, ML at 02:00 daily, quality every 30 minutes and cleanup Sunday 03:00. The four IDs were `batch_ingestion`, `ml_retraining`, `quality_checks`, `cleanup`. The paused scheduler stopped. Its DB handle still answered queries. No original cron job fired.

A separate allowlisted scheduler dispatched only the real quality and ingestion functions plus bounded test coroutines. It skipped two overlapping runs of a held 120 ms interval job, missed one deliberately late execution, recorded an intentional ValueError, then continued. Three jobs completed at executor level. The real quality function swallowed a missing `quarantine_log` error. The real batch returned a failed status after the CSV date comparison, yet APScheduler classified the call as executed. This verifies independent executor behavior only. Actual long-running job coordination, cross-process deduplication and cancellation during a real scheduled job remain unverified.

- **CSV path.** Seven input tables supplied 156 rows, including 40 transactions. The job published seven snapshots before the pandas comparison failed. The failed run recorded zero processed. In `ingest`, interruption after the first customer file left a permanent running row. Two fresh attempts both failed. Fifteen new raw Parquet files remained, including three customer snapshots totaling 72 rows and two transaction snapshots totaling 80. The pre-existing cleaned file is excluded from those 15.
- **Typed fallback.** In `fallback`, the CSV for transactions was intentionally absent. The reader tried three times with one- and two-second waits. The cleaner used a separate typed 40-row Parquet and produced 31 rows. Two jobs reported success and 116 processed each from the six readable CSVs. Sales, inventory, shipments and customers stayed identical. Four partition files became eight. Reading the partitions returned 54 sales and 3,504 revenue. No scheduled warehouse load occurred.
- **Error reporting.** In `export-error`, a file occupied the intended partition parent. The exporter logged Windows error 3, wrote no partitions and the job returned success. All three success paths attempted four metric inserts each. All 12 failed on NULL `metric_id`, yielding zero metrics. See `logs/{jobs-isolated,ingest-*,fallback-*,export-error-single}.err`, `queries.json` and the corresponding run tables.

## Streaming verification

**PARTIALLY VERIFIED.** Import confirmed ML enabled. Full construction was BLOCKED by the training prohibition at `websocket_streaming.py:65–66` and `ml_predictive_engine.py:74`. For component tests only, `stream.py` and `targeted.py` used an uninitialized instance, supplied loopback state, a real disposable connection, original table DDL extracted from source and no ML engine. They invoked the unchanged methods without editing application code. The client was an audit subscriber using real WebSockets. No baseline consumer that processes orders was found. These tests cannot establish integrated startup, alerts or ML-driven state changes.

| Scenario and evidence under `cases/` | Generated | Order frames received | New live rows | Reconciliation |
|---|---:|---:|---:|---|
| `ws-live/live-events.json` | 6 | 3 | 6 | Received 2, 3, 5 in order. 1 preceded subscription, 4 fell in the deliberate disconnect, 6 followed server cancellation. Client count returned to zero. |
| `ws-live/restart-events.json` | 2 | 1 | 2 | Resumed at 7 from MAX + 1. Received 8. No historical replay. |
| `ws-busy/occupied-state.json` | 1 | 0 | 1 | Failed bind to an audit-owned port still left a running generator and a row. |
| `ws-scheduler` | 2 | 1 | 2 | While the scheduler held RW, open failed before generation. Manual restart after release produced 1 and 2. Received 2. |
| `ws-cut/cut-events.json`, `reopened.json` | 1 | 0 | 1 | Process exited just before broadcast, after INSERT. Client got welcome only and abnormal close 1006. |
| `ws-cut/restart-events.json` | 2 | 1 | 2 | Restart generated 2 and 3. Received 3. The missed order was never recovered. |
| `ws-linked/linked-events.json` | 1 | 1 | 1 | Connected before calling the original generator with spike mode for an existing product/store. Received 1. |
| **Generated total** | **15** | **7** | **15** | Eight unmatched deliveries across deliberately different conditions. Zero generated inserts rejected, zero duplicate generated IDs within each database. This is not a loss-rate estimate. |
| `ws-live/replay-state.json` | 0 | 0 | 1 | Independent SQL replay of the first persisted row using the original INSERT. Nine live rows, eight distinct IDs. This was a persistence control, not a network redelivery. |

**Inbound direction.** A line trace observed all seven frames at the handler's `pass` in send order. One valid synthetic order, an identical repeat, malformed JSON, missing fields, an unknown type, an array and binary data produced zero acknowledgments, zero explicit rejections, zero inserts and seven ignored messages. No input validation, deduplication or order-ingestion contract is implemented there. Outbound frames include ID, product, store and price but omit quantity and timestamp.

**State and cancellation.** All 15 generated orders plus one SQL duplicate remained durable in the respective databases. The ordinary randomly generated codes matched zero warehouse product/store pairs. The matched control used P001/S001, quantity 5 and price 2,786.84. Its stock sum stayed 30. All seeded table hashes were unchanged, including sales, customers and inventory. The original daily KPI returned the same two days and 1,752 total. There was no analytical promotion. Cancelling the server closed clients with 1001, but the generator remained active and its handle usable. The harness explicitly cancelled the remaining task and closed its connection. This demonstrates leakage within a surviving event loop. It does not establish a surviving process after loop teardown.

## Concurrency test matrix

DuckDB's [native file concurrency model](https://www.duckdb.org/docs/current/connect/concurrency) permits multiple RO processes or a single RW process. Within that writer process, separate connections can update disjoint rows and conflicting updates can fail. [Transaction management](https://duckdb.org/docs/current/sql/statements/transactions) describes snapshot isolation and explicit rollback. These controls concern direct local files. Remote protocols and shared catalogs were outside this test. **The observed lock refusals and row conflict are expected engine behavior.** RetailOS requires incompatible owners to work simultaneously and has no coordinator.

| Scenario, case | Synchronized operation and result | Classification |
|---|---|---|
| 1 · `engine-ro` | One RO connection returned 27 and 1,752, then closed. | VERIFIED |
| 2 · `engine-read` | Two threads, separate RO transactions behind a barrier. Both returned 27 and 1,752. | VERIFIED |
| 3 · `owner-ro` | Independent RO holder and reader succeeded. RW rejected during hold. Fresh RW succeeded after close, stock control total 214 → 215. | VERIFIED |
| 4 · `engine-snapshot` | Two RW-mode connections, one logically reading. Reader saw 1 before and during update, still 1 after writer commit, then 2 after reader commit. Separate original KPI RO open alongside scheduler RW failed with different-configuration error. | VERIFIED engine, FAILED app |
| 5 · `owner-rw`, `owner-ro` | RW holder blocked independent RO. Reverse mode also blocked. Windows identified the holder process. | VERIFIED restriction |
| 6 · `owner-rw` | Second writer denied. Holder committed 214 → 215. A new writer after release reached 216. | VERIFIED restriction |
| 7 · `engine-separate` | Two thread-owned RW transactions overlapped on different rows. Both committed, 214 → 217. | VERIFIED |
| 8 · `engine-same` | First transaction held the change. Second got Conflict on update and rolled back. First committed, 214 → 215. | VERIFIED |
| 9 · `ingest` | Revenue before, during first committed raw file and after exit/reopen returned 200, 500, 200. Health stayed 200. | FAILED availability |
| 10 · `rebuild` | Revenue before, after the first DROP while held and after exit/reopen returned 200, 500, 500. Lock failure became missing-table failure. | FAILED availability and integrity |
| 11 · `ws-scheduler`, `api-live`, `ws-live` | Scheduler RW excluded the independent stream writer and API RO. Streamlit cached RO allowed another RO but blocked RW. Retry required release or exit. | FAILED coexistence |
| 12 · `tx-crash` | Independent reader denied before abrupt exit. RW reopen recovered the committed work, then a new RO process succeeded. | VERIFIED engine |

The driver used barriers around BEGIN, update, read and COMMIT, or waited for a process readiness marker before probing. Unless noted, application work used statement autocommit. Retries were new harness attempts after a recorded release. `timeline.jsonl` records native worker/thread IDs, UTC and monotonic times, query starts, results, exceptions, connection modes and release events. `launch.jsonl` and `commands.jsonl` distinguish Windows launcher PIDs from worker PIDs. No inference about request-thread identity was made from the driver's HTTP timings.

## Transactions, atomicity and recovery

| Case | Before → after | Interpretation |
|---|---|---|
| `tx-commit` | Revenue 1,752 → 1,762, sales units 59 → 60, stock 214 → 213 | VERIFIED explicit two-table commit. These are synthetic row updates to test atomicity, not a checkout implementation. |
| `tx-rollback`, `tx-fail` | All original table hashes identical | VERIFIED explicit rollback after writes and after an invalid stock conversion before commit. |
| `tx-partial` | Revenue 1,762, units 60, stock still 214 | VERIFIED autocommit control. The same conversion failure left the preceding sale update durable. |
| `tx-crash` | 185-byte WAL before reopen. Stock 221, sales 1,752 | VERIFIED previous committed +7 survived. Pending sale change vanished. |
| `inventory-cut` | 24 inventory records → 0 while 27 sales remained. Manual loader restored 24 and the original hash. | FAILED atomic replacement. Interrupted after DELETE and before INSERT, 349-byte WAL. |
| `rebuild` | After DROP, 105-byte WAL. Sales table missing, 24 inventory and 23 shipment records left. Retry brought back 27 sales but zero shipments. | FAILED rebuild. Four view definitions remained, dependent sales reads failed. The sales join could no longer be evaluated. |
| `rebuild-original` | An uninterrupted run on a fresh populated copy retained 27 sales and 24 inventory records but erased all 23 shipments. | FAILED even without interruption. The original combined call raised ResourceInUseException during registration. |
| `ingest` | First file and running status survived a 2,611-byte WAL. Two failed runs followed. | FAILED recovery. Continued from a new run ID without reclaiming the stale run or rolling back outputs. |
| `ws-cut` | 887-byte WAL. One committed live order survived before the next two were generated. | VERIFIED persistence, FAILED delivery recovery. No durable subscriber position. |

Each interrupted case recorded the main file and any WAL size and digest **before** opening RW for inspection. This explicit inspection could perform engine recovery. It was followed by a closed-state digest and a final independent RO verification. All 33 terminal databases reopened with expected logical table hashes and no remaining WAL. Where sales and dimensions existed the reference join found no new unresolved sales keys. A missing table or broken view is reported separately. Aggregate agreement alone was insufficient.

The standalone shipment loader after a failed retry restored all 23 synthetic rows and matching fact hashes. Only `dim_customer` still differed from the original seeded tables. The builder assigns CURRENT_TIMESTAMP to valid_from on rebuild. Manual recovery is **PARTIALLY VERIFIED** for retained synthetic inputs. A reload cannot recover changes absent from those files.

| Recovery capability | Finding |
|---|---|
| Engine logging and rollback | VERIFIED on process exit and deliberate reopen. No evidence of physical corruption in these cases. |
| Restart and retries | PARTIALLY VERIFIED. Manual restart released locks and restored views. CSV retries use three attempts. Generator loop sleeps after caught errors. No coordinated restart of failed services or lock retry policy found. |
| Logs and quarantine | PARTIALLY VERIFIED. Scheduler file logs, stderr and run rows exist. Standalone batch supports per-row CSV quarantine. Empty required-field lists, missing quality table and zero persisted metrics undermine monitoring. |
| Durable checkpoints, dead letters, replay protection | NOT IMPLEMENTED for stream receipt, consumer offsets, run resumption or atomic batch publication. MAX + 1 is allocation, not proof of delivery. No durable notification adapter was found. |
| Backup, migration and repair | NOT IMPLEMENTED as a coordinated application procedure. The harness retained pristine copies. No automatic restore, versioned rollback or validated backup was exercised. |
| OS crash, power interruption, load, durability on other platforms | NOT TESTED. The results cover this Windows installation, these fixtures and these exit boundaries only. |

## Resource observations

- One trial per matrix case unless stated, two cooperating workers, four repeated healthy-file API starts, two scheduler CLI attempts, two dashboard renders and at most six generated events per stream trial. Process samples include imports and one watchdog thread where used. The audit never sought saturation.
- Across the nine completed API launches, spawn to first health was 1.047–1.068 s. Eight graceful exit-and-port checks took 556–679 ms. The controlled abrupt check took 409 ms. These stop measurements include the loopback connection-refusal probe. Normal daily HTTP reads took 29.21–51.86 ms. Contention errors took 128.89–239.54 ms, including 133.31 ms during ingestion and 139.23 ms during rebuild.
- The independent RO and RW handles were held for 1.224 and 1.280 s. The two concurrent RO thread queries took 4.36 and 4.45 ms. Three denied engine opens took 140–178 ms. Measured hold times include waiting for the competing interpreter. They do not estimate an intrinsic lock timeout.
- Streamlit health took 5.13 s with a 660 ms stop check. Next reported ready in 8.2 s, with the first successful page observed at 11.46 s and stop check at 417 ms. WebSocket live component first welcome took 587 ms from task launch after imports, reconnect 3 ms. Its full worker took 31.50 s including import and controlled event gaps.
- Sampled Python worker CPU time ranged from 0.17 to 2.70 cumulative seconds, 2–6 Python threads including instrumentation. Highest recorded Python working-set peak was 209.74 MiB. Node sampled 127.64 MiB RSS before shutdown. Native thread totals, whole-tree peaks and an engine-wide connection count were not measured. Explicit handle overlap, post-shutdown queries and competing opens demonstrate ownership.
- Available memory samples stayed at or above 1.54 GiB and free disk above 106.98 GiB. Observed DB sizes ranged from 12,288 to 3,682,304 bytes. Per-case file sizes and hashes are in snapshots. Cache state, tracing, deliberate waits and environment variation prevent production extrapolation.

## Defect register and reuse recommendations

Each row links the failed capability number in `checks.json` to its reproduction case. Run the named driver in the reproduction sequence and inspect `cases/<case>/`, `logs/<case>-*` and the corresponding timeline entries. Locations are relative to `src/`. Causes describe observed boundaries or source behavior. A risk is an inference about business consequences.

| Check · severity · source | Reproduce and expected behavior | Observation, cause and business risk | Architectural implication and reuse |
|---|---|---|---|
| 4, 5 · High · `api/server.py:28–54` | Start missing or under lock in `api-missing`, `api-contended`. Readiness should reflect usable dependencies and recover. | Nonfatal view warning and constant health obscure failure. Missing views persisted after unlock, disabling role reads. | Retain route shell. Separate liveness from readiness and provide a controlled initialization retry. |
| 8 · High · `app_enhanced.py:88–114,177–187` | Render `ws-live` twice. Nine orders should be recognized or a real error reported. | Queries reference absent customer, payment and source columns, as isolated in 0E.3. Broad catches displayed zero and hid the feed. Operators could interpret an outage as no sales. | Reuse presentation ideas only. Query a versioned read model and expose data freshness. |
| 9 · High · `ingestion/batch_scheduler.py:317–341` | Invoke CLI twice in `scheduler`. It should dispatch and stop cleanly. | Start runs before a loop exists. Both processes stopped before ingestion. Scheduled refresh is unavailable. | Replace launcher and teardown. Retain cadence only after business review. |
| 12–14 · High · scheduler `:119–187,211–228,280–293`, cleaner `:107–111` | Dispatch `jobs` and inspect `fallback`. Expect working quality checks, accurate job events and metrics. | Missing quarantine table is swallowed, CSV date guard misses string dtype, failure returns normally and NULL metric keys fail. Monitoring cannot signal operational loss reliably. | Rework job outcome propagation, type checks and monitoring schema. Reuse logging destinations with structured outcomes. |
| 15, 16 · High · scheduler `:138–164`, `storage/partitioning.py:34–50` | Obstruct export in `export-error`, replay `fallback`. Expect one current publication or failure. | Export exceptions are suppressed. Partition replay doubles revenue. The job never invokes promotion to facts. Stale or inflated reports can appear current. | Keep selected transforms. Replace orchestration with validated, idempotent publication and generation manifests. |
| 17 · High · scheduler `:71–89,145–187`, `ingestion/batch_pipeline.py:234–283` | Interrupt `ingest` after first file, retry twice. Expect resumable or abandoned run status. | Separate file and DB writes left an orphan running record and repeated snapshots. Retries do not reconcile prior outputs. | Replace run tracking with durable input identity, recoverable staging and explicit terminal states. |
| 19, 24 · Critical for order use · `ingestion/websocket_streaming.py:100–205` | Send seven frames in `ws-live` and generate a matched order in `ws-linked`. Operational acceptance should validate and update related state. | Handler discards input. Generator inserts only live rows. Missing quantity on the wire further prevents reliable stock consumption. Orders and stock diverge. | Retain simulator as test input only. Implement a separate validated order write path and inventory journal. |
| 20, 21 · High · stream `:209–213` | Cancel `ws-live` or occupy `ws-busy`. Expect no production after stop or failed bind. | Task starts before bind without retained ownership. It outlived serving and continued generating records in the active loop. | Replace task ownership. Bind first, supervise, cancel, await and close explicitly. |
| 22, 23 · High · stream `:37–46,90–104,126–192` | Replay the INSERT in `ws-live` and interrupt `ws-cut` before send. Expect duplicate protection and recoverable delivery. | No unique order key, durable delivery state or replay. A duplicate persisted and the committed event never reached the subscriber. | Replace persistence and delivery contract with unique business IDs, durable pending events and consumer checkpoints. |
| 29–32 · Critical · `storage/warehouse.py:38`, scheduler `:25`, stream `:33`, `app_enhanced.py:23–31`, builder `:326` | Hold owners in `api-live`, `ingest`, `rebuild`, `ws-scheduler` and `ws-live`. Expect cooperating services to retain access. | Direct RW and RO configurations conflict. Cached or long-lived handles exclude other processes. Healthy components become unavailable despite expected engine behavior. | Keep short scoped access behind a single owner or publish isolated snapshots. Replace independent file writers. |
| 36 · Critical · `transformation/build_schema.py:49–63,317–343`, inventory `:62`, shipments `:37` | Interrupt `rebuild`, then run `rebuild-original` uninterrupted. Prior complete warehouse should survive either failure. | DROP persisted independently. Combined registration failed on an unfinished result as in 0E.2. Prior sales or shipments could disappear. | Replace destructive rebuild. Validate a new generation before switching readers. Retain tested mapping SQL selectively. |
| 37 · Critical · `storage/populate_inventory.py:51–62` | Interrupt `inventory-cut` after DELETE. Stock should remain available. | Committed deletion survived without replacement. Decisions would be based on absent stock. | Replace delete/insert boundary with transactional staging. Review analogous shipment replacement at `populate_shipments.py:60–70` separately. |

## Architecture implications

Verified needs include one authority for writes, consistent connection configuration, transactional sale and inventory changes, stable event identities, recoverable ingestion, observable failure states and explicit startup, shutdown and retry ownership. A restart must reconcile pending work before claiming readiness. Replacement and migration must protect the last validated data, with tested backup and restore. These requirements do not select a database.

| Conceptual option | What it addresses | Trade-off to evaluate |
|---|---|---|
| One local service owns the embedded database | Serializes writer entry, provides consistent connections and transaction boundaries, lets dashboards query through an API. | Long analytical work and rebuilds still need scheduling, isolation and a recovery policy. |
| Operational store plus separately published analytical snapshots | Keeps orders and stock together, isolates rebuilds from checkout and lets readers hold a stable analytical generation. | Requires durable change capture or export, freshness guarantees, replay, reconciliation and recovery of two data sets. |
| Coordinated client/server storage for shared writes | Can support independent clients when multiple operators or devices require them. | Requires deployment, offline behavior, migration, support and backup evaluation for desktop use. |

A dedicated operational database, physically separate analytics, a broker and distributed workers remain options. First establish ownership, correctness and recovery objectives. Reuse the API surface, independent KPI tests, selected loaders and frontend components after correcting their contracts. Keep DuckDB as a candidate for analytical workloads. Replace the scheduler launcher, destructive publication path and operational use of the simulator. No evidence here establishes model quality.

## Evidence and reproduction

| Evidence in E | Contents |
|---|---|
| `initial-host.json`, `final-host.json`, `before.json`, `after.json`, `*-freeze.txt`, `npm-versions.json`, `source.json`, `previous.json` | Sanitized host, Git refs, file and dependency integrity. |
| `*.status`, `*.stdout`, `*.stderr`, `config.json`, `launch.jsonl`, `commands.jsonl`, `logs/` | Outer command, elapsed time, timeout, child argv, CWD, PID, exit where captured, output and traces. The runner clears PYTHONPATH and creates an unrecorded random key. |
| `ownership.mmd`, `timeline.jsonl`, `summary.json`, `cleanup.json` | Ownership, process and thread operations, barriers, timings, resource samples, HTTP responses and final PID/port checks. |
| `cases/<name>/`, `states.json`, `queries.json`, `checks.json` | Unchanged case source, fixtures, DB files, event manifests, SQL and results, logical hashes, diffs, outcomes and evidence checks. In `ingest` the terminal snapshot is `retry.json`, in `rebuild` it is `manual.json`, in `ws-live` it is `after-reader.json`. Other cases use `final.json`. |

**Command outcomes.** Preflight used `git status -sb`, `git rev-parse HEAD '@{upstream}' retailos-v2-baseline 'retailos-v2-baseline^{}'`, `git rev-list --left-right --count 'HEAD...@{upstream}'`, `git diff --name-only retailos-v2-baseline`, targeted `rg` and `Get-Content`, Windows CIM, process, drive and TCP queries. The source-only Git diff exited 0. The Python drivers used `.venv\Scripts\python.exe -X utf8 -B -u evidence\stage-0e4\<driver>.py [argument]` from the isolated root. Integrity ran `-I -B -m pip --isolated --disable-pip-version-check freeze --all` as a bounded subprocess.

| Driver or check | Outcome |
|---|---|
| `integrity.py before`, `engine.py` | Exit 0, 26.77 s and 15.16 s. |
| `services.py`, `retry.py` | Exit 1, harness HTTP name collision and logging argument collision. Both original traces and runner versions retained. |
| `lifecycle.py`, `batches.py` | Exit 0, 27.97 s and 26.70 s on separate cases. |
| `sockets.py`, `cutoff.py` | First driver completed live, busy and scheduler cases, then exited 1 after mismatched harness readiness filenames. That unused producer timed out with zero orders. Corrected interruption case exited 0 in 6.87 s. |
| `extra.py`, `webui.py`, `targetrun.py` | Exit 0, 14.44 s, 12.61 s and 4.76 s for contended API, dashboards, matched stream and inventory interruption. |
| `summarize.py`, `check.py`, `integrity.py after`, `finish.ps1` | Exit 0. Terminal table/hash verification, all 39 observed outcomes confirmed, prior evidence and source unchanged, no audit listeners or processes. |

Of 67 scenario launches, **46 exited 0, seven exited 1, six exited 2, one exited 3 and six exited 73**. The first harness error lost one launcher exit code. Its first worker (PID 28212, launcher 17136) was signalled via `cases/api/first.go`. Uvicorn logged complete shutdown, the worker logged finish, and both PIDs and port 55601 were verified absent. No success code is inferred. The corrected series captured all exits. `cleanup.json` checked 151 recorded process identifiers and 16 candidate ports including blocked and diagnostic attempts. No matches or related child processes remained. Engine lock probes and intentionally interrupted children have nonzero codes by design.

### Reproduce without changing this evidence

Use the existing isolated root, its verified dependencies, closed synthetic 0E.2 fixtures and archived sources. Check available resources and running services first. Create an unused sibling evidence directory such as `evidence/stage-0e4-replay-01`. Copy **only** the top-level Python drivers, `node-stop.cjs`, `host.ps1` and `finish.ps1` from E. Never point a case at an existing business or audit database. Recheck startup code if any integrity check changes.

1. From the isolated root run the copied `host.ps1 initial` and `integrity.py before`. Use the Python command above with the new folder. Keep separate stdout, stderr and status files for each invocation. Use a 120 s outer limit for integrity and analysis, 360 s per scenario driver, and the child limits in `runner.py`. Close and check owned workers on any error.
2. Run `engine.py`, `lifecycle.py`, `batches.py`, `streamchecks.py`, `cutoff.py`, `extra.py`, `webui.py` and `targetrun.py` in order. The first stream driver here contains the completed portion of `sockets.py` only. The corrected cutoff driver handles the interruption. Skip the failed diagnostic drivers. Do not invoke the training-enabled stream CLI. The actual scheduler CLI launch depends on the verified 3.11.3 no-loop behavior.
3. Run `summarize.py`, `check.py`, `integrity.py after` and the copied `finish.ps1`. Compare logical table changes, HTTP outcomes and delivery manifests. The original diagnostic-only cases, exact file digests, IDs, event timing, ports and timings need not repeat. The local `*.status` records are PowerShell JSON files with a launcher field for the outer process checks.

## Remaining risks and next checkpoint

No training-enabled launcher, retraining, cleanup job, integrated scheduler dispatch, live external delivery, full-scale generation, cross-platform run, sustained workload, machine crash, recovery from lost media or production backup restore was attempted. Browser requests, actual multiple desktop sessions and longer-lived resource growth remain open. Client message ingestion, durable replay and coordinated backup are absent from the inspected implementation.

Stage 0E.5 is proposed for a separately authorized **ML, decision and alert audit**. First inventory training triggers, features, labels, saved artifacts and log semantics. Define small synthetic holdouts, leakage checks and alert deduplication criteria before any owner-approved training. Reconcile each decision with actual business state and keep external delivery disabled. Browser integration can remain a separate checkpoint. Stage 0E.5 has not started.

Repository scope is this report and [PROJECT_STATUS.md](PROJECT_STATUS.md). The local documentation checkpoint groups them together. No application files, manifests, lockfiles, previous audit evidence or tags changed. No push or external notification was made.
