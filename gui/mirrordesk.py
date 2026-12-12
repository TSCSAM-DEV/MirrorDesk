"""MirrorDesk — a bilingual desktop front-end for Android screen mirroring."""

from __future__ import annotations

import ctypes
import os
import posixpath
import re
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import (
    QEvent,
    QRect,
    QObject,
    QPoint,
    QProcess,
    QSettings,
    QSize,
    Qt,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QGuiApplication,
    QCursor,
    QDesktopServices,
    QIcon,
    QPainter,
    QPalette,
    QPixmap,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

APP_NAME = "MirrorDesk"
APP_VERSION = "1.3.2"
SCRCPY_VERSION = "5.0.1"
HELPER_PACKAGE = "com.scrcpy.bridge"
HELPER_IME = "com.scrcpy.bridge/.ScrcpyImeService"
HELPER_VERSION = "1.3"
PHONE_WINDOW_TITLE = "MirrorDesk-phone"

LANGUAGE_EN = "en"
LANGUAGE_FA = "fa"
_language = LANGUAGE_EN


def set_language(code: str) -> None:
    global _language
    _language = LANGUAGE_FA if str(code).lower().startswith("fa") else LANGUAGE_EN


def is_rtl() -> bool:
    return _language == LANGUAGE_FA


def T(en: str, fa: str) -> str:
    """Return the English or Persian variant of a UI string."""
    return fa if _language == LANGUAGE_FA else en


IS_WINDOWS = os.name == "nt"
CREATE_NO_WINDOW = 0x08000000 if IS_WINDOWS else 0

KEYBOARD_MODES = ("sdk", "uhid")
KEYBOARD_MIGRATION_KEY = "keyboard_text_migrated_v2"

# A desktop input method (IBus, Fcitx) claims non-Latin keys through XIM and
# through D-Bus, and then no text event ever reaches SDL: Persian typed on the
# PC keyboard stays on the PC. The client is started with the desktop input
# method removed from its environment, so XKB alone translates the key and SDL
# delivers the character, exactly like the Windows build does.
SCRCPY_ENV_DROP = (
    "XMODIFIERS",
    "GTK_IM_MODULE",
    "QT_IM_MODULE",
    "SDL_IM_MODULE",
    "DBUS_SESSION_BUS_ADDRESS",
)


def scrcpy_environment() -> dict[str, str] | None:
    """Environment for the scrcpy client process.

    Returns None on Windows, where no desktop input method is in the way and
    inheriting the caller's environment is correct.
    """
    if IS_WINDOWS:
        return None
    env = dict(os.environ)
    for name in SCRCPY_ENV_DROP:
        env.pop(name, None)
    env["XMODIFIERS"] = "@im=none"
    env["SDL_IM_MODULE"] = "none"
    return env


def normalize_keyboard_mode(value: object) -> str:
    mode = str(value or "").strip().lower()
    return mode if mode in KEYBOARD_MODES else "sdk"


def migrate_keyboard_setting(settings: QSettings) -> None:
    """Force the Unicode keyboard mode once: UHID can never type Persian."""
    if str(settings.value(KEYBOARD_MIGRATION_KEY, "0")).strip().lower() in ("1", "true", "yes"):
        return
    settings.setValue("keyboard", "sdk")
    settings.setValue(KEYBOARD_MIGRATION_KEY, "1")
    settings.sync()

# Win32 window embedding constants.
GWL_STYLE = -16
WS_CHILD = 0x40000000
WS_VISIBLE = 0x10000000
WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000
WS_MINIMIZEBOX = 0x00020000
WS_MAXIMIZEBOX = 0x00010000
WS_SYSMENU = 0x00080000
WS_POPUP = 0x80000000
SW_HIDE = 0
SW_SHOW = 5
SW_MINIMIZE = 6
SWP_NOZORDER = 0x0004
SWP_FRAMECHANGED = 0x0020
SWP_SHOWWINDOW = 0x0040
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001

# Keyboard messages forwarded to the embedded SDL window.
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_CHAR = 0x0102
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
GA_ROOT = 2

# Virtual keys that Windows marks as "extended" in the key message lParam.
_EXTENDED_VKS = {
    0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28,  # page/insert/arrows
    0x2D, 0x2E, 0x5B, 0x5C, 0x5D, 0x6F, 0xA3, 0xA5,  # ins/del/win/menu/div
}

if IS_WINDOWS:
    _user32 = ctypes.windll.user32
    _kernel32 = ctypes.windll.kernel32
    _user32.SetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ulong]
    _user32.SetWindowLongW.restype = ctypes.c_long
    _user32.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
    _user32.GetWindowLongW.restype = ctypes.c_long
    _user32.SetParent.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    _user32.SetParent.restype = ctypes.c_void_p
    _user32.MoveWindow.argtypes = [
        ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, ctypes.c_int, ctypes.c_bool,
    ]
    _user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
    _user32.IsWindow.argtypes = [ctypes.c_void_p]
    _user32.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    _user32.GetForegroundWindow.restype = ctypes.c_void_p
    _user32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
    _user32.SetForegroundWindow.restype = ctypes.c_bool
    _user32.SetFocus.argtypes = [ctypes.c_void_p]
    _user32.SetFocus.restype = ctypes.c_void_p
    _user32.GetFocus.restype = ctypes.c_void_p
    _user32.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    _user32.GetAncestor.restype = ctypes.c_void_p
    _user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    _user32.GetWindowThreadProcessId.restype = ctypes.c_ulong
    _user32.AttachThreadInput.argtypes = [
        ctypes.c_ulong, ctypes.c_ulong, ctypes.c_bool,
    ]
    _user32.AttachThreadInput.restype = ctypes.c_bool
    _user32.PostMessageW.argtypes = [
        ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p,
    ]
    _user32.PostMessageW.restype = ctypes.c_bool
    _user32.MapVirtualKeyW.argtypes = [ctypes.c_uint, ctypes.c_uint]
    _user32.MapVirtualKeyW.restype = ctypes.c_uint
    _user32.GetGUIThreadInfo.argtypes = [ctypes.c_ulong, ctypes.c_void_p]
    _user32.GetGUIThreadInfo.restype = ctypes.c_bool
    _user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    _user32.GetAsyncKeyState.restype = ctypes.c_short
    _kernel32.GetCurrentThreadId.restype = ctypes.c_ulong
else:
    _user32 = None
    _kernel32 = None

if not IS_WINDOWS:
    try:
        import x11embed
    except ImportError:  # e.g. running from another directory
        x11embed = None

    IS_X11 = bool(x11embed and x11embed.is_x11())
else:
    x11embed = None
    IS_X11 = False

# Only Windows (SetParent) and X11 (XReparentWindow) can host another
# process's window; Wayland cannot, so the phone then keeps its own window.
CAN_EMBED = IS_WINDOWS or IS_X11


ICON_SETTINGS = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3.2"/><path d="M19.4 15a1.7 1.7 0 0 0 .34 1.87l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.7 1.7 0 0 0-1.87-.34 1.7 1.7 0 0 0-1 1.55V21a2 2 0 1 1-4 0v-.09a1.7 1.7 0 0 0-1.11-1.55 1.7 1.7 0 0 0-1.87.34l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.7 1.7 0 0 0 4.6 15a1.7 1.7 0 0 0-1.55-1H3a2 2 0 1 1 0-4h.09A1.7 1.7 0 0 0 4.6 8.9a1.7 1.7 0 0 0-.34-1.87l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.7 1.7 0 0 0 8.96 4.6h.01A1.7 1.7 0 0 0 10 3.05V3a2 2 0 1 1 4 0v.09a1.7 1.7 0 0 0 1 1.55 1.7 1.7 0 0 0 1.87-.34l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.7 1.7 0 0 0-.34 1.87v.01a1.7 1.7 0 0 0 1.55 1H21a2 2 0 1 1 0 4h-.09a1.7 1.7 0 0 0-1.55 1z"/></svg>"""
ICON_FOLDER = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>"""
ICON_TERMINAL = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 9l3 3-3 3M13 15h4"/></svg>"""
ICON_INFO = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round"><circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/></svg>"""
ICON_PHONE = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><rect x="7" y="2.5" width="10" height="19" rx="2.5"/><path d="M10.5 5.5h3M11 18.5h2"/></svg>"""
ICON_MINIMIZE = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.7" stroke-linecap="round"><path d="M5 12h14"/></svg>"""
ICON_MAXIMIZE = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.6" stroke-linejoin="round"><rect x="6" y="6" width="12" height="12" rx="1.2"/></svg>"""
ICON_RESTORE = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.6" stroke-linejoin="round"><path d="M9 9V6.5A1.5 1.5 0 0 1 10.5 5h7A1.5 1.5 0 0 1 19 6.5v7a1.5 1.5 0 0 1-1.5 1.5H15"/><rect x="5" y="9" width="10" height="10" rx="1.2"/></svg>"""
ICON_CLOSE = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.7" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18"/></svg>"""
ICON_POWER = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round"><path d="M12 3v9"/><path d="M6.4 6.4a8 8 0 1 0 11.2 0"/></svg>"""
ICON_BACK = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M14.5 6.5 9 12l5.5 5.5"/></svg>"""
ICON_HOME = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M4 10.5 12 4l8 6.5"/><path d="M6.5 9.5V20h11V9.5"/></svg>"""
ICON_RECENTS = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><rect x="8" y="8" width="11" height="11" rx="1.6"/><path d="M5 15.5V6.5A1.5 1.5 0 0 1 6.5 5h9"/></svg>"""


def parse_rotation(text: str) -> int | None:
    """Extract the 0/90/180/270 display rotation from adb dumpsys output."""
    if not text:
        return None
    patterns = (
        (r"mCurrentRotation\s*=\s*ROTATION_(\d{2,3})\b", 90),
        (r"mCurrentRotation\s*=\s*([0-3])\b", 1),
        (r"SurfaceOrientation:\s*([0-3])\b", 1),
        (r"mRotation\s*=\s*ROTATION_(\d{2,3})\b", 90),
        (r"ROTATION_(0|90|180|270)\b", 90),
        (r"mCurrentOrientation\s*=\s*([0-3])\b", 1),
        (r"\brotation[=:]\s*([0-3])\b", 1),
    )
    for pattern, scale in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if not match:
            continue
        value = int(match.group(1))
        if scale == 90:
            if value == 0:
                return 0
            if value == 90:
                return 1
            if value == 180:
                return 2
            if value == 270:
                return 3
        elif 0 <= value <= 3:
            return value
    return None


def query_rotation(adb: str, serial: str) -> int | None:
    """Ask the device which way its screen is rotated (1 and 3 are landscape)."""
    commands = (
        "dumpsys window displays | grep -E 'mRotation|mCurrentRotation|rotation'",
        "dumpsys input | grep -i 'SurfaceOrientation'",
        "dumpsys display | grep -i 'orientation'",
    )
    for command in commands:
        try:
            result = hidden_run(
                [adb, "-s", serial, "shell", command], timeout=6
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        rotation = parse_rotation((result.stdout or "") + (result.stderr or ""))
        if rotation is not None:
            return rotation
    return None


def app_dir() -> Path:
    override = os.environ.get("MIRRORDESK_HOME")
    if getattr(sys, "frozen", False):
        folder = Path(sys.executable).resolve().parent
        if override:
            return Path(override).resolve()
        # Linux layout: the GUI bundle sits in gui/ with scrcpy and adb one
        # level above; on Windows the bundle folder IS the app folder.
        parent = folder.parent
        if not IS_WINDOWS and (parent / "scrcpy").exists():
            return parent
        return folder
    if override:
        # Running from source: MIRRORDESK_HOME points at an assembled package
        # (out/package/mirrordesk-linux) instead of out/dist.
        return Path(override).resolve()
    return Path(__file__).resolve().parents[1] / "out" / "dist"


def asset_path(name: str) -> Path | None:
    base = app_dir()
    candidates = [base / name, Path(__file__).resolve().parents[1] / "app" / "data" / name]
    for path in candidates:
        if path.exists():
            return path
    return None


def svg_pixmap(svg: str, size: int, color: str) -> QPixmap:
    renderer = QSvgRenderer(svg.replace("{color}", color).encode("utf-8"))
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    return pixmap


_LOG_PATH: Path | None = None


def _log_file() -> Path | None:
    """~/.cache/MirrorDesk/mirrordesk.log (or $MD_LOG_FILE when set)."""
    global _LOG_PATH
    if _LOG_PATH is not None:
        return _LOG_PATH
    override = os.environ.get("MD_LOG_FILE")
    if override:
        _LOG_PATH = Path(override)
    else:
        _LOG_PATH = Path.home() / ".cache" / "MirrorDesk" / "mirrordesk.log"
    try:
        _LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        # keep the file bounded: start fresh once it passes 1 MB
        if _LOG_PATH.exists() and _LOG_PATH.stat().st_size > 1_000_000:
            _LOG_PATH.unlink()
    except OSError:
        _LOG_PATH = None
    return _LOG_PATH


def _log_to_file(line: str) -> None:
    path = _log_file()
    if path is None:
        return
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write(time.strftime("%H:%M:%S ") + line + "\n")
    except OSError:
        pass


def hidden_run(args: list[str], timeout: float = 15) -> subprocess.CompletedProcess:
    return subprocess.run(
        args,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=CREATE_NO_WINDOW,
    )


def shell_quote(value: str) -> str:
    return "'" + value.replace("'", "'\\''") + "'"


@dataclass
class Device:
    serial: str
    state: str
    model: str

    @property
    def label(self) -> str:
        name = self.model.replace("_", " ").strip() or T("Android device", "دستگاه اندروید")
        return f"{name} — {self.serial}"

    @property
    def usable(self) -> bool:
        return self.state == "device"


class _Rect(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class _GuiThreadInfo(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_ulong),
        ("flags", ctypes.c_ulong),
        ("hwndActive", ctypes.c_void_p),
        ("hwndFocus", ctypes.c_void_p),
        ("hwndCapture", ctypes.c_void_p),
        ("hwndMenuOwner", ctypes.c_void_p),
        ("hwndMoveSize", ctypes.c_void_p),
        ("hwndCaret", ctypes.c_void_p),
        ("rcCaret", ctypes.c_long * 4),
    ]


def window_has_keyboard_focus(hwnd: int) -> bool:
    """True if the window's own thread currently reports it as focused."""
    if not (IS_WINDOWS and hwnd and _user32.IsWindow(hwnd)):
        return False
    try:
        thread = _user32.GetWindowThreadProcessId(hwnd, None)
        if not thread:
            return False
        info = _GuiThreadInfo()
        info.cbSize = ctypes.sizeof(info)
        if not _user32.GetGUIThreadInfo(thread, ctypes.byref(info)):
            return False
        return int(info.hwndFocus or 0) == int(hwnd)
    except Exception:
        return False


def _window_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    if not (IS_WINDOWS and hwnd and _user32.IsWindow(hwnd)):
        return None
    rect = _Rect()
    if not _user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    return (
        rect.left,
        rect.top,
        max(1, rect.right - rect.left),
        max(1, rect.bottom - rect.top),
    )


def focus_embedded(hwnd: int, parent: int = 0) -> bool:
    """Give real keyboard focus to the embedded (cross-process) window.

    SDL only accepts text input when its window is the foreground window, which
    a WS_CHILD window can never be.  Briefly promoting the window to a
    borderless top-level at the same screen position lets SDL take focus; it
    keeps that focus when the window is placed back into the container.
    Returns True when the focus request succeeded.
    """
    if not (IS_WINDOWS and hwnd and _user32.IsWindow(hwnd)):
        return False
    try:
        if window_has_keyboard_focus(hwnd):
            return True
        rect = _window_rect(hwnd)
        if rect is None:
            return False
        left, top, width, height = rect
        _user32.SetParent(hwnd, None)
        style = _user32.GetWindowLongW(hwnd, GWL_STYLE)
        style &= ~WS_CHILD & 0xFFFFFFFF
        style = (style | WS_POPUP | WS_VISIBLE) & 0xFFFFFFFF
        _user32.SetWindowLongW(hwnd, GWL_STYLE, style)
        _user32.SetWindowPos(
            hwnd, 0, left, top, width, height,
            SWP_NOZORDER | SWP_FRAMECHANGED | SWP_SHOWWINDOW,
        )
        _user32.SetForegroundWindow(hwnd)
        current_tid = _kernel32.GetCurrentThreadId()
        target_tid = _user32.GetWindowThreadProcessId(hwnd, None)
        attached = False
        if target_tid and target_tid != current_tid:
            attached = bool(
                _user32.AttachThreadInput(current_tid, target_tid, True)
            )
        focused = False
        try:
            for _ in range(10):
                _user32.SetFocus(hwnd)
                if _user32.GetFocus() == hwnd:
                    focused = True
                    break
                time.sleep(0.02)
        finally:
            if attached:
                _user32.AttachThreadInput(current_tid, target_tid, False)
        # Let SDL process WM_SETFOCUS before putting the window back.
        time.sleep(0.10)
        if parent:
            embed_window(hwnd, parent, width, height)
        return focused
    except Exception:
        return False


