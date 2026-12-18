# Stage 0E.1 — Isolated environment and dependency verification

The original Python and JavaScript manifests installed on Windows. Backend import, TypeScript and the frontend production build passed. The pandas date compatibility probe and two lint checks failed. Dependency audits identified advisories in the frontend graph and the isolated pip installer.

## Environment and baseline

The original repository was clean on `retailos-v2` before the audit. HEAD and the peeled `retailos-v2-baseline` tag were both `18c919f1eaa9525678d90260af0f70e568f66400`. The annotated tag object was `e75bf439eebce2512a87e88bdbe3b4ff1dc0230b`.

- Original repository — `C:\Users\jimk7\Desktop\Projects\DevspaceHackathon\RetailOS`
- Isolated workspace — `C:\Users\jimk7\Desktop\Projects\DevspaceHackathon\RetailOS-runtime-audit`
- Host — Windows x64, OS build 26300, 16 logical CPUs, 15.69 GiB installed RAM. Intel Core i5-13450HX and RTX 3050 Laptop 6 GB are owner-supplied hardware details.
- Tools — Python 3.12.10, system pip 26.1.2, isolated pip 25.0.1, Node.js 24.16.0, npm 11.13.0 and Git 2.56.1.windows.2.
- Initial available disk — 115,916,378,112 bytes (107.96 GiB), above the 25 GiB stop threshold.
- Export — `git archive --format=zip --output=<workspace>/evidence/source.zip 18c919f1eaa9525678d90260af0f70e568f66400`, expanded into a new directory. Archive SHA-256 is `30a7cc2f579f27b6c9af8a70c15f9ac4f1129f868f774059a430b1c588a06c78`.

The Windows Python launcher and disk queries required outside-sandbox execution. Installs used the manifests in the archive and public PyPI and npm. The virtual environment was isolated from user site packages. npm used its own cache and empty user and global config files. Process-local RetailOS key, URL and WebSocket overrides were cleared for verification. The venv installer, baseline manifests and package versions were left as resolved, including the older pip bundled by `venv`.

## Python results

The original install resolved and installed 51 application dependencies, including transitive packages. With pip, the frozen environment has 52 distributions. All 13 direct package imports passed individually and `pip check` found no broken requirements.

| Package | Version | Package | Version |
|---|---|---|---|
| pandas | 3.1.2 | numpy | 2.5.5 |
| pyarrow | 26.0.1 | Faker | 40.83.0 |
| DuckDB | 2.0.1 | scikit-learn | 1.10.0 |
| APScheduler | 3.11.3 | websockets | 17.4 |
| Streamlit | 1.68.0 | Plotly | 7.2.0 |
| FastAPI | 0.168.3 | Uvicorn | 0.58.0 |
| requests | 2.34.2 | pip | 25.0.1 |

The full transitive snapshot is `evidence/pip-freeze-verified.stdout.txt`. `evidence/pip-resolution.json` records the resolver's artifacts and hashes. These record what resolved for this Windows x64 run. A production lockfile would need an intentional version policy and platform verification.

| Command or probe | Exit | Duration | Outcome |
|---|---:|---:|---|
| `python -m venv .venv` | 0 | Recorded in export/bootstrap session | Created the dedicated interpreter and pip. |
| `.venv\Scripts\python.exe --version` and `-m pip --version` | 0 each | 0.33 s / 0.57 s | Python 3.12.10 and pip inside the workspace. |
| `python -m pip --isolated --disable-pip-version-check install --no-input --no-cache-dir --index-url https://pypi.org/simple --timeout 30 --retries 1 --report evidence/pip-resolution.json -r requirements.txt` | Original code uncaptured | 196.50 s | Full install logged a successful completion and produced resolver evidence. |
| Repeat of install with separate report | 0 | 1.63 s | Verified the same requirements against the installed set. |
| `python -m pip freeze --all` | 0 | 0.76 s | Recorded the resolved versions. |
| `python -m pip check` | 0 | 1.09 s | No broken requirements. |
| `python -B evidence/verify-imports.py` | 1 | 49.88 s | All imports and syntax checks passed. The pandas compatibility probe failed as described below. |
| `python -I -B evidence/pypi-advisories.py` | 1 | 5.66 s | All 52 lookups succeeded. Six distinct advisories applied to isolated pip. |

The initial Windows process wrapper lost exit codes for the first Python commands. The corrected wrapper captured the repeat install, version, freeze and dependency-check exit codes. The original logs and initial timings are retained.

### Imports and compatibility

