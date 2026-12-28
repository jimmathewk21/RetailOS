[CmdletBinding(DefaultParameterSetName = 'Executable')]
param(
    [Parameter(Mandatory, ParameterSetName = 'Executable')] [string]$Executable,
    [Parameter(Mandatory, ParameterSetName = 'Installer')] [string]$Installer,
    [switch]$MeasureBusiness,
    [switch]$Preview,
    [switch]$MeasureNetwork,
    [switch]$NetworkOnly
)

$ErrorActionPreference = 'Stop'
if ($NetworkOnly -and (-not $Preview -or -not $MeasureNetwork -or $MeasureBusiness)) {
    throw 'NetworkOnly requires Preview and MeasureNetwork, and excludes MeasureBusiness.'
}
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes

$testName = 'smoke caf' + [char]0x00e9 + ' ' + [Guid]::NewGuid().ToString('N').Substring(0, 8)
$work = Join-Path $PSScriptRoot "release-builds/$testName"
$data = Join-Path $work 'workspace data'
New-Item -ItemType Directory -Path $work | Out-Null
$installed = $false
$productDisplayName = if ($Preview) { 'RetailOS Preview' } else { 'RetailOS' }
if ($Installer) {
    $Installer = (Resolve-Path -LiteralPath $Installer).Path
    if ($Preview -and (Get-Item -LiteralPath $Installer).VersionInfo.ProductName -ne $productDisplayName) {
        throw 'The selected installer is not registered as RetailOS Preview in its version metadata.'
    }
    $installRegistries = @(
        'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*',
        'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*',
        'HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*'
    )
    $existing = Get-ItemProperty -Path $installRegistries -ErrorAction SilentlyContinue |
        Where-Object { $_.DisplayName -eq $productDisplayName -or $_.DisplayName -like "$productDisplayName *" }
    $programs = [Environment]::GetFolderPath([Environment+SpecialFolder]::Programs)
    $shortcut = Join-Path $programs "$productDisplayName.lnk"
    $desktopShortcut = Join-Path ([Environment]::GetFolderPath('DesktopDirectory')) "$productDisplayName.lnk"
    if ($existing -or (Test-Path -LiteralPath $shortcut) -or (Test-Path -LiteralPath $desktopShortcut)) {
        throw 'An existing RetailOS installation or shortcut prevents a safe isolated installer test.'
    }
    $destination = Join-Path $work 'RetailOS installed'
    $installerProcess = Start-Process -FilePath $Installer -ArgumentList "/S /D=$destination" -WindowStyle Hidden -PassThru
    if (-not $installerProcess.WaitForExit(180000) -or $installerProcess.ExitCode -ne 0) {
        throw 'The isolated Windows installer did not complete successfully.'
    }
    $Executable = Join-Path $destination 'RetailOS.exe'
    if (-not (Test-Path -LiteralPath $shortcut)) { throw 'The installer did not create its Start Menu shortcut.' }
    $installed = $true
}

$Executable = (Resolve-Path -LiteralPath $Executable).Path
$appDirectory = Split-Path -Parent $Executable
$python = Join-Path $appDirectory 'resources/runtime/python/python.exe'
if (-not (Test-Path -LiteralPath $python) -or
    -not (Test-Path -LiteralPath (Join-Path $appDirectory 'resources/app.asar'))) {
    throw 'Supply the packaged RetailOS executable.'
}

$log = Join-Path $data 'desktop-profile/desktop.log'
$password = [Guid]::NewGuid().ToString('N')
$setupSecret = [Guid]::NewGuid().ToString('N')
$requiresSetup = Test-Path -LiteralPath (Join-Path $appDirectory 'resources/runtime/backend/owner_setup.py')

function Initialize-FixtureOwner([string]$path, [string]$mode) {
    New-Item -ItemType Directory -Path $path -Force | Out-Null
    $provision = @'
import sys
from pathlib import Path
from backend.owner_setup import write_verifier
write_verifier(Path(sys.argv[1]), sys.argv[2], sys.stdin.read().strip())
'@
    $setupSecret | & $python -B -c $provision $path $mode
    if ($LASTEXITCODE -ne 0) { throw 'Could not provision the disposable owner setup verifier.' }
}

function Wait-Value([string]$Label, [scriptblock]$Read, [int]$Seconds = 25) {
    $timer = [Diagnostics.Stopwatch]::StartNew()
    while ($timer.Elapsed.TotalSeconds -lt $Seconds) {
        $value = & $Read
        if ($value) { return $value }
        Start-Sleep -Milliseconds 100
    }
    throw "Timed out waiting for $Label."
}

