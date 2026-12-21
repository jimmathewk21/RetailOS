# Stage 0E.5 — ML, decision and alert runtime audit

## Executive summary

**Audit complete, pending owner acceptance.** The two estimators train and produce repeatable outputs on the controlled fixture. Both learn rules calculated from their own inputs. The baseline contains no independent outcome labels, evaluation split or publication mechanism. The audit found no basis for treating a risk score as a calibrated probability of future shortage or an instruction to purchase stock.

On 200 synthetic product-store observations, classification matched **191 of 200 formula labels**. Against separately simulated seven-day outcomes, it missed **73 of 119 shortages**. Using the previous week's total demand missed 20. Recommended quantities had a mean absolute error of 18.055 units against future need, compared with 6.015 for the previous-week control. This comparison tests a specific synthetic scenario. No real-world predictive performance has been established.

The real streaming constructor trained and served on loopback. Four alerts persisted for five generated orders, three alerts repeated the same recommendation and only three reached the connected client. Two concurrent predictions acquired the same decision ID. The API marked every returned recommendation executed, even zero-unit advice. No matching purchase order, transfer, approval, inventory change or shipment resulted from these recommendations.

| Capability assessment | Count |
|---|---:|
| VERIFIED | 13 |
| PARTIALLY VERIFIED | 5 |
| FAILED | 25 |
| Total runtime and methodological checks | 43 |

All 43 evidence assertions confirmed the recorded observations, including failures. The counts cover the numbered entries in `checks.json`. Multiple checks may share one cause. BLOCKED, NOT IMPLEMENTED and NOT TESTED findings are listed separately. No baseline algorithm, dependency, data or application changes were committed.

## Environment and checkpoint

- Windows 11 x64, 20–21 December 2026. Clean entry on `retailos-v2` at `2bd56b9a3eb2ae65678b9411c420b74850ed1cd4`, equal to the local `origin/retailos-v2` ref, 0 ahead and 0 behind. No remote refresh. The annotated `retailos-v2-baseline` tag object `e75bf439eebce2512a87e88bdbe3b4ff1dc0230b` resolves to `18c919f1eaa9525678d90260af0f70e568f66400`. Differences at entry were AGENTS and development documentation only.
- Evidence root **E** is `C:\Users\jimk7\Desktop\Projects\DevspaceHackathon\RetailOS-runtime-audit\evidence\stage-0e5`. The isolated workspace is two levels above E. The duplicate brief received on 21 December matched the original text. Host, source, dependencies and prior evidence were checked again before supplemental experiments.
- Python 3.12.10, scikit-learn 1.10.0, NumPy 2.5.5, SciPy 1.18.1, pandas 3.1.2, DuckDB 2.0.1, joblib 1.6.0, threadpoolctl 3.8.0, PyArrow 26.0.1, Streamlit 1.68.0, APScheduler 3.11.3, websockets 17.4 and FastAPI 0.168.3. The 52-distribution freeze and 351 installed frontend package versions matched before and after testing.
- The archive SHA-256 remained `30a7cc2f579f27b6c9af8a70c15f9ac4f1129f868f774059a430b1c588a06c78`. All 86 exported files matched. Each case used byte-identical source and dashboard files. All **3,627 pre-existing evidence files** matched preflight at completion, including 1,965 prior to 0E.4 and 1,661 entries covered by the 0E.4 manifest, plus the manifest itself. No earlier database was opened for testing.
- 26 new disposable databases used baseline table DDL extracted from `src/transformation/build_schema.py` and small, locally authored rows. No full generator, external datasets, pretrained models, notifications, public binds or external business systems. The ML engine opens DuckDB RW, creates a reasoning table and trains during construction. The stream creates two other tables before constructing its engine. No model file or remote request was found in either path.
- Each scenario worker used a single allowed CPU, thread limits of one for BLAS/OpenMP and CPU execution. The watchdog stopped at 95 s, 800 MiB worker RSS, less than 1 GiB available RAM or less than 25 GiB free disk. Parent wait limit 105 s per child. This bounds each individual training attempt below five minutes. There was no parameter search. Random seeds were 5021 for the audit and the unchanged 42 for each estimator. Streamlit ran headless through AppTest with telemetry disabled. WebSockets used ephemeral 127.0.0.1 ports. API requests used an ephemeral analyst identity and in-process ASGI.

## Capability inventory

Paths below are relative to `src/` unless marked otherwise. The only fitted estimators are in `intelligence/ml_predictive_engine.py` (engine below). None of the remaining rules has a model artifact, training procedure, held-out evaluation or retraining mechanism.

