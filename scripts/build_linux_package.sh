#!/usr/bin/env bash
# Assemble the MirrorDesk Linux package:
#  - native scrcpy client built by release/build_linux.sh (out/build-linux-x86_64)
#  - adb bundled from the scrcpy deps step
#  - Android server + companion APK (built by scripts/build_server_helper.sh)
#  - PyInstaller GUI (out/gui-build-linux) or a source launcher as fallback
#
# Output: out/package/mirrordesk-linux/  (portable tree used by the deb too)
set -e

cd "$(dirname "$0")/.."
ROOT="$PWD"
PKG="$ROOT/out/package/mirrordesk-linux"

CLIENT_DIR="$ROOT/release/work/build-linux-x86_64/dist"
SERVER="$ROOT/out/server-build/scrcpy-server"
APK="$ROOT/out/helper-build/scrcpy-bridge.apk"

if [[ ! -x "$CLIENT_DIR/scrcpy" ]]; then
    echo "scrcpy client missing; run: bash release/build_linux.sh x86_64" >&2
    exit 1
fi
if [[ ! -f "$SERVER" ]]; then
    echo "scrcpy-server missing; run: bash scripts/build_server_helper.sh" >&2
    exit 1
fi
if [[ ! -f "$APK" ]]; then
    echo "scrcpy-bridge.apk missing; run: bash scripts/build_server_helper.sh" >&2
    exit 1
fi

rm -rf "$PKG"
mkdir -p "$PKG"

# 1. Native client + bundled adb.
cp "$CLIENT_DIR/scrcpy" "$PKG/"
cp -r "$CLIENT_DIR/adb" "$PKG/adb" 2>/dev/null || true
if [[ ! -x "$PKG/adb" ]]; then
    echo "bundled adb missing from $CLIENT_DIR" >&2
    exit 1
fi
chmod +x "$PKG/scrcpy" "$PKG/adb"

for png in scrcpy.png disconnected.png; do
    if [[ -f "$CLIENT_DIR/$png" ]]; then
        cp "$CLIENT_DIR/$png" "$PKG/"
    fi
done
cp "$ROOT/app/data/mirrordesk.png" "$PKG/"

# 2. Android side.
cp "$SERVER" "$PKG/scrcpy-server"
cp "$APK" "$PKG/scrcpy-bridge.apk"

# 3. GUI.
# Prefer the bundle built on the oldest supported base (Ubuntu 20.04 via the
# chroot), fall back to the one built on the host.
GUI_DIST="$ROOT/out/gui-build-linux-focal/dist/MirrorDesk"
[[ -x "$GUI_DIST/MirrorDesk" ]] || GUI_DIST="$ROOT/out/gui-build-linux/dist/MirrorDesk"
echo "GUI bundle: $GUI_DIST"
if [[ -x "$GUI_DIST/MirrorDesk" ]]; then
    # PyInstaller one-folder build: copy the bundle CONTENTS into gui/ so the
    # ELF lands at gui/MirrorDesk with gui/_internal next to it.
    mkdir -p "$PKG/gui"
    cp -r "$GUI_DIST/." "$PKG/gui/"
    cat > "$PKG/mirrordesk" <<'LAUNCHER'
#!/usr/bin/env bash
# Resolve through the /usr/bin symlink to the real /opt path.
TARGET="$0"
while [ -L "$TARGET" ]; do
    TARGET="$(readlink "$TARGET")"
    case "$TARGET" in
        /*) ;;
        *) TARGET="$(dirname "$0")/$TARGET" ;;
    esac
done
DIR="$(cd "$(dirname "$TARGET")" && pwd)"
cd "$DIR/gui"
exec ./MirrorDesk "$@"
LAUNCHER
else
    # Source launcher: PySide6 must be installed on the host.
    mkdir -p "$PKG/gui"
    cp "$ROOT/gui/mirrordesk.py" "$PKG/gui/"
    cat > "$PKG/mirrordesk" <<'LAUNCHER'
#!/usr/bin/env bash
DIR="$(cd "$(dirname "$0")" && pwd)"
exec python3 "$DIR/gui/mirrordesk.py" "$@"
LAUNCHER
fi
chmod +x "$PKG/mirrordesk"

# 4. Docs and licence.
cp "$ROOT/LICENSE" "$PKG/"
cp "$ROOT/README.md" "$PKG/"
cp "$ROOT/README.fa.md" "$PKG/"

ls -la "$PKG"
echo "Package ready: $PKG"
