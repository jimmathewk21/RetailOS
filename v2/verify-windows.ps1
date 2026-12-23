[CmdletBinding(DefaultParameterSetName = 'Executable')]
param(
    [Parameter(Mandatory, ParameterSetName = 'Executable')] [string]$Executable,
    [Parameter(Mandatory, ParameterSetName = 'Installer')] [string]$Installer,
    [switch]$MeasureBusiness
)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes

$testName = 'smoke caf' + [char]0x00e9 + ' ' + [Guid]::NewGuid().ToString('N').Substring(0, 8)
$work = Join-Path $PSScriptRoot "release-builds/$testName"
$data = Join-Path $work 'workspace data'
New-Item -ItemType Directory -Path $work | Out-Null
$installed = $false
if ($Installer) {
    $Installer = (Resolve-Path -LiteralPath $Installer).Path
    $installRegistries = @(
        'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*',
        'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*',
        'HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*'
    )
    $existing = Get-ItemProperty -Path $installRegistries -ErrorAction SilentlyContinue |
        Where-Object DisplayName -eq 'RetailOS'
    $programs = [Environment]::GetFolderPath([Environment+SpecialFolder]::Programs)
    $shortcut = Join-Path $programs 'RetailOS.lnk'
    if ($existing -or (Test-Path -LiteralPath $shortcut)) {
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

function Wait-Value([string]$Label, [scriptblock]$Read, [int]$Seconds = 25) {
    $timer = [Diagnostics.Stopwatch]::StartNew()
    while ($timer.Elapsed.TotalSeconds -lt $Seconds) {
        $value = & $Read
        if ($value) { return $value }
        Start-Sleep -Milliseconds 100
    }
    throw "Timed out waiting for $Label."
}

function Find-Element($Window, [string]$Name, $ControlType) {
    $byName = [Windows.Automation.PropertyCondition]::new([Windows.Automation.AutomationElement]::NameProperty, $Name)
    $byType = [Windows.Automation.PropertyCondition]::new([Windows.Automation.AutomationElement]::ControlTypeProperty, $ControlType)
    $condition = [Windows.Automation.AndCondition]::new($byName, $byType)
    $Window.FindFirst([Windows.Automation.TreeScope]::Descendants, $condition)
}

function Set-Field($Window, [string]$Name, [string]$Value) {
    $field = Wait-Value $Name { Find-Element $Window $Name ([Windows.Automation.ControlType]::Edit) }
    $field.GetCurrentPattern([Windows.Automation.ValuePattern]::Pattern).SetValue($Value)
}

function Press-Button($Window, [string]$Name) {
    $button = Wait-Value $Name { Find-Element $Window $Name ([Windows.Automation.ControlType]::Button) }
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
    [pscustomobject]@{
        PublishAndRenderAnalyticsMs = $analyticsMs
        PublishPredictiveSourceMs = $publishMs
        TrainAndRenderMs = $train.ElapsedMilliseconds
    }
}

function Test-Launch([bool]$Fresh) {
    $startInfo = [Diagnostics.ProcessStartInfo]::new($Executable, '--force-renderer-accessibility')
    $startInfo.WorkingDirectory = $work
    $startInfo.UseShellExecute = $false
    $startInfo.WindowStyle = [Diagnostics.ProcessWindowStyle]::Hidden
    $startInfo.EnvironmentVariables['RETAILOS_DATA_DIR'] = $data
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
        if ($ready.status -ne 'ready' -or $ready.schema_version -lt 8) { throw 'Packaged backend is not ready.' }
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
        if ($Fresh) { Press-Button $window 'Create owner account' }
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
try {
    $fresh = Test-Launch $true
    $restart = Test-Launch $false
    foreach ($name in 'operations.sqlite3', 'analytics.duckdb') {
        if (-not (Test-Path -LiteralPath (Join-Path $data $name))) { throw "Missing packaged data file $name." }
    }
} finally {
    if ($installed) {
        $uninstaller = Join-Path $appDirectory 'Uninstall RetailOS.exe'
        $resolved = (Resolve-Path -LiteralPath $appDirectory).Path
        if ($resolved -ne $destination -or -not (Test-Path -LiteralPath $uninstaller)) {
            throw 'Unable to confirm the isolated test uninstaller path.'
        }
        $uninstallerProcess = Start-Process -FilePath $uninstaller -ArgumentList '/S' -WindowStyle Hidden -PassThru
        if (-not $uninstallerProcess.WaitForExit(120000) -or $uninstallerProcess.ExitCode -ne 0) {
            throw 'The isolated test installation could not be uninstalled.'
        }
        Wait-Value 'test program removal' {
            -not (Test-Path -LiteralPath $Executable) -and -not (Test-Path -LiteralPath $shortcut)
        } | Out-Null
        if (-not (Test-Path -LiteralPath (Join-Path $data 'operations.sqlite3'))) {
            throw 'Uninstall removed the disposable business database.'
        }
    }
}

[pscustomobject]@{
    Executable = $Executable
    Workspace = $data
    BundledPython = $python
    Fresh = $fresh
    Restart = $restart
    InstalledBytes = $bytes
    InstallerAndUninstallerVerified = $installed
} | ConvertTo-Json -Depth 3 | Tee-Object -FilePath (Join-Path $work 'packaged-smoke.json')
