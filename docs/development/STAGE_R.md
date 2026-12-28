# RetailOS 2.1.0-rc.1 on Windows

The Windows x64 preview configuration uses a separate application ID, Start Menu shortcut and default data directory. The package is configured to include one RetailOS executable and the bundled Python runtime. The 2.0.0 release remains separate. Code signing is disabled in the preview build configuration. Verify the SHA-256 and recorded signature status in the build manifest before installation.

## Install and launch

Run the candidate installer, choose a preview-only location and finish setup. **RetailOS Preview** starts Standalone from the Start Menu. Its default workspace is `%LOCALAPPDATA%\RetailOS\v2-preview`. To use a separate workspace, launch from a dedicated PowerShell session:

```powershell
powershell.exe -NoProfile -File .\v2\launch-windows.ps1 -Executable 'C:\path\to\RetailOS.exe' -Mode standalone -Workspace 'C:\RetailOS-fixtures\standalone'
```

For Master or Store use `-Mode master` or `-Mode store`, change `-Workspace` to the empty dedicated directory, and pass `-SettingsFile 'C:\path\to\profile.json'`. Use the exact environment names in the [Master and Store setup](STAGE_N1.md#start-the-runtimes) as JSON string keys. For example:

```json
{
  "RETAILOS_MASTER_URL": "https://127.0.0.1:9443",
  "RETAILOS_MASTER_CA": "C:\\RetailOS-fixtures\\verified-ca.pem",
  "RETAILOS_MASTER_CA_SHA256": "<verified SHA-256 of the CA file>"
}
```

In Master, create a local owner, register a Store, publish its catalog and issue the one-time code. In Store, create its separate local owner, verify the HTTPS origin and CA fingerprint through a trusted channel, and redeem the code. Sync the catalog before checkout. The runtime binding prevents silently changing a directory's role. See [catalog setup and offline operations](STAGE_N2.md#run-and-operate) and [central reporting](STAGE_N3.md).

Use **Orders** to quote a cart, take payment and print a receipt. Use **Inventory** to review stock or record an authorized adjustment. Standalone **Data Hub** can create a separate synthetic workspace. Use **AI** to train forecasts from a current publication and **Decision Centre** to review recommendations. **WhatsApp** starts in simulation. [POS](STAGE_U3.md), [synthetic datasets](STAGE_U2B.md), [forecasting](STAGE_M.md), [decisions](STAGE_D.md), [WhatsApp and consent](STAGE_W.md).

If a Store is offline, check its assignment, date/time and Master trust settings and preserve the outbox. Standalone backups remain available and restore pauses notification delivery until consent and verification are renewed. Network restoration, device replacement and rotation are deferred. [Recovery](V2_ARCHITECTURE.md#workspace-recovery)

## Physical LAN owner checklist

1. Use isolated workspaces and a private Master address with a certificate that covers the exact host or IP. Verify the CA fingerprint separately at Store.
2. Apply only owner-approved firewall rules for the selected private interface and port. Enroll a Store and publish its catalog.
3. Disconnect Master, post a fictional sale, restart the Store, reconnect and verify one accepted payment, ledger reconciliation and publication freshness.
4. Reject a wrong CA or hostname, verify device revocation and confirm privileged desktop endpoints stay inaccessible on the TLS port. Keep evidence and keys separate. This checklist is independent of same-machine qualification.

## Verification

Run from `v2`.

```powershell
npm.cmd run build:windows
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
npm.cmd run test:desktop
npm.cmd run test:desktop -- --network-only
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\verify-windows.ps1 -Installer '<absolute installer path>' -Preview -MeasureBusiness -MeasureNetwork
```

To repeat just the installed Master and Store qualification, replace `-MeasureBusiness` with `-NetworkOnly`.

### Preview installer

| Field | Value |
| --- | --- |
| Version | 2.1.0-rc.1 |
| File | `RetailOS-Setup-2.1.0-rc.1-x64.exe` |
| Absolute path | `C:\Users\jimk7\Desktop\Projects\DevspaceHackathon\RetailOS\v2\release-builds\20261228-165913-60c4a93a\artifacts\RetailOS-Setup-2.1.0-rc.1-x64.exe` |
| Bytes | 152,274,499 |
| SHA-256 | `0543b10cd901224b57bc1c206a844bd4f49ec3ae0214c8b0b0b3bbbd0072ec67` |
| Windows signature status | `NotSigned` |
| Command and build duration | `npm.cmd run build:windows`, 69.91 s |

The approved build installed the locked Windows dependencies through the existing Python environment and bundled the backend with Python 3.14.11. The production renderer passed. The build manifest and unsigned installer are under ignored `v2/release-builds/20261228-165913-60c4a93a/`. Windows may display a publisher or reputation warning for the unsigned file.

### Regression evidence

- **52 distinct backend tests passed.** The interrupted full run recorded 39 passes. The resumed command `.\.venv\Scripts\python.exe -m unittest discover -s tests -v -k test_release_recovery -k test_retail -k test_sync -k test_synthetic` passed 14 tests in 65.479 s, including 13 outstanding cases and one incidental match on a previously passed synthetic-evidence test. Logs are `v2/.cache/r-backend-final.log` and `v2/.cache/r-backend-resumed.log`. The run covered schema upgrades from legacy Standalone backups, receipt preservation, and restored notification history with dispatch stopped. The resumed loopback fixture measured 683.7 ms for both Store bootstraps and 999.6 ms for restart and replay.
- **Seven Standalone launches passed in 69.000 s.** The log is `v2/.cache/r-desktop-standalone.log`. The four network launches and the five notification tests are reused from the W acceptance gate. [Stage W acceptance](STAGE_W.md#acceptance)

### Installed Preview qualification

The verified installer ran silently into a disposable path containing spaces and a non-ASCII character. Standalone passed fresh owner setup, analytics publication, predictive training, Decision Centre evaluation and WhatsApp simulation. Restart restored the retail fixture, and both bundled backends shut down cleanly. The Preview executable and shortcut were removed while the disposable business database was preserved. See `v2/.cache/r-installed-keyboard.log` and `v2/release-builds/smoke café f0473626/installed-whatsapp.png`. Earlier attempts timed out on the automation's native dropdown lookup. Foreground-checked keyboard selection passed the simulation workflow. Chromium reported cache warnings during the duplicate Standalone launch. The workspace kept one backend and passed the restart check.

The installed x64 runtime reported schema 13 and used its bundled Python for the Master and each of two independently enrolled Stores. The Stores verified the same loopback TLS Master, saved separate DPAPI credentials and bootstrapped their own catalogs. With the Master stopped, each Store took a fictional ₹10 payment. After a Store restart and Master reconnection, both outboxes were acknowledged. Replaying the same West envelope preserved two orders, ₹20 in payments and eight units of stock. Consolidated analytics published successfully and all listeners shut down. The installed program occupied 459,815,972 bytes. The disposable Preview program and shortcut were removed, and the SQLite and DuckDB files survived for Standalone, Master and both Stores. The existing 2.0.0 installation was preserved.

The installed network run exited successfully. See `v2/.cache/r-installed-network-resumed.log` and `v2/release-builds/smoke café eae6cdda/packaged-smoke.json`, `installed-master.png` and `installed-store.png`. The earlier installed Master attempts stopped at the UI automation's runtime badge lookup and category field selection. The successful run verified the persisted runtime role and used the category editor. Installer, fixtures and screenshots are kept in ignored directories.

### Release readiness

**A. Locally qualified release candidate.** Standalone, Master and Store passed on the Windows build laptop using disposable workspaces and loopback TLS. The published W checkpoint is `1f76f48`.

- Physical LAN and independent Windows hardware await owner verification. Use the [physical LAN checklist](#physical-lan-owner-checklist).
- Live WhatsApp delivery was skipped. External provider behavior was covered with mocks at W.
- The Preview installer is unsigned. Network disaster recovery, device replacement and credential rotation remain deferred. Real-world predictive accuracy has yet to be validated.
