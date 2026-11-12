param(
    [string]$Platform = "36.1",
    [string]$BuildTools = "36.1.0",
    [string]$Version = "5.0.1",
    [switch]$DebugBuild,
    [string]$BuildRoot
)

$ErrorActionPreference = "Stop"

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$projectDir = Resolve-Path (Join-Path $scriptDir "..")
$serverDir = Join-Path $projectDir "server"
if (-not $BuildRoot) {
    $BuildRoot = Join-Path $projectDir "out\server-build"
}
$BuildRoot = [System.IO.Path]::GetFullPath($BuildRoot)

$sdk = $env:ANDROID_HOME
if (-not $sdk) {
    $sdk = "C:\Users\$env:USERNAME\AppData\Local\Android\Sdk"
}
$platformDir = Join-Path $sdk "platforms\android-$Platform"
$buildToolsDir = Join-Path $sdk "build-tools\$BuildTools"
$androidJar = Join-Path $platformDir "android.jar"
$frameworkAidl = Join-Path $platformDir "framework.aidl"

$jbr = "C:\Program Files\Android\Android Studio\jbr"
$jbrBin = Join-Path $jbr "bin"
$javac = Join-Path $jbrBin "javac.exe"
$jarTool = Join-Path $jbrBin "jar.exe"
if (-not $env:JAVA_HOME) {
    $env:JAVA_HOME = $jbr
}
$env:PATH = "$jbrBin$([System.IO.Path]::PathSeparator)$env:PATH"

$aidl = Join-Path $buildToolsDir "aidl.exe"
$d8 = Join-Path $buildToolsDir "d8.bat"
$lambdaJar = Join-Path $buildToolsDir "core-lambda-stubs.jar"

foreach ($path in @($androidJar, $frameworkAidl, $javac, $jarTool, $aidl, $d8, $lambdaJar)) {
    if (-not (Test-Path $path)) {
        throw "Missing build dependency: $path"
    }
}

$classesDir = Join-Path $BuildRoot "classes"
$genDir = Join-Path $BuildRoot "gen"
$dexZip = Join-Path $BuildRoot "classes.zip"
$classesJar = Join-Path $BuildRoot "classes.jar"
$serverBinary = Join-Path $BuildRoot "scrcpy-server"

Write-Host "Platform:    android-$Platform"
Write-Host "Build-tools: $BuildTools"
Write-Host "Build dir:   $BuildRoot"

if (Test-Path $classesDir) { Remove-Item -Recurse -Force $classesDir }
if (Test-Path $genDir) { Remove-Item -Recurse -Force $genDir }
if (Test-Path $dexZip) { Remove-Item -Force $dexZip }
if (Test-Path $classesJar) { Remove-Item -Force $classesJar }
if (Test-Path $serverBinary) { Remove-Item -Force $serverBinary }
New-Item -ItemType Directory -Force -Path $classesDir, (Join-Path $genDir "com\genymobile\scrcpy") | Out-Null

$debugValue = if ($DebugBuild) { "true" } else { "false" }
$buildConfig = @"
package com.genymobile.scrcpy;

public final class BuildConfig {
  public static final boolean DEBUG = $debugValue;
  public static final String VERSION_NAME = "$Version";
}
"@
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText((Join-Path $genDir "com\genymobile\scrcpy\BuildConfig.java"), $buildConfig, $utf8NoBom)

Write-Host "Generating java from aidl..."
$aidlRoot = Join-Path $serverDir "src\main\aidl"
& $aidl "-o$genDir" "-I$aidlRoot" (Join-Path $aidlRoot "android\content\IOnPrimaryClipChangedListener.aidl")
if ($LASTEXITCODE -ne 0) { throw "aidl failed for clipboard listener" }
& $aidl "-o$genDir" "-I$aidlRoot" -p $frameworkAidl (Join-Path $aidlRoot "android\view\IDisplayWindowListener.aidl")
if ($LASTEXITCODE -ne 0) { throw "aidl failed for display window listener" }

$javaRoot = Join-Path $serverDir "src\main\java"
$sources = @()
$sources += Get-ChildItem -Path (Join-Path $javaRoot "com\genymobile\scrcpy") -Recurse -Filter "*.java" |
    ForEach-Object { $_.FullName }
$sources += Get-ChildItem -Path (Join-Path $javaRoot "android\content") -Filter "*.java" |
    ForEach-Object { $_.FullName }
$sources += Get-ChildItem -Path $genDir -Recurse -Filter "*.java" |
    ForEach-Object { $_.FullName }

Write-Host "Compiling $($sources.Count) java sources..."
$javacArgs = @(
    "-encoding", "UTF-8",
    "-bootclasspath", $androidJar,
    "-classpath", "$lambdaJar$([System.IO.Path]::PathSeparator)$genDir",
    "-d", $classesDir,
    "-source", "8",
    "-target", "8",
    "-Xlint:-options",
    "-nowarn"
) + $sources
& $javac @javacArgs
if ($LASTEXITCODE -ne 0) {
    throw "javac failed"
}

Write-Host "Packaging classes..."
Push-Location $classesDir
try {
    & $jarTool cf $classesJar "."
    if ($LASTEXITCODE -ne 0) { throw "jar failed" }
} finally {
    Pop-Location
}

Write-Host "Dexing..."
& $d8 --classpath $androidJar --min-api 21 --output $dexZip $classesJar
if ($LASTEXITCODE -ne 0) {
    throw "d8 failed"
}

Move-Item -Force $dexZip $serverBinary
Remove-Item -Recurse -Force $genDir, $classesDir
Remove-Item -Force $classesJar

Write-Host "Server generated: $serverBinary"
Write-Host ("Size: {0:N0} bytes" -f (Get-Item $serverBinary).Length)