def _key_lparam(
    scan: int, down: bool, repeat: bool, extended: bool, alt: bool
) -> int:
    """Build the lParam of a WM_KEYDOWN/WM_KEYUP message."""
    if scan & 0x100:
        extended = True
    scan &= 0xFF
    lparam = 1  # repeat count
    lparam |= scan << 16
    if extended:
        lparam |= 1 << 24
    if alt:
        lparam |= 1 << 29
    if repeat or not down:
        lparam |= 1 << 30
    if not down:
        lparam |= 1 << 31
    return lparam


def post_key_message(
    hwnd: int,
    vk: int,
    scan: int,
    down: bool,
    repeat: bool = False,
    alt: bool = False,
    extended: bool = False,
) -> None:
    """Deliver a keyboard message to the embedded scrcpy window."""
    if not (IS_WINDOWS and hwnd and _user32.IsWindow(hwnd)):
        return
    try:
        if down:
            message = WM_SYSKEYDOWN if alt else WM_KEYDOWN
        else:
            message = WM_SYSKEYUP if alt else WM_KEYUP
        lparam = _key_lparam(scan, down, repeat, extended, alt)
        _user32.PostMessageW(hwnd, message, vk, lparam)
    except Exception:
        pass


def post_text_message(hwnd: int, text: str) -> None:
    """Deliver printable text as WM_CHAR so SDL emits text-input events."""
    if not (IS_WINDOWS and hwnd and text and _user32.IsWindow(hwnd)):
        return
    try:
        units: list[int] = []
        for char in text:
            code = ord(char)
            if code < 0x20 or code == 0x7F:
                continue
            if code > 0xFFFF:
                code -= 0x10000
                units.append(0xD800 + (code >> 10))
                units.append(0xDC00 + (code & 0x3FF))
            else:
                units.append(code)
        for unit in units:
            _user32.PostMessageW(hwnd, WM_CHAR, unit, 1)
    except Exception:
        pass


_QT_KEY_TO_VK: dict[int, int] = {
    int(Qt.Key.Key_Escape): 0x1B,
    int(Qt.Key.Key_Tab): 0x09,
    int(Qt.Key.Key_Backspace): 0x08,
    int(Qt.Key.Key_Return): 0x0D,
    int(Qt.Key.Key_Enter): 0x0D,
    int(Qt.Key.Key_Insert): 0x2D,
    int(Qt.Key.Key_Delete): 0x2E,
    int(Qt.Key.Key_Home): 0x24,
    int(Qt.Key.Key_End): 0x23,
    int(Qt.Key.Key_Left): 0x25,
    int(Qt.Key.Key_Up): 0x26,
    int(Qt.Key.Key_Right): 0x27,
    int(Qt.Key.Key_Down): 0x28,
    int(Qt.Key.Key_PageUp): 0x21,
    int(Qt.Key.Key_PageDown): 0x22,
    int(Qt.Key.Key_Shift): 0x10,
    int(Qt.Key.Key_Control): 0x11,
    int(Qt.Key.Key_Alt): 0x12,
    int(Qt.Key.Key_Meta): 0x5B,
    int(Qt.Key.Key_Space): 0x20,
}
for _code in range(0x41, 0x5B):  # Qt letters use their ASCII values
    _QT_KEY_TO_VK[_code] = _code
for _code in range(0x30, 0x3A):  # Qt digits use their ASCII values
    _QT_KEY_TO_VK[_code] = _code
for _index in range(12):
    _fkey = getattr(Qt.Key, f"Key_F{_index + 1}", None)
    if _fkey is not None:
        _QT_KEY_TO_VK[int(_fkey)] = 0x70 + _index


def _qt_key_to_vk(key: int) -> int:
    return _QT_KEY_TO_VK.get(key, 0)


# --------------------------------------------------------------------- X11
# On X11 the scrcpy window is reparented into the Qt container, the same
# technique the Windows build uses with SetParent(). Keyboard and mouse go
# straight to the scrcpy window (it holds the real X focus once clicked), so
# no key forwarding is needed. On Wayland there is no cross-process
# embedding; the phone then stays in its own window (external fallback).


def find_phone_window(pid: int) -> int | None:
    if IS_WINDOWS:
        found: list[int] = []

        @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        def callback(hwnd, _lparam):
            window_pid = ctypes.c_ulong()
            _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(window_pid))
            if window_pid.value != pid or not _user32.IsWindowVisible(hwnd):
                return True
            class_name = ctypes.create_unicode_buffer(80)
            _user32.GetClassNameW(hwnd, class_name, len(class_name))
            if "SDL" in class_name.value:
                found.append(int(hwnd))
                return False
            return True

        _user32.EnumWindows(callback, 0)
        return found[0] if found else None
    if not IS_X11:
        return None
    # Short poll: poll_embed() is on the GUI thread, so never block here.
    try:
        with x11embed.Connection() as c:
            owned = [w for w in c.top_level_windows() if c.window_pid(w) == pid]
    except RuntimeError:
        return None
    for window in reversed(owned):
        try:
            with x11embed.Connection() as c:
                geo = c.geometry(window)
        except RuntimeError:
            return None
        # SDL creates the window (256x256, unmapped) before it knows the
        # video size; embedding it in that state leaves it on the root.
        if geo and geo[3] and geo[2] != (256, 256):
            return window
    return None


def _x11_call(action) -> bool:
    """Run `action(connection)` on a short-lived X connection."""
    if not IS_X11:
        return False
    try:
        with x11embed.Connection() as c:
            return bool(action(c))
    except RuntimeError:
        return False


def embed_window(hwnd: int, parent: int, width: int, height: int) -> bool:
    if not IS_WINDOWS:
        if not IS_X11 or not hwnd or not parent:
            return False

        def action(c):
            ok = c.reparent(hwnd, parent, 0, 0)
            c.move_resize(hwnd, 0, 0, max(1, width), max(1, height))
            c.map(hwnd)
            return ok

        return _x11_call(action)
    if not hwnd or not parent:
        return False
    try:
        style = _user32.GetWindowLongW(hwnd, GWL_STYLE)
        style &= ~(WS_CAPTION | WS_THICKFRAME | WS_MINIMIZEBOX | WS_MAXIMIZEBOX
                   | WS_SYSMENU | WS_POPUP)
        style = (style | WS_CHILD | WS_VISIBLE) & 0xFFFFFFFF
        _user32.SetWindowLongW(hwnd, GWL_STYLE, style)
        _user32.SetParent(hwnd, parent)
        _user32.MoveWindow(hwnd, 0, 0, max(1, width), max(1, height), True)
        _user32.SetWindowPos(
            hwnd, 0, 0, 0, max(1, width), max(1, height),
            SWP_NOZORDER | SWP_FRAMECHANGED | SWP_SHOWWINDOW,
        )
        return True
    except Exception:
        return False


def resize_embedded(hwnd: int, width: int, height: int) -> None:
    if not IS_WINDOWS:
        if IS_X11 and hwnd:
            _x11_call(lambda c: c.move_resize(hwnd, 0, 0, max(1, width), max(1, height)))
        return
    if hwnd and _user32.IsWindow(hwnd):
        _user32.MoveWindow(hwnd, 0, 0, max(1, width), max(1, height), True)


def window_size(hwnd: int) -> tuple[int, int] | None:
    if not IS_WINDOWS:
        if not IS_X11 or not hwnd:
            return None
        result: list[tuple[int, int]] = []

        def action(c):
            geo = c.geometry(hwnd)
            if geo:
                result.append(geo[2])
            return True

        return result[0] if _x11_call(action) and result else None

    if not hwnd or not _user32.IsWindow(hwnd):
        return None

    class Rect(ctypes.Structure):
        _fields_ = [
            ("left", ctypes.c_long),
            ("top", ctypes.c_long),
            ("right", ctypes.c_long),
            ("bottom", ctypes.c_long),
        ]

    rect = Rect()
    if not _user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    return rect.right - rect.left, rect.bottom - rect.top


def show_external(hwnd: int) -> None:
    if not IS_WINDOWS:
        if IS_X11 and hwnd:
            _x11_call(lambda c: c.map(hwnd))
        return
    if hwnd and _user32.IsWindow(hwnd):
        _user32.ShowWindow(hwnd, SW_SHOW)
        _user32.SetForegroundWindow(hwnd)


def hide_window(hwnd: int) -> None:
    if not IS_WINDOWS:
        # Nothing to do on X11: the window is embedded as soon as it is
        # found, and unmapping it would make SDL think it lost the screen.
        return
    if hwnd and _user32.IsWindow(hwnd):
        _user32.ShowWindow(hwnd, SW_HIDE)


def strip_native_caption(window: QWidget) -> None:
    """Remove the native caption while keeping the resize frame and shadow."""
    if not IS_WINDOWS:
        # X11: keep the window WM-managed and only switch its decorations
        # off (_MOTIF_WM_HINTS). Qt's FramelessWindowHint breaks
        # startSystemMove (wrong anchor offset, the window jumps away from
        # the cursor) and removes edge resizing on GNOME/mutter.
        # Wayland: no cross-client property access; the compositor's own
        # frame stays, which is the only reliable option there.
        if IS_X11:
            x11embed.undecorate(int(window.winId()))
        return
    try:
        hwnd = int(window.winId())
        style = _user32.GetWindowLongW(hwnd, GWL_STYLE)
        new_style = (style & ~(WS_CAPTION | WS_POPUP)) & 0xFFFFFFFF
        _user32.SetWindowLongW(hwnd, GWL_STYLE, new_style)
        _user32.SetWindowPos(
            hwnd, 0, 0, 0, 0, 0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED,
        )
    except Exception:
        pass


class WindowDrag:
    """Move or resize a top-level window on X11 with the mouse.

    Qt/WM delegation is not usable for this window: on an undecorated
    (MWM-hints) window under GNOME/mutter, startSystemMove() anchors the
    window's top-left corner at the pointer, so the window jumps as soon as
    the caption is pressed (measured: a press without any motion moved the
    window by the press offset); startSystemResize() never fires because
    edge presses land on child widgets or on the embedded native phone
    window, not on the QMainWindow. Instead the app grabs the pointer and
    issues XMoveWindow/XMoveResizeWindow through an independent X
    connection while the window's mouseMoveEvent tracks the pointer
    (measured: exact 1:1 movement, no jump, resize follows the pointer).
    """

    LEFT, RIGHT, BOTTOM = 1, 2, 4
    MOVE, RESIZE = "move", "resize"

    def __init__(self, window: QWidget, mode: str, edges: int, global_pos: QPoint) -> None:
        self.window = window
        self.win_id = int(window.winId())
        self.mode = mode
        self.edges = edges
        self.press = QPoint(global_pos)
        self.geo = QRect(window.geometry())

    def begin(self) -> None:
        self.window._window_drag = self
        # Pointer grab: from here every mouse event goes to the window
        # itself, so its mouseMoveEvent drives the drag until release.
        self.window.grabMouse()

    def update(self, global_pos: QPoint) -> None:
        d = global_pos - self.press
        g = self.geo
        if self.mode == self.MOVE:
            x11embed.move_window(self.win_id, g.x() + d.x(), g.y() + d.y())
            return
        min_w, min_h = self.window.minimumWidth(), self.window.minimumHeight()
        x, y, w, h = g.x(), g.y(), g.width(), g.height()
        if self.edges & self.LEFT:
            new_x = min(x + d.x(), x + w - min_w)
            w += x - new_x
            x = new_x
        elif self.edges & self.RIGHT:
            w = max(min_w, w + d.x())
        if self.edges & self.BOTTOM:
            h = max(min_h, h + d.y())
        if (x, y, w, h) != (g.x(), g.y(), g.width(), g.height()):
            x11embed.resize_window(self.win_id, x, y, w, h)

    def finish(self, global_pos: QPoint) -> None:
        # QCursor.pos() is read from the X server, so the last position is
        # exact even if the final motion event was still in flight.
        self.update(global_pos)
        self.window._window_drag = None
        self.window.releaseMouse()


def start_window_drag(window: QWidget, mode: str, edges: int, global_pos: QPoint) -> bool:
    if not IS_X11 or window.isMaximized() or getattr(window, "_maximized", False):
        return False
    WindowDrag(window, mode, edges, global_pos).begin()
    return True


def drag_event(window: QWidget, event) -> bool:
    """Feed a move/release event to the window's active drag, if any."""
    drag = getattr(window, "_window_drag", None)
    if drag is None:
        return False
    kind = event.type()
    if kind == QEvent.Type.MouseMove:
        drag.update(event.globalPosition().toPoint())
        return True
    if kind == QEvent.Type.MouseButtonRelease:
        drag.finish(QCursor.pos())
        return True
    return False


class TitleBar(QFrame):
    def __init__(self, window: "ManagerWindow") -> None:
        super().__init__()
        self.window_ref = window
        self.setObjectName("TitleBar")
        self.setFixedHeight(40)
        self.setLayoutDirection(Qt.LayoutDirection.LeftToRight)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            if start_window_drag(
                self.window(), WindowDrag.MOVE, 0, event.globalPosition().toPoint()
            ):
                event.accept()
                return
            # Windows and Wayland keep the compositor/WM in charge of moving
            # the window (their startSystemMove anchors correctly); only X11
            # under mutter needs the manual drag above.
            if not IS_X11:
                handle = self.window_ref.windowHandle()
                if handle is not None:
                    handle.startSystemMove()
                    event.accept()
                    return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.window_ref.toggle_maximize()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

class DialogTitleBar(QWidget):
    def __init__(self, title: str, dialog: QDialog) -> None:
        super().__init__()
        self.dialog_ref = dialog
        self.setObjectName("DialogTitleBar")
        self.setFixedHeight(40)
        self.setLayoutDirection(Qt.LayoutDirection.LeftToRight)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 0, 0, 0)
        layout.setSpacing(8)
        label = QLabel(title)
        label.setObjectName("DialogTitle")
        label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        layout.addWidget(label)
        layout.addStretch()

        close = QToolButton()
        close.setObjectName("CloseButton")
        close.setToolTip(T("Close", "بستن"))
        close.setIcon(QIcon(svg_pixmap(ICON_CLOSE, 12, "#dfe5ef")))
        close.setIconSize(QSize(12, 12))
        close.setFixedSize(46, 40)
        close.clicked.connect(dialog.reject)
        layout.addWidget(close)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            if start_window_drag(
                self.dialog_ref, WindowDrag.MOVE, 0, event.globalPosition().toPoint()
            ):
                event.accept()
                return
            if not IS_X11:
                handle = self.dialog_ref.windowHandle()
                if handle is not None:
                    handle.startSystemMove()
                    event.accept()
                    return
        super().mousePressEvent(event)

class DarkDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._frame_stripped = False
        self._window_drag: WindowDrag | None = None

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._frame_stripped:
            self._frame_stripped = True
            strip_native_caption(self)

    def mouseMoveEvent(self, event) -> None:
        if drag_event(self, event):
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if drag_event(self, event):
            event.accept()
            return
        super().mouseReleaseEvent(event)


