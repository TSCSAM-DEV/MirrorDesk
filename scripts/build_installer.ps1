param(
    [switch]$SkipIfMissing
)

$ErrorActionPreference = 'Stop'

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$projectDir = [System.IO.Path]::GetFullPath((Join-Path $scriptDir '..'))
$iss = Join-Path $scriptDir 'installer.iss'

$candidates = @(
    (Join-Path $projectDir 'out\inno\ISCC.exe'),
    'C:\Program Files (x86)\Inno Setup 7\ISCC.exe',
    'C:\Program Files\Inno Setup 7\ISCC.exe',
    'C:\Program Files (x86)\Inno Setup 6\ISCC.exe',
    'C:\Program Files\Inno Setup 6\ISCC.exe'
)
$iscc = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) {
    $command = Get-Command ISCC.exe -ErrorAction SilentlyContinue
    if ($command) {
        $iscc = $command.Source
    }
}
if (-not $iscc) {
    if ($SkipIfMissing) {
        Write-Warning 'Inno Setup (ISCC.exe) was not found; skipping the installer.'
        exit 0
    }
    throw 'Inno Setup (ISCC.exe) was not found. Install it or put it in out\inno.'
}

Write-Host "Compiling the installer with $iscc ..."
& $iscc $iss
if ($LASTEXITCODE -ne 0) {
    throw 'Inno Setup compilation failed'
}

$setup = Join-Path $projectDir 'out\installer\MirrorDesk-Setup-x64.exe'
Write-Host "Installer ready: $setup"
