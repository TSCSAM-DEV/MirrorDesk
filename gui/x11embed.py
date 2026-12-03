"""Minimal X11 helpers for embedding the scrcpy window into the Qt window.

Only used on X11 (Linux). Wayland has no cross-process window embedding, so
MirrorDesk falls back to a separate phone window there (see mirrordesk.py).

The ctypes prototypes here are explicit (argtypes + restype) because Xlib
uses `Display *` and `Window` (unsigned long): a missing restype truncates a
pointer to 32 bits and corrupts the connection.
"""

from __future__ import annotations

import ctypes
import os
from ctypes import POINTER, Structure, byref, c_char_p, c_int, c_long, c_ubyte, c_ulong, c_uint, c_void_p


class _XDisplay(Structure):
    pass


class _XWindowAttributes(Structure):
    # Full XWindowAttributes (136 bytes on x86-64). XGetWindowAttributes
    # writes the WHOLE struct, so a partial definition overflows the Python
    # heap by the missing bytes and crashes later in unrelated code.
    _fields_ = [
        ("x", c_int), ("y", c_int), ("width", c_int), ("height", c_int),
        ("border_width", c_int), ("depth", c_int), ("visual", c_void_p),
        ("root", c_ulong), ("class", c_int), ("bit_gravity", c_int),
        ("win_gravity", c_int), ("backing_store", c_int),
        ("backing_planes", c_ulong), ("backing_pixel", c_ulong),
        ("save_under", c_int), ("colormap", c_ulong),
        ("map_installed", c_int), ("map_state", c_int),
        ("all_event_masks", c_long), ("your_event_mask", c_long),
        ("do_not_propagate_mask", c_long), ("override_redirect", c_int),
        ("screen", c_void_p),
    ]


IS_UNMAPPED, IS_UNVIEWABLE, IS_VIEWABLE = 0, 1, 2


_X11 = None
_X11_FAILED = False
_XTEST = None


def _load() -> bool:
    global _X11, _X11_FAILED, _XTEST
    if _X11 is not None:
        return True
    if _X11_FAILED:
        return False
    try:
        x = ctypes.CDLL("libX11.so.6")
    except OSError:
        _X11_FAILED = True
        return False

    P = POINTER(_XDisplay)
    x.XOpenDisplay.restype = P
    x.XOpenDisplay.argtypes = [c_char_p]
    x.XCloseDisplay.restype = c_int
    x.XCloseDisplay.argtypes = [P]
    x.XDefaultRootWindow.restype = c_ulong
    x.XDefaultRootWindow.argtypes = [P]
    x.XFlush.restype = c_int
    x.XFlush.argtypes = [P]
    x.XFree.restype = c_int
    x.XFree.argtypes = [c_void_p]
    x.XQueryTree.restype = c_int
    x.XQueryTree.argtypes = [P, c_ulong, POINTER(c_ulong), POINTER(c_ulong),
                             POINTER(POINTER(c_ulong)), POINTER(c_uint)]
    x.XInternAtom.restype = c_ulong
    x.XInternAtom.argtypes = [P, c_char_p, c_int]
    x.XMoveWindow.restype = c_int
    x.XMoveWindow.argtypes = [P, c_ulong, c_int, c_int]
    x.XChangeProperty.restype = c_int
    x.XChangeProperty.argtypes = [P, c_ulong, c_ulong, c_ulong, c_int, c_int,
                                  POINTER(c_ubyte), c_int]
    x.XGetWindowProperty.restype = c_int
    x.XGetWindowAttributes.restype = c_int
    x.XGetWindowAttributes.argtypes = [P, c_ulong, c_void_p]
    x.XMapWindow.restype = c_int
    x.XMapWindow.argtypes = [P, c_ulong]
    x.XReparentWindow.restype = c_int
    x.XReparentWindow.argtypes = [P, c_ulong, c_ulong, c_int, c_int]
    x.XTranslateCoordinates.restype = c_int
    x.XTranslateCoordinates.argtypes = [P, c_ulong, c_ulong, c_int, c_int,
                                        POINTER(c_int), POINTER(c_int), POINTER(c_ulong)]
    x.XMoveResizeWindow.restype = c_int
    x.XMoveResizeWindow.argtypes = [P, c_ulong, c_int, c_int, c_uint, c_uint]
    x.XGetWindowProperty.argtypes = [P, c_ulong, c_ulong, c_long, c_long, c_int, c_ulong,
                                     POINTER(c_ulong), POINTER(c_int), POINTER(c_ulong),
                                     POINTER(c_ulong), POINTER(POINTER(c_ubyte))]
    try:
        xt = ctypes.CDLL("libXtst.so.6")
        xt.XTestFakeKeyEvent.restype = c_int
        xt.XTestFakeKeyEvent.argtypes = [P, c_uint, c_int, c_ulong]
        _XTEST = xt
    except OSError:
        _XTEST = None
    _X11 = x
    return True


