"""Window manager hints for a passive dashboard on GNOME/XWayland."""
import ctypes as C

import gi
from gi.repository import GLib

try:
    gi.require_version('GdkX11', '4.0')
    from gi.repository import GdkX11
except (ImportError, ValueError):
    GdkX11 = None


class ClientMessage(C.Structure):
    _fields_ = [('type', C.c_int), ('serial', C.c_ulong), ('send_event', C.c_int),
                ('display', C.c_void_p), ('window', C.c_ulong), ('message_type', C.c_ulong),
                ('format', C.c_int), ('data', C.c_long * 5)]


class XEvent(C.Union):
    _fields_ = [('message', ClientMessage), ('padding', C.c_long * 24)]


def show_passively(window):
    window.realize()
    surface = window.get_surface()
    is_x11 = GdkX11 is not None and isinstance(surface, GdkX11.X11Surface)
    if is_x11:
        surface.set_user_time(0)
    window.set_visible(True)
    if is_x11:
        GLib.idle_add(set_stacking, surface)


def set_stacking(surface):
    if surface.is_destroyed() or not surface.get_mapped():
        return False
    try:
        xlib = C.CDLL('libX11.so.6')
    except OSError:
        return False
    xlib.XOpenDisplay.argtypes = [C.c_char_p]
    xlib.XOpenDisplay.restype = C.c_void_p
    xlib.XCloseDisplay.argtypes = [C.c_void_p]
    xlib.XInternAtom.argtypes = [C.c_void_p, C.c_char_p, C.c_int]
    xlib.XInternAtom.restype = C.c_ulong
    xlib.XDefaultRootWindow.argtypes = [C.c_void_p]
    xlib.XDefaultRootWindow.restype = C.c_ulong
    xlib.XSendEvent.argtypes = [C.c_void_p, C.c_ulong, C.c_int, C.c_long, C.POINTER(XEvent)]

    # Send the EWMH request after GDK has mapped the window.
    gdk_display = surface.get_display()
    gdk_display.sync()
    display = xlib.XOpenDisplay(gdk_display.get_name().encode())
    if not display:
        return False
    try:
        root = xlib.XDefaultRootWindow(display)
        state = xlib.XInternAtom(display, b'_NET_WM_STATE', 0)
        mask = (1 << 19) | (1 << 20)  # SubstructureNotify and SubstructureRedirect
        above = xlib.XInternAtom(display, b'_NET_WM_STATE_ABOVE', 0)
        event = XEvent()
        event.message = ClientMessage(33, 0, 0, display, surface.get_xid(), state, 32,
                                      (C.c_long * 5)(1, above, 0, 1, 0))
        xlib.XSendEvent(display, root, 0, mask, C.byref(event))
    finally:
        xlib.XCloseDisplay(display)
    return False