| Capability and location | Method, inputs and output | Lifecycle and integration |
|---|---|---|
| Stockout classification · engine lines 18–74, 105–174 | RandomForestClassifier, 50 trees, Gini, bootstrap, sqrt features, unrestricted depth. Four inputs below. Class 1 when stock is below mean line quantity. Outputs class-1 probability or a constant on one-class data. | Fit all eligible pairs in constructor. No internal split or evaluation. In-memory only. Used by stream and ML workbench. Tier and score written to reasoning log. |
| Reorder quantity · engine lines 114–139, 175–230 | GradientBoostingRegressor, squared error, 100 stages, learning rate 0.1, depth 3. Same inputs. Target is nonnegative twice the mean minus stock. Public result truncates towards zero. | Same constructor and lifetime. Its quantity is stored as prediction under the classifier's name. No procurement workflow. |
| Severity, explanation and local alert · engine lines 177–230, `ingestion/websocket_streaming.py:134–178` | Strict risk thresholds, stock, mean, coefficient of variation and probability. Alert for High or Critical only in stream. | One log per successful prediction. Stream also inserts alerts then broadcasts. Standalone predictions do not generate stream alerts. |
| Decision feed · `analytics/kpi.py:272–307`, `api/server.py:88–90`, repository `frontend/src/components/dashboard/AIDecisionFeed.tsx` | Newest 20 reasoning rows. Formats prediction as a reorder recommendation and hardcodes executed. | Reads persisted log, no live inference. Client formats probability as percent. Declared status choices in TypeScript do not implement transitions. |
| Sales movement and simple projections · `analytics/kpi.py:107–158`, `analytics/kpi_queries.sql` | Product units divided by distinct selling days across stores. Above 10 fast, above 2 medium, else slow. Scales by 30 and 365. | Stockout-risks route and Next table. Uses no inventory or trained forecast. Streamlit `app_enhanced.py:117–170` separately divides logged stock by mean demand, orders high risks by runway and shows Reorder. |
| Customer segments and basket statistics · `analytics/kpi.py:55–105,222–270` | Per-city historical averages. Frequency cutoffs 1, 5 and 15 orders by the application's line-count proxy. Value cutoffs 1,000, 5,000 and 20,000. Pair confidence and lift use customer-day baskets. | API and client read historical summaries. One synthetic customer with 1,878 sale lines yielded Loyal and Premium. No predicted lifetime value, churn or retention action. See also [0E.3](STAGE_0E3_KPI_API_RUNTIME_VERIFICATION.md). |
| Price anomaly · `transformation/data_cleaning.py:116–125` | Price greater than sample mean plus three standard deviations. Typed 100-row control flagged only ID 99 with price 120, not ID 98 with 400 units at price 10. | Cleaner flag and report. No revenue anomaly model or alert. |
| Schema confidence and quality · `ingestion/adaptive_schema_manager.py:119–252`, `ingestion/batch_scheduler.py:230–237,280–293` | Completeness, uniqueness and dtype weights. At most three high-confidence changes at 0.75 or above auto-approve. More than five low-confidence changes request quarantine. Other changes request review. Quality warns above 100 recent quarantine rows. | Separate schema log and queue, unrelated to purchase approvals. Tested two pending requests and eight log rows. Warning at 101, none at 100. Failure notification function contains a placeholder. |
| NOT IMPLEMENTED · operational intelligence | No learned time-series demand forecast, revenue anomaly predictor, churn model, learned customer segmentation, retention action, transfer optimizer, constrained inventory optimizer or automatic order execution found. | No searchable baseline implementation or runtime entry. Historical branch code and documentation claims were excluded from the inventory. |

**Automatic triggers.** Direct engine CLI, repository `dashboards/ml_dashboard.py:16` on each rerun, stream constructor line 66, scheduled retraining line 204, `verify_runtime.py:57–79` and repository `architecture/test_ml_engine.py:29` construct the engine. The main dashboard and API read logs. A config declaration creates a models directory, but the engine has no save, load or version lookup. The configured 30-day minimum and 0.75 confidence threshold are not enforced by this engine.

## Feature and target dependencies

```mermaid
flowchart LR
  I["Inventory by product and store"] -->|latest date available| S["Stock S"]
  L["All sales lines for the pair"] --> M["Mean units per line M"]
  L --> V["Sample SD of line units"]
  C["Product category"] --> K["Encounter-order code"]
  S --> X["Four inputs"]
  M --> X
  V --> X
  K --> X
  S --> Y["Risk target S < M"]
  M --> Y
  S --> Q["Quantity target max of 0 and 2M minus S"]
  M --> Q
  X --> RF["Random forest"]
  Y --> RF
  X --> GB["Gradient boosting"]
  Q --> GB
  RF --> P["Probability and risk tier"]
  GB --> R["Truncated reorder units"]
  P --> D["Reasoning log"]
  R --> D
  P -->|High or Critical in stream| A["Local alert and broadcast"]
  D --> B["API status hardcoded as executed"]
  F["Separate future daily demand"] --> O["Simulated unmet demand"]
  S --> O
  O -. "audit scoring only" .-> E["Compare predictions and controls"]
  P --> E
  R --> E```

### Feature engineering

The unit of observation is the latest inventory snapshot per **product key and store key** joined to product and store dimensions. Dates are integer keys. Direct observation of the engine's local training frame preserved its feature order. The same SQL is wrapped in an external ID filter and LIMIT 1 at prediction.

