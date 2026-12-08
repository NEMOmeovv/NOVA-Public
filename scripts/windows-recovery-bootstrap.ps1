param(
    [Parameter(Mandatory=$true)]
    [string]$BridgeScript,

    [Parameter(Mandatory=$true)]
    [string]$RecoveryPublicKey,

    [string]$Pythonw = "",
    [string]$AllowedSubnet = "192.0.2.0/24",
    [string]$WindowsUser = $env:USERNAME
)

$ErrorActionPreference = 'Stop'
$NovaDir = 'C:\ProgramData\NOVA'

if ([string]::IsNullOrWhiteSpace($Pythonw)) {
    $Pythonw = (Get-Command pythonw.exe -ErrorAction SilentlyContinue).Source
}
if ([string]::IsNullOrWhiteSpace($Pythonw)) {
    $candidate = Get-ChildItem "$env:LOCALAPPDATA\Python" -Recurse -Filter 'pythonw.exe' -File -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if ($candidate) { $Pythonw = $candidate.FullName }
}

New-Item -ItemType Directory -Force -Path $NovaDir | Out-Null

if (!(Test-Path $BridgeScript)) { throw "Bridge not found: $BridgeScript" }
if (!(Test-Path $Pythonw)) { throw "pythonw not found: $Pythonw" }
if ([string]::IsNullOrWhiteSpace($WindowsUser)) { throw "WindowsUser is required." }

foreach ($name in @('Tailscale','ApolloService')) {
    $svc = Get-Service $name -ErrorAction Stop
    Set-Service $name -StartupType Automatic
    if ($svc.Status -ne 'Running') { Start-Service $name }
}
& sc.exe failure Tailscale reset= 86400 actions= restart/5000/restart/15000/restart/60000 | Out-Null
& sc.exe failure ApolloService reset= 86400 actions= restart/5000/restart/15000/restart/60000 | Out-Null

$sshCap = Get-WindowsCapability -Online -Name 'OpenSSH.Server~~~~0.0.1.0'
if ($sshCap.State -ne 'Installed') {
    Add-WindowsCapability -Online -Name 'OpenSSH.Server~~~~0.0.1.0' | Out-Null
}
Set-Service sshd -StartupType Automatic
Start-Service sshd

$AuthFile = 'C:\ProgramData\ssh\administrators_authorized_keys'
if (!(Test-Path $AuthFile)) { New-Item -ItemType File -Path $AuthFile -Force | Out-Null }
$existing = Get-Content $AuthFile -ErrorAction SilentlyContinue
if ($existing -notcontains $RecoveryPublicKey) {
    Add-Content -Path $AuthFile -Value $RecoveryPublicKey
}
& icacls.exe $AuthFile /inheritance:r | Out-Null
& icacls.exe $AuthFile /grant:r '*S-1-5-32-544:F' '*S-1-5-18:F' | Out-Null

Get-NetFirewallRule -Name 'OpenSSH-Server-In-TCP' -ErrorAction SilentlyContinue |
    Set-NetFirewallRule -Enabled False
Remove-NetFirewallRule -Name 'NOVA-SSH-LAN' -ErrorAction SilentlyContinue
New-NetFirewallRule -Name 'NOVA-SSH-LAN' -DisplayName 'NOVA SSH from LAN' -Enabled True -Direction Inbound -Action Allow -Protocol TCP -LocalPort 22 -RemoteAddress $AllowedSubnet -Profile Any | Out-Null

$bridgeAction = New-ScheduledTaskAction -Execute $Pythonw -Argument ('"{0}"' -f $BridgeScript) -WorkingDirectory (Split-Path $BridgeScript)
$bridgeTrigger = New-ScheduledTaskTrigger -AtLogOn -User $WindowsUser
$bridgePrincipal = New-ScheduledTaskPrincipal -UserId "$env:COMPUTERNAME\$WindowsUser" -LogonType Interactive -RunLevel Highest
$bridgeSettings = New-ScheduledTaskSettingsSet -StartWhenAvailable -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName 'NOVA Bridge' -Action $bridgeAction -Trigger $bridgeTrigger -Principal $bridgePrincipal -Settings $bridgeSettings -Force | Out-Null
