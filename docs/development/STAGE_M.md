# Stage M retail forecasting and inventory risk

Standalone and Master reuse the existing predictive service. Owners publish the warehouse and train in **AI**. Managers and Analysts see assigned Store results. Master uses accepted Store facts and each Store's acknowledged catalog. Store runtimes have no local training or device intelligence endpoint. Use the [Windows runtime commands](STAGE_N1.md#start-the-runtimes) and run `npm.cmd run build` followed by `npm.cmd start` from `v2`.

Algorithm 2 fits at most 16 Store-product pairs using up to 210 complete UTC days. Synthetic scenarios stop at the configured final day. Forecasts use lags, recent demand, and weekdays. Days with missing opening inventory or an observed zero-stock balance are excluded from fitting and evaluation. Observed sales and realized unit prices remain visible for inspection. There is no estimate of unconstrained lost demand or causal price effect. A small bootstrapped regression forest uses five depth-three trees and seed 173. It competes with historical mean, moving average, seasonal naive and lagged ridge at 7, 14 and 30 days. Separate rolling-origin validation and holdout windows fit on prior observations only. Validation MAE selects the method on common sample coverage with baseline-first tie-breaking. The holdout reports MAE, RMSE and WAPE. WAPE is unavailable when observed volume is zero. Sparse series can use a seven-day moving average when at least 14 recent days are usable.

The stockout target is at least one observed zero-stock day in the next three days. The balanced logistic classifier uses lagged stock, sales, receipt movements and calendar features. Chronological holdout reports precision, recall, F1 and average precision when both outcomes have sufficient support. Scores are uncalibrated. Otherwise the service uses a stock-versus-three-day-demand rule or reports insufficient data.

Reorder targets use forecast units over owner-configured lead plus safety days, floored by the low-stock threshold when demand is expected. Standalone subtracts open internal purchase-order quantities at read time. Master has no reliable inbound data. Suggested quantities are capped at one million and never post a business transaction. The excess review uses qualified 30-day forecasts and coverage. Time since a receipt is supporting evidence and does not establish unit-level age. Existing weekday median and median absolute deviation identify revenue anomalies for investigation.

Training runs in the existing bounded worker. It persists immutable JSON artifacts, provenance, cutoff and status using schema 11. Failed or interrupted training preserves the previous active artifact. No external model formats or dependencies were added.

## Acceptance

Run from `v2` with Windows Python and OpenSSL on PATH.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_predictive.py -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_sync.py -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_synthetic.py -v
npm.cmd run build
```

- The predictive suite passed 4 tests in 3.944 s, covering chronology, baseline comparison, determinism, sparse and zero demand, history, failure fallback, scope and restart. The two demonstration series trained in 0.343 s. Hill selected seasonal naive and had seven-day holdout MAE 0.475, RMSE 0.7796 and WAPE 10.67% (20 target days). The forest's MAE was 0.468 on that holdout. Coast selected the forest on validation and had holdout MAE 2.1433, RMSE 5.6872 and WAPE 37.14% (35 target days). Seasonal naive performed better on that holdout with MAE 1.6857 and WAPE 29.21%. Hill stockout holdout had 51 labels, precision 100%, recall 83.33%, F1 0.9091 and average precision 0.9972. Coast had zero positive holdout labels and used the coverage rule.
- Both synchronization tests passed in 14.933 s. The new test delivered 145 historical fixture events over TLS and verified all three horizons from reconciled facts, Store scope, exposure only through Master Desktop, and unchanged stock and payments. The existing Master and two Store test repeated the offline reconciliation scenarios.
- Five synthetic tests passed in 27.330 s. Quick Demo modeled 16 pairs in 0.019 s with limited-history baselines. Business Simulation modeled 16 pairs in 1.352 s. In the first evaluated series (35 comparable seven-day errors), holdout MAE was 2.0134 for historical average, 2.2224 for moving average, 3.0143 for seasonal naive, 1.9309 for ridge and 2.1014 for forest. The TypeScript/Vite production build passed.

Fixture measurements describe synthetic or fictional data. They do not establish production accuracy.

Changed implementation under `v2/backend/` in `app.py`, `predictive.py`, `predictive_features.py` and `predictive_models.py`. Renderer updates are in `main.tsx`, `network.tsx` and `predictive.tsx`. Focused verification is in `test_predictive.py`, `test_sync.py` and `test_synthetic.py`.