| Order | Feature | Source and availability | Verification |
|---|---|---|---|
| 1 | `current_stock` | `fact_inventory.stock_level` from descending date_key, no cutoff or secondary ordering. | Correct for unique latest rows. A tied pair returned 0 then 500 when the same rows were reversed. NULL prevented training. Negative stock was accepted. |
| 2 | `avg_sales_7d` | AVG of `fact_sales.quantity` by pair over **all available sale lines**. | Units per line, mislabeled daily demand. Multiple lines weight the mean, non-selling dates are absent. All missing or no sales becomes zero. |
| 3 | `stddev_sales_7d` | Sample standard deviation over the same lines. Missing or insufficient history becomes zero. | Measures line dispersion, not seven daily totals. Coefficient of variation is displayed as zero when mean is nonpositive. |
| 4 | `category_encoded` | `dim_product.category` mapped to integer by first appearance during fit. Unseen strings use the map length. | Food 0, Office 1, Tools 2, Home 3 in the primary run. Novel mapped to 4 without growing the map. In the NULL category fixture the training code was 3 and the same inference row used 5. |

**Independent checks.** Python grouped generated quantities by pair, calculated line statistics and separately calculated daily totals over the last seven calendar dates, including zeros. The checker also reconstructed those daily totals from the actual synthetic line manifests. All 160 training and 200 later rows matched the implementation's mathematical definitions within tolerance. The 200 public method predictions matched the estimators' scores and integer conversions. Twenty traced prediction calls confirmed column order and values.

- Mean and dispersion each differed from the calendar-day reference on 120/160 training and 139/200 later pairs. P0000/ST001 had 37 lines, mean 6.0541 and SD 3.4152. Its last seven daily totals gave mean 5.4286 and SD 0.5345. P0001/ST003 had no sales in the last seven days but still reported 2.1053.
- Repeating one existing sale line moved P0001/ST000 from 3.8947 to 4.0500. A duplicated store dimension produced 192 joined rows for 160 pairs. Missing inventory removed a pair from the query, even with sales. Unknown IDs and removed pairs returned None without a new log entry. There is no unique match check before LIMIT 1.
- A deliberately later 777-unit sale moved P0000/ST000 from 1 to 27.7586. A later inventory snapshot changed stock from 0 to 600. These probes ran **after scoring**. They show why an unrestricted historical replay would see future data. The chronological assessment did not expose later records to fitting or outcome days to inference.

### Target construction and leakage

Let S be stock and M mean line quantity. The original targets are `int(S < M)` and `max(2 × M − S, 0)`. Both are completely determined by two input columns. The comparison also mixes units on hand with units per transaction line. No horizon, supplier lead time, service level or independently observed stockout appears in either target.

- **Formula imitation and target leakage risk.** For rule emulation the inputs legitimately define the answer. Treating that answer as observed future risk creates circular validation. The true future outcome was never available to the original trainer. No explicit future-label column was found in its feature matrix.
- **Temporal leakage.** The query has no as-of boundary for inventory or sales. A later database state contaminates an earlier prediction if reused without isolation. A current snapshot alone does not establish that future observations were used in a live prediction.
- **Splits and preprocessing.** The application fits every eligible row. There is no baseline train/test split, preprocessing split or evaluation to audit for crossed records. A random split over repeated snapshots could put related pairs on both sides and conceal time drift. The audit kept cutoff order, fitted the encoder once and reported unseen products separately. All 3,806 sale line IDs in the two clean increments were unique. Returning pairs intentionally reuse historical context. Twelve later feature vectors matched a training vector to nine decimals, four for the same pair. Equal feature values alone do not establish duplicated source events.
- **Legitimate signals.** Historical demand, inventory and category could be available and useful at a decision time. Their real predictive value, lost demand during stockouts, lead-time effects and probability calibration remain unverified.

## Synthetic fixture design and training verification

**Audit assumptions.** The original code defines no forecast horizon. I chose a seven-day horizon to test the apparent feature semantics. Day 14 had 32 products × five stores, two snapshots per pair and 1,878 sale lines. The original constructor fitted 160 rows with 111 formula negatives and 49 positives. Days 15–28 added 1,928 lines and newer inventory. Day 28 had 200 pairs across 40 products and five stores. The 40 pairs absent from training used an unseen category. They have at most seven days of history. Ten are launches without prior sales. The remaining profiles were 38 each of stable, increasing, decreasing, intermittent and zero demand. The test covered multi-line days, low and zero inventory and 52 pairs without sales lines at day 28.

**Future outcomes.** The independent manifest simulates daily demand on days 29–35 using seeded variation around the assigned demand profiles. Starting from day-28 stock, with no arrivals, each day consumes available units and accumulates unmet units. A stockout means positive unmet demand. Required replenishment is the minimum additional units at the cutoff to meet those demands. Exactly exhausting stock with no unmet demand is negative. Outcomes are independent of the original labeling formulas, but constructed from the same synthetic business scenarios. They are neither observed retail outcomes nor an economic ordering optimum.

