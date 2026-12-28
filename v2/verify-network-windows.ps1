# Helpers for verify-windows.ps1. All paths below belong to its disposable fixture.
$control = [Windows.Automation.ControlType]
$descendants = [Windows.Automation.TreeScope]::Descendants

function Find-Like($window, [string]$pattern) {
    foreach ($element in $window.FindAll($descendants, [Windows.Automation.Condition]::TrueCondition)) {
        if ($element.Current.Name -match $pattern) { return $element }
    }
}

function Send-FixtureKeys($window, $element, [string]$keys) {
    Add-Type -AssemblyName System.Windows.Forms
    $element.SetFocus()
    if (-not (Set-FixtureForeground $window) -or -not $element.Current.HasKeyboardFocus) {
        throw "The fixture did not receive focus for $($element.Current.Name)."
    }
    [Windows.Forms.SendKeys]::SendWait($keys)
}

function Choose-Option($window, [string]$label, [string]$prefix) {
    $combo = Wait-Value $label { Find-Element $window $label $control::ComboBox }
    # Chromium's native select popup need not expose its options to UI Automation.
    Send-FixtureKeys $window $combo ('{HOME}' + $prefix)
}

function Set-FixtureForeground($window) {
    if (-not ('RetailOSCapture' -as [type])) {
        Add-Type @'
using System;
using System.Runtime.InteropServices;
public static class RetailOSCapture {
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr window);
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
}
'@
    }
    $handle = [IntPtr]$window.Current.NativeWindowHandle
    [void][RetailOSCapture]::SetForegroundWindow($handle)
    Start-Sleep -Milliseconds 150
    return $handle -ne [IntPtr]::Zero -and [RetailOSCapture]::GetForegroundWindow() -eq $handle
}

function Save-Evidence($window, [string]$name) {
    Add-Type -AssemblyName System.Drawing
    if (-not (Set-FixtureForeground $window)) {
        Write-Warning "Skipped $name screenshot because the fixture window could not be brought forward."
        return
    }
    $bounds = $window.Current.BoundingRectangle
    $bitmap = [Drawing.Bitmap]::new([int]$bounds.Width, [int]$bounds.Height)
    $graphics = [Drawing.Graphics]::FromImage($bitmap)
    try {
        $graphics.CopyFromScreen([int]$bounds.Left, [int]$bounds.Top, 0, 0, $bitmap.Size)
        $bitmap.Save((Join-Path $work "$name.png"), [Drawing.Imaging.ImageFormat]::Png)
    } finally { $graphics.Dispose(); $bitmap.Dispose() }
}

