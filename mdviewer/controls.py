"""Compact, named controls for document tools and repeated rows."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Atk", "1.0")
from gi.repository import Atk, Gtk, Pango  # noqa: E402


def text_scale(widget: Gtk.Widget) -> float:
    """Adjust caption breakpoints for the desktop's larger text setting."""
    return max(1.0, widget.get_settings().get_property("gtk-xft-dpi") / (96 * 1024))


def fit_dialog_width(dialog: Gtk.Dialog, *, max_width: int = 560) -> None:
    """Fit the initial message and actions to the visible parent window."""
    cancel = (dialog.get_widget_for_response(Gtk.ResponseType.CANCEL)
              or dialog.get_widget_for_response(Gtk.ResponseType.CLOSE))
    actions = cancel.get_parent() if cancel else None
    if isinstance(actions, Gtk.ButtonBox):
        for button in actions.get_children():
            actions.set_child_non_homogeneous(button, True)
    parent = dialog.get_transient_for()
    if parent is None or not parent.get_mapped():
        return
    available = min(parent.get_size()[0], max_width)
    default_width, default_height = dialog.get_default_size()
    actions_width = actions.get_preferred_width()[0] + 32 if isinstance(actions, Gtk.ButtonBox) else 0
    width = min(available, max(default_width, actions_width) if default_width > 0 else available)
    if actions_width > width:
        actions.set_orientation(Gtk.Orientation.VERTICAL)
    if isinstance(dialog, Gtk.MessageDialog):
        # GTK uses natural width for non-resizable messages. Measure the actual
        # font, icon and theme padding instead of estimating a character width.
        labels = [child for child in dialog.get_message_area().get_children()
                  if isinstance(child, Gtk.Label)]
        for label in labels:
            label.set_line_wrap(True)
            label.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        low, high = 6, 72
        while low < high:
            chars = (low + high + 1) // 2
            for label in labels:
                label.set_max_width_chars(chars)
            if dialog.get_preferred_width().natural_width <= width:
                low = chars
            else:
                high = chars - 1
        for label in labels:
            label.set_max_width_chars(low)
    dialog.set_default_size(width, default_height)


def register_icons() -> Path:
    """Register the bundled symbolic artwork for all windows, even standalone pickers."""
    icons = Path(__file__).resolve().parents[1] / "assets" / "icons"
    theme = Gtk.IconTheme.get_default()
    if theme is not None and str(icons) not in theme.get_search_path():
        theme.append_search_path(str(icons))
    return icons


def icon_button(icon: str, name: str) -> Gtk.Button:
    button = Gtk.Button.new_from_icon_name(icon, Gtk.IconSize.MENU)
    button.set_relief(Gtk.ReliefStyle.NONE)
    button.get_accessible().set_name(name)
    button.set_tooltip_text(name)
    button.set_focus_on_click(False)
    return button


def new_document_button(on_new: Callable[[], None]) -> Gtk.Button:
    button = icon_button("list-add-symbolic", "New document")
    button.set_tooltip_text("New document (Ctrl+N)")
    button.connect("clicked", lambda _button: on_new())
    return button


def search_field(entry: Gtk.Entry) -> Gtk.Overlay:
    """Keep a search prompt visible on focus, without changing the editable text."""
    field = Gtk.Overlay()
    field.add(entry)
    hint = Gtk.Label(label=entry.get_placeholder_text(), xalign=0, valign=Gtk.Align.CENTER,
                     ellipsize=Pango.EllipsizeMode.END, margin_end=10)
    hint.get_style_context().add_class("search-prompt")
    entry.connect("notify::placeholder-text", lambda entry, _: hint.set_text(entry.get_placeholder_text() or ""))
    hint.get_accessible().set_role(Atk.Role.REDUNDANT_OBJECT)
    hint.set_no_show_all(True)
    field.add_overlay(hint)
    field.set_overlay_pass_through(hint, True)

    composing = False

    def update(*_):
        visible = entry.has_focus() and not composing and not entry.get_text()
        if visible:
            x, _ = entry.get_layout_offsets()
            hint.set_margin_start(max(2, x + 2))
        hint.set_visible(visible)

    def preedit(_entry, text):
        nonlocal composing
        composing = bool(text)
        update()

    entry.connect("notify::has-focus", update)
    entry.connect("changed", update)
    entry.connect("size-allocate", update)
    entry.connect("preedit-changed", preedit)
    return field


