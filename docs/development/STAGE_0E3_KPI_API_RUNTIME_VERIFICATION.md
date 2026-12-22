# Stage 0E.3 — KPI and API runtime verification

## Executive summary

All nine original KPI categories were exercised. On the reference fixture, all 12 SQL query statements, eight Python KPI functions and 17 registered route paths returned results. The eight KPI API responses matched their corresponding Python outputs. Agreement across layers preserved several incorrect or limited definitions. Chain-wide turnover was roughly doubled, month-over-month growth skipped missing calendar months, the delivery on-time denominator included an unfinished shipment, and customer-day baskets merged separate purchases. The API also returned HTTP 500 on several ordinary null or zero conditions. The audit is ready for owner acceptance.

## Checkpoint and isolation

The task began on a clean `retailos-v2` at `9b3f194c69d9c935a7484bcca4a429a076fb8b36`. Stages 0E.1 and 0E.2 were accepted. The annotated tag object remained `e75bf439eebce2512a87e88bdbe3b4ff1dc0230b` and points to `18c919f1eaa9525678d90260af0f70e568f66400`. The audit compared all 86 exported files against the baseline archive, verified 102 Stage 0E.2 manifest artifacts, and confirmed all 1,317 earlier evidence files were byte-identical afterward. The reconciled Stage 0E.2 warehouse copied into this stage had SHA-256 `387faad002c543b18217161ea3c0e51d4c81eb6f919ab5dac871dde18f3dc` before and after this audit. The Stage 0E.3 pipeline copy initially matched that hash.

Windows x64 ran Python 3.12.10 in the existing virtual environment. The 52-distribution snapshot matched Stage 0E.1 and `pip check` exited 0. Relevant versions are DuckDB 2.0.1, pandas 3.1.2, PyArrow 26.0.1, FastAPI 0.168.3, Starlette 1.11.0 and AnyIO 4.16.0. Free space was approximately 99.2 GiB before and 98.8 GiB after. The isolated interpreter required outside-sandbox execution.

Every case extracted byte-identical baseline Python source into its own directory so `src/config.py` would resolve its database inside that case. Dynamic auth used ephemeral synthetic entries with the real API-key parser. The ASGI driver sent HTTP and lifespan events directly because HTTPX was absent. No socket listener, dependency override or handler monkeypatch was used. The API lifespan ran its original database initialization, creating four RBAC views on healthy fixtures and an empty database on the missing-warehouse fixture before logging a view-creation warning. After successful startup, all case database hashes were unchanged by the read tests and shutdown. No scheduler or notification integration is wired into the API lifespan. Scheduler construction and startup, the stream generator, model training, and dashboard execution were excluded.

The local `origin/retailos-v2` tracking ref at `9b3f194` and its upstream configuration appeared during the audit. The audit did not run a fetch, push, or tracking-configuration command.

## Fixtures and independent calculation

| Fixture | Provenance and use |
|---|---|
| `pipeline` | Fresh copy of the Stage 0E.2 partial build completed through the original standalone shipment loader. It retains 27 sales, 24 inventory rows, and 23 shipments, including previously documented quality problems. |
| `pipeline-partial`, `pipeline-history-overlap`, `pipeline-store-reload` | Copies of original-loader Stage 0E.2 cases. Compare missing shipments, overlapping current customer versions and store rekeying. |
| `pipeline-duplicated-export` | A pipeline copy whose sales fact was replaced by the two generations of existing Stage 0E.2 Parquet export rows. The original application did not load those exports into its warehouse. This is an explicit replay impact test. |
| `reference` | Independently authored rows using the baseline warehouse column types. Two stores and cities, four products in two categories, five customer records, 12 sale lines in eight real orders, 12 inventory snapshots, five shipments and one synthetic recommendation. Four customers purchased. This was never described as pipeline output. |
| Independent variants | Separate copies for all-null revenue, zero net revenue, zero stock, all-incomplete delivery, unknown keys, no activity and keyed customer history. A 35-sale variant has one sale every second day. A case begins with no warehouse file. |