function Start-NetworkApp([string]$dataPath, [hashtable]$configuration, [bool]$fresh, [string]$enrollment) {
    New-Item -ItemType Directory -Path $dataPath -Force | Out-Null
    if ($fresh -and $requiresSetup -and $configuration.RETAILOS_MODE -eq 'master') {
        Initialize-FixtureOwner $dataPath 'master'
    }
    $desktopLog = Join-Path $dataPath 'desktop-profile/desktop.log'
    $previous = if (Test-Path -LiteralPath $desktopLog) { @(Get-Content -LiteralPath $desktopLog).Count } else { 0 }
    $options = [Diagnostics.ProcessStartInfo]::new($Executable, '--force-renderer-accessibility')
    $options.UseShellExecute = $false
    $options.WindowStyle = [Diagnostics.ProcessWindowStyle]::Hidden
    $options.EnvironmentVariables['PATH'] = "$env:SystemRoot\System32;$env:SystemRoot"
    $options.EnvironmentVariables.Remove('RETAILOS_WHATSAPP_LIVE')
    $options.EnvironmentVariables['RETAILOS_DATA_DIR'] = $dataPath
    foreach ($key in $configuration.Keys) { $options.EnvironmentVariables[$key] = $configuration[$key] }
    $process = [Diagnostics.Process]::Start($options)
    $instance = [pscustomobject]@{ Process = $process; Window = $null; Port = 0; Data = $dataPath }
    [void]$instances.Add($instance)
    $ready = Wait-Value 'installed network runtime readiness' {
        if ($process.HasExited) { throw "Installed runtime exited with code $($process.ExitCode)." }
        if (Test-Path -LiteralPath $desktopLog) {
            Get-Content -LiteralPath $desktopLog | Select-Object -Skip $previous |
                ForEach-Object { ConvertFrom-Json $_ } | Where-Object event -eq 'backend.listening' | Select-Object -Last 1
        }
    }
    $instance.Port = $ready.port
    $state = Invoke-RestMethod "http://127.0.0.1:$($instance.Port)/api/ready" -TimeoutSec 5
    if ($state.status -ne 'ready' -or $state.schema_version -ne 13) { throw 'Packaged network backend is not ready.' }
    $backend = Get-CimInstance Win32_Process -Filter "ParentProcessId=$($process.Id) AND Name='python.exe'"
    if ($backend.ExecutablePath -ne $python -or
        (Read-Scalar $instance 'SELECT mode FROM network_runtime') -ne $configuration.RETAILOS_MODE) {
        throw 'The installed backend executable or workspace role is incorrect.'
    }
    $instance.Window = Wait-Value 'network runtime window' {
        $process.Refresh()
        if ($process.MainWindowHandle -ne 0) {
            [Windows.Automation.AutomationElement]::FromHandle($process.MainWindowHandle)
        }
    }
    Set-Field $instance.Window 'Username' 'packaged-network-owner'
    Set-Field $instance.Window 'Password' $password
    if ($fresh) {
        if ($requiresSetup) {
            if ($configuration.RETAILOS_MODE -eq 'store') { Set-Enrollment $instance.Window $enrollment }
            else { Set-Field $instance.Window 'Owner setup code' $setupSecret }
        }
        Press-Button $instance.Window 'Create owner account'
    } else { Press-Button $instance.Window 'Sign in' }
    Wait-Value 'network owner workspace' { Find-Element $instance.Window 'Sign out' $control::Button } | Out-Null
    return $instance
}

function Set-Enrollment($window, [string]$enrollment) {
    Set-Field $window 'Enrollment code' $enrollment
    $check = Wait-Value 'trust confirmation' {
        Find-Element $window 'I verified the Master address and CA fingerprint with the owner.' $control::CheckBox
    }
    $check.GetCurrentPattern([Windows.Automation.TogglePattern]::Pattern).Toggle()
}

function Stop-NetworkApp($instance) {
    if (-not $instance.Process.HasExited -and
        (-not $instance.Process.CloseMainWindow() -or -not $instance.Process.WaitForExit(15000))) {
        throw 'Packaged runtime failed to shut down gracefully.'
    }
    Assert-Closed $instance.Port
    if ($instance.Process.ExitCode -ne 0) { throw 'Packaged runtime shut down with an error.' }
}

function Read-Scalar($instance, [string]$query) {
    $db = Join-Path $instance.Data 'operations.sqlite3'
    $readOnly = @'
import pathlib, sqlite3, sys
uri = pathlib.Path(sys.argv[1]).as_uri() + '?mode=ro'
with sqlite3.connect(uri, uri=True) as db:
    print(db.execute(sys.argv[2]).fetchone()[0])
'@
    & $python -B -c $readOnly $db $query
    if ($LASTEXITCODE -ne 0) { throw 'Read-only fixture verification failed.' }
}