class ScrcpyProcess(QObject):
    output = Signal(str)
    started = Signal()
    finished = Signal(int)
    failed = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._proc: subprocess.Popen | None = None
        self._reader: threading.Thread | None = None

    @property
    def pid(self) -> int | None:
        return self._proc.pid if self._proc else None

    def is_running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def start(self, program: Path, args: list[str], cwd: Path) -> None:
        try:
            self._proc = subprocess.Popen(
                [str(program), *args],
                cwd=str(cwd),
                env=scrcpy_environment(),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=CREATE_NO_WINDOW,
            )
        except OSError as exc:
            self.failed.emit(str(exc))
            return

        self.started.emit()
        self._reader = threading.Thread(target=self._read_output, daemon=True)
        self._reader.start()
        threading.Thread(target=self._wait, daemon=True).start()

    def _read_output(self) -> None:
        proc = self._proc
        assert proc is not None and proc.stdout is not None
        for line in proc.stdout:
            self.output.emit(line.rstrip("\r\n"))

    def _wait(self) -> None:
        proc = self._proc
        assert proc is not None
        code = proc.wait()
        if self._reader is not None:
            self._reader.join(timeout=1.0)
        self.finished.emit(code)

    def terminate(self) -> None:
        if not self.is_running():
            return
        try:
            self._proc.terminate()
        except OSError:
            return

        def force_kill() -> None:
            if self.is_running():
                try:
                    self._proc.kill()
                except OSError:
                    pass

        threading.Timer(3.0, force_kill).start()


class LogDialog(DarkDialog):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWindowTitle(T("Program log", "گزارش اجرا"))
        self.resize(800, 520)
        self.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft if is_rtl() else Qt.LayoutDirection.LeftToRight
        )

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(DialogTitleBar(T("Program log", "گزارش اجرا"), self))

        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(16, 12, 16, 14)
        layout.setSpacing(10)
        outer.addWidget(body, 1)

        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setMaximumBlockCount(8000)
        self.view.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.view.setObjectName("LogView")
        self.view.setPlaceholderText(
            T("Program output appears here…", "خروجی برنامه اینجا نمایش داده می‌شود…")
        )
        layout.addWidget(self.view, 1)

        buttons = QHBoxLayout()
        clear_button = QPushButton(T("Clear", "پاک کردن"))
        clear_button.clicked.connect(self.view.clear)
        save_button = QPushButton(T("Save to file…", "ذخیره در فایل…"))
        save_button.clicked.connect(self.save_log)
        close_button = QPushButton(T("Close", "بستن"))
        close_button.clicked.connect(self.hide)
        buttons.addWidget(clear_button)
        buttons.addWidget(save_button)
        buttons.addStretch()
        buttons.addWidget(close_button)
        layout.addLayout(buttons)

    def append(self, line: str) -> None:
        self.view.appendPlainText(line)

    def save_log(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self,
            T("Save log", "ذخیرهٔ گزارش"),
            str(Path.home() / "mirrordesk.log"),
            T("Log files (*.log *.txt)", "فایل‌های گزارش (*.log *.txt)"),
        )
        if not path:
            return
        try:
            Path(path).write_text(self.view.toPlainText(), encoding="utf-8")
        except OSError as exc:
            QMessageBox.warning(self, T("Save failed", "ذخیره ناموفق"), str(exc))

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.raise_()
        self.activateWindow()


class SettingsDialog(DarkDialog):
    def __init__(self, owner: "ManagerWindow") -> None:
        super().__init__(owner)
        self.owner = owner
        self.settings: QSettings = owner.settings
        self._loading = True
        self.setWindowTitle(T("MirrorDesk Settings", "تنظیمات MirrorDesk"))
        self.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft if is_rtl() else Qt.LayoutDirection.LeftToRight
        )
        available = QApplication.primaryScreen().availableGeometry()
        self.resize(500, min(720, max(520, available.height() - 80)))

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(DialogTitleBar(T("Settings", "تنظیمات"), self))

        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(18, 12, 18, 16)
        layout.setSpacing(10)
        outer.addWidget(body, 1)

        subtitle = QLabel(
            T(
                "Device, video quality, behavior and companion",
                "دستگاه، کیفیت تصویر، رفتار برنامه و افزونه",
            )
        )
        subtitle.setObjectName("Muted")
        layout.addWidget(subtitle)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.viewport().setAutoFillBackground(False)
        inner = QWidget()
        inner.setObjectName("ScrollInner")
        inner.setAutoFillBackground(False)
        inner_layout = QVBoxLayout(inner)
        inner_layout.setContentsMargins(0, 0, 0, 0)
        inner_layout.setSpacing(8)

        language_row = QHBoxLayout()
        language_row.setSpacing(10)
        language_label = QLabel(T("Language", "زبان"))
        self.language_combo = QComboBox()
        self._configure_combo(self.language_combo)
        self.language_combo.addItem("English", "en")
        self.language_combo.addItem("فارسی", "fa")
        language_row.addWidget(language_label)
        language_row.addWidget(self.language_combo, 1)
        inner_layout.addLayout(language_row)

        section_device = QLabel(T("Device", "دستگاه"))
        section_device.setObjectName("SectionTitle")
        inner_layout.addWidget(section_device)

        device_row = QHBoxLayout()
        device_row.setSpacing(8)
        self.device_combo = QComboBox()
        self._configure_combo(self.device_combo)
        self.device_combo.setMinimumContentsLength(8)
        self.device_combo.currentIndexChanged.connect(owner._update_device_state)
        self.refresh_button = QPushButton(T("Refresh", "بازخوانی"))
        self.refresh_button.clicked.connect(owner.refresh_devices)
        self.connect_button = QPushButton(T("Connect", "اتصال"))
        self.connect_button.setObjectName("Primary")
        self.connect_button.clicked.connect(owner.toggle_connection)
        device_row.addWidget(self.device_combo, 1)
        device_row.addWidget(self.refresh_button)
        device_row.addWidget(self.connect_button)
        inner_layout.addLayout(device_row)

        self.device_hint = QLabel("")
        self.device_hint.setObjectName("Hint")
        self.device_hint.setWordWrap(True)
        self.device_hint.hide()
        inner_layout.addWidget(self.device_hint)
        self.connect_button.setEnabled(False)

        form = QFormLayout()
        form.setSpacing(10)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)

        self.bitrate_combo = QComboBox()
        self._configure_combo(self.bitrate_combo)
        for text, value in (
            (T("2 Mbps", "۲ مگابیت"), "2M"),
            (T("4 Mbps", "۴ مگابیت"), "4M"),
            (T("8 Mbps (recommended)", "۸ مگابیت (پیشنهادی)"), "8M"),
            (T("16 Mbps", "۱۶ مگابیت"), "16M"),
            (T("32 Mbps", "۳۲ مگابیت"), "32M"),
        ):
            self.bitrate_combo.addItem(text, value)

        self.size_combo = QComboBox()
        self._configure_combo(self.size_combo)
        for text, value in (
            (T("Native size", "اندازهٔ اصلی"), "0"),
            (T("1920 pixels", "۱۹۲۰ پیکسل"), "1920"),
            (T("1280 pixels", "۱۲۸۰ پیکسل"), "1280"),
            (T("1024 pixels", "۱۰۲۴ پیکسل"), "1024"),
            (T("720 pixels", "۷۲۰ پیکسل"), "720"),
        ):
            self.size_combo.addItem(text, value)

        self.keyboard_combo = QComboBox()
        self._configure_combo(self.keyboard_combo)
        self.keyboard_combo.addItem(T("SDK — Unicode typing", "SDK — تایپ یونیکد"), "sdk")
        self.keyboard_combo.addItem(
            T("UHID — physical keyboard", "UHID — صفحه‌کلید فیزیکی"), "uhid"
        )
        self.keyboard_combo.setToolTip(
            T(
                "SDK mode is required for typing in any language. "
                "UHID is only suitable for a physical Latin keyboard.",
                "برای تایپ به هر زبان حالت SDK لازم است. "
                "UHID فقط برای صفحه‌کلید فیزیکی لاتین مناسب است.",
            )
        )

        form.addRow(T("Video quality", "کیفیت ویدیو"), self.bitrate_combo)
        form.addRow(T("Maximum size", "حداکثر ابعاد تصویر"), self.size_combo)
        form.addRow(T("Keyboard mode", "حالت صفحه‌کلید"), self.keyboard_combo)
        section_connection = QLabel(T("Connection and display", "اتصال و نمایش"))
        section_connection.setObjectName("SectionTitle")
        inner_layout.addWidget(section_connection)
        inner_layout.addLayout(form)

        self.audio_check = QCheckBox(T("Play phone audio on the PC", "پخش صدای گوشی در ویندوز"))
        self.clipboard_check = QCheckBox(
            T("Clipboard sync (text, images, files)", "همگام‌سازی کلیپ‌بورد (متن، عکس، فایل)")
        )
        self.wheel_zoom_check = QCheckBox(
            T(
                "Ctrl + mouse wheel zooms; plain wheel scrolls",
                "زوم با Ctrl + چرخ موس؛ چرخ معمولی اسکرول می‌کند",
            )
        )
        self.wheel_zoom_check.setToolTip(
            T(
                "The mouse wheel scrolls lists, chats and contacts normally. "
                "Hold Ctrl while turning the wheel to send a pinch-to-zoom "
                "gesture in games, galleries and maps.",
                "چرخ موس به‌طور عادی لیست‌ها، چت‌ها و مخاطبین را اسکرول می‌کند. "
                "برای زوم در بازی‌ها، گالری و نقشه، کلید Ctrl را نگه دارید و "
                "چرخ موس را بچرخانید.",
            )
        )
        self.awake_check = QCheckBox(
            T("Keep the phone screen awake", "روشن نگه‌داشتن صفحهٔ گوشی")
        )
        self.screen_off_check = QCheckBox(
            T("Turn the phone screen off while connected", "خاموش کردن صفحهٔ گوشی هنگام اتصال")
        )
        self.auto_connect_check = QCheckBox(
            T("Connect automatically when the phone appears", "اتصال خودکار وقتی گوشی وصل می‌شود")
        )
        self.autoupdate_check = QCheckBox(
            T(
                "Install or update MirrorDesk Bridge automatically",
                "نصب یا به‌روزرسانی خودکار MirrorDesk Bridge",
            )
        )
        self.restore_ime_check = QCheckBox(
            T("Restore the original keyboard on exit", "بازیابی صفحه‌کلید اصلی پس از خروج")
        )
        self.auto_rotate_check = QCheckBox(
            T(
                "Resize the window with the phone orientation",
                "تطبیق اندازهٔ پنجره با جهت گوشی",
            )
        )

        section_behavior = QLabel(T("Behavior", "رفتار برنامه"))
        section_behavior.setObjectName("SectionTitle")
        inner_layout.addWidget(section_behavior)
        for check in (
            self.audio_check,
            self.clipboard_check,
            self.wheel_zoom_check,
            self.awake_check,
            self.screen_off_check,
            self.auto_connect_check,
            self.autoupdate_check,
            self.restore_ime_check,
            self.auto_rotate_check,
        ):
            check.setLayoutDirection(
                Qt.LayoutDirection.RightToLeft if is_rtl() else Qt.LayoutDirection.LeftToRight
            )
            inner_layout.addWidget(check)

        note = QLabel(
            T(
                "For typing in any language and clipboard/file transfer, "
                "the MirrorDesk Bridge companion must be installed on the phone.",
                "برای تایپ به هر زبان و انتقال کلیپ‌بورد و فایل، "
                "برنامهٔ همراه MirrorDesk Bridge باید روی گوشی نصب باشد.",
            )
        )
        note.setObjectName("Muted")
        note.setWordWrap(True)
        inner_layout.addWidget(note)
        inner_layout.addStretch()
        scroll.setWidget(inner)
        layout.addWidget(scroll, 1)

        separator = QFrame()
        separator.setObjectName("Separator")
        separator.setFixedHeight(1)
        layout.addWidget(separator)

        helper_title = QLabel("MirrorDesk Bridge")
        helper_title.setObjectName("SectionTitle")
        layout.addWidget(helper_title)

        helper_note = QLabel(
            T(
                "A small companion app installed on your phone. It enables typing in "
                "any language and clipboard/file transfer; screen mirroring works without it.",
                "یک برنامهٔ همراه کوچک که روی گوشی نصب می‌شود. تایپ به هر زبان و "
                "انتقال کلیپ‌بورد و فایل را ممکن می‌کند؛ نمایش صفحه بدون آن هم کار می‌کند.",
            )
        )
        helper_note.setObjectName("Muted")
        helper_note.setWordWrap(True)
        layout.addWidget(helper_note)

        self.helper_label = QLabel(T("Companion: not checked", "افزونه: بررسی نشده"))
        self.helper_label.setObjectName("Muted")
        layout.addWidget(self.helper_label)

        helper_buttons = QHBoxLayout()
        self.helper_button = QPushButton(
            T("Install / update companion", "نصب / به‌روزرسانی افزونه")
        )
        self.helper_button.clicked.connect(owner.install_helper)
        self.restore_button = QPushButton(T("Restore keyboard", "بازیابی صفحه‌کلید"))
        self.restore_button.clicked.connect(owner.restore_keyboard)
        helper_buttons.addWidget(self.helper_button)
        helper_buttons.addWidget(self.restore_button)
        layout.addLayout(helper_buttons)

        close_button = QPushButton(T("Close", "بستن"))
        close_button.clicked.connect(self.hide)
        layout.addWidget(close_button, 0, Qt.AlignmentFlag.AlignLeft)

        self._load()
        self._loading = False
        self.language_combo.currentIndexChanged.connect(self._language_changed)
        self.bitrate_combo.currentIndexChanged.connect(self._save)
        self.size_combo.currentIndexChanged.connect(self._save)
        self.keyboard_combo.currentIndexChanged.connect(self._save)
        for check in (
            self.audio_check,
            self.clipboard_check,
            self.wheel_zoom_check,
            self.awake_check,
            self.screen_off_check,
            self.auto_connect_check,
            self.autoupdate_check,
            self.restore_ime_check,
            self.auto_rotate_check,
        ):
            check.toggled.connect(self._save)
        self.auto_connect_check.toggled.connect(self._auto_toggled)
        self.auto_rotate_check.toggled.connect(self._auto_rotate_toggled)

    def _auto_toggled(self, enabled: bool) -> None:
        if not self._loading:
            self.owner.on_auto_connect_changed(enabled)

    def _auto_rotate_toggled(self, enabled: bool) -> None:
        if not self._loading:
            self.owner.on_auto_rotate_changed(enabled)

    def _language_changed(self) -> None:
        if self._loading:
            return
        code = self.language_combo.currentData()
        self.settings.setValue("language", code)
        self.settings.sync()
        self.owner.prompt_language_restart(code)

    @staticmethod
    def _configure_combo(combo: QComboBox) -> None:
        direction = (
            Qt.LayoutDirection.RightToLeft if is_rtl() else Qt.LayoutDirection.LeftToRight
        )
        combo.setLayoutDirection(direction)
        combo.view().setLayoutDirection(direction)
        combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        combo.setMinimumContentsLength(10)
        combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def _get_bool(self, key: str, default: bool) -> bool:
        value = self.settings.value(key, default)
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in ("1", "true", "yes")

    def _select_data(self, combo: QComboBox, value: object) -> None:
        index = combo.findData(value)
        if index >= 0:
            combo.setCurrentIndex(index)

    def _load(self) -> None:
        self._select_data(
            self.language_combo, self.settings.value("language", LANGUAGE_EN)
        )
        self._select_data(self.bitrate_combo, self.settings.value("bitrate", "8M"))
        self._select_data(self.size_combo, self.settings.value("max_size", "0"))
        self._select_data(self.keyboard_combo, self.settings.value("keyboard", "sdk"))
        self.audio_check.setChecked(self._get_bool("audio", True))
        self.clipboard_check.setChecked(self._get_bool("clipboard", True))
        self.wheel_zoom_check.setChecked(self._get_bool("wheel_zoom", False))
        self.awake_check.setChecked(self._get_bool("stay_awake", False))
        self.screen_off_check.setChecked(self._get_bool("turn_screen_off", False))
        self.auto_connect_check.setChecked(self._get_bool("auto_connect", True))
        self.autoupdate_check.setChecked(self._get_bool("auto_update", True))
        self.restore_ime_check.setChecked(self._get_bool("restore_ime", True))
        self.auto_rotate_check.setChecked(self._get_bool("auto_rotate", True))

    def _save(self) -> None:
        if self._loading:
            return
        self.settings.setValue("bitrate", self.bitrate_combo.currentData())
        self.settings.setValue("max_size", self.size_combo.currentData())
        self.settings.setValue("keyboard", self.keyboard_combo.currentData())
        self.settings.setValue("audio", self.audio_check.isChecked())
        self.settings.setValue("clipboard", self.clipboard_check.isChecked())
        self.settings.setValue("wheel_zoom", self.wheel_zoom_check.isChecked())
        self.settings.setValue("stay_awake", self.awake_check.isChecked())
        self.settings.setValue("turn_screen_off", self.screen_off_check.isChecked())
        self.settings.setValue("auto_connect", self.auto_connect_check.isChecked())
        self.settings.setValue("auto_update", self.autoupdate_check.isChecked())
        self.settings.setValue("restore_ime", self.restore_ime_check.isChecked())
        self.settings.setValue("auto_rotate", self.auto_rotate_check.isChecked())

    def bitrate(self) -> str:
        return self.bitrate_combo.currentData()

    def max_size(self) -> str:
        return self.size_combo.currentData()

    def keyboard(self) -> str:
        return self.keyboard_combo.currentData()

    def audio(self) -> bool:
        return self.audio_check.isChecked()

    def clipboard(self) -> bool:
        return self.clipboard_check.isChecked()

    def wheel_zoom(self) -> bool:
        return self.wheel_zoom_check.isChecked()

    def stay_awake(self) -> bool:
        return self.awake_check.isChecked()

    def turn_screen_off(self) -> bool:
        return self.screen_off_check.isChecked()

    def auto_connect(self) -> bool:
        return self.auto_connect_check.isChecked()

    def auto_update(self) -> bool:
        return self.autoupdate_check.isChecked()

    def restore_ime(self) -> bool:
        return self.restore_ime_check.isChecked()

    def auto_rotate(self) -> bool:
        return self.auto_rotate_check.isChecked()

    def set_helper_status(self, text: str) -> None:
        self.helper_label.setText(text)

    def set_controls_enabled(self, enabled: bool) -> None:
        for widget in (
            self.language_combo,
            self.device_combo,
            self.refresh_button,
            self.bitrate_combo,
            self.size_combo,
            self.keyboard_combo,
            self.audio_check,
            self.clipboard_check,
            self.wheel_zoom_check,
            self.awake_check,
            self.screen_off_check,
            self.auto_connect_check,
            self.autoupdate_check,
            self.restore_ime_check,
            self.auto_rotate_check,
            self.helper_button,
            self.restore_button,
        ):
            widget.setEnabled(enabled)

    def set_connection_state(self, running: bool, can_connect: bool) -> None:
        name = "Danger" if running else "Primary"
        if self.connect_button.objectName() != name:
            self.connect_button.setObjectName(name)
            self.connect_button.style().unpolish(self.connect_button)
            self.connect_button.style().polish(self.connect_button)
        self.connect_button.setText(T("Disconnect", "قطع اتصال") if running else T("Connect", "اتصال"))
        self.connect_button.setEnabled(running or can_connect)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.raise_()
        self.activateWindow()


