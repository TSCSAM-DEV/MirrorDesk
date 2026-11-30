#!/usr/bin/env bash
# Build the scrcpy Android server and the MirrorDesk companion APK on Linux.
#
# Requires: JDK 17+, Android SDK platforms android-36.1 + build-tools 36.1.0
# via $ANDROID_HOME (apt: openjdk-17-jdk-headless; SDK from Android Studio).
#
# If the SDK is unavailable, existing artifacts under out/server-build and
# out/helper-build are kept and reused instead.
set -e
cd "$(dirname "$0")/.."
ROOT="$PWD"
OUT="$ROOT/out"

PLATFORM="36.1"
BUILD_TOOLS="36.1.0"
SCRCPY_VERSION="5.0.1"

SDK="${ANDROID_HOME:-$HOME/Android/Sdk}"
PLATFORM_DIR="$SDK/platforms/android-$PLATFORM"
BUILD_TOOLS_DIR="$SDK/build-tools/$BUILD_TOOLS"

if [[ ! -f "$PLATFORM_DIR/android.jar" || ! -x "$BUILD_TOOLS_DIR/d8" ]]; then
    echo "Android SDK not found at: $SDK"
    echo "Keep the existing server/APK artifacts (nothing to build)."
    exit 0
fi

JAVA_BIN="$(dirname "$(readlink -f "$(which javac)")")"
export PATH="$JAVA_BIN:$PATH"

echo "== scrcpy server =="
SERVER_CLASSES="$OUT/server-build/classes"
SERVER_GEN="$OUT/server-build/gen"
SERVER_JAR="$OUT/server-build/classes.jar"
SERVER="$OUT/server-build/scrcpy-server"
rm -rf "$SERVER_CLASSES" "$SERVER_GEN" "$SERVER_JAR" "$SERVER"
mkdir -p "$SERVER_CLASSES" "$SERVER_GEN"

find server/src -name '*.java' > "$OUT/server-build/sources.txt"
"$BUILD_TOOLS_DIR/aidl" -o "$SERVER_GEN" -I server/src \
    server/src/com/genymobile/scrcpy/ISystemUtils.aidl 2>/dev/null || true

"$JAVA_BIN/javac" -source 11 -target 11 \
    -cp "$PLATFORM_DIR/android.jar" \
    -d "$SERVER_CLASSES" \
    -h "$SERVER_GEN" \
    @"$OUT/server-build/sources.txt"

find "$SERVER_CLASSES" -name '*.class' | "$JAVA_BIN/jar" cf "$SERVER_JAR" \
    --change-directory="$SERVER_CLASSES" .

"$BUILD_TOOLS_DIR/d8" --release --lib "$PLATFORM_DIR/android.jar" \
    --min-api 21 --output "$OUT/server-build/dex" "$SERVER_JAR"
cd "$OUT/server-build/dex" && "$JAVA_BIN/jar" cf "$SERVER" classes.dex
cd "$ROOT"
"$JAVA_BIN/jar" uf "$SERVER" -C "$SERVER_CLASSES" . --change-directory="$ROOT" .

cat > "$OUT/server-build/scrcpy-server.manifest" <<MANIFEST
Manifest-Version: 1.0
Class-Path: classes.dex
	Application: scrcpy
	Maven-Version: $SCRCPY_VERSION
	Built-By: scrcpy-build
MANIFEST
echo "Server ready: $SERVER"

echo "== companion APK (helper) =="
HELPER="$OUT/helper-build"
mkdir -p "$HELPER/gen" "$HELPER/classes" "$HELPER/dex"
HELPER_APK="$HELPER/scrcpy-bridge.apk"

KEYSTORE="$ROOT/helper/debug.keystore"
if [[ ! -f "$KEYSTORE" ]]; then
    "$JAVA_BIN/keytool" -genkeypair -keystore "$KEYSTORE" -storepass mirrordesk \
        -keypass mirrordesk -alias mirror -keyalg RSA -keysize 2048 \
        -validity 10000 -dname "CN=MirrorDesk"
fi

"$BUILD_TOOLS_DIR/aapt2" compile --dir helper/res -o "$HELPER/resources.zip"
"$BUILD_TOOLS_DIR/aapt2" link -o "$HELPER/base.apk" \
    -I "$PLATFORM_DIR/android.jar" \
    --manifest helper/AndroidManifest.xml \
    -A helper/assets \
    "$HELPER/resources.zip"

find helper/src -name '*.java' > "$HELPER/sources.txt"
"$BUILD_TOOLS_DIR/javac" -source 11 -target 11 \
    -cp "$PLATFORM_DIR/android.jar:$HELPER/base.apk" \
    -d "$HELPER/classes" -h "$HELPER/gen" \
    @"$HELPER/sources.txt"
find "$HELPER/gen" -name '*.java' >> "$HELPER/sources.txt" || true

"$BUILD_TOOLS_DIR/d8" --release --lib "$PLATFORM_DIR/android.jar" \
    --min-api 21 --output "$HELPER/dex" $(find "$HELPER/classes" -name '*.class')

cd "$HELPER/dex" && zip -q "$HELPER/base.apk" classes.dex && cd "$ROOT"
"$BUILD_TOOLS_DIR/zipalign" -f 4 "$HELPER/base.apk" "$HELPER/aligned.apk"
"$BUILD_TOOLS_DIR/apksigner" sign --ks "$KEYSTORE" --ks-pass pass:mirrordesk \
    --out "$HELPER_APK" "$HELPER/aligned.apk"

echo "APK ready: $HELPER_APK"
