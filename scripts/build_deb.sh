#!/usr/bin/env bash
# Build the MirrorDesk .deb package from the assembled Linux package tree
# (out/package/mirrordesk-linux).
#
# Compatibility targets (x86_64, GTK/X11 desktops):
#   Ubuntu 20.04, 22.04, 24.04, 24.10+ and Debian 11+ derivatives.
#   The scrcpy client and adb are bundled statically, so the deb only needs
#   glibc >= 2.31, libxcb/X11 runtime libs and python3 >= 3.8 (PySide6 is
#   bundled by PyInstaller, so no python packages are required at runtime).
set -e
cd "$(dirname "$0")/.."
ROOT="$PWD"
PKG="$ROOT/out/package/mirrordesk-linux"
DEBROOT="$ROOT/out/deb/mirrordesk"
VERSION="${VERSION:-1.3.1}"

if [[ ! -x "$PKG/mirrordesk" ]]; then
    echo "Package tree missing; run: bash scripts/build_linux_package.sh" >&2
    exit 1
fi

# Refuse to ship a package whose real glibc floor exceeds what control promises.
FLOOR=$(find "$PKG" -type f \( -name '*.so*' -o -name MirrorDesk -o -name scrcpy -o -name adb \) -print0 \
    | xargs -0 -n1 sh -c 'objdump -T "$0" 2>/dev/null | grep -oE "GLIBC_2\.[0-9]+" | sort -uV | tail -1' \
    | sort -uV | tail -1)
echo "Package glibc floor: $FLOOR (control promises libc6 >= 2.30)"
if [[ "$FLOOR" > "GLIBC_2.30" ]]; then
    echo "ERROR: package needs $FLOOR but the control file promises 2.30." >&2
    echo "       Build the GUI on Ubuntu 20.04 (scripts/build_gui_linux.sh --python …)." >&2
    exit 1
fi

rm -rf "$DEBROOT"
mkdir -p "$DEBROOT/DEBIAN" \
    "$DEBROOT/opt/mirrordesk" \
    "$DEBROOT/usr/bin" \
    "$DEBROOT/usr/share/applications" \
    "$DEBROOT/usr/share/icons/hicolor/256x256/apps" \
    "$DEBROOT/usr/share/doc/mirrordesk"

# 1. Application files.
cp -r "$PKG/." "$DEBROOT/opt/mirrordesk/"
ln -sf /opt/mirrordesk/mirrordesk "$DEBROOT/usr/bin/mirrordesk"

# 2. Icon.
if [[ -f "$ROOT/app/data/mirrordesk.png" ]]; then
    cp "$ROOT/app/data/mirrordesk.png" \
        "$DEBROOT/usr/share/icons/hicolor/256x256/apps/mirrordesk.png"
fi

# 3. Desktop entry.
cat > "$DEBROOT/usr/share/applications/mirrordesk.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=MirrorDesk
Comment=Android screen mirroring and control
Comment[fa]=نمایش و کنترل صفحهٔ گوشی اندروید
Exec=/opt/mirrordesk/mirrordesk
Icon=mirrordesk
Terminal=false
Categories=Utility;Network;
StartupWMClass=MirrorDesk
DESKTOP

# 4. Docs.
cp "$ROOT/README.md" "$ROOT/README.fa.md" "$DEBROOT/usr/share/doc/mirrordesk/"
cp "$ROOT/LICENSE" "$DEBROOT/usr/share/doc/mirrordesk/"
gzip -9n -c "$ROOT/doc/deb/changelog" > "$DEBROOT/usr/share/doc/mirrordesk/changelog.gz" 2>/dev/null || true

# 5. Package control file.
mkdir -p "$ROOT/doc/deb"
if [[ ! -f "$ROOT/doc/deb/changelog" ]]; then
    cat > "$ROOT/doc/deb/changelog" <<CHANGELOG
mirrordesk ($VERSION) stable; urgency=medium

  * Linux release: embedded scrcpy client, companion APK and GUI.

 -- tscsam <tscsam@digitkey.online>  Sun, 30 Nov 2026 00:00:00 +0330
CHANGELOG
fi

# Depends is derived from what the bundled ELF files actually NEED and do
# not bundle (readelf -d … NEEDED minus the bundled .so files): the GTK3
# platform theme plugin Qt loads, cairo/pango/atk it pulls in, GL/EGL,
# wayland-cursor (Qt Wayland platform plugin), libdrm (scrcpy VA-API),
# libudev (scrcpy USB). The "name | namet64" alternatives cover both the
# pre-24.04 and the 24.04+ package names.
cat > "$DEBROOT/DEBIAN/control" <<CONTROL
Package: mirrordesk
Version: $VERSION
Section: utils
Priority: optional
Architecture: amd64
Maintainer: tscsam <tscsam@digitkey.online>
Depends: libc6 (>= 2.30), libx11-6, libxcb1, libxkbcommon0, libdbus-1-3, libgtk-3-0 (>= 3.0.0) | libgtk-3-0t64, libgdk-pixbuf-2.0-0 (>= 2.22.0) | libgdk-pixbuf-2.0-0t64, libgl1, libegl1, libdrm2, libudev1, libwayland-cursor0, libwayland-egl1, libglib2.0-0 (>= 2.30.0) | libglib2.0-0t64
Recommends: android-sdk-platform-tools-common | adb
Suggests: libva2
Installed-Size: $(du -sk "$DEBROOT/opt/mirrordesk" | cut -f1)
Homepage: https://github.com/TSCSAM-DEV/MirrorDesk
Description: Android screen mirroring and control on the Linux desktop
 MirrorDesk shows the screen of a connected Android phone inside its own
 window, with keyboard/mouse control, clipboard and file transfer, and a
 bilingual (English/Persian) interface. Based on scrcpy.
CONTROL

cat > "$DEBROOT/DEBIAN/postinst" <<'POSTINST'
#!/bin/sh
set -e
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database /usr/share/applications || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -f /usr/share/icons/hicolor || true
fi
chmod +x /opt/mirrordesk/mirrordesk /opt/mirrordesk/scrcpy /opt/mirrordesk/adb || true
exit 0
POSTINST
chmod 755 "$DEBROOT/DEBIAN/postinst"

cat > "$DEBROOT/DEBIAN/prerm" <<'PRERM'
#!/bin/sh
set -e
# Nothing to stop: the GUI restores the phone keyboard on exit itself.
exit 0
PRERM
chmod 755 "$DEBROOT/DEBIAN/prerm"

# 6. Build.
mkdir -p "$ROOT/out/deb"
OUTPUT="$ROOT/out/deb/mirrordesk_${VERSION}_amd64.deb"
dpkg-deb --root-owner-group --build "$DEBROOT" "$OUTPUT"
ls -la "$OUTPUT"
dpkg-deb --info "$OUTPUT" | head -20