Only fixture increments went into DuckDB. The outcome manifest stayed outside the database. The unchanged trained object scored later inputs without refitting. Repeated recent demand can perform well by construction. The holdout has one origin and cannot establish seasonal performance or select a production algorithm.

### Training behavior

| Fixture or test | Result |
|---|---|
| Primary `holdout` | VERIFIED. Constructor 260.48 ms, internal training 233.64 ms, 160 × 4 inputs, 200 later evaluations. Both fitted. No captured training warning. |
| `all-risk`, `all-safe`, `one` | One-class fixtures of 160, 160 and one pair. Classifier unfitted. Explicit constant 1, 0 or 1, respectively. Regressor fitted. A one-row result can report 100% without a fitted classifier. |
| `rare` | PARTIALLY VERIFIED. Both fitted with one positive in 160. The one positive scored 0.62 on its training data. Generalization for rare events is untested. |
| `empty` | FAILED readiness. Constructor returned with both models unfitted. Absent pair returned None. After adding rows to that same database, prediction raised NotFittedError. |
| `null-stock`, `bad-type`, `partial`, `absent` | NULL latest stock raised ValueError converting NA to integer. VARCHAR quantity failed AVG binding. Missing stock column caused BinderException. Missing sales table caused CatalogException. No usable fitted engine. |
| `invalid`, `tie` | Invalid values were not uniformly rejected. Stock −10 produced an 11-unit suggestion. Negative demand averaged −6. All-NULL demand became zero. Ambiguous dimension matches multiplied training rows. |

The instrumented fit records cover 26 constructor attempts, including controls and repeats. Fourteen fitted both estimators, five used constant classification and fitted the regressor, two returned empty and five raised. They exclude AppTest reruns and the separate failed scheduler invocation. The 192-row join test stayed within the small-fixture bound. No hyperparameters were modified. Individual fit records include full `get_params()`, feature names, tree counts, training frames when available, warnings, exceptions and library thread settings.

## Independent evaluation

This is an audit-side comparison. The original application produced no evaluation metrics. Confusion matrices use actual rows and predicted columns, ordered negative then positive. Positive precision, recall and F1 use zero when their denominator is zero. Model classification uses probability strictly above 0.50, assigning a tie to class zero. The stream alert gate above 0.60 produced the same binary results on these 200 later rows. No threshold was tuned.

| Evaluation and method | TN / FP / FN / TP | Accuracy | Precision | Recall | F1 | Macro-F1 |
|---|---|---:|---:|---:|---:|---:|
| In-sample formula · classifier, 160 | 111 / 0 / 0 / 49 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 |
| Later formula · classifier, 200 | 147 / 2 / 7 / 44 | .955 | .957 | .863 | .907 | .939 |
| Later formula · exact rule | 149 / 0 / 0 / 51 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 |
| Future shortage · classifier | 81 / 0 / 73 / 46 | .635 | 1.000 | .387 | .558 | .624 |
| Future shortage · exact original rule | 81 / 0 / 68 / 51 | .660 | 1.000 | .429 | .600 | .652 |
| Future shortage · always negative | 81 / 0 / 119 / 0 | .405 | 0 | 0 | 0 | .288 |
| Future shortage · repeat last day × 7 | 79 / 2 / 34 / 85 | .820 | .977 | .714 | .825 | .820 |
| Future shortage · repeat previous week | 79 / 2 / 20 / 99 | .890 | .980 | .832 | .900 | .889 |
| Future shortage · classifier, 160 returning | 65 / 0 / 52 / 43 | .675 | 1.000 | .453 | .623 | .669 |
| Future shortage · classifier, 40 unseen | 16 / 0 / 21 / 3 | .475 | 1.000 | .125 | .222 | .413 |

The formula and future labels disagreed on 68 pairs. Future positives were 119/200 versus 51/200 formula positives. Zero false positives on this fixture accompanied 73 missed shortages. The future Brier score was 0.3411. One synthetic origin provides no evidence for a production probability claim.

Both simple demand controls estimate future total demand from past daily totals, subtract stock and floor the resulting need at zero. Neither uses the held-out demand. The exact original formula control uses line demand and retains fractions. Regression errors are in units.

| Target and estimator | MAE | RMSE | R² | Mean prediction minus target |
|---|---:|---:|---:|---:|
| Training formula · raw regressor | 0.075 | 0.111 | .999 | ~0 |
| Later formula · raw regressor | 0.283 | 0.894 | .928 | −0.095 |
| Later formula · public integer | 0.316 | 1.006 | .909 | −0.254 |
| Later formula · exact rule | 0 | 0 | 1.000 | 0 |
| Future need · raw regressor | 17.926 | 31.225 | −.343 | −17.857 |
| Future need · public integer | 18.055 | 31.398 | −.358 | −18.015 |
| Future need · original rule | 17.814 | 30.915 | −.316 | −17.761 |
| Future need · always zero | 19.630 | 33.338 | −.531 | −19.630 |
| Future need · repeat last day | 6.165 | 10.236 | .856 | −3.675 |
| Future need · repeat previous week | 6.015 | 9.931 | .864 | −4.275 |