function Test-InstalledNetwork {
    $instances = [Collections.Generic.List[object]]::new()
    $root = Join-Path $work 'network'
    New-Item -ItemType Directory -Path $root | Out-Null
    $cert = Join-Path $root 'loopback.pem'
    $key = Join-Path $root 'loopback.key'
    $openssl = (Get-Command openssl -ErrorAction Stop).Source
    $prior = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        & $openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj /CN=RetailOS-Preview-Fixture -addext subjectAltName=IP:127.0.0.1 -keyout $key -out $cert 2>&1 | Out-Null
        if ($LASTEXITCODE) { throw 'Could not create the temporary loopback certificate.' }
    } finally { $ErrorActionPreference = $prior }
    $socket = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, 0)
    $socket.Start()
    $port = $socket.LocalEndpoint.Port
    $socket.Stop()
    $masterConfig = @{ RETAILOS_MODE='master'; RETAILOS_NETWORK_BIND='127.0.0.1'; RETAILOS_NETWORK_PORT=[string]$port
        RETAILOS_NETWORK_CERT=$cert; RETAILOS_NETWORK_KEY=$key; RETAILOS_ORGANIZATION_NAME='Preview Fixture' }
    $storeConfig = @{ RETAILOS_MODE='store'; RETAILOS_MASTER_URL="https://127.0.0.1:$port"; RETAILOS_MASTER_CA=$cert
        RETAILOS_MASTER_CA_SHA256=(Get-FileHash -LiteralPath $cert -Algorithm SHA256).Hash.ToLowerInvariant() }
    try {
        $master = Start-NetworkApp (Join-Path $root 'master') $masterConfig $true
        $window = $master.Window
        Press-Button $window 'Stores'
        foreach ($code in @('WEST','EAST')) {
            Press-Button $window 'New store'
            Set-Field $window 'Name' "Fixture $code"
            Set-Field $window 'Store code' $code
            Press-Button $window 'Save record'
            Wait-Value "registered $code" { Find-Element $window "Edit Fixture $code" $control::Button } | Out-Null
        }
        Press-Button $window 'Products'
        Press-Button $window 'New product'
        Set-Field $window 'Name' 'Fixture Tea'
        Set-Field $window 'SKU' 'TEA-RC'
        Set-Field $window 'Category' 'Beverages'
        Set-Field $window ('Cost (' + [char]0x20B9 + ')') '6.00'
        Set-Field $window ('Selling price (' + [char]0x20B9 + ')') '10.00'
        Press-Button $window 'Save record'
        Wait-Value 'catalog product saved' { Find-Element $window 'Edit Fixture Tea' $control::Button } | Out-Null
        Press-Button $window 'Network'
        $shops = @()
        foreach ($code in @('WEST','EAST')) {
            Choose-Option $window 'Catalog store' "Fixture $code"
            Choose-Option $window 'Master product' 'Fixture Tea'
            Press-Button $window 'Add product to draft'
            $opening = Wait-Value 'catalog opening field' { Find-Like $window '^TEA-RC opening units$' }
            Send-FixtureKeys $window $opening '^a5{TAB}'
            Press-Button $window 'Publish Store catalog'
            Wait-Value 'catalog published' { Find-Element $window 'Published revision 1' $control::Text } | Out-Null
            Choose-Option $window 'Eligible store' "Fixture $code"
            Press-Button $window 'Create enrollment code'
            $codeNode = Wait-Value 'temporary enrollment code' { Find-Like $window '^[A-Za-z0-9_-]{43}$' }
            $enrollment = $codeNode.Current.Name
            Press-Button $window 'Hide enrollment code'
            $shop = Start-NetworkApp (Join-Path $root $code) $storeConfig $true $enrollment
            if (-not $requiresSetup) {
                Set-Enrollment $shop.Window $enrollment
                Press-Button $shop.Window 'Enroll Store device'
            }
            Press-Button $shop.Window 'Sync now'
            Wait-Value "bootstrapped $code" { Find-Element $shop.Window 'Catalog and stock ready. Checkout and inventory work offline.' $control::Text } | Out-Null
            if (-not (Test-Path -LiteralPath (Join-Path $shop.Data 'network-device.dpapi'))) { throw 'Missing protected Store key.' }
            $assigned = Read-Scalar $shop 'SELECT code FROM stores'
            if ($assigned -ne $code) { throw "The installed Store was assigned to the wrong catalog." }
            $shops += $shop
        }
        Stop-NetworkApp $master
        Assert-Closed $port
        foreach ($shop in $shops) {
            Press-Button $shop.Window 'Orders'
            Press-Button $shop.Window 'Add Fixture Tea'
            Press-Button $shop.Window 'Review checkout'
            Press-Button $shop.Window 'Complete checkout'
            Press-Button $shop.Window 'Close receipt'
            if ((Read-Scalar $shop 'SELECT sum(amount_minor) FROM order_payments') -ne '1000') { throw 'Offline payment did not commit.' }
            Press-Button $shop.Window 'Overview'
        }
        Stop-NetworkApp $shops[0]
        $shops[0] = Start-NetworkApp $shops[0].Data $storeConfig $false
        if ((Read-Scalar $shops[0] 'SELECT count(*) FROM sync_outbox WHERE acknowledged_at IS NULL') -ne '1') {
            throw 'Offline action did not persist through the installed Store restart.'
        }
        $master = Start-NetworkApp $master.Data $masterConfig $false
        $window = $master.Window
        foreach ($shop in $shops) { Press-Button $shop.Window 'Sync now' }
        Wait-Value 'two accepted offline orders' { (Read-Scalar $master 'SELECT count(*) FROM orders') -eq '2' } | Out-Null
        foreach ($shop in $shops) {
            Wait-Value 'Store acknowledgment saved' {
                (Read-Scalar $shop 'SELECT count(*) FROM sync_outbox WHERE acknowledged_at IS NULL') -eq '0'
            } | Out-Null
        }
        Stop-NetworkApp $shops[0]
        # Retain the identical envelope and simulate an acknowledgment lost before the
        # Store recorded it. Only the closed, disposable West fixture is writable here.
        $west = (Resolve-Path -LiteralPath (Join-Path $root 'WEST')).Path
        if ($shops[0].Data -ne $west) { throw 'Replay target is not the disposable West fixture.' }
        $replay = @'
import sqlite3, sys
with sqlite3.connect(sys.argv[1]) as db:
    changed = db.execute('UPDATE sync_outbox SET acknowledged_at=NULL WHERE sequence=(SELECT max(sequence) FROM sync_outbox) AND acknowledged_at IS NOT NULL').rowcount
    if changed != 1:
        raise SystemExit('Expected one acknowledged event in the disposable replay fixture')
'@
        & $python -B -c $replay (Join-Path $west 'operations.sqlite3')
        if ($LASTEXITCODE) { throw 'Could not prepare the disposable replay fixture.' }
        $shops[0] = Start-NetworkApp $west $storeConfig $false
        Press-Button $shops[0].Window 'Sync now'
        Wait-Value 'duplicate envelope acknowledged' {
            (Read-Scalar $shops[0] 'SELECT count(*) FROM sync_outbox WHERE acknowledged_at IS NULL') -eq '0'
        } | Out-Null
        if ((Read-Scalar $master 'SELECT coalesce(sum(amount_minor),0) FROM order_payments') -ne '2000' -or
            (Read-Scalar $master 'SELECT count(*) FROM orders') -ne '2' -or
            (Read-Scalar $master 'SELECT sum(quantity) FROM inventory') -ne '8') { throw 'Master replay reconciliation failed.' }
        Press-Button $window 'Analytics'
        Press-Button $window 'Publish analytics'
        Wait-Value 'consolidated publication' { Find-Element $window 'Publication current' $control::Text } | Out-Null
        Save-Evidence $window 'installed-master'
        Save-Evidence $shops[0].Window 'installed-store'
        foreach ($shop in $shops) { Stop-NetworkApp $shop }
        Stop-NetworkApp $master
        Assert-Closed $port
        [pscustomobject]@{ Master = $master.Data; Stores = @($shops | ForEach-Object Data)
            Transport = 'Loopback TLS'; Sales = 2; PaymentsMinor = 2000; RemainingUnits = 8; OfflineRestart = $true
            DuplicateEnvelopeAcknowledged = $true }
    } finally {
        foreach ($instance in $instances) {
            if (-not $instance.Process.HasExited) {
                [void]$instance.Process.CloseMainWindow()
                if (-not $instance.Process.WaitForExit(10000)) { $instance.Process.Kill() }
            }
            $instance.Process.Dispose()
        }
    }
}
