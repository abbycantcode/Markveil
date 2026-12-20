"""Desktop detection and first-window activation for the GTK entry points."""

from __future__ import annotations

import os
from weakref import WeakSet

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gtk  # noqa: E402


def is_gnome() -> bool:
    return any("gnome" in desktop.lower() for desktop in os.environ.get("XDG_CURRENT_DESKTOP", "").split(":"))


def gnome_wayland() -> bool:
    display = Gdk.Display.get_default()
    return (
        display is not None and display.__gtype__.name == "GdkWaylandDisplay"
        and os.environ.get("XDG_SESSION_TYPE") == "wayland" and is_gnome()
    )


_waiting_for_frame: WeakSet[Gtk.Window] = WeakSet()


def present_window(window: Gtk.Window, *, show_all: bool = False, timestamp: int = 0) -> None:
    """Use the desktop launch token once the compositor can raise the window."""
    if window in _waiting_for_frame:
        return

    def activate() -> None:
        if timestamp:
            window.present_with_time(timestamp)
        else:
            window.present()

    if window.get_visible():
        activate()
        return

    show = window.show_all if show_all else window.show
    if not gnome_wayland():
        show()
        activate()
        return

    # GTK 3 normally submits the Wayland activation token during show(), before
    # the first buffer. Mutter 46 then tries to raise an unstacked window.
    # Keep the token in GDK until the frame following the first actual draw.
    def after_frame(widget, _clock):
        _waiting_for_frame.discard(widget)
        if widget.get_mapped():
            activate()
        return False

    def drawn(widget, _context):
        widget.disconnect(draw_id)
        widget.add_tick_callback(after_frame)
        return False

    draw_id = window.connect_after("draw", drawn)
    _waiting_for_frame.add(window)
    Gtk.Window.set_auto_startup_notification(False)
    try:
        show()
    except Exception:
        _waiting_for_frame.discard(window)
        window.disconnect(draw_id)
        raise
    finally:
        Gtk.Window.set_auto_startup_notification(True)
