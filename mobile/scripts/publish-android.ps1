param(
    [string]$ProductVersion = ''
)

$ErrorActionPreference = 'Stop'

$mobileRoot = Split-Path -Parent $PSScriptRoot
$repoRoot = Split-Path -Parent $mobileRoot
$manifestPath = Join-Path $repoRoot 'release\manifest.json'

if (-not (Test-Path $manifestPath)) {
    throw "NOVA release manifest를 찾을 수 없습니다: $manifestPath"
}

$original = Get-Content $manifestPath -Raw
$manifest = $original | ConvertFrom-Json

if (-not [string]::IsNullOrWhiteSpace($ProductVersion)) {
    if ($ProductVersion -notmatch '^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$') {
        throw "잘못된 제품 버전입니다: $ProductVersion"
    }
    $manifest.version = $ProductVersion
}

$currentBuild = [int]$manifest.builds.android.build
$newBuild = $currentBuild + 1
$manifest.builds.android.build = $newBuild

$utf8NoBom = [System.Text.UTF8Encoding]::new($false)
$newJson = ($manifest | ConvertTo-Json -Depth 20)
[System.IO.File]::WriteAllText($manifestPath, $newJson + [Environment]::NewLine, $utf8NoBom)

Write-Host "NOVA $($manifest.version) · Android build $currentBuild -> $newBuild"

try {
    & node (Join-Path $mobileRoot 'scripts\sync-version.mjs')
    if ($LASTEXITCODE -ne 0) {
        throw "버전 동기화 실패: exit $LASTEXITCODE"
    }

    & (Join-Path $mobileRoot 'scripts\build-android-release.ps1')
    if ($LASTEXITCODE -ne 0) {
        throw "Android Release 빌드 실패: exit $LASTEXITCODE"
    }

    & (Join-Path $mobileRoot 'scripts\deploy-android.ps1')
    if ($LASTEXITCODE -ne 0) {
        throw "Android 배포 실패: exit $LASTEXITCODE"
    }
} catch {
    [System.IO.File]::WriteAllText($manifestPath, $original, $utf8NoBom)
    & node (Join-Path $mobileRoot 'scripts\sync-version.mjs') | Out-Null
    throw
}

Write-Host "NOVA Android 배포 완료 · $($manifest.version) build $newBuild"
