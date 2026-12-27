# Stage N1 Master–Store enrollment

N1 starts from the owner-published U3 checkpoint `7d87749` on the separate `retailos-master-store-network` branch. The architecture and N2 contract are documented separately. [Network architecture](NETWORK_ARCHITECTURE.md)

Slices A, B and C establish separate runtime bindings, schema 10, Master store registration, expiring single-use enrollment, revocable device identity, a TLS-only network app and owner views. Store uses the Windows DPAPI vault, a configured Master HTTPS origin and a verified CA fingerprint. N1 bootstrap leaves distributed sales and inventory writes gated.

## Start the runtimes

Build once from `v2` with `npm.cmd run build`. Launch each role in a separate PowerShell session. The commands below use fresh Master and Store directories under a new directory of your choice. The Master leaf certificate must contain a subject alternative name matching the Store URL. Supply the verified CA bundle and its fingerprint through a trusted channel. Store the private key under access controls for the intended Windows account. The test harness creates its own disposable fixtures using OpenSSL.

Standalone defaults to the current workspace when no data directory is supplied. To start explicitly, run `$env:RETAILOS_MODE = 'standalone'; npm.cmd start` from `v2`.

```powershell
# Master session. Example loopback topology for one Windows machine.
$env:RETAILOS_MODE = 'master'
$env:RETAILOS_DATA_DIR = 'C:\path\to\new\master'
$env:RETAILOS_ORGANIZATION_NAME = 'Example Retail'
$env:RETAILOS_NETWORK_BIND = '127.0.0.1'
$env:RETAILOS_NETWORK_PORT = '9443'
$env:RETAILOS_NETWORK_CERT = 'C:\path\to\master-chain.pem'
$env:RETAILOS_NETWORK_KEY = 'C:\path\to\master-key.pem'
npm.cmd start
```

```powershell
# Store session. Use a different dedicated directory for each Store device.
$env:RETAILOS_MODE = 'store'
$env:RETAILOS_DATA_DIR = 'C:\path\to\new\store-a'
$env:RETAILOS_MASTER_URL = 'https://127.0.0.1:9443'
$env:RETAILOS_MASTER_CA = 'C:\path\to\verified-ca.pem'
$env:RETAILOS_MASTER_CA_SHA256 = '<verified SHA-256 of the CA bundle file>'
npm.cmd start
```

On Master, explicitly create the local owner, register an active store in **Stores** and issue a code from **Network**. On Store, explicitly create a different local owner, compare the displayed origin and CA fingerprint with the Master operator, then submit the one-time code. For a future LAN check, use a specific private IPv4 bind address and an origin covered by the certificate. Any Windows firewall rule is manual and scoped to the trusted local network. N1 uses neither public exposure nor port forwarding.

## Verification

Run from `v2`. The OpenSSL CLI must be on PATH for the Windows network fixtures. The original focused N1 suite passed 3 tests in 15.676 s, including a real TLS connection from two Store processes to one Master on the same laptop. Observed enrollment times were 50.39 and 62.25 ms, and a restarted Store heartbeat took 72.09 ms. These are single local measurements.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_network.py -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
npm.cmd run build
$env:RETAILOS_SMOKE_SCREENSHOTS = Join-Path (Get-Location).Path 'release-builds/n1-evidence'
npm.cmd run test:desktop -- --network-only
$env:RETAILOS_SMOKE_SCREENSHOTS = ''
npm.cmd run test:desktop
```

The first desktop fixture hit an Electron stdin limitation on Windows. Recovery uses per-launch named pipes for the temporary test code and coordination, outside captured stdout and screenshots. The smoke also waits for the Owner's revocation confirmation to render. All four network Electron launches passed, covering enrollment, an authenticated Store restart, Master revocation and rejection after restart. All local and TLS listeners closed. The production TypeScript and Vite build passed.

The expanded focused suite passed **3 tests in 18.725 s**. It ran a Master and two Store sidecars on separate loopback ports and database directories, tested real TLS, and rejected invalid trust, expired or replayed enrollment, cross-scope requests, unauthenticated access, oversized enrollments and direct Store writes. It checked credential redaction, DPAPI storage, durable revocation and schema-9 backup restore. Observed enrollment times were **60.73 ms** and **67.05 ms** and the restarted Store heartbeat took **53.16 ms**. These are local measurements without a multi-machine LAN qualification.

The full V2 backend regression passed **41 tests in 131.234 s**. The Standalone Electron suite passed **seven launches** in addition to the four network launches. It verified Standalone POS, reports, recovery and the isolated synthetic workspace, including restart, receipt persistence and stock and monetary restoration after reversal. All listeners closed. Legacy audit tests and installer qualification were outside this checkpoint.

The ignored screenshot directory is `v2/release-builds/n1-evidence/`. It contains 12 captures with the prefixes `n1-master`, `n1-store`, `n1-master-revoked` and `n1-store-revoked`. Each prefix has 1024 × 768, 1366 × 768 and 1920 × 1080 captures. The harness checked viewport overflow and a separate check verified PNG dimensions. The enrollment code was hidden before capture.

## Changed files

- Backend wiring and migrations under `v2/backend/`: `__main__.py`, `accounts.py`, `app.py`, `config.py`, `recovery.py`, `storage.py`.
- New backend modules: `device_vault.py`, `network_admin.py`, `network_api.py`, `network_client.py`, `network_runtime.py`, `network_schema.py`, `network_transport.py`.
- Desktop under `v2/desktop/`: `main.cjs`, `smoke.cjs`, `smoke-window.cjs`, `network-smoke.cjs`, `network-window.cjs`.
- Renderer and tests: `v2/ui/src/api.ts`, `main.tsx`, `network.tsx` and `v2/tests/test_network.py`.
- Documentation: `NETWORK_ARCHITECTURE.md`, `PROJECT_STATUS.md`, `STAGE_N1.md`, `V2_ARCHITECTURE.md`.

Schema 10 adds `network_runtime`, `network_enrollments`, `network_devices` and `network_assignment`. Standalone retains schema-8 and schema-9 archive compatibility. Network backup/restore, replacement devices, rotation, N2 synchronization, N3 management, installer qualification and two-computer LAN acceptance remain deferred.

The local checkpoint uses `feat(network): establish master-store runtimes and secure device enrollment`. Only the owner pushes. After acceptance, N2 is the next checkpoint.
