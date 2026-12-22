# Stage 0E.2 — Data pipeline and warehouse runtime verification

## Executive summary

The default CSV-to-warehouse path is blocked twice. The original transaction cleaner fails under pandas 3.1.2 before publishing output. With a schema-matched synthetic Parquet input, the builder writes sales and inventory, then fails at the transition to shipments under DuckDB 2.0.1. The unchanged standalone shipment loader succeeds on a fresh connection. The partial database matched all seven manually calculated analytical checks. Rebuild tests confirmed loss of existing shipment rows on a late failure, and partition replay doubled sales and revenue. The audit is ready for owner acceptance.

## Environment and isolation

On 20 December 2026, `retailos-v2` started clean at `b8cc671aea31ec8138775b4c3e5a5bf6de447ccb`. The annotated `retailos-v2-baseline` tag object was `e75bf439eebce2512a87e88bdbe3b4ff1dc0230b` and resolved to `18c919f1eaa9525678d90260af0f70e568f66400`. Stage 0E.1 was accepted. The Windows x64 isolated Python 3.12.10 environment matched the Stage 0E.1 freeze across 52 distributions. Relevant versions were pandas 3.1.2, DuckDB 2.0.1, PyArrow 26.0.1, NumPy 2.5.5 and pip 25.0.1. `pip check` passed. The virtual environment's Windows Store interpreter required outside-sandbox execution. Initial free space was 108,857,806,848 bytes, about 101.4 GiB.

The audit verified the original export's SHA-256 against Stage 0E.1 and compared all 86 archived files byte for byte. Each runtime case used its own current directory inside `RetailOS-runtime-audit/evidence/stage-0e2/cases/`. This keeps the cleaner's report and relative database path inside the applicable case. The outside-sandbox launcher used a six-minute run budget, a 60-second timeout per baseline subprocess, and a 25 GiB free-space guard. No dependency resolution or install was needed.

### Entry points and side effects

| Component | Input and outputs | Execution boundary |
|---|---|---|
| `src/transformation/data_cleaning.py:14` | Reads transaction CSV first, then Parquet. Expects transaction, product and store IDs, date, quantity and price. Fills or creates discount. Writes cleaned Parquet and `docs/DATA_QUALITY.md`. | Module definitions are safe to load. The CLI runs cleaning and writes under the case CWD. |
| `src/ingestion/batch_pipeline.py:62` | Reads per-table CSVs, writes timestamped Parquet and reason-coded quarantine CSVs. | Module import configures logging. Pipeline constructor creates the output directories. Runs used explicit case paths. |
| `src/ingestion/adaptive_schema_manager.py:11` | Configuration import can create the export's data, log and model directories. Initializing the class opens DuckDB. Registry creation writes log and approval tables. | The probe set only the manager's DB path before construction. The registry expected `timestamp` and declared integer IDs, while the real transaction file uses `date` and string IDs. |
| `src/storage/warehouse_builder.py:13` and `src/transformation/build_schema.py:317` | CSV dimensions plus cleaned sales Parquet. Inventory and shipment CSVs load later. The entry point drops and recreates eight tables in a relative DuckDB file. | Imports declare functions and adjust the import path. CLI execution writes only to case databases. |
| `src/transformation/scd_type2.py:19`, `load_initial_customers.py:16`, `load_stores.py:42` | Standalone Parquet snapshot readers, using filename globs. Write customer history, insert new customers, or replace stores. | Each was run against a fresh copy of a closed, synthetic database. |
| `src/storage/partitioning.py:11` | Joins facts to date and store dimensions, writes sales Parquet by date and region, then reads it for a benchmark. | Database and partition destination follow the case CWD. Audit results use independent counts and sums. |

The scheduler, API lifespan, dashboards, simulator, and ML constructors were excluded from the execution set. Those paths can write runtime data, start services, or train models. The full generator was also excluded because its module scope creates a raw-data directory and seeds global random generators, and its CLI creates millions of inventory snapshots.

## Fixtures and expected behavior

