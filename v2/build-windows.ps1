$ErrorActionPreference = 'Stop'

if (-not [Environment]::Is64BitOperatingSystem -or (node -p 'process.arch') -ne 'x64') {
    throw 'Build RetailOS from Windows x64 with the x64 Node.js toolchain.'
}

function New-RetailOSIcon([string]$Destination) {
    Add-Type -AssemblyName System.Drawing
    $bitmap = [Drawing.Bitmap]::new(256, 256)
    $canvas = [Drawing.Graphics]::FromImage($bitmap)
    $pixels = [IO.MemoryStream]::new()
    $font = [Drawing.Font]::new('Segoe UI', 154, [Drawing.FontStyle]::Bold, [Drawing.GraphicsUnit]::Pixel)
    $alignment = [Drawing.StringFormat]::new()
    try {
        $canvas.Clear([Drawing.Color]::FromArgb(21, 65, 51))
        $canvas.TextRenderingHint = [Drawing.Text.TextRenderingHint]::AntiAliasGridFit
        $alignment.Alignment = [Drawing.StringAlignment]::Center
        $alignment.LineAlignment = [Drawing.StringAlignment]::Center
        $canvas.DrawString('R', $font, [Drawing.Brushes]::White,
            [Drawing.RectangleF]::new(0, 0, 256, 256), $alignment)
        $bitmap.Save($pixels, [Drawing.Imaging.ImageFormat]::Png)
        $icon = [IO.BinaryWriter]::new([IO.File]::Open($Destination, [IO.FileMode]::CreateNew))
        try {
            # ICO header and one 256x256 PNG entry.
            $icon.Write([byte[]]@(0, 0, 1, 0, 1, 0, 0, 0, 0, 0, 1, 0, 32, 0))
            $icon.Write([int]$pixels.Length)
            $icon.Write([int]22)
            $icon.Write($pixels.ToArray())
        } finally { $icon.Dispose() }
    } finally {
        $alignment.Dispose()
        $font.Dispose()
        $pixels.Dispose()
        $canvas.Dispose()
        $bitmap.Dispose()
    }
}

$pythonVersion = '3.14.11'
$pythonHash = '52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964'
$runName = (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + [Guid]::NewGuid().ToString('N').Substring(0, 8)
$runDirectory = Join-Path $PSScriptRoot "release-builds/$runName"
$runtime = Join-Path $runDirectory 'runtime'
$pythonDirectory = Join-Path $runtime 'python'
$previousRun = $env:RETAILOS_BUILD_RUN
$previousBuilderCache = $env:ELECTRON_BUILDER_CACHE
$previousCompression = $env:ELECTRON_BUILDER_COMPRESSION_LEVEL

Push-Location $PSScriptRoot
$buildTimer = [Diagnostics.Stopwatch]::StartNew()
try {
    $builderPython = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
    if (-not (Test-Path -LiteralPath $builderPython) -or
        -not (Test-Path -LiteralPath 'node_modules/electron/dist/electron.exe')) {
        throw 'Run setup.ps1 before building the Windows installer.'
    }
    npm.cmd run build
    if ($LASTEXITCODE) { throw 'The production renderer build failed.' }

    New-Item -ItemType Directory -Path $pythonDirectory, (Join-Path $runtime 'backend'),
        (Join-Path $runtime 'ui/dist') | Out-Null
    $cache = Join-Path $PSScriptRoot '.cache'
    New-Item -ItemType Directory -Path $cache -Force | Out-Null
    $pythonZip = Join-Path $cache "python-$pythonVersion-embed-amd64.zip"
    if (-not (Test-Path -LiteralPath $pythonZip)) {
        $download = Join-Path $runDirectory 'python-download.zip'
        $parameters = @{
            Uri = "https://www.python.org/ftp/python/$pythonVersion/python-$pythonVersion-embed-amd64.zip"
            OutFile = $download
            TimeoutSec = 120
            UseBasicParsing = $true
        }
        Invoke-WebRequest @parameters
        if ((Get-FileHash -LiteralPath $download -Algorithm SHA256).Hash -ne $pythonHash) {
            throw 'The downloaded Python archive failed SHA-256 verification.'
        }
        Move-Item -LiteralPath $download -Destination $pythonZip
    }
    if ((Get-FileHash -LiteralPath $pythonZip -Algorithm SHA256).Hash -ne $pythonHash) {
        throw "The cached Python archive failed SHA-256 verification. Replace $pythonZip with the official archive."
    }
    Expand-Archive -LiteralPath $pythonZip -DestinationPath $pythonDirectory
    Set-Content -LiteralPath (Join-Path $pythonDirectory 'python314._pth') -Encoding ascii -Value @(
        'python314.zip', '.', '..', '../packages'
    )

    $pipArguments = @(
        '-m', 'pip', '--isolated', '--disable-pip-version-check', 'install',
        '--index-url', 'https://pypi.org/simple', '--cache-dir', '.cache/pip', '--only-binary=:all:',
        '--platform', 'win_amd64', '--python-version', '3.14', '--implementation', 'cp', '--abi', 'cp314',
        '--ignore-installed', '--no-compile', '--target', (Join-Path $runtime 'packages'), '-r', 'backend/requirements.lock'
    )
    & $builderPython @pipArguments
    if ($LASTEXITCODE) { throw 'Installing the locked Windows backend wheels failed.' }
    Get-ChildItem -LiteralPath backend -Filter '*.py' -File |
        Copy-Item -Destination (Join-Path $runtime 'backend')
    Copy-Item -Path 'ui/dist/*' -Destination (Join-Path $runtime 'ui/dist') -Recurse
    & (Join-Path $pythonDirectory 'python.exe') -B -c 'import backend.app, duckdb, sqlite3, argon2'
    if ($LASTEXITCODE) { throw 'The bundled Python runtime could not import its backend.' }

    New-RetailOSIcon (Join-Path $runDirectory 'retailos.ico')
    $env:RETAILOS_BUILD_RUN = $runDirectory
    $env:ELECTRON_BUILDER_CACHE = Join-Path $cache 'electron-builder'
    $env:ELECTRON_BUILDER_COMPRESSION_LEVEL = '3'
    & .\node_modules\.bin\electron-builder.cmd --config electron-builder.cjs --win nsis --x64 --publish never
    if ($LASTEXITCODE) { throw 'Building the Windows installer failed.' }

    $installer = Get-ChildItem -LiteralPath (Join-Path $runDirectory 'artifacts') -Filter 'RetailOS-Setup-*.exe'
    if (@($installer).Count -ne 1) { throw 'The build did not produce exactly one installer.' }
    [pscustomobject]@{
        Path = $installer.FullName
        Version = (Get-Content -LiteralPath 'package.json' -Raw | ConvertFrom-Json).version
        BuildSeconds = [Math]::Round($buildTimer.Elapsed.TotalSeconds, 3)
        Bytes = $installer.Length
        SHA256 = (Get-FileHash -LiteralPath $installer.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
        Signature = [string](Get-AuthenticodeSignature -LiteralPath $installer.FullName).Status
    } | ConvertTo-Json | Tee-Object -FilePath (Join-Path $runDirectory 'installer.json')
} finally {
    $env:RETAILOS_BUILD_RUN = $previousRun
    $env:ELECTRON_BUILDER_CACHE = $previousBuilderCache
    $env:ELECTRON_BUILDER_COMPRESSION_LEVEL = $previousCompression
    Pop-Location
}