class FileManagerDialog(DarkDialog):
    def __init__(self, owner: "ManagerWindow") -> None:
        super().__init__(owner)
        self.owner = owner
        self.serial = owner.current_device().serial if owner.current_device() else None
        self.current_path = "/sdcard"
        self._busy = False

        self.setWindowTitle(T("Phone file manager", "مدیریت فایل گوشی"))
        self.resize(760, 600)
        self.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft if is_rtl() else Qt.LayoutDirection.LeftToRight
        )

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(DialogTitleBar(T("Phone file manager", "مدیریت فایل گوشی"), self))

        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(16, 12, 16, 14)
        layout.setSpacing(8)
        outer.addWidget(body, 1)

        header = QHBoxLayout()
        self.path_label = QLabel(self.current_path)
        self.path_label.setObjectName("PathLabel")
        self.path_label.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        header.addWidget(self.path_label, 1)

        self.up_button = QPushButton(T("Up", "بالا"))
        self.up_button.clicked.connect(self.go_up)
        self.refresh_button = QPushButton(T("Refresh", "بازخوانی"))
        self.refresh_button.clicked.connect(self.refresh)
        header.addWidget(self.up_button)
        header.addWidget(self.refresh_button)
        layout.addLayout(header)

        self.list_widget = QListWidget()
        self.list_widget.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list_widget.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.list_widget.itemDoubleClicked.connect(self.on_double_click)
        layout.addWidget(self.list_widget, 1)

        buttons = QHBoxLayout()
        self.download_button = QPushButton(T("Download to PC", "دانلود به رایانه"))
        self.download_button.clicked.connect(self.download_selected)
        self.upload_button = QPushButton(T("Send files to phone", "ارسال فایل به گوشی"))
        self.upload_button.clicked.connect(self.upload_files)
        close_button = QPushButton(T("Close", "بستن"))
        close_button.clicked.connect(self.close)
        buttons.addWidget(self.download_button)
        buttons.addWidget(self.upload_button)
        buttons.addStretch()
        buttons.addWidget(close_button)
        layout.addLayout(buttons)

        self.status = QLabel("")
        self.status.setObjectName("Muted")
        layout.addWidget(self.status)

        if not self.serial:
            self.status.setText(T("No device is connected.", "هیچ دستگاهی وصل نیست."))
            self.list_widget.setEnabled(False)
            self.download_button.setEnabled(False)
            self.upload_button.setEnabled(False)
            return
        QTimer.singleShot(0, self.refresh)

    def _run(self, args: list[str], timeout: float = 30) -> subprocess.CompletedProcess | None:
        adb = self.owner.adb()
        if not adb or not self.serial:
            return None
        try:
            return hidden_run([adb, "-s", self.serial, *args], timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as exc:
            self.status.setText(T(f"Error: {exc}", f"خطا: {exc}"))
            return None

    def refresh(self) -> None:
        if self._busy or not self.serial:
            return
        self._busy = True
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            result = self._run(
                ["shell", f"ls -1 -p {shell_quote(self.current_path)}"], timeout=20
            )
            if result is None:
                return
            if result.returncode != 0:
                fallback = T("Could not open this folder.", "دسترسی به پوشه ممکن نشد.")
                self.status.setText((result.stderr or fallback).strip())
                return
            self.list_widget.clear()
            entries = []
            for raw in (result.stdout or "").splitlines():
                name = raw.strip()
                if not name or name in ("./", "../"):
                    continue
                is_dir = name.endswith("/")
                display = name[:-1] if is_dir else name
                full = posixpath.join(self.current_path, display)
                entries.append((display, full, is_dir))
            entries.sort(key=lambda item: (not item[2], item[0].lower()))
            for display, full, is_dir in entries:
                label = display + "/" if is_dir else display
                item = QListWidgetItem(label)
                item.setData(Qt.ItemDataRole.UserRole, (full, is_dir))
                if is_dir:
                    item.setForeground(QColor("#8ab4ff"))
                self.list_widget.addItem(item)
            self.path_label.setText(self.current_path)
            self.up_button.setEnabled(self.current_path != "/sdcard")
            count = len(entries)
            self.status.setText(
                T(
                    f"{count} item" if count == 1 else f"{count} items",
                    f"{count} مورد",
                )
            )
        finally:
            QApplication.restoreOverrideCursor()
            self._busy = False

    def navigate(self, path: str) -> None:
        if not path.startswith("/sdcard"):
            path = "/sdcard"
        self.current_path = path.rstrip("/") or "/sdcard"
        self.refresh()

    def go_up(self) -> None:
        parent = posixpath.dirname(self.current_path)
        if parent.startswith("/sdcard"):
            self.navigate(parent)

    def on_double_click(self, item: QListWidgetItem) -> None:
        data = item.data(Qt.ItemDataRole.UserRole)
        if not data:
            return
        full, is_dir = data
        if is_dir:
            self.navigate(full)
        else:
            self.download_items([item])

    def _selected_items(self) -> list[QListWidgetItem]:
        return list(self.list_widget.selectedItems())

    def download_selected(self) -> None:
        items = self._selected_items()
        if items:
            self.download_items(items)

    def download_items(self, items: list[QListWidgetItem]) -> None:
        if self._busy or not self.serial:
            return
        files = []
        for item in items:
            data = item.data(Qt.ItemDataRole.UserRole)
            if data and not data[1]:
                files.append(data[0])
        if not files:
            self.status.setText(
                T("No files are selected for download.", "فایلی برای دانلود انتخاب نشده است.")
            )
            return
        destination = QFileDialog.getExistingDirectory(
            self, T("Destination folder on the PC", "پوشهٔ مقصد در رایانه")
        )
        if not destination:
            return
        self._busy = True
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        ok = 0
        try:
            for remote in files:
                result = self._run(["pull", remote, destination], timeout=300)
                if result is not None and result.returncode == 0:
                    ok += 1
            self.status.setText(
                T(
                    f"{ok} file downloaded." if ok == 1 else f"{ok} files downloaded.",
                    f"{ok} فایل دانلود شد.",
                )
            )
        finally:
            QApplication.restoreOverrideCursor()
            self._busy = False

    def upload_files(self) -> None:
        if self._busy or not self.serial:
            return
        paths, _ = QFileDialog.getOpenFileNames(
            self, T("Select files to send to the phone", "انتخاب فایل برای ارسال به گوشی")
        )
        if not paths:
            return
        self._busy = True
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        ok = 0
        try:
            for local in paths:
                result = self._run(
                    ["push", local, self.current_path + "/"], timeout=600
                )
                if result is not None and result.returncode == 0:
                    ok += 1
        finally:
            QApplication.restoreOverrideCursor()
            self._busy = False
        self.refresh()
        self.status.setText(
            T(
                f"{ok} file sent." if ok == 1 else f"{ok} files sent.",
                f"{ok} فایل ارسال شد.",
            )
        )


class ManagerWindow(QMainWindow):
    log_line = Signal(str)
    helper_status = Signal(str)
    orientation_ready = Signal(object)
    helper_done = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.base = app_dir()
        self.settings = QSettings("MirrorDesk", "MirrorDesk")
        self.proc = ScrcpyProcess(self)
        self.proc.output.connect(self.append_output)
        self.proc.started.connect(self.on_process_started)
        self.proc.finished.connect(self.on_process_finished)
        self.proc.failed.connect(self.on_process_failed)
        self.log_line.connect(self.append_output)
        self.helper_status.connect(self._set_helper_status)
        self.orientation_ready.connect(self._on_orientation)
        self.helper_done.connect(self._on_helper_done)

        self.devices: list[Device] = []
        self.original_ime: str | None = None
        self._user_stopped = False
        self._connected_once = False
        self._helper_checked_serial: str | None = None
        self._helper_done_callback: Callable[[], None] | None = None
        self._embed_started = 0.0
        self.embedded_hwnd: int | None = None
        self.external_hwnd: int | None = None
        self._keys_down: set[int] = set()
        self._phone_mouse_down = False
        self._phone_focus_pending = False
        self._last_focus_attempt = 0.0
        self._auto_paused = False
        self._maximized = False
        self._normal_geometry = None
        self._frame_stripped = False
        self._window_drag: WindowDrag | None = None
        self._edge_cursor = Qt.CursorShape.ArrowCursor
        self._force_connect = "--connect" in sys.argv[1:]
        self._orientation_busy = False
        self._device_landscape = False
        # Set in closeEvent: queued singleShot callbacks must not touch the
        # window once the application is tearing down (they crash otherwise).
        self._closing = False

        app_instance = QApplication.instance()
        if app_instance is not None:
            app_instance.installEventFilter(self)
        self.setWindowTitle(APP_NAME)
        icon = asset_path("mirrordesk.png")
        if icon:
            self.setWindowIcon(QIcon(str(icon)))

        screen = QApplication.primaryScreen().availableGeometry()
        portrait_height = min(800, max(560, screen.height() - 24))
        portrait_phone = int((portrait_height - 40) * 9 / 20)
        portrait = QSize(
            min(screen.width() - 40, portrait_phone + 58), portrait_height
        )
        landscape_width = min(1000, screen.width() - 80)
        landscape_phone = landscape_width - 58
        landscape = QSize(
            landscape_width,
            min(screen.height() - 20, int(landscape_phone * 9 / 20) + 40),
        )

        saved_portrait = self.settings.value("window_size_portrait_v2")
        if not isinstance(saved_portrait, QSize):
            saved_portrait = self.settings.value("window_size_v2")
        if isinstance(saved_portrait, QSize) and saved_portrait.isValid():
            if (
                saved_portrait.height() <= screen.height() - 20
                and 340 <= saved_portrait.width() <= 720
            ):
                portrait = saved_portrait

        saved_landscape = self.settings.value("window_size_landscape_v2")
        if isinstance(saved_landscape, QSize) and saved_landscape.isValid():
            if (
                saved_landscape.height() <= screen.height() - 20
                and 500 <= saved_landscape.width() <= screen.width() - 20
            ):
                landscape = saved_landscape

        self._window_sizes = {"portrait": portrait, "landscape": landscape}
        width, height = portrait.width(), portrait.height()
        self.resize(width, height)
        self.setMinimumSize(340, 300)
        saved_pos = self.settings.value("window_pos_v2")
        if isinstance(saved_pos, QPoint):
            x = min(max(saved_pos.x(), screen.left()), screen.right() - width)
            y = min(max(saved_pos.y(), screen.top()), screen.bottom() - height)
            self._desired_pos = QPoint(x, y)
        else:
            self._desired_pos = QPoint(
                screen.center().x() - width // 2,
                screen.center().y() - height // 2,
            )
        self.move(self._desired_pos)

        self._build_ui()
        self.settings_dialog = SettingsDialog(self)
        self.log_dialog = LogDialog(self)

        self.embed_timer = QTimer(self)
        self.embed_timer.setInterval(100)
        self.embed_timer.timeout.connect(self.poll_embed)

        self.size_timer = QTimer(self)
        self.size_timer.setInterval(700)
        self.size_timer.timeout.connect(self.enforce_embedded_size)

        self.phone_click_timer = QTimer(self)
        self.phone_click_timer.setInterval(120)
        self.phone_click_timer.timeout.connect(self.poll_phone_click)

        self.orientation_timer = QTimer(self)
        self.orientation_timer.setInterval(1800)
        self.orientation_timer.timeout.connect(self.poll_orientation)

        self.auto_timer = QTimer(self)
        self.auto_timer.setSingleShot(True)
        self.auto_timer.timeout.connect(self.auto_connect_now)

        self.refresh_timer = QTimer(self)
        self.refresh_timer.setInterval(3000)
        self.refresh_timer.timeout.connect(self.refresh_devices)
        self.refresh_timer.start()
        QTimer.singleShot(250, self.refresh_devices)

        if self._force_connect:
            self.auto_timer.start(1800)

    # ------------------------------------------------------------------ UI

    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        root_layout = QVBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)
        root_layout.addWidget(self._build_title_bar())

        content = QWidget()
        content_layout = QHBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)

        # The phone surface is added first so that the RTL layout keeps it on
        # the right and the icon sidebar stays immediately next to it.
        content_layout.addWidget(self._build_phone_card(), 1)
        content_layout.addWidget(self._build_sidebar())
        root_layout.addWidget(content, 1)

    def _build_title_bar(self) -> QFrame:
        bar = TitleBar(self)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(10, 0, 0, 0)
        layout.setSpacing(8)

        icon_label = QLabel()
        icon = asset_path("mirrordesk.png")
        if icon:
            icon_label.setPixmap(
                QPixmap(str(icon)).scaled(
                    24, 24,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
        icon_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        layout.addWidget(icon_label)

        name = QLabel(APP_NAME)
        name.setObjectName("TitleBarName")
        name.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        layout.addWidget(name)

        layout.addStretch()

        self.status_pill = QLabel(T("Disconnected", "وصل نشده"))
        self.status_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_pill.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft if is_rtl() else Qt.LayoutDirection.LeftToRight
        )
        self.status_pill.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._set_status(T("Disconnected", "وصل نشده"), "idle")
        layout.addWidget(self.status_pill)

        layout.addSpacing(2)
        self.min_button = self._caption_button(
            ICON_MINIMIZE, T("Minimize", "کمینه"), self.minimize_window
        )
        self.max_button = self._caption_button(
            ICON_MAXIMIZE, T("Maximize", "بیشینه"), self.toggle_maximize
        )
        self.close_button = self._caption_button(
            ICON_CLOSE, T("Close", "بستن"), self.close, close=True
        )
        layout.addWidget(self.min_button)
        layout.addWidget(self.max_button)
        layout.addWidget(self.close_button)
        return bar

    @staticmethod
    def _caption_button(svg: str, tooltip: str, slot, close: bool = False) -> QToolButton:
        button = QToolButton()
        button.setObjectName("CloseButton" if close else "CaptionButton")
        button.setToolTip(tooltip)
        button.setIcon(QIcon(svg_pixmap(svg, 11, "#dfe5ef")))
        button.setIconSize(QSize(11, 11))
        button.setFixedSize(38, 40)
        button.setCursor(Qt.CursorShape.ArrowCursor)
        button.clicked.connect(slot)
        return button

    def _build_sidebar(self) -> QFrame:
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        border_side = "right" if is_rtl() else "left"
        sidebar.setStyleSheet(
            "QFrame#Sidebar { background: #090c11; border: none; "
            f"border-{border_side}: 1px solid #1b2230; }}"
        )
        sidebar.setFixedWidth(58)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(7, 6, 7, 8)
        layout.setSpacing(6)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        self.sidebar_connect = self._sidebar_button(
            ICON_POWER, T("Connect", "اتصال")
        )
        self.sidebar_connect.clicked.connect(self.toggle_connection)
        self.sidebar_connect.setEnabled(False)
        self.sidebar_connect.setIcon(QIcon(svg_pixmap(ICON_POWER, 23, "#5c6475")))

        self.nav_back = self._sidebar_button(ICON_BACK, T("Back", "بازگشت"))
        self.nav_back.clicked.connect(lambda: self.send_keyevent("KEYCODE_BACK"))
        self.nav_home = self._sidebar_button(ICON_HOME, T("Home", "خانه"))
        self.nav_home.clicked.connect(lambda: self.send_keyevent("KEYCODE_HOME"))
        self.nav_recents = self._sidebar_button(
            ICON_RECENTS, T("Recent apps", "برنامه‌های اخیر")
        )
        self.nav_recents.clicked.connect(
            lambda: self.send_keyevent("KEYCODE_APP_SWITCH")
        )
        self._set_nav_enabled(False)

        navigation_separator = QFrame()
        navigation_separator.setObjectName("SidebarSeparator")
        navigation_separator.setFixedHeight(1)

        settings_button = self._sidebar_button(ICON_SETTINGS, T("Settings", "تنظیمات"))
        settings_button.clicked.connect(self.open_settings)
        files_button = self._sidebar_button(
            ICON_FOLDER, T("Phone files", "مدیریت فایل گوشی")
        )
        files_button.clicked.connect(self.open_file_manager)
        logs_button = self._sidebar_button(ICON_TERMINAL, T("Program log", "گزارش اجرا"))
        logs_button.clicked.connect(self.open_logs)
        layout.addWidget(self.sidebar_connect)
        layout.addWidget(self.nav_back)
        layout.addWidget(self.nav_home)
        layout.addWidget(self.nav_recents)
        layout.addWidget(navigation_separator)
        layout.addWidget(settings_button)
        layout.addWidget(files_button)
        layout.addWidget(logs_button)
        layout.addStretch()
        about_button = self._sidebar_button(ICON_INFO, T("About", "درباره"))
        about_button.clicked.connect(self.show_about)
        layout.addWidget(about_button)
        return sidebar

    @staticmethod
    def _sidebar_button(svg: str, tooltip: str) -> QToolButton:
        button = QToolButton()
        button.setToolTip(tooltip)
        button.setIcon(QIcon(svg_pixmap(svg, 23, "#c7d0e0")))
        button.setIconSize(QSize(23, 23))
        button.setFixedSize(44, 44)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setAutoRaise(True)
        return button

    def _build_phone_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("PhoneCard")
        layout = QVBoxLayout(card)
        # The outer RESIZE_MARGIN ring must stay Qt-owned: the embedded
        # scrcpy window is a separate X client and swallows every event, so
        # a border strip drawn *over* it could never start a resize.
        margin = self.RESIZE_MARGIN
        layout.setContentsMargins(margin, 0, margin, margin)
        layout.setSpacing(0)

        self.phone_stack = QStackedWidget()
        self.placeholder_page = self._build_placeholder()
        self.phone_container = QWidget()
        self.phone_container.setObjectName("PhoneSurface")
        self.phone_container.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
        self.phone_container.installEventFilter(self)
        self.phone_stack.addWidget(self.placeholder_page)
        self.phone_stack.addWidget(self.phone_container)
        layout.addWidget(self.phone_stack)
        return card

    def _build_placeholder(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(8)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        icon = QLabel()
        icon.setPixmap(svg_pixmap(ICON_PHONE, 72, "#3b82f6"))
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(icon)

        self.placeholder_title = QLabel(T("Waiting for connection…", "در انتظار اتصال…"))
        self.placeholder_title.setObjectName("PlaceholderTitle")
        self.placeholder_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.placeholder_title)

        self.placeholder_subtitle = QLabel(
            T("Connect your Android phone to begin", "گوشی اندروید خود را برای شروع وصل کنید")
        )
        self.placeholder_subtitle.setObjectName("PlaceholderSub")
        self.placeholder_subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.placeholder_subtitle)

        self.placeholder_hint = QLabel(
            T(
                "Connect the phone with a USB cable and enable USB debugging.",
                "گوشی را با کابل USB وصل کنید و «اشکال‌زدایی USB» را فعال کنید.",
            )
        )
        self.placeholder_hint.setObjectName("PlaceholderHint")
        self.placeholder_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.placeholder_hint.setWordWrap(True)
        layout.addWidget(self.placeholder_hint)

        self.fallback_button = QPushButton(T("Show phone window", "نمایش پنجرهٔ گوشی"))
        self.fallback_button.setObjectName("Primary")
        self.fallback_button.clicked.connect(self.raise_phone_window)
        self.fallback_button.hide()
        layout.addWidget(self.fallback_button, 0, Qt.AlignmentFlag.AlignCenter)

        return page

    @staticmethod
    def _configure_combo(combo: QComboBox) -> None:
        combo.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        combo.view().setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        combo.setMinimumContentsLength(10)
        combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    # --------------------------------------------------------------- dialogs

    def open_settings(self) -> None:
        self.settings_dialog.show()
        self.settings_dialog.raise_()
        self.settings_dialog.activateWindow()

    def open_logs(self) -> None:
        self.log_dialog.show()
        self.log_dialog.raise_()
        self.log_dialog.activateWindow()

    def open_file_manager(self) -> None:
        device = self.current_device()
        if not device or not device.usable:
            QMessageBox.information(
                self,
                T("No device connected", "دستگاه وصل نیست"),
                T(
                    "Connect a phone before opening the file manager.",
                    "برای مدیریت فایل، ابتدا گوشی را وصل کنید.",
                ),
            )
            return
        dialog = FileManagerDialog(self)
        dialog.exec()

    def show_about(self) -> None:
        dialog = AboutDialog(self)
        dialog.exec()



    # --------------------------------------------------------------- devices

    def adb(self) -> str | None:
        local = self.base / ("adb.exe" if IS_WINDOWS else "adb")
        if local.exists():
            return str(local)
        return shutil.which("adb")

    def current_device(self) -> Device | None:
        data = self.settings_dialog.device_combo.currentData()
        return data if isinstance(data, Device) else None

    def refresh_devices(self) -> None:
        if self.proc.is_running():
            return
        s = self.settings_dialog
        adb = self.adb()
        if not adb:
            self._set_status(T("adb not found", "adb پیدا نشد"), "err")
            s.device_hint.setText(
                T(
                    "The adb program was not found next to the application."
                    if IS_WINDOWS
                    else "The adb program was not found. Install android-tools-adb.",
                    "فایل adb در کنار برنامه پیدا نشد.",
                )
            )
            s.device_hint.show()
            return

        selected = self.current_device().serial if self.current_device() else None
        if selected is None:
            selected = self.settings.value("last_serial", "", type=str)

        try:
            result = hidden_run([adb, "devices", "-l"], timeout=6)
        except (OSError, subprocess.TimeoutExpired) as exc:
            self._set_status(T("adb error", "خطا در adb"), "err")
            s.device_hint.setText(T(f"adb failed: {exc}", f"اجرای adb ناموفق بود: {exc}"))
            s.device_hint.show()
            return

        devices = self._parse_devices(result.stdout)
        self.devices = devices

        s.device_combo.blockSignals(True)
        s.device_combo.clear()
        for device in devices:
            state_text = {
                "device": T("ready", "آماده"),
                "unauthorized": T("unauthorized", "تأییدنشده"),
                "offline": T("offline", "آفلاین"),
                "connecting": T("connecting", "در حال اتصال"),
            }.get(device.state, device.state)
            s.device_combo.addItem(f"{device.label}  ·  {state_text}", device)
        s.device_combo.blockSignals(False)

        if not devices:
            s.device_combo.addItem(T("No devices found", "هیچ دستگاهی یافت نشد"), None)
            s.device_combo.setEnabled(False)
            s.device_hint.setText(
                T(
                    "Connect a USB cable and enable USB debugging on the phone.",
                    "کابل USB را وصل کنید و در گوشی «اشکال‌زدایی USB» را فعال کنید.",
                )
            )
            s.device_hint.show()
            self._set_sidebar_connect(False, False)
            self._set_status(T("Disconnected", "وصل نشده"), "idle")
            self._auto_paused = False
            self._helper_checked_serial = None
            self.show_waiting()
            return

        s.device_combo.setEnabled(True)
        index = 0
        for i in range(s.device_combo.count()):
            data = s.device_combo.itemData(i)
            if isinstance(data, Device) and data.serial == selected:
                index = i
                break
        s.device_combo.setCurrentIndex(index)
        self._update_device_state()
        self._maybe_auto_connect()

    @staticmethod
    def _parse_devices(text: str) -> list[Device]:
        devices = []
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("List of devices") or line.startswith("*"):
                continue
            parts = line.split()
            if len(parts) < 2:
                continue
            serial, state = parts[0], parts[1]
            model = ""
            for part in parts[2:]:
                if part.startswith("model:"):
                    model = part[len("model:"):]
                    break
            devices.append(Device(serial=serial, state=state, model=model))
        return devices

    def _update_device_state(self) -> None:
        s = self.settings_dialog
        device = self.current_device()
        if not device:
            self._set_sidebar_connect(False, False)
            s.device_hint.hide()
            self._set_status(T("Disconnected", "وصل نشده"), "idle")
            self.share_waiting_hint()
            return

        if self.settings.value("last_serial", "", type=str) != device.serial:
            self.settings.setValue("last_serial", device.serial)
        if device.usable:
            self._set_sidebar_connect(False, True)
            s.device_hint.hide()
            self._set_status(T("Ready", "آماده"), "ok")
            self.share_waiting_hint()
            self._check_helper_async(device.serial)
        else:
            self._set_sidebar_connect(False, False)
            if device.state == "unauthorized":
                self._set_status(T("Unauthorized", "تأییدنشده"), "warn")
                s.device_hint.setText(
                    T(
                        "Approve the “Allow USB debugging” prompt on the phone. "
                        "If it does not appear, use “Revoke USB debugging authorizations” "
                        "in the phone's developer options.",
                        "روی صفحهٔ گوشی پنجرهٔ «Allow USB debugging» را تأیید کنید. "
                        "اگر نمایش داده نشد، در تنظیمات برنامه‌ساز گزینهٔ "
                        "Revoke USB debugging authorizations را بزنید.",
                    )
                )
            else:
                self._set_status(T("Offline", "آفلاین"), "warn")
                s.device_hint.setText(
                    T(
                        "The device is offline; reconnect the USB cable.",
                        "وضعیت دستگاه آفلاین است؛ کابل را دوباره وصل کنید.",
                    )
                )
            s.device_hint.show()

    def share_waiting_hint(self) -> None:
        if not self.proc.is_running():
            self.show_waiting()

    def _check_helper_async(self, serial: str) -> None:
        adb = self.adb()
        if not adb or serial == self._helper_checked_serial:
            return
        self._helper_checked_serial = serial
        auto_update = self.settings_dialog.auto_update()

        def worker() -> None:
            try:
                result = hidden_run(
                    [adb, "-s", serial, "shell", "pm", "path", HELPER_PACKAGE],
                    timeout=8,
                )
                installed = "package:" in (result.stdout or "")
                version = None
                if installed:
                    dump = hidden_run(
                        [adb, "-s", serial, "shell", "dumpsys", "package", HELPER_PACKAGE],
                        timeout=8,
                    )
                    match = re.search(r"versionName=([^\s]+)", dump.stdout or "")
                    version = match.group(1) if match else None
                text = (
                    T(
                        f"Companion: installed (version {version or '?'})",
                        f"افزونه: نصب‌شده (نسخهٔ {version or '؟'})",
                    )
                    if installed
                    else T("Companion: not installed", "افزونه: نصب نشده")
                )
                helper_ready = installed and (version is None or version == HELPER_VERSION)
                self.helper_status.emit(text)
                if not helper_ready and auto_update:
                    self.log_line.emit(
                        T(
                            "[manager] The companion is missing or outdated; "
                            "it will be updated on connection.",
                            "[manager] افزونه نصب یا به‌روز نیست؛ هنگام اتصال به‌روزرسانی می‌شود.",
                        )
                    )
            except (OSError, subprocess.TimeoutExpired):
                pass

        threading.Thread(target=worker, daemon=True).start()

    def _set_helper_status(self, text: str) -> None:
        self.settings_dialog.set_helper_status(text)

    def _set_sidebar_connect(self, running: bool, enabled: bool) -> None:
        self.sidebar_connect.setEnabled(enabled)
        self.sidebar_connect.setToolTip(
            T("Disconnect", "قطع اتصال") if running else T("Connect", "اتصال")
        )
        if running:
            color = "#34d399"
        else:
            color = "#c7d0e0" if enabled else "#5c6475"
        self.sidebar_connect.setIcon(QIcon(svg_pixmap(ICON_POWER, 23, color)))
        self.settings_dialog.set_connection_state(running, enabled)

    def _set_nav_enabled(self, enabled: bool) -> None:
        color = "#c7d0e0" if enabled else "#5c6475"
        for button, svg in (
            (self.nav_back, ICON_BACK),
            (self.nav_home, ICON_HOME),
            (self.nav_recents, ICON_RECENTS),
        ):
            button.setEnabled(enabled)
            button.setIcon(QIcon(svg_pixmap(svg, 23, color)))

    def send_keyevent(self, keycode: str) -> None:
        device = self.current_device()
        adb = self.adb()
        if (
            not device
            or not device.usable
            or not adb
            or not self.proc.is_running()
        ):
            return
        serial = device.serial

        def worker() -> None:
            try:
                hidden_run(
                    [adb, "-s", serial, "shell", "input", "keyevent", keycode],
                    timeout=8,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                self.log_line.emit(
                    T(
                        f"[manager] Could not send {keycode}: {exc}",
                        f"[manager] ارسال {keycode} ناموفق بود: {exc}",
                    )
                )

        threading.Thread(target=worker, daemon=True).start()

    def prompt_language_restart(self, code: str) -> None:
        reply = QMessageBox.question(
            self,
            T("Language", "زبان"),
            T(
                "Restart MirrorDesk to apply the new language?",
                "برای اعمال زبان جدید، MirrorDesk دوباره اجرا شود؟",
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.restart_application()

    def restart_application(self) -> None:
        self.settings.sync()
        program = sys.executable
        args = list(sys.argv[1:])
        if not getattr(sys, "frozen", False):
            args = [str(Path(__file__).resolve()), *args]
        QProcess.startDetached(program, args, str(self.base))
        self.refresh_timer.stop()
        self.embed_timer.stop()
        self.size_timer.stop()
        self.phone_click_timer.stop()
        self.orientation_timer.stop()
        self.auto_timer.stop()
        self.close()
        QApplication.quit()

    # ------------------------------------------------------------- orientation

    def poll_orientation(self) -> None:
        if self._closing or self._orientation_busy or not self.embedded_hwnd:
            return
        if not self.settings_dialog.auto_rotate():
            self.orientation_timer.stop()
            return
        device = self.current_device()
        adb = self.adb()
        if not device or not device.usable or not adb:
            return
        self._orientation_busy = True
        serial = device.serial

        def worker() -> None:
            rotation = query_rotation(adb, serial)
            self.orientation_ready.emit(rotation)

        threading.Thread(target=worker, daemon=True).start()

    def _on_orientation(self, rotation) -> None:
        self._orientation_busy = False
        if rotation is None:
            return
        landscape = int(rotation) in (1, 3)
        if landscape == self._device_landscape:
            return
        old_mode = "landscape" if self._device_landscape else "portrait"
        self._device_landscape = landscape
        new_mode = "landscape" if landscape else "portrait"
        if self._maximized or not self.settings_dialog.auto_rotate():
            return
        self._window_sizes[old_mode] = self.size()
        target = self._window_sizes[new_mode]
        if target.isValid():
            self.resize(target)
            QTimer.singleShot(0, self._clamp_to_screen)

    def _clamp_to_screen(self) -> None:
        if self._closing:
            return
        screen = QApplication.primaryScreen().availableGeometry()
        frame = self.frameGeometry()
        width = max(frame.width(), self.width())
        height = max(frame.height(), self.height())
        x = min(
            max(self.x(), screen.left()),
            max(screen.left(), screen.right() - width + 1),
        )
        y = min(
            max(self.y(), screen.top()),
            max(screen.top(), screen.bottom() - height + 1),
        )
        self.move(x, y)

    def on_auto_rotate_changed(self, enabled: bool) -> None:
        if not self.embedded_hwnd:
            return
        if enabled:
            self.orientation_timer.start()
            self.poll_orientation()
        else:
            self.orientation_timer.stop()

    # --------------------------------------------------------------- connect

    def toggle_connection(self) -> None:
        if self.proc.is_running():
            self.stop_scrcpy()
        else:
            self.start_scrcpy()

    def on_auto_connect_changed(self, enabled: bool) -> None:
        if enabled:
            self._auto_paused = False
            self._maybe_auto_connect()

    def _maybe_auto_connect(self) -> None:
        auto_enabled = self.settings_dialog.auto_connect() or self._force_connect
        if self._auto_paused or not auto_enabled:
            return
        if self.proc.is_running() or self.auto_timer.isActive():
            return
        device = self.current_device()
        if not device or not device.usable:
            return
        self.auto_timer.start(900)

    def auto_connect_now(self) -> None:
        auto_enabled = self.settings_dialog.auto_connect() or self._force_connect
        if self.proc.is_running() or self._auto_paused or not auto_enabled:
            return
        device = self.current_device()
        if not device or not device.usable:
            return
        self.start_scrcpy()

    def start_scrcpy(self) -> None:
        device = self.current_device()
        if not device or not device.usable:
            return
        exe = self.base / ("scrcpy.exe" if IS_WINDOWS else "scrcpy")
        if not exe.exists():
            QMessageBox.critical(
                self,
                T("Missing component", "فایل اجرایی پیدا نشد"),
                T(
                    "A required component is missing from the application folder:\n"
                    f"{self.base}\n\nPlease reinstall MirrorDesk.",
                    "یک فایل لازم در پوشهٔ برنامه پیدا نشد:\n"
                    f"{self.base}\n\nلطفاً MirrorDesk را دوباره نصب کنید.",
                ),
            )
            return

        self.auto_timer.stop()
        self._user_stopped = False
        self._connected_once = False
        self._auto_paused = False
        self._set_sidebar_connect(True, False)
        self._set_status(T("Connecting…", "اتصال…"), "busy")
        self.show_connecting()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            current_ime = self._query_ime(device.serial)
            saved_ime = self.settings.value("original_ime", "", type=str) or None
            if current_ime and current_ime != HELPER_IME:
                self.original_ime = current_ime
                self.settings.setValue("original_ime", current_ime)
            elif saved_ime and saved_ime != HELPER_IME:
                self.original_ime = saved_ime
            else:
                self.original_ime = self._first_non_helper_ime(device.serial)
                if self.original_ime:
                    self.settings.setValue("original_ime", self.original_ime)
        finally:
            QApplication.restoreOverrideCursor()
        # The companion install can take a while and runs off the GUI thread;
        # scrcpy is launched once it is done.
        self._ensure_helper(device.serial, done=lambda: self._launch_scrcpy(device, exe))

    def _launch_scrcpy(self, device: Device, exe: Path) -> None:
        # The user may have pressed Disconnect while the companion was busy,
        # or the selected device may have changed. Compare by serial: the
        # device list is rebuilt on every refresh, so the objects differ.
        if self.proc.is_running():
            return
        selected = self.current_device()
        if self._user_stopped or not selected or selected.serial != device.serial:
            return

        args = self._build_args(device)
        self._activate_helper_ime(device.serial)
        self.append_output("[manager] " + " ".join([str(exe), *args]))
        self._set_status(T("Connecting…", "اتصال…"), "busy")
        self._embed_started = time.time()
        self.proc.start(exe, args, self.base)

    def _activate_helper_ime(self, serial: str) -> bool:
        """Select the companion keyboard before anything on the phone has focus.

        Switching the input method later — on the first Persian character —
        leaves the freshly selected keyboard without a working connection to
        the editor that already holds focus: the text is committed into
        nothing and the note stays empty. Selecting it at connection time
        means every editor opened afterwards binds to it from the start.
        """
        adb = self.adb()
        if not adb:
            return False
        try:
            hidden_run([adb, "-s", serial, "shell", "ime", "enable", HELPER_IME], timeout=10)
            hidden_run([adb, "-s", serial, "shell", "ime", "set", HELPER_IME], timeout=10)
        except (OSError, subprocess.TimeoutExpired) as exc:
            self.append_output(
                T(
                    f"[manager] Could not select the companion keyboard: {exc}",
                    f"[manager] انتخاب صفحه‌کلید همراه ناموفق بود: {exc}",
                )
            )
            return False
        active = self._query_ime(serial) == HELPER_IME
        self.append_output(
            T(
                "[manager] Companion keyboard selected.",
                "[manager] صفحه‌کلید همراه انتخاب شد.",
            )
            if active
            else T(
                "[manager] The companion keyboard could not be selected.",
                "[manager] صفحه‌کلید همراه انتخاب نشد.",
            )
        )
        return active

    def _ensure_helper(self, serial: str, done: Callable[[], None] | None = None) -> None:
        """Install/update the companion app, then call `done` on the GUI thread.

        The adb calls (up to 120 s for the install) run on a worker thread:
        on the GUI thread they froze the window, and while it is frozen even
        the close button is ignored.
        """
        adb = self.adb()
        apk = self.base / "scrcpy-bridge.apk"
        if not adb or not apk.exists():
            self.append_output(
                T(
                    "[manager] The companion app was not found in the application package.",
                    "[manager] برنامهٔ همراه در بستهٔ برنامه پیدا نشد.",
                )
            )
            if done:
                done()
            return
        self._helper_done_callback = done
        threading.Thread(target=self._helper_worker, args=(adb, apk, serial), daemon=True).start()

    def _helper_worker(self, adb: str, apk: Path, serial: str) -> None:
        log = self.log_line.emit
        status = self.helper_status.emit
        installed = False
        version = None
        try:
            result = hidden_run(
                [adb, "-s", serial, "shell", "pm", "path", HELPER_PACKAGE], timeout=8
            )
            installed = "package:" in (result.stdout or "")
            if installed:
                dump = hidden_run(
                    [adb, "-s", serial, "shell", "dumpsys", "package", HELPER_PACKAGE],
                    timeout=8,
                )
                match = re.search(r"versionName=([^\s]+)", dump.stdout or "")
                version = match.group(1) if match else None
        except (OSError, subprocess.TimeoutExpired) as exc:
            log(
                T(
                    f"[manager] Could not check the companion: {exc}",
                    f"[manager] بررسی افزونه ناموفق بود: {exc}",
                )
            )
            self.helper_done.emit()
            return

        if installed and version == HELPER_VERSION:
            status(
                T(
                    f"Companion: installed (version {version})",
                    f"افزونه: نصب‌شده (نسخهٔ {version})",
                )
            )
            self.helper_done.emit()
            return
        if not self.settings_dialog.auto_update():
            if not installed:
                log(
                    T(
                        "[manager] The companion is not installed; typing in any "
                        "language and file paste may not work.",
                        "[manager] افزونه نصب نیست؛ تایپ به هر زبان و پیست فایل "
                        "ممکن است کار نکند.",
                    )
                )
            else:
                log(
                    T(
                        f"[manager] The installed companion is version "
                        f"{version or 'unknown'}; automatic updates are off.",
                        f"[manager] افزونهٔ نصب‌شده نسخهٔ {version or 'نامشخص'} است؛ "
                        "به‌روزرسانی خودکار خاموش است.",
                    )
                )
            self.helper_done.emit()
            return

        log(
            T(
                "[manager] Installing the MirrorDesk companion…",
                "[manager] در حال نصب برنامهٔ همراه MirrorDesk…",
            )
        )
        status(T("Companion: installing…", "افزونه: در حال نصب…"))
        try:
            result = hidden_run([adb, "-s", serial, "install", "-r", str(apk)], timeout=120)
        except (OSError, subprocess.TimeoutExpired) as exc:
            log(
                T(
                    f"[manager] Companion installation failed: {exc}",
                    f"[manager] نصب افزونه ناموفق بود: {exc}",
                )
            )
            self.helper_done.emit()
            return

        output = (result.stdout or "") + (result.stderr or "")
        for line in output.strip().splitlines():
            log("[manager] " + line.strip())
        if result.returncode == 0 and "Success" in output:
            status(
                T(
                    f"Companion: installed (version {HELPER_VERSION})",
                    f"افزونه: نصب‌شده (نسخهٔ {HELPER_VERSION})",
                )
            )
            self._helper_checked_serial = serial
        else:
            log(
                T(
                    "[manager] The companion was not installed; continuing without it.",
                    "[manager] نصب افزونه انجام نشد؛ برنامه بدون افزونه ادامه می‌دهد.",
                )
            )
        self.helper_done.emit()

    def _on_helper_done(self) -> None:
        callback, self._helper_done_callback = self._helper_done_callback, None
        if callback:
            callback()

    def _build_args(self, device: Device) -> list[str]:
        s = self.settings_dialog
        args = [
            "--serial",
            device.serial,
            "--window-title",
            PHONE_WINDOW_TITLE,
        ]
        # A borderless window only makes sense once it is embedded; when the
        # phone keeps its own window (Wayland) it needs a frame to move and
        # close by.
        if CAN_EMBED:
            args.append("--window-borderless")
        bitrate = s.bitrate()
        if bitrate and bitrate != "8M":
            args.append(f"--video-bit-rate={bitrate}")
        max_size = s.max_size()
        if max_size and max_size != "0":
            args.append(f"--max-size={max_size}")
        if not s.audio():
            args.append("--no-audio")
        if not s.clipboard():
            args.append("--no-clipboard-autosync")
        if s.wheel_zoom():
            args.append("--wheel-zoom")
        keyboard = normalize_keyboard_mode(s.keyboard())
        if keyboard != "sdk":
            args.append(f"--keyboard={keyboard}")
        if s.stay_awake():
            args.append("--stay-awake")
        if s.turn_screen_off():
            args.append("--turn-screen-off")
        if "--" in sys.argv:
            extra = sys.argv[sys.argv.index("--") + 1:]
            # The app decides the keyboard mode: a second --keyboard would
            # override ours and silently disable Unicode typing.
            cleaned: list[str] = []
            skip_value = False
            for item in extra:
                if skip_value:
                    skip_value = False
                    continue
                if item == "--keyboard":
                    skip_value = True
                    continue
                if item.startswith("--keyboard="):
                    continue
                cleaned.append(item)
            args.extend(cleaned)
        return args

    def stop_scrcpy(self) -> None:
        self._auto_paused = True
        self._user_stopped = True
        self.auto_timer.stop()
        self.orientation_timer.stop()
        self._set_status(T("Disconnecting…", "قطع اتصال…"), "busy")
        self.placeholder_title.setText(T("Disconnecting…", "در حال قطع اتصال…"))
        self.placeholder_subtitle.setText(
            T("Closing the mirrored display", "بستن تصویر گوشی")
        )
        self._set_sidebar_connect(True, False)
        self._set_nav_enabled(False)
        self.proc.terminate()

    def on_process_started(self) -> None:
        self._set_sidebar_connect(True, True)
        self._set_nav_enabled(True)
        self.settings_dialog.set_controls_enabled(False)
        self.show_connecting()
        self.embed_timer.start()

    def on_process_finished(self, code: int) -> None:
        self.embed_timer.stop()
        self.size_timer.stop()
        self.orientation_timer.stop()
        self.detach_phone()
        self._auto_paused = True
        self.settings_dialog.set_controls_enabled(True)
        device = self.current_device()
        ready = bool(device and device.usable)
        self._set_sidebar_connect(False, ready)
        self._set_status(
            T("Ready", "آماده") if ready else T("Disconnected", "وصل نشده"),
            "ok" if ready else "idle",
        )
        self.append_output(
            T(
                f"[manager] Mirroring process closed (exit code {code}).",
                f"[manager] فرایند نمایش بسته شد (کد خروج {code}).",
            )
        )
        self.show_waiting()
        QTimer.singleShot(600, self._restore_ime_after_exit)
        if code != 0 and not self._user_stopped:
            QMessageBox.warning(
                self,
                T("Unexpected disconnect", "پایان غیرمنتظره"),
                T(
                    "The connection to the phone was lost. "
                    "Check the program log for details.",
                    "ارتباط با گوشی قطع شد. گزارش اجرا را برای جزئیات بررسی کنید.",
                ),
            )
        self._user_stopped = False

    def on_process_failed(self, message: str) -> None:
        self.embed_timer.stop()
        self.size_timer.stop()
        self.orientation_timer.stop()
        self._auto_paused = True
        self.settings_dialog.set_controls_enabled(True)
        device = self.current_device()
        self._set_sidebar_connect(False, bool(device and device.usable))
        self._set_nav_enabled(False)
        self._set_status(T("Error", "خطا"), "err")
        self.show_waiting()
        QMessageBox.critical(
            self, T("Mirroring failed", "اجرای نمایش ناموفق بود"), message
        )

    # --------------------------------------------------------------- embedding

    def poll_embed(self) -> None:
        if not self.proc.is_running():
            self.embed_timer.stop()
            return
        if self.embedded_hwnd:
            self.embed_timer.stop()
            return
        if not CAN_EMBED:
            # Wayland (or no X display): one client cannot place another
            # client's window inside its own. scrcpy keeps its own window;
            # do not make the user stare at "Connecting…" for 20 seconds.
            self.embed_timer.stop()
            self.show_external_fallback()
            return
        pid = self.proc.pid
        if pid is None:
            return
        hwnd = find_phone_window(pid)
        if hwnd:
            self.embed_timer.stop()
            self.external_hwnd = hwnd
            hide_window(hwnd)
            self.phone_stack.setCurrentWidget(self.phone_container)
            QTimer.singleShot(80, lambda: self.do_embed(hwnd))
        elif time.time() - self._embed_started > 20:
            self.embed_timer.stop()
            self.show_external_fallback()

    def do_embed(self, hwnd: int) -> None:
        if self._closing:
            return
        container = self.phone_container
        width = container.width()
        height = container.height()
        if width < 10 or height < 10:
            QTimer.singleShot(120, lambda: self.do_embed(hwnd))
            return
        ratio = container.devicePixelRatioF()
        parent = int(container.winId())
        ok = embed_window(
            hwnd, parent, int(width * ratio), int(height * ratio)
        )
        if not ok:
            self.append_output(
                T(
                    "[manager] Could not place the phone display inside the app.",
                    "[manager] جای‌گذاری تصویر گوشی داخل برنامه ناموفق بود.",
                )
            )
            self.show_external_fallback()
            return
        self.embedded_hwnd = hwnd
        self.external_hwnd = None
        focus_embedded(hwnd, parent)
        self.size_timer.start()
        self.phone_click_timer.start()
        self._set_status(T("Connected", "متصل"), "ok")
        self.append_output(
            T(
                "[manager] The phone display is now embedded in the app.",
                "[manager] تصویر گوشی داخل برنامه نمایش داده می‌شود.",
            )
        )
        if self.settings_dialog.auto_rotate():
            self.orientation_timer.start()
            self.poll_orientation()

    def resize_embedded_window(self) -> None:
        if not self.embedded_hwnd:
            return
        ratio = self.phone_container.devicePixelRatioF()
        resize_embedded(
            self.embedded_hwnd,
            int(self.phone_container.width() * ratio),
            int(self.phone_container.height() * ratio),
        )

    def enforce_embedded_size(self) -> None:
        if not self.embedded_hwnd:
            self.size_timer.stop()
            return
        ratio = self.phone_container.devicePixelRatioF()
        target = (
            int(self.phone_container.width() * ratio),
            int(self.phone_container.height() * ratio),
        )
        current = window_size(self.embedded_hwnd)
        if current and current == target:
            return
        resize_embedded(self.embedded_hwnd, *target)

    def _phone_under_cursor(self) -> bool:
        """True while the pointer is over the embedded phone display."""
        try:
            container = getattr(self, "phone_container", None)
            if container is None or not container.isVisible():
                return False
            local = container.mapFromGlobal(QCursor.pos())
            return container.rect().contains(local)
        except Exception:
            return False

    def poll_phone_click(self) -> None:
        """Re-home keyboard focus to the phone after it is clicked."""
        hwnd = self.embedded_hwnd
        if not hwnd:
            return
        if not IS_WINDOWS:
            # On X11 the embed container takes focus naturally on click.
            return
        try:
            pressed = bool(_user32.GetAsyncKeyState(0x01) & 0x8000)
        except Exception:
            pressed = False
        if pressed and not self._phone_mouse_down:
            if (
                self.isActiveWindow()
                and self._phone_under_cursor()
                and not window_has_keyboard_focus(hwnd)
            ):
                # Wait for the button release so the tap is not disturbed.
                self._phone_focus_pending = True
        elif not pressed and self._phone_mouse_down and self._phone_focus_pending:
            self._phone_focus_pending = False
            QTimer.singleShot(180, self._refocus_phone)
        self._phone_mouse_down = pressed

    def _refocus_phone(self) -> None:
        hwnd = self.embedded_hwnd
        if not (IS_WINDOWS and hwnd) or not self.isActiveWindow():
            return
        if window_has_keyboard_focus(hwnd):
            return
        self._last_focus_attempt = time.monotonic()
        focus_embedded(hwnd, int(self.phone_container.winId()))

    def _forward_key_event(self, event: QEvent) -> bool:
        """Forward a Qt key event to the embedded scrcpy window."""
        hwnd = self.embedded_hwnd
        if not hwnd:
            return False
        if not IS_WINDOWS:
            # The embedded scrcpy window holds the real X keyboard focus
            # once clicked, so it receives keys straight from the X server.
            return False
        down = event.type() == QEvent.Type.KeyPress
        if (
            down
            and not window_has_keyboard_focus(hwnd)
            and time.monotonic() - self._last_focus_attempt > 1.0
        ):
            self._last_focus_attempt = time.monotonic()
            focus_embedded(hwnd, int(self.phone_container.winId()))
        text = event.text() if down else ""
        vk = int(event.nativeVirtualKey() or 0)
        scan = int(event.nativeScanCode() or 0)
        if not vk:
            vk = _qt_key_to_vk(int(event.key()))
        if not vk:
            # Text produced without a virtual key (e.g. an input method).
            if text:
                post_text_message(hwnd, text)
                return True
            return False
        if not scan:
            scan = int(_user32.MapVirtualKeyW(vk, 0))
        if down:
            repeat = vk in self._keys_down
            self._keys_down.add(vk)
        else:
            repeat = False
            self._keys_down.discard(vk)
        modifiers = event.modifiers()
        alt = bool(modifiers & Qt.KeyboardModifier.AltModifier)
        post_key_message(
            hwnd,
            vk,
            scan,
            down,
            repeat=repeat,
            alt=alt,
            extended=vk in _EXTENDED_VKS,
        )
        # SDL derives text input from the key messages itself (including the
        # keyboard layout), so posting WM_CHAR here would type twice.
        return True

    # ------------------------------------------------- window move and resize
    #
    # The window is MWM-undecorated (see strip_native_caption), so the WM
    # gives it no caption and no edge handles. Qt's startSystemMove() puts
    # the top-left corner under the pointer on such a window under mutter
    # (a jump on every press), and startSystemResize() never sees the edge
    # presses because they land on child widgets. The app therefore moves
    # and resizes the window itself: a press on the caption bar or on a
    # border strip grabs the pointer, mouseMoveEvent feeds WindowDrag, and
    # WindowDrag issues the X requests directly.

    RESIZE_MARGIN = 5

    def _window_edges(self, pos: QPoint) -> int:
        """Which border strip of the window `pos` (window coords) is on."""
        if self._maximized or self.isFullScreen():
            return 0
        if pos.y() < 40:
            # The caption band belongs to TitleBar (move + its buttons); a
            # resize strip here would steal the close/maximize hit area.
            return 0
        w, h = self.width(), self.height()
        m = self.RESIZE_MARGIN
        edges = 0
        if pos.x() <= m:
            edges |= WindowDrag.LEFT
        elif pos.x() >= w - 1 - m:
            edges |= WindowDrag.RIGHT
        if pos.y() >= h - 1 - m:
            edges |= WindowDrag.BOTTOM
        # Do not steal presses from the sidebar buttons or caption buttons:
        # they are flush against the edges, and a 5px resize strip there is
        # more accurate than no resize at all (the strip is thin enough).
        return edges

    def _update_edge_cursor(self, pos: QPoint) -> None:
        if self._window_drag is not None:
            return
        edges = self._window_edges(pos) if self.rect().contains(pos) else 0
        if edges == (WindowDrag.LEFT | WindowDrag.BOTTOM):
            shape = Qt.CursorShape.SizeBDiagCursor
        elif edges == (WindowDrag.RIGHT | WindowDrag.BOTTOM):
            shape = Qt.CursorShape.SizeFDiagCursor
        elif edges in (WindowDrag.LEFT, WindowDrag.RIGHT):
            shape = Qt.CursorShape.SizeHorCursor
        elif edges == WindowDrag.BOTTOM:
            shape = Qt.CursorShape.SizeVerCursor
        else:
            shape = Qt.CursorShape.ArrowCursor
        if shape != self._edge_cursor:
            self._edge_cursor = shape
            self.setCursor(shape)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        kind = event.type()
        if (
            IS_X11
            and kind in (QEvent.Type.MouseMove, QEvent.Type.MouseButtonPress,
                         QEvent.Type.MouseButtonRelease)
            and isinstance(obj, QWidget)
            and obj.window() is self
        ):
            if self._window_drag is not None:
                if drag_event(self, event):
                    return True
            elif kind == QEvent.Type.MouseButtonPress:
                if event.button() == Qt.MouseButton.LeftButton:
                    gp = event.globalPosition().toPoint()
                    edges = self._window_edges(self.mapFromGlobal(gp))
                    # A press on the outer 5px ring starts a resize; the
                    # caption bar handles its own press (TitleBar).
                    if edges and start_window_drag(self, WindowDrag.RESIZE, edges, gp):
                        return True
            else:
                self._update_edge_cursor(
                    self.mapFromGlobal(event.globalPosition().toPoint())
                )
        container = getattr(self, "phone_container", None)
        if container is not None and obj is container and kind == QEvent.Type.Resize:
            self.resize_embedded_window()
        elif (
            IS_WINDOWS
            and getattr(self, "embedded_hwnd", None)
            and kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease)
            and QApplication.activeModalWidget() is None
            and self._phone_under_cursor()
            and self._forward_key_event(event)
        ):
            return True
        return super().eventFilter(obj, event)

    def mouseMoveEvent(self, event) -> None:
        if drag_event(self, event):
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if drag_event(self, event):
            self._update_edge_cursor(
                self.mapFromGlobal(QCursor.pos())
            )
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def detach_phone(self) -> None:
        self.size_timer.stop()
        self.phone_click_timer.stop()
        self.orientation_timer.stop()
        self._orientation_busy = False
        self._device_landscape = False
        self._set_nav_enabled(False)
        self.embedded_hwnd = None
        self.external_hwnd = None
        self.fallback_button.hide()
        self.phone_stack.setCurrentWidget(self.placeholder_page)

    def show_waiting(self) -> None:
        self.phone_stack.setCurrentWidget(self.placeholder_page)
        self.placeholder_title.setText(T("Waiting for connection…", "در انتظار اتصال…"))
        self.placeholder_subtitle.setText(
            T("Connect your Android phone to begin", "گوشی اندروید خود را برای شروع وصل کنید")
        )
        self.placeholder_hint.setText(
            T(
                "Connect the phone with a USB cable and enable USB debugging.",
                "گوشی را با کابل USB وصل کنید و «اشکال‌زدایی USB» را فعال کنید.",
            )
        )
        self.fallback_button.hide()

    def show_connecting(self) -> None:
        self.phone_stack.setCurrentWidget(self.placeholder_page)
        self.placeholder_title.setText(
            T("Connecting to the phone…", "در حال اتصال به گوشی…")
        )
        self.placeholder_subtitle.setText(T("Preparing the display", "آماده‌سازی تصویر"))
        self.placeholder_hint.setText(
            T(
                "Preparing the display and keyboard…",
                "در حال آماده‌سازی تصویر و صفحه‌کلید…",
            )
        )
        self.fallback_button.hide()

    def show_external_fallback(self) -> None:
        self.phone_stack.setCurrentWidget(self.placeholder_page)
        if not self.external_hwnd and CAN_EMBED:
            self.placeholder_title.setText(
                T("Phone display not found", "تصویر گوشی پیدا نشد")
            )
            self.placeholder_subtitle.setText(
                T("The phone window was not found", "پنجرهٔ گوشی پیدا نشد")
            )
            self.placeholder_hint.setText(
                T(
                    "Check the program log; the video connection may not be available.",
                    "گزارش اجرا را بررسی کنید؛ ممکن است اتصال ویدیو برقرار نشده باشد.",
                )
            )
            self.fallback_button.hide()
            return
        self.placeholder_title.setText(
            T("Phone window is open", "پنجرهٔ گوشی باز شد")
        )
        self.placeholder_subtitle.setText(
            T("The phone window is external", "پنجرهٔ گوشی جداگانه است")
        )
        self.placeholder_hint.setText(
            T(
                "This app could not place the display inside its window; "
                "use the separate phone window.",
                "جای‌گذاری تصویر داخل برنامه ممکن نشد؛ "
                "پنجرهٔ جداگانهٔ گوشی را استفاده کنید.",
            )
        )
        if self.external_hwnd:
            self.fallback_button.show()
            show_external(self.external_hwnd)
        else:
            self.fallback_button.hide()

    def raise_phone_window(self) -> None:
        if self.external_hwnd:
            show_external(self.external_hwnd)

    # --------------------------------------------------------------- keyboard

    def _query_ime(self, serial: str) -> str | None:
        adb = self.adb()
        if not adb:
            return None
        try:
            result = hidden_run(
                [
                    adb, "-s", serial, "shell",
                    "settings", "get", "secure", "default_input_method",
                ],
                timeout=8,
            )
            value = (result.stdout or "").strip()
            return value if value and value != "null" else None
        except (OSError, subprocess.TimeoutExpired):
            return None

    def _first_non_helper_ime(self, serial: str) -> str | None:
        adb = self.adb()
        if not adb:
            return None
        try:
            result = hidden_run([adb, "-s", serial, "shell", "ime", "list", "-s"], timeout=8)
        except (OSError, subprocess.TimeoutExpired):
            return None
        for line in (result.stdout or "").splitlines():
            value = line.strip()
            if value and value != HELPER_IME:
                return value
        return None

    def _restore_ime_after_exit(self) -> None:
        if self.proc.is_running() or not self.settings_dialog.restore_ime():
            return
        self._restore_keyboard(self.original_ime)

    def restore_keyboard(self) -> None:
        if self.proc.is_running():
            return
        device = self.current_device()
        if not device:
            return
        original = self.original_ime or self.settings.value("original_ime", "", type=str) or None
        self._restore_keyboard(original, device.serial)

    def _restore_keyboard(self, original: str | None, serial: str | None = None) -> None:
        device = self.current_device()
        serial = serial or (device.serial if device else None)
        if not serial:
            return
        adb = self.adb()
        if not adb:
            return
        current = self._query_ime(serial)
        if current != HELPER_IME:
            return
        if not original or original == HELPER_IME:
            original = self._first_non_helper_ime(serial)
        if not original:
            self.append_output(
                T(
                    "[manager] The original keyboard was not saved; "
                    "select it in the phone settings.",
                    "[manager] صفحه‌کلید اصلی ذخیره نشده است؛ "
                    "از تنظیمات گوشی آن را انتخاب کنید.",
                )
            )
            return
        try:
            hidden_run([adb, "-s", serial, "shell", "ime", "set", original], timeout=10)
            self.append_output(
                T(
                    "[manager] The original keyboard was restored.",
                    "[manager] صفحه‌کلید اصلی بازیابی شد.",
                )
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            self.append_output(
                T(
                    f"[manager] Could not restore the keyboard: {exc}",
                    f"[manager] بازیابی صفحه‌کلید ناموفق بود: {exc}",
                )
            )

    def install_helper(self) -> None:
        device = self.current_device()
        if not device:
            QMessageBox.information(
                self,
                T("No device selected", "دستگاه انتخاب نشده"),
                T(
                    "Select a connected device first.",
                    "ابتدا یک دستگاه متصل انتخاب کنید.",
                ),
            )
            return
        apk = self.base / "scrcpy-bridge.apk"
        if not apk.exists():
            QMessageBox.critical(
                self, T("Companion file not found", "فایل افزونه پیدا نشد"), str(apk)
            )
            return
        self.append_output(
            T(
                "[manager] Installing the companion manually…",
                "[manager] نصب دستی افزونه…",
            )
        )
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)

        def finished() -> None:
            QApplication.restoreOverrideCursor()

        self._ensure_helper(device.serial, done=finished)

    # ------------------------------------------------------------------- log

    def append_output(self, line: str) -> None:
        if not line:
            return
        _log_to_file(line)
        self.log_dialog.append(line)
        if not self._connected_once and (
            "Renderer:" in line or "Device connected" in line
        ):
            self._connected_once = True
            self._set_status(T("Connected", "متصل"), "ok")

    # ------------------------------------------------------------------- ui

    def _set_status(self, text: str, kind: str) -> None:
        colors = {
            "idle": ("#9aa3b5", "#181d28"),
            "ok": ("#34d399", "#0e2a21"),
            "warn": ("#fbbf24", "#2a2211"),
            "busy": ("#60a5fa", "#101f36"),
            "err": ("#f87171", "#2b1315"),
        }
        fg, bg = colors.get(kind, colors["idle"])
        self.status_pill.setText(text)
        self.status_pill.setStyleSheet(
            f"background:{bg}; color:{fg}; border-radius:9px; padding:3px 9px;"
            " font-size:8.5pt; font-weight:700;"
        )

    def _restyle(self, widget: QWidget) -> None:
        widget.style().unpolish(widget)
        widget.style().polish(widget)

    def minimize_window(self) -> None:
        if IS_WINDOWS:
            _user32.ShowWindow(int(self.winId()), SW_MINIMIZE)
        else:
            self.showMinimized()

    def toggle_maximize(self) -> None:
        if self._maximized:
            if self._normal_geometry is not None:
                self.setGeometry(self._normal_geometry)
            self._maximized = False
            self.max_button.setIcon(QIcon(svg_pixmap(ICON_MAXIMIZE, 12, "#dfe5ef")))
            self.max_button.setToolTip(T("Maximize", "بیشینه"))
        else:
            self._normal_geometry = self.geometry()
            self.setGeometry(self.screen().availableGeometry())
            self._maximized = True
            self.max_button.setIcon(QIcon(svg_pixmap(ICON_RESTORE, 12, "#dfe5ef")))
            self.max_button.setToolTip(T("Restore", "بازیابی"))

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._frame_stripped:
            self._frame_stripped = True
            strip_native_caption(self)
            QTimer.singleShot(0, self._apply_initial_position)

    def _apply_initial_position(self) -> None:
        screen = QApplication.primaryScreen().availableGeometry()
        frame = self.frameGeometry()
        width = max(frame.width(), self.width())
        height = max(frame.height(), self.height())
        x = min(max(self._desired_pos.x(), screen.left()), screen.right() - width + 1)
        y = min(max(self._desired_pos.y(), screen.top()), screen.bottom() - height + 1)
        self.move(x, y)

    def closeEvent(self, event) -> None:
        self._closing = True
        self.refresh_timer.stop()
        self.embed_timer.stop()
        self.size_timer.stop()
        self.phone_click_timer.stop()
        self.orientation_timer.stop()
        self.auto_timer.stop()
        if not self._maximized:
            mode = "landscape" if self._device_landscape else "portrait"
            self.settings.setValue(f"window_size_{mode}_v2", self.size())
            self.settings.setValue("window_pos_v2", self.pos())
            self.settings.sync()
        if self.proc.is_running():
            self._user_stopped = True
            self.proc.terminate()
            deadline = time.time() + 3.0
            while self.proc.is_running() and time.time() < deadline:
                time.sleep(0.1)
            if self.proc.is_running():
                try:
                    self.proc._proc.kill()
                except (AttributeError, OSError):
                    pass
        if self.settings_dialog.restore_ime():
            self._restore_keyboard(self.original_ime)
        event.accept()



ABOUT_LINKS = [
    (
        "Telegram",
        "t.me/tscsam",
        "https://t.me/tscsam",
        # Telegram paper plane inside a blue circle
        "#229CD9",
        "<svg viewBox=\"0 0 24 24\" fill=\"none\"><circle cx=\"12\" cy=\"12\" r=\"10\" fill=\"#229CD9\"/><path d=\"M16.6 7.4 6.9 11.2c-.6.2-.6.6-.1.8l2.4.8 1 2.9c.2.5.4.5.8.1l1.5-1.5 2.5 1.8c.4.3.8.1.9-.4l1.6-7.2c.1-.5-.2-.7-.9-.1z\" fill=\"#fff\"/></svg>",
    ),
    (
        "YouTube",
        "youtube.com/@tscsam",
        "https://youtube.com/@tscsam",
        "#FF0000",
        "<svg viewBox=\"0 0 24 24\" fill=\"none\"><circle cx=\"12\" cy=\"12\" r=\"10\" fill=\"#FF0000\"/><path d=\"M10 8.5v7l6-3.5-6-3.5z\" fill=\"#fff\"/></svg>",
    ),
    (
        "GitHub",
        "github.com/TSCSAM-DEV",
        "https://github.com/TSCSAM-DEV",
        "#0d1117",
        "<svg viewBox=\"0 0 24 24\" fill=\"none\"><circle cx=\"12\" cy=\"12\" r=\"10\" fill=\"#0d1117\"/><path fill=\"#fff\" d=\"M12 5.5a6.5 6.5 0 0 0-2.05 12.67c.32.06.44-.14.44-.31v-1.1c-1.8.4-2.18-.86-2.18-.86-.3-.75-.72-.95-.72-.95-.6-.4.04-.4.04-.4.65.05 1 .67 1 .67.57 1 1.5.7 1.87.53.05-.42.22-.7.4-.86-1.44-.17-2.95-.72-2.95-3.2 0-.7.25-1.28.66-1.73-.07-.16-.29-.82.06-1.7 0 0 .54-.17 1.76.66a6.1 6.1 0 0 1 3.2 0c1.22-.83 1.76-.66 1.76-.66.35.88.13 1.54.06 1.7.41.45.66 1.02.66 1.73 0 2.49-1.51 3.03-2.96 3.19.23.2.44.6.44 1.2v1.78c0 .17.12.37.45.31A6.5 6.5 0 0 0 12 5.5z\"/></svg>",
    ),
    (
        "WebSite",
        "digitkey.online",
        "https://digitkey.online",
        "#2b7de9",
        "<svg viewBox=\"0 0 24 24\" fill=\"none\"><circle cx=\"12\" cy=\"12\" r=\"10\" fill=\"#2b7de9\"/><path stroke=\"#fff\" stroke-width=\"1.4\" fill=\"none\" d=\"M2.5 12h19M12 2.5c2.7 2.5 4 5.9 4 9.5s-1.3 7-4 9.5c-2.7-2.5-4-5.9-4-9.5s1.3-7 4-9.5z\"/></svg>",
    ),
]


class AboutDialog(DarkDialog):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWindowTitle(T(f"About {APP_NAME}", f"دربارهٔ {APP_NAME}"))
        self.setModal(True)
        self.setFixedWidth(420)
        self.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft if is_rtl() else Qt.LayoutDirection.LeftToRight
        )

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(DialogTitleBar(T("Developer", "سازنده"), self))

        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(20, 16, 20, 14)
        layout.setSpacing(12)
        outer.addWidget(body)

        name = QLabel(f"{APP_NAME} {APP_VERSION}")
        name.setObjectName("AboutTitle")
        layout.addWidget(name)

        blurb = QLabel(
            T(
                "Built by tscsam. Reach out any time:",
                "ساخته‌شده توسط tscsam. هر زمان در دسترس هستیم:",
            )
        )
        blurb.setObjectName("Muted")
        blurb.setWordWrap(True)
        layout.addWidget(blurb)

        card = QFrame()
        card.setObjectName("AboutCard")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(4, 4, 4, 4)
        card_layout.setSpacing(0)
        for index, (title, subtitle, url, _color, svg) in enumerate(ABOUT_LINKS):
            if index:
                separator = QFrame()
                separator.setObjectName("AboutSeparator")
                separator.setFixedHeight(1)
                card_layout.addWidget(separator)
            row = self._link_row(title, subtitle, url, svg)
            card_layout.addWidget(row)
        layout.addWidget(card)

        # MirrorDesk itself is Apache-2.0 (LICENSE); scrcpy is Apache-2.0 too.
        licence = QLabel(
            T(
                f"{APP_NAME} {APP_VERSION} · Apache-2.0 · based on scrcpy {SCRCPY_VERSION}",
                f"{APP_NAME} {APP_VERSION} · Apache-2.0 · بر پایهٔ scrcpy {SCRCPY_VERSION}",
            )
        )
        licence.setObjectName("AboutLicence")
        licence.setAlignment(Qt.AlignmentFlag.AlignCenter)
        licence.setWordWrap(True)
        layout.addWidget(licence)

    def _link_row(self, title: str, subtitle: str, url: str, svg: str) -> QWidget:
        row = QFrame()
        row.setObjectName("AboutRow")
        row.setCursor(Qt.CursorShape.PointingHandCursor)
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(12, 10, 12, 10)
        row_layout.setSpacing(12)

        badge = QLabel()
        badge.setPixmap(svg_pixmap(svg.replace("{color}", ""), 34, ""))
        badge.setFixedSize(34, 34)
        badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        row_layout.addWidget(badge)

        text_layout = QVBoxLayout()
        text_layout.setSpacing(1)
        title_label = QLabel(title)
        title_label.setObjectName("AboutLinkTitle")
        subtitle_label = QLabel(subtitle)
        subtitle_label.setObjectName("AboutLinkSubtitle")
        subtitle_label.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        text_layout.addWidget(title_label)
        text_layout.addWidget(subtitle_label)
        row_layout.addLayout(text_layout, 1)

        chevron = QLabel()
        chevron.setPixmap(svg_pixmap(ICON_BACK, 14, "#5c6475"))
        chevron.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        row_layout.addWidget(chevron)

        def open_link(_event) -> None:
            QDesktopServices.openUrl(QUrl(url))

        row.mousePressEvent = open_link
        return row


def apply_dark_title_bar(window: QWidget) -> None:
    if not IS_WINDOWS:
        return
    try:
        hwnd = int(window.winId())
        enabled = ctypes.c_int(1)
        dwmapi = ctypes.windll.dwmapi
        dwmapi.DwmSetWindowAttribute.argtypes = [
            ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_ulong,
        ]
        for attribute in (20, 19):
            result = dwmapi.DwmSetWindowAttribute(
                hwnd, attribute, ctypes.byref(enabled), ctypes.sizeof(enabled)
            )
            if result == 0:
                break
    except Exception:
        pass


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    palette = QPalette()
    role = QPalette.ColorRole
    group = QPalette.ColorGroup
    palette.setColor(role.Window, QColor("#0b0d12"))
    palette.setColor(role.WindowText, QColor("#e6e8ee"))
    palette.setColor(role.Base, QColor("#0f131b"))
    palette.setColor(role.AlternateBase, QColor("#141821"))
    palette.setColor(role.ToolTipBase, QColor("#141821"))
    palette.setColor(role.ToolTipText, QColor("#e6e8ee"))
    palette.setColor(role.Text, QColor("#e6e8ee"))
    palette.setColor(role.Button, QColor("#1c2230"))
    palette.setColor(role.ButtonText, QColor("#e6e8ee"))
    palette.setColor(role.BrightText, QColor("#ffffff"))
    palette.setColor(role.Highlight, QColor("#2f6fed"))
    palette.setColor(role.HighlightedText, QColor("#ffffff"))
    palette.setColor(group.Disabled, role.Text, QColor("#5c6475"))
    palette.setColor(group.Disabled, role.ButtonText, QColor("#5c6475"))
    app.setPalette(palette)

    app.setStyleSheet(
        """
        QWidget { font-family: "Segoe UI"; font-size: 10pt; }
        QWidget#Root, QWidget#MainArea { background: #0b0d12; }
        QFrame#TitleBar {
            background: #090c11; border: none; border-bottom: 1px solid #1b2230;
        }
        QLabel#TitleBarName {
            font-size: 11pt; font-weight: 800; color: #f0f3f9;
        }
        QLabel#TitleBarVersion { color: #5f6a7e; font-size: 8.5pt; }
        QWidget#DialogTitleBar {
            background: #090c11; border-bottom: 1px solid #1b2230;
        }
        QLabel#DialogTitle { font-size: 10.5pt; font-weight: 700; color: #eef2f9; }
        QToolButton#CaptionButton, QToolButton#CloseButton {
            background: transparent; border: none; border-radius: 0; padding: 0;
        }
        QToolButton#CaptionButton:hover { background: #1a2130; }
        QToolButton#CloseButton:hover { background: #c42b1c; }
        QFrame#Sidebar { background: #090c11; border: none; border-right: 1px solid #1b2230; }
        QFrame#SidebarSeparator { background: #1b2230; border: none; }
        QFrame#Card { background: #121722; border: 1px solid #1f2634; border-radius: 14px; }
        QFrame#PhoneCard { background: #000000; border: none; border-radius: 0; }
        QWidget#PhoneSurface { background: #000000; }
        QLabel { background: transparent; color: #e6e8ee; }
        QLabel#Title { font-size: 19pt; font-weight: 800; letter-spacing: 0.2px; }
        QLabel#Subtitle { color: #8a93a6; font-size: 9.5pt; }
        QLabel#Muted { color: #8a93a6; }
        QLabel#Hint { color: #fbbf24; font-size: 9pt; }
        QLabel#CardTitle { font-size: 11pt; font-weight: 700; }
        QLabel#SectionTitle {
            color: #7c879c; font-size: 8.5pt; font-weight: 700;
            padding-top: 8px; padding-bottom: 2px;
        }
        QFrame#Separator { background: #1f2634; border: none; }
        QLabel#PlaceholderTitle { font-size: 15pt; font-weight: 700; }
        QLabel#PlaceholderSub { color: #7b8498; font-size: 9.5pt; }
        QLabel#PlaceholderHint { color: #8a93a6; font-size: 8.5pt; }
        QLabel#PathLabel {
            background: #0f131b; border: 1px solid #2a3344; border-radius: 8px;
            padding: 7px 10px; font-family: "Cascadia Mono", "Consolas", monospace;
            font-size: 9.5pt; color: #c7d0e0;
        }
        QPushButton {
            background: #1b2230; border: 1px solid #2a3344; border-radius: 9px;
            padding: 8px 14px; color: #dfe5ef;
        }
        QPushButton:hover { background: #232b3c; border-color: #36415a; }
        QPushButton:pressed { background: #19202c; }
        QPushButton:disabled { color: #5c6475; background: #151a24; border-color: #1f2634; }
        QPushButton#Primary {
            background: #2f6fed; border: 1px solid #2f6fed; color: white;
            font-weight: 700; padding: 8px 16px;
        }
        QPushButton#Primary:hover { background: #3b7bf5; }
        QPushButton#Primary:disabled {
            background: #1b2230; border-color: #2a3344; color: #5c6475;
        }
        QPushButton#Danger {
            background: #b23a30; border: 1px solid #c4473c; color: white;
            font-weight: 700; padding: 8px 16px;
        }
        QPushButton#Danger:hover { background: #c4473c; }
        QPushButton#Danger:disabled {
            background: #1b2230; border-color: #2a3344; color: #5c6475;
        }
        QToolButton {
            background: transparent; border: none; border-radius: 11px;
        }
        QToolButton:hover { background: #171e2a; }
        QToolButton:pressed { background: #1f2838; }
        QComboBox {
            background: #0f131b; border: 1px solid #2a3344; border-radius: 9px;
            padding: 7px 10px; min-height: 20px;
        }
        QComboBox:hover { border-color: #3a4660; }
        QComboBox QAbstractItemView {
            background: #141821; border: 1px solid #2a3344;
            selection-background-color: #2f6fed; selection-color: white; outline: none;
        }
        QCheckBox { spacing: 8px; color: #cfd6e4; }
        QPlainTextEdit, QListWidget {
            background: #090b10; border: 1px solid #1f2634; border-radius: 10px;
            color: #c7d0e0; selection-background-color: #2f6fed;
        }
        QPlainTextEdit#LogView {
            font-family: "Cascadia Mono", "Consolas", monospace; font-size: 9pt; padding: 8px;
        }
        QListWidget { padding: 4px; }
        QListWidget::item { padding: 5px 6px; border-radius: 5px; }
        QListWidget::item:selected { background: #2f6fed; color: white; }
        QScrollArea { background: transparent; border: none; }
        QScrollArea > QWidget > QWidget, QWidget#ScrollInner { background: transparent; }
        QScrollBar:vertical { background: transparent; width: 8px; margin: 2px 1px; }
        QScrollBar::handle:vertical {
            background: #2d374b; border-radius: 3px; min-height: 28px;
        }
        QScrollBar::handle:vertical:hover { background: #3d4a63; }
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
        QToolTip { background: #141821; color: #e6e8ee; border: 1px solid #2a3344; padding: 6px; }
        QMessageBox, QDialog { background: #0b0d12; }
        QLabel#AboutTitle { font-size: 14pt; font-weight: 800; }
        QFrame#AboutCard {
            background: #121722; border: 1px solid #1f2634; border-radius: 12px;
        }
        QFrame#AboutRow { background: transparent; border-radius: 10px; }
        QFrame#AboutRow:hover { background: #1a2130; }
        QFrame#AboutSeparator { background: #1f2634; border: none; }
        QLabel#AboutLinkTitle { font-size: 10.5pt; font-weight: 700; color: #f0f3f9; }
        QLabel#AboutLinkSubtitle { color: #8a93a6; font-size: 9pt; }
        QLabel#AboutLicence { color: #7c879c; font-size: 9pt; }
        """
    )


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("MirrorDesk")
    settings = QSettings("MirrorDesk", "MirrorDesk")
    migrate_keyboard_setting(settings)
    set_language(settings.value("language", LANGUAGE_EN, type=str))
    app.setLayoutDirection(
        Qt.LayoutDirection.RightToLeft if is_rtl() else Qt.LayoutDirection.LeftToRight
    )
    apply_theme(app)

    window = ManagerWindow()
    strip_native_caption(window)
    window.show()
    QTimer.singleShot(0, lambda: apply_dark_title_bar(window))
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
