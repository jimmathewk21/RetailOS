# Stage P Windows 2.1.0-rc.2

## Preview installation and owner setup

Keep RC1 and its evidence available while qualifying RC2. Run the RC2 Preview installer as the current user. Choose a Preview-only install location. The **Create a desktop shortcut** and **Launch RetailOS Preview** boxes are individually optional and start unchecked. The Start Menu shortcut remains available. Uninstallation preserves workspace data. The [RC1 evidence and fallback installer](STAGE_R.md) remain available separately from Stage P.

For a fresh Standalone or Master workspace, close the application and provision the verifier under the same Windows account that will run RetailOS. In PowerShell, set the absolute workspace path and exact role, then use the installed Python from its runtime directory:

```powershell
$env:RETAILOS_DATA_DIR = 'C:\RetailOS-workspaces\standalone-example'
$env:RETAILOS_MODE = 'standalone'
$runtime = 'C:\path\to\RetailOS Preview\resources\runtime'
Push-Location $runtime
try { .\python\python.exe -B -m backend --provision-owner } finally { Pop-Location }
```

For a production configuration, generate a unique random secret of at least 24 characters in a password manager and enter it at the hidden prompts. The installer and source ship no setup secret. To provision the owner's short personal demonstration value in a disposable workspace, append `--demo-code` to the command and enter the value at the hidden prompts. The verifier uses Argon2id and Windows user-bound DPAPI. It is bound to the workspace directory and role. The setup endpoint allows five attempts per five-minute window for one running sidecar. After an owner is created, the database rejects further setup and the application removes the verifier. Existing owners sign in normally.