Fixtures are deterministic without random draws. The 40 transaction rows include 20 ordinary sales and 20 edge cases. They cover exact and conflicting duplicates, missing IDs, a missing discount and payment method, null price, negative price, zero and negative quantity, outlier price, future and invalid dates, unknown product and store, a missing customer, a date outside the warehouse calendar, a mismatched reported total, and a negative discount. A separate 20-row CSV puts text into a numeric price column. The typed-Parquet control supplies parsed dates and encodes the invalid date as null before invoking the original cleaner.

Dimensions contain 24 synthetic customers, 20 products and 20 stores. Contact data uses `example.invalid` and non-phone test identifiers. The 26-row inventory fixture mirrors the generator's header-order mismatch, plus a duplicate, unresolved references and invalid stocks. The 25 shipment rows include a duplicate, an unknown sale, an out-of-calendar date, a reversed delivery interval and an absent delivery date. Customer snapshots exercise a city change, a contact-only change, a new customer and overlapping city changes. The product fixture changes name, category and price.

`fixtures/expected-outcomes.json` identifies each input by ordinal so an exact duplicate can remain identical. It records the baseline rule, the expected warehouse disposition, and desirable checks the implementation lacks. The independently authored warehouse Parquet contains the explicitly selected row ordinals and schema. Its provenance is recorded in `fixtures/fallback-origin.json`.

## Cleaning and validation results

| Case | Exit | Reconciliation and observed behavior |
|---|---:|---|
| Original CSV | 1 | 40 input − 2 duplicate IDs − 3 missing critical IDs − 2 invalid quantities = 33 rows at step 6. Before the failure it filled one discount and made one negative price positive. No Parquet, report, or quarantine was published. |
| Same fixture with typed dates in Parquet | 0 | 40 − 2 duplicates − 3 missing critical IDs − 2 invalid quantities − 2 date exclusions = **31** written rows. The date exclusions were the future date and the fixture's `NaT`. The report counted both as future. One price anomaly (`T038`) was flagged and retained. No rejected rows were quarantined. |
| Missing discount column | 0 | All 20 input rows were written with a zero discount. |
| Text price | 1 | 20 input. The comparison at `data_cleaning.py:90` raised `TypeError: Invalid comparison between dtype=str and int`; no output was published. |
| Empty typed input | 1 | The cleaner wrote a valid zero-row Parquet and a partial Markdown report, then raised `ZeroDivisionError` at report line 163. |

At `DataCleaner.run()` line 107, the original CSV inferred `date` as `str`, so the `dtype == 'object'` guard skipped conversion. The comparison at line 111 raised `TypeError: Invalid comparison between dtype=str and datetime`. This was the actual cleaner CLI, including valid dates in the failing input. The typed control supplied dates before execution. It verified the native datetime comparison and the remaining stages. The legacy `object`-dtype parsing branch was not exercised. The conflicting duplicate kept the first record without a conflict warning. The typed cleaner retained a null price and customer, unresolved foreign IDs, the mismatched reported total, and a negative discount. Evidence is in `logs/cleaner-*.{stdout,stderr}.txt`, `results/cleaning.json`, and each case's output.

### Batch and schema validation

| Probe | Result | Boundary |
|---|---|---|
| Default batch registry | **40 accepted, 0 quarantined** on each run. Two Parquets each contain 40 rows. | Whole-file snapshots. No deduplication or validated promotion to facts. |
| Configured batch registry | **36 accepted + 4 quarantined = 40**. It quarantined missing transaction, product or store ID and missing price. | The audit supplied required-column rules. The baseline default supplies none. Unknown columns were logged and kept. |
| Configured batch with missing store column | **0 accepted + 40 quarantined = 40**, with a missing-column reason. | This check validates column presence and nulls, without types, date validity, totals or lookup references. |
| Missing CSV | Three attempts, with 0.02 s and 0.04 s backoffs selected to bound the probe. Returns **0 accepted, 0 quarantined** without a failed result status. | Retry logging works. Callers can confuse failed reads with empty input. |
| Adaptive schema | The real CSV was rejected for missing `timestamp`. A probe with declared columns but invalid types and a required null was approved. An unregistered product schema was approved. | Rejection produced a decision, without a quarantine file. |
| Adaptive drift | A numerical column was auto-approved twice and produced two logs. An all-null new column scored 0.5 and created a pending review entry. | No registry mutation, table migration, quarantine or replay occurred. |