The reference expected-value program uses Python dictionaries, sets and decimal arithmetic over fixture inputs. Sales include fractional discounts, a signed return, and a zero-value promotion. Net revenue comes from quantity × selling price minus discount. Counts in the baseline queries count fact lines, so the oracle tests line counts separately from actual order counts. Monetary figures assume INR for presentation and one currency throughout. The database has no currency field or conversion. A supplemental DuckDB probe showed `DOUBLE` summing 0.10 + 0.20 as 0.30000000000000004, while integer minor units summed to 30 cents. The reference money lines use binary-exact quarter fractions and do not demonstrate that drift in their totals.

Business definitions used for comparison:

- Chain-wide inventory turnover uses net units divided by the average of the chain-wide opening and closing stocks for each product. This is unit-based turnover. Cost-based turnover is outside this definition.
- Delivery groups by shipment month because that is the date available in the schema. Duration and the on-time percentage use completed rows, with the fixture's five-day threshold.
- Season labels can be reconciled as descriptive calendar categories. An adjacent-month growth comparison requires a measured previous calendar month. Seasonal forecasting and statistically established recurrence are outside the implementation.
- New and returning count distinct customers active on each day, including a return as activity. The first available activity is the history boundary. CLV is compared as descriptive historical net revenue. A predictive CLV would require a horizon, retention, costs and discount assumptions that the baseline omits.
- Order-level baskets use synthetic order IDs and a set of product IDs, so repeated items do not multiply pairs. The warehouse lacks an order identifier. Both the true order and documented customer-day proxy were calculated independently.

## KPI coverage and correctness

Line references below identify the start of the original query or function. SQL references use `src/analytics/kpi_queries.sql` and Python references use `src/analytics/kpi.py`.

| Original category | Implementation, required data and scope | Reference expected vs observed | Verdict and preliminary reuse |
|---|---|---|---|
| Daily and monthly revenue | SQL lines 12, 35. Daily API uses Python line 7. Sales revenue joined to calendar, with only populated dates/months. SQL aggregates all stored dates. API limits to 30 populated days. SUM skips individual nulls and can return null for an all-null group. | Daily Dec 31 through Jul 10 was **54, 53.75, 10, 14.50, 20** across five populated dates and matched SQL, Python and API. Monthly **54, 63.75, 14.50, 20** matched, including Dec–Jan growth of 18.06%. April and July should have no comparable previous-month rate under the oracle. SQL reported **−77.25% and +37.93%**. | PARTIALLY VERIFIED. Retain sums, refactor calendar windows, growth and null handling. Monthly API and UI are missing. |
| City-wise sales | SQL line 73 and Python line 24. All dates, store-key join, city/region grain. Revenue share divides by the chain total. Distinct stores and sale-line counts included. | Mumbai **79 with 7 lines**, Delhi **73.25 with 5** matched. Zero total revenue produced nonfinite shares and HTTP 500. | PARTIALLY VERIFIED. Retain grouping and correct zero-denominator handling. The city chart is wired. |
| Top-performing products | SQL line 93. Product join, all dates, top ten by net revenue with line count, units and rank. Python line 107 is a separate top-20 movement report grouped by product and active sale date, with no stock join. | SQL ranking matched **P02 98.75, P01 29, P03 24.50** and net units **5, 4, 5** respectively. The movement report also matched its unit-per-active-day formula. | VERIFIED for SQL ranking. API for top-selling products is NOT IMPLEMENTED. Movement is PARTIALLY VERIFIED because the stockout label implies inventory risk. |
| Inventory turnover | SQL line 164 and Python line 158. Product totals from sales divided by average individual inventory rows across stores, all dates. Inner joins exclude products with missing sales or inventory. Zero stock yields SQL NULL. API limits to 20. | P01/P02/P03 expected **0.14 / 0.31 / 0.45** with chain denominators 28/16/11. All layers returned **0.29 / 0.63 / 0.91** with denominators 14/8/5.5. Zero stock produced HTTP 500. | FAILED for chain-wide turnover. Refactor aggregation grain, period and null response. No UI consumer. |
| Delivery times | SQL line 195 and Python line 192. Shipment-to-calendar join, shipment-month grain, reported row count, min/max/mean days and on-time percent. AVG skips null duration, while COUNT includes the row. | December mean **4 days, 50% on time** matched. January mean **2 days** matched. Expected **2 completed and 100% on time**. Returned **3 deliveries and 66.67%**. All-incomplete data caused HTTP 500. | PARTIALLY VERIFIED. The count difference follows the completion definition. Refactor denominator and missing-value contract. No UI consumer. |
| Seasonal demand | SQL line 213. Monthly revenue, units, label derived from month, revenue share and growth. Same adjacent-row LAG and null/zero caveats as monthly sales. | Winter/Winter/Spring/Summer labels and amounts matched. Gap growth used the last populated month. | PARTIALLY VERIFIED as descriptive SQL. Genuine seasonality measurement, API and UI are NOT IMPLEMENTED. |
| New vs returning | SQL line 258. Daily distinct customer **surrogate** keys, compared to the first date key in all retained sales. Missing customer identities are excluded from counts. | New/returning pairs matched **1/0, 1/1, 1/1, 0/1, 1/0** for stable keys. A new key for the same customer created a false new customer in April. | PARTIALLY VERIFIED. Refactor to a durable business identity. No API/UI. |
| Customer lifetime value | SQL line 296 and Python line 48. Sum per surrogate version joined with customer city and date, then average historical spend and purchase span by city. Inactive customers are omitted. | Mumbai **48.875**, Delhi **27.25**, two active customers each. Average spans **1 and 52 days** matched. A city/version change counted one person in both cities. | PARTIALLY VERIFIED as descriptive historical revenue. Predictive CLV is NOT IMPLEMENTED. Retain calculations after fixing identity/grain. Customer chart wired. |
| Market basket | SQL line 346 and Python line 214. Customer-key plus date-key baskets, distinct products/pairs, confidence and lift, all stored dates, top 20. Different orders and stores on the same day can merge. | All layers matched the proxy. True orders had **two** pairs. Proxy had **three**, including the false P01/P03 pair. P02/P03 appeared **once** by order and **twice** by customer-day. | PARTIALLY VERIFIED. Retain the set logic and label the proxy until order data exists. UI shows up to ten pairs. |