The raw regressor generated **88 negative values** at day 28, minimum −0.274. Integer conversion hid these fractional negatives. No negative public quantity appeared, but there is no explicit inference clamp. Among 134 zero recommendations, 54 needed positive replenishment. Public residuals ranged from −100 to +2, median −4. There were 115 underestimates and two overestimates. Returning and unseen pair MAEs were 18.200 and 17.475. The corresponding repeated-week errors were 5.163 and 9.425. For example, P0004/ST002 had six units and 13 future units demanded. The engine scored 0.02 and suggested zero, leaving seven unmet.

## Model lifecycle and retraining

- **Repeatability.** Two new Python processes, unchanged data, 160 calls each, identical outputs by pair and identical category maps. The log accumulated 320 rows. Every constructor retrained. Encounter-order encoding without SQL ordering remains a portability risk. Reproducibility here is limited to this execution setup.
- **Persistence.** The database holds prediction values, risk probability and explanation JSON. No fitted file, encoder file, model ID, training cutoff, input snapshot reference, validation score, artifact size, version registry, durable publication or rollback mechanism was found. Persisted model size is inapplicable. Restart consistency came from fitting again.
- **Retraining.** The original scheduler job function ran independently because [0E.4](STAGE_0E4_SERVICE_CONCURRENCY_RECOVERY_AUDIT.md) established that the CLI fails before dispatch. In `scheduler`, a real stream instance held its engine. Controlled facts changed stock to 5 and line quantity to 10 for all pairs. The job invoked another constructor, returning a single-class fallback and fitted regressor internally. No handle replaced the existing engine.
- **Overlap.** A trace barrier held the separate job at regressor fit entry while the resident engine performed inference on another thread. For P0004/ST000 the resident probability and quantity stayed 0.46 and 7 before, during and after the job on changed data. A newly constructed engine returned 1 and 15. The three original object identities were unchanged. This demonstrates stale references during overlapping lifetimes. It does not measure parallel throughput or a running cron service.
- **Failure.** A separate case hid the inventory table. Retraining logged the catalog error, returned None and wrote no run record. The job also returns None on success. The scheduler cannot distinguish the two outcomes from that return value.

## Decisions and reconciliation

| Scenario | Persisted evidence and business effect |
|---|---|
| Repeated and stale advice · `decisions` | Six identical High predictions for P0000/ST000 wrote six records at 0.62 and two units. After an audit stock change to 100,000 the next prediction was Low and zero. Removing its inventory made the next lookup return None. All seven old rows remained visible as executed. |
| Matched inference · `holdout` | 200 public calls created 200 logs. The day-28 and immediately post-inference business table hashes matched. Deliberate future-contamination probes came afterward. |
| Concurrent identity · `collision` | Two original engines used separate connections. Both paused at line 217 after reading MAX + 1. Both then inserted ID 1. The API exposed two different entities as ML-1. This reproduces a possible race under a forced interleaving. |
| Workbench · `priority` | Default unavailable ID returned no data. A known pair showed 62% and two units. The scan recorded 160 more predictions. Descending alphabetical sorting put 111 Low items ahead of one High and 48 Critical items. |
| Main dashboard · `priority` | AppTest rendered 20 Reorder buttons and clicked the first. Before/after tables were identical. The separate schema and pipeline tabs reported missing optional log tables. They did not prevent the click. |
| Decision API · `decisions`, `stream`, `priority`, `collision` | Four protected ASGI requests returned 7, 5, 20 and 2 rows. **All 34** were labeled executed. Eight further requests to movement and customer endpoints returned 200. A same-process RW owner caused the decision reader to return an empty list in all four cases despite nonempty logs. |
| Across all 26 databases | 728 reasoning rows, including 424 zero quantities, no negative public values and maximum 15. Totals include replays and synthetic controls. No application-created purchase order, transfer, execution approval, stock movement or shipment link for any recommendation. |

The original API publishes recommendations as if they were completed actions. No modeled pending → approved → executed transaction was found. Predictions are stored under `stockout_risk_classifier` even though the numeric prediction is the regressor's truncated quantity. Six consecutive identical results do not represent six supplier orders. Synthetic inventory and sales changes were isolated in the fixture handling, with separate snapshots around inference. Sales, customer, product, store, inventory and shipment table hashes matched across the scored boundaries. Only the independent schema governance test created two pending approvals, both for column changes.

## Alerts and streaming constructor reassessment

**The Stage 0E.4 constructor blocker is lifted for this bounded fixture.** The installed ML import succeeded. The harness called the original `WebSocketOrderStream(host='127.0.0.1', port=...)`, allowed its constructor to train and called its original `start()`. No constructor substitution, model stub or ML disable flag was used. Original spike controls selected known pairs after a score scan. The application chose the tiers.