def is_x11() -> bool:
    """True when running under an X11 display (not Wayland)."""
    session = os.environ.get("XDG_SESSION_TYPE", "").lower()
    if session == "wayland" and not os.environ.get("DISPLAY"):
        return False
    return bool(os.environ.get("DISPLAY")) and _load()


class Connection:
    """One short-lived Xlib connection; use as a context manager."""

    def __init__(self) -> None:
        if not _load():
            raise RuntimeError("libX11 is not available")
        self.d = _X11.XOpenDisplay(None)
        if not self.d:
            raise RuntimeError("cannot open the X display")

    def __enter__(self) -> "Connection":
        return self

    def __exit__(self, *_exc) -> None:
        _X11.XCloseDisplay(self.d)

    def flush(self) -> None:
        _X11.XFlush(self.d)

    def top_level_windows(self) -> list[int]:
        root = _X11.XDefaultRootWindow(self.d)
        r, p, n = c_ulong(), c_ulong(), c_uint()
        children = POINTER(c_ulong)()
        if not _X11.XQueryTree(self.d, root, byref(r), byref(p), byref(children), byref(n)):
            return []
        result = []
        try:
            for i in range(n.value):
                result.append(int(children[i]))
        finally:
            _X11.XFree(children)
        return result

    def window_pid(self, window: int) -> int | None:
        atom = _X11.XInternAtom(self.d, b"_NET_WM_PID", False)
        if not atom:
            return None
        actual_type, actual_format = c_ulong(), c_int()
        nitems, bytes_after = c_ulong(), c_ulong()
        prop = POINTER(c_ubyte)()
        status = _X11.XGetWindowProperty(
            self.d, window, atom, 0, 4, False, 0,
            byref(actual_type), byref(actual_format), byref(nitems),
            byref(bytes_after), byref(prop),
        )
        pid = None
        if status == 0 and prop:
            if actual_format.value == 32 and nitems.value >= 1:
                pid = int(prop[0]) | (int(prop[1]) << 8) | (int(prop[2]) << 16) | (int(prop[3]) << 24)
            _X11.XFree(prop)
        return pid


    def geometry(self, window: int) -> tuple[int, int, int, bool] | None:
        """(x, y, size_pair, viewable) of `window`; None on X errors."""
        attrs = _XWindowAttributes()
        if not _X11.XGetWindowAttributes(self.d, window, ctypes.byref(attrs)):
            return None
        return attrs.x, attrs.y, (attrs.width, attrs.height), attrs.map_state == IS_VIEWABLE

    def root_geometry(self, window: int) -> tuple[int, int, int, int, bool] | None:
        """(root_x, root_y, width, height, viewable) in SCREEN coordinates.

        geometry() reports x/y relative to the parent, which is the embedding
        container once the window has been reparented.
        """
        attrs = _XWindowAttributes()
        if not _X11.XGetWindowAttributes(self.d, window, ctypes.byref(attrs)):
            return None
        root = _X11.XDefaultRootWindow(self.d)
        rx, ry, child = c_int(), c_int(), c_ulong()
        _X11.XTranslateCoordinates(self.d, window, root, 0, 0,
                                   ctypes.byref(rx), ctypes.byref(ry), ctypes.byref(child))
        return rx.value, ry.value, attrs.width, attrs.height, attrs.map_state == IS_VIEWABLE

    def reparent(self, window: int, parent: int, x: int, y: int) -> bool:
        return bool(_X11.XReparentWindow(self.d, window, parent, x, y))

    def move_resize(self, window: int, x: int, y: int, width: int, height: int) -> bool:
        return bool(_X11.XMoveResizeWindow(self.d, window, x, y, width, height))

    def map(self, window: int) -> bool:
        return bool(_X11.XMapWindow(self.d, window))


