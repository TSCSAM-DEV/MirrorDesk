#!/usr/bin/env bash
set -e

cd "$(dirname "$0")/.."

DIST=out/dist
mkdir -p "$DIST"

cp build-client/app/scrcpy.exe "$DIST/"
cp out/server-build/scrcpy-server "$DIST/"
cp out/helper-build/scrcpy-bridge.apk "$DIST/"
cp app/data/mirrordesk.png "$DIST/"
cp app/data/mirrordesk.ico "$DIST/"

SDK="${ANDROID_HOME:-$LOCALAPPDATA/Android/Sdk}"
ADB_DIR="$(cygpath -u "$SDK")/platform-tools"
cp "$ADB_DIR/adb.exe" "$DIST/"
cp "$ADB_DIR/AdbWinApi.dll" "$DIST/"
cp "$ADB_DIR/AdbWinUsbApi.dll" "$DIST/"

# Copy every non-system DLL required by the executable (transitively resolved by ldd).
ldd build-client/app/scrcpy.exe | awk '{print $3}' | grep '^/ucrt64/' | sort -u | while read -r dll; do
    cp -n "$dll" "$DIST/"
done

ls -la "$DIST"