| Observation | Runtime outcome |
|---|---|
| Initialization and inference | The stream constructor took 259.17 ms including 232.96 ms training. All five predictions used the same constructed engine. The stock facts and sales facts remained unchanged. |
| Thresholds | Strictly above .8 Critical, above .6 High, above .4 Medium, otherwise Low. All 200 later outputs matched, including three at exactly .80 labeled High. Counts were 40 Critical, 6 High, 5 Medium and 149 Low. An actual .62 score emitted an alert below the unused .75 config value. |
| Production and persistence | Five generated orders, five live rows, five reasoning rows, four alerts. P0027/ST003 generated three Critical alerts, each 100% and nine units. P0000/ST000 generated one High alert at 62% and two units. Low produced none. |
| Delivery and order | First alert and order preceded subscription. The subscriber received welcome, three alert/order pairs in that order, then one Low order. No replay. Each alert identified product and store, but lacked an order ID, decision ID, model version and lifecycle state. The alert stored percentage points and reasoning stored a fraction. |
| Failure during alert persistence | In `stream-error` a fixture deliberately renamed the alert table after construction. Both orders and both reasoning rows persisted. Two alert INSERT attempts failed, the client saw an order and no alert, and there was no durable retry. |
| Missing and empty inputs | Missing sales table raised CatalogException before serving, leaving empty runtime tables. Empty training returned without fitted estimators. The stream served and persisted two orders with zero decisions or alerts. |
| Shutdown | Server cancellation closed the client with 1001. An unowned generator still required explicit harness cancellation and both DuckDB handles were closed by the harness. All three started listeners were released. A fourth reserved candidate port never served. |
| External delivery | NOT IMPLEMENTED in the baseline failure-alert placeholder. Static inspection found no active WhatsApp, Twilio, SMTP or other business notification client. Real delivery was prohibited and NOT TESTED. All alert traffic stayed on local WebSockets. |

No acknowledgement, incident identity, suppression, resolution, expiry, escalation or dead-letter table was found. Ordering within this one connected client does not establish ordering across clients or restarts. Logging a warning or broadcasting an alert provides no evidence of a completed business action.

## Resource observations

| Measurement | Observed |
|---|---|
| Training, 13 instrumented full dual fits with 160 observations | 189.33–487.28 ms, median 238.14 ms. Constructor CPU time 0.156–0.313 s, median 0.266 s. |
| Feature extraction | Full SQL fetch 4.10 ms for 160 pairs and 3.59 ms for 200. One timed call per cutoff. |
| Public inference including lookup and decision INSERT | 180 untraced calls, median 9.66 ms, p95 11.22 ms, range 8.67–25.17 ms. Twenty additional calls traced for inputs. |
| Decision API | Four requests, 371–481 ms including authentication, query and serialization. Separate from the end-to-end inference timing. |
| Streaming and alert measurements | 556 ms from start task to connected client after construction. Four intervals from prediction return to alert broadcast entry took 1.33–1.83 ms, median 1.48 ms. This includes local alert handling and excludes delivery time. |
| Memory and disk | Highest sampled worker working-set peak 221.86 MiB. Initial available memory 1.98 GiB, resumed host about 1.67 GiB. Free disk about 105.00 GiB initially and 83.93 GiB at final host check. Guards did not trip. |

The worker and fit samples include Python imports, tracing and short-lived libraries. Peak samples exclude any unsampled interval, concurrent system activity and most outer-driver overhead. The watch thread and fixture barriers affect timing. No saturation test or production capacity claim. No model artifact bytes were emitted by the application.

## Defects, blockers and reuse

Check references are one-based positions in E's `checks.json`. To reproduce, use the driver sequence below, then inspect `cases/<case>/results/`, `logs/<case>-*.*` and the named aggregate files. Engine means `src/intelligence/ml_predictive_engine.py`. Observations and source mechanisms are distinguished from potential business impact.

