#!/usr/bin/env bash
# Build the MirrorDesk GUI on Linux with PyInstaller (one-folder bundle).
#
# The bundle's glibc floor is the floor of the PySide6 wheels it was built
# with, so build it on the OLDEST distribution you want to support (Ubuntu
# 20.04 / glibc 2.31 gives PySide6 6.6.x, floor 2.28). A bundle built on a
# newer release only runs there. This script measures the result and prints
# it, so the claim can be checked instead of assumed.
#
#   scripts/build_gui_linux.sh [--python /path/to/python] [--dist DIR] [--pyside6 VER]
#
# --python defaults to the venv in gui/.venv-linux (created on demand).
set -e
cd "$(dirname "$0")/.."
ROOT="$PWD"

PY=""
PYSIDE6=""
DIST="$ROOT/out/gui-build-linux/dist"
while [[ $# -gt 0 ]]; do
    case "$1" in
        --python)   PY="$2"; shift 2 ;;
        --dist)     DIST="$2"; shift 2 ;;
        --pyside6)  PYSIDE6="$2"; shift 2 ;;
        *) echo "Unknown argument: $1" >&2; exit 2 ;;
    esac
done

if [[ -z "$PY" ]]; then
    VENV="$ROOT/gui/.venv-linux"
    PY="$VENV/bin/python"
    if [[ ! -x "$PY" ]]; then
        echo "Creating the GUI virtual environment..."
        python3 -m venv "$VENV"
        "$PY" -m pip install --upgrade pip
        "$PY" -m pip install PySide6 pyinstaller
    fi
fi

if ! "$PY" -c "import PySide6, PyInstaller" 2>/dev/null; then
    if [[ -n "$PYSIDE6" ]]; then
        # PySide6 6.6 is the last series with Python 3.8 wheels; it needs a
        # PyInstaller of the same era.
        echo "Installing PySide6 $PYSIDE6 and PyInstaller..."
        "$PY" -m pip install "PySide6==$PYSIDE6" "pyinstaller<6.9"
    else
        echo "Installing PySide6 and PyInstaller..."
        "$PY" -m pip install PySide6 pyinstaller
    fi
fi

"$PY" -m PyInstaller \
    --noconfirm \
    --clean \
    --windowed \
    --name MirrorDesk \
    --icon "$ROOT/app/data/mirrordesk.png" \
    --paths "$ROOT/gui" \
    --distpath "$DIST" \
    --workpath "$ROOT/out/gui-build-linux/work" \
    --specpath "$ROOT/out/gui-build-linux" \
    --exclude-module PySide6.QtWebEngineCore \
    --exclude-module PySide6.QtWebEngineWidgets \
    "$ROOT/gui/mirrordesk.py"

BUNDLE="$DIST/MirrorDesk"
cp "$ROOT/app/data/mirrordesk.png" "$BUNDLE/"

# Report the real compatibility floor of what was just built.
FLOOR=$(find "$BUNDLE" -type f \( -name '*.so*' -o -name 'MirrorDesk' \) -print0 \
    | xargs -0 -n1 sh -c 'objdump -T "$0" 2>/dev/null | grep -oE "GLIBC_2\.[0-9]+" | sort -uV | tail -1' \
    | sort -uV | tail -1)
echo "Launcher ready: $BUNDLE/MirrorDesk"
echo "GUI bundle glibc floor: $FLOOR"
