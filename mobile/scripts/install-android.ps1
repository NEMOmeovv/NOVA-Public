$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $PSScriptRoot
$adb = Join-Path $root '.android-sdk\platform-tools\adb.exe'
$apk = Join-Path $root 'dist\NOVA-Android.apk'

if (-not (Test-Path $adb)) {
    throw "ADB not found: $adb"
}
if (-not (Test-Path $apk)) {
    throw "Release APK not found. Run npm run android:release first."
}

$devices = & $adb devices | Select-Object -Skip 1 | Where-Object { $_ -match "\tdevice$" }
if (-not $devices) {
    throw "연결된 Android 기기가 없습니다. USB 디버깅을 켠 뒤 다시 실행하십시오."
}

& $adb install -r $apk
if ($LASTEXITCODE -ne 0) {
    throw "APK 설치 실패: exit $LASTEXITCODE"
}

Write-Host "NOVA Android 설치 완료"
