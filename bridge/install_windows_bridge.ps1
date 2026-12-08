#requires -RunAsAdministrator
$ErrorActionPreference = 'Stop'

$BridgeDir = 'C:\NOVA_Bridge'
$ScriptSource = Join-Path $PSScriptRoot 'windows_bridge.py'
$ConfigPath = Join-Path $BridgeDir 'windows_bridge_config.json'
$TokenPath = Join-Path $BridgeDir 'windows_bridge_token'
$LogPath = Join-Path $BridgeDir 'windows_bridge.log'

if (!(Test-Path $ScriptSource)) {
    throw "windows_bridge.py not found next to this installer."
}

$Pythonw = (Get-Command pythonw.exe -ErrorAction SilentlyContinue).Source
if (!$Pythonw) {
    $PythonCandidates = Get-ChildItem "$env:LOCALAPPDATA\Python" -Recurse -Filter 'pythonw.exe' -File -ErrorAction SilentlyContinue
    $Pythonw = ($PythonCandidates | Select-Object -First 1).FullName
}

if (!$Pythonw) {
    throw "pythonw.exe not found. Install Python first."
}

$NovaUrl = Read-Host "NOVA server URL (example: http://192.0.2.50:8766)"
if ([string]::IsNullOrWhiteSpace($NovaUrl)) {
    throw "NOVA server URL cannot be empty."
}

$SecureToken = Read-Host "NOVA Windows Bridge token" -AsSecureString
$Bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($SecureToken)
try {
    $BridgeToken = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($Bstr)
}
finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($Bstr)
}
if ([string]::IsNullOrWhiteSpace($BridgeToken)) {
    throw "Bridge token cannot be empty."
}

New-Item -ItemType Directory -Force -Path $BridgeDir | Out-Null
Copy-Item -LiteralPath $ScriptSource -Destination (Join-Path $BridgeDir 'windows_bridge.py') -Force

@{ nova_url = $NovaUrl.TrimEnd('/') } |
    ConvertTo-Json |
    Set-Content -LiteralPath $ConfigPath -Encoding UTF8

Set-Content -LiteralPath $TokenPath -Value $BridgeToken -Encoding UTF8

if (!(Test-Path $LogPath)) {
    New-Item -ItemType File -Path $LogPath | Out-Null
}

# Token/config are readable by SYSTEM and local Administrators only.
& icacls.exe $TokenPath /inheritance:r | Out-Null
& icacls.exe $TokenPath /grant:r '*S-1-5-18:F' '*S-1-5-32-544:F' | Out-Null
& icacls.exe $ConfigPath /inheritance:r | Out-Null
& icacls.exe $ConfigPath /grant:r '*S-1-5-18:F' '*S-1-5-32-544:F' | Out-Null

$Action = New-ScheduledTaskAction -Execute $Pythonw -Argument ('"{0}"' -f (Join-Path $BridgeDir 'windows_bridge.py')) -WorkingDirectory $BridgeDir
$Trigger = New-ScheduledTaskTrigger -AtStartup
$Principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances Ignore

Register-ScheduledTask -TaskName 'NOVA Bridge' -Action $Action -Trigger $Trigger -Principal $Principal -Settings $Settings -Force | Out-Null
Start-ScheduledTask -TaskName 'NOVA Bridge'

Write-Host ''
Write-Host '===== NOVA BRIDGE INSTALLED ====='
Write-Host "Bridge : $BridgeDir"
Write-Host "Server : $NovaUrl"
Write-Host "Python : $Pythonw"
Write-Host ''
(Get-ScheduledTask -TaskName 'NOVA Bridge').Actions |
    Format-List Execute,Arguments,WorkingDirectory
