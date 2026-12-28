param([Parameter(Mandatory)] [string]$Installer)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
Add-Type @'
using System;
using System.ComponentModel;
using System.Runtime.InteropServices;
public static class RetailOSLaunchToken {
    [DllImport("kernel32.dll", SetLastError = true)] static extern IntPtr OpenProcess(int access, bool inherit, int pid);
    [DllImport("advapi32.dll", SetLastError = true)] static extern bool OpenProcessToken(IntPtr process, int access, out IntPtr token);
    [DllImport("advapi32.dll", SetLastError = true)] static extern bool GetTokenInformation(IntPtr token, int info, out int elevation, int size, out int length);
    [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr handle);
    public static bool Elevated(int pid) {
        IntPtr process = OpenProcess(0x1000, false, pid), token = IntPtr.Zero;
        try {
            int elevation, length;
            if (process == IntPtr.Zero || !OpenProcessToken(process, 8, out token) ||
                !GetTokenInformation(token, 20, out elevation, 4, out length))
                throw new Win32Exception(Marshal.GetLastWin32Error());
            return elevation != 0;
        } finally {
            if (token != IntPtr.Zero) CloseHandle(token);
            if (process != IntPtr.Zero) CloseHandle(process);
        }
    }
}
'@

$Installer = (Resolve-Path -LiteralPath $Installer).Path
$product = 'RetailOS Preview'
if ((Get-Item -LiteralPath $Installer).VersionInfo.ProductName -ne $product) { throw 'Use the Preview installer.' }
$desktop = Join-Path ([Environment]::GetFolderPath('DesktopDirectory')) "$product.lnk"
$startMenu = Join-Path ([Environment]::GetFolderPath('Programs')) "$product.lnk"
$registries = @('HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*',
    'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*',
    'HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*')
$controlType = [Windows.Automation.ControlType]

function Wait-Ui([string]$label, [scriptblock]$read, [int]$seconds = 60) {
    $timer = [Diagnostics.Stopwatch]::StartNew()
    while ($timer.Elapsed.TotalSeconds -lt $seconds) {
        try { $value = & $read; if ($value) { return $value } }
        catch [Windows.Automation.ElementNotAvailableException] {}
        Start-Sleep -Milliseconds 150
    }
    throw "Timed out waiting for $label."
}

function Find-InstallerControl($process, $type, [string]$name) {
    $process.Refresh()
    if ($process.HasExited -or !$process.MainWindowHandle) { return }
    $window = [Windows.Automation.AutomationElement]::FromHandle($process.MainWindowHandle)
    $condition = [Windows.Automation.PropertyCondition]::new([Windows.Automation.AutomationElement]::ControlTypeProperty, $type)
    foreach ($control in $window.FindAll([Windows.Automation.TreeScope]::Descendants, $condition)) {
        if ($control.Current.IsEnabled -and $control.Current.Name -match $name) { return $control }
    }
}

function Invoke-InstallerControl($element) {
    $element.GetCurrentPattern([Windows.Automation.InvokePattern]::Pattern).Invoke()
}

function Set-InstallerChoice($element, [bool]$enabled) {
    $toggle = $element.GetCurrentPattern([Windows.Automation.TogglePattern]::Pattern)
    $state = $toggle.Current.ToggleState -eq [Windows.Automation.ToggleState]::On
    if ($state) { throw 'The installer choice was expected to start unchecked.' }
    if ($enabled) { $toggle.Toggle() }
}

