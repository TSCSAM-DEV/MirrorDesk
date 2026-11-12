param(
    [switch]$SkipZip,
    [switch]$SkipGui
)

$ErrorActionPreference = 'Stop'

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$projectDir = [System.IO.Path]::GetFullPath((Join-Path $scriptDir '..'))

& (Join-Path $scriptDir 'build_server.ps1')
if ($LASTEXITCODE -ne 0) {
    throw 'Server build failed'
}

& (Join-Path $scriptDir 'build_helper.ps1')
if ($LASTEXITCODE -ne 0) {
    throw 'Helper build failed'
}

if (-not $SkipGui) {
    & (Join-Path $scriptDir 'build_gui.ps1')
    if ($LASTEXITCODE -ne 0) {
        throw 'GUI build failed'
    }
}

$bash = Join-Path $projectDir 'out\msys2\msys64\usr\bin\bash.exe'
if (Test-Path $bash) {
    $unixProject = '/c/' + (($projectDir -replace ':', '') -replace '\\', '/')
    & $bash -lc "export MSYSTEM=UCRT64; export PATH=/ucrt64/bin:/usr/bin:/bin; cd '$unixProject' && bash scripts/make_dist.sh"
    if ($LASTEXITCODE -ne 0) {
        throw 'make_dist failed'
    }
} else {
    Write-Warning 'MSYS2 bash not found; skipping out\dist refresh.'
}

if ($SkipZip) {
    & (Join-Path $scriptDir 'build_package.ps1')
} else {
    & (Join-Path $scriptDir 'build_package.ps1') -Zip
}
if ($LASTEXITCODE -ne 0) {
    throw 'Package build failed'
}

& (Join-Path $scriptDir 'build_installer.ps1') -SkipIfMissing

Write-Host 'All artifacts rebuilt.'
