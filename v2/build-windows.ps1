$ErrorActionPreference = 'Stop'

if (-not [Environment]::Is64BitOperatingSystem -or (node -p 'process.arch') -ne 'x64') {
    throw 'Build RetailOS from Windows x64 with the x64 Node.js toolchain.'
}

function New-RetailOSIcon([string]$Destination) {
    Add-Type -AssemblyName System.Drawing
    [xml]$logo = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'ui/src/retailos-logo.svg') -Raw
    $frames = foreach ($size in @(16, 24, 32, 48, 64, 128, 256)) {
        $bitmap = [Drawing.Bitmap]::new($size, $size)
        $canvas = [Drawing.Graphics]::FromImage($bitmap)
        $pixels = [IO.MemoryStream]::new()
        try {
            $canvas.SmoothingMode = [Drawing.Drawing2D.SmoothingMode]::AntiAlias
            $canvas.ScaleTransform($size / 64.0, $size / 64.0)
            foreach ($shape in $logo.DocumentElement.ChildNodes) {
                $brush = [Drawing.SolidBrush]::new([Drawing.ColorTranslator]::FromHtml($shape.fill))
                try {
                    switch ($shape.LocalName) {
                        'rect' {
                            $outline = [Drawing.Drawing2D.GraphicsPath]::new()
                            $diameter = 2 * [int]$shape.rx
                            $edge = [int]$shape.width - $diameter
                            try {
                                $outline.AddArc(0, 0, $diameter, $diameter, 180, 90)
                                $outline.AddArc($edge, 0, $diameter, $diameter, 270, 90)
                                $outline.AddArc($edge, $edge, $diameter, $diameter, 0, 90)
                                $outline.AddArc(0, $edge, $diameter, $diameter, 90, 90)
                                $outline.CloseFigure()
                                $canvas.FillPath($brush, $outline)
                            } finally { $outline.Dispose() }
                        }
                        'polygon' {
                            $points = foreach ($pair in ($shape.points -split ' ')) {
                                $coordinate = $pair.Split(',')
                                [Drawing.Point]::new([int]$coordinate[0], [int]$coordinate[1])
                            }
                            $canvas.FillPolygon($brush, [Drawing.Point[]]$points)
                        }
                        'circle' {
                            $r = [int]$shape.r
                            $canvas.FillEllipse($brush, ([int]$shape.cx - $r), ([int]$shape.cy - $r), (2 * $r), (2 * $r))
                        }
                        default { throw 'Unexpected shape in the RetailOS logo' }
                    }
                } finally { $brush.Dispose() }
            }
            $bitmap.Save($pixels, [Drawing.Imaging.ImageFormat]::Png)
            [pscustomobject]@{ Size = ($size % 256); Png = $pixels.ToArray() }
        } finally {
            $pixels.Dispose()
            $canvas.Dispose()
            $bitmap.Dispose()
        }
    }
    $icon = [IO.BinaryWriter]::new([IO.File]::Open($Destination, [IO.FileMode]::CreateNew))
    try {
        $icon.Write([uint16]0)
        $icon.Write([uint16]1)
        $icon.Write([uint16]$frames.Count)
        $offset = 6 + 16 * $frames.Count
        foreach ($frame in $frames) {
            $icon.Write([byte[]]@($frame.Size, $frame.Size, 0, 0, 1, 0, 32, 0))
            $icon.Write([int]$frame.Png.Length)
            $icon.Write([int]$offset)
            $offset += $frame.Png.Length
        }
        foreach ($frame in $frames) { $icon.Write([byte[]]$frame.Png) }
    } finally { $icon.Dispose() }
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
