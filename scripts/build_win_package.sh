#!/usr/bin/env bash
# Assemble the MirrorDesk Windows portable package from Linux.
#
# Inputs (all produced inside this repo):
#   release/work/build-win64/dist/     scrcpy.exe + SDL/ffmpeg/... DLLs + adb
#   out/server-build/scrcpy-server     Android server (or out/dist copy)
#   out/helper-build/scrcpy-bridge.apk companion APK
#   out/gui-build-win/dist/MirrorDesk/ PyInstaller GUI built under wine
#
# Output:
#   out/package/MirrorDesk-win/        portable tree, ready to zip
#
# The .ps1 package script stays the reference for builds done on Windows.
set -e
cd "$(dirname "$0")/.."
ROOT="$PWD"
PKG="$ROOT/out/package/MirrorDesk-win"

CLIENT_DIR="$ROOT/release/work/build-win64/dist"
SERVER="$ROOT/out/server-build/scrcpy-server"
APK="$ROOT/out/helper-build/scrcpy-bridge.apk"
GUI_DIST="$ROOT/out/gui-build-win/dist/MirrorDesk"

for path in "$CLIENT_DIR/scrcpy.exe" "$SERVER" "$APK" "$ROOT/app/data/mirrordesk.png" "$ROOT/app/data/mirrordesk.ico"; do
    if [[ ! -f "$path" ]]; then
        echo "Missing Windows artifact: $path" >&2
        exit 1
    fi
done

rm -rf "$PKG"
mkdir -p "$PKG"