References are `src/ingestion/batch_pipeline.py:72`, `src/ingestion/batch_pipeline.py:260`, and `src/ingestion/adaptive_schema_manager.py:230`. Evidence is in `logs/batch-validation.*`, `logs/adaptive-validation.stdout.txt`, `results/adaptive-manual-review.json` and the batch case outputs.

## Warehouse loading, integrity and replay

1. **Bootstrap.** The builder requires the three dimension CSVs, a cleaned sales Parquet and an existing warehouse directory. The first missing-input probe stopped at missing `customers.csv`. A separate probe supplied every dimension CSV and confirmed the missing-cleaned-Parquet error. With all inputs present and no warehouse directory, DuckDB failed to open the database file.
2. **Integrated build failure.** After creating the directory, the independent fallback build wrote 366 dates, 24 customers, 20 products, 20 stores, an empty external-events dimension, 27 sales and 24 inventory rows. The inventory count at `src/storage/populate_inventory.py:62` calls `fetchone()`. On this DuckDB version a result remains active. The shipment loader then calls `con.register()` at `src/storage/populate_shipments.py:37` and raises `ResourceInUseException`, leaving shipments empty. The separate typed-cleaner-output build reached the same failure and partial counts. An in-memory probe reproduced registration failure after fetching the single count row and showed registration working after the result was drained. Both loaders ran with their original source.
3. **Standalone shipments.** The original loader opened a fresh connection and wrote **23 of 25 input rows**. It omitted one unknown sale and one out-of-calendar date, and retained one duplicate, a negative duration marked on time, and a null duration marked false. The two omissions are described together as missing orders in the loader log. A replay produced the same 23 rows. Adding one duplicate `T001` sales row to a separate fixture made each of its shipment rows join twice. The loader wrote 25 rows and reported no losses, despite the same two unlinked inputs. The count-based diagnostic masks fanout.
4. **Constraints and keys.** The Python builder created eight tables without primary, foreign, unique, NOT NULL or CHECK constraints. Dimension surrogate keys were initially unique and sequential. A manual transaction inserted a duplicate sale and an orphan/null-key fact, then rolled both inserts back. The database's count returned from 29 to 27. The standalone `star_schema.sql` rejected duplicate or null customer business keys where declared, and accepted an orphan sale. That DDL was tested separately. It is not the DDL executed by the builder.
5. **Destructive replay.** Rerunning the full builder returned the same sales and inventory values on the unchanged input, recreated dimension timestamps and hit the shipment failure again. In a fully populated copy, a fixture with the shipment CSV absent left all **23 previously stored shipments gone** after the build failed. This distinguishes an explicit DuckDB rollback from the builder's multi-step autocommitted replacement.
6. **Partition replay.** Exporting once produced 4 files, 27 sales rows and 1,752 revenue. Exporting the same facts again into the same directory produced 8 files, 54 rows and 3,504 revenue. We verified physical Parquet row counts and queried the Hive-partitioned files independently. No partition performance claim was derived from these fixtures.

Evidence includes `logs/warehouse-fallback-build.stderr.txt`, `results/duckdb-connection-result.json`, `results/warehouse-first.json`, `logs/standalone-ddl.stdout.txt`, `logs/warehouse-explicit-rollback.stdout.txt`, `results/shipment-standalone*.json`, `results/populated-copy-{before,after}.json` and `results/partition-replay.json`.

### Record reconciliation

