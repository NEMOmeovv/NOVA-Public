$ErrorActionPreference = 'Stop'

param(
    [Parameter(Mandatory=$true)]
    [string]$Root
)

if ([string]::IsNullOrWhiteSpace($env:JAVA_HOME)) {
    $java = Get-Command java.exe -ErrorAction SilentlyContinue
    if ($java) {
        $env:JAVA_HOME = Split-Path -Parent (Split-Path -Parent $java.Source)
    }
}

if ([string]::IsNullOrWhiteSpace($env:JAVA_HOME)) {
    $adoptium = Get-ChildItem 'C:\Program Files\Eclipse Adoptium' -Directory -Filter 'jdk-*' -ErrorAction SilentlyContinue |
        Sort-Object Name -Descending |
        Select-Object -First 1
    if ($adoptium) {
        $env:JAVA_HOME = $adoptium.FullName
    }
}

if ([string]::IsNullOrWhiteSpace($env:JAVA_HOME) -or -not (Test-Path $env:JAVA_HOME)) {
    throw 'JDK를 찾지 못했습니다. JAVA_HOME을 설정하십시오.'
}

if ([string]::IsNullOrWhiteSpace($env:ANDROID_SDK_ROOT)) {
    $localSdk = Join-Path $Root '.android-sdk'
    $userSdk = if ($env:LOCALAPPDATA) { Join-Path $env:LOCALAPPDATA 'Android\Sdk' } else { '' }

    if (Test-Path $localSdk) {
        $env:ANDROID_SDK_ROOT = $localSdk
    } elseif ($userSdk -and (Test-Path $userSdk)) {
        $env:ANDROID_SDK_ROOT = $userSdk
    }
}

if ([string]::IsNullOrWhiteSpace($env:ANDROID_SDK_ROOT) -or -not (Test-Path $env:ANDROID_SDK_ROOT)) {
    throw 'Android SDK를 찾지 못했습니다. ANDROID_SDK_ROOT를 설정하십시오.'
}

$env:PATH = "$env:JAVA_HOME\bin;$env:ANDROID_SDK_ROOT\platform-tools;$env:PATH"
