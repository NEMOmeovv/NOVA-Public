$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $PSScriptRoot
$secure = Join-Path $root 'secure'
$androidSource = Join-Path $secure 'android_client.p12'
$iosSource = Join-Path $secure 'ios_client.p12'

if (-not (Test-Path $androidSource)) {
    throw "Missing Android device certificate: $androidSource"
}
if (-not (Test-Path $iosSource)) {
    throw "Missing iOS device certificate: $iosSource"
}

$androidTargetDir = Join-Path $root 'android\app\src\main\res\raw'
$iosTargetDir = Join-Path $root 'ios\App\App'

New-Item -ItemType Directory -Force -Path $androidTargetDir | Out-Null

Copy-Item $androidSource (Join-Path $androidTargetDir 'nova_client_android.p12') -Force
Copy-Item $iosSource (Join-Path $iosTargetDir 'ios_client.p12') -Force

Write-Host 'NOVA device certificates installed into native projects.'
