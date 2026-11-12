param(
    [switch]$NoClean
)

$ErrorActionPreference = 'Stop'

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$projectDir = [System.IO.Path]::GetFullPath((Join-Path $scriptDir '..'))
$venvDir = Join-Path $projectDir 'gui\.venv'
$python = Join-Path $venvDir 'Scripts\python.exe'

if (-not (Test-Path $python)) {
    Write-Host 'Creating GUI virtual environment...'
    python -m venv $venvDir
    if ($LASTEXITCODE -ne 0) {
        throw 'Could not create the GUI virtual environment'
    }
    & $python -m pip install --upgrade pip
    & $python -m pip install PySide6 pyinstaller
    if ($LASTEXITCODE -ne 0) {
        throw 'Could not install GUI dependencies'
    }
}

$arguments = @(
    '-m', 'PyInstaller',
    '--noconfirm',
    '--windowed',
    '--name', 'MirrorDesk',
    '--icon', (Join-Path $projectDir 'app\data\mirrordesk.ico'),
    '--version-file', (Join-Path $projectDir 'gui\version_info.txt'),
    '--distpath', (Join-Path $projectDir 'out\gui-build\dist'),
    '--workpath', (Join-Path $projectDir 'out\gui-build\work'),
    '--specpath', (Join-Path $projectDir 'out\gui-build'),
    '--exclude-module', 'PySide6.QtWebEngineCore',
    '--exclude-module', 'PySide6.QtWebEngineWidgets',
    (Join-Path $projectDir 'gui\mirrordesk.py')
)

if (-not $NoClean) {
    $arguments = @('-m', 'PyInstaller', '--noconfirm', '--clean') + $arguments[3..($arguments.Count - 1)]
}

Write-Host 'Building the desktop launcher...'
& $python @arguments
if ($LASTEXITCODE -ne 0) {
    throw 'PyInstaller failed'
}

$exe = Join-Path $projectDir 'out\gui-build\dist\MirrorDesk\MirrorDesk.exe'
$distDir = Split-Path -Parent $exe
Copy-Item -Path (Join-Path $projectDir 'app\data\mirrordesk.png') -Destination $distDir -Force
Copy-Item -Path (Join-Path $projectDir 'app\data\mirrordesk.ico') -Destination $distDir -Force
Write-Host "Launcher ready: $exe"
