param(
    [Parameter(Mandatory=$true)]
    [string]$UnsignedIpa
)

$ErrorActionPreference = 'Stop'

$mobileRoot = Split-Path -Parent $PSScriptRoot
$repoRoot = Split-Path -Parent $mobileRoot
$script = Join-Path $PSScriptRoot 'finalize-ios-unsigned.py'

$python = Get-Command python.exe -All -ErrorAction SilentlyContinue |
    Where-Object { $_.Source -and $_.Source -notmatch '\\WindowsApps\\' } |
    Select-Object -First 1

if (-not $python) {
    $python = Get-ChildItem "$env:LOCALAPPDATA\Python" -Recurse -Filter python.exe -File -ErrorAction SilentlyContinue |
        Select-Object -First 1
}

if (-not $python) {
    throw 'Python 3를 찾지 못했습니다.'
}

& $python.Source $script $UnsignedIpa --repo-root $repoRoot

if ($LASTEXITCODE -ne 0) {
    throw "iOS finalize failed with exit code $LASTEXITCODE"
}