| Dataset | Input | Stored | Disposition and data quality |
|---|---:|---:|---|
| Sales (fallback cleaned fixture) | 31 | 27 | Product `P999`, store `S999`, missing customer and the 2025 record failed joins. The 27 loaded sales have no unresolved dimension references. One has null revenue. `T035` was valued at 19 though its input reported 999. The raw-to-typed-control path verified the reported total was retained through cleaning, and the warehouse computes its own value. |
| Inventory | 26 | 24 | Two unresolved product/store rows were logged and dropped. All inventory IDs are null. The loader admitted a duplicate natural key, one orphan date, one negative and one null stock. It applies the fixed reorder point of 20. A CSV that actually follows its declared column order failed in date parsing because the loader relabels positionally. |
| Shipments (combined build) | 25 | 0 | Blocked by connection result handling after sales and inventory were committed. |
| Shipments (standalone) | 25 | 23 | Two unmatched, one duplicate, one reversed and one missing duration. Product, store and date references resolve in the stored rows. |
| Duplicate-sales variant | 32 | 28 sales, 25 shipments from 25 source shipments | Duplicate `T001` adds 19 revenue. Two fanout rows offset two unresolved shipment inputs in the aggregate counts. |

### Historical dimensions

- **Customer SCD Type 2.** For `C001`, the city change expired version 1, with its existing sales still joined to that row, and inserted version 2 with a **null surrogate key**. Repeating the single snapshot added zero rows. The contact-only change for `C002` and the new customer `C025` did not enter this path. Two overlapping snapshots produced two current `C001` rows at version 3. A subsequent run raised on duplicate business ID and version. The expiry and replacement have different transaction timestamps, leaving a gap in their recorded intervals.
- **Initial customer importer.** It inserted `C025` with a null customer key. Running the same snapshot again left one `C025` row.
- **Product and customer rebuild.** A rebuild with changed source attributes left one current `C001` version, reset to version 1, and overwrote the P001 name, category and price. The original `T001` now joined to Delhi, its current city. The analytical revenue still used source transaction prices. Separate product history is absent.
- **Store reload.** Rebuilding the store dimension from a Parquet snapshot without S001 recycled its key. Existing `T001` moved from S001 to S002, and `T006` moved from S002 to S003, with the facts left unchanged. A referential check alone cannot detect this reassignment.

Reproduction comes from `src/transformation/scd_type2.py:46`, `load_initial_customers.py:35`, `load_stores.py:48`, `build_schema.py:49` and the corresponding case inputs. Evidence is in `results/scd2-*.json`, `results/initial-customers.json`, `results/warehouse-rebuild-after-changes.json` and `results/store-reload.json`.

## Analytical verification

Seven manual expectations matched seven read-only warehouse queries. Revenue sums cover 26 non-null revenue values from 27 stored transactions. These amounts demonstrate the baseline calculation on this fixture, including accepted negative discounts and the retained outlier.

| Metric | Expected | Observed |
|---|---|---|
| Transaction count and total sales revenue | 27, 1,752 | 27, 1,752 |
| Revenue by store | S001 1,452, S002 300 | S001 1,452, S002 300 |
| Revenue by product | P001 1,362, P002 390 | P001 1,362, P002 390 |
| Daily revenue | Jan 1 1,262, Jan 2 490 | Jan 1 1,262, Jan 2 490 |
| Inventory count, non-null quantity count, sum | 24, 23, 214 | 24, 23, 214 |
| Inventory quantities by store | S001 101, S002 113 | S001 101, S002 113 |
| Customer rows, distinct customers, purchasing customers | 24, 24, 20 | 24, 24, 20 |

The expected totals start with five sales in each of four groups at 19, 20, 58 and 40, totaling 685. Edge rows add 1,067 in revenue to S001, P001 and 1 January, with one null contribution. Inventory quantities are the sum of 1 through 20, plus 1 for the duplicate and 7 for the orphan date, minus 4 for negative stock. These checks are direct DuckDB queries. Baseline API response behavior and the full KPI suite were outside this checkpoint. See `results/queries.sql` and `results/analytical-reconciliation.json`.

## Capability and reuse matrix

