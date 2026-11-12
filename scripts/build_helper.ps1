param(
    [switch]$Install,
    [string]$BuildRoot
)

$ErrorActionPreference = "Continue"

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$projectDir = Resolve-Path (Join-Path $scriptDir "..")
$helperDir = Join-Path $projectDir "helper"
if (-not $BuildRoot) {
    $BuildRoot = Join-Path $projectDir "out\helper-build"
}
$BuildRoot = [System.IO.Path]::GetFullPath($BuildRoot)

$sdk = $env:ANDROID_HOME
if (-not $sdk) {
    $sdk = "C:\Users\$env:USERNAME\AppData\Local\Android\Sdk"
}
$platformJar = Join-Path $sdk "platforms\android-36.1\android.jar"
$buildTools = Join-Path $sdk "build-tools\36.1.0"
$aapt2 = Join-Path $buildTools "aapt2.exe"
$d8 = Join-Path $buildTools "d8.bat"
$zipalign = Join-Path $buildTools "zipalign.exe"
$apksigner = Join-Path $buildTools "apksigner.bat"

$jbr = "C:\Program Files\Android\Android Studio\jbr"
$javac = Join-Path $jbr "bin\javac.exe"
$jarTool = Join-Path $jbr "bin\jar.exe"
$keytool = Join-Path $jbr "bin\keytool.exe"
if (-not $env:JAVA_HOME) {
    $env:JAVA_HOME = $jbr
}
$env:PATH = "$jbr\bin$([System.IO.Path]::PathSeparator)$env:PATH"

foreach ($path in @($platformJar, $aapt2, $d8, $zipalign, $apksigner, $javac, $jarTool, $keytool)) {
    if (-not (Test-Path $path)) {
        throw "Missing build dependency: $path"
    }
}

$resDir = Join-Path $helperDir "res"
$srcDir = Join-Path $helperDir "src"
$manifest = Join-Path $helperDir "AndroidManifest.xml"
$keystore = Join-Path $helperDir "debug.keystore"

$resZip = Join-Path $BuildRoot "resources.zip"
$genDir = Join-Path $BuildRoot "gen"
$classesDir = Join-Path $BuildRoot "classes"
$classesJar = Join-Path $BuildRoot "classes.jar"
$dexDir = Join-Path $BuildRoot "dex"
$baseApk = Join-Path $BuildRoot "base.apk"
$unsignedApk = Join-Path $BuildRoot "unsigned.apk"
$alignedApk = Join-Path $BuildRoot "aligned.apk"
$signedApk = Join-Path $BuildRoot "scrcpy-bridge.apk"

foreach ($dir in @($BuildRoot, $genDir, $classesDir, $dexDir)) {
    if (Test-Path $dir) {
        Remove-Item -Recurse -Force $dir
    }
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
}
foreach ($file in @($resZip, $classesJar, $baseApk, $unsignedApk, $alignedApk, $signedApk)) {
    if (Test-Path $file) {
        Remove-Item -Force $file
    }
}

if (-not (Test-Path $keystore)) {
    Write-Host "Generating development keystore..."
    & $keytool -genkeypair -keystore $keystore -alias scrcpy -keyalg RSA -keysize 2048 -validity 10000 `
        -storepass android -keypass android -dname "CN=Scrcpy Bridge,O=Scrcpy,C=US"
    if ($LASTEXITCODE -ne 0) {
        throw "keytool failed"
    }
}

Write-Host "Compiling resources..."
& $aapt2 compile --dir $resDir -o $resZip
if ($LASTEXITCODE -ne 0) {
    throw "aapt2 compile failed"
}

Write-Host "Linking resources..."
& $aapt2 link -o $baseApk -I $platformJar --manifest $manifest -R $resZip --java $genDir `
    --min-sdk-version 24 --target-sdk-version 35 --version-code 4 --version-name "1.3" --auto-add-overlay
if ($LASTEXITCODE -ne 0) {
    throw "aapt2 link failed"
}

$sources = @()
$sources += Get-ChildItem -Path $srcDir -Recurse -Filter "*.java" | ForEach-Object { $_.FullName }
$sources += Get-ChildItem -Path $genDir -Recurse -Filter "*.java" | ForEach-Object { $_.FullName }

Write-Host "Compiling $($sources.Count) java sources..."
& $javac -encoding UTF-8 -classpath $platformJar -d $classesDir -source 8 -target 8 `
    -Xlint:-options -nowarn @sources
if ($LASTEXITCODE -ne 0) {
    throw "javac failed"
}

Push-Location $classesDir
try {
    & $jarTool cf $classesJar "."
    if ($LASTEXITCODE -ne 0) {
        throw "jar failed"
    }
} finally {
    Pop-Location
}

Write-Host "Dexing..."
& $d8 --classpath $platformJar --min-api 24 --output $dexDir $classesJar
if ($LASTEXITCODE -ne 0) {
    throw "d8 failed"
}

$dexFile = Join-Path $dexDir "classes.dex"
if (-not (Test-Path $dexFile)) {
    throw "classes.dex not generated"
}

Write-Host "Packaging APK..."
Copy-Item $baseApk $unsignedApk -Force
$python = (Get-Command python).Source
& $python -c "import zipfile,sys; z=zipfile.ZipFile(sys.argv[1],'a',zipfile.ZIP_DEFLATED); z.write(sys.argv[2],'classes.dex'); z.close()" $unsignedApk $dexFile
if ($LASTEXITCODE -ne 0) {
    throw "Could not add classes.dex to APK"
}

Write-Host "Aligning..."
& $zipalign -p -f 4 $unsignedApk $alignedApk
if ($LASTEXITCODE -ne 0) {
    throw "zipalign failed"
}

Write-Host "Signing..."
& $apksigner sign --ks $keystore --ks-key-alias scrcpy --ks-pass pass:android --key-pass pass:android `
    --out $signedApk $alignedApk
if ($LASTEXITCODE -ne 0) {
    throw "apksigner failed"
}

& $apksigner verify $signedApk
if ($LASTEXITCODE -ne 0) {
    throw "apksigner verification failed"
}

Write-Host "APK generated: $signedApk"
Write-Host ("Size: {0:N0} bytes" -f (Get-Item $signedApk).Length)

if ($Install) {
    $adb = Join-Path $sdk "platform-tools\adb.exe"
    Write-Host "Installing on device..."
    & $adb install -r $signedApk
    if ($LASTEXITCODE -ne 0) {
        throw "adb install failed"
    }
    Write-Host "Installed."
}