# _MOTIF_WM_HINTS: flags + 4 longs. Flag bit 2 = decorations.
MWM_HINTS_DECORATIONS = 1 << 1
TITLEBAR_HEIGHT = 40
XA_CARDINAL = 6                 # atom id of CARDINAL, fixed by the X protocol
XPROP_MODE_REPLACE = 0


def undecorate(window: int) -> bool:
    """Hide the WM title bar/buttons but keep the WM-managed frame.

    This is the X11-native way to get a "frameless" window that still gets
    the WM's ordinary treatment (stacking, shadow, keyboard focus): the window
    stays a managed top-level and only its decorations are turned off via
    _MOTIF_WM_HINTS. Move and resize are done by the app itself (see
    MirrorDesk's window drag controller), not by the WM: QWindow's
    startSystemMove()/startSystemResize() put the window's top-left corner
    under the pointer on an undecorated window under mutter (a measured jump
    on press), and Qt's FramelessWindowHint additionally removes the WM
    shadow and edge behaviour.
    """
    def action(c):
        atom = _X11.XInternAtom(c.d, b"_MOTIF_WM_HINTS", False)
        if not atom:
            return False
        # decorations: border + resize handles, but NO title bar.
        MWM_DECOR_ALL, MWM_DECOR_BORDER, MWM_DECOR_RESIZEH, MWM_DECOR_TITLE = 1, 2, 4, 8
        hints = (c_ulong * 5)(MWM_HINTS_DECORATIONS,
                              MWM_DECOR_BORDER | MWM_DECOR_RESIZEH, 0, 0, 0)
        _X11.XChangeProperty(c.d, window, atom, XA_CARDINAL, 32, XPROP_MODE_REPLACE,
                             ctypes.cast(hints, POINTER(c_ubyte)), 20)
        # Deliberately NOT publishing _GTK_FRAME_EXTENTS: mutter then treats
        # the window as client-decorated, reserves a caption area of its own
        # and defers the client's ConfigureRequests for the duration of a
        # pointer grab — every manual move would be ignored. Plain
        # _MOTIF_WM_HINTS keeps the WM out of the way while the app still
        # drives XMoveWindow itself.
        c.flush()
        return True

    try:
        with Connection() as c:
            return bool(action(c))
    except RuntimeError:
        return False


def move_window(window: int, x: int, y: int) -> bool:
    """Move a top-level window to screen coordinates (x, y).

    Plain XMoveWindow on an independent X connection. The window is only
    MWM-undecorated (not override-redirect and not client-decorated for
    mutter), so the WM honours the request immediately — even while this
    client holds the pointer grab that feeds the drag.
    """
    def action(c):
        _X11.XMoveWindow(c.d, window, x, y)
        c.flush()
        return True
    try:
        with Connection() as c:
            return bool(action(c))
    except RuntimeError:
        return False


def resize_window(window: int, x: int, y: int, width: int, height: int) -> bool:
    """Move+resize a top-level window (XMoveResizeWindow), own connection."""
    def action(c):
        _X11.XMoveResizeWindow(c.d, window, x, y, width, height)
        c.flush()
        return True
    try:
        with Connection() as c:
            return bool(action(c))
    except RuntimeError:
        return False


def find_window_by_pid(pid: int, attempts: int = 30,
                       delay: float = 0.2) -> int | None:
    """Return the top-level X window owned by `pid`, preferring `title`.

    Polls because the SDL window is created a moment after the process starts.
    """
    import time

    for _ in range(attempts):
        try:
            with Connection() as c:
                owned = [w for w in c.top_level_windows() if c.window_pid(w) == pid]
        except RuntimeError:
            return None
        # scrcpy creates exactly one top-level window, but it exists (and
        # carries _NET_WM_PID) a moment before SDL maps it with its final
        # size. Embedding it in that state fails: SDL then maps it on the
        # root itself and it never lands inside the container. Wait until it
        # is viewable and larger than SDL's 256x256 placeholder.
        if owned:
            for window in reversed(owned):
                try:
                    with Connection() as c:
                        geo = c.geometry(window)
                except RuntimeError:
                    return None
                if geo and geo[3] and geo[2] != (256, 256):
                    return window
        time.sleep(delay)
    return None