The log contains 32 baseline or targeted verification subprocesses, with **17 exit-0** and **15 exit-1** outcomes. Exit 0 confirms that a command ran. Several successful probes demonstrated incorrect behavior. Ten nonzero outcomes matched the predeclared expectation. Of the five mismatches, four were repeated manifestations of the new integration failure and one was the first missing-input probe reaching the earlier dimension check. The main and supplemental audit drivers both completed. Their outer elapsed times were 57.37 s and 7.69 s, including fixture preparation and evidence hashing.

| Capability | Classification and severity | Expected behavior, observed result and reproduction | RetailOS V2 impact and preliminary reuse |
|---|---|---|---|
| CSV cleaner | FAILED · High | Clean ordinary baseline CSV. Actual dtype failure at step 6. Use `cleaner-original-csv` in `commands.jsonl`. | Blocks fresh setup. Refactor cleaning and schema handling. |
| Typed cleaning, anomaly flags and discounts | VERIFIED · Medium | Reconcile the 40-row and 20-row typed fixtures. Original cleaner writes 31 and 20 rows. See `results/cleaning.json`. | Retain tested transformations as behavioral references, including their current semantics. |
| Invalid and empty data | FAILED · High | Reject invalid fields individually and report empty input consistently. Text price aborts the whole file and empty input publishes partial state. See `cleaner-bad-price-type` and `cleaner-empty`. | Refactor type normalization, empty cases and output publication. |
| Batch quarantine and retries | PARTIALLY VERIFIED · High | Validate default input, quarantine with a reason and distinguish a failed read. Only the explicit audit registry quarantines, and read failures collapse to zero counts. See `batch-validation`. | Refactor registry configuration and run status. Retain the quarantine format and retry concept. |
| Schema drift approval | PARTIALLY VERIFIED · High | Detect meaningful drift and hold material changes. The actual schema is rejected, wrong types pass and manual review persists metadata only. See `adaptive-validation` and `results/adaptive-manual-review.json`. | Replace governance workflow and reconcile supported schemas. |
| Fresh warehouse / combined shipment load | FAILED · High | Create and fully populate the warehouse from the documented inputs. It needs a pre-created directory and the combined run fails on register. See `warehouse-fallback-build` and `warehouse-typed-cleaner-output`. | Further investigate the connection contract. Replace the current destructive orchestration before operational use. |
| Fact loading and keys | PARTIALLY VERIFIED · High | Resolve references and enforce business grain. The sales join and initial surrogate mapping work, but silently discard misses and admit duplicate/null/orphan data where loader logic allows. See `results/warehouse-first.json`, `warehouse-explicit-rollback`. | Retain join logic as reference. Refactor staging and replace permissive production DDL with an explicit ordered migration plan. |
| Inventory and shipments | PARTIALLY VERIFIED · High | Load valid stock and deliveries once. Invalid stock and dates persist, duplicate sales multiply shipments, header-order inventory fails. See `warehouse-header-order-inventory` and `results/shipment-standalone*.json`. | Replace inventory loading contract. Refactor shipment mapping and reconciliation. |
| Atomicity and rollback | FAILED · Critical for business data | Preserve a populated warehouse after a late error. The rebuild erased 23 shipment rows. A separate explicit transaction successfully rolled back its test inserts. See `results/populated-copy-{before,after}.json` and `warehouse-explicit-rollback`. | Require a recovery boundary before warehouse rebuilds can handle persistent data. Replace current orchestration. |
| Initial customer and SCD history | FAILED · High | Create one keyed current version per customer and preserve earlier versions. Null keys, two current versions, and history loss were observed. See `results/scd2-*.json` and `results/initial-customers.json`. | Replace existing SCD implementation. Retain history requirements and use these fixtures as regressions. |
| Standalone store replacement | FAILED · High | Preserve existing fact-to-store identity across changes. Existing sales joined to different stores after a dimension reload. See `results/store-reload.json`. | Replace positional key regeneration with stable identity handling. |
| Parquet and replay | PARTIALLY VERIFIED · High | Repeated export should expose a single logical copy of each fact. Read/write and partition discovery worked, replay doubled rows and revenue. See `results/partition-replay.json`. | Retain Parquet as a format. Replace export generation and publication behavior. |
| Basic analytical fixture | VERIFIED · Informational | Reconcile every requested basic metric. All seven checks matched. See `results/analytical-reconciliation.json`. | Retain as a fixture for future layer-by-layer reconciliation. |
| End-to-end default CSV pipeline | BLOCKED · High | Pass raw CSV through the cleaner and warehouse to a complete set of facts. The original cleaner and the combined shipment step each block completion. | Keep component results separate from readiness. |
| Incremental warehouse writes and product history | NOT IMPLEMENTED · High | A new batch should merge once and preserve versioned dimensions. The implementation emits snapshots or rebuilds tables. | Introduce explicit merge, deduplication and versioning after requirements are established. |
| Scheduler, API, complete KPI suite, dashboards, services and model training | NOT TESTED · Informational | Execution was deferred to later authorized checkpoints. | No runtime conclusion from this stage. |