| Checks · severity · location | Expected behavior and reproduction | Observation, cause and potential impact | Methodological implication and reuse |
|---|---|---|---|
| 3–5 · High · engine 18–51 | Score seven calendar days as of a cutoff. Compare `holdout` and `duplicates` before and after later or repeated records. | Unfiltered line AVG and SD include every record. Latest stock ignores the cutoff. Runway can use future or overweight duplicated sales. | Retain pair-level grouping. Replace aggregation with an explicit date boundary, units, zero-day policy and event identity. |
| 6–7 · High · engine 24–27, 46–51, 147–154 | Reverse tied snapshots in `inventory-order` and duplicate a dimension in `tie`. One authoritative row should survive. | The date cannot distinguish tied snapshots. Selection changed from 0 to 500. Duplicate join keys multiplied rows. LIMIT 1 can hide ambiguity. | Require stable ordering, uniqueness and tested key mapping before feature reuse. |
| 9–11, 21–22 · High · engine 93–117, 145–168 | Train and score `invalid`, `null-stock`, `partial`, `bad-type`, `absent` and missing pairs. Reject or identify unusable input explicitly. | Same NULL category encoded 3 then 5. Negative numbers passed, NULL stock crashed and missing pairs returned no explanation. Non-equal missing-value keys are a suspected reason for the code mismatch. | Replace ad hoc encoding and missing-data policy. Retain parameterized lookups with validation. |
| 13–16 · Critical for autonomous purchasing · engine 114–139 | Use `metrics.json` to compare observed need and simple controls with the label formulas. | Both labels derive from inputs. No holdout or time horizon exists. High imitation scores concealed 73 missed synthetic shortages. | Preserve formulas only as transparent controls. Define operational outcomes and future evaluation independently before selecting any estimator. |
| 17–20 · High · engine 109–139, 170–185 | Test `empty`, `one`, `all-*`, `rare` and later numeric outputs. Require usable fit state, feasible quantities and honest confidence. | Early return leaves no fitted estimator. A constant can appear certain. Unconstrained regression and integer truncation hid 88 negatives. No data sufficiency or calibration check. | Replace readiness, uncertainty and quantity policy. Keep fixtures as regression tests. |
| 24–26 · High · `src/ingestion/batch_scheduler.py:189–209` | Run job during inference in `scheduler`, then omit inventory in `failed-job`. Publish a verified candidate or expose failure. | Constructor result discarded. Original engine remained stale. Exception caught, error logged and no job failure returned. | Replace publication and job outcome handling. Persist versions, metrics, inputs and rollback reference. |
| 28–29 · High · `src/ingestion/websocket_streaming.py:33–69,209–218` | Compare `stream`, `stream-empty` and `absent-stream`. Require explicit readiness and supervised shutdown. | Inline training either prevents startup or permits an unfitted service. Generator outlives cancellation. Users can see orders without risk monitoring. | Separate training from serving. Reuse simulated inputs for tests, replace lifecycle management. |
| 32–33 · High · stream 134–178 | Repeat a risk in `stream`, rename the alert table in `stream-error`. Expect linked, recoverable incidents. | Every qualifying event inserts independently. Errors print and processing continues. Repeated or lost alerts can lead to conflicting follow-up. | Introduce durable event identity, suppression, acknowledgement, expiry and bounded retries. Keep WebSocket delivery as a possible view. |
| 34–35 · High · engine 205–230 | Repeat, change stock and interleave two inserts in `decisions` and `collision`. Require unique, current advice. | MAX + 1 and INSERT are separate, ID is unconstrained. Old advice stays visible and two entities shared ML-1. | Replace identity allocation and record supersession. Keep explanation fields with source and model provenance. |
| 37–38 · Critical · `src/analytics/kpi.py:272–307` | Read `*/api.json` with normal data and an active writer. Only confirmed actions should say executed. | Literal executed status ignores actual transactions. Broad catch converts database errors to empty feeds. Operators could mistake advice for completed replenishment. | Replace status derivation with a transaction reference and expose unavailable state. Reuse the read endpoint after correction. |
| 39–40 · High · repository `dashboards/ml_dashboard.py:95–105`, `src/app_enhanced.py:155–170,326–329` | Scan and click in `priority`. Show urgent items first and require an auditable action. | Reverse text ordering puts Low before Critical. Reorder return value is unused and approval queue is placeholder text. | Reuse display components only with severity ranking and authorized, transactional actions. |

## Preliminary architecture implications

**Evidence-backed requirements** for predictive claims include independently observed labels, a declared horizon and cost of misses, feature availability timestamps, stable store/product keys, chronological holdouts including cold starts, naive controls, residual and class-level reporting, uncertainty checks and explicit insufficient-data behavior. Probability claims need calibration against independent outcomes. Preserve immutable training manifests, versioned feature definitions and candidate artifacts, with validation before publication and a clear rollback path. Track input drift, realized errors and missing outcomes.

**Operational requirements** include a distinct prediction, recommendation, approval and execution history. Assign unique identities, an expiry or supersession policy and a persisted business transaction reference. Require appropriate human authorization for purchasing, deduplicate repeat evaluations, reconcile stock changes atomically and provide observable alert delivery and failure states. An analytical score alone must never imply execution.

**Options still open** include whether a given task needs a trained model, the algorithm family, a standalone registry, dedicated serving process, messaging infrastructure and calibration method. Neither ML adoption nor a final stack is selected. Keep deterministic baselines, synthetic fixtures, independently checked analytical building blocks and selected UI components. Replace the current labels and lifecycle before using these outputs for purchasing.

## Evidence and reproduction