function Test-Choices([bool]$enabled) {
    $existing = Get-ItemProperty -Path $registries -ErrorAction SilentlyContinue |
        Where-Object { $_.DisplayName -eq $product -or $_.DisplayName -like "$product *" }
    if ($existing -or (Test-Path -LiteralPath $desktop) -or (Test-Path -LiteralPath $startMenu)) {
        throw 'An existing Preview install or shortcut prevents an isolated installer test.'
    }
    $root = Join-Path $PSScriptRoot ('release-builds/options-' + [Guid]::NewGuid().ToString('N').Substring(0, 8))
    $destination = Join-Path $root 'RetailOS installed'
    $workspace = Join-Path $root 'workspace data'
    $binary = Join-Path $destination 'RetailOS.exe'
    New-Item -ItemType Directory -Path $workspace | Out-Null
    $old = $env:RETAILOS_DATA_DIR
    try {
        $env:RETAILOS_DATA_DIR = $workspace
        $process = Start-Process -FilePath $Installer -ArgumentList "/currentuser /D=$destination" -PassThru
    } finally { $env:RETAILOS_DATA_DIR = $old }
    try {
        $next = Wait-Ui 'installer directory or shortcut page' {
            Find-InstallerControl $process $controlType::Button '^(?:&?Next|&?Install)\b'
        }
        if (-not (Find-InstallerControl $process $controlType::CheckBox '^Create a desktop shortcut$')) {
            Invoke-InstallerControl $next
        }
        $checkbox = Wait-Ui 'desktop shortcut checkbox' {
            Find-InstallerControl $process $controlType::CheckBox '^Create a desktop shortcut$'
        }
        Set-InstallerChoice $checkbox $enabled
        Invoke-InstallerControl (Wait-Ui 'Install button' {
            Find-InstallerControl $process $controlType::Button '^(?:&?Next|&?Install)\b'
        })
        $checkbox = Wait-Ui 'launch after finish checkbox' {
            Find-InstallerControl $process $controlType::CheckBox '^Launch RetailOS Preview$'
        }
        Set-InstallerChoice $checkbox $enabled
        Invoke-InstallerControl (Wait-Ui 'Finish button' {
            Find-InstallerControl $process $controlType::Button '^&?Finish\b'
        })
        if (-not $process.WaitForExit(30000) -or $process.ExitCode -ne 0) { throw 'The Preview installer failed.' }
        if (-not (Test-Path -LiteralPath $binary) -or -not (Test-Path -LiteralPath $startMenu)) {
            throw 'Preview executable or Start Menu shortcut is missing.'
        }
        if ((Test-Path -LiteralPath $desktop) -ne $enabled) { throw 'Desktop shortcut choice was ignored.' }
        if ($enabled) {
            $shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($desktop)
            if ($shortcut.TargetPath -ne $binary -or $shortcut.IconLocation -ne "$binary,0") {
                throw 'Desktop shortcut did not use the installed executable and icon.'
            }
            $log = Join-Path $workspace 'desktop-profile/desktop.log'
            Wait-Ui 'disposable workspace renderer' {
                if (Test-Path -LiteralPath $log) { Select-String -LiteralPath $log -Pattern 'desktop.rendered' -Quiet }
            } | Out-Null
            $app = Wait-Ui 'installed Preview process' {
                Get-Process RetailOS -ErrorAction SilentlyContinue |
                    Where-Object { $_.Path -eq $binary -and $_.MainWindowHandle } | Select-Object -First 1
            }
            if ([RetailOSLaunchToken]::Elevated($app.Id)) { throw 'The installer launched an elevated app.' }
        } else {
            Start-Sleep -Seconds 2
            if (Get-Process RetailOS -ErrorAction SilentlyContinue | Where-Object Path -eq $binary) {
                throw 'The app launched with the launch checkbox cleared.'
            }
        }
    } finally {
        if (-not $process.HasExited) { [void]$process.CloseMainWindow(); [void]$process.WaitForExit(5000) }
        Get-Process RetailOS -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $binary -and $_.MainWindowHandle } |
            ForEach-Object { [void]$_.CloseMainWindow(); [void]$_.WaitForExit(15000) }
        if (Test-Path -LiteralPath $destination) {
            $uninstaller = @(Get-ChildItem -LiteralPath $destination -File -Filter 'Uninstall RetailOS*.exe')
            if ($uninstaller.Count -eq 1) {
                $remove = Start-Process -FilePath $uninstaller[0].FullName -ArgumentList '/S' -WindowStyle Hidden -PassThru
                if (-not $remove.WaitForExit(120000) -or $remove.ExitCode -ne 0) { throw 'Preview uninstall failed.' }
            }
        }
    }
    Wait-Ui 'Preview program and shortcut removal' {
        !(Test-Path -LiteralPath $binary) -and !(Test-Path -LiteralPath $desktop) -and !(Test-Path -LiteralPath $startMenu)
    } | Out-Null
    if ($enabled -and !(Test-Path -LiteralPath (Join-Path $workspace 'operations.sqlite3'))) {
        throw 'The launched disposable workspace database did not survive.'
    }
    [pscustomobject]@{ DesktopShortcut = $enabled; Launch = $enabled; Uninstall = $true; Workspace = $workspace }
}

@(Test-Choices $false; Test-Choices $true) | ConvertTo-Json -Depth 3
