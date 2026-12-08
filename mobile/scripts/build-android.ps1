$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot 'android-env.ps1') -Root $root

Push-Location $root
try {
    & node (Join-Path $root 'scripts\sync-version.mjs')
    if ($LASTEXITCODE -ne 0) { throw "Version sync failed: $LASTEXITCODE" }

    & node (Join-Path $root 'scripts\configure.mjs')
    if ($LASTEXITCODE -ne 0) { throw "Mobile config failed: $LASTEXITCODE" }

    & node (Join-Path $root 'scripts\install-device-certs.mjs') android
    if ($LASTEXITCODE -ne 0) { throw "Android certificate install failed: $LASTEXITCODE" }

    & (Join-Path $root 'node_modules\.bin\cap.cmd') sync android
    if ($LASTEXITCODE -ne 0) { throw "Capacitor sync failed: $LASTEXITCODE" }
} finally {
    Pop-Location
}

Push-Location (Join-Path $root 'android')
try {
    .\gradlew.bat assembleDebug
    if ($LASTEXITCODE -ne 0) {
        throw "Gradle build failed with exit code $LASTEXITCODE"
    }
} finally {
    Pop-Location
}

$apk = Join-Path $root 'android\app\build\outputs\apk\debug\app-debug.apk'
if (-not (Test-Path $apk)) {
    throw "APK was not created: $apk"
}
Write-Host "APK: $apk"
