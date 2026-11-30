#!/bin/bash
set -ex
RELEASE_DIR="$(cd "$(dirname ${BASH_SOURCE[0]})" && pwd)"
cd "$RELEASE_DIR"
. build_common
cd .. # root project dir

if [[ $# != 1 ]]
then
    echo "Syntax: $0 <arch>" >&2
    exit 1
fi

ARCH="$1"
LINUX_BUILD_DIR="$WORK_DIR/build-linux-$ARCH"

app/deps/adb_linux.sh
app/deps/sdl.sh linux native static
app/deps/dav1d.sh linux native static
app/deps/ffmpeg.sh linux native static
app/deps/libusb.sh linux native static

DEPS_INSTALL_DIR="$PWD/app/deps/work/install/linux-native-static"
ADB_INSTALL_DIR="$PWD/app/deps/work/install/adb-linux"

# Only the headers of the system libdrm and libva are used (the libraries are
# loaded at runtime), expose only their pkg-config files
SYSTEM_PC_DIR="$WORK_DIR/system-pkgconfig-linux-$ARCH"
mkdir -p "$SYSTEM_PC_DIR"
for pc in libdrm libva libva-drm
do
    pc_dir="$(pkg-config --variable=pcfiledir "$pc")"
    ln -sf "$pc_dir/$pc.pc" "$SYSTEM_PC_DIR/"
done

# Never fall back to system libs
unset PKG_CONFIG_PATH
export PKG_CONFIG_LIBDIR="$DEPS_INSTALL_DIR/lib/pkgconfig:$SYSTEM_PC_DIR"

# Custom CRT entry resolving __libc_start_main with the GLIBC_2.2.5 symbol
# version (app/src/linux/crtcompat.s), so the binary starts on older
# distributions; it replaces the stock Scrt1.o on the link line. The object
# must be linked first, ahead of the CRT the compiler driver adds by default.
CRT_COMPAT_OBJ="$WORK_DIR/crtcompat.o"
gcc -c app/src/linux/crtcompat.s -o "$CRT_COMPAT_OBJ"

rm -rf "$LINUX_BUILD_DIR"
meson setup "$LINUX_BUILD_DIR" \
    -Dc_args="-I$DEPS_INSTALL_DIR/include" \
    -Dc_link_args="-L$DEPS_INSTALL_DIR/lib" \
    --buildtype=release \
    --strip \
    -Db_lto=false \
    -Dcompile_server=false \
    -Dportable=true \
    -Dstatic=true
ninja -C "$LINUX_BUILD_DIR"

# Relink with the compatibility CRT first (drops the GLIBC_2.34
# __libc_start_main reference; see app/src/linux/crtcompat.s).
(
    cd "$LINUX_BUILD_DIR"
    ninja -t commands app/scrcpy | tail -1 | sed \
        -e "s|^cc |cc $CRT_COMPAT_OBJ -nostartfiles |" \
        | sh
)

# The glibc compatibility shim (app/src/glibc_compat.c) has two failure modes
# that only show up after linking, so both are verified on the final binary.
SHIM_OBJ="$LINUX_BUILD_DIR/app/scrcpy.p/src_glibc_compat.c.o"
SHIM_CFLAGS="-std=gnu11 -O2 -D_GNU_SOURCE -D_POSIX_C_SOURCE=200809L -D_XOPEN_SOURCE=700"

# 1. No shim definition may leak into the dynamic symbol table: the loader
#    would resolve the wrapper's own versioned reference back to the wrapper
#    and the first call would loop forever.
python3 "$RELEASE_DIR/../scripts/check_glibc_shim.py" \
    "$LINUX_BUILD_DIR/app/scrcpy" "$SHIM_OBJ"

# 2. Actually call every shim family with the real object file. A self-bound
#    wrapper hangs, so the test runs under a timeout.
SHIM_TEST="$WORK_DIR/glibc_compat_runtime_test"
gcc $SHIM_CFLAGS app/tests/shim/glibc_compat_runtime_test.c "$SHIM_OBJ" \
    -o "$SHIM_TEST" -lm -ldl -pthread
timeout 60 "$SHIM_TEST"

# libva is loaded at runtime, so that scrcpy also runs where it is not installed
if readelf -d "$LINUX_BUILD_DIR/app/scrcpy" | grep -qE 'NEEDED.*libva'
then
    echo "The scrcpy binary must not depend on libva," \
         "functions missing from app/src/vaapi_shim.c:" >&2
    nm -D --undefined-only "$LINUX_BUILD_DIR/app/scrcpy" \
        | awk '{print $2}' | grep -E '^(va|drm)[A-Z]' >&2
    exit 1
fi

# Group intermediate outputs into a 'dist' directory
mkdir -p "$LINUX_BUILD_DIR/dist"
cp "$LINUX_BUILD_DIR"/app/scrcpy "$LINUX_BUILD_DIR/dist/"
cp app/data/scrcpy.png "$LINUX_BUILD_DIR/dist/"
cp app/data/disconnected.png "$LINUX_BUILD_DIR/dist/"
cp app/scrcpy.1 "$LINUX_BUILD_DIR/dist/"
cp LICENSE "$LINUX_BUILD_DIR/dist"
cp -r "$ADB_INSTALL_DIR"/. "$LINUX_BUILD_DIR/dist/"
