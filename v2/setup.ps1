$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    if (-not (Test-Path '.venv/Scripts/python.exe')) {
        python -m venv .venv
        if ($LASTEXITCODE) { throw 'Creating the local Python environment failed.' }
    }
    $python = '.\.venv\Scripts\python.exe'
    & $python -m pip --isolated --disable-pip-version-check install --only-binary=:all: --index-url https://pypi.org/simple --cache-dir .cache/pip pip==26.3.1
    if ($LASTEXITCODE) { throw 'Installing the pinned local pip failed.' }
    & $python -m pip --isolated --disable-pip-version-check install --only-binary=:all: --index-url https://pypi.org/simple --cache-dir .cache/pip -r backend/requirements.lock
    if ($LASTEXITCODE) { throw 'Installing backend dependencies failed.' }
    & $python -m pip check
    if ($LASTEXITCODE) { throw 'The Python dependency check failed.' }
    npm.cmd ci --ignore-scripts --no-audit --no-fund --cache=.cache/npm
    if ($LASTEXITCODE) { throw 'Installing the locked frontend dependencies failed.' }
    $previousCache = $env:electron_config_cache
    try {
        $env:electron_config_cache = Join-Path $PSScriptRoot '.cache/electron'
        node node_modules/electron/install.js
        if ($LASTEXITCODE) { throw 'Installing the local Electron runtime failed.' }
    } finally {
        $env:electron_config_cache = $previousCache
    }
    npm.cmd run build
    if ($LASTEXITCODE) { throw 'Compiling the workspace failed.' }
} finally {
    Pop-Location
}