- Parsed all 33 archived Python files with the isolated interpreter. The FastAPI app imported and registered 17 routes including documentation. Its lifespan was excluded, which kept RBAC DDL from running. Importing `src.config` through the API created `data/warehouse`, `logs` and `models` in the disposable copy. There was no DuckDB file.
- Imported the scheduler, stream, ML engine and builder as modules without invoking their entry points or constructors. The Streamlit entry points were deferred because module-level code opens DuckDB or constructs the ML engine. The generator's module scope creates a raw data directory and changes random seeds, so only syntax and source inspection were used for it.
- **Confirmed pandas incompatibility.** A one-row in-memory CSV inferred the date column as `str`. The branch from `src/transformation/data_cleaning.py:107` skipped conversion and the comparison at line 111 produced `TypeError: Invalid comparison between dtype=str and datetime`. This reproduced the source condition without running the cleaner or writing fixtures. [pandas string migration guidance](https://pandas.pydata.org/pandas-docs/stable/user_guide/migration-3-strings.html)
- **Scheduler startup prerequisite confirmed.** Installed APScheduler 3.11.3 uses `asyncio.get_running_loop()` in `start()`. An isolated check outside a loop returned `RuntimeError: no running event loop`. The baseline calls `start()` before entering `asyncio.run()` at `src/ingestion/batch_scheduler.py:324-333`. Actual scheduler startup was deferred.

## Python advisory results

The PyPI release-metadata lookup found 12 records representing six distinct advisories, all for isolated pip 25.0.1. No advisory record was returned for the other 51 exact resolved releases in this lookup. Build tooling exposure was established by version. Application-specific exploitability was untested. A later reproducible setup should select a supported pip version that includes the listed fixes before processing untrusted packages or indexes.

| Advisory | Severity | Affected pip | First listed fix |
|---|---|---|---|
| [CVE-2025-8869](https://github.com/advisories/GHSA-4xh5-x5gv-qwph) | Moderate | ≤25.2 | 25.3 |
| [CVE-2026-1703](https://github.com/advisories/GHSA-6vgw-5pg2-w6jp) | Low | <26.0 | 26.0 |
| [CVE-2026-3219](https://github.com/advisories/GHSA-58qw-9mgm-455v) | Moderate | ≤26.0.1 | 26.1 |
| [CVE-2026-6357](https://github.com/advisories/GHSA-jp4c-xjxw-mgf9) | Moderate | <26.1 | 26.1 |
| [CVE-2026-8643](https://github.com/advisories/GHSA-wf93-45jw-7689) | Moderate | <26.1.2 | 26.1.2 |
| [CVE-2026-13346](https://github.com/advisories/GHSA-qwm4-qh6w-59xr) | Moderate | <26.2.0 | 26.2.0 |

A separate direct-script path probe loaded five reviewed files with their main guards disabled (exit 0 in 6.41 s). The warehouse builder's delegation occurs inside `main()`. The scheduler resolved an absolute warehouse path, while the transformation builder, WebSocket simulator and directly loaded ML script used relative paths. WebSocket's module import found ML enabled. Real CLI execution remains outside this checkpoint.

## JavaScript installation and checks

The lockfile is version 3 with 425 package entries excluding the root and matches the direct manifest declarations. Next.js declares Node.js ≥20.9.0, so Node.js 24.16.0 meets its engine requirement. The README's Node.js 18 minimum is too low for this lockfile.

The first `npm ci` disabled install hooks for review. The 351 installed package manifests contained two install lifecycle hooks, for Sharp 0.34.5 and unrs-resolver 1.11.1. The reviewed code checks for native bindings or prerequisites, and both Windows x64 binding packages were present. The first review helper tried to resolve an unexported `sharp-win32-x64/package.json` through Node's module loader and stopped. Reading the manifests from disk resolved the audit helper error. A second `npm ci` with the reviewed hooks enabled succeeded.

| Direct dependencies | Installed versions |
|---|---|
| Runtime | Next.js 16.1.6, React 19.2.3, React DOM 19.2.3 |
| Development | TypeScript 5.9.3, Tailwind CSS and @tailwindcss/postcss 4.1.18, ESLint 9.39.2, eslint-config-next 16.1.6 |
| Type declarations | @types/node 20.19.33, @types/react 19.2.14, @types/react-dom 19.2.3 |

| Command | Exit | Duration | Result |
|---|---:|---:|---|
| `npm ci --ignore-scripts --no-audit --no-fund` | 0 | 57.21 s | Installed 351 packages for review. |
| `npm ci --no-audit --no-fund` | 0 | 23.07 s | Installed 351 packages with reviewed hooks. |
| `npm ls --depth=0 --json` | 0 | 0.57 s | Recorded direct versions. |
| `npm audit --json` | 1 | 47.03 s | Registry audit completed, 23 entries flagged. |
| `npm run lint` | 1 | 36.38 s | Two `no-explicit-any` errors and zero warnings. |
| `node node_modules/typescript/bin/tsc --noEmit --incremental false` | 0 | 4.11 s | TypeScript passed before build with emission and incremental metadata disabled. |
| `npm run build` | 0 | 19.75 s | Next.js/Turbopack compiled and prerendered `/` and `/_not-found`. |
| TypeScript check repeated after build | 0 | 1.27 s | Passed with the generated Next.js types present. |

The lint errors are at `frontend/src/hooks/useApi.ts:13` and `frontend/src/services/api.ts:23`. TypeScript and the Next.js build are separate checks. `frontend/src/app/layout.tsx:2` uses the Geist fonts via `next/font/google`. Their download occurs at build time. [Next.js font documentation](https://nextjs.org/docs/pages/api-reference/components/font)

The build succeeded with the backend stopped. It produced 11 `.woff2` assets and logged a cold-cache warning, with empty stderr. The successful run establishes connected build behavior. Offline build behavior was not tested.

## npm advisory results

npm reported 23 affected package entries, comprising 2 critical, 10 high, 10 moderate and 1 low. These are package counts. Some entries aggregate multiple advisory records or inherit risk from dependencies. The table gives npm's aggregate affected range and primary advisory links for the critical and high entries. The complete individual advisory IDs, ranges and severity data are in `evidence/npm-audit.stdout.txt`, with installed versions in the original frontend lockfile. Version exposure is established. Application-specific exploitability was untested, including the conditions associated with the four critical Next.js records.

| Package | Installed | Severity | Affected range reported by npm | Advisories |
|---|---|---|---|---|
| next | 16.1.6 | Critical | 9.3.4-canary.0–16.4.4 aggregate | [Windows hosting](https://github.com/advisories/GHSA-p293-qw3h-jr36), [AVIF](https://github.com/advisories/GHSA-2xp9-vwfh-vxw4), [SVG](https://github.com/advisories/GHSA-2464-fhr4-w9xw), [cache](https://github.com/advisories/GHSA-673q-mjm6-r5xr) |
| cross-spawn | 7.0.6 | Critical | 7.0.0–7.1.0 aggregate | [GHSA-ghv9-86vm-4v8m](https://github.com/advisories/GHSA-ghv9-86vm-4v8m), critical range ≥7.0.0 and <7.1.0 |
| brace-expansion | 1.1.12, 2.0.2 | High | ≤1.1.20 or 2.0.0–2.1.6 | [GHSA-qhr7-859c-m2p7](https://github.com/advisories/GHSA-qhr7-859c-m2p7) |
| browserslist | 4.28.1 | High | ≤4.28.6 | [GHSA-c83g-rgw3-j3cx](https://github.com/advisories/GHSA-c83g-rgw3-j3cx), [GHSA-73wf-gq98-2v4g](https://github.com/advisories/GHSA-73wf-gq98-2v4g) |
| flatted | 3.3.3 | High | ≤3.4.1 | [GHSA-rf6f-7fwh-wjgh](https://github.com/advisories/GHSA-rf6f-7fwh-wjgh) |
| js-yaml | 4.1.1 | High | 4.0.0–4.3.1 | [GHSA-2883-xcg3-v3hh](https://github.com/advisories/GHSA-2883-xcg3-v3hh) |
| nanoid | 3.3.11 | High | ≤3.3.17 | [GHSA-2v37-7h3g-55p8](https://github.com/advisories/GHSA-2v37-7h3g-55p8) |
| picomatch | 2.3.1, 4.0.3 | High | ≤2.3.1 or 4.0.0–4.0.3 | [GHSA-c2c7-rcm5-vvqj](https://github.com/advisories/GHSA-c2c7-rcm5-vvqj) |
| postcss | 8.4.31, 8.5.6 | High | ≤8.5.22 | [GHSA-6g55-p6wh-862q](https://github.com/advisories/GHSA-6g55-p6wh-862q), [GHSA-r28c-9q8g-f849](https://github.com/advisories/GHSA-r28c-9q8g-f849) |
| sharp | 0.34.5 | High | ≤0.35.5-rc.1 | [GHSA-f88m-g3jw-g9cj](https://github.com/advisories/GHSA-f88m-g3jw-g9cj), [GHSA-rgj7-g3m4-5g8c](https://github.com/advisories/GHSA-rgj7-g3m4-5g8c), [GHSA-wq5f-xc86-pv6w](https://github.com/advisories/GHSA-wq5f-xc86-pv6w) |
| source-map-js | 1.2.1 | High | 1.0.0–1.2.1 | [GHSA-68fv-2mgg-jv7q](https://github.com/advisories/GHSA-68fv-2mgg-jv7q) |
| zod | 4.3.6 | High | <4.6.6 | [GHSA-mrhx-c7xc-m3w5](https://github.com/advisories/GHSA-mrhx-c7xc-m3w5) |

The registry suggested Next.js 16.5.3 for the Next.js, bundled PostCSS and Sharp dependency paths. In the remediation stage, validate a supported patched release and refresh the transitive packages through their owning dependencies. Re-run lint, TypeScript, build and dependency audits on the resulting graph. The 16.x critical Next.js advisories above report ranges of ≥16.0.0 and <16.3.3 for the Windows and AVIF findings, and ≥16.0.0 through 16.4.0 for the SVG and cache findings. The installed baseline was preserved. Node.js 20 in Docker is also end-of-life. [Official Node.js release schedule](https://nodejs.org/en/about/previous-releases)

## Fresh-install readiness

| Setup area | Finding |
|---|---|
| Windows commands | Run commands from the repository root where documented. Use `.venv\Scripts\python.exe -m pip` and `.venv\Scripts\python.exe -m uvicorn` on Windows. `npm.cmd` avoids PowerShell script-policy issues. `venv\Scripts\Activate.ps1` is PowerShell syntax if using activation. Use `curl.exe` for the documented curl switches. |
| POSIX commands | `source venv/bin/activate` and `nohup ... &` are POSIX instructions. The latter does not describe native Windows service management. |
| Data order | The README goes from generation directly to warehouse construction. `src/transformation/build_schema.py:43` needs `data/raw/transactions_cleaned.parquet`. The sample dataset README documents generator → cleaner → builder. This checkpoint reproduced the pandas failure in the cleaner's date logic. |
| Warehouse assumptions | A fresh export and Compose volume have no DuckDB database. ML training and dashboard data require loaded tables. API import can succeed without the warehouse, and its fixed `/health` response cannot verify readiness. |
| Environment | No private variable was necessary for package installation, backend import or type checking. The API reads `RETAILOS_API_KEYS` from the process environment with a demo fallback, and the frontend resolves `NEXT_PUBLIC_API_URL` and `NEXT_PUBLIC_API_KEY` at build time. The Python app does not load `.env` automatically. `DB_PATH` is computed or hardcoded. `WS_HOST` and `WS_PORT` are declared but the current streaming launcher uses constructor defaults. |
| RBAC and scheduler | The README attributes view creation to the warehouse builder. Views are created by the API lifespan or standalone SQL utility. The APScheduler check established a running-loop prerequisite that the baseline launcher does not satisfy. |

## Evidence and resource use

The final workspace contained 1,237.7 MiB (about 1.21 GiB). The virtual environment used 663.2 MiB, `node_modules` 381.5 MiB, `.next` 5.3 MiB and the npm cache 186.0 MiB. The cache is included in the 187.0 MiB evidence total. These are logical file sizes. Final free space was 113,910,648,832 bytes (106.09 GiB), above the stop threshold. The final workspace check took 7.24 s, confirmed all 86 exported files matched the archive byte-for-byte and found zero warehouse files.

All evidence is under `C:\Users\jimk7\Desktop\Projects\DevspaceHackathon\RetailOS-runtime-audit\evidence`.

| Evidence | Files |
|---|---|
| Environment and export | `environment.txt`, `source.zip`, `final-workspace.stdout.txt` |
| Timing, exit status and reproduction | `commands.tsv`, `run-checks.ps1`, per-command `.stdout.txt` and `.stderr.txt` |
| Python dependencies and verification | `pip-install.stdout.txt`, `pip-resolution.json`, `pip-freeze-verified.stdout.txt`, `pip-check-verified.stdout.txt`, `verify-imports.py`, `verify-entrypoints.py` and their logs |
| Python security | `pypi-advisories.py`, `pypi-advisories.json` |
| JavaScript installation and security | `review-lifecycle.cjs`, `npm-lifecycle-review.txt`, `npm-ci.stdout.txt`, `npm-ls.stdout.txt`, `npm-audit.stdout.txt` |
| Frontend verification | `lint.stdout.txt`, `typescript.stdout.txt`, `build.stdout.txt`, `build.stderr.txt`, `typescript-post-build.stdout.txt` |

## Scope, Git and next checkpoint

All runtime execution used the local baseline export. The original repository changes consist of `AGENTS.md`, the status document, the Stage 0D record and this verification report. Git checks used `git status`, `git rev-parse`, `git diff --cached --check` and baseline diffs. Each document was staged and committed independently. The tag and baseline application files are preserved. Full data generation, warehouse initialization, services, dashboards, application tests, model training and real notifications were deferred. No repository refs were fetched or pushed.

Stage 0E.2 should use a tiny synthetic fixture in this workspace to verify fresh bootstrap, cleaner failure and row reconciliation before attempting a full data generation run. Record the unchanged baseline's behavior first. If pandas blocks the full path, use a separately documented fixture containing the expected cleaned Parquet solely to verify warehouse loading, keys and row counts. Treat any dependency or code correction as a separate authorized change. Stage 0E.2 remains pending.
