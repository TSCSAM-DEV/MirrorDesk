param(
    [string]$OutputRoot,
    [switch]$Zip
)

$ErrorActionPreference = 'Stop'

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$projectDir = [System.IO.Path]::GetFullPath((Join-Path $scriptDir '..'))
if (-not $OutputRoot) {
    $OutputRoot = Join-Path $projectDir 'out\package'
}

$name = 'MirrorDesk'
$guiDist = Join-Path $projectDir 'out\gui-build\dist\MirrorDesk'
$target = Join-Path $OutputRoot $name
$sdk = $env:ANDROID_HOME
if (-not $sdk) {
    $sdk = "C:\Users\$env:USERNAME\AppData\Local\Android\Sdk"
}
$adbDir = Join-Path $sdk 'platform-tools'

$required = @(
    (Join-Path $guiDist 'MirrorDesk.exe'),
    (Join-Path $projectDir 'build-client\app\scrcpy.exe'),
    (Join-Path $projectDir 'out\server-build\scrcpy-server'),
    (Join-Path $projectDir 'out\helper-build\scrcpy-bridge.apk'),
    (Join-Path $projectDir 'app\data\mirrordesk.png'),
    (Join-Path $projectDir 'app\data\mirrordesk.ico'),
    (Join-Path $adbDir 'adb.exe'),
    (Join-Path $adbDir 'AdbWinApi.dll'),
    (Join-Path $adbDir 'AdbWinUsbApi.dll')
)
foreach ($path in $required) {
    if (-not (Test-Path $path)) {
        throw "Missing build artifact: $path"
    }
}

if (Test-Path $target) {
    Remove-Item -Recurse -Force $target
}
New-Item -ItemType Directory -Force -Path $target | Out-Null

Write-Host 'Copying launcher...'
Copy-Item -Path (Join-Path $guiDist '*') -Destination $target -Recurse -Force

Write-Host 'Copying scrcpy runtime...'
Copy-Item -Path (Join-Path $projectDir 'build-client\app\scrcpy.exe') -Destination $target -Force
Copy-Item -Path (Join-Path $projectDir 'out\server-build\scrcpy-server') -Destination $target -Force
Copy-Item -Path (Join-Path $projectDir 'out\helper-build\scrcpy-bridge.apk') -Destination $target -Force
Copy-Item -Path (Join-Path $projectDir 'app\data\mirrordesk.png') -Destination $target -Force
Copy-Item -Path (Join-Path $projectDir 'app\data\mirrordesk.ico') -Destination $target -Force

Copy-Item -Path (Join-Path $adbDir 'adb.exe') -Destination $target -Force
Copy-Item -Path (Join-Path $adbDir 'AdbWinApi.dll') -Destination $target -Force
Copy-Item -Path (Join-Path $adbDir 'AdbWinUsbApi.dll') -Destination $target -Force

$distDir = Join-Path $projectDir 'out\dist'
Get-ChildItem -Path $distDir -Filter '*.dll' -File | ForEach-Object {
    $destination = Join-Path $target $_.Name
    if (-not (Test-Path $destination)) {
        Copy-Item -Path $_.FullName -Destination $destination
    }
}

Copy-Item -Path (Join-Path $projectDir 'LICENSE') -Destination $target -Force
Copy-Item -Path (Join-Path $projectDir 'gui\README-fa.txt') -Destination $target -Force
Copy-Item -Path (Join-Path $projectDir 'gui\README-en.txt') -Destination (Join-Path $target 'README.txt') -Force

Write-Host "Package ready: $target"

if ($Zip) {
    $zipPath = Join-Path $OutputRoot "$name-1.2.0.zip"
    if (Test-Path $zipPath) {
        Remove-Item -Force $zipPath
    }
    Write-Host 'Creating zip...'
    Compress-Archive -Path $target -DestinationPath $zipPath -CompressionLevel Optimal
    Write-Host "Zip ready: $zipPath"
}
