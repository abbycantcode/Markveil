"""Compact, named controls for document tools and repeated rows."""

from __future__ import annotations

from typing import Callable

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402


def icon_button(icon: str, name: str) -> Gtk.Button:
    button = Gtk.Button.new_from_icon_name(icon, Gtk.IconSize.MENU)
    button.set_relief(Gtk.ReliefStyle.NONE)
    button.get_accessible().set_name(name)
    button.set_tooltip_text(name)
    button.set_focus_on_click(False)
    return button


class ActionMenu(Gtk.MenuButton):
    """One focusable trigger with flat, keyboard-accessible menu rows."""

    def __init__(self, name: str, *, label: str = "") -> None:
        super().__init__()
        self.set_relief(Gtk.ReliefStyle.NONE)
        self.set_focus_on_click(False)
        self.get_accessible().set_name(name)
        self.set_tooltip_text(name)
        if label:
            content = Gtk.Box(spacing=4)
            self.caption = Gtk.Label(label=label)
            content.add(self.caption)
            content.add(Gtk.Image.new_from_icon_name("pan-down-symbolic", Gtk.IconSize.MENU))
            self.add(content)
        else:
            self.set_image(Gtk.Image.new_from_icon_name("view-more-symbolic", Gtk.IconSize.MENU))
        self.panel = ActionPopover(self)
        self.items = self.panel.items
        self.set_popover(self.panel)

    def action(self, label: str, callback: Callable[[], None]) -> Gtk.Button:
        return self.panel.action(label, callback)


class ActionPopover(Gtk.Popover):
    def __init__(self, anchor: Gtk.Widget) -> None:
        super().__init__(relative_to=anchor)
        self.get_style_context().add_class("markveil-popover")
        self.get_style_context().add_class("app-menu")
        self.items = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin=4)
        self.add(self.items)
        self.items.show()

    def action(self, label: str, callback: Callable[[], None]) -> Gtk.Button:
        button = Gtk.Button(label=label)
        button.get_child().set_xalign(0)
        button.get_style_context().add_class("menu-action")

        def activate(_button: Gtk.Button) -> None:
            self.popdown()
            callback()

        button.connect("clicked", activate)
        self.items.add(button)
        button.show_all()
        return button