To launch the workspace, use `v2/launch-windows.ps1` with the installed executable, matching `-Mode`, and the same `-Workspace`. Master and Store use `-SettingsFile` for their TLS settings. Fresh Stores choose their own local credentials, verify the Master origin and CA fingerprint through a trusted channel, and enter a one-time code issued by that Master. A Store never requires the Standalone or Master owner setup secret. The backend checks the desktop boundary and authenticates the device before creating its local account. Existing Store owners can sign in with their current credentials. See [enrollment and TLS settings](STAGE_N1.md#start-the-runtimes).

## Repository structure and removal manifest

- `v2/` contains the supported desktop app, backend, renderer, tests and build pipeline. The canonical logo is `v2/ui/src/retailos-logo.svg`. The build produces a seven-resolution `retailos.ico` alongside the installer manifest.
- `docs/development/` records V2 acceptance and architecture. The original setup guide moved to [docs/HACKATHON_README.md](../HACKATHON_README.md). The historical `src/`, `frontend/`, `dashboards/` and `architecture/` trees, original dependency locks, migrations, release evidence and sample data were retained.
- Removed `frontend/public/file.svg`, `globe.svg`, `next.svg`, `vercel.svg` and `window.svg`. They were stock template images with no references in the tracked source. The historical frontend favicon and active V2 assets remain available. No generated artifacts or business data were removed.
- Added ignore rules for protected verifiers, device vault files and SQLite sidecars. The original README mentioned MIT licensing, but there is no standalone tracked license file. The historical note is preserved for owner confirmation.

## Owner-executed publication plan

The accepted Network checkpoint is `a85ec502e86a77a578a3168f1123e14149a72cc9`. Before Stage P, `origin/main` contained 58 reachable commits and the Network branch 69. All 58 are common and 11 are additional on Network. Git identifies `jimmathewk21` and `Ramkiran` on `main`, with the 11 added commits attributed to `jimmathewk21`. The reported 133 metric is unidentified. GitHub profile activity and repository contributor statistics use different scopes. Owners can verify their GitHub account includes the appropriate commit email and configure future commits accordingly. Archive the original Network ref before a squash merge, which adds a consolidated commit to `main` and preserves the original series on its own branch. [GitHub profile contribution criteria](https://docs.github.com/en/account-and-profile/reference/profile-contributions-reference) · [Repository contributor statistics](https://docs.github.com/en/repositories/viewing-activity-and-data-for-your-repository/viewing-a-projects-contributors)

After owner acceptance, review and run these commands from the clean local checkout. They publish archives and the review branch. The legacy deployment and Streamlit branches retain separate histories.

```powershell
git fetch origin
git status --short --branch
git rev-list --left-right --count origin/main...origin/retailos-master-store-network
git ls-remote --heads origin 'refs/heads/archive/*' refs/heads/retailos-final-polish
git push origin 'retailos-v2-baseline^{}:refs/heads/archive/hackathon' '18e5d10:refs/heads/archive/v2.0' '7d87749:refs/heads/archive/standalone' 'a85ec50:refs/heads/archive/network-rc1' '9e0db46:refs/heads/archive/deployment-app' '8d9ba06:refs/heads/archive/streamlit-dashboard'
git push -u origin retailos-final-polish
git ls-remote --heads origin 'refs/heads/archive/*' refs/heads/retailos-final-polish
gh pr create --base main --head retailos-final-polish --title 'RetailOS Windows 2.1' --body 'Consolidate the qualified Windows release. Archive branches preserve the development history.'
```

Review the PR diff and status checks. Use GitHub **Squash and merge** once after approval. Then verify the new `origin/main` tree against the reviewed PR head, the archive tips and both historical tags. Keep `main` as the default branch. The commands above leave remote legacy refs in place.

```powershell
git fetch origin
git diff --exit-code origin/main origin/retailos-final-polish
git ls-remote --symref origin HEAD
git ls-remote --heads origin 'refs/heads/archive/*'
git show-ref --tags v2.0.0 retailos-v2-baseline
```

## Qualification

The production frontend and locked Python dependency checks passed. The full backend regression passed 53 tests in 187.983 s. All seven Standalone and four network Electron launches passed. Logs are under `v2/.cache/` as `p-final-backend.log`, `p-desktop.log`, `p-network.log` and `p-rc2-build.log`.

| Windows x64 installer | Verified build output |
| --- | --- |
| Version and filename | `2.1.0-rc.2`, `RetailOS-Setup-2.1.0-rc.2-x64.exe` |
| Path | `C:\Users\jimk7\Desktop\Projects\DevspaceHackathon\RetailOS\v2\release-builds\20261228-221803-bf7c3165\artifacts\RetailOS-Setup-2.1.0-rc.2-x64.exe` |
| Size | 152,301,386 bytes |
| SHA-256 | `605c79ed39659599fc41ddf8d30adc389edde579d6070c4a9b48480117ce33a1` |
| Build duration and signing | 38.876 s. `NotSigned`. |

The build also records these values in `v2/release-builds/20261228-221803-bf7c3165/installer.json`. The RC1 fallback SHA-256 was reverified. From `v2`, the installed checks are:

```powershell
$installer = (Resolve-Path -LiteralPath 'release-builds/20261228-221803-bf7c3165/artifacts/RetailOS-Setup-2.1.0-rc.2-x64.exe').Path
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\verify-windows.ps1 -Installer $installer -Preview -MeasureBusiness -MeasureNetwork
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\verify-installer-options.ps1 -Installer $installer
```

**RC2 is partially qualified. RC1 remains the release fallback.** The RC2 app ran directly from `win-unpacked` with bundled Python and schema 13. Standalone rejected the wrong setup code, accepted the provisioned code and reopened the same account and workspace on restart. Analytics, prediction, decisions and notification simulation passed. The Master and two Stores used separate workspaces. Two offline sales synchronized over loopback TLS after restart and reconnect. Duplicate replay preserved two orders, 2,000 minor units in payments and eight units of remaining stock. All listeners shut down. The Master screenshot was skipped because its window could not be brought forward. See `v2/.cache/p-packaged.log` and `v2/release-builds/smoke café 7636abab/packaged-smoke.json`.

The NSIS test stopped at its preflight check. This Windows user already has the RC1 Preview registration, and RC2 deliberately uses the same application identity. A separate Windows profile or VM is needed to verify the actual RC2 installation, both checkbox paths, shell launch privilege and data preservation on uninstallation. Both existing Windows installations and the RC1 fallback artifact were preserved. Physical LAN, independent Windows hardware, live WhatsApp delivery, network disaster recovery and real-world ML validation require separate evidence.