The utility summary at SQL line 393 returned **12 fact lines and 152.25 total revenue** on reference data. The finance view at `src/storage/access_control.py:96` returned **−12.75** total profit against the explicit cost-based oracle's **58.25**, because it subtracts the current selling price instead of cost. The ML decision feed returned the synthetic prediction as `executed` without any execution record. It depends on the reasoning log and emits a display record, with no model training or action execution during this test.

## API surface and runtime results

FastAPI registered **17 paths**. The 13 application-defined routes are GET-only. Four framework documentation routes register GET and HEAD. All 17 paths were requested with GET. There are no operational writes, login routes, notification or training endpoints in this API. Application routes have no request body and no declared response model. Protected routes accept the `X-API-Key` header. The read routes have no external service dependency. Lifespan startup can write or replace views before any request.

| Route path | Class, access and query parameters | Observed response, source and web consumer |
|---|---|---|
| `/health` | Other, public, no parameters | Status object. Constant success with or without a warehouse. No dashboard consumer. |
| `/api/kpi/daily-revenue` | Analytical, analyst+, none | Array of date strings (`YYYY-MM-DD`) and numeric revenue. Sales/date. Revenue chart and stat cards. |
| `/api/kpi/city-sales` | Analytical, analyst+, none | City, region, store count, line count, revenue, average, units and share. Sales/store. City chart and stat cards. |
| `/api/kpi/customer-distribution` | Analytical, analyst+, none | City, tier, count, historical revenue/CLV, transaction stats, lifespan and segments. Sales/customer/date. Customer chart and stat cards. |
| `/api/kpi/stockout-risks` | Analytical, analyst+, none | Product metadata, movement, date range and simple projections. Sales/date/product. Stockout table displays movement values. |
| `/api/kpi/inventory-turnover` | Analytical, analyst+, none | Product, units sold, average stock and ratio. Sales/inventory/product. No UI consumer. |
| `/api/kpi/delivery-performance` | Analytical, analyst+, none | Month timestamp string, counts, min/max/average elapsed days and on-time percentage. Shipments/date. No UI consumer. |
| `/api/kpi/top-product-pairs` | Analytical, analyst+, none | Pair IDs, support count, confidence and lift. Sales/product. Product-pairs table. |
| `/api/kpi/ai-decisions` | ML read, analyst+, none | ID, timestamp, model, entity, action, confidence, impact and status. ML reasoning log. AI feed. |
| `/api/analyst/sales` | Analytical detail, analyst+, integer `limit` default 100 | Sales metadata, quantities, revenue, masked contacts and customer city. Analyst view. No UI consumer. |
| `/api/store-manager/sales` | Analytical detail, store manager+, same `limit` | Masked sales rows with store ID/name. Store-manager view and store lookup. The ordinary assigned-manager probe returned only S01. No UI consumer. |
| `/api/finance/sales` | Analytical detail, finance+, same `limit` | Sale, customer and product detail with unmasked contacts and profit. Finance view. Synthetic contacts are redacted in evidence. No UI consumer. |
| `/api/admin/summary` | Administration read, admin, none | Table counts, date bounds and total revenue. Admin view. Emits JSON null for unavailable dates/revenue. No UI consumer. |
| `/openapi.json`, `/docs`, `/redoc`, `/docs/oauth2-redirect` | Framework documentation, public, no declared app parameters | Schema JSON and three HTML responses. The redirect helper does not imply that the app implements OAuth. HTML was read in-process. Browser assets were outside scope. |

