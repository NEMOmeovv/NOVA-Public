$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot 'android-env.ps1') -Root $root

Push-Location $root
try {
    & node (Join-Path $root 'scripts\sync-version.mjs')
    if ($LASTEXITCODE -ne 0) {
        throw "Version sync failed with exit code $LASTEXITCODE"
    }

    & node (Join-Path $root 'scripts\configure.mjs')
    if ($LASTEXITCODE -ne 0) {
        throw "Mobile config failed with exit code $LASTEXITCODE"
    }

    & node (Join-Path $root 'scripts\install-device-certs.mjs') android
    if ($LASTEXITCODE -ne 0) {
        throw "Android certificate install failed with exit code $LASTEXITCODE"
    }

    & (Join-Path $root 'node_modules\.bin\cap.cmd') sync android
    if ($LASTEXITCODE -ne 0) {
        throw "Capacitor sync failed with exit code $LASTEXITCODE"
    }
} finally {
    Pop-Location
}

Push-Location (Join-Path $root 'android')
try {
    .\gradlew.bat assembleRelease
    if ($LASTEXITCODE -ne 0) {
        throw "Gradle release build failed with exit code $LASTEXITCODE"
    }
} finally {
    Pop-Location
}

$apk = Join-Path $root 'android\app\build\outputs\apk\release\app-release.apk'
if (-not (Test-Path $apk)) {
    throw "Release APK was not created: $apk"
}

$dist = Join-Path $root 'dist'
New-Item -ItemType Directory -Force -Path $dist | Out-Null
$target = Join-Path $dist 'NOVA-Android.apk'
Copy-Item $apk $target -Force
Write-Host "Release APK: $target"