function Find-Element($Window, [string]$Name, $ControlType, [switch]$Last) {
    $byName = [Windows.Automation.PropertyCondition]::new([Windows.Automation.AutomationElement]::NameProperty, $Name)
    $byType = [Windows.Automation.PropertyCondition]::new([Windows.Automation.AutomationElement]::ControlTypeProperty, $ControlType)
    $condition = [Windows.Automation.AndCondition]::new($byName, $byType)
    if ($Last) {
        $matches = $Window.FindAll([Windows.Automation.TreeScope]::Descendants, $condition)
        if ($matches.Count) { return $matches[$matches.Count - 1] }
        return
    }
    $Window.FindFirst([Windows.Automation.TreeScope]::Descendants, $condition)
}

function Set-Field($Window, [string]$Name, [string]$Value) {
    $field = Wait-Value $Name {
        $inputField = Find-Element $Window $Name ([Windows.Automation.ControlType]::Edit) -Last
        if ($inputField) { return $inputField }
        Find-Element $Window $Name ([Windows.Automation.ControlType]::Spinner)
    }
    $pattern = $null
    if ($field.TryGetCurrentPattern([Windows.Automation.ValuePattern]::Pattern, [ref]$pattern)) {
        $pattern.SetValue($Value)
    } else {
        $field.GetCurrentPattern([Windows.Automation.RangeValuePattern]::Pattern).SetValue(
            [double]::Parse($Value, [Globalization.CultureInfo]::InvariantCulture))
    }
}

function Press-Button($Window, [string]$Name) {
    $button = Wait-Value $Name {
        $candidate = Find-Element $Window $Name ([Windows.Automation.ControlType]::Button)
        if ($candidate -and $candidate.Current.IsEnabled) { $candidate }
    }
    $button.GetCurrentPattern([Windows.Automation.InvokePattern]::Pattern).Invoke()
}

function Assert-Closed([int]$Port) {
    $socket = [Net.Sockets.TcpClient]::new()
    try {
        $socket.Connect('127.0.0.1', $Port)
        throw "RetailOS left listener $Port open."
    } catch [Net.Sockets.SocketException] {
        if ($_.Exception.SocketErrorCode -ne [Net.Sockets.SocketError]::ConnectionRefused) { throw }
    } finally { $socket.Dispose() }
}

function Measure-Business($Window) {
    Press-Button $Window 'Analytics'
    Press-Button $Window 'Load analytics demo'
    Wait-Value 'analytics seed result' {
        Find-Element $Window 'Synthetic analytics data loaded. Publish to view it.' ([Windows.Automation.ControlType]::Text)
    } | Out-Null
    $analytics = [Diagnostics.Stopwatch]::StartNew()
    Press-Button $Window 'Publish analytics'
    Wait-Value 'analytics report' {
        Find-Element $Window 'Market baskets' ([Windows.Automation.ControlType]::Button)
    } | Out-Null
    $analyticsMs = $analytics.ElapsedMilliseconds

    Press-Button $Window 'AI'
    Press-Button $Window 'Load predictive demo'
    Wait-Value 'predictive seed result' {
        Find-Element $Window 'Predictive demo loaded. Publish the warehouse before training.' ([Windows.Automation.ControlType]::Text)
    } | Out-Null
    $publish = [Diagnostics.Stopwatch]::StartNew()
    Press-Button $Window 'Publish predictive source'
    Wait-Value 'predictive publication' {
        Find-Element $Window 'Warehouse publication checked.' ([Windows.Automation.ControlType]::Text)
    } | Out-Null
    $publishMs = $publish.ElapsedMilliseconds
    $train = [Diagnostics.Stopwatch]::StartNew()
    Press-Button $Window 'Train models'
    Wait-Value 'trained Coast series' {
        Find-Element $Window 'View predictions for ML Demo Tea at ML Demo Coast' ([Windows.Automation.ControlType]::Button)
    } | Out-Null
    if ($Preview) {
        Press-Button $Window 'Decision Centre'
        Press-Button $Window 'Intelligence'
        Press-Button $Window 'Evaluate intelligence now'
        Wait-Value 'evaluated decision' { Find-Like $Window '^Revenue anomaly' } | Out-Null
        Press-Button $Window 'WhatsApp'
        Choose-Option $Window 'Simulation Store' 'Demo Market'
        Press-Button $Window 'Run notification simulation'
        Wait-Value 'local simulation history' {
            Find-Element $Window 'Simulation sample' ([Windows.Automation.ControlType]::Button)
        } | Out-Null
        Wait-Value 'local simulation confirmation' { Find-Like $Window '^Simulation recorded\. No external delivery\.$' } | Out-Null
        Save-Evidence $Window 'installed-whatsapp'
    }
    [pscustomobject]@{
        PublishAndRenderAnalyticsMs = $analyticsMs
        PublishPredictiveSourceMs = $publishMs
        TrainAndRenderMs = $train.ElapsedMilliseconds
    }
}