### Execution and contract results

| Audit layer | Attempts and outcomes |
|---|---|
| Drivers | 15 case processes exited 0. Main driver took 65.85 s. Supplemental SQL driver exited 0 in 0.67 s. Process exits indicate evidence capture, including expected application exceptions. |
| Baseline SQL | 180 executions, 168 results, 12 failures on the missing-warehouse case. All 12 queries returned results on the reference. |
| Baseline Python KPIs | 120 invocations, 112 returns, 8 exceptions. Seven errors occurred before initialization of the missing warehouse and one came from the all-null revenue day. All eight returned values on reference. |
| ASGI HTTP | 212 primary requests and 15 timed repeat requests. Primary statuses were **176 × 200, 2 × 401, 3 × 403, 1 × 404, 1 × 422 and 29 × 500**. All 15 timed repeats were 200. Authorization denials and malformed-type checks were expected. |
| Explicit comparisons | **68 VERIFIED, 22 FAILED, 0 BLOCKED** across 90 recorded comparisons. Multiple checks can expose the same underlying issue across layers. |

- Missing and unrecognized credentials returned 401. Insufficient roles returned 403 for finance, admin and manager access. The valid read checks exercised analyst masking, assigned-store restriction, finance and admin. This was a read-only permission smoke check with synthetic identities.
- `limit=2` returned two rows, omission used the default, `limit=0` returned an empty list and a noninteger produced 422. A negative integer reached DuckDB and returned 500, and a large positive limit was accepted. No cursor/offset metadata is implemented. An offset passed to the manager list was ignored.
- The application accepts no KPI date, product, store or page filters. Supplying those query parameters left results unchanged. The 35-sale test returned 30 populated dates spanning 11 January to 9 March. The most recent 30 calendar days relative to the latest sale contain 15 fixture sales. SQL returned all 35 populated dates.
- Empty fact tables returned eight empty KPI arrays with 200. A missing warehouse was created during lifespan view initialization. Health still returned 200, seven KPI routes and four view-based routes returned 500, and the AI feed responded 200 with an empty list. The AI query suppresses the missing-table/database failure as if there were no recommendations.

## Defects, edge cases and reuse implications

