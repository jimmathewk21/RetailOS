# Stage D policy-governed decision intelligence

Open **Decision Centre → Intelligence** in Standalone or **Decision Centre** on Master. Publish the warehouse and train through **AI** before evaluation. Owners control policy and manual evaluation. Managers review assigned Store decisions. Analysts read assigned Store decisions. Staff and Store devices have no approval or execution endpoint. Run from `v2` with `npm.cmd run build` and `npm.cmd start`. Use the [Windows runtime commands](STAGE_N1.md#start-the-runtimes) for Master and Store.

| Mode | Behavior |
| --- | --- |
| Advisory | Records explanations and recommendations for review. |
| Human approval (default) | Records pending proposals. An authorized user approves and separately requests creation of the internal review task. |
| Bounded autonomy | Creates an internal review task only when an active owner enables the policy and allows its Store and signal type. Dry run previews eligible task creation. |

The only autonomous action is creating a local review task that can be dismissed. Task creation leaves stock, orders, payments, catalog prices and supplier orders untouched. Master proposals remain internal to Master. The existing explicitly approved Standalone procurement workflow retains its separate decision and execution records.

Rules consider evaluated replenishment demand, stockout or low stock, excess cover, changes in observed demand and robust revenue anomalies. Evidence records the Store and organization, source and model version, rule and policy versions, support, severity, trigger, expected impact and expiry. Master suppresses new recommendations when the Store's last successful exchange is more than 120 seconds old, its pending count is unknown or nonzero, delivery is blocked, the device is revoked, or catalog revisions differ. Both runtimes reject materially stale evidence. Synthetic observations can appear as recommendations in the demonstration workflow. Synthetic workspaces have no decision routes or decision scheduler, and synthetic evidence cannot create tasks.

Autonomous policy starts disabled and in dry run. Owners select authorized Stores and allowed signal types, cadence, daily budget, per-Store cooldown, minimum evidence quality, source age and proposal expiry. The emergency stop disables autonomous execution and scheduled evaluation. Execution rechecks current policy, actor scope, source revision, model, evidence and expiry inside the SQLite transaction. Durable fingerprints deduplicate findings. A unique task receipt and saved state/history make retries and concurrent requests idempotent. Failures roll back task creation and leave an audit record. The existing bounded evaluation worker resumes configured schedules after restart.

Schema 12 adds `intelligence_policy`, `intelligence_decisions`, `intelligence_history` and `intelligence_tasks`. Standalone supports schema-8 through schema-11 archives. Network backup and restore, key rotation, distributed transfers, physical LAN qualification and installer packaging are outside this checkpoint.

## Acceptance

Run from `v2` with Windows Python and OpenSSL on PATH.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_intelligence.py -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_decisions.py -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_sync.py -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
npm.cmd run build
$env:RETAILOS_SMOKE_SCREENSHOTS = Join-Path (Get-Location).Path 'release-builds/md-evidence'
$env:RETAILOS_SMOKE_CAPTURE_ONLY = 'm-predictive,d-intelligence'
npm.cmd run test:desktop
npm.cmd run test:desktop -- --network-only
```

Three policy and lifecycle tests passed in 12.028 s. They covered advisory deduplication, detection and approval history, assigned Store permissions, rejected and expired actions, stale publication, limits and cooldown, dry run, emergency stop, failure rollback, concurrent retry, synthetic provenance and scheduled restart. The three earlier decision regression tests passed in 16.465 s. The two focused TLS tests passed in 14.548 s, including Master suppression while a device reported pending events and denial of intelligence routes on Store and the device listener.

The production TypeScript/Vite build passed. Seven Standalone Electron launches passed in 76.173 s and four network launches passed in 12.001 s. Two visually verified 1366 × 768 captures are under ignored `v2/release-builds/md-evidence/`. They show the forecast/holdout and Decision Centre workflows with fictional records. The legacy analytics demo is marked synthetic from its audited opening ledger; those signals remain advisory.

Standalone and Master use the same guarded task service. The return receipt identifies the task, creation time, policy version and execution mode. Dismissal preserves the receipt. Owners can still perform the previously supported manual procurement steps in Standalone.

The final full regression passed **46 tests in 158.252 s**. The loopback TLS fixture measured 659.3 ms for both Store bootstraps through acknowledgment and 1205.2 ms for restart and replay through acknowledgment. It reverified offline checkout, restart and duplicate delivery, reversal, payment and stock reconciliation, revocation and reporting isolation. The two-series model fit took 0.296 s in this run. The Quick Demo and Business Simulation fits took 0.011 s and 1.635 s. These are individual fictional fixture measurements. [Stage M baseline and model metrics](STAGE_M.md#acceptance)

Local test logs are under ignored `v2/.cache/` as `d-full-final.log`, `d-intelligence-final.log`, `d-desktop-standalone-final.log` and `d-desktop-network-final.log`. The checkpoint follows Stage M commit `956226f`. Next is owner review and publication.

## Changed files

- Backend under `v2/backend/`: `app.py`, `decision_automation.py`, `decision_intelligence.py`, `intelligence_schema.py`, `predictive.py`, `predictive_features.py`, `recovery.py`, `storage.py`.
- Renderer under `v2/ui/src/`: `decision-intelligence.tsx`, `decisions.tsx`, `main.tsx`.
- Verification: `v2/tests/test_intelligence.py`, `v2/tests/test_sync.py`, `v2/tests/test_synthetic.py`, `v2/desktop/network-window.cjs`, `v2/desktop/smoke-window.cjs`.
- Documentation under `docs/development/`: `STAGE_D.md`, `PROJECT_STATUS.md`, `NETWORK_ARCHITECTURE.md`, `V2_ARCHITECTURE.md`.
