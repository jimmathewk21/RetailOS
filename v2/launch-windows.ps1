[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string]$Executable,
    [Parameter(Mandatory)] [ValidateSet('standalone','master','store')] [string]$Mode,
    [Parameter(Mandatory)] [string]$Workspace,
    [string]$SettingsFile,
    [switch]$StopWorkspace
)

$ErrorActionPreference = 'Stop'
if (-not [IO.Path]::IsPathRooted($Workspace)) { throw 'Choose an absolute, dedicated workspace directory.' }
$binary = (Resolve-Path -LiteralPath $Executable).Path
$config = if ($SettingsFile) { Get-Content -LiteralPath $SettingsFile -Raw | ConvertFrom-Json }
$allowed = switch ($Mode) {
    'master' { @('RETAILOS_ORGANIZATION_NAME','RETAILOS_NETWORK_BIND','RETAILOS_NETWORK_PORT',
                 'RETAILOS_NETWORK_CERT','RETAILOS_NETWORK_KEY') }
    'store' { @('RETAILOS_MASTER_URL','RETAILOS_MASTER_CA','RETAILOS_MASTER_CA_SHA256') }
}
$options = [Diagnostics.ProcessStartInfo]::new($binary)
$options.UseShellExecute = $false
$options.EnvironmentVariables['RETAILOS_MODE'] = $Mode
$options.EnvironmentVariables['RETAILOS_DATA_DIR'] = [IO.Path]::GetFullPath($Workspace)
foreach ($field in @($config.PSObject.Properties | Where-Object { $_ })) {
    if ($field.Name -notin @($allowed) -or $field.Value -isnot [string] -or -not $field.Value.Trim()) {
        throw 'The profile contains an unsupported or empty setting.'
    }
    $options.EnvironmentVariables[$field.Name] = $field.Value
}
if ($Mode -eq 'store') { $options.EnvironmentVariables.Remove('RETAILOS_WHATSAPP_LIVE') }
if ($StopWorkspace) { $options.Arguments = '--stop-workspace' }
$process = [Diagnostics.Process]::Start($options)
$process.Dispose()