| Origin and severity | Expected and observed behavior, reproduction and impact | Preliminary reuse |
|---|---|---|
| Analytics/API · High | Handle undefined inputs predictably. `all-null-day` failed at `kpi.py:21` from casting SQL NULL to float. In `net-zero`, `zero-stock` and `all-incomplete-delivery`, Python returned nonfinite values and JSON rendering failed at HTTP 500. Nullable revenue also broke detail views. The Stage 0E.2 reconciled copy returned 500 on analyst and finance lists because it retained null revenue. Check each `results/<case>/api.json` traceback against the corresponding SQL/Python response. | Refactor query null policy, normalize nonfinite data and define typed response schemas. |
| Analytics · High | Compute chain-wide stock over the same scope as chain-wide sales. The original divides by a per-store average (see KPI table). Sales velocity labelled stockout risk also works without inventory. The P01 zero-stock change left its velocity record unchanged. Dividing by active selling days and scaling by 30/365 produces projections without any holiday or stock context. | Retain the movement query under its actual definition. Refactor turnover and design a separate inventory risk metric. |
| Analytics · Medium | Report comparable-month growth and completion-aware SLA results. April's prior value was January, and July's was April. The incomplete January shipment was counted in the on-time denominator, while mean duration excluded it. Reproduce with `results/reference/sql.json`. | Retain calendar/duration joins, replace the period and status rules. |
| Analytics/warehouse · High | Group customers by durable identity. In `keyed-customer-history`, a new valid surrogate for C01 was counted as first-time in April. City counts summed to five across four purchasing people. In the original `pipeline-history-overlap` copy, the extra current versions had null keys. The old fact continued to join its original version and CLV stayed at 20 customers and 87.60 in Mumbai. No double-count arose merely from the overlapping null-key rows. | Replace customer identity grouping independently of SCD cleanup. Keep historical attribution explicit. |
| Analytics · Medium | Use real order IDs for basket association. `fixtures/expected-values.json` shows that repeated P01 in order O01 counted once, while a separate purchase at another store on the same day created the false P01/P03 association under the proxy. | Retain pair scoring with an explicit basket definition. |
| Warehouse · High | Prevent repeated export data from becoming duplicate facts. Reading both Stage 0E.2 Parquet generations into a copy changed revenue **1,752 → 3,504**, sales **27 → 54** and Mumbai CLV **87.60 → 175.20**. Original SQL queries operate on DuckDB, so exporting twice by itself does not change API revenue. See the `pipeline-duplicated-export` case. | Replace the export/reimport lifecycle and validate uniqueness. |
| Warehouse · High | Preserve historical store identity. The actual Stage 0E.2 store-reload copy moved the **1,452** total from Mumbai to Delhi and the **300** total from Delhi to Mumbai without changing chain revenue. The partial builder copy returned no deliveries, while the standalone-populated copy returned **23 rows**, a **−1-day minimum** and **73.91%** on time. See `pipeline-store-reload`, `pipeline-partial` and `pipeline`. | Keep analytical joins conditional on stable keys and validated facts. Replace unsafe loading. |
| Warehouse/analytics · High | Reconcile totals when dimensions are absent. The `unknown-ids` copy added 7 tied to a valid date but unknown entities, and 11 with a missing date but valid entities. Total summary was **170.25**, daily summed to **159.25**, city to **163.25**, and customer historical totals stayed **152.25**. The same unknown customer increased the daily new-customer count because that query uses fact keys directly. | Refactor validation and define explicit handling for unknown dimension keys. |
| Analytics · High | Use cost for gross profit and track true recommendation state. The reference finance total was **−12.75 vs 58.25**, and the logged decision had no matching execution record. See the reference finance and AI responses. | Replace the profit basis and decision-status derivation. |
| API · High | Report database readiness accurately and validate documented parameters. Missing warehouse yielded success health plus normal data failures. Negative limit raised a DuckDB binder error. Date filters and offset were silently ignored. See the reference and missing-warehouse responses. | Refactor readiness, limits, pagination and public query schema. |
| Source contract · Medium | Live dashboard SQL should match the streaming table. A supplemental in-memory probe executed the original streaming DDL and original query literals. Live totals failed for missing `customer_id`, and the recent feed failed for missing `payment_method` and also selects absent `order_source`. Schema counters returned 2 changes, 0 pending and 0 auto-approved when given actual log status vocabulary `manual_review` and `auto_approve`. See `results/supplemental-sql.json`. | Refactor explicit contracts. The Streamlit apps, pipeline success calculation and ML workbench were not run. |

## Frontend consistency

