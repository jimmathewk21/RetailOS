# Stage P2 repository consolidation

The branch started clean and synchronized at `b91e10c3405b3ca197931d601fd65834198b9dba`. Stage P2 removes the superseded hackathon implementation from the current product tree. The application remains under `v2/`.

## Removal manifest

| Tracked paths removed | Reason |
| --- | --- |
| `src/` | Original Python API, ingestion, warehouse, dashboards, and forecasting. The current application uses `v2/backend/`. |
| `frontend/` | Original Next.js dashboard, assets, and dependency lock. The active React and Vite renderer uses `v2/ui/` and `v2/package-lock.json`. |
| `dashboards/`, `architecture/` | Original Streamlit workbenches and their ML diagnostic. |
| `Dockerfile.backend`, `Dockerfile.frontend`, `docker-compose.yml`, `.dockerignore`, `.env.example`, `requirements.txt` | Container, configuration and dependency files for the original application. The desktop app uses its own launch configuration, locked dependencies and Windows packager under `v2/`. |
| `smoke_test_api.py`, `test_kpi_queries.py`, `test_schema_manager.py` | Diagnostics for the archived API, warehouse and schema manager. Active regression tests remain under `v2/tests/` and `v2/desktop/`. |

The cleanup removed 64 tracked files. It retained the full `v2/` tree, including migrations, recovery, tests, locks, branding, and launcher and installer scripts. `docs/` keeps the development and release records, historical architecture and original sample data. Root documentation, Git rules and contributor attribution remain. Git retains the original implementations under their historical commits and tags. Use the [historical guide](../HACKATHON_README.md) from a matching historical checkout. Local databases, credentials, installer artifacts and prior qualification evidence remain outside the removal scope.

## Verification and installer impact

The active source and release paths have no references to the retired root application. The Windows build runs from `v2/`, copies its backend and compiled renderer into its staging directory, and packages its own Electron entry points, runtime dependencies, logo and NSIS options. All 117 tracked `v2/` paths match Stage P. SHA-256 comparisons against the RC2 staging directory matched 53 Python sources and all five production renderer files. Cleanup leaves the RC2 installer inputs and packaged runtime unchanged. No rebuild is required.

The RC2 artifact is `v2/release-builds/20261228-221803-bf7c3165/artifacts/RetailOS-Setup-2.1.0-rc.2-x64.exe`, 152,301,386 bytes, unsigned. Its verified SHA-256 is `605c79ed39659599fc41ddf8d30adc389edde579d6070c4a9b48480117ce33a1`. RC2 packaged runtime evidence remains valid. Actual installation, both checkbox paths, unelevated launch and uninstallation with data preservation remain pending in the temporary `RetailOSTest` profile. Use the [Stage P installed verification commands](STAGE_P.md#qualification). RC1 remains the qualified fallback and its checksum was reverified.

Run the application checks from `v2`.

```powershell
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
npm.cmd ls --depth=0
npm.cmd run build
npm.cmd run test:desktop
npm.cmd run test:desktop -- --network-only
```

The Python and npm dependency checks and production renderer build passed. The full backend suite passed 53 tests in 219.562 seconds. All seven Standalone launches passed across the three retail launches and four synthetic launches. The first synthetic attempt hit the smoke runner's timeout while the backend suite was running. The focused retry (`npm.cmd run test:desktop -- --synthetic-only`) passed after the backend exited, followed by all four network launches. Logs are in `v2/.cache/p2-*.log`.

## Owner publication commands

Run from the repository root after owner review. The final development archive points to the reviewed P2 tip. The other archive targets were verified against the original branches or peeled tag. Capture the current refs before publishing and review any unexpected remote changes.

```powershell
git fetch origin
if (git status --porcelain) { throw 'Start from a clean working tree' }
$final = git rev-parse retailos-final-polish
git log -1 --format='%H %s' $final
$archives = [ordered]@{
    'archive/hackathon' = '18c919f1eaa9525678d90260af0f70e568f66400'
    'archive/legacy-deployment' = '9e0db464a81f8a3166a7d1f52f50dd689a4bfd00'
    'archive/legacy-dashboard' = '8d9ba06e3f2d19c62079be0abf3675cb168ce47e'
    'archive/v2.0' = '18e5d103a7864e5b2caefe641a86e192a4a1e7da'
    'archive/standalone' = '7d87749be409c7282db4b9dc53ae0e2b907dbc59'
    'archive/network-rc1' = 'a85ec502e86a77a578a3168f1123e14149a72cc9'
    'archive/final-development' = $final
}
git ls-remote --heads origin
git ls-remote --tags origin 'refs/tags/retailos-v2-baseline*' 'refs/tags/v2.0.0*'
$refspecs = @($archives.GetEnumerator() | ForEach-Object { "$($_.Value):refs/heads/$($_.Key)" })
git push --atomic origin @refspecs 'retailos-final-polish:refs/heads/retailos-final-polish'
if ($LASTEXITCODE) { throw 'Archive publication failed' }
$remote = @(git ls-remote --heads origin 'refs/heads/archive/*' 'refs/heads/retailos-final-polish')
if ($LASTEXITCODE) { throw 'Could not read origin refs' }
foreach ($entry in $archives.GetEnumerator()) {
    if ($remote -notcontains "$($entry.Value)`trefs/heads/$($entry.Key)") { throw "Archive mismatch for $($entry.Key)" }
}
if ($remote -notcontains "$final`trefs/heads/retailos-final-polish") { throw 'Published development tip differs' }
```

Once the refs match and acceptance is confirmed, make one normal merge of `retailos-final-polish` into `main`. This preserves the development commits and their attribution. For protected `main`, use a pull request and choose **Create a merge commit**. The following commands apply if the owner can merge directly.

```powershell
if (git status --porcelain) { throw 'Start from a clean working tree' }
git switch main
git pull --ff-only origin main
git merge-base --is-ancestor HEAD $final
if ($LASTEXITCODE) { throw 'Review new changes on main before merging' }
git merge --no-ff $final
if ($LASTEXITCODE) { throw 'Review the merge before publishing' }
git push origin main
```

Before considering any redundant branch names, confirm the merged tree, ancestry, tags and every published archive target. Repeat the archive comparison above and run the following checks.

```powershell
git fetch origin
git merge-base --is-ancestor $final origin/main
if ($LASTEXITCODE) { throw 'Development history is missing from main' }
git diff --exit-code $final origin/main
if ($LASTEXITCODE) { throw 'The merged tree differs from the reviewed development tree' }
git ls-remote --symref origin HEAD
git ls-remote --tags origin 'refs/tags/retailos-v2-baseline*' 'refs/tags/v2.0.0*'
```

Keep `main` as the default branch. Branch removal is outside this checkpoint. The P2 checkpoint hash is recorded in the commit that adds this report. Read it with `git log -1 --diff-filter=A --format='%H %s' -- docs/development/STAGE_P2.md`. Check the working tree with `git status --short --branch`.
