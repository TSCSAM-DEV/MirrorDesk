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
    x.XUngrabPointer.restype = c_int
    x.XUngrabPointer.argtypes = [P, c_ulong]
    x.XSendEvent.restype = c_int
    x.XSendEvent.argtypes = [P, c_ulong, c_int, c_long, ctypes.c_void_p]
    x.XChangeProperty.restype = c_int
    x.XChangeProperty.argtypes = [P, c_ulong, c_ulong, c_ulong, c_int, c_int,
                                  POINTER(c_ubyte), c_int]
    x.XDeleteProperty.restype = c_int
    x.XDeleteProperty.argtypes = [P, c_ulong, c_ulong]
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

    This is the X11-native way to get a "frameless" window that still moves
    and resizes correctly under GNOME/mutter: the window stays a normal
    managed top-level (so WM move/resize and invisible resize borders keep
    working), only its decorations are turned off via _MOTIF_WM_HINTS.

    Qt's FramelessWindowHint instead makes the window override-redirect-like
    for the WM: startSystemMove then anchors the window at the wrong offset
    (the window "jumps away" from the cursor) and edge resizing is gone.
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
        # _GTK_FRAME_EXTENTS tells mutter that the client draws its own
        # title bar in the top 40px: mutter keeps that area as a draggable
        # caption (so the WM does the move, with a correct anchor) while
        # showing no decorations. Same mechanism GTK client-side decorations
        # use.
        # NOTE: deliberately NOT publishing _GTK_FRAME_EXTENTS here. When it
        # is present, mutter classifies the window as client-side-decorated
        # and silently ignores every move/resize ConfigureRequest the client
        # makes (a manual drag then never moves). Without it, mutter honours
        # XMoveWindow from the client while the button is held.
        c.flush()
        return True

    try:
        with Connection() as c:
            return bool(action(c))
    except RuntimeError:
        return False


# _NET_WM_MOVERESIZE (EDWM spec): ClientMessage to the root window with
#   window = client window, data.l[0..1] = xroot, yroot of the press,
#   data.l[2] = direction (8 = move, 4..7 = edges/corners), data.l[3] = button
_NET_WM_MOVERESIZE_DIR_LEFT, _DIR_RIGHT, _DIR_TOP, _DIR_BOTTOM = 0, 1, 2, 3
DIR_TOPLEFT, DIR_TOPRIGHT, DIR_BOTTOMLEFT, DIR_BOTTOMRIGHT = 4, 5, 6, 7
DIR_MOVE = 8
SIZE_TOPLEFT = 10            # toolbar-style resizing (keyboard), unused


class _XClientMessageEvent(ctypes.Structure):
    # XEvent is a union: every member starts at offset 0, so the
    # XClientMessageEvent struct itself is a valid XEvent buffer.
    _fields_ = [("type", c_int), ("serial", c_ulong), ("send_event", c_int),
                ("display", ctypes.POINTER(_XDisplay)), ("window", c_ulong),
                ("message_type", c_ulong), ("format", c_int), ("data", c_long * 5)]


def wm_move_resize(window: int, x_root: int, y_root: int, direction: int, button: int = 1) -> bool:
    """Ask the WM to start moving/resizing `window` from (x_root, y_root).

    Same protocol Qt's startSystemMove() uses, but with the press position
    passed explicitly. Under mutter, Qt's own call anchors the window at
    the wrong offset when the window has no WM decorations, which makes the
    window jump (it moves by press_offset more than the cursor).
    """
    def action(c):
        atom = _X11.XInternAtom(c.d, b"_NET_WM_MOVERESIZE", False)
        if not atom:
            return False
        ev = _XClientMessageEvent()
        ev.type = 33  # ClientMessage
        ev.send_event = 1
        ev.display = c.d
        ev.window = window
        ev.message_type = atom
        ev.format = 32
        ev.data[0] = x_root
        ev.data[1] = y_root
        ev.data[2] = direction
        ev.data[3] = button
        # The press that led here left an implicit server grab on our
        # window. The WM cannot start its own move grab while it is held, so
        # release it first; the WM grabs the pointer itself from here on.
        _X11.XUngrabPointer(c.d, 0)
        root = _X11.XDefaultRootWindow(c.d)
        _X11.XSendEvent(c.d, root, False, SubstructureNotifyMask | SubstructureRedirectMask,
                        ctypes.byref(ev))
        c.flush()
        return True

    try:
        with Connection() as c:
            return bool(action(c))
    except RuntimeError:
        return False


SubstructureNotifyMask = 1 << 19
SubstructureRedirectMask = 1 << 20


def ungrab_pointer() -> None:
    """Release any active pointer grab on this client's connection.

    Qt grabs the pointer implicitly on a press; mutter then refuses
    ConfigureRequests for the window until the button is released, so a
    manual move() would be ignored. Qt re-grabs nothing until the next
    press, and the drag is driven by a timer reading QCursor.pos().
    """
    try:
        with Connection() as c:
            _X11.XUngrabPointer(c.d, 0)
            c.flush()
    except RuntimeError:
        pass


def move_window(window: int, x: int, y: int) -> bool:
    """Move a top-level window to screen coordinates (x, y).

    Two mutter quirks make this roundabout (both measured on this system):
    1. ConfigureRequests arriving on the pointer-grabbing connection (Qt's
       own, during a press) are deferred until release — so the move goes
       through an INDEPENDENT connection;
    2. while the implicit pointer grab (from the press) is held, even the
       independent connection's moves are undone — so the grab is released
       here first. The drag itself no longer depends on motion events: a
       timer polls QCursor.pos() and calls this for each step.
    """
    def action(c):
        _X11.XUngrabPointer(c.d, 0)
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