## Evidence and reproduction

Evidence and case artifacts are under `C:\Users\jimk7\Desktop\Projects\DevspaceHackathon\RetailOS-runtime-audit\evidence\stage-0e2`. The case artifact manifest records about 34.1 MiB, including 15 DuckDB files, with 101.3 GiB of free space at the end. `results/final-integrity.json` confirms that 1,105 pre-existing evidence files matched their preflight hashes, all 86 exported source files still matched the archive, and the export root has no warehouse file.

| Evidence | Contents |
|---|---|
| `preflight/` | Workspace, exact 52-distribution freeze, archive and pre-existing evidence hashes |
| `fixtures/`, `cases/` | Expected outcomes and provenance, original CSVs, typed controls, snapshots, fallback Parquet and disposable databases |
| `commands.jsonl`, `logs/` | Exact Python executable, argv, CWD, exit, assertion expectation, elapsed time, stdout, stderr and tracebacks for the 32 subprocesses |
| `run.*`, `supplement.*` | Outer exit and duration plus direct in-memory and adaptive supplemental probes |
| `results/` | Inspection SQL and rows, count reconciliations, schema, constraints, replay results, and artifact hashes with Parquet schemas and counts |
| `helpers.py`, `probes.py`, `run-audit.py`, `supplement.py` | Reproduction harness, stored with the evidence |

To rerun the full checkpoint, use a new sibling directory inside the isolated workspace's `evidence` directory. Copy only the four harness files into it. From the isolated workspace root run the two scripts in sequence using the existing interpreter. The harness refuses to reuse an existing `cases` directory.

```powershell
$replay = Join-Path (Get-Location) ('evidence\stage-0e2-replay-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
New-Item -ItemType Directory -Path $replay
Copy-Item -LiteralPath 'evidence\stage-0e2\helpers.py','evidence\stage-0e2\probes.py','evidence\stage-0e2\run-audit.py','evidence\stage-0e2\supplement.py' -Destination $replay
& '.\.venv\Scripts\python.exe' -X utf8 -B (Join-Path $replay 'run-audit.py')
if ($LASTEXITCODE -ne 0) { throw 'Main audit driver failed' }
& '.\.venv\Scripts\python.exe' -X utf8 -B (Join-Path $replay 'supplement.py')
if ($LASTEXITCODE -ne 0) { throw 'Supplemental audit driver failed' }
```

A fresh run may use different timestamps and Parquet filenames. The future-date fixture is set to 2099. Comparison should use the recorded row totals and business keys. For individual cases, use the command record with newly created fixture directories. Some commands modify or replace their case database.

## Remaining risks and next checkpoint

The fixture audit did not measure full-scale throughput, concurrent access, interruption during OS-level failure, production recovery, timezone-specific ingestion, preserved business history after repair, or KPI behavior through the API. The full generator, services, model training, dashboards and external integrations were skipped. Pushes and external notifications were zero. No architecture was selected.

Stage 0E.3 should verify KPI semantics and API response contracts against a fresh copy of the reconciled synthetic database, including the data produced by the standalone shipment loader. Compare query outputs for null amounts, missing facts, duplicate IDs and date boundaries. Keep service-start, concurrency and dependency or application corrections under their own explicit authorization.
