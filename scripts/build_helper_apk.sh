#!/usr/bin/env bash
# Build the companion APK with the installed SDK (aapt2/javac/d8/apksigner).
#
# scripts/build_server_helper.sh insists on platforms/android-36.1 and
# build-tools/36.1.0, which this SDK does not have, and then silently reuses the
# previous artifacts. This script builds only the companion, from the versions
# that are really installed, and fails loudly on any error.
set -euo pipefail

cd "$(dirname "$0")/.."
ROOT="$PWD"

export JAVA_HOME="${JAVA_HOME:-/home/saman/android-build/jdk-17.0.21.1+2}"
export PATH="$JAVA_HOME/bin:$PATH"
SDK="${ANDROID_HOME:-/home/saman/android-build/sdk}"

BT="$SDK/build-tools/35.0.0"
PLATFORM="$SDK/platforms/android-35"
[[ -x "$BT/aapt2" ]] || { echo "aapt2 missing in $BT" >&2; exit 1; }
[[ -f "$PLATFORM/android.jar" ]] || { echo "android.jar missing in $PLATFORM" >&2; exit 1; }

OUT="$ROOT/out/helper-build"
rm -rf "$OUT"
mkdir -p "$OUT/gen" "$OUT/classes" "$OUT/dex"
APK="$OUT/scrcpy-bridge.apk"

KEYSTORE="$ROOT/helper/debug.keystore"
if [[ ! -f "$KEYSTORE" ]]; then
    keytool -genkeypair -keystore "$KEYSTORE" -storepass android \
        -keypass android -alias scrcpy -keyalg RSA -keysize 2048 \
        -validity 10000 -dname "CN=MirrorDesk"
fi

echo "== resources =="
"$BT/aapt2" compile --dir helper/res -o "$OUT/resources.zip"
"$BT/aapt2" link -o "$OUT/base.apk" \
    -I "$PLATFORM/android.jar" \
    --manifest helper/AndroidManifest.xml \
    --min-sdk-version 24 \
    --target-sdk-version 35 \
    -A helper/assets \
    "$OUT/resources.zip"

echo "== java =="
find helper/src -name '*.java' > "$OUT/sources.txt"
javac -source 11 -target 11 -Xlint:-options \
    -cp "$PLATFORM/android.jar:$OUT/base.apk" \
    -d "$OUT/classes" -h "$OUT/gen" \
    @"$OUT/sources.txt"
find "$OUT/gen" -name '*.java' >> "$OUT/sources.txt" || true

echo "== dex =="
"$BT/d8" --release --lib "$PLATFORM/android.jar" \
    --min-api 21 --output "$OUT/dex" $(find "$OUT/classes" -name '*.class')

( cd "$OUT/dex" && zip -q "$OUT/base.apk" classes.dex )
"$BT/zipalign" -f 4 "$OUT/base.apk" "$OUT/aligned.apk"
"$BT/apksigner" sign --ks "$KEYSTORE" --ks-pass pass:android \
    --out "$APK" "$OUT/aligned.apk"

echo "APK ready: $APK ($(stat -c %s "$APK") bytes)"