| File in E | What it establishes |
|---|---|
| `before.json`, `resume.json`, `after.json`, `*-host.json`, `previous.json`, `source.json`, freeze and npm snapshots | Environment, prior manifests, installed packages, Git refs and resources. |
| `fixture.py`, `fixtures/`, `dependencies.mmd`, `reference-14.json`, `reference-28.json` | DDL, stock and demand inputs, separate outcomes, reference features, dependency graph and predictions. |
| `options.json`, `*.status`, `commands.jsonl`, `workers.jsonl`, `logs/`, outer stdout and stderr | Exact executable, argv, working directory, exit codes, Windows launcher and worker IDs, guards, warnings, exceptions and timings. |
| `cases/<case>/results/`, `training.json`, `metrics.json`, `residuals.json` | Original model parameters, training matrices, individual outputs, error traces, comparisons, class matrices and row-level residuals. |
| `decisions.json`, `reconciliation.json`, `summary.json`, `checks.json` | All final logged recommendations, changed tables, DB hashes, measurements and verified outcomes. Stream manifests are in each applicable case's `results/stream.json`. |
| `cleanup.json`, `process-review.json` | Four ports checked, no surviving audit listeners or workers. Three of 147 recorded IDs had been reassigned to unrelated Windows programs. Executable names and audit-path checks distinguished them. None was terminated. |

### Command outcomes and harness limitations

Preflight and postflight used Git status, branch and upstream comparison, tag resolution, baseline diff, targeted source searches, Windows CIM and TCP inventories, and isolated `pip freeze --all`. The Python command form was `.venv\Scripts\python.exe -X utf8 -B -u evidence\stage-0e5\<driver>.py [argument]` from the isolated root. The per-command JSON status and logs are authoritative for flags, timing and exits.

| Actual invocation | Exit and interpretation |
|---|---|
| `integrity.py before`, `resume.py resume`, `integrity.py after` | 0 each. Source, manifests, freeze and evidence hashes matched. |
| `driver.py models`, `driver.py redo` | 1 then 0. The original audit reader left a fetch result open before registering later fixtures. Its first trace was retained. Fully consuming the audit query enabled a fresh holdout run. |
| `driver.py edge` | 0. Captured original errors as findings. |
| `driver.py integration` | 1. Stream, job and rule tests completed. Workbench rendered and scanned. The audit's immediate RO snapshot conflicted with a remaining RW handle in that process. Read independently after exit. |
| `supplement.py checks`, `inspect_job.py inspect` | 1 then 0. Supplemental UI, collision and tie probes ran. The post-job reader assumed the deliberately hidden inventory table existed. A corrected independent read verified the final state. |
| `evaluation.py`, `evidence.py`, `verify.py`, `finish.ps1` | 0 each. All 26 DBs matched their terminal digests and logical hashes. All 43 assessments confirmed. Cleanup independently reviewed. |

There were 61 scenario subprocess exits, 58 zero and three nonzero from the audit boundaries above. Those errors are distinct from application failures captured by the probes. Earlier reader and driver variants remain in E. No baseline source was patched. Streamlit emitted a width deprecation and temporary-directory cleanup warnings. Stored ML fitting records contained no training warnings.

### Repeat in a fresh directory

1. From the isolated root, choose an unused directory such as `evidence/stage-0e5-replay-01`. Copy only the top-level Python drivers, `host.ps1` and `finish.ps1` from E. Retain the original archive and older manifests in place. Check `host.ps1 initial` and `integrity.py before` first. Never point a case at an existing database.
2. Use the command form above with the new directory and external bounds of 460 s for scenario drivers, 200 s for verification. Preserve separate stdout, stderr and status for each. Run `driver.py models`, `driver.py redo`, `driver.py edge`, `driver.py integration`, then `supplement.py checks` sequentially. The corrected reader can also complete the first chronological case. Scoring uses the separate holdout. Review any nonzero result before continuing. If the final workbench RO snapshot conflicts, verify its UI output and allow the process to exit before the supplemental inspector. Do not discard the trace.
3. `inspect_job.py inspect` captures an additional read of the failed-job case. Run `evaluation.py`, `evidence.py`, `verify.py`, `integrity.py after` and `finish.ps1`. Compare logical states and residuals. PID values, encoded order where SQL has no ordering guarantee, timestamps, durations and database bytes can vary. The saved checks describe the observed Windows run. Investigate any drift before assigning it a cause.

## Remaining risks and next checkpoint

- **BLOCKED** — End-to-end automatic retraining through the original scheduler CLI remains blocked by the event-loop failure. The independent job is covered. Real-world performance, confidence validity and a meaningful comparison with an original evaluation remain blocked by absent observed labels and absent original evaluation.
- **NOT IMPLEMENTED** — Persistent model versioning and publication, purchase approval and execution, durable incident lifecycle, and the additional predictive capabilities listed in the inventory.
- **NOT TESTED** — External notification delivery, large-scale training, production drift, extended service operation, macOS and actual browser interaction. AppTest and direct ASGI calls cover narrower paths.

Recommend **Stage 0E.6 — frontend and dashboard runtime verification**, subject to owner approval. Exercise browser rendering against synthetic API responses, error and stale-data states, role visibility, displayed units, prioritization, and whether available controls correspond to working actions. Keep delivery disabled. No Stage 0E.6 work has begun.

Repository changes are restricted to this report and [PROJECT_STATUS.md](PROJECT_STATUS.md). The local documentation checkpoint combines them. No application source, dependency manifest, lockfile, baseline tag or prior evidence changed. No GitHub push or external notification occurred.