# 1. native client + its DLLs + adb
cp "$CLIENT_DIR"/scrcpy.exe "$PKG/"
cp "$CLIENT_DIR"/*.dll "$PKG/"
cp "$CLIENT_DIR"/adb.exe "$CLIENT_DIR"/AdbWinApi.dll "$CLIENT_DIR"/AdbWinUsbApi.dll "$PKG/" 2>/dev/null || true

# 2. Android side
cp "$SERVER" "$PKG/scrcpy-server"
cp "$APK" "$PKG/scrcpy-bridge.apk"

# 3. GUI (PyInstaller one-folder build from wine); fall back to a source
#    launcher when the frozen bundle has not been built yet.
if [[ -x "$GUI_DIST/MirrorDesk.exe" ]]; then
    cp -r "$GUI_DIST/." "$PKG/"
else
    echo "NOTE: no frozen GUI (out/gui-build-win) — adding a source launcher." >&2
    mkdir -p "$PKG/gui"
    cp "$ROOT/gui/mirrordesk.py" "$ROOT/gui/x11embed.py" "$PKG/gui/" 2>/dev/null || \
        cp "$ROOT/gui/mirrordesk.py" "$PKG/gui/"
    cat > "$PKG/MirrorDesk.bat" <<'LAUNCHER'
@echo off
start "" pythonw "%~dp0gui\mirrordesk.py" %*
LAUNCHER
fi

# 3a. Qt on Windows links against the system ICU (icuuc.dll); wine does not
#     provide it and portable bundles should not rely on the system copy, so
#     the ICU runtime ships with the app. mscms.dll is a stub: wine's builtin
#     mscms aborts on functions Qt6Gui probes for color management (on real
#     Windows the system mscms is used and this stub is harmlessly shadowed).
ICU_BIN="$ROOT/out/icu-win/bin64"
if [[ -d "$ICU_BIN" ]]; then
    # Qt6 imports the suffix-free names (icuuc.dll), so ship only those.
    cp "$ICU_BIN"/icuuc76.dll "$PKG/_internal/PySide6/icuuc.dll"
    cp "$ICU_BIN"/icuin76.dll "$PKG/_internal/PySide6/icuin.dll"
    cp "$ICU_BIN"/icuio76.dll "$PKG/_internal/PySide6/icuio.dll"
    cp "$ICU_BIN"/icutu76.dll "$PKG/_internal/PySide6/icutu.dll"
    cp "$ICU_BIN"/icudt76.dll "$PKG/_internal/PySide6/icudt.dll"
    # QtCore also loads the versioned icudt76 name directly in places;
    # one extra copy costs 30MB but avoids a hard-to-debug load failure.
    cp "$ICU_BIN"/icudt76.dll "$PKG/_internal/PySide6/icudt76.dll"
    cp "$ROOT/out/win-python-full/tools/Lib/site-packages/PySide6/icudtl.dat" \
        "$PKG/_internal/PySide6/" 2>/dev/null || true
fi
cp "$ROOT/out/gui-build-win/dist/MirrorDesk/mscms.dll" "$PKG/" 2>/dev/null || true

# 3b. strip Qt modules/plugins MirrorDesk does not use (the PyInstaller
#     --exclude-module flags cover the Python side only; these are the raw
#     DLLs and plugin folders PySide6 ships). Keep icudt: QtCore needs it.
Q="$PKG/_internal/PySide6"
rm -f "$Q"/Qt6WebEngine*.dll "$Q"/Qt63D*.dll "$Q"/Qt6Charts*.dll \
      "$Q"/Qt6DataVis*.dll "$Q"/Qt6Designer*.dll "$Q"/Qt6Quick3D*.dll \
      "$Q"/Qt6Quick.dll "$Q"/Qt6Qml.dll "$Q"/Qt6Qml*.dll "$Q"/Qt6ShaderTools.dll \
      "$Q"/Qt6Pdf*.dll "$Q"/Qt6VirtualKeyboard*.dll "$Q"/Qt6Sensors*.dll \
      "$Q"/Qt6SerialPort*.dll "$Q"/Qt6Test*.dll "$Q"/Qt6Help*.dll \
      "$Q"/Qt6WebChannel*.dll "$Q"/Qt6QuickWidgets*.dll "$Q"/Qt6Positioning*.dll \
      "$Q"/Qt6Location*.dll "$Q"/Qt6RemoteObjects*.dll "$Q"/Qt6TextToSpeech*.dll \
      "$Q"/Qt6NetworkAuth*.dll "$Q"/av*.dll "$Q"/*.exe
rm -rf "$Q"/plugins/assetimporters "$Q"/plugins/qmltooling \
       "$Q"/plugins/sceneformats "$Q"/plugins/geoservices "$Q"/plugins/sqldrivers \
       "$Q"/plugins/canbus "$Q"/plugins/multimedia "$Q"/plugins/webview \
       "$Q"/plugins/networkinformation "$Q"/plugins/position "$Q"/plugins/sensors \
       "$Q"/plugins/renderplugins "$Q"/plugins/designer "$Q"/plugins/generic \
       "$Q"/plugins/geometryloaders "$Q"/plugins/renderers "$Q"/plugins/sceneparsers \
       "$Q"/plugins/scxmldatamodel "$Q"/plugins/texttospeech \
       "$Q"/plugins/vectorimageformats "$Q"/plugins/tls \
       "$Q"/plugins/platforminputcontexts

# 4. launcher helpers, icon, docs
cp "$ROOT/app/data/mirrordesk.ico" "$PKG/"
cp "$ROOT/LICENSE" "$PKG/LICENSE.txt"
cp "$ROOT/gui/README-fa.txt" "$PKG/README-fa.txt"
cp "$ROOT/gui/README-en.txt" "$PKG/README.txt"

# the scrcpy-side helper files users of upstream scrcpy expect
cp "$CLIENT_DIR"/scrcpy-noconsole.vbs "$PKG/" 2>/dev/null || true
cp "$ROOT/app/data/scrcpy-noconsole.vbs" "$PKG/" 2>/dev/null || true
cp "$CLIENT_DIR"/scrcpy.png "$CLIENT_DIR"/disconnected.png "$PKG/" 2>/dev/null || true

ls -la "$PKG" | head -30
echo "Windows package ready: $PKG"
