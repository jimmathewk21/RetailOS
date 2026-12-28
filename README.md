<p align="center"><img src="v2/ui/src/retailos-logo.svg" width="88" height="88" alt="RetailOS logo" /></p>

# RetailOS

**Connected. Intelligent. In Control.**

RetailOS is a local-first Windows workspace for point of sale, inventory, analytics and retail planning. It can run in one shop or coordinate multiple Stores through a Master.

## What RetailOS does

- Record payments, print receipts, reverse whole orders and keep an auditable stock ledger.
- Run nine analytics categories and train 7-, 14- and 30-day demand forecasts.
- Review stock risks and proposed actions in the Decision Centre. Workspaces start with autonomy disabled.
- Synchronize Store transactions after an outage and reconcile accepted payments and stock at the Master.
- Use fictional data in isolated workspaces and simulate WhatsApp notifications without external delivery.

| Runtime | Workspace |
| --- | --- |
| **Standalone** | Run retail operations, analytics, forecasting and local backups on one PC. |
| **Master** | Manage Store identities and catalogs, accept synchronized transactions and publish consolidated reports. |
| **Store** | Enroll with a Master, check out offline and synchronize using TLS when Master is available. |

Electron hosts a React and TypeScript interface built with Vite. A bundled Python FastAPI sidecar serves the desktop on loopback. SQLite holds transactional records. DuckDB holds the derived reporting warehouse.

## Install and use

Stable Windows 2.0.0 and the separate 2.1 Preview can coexist. For the qualified fallback, follow the [RC1 installation and verification record](docs/development/STAGE_R.md). For the RC2 candidate, see the [Stage P release status, owner setup and installer options](docs/development/STAGE_P.md). Choose a dedicated directory for each runtime. Standalone starts from **RetailOS Preview** in the Start Menu. See [Master and Store configuration](docs/development/NETWORK_ARCHITECTURE.md).

Fresh Standalone and Master owners require a locally provisioned setup code. Fresh Stores use a Master-issued enrollment code, verified TLS settings and their own local credentials. Existing accounts continue to sign in. Live WhatsApp delivery requires separate setup and authorization. Keep business databases, certificates and secrets outside the source tree. See [notification consent and safety](docs/development/STAGE_W.md).

## Develop on Windows x64

Install Node.js 24 LTS and Python 3.12 or newer. From the repository root, use a disposable workspace:

```powershell
cd v2
.\setup.ps1
$env:RETAILOS_MODE = 'standalone'
$env:RETAILOS_DATA_DIR = Join-Path (Resolve-Path .).Path '.cache\dev-workspace'
.\.venv\Scripts\python.exe -B -m backend --provision-owner
npm.cmd start
```

Test with `.\.venv\Scripts\python.exe -m unittest discover -s tests -v`, `npm.cmd run build`, `npm.cmd run test:desktop`, and `npm.cmd run test:desktop -- --network-only`. The network fixtures need OpenSSL on PATH. The [architecture notes](docs/development/V2_ARCHITECTURE.md) cover storage, backups and data boundaries.

## Release limits and project history

See the [changelog](CHANGELOG.md) and [project status](docs/development/PROJECT_STATUS.md). Treat unsigned previews as evaluation builds. Physical LAN deployment, independent Windows qualification, live WhatsApp delivery, network disaster recovery and real-world ML validation require separate evidence.

The original hackathon contributors, `jimmathewk21` (Jim Mathew K) and `Ramkiran`, are credited in the preserved commit history. The original application can be opened from historical refs. [Baseline tag](https://github.com/jimmathewk21/RetailOS/tree/retailos-v2-baseline) · [Historical setup guide](docs/HACKATHON_README.md) · [Repository consolidation](docs/development/STAGE_P2.md)