function Test-Launch([bool]$Fresh) {
    if ($Fresh -and $requiresSetup) { Initialize-FixtureOwner $data 'standalone' }
    $startInfo = [Diagnostics.ProcessStartInfo]::new($Executable, '--force-renderer-accessibility')
    $startInfo.WorkingDirectory = $work
    $startInfo.UseShellExecute = $false
    $startInfo.WindowStyle = [Diagnostics.ProcessWindowStyle]::Hidden
    $startInfo.EnvironmentVariables['RETAILOS_DATA_DIR'] = $data
    $startInfo.EnvironmentVariables['RETAILOS_MODE'] = 'standalone'
    $startInfo.EnvironmentVariables.Remove('RETAILOS_WHATSAPP_LIVE')
    $startInfo.EnvironmentVariables['PATH'] = "$env:SystemRoot\System32;$env:SystemRoot"
    $startInfo.EnvironmentVariables['PYTHONHOME'] = Join-Path $work 'nonexistent'
    $startInfo.EnvironmentVariables['PYTHONPATH'] = Join-Path $work 'nonexistent'
    $before = if (Test-Path -LiteralPath $log) { @(Get-Content -LiteralPath $log).Count } else { 0 }
    $timer = [Diagnostics.Stopwatch]::StartNew()
    $process = [Diagnostics.Process]::Start($startInfo)
    try {
        $listen = Wait-Value 'packaged backend readiness' {
            if ($process.HasExited) { throw "RetailOS exited with code $($process.ExitCode)." }
            if (Test-Path -LiteralPath $log) {
                Get-Content -LiteralPath $log | Select-Object -Skip $before |
                    ForEach-Object { ConvertFrom-Json $_ } | Where-Object event -eq 'backend.listening'
            }
        }
        $readyMs = $timer.ElapsedMilliseconds
        $ready = Invoke-RestMethod "http://127.0.0.1:$($listen.port)/api/ready" -TimeoutSec 5
        if ($ready.status -ne 'ready' -or ($Preview -and $ready.schema_version -ne 13) -or
            $ready.schema_version -lt 8) { throw 'Packaged backend is not ready.' }
        $backend = Get-CimInstance Win32_Process -Filter "ParentProcessId=$($process.Id) AND Name='python.exe'"
        if ($backend.ExecutablePath -ne $python) { throw 'The development Python interpreter was used.' }
        $window = Wait-Value 'RetailOS window' {
            $process.Refresh()
            if ($process.MainWindowHandle -ne 0) {
                [Windows.Automation.AutomationElement]::FromHandle($process.MainWindowHandle)
            }
        }
        $windowMs = $timer.ElapsedMilliseconds
        if ($Fresh) {
            $second = [Diagnostics.Process]::Start($startInfo)
            try {
                if (-not $second.WaitForExit(8000) -or $second.ExitCode -ne 0) {
                    throw 'A second packaged instance did not hand off to the workspace owner.'
                }
                if ((Get-CimInstance Win32_Process -Filter "ParentProcessId=$($process.Id) AND Name='python.exe'").ProcessId -ne $backend.ProcessId) {
                    throw 'The second invocation changed the running backend.'
                }
            } finally { $second.Dispose() }
        }
        Set-Field $window 'Username' 'packaged-owner'
        Set-Field $window 'Password' $password
        if ($Fresh) {
            if ($requiresSetup) {
                Set-Field $window 'Owner setup code' 'wrong-fixture-code'
                Press-Button $window 'Create owner account'
                Wait-Value 'incorrect owner setup code rejected' { Find-Like $window '^Owner setup code was rejected\.' } | Out-Null
                Set-Field $window 'Owner setup code' $setupSecret
            }
            Press-Button $window 'Create owner account'
        }
        else { Press-Button $window 'Sign in' }
        Wait-Value 'signed-in overview' { Find-Element $window 'Check connection' ([Windows.Automation.ControlType]::Button) } | Out-Null
        if ($Fresh) {
            Press-Button $window 'Load demonstration data'
            Wait-Value 'persisted retail fixture' {
                Find-Element $window 'Demonstration data added.' ([Windows.Automation.ControlType]::Text)
            } | Out-Null
        } else {
            Press-Button $window 'Products'
            Wait-Value 'restored retail fixture' {
                Find-Element $window 'Edit Demo Assam Tea' ([Windows.Automation.ControlType]::Button)
            } | Out-Null
        }
        $business = if ($Fresh -and $MeasureBusiness) { Measure-Business $window }
        $childIds = @(Get-CimInstance Win32_Process -Filter "ParentProcessId=$($process.Id)" |
            Select-Object -ExpandProperty ProcessId)
        $memory = (Get-Process -Id (@($process.Id) + $childIds) -ErrorAction SilentlyContinue |
            Measure-Object -Property WorkingSet64 -Sum).Sum
        $shutdown = [Diagnostics.Stopwatch]::StartNew()
        if (-not $process.CloseMainWindow() -or -not $process.WaitForExit(15000)) {
            throw 'The packaged application did not shut down cleanly.'
        }
        Assert-Closed $listen.port
        if ($process.ExitCode -ne 0) { throw "RetailOS exited with code $($process.ExitCode)." }
        $closed = Get-Content -LiteralPath $log | Select-Object -Skip $before |
            ForEach-Object { ConvertFrom-Json $_ } | Where-Object event -eq 'backend.closed'
        if ($null -eq $closed -or $closed.code -ne 0) { throw 'The bundled backend did not shut down cleanly.' }
        [pscustomobject]@{
            ReadyMs = $readyMs
            WindowMs = $windowMs
            WorkingSetBytes = $memory
            ShutdownMs = $shutdown.ElapsedMilliseconds
            PortReleased = $true
            Business = $business
        }
    } finally {
        if (-not $process.HasExited) {
            $null = $process.CloseMainWindow()
            if (-not $process.WaitForExit(10000)) { $process.Kill() }
        }
        $process.Dispose()
    }
}