- `frontend/src/app/page.tsx:23` requests revenue, city, movement, customer, pair and AI routes. The service casts unvalidated JSON to TypeScript shapes. The pipeline null and zero failures can therefore appear as empty widgets because the page captures and shows only the daily revenue query error. A successful empty revenue array leads to `0 / 0` for its average.
- Revenue cards sum the API's up-to-30 populated days and compare the most recent two returned activity dates. The chart shows only the first ten and computes its summary from the full received array. Display rounds INR to whole units and formats ISO date-only strings with the browser locale/time zone. Date boundaries should be treated as business dates rather than localizing a UTC instant. Browser rendering was not exercised.
- City and customer widgets sum counts over their result groups and display eight cities or six customer groups. The same historical customer across multiple city/version groups can inflate the total. The customer chart presents historical revenue as CLV and has no prediction.
- The stockout type declares numeric first/last sale dates, while the actual JSON supplied ISO timestamp strings. The table uses movement categories and product figures. Pair confidence is formatted as a percentage and lift as a multiple. Both are presentation of the customer-day proxy. The AI feed displays the API status without corroborating a completed transaction.
- No monthly revenue, top-product ranking, turnover, delivery, seasonal, or new/returning panel calls a dedicated endpoint. The SQL inventory and delivery functions are available directly outside these UI widgets.

## Performance observations

The reference contained 12 sales, 12 inventory rows and 5 shipments. Direct SQL timings include opening a read-only connection and fetching the rows. API timings include in-process middleware, auth, query and serialization. These are first-invocation measurements within the indicated case and five immediate repeats, with no OS cache flush. No true cold-machine measurement was attempted.

| Query | SQL first / warm median / warm max | API first / warm median / warm max | JSON response |
|---|---|---|---:|
| Daily revenue | 35.47 / 35.54 / 44.95 ms | 37.70 / 27.77 / 34.30 ms | 187 B |
| City sales | 39.06 / 39.75 / 42.32 ms | 31.32 / 46.74 / 48.19 ms | 363 B |
| Product pairs | 35.77 / 38.72 / 47.70 ms | 46.21 / 43.12 / 48.84 ms | 280 B |

Small fixtures and individual measurements do not establish throughput, production latency, or concurrency behavior.

## Evidence and reproduction

The evidence root is `C:\Users\jimk7\Desktop\Projects\DevspaceHackathon\RetailOS-runtime-audit\evidence\stage-0e3`. This includes:

| Evidence | Contents |
|---|---|
| `preflight/`, `pip-freeze.txt`, `results/integrity.json` | Host, interpreter, source and earlier-stage hashes, dependency versions and integrity results |
| `fixtures/reference-inputs.json`, `expected-values.json`, `db-hashes-{before,after}.json` | Reference rows, independent results and before/after database hashes |
| `cases/`, `commands.jsonl`, `run.*`, `logs/` | Disposable baseline source copies, databases, exact subprocess commands, working directories, exit codes and raw logs |
| `results/<case>/` | SQL text/results, direct Python output, route inventory, API bodies and errors, lifespan and database state |
| `results/comparisons.json`, `results/reference/*timings.json`, `results/supplemental-sql.json` | Independent comparisons, lightweight timing samples and standalone dashboard SQL and precision probes |

To reproduce, use a new directory inside the isolated workspace's `evidence` directory. From the isolated root, copy only `audit.py`, `fixtures.py`, `probe.py`, `supplement.py` and `compare.cjs` from this stage into the new directory. Run the existing `.venv\Scripts\python.exe -X utf8 -B <new-dir>\audit.py` launcher with an outer 12-minute bound. It records the commands for its 15 child processes and refuses to reuse an existing `cases` directory. Run `.venv\Scripts\python.exe -X utf8 -B <new-dir>\supplement.py` for the in-memory SQL checks, followed by `node <new-dir>\compare.cjs` for the oracle comparison. Temporary identities and database files are regenerated on replay. Timings and DuckDB file digests can vary across runs.

## Remaining risks and next checkpoint

Full browser behavior, scheduler and streaming lifecycle, multi-process database contention, recovery under load, ML behavior, and large production-like data volumes remain unverified. No application or dependency files were changed. No services were exposed and no notifications were sent. Git operations for this checkpoint are local documentation work.

Stage 0E.4 should verify service coexistence and DuckDB connection ownership with bounded local processes, synthetic events and disposable database copies. Confirm startup, cancellation, contention and recoverability before expanding runtime coverage. This recommendation does not authorize implementation changes or service startup during Stage 0E.3.
