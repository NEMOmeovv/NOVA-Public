$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $PSScriptRoot
$apk = Join-Path $root 'dist\NOVA-Android.apk'
$gradle = Join-Path $root 'android\app\build.gradle'
$tokenFile = Join-Path $root 'secure\deploy_token'
$configFile = Join-Path $root 'config\mobile.local.json'

$deployUrl = $env:NOVA_MOBILE_DEPLOY_URL
if ([string]::IsNullOrWhiteSpace($deployUrl) -and (Test-Path $configFile)) {
    $config = Get-Content $configFile -Raw | ConvertFrom-Json
    $deployUrl = [string]$config.deploy_url
}
if ([string]::IsNullOrWhiteSpace($deployUrl)) {
    throw 'Android deploy URL이 설정되지 않았습니다.'
}

if (-not (Test-Path $apk)) {
    throw "Release APK가 없습니다: $apk"
}
if (-not (Test-Path $tokenFile)) {
    throw "배포 토큰이 없습니다: $tokenFile"
}

$gradleText = Get-Content $gradle -Raw
$versionNameMatch = [regex]::Match($gradleText, 'versionName\s+"([^"]+)"')
$versionCodeMatch = [regex]::Match($gradleText, 'versionCode\s+(\d+)')
if (-not $versionNameMatch.Success -or -not $versionCodeMatch.Success) {
    throw 'Android 버전 정보를 build.gradle에서 읽지 못했습니다.'
}

$versionName = $versionNameMatch.Groups[1].Value
$versionCode = $versionCodeMatch.Groups[1].Value
$token = (Get-Content $tokenFile -Raw).Trim()
$sha256 = (Get-FileHash $apk -Algorithm SHA256).Hash.ToLowerInvariant()

$headers = @{
    Authorization = "Bearer $token"
    'X-NOVA-Version-Name' = $versionName
    'X-NOVA-Version-Code' = $versionCode
    'X-NOVA-SHA256' = $sha256
}

Write-Host "NOVA Android $versionName build $versionCode 배포 중..."

$params = @{
    Uri = $deployUrl
    Method = 'Put'
    Headers = $headers
    ContentType = 'application/vnd.android.package-archive'
    InFile = $apk
    TimeoutSec = 120
}
$response = Invoke-RestMethod @params

if (-not $response.ok) {
    throw 'NOVA 서버가 배포 성공을 확인하지 못했습니다.'
}
if ($response.sha256 -ne $sha256) {
    throw '서버 SHA-256 검증 결과가 로컬 APK와 다릅니다.'
}

Write-Host "배포 완료: $($response.version_name) build $($response.version_code)"
Write-Host "SHA-256: $($response.sha256)"
Write-Host "크기: $($response.size) bytes"