$bytes = (Get-ChildItem -LiteralPath $appDirectory -File -Recurse | Measure-Object -Property Length -Sum).Sum
. (Join-Path $PSScriptRoot 'verify-network-windows.ps1')
try {
    if ($installed -and $Preview) {
        if ((Test-Path -LiteralPath $desktopShortcut) -or
            (Get-CimInstance Win32_Process -Filter "Name='RetailOS.exe'" | Where-Object ExecutablePath -eq $Executable)) {
            throw 'Silent Preview installation created a desktop shortcut or launched the app.'
        }
    }
    if ($Preview) {
        $runtimePath = Join-Path $appDirectory 'resources/runtime'
        $unexpected = @(Get-ChildItem -LiteralPath $runtimePath -File -Recurse -Force | Where-Object {
            $_.Extension -in '.db','.sqlite','.sqlite3','.duckdb','.dpapi','.pem','.key','.pfx','.p12' -or
            $_.Name -eq '.env' -or $_.Name -like '.env.*'
        })
        if ($unexpected.Count) { throw 'Preview runtime contains a database, private configuration, or credential artifact.' }
    }
    if (-not $NetworkOnly) {
        $fresh = Test-Launch $true
        $restart = Test-Launch $false
        foreach ($name in 'operations.sqlite3', 'analytics.duckdb') {
            if (-not (Test-Path -LiteralPath (Join-Path $data $name))) { throw "Missing packaged data file $name." }
        }
        [pscustomobject]@{ Fresh = $fresh; Restart = $restart } | ConvertTo-Json -Depth 5 |
            Set-Content -LiteralPath (Join-Path $work 'standalone-smoke.json')
    }
    if ($MeasureNetwork) { $network = Test-InstalledNetwork }
} finally {
    if ($installed) {
        $resolved = (Resolve-Path -LiteralPath $appDirectory).Path
        $uninstallers = @(Get-ChildItem -LiteralPath $resolved -File -Filter 'Uninstall RetailOS*.exe')
        if ($resolved -ne $destination -or $uninstallers.Count -ne 1) {
            throw 'Unable to confirm the isolated test uninstaller path.'
        }
        $uninstallerProcess = Start-Process -FilePath $uninstallers[0].FullName -ArgumentList '/S' -WindowStyle Hidden -PassThru
        if (-not $uninstallerProcess.WaitForExit(120000) -or $uninstallerProcess.ExitCode -ne 0) {
            throw 'The isolated test installation could not be uninstalled.'
        }
        Wait-Value 'test program removal' {
            -not (Test-Path -LiteralPath $Executable) -and -not (Test-Path -LiteralPath $shortcut)
        } | Out-Null
        $workspaces = if (-not $NetworkOnly) { $data }
        if ($network) { $workspaces = @($workspaces | Where-Object { $_ }) + @($network.Master) + @($network.Stores) }
        foreach ($workspace in $workspaces) {
            if (-not (Test-Path -LiteralPath (Join-Path $workspace 'operations.sqlite3'))) {
                throw 'Uninstall removed a disposable business database.'
            }
        }
    }
}

[pscustomobject]@{
    Executable = $Executable
    Workspace = $data
    BundledPython = $python
    Fresh = $fresh
    Restart = $restart
    Network = $network
    PreviewRuntimeArtifactCheck = [bool]$Preview
    InstalledBytes = $bytes
    InstallerAndUninstallerVerified = $installed
} | ConvertTo-Json -Depth 6 | Tee-Object -FilePath (Join-Path $work 'packaged-smoke.json')
