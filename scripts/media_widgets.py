"""Geometry checks shared by the native screenshot and recording scenarios."""

from gi.repository import Gtk


def buttons(widget):
    if widget is None or not widget.get_mapped():
        return
    if isinstance(widget, Gtk.Button):
        yield widget
    elif isinstance(widget, Gtk.Container):
        for child in widget.get_children():
            yield from buttons(child)


def check_button(window, button):
    x, y = button.translate_coordinates(window, 0, 0)
    w, h = button.get_allocated_width(), button.get_allocated_height()
    name = button.get_accessible().get_name()
    assert w > 1 and h > 1 and x >= 0 and y >= 0, f"Hidden control: {name}"
    assert x + w <= window.get_allocated_width(), f"Control clipped on right: {name}"
    assert y + h <= window.get_allocated_height(), f"Control clipped at bottom: {name}"
    label = button.get_child()
    if isinstance(label, Gtk.Label):
        assert not label.get_layout().is_ellipsized(), f"Truncated action: {name}"


def check_window(window):
    assert not any(w.get_visible() and isinstance(w, Gtk.Dialog) for w in Gtk.Window.list_toplevels())
    for root in (window, window.get_titlebar()):
        for button in buttons(root):
            check_button(window, button)