def _menu_trigger(popover):
    return getattr(popover, "_trigger", None) or popover.get_relative_to()


def _release_over_trigger(popover, event):
    # A modal GtkPopover owns the grab. In particular, GtkHeaderBar consumes
    # the press on a sibling button but sends its release to the *old* menu.
    # Keep the grab for keyboard navigation and normal outside dismissal.
    if event.button != 1:
        return False
    target = Gtk.get_event_widget(event)
    if target is None or target.get_toplevel() != popover.get_toplevel() or target.is_ancestor(popover):
        return False
    if not isinstance(target, Gtk.Button):
        target = target.get_ancestor(Gtk.Button)
    if target is None or not target.is_sensitive():
        return False
    if not isinstance(target, Gtk.MenuButton) and not getattr(target, "_opens_popover", False):
        return False
    if target == _menu_trigger(popover):
        popover.popdown()
    else:
        # A feed can reuse one popover for two different rows. Finish the
        # previous dismissal before opening it again at a new position.
        popover.hide()
        target.clicked()
    return True


def _hide_trigger_hint(popover):
    # A stationary pointer can bring the tooltip back over the open menu.
    # Save the actual row button here, since a shared menu can change anchors.
    button = _menu_trigger(popover)
    if button is None or not button.get_has_tooltip():
        return
    markup = button.get_tooltip_markup()
    if markup:
        popover._saved_hint = button, markup
        button.set_tooltip_markup(None)


def _restore_trigger_hint(popover):
    saved = getattr(popover, "_saved_hint", None)
    if saved:
        button, markup = saved
        popover._saved_hint = None
        # Dynamic controls may already have a new hint for the chosen value.
        if button.get_tooltip_markup() is None:
            button.set_tooltip_markup(markup)


def _connect_menu(popover: Gtk.Popover) -> None:
    popover.connect("map", _hide_trigger_hint)
    popover.connect("unmap", _restore_trigger_hint)
    popover.connect("button-release-event", _release_over_trigger)


def attach_menu(button: Gtk.MenuButton, popover: Gtk.Popover) -> None:
    """Allow a second click on a menu button to close or switch menus."""
    button.set_popover(popover)
    _connect_menu(popover)


def attach_shared_menu(popover: Gtk.Popover) -> None:
    """A shared row menu is positioned relative to a stable list or feed."""
    _connect_menu(popover)
    popover.connect("closed", lambda panel: setattr(panel, "_trigger", None))


class ActionMenu(Gtk.MenuButton):
    """One focusable trigger with flat, keyboard-accessible menu rows."""

    def __init__(self, name: str, *, label: str = "", icon: str = "") -> None:
        super().__init__()
        self.set_relief(Gtk.ReliefStyle.NONE)
        self.set_focus_on_click(False)
        self.get_accessible().set_name(name)
        self.set_tooltip_text(name)
        if label:
            content = Gtk.Box(spacing=4)
            if icon:
                content.add(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.MENU))
            self.caption = Gtk.Label(label=label)
            content.add(self.caption)
            self.arrow = Gtk.Image.new_from_icon_name("pan-down-symbolic", Gtk.IconSize.MENU)
            content.add(self.arrow)
            self.add(content)
        else:
            self.set_image(Gtk.Image.new_from_icon_name(icon or "markveil-more-symbolic", Gtk.IconSize.MENU))
        self.panel = ActionPopover(self)
        self.items = self.panel.items
        attach_menu(self, self.panel)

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
